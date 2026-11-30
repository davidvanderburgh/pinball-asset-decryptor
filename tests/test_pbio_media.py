"""PAD-1735: pbiomedia.py fills in the factory media a PB update lacks
(ABBA's attract videos and sprite-font glyph maps) so its screen isn't
black on the rig."""
import importlib.util
import os
import pathlib
import struct
import xml.etree.ElementTree as ET
import zlib

RIG = pathlib.Path(__file__).resolve().parents[1] / "tools" / "pbio_emu"
spec = importlib.util.spec_from_file_location("pbio_media", RIG / "pbiomedia.py")
media = importlib.util.module_from_spec(spec)
spec.loader.exec_module(media)


def _png(w, h, lit, ctype=6, up_filter=False):
    """An 8-bit PNG whose pixel (x, y) is opaque white where lit(x, y)."""
    bpp = {0: 1, 2: 3, 6: 4}[ctype]
    raw, prev = bytearray(), bytearray(w * bpp)
    for y in range(h):
        line = bytearray()
        for x in range(w):
            on = lit(x, y)
            line += {0: bytes([255 if on else 0]),
                     2: bytes([255, 255, 255] if on else [0, 0, 0]),
                     6: bytes([255, 255, 255, 255 if on else 0])}[ctype]
        if up_filter:
            raw += b"\x02" + bytes((a - b) & 255 for a, b in zip(line, prev))
        else:
            raw += b"\x00" + line
        prev = line

    def chunk(kind, body):
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ctype, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw))) + chunk(b"IEND", b""))


def _sheet(per_row, rows, gw=5, gap=4, gh=8, rgap=6):
    """lit() for rows of gw x gh glyph blocks, the last glyph of each row
    a 2-wide 'comma' that drops 2 lines below the rest."""
    def lit(x, y):
        r, yy = divmod(y, gh + rgap)
        if r >= len(rows) or yy >= gh + 2:
            return False
        i, xx = divmod(x, gw + gap)
        if i >= rows[r]:
            return False
        if i == rows[r] - 1 and r == len(rows) - 1:
            return xx < 2 and 4 <= yy < gh + 2
        return xx < gw and yy < gh
    w = max(rows) * (5 + 4)
    h = len(rows) * (8 + 6)
    return w, h, lit


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def test_png_reader_decodes_filters_and_colour_types(tmp_path):
    w, h, lit = _sheet(12, [12])
    want = None
    for ctype in (6, 2, 0):
        for up in (False, True):
            p = tmp_path / ("s%d%d.png" % (ctype, up))
            p.write_bytes(_png(w, h, lit, ctype, up))
            got = media.read_png_alpha(str(p))
            want = want or got
            assert got == want
    assert want[2][0][0] == 255 and want[2][0][5] == 0


def test_a_score_sheet_becomes_twelve_glyphs_in_order():
    w, h, lit = _sheet(12, [12])
    rows = [bytes(255 if lit(x, y) else 0 for x in range(w)) for y in range(h)]
    boxes = media.glyph_boxes(w, h, rows)
    assert len(boxes) == 12 and media.SHEETS[12] == "0123456789,."
    assert [b[0] for b in boxes] == [i * 9 for i in range(12)]
    # one height for all, from the band's top: the comma keeps its drop
    assert {b[1] for b in boxes} == {0} and {b[3] for b in boxes} == {10}
    assert boxes[0][2] == 5 and boxes[-1][2] == 2


def test_a_caps_sheet_reads_row_by_row():
    w, h, lit = _sheet(26, [26, 15])
    rows = [bytes(255 if lit(x, y) else 0 for x in range(w)) for y in range(h)]
    boxes = media.glyph_boxes(w, h, rows)
    assert len(boxes) == 41
    assert boxes[25][1] == 0 and boxes[26][1] == 14 and boxes[26][0] == 0


def test_the_glyph_map_is_darkfunction_xml_keyed_by_character():
    doc = media.sprites_xml("S.png", 30, 10, [(0, 0, 5, 8), (9, 0, 5, 8)], "A\\")
    root = ET.fromstring(doc.split("\n", 1)[1])
    assert root.tag == "img" and root.get("name") == "S.png"
    sprs = root.findall("./definitions/dir/spr")
    assert [(s.get("name"), s.get("x"), s.get("w")) for s in sprs] == [
        ("A", "0", "5"), ("\\", "9", "5")]
    assert "stand-in" in doc


def test_fill_stands_in_for_what_the_update_lacks(tmp_path):
    top, os_layer = tmp_path / "upd", tmp_path / "os"
    score = "pics/dash/GOLD/Score_Sprite/"
    names = ["Animations/amode/OOM_Attract_INTRO.mp4", "Animations/songs/Waterloo.mp4",
             score + "abba_main.sprites", score + "SCORE_SPRITE_C.png",
             score + "SCORE_SPRITE_V.png", "pics/dash/Tour_Sprites_0.png"]
    _write(str(top / "game/abba/vidprog"),
           b"\x7fELF\0" + b"\0".join(n.encode() for n in names) + b"\0junk\0")
    w, h, lit = _sheet(12, [12])
    _write(str(top / "game/abba/media" / score / "SCORE_SPRITE_C.png"), _png(w, h, lit))
    _write(str(os_layer / "game/abba/media/Animations/songs/Waterloo.mp4"), b"real")
    clip = tmp_path / "standin.mp4"
    clip.write_bytes(b"clip")
    out = tmp_path / "fill"

    report = media.fill("abba", str(out), str(clip), [str(top), str(os_layer)])

    m = out / "game/abba/media"
    sprs = ET.fromstring((m / score / "abba_main.sprites").read_text().split("\n", 1)[1])
    assert "".join(s.get("name") for s in sprs.iter("spr")) == "0123456789,."
    assert sprs.get("name") == "SCORE_SPRITE_C.png"
    assert (m / score / "SCORE_SPRITE_V.png").read_bytes() == _png(w, h, lit)
    assert (m / "Animations/amode/OOM_Attract_INTRO.mp4").read_bytes() == b"clip"
    # what a layer has is left alone, and a plain picture stays missing
    assert not (m / "Animations/songs/Waterloo.mp4").exists()
    assert not (m / "pics/dash/Tour_Sprites_0.png").exists()
    assert report == [
        "glyphs %sabba_main.sprites: STAND-IN, 12 glyphs (0123456789,.) "
        "from SCORE_SPRITE_C.png" % score,
        "glyph pictures: 1 STAND-IN (SCORE_SPRITE_V.png)",
        "videos: 1 STAND-IN of 2 named (1 attract)",
        "pictures: 1 missing (vidprog goes on without them)",
    ]


def test_fill_without_a_clip_or_a_program(tmp_path):
    _write(str(tmp_path / "l/game/abba/vidprog"), b"\0Animations/amode/A.mp4\0")
    assert media.fill("abba", str(tmp_path / "o"), "", [str(tmp_path / "l")]) == [
        "videos: 1 missing, no stand-in clip"]
    assert media.fill("queen", str(tmp_path / "o"), "", [str(tmp_path / "l")]) == []
    assert media.main(["fill"]) == 2
