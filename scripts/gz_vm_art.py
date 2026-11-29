"""PAD-1711: the drawings of the Godzilla showcase video modes (scripts/make_godzilla_video_modes.py).

Everything is drawn here from shapes, in two looks:

  A  "16-bit": a 340 x 192 picture shown four times its size, a dusk city, shaded sprites with dark outlines;
  B  "8-bit home computer": 170 x 192 fat pixels (8 x 4 on the stage), sixteen fixed colours on black, scanlines.

The monster, the machines and the cities are this file's own drawings; nothing is taken from a game or a film.
Also here: the pixel font both looks use, made into a TrueType file from a 5 x 7 dot pattern.
"""
import math
import os

import numpy as np
from PIL import Image, ImageDraw

# ---- the pixel font ---------------------------------------------------------------------------------------------
_F = {
    "A": "01110 10001 10001 11111 10001 10001 10001", "B": "11110 10001 10001 11110 10001 10001 11110",
    "C": "01110 10001 10000 10000 10000 10001 01110", "D": "11110 10001 10001 10001 10001 10001 11110",
    "E": "11111 10000 10000 11110 10000 10000 11111", "F": "11111 10000 10000 11110 10000 10000 10000",
    "G": "01110 10001 10000 10111 10001 10001 01111", "H": "10001 10001 10001 11111 10001 10001 10001",
    "I": "11111 00100 00100 00100 00100 00100 11111", "J": "00111 00010 00010 00010 00010 10010 01100",
    "K": "10001 10010 10100 11000 10100 10010 10001", "L": "10000 10000 10000 10000 10000 10000 11111",
    "M": "10001 11011 10101 10101 10001 10001 10001", "N": "10001 11001 10101 10011 10001 10001 10001",
    "O": "01110 10001 10001 10001 10001 10001 01110", "P": "11110 10001 10001 11110 10000 10000 10000",
    "Q": "01110 10001 10001 10001 10101 10010 01101", "R": "11110 10001 10001 11110 10100 10010 10001",
    "S": "01111 10000 10000 01110 00001 00001 11110", "T": "11111 00100 00100 00100 00100 00100 00100",
    "U": "10001 10001 10001 10001 10001 10001 01110", "V": "10001 10001 10001 10001 10001 01010 00100",
    "W": "10001 10001 10001 10101 10101 11011 10001", "X": "10001 10001 01010 00100 01010 10001 10001",
    "Y": "10001 10001 01010 00100 00100 00100 00100", "Z": "11111 00001 00010 00100 01000 10000 11111",
    "0": "01110 10001 10011 10101 11001 10001 01110", "1": "00100 01100 00100 00100 00100 00100 01110",
    "2": "01110 10001 00001 00110 01000 10000 11111", "3": "11110 00001 00001 01110 00001 00001 11110",
    "4": "00010 00110 01010 10010 11111 00010 00010", "5": "11111 10000 11110 00001 00001 10001 01110",
    "6": "00110 01000 10000 11110 10001 10001 01110", "7": "11111 00001 00010 00100 01000 01000 01000",
    "8": "01110 10001 10001 01110 10001 10001 01110", "9": "01110 10001 10001 01111 00001 00010 01100",
    " ": "00000 00000 00000 00000 00000 00000 00000", ".": "00000 00000 00000 00000 00000 01100 01100",
    ",": "00000 00000 00000 00000 01100 00100 01000", "!": "00100 00100 00100 00100 00100 00000 00100",
    "?": "01110 10001 00001 00110 00100 00000 00100", ":": "00000 01100 01100 00000 01100 01100 00000",
    ";": "00000 01100 01100 00000 01100 00100 01000", "-": "00000 00000 00000 11111 00000 00000 00000",
    "+": "00000 00100 00100 11111 00100 00100 00000", "'": "00100 00100 01000 00000 00000 00000 00000",
    '"': "01010 01010 00000 00000 00000 00000 00000", "/": "00001 00001 00010 00100 01000 10000 10000",
    "\\": "10000 10000 01000 00100 00010 00001 00001", "(": "00010 00100 01000 01000 01000 00100 00010",
    ")": "01000 00100 00010 00010 00010 00100 01000", "%": "11001 11001 00010 00100 01000 10011 10011",
    "*": "00000 10101 01110 11111 01110 10101 00000", "#": "01010 01010 11111 01010 11111 01010 01010",
    "&": "01100 10010 10100 01000 10101 10010 01101", "=": "00000 00000 11111 00000 11111 00000 00000",
    "<": "00010 00100 01000 10000 01000 00100 00010", ">": "01000 00100 00010 00001 00010 00100 01000",
    "_": "00000 00000 00000 00000 00000 00000 11111", "[": "01110 01000 01000 01000 01000 01000 01110",
    "]": "01110 00010 00010 00010 00010 00010 01110", "$": "00100 01111 10100 01110 00101 11110 00100",
    "@": "01110 10001 10111 10101 10111 10000 01110", "^": "00100 01010 10001 00000 00000 00000 00000",
    "|": "00100 00100 00100 00100 00100 00100 00100", "~": "00000 00000 01000 10101 00010 00000 00000",
    "`": "01000 00100 00010 00000 00000 00000 00000", "{": "00110 00100 00100 01000 00100 00100 00110",
    "}": "01100 00100 00100 00010 00100 00100 01100",
}


