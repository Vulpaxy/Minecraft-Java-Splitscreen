"""Actions, default bindings and profile load/save.

Controller input codes
----------------------
pad:<name>        button on a recognised controller (Xbox, PlayStation, Switch
                  and most generic pads, via SDL's controller database).
                  Names: a b x y back guide start leftstick rightstick
                  leftshoulder rightshoulder dpup dpdown dpleft dpright misc1
                  paddle1-4 touchpad
pad:<axis>+ / -   stick/trigger direction. Axes: leftx lefty rightx righty
                  lefttrigger righttrigger  (y is + when pushed DOWN)
joy:b<n>          raw DirectInput/HID button n (unrecognised controllers)
joy:a<n>+ / -     raw axis n direction
joy:a<n>~         raw axis n used as a trigger that rests at -1
joy:h<n><dir>     raw hat n, dir = up/down/left/right

Outputs are key names like "W", "Space", "LShift", "Mouse Left",
"Wheel Up", or combos joined with "+", e.g. "LShift + Mouse Left".
"""

import copy
import json
import os
import re

def _app_dir(name="MCSplitscreen"):
    import sys
    if os.environ.get("MCSPLIT_HOME") and name == "MCSplitscreen":   # tests
        return os.environ["MCSPLIT_HOME"]
    if sys.platform == "win32":
        base = os.environ.get("APPDATA", os.path.expanduser("~"))
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config"))
    return os.path.join(base, name)


APP_DIR = _app_dir()
PROFILE_DIR = os.path.join(APP_DIR, "profiles")
SETTINGS_FILE = os.path.join(APP_DIR, "app_settings.json")
# MC Controller Mapper's profiles: copied in once, the first time we run.
MAPPER_PROFILE_DIR = os.path.join(_app_dir("MCControllerMapper"), "profiles")

# (id, label, layer, default output, default codes)
#   layer: "game"  = only while playing (mouse captured)
#          "menu"  = only while a menu / inventory / chat is open
#          "both"  = always
# The second set of codes in each default are guesses for raw DirectInput
# pads that SDL doesn't recognise; they never fire on recognised pads.
ACTIONS = [
    # --- movement (stick → keys)
    ("forward", "Walk forward", "game", "W", ["pad:lefty-", "joy:a1-"]),
    ("back", "Walk back", "game", "S", ["pad:lefty+", "joy:a1+"]),
    ("left", "Strafe left", "game", "A", ["pad:leftx-", "joy:a0-"]),
    ("right", "Strafe right", "game", "D", ["pad:leftx+", "joy:a0+"]),
    # --- camera (analog, handled specially; output is ignored)
    ("look_up", "Look up", "game", "(camera)", ["pad:righty-", "joy:a3-"]),
    ("look_down", "Look down", "game", "(camera)", ["pad:righty+", "joy:a3+"]),
    ("look_left", "Look left", "game", "(camera)", ["pad:rightx-", "joy:a2-"]),
    ("look_right", "Look right", "game", "(camera)", ["pad:rightx+", "joy:a2+"]),
    # --- gameplay buttons
    ("attack", "Attack / mine", "game", "Mouse Left", ["pad:righttrigger+", "joy:b7"]),
    ("use", "Use item / place block", "game", "Mouse Right", ["pad:lefttrigger+", "joy:b6"]),
    ("jump", "Jump", "game", "Space", ["pad:a", "joy:b1"]),
    ("sneak", "Sneak", "game", "LShift", ["pad:b", "joy:b2"]),
    ("sprint", "Sprint", "game", "LCtrl", ["pad:leftstick", "joy:b10"]),
    ("inventory", "Open / close inventory", "both", "E", ["pad:y", "joy:b3"]),
    ("hotbar_next", "Hotbar next slot", "both", "Wheel Down", ["pad:rightshoulder", "joy:b5"]),
    ("hotbar_prev", "Hotbar previous slot", "both", "Wheel Up", ["pad:leftshoulder", "joy:b4"]),
    ("drop", "Drop item", "game", "Q", ["pad:dpdown", "joy:h0down"]),
    ("swap_hands", "Swap item to offhand", "game", "F", ["pad:x", "joy:b0"]),
    ("pick_block", "Pick block", "game", "Mouse Middle", ["pad:rightstick", "joy:b11"]),
    ("perspective", "Change camera view", "game", "F5", ["pad:dpup", "joy:h0up"]),
    ("chat", "Open chat", "game", "T", ["pad:dpright", "joy:h0right"]),
    ("advancements", "Advancements", "game", "L", ["pad:dpleft", "joy:h0left"]),
    ("player_list", "Player list (hold)", "game", "Tab", ["pad:back", "joy:b8"]),
    ("pause", "Pause / back (Esc)", "both", "Esc", ["pad:start", "joy:b9"]),
    ("custom1", "Custom 1", "game", "None", []),
    ("custom2", "Custom 2", "game", "None", []),
    ("custom3", "Custom 3", "game", "None", []),
    # --- menu / inventory layer
    # cursor (analog, handled specially; output is ignored)
    ("cursor_up", "Cursor up", "menu", "(cursor)", ["pad:lefty-", "joy:a1-"]),
    ("cursor_down", "Cursor down", "menu", "(cursor)", ["pad:lefty+", "joy:a1+"]),
    ("cursor_left", "Cursor left", "menu", "(cursor)", ["pad:leftx-", "joy:a0-"]),
    ("cursor_right", "Cursor right", "menu", "(cursor)", ["pad:leftx+", "joy:a0+"]),
    ("menu_click", "Click (pick up / place)", "menu", "Mouse Left", ["pad:a", "joy:b1"]),
    ("menu_rclick", "Right-click (split stack)", "menu", "Mouse Right", ["pad:x", "joy:b0"]),
    ("menu_quick_move", "Quick move (Shift+click)", "menu", "LShift + Mouse Left", ["pad:righttrigger+", "joy:b7"]),
    ("menu_back", "Close / back", "menu", "Esc", ["pad:b", "joy:b2"]),
    ("menu_drop", "Drop hovered item", "menu", "Q", ["pad:lefttrigger+", "joy:b6"]),
    ("menu_scroll_up", "Scroll up", "menu", "Wheel Up", ["pad:dpup", "joy:h0up"]),
    ("menu_scroll_down", "Scroll down", "menu", "Wheel Down", ["pad:dpdown", "joy:h0down"]),
    ("menu_custom1", "Menu custom 1", "menu", "None", []),
]

