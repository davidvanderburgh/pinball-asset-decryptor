"""The boot menu of a Stern Spike 1 card or a Chicago Gaming remake, dot for dot (PAD-2514).

The machine draws it with core/video_mode/engine/pb_menu.h on its 128 x 32 dots, in shades 0 to 15.  ``draw`` is that
file's pb_draw() with the menu at rest.  The letters are read from the headers the machine's menu is compiled from.
"""
import functools
import os
import re

W, H = 128, 32
TEXT = 47                                       # pb_menu.h's PB_TEXT less its end mark
HEADING = "PICK A GAME"
_ENGINE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "core", "video_mode", "engine")
_GLYPH = re.compile(r"\{\s*'(\\?.)',\s*(\d+),\s*\{([^}]*)\}\s*\}")


@functools.lru_cache(maxsize=1)
def letters():
    """``{character: (width, rows)}``, each row's bits from 0x10 at the left"""
    out = {}
    for name in ("vm_total.h", "vm_words.h"):   # the second's letters win, as in r_glyph()
        with open(os.path.join(_ENGINE, name), encoding="utf-8") as f:
            for c, w, rows in _GLYPH.findall(f.read()):
                out[c[-1]] = (int(w), [int(x, 16) for x in rows.split(",")])
    return out


def _glyph(c):
    return letters().get(c.upper() if "a" <= c <= "z" else c) or letters()[" "]


def width(s, k):
    return max(0, sum((_glyph(c)[0] + 1) * k for c in s) - k)


def _words(dots, s, x, y, k, shade):
    for c in s:
        w, rows = _glyph(c)
        for r, bits in enumerate(rows):
            for col in range(w):
                if bits & (0x10 >> col):
                    for j in range(k):
                        for i in range(k):
                            px, py = x + col * k + i, y + r * k + j
                            if 0 <= px < W and 0 <= py < H:
                                dots[py][px] = shade
        x += (w + 1) * k


def draw(title, sub, heading, secs, n):
    """32 strings of 128 hex digits: the menu on a version called *title*, one of *n*, *secs* before it starts"""
    title, sub = title[:TEXT], sub[:TEXT]
    dots = [[0] * W for _ in range(H)]
    side = 8 if n > 1 else 1
    room = W - 2 * side
    k = 2 if width(title, 2) <= room else 1
    w = width(title, k)
    _words(dots, title, side if w > room else (W - w) // 2, 10 if k == 2 else 13, k, 15)
    if sub:
        _words(dots, sub, int((W - width(sub, 1)) / 2), 25, 1, 6)
    if n > 1:
        for y in range(9):
            d = abs(4 - y)
            for x in range(7):
                dots[12 + y][x] = dots[12 + y][W - 1 - x] = 9 if d <= x < 5 else 0
    _words(dots, (heading.strip() or HEADING)[:TEXT], 1, 0, 1, 9)
    if secs:
        left = str(max(0, min(int(secs), 999)))
        _words(dots, left, W - 1 - width(left, 1), 0, 1, 15 if secs <= 5 else 9)
    return ["".join("%x" % v for v in row) for row in dots]
