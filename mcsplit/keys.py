"""Key names used in profiles -> what Minecraft 26.x (SDL3 input) expects.

Each key is (scancode, keycode): SDL scancodes are the USB HID usage numbers
Minecraft stores as InputConstants.KEY_*, and SDL keycodes are the character
for printable keys or scancode | SDLK_SCANCODE_MASK for the rest. The agent
passes both on unchanged, exactly as SDL would have."""

_MASK = 1 << 30   # SDLK_SCANCODE_MASK


def _k(scan, char=None):
    return (scan, ord(char) if char else scan | _MASK)


KEY_NAMES = {
    "ENTER": (40, 13), "ESC": (41, 27), "BACKSPACE": (42, 8), "TAB": (43, 9),
    "SPACE": (44, 32), "-": _k(45, "-"), "=": _k(46, "="), "[": _k(47, "["),
    "]": _k(48, "]"), "\\": _k(49, "\\"), ";": _k(51, ";"), "'": _k(52, "'"),
    "`": _k(53, "`"), ",": _k(54, ","), ".": _k(55, "."), "/": _k(56, "/"),
    "CAPSLOCK": _k(57), "PAUSE": _k(72), "INSERT": _k(73), "HOME": _k(74),
    "PAGEUP": _k(75), "DELETE": (76, 127), "END": _k(77), "PAGEDOWN": _k(78),
    "RIGHT": _k(79), "LEFT": _k(80), "DOWN": _k(81), "UP": _k(82),
    "LCTRL": _k(224), "LSHIFT": _k(225), "LALT": _k(226),
    "RCTRL": _k(228), "RSHIFT": _k(229), "RALT": _k(230),
}
for _i, _c in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    KEY_NAMES[_c] = _k(4 + _i, _c.lower())
for _i, _c in enumerate("123456789"):
    KEY_NAMES[_c] = _k(30 + _i, _c)
KEY_NAMES["0"] = _k(39, "0")
for _i in range(1, 13):
    KEY_NAMES[f"F{_i}"] = _k(57 + _i)
for _i in range(1, 10):
    KEY_NAMES[f"NUM{_i}"] = _k(88 + _i)
KEY_NAMES["NUM0"] = _k(98)

# SDL mouse button numbers
MOUSE_BUTTONS = {"LEFT": 1, "MIDDLE": 2, "RIGHT": 3, "X1": 4, "X2": 5}