ACTION_IDS = [a[0] for a in ACTIONS]
ACTION_INFO = {a[0]: {"label": a[1], "layer": a[2]} for a in ACTIONS}
CAMERA_ACTIONS = ("look_up", "look_down", "look_left", "look_right")
CURSOR_ACTIONS = ("cursor_up", "cursor_down", "cursor_left", "cursor_right")
STICK_ACTIONS = CAMERA_ACTIONS + CURSOR_ACTIONS   # analog, no key output
MOVEMENT_ACTIONS = ("forward", "back", "left", "right")

DEFAULT_SETTINGS = {
    "look_sensitivity": 900.0,    # mouse counts per second at full stick
    "cursor_speed": 700.0,        # pixels per second at full stick (menus)
    "stick_deadzone": 0.15,       # 0..0.6, radial, for camera stick
    "response_curve": 2.0,        # 1 = linear, higher = finer aim near centre
    "invert_y": False,
    "move_threshold": 0.40,       # how far the move stick must go to press WASD
    "press_threshold": 0.45,      # how far a trigger/axis must go to count as pressed
    "menu_mode": True,            # switch to the menu layer when the cursor is free
}

# Things the output combobox offers (users can also type combos).
OUTPUT_CHOICES = (
    ["None", "Mouse Left", "Mouse Right", "Mouse Middle", "Mouse X1", "Mouse X2",
     "Wheel Up", "Wheel Down", "Space", "LShift", "RShift", "LCtrl", "RCtrl",
     "LAlt", "RAlt", "Tab", "Esc", "Enter", "Backspace", "CapsLock",
     "Up", "Down", "Left", "Right"]
    + list("ABCDEFGHIJKLMNOPQRSTUVWXYZ") + list("1234567890")
    + [f"F{i}" for i in range(1, 13)]
    + ["LShift + Mouse Left", "LCtrl + Q"]
)

