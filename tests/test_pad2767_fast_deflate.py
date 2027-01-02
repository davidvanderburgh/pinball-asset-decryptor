"""PAD-2767: the many-core gzip packing, and a Spooky zip, read back as ordinary archives."""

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


def test_it_shrinks_about_as_well_as_python_does(tmp_path):
    data, path = _data(12 * B), tmp_path / "a"
    most = len(gzip.compress(data, 9)) * 1.03
    with FD.GzipWriter(str(path)) as gz:
        gz.write(data)
    assert os.path.getsize(path) < most


def test_an_error_gets_out_and_lets_go_of_the_file(tmp_path):
    path = tmp_path / "a"
    with pytest.raises(OSError, match="stop"):
        with FD.GzipWriter(str(path), threads=2) as gz:
            gz.write(_data(9 * B))
            raise OSError("stop")
    os.remove(path)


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
    if kind == "gz":
        assert [d for d, _t in seen] == list(range(1, seen[-1][1] + 1))
    else:                                           # told in bytes (PAD-2811)
        assert seen == sorted(seen) and seen[-1][0] == seen[-1][1]
