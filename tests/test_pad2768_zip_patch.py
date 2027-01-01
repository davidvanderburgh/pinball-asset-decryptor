"""PAD-2768: an American Pinball Write in one pass: unchanged members copied compressed as they are, the rest packed."""
import io
import json
import os
import struct
import threading
import zipfile

import pytest

from pinball_decryptor.core import project_carrier, zip_patch as ZP
from pinball_decryptor.core.checksums import generate_checksums
from pinball_decryptor.plugins.ap import formats, pipeline, video_modes
from pinball_decryptor.plugins.ap.crypto import AesPkgReader, AesPkgWriter, decrypt_aes_pkg, encrypt_aes_pkg
from pinball_decryptor.plugins.ap.games import AES_CHUNK_SIZE

HDR = 30


def _zi(name, mode=0o644, system=3, date=(2022, 3, 4, 5, 6, 8), method=zipfile.ZIP_DEFLATED):
    i = zipfile.ZipInfo(name, date)
    i.external_attr, i.create_system, i.compress_type = (0o100000 | mode) << 16, system, method
    return i


def _zip(members):
    """Bytes of a zip of [(ZipInfo or name, data)]."""
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for i, d in members:
            z.writestr(_zi(i) if isinstance(i, str) else i, d)
    return b.getvalue()


def _raw(blob, info):
    n, x = struct.unpack("<HH", blob[info.header_offset + 26:info.header_offset + 30])
    at = info.header_offset + HDR + n + x
    return blob[at:at + info.compress_size]


def _write(plan, **kw):
    out = io.BytesIO()
    plan.write(out, **kw)
    return out.getvalue()


def _no_threads():
    return [t.name for t in threading.enumerate() if t.name.startswith("zip-")] == []


# ---- the plan --------------------------------------------------------------------------------------------------
def test_copied_members_are_the_makers_bytes_date_and_mode(tmp_path):
    big = os.urandom(5 << 20) + b"x" * (5 << 20)
    blob = _zip([(_zi("game/run.sh", 0o755), b"#!/bin/sh\n" * 50), ("game/big.bin", big), ("game/a.wav", b"a" * 999),
                 (_zi("game/stored.ogg", method=zipfile.ZIP_STORED), b"OggS" * 40), ("empty", b"")])
    src = zipfile.ZipFile(io.BytesIO(blob))
    plan = ZP.ZipPlan(src)
    plan.put("game/a.wav", b"new", date=(2026, 2, 3, 4, 5, 6))
    plan.put("pad/x.mode", b"m", 0o600)
    f = tmp_path / "f.bin"
    f.write_bytes(os.urandom(9 << 20))              # larger than the spool: waits on disk
    plan.put_file("added.bin", str(f))
    said = []
    out = _write(plan, progress=lambda d, t, n: said.append((d, t)), spool_dir=str(tmp_path))
    got = zipfile.ZipFile(io.BytesIO(out))
    assert got.testzip() is None
    assert got.namelist() == ["game/run.sh", "game/big.bin", "game/a.wav", "game/stored.ogg", "empty", "pad/x.mode",
                              "added.bin"]
    for n in ("game/run.sh", "game/big.bin", "game/stored.ogg", "empty"):
        a, b = src.getinfo(n), got.getinfo(n)
        assert _raw(blob, a) == _raw(out, b)
        assert (a.date_time, a.external_attr, a.create_system, a.compress_type) == (
            b.date_time, b.external_attr, b.create_system, b.compress_type)
    assert got.read("game/a.wav") == b"new" and got.read("added.bin") == f.read_bytes()
    assert got.getinfo("game/a.wav").external_attr == src.getinfo("game/a.wav").external_attr
    assert got.getinfo("pad/x.mode").external_attr >> 16 == 0o100600
    assert said[-1][0] == said[-1][1] and [d for d, _ in said] == sorted(d for d, _ in said)
    assert os.listdir(tmp_path) == ["f.bin"] and _no_threads()


