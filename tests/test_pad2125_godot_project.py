"""PAD-2125: Godot editor projects for Barrels of Fun and Looney Tunes.

No game files needed: tiny packs built here stand in for
  * Looney Tunes' program, whose Godot 4.1 pack is embedded with an
    ABSOLUTE file base (no REL_FILEBASE flag), and
  * BoF packs (v2 Labyrinth, v3 Winchester) getting a NEW file from the
    project (a script the user added in the editor).
"""

import hashlib
import io
import struct

import pytest

from pinball_decryptor.plugins.stern import godot_pck as G

pytest.importorskip("Crypto")            # pck_directory imports pycryptodome

from pinball_decryptor.plugins.bof import pck_directory as pd  # noqa: E402


def _pad16(n):
    return (16 - n % 16) % 16


def _v2_pack(files, origin=0, rel=False, prefix=b"res://", ver=(4, 1, 2)):
    """A stock v2 pack. Without *rel* its file base is absolute: counted
    from the start of the program the pack sits *origin* bytes into."""
    body = bytearray()
    blob = bytearray()
    for path, data in files:
        p = prefix + path
        praw = p + b"\x00" * ((-len(p)) % 4)
        md5 = hashlib.md5(data).digest()
        body += struct.pack("<I", len(praw)) + praw
        body += struct.pack("<QQ", len(blob), len(data)) + md5
        body += struct.pack("<I", 0)
        blob += data + b"\x00" * _pad16(len(data))
    head = 96 + 4 + len(body)
    base = head + _pad16(head)
    hdr = bytearray(96)
    hdr[0:4] = b"GDPC"
    struct.pack_into("<I3II", hdr, 4, 2, *ver, 2 if rel else 0)
    struct.pack_into("<Q", hdr, 24, base if rel else base + origin)
    out = bytes(hdr) + struct.pack("<I", len(files)) + bytes(body)
    return out + b"\x00" * (base - len(out)) + bytes(blob)


def _embed(pack, origin):
    prog = b"\x7fELF" + b"\xCC" * (origin - 4)
    return prog + pack + struct.pack("<Q", len(pack)) + b"GDPC"


FILES = [(b"scripts/main.gdc", b"GDSC" + b"\x01" * 300),
         (b"scenes/attract.scn", b"RSCC" + b"\x02" * 700),
         (b"project.binary", b"ECFG" + b"\x03" * 50)]


# --------------------------------------------------------------- Looney

def _spooky():
    from pinball_decryptor.plugins.spooky import godot_project as SG
    return SG


def test_embedded_absolute_pack_reads_from_its_start(tmp_path):
    SG = _spooky()
    origin = 4096
    prog = tmp_path / "main.x86_64"
    prog.write_bytes(_embed(_v2_pack(FILES, origin=origin), origin))
    start, size = SG.embedded_pack(str(prog))
    assert start == origin
    read = SG._Reader(str(prog), start)
    try:
        pack = G.parse(read, start)
        assert pack.origin == origin
        for path, data in FILES:
            e = pack.by_path[path.decode()]
            assert read(e.offset, e.size) == data
    finally:
        read.close()


def test_embedded_absolute_pack_rewrite_keeps_absolute_base(tmp_path):
    """Write puts the rebuilt pack back at the same place in the program,
    so its absolute file base must count the program's bytes again."""
    SG = _spooky()
    origin = 4096
    prog = tmp_path / "main.x86_64"
    prog.write_bytes(_embed(_v2_pack(FILES, origin=origin), origin))
    start, _ = SG.embedded_pack(str(prog))
    read = SG._Reader(str(prog), start)
    new_script = b"GDSC" + b"\x09" * 999
    try:
        pack = G.parse(read, start)
        buf = io.BytesIO()
        G.rewrite(pack, read, buf, {"scripts/main.gdc": new_script},
                  adds={"scripts/added.gdc": b"GDSC new"})
    finally:
        read.close()
    out = tmp_path / "out.x86_64"
    out.write_bytes(_embed(buf.getvalue(), origin))
    start2, _ = SG.embedded_pack(str(out))
    hdr = buf.getvalue()[:96]
    assert not struct.unpack_from("<I", hdr, 20)[0] & 2
    read2 = SG._Reader(str(out), start2)
    try:
        p2 = G.parse(read2, start2)
        assert struct.unpack_from("<Q", hdr, 24)[0] == p2.file_base + origin
        got = {e.path: read2(e.offset, e.size) for e in p2.entries}
    finally:
        read2.close()
    assert got["scripts/main.gdc"] == new_script
    assert got["scripts/added.gdc"] == b"GDSC new"
    assert got["scenes/attract.scn"] == FILES[1][1]


def test_relative_pack_ignores_origin(tmp_path):
    SG = _spooky()
    origin = 512
    prog = tmp_path / "main.x86_64"
    prog.write_bytes(_embed(_v2_pack(FILES, rel=True), origin))
    start, _ = SG.embedded_pack(str(prog))
    read = SG._Reader(str(prog), start)
    try:
        pack = G.parse(read, start)
        e = pack.by_path["project.binary"]
        assert read(e.offset, e.size) == FILES[2][1]
    finally:
        read.close()


def test_spooky_tar_swaps_programs_and_skips_project():
    from pinball_decryptor.plugins.spooky import formats as F
    assert "godot_project" in F.GENERATED_DIRS
    files = [("C:/x/main.x86_64", "main.x86_64"),
             ("C:/x/assets/a.png", "assets\\a.png")]
    assert F._swap(files, None) is files
    swapped = F._swap(files, {"main.x86_64": "C:/w/main.x86_64",
                              "assets/a.png": "C:/w/a.png"})
    assert swapped == [("C:/w/main.x86_64", "main.x86_64"),
                       ("C:/w/a.png", "assets\\a.png")]


