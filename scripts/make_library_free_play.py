#!/usr/bin/env python3
"""Make the Mod library's first pack, "Free Play tonight" (PAD-2287): one attract page for Stern Spike 2,
drawn here dot by dot with letters of its own, so nothing in it is anyone else's.

    python scripts/make_library_free_play.py          # draws it and lists it in modlibrary/
"""

import json
import os
import random
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]

import mod_library as library   # noqa: E402 - the script beside this one

from pinball_decryptor import __version__   # noqa: E402
from pinball_decryptor.core import modpack   # noqa: E402

COLS, ROWS, PITCH = 136, 76, 10
SIZE = (1366, 768)
LETTERS = {
    "F": "#### #    #    ###  #    #    #    ", "R": "###  #  # #  # ###  # #  #  # #  # ",
    "E": "#### #    #    ###  #    #    #### ", "P": "###  #  # #  # ###  #    #    #    ",
    "L": "#    #    #    #    #    #    #### ", "A": " ##  #  # #  # #### #  # #  # #  # ",
    "Y": "#   ##   # # #   #    #    #    #  ", "T": "#####  #    #    #    #    #    #  ",
    "O": " ### #   ##   ##   ##   ##   # ### ", "N": "#   ###  ## # ##  ###   ##   ##   #",
    "I": " ###   #    #    #    #    #   ### ", "G": " ### #   ##    # ####   ##   # ### ",
    "H": "#   ##   ##   #######   ##   ##   #", "S": " ### #   ##     ###     ##   # ### ",
}


def cells(ch):
    m = LETTERS[ch]
    w = max((i % 5 for i, c in enumerate(m) if c == "#")) + 1
    return w, [(i % 5, i // 5) for i, c in enumerate(m) if c == "#"]


def write(dots, text, top, sx, sy, shade, gap=1):
    """Put *text* on the dots, centered, each letter dot *sx* by *sy* dots."""
    width = sum((cells(c)[0] + gap) * sx if c != " " else 3 * sx for c in text) - gap * sx
    x = (COLS - width) // 2
    for c in text:
        if c == " ":
            x += 3 * sx
            continue
        w, on = cells(c)
        for cx, cy in on:
            for dx in range(sx):
                for dy in range(sy):
                    dots[(x + cx * sx + dx, top + cy * sy + dy)] = shade(cy * sy + dy, 7 * sy)
        x += (w + gap) * sx


def draw():
    """The page: a dot-matrix display, amber on black."""
    from PIL import Image, ImageDraw
    dots = {}
    rnd = random.Random(2287)
    for _ in range(70):                             # a few faint stars behind the words
        dots[(rnd.randrange(4, COLS - 4), rnd.randrange(4, ROWS - 4))] = rnd.choice((0.16, 0.24, 0.34))
    write(dots, "FREE PLAY", 10, 2, 4, lambda y, h: 1.0 if y < h * 0.45 else 0.82 if y < h * 0.75 else 0.62)
    write(dots, "TONIGHT", 44, 2, 2, lambda y, h: 0.62)
    write(dots, "PRESS START", 63, 1, 1, lambda y, h: 1.0)
    ring = ([(x, y) for x in range(1, COLS - 1) for y in (1, 2, ROWS - 3, ROWS - 2)]
            + [(x, y) for y in range(1, ROWS - 1) for x in (1, 2, COLS - 3, COLS - 2)])
    for x, y in ring:                               # marquee bulbs, two dots square, every other one lit
        dots[(x, y)] = 0.9 if ((x - 1) // 2 + (y - 1) // 2) % 2 == 0 else 0.22
    up = 3
    im = Image.new("RGB", (SIZE[0] * up, SIZE[1] * up), (7, 4, 2))
    d = ImageDraw.Draw(im)
    ox, oy = (SIZE[0] - COLS * PITCH) / 2, (SIZE[1] - ROWS * PITCH) / 2
    for y in range(ROWS):
        for x in range(COLS):
            v = dots.get((x, y), 0.07)
            cx, cy, r = (ox + (x + .5) * PITCH) * up, (oy + (y + .5) * PITCH) * up, PITCH * 0.42 * up
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(int(255 * v), int(134 * v), int(22 * v * v)))
    return im.resize(SIZE, Image.LANCZOS)


def make(folder):
    page = os.path.join(folder, "free_play_tonight.png")
    draw().save(page, optimize=True)
    rec, files, _gone = modpack.pack_attract({"champions": True, "items": [
        {"kind": "photo", "file": page, "text": "", "seconds": 8, "entry": 0, "where": "after"}]})
    path = os.path.join(folder, "pack.zip")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for src, member in files:
            z.write(src, member)
        z.writestr(modpack.MANIFEST_NAME, json.dumps({
            "format": 2, "file_count": 0, "total_bytes": 0, "files": [], "card_files": [],
            "app_version": __version__, "extras": {"attract_items": rec}}))
    return page, path


def main():
    with tempfile.TemporaryDirectory(prefix="pad-library-") as tmp:
        page, path = make(tmp)
        return library.main([
            "add", path, "--id", "free-play-tonight", "--name", "Free Play tonight",
            "--author", "PAD", "--maker", "stern", "--era", "spike2", "--games", "Stern Spike 2 games",
            "--needs", "attract", "--preview", page, "--added", "2026-12-22",
            "--about", "Adds a page to the attract show that tells your guests the game is on free play. "
                       "It looks like an old dot-matrix display.",
            "--note", "Replaces any attract items already in the project. A card with attract items keeps "
                      "its scores on the machine, so they do not go to Insider Connected. It does not turn "
                      "free play on: that is a setting in the machine's own menu."])


if __name__ == "__main__":
    sys.exit(main())
