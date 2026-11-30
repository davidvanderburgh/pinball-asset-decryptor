#!/usr/bin/env python3
"""pbiomedia.py - stand-ins for the factory media an update does not carry
(PAD-1735), the way prepare.sh fills in missing fonts.

    pbiomedia.py fill <dir> <out> <clip> <layer>...

<dir> is the title's folder under game/ (abba), <out> the layer to write
(game/<dir>/media/... under it), <clip> the stand-in video (made once by
prepare.sh, or "" for none), <layer>... the build's layers top-most first.
Prints one line per kind of stand-in.

Why: a "full" update carries only what changed since the factory image.
ABBA's pbap141.upd lacks 288 of the 486 media files its vidprog names -
every attract video (media/Animations/amode), most mode videos, and the two
glyph maps of its sprite fonts (Score_Sprite/abba_main.sprites,
boring40/boring40.sprites) - so the machine boots, plays and scores while
its one LCD stays black.  Missing pictures are harmless (vidprog logs them
and goes on); these are not:

* **videos**: vidprog starts GStreamer inside the first video that opens
  ("can't play video, GStreamer not inited" after that), and attract is
  nothing but videos.  Each missing one becomes <clip>: a few seconds of a
  dark screen saying it stands in, H.264 like the game's own.
* **glyph maps** (``*.sprites``, DarkFunction Editor's XML, read by
  FontSheet::parse_xml_element: ``<spr name="0" x= y= w= h=/>`` elements,
  the first letter of ``name`` the character): written from the glyph
  image they go with, found by its shape - glyphs in rows, left to right -
  in the update's own picture (boring_40_C.png beside boring40.sprites;
  picsfont/abba_main/abba_main.png for abba_main.sprites).
* **a glyph map's pictures** (Score_Sprite/SCORE_SPRITE_C.png...) that are
  missing too: the same glyph image, the one font the map was made from.
"""
import os
import re
import shutil
import struct
import sys
import zlib

#: The characters a glyph sheet holds, in reading order, by how many glyphs
#: it has.  PB's sheets: score digits (abba_main: 0-9 and the thousands
#: comma) and a caps font (boring_40: A-Z, 0-9, ", . / \\ :").
SHEETS = {
    10: "0123456789",
    11: "0123456789,",
    12: "0123456789,.",
    26: "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    36: "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
    41: "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789,./\\:",
}

#: A pixel is part of a glyph from this alpha up (a glow fades out below it).
ALPHA_MIN = 24

MEDIA_RE = re.compile(rb"^(?:Animations|pics|picsfont)/[\x21-\x7e]+\.(?:mp4|png|sprites)$")


def named_media(prog):
    """The media paths (relative to media/) a program names, sorted."""
    with open(prog, "rb") as f:
        data = f.read()
    out = set()
    for run in re.findall(rb"[\x20-\x7e]{6,}", data):
        if MEDIA_RE.match(run):
            out.add(run.decode("ascii"))
    return sorted(out)


def find(layers, d, rel):
    """The first layer's copy of game/<d>/media/<rel>, else None."""
    for layer in layers:
        p = os.path.join(layer, "game", d, "media", rel)
        if os.path.exists(p):
            return p
    return None


def listdir(layers, d, rel):
    """The names in game/<d>/media/<rel> across every layer."""
    out = set()
    for layer in layers:
        p = os.path.join(layer, "game", d, "media", rel)
        if os.path.isdir(p):
            out.update(os.listdir(p))
    return sorted(out)


