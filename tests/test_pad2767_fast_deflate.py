"""PAD-2767: the many-core gzip and ZIP packing reads back as ordinary archives."""

import gzip
import os
import random
import tarfile
import zipfile
import zlib

import pytest

from pinball_decryptor.core import fast_deflate as FD
from pinball_decryptor.plugins.spooky import formats

B = FD.BLOCK


def _data(size, seed=1):
    """Half text that shrinks, half noise that doesn't, in stretches longer than a block."""
    rnd = random.Random(seed)
    out = bytearray()
    while len(out) < size:
        out += rnd.randbytes(3 * B // 2)
        out += b"".join(b"row %d of the table\n" % rnd.randrange(999) for _ in range(60000))
    return bytes(out[:size])


@pytest.mark.parametrize("size", [0, 1, 1000, B - 1, B, B + 1, 2 * B, 5 * B + 77])
def test_gzip_is_one_stream_that_reads_back(tmp_path, size):
    data, path = _data(size), tmp_path / "a.gz"
    with FD.GzipWriter(str(path), threads=3) as gz:
        for at in range(0, size, 300001):
            gz.write(data[at:at + 300001])
        assert gz.tell() == size
    raw = path.read_bytes()
    z = zlib.decompressobj(31)
    assert z.decompress(raw) == data
    assert z.eof and z.unused_data == b""        # one member, nothing after it
    assert gzip.decompress(raw) == data


@pytest.mark.parametrize("size", [0, 1, B - 1, B, B + 1, 2 * B, 5 * B + 77])
def test_zip_members_read_back(tmp_path, size):
    data, path, src, seen = _data(size), tmp_path / "a.zip", tmp_path / "f.bin", []
    src.write_bytes(data)
    with FD.ZipWriter(str(path), threads=3) as zf:
        zf.add_folder(zipfile.ZipInfo("d/"))
        zf.add_file(str(src), "d/from_file.bin", lambda: seen.append(1))
        zf.add(zipfile.ZipInfo("from_bytes.bin"), data, lambda: seen.append(2))
        for i in range(30):
            zf.add(zipfile.ZipInfo("small/%d" % i), b"%d" % i * i)
    assert seen == [1, 2]
    with zipfile.ZipFile(path) as zf:
        assert zf.testzip() is None
        assert zf.namelist() == ["d/", "d/from_file.bin", "from_bytes.bin"] + ["small/%d" % i for i in range(30)]
        assert zf.read("d/from_file.bin") == zf.read("from_bytes.bin") == data
        assert zf.read("small/29") == b"29" * 29
        assert all(i.compress_type == zipfile.ZIP_DEFLATED for i in zf.infolist() if not i.is_dir())


def test_it_shrinks_about_as_well_as_python_does(tmp_path):
    data, path, src = _data(12 * B), tmp_path / "a", tmp_path / "f"
    src.write_bytes(data)
    most = len(gzip.compress(data, 9)) * 1.03
    with FD.GzipWriter(str(path)) as gz:
        gz.write(data)
    assert os.path.getsize(path) < most
    with FD.ZipWriter(str(path)) as zf:          # and zipfile took the pool's blocks, not its own
        zf.add_file(str(src), "f")
    assert os.path.getsize(path) < most


def test_zipfile_still_takes_the_ready_made_blocks(tmp_path, monkeypatch):
    """ZipWriter swaps a private field of zipfile's; if Python renames it, the packing is slow again."""
    monkeypatch.setattr(FD, "_deflate", lambda data, before, last: b"PACKED")
    with FD.ZipWriter(str(tmp_path / "a.zip")) as zf:
        zf.add(zipfile.ZipInfo("a"), b"x" * 100)
    assert b"PACKED" in (tmp_path / "a.zip").read_bytes()


@pytest.mark.parametrize("writer", [FD.GzipWriter, FD.ZipWriter])
def test_an_error_gets_out_and_lets_go_of_the_file(tmp_path, writer):
    path = tmp_path / "a"
    with pytest.raises(OSError, match="stop"):
        with writer(str(path), threads=2) as w:
            if writer is FD.ZipWriter:
                for i in range(9):
                    w.add(zipfile.ZipInfo(str(i)), _data(B))
            else:
                w.write(_data(9 * B))
            raise OSError("stop")
    os.remove(path)


def test_a_file_cut_short_while_packing_is_an_error(tmp_path, monkeypatch):
    src = tmp_path / "f"
    src.write_bytes(b"x" * 100)
    monkeypatch.setattr(FD.os.path, "getsize", lambda _p: 200)
    with pytest.raises(OSError, match="changed while"):
        with FD.ZipWriter(str(tmp_path / "a.zip")) as zf:
            zf.add(zipfile.ZipInfo("f"), str(src))


@pytest.mark.parametrize("kind", ["gz", "zip"])
def test_a_spooky_project_packs_to_the_same_files(tmp_path, kind):
    src, want = tmp_path / "game", {}
    for i, size in enumerate([0, 10, 70000, B + 5, 3 * B]):
        f = src / ("d%d" % (i % 2)) / "deep" / ("f%d.bin" % i)
        f.parent.mkdir(parents=True, exist_ok=True)
        want[f.relative_to(src).as_posix()] = _data(size, i)
        f.write_bytes(want[f.relative_to(src).as_posix()])
    want["d0/deep/f0.bin"] = b"baked"
    want["pad/new.txt"] = b"extra"
    out, seen = tmp_path / "out", []
    make = formats.create_tar_gz if kind == "gz" else formats.create_zip
    make(str(src), str(out), progress_cb=lambda d, t, n: seen.append((d, t)),
         replace={"d0/deep/f0.bin": b"baked"}, extras=[("pad/new.txt", b"extra", 0o755)])
    if kind == "gz":
        with tarfile.open(out, "r:gz") as tf:
            got = {m.name: tf.extractfile(m).read() for m in tf if m.isfile()}
    else:
        with zipfile.ZipFile(out) as zf:
            assert zf.testzip() is None
            got = {n: zf.read(n) for n in zf.namelist()}
            assert zf.getinfo("pad/new.txt").external_attr >> 16 == 0o100755
    assert got == want
    assert [d for d, _t in seen] == list(range(1, seen[-1][1] + 1))