def test_a_name_twice_keeps_the_last_and_names_keep_their_bytes():
    """Houdini, Hot Wheels, Oktoberfest hold names twice; Oktoberfest has UTF-8 names not flagged as such."""
    with pytest.warns(UserWarning):
        blob = _zip([("a", b"old"), ("b", b"b"), ("a", b"new"), ("dir/", b""), ("sp@@ter.png", b"s"), ("q@@.png", b"q")])
    utf = "ä".encode("utf-8")
    blob = blob.replace(b"@@", utf)
    src = zipfile.ZipFile(io.BytesIO(blob))
    odd = [n for n in src.namelist() if n.startswith(("sp", "q"))]
    assert "ä" not in odd[0]                        # zipfile reads them as cp437
    plan = ZP.ZipPlan(src)
    plan.put(odd[1], b"replaced")
    plan.put("für.txt", b"flagged")
    out = _write(plan)
    got = zipfile.ZipFile(io.BytesIO(out))
    assert got.namelist() == ["b", "a", "dir/", *odd, "für.txt"] and got.read("a") == b"new"
    assert out.count(b"sp" + utf + b"ter.png") == 2 and out.count(b"q" + utf + b".png") == 2
    assert got.getinfo("für.txt").flag_bits & 0x800 and not got.getinfo(odd[0]).flag_bits & 0x800


def test_zip64_when_sizes_offsets_or_the_count_need_it(monkeypatch):
    """The real limits are 2 GB and 65535 files: lowered here, zipfile itself has to read the result."""
    blob = _zip([("n%d" % i, os.urandom(300)) for i in range(12)])
    monkeypatch.setattr(ZP, "ZIP64_LIMIT", 250)
    monkeypatch.setattr(ZP, "COUNT_LIMIT", 5)
    src = zipfile.ZipFile(io.BytesIO(blob))
    plan = ZP.ZipPlan(src)
    plan.put("new", b"z" * 4000)
    out = _write(plan)
    assert b"PK\x06\x06" in out and b"PK\x06\x07" in out
    got = zipfile.ZipFile(io.BytesIO(out))
    assert got.testzip() is None and len(got.namelist()) == 13
    assert all(got.read(n) == src.read(n) for n in src.namelist()) and got.read("new") == b"z" * 4000
    again = zipfile.ZipFile(io.BytesIO(_write(ZP.ZipPlan(got))))       # and it is a source itself
    assert again.testzip() is None and again.read("n3") == src.read("n3")


def test_rename_moves_the_bytes_and_a_data_descriptor_goes():
    class Pipe(io.RawIOBase):                       # not seekable: zipfile writes data descriptors
        def __init__(self):
            self.b = bytearray()

        def writable(self):
            return True

        def write(self, d):
            self.b += bytes(d)
            return len(d)

    p = Pipe()
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(_zi("apiav", 0o644), b"ELF" * 500)
        z.writestr("other", b"o" * 50)
    blob = bytes(p.b)
    src = zipfile.ZipFile(io.BytesIO(blob))
    assert src.getinfo("apiav").flag_bits & 8
    plan = ZP.ZipPlan(src)
    plan.rename("apiav", "apiav.pad", 0o755)
    plan.put("apiav", b"#!/bin/sh\n", 0o755)
    out = _write(plan)
    got = zipfile.ZipFile(io.BytesIO(out))
    assert _raw(out, got.getinfo("apiav.pad")) == _raw(blob, src.getinfo("apiav"))
    assert got.getinfo("apiav.pad").external_attr >> 16 == 0o100755 and not got.getinfo("apiav.pad").flag_bits & 8
    assert got.read("apiav") == b"#!/bin/sh\n" and got.testzip() is None


def test_cancel_and_errors_stop_every_thread(tmp_path):
    blob = _zip([("n%d" % i, os.urandom(3 << 20)) for i in range(30)])
    src = zipfile.ZipFile(io.BytesIO(blob))
    out = io.BytesIO()
    plan = ZP.ZipPlan(src)
    plan.put("late", os.urandom(20 << 20))
    with pytest.raises(ZP.Cancelled):
        plan.write(out, cancelled=lambda: out.tell() > 10 << 20, spool_dir=str(tmp_path))
    assert _no_threads() and os.listdir(tmp_path) == []

    gone = tmp_path / "gone"
    gone.write_bytes(b"x")
    plan.put_file("gone", str(gone))
    gone.unlink()
    with pytest.raises(FileNotFoundError):
        _write(plan)
    assert _no_threads()

    bad = bytearray(blob)
    bad[src.getinfo("n20").header_offset] ^= 0xFF   # the original damaged at a member to copy
    with pytest.raises(ZP.SourceError, match="n20"):
        _write(ZP.ZipPlan(zipfile.ZipFile(io.BytesIO(bytes(bad)))))
    assert _no_threads()


