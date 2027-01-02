"""PAD-2811: a Spooky zip update is written in one pass, its unchanged files copied from the original as they are."""

import json
import os
import struct
import zipfile

import pytest

from pinball_decryptor.core import project_carrier, zip_patch as ZP
from pinball_decryptor.core.checksums import generate_checksums, read_checksums
from pinball_decryptor.plugins.ap.crypto import AesPkgReader
from pinball_decryptor.plugins.ap.formats import plan_tree as ap_plan_tree
from pinball_decryptor.plugins.spooky import crypto, formats, pipeline

NAMES = {"rm_pkg": "rm-gamecode.pkg", "ac_pkg": "ac-gamecode.pkg", "plain_zip": "Jetsons_Code.zip"}
GAMES = {"rm_pkg": "Rick and Morty", "ac_pkg": "Alice Cooper", "plain_zip": "Jetsons"}
FILES = {"game.py": b"run()\n" * 50, "assets/a.bin": b"\x01\x02" * 9000, "assets/b.bin": b"b" * 5000,
         "config/list.yaml": b"- a\n- b\n"}
DATE = (2019, 5, 4, 3, 2, 2)


def _zip(path, files, level=1):
    """A maker's zip: its own dates, modes, folder entries and compression (level 1, which PAD never uses)."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=level) as z:
        d = zipfile.ZipInfo("assets/", DATE)
        d.external_attr = (0o40775 << 16) | 0x10
        z.writestr(d, b"")
        for name, data in files.items():
            i = zipfile.ZipInfo(name, DATE)
            i.external_attr, i.compress_type = 0o100664 << 16, zipfile.ZIP_DEFLATED
            z.writestr(i, data, compresslevel=level)


def _case(tmp_path, fmt, files=FILES):
    """(the original update, the project unpacked from it)."""
    src, proj = tmp_path / NAMES[fmt], tmp_path / "proj"
    plain = tmp_path / "plain.zip"
    _zip(plain, files)
    if fmt == "plain_zip":
        os.replace(plain, src)
    else:
        crypto.encrypt_aes_pkg(str(plain), str(src), crypto.AES_KEYS[fmt])
    for name, data in files.items():
        f = proj / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    generate_checksums(str(proj))
    (proj / pipeline.META_FILE).write_text(json.dumps(
        {"game": GAMES[fmt], "format": fmt, "ext": src.suffix, "source": src.name}))
    return src, proj


def _write(src, proj, out, **attrs):
    said, done = [], []
    p = pipeline.WritePipeline(str(src) if src else "", str(proj), str(out), lambda m, l="info": said.append(m),
                               lambda *a: None, lambda *a: None, lambda ok, s: done.append((ok, s)))
    for k, v in attrs.items():
        setattr(p, k, v)
    p.run()
    return p, done, "\n".join(said)


def _open(path, fmt):
    key = crypto.AES_KEYS.get(fmt)
    return zipfile.ZipFile(AesPkgReader(str(path), key) if key else str(path))


def _members(path, fmt):
    with _open(path, fmt) as z:
        assert z.testzip() is None
        return {n: z.read(n) for n in z.namelist() if not n.endswith("/")}


def _raw(z, name):
    """A member's bytes as they lie in the zip, still compressed."""
    i = z.getinfo(name)
    z.fp.seek(i.header_offset)
    head = z.fp.read(30)
    n, x = struct.unpack("<HH", head[26:30])
    z.fp.seek(i.header_offset + 30 + n + x)
    return z.fp.read(i.compress_size)


