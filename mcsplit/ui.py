"""The MC Splitscreen window (tkinter): game and player setup, the controls
editor, and the coloured menu cursor drawn over each player's game."""

import copy
import os
import queue
import re
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import mclaunch
from . import profiles as P
from . import skins as SK
from . import theme as T
from . import winapi
from .session import LAYOUTS, Session, tile_rects

APP_TITLE = "MC Splitscreen"
PLAYER_COLORS = ["#4f9dff", "#ff5555", "#55dd55", "#ffd23f"]
AUTO, NONE = "auto", ""
DEV_AUTO = "Auto (next free controller)"
DEV_NONE = "None (keyboard & mouse)"
MEMORY_CHOICES = ["1024", "1536", "2048", "3072", "4096"]
NAME_RE = re.compile(r"^[A-Za-z0-9_]{3,16}$")

# ---------------------------------------------------------------- code labels

_XBOX = {"a": "A", "b": "B", "x": "X", "y": "Y", "back": "View / Back",
         "start": "Menu / Start", "guide": "Guide", "leftstick": "LS click",
         "rightstick": "RS click", "leftshoulder": "LB", "rightshoulder": "RB",
         "dpup": "D-pad Up", "dpdown": "D-pad Down", "dpleft": "D-pad Left",
         "dpright": "D-pad Right", "lefttrigger+": "LT", "righttrigger+": "RT"}
_PS = {"a": "Cross", "b": "Circle", "x": "Square", "y": "Triangle",
       "back": "Create / Share", "start": "Options", "guide": "PS button",
       "leftstick": "L3", "rightstick": "R3", "leftshoulder": "L1",
       "rightshoulder": "R1", "lefttrigger+": "L2", "righttrigger+": "R2"}
_STICK = {"leftx-": "Left stick ←", "leftx+": "Left stick →",
          "lefty-": "Left stick ↑", "lefty+": "Left stick ↓",
          "rightx-": "Right stick ←", "rightx+": "Right stick →",
          "righty-": "Right stick ↑", "righty+": "Right stick ↓"}


def code_label(code, ps_style=False):
    kind, _, name = code.partition(":")
    if kind == "pad":
        if ps_style and name in _PS:
            return _PS[name]
        return _XBOX.get(name) or _STICK.get(name) or name
    if kind == "joy":
        t, rest = name[0], name[1:]
        if t == "b":
            return f"Button {int(rest) + 1}"
        if t == "a":
            n, d = rest[:-1], rest[-1]
            return f"Axis {n} " + {"+": "+", "-": "−", "~": "(trigger)"}[d]
        if t == "h":
            for d in ("up", "down", "left", "right"):
                if rest.endswith(d):
                    return f"Hat {rest[:-len(d)]} {d.title()}"
    return code


def codes_label(codes, ps_style, connected_kinds):
    if not codes:
        return "— not bound —"
    kinds = connected_kinds or {"pad"}
    shown = [c for c in codes if c.split(":")[0] in kinds] or \
            [c for c in codes if c.startswith("pad:")] or codes
    return " / ".join(code_label(c, ps_style) for c in shown)


def _resource_dir():
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")


def _set_icon(win):
    try:
        ico = os.path.join(_resource_dir(), "icon.ico")
        if os.path.exists(ico):
            win.iconbitmap(ico)
    except Exception:
        pass


def _scroll_tab(nb, title):
    outer = ttk.Frame(nb)
    nb.add(outer, text=title)
    canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0, background=T.PANEL)
    sb = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
    inner = ttk.Frame(canvas, padding=8)
    inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
    win = canvas.create_window((0, 0), window=inner, anchor="nw")
    canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
    canvas.configure(yscrollcommand=sb.set)
    canvas.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")

    def wheel(e):
        canvas.yview_scroll(int(-e.delta / 120), "units")
    canvas.bind("<Enter>", lambda e: canvas.bind_all("<MouseWheel>", wheel))
    canvas.bind("<Leave>", lambda e: canvas.unbind_all("<MouseWheel>"))
    return inner


# ============================================================ cursor overlays

class CursorOverlay:
    """A small always-on-top, click-through arrow in the player's colour.
    Only the window in front gets Windows' own mouse cursor, so in menus
    every player's cursor is drawn by us at the position the agent reports."""
    SIZE = 26
    KEY = "#ff00fe"

    def __init__(self, root, color, label):
        self.top = tk.Toplevel(root)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.top.configure(background=self.KEY)
        self.top.attributes("-transparentcolor", self.KEY)
        c = tk.Canvas(self.top, width=self.SIZE, height=self.SIZE, background=self.KEY,
                      highlightthickness=0, borderwidth=0)
        c.pack()
        c.create_polygon(1, 1, 1, 19, 6, 14, 10, 23, 13, 22, 9, 13, 16, 13,
                         fill=color, outline="#000000", width=2)
        c.create_text(20, 21, text=label, fill="#000000", font=(T.FONT[0], 7, "bold"))
        self.top.update_idletasks()
        try:
            winapi.make_click_through(int(self.top.wm_frame(), 16))
        except Exception:
            pass
        self.shown = False
        self.pos = None

    def show_at(self, x, y):
        pos = (int(x), int(y))
        if pos != self.pos:
            self.top.geometry(f"+{pos[0]}+{pos[1]}")
            self.pos = pos
        if not self.shown:
            self.top.deiconify()
            self.top.attributes("-topmost", True)
            self.shown = True

    def hide(self):
        if self.shown:
            self.top.withdraw()
            self.shown = False


# ============================================================ join hint

class JoinHint:
    """'P2: press A to join' in the corner of player 1's screen."""

    def __init__(self, root):
        self.top = tk.Toplevel(root)
        self.top.withdraw()
        self.top.overrideredirect(True)
        self.top.attributes("-topmost", True)
        self.top.attributes("-alpha", 0.85)
        self.frame = tk.Frame(self.top, background="#000000", padx=10, pady=6)
        self.frame.pack()
        self.labels = []
        self.top.update_idletasks()
        try:
            winapi.make_click_through(int(self.top.wm_frame(), 16))
        except Exception:
            pass
        self.shown = None

    def show(self, hwnd, players):
        rect = winapi.client_rect_on_screen(hwnd)
        if not rect:
            return self.hide()
        key = (tuple(players), rect)
        if key == self.shown:
            return
        for l in self.labels:
            l.destroy()
        self.labels = []
        for n in players:
            l = tk.Label(self.frame, text=f"P{n}: press A to join", background="#000000",
                         foreground=PLAYER_COLORS[n - 1], font=T.FONT_BIG)
            l.pack(anchor="e")
            self.labels.append(l)
        self.top.update_idletasks()
        w = self.top.winfo_reqwidth()
        self.top.geometry(f"+{rect[2] - w - 16}+{rect[1] + 16}")
        self.top.deiconify()
        self.top.attributes("-topmost", True)
        self.shown = key

    def hide(self):
        if self.shown:
            self.top.withdraw()
            self.shown = None


