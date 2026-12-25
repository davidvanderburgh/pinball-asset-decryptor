"""PAD-2454: a game's root partition as independent packed pieces (tools/jjp_emu/rootpieces.py)."""
import gzip
import os
import random
import shutil
import struct
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "jjp_emu"))
import rootpieces as rp  # noqa: E402

BS = 4096
NAME = "sda3.ext4-ptcl-img.gz."
posix = pytest.mark.skipif(not hasattr(os, "pwrite"), reason="packs under Linux only")


def head_for(used, total):
    """The header and block map partclone 0.3.27 writes for these used blocks (with checksums)."""
    head = bytearray(b"partclone-image\0" + b"0.3.27".ljust(14, b"\0") + b"0002" + struct.pack("<H", 0xC0DE))
    head += b"EXTFS".ljust(16, b"\0")
    head += struct.pack("<QQQQI", total * BS, total, len(used), len(used), BS)
    head += struct.pack("<IHHHHIBB", 18, 2, 64, 0x20, 4, 256, 1, 1)
    head = head[:106]
    head += rp._crc(bytes(head))
    assert len(head) == rp.HEAD
    bits = bytearray((total + 7) // 8)
    for b in used:
        bits[b // 8] |= 1 << b % 8
    return bytes(head) + bytes(bits) + rp._crc(bytes(bits))


@pytest.fixture
def disk(tmp_path, monkeypatch):
    """A 5-group "partition" with 1500 used blocks, and the header partclone would give for it."""
    rnd = random.Random(2454)
    total = 5 * rp.GROUP - 7
    used = sorted(rnd.sample(range(total), 1500))
    raw = tmp_path / "root.raw"
    with open(raw, "wb") as f:
        f.truncate(total * BS)
        for b in used:
            f.seek(b * BS)
            f.write(rnd.randbytes(64) * (BS // 64))

    def layout(_raw):
        lay = rp.Layout(head_for(used, total))
        lay.head = rp.plain_head(lay.head[:rp.HEAD]) + lay.head[rp.HEAD:]
        return lay.ready()
    monkeypatch.setattr(rp, "read_layout", layout)
    monkeypatch.setattr(rp, "MEMBER", 64 << 10)
    return raw, used, total, layout(None)


def stream(raw, used, lay):
    with open(raw, "rb") as f:
        out = [lay.head]
        for b in used:
            f.seek(b * BS)
            out.append(f.read(BS))
    return b"".join(out)


def poke(raw, block, data=b"changed!"):
    with open(raw, "r+b") as f:
        f.seek(block * BS)
        f.write(data)


def test_ranges_cover_the_partition_once_and_end_on_block_groups(disk):
    _raw, _used, total, lay = disk
    ranges = rp.choose_ranges(lay)
    at = 0
    for first, n in ranges:
        assert first == at and n > 0
        at += n
        assert at == total or at % rp.GROUP == 0
    assert at == total and len(ranges) <= 26
    rec = {"block_size": BS, "ranges": ranges}
    assert rp.ranges_fit(lay, rec)
    assert not rp.ranges_fit(lay, dict(rec, block_size=1024))
    assert not rp.ranges_fit(lay, dict(rec, ranges=ranges[:-1]))
    assert not rp.ranges_fit(lay, {}) and not rp.ranges_fit(lay, {"block_size": BS, "ranges": None})


def test_a_partition_with_more_pieces_than_the_installer_reads_is_not_made():
    lay = rp.Layout(head_for(range(0, 60 * rp.GROUP, 97), 60 * rp.GROUP)).ready()
    assert len(rp.choose_ranges(lay)) == rp.PIECES <= 26


def test_a_header_of_another_kind_is_refused():
    head = bytearray(head_for([1], 100)[:rp.HEAD])
    assert struct.unpack_from("<HHI", rp.plain_head(bytes(head)), 96) == (0, 0, 0)
    head[60] ^= 1
    with pytest.raises(rp.PieceError):
        rp.plain_head(bytes(head))
    with pytest.raises(rp.PieceError):
        rp.Layout(b"\0" * 200)


@posix
def test_the_pieces_joined_are_partclones_stream_and_unpack_to_the_same_disk(disk, tmp_path):
    raw, used, _total, lay = disk
    told = []
    rec, names, written = rp.pack(str(raw), str(tmp_path / "p"), NAME, ready=lambda n, p: told.append(n))
    assert names == written == told and names[0] == NAME + "aa"
    files = [str(tmp_path / "p" / n) for n in names]
    assert gzip.decompress(b"".join(open(f, "rb").read() for f in files)) == stream(raw, used, lay)
    assert b"".join(rp.inflate_ahead(files)) == stream(raw, used, lay)
    rp.unpack(files, rec, str(tmp_path / "back"))
    assert open(tmp_path / "back", "rb").read() == open(raw, "rb").read()


@posix
def test_only_the_piece_that_changed_is_packed_again(disk, tmp_path):
    raw, used, _total, lay = disk
    out = str(tmp_path / "p")
    rec, names, _w = rp.pack(str(raw), out, NAME)
    before = {n: open(os.path.join(out, n), "rb").read() for n in names}
    same, _names, written = rp.pack(str(raw), str(tmp_path / "q"), NAME, old=rec)
    assert written == [] and same == rec

    first, n = rec["ranges"][2]
    poke(raw, next(b for b in used if first <= b < first + n))
    rec2, names2, written = rp.pack(str(raw), str(tmp_path / "q"), NAME, old=rec)
    assert written == [names[2]] and names2 == names
    assert [a == b for a, b in zip(rec["content"], rec2["content"])].count(False) == 1
    files = [os.path.join(str(tmp_path / "q") if n in written else out, n) for n in names]
    assert open(files[2], "rb").read() != before[names[2]]
    assert gzip.decompress(b"".join(open(f, "rb").read() for f in files)) == stream(raw, used, lay)


@posix
def test_a_damaged_or_missing_piece_is_an_error_not_a_bad_disk(disk, tmp_path):
    raw, _used, _total, _lay = disk
    rec, names, _w = rp.pack(str(raw), str(tmp_path / "p"), NAME)
    files = [str(tmp_path / "p" / n) for n in names]
    with pytest.raises(rp.PieceError):
        rp.unpack(files[:-1], rec, str(tmp_path / "x"))
    with pytest.raises(rp.PieceError):
        rp.unpack([files[0], files[2], files[1]] + files[3:], rec, str(tmp_path / "x"))
    data = bytearray(open(files[1], "rb").read())
    data[len(data) // 2] ^= 0x55
    open(files[1], "wb").write(data)
    with pytest.raises(rp.PieceError):
        rp.unpack(files, rec, str(tmp_path / "x"))


@posix
def test_the_packer_stops_when_its_caller_does(disk, tmp_path):
    raw = disk[0]

    def ready(_n, _p):
        raise KeyboardInterrupt
    with pytest.raises(KeyboardInterrupt):
        rp.pack(str(raw), str(tmp_path / "p"), NAME, ready=ready)


def test_inflate_reads_members_padding_and_reports_damage(tmp_path):
    a, b = gzip.compress(b"one" * 1000), gzip.compress(b"two" * 1000)
    p = tmp_path / "a"
    p.write_bytes(b"skip" + a + b[:9])
    q = tmp_path / "b"
    q.write_bytes(b[9:] + b"\0" * 600)
    src = [rp.Source(str(p), 4, len(a) + 9), rp.file_source(str(q))]
    counted = []
    assert b"".join(rp.inflate(src, counted.append)) == b"one" * 1000 + b"two" * 1000
    assert sum(counted) == len(a) + len(b) + 600
    with pytest.raises(rp.PieceError):
        list(rp.inflate(src[:1]))
    q.write_bytes(b[9:] + b"rubbish")
    with pytest.raises(rp.PieceError):
        list(rp.inflate_ahead([src[0], rp.file_source(str(q))]))


@posix
@pytest.mark.skipif(not (shutil.which("partclone.ext4") and shutil.which("mkfs.ext4")), reason="needs partclone")
def test_against_the_real_partclone(tmp_path):
    raw, src = str(tmp_path / "r.raw"), tmp_path / "files"
    src.mkdir()
    for i in range(20):
        (src / ("f%d" % i)).write_bytes(random.Random(i).randbytes(300000))
    subprocess.run(["mkfs.ext4", "-q", "-d", str(src), raw, "300M"], check=True)
    rec, names, _w = rp.pack(raw, str(tmp_path / "p"), NAME)
    files = [str(tmp_path / "p" / n) for n in names]
    out = str(tmp_path / "back.raw")
    subprocess.run("cat %s/%sa? | gunzip -c | partclone.restore --restore_raw_file -C -s - -o %s"
                   % (tmp_path / "p", NAME, out), shell=True, check=True, capture_output=True)
    subprocess.run(["e2fsck", "-fn", out], check=True, capture_output=True)
    rp.unpack(files, rec, str(tmp_path / "mine.raw"))
    lay = rp.read_layout(raw)
    with open(raw, "rb") as a, open(out, "rb") as b, open(tmp_path / "mine.raw", "rb") as c:
        for off, n in lay.runs(0, lay.total):
            for f in (a, b, c):
                f.seek(off)
            data = a.read(n)
            assert b.read(n) == data and c.read(n) == data
