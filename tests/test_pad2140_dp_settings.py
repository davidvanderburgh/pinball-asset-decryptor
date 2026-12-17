"""PAD-2140: the Default Settings tab on Dutch Pinball's The Big Lebowski.

The factory settings are the ``setting`` table of the update's
``database/database_default.db`` (the game copies that file in on a fresh
machine and after a factory reset); the five default high scores are
initials in the attract module's query, inside the PyInstaller ``start``
program.  These build a small update of the same shape."""
import marshal
import os
import sqlite3
import struct
import zipfile
import zlib

import pytest

from pinball_decryptor.core import default_settings as DS
from pinball_decryptor.core.checksums import generate_checksums
from pinball_decryptor.core.registry import get_manufacturer
from pinball_decryptor.plugins.dp import settings as S
from pinball_decryptor.plugins.dp.pipeline import TblWritePipeline

VER = "1.15"

QUERY = (b"\n  SELECT player.initials AS initials FROM game_player\n"
         + b"".join(b"  UNION ALL SELECT '%s' AS initials, '%s' AS firstname, "
                    b"'%s' AS lastname, {score%d} AS score\n" % (i, f, l, n)
                    for n, (i, f, l) in enumerate((
                        (b"THE", b"Jesus", b"Quintana"),
                        (b"NAM", b"Walter", b"Sobchak"),
                        (b"TDK", b"Donny", b"Kerabatsos"),
                        (b"DUD", b"The Dude", b""),
                        (b"SMK", b"Smokey", b""))))
         # the bowling copy of the same five
         + b"  UNION ALL SELECT 'THE' AS initials, {score} AS bowling_score\n")


def _db(path):
    con = sqlite3.connect(str(path))
    con.execute("CREATE TABLE setting (id INTEGER PRIMARY KEY, title, "
                "description, options, increments, units, format, "
                "[default], value, xeasy, easy, hard, xhard)")
    con.execute("CREATE TABLE menuitem (id INTEGER PRIMARY KEY, title, type, "
                "data, [order] INTEGER, level INTEGER, security)")
    rows = [(0, "Database version", None, None, None, None, None, "1.15"),
            (1, "Balls per game", "", "1,10", 1, None, "3", "3"),
            (3, "Tilt warning gap", "", "250,2000", 50, "ms", "1250", "1250"),
            (46, "Left Flipper", "", "25,35", 1, "", "", ""),
            (85, "Free play", "", "1,0;yes,no", None, None, "1", "1"),
            (108, "Stress Test Coil Cycle", "", "sequence,random", None,
             None, "sequence", "sequence"),
            (142, "Rug increase", "", "0,0.5,1,1.5,2", None, None, "0.5",
             "0.5")]
    for sid, title, desc, opt, inc, units, d, v in rows:
        con.execute("INSERT INTO setting (id, title, description, options, "
                    "increments, units, [default], value) VALUES "
                    "(?,?,?,?,?,?,?,?)", (sid, title, desc, opt, inc, units,
                                          d, v))
    menu = [(1, "Settings", "MenuItem", "", 100, 1),
            (2, "Standard Rules", "MenuItem", "", 200, 2),
            (121, "Balls per game", "MenuItemSetting", "1", 300, 3),
            (3, "Pricing / Awards", "MenuItem", "", 400, 2),
            (161, "Free play", "MenuItemSetting", "85", 500, 3)]
    con.executemany("INSERT INTO menuitem (id, title, type, data, [order], "
                    "level) VALUES (?,?,?,?,?,?)", menu)
    con.commit()
    con.close()
    return path.read_bytes()


