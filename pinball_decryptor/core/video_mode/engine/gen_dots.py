"""Write vm_dots_tables.h (PAD-1676): the dots renderer's tables, so it uses no float at run time.

* ``VMD_TO_LIN``: sRGB 0..255 -> linear light 0..4095; ``VMD_TO_SRGB``: linear 0..4095 -> sRGB 0..255. A dot is the
  average of its samples in linear light (the plan's section 4: "box filter in linear light").
* ``VMD_FONT``: the dot font, 3 x 5, one byte a row (bit 2 the left column), for ' ' .. '~' (lower case drawn as
  capitals). It is PAD's own font (tools/pinheck_emu/tinyfont.py, PAD-320); a character it lacks is drawn blank.

Run it again only when a table changes: ``python gen_dots.py``.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", "..", "..", ".."))


def _font():
    sys.path.insert(0, os.path.join(ROOT, "tools", "pinheck_emu"))
    import tinyfont  # noqa: E402  (PAD's own 3 x 5 font)
    rows = []
    for c in range(32, 127):
        ch = chr(c).upper()
        g = tinyfont.GLYPHS.get(ch)
        if not g:
            rows.append([0] * 5)
            continue
        rows.append([sum(4 >> i for i, px in enumerate(r) if px == "#") for r in g])
    return rows


def _lin(c):
    v = c / 255.0
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _srgb(v):
    return 12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055


def text():
    to_lin = [int(round(_lin(c) * 4095)) for c in range(256)]
    to_srgb = [max(0, min(255, int(round(_srgb(i / 4095.0) * 255)))) for i in range(4096)]
    out = ["/* vm_dots_tables.h - made by gen_dots.py (PAD-1676); do not edit. */",
           "#ifndef VM_DOTS_TABLES_H", "#define VM_DOTS_TABLES_H", "#include <stdint.h>",
           "static const uint16_t VMD_TO_LIN[256] = {"]
    for i in range(0, 256, 16):
        out.append("    " + ", ".join(str(v) for v in to_lin[i:i + 16]) + ",")
    out.append("};")
    out.append("static const uint8_t VMD_TO_SRGB[4096] = {")
    for i in range(0, 4096, 32):
        out.append("    " + ", ".join(str(v) for v in to_srgb[i:i + 32]) + ",")
    out.append("};")
    out.append("static const uint8_t VMD_FONT[95][5] = {")
    for c, r in enumerate(_font()):
        out.append("    {%s},   /* %r */" % (", ".join(str(v) for v in r), chr(32 + c)))
    out.append("};")
    out.append("#endif")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    with open(os.path.join(HERE, "vm_dots_tables.h"), "w", encoding="ascii", newline="\n") as f:
        f.write(text())
