"""Draw Offline Insider's achievement icons (PAD-2839): pinball_decryptor/resources/insider/icons/pad_ach_<n>.png.

One per achievement tier (1, 10, 100, 1000 of a thing): a star, a medal, a cup and a crown, as an amber 32 x 32
dot-matrix display would show them. PAD's own drawings, so no game's artwork ships with the app.

    python scripts/make_insider_icons.py"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "pinball_decryptor" / "resources" / "insider" / "icons"
DOTS, PITCH, SS = 32, 8, 16                 # dots a side, pixels per dot, drawing scale per dot
LEVELS = ((34, 15, 4), (120, 52, 8), (205, 98, 14), (255, 168, 40))         # the display's four shades
DARK, MID, FULL = 85, 170, 255


def _star(d, cx, cy, r, inner, fill):
    d.polygon([(cx + (r if k % 2 == 0 else inner) * math.sin(k * math.pi / 5),
                cy - (r if k % 2 == 0 else inner) * math.cos(k * math.pi / 5)) for k in range(10)], fill=fill)


def star(d):
    _star(d, 16, 17, 14.5, 6.4, MID)
    _star(d, 16, 17, 10.5, 4.6, FULL)


def medal(d):
    d.polygon([(6, 2), (12, 2), (18, 14), (13, 17)], fill=MID)
    d.polygon([(26, 2), (20, 2), (14, 14), (19, 17)], fill=DARK)
    d.ellipse((7, 11, 25, 29), fill=FULL)
    d.ellipse((9, 13, 23, 27), fill=DARK)
    _star(d, 16, 20.3, 6.3, 2.9, FULL)


def cup(d):
    d.ellipse((2, 4, 13, 16), fill=MID)
    d.ellipse((4, 6, 11, 14), fill=0)
    d.ellipse((19, 4, 30, 16), fill=MID)
    d.ellipse((21, 6, 28, 14), fill=0)
    d.polygon([(8, 3), (24, 3), (23, 13), (19, 19), (13, 19), (9, 13)], fill=FULL)
    d.polygon([(19, 5), (22, 5), (21, 13), (18, 17)], fill=MID)
    d.rectangle((14, 19, 18, 24), fill=MID)
    d.rectangle((11, 24, 21, 26), fill=FULL)
    d.rectangle((8, 26, 24, 29), fill=MID)


def crown(d):
    d.polygon([(4, 23), (3, 9), (10, 16), (16, 5), (22, 16), (29, 9), (28, 23)], fill=FULL)
    for x, y in ((3, 8), (16, 4), (29, 8)):
        d.ellipse((x - 2, y - 2, x + 2, y + 2), fill=MID)
    d.rectangle((4, 24, 28, 28), fill=MID)
    for x in (9, 16, 23):
        d.rectangle((x - 1, 25, x + 1, 27), fill=FULL)
    d.polygon([(16, 13), (19, 18), (16, 22), (13, 18)], fill=DARK)


class _Scaled:
    """Draws in dots on the big canvas."""
    def __init__(self, draw):
        self.d = draw

    def polygon(self, pts, fill):
        self.d.polygon([(x * SS, y * SS) for x, y in pts], fill=fill)

    def ellipse(self, box, fill):
        self.d.ellipse([v * SS for v in box], fill=fill)

    def rectangle(self, box, fill):
        self.d.rectangle([v * SS for v in box], fill=fill)


def icon(draw):
    big = Image.new("L", (DOTS * SS, DOTS * SS), 0)
    draw(_Scaled(ImageDraw.Draw(big)))
    dots = big.resize((DOTS, DOTS), Image.BOX)
    k, size = 4, DOTS * PITCH
    out = Image.new("RGB", (size * k, size * k), (10, 5, 2))
    d = ImageDraw.Draw(out)
    r = PITCH * k * 0.42
    for y in range(DOTS):
        for x in range(DOTS):
            level = LEVELS[round(dots.getpixel((x, y)) / 85)]
            cx, cy = (x + 0.5) * PITCH * k, (y + 0.5) * PITCH * k
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=level)
    mask = Image.new("L", out.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size * k - 1, size * k - 1), 20 * k, fill=255)
    out.putalpha(mask)
    return out.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for n, draw in enumerate((star, medal, cup, crown), 1):
        icon(draw).save(OUT / ("pad_ach_%d.png" % n), optimize=True)