def make_font(path):
    """The 5 x 7 dot font as a TrueType file (lower case letters draw as capitals)."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    U = 100                                            # a dot
    names, cmap, glyphs, adv = [".notdef"], {}, {}, {}
    pen = TTGlyphPen(None)
    glyphs[".notdef"] = pen.glyph()
    adv[".notdef"] = (6 * U, 0)
    for ch, rows in _F.items():
        name = "g%04x" % ord(ch)
        names.append(name)
        cmap[ord(ch)] = name
        if ch.isalpha():
            cmap[ord(ch.lower())] = name
        pen = TTGlyphPen(None)
        for r, row in enumerate(rows.split()):
            x = 0
            while x < 5:
                if row[x] == "1":
                    x1 = x
                    while x1 < 5 and row[x1] == "1":
                        x1 += 1
                    y0, y1 = (6 - r) * U, (7 - r) * U
                    pen.moveTo((x * U, y0))
                    pen.lineTo((x * U, y1))
                    pen.lineTo((x1 * U, y1))
                    pen.lineTo((x1 * U, y0))
                    pen.closePath()
                    x = x1
                else:
                    x += 1
        glyphs[name] = pen.glyph()
        adv[name] = (6 * U, 0)
    fb = FontBuilder(8 * U, isTTF=True)
    fb.setupGlyphOrder(names)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    fb.setupHorizontalMetrics(adv)
    fb.setupHorizontalHeader(ascent=7 * U, descent=-U)
    fb.setupNameTable({"familyName": "PAD Kaiju Pixel", "styleName": "Regular"})
    fb.setupOS2(sTypoAscender=7 * U, sTypoDescender=-U, usWinAscent=7 * U, usWinDescent=U)
    fb.setupPost()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fb.save(path)
    return path


# ---- low-res canvases ------------------------------------------------------------------------------------------
class Cv:
    """A small picture drawn in design units and shown bigger: ``kx``, ``ky`` design units to a cell, ``sx``, ``sy``
    stage pixels a cell. Look A: Cv(w, h) (1 unit a cell, 4 px a cell). Look B draws the same shapes into fat cells."""

    def __init__(self, w, h, kx=1.0, ky=1.0, sx=4, sy=4):
        self.kx, self.ky, self.sx, self.sy = kx, ky, sx, sy
        self.im = Image.new("RGBA", (max(1, int(round(w * kx))), max(1, int(round(h * ky)))), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im)

    def _p(self, pts):
        return [(x * self.kx, y * self.ky) for x, y in pts]

    def poly(self, pts, c):
        self.d.polygon(self._p(pts), fill=c)

    def rect(self, x0, y0, x1, y1, c):
        (a, b), (e, f) = self._p([(x0, y0), (x1, y1)])
        self.d.rectangle([a, b, max(a, e - 1), max(b, f - 1)], fill=c)

    def ell(self, x0, y0, x1, y1, c):
        (a, b), (e, f) = self._p([(x0, y0), (x1, y1)])
        self.d.ellipse([a, b, e - 1, f - 1], fill=c)

    def line(self, pts, c, w=1):
        self.d.line(self._p(pts), fill=c, width=max(1, int(round(w * min(self.kx, self.ky)))))

    def dot(self, x, y, c):
        (a, b), = self._p([(x, y)])
        a, b = int(a), int(b)
        if 0 <= a < self.im.width and 0 <= b < self.im.height:
            self.im.putpixel((a, b), c)


def up(im, sx=4, sy=4, scan=0.0):
    """Shown at its stage size: every cell sx x sy px, and with ``scan`` the last row of each cell darkened."""
    out = im.resize((im.width * sx, im.height * sy), Image.NEAREST)
    if scan > 0:
        a = np.array(out).astype(np.float32)
        a[sy - 1::sy, :, :3] *= (1.0 - scan)
        out = Image.fromarray(a.astype(np.uint8), "RGBA")
    return out


def _alpha(im):
    return np.array(im)[:, :, 3] > 0


def _shift(m, dx, dy):
    out = np.zeros_like(m)
    h, w = m.shape
    xs0, xs1 = max(0, dx), min(w, w + dx)
    ys0, ys1 = max(0, dy), min(h, h + dy)
    out[ys0:ys1, xs0:xs1] = m[ys0 - dy:ys1 - dy, xs0 - dx:xs1 - dx]
    return out


def shade(im, amount=34, tex=0, seed=1, keep=()):
    """Look A's finish: lit from the upper left, shadowed lower right, a little grain, a dark outline.
    ``keep``: colours left as drawn (lights, eyes)."""
    a = np.array(im).astype(np.int16)
    m = a[:, :, 3] > 0
    lit = m & ~_shift(m, 1, 1)
    dark = m & ~_shift(m, -1, -1)
    dark2 = m & ~_shift(m, -2, -2) & ~dark
    rnd = np.random.RandomState(seed).randint(-tex, tex + 1, m.shape) if tex else np.zeros(m.shape, int)
    kept = np.zeros(m.shape, bool)
    for c in keep:
        kept |= (a[:, :, 0] == c[0]) & (a[:, :, 1] == c[1]) & (a[:, :, 2] == c[2])
    delta = np.where(lit, amount, 0) - np.where(dark, amount, 0) - np.where(dark2, amount // 2, 0) + rnd
    delta = np.where(kept, 0, delta)
    for k in range(3):
        a[:, :, k] = np.clip(a[:, :, k] + delta, 0, 255)
    out = Image.fromarray(a.astype(np.uint8), "RGBA")
    return outline(out)


def outline(im, c=(14, 12, 24, 255)):
    a = np.array(im)
    m = a[:, :, 3] > 0
    edge = ~m & (_shift(m, 1, 0) | _shift(m, -1, 0) | _shift(m, 0, 1) | _shift(m, 0, -1))
    a[edge] = c
    return Image.fromarray(a, "RGBA")


def pad(im, n=1):
    out = Image.new("RGBA", (im.width + 2 * n, im.height + 2 * n), (0, 0, 0, 0))
    out.paste(im, (n, n))
    return out


def sheet(frames, max_w=2048):
    """The frames side by side, in rows (read left to right, top to bottom): a Spike 2 takes a picture up to 2048 px
    a side, so a long strip is wrapped."""
    w, h = frames[0].size
    per = max(1, min(len(frames), max_w // w))
    rows = (len(frames) + per - 1) // per
    out = Image.new("RGBA", (w * per, h * rows), (0, 0, 0, 0))
    for i, f in enumerate(frames):
        out.paste(f, ((i % per) * w, (i // per) * h))
    return out


def dither_grad(w, h, stops, levels=18):
    """A vertical gradient through [(t, rgb)...] cut into bands with an ordered dither between them."""
    bayer = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16.0
    ys = np.linspace(0, 1, h)
    cols = np.zeros((h, 3))
    for (t0, c0), (t1, c1) in zip(stops, stops[1:]):
        k = np.clip((ys - t0) / max(1e-6, t1 - t0), 0, 1)[:, None]
        seg = np.array(c0, float) + (np.array(c1, float) - np.array(c0, float)) * k
        m = ((ys >= t0) & (ys <= t1))[:, None]
        cols = np.where(m, seg, cols)
    out = np.zeros((h, w, 4), np.uint8)
    out[:, :, 3] = 255
    step = 1.0 / levels
    for y in range(h):
        t = ys[y]
        lo = math.floor(t / step) * step
        frac = (t - lo) / step
        for x in range(w):
            tt = lo + (step if frac > bayer[y % 4, x % 4] else 0)
            i = min(h - 1, max(0, int(round(tt * (h - 1)))))
            out[y, x, :3] = cols[i]
    return Image.fromarray(out, "RGBA")


# ---- colours ----------------------------------------------------------------------------------------------------
A_PAL = {"body": (58, 66, 80, 255), "belly": (104, 108, 112, 255), "dark": (24, 28, 40, 255), "far": (40, 46, 60, 255),
         "limb": (72, 82, 98, 255), "fin": (34, 96, 220, 255), "fin_hi": (96, 200, 255, 255), "fin_hot": (225, 250, 255, 255), "eye": (255, 190, 60, 255),
         "mouth": (190, 40, 50, 255), "tooth": (245, 245, 235, 255), "claw": (225, 222, 205, 255)}
# the sixteen colours of look B
C64 = {"black": (0, 0, 0), "white": (255, 255, 255), "red": (104, 55, 43), "cyan": (112, 164, 178),
       "purple": (111, 61, 134), "green": (88, 141, 67), "blue": (53, 40, 121), "yellow": (184, 199, 111),
       "orange": (111, 79, 37), "brown": (67, 57, 0), "lred": (154, 103, 89), "dgrey": (68, 68, 68),
       "grey": (108, 108, 108), "lgreen": (154, 210, 132), "lblue": (108, 94, 181), "lgrey": (149, 149, 149)}


def c64(name, a=255):
    return C64[name] + (a,)


B_PAL = {"body": c64("yellow"), "belly": c64("yellow"), "dark": c64("orange"), "far": c64("orange"), "fin": c64("lred"),
         "fin_hi": c64("lred"), "fin_hot": c64("white"), "eye": c64("white"), "mouth": c64("red"),
         "tooth": c64("white"), "claw": c64("white")}
B_K = dict(kx=0.375, ky=0.75, sx=8, sy=4)             # look B draws look A's shapes into fat cells
SCAN = 0.42


# ---- the monster, from the side (facing right; 150 x 120 design units, the ground at y 116) ----------------------
PLATE = [(-0.5, 0.3), (-0.62, -0.3), (-0.3, -0.22), (-0.36, -0.8), (-0.02, -0.5), (0.14, -1.0), (0.3, -0.45), (0.6, -0.52),
         (0.46, 0.3)]
PLATE_IN = [(-0.2, 0.1), (-0.2, -0.5), (0.0, -0.3), (0.12, -0.8), (0.2, -0.25), (0.25, 0.1)]


def _lerp(a, b, t):
    return [(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t) for (x0, y0), (x1, y1) in zip(a, b)]


TAIL_DOWN = [(58, 60), (40, 70), (24, 84), (10, 99), (0, 112), (8, 116), (30, 112), (50, 104), (66, 96)]
TAIL_UP = [(58, 60), (40, 48), (24, 34), (12, 18), (4, 3), (22, 14), (42, 38), (58, 62), (70, 92)]


def monster_side(cv, P, tail=0.0, arm="in", mouth=0, bob=0, hot=False, step=0, ox=0, oy=0):
    """``tail`` 0 (along the ground) to 1 (whipped up); ``step`` 0 standing, 1 near foot forward and up, 2 near foot
    back (the walk); ``mouth`` 0 shut, 1 ajar, 2 roaring."""
    b = bob + oy

    def T(pts, dy=None):
        dy = b if dy is None else dy
        return [(x + ox, y + dy) for x, y in pts]
    far = P.get("far", P["dark"])
    tl = _lerp(TAIL_DOWN, TAIL_UP, tail)
    # the far leg, then the tail
    fx = {0: 0, 1: -6, 2: 6}[step]
    cv.ell(48 + ox + fx, 70 + b, 76 + ox + fx, 104 + oy, far)
    cv.poly(T([(54 + fx, 100), (72 + fx, 100), (86 + fx, 116), (52 + fx, 116)], oy), far)
    cv.poly(T(tl), P["body"])
    # body
    cv.poly(T([(58, 60), (60, 46), (68, 34), (80, 26), (96, 28), (104, 36), (108, 50), (106, 66), (100, 82), (88, 94), (66, 98)]),
            P["body"])
    cv.poly(T([(97, 36), (104, 48), (103, 66), (97, 80), (88, 92), (80, 92), (88, 76), (92, 58), (90, 42)]), P["belly"])
    for y in range(44, 92, 6):                                   # the belly's plates
        cv.line(T([(89 - (y - 44) * 0.05, y), (103 - max(0, y - 66) * 0.55, y)]), P["body"])
    # the near leg
    nx, lift = {0: (0, 0), 1: (8, -5), 2: (-6, 0)}[step]
    cv.ell(60 + ox + nx * 0.5, 60 + b, 102 + ox + nx * 0.5, 106 + oy, P["dark"])     # the thigh, with a dark seam round it
    cv.ell(62 + ox + nx * 0.5, 62 + b, 100 + ox + nx * 0.5, 104 + oy, P.get("limb", P["body"]))
    cv.poly(T([(78 + nx, 94 + lift), (98 + nx, 94 + lift), (102 + nx, 110 + lift), (84 + nx, 112 + lift)], oy), P["body"])
    cv.poly(T([(80 + nx, 107 + lift), (108 + nx, 107 + lift), (116 + nx, 116 + lift), (78 + nx, 116 + lift)], oy), P["body"])
    for x in (103, 108, 113):
        cv.poly(T([(x + nx, 116 + lift), (x + 2 + nx, 111 + lift), (x + 5 + nx, 116 + lift)], oy), P["claw"])
    # neck and head
    cv.poly(T([(76, 30), (88, 14), (104, 12), (108, 36), (96, 42)]), P["body"])
    jaw = [0, 3, 9][mouth]
    if jaw:
        cv.poly(T([(102, 22), (132, 21), (129, 23 + jaw), (104, 27 + jaw)]), P["mouth"])
        if mouth == 2 and hot:
            cv.poly(T([(108, 23), (130, 22), (128, 22 + jaw), (110, 25 + jaw)]), P["fin_hot"])
    cv.poly(T([(88, 14), (96, 6), (110, 3), (122, 6), (132, 12), (135, 19), (120, 22), (104, 24), (92, 24)]), P["body"])
    cv.poly(T([(98, 25 + jaw * 0.2), (130, 22 + jaw), (128, 27 + jaw), (112, 31 + jaw), (98, 33)]), P["body"])
    for x in (108, 113, 118, 123, 128):                          # teeth, top and bottom
        cv.poly(T([(x, 21), (x + 1.5, 25), (x + 3, 21)]), P["tooth"])
        if jaw:
            cv.poly(T([(x - 1, 23 + jaw), (x + 0.5, 19.5 + jaw), (x + 2, 23 + jaw)]), P["tooth"])
    cv.poly(T([(104, 7), (120, 8), (122, 11), (106, 10)]), P["dark"])        # the brow
    cv.rect(111 + ox, 10 + b, 116 + ox, 13.5 + b, P["eye"])
    cv.rect(113.5 + ox, 10 + b, 115 + ox, 13.5 + b, P["dark"])
    cv.rect(130 + ox, 13 + b, 132 + ox, 15 + b, P["dark"])
    # the arm
    if arm == "out":
        cv.poly(T([(89, 39), (104, 36), (129, 38), (137, 45), (129, 51), (104, 51), (89, 53)]), P["dark"])
        cv.poly(T([(90, 40), (104, 37), (128, 39), (136, 45), (128, 50), (104, 50), (90, 52)]), P.get("limb", P["body"]))
        for y in (40, 44, 48):
            cv.poly(T([(134, y), (142, y + 1.5), (134, y + 3)]), P["claw"])
    else:
        cv.poly(T([(89, 41), (101, 41), (115, 51), (118, 60), (110, 64), (99, 56), (89, 54)]), P["dark"])
        cv.poly(T([(90, 42), (100, 42), (114, 52), (117, 60), (110, 63), (100, 55), (90, 53)]), P.get("limb", P["body"]))
        for x in (110, 113, 116):
            cv.poly(T([(x, 60), (x + 1.5, 66), (x + 3, 60)]), P["claw"])
    # the back plates, head to tail tip
    spine = [(86, 17, 6), (77, 25, 9), (67, 33, 13), (60, 45, 15), (57, 59, 13)]
    for k, s in ((1, 10), (2, 8), (3, 6)):
        spine.append((tl[k][0] + 1, tl[k][1], s))
    for x, y, s in spine:
        cv.poly(T([(x + px * s, y + py * s) for px, py in PLATE]), P["fin"])
        cv.poly(T([(x + px * s, y + py * s) for px, py in PLATE_IN]), P["fin_hot"] if hot else P["fin_hi"])


def cel(im, body, lit, dark):
    """Look A's finish for the monster: no grain. Every pixel of a ``body`` tone within 2 px of the upper left
    edge takes ``lit`` steps, within 3 px of the lower right ``dark``; a staggered row of scale marks; an outline."""
    a = np.array(im).astype(np.int16)
    m = a[:, :, 3] > 0
    tone = np.zeros(m.shape, bool)
    for c in body:
        tone |= (a[:, :, 0] == c[0]) & (a[:, :, 1] == c[1]) & (a[:, :, 2] == c[2])
    hi = tone & ~(_shift(m, 1, 1) & _shift(m, 2, 2) & _shift(m, 3, 3))
    lo = tone & ~(_shift(m, -1, -1) & _shift(m, -2, -2) & _shift(m, -3, -3)) & ~hi
    yy, xx = np.mgrid[0:m.shape[0], 0:m.shape[1]]
    scales = tone & ~hi & ~lo & (yy % 4 == 0) & ((xx + (yy // 4) * 2) % 5 == 0)
    delta = np.where(hi, lit, 0) - np.where(lo, dark, 0) - np.where(scales, 12, 0)
    for k in range(3):
        a[:, :, k] = np.clip(a[:, :, k] + delta, 0, 255)
    return outline(Image.fromarray(a.astype(np.uint8), "RGBA"))


GZ_W, GZ_H = 150, 120


def gz_a(**kw):
    cv = Cv(GZ_W, GZ_H)
    monster_side(cv, A_PAL, ox=3, oy=2, **kw)
    return cel(cv.im, [A_PAL["body"][:3], A_PAL["belly"][:3], A_PAL["far"][:3], A_PAL["limb"][:3]], 40, 28)


# look A's monster: the sheet's frames by name (600 x 480 a frame, three rows of three)
GZ_FRAMES = ["idle0", "idle1", "idle2", "whip", "claw", "roar0", "roar1", "step1", "step2"]


def gz_a_frames():
    return {"idle0": gz_a(), "idle1": gz_a(bob=1, tail=0.08), "idle2": gz_a(bob=1, tail=0.16, mouth=1),
            "whip": gz_a(tail=1.0, mouth=1), "claw": gz_a(arm="out", mouth=1),
            "roar0": gz_a(mouth=2, hot=True), "roar1": gz_a(mouth=2, hot=True, bob=1, tail=0.1),
            "step1": gz_a(step=1, mouth=1, tail=0.12), "step2": gz_a(step=2, mouth=1)}


def gz_a_sheet():
    fr = gz_a_frames()
    return sheet([up(fr[n]) for n in GZ_FRAMES])


def gz_b(**kw):
    cv = Cv(GZ_W, GZ_H, **B_K)
    monster_side(cv, B_PAL, ox=3, oy=2, **kw)
    return cv.im


GZ_B_FRAMES = ["idle0", "idle1", "whip", "claw", "roar0", "step1", "step2", "brace"]


def gz_b_frames():
    return {"idle0": gz_b(), "idle1": gz_b(bob=1, tail=0.1, mouth=1), "whip": gz_b(tail=1.0, mouth=1),
            "claw": gz_b(arm="out", mouth=1), "roar0": gz_b(mouth=2, hot=True), "step1": gz_b(step=1, mouth=1, tail=0.12),
            "step2": gz_b(step=2, mouth=1), "brace": gz_b(arm="out", mouth=0, bob=2)}


def gz_b_sheet():
    fr = gz_b_frames()
    return sheet([up(fr[n], 8, 4, SCAN) for n in GZ_B_FRAMES])       # 448 x 360 a frame, two rows of four


# ---- the monster from behind (the boss fight's player, the catcher): 60 x 48 design units ------------------------
def monster_back(cv, P, hot=False, lean=0):
    cv.ell(6, 14, 54, 60, P["body"])                   # shoulders and back
    cv.ell(0 + lean, 22, 16 + lean, 46, P["body"])     # arms
    cv.ell(44 + lean, 22, 60 + lean, 46, P["body"])
    cv.ell(20, 2, 40, 22, P["body"])                   # head
    cv.rect(22, 3, 25, 6, P["dark"])
    cv.rect(35, 3, 38, 6, P["dark"])
    for x, y, s in [(30, 8, 5), (30, 18, 8), (30, 30, 10), (30, 42, 8), (19, 24, 6), (41, 24, 6), (20, 36, 6), (40, 36, 6)]:
        cv.poly([(x - s * 0.6, y + s * 0.5), (x, y - s * 0.7), (x + s * 0.6, y + s * 0.5)], P["fin"])
        cv.poly([(x - s * 0.25, y), (x, y - s * 0.7), (x + s * 0.25, y)], P["fin_hot"] if hot else P["fin_hi"])


def gz_back_a():
    out = []
    for hot in (False, True):
        cv = Cv(60, 48)
        monster_back(cv, A_PAL, hot)
        keep = [A_PAL[k][:3] for k in ("fin", "fin_hi", "fin_hot")]
        out.append(up(pad(shade(cv.im, keep=keep, seed=6))))
    return sheet(out)                                  # 248 x 200 a frame


def gz_back_b():
    out = []
    for lean in (0, 2):
        cv = Cv(60, 48, kx=0.5, ky=1.0, sx=8, sy=4)
        monster_back(cv, B_PAL, False, lean)
        out.append(up(cv.im, 8, 4, SCAN))
    return sheet(out)                                  # 240 x 192 a frame


# ---- look A: the machines ---------------------------------------------------------------------------------------
def heli_a():
    """An attack helicopter seen head on (so it reads the same from either side): 2 frames of rotor."""
    out = []
    for f in (0, 1):
        cv = Cv(36, 22)
        cv.rect(17, 2, 19, 6, (70, 76, 60, 255))
        if f:
            cv.rect(2, 2, 34, 3, (190, 196, 200, 255))
        else:
            cv.rect(9, 2, 27, 3, (120, 126, 130, 255))
        cv.ell(8, 5, 28, 19, (84, 104, 56, 255))
        cv.ell(12, 7, 24, 15, (120, 200, 230, 255))
        cv.rect(12, 11, 24, 12, (60, 110, 150, 255))
        cv.rect(2, 12, 9, 15, (60, 72, 44, 255))
        cv.rect(27, 12, 34, 15, (60, 72, 44, 255))
        cv.rect(3, 15, 5, 17, (230, 80, 50, 255))
        cv.rect(31, 15, 33, 17, (230, 80, 50, 255))
        cv.rect(8, 19, 28, 20, (40, 44, 40, 255))
        out.append(up(shade(cv.im, 26, 6, keep=[(120, 200, 230), (230, 80, 50), (190, 196, 200)], seed=2)))
    return sheet(out)                                  # 144 x 88


def missile_a():
    """A falling missile, nose down: 2 frames of flame."""
    out = []
    for f in (0, 1):
        cv = Cv(14, 30)
        fl = 6 + 3 * f
        cv.poly([(4, 9), (7, 9 - fl), (10, 9)], (255, 200, 80, 255))
        cv.poly([(5.5, 9), (7, 9 - fl * 0.6), (8.5, 9)], (255, 250, 220, 255))
        cv.rect(4, 9, 10, 22, (214, 216, 224, 255))
        cv.poly([(1, 9), (4, 9), (4, 14)], (150, 60, 60, 255))
        cv.poly([(13, 9), (10, 9), (10, 14)], (150, 60, 60, 255))
        cv.rect(4, 15, 10, 17, (200, 60, 56, 255))
        cv.poly([(4, 22), (10, 22), (7, 29)], (200, 60, 56, 255))
        out.append(up(shade(cv.im, 26, 4, keep=[(255, 200, 80), (255, 250, 220)], seed=3)))
    return sheet(out)                                  # 56 x 120


def sight_a(col=(110, 230, 255)):
    cv = Cv(25, 25)
    cv.d.ellipse([2, 2, 22, 22], outline=col + (255,), width=2)
    cv.d.ellipse([9, 9, 15, 15], outline=col + (220,), width=1)
    for a, b in (((12, 0), (12, 6)), ((12, 18), (12, 24)), ((0, 12), (6, 12)), ((18, 12), (24, 12))):
        cv.d.line([a, b], fill=(255, 255, 255, 255), width=1)
    return up(cv.im)                                   # 100 x 100


def breath_a():
    """A bolt of the breath (the boss fight's shots, the tug's beam tile)."""
    cv = Cv(10, 20)
    cv.rect(2, 0, 8, 20, (60, 150, 255, 255))
    cv.rect(3, 0, 7, 20, (150, 230, 255, 255))
    cv.rect(4, 0, 6, 20, (255, 255, 255, 255))
    return up(cv.im)


def orb_a(core=(255, 240, 200), rim=(255, 90, 40)):
    cv = Cv(12, 12)
    cv.ell(0, 0, 12, 12, rim + (255,))
    cv.ell(2, 2, 10, 10, (255, 170, 60, 255))
    cv.ell(4, 3, 8, 7, core + (255,))
    return up(outline(pad(cv.im)))                     # 56 x 56


def mech_a(hot=False):
    """The war machine, head on (its own design): 132 x 124 design units, drawn as a half and mirrored."""
    steel, steel2, dk = (92, 108, 132, 255), (130, 146, 168, 255), (48, 56, 74, 255)
    red = (255, 70, 60, 255) if hot else (220, 50, 50, 255)
    glow_c = (255, 220, 120, 255)
    cv = Cv(66, 124)
    cv.rect(36, 84, 58, 120, steel)                    # leg
    cv.rect(32, 114, 64, 124, dk)                      # foot
    cv.rect(40, 96, 54, 100, dk)
    cv.poly([(30, 34), (66, 30), (66, 88), (38, 88)], steel)         # torso half
    cv.poly([(44, 44), (66, 42), (66, 70), (48, 70)], steel2)        # chest plate
    cv.ell(56, 48, 76, 68, dk)                         # the core's housing (half shows)
    cv.ell(60, 52, 72, 64, red)
    cv.rect(4, 26, 34, 46, steel2)                     # shoulder
    cv.ell(8, 14, 28, 34, dk)                          # its cannon
    cv.ell(13, 19, 23, 29, red)
    cv.rect(6, 46, 22, 86, steel)                      # arm
    cv.rect(2, 84, 26, 98, dk)                         # fist
    cv.poly([(50, 30), (66, 28), (66, 8), (54, 10)], steel2)         # head half
    cv.rect(56, 14, 66, 19, glow_c if hot else red)    # visor
    cv.rect(52, 2, 54, 12, dk)                         # antenna
    half = cv.im
    full = Image.new("RGBA", (132, 124), (0, 0, 0, 0))
    full.paste(half, (0, 0))
    full.paste(half.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (66, 0))
    keep = [red[:3], glow_c[:3]]
    return up(pad(shade(full, 30, 8, keep=keep, seed=9)))            # 536 x 504


def tower_a(lean=0, cracked=True):
    """A tall block of flats, leaning ``lean`` design units at its top."""
    w, h = 62, 150
    cv = Cv(w + abs(lean) + 4, h)
    wall, wall2, win, lit = (156, 150, 140, 255), (120, 114, 108, 255), (58, 64, 84, 255), (255, 214, 120, 255)

    def X(x, y):
        return x + lean * (1 - y / h) + 2
    cv.poly([(X(0, 0), 0), (X(w, 0), 0), (X(w, h), h), (X(0, h), h)], wall)
    cv.poly([(X(w - 12, 0), 0), (X(w, 0), 0), (X(w, h), h), (X(w - 12, h), h)], wall2)
    rnd = np.random.RandomState(5)
    for y in range(8, h - 6, 12):
        for x in range(5, w - 16, 10):
            c = lit if rnd.rand() < 0.35 else win
            cv.rect(X(x, y), y, X(x, y) + 6, y + 7, c)
    if cracked:
        for (x0, y0) in ((10, 30), (34, 70), (18, 110)):
            pts = [(X(x0, y0), y0)]
            for i in range(5):
                pts.append((pts[-1][0] + rnd.randint(3, 9), pts[-1][1] + rnd.randint(-5, 9)))
            cv.line(pts, (30, 28, 36, 255))
        cv.ell(X(24, 54), 50, X(24, 54) + 18, 66, (30, 28, 36, 255))
        cv.ell(X(28, 56), 54, X(28, 56) + 10, 62, (255, 150, 50, 255))
    return shade(cv.im, 22, 5, keep=[lit[:3], (255, 150, 50)], seed=8)


def _windows(d, rnd, x0, y0, x1, y1, lit_p=0.4, sx=5, sy=6):
    for y in range(y0 + 3, y1 - 3, sy):
        for x in range(x0 + 2, x1 - 3, sx):
            r = rnd.rand()
            c = (255, 214, 120, 255) if r < lit_p else (130, 220, 255, 255) if r < lit_p + 0.06 else (44, 46, 70, 255)
            d.rectangle([x, y, x + 2, y + 3], fill=c)


def city_a(mood="dusk", open_mid=True, seed=3, clouds=False, fires=False):
    """Look A's backdrop, 340 x 192: the sky, a far volcano, a lattice tower, the far city, near blocks at the
    edges and the raised road along the foot. ``mood``: dusk, night (the boss fight) or fire."""
    W, H = 340, 192
    if mood == "night":
        stops = [(0, (10, 12, 40)), (0.45, (36, 30, 84)), (0.68, (96, 50, 110)), (0.69, (20, 18, 40)), (1, (10, 10, 22))]
    elif mood == "fire":
        stops = [(0, (40, 14, 44)), (0.4, (120, 40, 60)), (0.68, (250, 130, 60)), (0.69, (30, 18, 30)), (1, (14, 10, 18))]
    else:
        stops = [(0, (50, 44, 130)), (0.3, (120, 78, 170)), (0.52, (236, 128, 160)), (0.68, (255, 186, 130)),
                 (0.69, (40, 34, 66)), (1, (22, 20, 40))]
    im = dither_grad(W, H, stops)
    d = ImageDraw.Draw(im)
    rnd = np.random.RandomState(seed)
    if mood != "dusk":
        for _ in range(60):
            d.point((rnd.randint(0, W), rnd.randint(0, 90)), fill=(255, 255, 255, int(rnd.randint(90, 255))))
    for _ in range(7 if clouds else 0):                          # clouds
        x, y, w = rnd.randint(0, W), rnd.randint(14, 80), rnd.randint(24, 60)
        c = (255, 170, 190, 255) if mood == "dusk" else (70, 60, 120, 255) if mood == "night" else (255, 150, 90, 255)
        d.rectangle([x, y, x + w, y + 1], fill=c)
        d.rectangle([x + 5, y - 2, x + w - 8, y - 1], fill=c)
    # the volcano
    snow = (255, 226, 236, 255) if mood == "dusk" else (190, 190, 230, 255)
    d.polygon([(52, 132), (104, 70), (118, 70), (176, 132)], fill=(110, 84, 150, 255) if mood != "fire" else (90, 40, 60, 255))
    d.polygon([(96, 80), (104, 70), (118, 70), (128, 82), (120, 78), (112, 84), (106, 78), (100, 84)], fill=snow)
    # the far city
    x = 0
    far = (60, 52, 110, 255) if mood == "dusk" else (30, 28, 66, 255) if mood == "night" else (70, 30, 50, 255)
    while x < W:
        bw, bh = rnd.randint(10, 26), rnd.randint(14, 46)
        d.rectangle([x, 132 - bh, x + bw, 132], fill=far)
        for wy in range(132 - bh + 3, 130, 5):
            for wx in range(x + 2, x + bw - 2, 4):
                if rnd.rand() < 0.3:
                    d.point((wx, wy), fill=(255, 220, 130, 255))
        x += bw + rnd.randint(0, 3)
    # the lattice tower
    tx = 276
    for y in range(44, 132):
        hw = 1 + (y - 44) * (y - 44) / 520.0
        c = (232, 70, 60, 255) if (y // 8) % 2 == 0 else (244, 240, 236, 255)
        d.point((tx - hw, y), fill=c)
        d.point((tx + hw, y), fill=c)
        if y % 8 == 0:
            d.line([(tx - hw, y), (tx + hw, y)], fill=c)
        elif y % 4 == 0 and hw > 3:
            d.line([(tx - hw, y), (tx + hw, y + 4)], fill=c)
            d.line([(tx + hw, y), (tx - hw, y + 4)], fill=c)
    d.line([(tx, 30), (tx, 44)], fill=(244, 240, 236, 255))
    d.point((tx, 29), fill=(255, 90, 80, 255))
    # near blocks at the edges
    def block(x0, x1, top, wall, fire=False):
        d.rectangle([x0, top, x1, 150], fill=wall)
        d.rectangle([x1 - 5, top, x1, 150], fill=tuple(max(0, c - 34) for c in wall[:3]) + (255,))
        d.rectangle([x0, top, x1, top + 1], fill=tuple(min(255, c + 30) for c in wall[:3]) + (255,))
        _windows(d, rnd, x0, top, x1 - 5, 150)
        if fire and fires:
            fx, fy = (x0 + x1) // 2, top + 20
            d.ellipse([fx - 6, fy - 4, fx + 6, fy + 6], fill=(30, 26, 34, 255))
            d.polygon([(fx - 5, fy + 4), (fx - 2, fy - 6), (fx, fy), (fx + 3, fy - 8), (fx + 5, fy + 4)], fill=(255, 140, 40, 255))
            d.polygon([(fx - 2, fy + 4), (fx, fy - 2), (fx + 2, fy + 4)], fill=(255, 236, 140, 255))
    block(0, 44, 60, (150, 138, 122, 255), fire=mood != "night")
    block(46, 70, 96, (126, 116, 130, 255))
    block(296, 340, 76, (140, 128, 120, 255), fire=mood == "fire")
    block(268, 294, 104, (168, 132, 132, 255))
    if not open_mid:
        block(120, 150, 90, (134, 124, 126, 255))
        block(196, 232, 82, (150, 140, 124, 255), fire=True)
    # the raised road
    d.rectangle([0, 150, W, 156], fill=(92, 92, 108, 255))
    d.rectangle([0, 150, W, 150], fill=(150, 150, 166, 255))
    d.rectangle([0, 157, W, 162], fill=(58, 58, 74, 255))
    for x in range(0, W, 12):
        d.rectangle([x, 153, x + 5, 153], fill=(230, 220, 150, 255))
    for x in range(10, W, 44):
        d.rectangle([x, 163, x + 8, 192], fill=(50, 50, 64, 255))
        d.rectangle([x, 163, x + 1, 192], fill=(74, 74, 90, 255))
    d.rectangle([0, 163, W, 192], fill=(26, 24, 40, 255))
    for x in range(10, W, 44):
        d.rectangle([x, 163, x + 8, 192], fill=(50, 50, 64, 255))
    for x in range(4, W, 22):                                    # trees along the road
        d.ellipse([x, 142, x + 9, 150], fill=(40, 110, 60, 255))
        d.ellipse([x + 1, 142, x + 5, 146], fill=(70, 150, 80, 255))
    return im


def tank_a():
    cv = Cv(34, 16)
    cv.rect(2, 8, 32, 14, (70, 96, 52, 255))
    cv.rect(0, 12, 34, 16, (40, 50, 36, 255))
    cv.rect(10, 3, 24, 9, (88, 116, 60, 255))
    cv.rect(0, 5, 11, 7, (60, 80, 44, 255))
    for x in range(2, 32, 6):
        cv.rect(x, 13, x + 3, 15, (90, 96, 84, 255))
    return shade(cv.im, 24, 5, seed=11)


def scene_a(kind):
    """Look A's whole-screen pictures (1360 x 768): the city in its three moods and the two posed scenes."""
    if kind == "dusk":
        im = city_a("dusk")
        for x in (60, 250):
            im.alpha_composite(tank_a(), (x, 135))
        return up(im)
    if kind == "poster_a":                             # the clips' and the preview's picture: the monster over the city
        im = city_a("fire", seed=5, clouds=True, fires=True)
        im.alpha_composite(gz_a(mouth=2, hot=True), (96, 34))
        return up(im)
    if kind == "poster_titan":
        im = city_a("night", seed=7, clouds=True)
        im.alpha_composite(mech_a(True).resize((134, 126), Image.NEAREST), (206, 26))
        im.alpha_composite(gz_a(mouth=1), (2, 34))
        return up(im)
    if kind == "night":
        return up(city_a("night", seed=7))
    if kind == "fire":
        return up(city_a("fire", seed=5))
    raise ValueError(kind)