# ---- encrypted as it is written --------------------------------------------------------------------------------
@pytest.mark.parametrize("size", [0, 1, 15, 16, 17, AES_CHUNK_SIZE, AES_CHUNK_SIZE + 5])
def test_the_writer_makes_the_container_the_machine_unpacks(tmp_path, size):
    data = os.urandom(size)
    path = str(tmp_path / "a.pkg")
    with AesPkgWriter(path) as w:
        for at in range(0, size, 70001):
            w.write(data[at:at + 70001])
        assert w.tell() == size and not os.path.exists(path)
    assert os.path.getsize(path) == 24 + (size + 15) // 16 * 16
    with AesPkgReader(path) as r:
        assert r.size == size and r.read() == data
    with pytest.raises(RuntimeError):
        with AesPkgWriter(path) as w:
            w.write(b"half")
            raise RuntimeError
    with AesPkgReader(path) as r:
        assert r.read() == data                     # the update that was there is still there
    assert os.listdir(tmp_path) == ["a.pkg"]


# ---- the Write -------------------------------------------------------------------------------------------------
GAME = [("houdini.py", b"import launcher\n"), (_zi("launcher.py", 0o755), b"import os\n"),
        ("assets/a.wav", b"RIFF" + bytes(range(256)) * 90), ("assets/b.wav", b"RIFF" + b"b" * 9000),
        ("assets/c.png", b"PNG" * 800), ("assets/.hidden", b"dot"), ("assets/empty/", b"")]


def _pkg(tmp_path, name="houdini-gamecode_21.10.25.pkg", members=None):
    z, path = tmp_path / (name + ".zip"), tmp_path / name
    z.write_bytes(_zip(members or GAME))
    encrypt_aes_pkg(str(z), str(path))
    z.unlink()
    return str(path)


def _run(cls, *a, tweak=None):
    res, lines = [], []
    p = cls(*a, lambda m, *_: lines.append(str(m)), lambda *_: None, lambda *_: None,
            lambda ok, msg="": res.append((ok, msg)))
    if tweak:
        tweak(p)
    p._run()
    return res[0], "\n".join(lines)


def _extract(tmp_path, pkg, name="project"):
    _run(pipeline.ExtractPipeline, pkg, str(tmp_path / name))
    return tmp_path / name


def _open(tmp_path, pkg):
    z = tmp_path / "read.zip"
    decrypt_aes_pkg(str(pkg), str(z))
    return zipfile.ZipFile(io.BytesIO(z.read_bytes())), z.read_bytes()


def _edit(project, rel, data):
    p = project / rel
    p.write_bytes(data)
    os.utime(p, (1_700_000_000, 1_700_000_000))


@pytest.fixture(autouse=True)
def _no_modes(monkeypatch):
    monkeypatch.setattr(pipeline.WritePipeline, "_title_modes", lambda self, nothing_else: None)


def test_a_write_copies_what_did_not_change(tmp_path):
    pkg = _pkg(tmp_path)
    project = _extract(tmp_path, pkg)
    assert (project / ZP.CRC_FILE).is_file()
    _edit(project, "assets/b.wav", b"RIFFnew")
    (project / "assets" / "c.png").unlink()
    (project / "assets" / "added.wav").write_bytes(b"mine")
    out = tmp_path / "build" / "houdini-gamecode_21.10.25.pkg"
    (ok, _msg), log = _run(pipeline.WritePipeline, pkg, str(project), str(out))
    assert ok and "4 unchanged file(s) copied as they are, 2 packed." in log and "Comparing" not in log
    got, blob = _open(tmp_path, out)
    stock, stock_blob = _open(tmp_path, pkg)
    assert got.testzip() is None
    assert got.namelist() == ["houdini.py", "launcher.py", "assets/a.wav", "assets/b.wav", "assets/.hidden",
                              "assets/empty/", "assets/added.wav"]
    for n in ("houdini.py", "launcher.py", "assets/a.wav", "assets/.hidden"):
        assert _raw(blob, got.getinfo(n)) == _raw(stock_blob, stock.getinfo(n))
    assert got.read("assets/b.wav") == b"RIFFnew" and got.read("assets/added.wav") == b"mine"
    assert got.getinfo("launcher.py").external_attr >> 16 == 0o100755
    assert sorted(os.listdir(out.parent)) == [out.name]


