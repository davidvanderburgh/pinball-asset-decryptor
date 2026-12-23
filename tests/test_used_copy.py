"""core/used_copy.py: the one pass that copies, digests and hashes a partition (PAD-2329)."""
import hashlib
import io
import os
import random
import shutil
import subprocess

import pytest

from pinball_decryptor.core import used_copy as uc
from pinball_decryptor.plugins.stern.ext4 import Ext4Reader

RIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "spike2_emu")
BLOCK = 4096


def _sha(b):
    return hashlib.sha256(bytes(b)).hexdigest()


def _disk(blocks, seed=1):
    return bytearray(random.Random(seed).randbytes(blocks * BLOCK))


def _reader(disk, log=None):
    def read(off, n):
        if log is not None:
            log.append((off, n))
        return bytes(disk[off:off + n])
    return read


def _content(disk, f):
    out = bytearray(f.size)
    for foff, off, n in f.runs:
        out[foff:foff + n] = disk[off:off + n]
    return out


def _run(foff, block, n):
    return foff * BLOCK, block * BLOCK, n


@pytest.fixture(autouse=True)
def _small_pieces(monkeypatch):
    monkeypatch.setattr(uc, "PIECE", 3 * BLOCK)
    monkeypatch.setattr(uc, "_ZERO_PIECE", bytes(3 * BLOCK))


FILES = [
    uc.FileMap(1, 5 * BLOCK - 7, [_run(0, 2, 5 * BLOCK - 7)]),                                  # plain, short tail
    uc.FileMap(2, 9 * BLOCK, [_run(0, 40, 4 * BLOCK), _run(4, 20, 5 * BLOCK)]),                 # pieces out of order
    uc.FileMap(3, 30 * BLOCK + 5, [_run(2, 10, BLOCK), _run(8, 12, 2 * BLOCK)]),                # holes, front to end
    uc.FileMap(4, 0, []),                                                                       # empty
    uc.FileMap(5, 3 * BLOCK, []),                                                               # nothing but a hole
    uc.FileMap(6, 8 * BLOCK, [_run(0, 30, 4 * BLOCK), _run(4, 50, 4 * BLOCK)]),                 # split, in order
]


def test_several_reads_at_once_only_where_they_share_no_file_position(tmp_path):
    p = tmp_path / "part.bin"
    p.write_bytes(bytes(range(256)) * 40)
    with open(p, "rb") as f:
        read = uc.reads(f, 100)
        assert read(5, 20) == p.read_bytes()[105:125]
        assert read.readers == (uc.READERS if hasattr(os, "pread") else 1)
    with open(p, "r+b") as f:
        read = uc.reads(f, 0)
        f.seek(0)
        f.write(b"new")
        assert (read(0, 3), read.readers) == (b"new", 1)
    assert uc.reads(io.BytesIO(b"abcdef"), 2)(1, 2) == b"de"


@pytest.mark.parametrize("readers", [1, 3])
def test_one_pass_copies_and_hashes_and_reads_each_byte_once(readers):
    disk = _disk(64)
    ranges = [(0, 25 * BLOCK), (30 * BLOCK, 30 * BLOCK)]
    log, out, moved = [], bytearray(len(disk)), []
    pieces = uc.schedule(ranges, FILES)

    def write(off, data):
        out[off:off + len(data)] = data
    digests, hashes = uc.run_pass(_reader(disk, log), pieces, FILES, write=write, moved=moved.append,
                                  batch=5 * BLOCK, readers=readers)
    assert hashes == {f.key: _sha(_content(disk, f)) for f in FILES}
    assert digests == [_sha(disk[o:o + n]) for o, n in pieces]
    for off, n in ranges:
        assert out[off:off + n] == disk[off:off + n]
    assert out[25 * BLOCK:30 * BLOCK] == bytes(5 * BLOCK)        # free space was left alone
    seen = sorted(log)
    assert all(a[0] + a[1] <= b[0] for a, b in zip(seen, seen[1:]))
    assert sum(n for _o, n in log) == sum(n for _o, n in ranges) == sum(moved)


def test_random_layouts_hash_right_in_one_read():
    for seed in range(40):
        rnd = random.Random(seed)
        disk = _disk(200, seed)
        free = list(range(200))
        cuts = sorted(rnd.sample(range(1, 200), 30))
        spans = [free[a:b] for a, b in zip([0] + cuts, cuts + [200])]
        rnd.shuffle(spans)
        files = []
        for key in range(8):
            runs, log = [], 0
            for span in [spans.pop() for _ in range(rnd.randint(1, 3))]:
                log += rnd.choice((0, 0, 4))
                runs.append(_run(log, span[0], len(span) * BLOCK))
                log += len(span)
            size = runs[-1][0] + runs[-1][2] - rnd.randint(0, 9)
            foff, off, _n = runs[-1]
            runs[-1] = (foff, off, size - foff)
            files.append(uc.FileMap(key, size, runs))
        pieces, log = uc.schedule([(0, len(disk))], files), []
        _d, hashes = uc.run_pass(_reader(disk, log), pieces, files, batch=7 * BLOCK)
        assert hashes == {f.key: _sha(_content(disk, f)) for f in files}, seed
        assert sum(n for _o, n in log) == len(disk), seed


