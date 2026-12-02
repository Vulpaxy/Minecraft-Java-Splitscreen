"""Background engine: reads every controller with SDL2 (via pygame) and, for
each player, turns *their* controller's input into keyboard/mouse commands
for *their* copy of Minecraft (sent to the agent inside it).

Runs in its own thread. The UI talks to it through set_players(),
start_capture() etc. and reads `snapshot()`; the engine reports events
(controllers changed, a captured binding, LAN opened, ...) on `events`.

Device and translator code comes from MC Controller Mapper; the difference
is that there is one Translator per player, and its output goes to that
player's game instead of to whatever window is in front."""

import json
import math
import os
import queue
import threading
import time

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
# Keep reading controllers while our window isn't focused (i.e. always).
os.environ["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"] = "1"

from . import winapi
from .agentlink import AgentServer, AgentSink
from .profiles import (ACTION_IDS, ACTION_INFO, MOVEMENT_ACTIONS,
                       STICK_ACTIONS, parse_output)

TICK_HZ = 250

PAD_BUTTONS = ["a", "b", "x", "y", "back", "guide", "start", "leftstick",
               "rightstick", "leftshoulder", "rightshoulder", "dpup", "dpdown",
               "dpleft", "dpright"]
PAD_AXES = ["leftx", "lefty", "rightx", "righty", "lefttrigger", "righttrigger"]


# ====================================================================== devices

class PadDevice:
    """A controller SDL recognises (Xbox/XInput, PlayStation, Switch, and most
    generic DirectInput pads that are in SDL's mapping database). Gives a
    standard Xbox-style layout no matter the brand."""
    kind = "pad"

    def __init__(self, index):
        import pygame
        from pygame._sdl2 import controller
        self.ctl = controller.Controller(index)
        js = pygame.joystick.Joystick(index)
        self.name = js.get_name()
        self.guid = js.get_guid()
        self.instance_id = js.get_instance_id()
        self._buttons = [(n, getattr(pygame, "CONTROLLER_BUTTON_" + _sdl_btn(n)))
                         for n in PAD_BUTTONS]
        self._axes = [(n, getattr(pygame, "CONTROLLER_AXIS_" + _sdl_axis(n)))
                      for n in PAD_AXES]

    def read(self, out):
        for n, c in self._buttons:
            if self.ctl.get_button(c):
                out["pad:" + n] = 1.0
        for n, c in self._axes:
            v = max(-1.0, min(1.0, self.ctl.get_axis(c) / 32767.0))
            _put_axis(out, "pad:" + n, v, trigger=n.endswith("trigger"))

    def close(self):
        try:
            self.ctl.quit()
        except Exception:
            pass


def _sdl_btn(n):
    return {"dpup": "DPAD_UP", "dpdown": "DPAD_DOWN", "dpleft": "DPAD_LEFT",
            "dpright": "DPAD_RIGHT"}.get(n, n.upper())


def _sdl_axis(n):
    return {"lefttrigger": "TRIGGERLEFT", "righttrigger": "TRIGGERRIGHT"}.get(n, n.upper())


def _put_axis(out, base, v, trigger=False):
    if v > 0:
        out[base + "+"] = max(out.get(base + "+", 0.0), v)
    elif v < 0 and not trigger:
        out[base + "-"] = max(out.get(base + "-", 0.0), -v)


class JoyDevice:
    """Any other joystick/gamepad, read raw: numbered buttons, axes, hats."""
    kind = "joy"

    def __init__(self, index):
        import pygame
        self.js = pygame.joystick.Joystick(index)
        self.name = self.js.get_name()
        self.guid = self.js.get_guid()
        self.instance_id = self.js.get_instance_id()

    def read(self, out):
        js = self.js
        for i in range(js.get_numbuttons()):
            if js.get_button(i):
                out[f"joy:b{i}"] = 1.0
        for i in range(js.get_numaxes()):
            v = max(-1.0, min(1.0, js.get_axis(i)))
            _put_axis(out, f"joy:a{i}", v)
            out[f"joy:a{i}~"] = max(out.get(f"joy:a{i}~", 0.0), (v + 1.0) / 2.0)
        for i in range(js.get_numhats()):
            x, y = js.get_hat(i)
            if y > 0: out[f"joy:h{i}up"] = 1.0
            if y < 0: out[f"joy:h{i}down"] = 1.0
            if x < 0: out[f"joy:h{i}left"] = 1.0
            if x > 0: out[f"joy:h{i}right"] = 1.0

    def close(self):
        try:
            self.js.quit()
        except Exception:
            pass