# ---- look B ----------------------------------------------------------------------------------------------------
def _par(d, x, y, w, h, skew, c):
    d.polygon([(x + skew, y), (x + skew + w, y), (x + w, y + h), (x, y + h)], fill=c)


def city_b(seed=2, dim=False):
    """Look B's backdrop, 170 x 192 fat pixels on black: slabs of a city seen from up and to the side, water, a park."""
    W, H = 170, 192
    im = Image.new("RGBA", (W, H), c64("black"))
    d = ImageDraw.Draw(im)
    rnd = np.random.RandomState(seed)

    def slab(x, y, w, depth, front, skew=14, roof="lgrey", wall="grey", dash=True):
        _par(d, x, y, w, depth, skew, c64(roof))
        d.rectangle([x, y + depth, x + w, y + depth + front], fill=c64(wall))
        d.line([(x, y + depth), (x + w, y + depth)], fill=c64("black"))
        if dash:
            for i in range(3, depth - 2, 6):
                xx = x + skew * (1 - i / depth) + 2
                d.point((xx, y + i), fill=c64("black"))
        if front > 14:
            for wx in range(x + 3, x + w - 3, 5):
                c = c64("white") if rnd.rand() < 0.35 else c64("cyan") if rnd.rand() < 0.8 else c64("lblue")
                d.rectangle([wx, y + depth + 5, wx + 2, y + depth + front - 6], fill=c)
            d.rectangle([x + 8, y + depth + front - 5, x + 10, y + depth + front], fill=c64("black"))
    slab(2, 22, 58, 46, 26)
    slab(96, 18, 60, 30, 20, roof="grey", wall="dgrey")
    _par(d, 108, 76, 62, 44, 22, c64("purple"))                  # the water
    _par(d, 112, 84, 20, 30, 15, c64("lblue"))
    slab(118, 112, 40, 12, 18, skew=6)
    _par(d, 150, 60, 20, 60, 20, c64("green"))                   # the park
    slab(4, 118, 44, 26, 30, skew=10, roof="lgrey", wall="grey")
    slab(64, 128, 36, 18, 22, skew=8, roof="grey", wall="dgrey")
    for x, y in ((14, 104), (74, 110), (132, 150)):              # little cars
        d.rectangle([x, y, x + 5, y + 2], fill=c64("lgreen"))
        d.rectangle([x + 1, y - 1, x + 4, y - 1], fill=c64("lgreen"))
    if dim:
        a = np.array(im).astype(np.float32)
        a[:, :, :3] *= 0.45
        im = Image.fromarray(a.astype(np.uint8), "RGBA")
    return im