def test_two_files_on_one_block_are_still_hashed_right():
    disk = _disk(20)
    files = [uc.FileMap(1, 6 * BLOCK, [_run(0, 8, 3 * BLOCK), _run(3, 2, 3 * BLOCK)]),
             uc.FileMap(2, 4 * BLOCK, [_run(0, 9, 4 * BLOCK)])]
    _d, hashes = uc.run_pass(_reader(disk), uc.schedule([(0, len(disk))], files), files)
    assert hashes == {f.key: _sha(_content(disk, f)) for f in files}


def test_blank_pieces_are_digested_but_not_written():
    disk = bytearray(9 * BLOCK)
    disk[4 * BLOCK] = 1
    wrote = []
    digests, _h = uc.run_pass(_reader(disk), uc.schedule([(0, len(disk))], []),
                              write=lambda off, data: wrote.append(off))
    assert wrote == [3 * BLOCK] and len(digests) == 3


def test_a_source_that_ends_early_is_an_error():
    disk = _disk(4)
    with pytest.raises(EOFError):
        uc.run_pass(_reader(disk), [(0, 5 * BLOCK)])


def test_refresh_reads_only_what_was_touched():
    disk = _disk(12)
    pieces = uc.schedule([(0, len(disk))], [])
    digests, _h = uc.run_pass(_reader(disk), pieces)
    disk[3 * BLOCK - 1:3 * BLOCK + 1] = b"ab"                   # over the edge of two pieces
    log = []
    assert uc.refresh(_reader(disk, log), pieces, digests, [(3 * BLOCK - 1, 2)]) == \
        uc.run_pass(_reader(disk), pieces)[0]
    assert sorted(log) == pieces[:2]
    with pytest.raises(ValueError):
        uc.refresh(_reader(disk), pieces[:2], digests[:2], [(7 * BLOCK, 1)])


# ------------------------------------------------------------------ a real filesystem
real_ext4 = pytest.mark.skipif(os.name == "nt" or not shutil.which("mke2fs") or not shutil.which("debugfs"),
                               reason="needs e2fsprogs")


def _make_fs(tmp_path, kind):
    src = tmp_path / "tree"
    (src / "sub").mkdir(parents=True)
    rnd = random.Random(7)
    for i in range(60):
        (src / "sub" / ("f%02d" % i)).write_bytes(rnd.randbytes(rnd.randint(0, 90_000)))
    with open(src / "holes", "wb") as f:
        f.seek(300_000)
        f.write(rnd.randbytes(50_000))
        f.truncate(900_001)
    os.link(src / "sub" / "f01", src / "again")
    img = tmp_path / "fs.img"
    with open(img, "wb") as f:
        f.truncate(48 << 20)
    subprocess.run(["mke2fs", "-q", "-F", "-t", kind, "-b", "1024", "-d", str(src), str(img)], check=True)
    big = tmp_path / "big"
    big.write_bytes(rnd.randbytes(3_000_000))
    cmds = ["rm sub/f%02d" % i for i in range(0, 60, 2)] + ["write %s big" % big]
    subprocess.run(["debugfs", "-w", "-f", "-", str(img)], input="\n".join(cmds) + "\n", text=True, check=True,
                   capture_output=True)
    subprocess.run(["e2fsck", "-fy", str(img)], capture_output=True)
    return img


@real_ext4
@pytest.mark.parametrize("kind", ["ext4", "ext3"])
def test_a_real_filesystem_copies_clean_and_hashes_like_a_tree_walk(tmp_path, kind, monkeypatch):
    monkeypatch.syspath_prepend(RIG)
    import treesync as ts
    img = _make_fs(tmp_path, kind)
    size = os.path.getsize(img)
    out = tmp_path / "out.img"
    with open(img, "rb") as f, open(out, "wb") as o:
        o.truncate(size)
        reader = Ext4Reader(f, 0, size)

        def read(off, n):
            return os.pread(f.fileno(), n, off)
        ranges = uc.copy_ranges(read, size, join=0)
        assert ranges and sum(n for _o, n in ranges) < size // 2
        files = uc.file_maps(reader)
        digests, hashes = uc.run_pass(read, uc.schedule(ranges, files), files,
                                      write=lambda off, data: os.pwrite(o.fileno(), data, off))
        man = ts.hash_tree(reader)
    assert {rel: hashes[man.inodes[rel]] for rel in man.files} == {rel: r.sha256 for rel, r in man.files.items()}
    assert "again" in man.files and "holes" in man.files and man.files["big"].size == 3_000_000
    assert subprocess.run(["e2fsck", "-fn", str(out)], capture_output=True).returncode == 0
    with open(out, "rb") as f:
        assert ts.hash_tree(Ext4Reader(f, 0, size)) == man


@real_ext4
def test_an_unclean_filesystem_says_copy_everything(tmp_path):
    img = _make_fs(tmp_path, "ext4")
    subprocess.run(["debugfs", "-w", "-R", "set_super_value state 0", str(img)], check=True, capture_output=True)
    with open(img, "rb") as f:
        assert uc.copy_ranges(lambda off, n: os.pread(f.fileno(), n, off), os.path.getsize(img)) is None
