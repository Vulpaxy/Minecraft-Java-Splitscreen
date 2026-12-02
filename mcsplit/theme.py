"""Blocky look for the mapper window: inventory-grey panels, slot-style
boxes, bevelled grey buttons, black text fields, a pixel-art dirt banner
and chunky pixel headings. All the art is drawn here in code; no game
assets or fonts are used."""

import random
import tkinter as tk
from tkinter import ttk

# palette
BG = "#1d1d1d"           # window background (dark)
PANEL = "#c6c6c6"        # inventory grey
PANEL_TEXT = "#3f3f3f"
SLOT = "#8b8b8b"         # item slot
SLOT_DARK = "#373737"
SLOT_LIGHT = "#ffffff"
BTN = "#6f6f6f"
BTN_HOVER = "#7e88bf"    # bluish hover highlight
BTN_LIGHT = "#aaaaaa"
BTN_DARK = "#3c3c3c"
TEXT = "#ffffff"
TEXT_HOVER = "#ffffa0"
YELLOW = "#ffff55"
GREEN = "#55ff55"
RED = "#ff5555"
GRAY = "#aaaaaa"
FIELD = "#000000"

import sys as _sys
_MONO = {"win32": "Consolas", "darwin": "Menlo"}.get(_sys.platform, "DejaVu Sans Mono")
_SIZE = 12 if _sys.platform == "darwin" else 10   # Tk on macOS draws fonts smaller
FONT = (_MONO, _SIZE)
FONT_BOLD = (_MONO, _SIZE, "bold")
FONT_BIG = (_MONO, _SIZE + 2, "bold")


def apply(root):
    st = ttk.Style(root)
    st.theme_use("clam")
    root.configure(background=BG)
    root.option_add("*Font", FONT)
    root.option_add("*TCombobox*Listbox.background", FIELD)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", BTN_HOVER)
    root.option_add("*TCombobox*Listbox.font", FONT)

    st.configure(".", background=PANEL, foreground=PANEL_TEXT, font=FONT,
                 bordercolor=SLOT_DARK, lightcolor=SLOT_LIGHT, darkcolor=SLOT_DARK,
                 troughcolor=SLOT, focuscolor=PANEL, selectbackground=BTN_HOVER,
                 selectforeground=TEXT)
    # dark areas (around the panel)
    st.configure("Dark.TFrame", background=BG)
    for name, fg, font in (("Dark.TLabel", TEXT, FONT), ("Big.TLabel", TEXT, FONT_BIG),
                           ("Status.TLabel", GRAY, FONT), ("DarkHint.TLabel", GRAY, FONT)):
        st.configure(name, background=BG, foreground=fg, font=font)
    st.configure("Dark.TCheckbutton", background=BG, foreground=TEXT, font=FONT,
                 indicatorbackground=FIELD, indicatorforeground=GREEN)
    st.map("Dark.TCheckbutton", background=[("active", BG)],
           foreground=[("active", TEXT_HOVER)],
           indicatorbackground=[("active", "#202020")])

    # inventory panel
    st.configure("TFrame", background=PANEL)
    st.configure("TLabel", background=PANEL, foreground=PANEL_TEXT)
    st.configure("Hint.TLabel", background=PANEL, foreground="#555555")
    st.configure("Head.TLabel", background=PANEL, foreground=PANEL_TEXT, font=FONT_BOLD)
    st.configure("TLabelframe", background=PANEL, bordercolor=SLOT_DARK,
                 lightcolor=SLOT_LIGHT, darkcolor=SLOT_DARK, relief="groove")
    st.configure("TLabelframe.Label", background=PANEL, foreground=PANEL_TEXT, font=FONT_BOLD)
    st.configure("TCheckbutton", background=PANEL, foreground=PANEL_TEXT,
                 indicatorbackground=FIELD, indicatorforeground=GREEN)
    st.map("TCheckbutton", background=[("active", PANEL)],
           indicatorbackground=[("active", "#202020")])

    # item-slot style boxes for the bindings
    st.configure("Binding.TLabel", background=SLOT, foreground=TEXT, padding=(6, 3),
                 relief="sunken", borderwidth=2, bordercolor=SLOT_DARK,
                 lightcolor=SLOT_LIGHT, darkcolor=SLOT_DARK, font=FONT_BOLD)
    st.configure("Waiting.TLabel", background="#5a5a2a", foreground=YELLOW, padding=(6, 3),
                 relief="sunken", borderwidth=2, font=FONT_BOLD)

    # bevelled grey buttons
    st.configure("TButton", background=BTN, foreground=TEXT, font=FONT_BOLD,
                 bordercolor="#000000", lightcolor=BTN_LIGHT, darkcolor=BTN_DARK,
                 relief="raised", borderwidth=2, padding=(8, 3), focusthickness=0)
    st.map("TButton",
           background=[("pressed", BTN_DARK), ("active", BTN_HOVER)],
           foreground=[("active", TEXT_HOVER)],
           lightcolor=[("active", "#bcc4ef")], darkcolor=[("active", "#4b528a")])

    # black text fields
    for w in ("TCombobox", "TEntry"):
        st.configure(w, fieldbackground=FIELD, foreground=TEXT, background=BTN,
                     arrowcolor=TEXT, bordercolor=SLOT, lightcolor=SLOT, darkcolor=SLOT,
                     insertcolor=TEXT, padding=3)
        st.map(w, fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)],
               selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", YELLOW)],
               background=[("active", BTN_HOVER)], bordercolor=[("focus", SLOT_LIGHT)])

    # tabs look like creative-inventory tabs
    st.configure("TNotebook", background=BG, borderwidth=0, tabmargins=(0, 4, 0, 0))
    st.configure("TNotebook.Tab", background=SLOT, foreground="#2a2a2a", font=FONT_BOLD,
                 padding=(12, 5), bordercolor=SLOT_DARK, lightcolor=SLOT, darkcolor=SLOT_DARK)
    st.map("TNotebook.Tab",
           background=[("selected", PANEL), ("active", "#a0a0a0")],
           foreground=[("selected", PANEL_TEXT)],
           expand=[("selected", (0, 3, 0, 0))])

    # sliders and scrollbars
    st.configure("Horizontal.TScale", background=BTN, troughcolor=FIELD,
                 bordercolor="#000000", lightcolor=BTN_LIGHT, darkcolor=BTN_DARK)
    st.map("Horizontal.TScale", background=[("active", BTN_HOVER)])
    st.configure("Vertical.TScrollbar", background=BTN, troughcolor=SLOT,
                 bordercolor="#000000", lightcolor=BTN_LIGHT, darkcolor=BTN_DARK,
                 arrowcolor=TEXT)
    st.map("Vertical.TScrollbar", background=[("active", BTN_HOVER)])
    return st