def scene_b(kind):
    if kind == "city":
        return up(city_b(), 8, 4, SCAN)
    if kind == "city_dim":                             # behind the rhythm lanes and the button runs
        return up(city_b(dim=True), 8, 4, SCAN)
    if kind == "poster_city":
        im = city_b(dim=True)
        im.alpha_composite(gz_b(mouth=2, hot=True), (2, 96))
        return up(im, 8, 4, SCAN)
    if kind in ("shore", "poster_shore"):              # the quay and its guns (the poster: the monster wading in)
        im = Image.new("RGBA", (170, 192), c64("black"))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 150, 170, 192], fill=c64("purple"))
        for y in range(154, 192, 8):
            for x in range((y * 3) % 14, 170, 14):
                d.rectangle([x, y, x + 5, y], fill=c64("lblue"))
        _par(d, 80, 96, 90, 54, 20, c64("lgrey"))
        d.rectangle([80, 150, 170, 162], fill=c64("grey"))
        for x in (112, 136, 156):                                # gun batteries on the quay
            d.rectangle([x, 104, x + 9, 110], fill=c64("green"))
            d.rectangle([x - 6, 105, x, 106], fill=c64("lgreen"))
        rnd = np.random.RandomState(3)
        for _ in range(26):
            d.point((rnd.randint(0, 170), rnd.randint(0, 80)), fill=c64("white" if rnd.rand() < 0.5 else "lgrey"))
        d.ellipse([132, 14, 148, 46], fill=c64("lgrey"))             # the moon
        d.ellipse([137, 18, 151, 44], fill=c64("black"))
        x = 86                                                       # the town behind the quay
        while x < 170:
            bw, bh = rnd.randint(8, 16), rnd.randint(12, 34)
            d.rectangle([x, 96 - bh, min(169, x + bw - 1), 96], fill=c64("dgrey"))
            for wy in range(96 - bh + 3, 93, 5):
                for wx in range(x + 2, min(168, x + bw - 2), 4):
                    if rnd.rand() < 0.4:
                        d.point((wx, wy), fill=c64("yellow"))
            x += bw + 1
        if kind == "poster_shore":
            im.alpha_composite(gz_b(mouth=2, hot=True), (2, 66))
        return up(im, 8, 4, SCAN)
    raise ValueError(kind)


