"""Draw the app icon (assets/icon.ico, icon.png, icon_512.png).

A pixel-art screen split into four, one quarter per player colour, each
with a little grass block: drawn on a 32x32 grid, then scaled up with
nearest-neighbour so it stays crisp at every size."""

import os

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")

FRAME = (30, 30, 34)
DIVIDER = (235, 235, 235)
PLAYERS = [(79, 157, 255), (255, 85, 85), (85, 221, 85), (255, 210, 63)]
GRASS, GRASS_DARK = (95, 159, 53), (70, 125, 38)
DIRT, DIRT_DARK = (134, 96, 67), (100, 70, 48)


def shade(c, f):
    return tuple(max(0, min(255, int(v * f))) for v in c)


def draw_grid():
    im = Image.new("RGBA", (32, 32), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 31, 31], fill=FRAME)            # screen bezel
    quads = [(2, 2), (17, 2), (2, 17), (17, 17)]
    for (x, y), col in zip(quads, PLAYERS):
        # the player's sky: lighter at the top
        for row in range(13):
            d.line([x, y + row, x + 12, y + row], fill=shade(col, 1.15 - row * 0.03))
        # a grass block standing in it
        bx, by = x + 3, y + 5
        d.rectangle([bx, by, bx + 6, by + 6], fill=DIRT)
        d.rectangle([bx, by, bx + 6, by + 1], fill=GRASS)
        for px, py in ((bx + 1, by + 2), (bx + 4, by + 2)):
            d.point((px, py), fill=GRASS_DARK)
        for px, py in ((bx + 2, by + 4), (bx + 5, by + 5), (bx + 1, by + 6)):
            d.point((px, py), fill=DIRT_DARK)
    d.rectangle([15, 2, 16, 29], fill=DIVIDER)          # the split, centred
    d.rectangle([2, 15, 29, 16], fill=DIVIDER)
    return im


def main():
    base = draw_grid()
    big = base.resize((512, 512), Image.NEAREST)
    big.save(os.path.join(ASSETS, "icon_512.png"))
    base.resize((256, 256), Image.NEAREST).save(os.path.join(ASSETS, "icon.png"))
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    big.save(os.path.join(ASSETS, "icon.ico"), sizes=sizes)
    print("wrote assets/icon.ico, icon.png, icon_512.png")


if __name__ == "__main__":
    main()
