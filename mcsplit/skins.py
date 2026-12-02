"""Player skins picked in the app.

Offline players get no skin from Mojang's servers, so the game would show a
default one. A picked skin PNG is checked, converted to the modern 64x64
layout if it's an old 64x32 one, and copied into the app's skins folder; the
agent in every game copy then shows it for that player."""

import glob
import os
import time

from PIL import Image

from . import profiles as P

SKIN_DIR = os.path.join(P.APP_DIR, "skins")


class SkinError(Exception):
    pass


def _legacy_to_modern(im):
    """64x32 -> 64x64: the left arm and leg are mirrored copies of the right
    ones, as Minecraft does for old skins."""
    out = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    out.paste(im, (0, 0))

    def mirror(x, y, w, h, dx, dy):
        out.paste(im.crop((x, y, x + w, y + h)).transpose(Image.FLIP_LEFT_RIGHT), (dx, dy))

    # leg (0,16) -> (16,48), arm (40,16) -> (32,48); each part's faces moved like the game does
    for sx, dx in ((0, 16), (40, 32)):
        mirror(sx + 4, 16, 4, 4, dx + 4, 48)    # top
        mirror(sx + 8, 16, 4, 4, dx + 8, 48)    # bottom
        mirror(sx + 0, 20, 4, 12, dx + 8, 52)   # outside -> inside
        mirror(sx + 4, 20, 4, 12, dx + 4, 52)   # front
        mirror(sx + 8, 20, 4, 12, dx + 0, 52)   # inside -> outside
        mirror(sx + 12, 20, 4, 12, dx + 12, 52)  # back
    return out


def looks_slim(path):
    """Slim (Alex-style) skins leave the arm's last columns empty."""
    try:
        im = Image.open(path).convert("RGBA")
        return im.size == (64, 64) and im.getpixel((54, 20))[3] == 0 and im.getpixel((55, 31))[3] == 0
    except Exception:
        return False


def import_skin(src, player):
    """Check `src` and copy it in for `player`. Returns the new path."""
    try:
        im = Image.open(src).convert("RGBA")
    except Exception as e:
        raise SkinError(f"That file isn't a picture I can read ({e}).")
    if im.size == (64, 32):
        im = _legacy_to_modern(im)
    elif im.size != (64, 64):
        raise SkinError(f"A Minecraft skin is 64×64 pixels (or the old 64×32); "
                        f"this picture is {im.size[0]}×{im.size[1]}.")
    os.makedirs(SKIN_DIR, exist_ok=True)
    # a new name every time, so a changed skin is never mixed up with the old one
    path = os.path.join(SKIN_DIR, f"P{player}_{int(time.time())}.png")
    im.save(path)
    for old in glob.glob(os.path.join(SKIN_DIR, f"P{player}_*.png")):
        if old != path:
            try:
                os.remove(old)
            except OSError:
                pass
    return path


def face(path, size=24):
    """The skin's face (with its hat layer) as a PIL image, or None."""
    try:
        im = Image.open(path).convert("RGBA")
        f = im.crop((8, 8, 16, 16))
        f.alpha_composite(im.crop((40, 8, 48, 16)))
        return f.resize((size, size), Image.NEAREST)
    except Exception:
        return None