# ============================================================ controls editor

class ControlsWindow:
    """Edit a controls profile (same format and editor as MC Controller
    Mapper). Changes are saved straight away and used by every player who
    has that profile."""

    def __init__(self, main, name):
        self.main = main
        self.engine = main.engine
        self.profile = P.load_profile(name) or P.default_profile()
        self.binding = None
        self.bind_timeout = None
        self.save_after = None
        self.rows = {}
        self.ind_state = {}

        self.top = tk.Toplevel(main.root)
        self.top.title(f"Controls — {APP_TITLE}")
        _set_icon(self.top)
        k = main.k
        self.top.geometry(f"{int(860 * k)}x{int(720 * k)}")
        self.top.configure(background=T.BG)
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self._build()
        self._refresh_all_rows()
        self._tick()

    def _build(self):
        r = self.top
        prof = ttk.Frame(r, padding=(10, 8), style="Dark.TFrame")
        prof.pack(fill="x")
        ttk.Label(prof, text="Profile:", style="Dark.TLabel").pack(side="left")
        self.var_profile = tk.StringVar(value=self.profile["name"])
        self.cmb_profile = ttk.Combobox(prof, textvariable=self.var_profile,
                                        state="readonly", width=22)
        self.cmb_profile.pack(side="left", padx=6)
        self.cmb_profile.bind("<<ComboboxSelected>>", lambda e: self._switch_profile())
        for text, cmd in (("Save as new…", self._save_as), ("Rename…", self._rename),
                          ("Delete", self._delete), ("Reset", self._reset),
                          ("Open folder", self._open_folder)):
            ttk.Button(prof, text=text, command=cmd).pack(side="left", padx=2)
        self.lbl_saved = ttk.Label(prof, text="", style="DarkHint.TLabel")
        self.lbl_saved.pack(side="right")
        self._fill_profile_list()

        nb = ttk.Notebook(r)
        nb.pack(fill="both", expand=True, padx=10, pady=4)
        game_ids = [a for a in P.ACTION_IDS if P.ACTION_INFO[a]["layer"] != "menu"
                    and a not in P.STICK_ACTIONS]
        menu_ids = [a for a in P.ACTION_IDS if P.ACTION_INFO[a]["layer"] == "menu"
                    and a not in P.STICK_ACTIONS]
        f = _scroll_tab(nb, "Gameplay")
        self._header(f, "While playing. Click Bind, then press a button or move a stick or "
                        "trigger on any controller.")
        self._rows(f, game_ids)
        f = _scroll_tab(nb, "Menus & inventory")
        self._header(f, "While a menu, inventory or chat is open. The player's coloured "
                        "cursor follows the cursor stick (rows at the bottom).")
        self._rows(f, menu_ids)
        self._rows(f, list(P.CURSOR_ACTIONS), start_row=2 + len(menu_ids), camera=True)
        self._camera_tab(nb)

        bottom = ttk.Frame(r, padding=(10, 0, 10, 8), style="Dark.TFrame")
        bottom.pack(fill="x")
        self.lbl_msg = ttk.Label(bottom, text="", style="DarkHint.TLabel", foreground=T.YELLOW)
        self.lbl_msg.pack(side="left")
        ttk.Button(bottom, text="Close", command=self.close).pack(side="right")
        r.bind("<Escape>", lambda e: self._cancel_bind())

    def _header(self, f, text, sends=True):
        ttk.Label(f, text=text, wraplength=740, style="Hint.TLabel").grid(
            row=0, column=0, columnspan=6, sticky="w", pady=(0, 8))
        for c, t in enumerate(("Action", "Controller input", "", "", "", "Sends" if sends else "")):
            ttk.Label(f, text=t, style="Head.TLabel").grid(row=1, column=c, sticky="w", padx=3)
        f.columnconfigure(1, weight=1)

    def _rows(self, f, ids, start_row=2, camera=False):
        for i, aid in enumerate(ids):
            row = start_row + i
            info = P.ACTION_INFO[aid]
            text = info["label"] + ("  (both)" if info["layer"] == "both" and not camera else "")
            ttk.Label(f, text=text).grid(row=row, column=0, sticky="w", padx=3, pady=2)
            lbl = ttk.Label(f, text="", style="Binding.TLabel", width=28)
            lbl.grid(row=row, column=1, sticky="we", padx=3)
            ind = tk.Canvas(f, width=14, height=14, highlightthickness=0, background=T.PANEL)
            dot = ind.create_rectangle(2, 2, 12, 12, fill="#555555", outline="#000000")
            ind.grid(row=row, column=2, padx=2)
            bbind = ttk.Button(f, text="Bind", width=6, command=lambda a=aid: self._start_bind(a))
            bbind.grid(row=row, column=3, padx=2)
            ttk.Button(f, text="Clear", width=6, command=lambda a=aid: self._clear(a)).grid(
                row=row, column=4, padx=2)
            w = {"label": lbl, "ind": ind, "dot": dot, "bind": bbind}
            if not camera:
                var = tk.StringVar()
                cb = ttk.Combobox(f, textvariable=var, values=P.OUTPUT_CHOICES, width=18)
                cb.grid(row=row, column=5, sticky="w", padx=3)
                cb.bind("<<ComboboxSelected>>", lambda e, a=aid: self._output_changed(a))
                cb.bind("<Return>", lambda e, a=aid: self._output_changed(a))
                cb.bind("<FocusOut>", lambda e, a=aid: self._output_changed(a))
                w["out"], w["outvar"] = cb, var
            self.rows[aid] = w

    def _camera_tab(self, nb):
        f = _scroll_tab(nb, "Camera & sticks")
        self._header(f, "The look stick turns the camera while playing.", sends=False)
        self._rows(f, list(P.CAMERA_ACTIONS), camera=True)
        s = ttk.LabelFrame(f, text="Tuning", padding=8)
        s.grid(row=10, column=0, columnspan=6, sticky="we", pady=(12, 4))
        s.columnconfigure(1, weight=1)
        self.sliders = {}
        specs = [
            ("look_sensitivity", "Camera speed", 100, 3000, "{:.0f}"),
            ("cursor_speed", "Menu cursor speed", 100, 2500, "{:.0f}"),
            ("stick_deadzone", "Look / cursor stick deadzone", 0.0, 0.6, "{:.2f}"),
            ("response_curve", "Aim curve (1 = linear)", 1.0, 3.5, "{:.2f}"),
            ("move_threshold", "Walk stick threshold", 0.1, 0.9, "{:.2f}"),
            ("press_threshold", "Trigger press point", 0.1, 0.9, "{:.2f}"),
        ]
        for i, (key, label, lo, hi, fmt) in enumerate(specs):
            ttk.Label(s, text=label).grid(row=i, column=0, sticky="w", padx=(0, 8))
            var = tk.DoubleVar(value=self.profile["settings"][key])
            val = ttk.Label(s, width=6)
            sc = ttk.Scale(s, from_=lo, to=hi, variable=var,
                           command=lambda v, k=key, var=var, val=val, fmt=fmt:
                           self._slider(k, var, val, fmt))
            sc.grid(row=i, column=1, sticky="we", pady=3)
            val.grid(row=i, column=2, padx=6)
            val.configure(text=fmt.format(var.get()))
            self.sliders[key] = (var, val, fmt)
        self.var_invert = tk.BooleanVar(value=self.profile["settings"]["invert_y"])
        ttk.Checkbutton(s, text="Invert camera up/down", variable=self.var_invert,
                        command=lambda: self._setting("invert_y", self.var_invert.get())).grid(
            row=len(specs), column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.var_menu = tk.BooleanVar(value=self.profile["settings"]["menu_mode"])
        ttk.Checkbutton(s, text="Switch to menu controls when a menu is open",
                        variable=self.var_menu,
                        command=lambda: self._setting("menu_mode", self.var_menu.get())).grid(
            row=len(specs) + 1, column=0, columnspan=3, sticky="w")

    # ---- profile ops
    def _fill_profile_list(self):
        self.cmb_profile["values"] = P.list_profiles()
        self.var_profile.set(self.profile["name"])

    def _apply_profile(self, prof, save=True):
        self.profile = P.normalise(prof)
        if save:
            P.save_profile(self.profile)
        self._fill_profile_list()
        for key, (var, val, fmt) in self.sliders.items():
            var.set(self.profile["settings"][key])
            val.configure(text=fmt.format(var.get()))
        self.var_invert.set(self.profile["settings"]["invert_y"])
        self.var_menu.set(self.profile["settings"]["menu_mode"])
        self._refresh_all_rows()
        self.main.profiles_changed()

    def _switch_profile(self):
        p = P.load_profile(self.var_profile.get())
        if p:
            self._apply_profile(p, save=False)

    def _ask_name(self, title, initial=""):
        name = simpledialog.askstring(title, "Profile name:", initialvalue=initial, parent=self.top)
        if not name or not name.strip():
            return None
        name = name.strip()
        if os.path.exists(P.profile_path(name)) and \
                not messagebox.askyesno(APP_TITLE, f"'{name}' already exists. Overwrite it?",
                                        parent=self.top):
            return None
        return name

    def _save_as(self):
        name = self._ask_name("Save profile as", self.profile["name"] + " copy")
        if name:
            p = copy.deepcopy(self.profile)
            p["name"] = name
            self._apply_profile(p)

    def _rename(self):
        old = self.profile["name"]
        name = self._ask_name("Rename profile", old)
        if name and name != old:
            p = copy.deepcopy(self.profile)
            p["name"] = name
            P.delete_profile(old)
            self.main.profile_renamed(old, name)
            self._apply_profile(p)

    def _delete(self):
        names = P.list_profiles()
        if len(names) <= 1:
            messagebox.showinfo(APP_TITLE, "You can't delete the only profile.", parent=self.top)
            return
        name = self.profile["name"]
        if messagebox.askyesno(APP_TITLE, f"Delete profile '{name}'?", parent=self.top):
            P.delete_profile(name)
            rest = [n for n in P.list_profiles() if n != name]
            self.main.profile_renamed(name, rest[0])
            self._apply_profile(P.load_profile(rest[0]), save=False)

    def _reset(self):
        if messagebox.askyesno(APP_TITLE, f"Reset '{self.profile['name']}' to the default bindings?",
                               parent=self.top):
            p = P.default_profile()
            p["name"] = self.profile["name"]
            self._apply_profile(p)

    def _open_folder(self):
        os.makedirs(P.PROFILE_DIR, exist_ok=True)
        os.startfile(P.PROFILE_DIR)

    def _changed(self):
        if self.save_after:
            self.top.after_cancel(self.save_after)
        self.save_after = self.top.after(300, self._save_now)
        self.lbl_saved.configure(text="saving…")

    def _save_now(self):
        self.save_after = None
        try:
            P.save_profile(self.profile)
            self.lbl_saved.configure(text="✓ saved")
            self.main.profiles_changed()
        except Exception as e:
            self.lbl_saved.configure(text=f"save failed: {e}")

    # ---- bindings
    def _refresh_all_rows(self):
        for aid in self.rows:
            self._refresh_row(aid)

    def _refresh_row(self, aid):
        w = self.rows[aid]
        b = self.profile["bindings"][aid]
        if self.binding == aid:
            w["label"].configure(text="Press a button or move a stick…  (Esc = cancel)",
                                 style="Waiting.TLabel")
            w["bind"].configure(text="…")
        else:
            w["label"].configure(text=codes_label(b["codes"], self.main.ps_style, self.main.kinds),
                                 style="Binding.TLabel")
            w["bind"].configure(text="Bind")
        if "outvar" in w and self.top.focus_get() is not w["out"]:
            w["outvar"].set(b["output"])

    def _start_bind(self, aid):
        if self.binding:
            self._cancel_bind()
        if not self.main.kinds:
            self._msg("No controller detected — plug one in (or turn it on) first.")
        self.binding = aid
        self.engine.start_capture()
        self._refresh_row(aid)
        self.bind_timeout = self.top.after(10000, self._cancel_bind)

    def _cancel_bind(self):
        if not self.binding:
            return
        aid, self.binding = self.binding, None
        self.engine.cancel_capture()
        if self.bind_timeout:
            self.top.after_cancel(self.bind_timeout)
            self.bind_timeout = None
        self._refresh_row(aid)

    def captured(self, code):
        aid = self.binding
        if not aid:
            return
        self.binding = None
        if self.bind_timeout:
            self.top.after_cancel(self.bind_timeout)
            self.bind_timeout = None
        kind = code.split(":")[0]
        codes = [c for c in self.profile["bindings"][aid]["codes"] if c.split(":")[0] != kind]
        self.profile["bindings"][aid]["codes"] = [code] + codes
        self._refresh_row(aid)
        self._changed()
        lay = P.ACTION_INFO[aid]["layer"]
        clash = [P.ACTION_INFO[o]["label"] for o in P.ACTION_IDS if o != aid
                 and code in self.profile["bindings"][o]["codes"]
                 and (lay == "both" or P.ACTION_INFO[o]["layer"] in (lay, "both"))]
        label = code_label(code, self.main.ps_style)
        extra = f" Heads-up: it's also used for: {', '.join(clash)}." if clash else ""
        self._msg(f"{label} bound to '{P.ACTION_INFO[aid]['label']}'.{extra}")

    def _clear(self, aid):
        self.profile["bindings"][aid]["codes"] = []
        self._refresh_row(aid)
        self._changed()

    def _output_changed(self, aid):
        w = self.rows[aid]
        text = w["outvar"].get().strip()
        if text == self.profile["bindings"][aid]["output"]:
            return
        if P.parse_output(text) is None:
            self._msg(f"'{text}' isn't a key I know. Try e.g. G, LShift, Mouse Left, Wheel Up, "
                      f"or a combo like LCtrl + Q.")
            w["outvar"].set(self.profile["bindings"][aid]["output"])
            return
        self.profile["bindings"][aid]["output"] = text or "None"
        self._changed()

    def _slider(self, key, var, val, fmt):
        v = float(var.get())
        val.configure(text=fmt.format(v))
        self._setting(key, v)

    def _setting(self, key, value):
        if self.profile["settings"].get(key) != value:
            self.profile["settings"][key] = value
            self._changed()

    def _msg(self, text):
        self.lbl_msg.configure(text=text)

    def _tick(self):
        if not self.top.winfo_exists():
            return
        values = {}
        for v in self.engine.snapshot()["values"].values():
            for k, x in v.items():
                values[k] = max(values.get(k, 0.0), x)
        b = self.profile["bindings"]
        for aid, w in self.rows.items():
            on = max((values.get(c, 0.0) for c in b[aid]["codes"]), default=0.0) >= 0.5
            if self.ind_state.get(aid) != on:
                self.ind_state[aid] = on
                w["ind"].itemconfigure(w["dot"], fill=T.GREEN if on else "#555555")
        self.top.after(50, self._tick)

    def show(self):
        self.top.deiconify()
        self.top.lift()
        self.top.focus_force()

    def close(self):
        self._cancel_bind()
        if self.save_after:
            self.top.after_cancel(self.save_after)
            self._save_now()
        self.top.destroy()
        self.main.controls = None


# ============================================================== main window

class MainWindow:
    def __init__(self, engine, single_instance):
        self.engine = engine
        self.session = Session()
        self.ui_queue = queue.Queue()
        self.app = P.load_app_settings()
        a = self.app
        a.setdefault("count", 2)
        a.setdefault("layout2", "Top and bottom")
        a.setdefault("tile", True)
        a.setdefault("mute_others", True)
        a.setdefault("memory_mb", 2048)
        players = a.get("players") or []
        while len(players) < 4:
            n = len(players) + 1
            players.append({"name": f"Player{n}", "device": AUTO, "profile": "Default"})
        for p in players:
            p.setdefault("skin", "")            # "" = the game's default skin
            p.setdefault("skin_model", "wide")  # wide (classic arms) or slim
        a["players"] = players[:4]

        P.ensure_default_profile()
        self.profiles = {}
        self.devices = []          # [(id, name, kind)]
        self.kinds = set()
        self.ps_style = False
        self.controls = None
        self.joined = set()        # players 2-4 who pressed A to join player 1's world
        self.join_prev = {}        # player -> join button held last tick
        self.next_join_retry = 0.0
        self.starting = []         # players still to start (staggered)
        self.closing_until = None

        self.root = tk.Tk()
        self.root.title(APP_TITLE)
        _set_icon(self.root)
        self.k = self.root.winfo_fpixels("1i") / 96.0
        k = self.k
        self.root.geometry(f"{int(900 * k)}x{int(640 * k)}+{int(60 * k)}+{int(30 * k)}")
        self.root.minsize(int(800 * k), int(560 * k))
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        T.apply(self.root)
        self._build()
        self.overlays = {n: CursorOverlay(self.root, PLAYER_COLORS[n - 1], str(n))
                         for n in range(1, 5)}
        # One taskbar button for everything: the games' own buttons are
        # hidden, and activating this window (its taskbar button) brings the
        # games to the front; doing it again while playing hides them.
        self.join_hint = JoinHint(self.root)
        self.last_fg = None
        self._switching = False
        self.root.bind("<Activate>", self._activated)
        self.root.bind("<Unmap>", self._minimized)
        self.profiles_changed()
        self.root.after(50, self._tick)
        self.root.after(1000, self._session_tick)

    # ---------------------------------------------------------------- build
    def _banner(self, r):
        self._title_img = T.pixel_text("SPLITSCREEN", scale=3)
        self._sub_img = T.pixel_text("for Java Edition - up to 4 players, no mods", scale=2,
                                     color=T.GRAY, shadow="#2a2a2a", base_px=8)
        h = self._title_img.height() + self._sub_img.height() + 26
        c = tk.Canvas(r, height=h, highlightthickness=0, borderwidth=0, background=T.BG)
        c.pack(fill="x")

        def redraw(e=None):
            w = max(200, c.winfo_width())
            self._dirt_img = T.dirt_banner(w, h)
            c.delete("all")
            c.create_image(0, 0, image=self._dirt_img, anchor="nw")
            c.create_image(w // 2, 10, image=self._title_img, anchor="n")
            c.create_image(w // 2, 14 + self._title_img.height(), image=self._sub_img, anchor="n")
            c.create_line(0, h - 1, w, h - 1, fill="#000000", width=2)
        c.bind("<Configure>", redraw)

    def _build(self):
        r = self.root
        self._banner(r)
        a = self.app
        body = ttk.Frame(r, padding=(10, 8), style="Dark.TFrame")
        body.pack(fill="both", expand=True)

        g = ttk.LabelFrame(body, text="Game", padding=8)
        g.pack(fill="x")
        ttk.Label(g, text="Minecraft version:").grid(row=0, column=0, sticky="w")
        self.var_version = tk.StringVar()
        self.cmb_version = ttk.Combobox(g, textvariable=self.var_version, state="readonly", width=24)
        self.cmb_version.grid(row=0, column=1, sticky="w", padx=6)
        self.cmb_version.bind("<<ComboboxSelected>>", lambda e: self._save_settings())
        ttk.Button(g, text="Refresh", command=self._fill_versions).grid(row=0, column=2, sticky="w")
        ttk.Label(g, text="Memory per player (MB):").grid(row=0, column=3, sticky="e", padx=(18, 4))
        self.var_mem = tk.StringVar(value=str(a["memory_mb"]))
        cm = ttk.Combobox(g, textvariable=self.var_mem, values=MEMORY_CHOICES, state="readonly", width=6)
        cm.grid(row=0, column=4, sticky="w")
        cm.bind("<<ComboboxSelected>>", lambda e: self._save_settings())

        ttk.Label(g, text="Two players:").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.var_layout = tk.StringVar(value=a["layout2"])
        cl = ttk.Combobox(g, textvariable=self.var_layout, values=list(LAYOUTS),
                          state="readonly", width=24)
        cl.grid(row=1, column=1, sticky="w", padx=6, pady=(6, 0))
        cl.bind("<<ComboboxSelected>>", lambda e: self._layout_changed())
        self.var_tile = tk.BooleanVar(value=a["tile"])
        ttk.Checkbutton(g, text="Split the screen between the game windows", variable=self.var_tile,
                        command=self._layout_changed).grid(row=1, column=2, columnspan=3,
                                                           sticky="w", padx=(12, 0), pady=(6, 0))
        self.var_mute = tk.BooleanVar(value=a["mute_others"])
        ttk.Checkbutton(g, text="Sound from player 1's game only", variable=self.var_mute,
                        command=self._save_settings).grid(row=2, column=2, columnspan=3,
                                                          sticky="w", padx=(12, 0))
        self._fill_versions()

        pf = ttk.LabelFrame(body, text="Players", padding=8)
        pf.pack(fill="x", pady=(8, 0))
        top = ttk.Frame(pf)
        top.grid(row=0, column=0, columnspan=7, sticky="w", pady=(0, 6))
        ttk.Label(top, text="How many:").pack(side="left")
        self.var_count = tk.IntVar(value=a["count"])
        for n in range(1, 5):
            ttk.Radiobutton(top, text=str(n), value=n, variable=self.var_count,
                            command=self._count_changed).pack(side="left", padx=4)
        for c, t in enumerate(("", "Name", "Skin", "Controller", "Controls", "", "Status")):
            ttk.Label(pf, text=t, style="Head.TLabel").grid(row=1, column=c, sticky="w", padx=3)
        self.prow = {}
        for n in range(1, 5):
            p = a["players"][n - 1]
            row = n + 1
            sw = tk.Canvas(pf, width=26, height=18, highlightthickness=0, background=T.PANEL)
            sw.create_rectangle(1, 1, 25, 17, fill=PLAYER_COLORS[n - 1], outline="#000000")
            sw.create_text(13, 9, text=f"P{n}", font=T.FONT_BOLD)
            sw.grid(row=row, column=0, padx=3, pady=2)
            vname = tk.StringVar(value=p["name"])
            en = ttk.Entry(pf, textvariable=vname, width=16)
            en.grid(row=row, column=1, sticky="w", padx=3)
            en.bind("<FocusOut>", lambda e: (self._save_settings(), self._send_skins()))
            bs = ttk.Button(pf, text="Default", width=9, compound="left",
                            command=lambda n=n: self._skin_menu(n))
            bs.grid(row=row, column=2, sticky="w", padx=3)
            vdev = tk.StringVar()
            cd = ttk.Combobox(pf, textvariable=vdev, state="readonly", width=30)
            cd.grid(row=row, column=3, sticky="w", padx=3)
            cd.bind("<<ComboboxSelected>>", lambda e, n=n: self._device_picked(n))
            vprof = tk.StringVar(value=p["profile"])
            cp = ttk.Combobox(pf, textvariable=vprof, state="readonly", width=16)
            cp.grid(row=row, column=4, sticky="w", padx=3)
            cp.bind("<<ComboboxSelected>>", lambda e: self.profiles_changed())
            be = ttk.Button(pf, text="Edit…", width=6, command=lambda n=n: self._edit_controls(n))
            be.grid(row=row, column=5, padx=3)
            st = ttk.Label(pf, text="", width=26)
            st.grid(row=row, column=6, sticky="w", padx=3)
            self.prow[n] = {"name": vname, "dev": vdev, "prof": vprof,
                            "widgets": (en, bs, cd, cp, be), "status": st, "devcmb": cd,
                            "profcmb": cp, "skinbtn": bs}
            self._show_skin(n)
        pf.columnconfigure(6, weight=1)

        btns = ttk.Frame(body, style="Dark.TFrame")
        btns.pack(fill="x", pady=(10, 0))
        self.btn_play = ttk.Button(btns, text="▶  Play", command=self.play)
        self.btn_play.pack(side="left")
        self.btn_close = ttk.Button(btns, text="Close all games", command=self.close_games)
        self.btn_close.pack(side="left", padx=8)
        self.var_enabled = tk.BooleanVar(value=True)
        ttk.Checkbutton(btns, text="Send controller input to the games", variable=self.var_enabled,
                        style="Dark.TCheckbutton",
                        command=lambda: self.engine.set_enabled(self.var_enabled.get())).pack(
            side="right")

        self.lbl_msg = ttk.Label(body, text="", style="Big.TLabel", foreground=T.YELLOW,
                                 wraplength=int(860 * self.k), justify="left")
        self.lbl_msg.pack(fill="x", pady=(10, 0))
        self.lbl_help = ttk.Label(body, style="DarkHint.TLabel", wraplength=int(860 * self.k),
                                  justify="left", text=(
            "How to play together: press Play. Player 1's game opens; the others load in the "
            "background. Once player 1 is in a world, the others press A (or Start) on their "
            "controller to join it, and the screen splits.\n"
            "Each player has their own game folder (worlds, settings) in "
            f"{mclaunch.INSTANCES_DIR}. Players join with offline names, so this is for LAN play, "
            "not online servers. A version must have been played once in the Minecraft Launcher."))
        self.lbl_help.pack(fill="x", pady=(8, 0))
        self._count_changed(save=False)

    # ---------------------------------------------------------------- settings
    def _fill_versions(self):
        vers = mclaunch.list_versions()
        ids = [v[0] for v in vers]
        self.cmb_version["values"] = ids
        cur = self.app.get("version")
        if cur in ids:
            self.var_version.set(cur)
        elif ids:
            rel = [v[0] for v in vers if v[1] == "release"]
            self.var_version.set((rel or ids)[0])
        else:
            self.var_version.set("")
            self._msg("No installed Minecraft versions found in "
                      f"{mclaunch.MC_DIR}. Play once in the Minecraft Launcher first.")

    def _save_settings(self):
        a = self.app
        a["version"] = self.var_version.get()
        a["count"] = int(self.var_count.get())
        a["layout2"] = self.var_layout.get()
        a["tile"] = bool(self.var_tile.get())
        a["mute_others"] = bool(self.var_mute.get())
        try:
            a["memory_mb"] = int(self.var_mem.get())
        except ValueError:
            pass
        for n, w in self.prow.items():
            p = a["players"][n - 1]
            p["name"] = w["name"].get().strip()
            p["profile"] = w["prof"].get()
        P.save_app_settings(a)

    def _count_changed(self, save=True):
        cnt = int(self.var_count.get())
        for n, w in self.prow.items():
            for wid in w["widgets"]:
                wid.state(["!disabled"] if n <= cnt else ["disabled"])
            if n > cnt:
                w["devcmb"].state(["disabled"])
                w["profcmb"].state(["disabled"])
            else:
                w["devcmb"].state(["!disabled", "readonly"])
                w["profcmb"].state(["!disabled", "readonly"])
        if save:
            self._save_settings()
            self._layout_changed()
            self._push_players()

    def _layout_changed(self):
        self._save_settings()
        self.session.tile = bool(self.var_tile.get())
        self.session.set_layout(self._rects())

    def _on_screen(self):
        """Players shown: player 1, plus whoever has joined their world."""
        return [1] + sorted(self.joined)

    def _rects(self, players=None):
        """player -> screen rect (None when not splitting the screen)."""
        players = players or self._on_screen()
        if not self.var_tile.get():
            return {n: None for n in players}
        area = winapi.monitor_rect(work_area=True)   # keep the taskbar visible
        rects = tile_rects(len(players), area, LAYOUTS.get(self.var_layout.get(), "rows"))
        return dict(zip(players, rects))

    def _relayout(self):
        self.session.set_layout(self._rects())
        for n in range(2, 5):
            self.engine.set_allowed(n, n in self.joined)

    # ---------------------------------------------------------------- devices
    def _device_label(self, did):
        if did == AUTO:
            return DEV_AUTO
        if did == NONE:
            return DEV_NONE
        for i, name, kind in self.devices:
            if i == did:
                return self._dev_display(i, name)
        return "(not connected) " + did

    def _dev_display(self, did, name):
        same = [d for d in self.devices if d[1] == name]
        if len(same) > 1:
            return f"{name} #{[d[0] for d in same].index(did) + 1}"
        return name

    def _devices_changed(self, devs):
        self.devices = devs
        names = [n for _, n, _ in devs]
        self.kinds = {k for _, _, k in devs}
        low = " ".join(names).lower()
        self.ps_style = any(s in low for s in ("ps4", "ps5", "dualsense", "dualshock",
                                               "playstation", "wireless controller"))
        values = [DEV_AUTO, DEV_NONE] + [self._dev_display(i, n) for i, n, _ in devs]
        for n, w in self.prow.items():
            w["devcmb"]["values"] = values
            w["dev"].set(self._device_label(self.app["players"][n - 1]["device"]))
        self._push_players()
        if self.controls:
            self.controls._refresh_all_rows()

    def _device_picked(self, n):
        label = self.prow[n]["dev"].get()
        did = AUTO if label == DEV_AUTO else NONE if label == DEV_NONE else None
        if did is None:
            for i, name, _ in self.devices:
                if self._dev_display(i, name) == label:
                    did = i
        if did is None:
            return
        # a controller belongs to one player: take it away from anyone else
        for m, p in enumerate(self.app["players"], 1):
            if m != n and p["device"] == did and did not in (AUTO, NONE):
                p["device"] = AUTO
                self.prow[m]["dev"].set(DEV_AUTO)
        self.app["players"][n - 1]["device"] = did
        self._save_settings()
        self._push_players()

    def resolved_devices(self):
        """player -> device id ("" = none) for the players in use. 'Auto'
        players get the connected controllers nobody picked, in order."""
        cnt = int(self.var_count.get())
        ids = [d[0] for d in self.devices]
        chosen = {p["device"] for p in self.app["players"][:cnt]}
        free = [i for i in ids if i not in chosen]
        out = {}
        for n in range(1, 5):
            want = self.app["players"][n - 1]["device"]
            if n > cnt:
                out[n] = NONE
            elif want == AUTO:
                out[n] = free.pop(0) if free else NONE
            else:
                out[n] = want if want in ids else NONE
        return out

    # ---------------------------------------------------------------- profiles
    def profiles_changed(self):
        self._save_settings()
        names = P.list_profiles()
        self.profiles = {}
        for n, w in self.prow.items():
            w["profcmb"]["values"] = names
            if w["prof"].get() not in names:
                w["prof"].set(names[0] if names else "Default")
        self._save_settings()
        self._push_players()

    def profile_renamed(self, old, new):
        for n, w in self.prow.items():
            if w["prof"].get() == old:
                w["prof"].set(new)
        self._save_settings()

    def _profile(self, name):
        if name not in self.profiles:
            self.profiles[name] = P.load_profile(name) or P.default_profile()
        return self.profiles[name]

    def _push_players(self):
        devs = self.resolved_devices()
        for n in range(1, 5):
            prof = self._profile(self.prow[n]["prof"].get())
            self.engine.set_player(n, devs[n], copy.deepcopy(prof))

    # ---------------------------------------------------------------- skins
    def _skin_menu(self, n):
        p = self.app["players"][n - 1]
        m = tk.Menu(self.root, tearoff=False)
        m.add_command(label="Choose skin picture (PNG)…", command=lambda: self._pick_skin(n))
        m.add_separator()
        model = tk.StringVar(value=p["skin_model"])
        m.add_radiobutton(label="Classic arms (Steve)", value="wide", variable=model,
                          command=lambda: self._set_skin_model(n, "wide"),
                          state="normal" if p["skin"] else "disabled")
        m.add_radiobutton(label="Slim arms (Alex)", value="slim", variable=model,
                          command=lambda: self._set_skin_model(n, "slim"),
                          state="normal" if p["skin"] else "disabled")
        m.add_separator()
        m.add_command(label="Use the default skin", command=lambda: self._set_skin(n, ""),
                      state="normal" if p["skin"] else "disabled")
        b = self.prow[n]["skinbtn"]
        m.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height())

    def _pick_skin(self, n):
        src = filedialog.askopenfilename(parent=self.root, title=f"Skin for player {n}",
                                         filetypes=[("Minecraft skin", "*.png"), ("All files", "*.*")])
        if not src:
            return
        try:
            path = SK.import_skin(src, n)
        except SK.SkinError as e:
            messagebox.showerror(APP_TITLE, str(e), parent=self.root)
            return
        self.app["players"][n - 1]["skin_model"] = "slim" if SK.looks_slim(path) else "wide"
        self._set_skin(n, path)

    def _set_skin_model(self, n, model):
        self.app["players"][n - 1]["skin_model"] = model
        self._set_skin(n, self.app["players"][n - 1]["skin"])

    def _set_skin(self, n, path):
        self.app["players"][n - 1]["skin"] = path
        self._save_settings()
        self._show_skin(n)
        self._send_skins()

    def _show_skin(self, n):
        p = self.app["players"][n - 1]
        b = self.prow[n]["skinbtn"]
        img = SK.face(p["skin"]) if p["skin"] and os.path.exists(p["skin"]) else None
        if img:
            from PIL import ImageTk
            ph = ImageTk.PhotoImage(img)
            self.prow[n]["skinimg"] = ph       # keep a reference
            b.configure(image=ph, text=" Slim" if p["skin_model"] == "slim" else " Classic")
        else:
            self.prow[n]["skinimg"] = None
            b.configure(image="", text="Default")

    def _send_skins(self):
        """Every game copy learns every player's skin (so player 2 sees player
        1's skin too). No picked skin = the game's own default."""
        lines = []
        for n in range(1, 5):
            p = self.app["players"][n - 1]
            name = self.prow[n]["name"].get().strip()
            if not name:
                continue
            if p["skin"] and os.path.exists(p["skin"]):
                lines.append(f"SKIN {p['skin_model']} {name} {p['skin']}\n")
            else:
                lines.append(f"SKIN default {name}\n")
        for n in range(1, 5):
            conn = self.engine.server.conn(n)
            if conn:
                conn.send("".join(lines))

    def _edit_controls(self, n):
        name = self.prow[n]["prof"].get()
        if self.controls:
            self.controls.close()
        self.controls = ControlsWindow(self, name)

    # ---------------------------------------------------------------- play
    def play(self):
        self._save_settings()
        version = self.var_version.get()
        if not version:
            messagebox.showerror(APP_TITLE, "Pick a Minecraft version first.", parent=self.root)
            return
        cnt = int(self.var_count.get())
        names = [self.prow[n]["name"].get().strip() for n in range(1, cnt + 1)]
        for n, nm in enumerate(names, 1):
            if not NAME_RE.match(nm):
                messagebox.showerror(APP_TITLE, f"Player {n}'s name '{nm}' won't work: use 3-16 "
                                     "letters, digits or _.", parent=self.root)
                return
        if len({nm.lower() for nm in names}) != len(names):
            messagebox.showerror(APP_TITLE, "Every player needs a different name.", parent=self.root)
            return
        if winapi.mapper_running() and not os.environ.get("MCSPLIT_FAKE_PADS") and \
                not messagebox.askyesno(
                APP_TITLE, "MC Controller Mapper is running. It would also send controller input "
                "to whichever game window is focused, so that player would get every button "
                "twice.\n\nQuit it first (tray icon → Quit). Start anyway?", parent=self.root):
            return
        todo = [n for n in range(1, cnt + 1) if not self.session.running(n)]
        if not todo:
            self._msg("Everyone's game is already running.")
            return
        mem = int(self.app["memory_mb"])
        if cnt * (mem + 900) > 11000:
            self._msg(f"Heads-up: {cnt} games × {mem} MB is a lot of memory; if the PC struggles, "
                      "pick less memory per player.")
        self.session.tile = bool(self.var_tile.get())
        self.joined = set()
        self._relayout()
        self.starting = todo
        self._start_next()

    def _start_next(self):
        """Start one copy every few seconds: starting all at once makes them
        all load slower."""
        if not self.starting:
            return
        n = self.starting.pop(0)
        try:
            self.session.start(n, self.var_version.get(), self.prow[n]["name"].get().strip(),
                               self.engine.agent_args(n), self._start_size(n),
                               int(self.app["memory_mb"]),
                               mute=bool(self.var_mute.get()) and n > 1)
            self._msg(f"Starting Minecraft for player {n}…")
        except mclaunch.LaunchError as e:
            self.starting = []
            messagebox.showerror(APP_TITLE, f"Couldn't start Minecraft:\n\n{e}", parent=self.root)
            return
        except OSError as e:
            self.starting = []
            messagebox.showerror(APP_TITLE, f"Couldn't start Java:\n\n{e}", parent=self.root)
            return
        if self.starting:
            self.root.after(4000, self._start_next)

    def _start_size(self, n):
        """Window size to start with: full screen for player 1 (who plays alone
        until their world is open), a split-screen part for the others."""
        if not self.var_tile.get():
            return None
        if n == 1:
            return self._rects([1])[1]
        return self._rects([1, n])[n]

    def close_games(self):
        if not self.session.any_running():
            return
        self.starting = []
        self.session.close_all()
        self.closing_until = self.root.after(25000, self.session.kill_leftovers)
        self._msg("Closing the games (each one saves first)…")

    # ---------------------------------------------------------------- periodic
    def _msg(self, text):
        if hasattr(self, "lbl_msg"):
            self.lbl_msg.configure(text=text)
        else:
            self.root.after(100, lambda: self._msg(text))

    def _session_tick(self):
        for n in self.session.tick():
            self._msg(f"Player {n}'s game closed.")
        self.root.after(1000, self._session_tick)

    def _tick(self):
        while True:
            try:
                ev, arg = self.engine.events.get_nowait()
            except queue.Empty:
                break
            if ev == "captured":
                if self.controls:
                    self.controls.captured(arg)
            elif ev == "devices":
                self._devices_changed(arg)
            elif ev == "agent":        # a game copy (re)connected: tell it everyone's skin
                self._send_skins()
            elif ev == "show":
                self.root.deiconify()
                self.root.lift()
            elif ev == "error":
                messagebox.showerror(APP_TITLE, f"The input engine stopped:\n{arg}", parent=self.root)

        snap = self.engine.snapshot()
        devs = self.resolved_devices()
        cnt = int(self.var_count.get())
        for n, w in self.prow.items():
            ps = snap["players"].get(n) or {}
            st = ps.get("state")
            values = snap["values"].get(devs.get(n), {})
            pressing = any(v >= 0.5 for v in values.values())
            if n > cnt:
                text = ""
            elif self.session.running(n):
                if not ps.get("connected"):
                    text = "Starting…"
                elif st and st["in_world"]:
                    text = "Playing" if st["grabbed"] else "In a menu"
                else:
                    text = "In the main menu"
                if not devs.get(n):
                    text += " (no controller)"
            else:
                text = "Ready" if devs.get(n) else "Ready (no controller)"
            if pressing and n <= cnt:
                text = "● " + text
            w["status"].configure(text=text)
            self._update_overlay(n, ps, devs.get(n))
        self._joining(snap, devs, cnt)
        running = self.session.any_running()
        self.btn_close.state(["!disabled"] if running else ["disabled"])
        if not running:
            self.session.hidden = False
        fg = winapi.foreground_window()
        if fg and winapi.window_pid(fg) != os.getpid():
            self.last_fg = fg
        elif fg:
            self.last_fg = "app"
        self.root.after(30, self._tick)

    def _minimized(self, e):
        """Clicking the taskbar button while this window is in front
        minimizes it; with the games hidden, show them instead."""
        if e.widget is self.root and self.session.hidden and self.session.any_running():
            self.root.after(10, self._unminimize_to_games)

    def _unminimize_to_games(self):
        if self.root.state() == "iconic":
            self._switching = True
            self.root.deiconify()
            self.session.show_all()
            self.root.after(400, lambda: setattr(self, "_switching", False))

    def _joining(self, snap, devs, cnt):
        """Player 1 plays alone until they're in a world (which the agent
        opens to LAN by itself). Then the others press A or Start to join:
        their game connects to player 1's world and the screen splits."""
        import time
        p1 = (snap["players"].get(1) or {})
        st = p1.get("state") or {}
        port = st.get("lan_port", 0) if p1.get("connected") and st.get("in_world") else 0
        if not port or not self.session.running(1):
            if self.joined:
                self.joined = set()
                self._relayout()
                self._msg("Player 1 left their world: back to one screen.")
            self.join_hint.hide()
            return
        waiting = []
        for n in range(2, cnt + 1):
            if n in self.joined or not self.session.running(n):
                continue
            pn = snap["players"].get(n) or {}
            values = snap["values"].get(devs.get(n), {})
            held = max(values.get("pad:a", 0), values.get("pad:start", 0),
                       values.get("joy:b0", 0), values.get("joy:b1", 0), values.get("joy:b9", 0)) >= 0.5
            was = self.join_prev.get(n, True)
            self.join_prev[n] = held
            if not pn.get("connected") or not devs.get(n):
                continue
            if held and not was:
                self.joined.add(n)
                self._relayout()
                self._msg(f"Player {n} is joining…")
                self.next_join_retry = 0.0
            else:
                waiting.append(n)
        # (re)send the join to everyone who joined but isn't in the world yet;
        # the agent ignores it while already connecting or playing
        now = time.monotonic()
        if now >= self.next_join_retry:
            self.next_join_retry = now + 3.0
            for n in self.joined:
                conn = self.engine.server.conn(n)
                pst = (snap["players"].get(n) or {}).get("state") or {}
                if conn and not pst.get("in_world"):
                    conn.send(f"J 127.0.0.1 {port}\n")
        hwnd = self.session.hwnd(1)
        if waiting and hwnd and winapi.is_visible(hwnd):
            self.join_hint.show(hwnd, waiting)
        else:
            self.join_hint.hide()

    def _activated(self, e):
        if e.widget is not self.root or self._switching or not self.session.any_running():
            return
        prev = self.last_fg
        if prev == "app":          # e.g. a dialog of ours closed: stay here
            return
        self._switching = True
        if not self.session.hidden and prev in self.session.hwnds():
            self.session.hide_all()        # clicked the button while playing
            self._msg("Games hidden. Click the taskbar button again to go back to them.")
        else:
            self.session.show_all()
        for ov in self.overlays.values():
            ov.hide()
        self.root.after(400, lambda: setattr(self, "_switching", False))

    def _update_overlay(self, n, ps, device):
        ov = self.overlays[n]
        st = ps.get("state")
        hwnd = self.session.hwnd(n)
        if not (device and ps.get("connected") and st and not st["grabbed"] and st["w"] > 0
                and hwnd and winapi.is_visible(hwnd) and self.var_enabled.get()):
            ov.hide()
            return
        rect = winapi.client_rect_on_screen(hwnd)
        if not rect or rect[2] <= rect[0]:
            ov.hide()
            return
        sx = (rect[2] - rect[0]) / st["w"]
        sy = (rect[3] - rect[1]) / st["h"]
        ov.show_at(rect[0] + st["cx"] * sx, rect[1] + st["cy"] * sy)

    # ---------------------------------------------------------------- quit
    def quit(self):
        if self.session.any_running():
            ans = messagebox.askyesnocancel(
                APP_TITLE, "The games are still running. Close them too?\n\n"
                "(If you keep them open, controllers stop working in them.)", parent=self.root)
            if ans is None:
                return
            if ans:
                self.session.close_all()
        self._save_settings()
        self.engine.stop()
        self.root.after(100, self.root.destroy)

    def run(self):
        self.root.mainloop()