@pytest.mark.parametrize("fmt", list(NAMES))
def test_only_the_changed_file_is_packed(tmp_path, fmt):
    src, proj = _case(tmp_path, fmt)
    (proj / "assets" / "b.bin").write_bytes(b"new sound")
    (proj / "assets" / "added.bin").write_bytes(b"added")
    os.remove(proj / "config" / "list.yaml")
    out = tmp_path / "out" / src.name
    p, done, said = _write(src, proj, out)
    assert done and done[-1][0], done
    got = _members(out, fmt)
    for name in ("game.py", "assets/a.bin"):
        assert got[name] == FILES[name]
    assert got["assets/b.bin"] == b"new sound" and got["assets/added.bin"] == b"added"
    assert "config/list.yaml" not in got
    assert "2 unchanged file(s) copied as they are" in said
    with _open(src, fmt) as a, _open(out, fmt) as b:
        for name in ("game.py", "assets/a.bin"):
            assert _raw(a, name) == _raw(b, name)
            assert b.getinfo(name).date_time == DATE
        assert b.getinfo("assets/b.bin").external_attr >> 16 == 0o100664        # the maker's mode
        assert b.getinfo("assets/").external_attr == a.getinfo("assets/").external_attr
    assert p.package_modes["assets/b.bin"] == 0o664
    assert os.listdir(out.parent) == [src.name]


def test_the_package_is_padded_with_zeros_and_says_its_size(tmp_path):
    from Crypto.Cipher import AES
    src, proj = _case(tmp_path, "rm_pkg")
    for i in range(16):                             # so that some size is not a multiple of 16
        (proj / "assets" / "b.bin").write_bytes(b"x" * (i + 1))
        (proj / "assets" / ("n" * (i + 1))).write_bytes(b"")
        out = tmp_path / "out.pkg"
        _write(src, proj, out)
        raw = out.read_bytes()
        size = struct.unpack("<Q", raw[:8])[0]
        plain = AES.new(crypto.AES_KEYS["rm_pkg"], AES.MODE_CBC, raw[8:24]).decrypt(raw[24:])
        assert 0 <= len(plain) - size < 16 and not plain[size:].strip(b"\0")
        if len(plain) != size:
            break
    else:
        pytest.fail("no padded package made")
    back = tmp_path / "back.zip"
    crypto.decrypt_aes_pkg(str(out), str(back), crypto.AES_KEYS["rm_pkg"])
    assert zipfile.ZipFile(back).testzip() is None


@pytest.mark.parametrize("fmt", ["rm_pkg", "plain_zip"])
def test_an_extract_remembers_the_crcs(tmp_path, fmt):
    src, _proj = _case(tmp_path, fmt)
    done, out = [], tmp_path / "again"
    game = {"rm_pkg": "rm-gamecode-20220902.pkg", "plain_zip": "Jetsons_Code.zip"}[fmt]
    named = tmp_path / "named" / game
    named.parent.mkdir()
    os.replace(src, named)
    pipeline.ExtractPipeline(str(named), str(out), lambda *a: None, lambda *a: None, lambda *a: None,
                             lambda ok, s: done.append((ok, s))).run()
    assert done[-1][0], done
    kept = ZP._load(str(out))
    base = read_checksums(str(out))
    assert set(FILES) <= set(kept) and all(kept[n][0] == base[n] for n in FILES)


@pytest.mark.parametrize("what", ["none", "missing", "not a zip", "damaged", "another version"])
def test_an_original_that_is_no_help_still_gives_the_right_update(tmp_path, what):
    src, proj = _case(tmp_path, "plain_zip")
    (proj / "assets" / "b.bin").write_bytes(b"new sound")
    if what == "none":
        src = None
    elif what == "missing":
        os.remove(src)
    elif what == "not a zip":
        src.write_bytes(b"nope" * 99)
    elif what == "damaged":
        with zipfile.ZipFile(src) as z:
            at = z.getinfo("game.py").header_offset + 30 + len("game.py") + 3
        raw = bytearray(src.read_bytes())
        raw[at] ^= 0xFF
        src.write_bytes(raw)
    else:
        os.remove(src)
        _zip(src, {**FILES, "game.py": b"older()\n" * 50, "gone.bin": b"old"})
    out = tmp_path / "out.zip"
    _p, done, said = _write(src, proj, out)
    assert done[-1][0], done
    assert _members(out, "plain_zip") == {**FILES, "assets/b.bin": b"new sound"}
    assert ("original update" in said and "packed from the project folder" in said) == (what != "another version")


def test_a_card_image_original_is_nothing_to_warn_about(tmp_path):
    _src, proj = _case(tmp_path, "plain_zip")
    (proj / "assets" / "b.bin").write_bytes(b"new sound")
    img = tmp_path / "card.img"
    img.write_bytes(b"\0" * 4096)
    out = tmp_path / "out.zip"
    _p, done, said = _write(img, proj, out)
    assert done[-1][0] and "could not be read" not in said
    assert _members(out, "plain_zip")["assets/b.bin"] == b"new sound"