def test_an_older_project_reads_its_files_once(tmp_path):
    pkg = _pkg(tmp_path)
    project = _extract(tmp_path, pkg)
    (project / ZP.CRC_FILE).unlink()
    out = str(tmp_path / "out.pkg")
    _r, log = _run(pipeline.WritePipeline, pkg, str(project), out)
    assert "Comparing 5 file(s)" in log and "6 unchanged file(s) copied as they are, 0 packed." in log
    _r, log = _run(pipeline.WritePipeline, pkg, str(project), out)
    assert "Comparing" not in log
    (project / ZP.CRC_FILE).write_text("[not json")
    _r, log = _run(pipeline.WritePipeline, pkg, str(project), out)
    assert "Comparing 5 file(s)" in log


@pytest.mark.parametrize("sidecar", [True, False])
def test_written_against_another_version_the_project_wins(tmp_path, sidecar):
    """A file the project never touched, but that another version's package holds differently (even at the same
    length), comes from the project."""
    project = _extract(tmp_path, _pkg(tmp_path))
    other = _pkg(tmp_path, "houdini-gamecode_22.01.01.pkg",
                 [(i, (b"RIFX" + d[4:]) if getattr(i, "filename", i) == "assets/a.wav" else d) for i, d in GAME] +
                 [("assets/only_there.wav", b"x")])
    if not sidecar:
        (project / ZP.CRC_FILE).unlink()
    out = tmp_path / "out.pkg"
    _run(pipeline.WritePipeline, other, str(project), str(out))
    got, _ = _open(tmp_path, out)
    assert got.read("assets/a.wav") == (project / "assets/a.wav").read_bytes()
    assert "assets/only_there.wav" not in got.namelist() and got.testzip() is None


def test_a_missing_or_damaged_original_packs_the_folder(tmp_path):
    pkg = _pkg(tmp_path)
    project = _extract(tmp_path, pkg)
    want = {n: (project / n).read_bytes() for n in ("houdini.py", "launcher.py", "assets/a.wav", "assets/b.wav",
                                                    "assets/c.png", "assets/.hidden")}
    plain = tmp_path / "p.zip"
    decrypt_aes_pkg(pkg, str(plain))
    blob = bytearray(plain.read_bytes())
    blob[zipfile.ZipFile(plain).getinfo("assets/b.wav").header_offset] ^= 0xFF
    plain.write_bytes(blob)
    damaged = tmp_path / "houdini-gamecode_bad.pkg"
    encrypt_aes_pkg(str(plain), str(damaged))
    short = tmp_path / "houdini-gamecode_short.pkg"
    short.write_bytes(open(pkg, "rb").read()[:400])
    for original, said in ((tmp_path / "houdini-gone.pkg", "could not be read"), (short, "could not be read"),
                           (damaged, "is damaged")):
        out = tmp_path / "out.pkg"
        (ok, _), log = _run(pipeline.WritePipeline, str(original), str(project), str(out))
        got, _ = _open(tmp_path, out)
        assert ok and said in log and {n: got.read(n) for n in got.namelist()} == want
        assert not os.path.exists(str(out) + ".partial")


def test_the_output_may_be_the_original_and_a_cancel_leaves_it(tmp_path):
    pkg = _pkg(tmp_path)
    project = _extract(tmp_path, pkg)
    _edit(project, "assets/b.wav", b"RIFFnew")
    before = open(pkg, "rb").read()

    def stop(p):
        p._progress_cb = lambda *_: setattr(p, "_cancelled", True)
        p._baked_defaults = lambda: (setattr(p, "_cancelled", True), {})[1]
    with pytest.raises(pipeline.PipelineError):
        _run(pipeline.WritePipeline, pkg, str(project), pkg, tweak=stop)
    assert open(pkg, "rb").read() == before and not os.path.exists(pkg + ".partial") and _no_threads()
    _run(pipeline.WritePipeline, pkg, str(project), pkg)
    got, _ = _open(tmp_path, pkg)
    assert got.read("assets/b.wav") == b"RIFFnew" and got.testzip() is None