# --------------------------------------------------------------- BoF adds

def _check_all(out, added):
    d2 = pd.read(str(out))
    nd = out.read_bytes()
    byp = d2.by_path()
    for e in d2.entries:
        fd = nd[d2.pck_off + d2.base + e["ofs"]:
                d2.pck_off + d2.base + e["ofs"] + e["size"]]
        assert hashlib.md5(fd).digest() == e["md5"], e["praw"]
    for path, data in added.items():
        keys = [k for k in byp
                if k.rstrip(b"\x00").decode().removeprefix("res://") == path]
        assert keys, path
        e = byp[keys[0]]
        assert nd[d2.pck_off + d2.base + e["ofs"]:][:e["size"]] == data
    return d2


def test_bof_v2_pack_takes_new_file(tmp_path):
    """Labyrinth-style v2 pack: the bigger directory pushes the file data
    along, and the file base moves with it."""
    pck = _v2_pack(FILES, rel=True, ver=(4, 4, 1))
    src = tmp_path / "game.x86_64"
    src.write_bytes(_embed(pck, 256))
    d = pd.read(str(src))
    assert d is not None and d.file_count == 3
    adds = {"scripts/pad_added_script.gdc": b"GDSC" + b"\x07" * 77}
    old = d.entries[0]
    out = tmp_path / "out.x86_64"
    pd.rewrite(d, {old["ofs"]: b"GDSC" + b"\x05" * 40}, str(out), adds=adds)
    d2 = _check_all(out, adds)
    assert d2.file_count == 4
    assert d2.base % 16 == 0 and d2.base > d.base


def test_bof_v3_pack_takes_new_file(tmp_path):
    from tests.test_bof_pck_directory import _build_plaintext_pck
    files = [(b".godot/exported/aaa.scn", b"RSRC" + b"\x01" * 500),
             (b"main.gdc", b"GDSC" + b"\x02" * 120)]
    src = tmp_path / "game.x86_64"
    src.write_bytes(_build_plaintext_pck(b"\xCC" * 256, files))
    d = pd.read(str(src))
    adds = {"scenes/new.scn": b"RSRC" + b"\x0a" * 33}
    out = tmp_path / "out.x86_64"
    pd.rewrite(d, {}, str(out), adds=adds)
    d2 = _check_all(out, adds)
    assert d2.file_count == 3


def test_bof_add_clash_refused(tmp_path):
    src = tmp_path / "game.x86_64"
    src.write_bytes(_embed(_v2_pack(FILES, rel=True, ver=(4, 4, 1)), 256))
    d = pd.read(str(src))
    with pytest.raises(Exception):
        pd.rewrite(d, {}, str(tmp_path / "o"),
                   adds={"project.binary": b"x"})


# --------------------------------------------------------------- the box

@pytest.mark.parametrize("mod, cls", [
    ("pinball_decryptor.plugins.bof.manufacturer", "BOFManufacturer"),
])
def test_bof_godot_box_off_by_default(mod, cls):
    import importlib
    caps = getattr(importlib.import_module(mod), cls).capabilities
    assert ("godot", "Godot project", False) in caps.extract_categories
    assert caps.extract_categories_extra


def test_spooky_godot_box_off_by_default():
    from pinball_decryptor.plugins.spooky import manufacturer as M
    caps = next(v for v in vars(M).values()
                if isinstance(v, type) and hasattr(v, "capabilities")
                and getattr(v.capabilities, "extract_categories", None)
                ).capabilities
    assert ("godot", "Godot project", False) in caps.extract_categories
    assert caps.extract_categories_extra


def test_godot_tip_names_all_three():
    from pinball_decryptor.webui.extract_helpers import EXTRACT_CATEGORY_TIPS
    tip = EXTRACT_CATEGORY_TIPS["godot"]
    for word in ("Pokemon", "Barrels of Fun", "Looney Tunes",
                 "Off by default"):
        assert word in tip


# --------------------------------------------------------------- checksums

def test_bof_checksums_round_trip_non_ascii_names(tmp_path):
    """A name like "we’ll" reads back the same, so Write doesn't take the
    file as changed; a baseline an older PAD wrote in cp1252 reads too."""
    from pinball_decryptor.plugins.bof import pipeline as P
    name = "BOF_G3_callouts_In the Servants kitchen we\u2019ll see.wav"
    (tmp_path / "pck").mkdir()
    (tmp_path / "pck" / name).write_bytes(b"RIFF")
    P._generate_checksums(str(tmp_path), lambda *a, **k: None,
                          lambda *a: None)
    got = P._read_baseline(str(tmp_path))
    assert "pck/" + name in got
    old = ("pck/%s\t%s\n" % (name, "0" * 32)).encode("cp1252")
    (tmp_path / ".checksums.md5").write_bytes(old + b"pck/a.txt\t" +
                                              b"1" * 32 + b"\n")
    got = P._read_baseline(str(tmp_path))
    assert got["pck/" + name] == "0" * 32 and got["pck/a.txt"] == "1" * 32


def test_scripts_go_in_as_text_before_godot_4_3():
    from pinball_decryptor.plugins.stern import spike3_godot_project as GP
    assert not GP.compiles_scripts("4.1.2")
    assert not GP.compiles_scripts("4.2")
    assert GP.compiles_scripts("4.3.0")
    assert GP.compiles_scripts("4.5.2")