class FakeDevice:
    """Test hook: reads {"codes": {"pad:a": 1, ...}} from a JSON file every
    tick. MCSPLIT_FAKE_PADS = path1;path2;... adds one per file."""
    kind = "pad"
    instance_id = -1

    def __init__(self, path, n):
        self.path = path
        self.name = f"Test pad {n}"
        self.guid = f"fake{n}"
        self._mtime = None
        self._codes = {}

    def read(self, out):
        try:
            m = os.path.getmtime(self.path)
            if m != self._mtime:
                with open(self.path, encoding="utf-8") as f:
                    self._codes = {k: float(v) for k, v in json.load(f).get("codes", {}).items()}
                self._mtime = m
        except Exception:
            pass
        for k, v in self._codes.items():
            out[k] = max(out.get(k, 0.0), v)

    def close(self):
        pass


# =================================================================== translator

WHEEL_REPEAT_DELAY = 0.40
WHEEL_REPEAT_EVERY = 0.12


class Translator:
    """Pure logic: controller values in, key/mouse events out (via `sink`).
    (Same as MC Controller Mapper's.)"""

    def __init__(self, sink):
        self.sink = sink
        self.held = []          # ordered list of ("key"|"mouse", name) currently down
        self.active = set()     # action ids currently active
        self.prev_pressed = {}  # action id -> was its input pressed last tick
        self.wheel_next = {}    # action id -> time of next wheel repeat
        self.acc = [0.0, 0.0]   # sub-pixel mouse movement
        self.set_profile(None)

    def set_profile(self, profile):
        self.profile = profile
        self.outputs = {}
        if profile:
            for aid in ACTION_IDS:
                toks = parse_output(profile["bindings"][aid]["output"])
                self.outputs[aid] = toks or []

    @staticmethod
    def _value(values, codes):
        return max((values.get(c, 0.0) for c in codes), default=0.0)

    def release_all(self):
        for kind, name in reversed(self.held):
            self._emit(kind, name, False)
        self.held = []
        self.active.clear()
        self.wheel_next.clear()
        self.acc = [0.0, 0.0]

    def _emit(self, kind, name, down, menu=False):
        if kind == "key":
            self.sink.key(name, down)
        else:
            self.sink.mouse(name, down, menu=menu)

    def update(self, values, active, layer, dt, now=None):
        """values: code -> 0..1, active: this player's game is connected,
        layer: 'game' or 'menu'."""
        now = time.monotonic() if now is None else now
        p = self.profile
        if not p:
            return
        b = p["bindings"]
        s = p["settings"]
        menu = layer == "menu"

        if not active:
            if self.held or self.active:
                self.release_all()
            for aid in ACTION_IDS:
                self.prev_pressed[aid] = self._value(values, b[aid]["codes"]) >= 0.5
            self.acc = [0.0, 0.0]
            return

        # ---- buttons / keys
        desired = []
        for aid in ACTION_IDS:
            if aid in STICK_ACTIONS:
                continue
            codes = b[aid]["codes"]
            v = self._value(values, codes)
            thr = s["move_threshold"] if aid in MOVEMENT_ACTIONS else s["press_threshold"]
            was_active = aid in self.active
            if was_active:
                thr *= 0.8  # a little hysteresis so analog inputs don't chatter
            pressed = v >= thr
            lay = ACTION_INFO[aid]["layer"]
            layer_ok = lay == "both" or lay == layer
            if was_active:
                now_active = pressed and layer_ok
            else:
                # Only start on a fresh press in the right layer, so e.g. holding
                # A (jump) while a menu opens doesn't turn into a click.
                now_active = pressed and layer_ok and not self.prev_pressed.get(aid, False)
            self.prev_pressed[aid] = pressed

            toks = self.outputs.get(aid, [])
            if now_active:
                self.active.add(aid)
                for t in toks:
                    if t[0] == "wheel":
                        if not was_active:
                            self.sink.wheel(t[1], menu=menu)
                            self.wheel_next[aid] = now + WHEEL_REPEAT_DELAY
                        elif now >= self.wheel_next.get(aid, now + 1):
                            self.sink.wheel(t[1], menu=menu)
                            self.wheel_next[aid] = now + WHEEL_REPEAT_EVERY
                    elif t not in desired:
                        desired.append(t)
            else:
                self.active.discard(aid)
                self.wheel_next.pop(aid, None)

        for t in reversed(self.held):
            if t not in desired:
                self._emit(t[0], t[1], False)
        self.held = [t for t in self.held if t in desired]
        for t in desired:
            if t not in self.held:
                self._emit(t[0], t[1], True, menu=menu)
                self.held.append(t)

        # ---- camera (playing) / cursor (menus) -- separate sticks
        pre = "cursor_" if menu else "look_"
        x = self._value(values, b[pre + "right"]["codes"]) - self._value(values, b[pre + "left"]["codes"])
        y = self._value(values, b[pre + "down"]["codes"]) - self._value(values, b[pre + "up"]["codes"])
        mag = math.hypot(x, y)
        dz = s["stick_deadzone"]
        if mag <= dz or mag == 0:
            self.acc = [0.0, 0.0]
            return
        scaled = min(1.0, (mag - dz) / max(1e-6, 1.0 - dz)) ** max(0.2, s["response_curve"])
        x, y = x / mag * scaled, y / mag * scaled
        if layer == "game" and s["invert_y"]:
            y = -y
        speed = s["look_sensitivity"] if layer == "game" else s["cursor_speed"]
        self.acc[0] += x * speed * dt
        self.acc[1] += y * speed * dt
        dx, dy = int(self.acc[0]), int(self.acc[1])
        if dx or dy:
            self.acc[0] -= dx
            self.acc[1] -= dy
            self.sink.move(dx, dy, menu=menu)