def _program():
    """A bootloader stand-in, then a PyInstaller CArchive: one module entry
    and the PYZ (its modules zlib-packed, a Python 2 marshal table last)."""
    mods = {"game.main": b"\x63main code", S.ATTRACT: b"\x63code" + QUERY,
            "game.player": b"\x63player code"}
    body = bytearray(b"PYZ\0\x03\xf3\r\n" + b"\0" * 8)
    toc = []
    for name, data in mods.items():
        packed = zlib.compress(data)
        toc.append((name, (0, len(body), len(packed))))
        body += packed
    struct.pack_into("!i", body, 8, len(body))
    body += S._marshal_toc(toc)
    boot = b"\x7fELF" + b"\0" * 300
    pkg = bytearray(b"struct-module")
    entries = [(0, len(pkg), len(pkg), 1, b"m", b"struct")]
    entries.append((len(pkg), len(body), len(body), 0, b"z",
                    b"out00-PYZ.pyz"))
    pkg += body
    tocpos = len(pkg)
    for pos, ln, uln, cf, kind, name in entries:
        nm = name + b"\0"
        size = 18 + len(nm)
        size += (-size) % 16
        nm = nm.ljust(size - 18, b"\0")
        pkg += S._ENTRY.pack(size, pos, ln, uln, cf, kind) + nm
    toclen = len(pkg) - tocpos
    cookie_len = 24 + 64
    pkglen = len(pkg) + cookie_len
    pkg += (S._COOKIE + struct.pack("!iiii", pkglen, tocpos, toclen, 27)
            + b"libpython2.7.so.1.0".ljust(64, b"\0"))
    return bytes(boot + pkg)


def _update(tmp_path):
    z = tmp_path / ("TBL-v%s.zip" % VER)
    db = _db(tmp_path / "src.db")
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr(VER + "/delta", "1.13,1.14")
        zf.writestr(VER + "/" + S.DB_REL, db)
        zf.writestr(VER + "/" + S.PROGRAM_REL, _program())
        zf.writestr(VER + "/assets/sequences/a.cdmd", b"cdmd")
    return z


def _project(tmp_path):
    z = _update(tmp_path)
    proj = tmp_path / "project"
    with zipfile.ZipFile(z) as zf:
        zf.extractall(proj)
    generate_checksums(str(proj))
    return z, proj


def _rows(defaults):
    return {r["name"]: r for r in defaults.rows}


def test_rows_from_the_setting_table(tmp_path):
    z = _update(tmp_path)
    d = S.read(str(z))
    rows = _rows(d)
    assert d.title == "The Big Lebowski 1.15"
    # no options (the version) and no default (coil times from the
    # machine's own config) are not rows
    assert set(rows) == {"Balls per game", "Tilt warning gap", "Free play",
                         "Stress Test Coil Cycle", "Rug increase"}
    b = rows["Balls per game"]
    assert (b["kind"], b["default"], b["min"], b["max"], b["step"]) == (
        "number", 3, 1, 10, 1)
    assert b["group"] == "Standard Rules"
    assert rows["Tilt warning gap"]["step"] == 50
    fp = rows["Free play"]
    assert (fp["kind"], fp["labels"], fp["default"]) == ("enum",
                                                         ["Yes", "No"], 0)
    assert fp["group"] == "Pricing / Awards"
    st = rows["Stress Test Coil Cycle"]
    assert (st["kind"], st["labels"], st["default"]) == (
        "enum", ["sequence", "random"], 0)
    assert rows["Rug increase"]["default"] == 1
    assert "choices" not in fp and "id" not in fp


def test_slots_are_the_attract_query_initials(tmp_path):
    d = S.read(str(_update(tmp_path)))
    assert [(s["label"], s["initials"]) for s in d.slots] == [
        ("HS/1", "THE"), ("HS/2", "NAM"), ("HS/3", "TDK"), ("HS/4", "DUD"),
        ("HS/5", "SMK")]
    assert '"THE" (Jesus Quintana)' in d.slots[0]["initials_tip"]
    assert all(s["name_max"] == 0 for s in d.slots)


def test_project_folder_reads_the_same(tmp_path):
    _z, proj = _project(tmp_path)
    d = S.read(str(proj))
    assert len(d.rows) == 5 and len(d.slots) == 5