def test_the_carried_project_is_found_again_and_never_doubled(tmp_path):
    members = GAME + [(project_carrier.NAME, b"an older build's")]
    pkg = _pkg(tmp_path, members=members)
    project = _extract(tmp_path, pkg)
    bundle = tmp_path / "b.zip"
    with zipfile.ZipFile(bundle, "w") as z:
        z.writestr("x", b"bundle" * 99)
    out = tmp_path / "out.pkg"

    class Carry:
        def packed(self):
            return str(bundle)
    _run(pipeline.WritePipeline, pkg, str(project), str(out), tweak=lambda p: setattr(p, "carry", Carry()))
    got, blob = _open(tmp_path, out)
    assert got.namelist().count(project_carrier.NAME) == 1
    (at, size), = project_carrier._in_zip(io.BytesIO(blob))
    assert blob[at:at + size] == bundle.read_bytes()
    _run(pipeline.WritePipeline, pkg, str(project), str(out))
    assert project_carrier.NAME not in _open(tmp_path, out)[0].namelist()


def test_defaults_and_remote_access_still_win_over_the_folder(tmp_path):
    pkg = _pkg(tmp_path)
    project = _extract(tmp_path, pkg)
    plan = formats.plan_tree(str(project), replace={"houdini.py": b"baked", "launcher.py": b"no"},
                             extras=[("launcher.py", b"remote", 0o755), ("ssh/x", b"x", 0o600)])
    got = zipfile.ZipFile(io.BytesIO(_write(plan)))
    assert got.read("houdini.py") == b"baked" and got.read("launcher.py") == b"remote" and got.read("ssh/x") == b"x"
    assert ZP.CRC_FILE not in got.namelist() and not any(n.startswith(".") for n in got.namelist())


def test_the_sidecar_is_no_change_and_counts_only_for_its_md5(tmp_path):
    project = _extract(tmp_path, _pkg(tmp_path))
    kept = json.loads((project / ZP.CRC_FILE).read_text())
    assert set(kept) == {"houdini.py", "launcher.py", "assets/a.wav", "assets/b.wav", "assets/c.png"}
    n = generate_checksums(str(project))
    assert n == 5
    _edit(project, "assets/b.wav", b"RIFF" + b"c" * 9000)           # same length, and made the new baseline
    generate_checksums(str(project))
    from pinball_decryptor.core.checksums import read_checksums
    with zipfile.ZipFile(io.BytesIO(_zip(GAME))) as src:
        same = ZP.unchanged(str(project), read_checksums(str(project)), {}, src)
    assert "assets/b.wav" not in same and "assets/a.wav" in same


def test_a_video_mode_build_copies_the_game_and_keeps_apiav(tmp_path):
    pkg = _pkg(tmp_path, "tank-gamecode_1.pkg", GAME + [
        (_zi("apiav", 0o755), b"\x7fELF" * 300), ("tank/launcher.py", b"import tank\n"),
        ("tank/assets/defs/screens.json", b"{}")])
    vm = tmp_path / "vm"
    vm.mkdir()
    for n in ("m.vmcfg", "m.vmpack", "padvm_proc.py"):
        (vm / n).write_text("x = 1\n")
    out = tmp_path / "out.pkg"
    assert video_modes.write_pkg(str(vm), pkg, str(out)) == "tank/launcher.py"
    (got, blob), (stock, stock_blob) = _open(tmp_path, out), _open(tmp_path, pkg)
    assert got.testzip() is None
    assert _raw(blob, got.getinfo("apiav.pad")) == _raw(stock_blob, stock.getinfo("apiav"))
    assert b"apiav.pad" in got.read("apiav") and got.getinfo("apiav").external_attr >> 16 == 0o100755
    assert video_modes.MARK.encode() in got.read("launcher.py") and video_modes.MARK.encode() in got.read(
        "tank/launcher.py")
    assert {"tank/pad/vm/m.vmcfg", "tank/pad/vm/m.vmpack", "tank/pad/vm/padvm_proc.py",
            "tank/pad/padvm_pbio.so"} <= set(got.namelist())
    again = tmp_path / "again.pkg"                                  # a second one over the first
    video_modes.write_pkg(str(vm), str(out), str(again))
    assert sorted(_open(tmp_path, again)[0].namelist()) == sorted(got.namelist())
    with pytest.raises(ValueError):
        video_modes.write_pkg(str(vm), _pkg(tmp_path, "x.pkg", [("a", b"a")]), str(tmp_path / "no.pkg"))
    assert not [n for n in os.listdir(tmp_path) if n.startswith("no.pkg")]