# ======================================================================= engine

class Player:
    def __init__(self, n):
        self.n = n
        self.device = ""        # device id, "" = none (keyboard & mouse)
        self.allowed = True     # False until the player has joined the game
        self.sink = AgentSink()
        self.translator = Translator(self.sink)


class Engine(threading.Thread):
    def __init__(self, single_instance=None):
        super().__init__(daemon=True, name="mcsplit-engine")
        self.events = queue.Queue()
        self.single_instance = single_instance
        self.server = AgentServer(self.events)
        self._lock = threading.Lock()
        self._cmd = queue.Queue()
        self._running = True
        self._snap = {"devices": [], "values": {}, "players": {}, "enabled": True, "error": ""}
        self.enabled = True
        self.players = {n: Player(n) for n in range(1, 5)}
        self.devices = {}       # id -> device
        self.capture = None     # baseline values while waiting for a bind
        self._capture_armed = False
        self.ready = threading.Event()

    # ---- API for the UI thread
    def set_player(self, n, device, profile):
        """Give player n a controller (device id, "" for none) and a profile."""
        self._cmd.put(("player", (n, device, profile)))

    def set_allowed(self, n, on):
        """Players 2-4 only control their game once they've joined."""
        self._cmd.put(("allowed", (n, bool(on))))

    def set_enabled(self, on):
        self._cmd.put(("enabled", bool(on)))

    def start_capture(self):
        self._cmd.put(("capture", True))

    def cancel_capture(self):
        self._cmd.put(("capture", False))

    def stop(self):
        self._running = False

    def snapshot(self):
        with self._lock:
            return dict(self._snap)

    def agent_args(self, n):
        return self.server.agent_args(n)

    # ---- thread
    def run(self):
        try:
            self._run()
        except Exception as e:  # keep the UI alive and show the problem
            import traceback
            traceback.print_exc()
            with self._lock:
                self._snap["error"] = f"Engine crashed: {e}"
            self.events.put(("error", str(e)))
        finally:
            for p in self.players.values():
                try:
                    p.translator.release_all()
                    p.sink.flush()
                except Exception:
                    pass
            winapi.high_res_timer(False)

    def _open_devices(self):
        import pygame
        from pygame._sdl2 import controller
        for d in self.devices.values():
            d.close()
        self.devices = {}
        found = []
        for i in range(pygame.joystick.get_count()):
            try:
                found.append(PadDevice(i) if controller.is_controller(i) else JoyDevice(i))
            except Exception as e:
                print("could not open joystick", i, e)
        fakes = os.environ.get("MCSPLIT_FAKE_PADS", "")
        for k, path in enumerate(p for p in fakes.split(";") if p):
            found.append(FakeDevice(path, k + 1))
        # Stable ids: same model plugged in twice -> <guid>/0, <guid>/1 in SDL's order.
        count = {}
        for d in found:
            k = count.get(d.guid, 0)
            count[d.guid] = k + 1
            d.id = f"{d.guid}/{k}"
            self.devices[d.id] = d
        self.events.put(("devices", [(d.id, d.name, d.kind) for d in found]))

    def _run(self):
        import pygame
        from pygame._sdl2 import controller
        pygame.display.init()
        pygame.joystick.init()
        controller.init()
        winapi.high_res_timer(True)
        self._open_devices()
        self.ready.set()

        device_events = {pygame.JOYDEVICEADDED, pygame.JOYDEVICEREMOVED}
        next_publish = 0.0
        next_show_check = 0.0
        next_state_dump = 0.0
        state_file = os.environ.get("MCSPLIT_STATE_FILE")   # tests read player state here
        last = time.perf_counter()
        period = 1.0 / TICK_HZ

        while self._running:
            t0 = time.perf_counter()
            dt = min(0.05, t0 - last)
            last = t0
            now = time.monotonic()

            while True:
                try:
                    cmd, arg = self._cmd.get_nowait()
                except queue.Empty:
                    break
                if cmd == "player":
                    n, device, profile = arg
                    p = self.players[n]
                    p.translator.release_all()
                    p.sink.flush()
                    p.device = device
                    p.translator.set_profile(profile)
                elif cmd == "allowed":
                    self.players[arg[0]].allowed = arg[1]
                elif cmd == "enabled":
                    self.enabled = arg
                elif cmd == "capture":
                    self.capture = {} if arg else None
                    self._capture_armed = False

            replug = False
            for ev in pygame.event.get():
                if ev.type in device_events:
                    replug = True
            if replug:
                for p in self.players.values():
                    p.translator.release_all()
                    p.sink.flush()
                self._open_devices()

            values = {}
            for did, d in self.devices.items():
                v = {}
                try:
                    d.read(v)
                except Exception:
                    pass
                values[did] = v

            capturing = self.capture is not None
            if capturing:
                merged = {}
                for v in values.values():
                    for k, x in v.items():
                        merged[k] = max(merged.get(k, 0.0), x)
                self._do_capture(merged)

            pstate = {}
            for n, p in self.players.items():
                conn = self.server.conn(n)
                p.sink.conn = conn
                st = conn.state if conn else None
                fresh = bool(st) and now - st["time"] < 1.0
                layer = "game"
                if st and p.translator.profile and p.translator.profile["settings"]["menu_mode"]:
                    layer = "game" if st["grabbed"] else "menu"
                active = bool(conn) and fresh and self.enabled and not capturing \
                    and p.device in values
                p.translator.update(values.get(p.device, {}), active, layer, dt, now)
                p.sink.flush()
                pstate[n] = {"connected": bool(conn), "pid": conn.pid if conn else 0,
                             "layer": layer, "active": active,
                             "state": dict(st) if st else None}

            if now >= next_show_check:
                next_show_check = now + 0.5
                if self.single_instance and self.single_instance.show_requested():
                    self.events.put(("show", None))

            if state_file and now >= next_state_dump:
                next_state_dump = now + 0.2
                try:
                    with open(state_file + ".tmp", "w", encoding="utf-8") as f:
                        json.dump(pstate, f)
                    os.replace(state_file + ".tmp", state_file)
                except OSError:
                    pass

            if now >= next_publish:
                next_publish = now + 0.03
                with self._lock:
                    self._snap.update(
                        devices=[(d.id, d.name, d.kind) for d in self.devices.values()],
                        values=values, players=pstate, enabled=self.enabled)

            spare = period - (time.perf_counter() - t0)
            if spare > 0:
                time.sleep(spare)

    def _do_capture(self, values):
        # Take the first input that moves well away from where it was resting.
        # The baseline follows inputs *down*, so a button that was already held
        # when you clicked Bind counts once you release and press it again.
        if not self._capture_armed:
            self._capture_armed = True
            self.capture = dict(values)
            return
        base = self.capture
        for code in list(base):
            base[code] = min(base[code], values.get(code, 0.0))
        deltas = {c: v - base.get(c, 0.0) for c, v in values.items()}
        best = max(deltas, key=deltas.get, default=None)
        if best and deltas[best] > 0.6:
            if best.endswith("+") and deltas.get(best[:-1] + "~", 0) >= deltas[best] - 0.05:
                best = best[:-1] + "~"
            self.capture = None
            self.events.put(("captured", best))