def test_other_inputs_say_why(tmp_path):
    img = tmp_path / "TBL.img"
    img.write_bytes(b"")
    with pytest.raises(ValueError, match="disk image"):
        S.read(str(img))
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="The Big Lebowski"):
        S.read(str(empty))


def test_program_repack_keeps_every_other_module():
    raw = _program()
    new, n = S.patch_program(raw, {"HS/1": {"initials": "pad"},
                                   "HS/4": {"initials": "DUD"}})
    assert n == 1
    a, b = S._Program(raw), S._Program(new)
    assert [t[0] for t in a.toc] == [t[0] for t in b.toc]
    for name, _v in a.toc:
        if name != S.ATTRACT:
            assert a.module(name) == b.module(name)
    code = b.module(S.ATTRACT)
    assert code.count(b"'PAD' AS initials") == 2
    assert b"'THE'" not in code and b"'DUD' AS initials" in code
    # the bootloader is untouched and the table is valid Python 2 marshal
    assert new[:b.start] == raw[:a.start]
    assert marshal.loads(S._marshal_toc([("x", (0, 1, 2))])) == [
        (b"x", (0, 1, 2))]
    assert S.patch_program(raw, {}) == (None, 0)


def test_write_carries_the_defaults(tmp_path):
    z, proj = _project(tmp_path)
    out = tmp_path / "out.zip"
    logs = []
    wp = TblWritePipeline(str(z), str(proj), str(out),
                          lambda m, *_: logs.append(m), lambda *a: None,
                          lambda *a: None, lambda *a: None)
    wp.default_settings = DS.for_run(
        {"Free play": 1, "Balls per game": 5, "Not a TBL row": 2},
        None, {"HS/1": {"initials": "PAD"}})
    wp._run()
    assert any("2 setting(s) and 1 high-score name(s)" in m for m in logs)
    d = S.read(str(out))
    rows = _rows(d)
    assert rows["Free play"]["default"] == 1
    assert rows["Balls per game"]["default"] == 5
    assert d.slots[0]["initials"] == "PAD"
    with zipfile.ZipFile(out) as zf:
        top = S._zip_version(zf.namelist())
        raw = zf.read(top + "/" + S.DB_REL)
    path = tmp_path / "check.db"
    path.write_bytes(raw)
    con = sqlite3.connect(str(path))
    # the live value too, so the copied-in database starts on it
    assert con.execute("SELECT [default], value FROM setting WHERE id = 85"
                       ).fetchone() == ("0", "0")
    con.close()
    # the project keeps the stock files
    assert _rows(S.read(str(proj)))["Free play"]["default"] == 0


def test_write_without_defaults_is_unchanged(tmp_path):
    z, proj = _project(tmp_path)
    out = tmp_path / "out.zip"
    wp = TblWritePipeline(str(z), str(proj), str(out), lambda *a: None,
                          lambda *a: None, lambda *a: None, lambda *a: None)
    wp._run()
    with zipfile.ZipFile(z) as a, zipfile.ZipFile(out) as b:
        top = S._zip_version(b.namelist())
        assert a.read(VER + "/" + S.DB_REL) == b.read(top + "/" + S.DB_REL)


def test_registered():
    assert get_manufacturer("dp").capabilities.settings_editor
    assert DS.MODULES["dp"] == "..plugins.dp.settings"


REAL = "D:/Pinball/images/Dutch Pinball/TBL-v1.15.zip"


@pytest.mark.skipif(not os.path.isfile(REAL), reason="needs TBL-v1.15.zip")
def test_real_update():
    d = S.read(REAL)
    rows = _rows(d)
    assert len(rows) > 90
    assert rows["Free play"]["default"] == 0      # Yes
    assert rows["Balls per game"]["default"] == 3
    assert [s["initials"] for s in d.slots] == ["THE", "NAM", "TDK", "DUD",
                                                "SMK"]