def read_png_alpha(path):
    """(width, height, rows of alpha bytes) of an 8-bit non-interlaced PNG.
    Grey/RGB without alpha read as opaque where not black."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat, hdr = 8, [], None
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if kind == b"IHDR":
            hdr = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
        pos += 12 + n
    w, h, depth, ctype, _c, _f, interlace = hdr
    if depth != 8 or interlace or ctype not in (0, 2, 4, 6):
        raise ValueError("unsupported PNG (depth %d, type %d)" % (depth, ctype))
    bpp = {0: 1, 2: 3, 4: 2, 6: 4}[ctype]
    raw = zlib.decompress(b"".join(idat))
    stride = w * bpp
    prev = bytearray(stride)
    rows = []
    i = 0
    for _y in range(h):
        ft = raw[i]
        line = bytearray(raw[i + 1:i + 1 + stride])
        i += 1 + stride
        if ft == 1:
            for x in range(bpp, stride):
                line[x] = (line[x] + line[x - bpp]) & 255
        elif ft == 2:
            for x in range(stride):
                line[x] = (line[x] + prev[x]) & 255
        elif ft == 3:
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                line[x] = (line[x] + ((a + prev[x]) >> 1)) & 255
        elif ft == 4:
            for x in range(stride):
                a = line[x - bpp] if x >= bpp else 0
                b = prev[x]
                c = prev[x - bpp] if x >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
                line[x] = (line[x] + pr) & 255
        prev = line
        if ctype in (4, 6):
            rows.append(bytes(line[bpp - 1::bpp]))
        else:
            rows.append(bytes(255 if any(line[x:x + bpp]) else 0
                              for x in range(0, stride, bpp)))
    return w, h, rows


def _runs(flags, gap=1):
    """[(start, end)] of the True runs in flags, runs closer than gap joined."""
    out = []
    for i, on in enumerate(flags):
        if not on:
            continue
        if out and i - out[-1][1] <= gap:
            out[-1][1] = i + 1
        else:
            out.append([i, i + 1])
    return [tuple(r) for r in out]


def glyph_boxes(w, h, rows):
    """The glyphs of a sheet in reading order: [(x, y, w, h)].  Rows of
    glyphs are bands of opaque lines; a glyph is a run of opaque columns in
    its band.  Every glyph of a sheet gets the same height from its band's
    top, so they share a top line and a comma keeps its drop."""
    lit = [any(a >= ALPHA_MIN for a in r) for r in rows]
    bands = [b for b in _runs(lit, gap=3) if b[1] - b[0] >= 3]
    if not bands:
        return []
    tall = max(b1 - b0 for b0, b1 in bands)
    out = []
    for b0, b1 in bands:
        cols = [any(rows[y][x] >= ALPHA_MIN for y in range(b0, b1)) for x in range(w)]
        top = min(b0, h - tall)
        for x0, x1 in _runs(cols, gap=1):
            if x1 - x0 >= 2:
                out.append((x0, top, x1 - x0, tall))
    return out


def sprites_xml(image_name, w, h, boxes, chars):
    """A DarkFunction Editor .sprites document for these glyphs."""
    lines = ['<?xml version="1.0"?>',
             '<!-- stand-in made by the PAD rig (pbiomedia.py): not the factory file -->',
             '<img name="%s" w="%d" h="%d">' % (image_name, w, h),
             '<definitions>', '<dir name="/">']
    for ch, (x, y, bw, bh) in zip(chars, boxes):
        lines.append('<spr name="%s" x="%d" y="%d" w="%d" h="%d"/>'
                     % ({"&": "&amp;", "<": "&lt;", '"': "&quot;"}.get(ch, ch), x, y, bw, bh))
    lines += ["</dir>", "</definitions>", "</img>", ""]
    return "\n".join(lines)


def glyph_image(layers, d, rel, named):
    """The glyph image a missing <rel>.sprites goes with: a picture the
    program names beside it, else any picture beside it, else
    picsfont/<stem>/<stem>.png (PB keeps a font's sheet there too)."""
    folder = os.path.dirname(rel)
    for n in named:
        if os.path.dirname(n) == folder and n.endswith(".png"):
            p = find(layers, d, n)
            if p:
                return p
    for n in listdir(layers, d, folder):
        if n.lower().endswith(".png"):
            return find(layers, d, folder + "/" + n)
    stem = os.path.splitext(os.path.basename(rel))[0]
    for cand in ("picsfont/%s/%s.png" % (stem, stem), "picsfont/%s.png" % stem):
        p = find(layers, d, cand)
        if p:
            return p
    return None


def _place(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def fill(d, out, clip, layers):
    """Write the stand-ins into <out>; return the report lines."""
    prog = next((p for p in (os.path.join(l, "game", d, "vidprog") for l in layers)
                 if os.path.isfile(p)), None)
    if not prog:
        return []
    named = named_media(prog)
    missing = [n for n in named if not find(layers, d, n)]
    base = os.path.join(out, "game", d, "media")
    report = []
    sheets = {}                         # folder -> glyph image a new map uses
    for rel in (n for n in missing if n.endswith(".sprites")):
        img = glyph_image(layers, d, rel, named)
        if not img:
            report.append("glyphs %s: no glyph image for it" % rel)
            continue
        try:
            w, h, rows = read_png_alpha(img)
        except (ValueError, OSError, zlib.error) as e:
            report.append("glyphs %s: %s unreadable (%s)" % (rel, os.path.basename(img), e))
            continue
        boxes = glyph_boxes(w, h, rows)
        chars = SHEETS.get(len(boxes))
        if not chars:
            report.append("glyphs %s: %d glyphs in %s, not a sheet this rig knows"
                          % (rel, len(boxes), os.path.basename(img)))
            continue
        dst = os.path.join(base, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w", encoding="ascii") as f:
            f.write(sprites_xml(os.path.basename(img), w, h, boxes, chars))
        sheets[os.path.dirname(rel)] = img
        report.append("glyphs %s: STAND-IN, %d glyphs (%s) from %s"
                      % (rel, len(boxes), chars, os.path.basename(img)))
    pics = [n for n in missing if n.endswith(".png") and os.path.dirname(n) in sheets]
    for rel in pics:
        _place(sheets[os.path.dirname(rel)], os.path.join(base, rel))
    if pics:
        report.append("glyph pictures: %d STAND-IN (%s)" % (
            len(pics), ", ".join(os.path.basename(p) for p in pics)))
    vids = [n for n in missing if n.endswith(".mp4")]
    if vids and clip and os.path.isfile(clip):
        for rel in vids:
            _place(clip, os.path.join(base, rel))
        amode = sum(1 for v in vids if "/amode/" in v)
        report.append("videos: %d STAND-IN of %d named (%d attract)"
                      % (len(vids), sum(1 for n in named if n.endswith(".mp4")), amode))
    elif vids:
        report.append("videos: %d missing, no stand-in clip" % len(vids))
    left = len(missing) - len(vids) - len(pics) - len(sheets)
    if left:
        report.append("pictures: %d missing (vidprog goes on without them)" % left)
    return report


def main(argv):
    if len(argv) < 5 or argv[0] != "fill":
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    for line in fill(argv[1], argv[2], argv[3], argv[4:]):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
