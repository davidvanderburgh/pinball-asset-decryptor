"""PAD-2159: Dutch Pinball's Text tab - the lines a PyInstaller-built
Python 2.7 game (The Big Lebowski, Bride of Pinbot 2.0) draws in code,
edited inside the program's PYZ."""
import os
import struct
import zlib

from pinball_decryptor.core import text_manifest
from pinball_decryptor.core.checksums import generate_checksums
from pinball_decryptor.plugins.dp import tbl_text

from tests.test_ap_text import _pyc, _s

_COOKIE = b"MEI\x0c\x0b\x0a\x0b\x0e"


def _module(text):
    """A 2.7 module that calls ``set_text(text)``, marshalled the way the
    PYZ keeps it (no .pyc header)."""
    data = _pyc()
    return data[8:].replace(_s(b"s", "FREE PLAY"), _s(b"s", text))


def _program(modules, after=b"TAIL-ENTRY"):
    """An ELF-looking program ending in a CArchive: a binary entry, the PYZ
    of *modules* ({name: text}) and one entry after it."""
    blobs, toc, at = [], [], 12
    for name, text in modules.items():
        blob = zlib.compress(_module(text))
        toc.append((name, at, len(blob)))
        blobs.append(blob)
        at += len(blob)
    m = [b"[", struct.pack("<i", len(toc))]
    for name, pos, n in toc:
        m += [b"(", struct.pack("<i", 2), _s(b"t", name), b"(",
              struct.pack("<i", 3), b"i" + struct.pack("<i", 0),
              b"i" + struct.pack("<i", pos), b"i" + struct.pack("<i", n)]
    pyz = (b"PYZ\x00\x03\xf3\x0d\x0a" + struct.pack("!i", at)
           + b"".join(blobs) + b"".join(m))
    head = b"\x7fELF" + b"\x00" * 60
    first = b"some library bytes"
    data = first + pyz + after

    def entry(pos, n, typ, name):
        nm = name.encode() + b"\x00" * (8 - len(name) % 8)
        return struct.pack("!iiiiBc", 18 + len(nm), pos, n, n, 0, typ) + nm
    table = (entry(0, len(first), b"b", "libfoo")
             + entry(len(first), len(pyz), b"z", "out00-PYZ.pyz")
             + entry(len(first) + len(pyz), len(after), b"x", "tail"))
    pkg_len = len(data) + len(table) + 88
    cookie = (_COOKIE + struct.pack("!iiii", pkg_len, len(data), len(table),
                                    27) + b"libpython2.7.so.1.0".ljust(64,
                                                                     b"\x00"))
    return head + data + table + cookie


def _project(tmp_path):
    p = tmp_path / "proj"
    (p / "1.15").mkdir(parents=True)
    prog = p / "1.15" / "start"
    prog.write_bytes(_program({"game.attract": "Press Start",
                               "game.modes.bonus": "Total Bonus",
                               "pygame.engine": "ENGINE WORDS"}))
    generate_checksums(str(p))
    return str(p), prog


def _set(p, want):
    rows = text_manifest.load(p)
    for r in rows:
        r["replacement"] = want.get(r["original"], "")
    text_manifest.save(p, rows)


def test_the_games_own_lines_are_offered(tmp_path):
    p, _prog = _project(tmp_path)
    assert tbl_text.find_programs(p) == ["1.15/start"]
    assert tbl_text.extract_text(p) == 2
    rows = text_manifest.load(p)
    # the engine's and Python's modules are not the game's words
    assert {r["original"] for r in rows} == {"Press Start", "Total Bonus"}
    assert {r["path"] for r in rows} == {"1.15/start"}
    assert all(r["grow"] for r in rows)


def test_write_grows_a_line_moves_the_rest_and_takes_it_back(tmp_path):
    p, prog = _project(tmp_path)
    tbl_text.extract_text(p)
    pristine = prog.read_bytes()
    _set(p, {"Press Start": "PAD PRESS START TO PLAY 2159"})
    assert tbl_text.apply_text_edits(p) == 1
    raw = prog.read_bytes()
    arc = tbl_text._Archive(raw)
    names = [m[0] for m in arc.modules]
    assert names == ["game.attract", "game.modes.bonus", "pygame.engine"]
    for name, _k, pos, n in arc.modules:
        zlib.decompress(arc.pyz_data[pos:pos + n])
    assert _s(b"s", "PAD PRESS START TO PLAY 2159") in arc.code(
        *[m[2:] for m in arc.modules if m[0] == "game.attract"][0])
    # the entry after the PYZ moved with it
    tail = [e for e in arc.entries if e.typ == b"x"][0]
    assert raw[arc.pkg + tail.pos:arc.pkg + tail.pos + tail.clen] == \
        b"TAIL-ENTRY"
    assert len(raw) > len(pristine)
    _set(p, {})
    tbl_text.apply_text_edits(p)
    assert prog.read_bytes() == pristine


def test_a_line_has_to_keep_its_codes(tmp_path):
    p = tmp_path / "proj"
    (p / "1.21").mkdir(parents=True)
    prog = p / "1.21" / "start.exe"
    prog.write_bytes(b"MZ\x90\x00" + _program({"game.a": "Ball %i of %i"})[4:])
    generate_checksums(str(p))
    p = str(p)
    assert tbl_text.find_programs(p) == ["1.21/start.exe"]
    tbl_text.extract_text(p)
    _set(p, {"Ball %i of %i": "Ball %i"})
    logs = []
    assert tbl_text.apply_text_edits(p, lambda m, l="info": logs.append(m)) \
        == 0
    assert any("codes" in m for m in logs)
    assert tbl_text.fit("Ball %i of %i", "BALL %i / %i", b"s")[0]
    assert tbl_text.fit("Ball", "Bäll", b"s")[0] is None
    assert tbl_text.fit("Ball", "Bäll", b"u")[0] == "Bäll"


def test_no_program_no_rows(tmp_path):
    p = tmp_path / "proj"
    (p / "1.15").mkdir(parents=True)
    (p / "1.15" / "start").write_bytes(b"\x7fELF not an archive")
    assert tbl_text.extract_text(str(p)) == 0
    assert not os.path.isfile(text_manifest.manifest_path(str(p)))


def test_a_python2_long_is_read_whole():
    # Bride of Pinbot 2.0's older PyInstaller keeps its PYZ offsets as
    # Python 2 longs ("l", count, base-2**15 digits); reading one wrongly
    # lost the whole table of contents, so the game had no rows
    from pinball_decryptor.core import py27_text
    big = 4550638
    digits = [(big >> (15 * k)) & 0x7FFF for k in range(2)]
    data = (b"(" + struct.pack("<i", 3) + b"i" + struct.pack("<i", 0)
            + b"l" + struct.pack("<i", 2) + struct.pack("<2H", *digits)
            + b"i" + struct.pack("<i", 8547) + b"N")
    r = py27_text._Reader(data)
    r.i = 0
    assert r.obj() == [0, big, 8547]
    assert r.obj() is None and r.i == len(data)