def bay_sky_b():
    """The bay run's far shore: a strip of sky with the city low on it, 170 x 75 cells (tiles sideways)."""
    im = Image.new("RGBA", (170, 75), c64("black"))
    d = ImageDraw.Draw(im)
    rnd = np.random.RandomState(6)
    for _ in range(30):
        d.point((rnd.randint(0, 170), rnd.randint(0, 40)), fill=c64("white" if rnd.rand() < 0.4 else "grey"))
    x = 0
    while x < 170:
        bw, bh = rnd.randint(8, 18), rnd.randint(8, 30)
        if x + bw > 170:
            bw = 170 - x
        d.rectangle([x, 75 - bh, x + bw - 1, 75], fill=c64("dgrey" if rnd.rand() < 0.5 else "grey"))
        for wy in range(75 - bh + 3, 72, 5):
            for wx in range(x + 2, x + bw - 2, 4):
                if rnd.rand() < 0.4:
                    d.point((wx, wy), fill=c64("cyan"))
        x += bw
    return up(im, 8, 4, SCAN)


def bay_water_b():
    """The bay's water, 170 x 117 cells (tiles sideways)."""
    im = Image.new("RGBA", (170, 117), c64("blue"))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 170, 1], fill=c64("lblue"))
    for y in range(6, 117, 7):
        for x in range((y * 5) % 17, 170, 17):
            d.rectangle([x, y, x + 6, y], fill=c64("purple" if (x + y) % 2 else "lblue"))
    return up(im, 8, 4, SCAN)