@pytest.mark.parametrize("fmt", ["ac_pkg", "plain_zip"])
def test_a_canceled_write_leaves_the_update_that_was_there(tmp_path, fmt):
    src, proj = _case(tmp_path, fmt)
    (proj / "assets" / "b.bin").write_bytes(b"new sound")
    before = src.read_bytes()
    p = pipeline.WritePipeline(str(src), str(proj), str(src), lambda *a, **k: None, lambda *a: None,
                               lambda *a: None, lambda ok, s: done.append((ok, s)))
    done = []
    p.progress = lambda d, t, n="": p.cancel() if d and t != 4 else None
    p.run()
    assert done == [(False, "Canceled")]
    assert src.read_bytes() == before and not os.path.exists(str(src) + ".partial")
    _p, done, _said = _write(src, proj, src)            # and the original may be the file it replaces
    assert done[-1][0] and _members(src, fmt)["assets/b.bin"] == b"new sound"


# -- two names that differ only in case ------------------------------------------------------------------------
TWINS = {"v/E_close.mp4": b"clip" * 500, "v/e_close.mp4": b"clip" * 500, "x.txt": b"x"}


def _ignores_case(folder):
    return os.path.exists(os.path.join(str(folder), "PROJ"))


@pytest.mark.parametrize("plan_tree", [formats.plan_tree, ap_plan_tree])
@pytest.mark.parametrize("what", ["unchanged", "changed", "deleted", "replaced"])
def test_a_clip_under_two_names_stays_under_both(tmp_path, plan_tree, what):
    zp, proj = tmp_path / "a.zip", tmp_path / "proj"
    _zip(zp, TWINS)
    for name, data in TWINS.items():
        (proj / name).parent.mkdir(parents=True, exist_ok=True)
        (proj / name).write_bytes(data)
    if not _ignores_case(tmp_path):
        pytest.skip("this disk minds case: two files, two names")
    generate_checksums(str(proj))
    base, changed = read_checksums(str(proj)), set()
    listed = next(n for n in base if n.lower() == "v/e_close.mp4")
    want = dict(TWINS)
    if what == "changed":
        (proj / listed).write_bytes(b"mine")
        changed = {listed}
        want.update({n: b"mine" for n in TWINS if n.startswith("v/")})
    elif what == "deleted":
        os.remove(proj / listed)
        want = {"x.txt": b"x"}
    replace = {listed: b"baked"} if what == "replaced" else None
    if replace:
        want.update({n: b"baked" for n in TWINS if n.startswith("v/")})
    out = tmp_path / "o.zip"
    with zipfile.ZipFile(zp) as src, ZP.PartialFile(str(out)) as f:
        same = ZP.unchanged(str(proj), base, changed, src)
        plan = plan_tree(str(proj), src, same, replace=replace)
        plan.write(f)
    assert _members(out, "plain_zip") == want
    if what == "unchanged":
        assert plan.packed() == 0


def test_a_name_that_differs_in_case_is_gone_where_case_matters(tmp_path, monkeypatch):
    monkeypatch.setattr(ZP.os.path, "samefile", lambda a, b: False)
    assert ZP.case_twins(["v/e.mp4"], {"v/E.mp4": str(tmp_path / "v" / "E.mp4")}) == {}


def test_the_emulator_gets_both_names_too(tmp_path):
    proj = tmp_path / "proj"
    (proj / "v").mkdir(parents=True)
    (proj / "v" / "E.mp4").write_bytes(b"mine")
    if not _ignores_case(tmp_path):
        pytest.skip("this disk minds case: two files, two names")
    put, gone = {}, []

    class Lay:
        def put(self, arc, src, mode=None):
            put[arc] = src

        def remove(self, arc):
            gone.append(arc)

    formats.lay_changes(Lay(), str(proj), ["v/E.mp4"], ["v/Q.mp4"], zipped=True,
                        original=["v/E.mp4", "v/e.mp4", "v/q.mp4", "v/Q.mp4", "v/other"])
    assert set(put) == {"v/E.mp4", "v/e.mp4"} and sorted(gone) == ["v/Q.mp4", "v/q.mp4"]


