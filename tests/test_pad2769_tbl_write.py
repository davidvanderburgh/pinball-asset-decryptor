"""PAD-2769: a Big Lebowski Write copies the files that did not change compressed as they are, under their new name."""
import io
import os
import struct
import zipfile
import zlib

import pytest

from pinball_decryptor.core import zip_patch as ZP
from pinball_decryptor.core.checksums import generate_checksums
from pinball_decryptor.plugins.dp.pipeline import TblWritePipeline

BIG = os.urandom(300_000) + b"x" * 300_000


def _raw(path, name):
    with zipfile.ZipFile(path) as z:
        i = z.getinfo(name)
    with open(path, "rb") as f:
        f.seek(i.header_offset + 26)
        n, x = struct.unpack("<HH", f.read(4))
        f.seek(n + x, 1)
        return f.read(i.compress_size)


def _update(path, files, level=1):
    """A 1.15 update, packed at another level than PAD's: a file compressed again has other bytes."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=level) as z:
        for rel, (data, mode) in files.items():
            i = zipfile.ZipInfo("1.15/" + rel, (2021, 2, 3, 4, 5, 6))
            i.external_attr, i.create_system, i.compress_type = mode << 16, 3, zipfile.ZIP_DEFLATED
            z.writestr(i, data, compresslevel=level)


FILES = {"start": (b"#!/bin/sh\n" * 90, 0o100755), "delta": (b"1.13,1.10", 0o100644), "assets/": (b"", 0o40755),
         "assets/a.wav": (b"RIFF" + b"a" * 5000, 0o100644), "assets/big.cdmd": (BIG, 0o100644),
         "assets/empty.wav": (b"", 0o100644), "pad_project.zip": (b"old", 0o100644)}


@pytest.fixture
def project(tmp_path):
    z, proj = tmp_path / "TBL-v1.15.zip", tmp_path / "proj"
    _update(z, FILES)
    for rel, (data, _m) in FILES.items():
        if not rel.endswith("/"):
            f = proj / "1.15" / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)
    generate_checksums(str(proj))
    return z, proj


def _write(z, proj, out, before=None):
    said, done = [], []
    p = TblWritePipeline(str(z), str(proj), str(out), lambda t, *a: said.append(t), lambda *a: None,
                         lambda *a: None, lambda ok, m: done.append((ok, m)))
    if before:
        before(p)
    p.run()
    return done[0], said


def test_one_sound_changed_and_the_rest_goes_over_as_it_is(project, tmp_path):
    z, proj = project
    (proj / "1.15/assets/a.wav").write_bytes(b"RIFF" + b"new" * 900)
    (proj / "1.15/assets/added.wav").write_bytes(b"RIFFadded")
    out = tmp_path / "TBL-v1.16.zip"
    (ok, msg), said = _write(z, proj, out)
    assert ok, msg
    with zipfile.ZipFile(out) as got, zipfile.ZipFile(z) as src:
        assert got.testzip() is None
        kept = [n for n in FILES if n not in ("delta", "pad_project.zip")]
        assert sorted(got.namelist()) == sorted(["1.16/" + n for n in kept] + ["1.16/delta", "1.16/assets/added.wav"])
        for n in kept:
            a, b = src.getinfo("1.15/" + n), got.getinfo("1.16/" + n)
            assert (a.date_time, a.external_attr, a.create_system) == (b.date_time, b.external_attr, b.create_system)
            if n != "assets/a.wav":
                assert got.read(b) == src.read(a) and _raw(out, b.filename) == _raw(z, a.filename)
        assert got.read("1.16/assets/a.wav") == b"RIFF" + b"new" * 900
        assert got.read("1.16/assets/added.wav") == b"RIFFadded" and got.read("1.16/delta") == b"1.15"
    assert any("unchanged file(s) copied as they are, 3 packed" in s for s in said)


def test_settings_and_remote_access_files_take_the_place_of_the_updates_own(project, tmp_path):
    z, proj = project
    out = tmp_path / "TBL-v1.16.zip"
    p = TblWritePipeline(str(z), str(proj), str(out), *[lambda *a: None] * 4)
    p._baked = {"1.15/assets/a.wav": b"baked"}
    p._rebuild({}, "1.15", "1.16", ["1.15"], [("start", b"pad's", 0o755), ("start.game", b"the game", 0o755)])
    with zipfile.ZipFile(out) as got:
        assert got.namelist().count("1.16/start") == 1 and got.read("1.16/start") == b"pad's"
        assert got.getinfo("1.16/start.game").external_attr >> 16 == 0o100755
        assert got.read("1.16/assets/a.wav") == b"baked"


def test_a_damaged_original_is_refused_and_the_last_build_stays(project, tmp_path):
    z, proj = project
    with zipfile.ZipFile(z) as src:
        at = src.getinfo("1.15/assets/big.cdmd").header_offset
    blob = bytearray(z.read_bytes())
    blob[at + 90_000] ^= 0xFF
    z.write_bytes(bytes(blob))
    out = tmp_path / "TBL-v1.16.zip"
    out.write_bytes(b"the last one")
    (ok, msg), _said = _write(z, proj, out)
    assert not ok and "damaged" in msg and "big.cdmd" in msg
    assert out.read_bytes() == b"the last one" and not os.path.exists(str(out) + ".partial")


def test_a_cancel_leaves_nothing_half_made(project, tmp_path, monkeypatch):
    z, proj = project
    out = tmp_path / "TBL-v1.16.zip"
    real = ZP.ZipPlan.write

    def stop(self, *a, **k):
        p.cancel()
        return real(self, *a, **k)

    monkeypatch.setattr(ZP.ZipPlan, "write", stop)
    p = None

    def keep(x):
        nonlocal p
        p = x

    (ok, _msg), _said = _write(z, proj, out, keep)
    assert not ok and not out.exists() and not os.path.exists(str(out) + ".partial")


@pytest.mark.parametrize("method", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2])
@pytest.mark.parametrize("harm", ["", "byte", "crc"])
def test_the_check_of_copied_members(method, harm):
    data = b"z" * (9 << 20) + os.urandom(5 << 20)           # unpacks to more than one chunk
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", method) as z:
        z.writestr("none", b"")
        z.writestr("m", data)
    blob = bytearray(b.getvalue())
    src = zipfile.ZipFile(io.BytesIO(bytes(blob)))
    if harm == "byte":
        blob[src.getinfo("m").header_offset + src.getinfo("m").compress_size - 9000] ^= 1
        src = zipfile.ZipFile(io.BytesIO(bytes(blob)))
    elif harm == "crc":
        src.getinfo("m").CRC ^= 1
    out = io.BytesIO()
    if harm and method != zipfile.ZIP_BZIP2:                # bzip2 goes over unchecked
        with pytest.raises(ZP.SourceError, match="m: "):
            ZP.ZipPlan(src).write(out, check=True)
        return
    ZP.ZipPlan(src).write(out, check=True)
    if not harm:
        got = zipfile.ZipFile(io.BytesIO(out.getvalue()))
        assert got.read("m") == data and zlib.crc32(data) == got.getinfo("m").CRC
