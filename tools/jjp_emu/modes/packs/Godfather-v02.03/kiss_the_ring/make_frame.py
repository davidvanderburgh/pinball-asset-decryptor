#!/usr/bin/env python3
"""ktr_frame.png - the frame the Kiss the Ring mode draws over JJP's own clip (PAD-1948).

JJP's Kiss the Ring clips are its attract status screen: the ring and the title in the middle, and
down both sides what the mode was to ask for (Honor, Baptism, Territories, Influence).  Our mode
shows the clip while it runs, so this frame darkens the two sides and leaves the middle clear.
It is a mask, not art: two soft-edged dark bands.   python make_frame.py  (needs Pillow)
"""
import os
from PIL import Image

W, H = 1360, 768
CLEAR_L, CLEAR_R, FEATHER = 430, 930, 80      # the ring and its title sit between these


def alpha_at(x):
    if x < CLEAR_L - FEATHER or x > CLEAR_R + FEATHER:
        return 255
    if CLEAR_L <= x <= CLEAR_R:
        return 0
    d = (CLEAR_L - x) if x < CLEAR_L else (x - CLEAR_R)
    t = d / FEATHER
    return int(255 * t * t * (3 - 2 * t))


def main():
    row = bytes(alpha_at(x) for x in range(W))
    a = Image.frombytes("L", (W, 1), row).resize((W, H))
    im = Image.new("RGBA", (W, H), (6, 4, 2, 255))
    im.putalpha(a)
    im.save(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ktr_frame.png"), optimize=True)


if __name__ == "__main__":
    main()