_ALIASES = {
    "SHIFT": "LSHIFT", "CTRL": "LCTRL", "CONTROL": "LCTRL", "ALT": "LALT",
    "ESCAPE": "ESC", "RETURN": "ENTER", "LMB": "MOUSE LEFT", "RMB": "MOUSE RIGHT",
    "MMB": "MOUSE MIDDLE", "SCROLL UP": "WHEEL UP", "SCROLL DOWN": "WHEEL DOWN",
}


def parse_output(text):
    """'LShift + Mouse Left' -> [('key','LSHIFT'), ('mouse','LEFT')].
    Returns None if anything is unrecognised."""
    from .keys import KEY_NAMES as VK
    text = (text or "").strip()
    if not text or text.upper() in ("NONE", "(CAMERA)", "(CURSOR)"):
        return []
    tokens = []
    for part in re.split(r"\s*\+\s*", text):
        p = re.sub(r"\s+", " ", part.strip().upper())
        p = _ALIASES.get(p, p)
        if p.startswith("MOUSE "):
            b = p[6:]
            if b not in ("LEFT", "RIGHT", "MIDDLE", "X1", "X2"):
                return None
            tokens.append(("mouse", b))
        elif p in ("WHEEL UP", "WHEEL DOWN"):
            tokens.append(("wheel", 1 if p == "WHEEL UP" else -1))
        elif p in VK:
            tokens.append(("key", p))
        else:
            return None
    return tokens


def default_profile():
    return {
        "name": "Default",
        "bindings": {a[0]: {"codes": list(a[4]), "output": a[3]} for a in ACTIONS},
        "settings": dict(DEFAULT_SETTINGS),
    }


def normalise(profile):
    """Fill in anything missing (older/hand-edited files)."""
    base = default_profile()
    out = copy.deepcopy(profile) if isinstance(profile, dict) else {}
    out.setdefault("name", "Unnamed")
    b = out.get("bindings") if isinstance(out.get("bindings"), dict) else {}
    for aid in ACTION_IDS:
        entry = b.get(aid)
        if not isinstance(entry, dict):
            entry = base["bindings"][aid]
        entry = {"codes": [c for c in entry.get("codes", []) if isinstance(c, str)],
                 "output": str(entry.get("output", base["bindings"][aid]["output"]))}
        b[aid] = entry
    out["bindings"] = {aid: b[aid] for aid in ACTION_IDS}
    s = dict(DEFAULT_SETTINGS)
    if isinstance(out.get("settings"), dict):
        for k, v in out["settings"].items():
            if k in s and type(v) in (int, float, bool):
                s[k] = type(s[k])(v)
    out["settings"] = s
    return out


def _safe_filename(name):
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return n or "profile"


def profile_path(name):
    return os.path.join(PROFILE_DIR, _safe_filename(name) + ".json")


def list_profiles():
    os.makedirs(PROFILE_DIR, exist_ok=True)
    names = []
    for fn in sorted(os.listdir(PROFILE_DIR), key=str.lower):
        if fn.lower().endswith(".json"):
            try:
                with open(os.path.join(PROFILE_DIR, fn), encoding="utf-8") as f:
                    names.append(json.load(f).get("name") or fn[:-5])
            except Exception:
                pass
    return names


def load_profile(name):
    try:
        with open(profile_path(name), encoding="utf-8") as f:
            p = normalise(json.load(f))
        p["name"] = name
        return p
    except Exception:
        return None


def save_profile(profile):
    os.makedirs(PROFILE_DIR, exist_ok=True)
    tmp = profile_path(profile["name"]) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=2)
    os.replace(tmp, profile_path(profile["name"]))


def delete_profile(name):
    try:
        os.remove(profile_path(name))
    except FileNotFoundError:
        pass


def load_app_settings():
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_app_settings(d):
    os.makedirs(APP_DIR, exist_ok=True)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)


def ensure_default_profile():
    """First run: bring over MC Controller Mapper's profiles if there are
    any (they use the same format), otherwise write the default one."""
    if list_profiles():
        return
    import shutil
    try:
        for fn in os.listdir(MAPPER_PROFILE_DIR):
            if fn.lower().endswith(".json"):
                shutil.copy2(os.path.join(MAPPER_PROFILE_DIR, fn), os.path.join(PROFILE_DIR, fn))
    except OSError:
        pass
    if not list_profiles():
        save_profile(default_profile())