# ------------------------------------------------------------------ pixel art

def _pil_to_photo(img):
    from PIL import ImageTk
    return ImageTk.PhotoImage(img)


def pixel_text(text, scale=3, color=YELLOW, shadow="#3f3f15", base_px=10):
    """Render text small with no smoothing, then blow it up with hard edges
    so it looks like a blocky pixel font. Returns a PhotoImage."""
    from PIL import Image, ImageDraw, ImageFont
    font = None
    for name in ("consolab.ttf", "Menlo.ttc", "DejaVuSansMono-Bold.ttf",
                 "/System/Library/Fonts/Menlo.ttc",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"):
        try:
            font = ImageFont.truetype(name, base_px)
            break
        except OSError:
            continue
    if font is None:
        try:
            font = ImageFont.load_default(size=base_px)
        except TypeError:
            font = ImageFont.load_default()
    probe = ImageDraw.Draw(Image.new("1", (1, 1)))
    l, t, r, b = probe.textbbox((0, 0), text, font=font)
    w, h = r - l + 2, b - t + 2
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.fontmode = "1"   # no anti-aliasing: crisp pixels
    d.text((1 - l, 1 - t), text, font=font, fill=shadow)
    d.text((-l, -t), text, font=font, fill=color)
    return _pil_to_photo(img.resize((w * scale, h * scale), Image.NEAREST))


def dirt_banner(width, height, block=4, seed=7):
    """Darkened dirt-block texture with a strip of grass on top (drawn
    procedurally) for the header."""
    from PIL import Image
    rnd = random.Random(seed)
    cols, rows = width // block + 1, height // block + 1
    img = Image.new("RGB", (cols, rows))
    dirt = [(66, 47, 32), (56, 40, 27), (75, 54, 37), (48, 34, 23), (84, 61, 42)]
    grass = [(70, 115, 40), (60, 100, 34), (82, 130, 48), (52, 88, 30)]
    px = img.load()
    for y in range(rows):
        for x in range(cols):
            if y < 3 or (y == 3 and rnd.random() < 0.55):
                c = rnd.choice(grass)
            else:
                c = rnd.choice(dirt)
            px[x, y] = c
    img = img.resize((cols * block, rows * block), Image.NEAREST).crop((0, 0, width, height))
    return _pil_to_photo(img)