def swim_b():
    """The monster swimming: head and plates above the water, a wake; 2 frames (448 x 184 a frame)."""
    out = []
    for f in (0, 1):
        full = gz_b(mouth=1 if f else 0, tail=0.3)
        im = Image.new("RGBA", (56, 46), (0, 0, 0, 0))
        im.alpha_composite(full.crop((0, 2 + f, 56, 40 + f)), (0, 0))
        d = ImageDraw.Draw(im)
        for x in range(0, 56, 4):
            d.rectangle([x + (f * 2), 38, x + 1 + (f * 2), 38], fill=c64("white"))
        d.rectangle([0, 40, 55, 41], fill=c64("lblue"))
        for x in range(2 - f, 56, 6):
            d.rectangle([x, 43, x + 2, 43], fill=c64("white"))
        out.append(up(im, 8, 4, SCAN))
    return sheet(out)


def gunboat_b():
    cv = Image.new("RGBA", (30, 16), (0, 0, 0, 0))
    d = ImageDraw.Draw(cv)
    d.polygon([(0, 9), (29, 9), (25, 14), (5, 14)], fill=c64("lgrey"))
    d.rectangle([10, 4, 20, 8], fill=c64("grey"))
    d.rectangle([13, 1, 15, 4], fill=c64("grey"))
    d.rectangle([2, 6, 10, 7], fill=c64("white"))
    d.rectangle([12, 5, 13, 6], fill=c64("cyan"))
    d.rectangle([16, 5, 17, 6], fill=c64("cyan"))
    d.rectangle([0, 15, 29, 15], fill=c64("white"))
    return up(cv, 8, 4, SCAN)                          # 240 x 64


