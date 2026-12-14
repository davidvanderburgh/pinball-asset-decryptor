"""PAD-2107: the look of the Barrels of Fun MODE SELECT list (tools/padvm/padvm_select.h).

    python tools/padvm/make_select_look.py [<generated frame.png>]

Two things come out of it, both checked in:

  select_panel.png       the list's frame: a picture made with the local image generator (Z-Image-Turbo, Apache 2.0,
                         see PROMPT), cropped to the frame, the black around it made clear. Its inner box (where the
                         words go) is in select_panel.json. video_modes.build writes it to $PADVM_DIR as
                         _select_panel.rgba; with no such file the runtime draws its plain panel.
  padvm_select_font.h    the words' letters: IBM Plex Sans Condensed SemiBold (SIL OFL, the app's own web font),
                         capitals, digits and the punctuation a mode name uses, as 8-bit coverage at FONT_PX.

With no argument only the font is made again (the frame picture stays as it is).
"""
from __future__ import annotations

import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONT = os.path.join(HERE, "..", "..", "pinball_decryptor", "webui", "static", "fonts",
                    "ibm-plex-sans-condensed-latin-600-normal.woff2")
FONT_PX = 56
CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -!?.,:'&/()+#\"%*"
#: the prompt the frame was made from (seed 6, 960 x 544, 9 steps); kept so the look can be made again
PROMPT = ("sci-fi arcade game menu window, front view, symmetrical, beveled dark gunmetal frame with a thin warm amber "
          "glowing edge light and small riveted corner plates, empty very dark navy-black glass centre with faint "
          "diagonal glare, black background, clean flat UI asset, no text, no letters, no numbers, no icons")


def make_panel(src):
    im = Image.open(src).convert("RGB")
    W, H = im.size
    lum = im.convert("L")
    # the black around the frame: flood it from the corners (the frame is a closed ring, so it stops there)
    mask = Image.new("L", (W, H), 255)
    seen = lum.point(lambda v: 255 if v < 18 else 0)
    for c in ((0, 0), (W - 1, 0), (0, H - 1), (W - 1, H - 1)):
        ImageDraw.floodfill(seen, c, 128)
    out_px = seen.point(lambda v: 255 if v == 128 else 0)
    mask.paste(0, mask=out_px)
    box = mask.getbbox()
    rgba = im.copy()
    rgba.putalpha(mask)
    rgba = rgba.crop(box)
    # the inner box: the amber glow's inside edge, found along the middle row and column
    pr = rgba.convert("RGB")
    w, h = pr.size

    def glow(x, y):
        r, g, b = pr.getpixel((x, y))
        return r > 150 and r > b + 60
    mid_y, mid_x = h // 2, w // 2
    xs = [x for x in range(w) if glow(x, mid_y)]
    ys = [y for y in range(h) if glow(mid_x, y)]
    left = max(x for x in xs if x < mid_x) + 1
    right = min(x for x in xs if x > mid_x) - 1
    top = max(y for y in ys if y < mid_y) + 1
    bottom = min(y for y in ys if y > mid_y) - 1
    rgba.save(os.path.join(HERE, "select_panel.png"), optimize=True)
    with open(os.path.join(HERE, "select_panel.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump({"inner": [left, top, right, bottom], "size": [w, h], "prompt": PROMPT}, f, indent=1)
        f.write("\n")
    print("panel %dx%d inner %s" % (w, h, (left, top, right, bottom)))


def make_font():
    font = ImageFont.truetype(FONT, FONT_PX)
    asc, desc = font.getmetrics()
    rows, glyphs, data = asc + desc, [], []
    for ch in CHARS:
        adv = int(round(font.getlength(ch)))
        img = Image.new("L", (max(adv, 1) + 8, rows + 8), 0)
        ImageDraw.Draw(img).text((4, 4), ch, font=font, fill=255)
        bb = img.getbbox()
        if bb is None:
            glyphs.append((ch, adv, 0, 0, 0, 0, len(data)))
            continue
        g = img.crop(bb)
        glyphs.append((ch, adv, bb[0] - 4, bb[1] - 4, g.size[0], g.size[1], len(data)))
        data.extend(g.tobytes())
    lines = ["/* made by tools/padvm/make_select_look.py: IBM Plex Sans Condensed SemiBold (SIL Open Font License 1.1,",
             " * pinball_decryptor/webui/static/fonts/OFL.txt), %d px, 8-bit coverage. Do not edit. */" % FONT_PX,
             "#define SELF_PX %d" % FONT_PX, "#define SELF_ROWS %d" % rows, "#define SELF_ASC %d" % asc,
             "typedef struct { char c; short adv, x, y, w, h; int at; } self_glyph;",
             "static const self_glyph SELF_GLYPHS[] = {"]
    for ch, adv, x, y, w, h, at in glyphs:
        lines.append("    {%s, %d, %d, %d, %d, %d, %d}," % ("'\\''" if ch == "'" else "'\"'" if ch == '"' else
                                                       "'%s'" % ch, adv, x, y, w, h, at))
    lines.append("};")
    lines.append("static const unsigned char SELF_DATA[%d] = {" % max(len(data), 1))
    for i in range(0, len(data), 32):
        lines.append("    " + ",".join(str(v) for v in data[i:i + 32]) + ",")
    lines.append("};")
    with open(os.path.join(HERE, "padvm_select_font.h"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print("font %d glyphs, %d bytes" % (len(glyphs), len(data)))


if __name__ == "__main__":
    if len(sys.argv) > 1:
        make_panel(sys.argv[1])
    make_font()