# -- what PAD adds ---------------------------------------------------------------------------------------------
def _planned(tmp_path, files, **kw):
    src, proj = _case(tmp_path, "plain_zip", files)
    out = tmp_path / "o.zip"
    with zipfile.ZipFile(src) as z, ZP.PartialFile(str(out)) as f:
        plan = formats.plan_tree(str(proj), z, ZP.unchanged(str(proj), read_checksums(str(proj)), set(), z), **kw)
        plan.write(f)
    return plan, zipfile.ZipFile(out)


def test_the_modes_folder_takes_the_place_of_the_one_there(tmp_path):
    files = {**FILES, "pad/old.so": b"old", "top.sh": b"old top"}

    def rewrite(rel, data):
        return data + b"pad: 1\n" if rel == "config/list.yaml" else data
    rewrite.names = {"list.yaml", "GAME.PY"}
    plan, z = _planned(tmp_path, files, pad_modes=([("modes/m.json", b"{}", 0o644), ("pad.so", b"so", 0o755)], rewrite,
                                                   "pad", [("top.sh", b"new top", 0o755)]))
    with z:
        names = z.namelist()
        assert len(names) == len(set(names))
        assert "pad/old.so" not in names and {"pad/", "pad/modes/"} <= set(names)
        assert z.getinfo("pad/").external_attr == (0o40755 << 16) | 0x10
        assert z.read("pad/pad.so") == b"so" and z.getinfo("pad/pad.so").external_attr >> 16 == 0o100755
        assert z.read("top.sh") == b"new top" and z.read("config/list.yaml") == FILES["config/list.yaml"] + b"pad: 1\n"
    assert plan.source("game.py") is not None           # the rewrite left it as it was
    assert plan.source("config/list.yaml") is None


def test_a_pinheck_card_takes_its_program_and_sounds(tmp_path):
    files = {"Jetsons/JETSONS.PRG": b"prg", "Jetsons/a.wav": b"a", "Jetsons/b.wav": b"b"}

    def rewrite(rel, data):
        return b"modes " + data
    rewrite.names = {"jetsons.prg"}
    plan, z = _planned(tmp_path, files, pad_modes=([("b.wav", b"my b"), ("new.wav", b"my new")], rewrite, None))
    with z:
        assert {n: z.read(n) for n in z.namelist() if not n.endswith("/")} == {
            "Jetsons/JETSONS.PRG": b"modes prg", "Jetsons/a.wav": b"a", "Jetsons/b.wav": b"my b",
            "Jetsons/new.wav": b"my new"}
    assert plan.source("Jetsons/a.wav") is not None


def test_an_extra_beats_a_setting_which_beats_the_file(tmp_path):
    _plan, z = _planned(tmp_path, FILES, replace={"game.py": b"set", "assets/b.bin": b"set", "nowhere": b"set"},
                        extras=[("game.py", b"extra", 0o755)])
    with z:
        assert z.read("game.py") == b"extra" and z.read("assets/b.bin") == b"set"
        assert "nowhere" not in z.namelist()


@pytest.mark.parametrize("fmt,mfr", [("rm_pkg", "spooky"), ("plain_zip", "spooky")])
def test_the_project_travels_in_it_once(tmp_path, fmt, mfr):
    src, proj = _case(tmp_path, fmt)
    out = tmp_path / NAMES[fmt].replace("rm-", "rm-")
    bundle = tmp_path / "b.zip"
    (proj / "assets" / "b.bin").write_bytes(b"one")

    class Carry:
        def packed(self):
            return str(bundle)
    for n in (b"first", b"second"):
        with zipfile.ZipFile(bundle, "w") as z:
            z.writestr("manifest.json", n)
        _p, done, _said = _write(out, proj, out, carry=Carry())
        assert done[-1][0], done
        with _open(out, fmt) as z:
            assert z.namelist().count(project_carrier.NAME) == 1
            assert z.getinfo(project_carrier.NAME).compress_type == zipfile.ZIP_STORED
            assert z.read(project_carrier.NAME) == bundle.read_bytes()