def mine_b():
    cv = Image.new("RGBA", (10, 16), (0, 0, 0, 0))
    d = ImageDraw.Draw(cv)
    d.ellipse([1, 3, 8, 12], fill=c64("dgrey"))
    d.rectangle([4, 0, 5, 15], fill=c64("grey"))
    d.rectangle([0, 7, 9, 8], fill=c64("grey"))
    d.rectangle([4, 6, 5, 9], fill=c64("lred"))
    return up(cv, 8, 4, SCAN)                          # 80 x 64


def fire_b():
    cv = Image.new("RGBA", (10, 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(cv)
    d.ellipse([0, 0, 9, 7], fill=c64("lred"))
    d.ellipse([3, 2, 9, 5], fill=c64("yellow"))
    d.rectangle([6, 3, 8, 4], fill=c64("white"))
    return up(cv, 8, 4, SCAN)                          # 80 x 32


def barrel_b():
    cv = Image.new("RGBA", (8, 16), (0, 0, 0, 0))
    d = ImageDraw.Draw(cv)
    d.rectangle([1, 1, 6, 14], fill=c64("lgreen"))
    d.rectangle([0, 3, 7, 4], fill=c64("green"))
    d.rectangle([0, 11, 7, 12], fill=c64("green"))
    d.rectangle([3, 6, 4, 9], fill=c64("black"))
    d.rectangle([2, 7, 5, 8], fill=c64("black"))
    return up(cv, 8, 4, SCAN)                          # 64 x 64


def bomb_b():
    cv = Image.new("RGBA", (8, 18), (0, 0, 0, 0))
    d = ImageDraw.Draw(cv)
    d.polygon([(0, 0), (7, 0), (5, 4), (2, 4)], fill=c64("lgrey"))
    d.rectangle([1, 4, 6, 13], fill=c64("grey"))
    d.rectangle([1, 6, 6, 7], fill=c64("red"))
    d.polygon([(1, 13), (6, 13), (4, 17), (3, 17)], fill=c64("lred"))
    return up(cv, 8, 4, SCAN)                          # 64 x 72


# ---- PAD-1711's second pass: things that move, and the HUD's frames ---------------------------------------------
def clouds_a(mood="dusk"):
    """A strip of clouds that drifts over the sky (1360 x 360, tiles sideways)."""
    im = Image.new("RGBA", (340, 90), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    rnd = np.random.RandomState(12)
    c = {"dusk": (255, 170, 190), "night": (70, 60, 120), "fire": (255, 150, 90)}[mood]
    c2 = tuple(min(255, v + 36) for v in c)
    for _ in range(8):
        x, y, w = rnd.randint(0, 280), rnd.randint(10, 80), rnd.randint(26, 58)
        d.rectangle([x, y, x + w, y + 2], fill=c + (255,))
        d.rectangle([x + 5, y - 2, x + w - 8, y - 1], fill=c2 + (255,))
        d.rectangle([x + 10, y - 4, max(x + 11, x + w - 20), y - 3], fill=c2 + (255,))
    return up(im)


def fire_a():
    """A building fire, 3 frames (56 x 72 a frame)."""
    out = []
    for f in range(3):
        cv = Cv(14, 18)
        h = (0, 2, 1)[f]
        cv.ell(1, 9, 13, 18, (30, 26, 34, 255))
        cv.poly([(2, 16), (4, 6 - h), (6, 11), (8, 3 + h), (10, 10), (12, 5 - h), (12, 16)], (255, 120, 30, 255))
        cv.poly([(4, 16), (6, 9 + h), (7, 12), (9, 7 - h), (10, 16)], (255, 210, 80, 255))
        cv.poly([(6, 16), (7, 12 + h), (8, 16)], (255, 250, 210, 255))
        out.append(up(cv.im))
    return sheet(out)


def flare_a(col=(110, 220, 255)):
    """Where the breath lands: 3 frames of a burning point (120 x 120 a frame)."""
    out = []
    for f in range(3):
        cv = Cv(30, 30)
        r = (9, 11, 8)[f]
        for a in range(0, 360, 45):
            ang = math.radians(a + f * 15)
            cv.line([(15, 15), (15 + (r + 4) * math.cos(ang), 15 + (r + 4) * math.sin(ang))], col + (255,))
        cv.ell(15 - r, 15 - r, 15 + r, 15 + r, col + (255,))
        cv.ell(15 - r + 3, 15 - r + 3, 15 + r - 3, 15 + r - 3, (255, 255, 255, 255))
        cv.d.ellipse([3, 3, 26, 26], outline=(255, 255, 255, 255))
        out.append(up(cv.im))
    return sheet(out)


def beam_a(kind="blue"):
    """A beam, 2 frames of flicker (880 x 56 a frame): the breath, or the machine's ray."""
    cols = [(40, 110, 255), (120, 210, 255), (255, 255, 255)] if kind == "blue" else [(210, 40, 30), (255, 150, 60), (255, 250, 220)]
    out = []
    for f in range(2):
        im = Image.new("RGBA", (220, 14), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for x in range(220):
            w = 5 + ((x // 6 + f) % 2)
            d.line([(x, 7 - w), (x, 7 + w)], fill=cols[0] + (255,))
            d.line([(x, 7 - w + 2), (x, 7 + w - 2)], fill=cols[1] + (255,))
            d.line([(x, 6 - (f + x // 9) % 2), (x, 8)], fill=cols[2] + (255,))
        out.append(up(im))
    return sheet(out)


def clash_a():
    """Where the two beams meet, 3 frames (176 x 176)."""
    out = []
    for f in range(3):
        cv = Cv(44, 44)
        r = (12, 15, 13)[f]
        for a in range(0, 360, 30):
            ang = math.radians(a + f * 10)
            cv.line([(22, 22), (22 + 21 * math.cos(ang), 22 + 21 * math.sin(ang))], (255, 255, 255, 255))
        cv.ell(22 - r, 22 - r, 22 + r, 22 + r, (255, 220, 120, 255))
        cv.ell(22 - r + 3, 22 - r + 3, 22 + r - 3, 22 + r - 3, (255, 255, 255, 255))
        out.append(up(cv.im))
    return sheet(out)


def tower_sheet_a():
    """The block of flats going over, 4 frames (400 x 600 a frame; its foot at the frame's foot, left)."""
    out = []
    for lean in (0, 9, 19, 30):
        t = tower_a(lean=lean, cracked=lean > 0)
        fr = Image.new("RGBA", (100, 150), (0, 0, 0, 0))
        fr.alpha_composite(t, (0, 0))
        out.append(up(fr))
    return sheet(out)


def portrait(look):
    """The monster's head in a box, for the HUD's corner (88 x 88)."""
    if look == "a":
        g = gz_a(mouth=1)
        box = Image.new("RGBA", (22, 22), (36, 110, 200, 255))
        box.alpha_composite(g.crop((104, 2, 142, 40)).resize((20, 20), Image.NEAREST), (1, 1))
        d = ImageDraw.Draw(box)
        d.rectangle([0, 0, 21, 21], outline=(240, 240, 250, 255))
        return up(box)
    g = gz_b(mouth=1)
    box = Image.new("RGBA", (11, 22), c64("blue"))
    box.alpha_composite(g.crop((39, 1, 49, 21)).resize((9, 20), Image.NEAREST), (1, 1))
    d = ImageDraw.Draw(box)
    d.rectangle([0, 0, 10, 21], outline=c64("lblue"))
    return up(box, 8, 4, SCAN)


def hud_top(look):
    """The strip the HUD's top row stands on (1360 x 108), the portrait at its left."""
    if look == "a":
        im = Image.new("RGBA", (340, 27), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, 339, 24], fill=(12, 12, 28, 215))
        d.rectangle([0, 25, 339, 25], fill=(240, 200, 80, 255))
        d.rectangle([0, 26, 339, 26], fill=(20, 16, 30, 255))
        out = up(im)
    else:
        im = Image.new("RGBA", (170, 27), c64("black"))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 25, 169, 25], fill=c64("lblue"))
        d.rectangle([0, 26, 169, 26], fill=c64("blue"))
        out = up(im, 8, 4, SCAN)
    out.alpha_composite(portrait(look), (12, 8))
    return out


def hud_foot(look, slots=(340, 680, 1020)):
    """The strip the button prompts stand on (1360 x 72): a framed place for each button's word."""
    if look == "a":
        im = Image.new("RGBA", (340, 18), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 1, 339, 17], fill=(12, 12, 28, 225))
        d.rectangle([0, 0, 339, 0], fill=(240, 200, 80, 255))
        for x in slots:
            cx = x // 4
            d.rectangle([cx - 36, 3, cx + 36, 15], fill=(26, 30, 56, 255), outline=(150, 160, 200, 255))
            d.point((cx - 36, 3), fill=(12, 12, 28, 255))
            d.point((cx + 36, 3), fill=(12, 12, 28, 255))
            d.point((cx - 36, 15), fill=(12, 12, 28, 255))
            d.point((cx + 36, 15), fill=(12, 12, 28, 255))
        return up(im)
    im = Image.new("RGBA", (170, 18), c64("black"))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, 169, 0], fill=c64("lblue"))
    for x in slots:
        cx = x // 8
        d.rectangle([cx - 18, 3, cx + 18, 15], outline=c64("blue"))
    return up(im, 8, 4, SCAN)


def guns_b():
    """The quay's guns firing, 2 frames (a strip over the shore picture's batteries; 640 x 64)."""
    out = []
    for f in (0, 1):
        im = Image.new("RGBA", (80, 16), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for i, x in enumerate((26, 50, 70)):
            if (i + f) % 2 == 0:
                d.rectangle([x - 12, 8, x - 7, 10], fill=c64("white"))
                d.rectangle([x - 16, 7, x - 12, 11], fill=c64("yellow"))
                d.rectangle([x - 20, 8, x - 17, 10], fill=c64("lred"))
        out.append(up(im, 8, 4, SCAN))
    return sheet(out)


def moon_b():
    im = Image.new("RGBA", (20, 34), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([0, 0, 17, 33], fill=c64("lgrey"))
    d.ellipse([6, 3, 21, 31], fill=c64("black"))
    return up(im, 8, 4, SCAN)


# ---- the clips, drawn as the games are (no soft glow: 340 x 192 pictures shown twice their size) ------------------
def pixel_clip(path, scene, title, sub, accent, font_path, mood="intro", look="a", seconds=2.6, fps=30):
    """A title card in the look of its mode: black bars close in, the title's letters drop one by one and land with
    a jolt, the line under it is typed out, the picture is wiped away in blinds at the end. Look B opens on a tape
    loader's striped border. ``mood``: intro, won (the colours cycle) or lost (the picture goes grey and red)."""
    import shutil
    import subprocess
    from PIL import ImageFont
    Wc, Hc = 340, 192
    base = scene.convert("RGB").resize((Wc, Hc), Image.NEAREST).convert("RGBA")
    if mood == "lost":
        g = np.array(base.convert("L")).astype(np.float32)
        base = Image.fromarray(np.dstack([np.clip(g * 1.1, 0, 255), g * 0.45, g * 0.45, np.full(g.shape, 255)]).astype(np.uint8), "RGBA")
    dark = Image.new("RGBA", (Wc, Hc), (0, 0, 0, 130))
    size = 24
    big = ImageFont.truetype(font_path, size)
    while size > 8 and big.getlength(title) > Wc - 16:
        size -= 8
        big = ImageFont.truetype(font_path, size)
    small = ImageFont.truetype(font_path, 8)
    while small.getlength(sub) > Wc - 8:
        sub = sub[:-1]

    def text(img, xy, word, font, fill):
        mask = Image.new("L", img.size, 0)
        ImageDraw.Draw(mask).text(xy, word, font=font, fill=255)
        mask = mask.point(lambda v: 255 if v > 110 else 0)
        img.paste(Image.new("RGBA", img.size, fill), (0, 0), mask)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    ff = subprocess.Popen([shutil.which("ffmpeg"), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "680x384",
                           "-r", str(fps), "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", "20", "-pix_fmt", "yuv420p",
                           "-movflags", "+faststart", path], stdin=subprocess.PIPE)
    n = int(seconds * fps)
    tw = big.getlength(title)
    adv = tw / max(1, len(title))
    x0, y0 = int((Wc - tw) / 2), 62 if size >= 24 else 70
    stripes = [c64(k) for k in ("lblue", "yellow", "cyan", "red", "blue", "lgreen")]
    for i in range(n):
        t = i / fps
        fr = Image.alpha_composite(base, dark)
        d = ImageDraw.Draw(fr)
        jolt = 0
        for k, ch in enumerate(title):                               # each letter drops in 0.12 s, 0.05 s apart
            ts = 0.25 + k * 0.05
            if t < ts:
                continue
            u = min(1.0, (t - ts) / 0.12)
            y = int(-size + (y0 + size) * u * u)
            if 0 <= t - ts - 0.12 < 0.07:
                jolt = 2
            col = (255, 255, 255, 255)
            if mood == "won" and int(t * 10 + k) % 3 == 0:
                col = accent + (255,)
            text(fr, (x0 + int(k * adv) + 2, y + 2), ch, big, (0, 0, 0, 255))
            text(fr, (x0 + int(k * adv), y), ch, big, col)
        t_sub = 0.25 + len(title) * 0.05 + 0.25
        if t > t_sub:
            shown = sub[:int((t - t_sub) / 0.025)]
            sw = small.getlength(sub)
            d.rectangle([int((Wc - sw) / 2) - 4, y0 + size + 8, int((Wc + sw) / 2) + 3, y0 + size + 20], fill=(0, 0, 0, 255))
            text(fr, (int((Wc - sw) / 2), y0 + size + 10), shown, small, accent + (255,))
        if jolt:
            fr = fr.transform(fr.size, Image.Transform.AFFINE, (1, 0, 0, 0, 1, -jolt))
            d = ImageDraw.Draw(fr)
        bar = int(min(1.0, t / 0.25) * 20)                             # the black bars close in
        if bar:
            d.rectangle([0, 0, Wc, bar - 1], fill=(0, 0, 0, 255))
            d.rectangle([0, Hc - bar, Wc, Hc], fill=(0, 0, 0, 255))
        if look == "b" and t < 0.3:                                   # the loader's striped border
            for y in range(0, Hc, 4):
                d.rectangle([0, y, Wc, y + 3], fill=stripes[(y // 4 + i * 3) % len(stripes)])
        elif look == "a" and t < 0.1:
            fr = Image.alpha_composite(fr, Image.new("RGBA", fr.size, (255, 255, 255, 220)))
            d = ImageDraw.Draw(fr)
        end = seconds - 0.3
        if t > end:                                                   # wiped away in blinds
            k = (t - end) / 0.3
            for y in range(0, Hc, 12):
                d.rectangle([0, y, Wc, y + int(12 * k)], fill=(0, 0, 0, 255))
        ff.stdin.write(fr.convert("RGB").resize((680, 384), Image.NEAREST).tobytes())
    ff.stdin.close()
    if ff.wait():
        raise SystemExit("ffmpeg failed on " + path)
