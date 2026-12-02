"""PAD-1798: the pinned card copy's debugfs sessions run against a Linux-local
copy of the card's metadata, and only the blocks they wrote go back to the card.

On Windows the card image is read over 9p, a round trip per block: the write
session of a 548-file Godzilla copy took 30 s of a 40 s script there, 0.5 s on
a local copy.  The real round trips build a small ext4 at an offset (as a
partition sits in a card image) and skip where e2fsprogs is missing; the
pieces with no tools behind them run everywhere.
"""
import os
import shutil
import struct
import subprocess
import sys

import pytest

from pinball_decryptor.core import ext4_grow, ext4_meta

EPOCH = 1785242711
OFF = 1 << 20
KBYTES_WRITTEN = OFF + 1024 + 0x178     # s_kbytes_written: a lifetime write counter
SB_CHECKSUM = OFF + 1024 + 0x3FC        # and, with metadata_csum, the superblock's checksum

needs_e2fs = pytest.mark.skipif(
    sys.platform == "win32" or not all(shutil.which(t) for t in ("mke2fs", "debugfs", "e2fsck", "python3")),
    reason="needs e2fsprogs, python3 and a Linux bash")


class _LocalEx:
    """The executor, as this machine's own bash."""
    def to_exec_path(self, p):
        return p

    def run(self, cmd, timeout=600):
        r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, timeout=timeout)
        if r.returncode:
            raise RuntimeError("rc=%d\n%s%s" % (r.returncode, r.stdout, r.stderr))
        return r.stdout


def _debugfs(ref, cmds):
    r = subprocess.run(["debugfs", "-w", "-f", "-", ref], input="\n".join(cmds) + "\n",
                       capture_output=True, text=True,
                       env=dict(os.environ, E2FSPROGS_FAKE_TIME="1700000000"))
    assert r.returncode == 0, r.stderr


def _card(tmp_path, features=None):
    """A 64 MiB ext4 (4 KiB blocks, lazy inode tables, as on a card) at OFF in
    a bigger file: a game dir with a program, a scene asset and a manifest,
    plus a deep tree and many small files so directories span blocks."""
    fs = tmp_path / "fs.img"
    cmd = ["mke2fs", "-q", "-t", "ext4", "-b", "4096", "-N", "4096"]
    env = dict(os.environ, E2FSPROGS_FAKE_TIME="1700000000")
    # e2fsprogs 1.47's config turns orphan_file on (Ubuntu 24.04's runner); no card has it, and the
    # local copy rightly takes the slower way on one, so it is left off where mke2fs knows it
    no_orphan = (features + "," if features else "") + "^orphan_file"
    if subprocess.run(cmd + ["-O", no_orphan, str(fs), "16384"], env=env, capture_output=True).returncode:
        subprocess.run(cmd + (["-O", features] if features else []) + [str(fs), "16384"], check=True, env=env)
    src = tmp_path / "old"
    src.mkdir()
    (src / "game").write_bytes(b"\x7fELF" + os.urandom(200000))
    (src / "scene").write_bytes(os.urandom(50000))
    (src / "sidx").write_bytes(os.urandom(30000))
    (src / "tiny").write_bytes(b"x" * 100)
    cmds = ["mkdir g", "mkdir g/bank", "mkdir spk", "mkdir g/many",
            "mkdir g/abcdef0123456789abcdef0123456789abcdef01",
            "write %s g/game" % (src / "game"),
            "write %s g/bank/scene.radium" % (src / "scene"),
            "write %s spk/a.sidx" % (src / "sidx"),
            "symlink g/link /a/target/path/that/is/longer/than/sixty/characters/so/it/takes/a/block"]
    cmds += ["write %s g/many/file_with_a_long_name_%04d" % (src / "tiny", i) for i in range(300)]
    _debugfs(str(fs), cmds)
    card = tmp_path / "card.raw"
    with open(card, "wb") as out:
        out.truncate(OFF)
        out.seek(OFF)
        out.write(fs.read_bytes())
        out.truncate(OFF + fs.stat().st_size + (1 << 20))
    return card


def _jobs(tmp_path):
    new = tmp_path / "new"
    new.mkdir()
    (new / "game").write_bytes(b"\x7fELF" + os.urandom(300000))
    (new / "scene").write_bytes(os.urandom(70000))
    (new / "clip").write_bytes(os.urandom(900000))
    (new / "sidx").write_bytes(os.urandom(30100))
    (new / "small").write_bytes(os.urandom(5000))
    return [("g/game", str(new / "game")), ("g/bank/scene.radium", str(new / "scene")),
            ("g/bank/598.asset", str(new / "clip")), ("spk/a.sidx", str(new / "sidx")),
            ("g/many/file_with_a_long_name_0007", str(new / "small")),
            ("g/abcdef0123456789abcdef0123456789abcdef01/scene.radium", str(new / "scene"))]


def _old(card, jobs):
    r = subprocess.run(["bash", "-c", ext4_grow._pinned_script(OFF, jobs, str(card), EPOCH)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr + r.stdout
    return r.stdout


def _new(card, jobs, logs=None):
    def log(msg, level="info"):
        if logs is not None:
            logs.append(msg)
    return ext4_grow._pinned_local(_LocalEx(), str(card), OFF, jobs, EPOCH, (),
                                   [os.path.getsize(s) for _r, s in jobs], log, 600)


def _masked(path):
    b = bytearray(path.read_bytes())
    b[KBYTES_WRITTEN:KBYTES_WRITTEN + 8] = bytes(8)
    b[SB_CHECKSUM:SB_CHECKSUM + 4] = bytes(4)
    return bytes(b)


def _fsck_clean(card):
    r = subprocess.run(["e2fsck", "-fn", "%s?offset=%d" % (card, OFF)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


@needs_e2fs
def test_the_metadata_listed_covers_every_block_e2image_copies(tmp_path):
    if not shutil.which("e2image"):
        pytest.skip("no e2image")
    card = _card(tmp_path)
    with open(card, "rb") as f:
        bs, _size, runs = ext4_meta.metadata_runs(f, OFF)
    mine = {b for a, n in runs for b in range(a, a + n)}
    out = tmp_path / "e2i.img"
    subprocess.run(["e2image", "-r", "-o", str(OFF), str(card), str(out)], check=True)
    data = out.read_bytes()
    zero = bytes(bs)
    theirs = {i for i in range(len(data) // bs) if data[i * bs:(i + 1) * bs] != zero}
    assert theirs and not theirs - mine


@needs_e2fs
def test_the_local_copy_lands_the_same_bytes_as_the_old_way(tmp_path):
    base = _card(tmp_path)
    jobs = _jobs(tmp_path)
    a, b = tmp_path / "a.raw", tmp_path / "b.raw"
    shutil.copyfile(base, a)
    shutil.copyfile(base, b)
    old = _old(a, jobs)
    logs = []
    new = _new(b, jobs, logs)
    assert new is not None, logs
    assert new.count("PAD_GROW_OK ") == old.count("PAD_GROW_OK ") == len(jobs)
    assert "PAD_LOCAL_BACK " in new
    # every byte but the superblock's lifetime count of kilobytes written
    assert _masked(a) == _masked(b) != _masked(base)
    _fsck_clean(b)


@needs_e2fs
def test_two_local_copies_are_byte_identical(tmp_path):
    base = _card(tmp_path)
    jobs = _jobs(tmp_path)
    a, b = tmp_path / "a.raw", tmp_path / "b.raw"
    shutil.copyfile(base, a)
    shutil.copyfile(base, b)
    assert _new(a, jobs) is not None and _new(b, jobs) is not None
    assert a.read_bytes() == b.read_bytes()


@needs_e2fs
@pytest.mark.parametrize("features", ["metadata_csum,64bit", "^metadata_csum,^64bit,uninit_bg"])
def test_other_card_layouts_land_the_same_too(tmp_path, features):
    """64-bit with checksums, and the layout real Spike 2 cards have."""
    base = _card(tmp_path, features=features)
    jobs = _jobs(tmp_path)
    a, b = tmp_path / "a.raw", tmp_path / "b.raw"
    shutil.copyfile(base, a)
    shutil.copyfile(base, b)
    _old(a, jobs)
    assert _new(b, jobs) is not None
    assert _masked(a) == _masked(b)


@needs_e2fs
def test_a_copy_lacking_a_block_leaves_the_card_untouched(tmp_path, monkeypatch):
    """Should the walker ever miss a block, the local run sees zeros there; the
    copy then goes the old way and the card is not written."""
    card = _card(tmp_path)
    jobs = _jobs(tmp_path)
    real = ext4_meta.metadata_runs

    def lacking(f, off):
        bs, size, runs = real(f, off)    # drop the root directory's block
        return bs, size, [r for r in runs if not _holds_root_dir(card, off, bs, r)]
    monkeypatch.setattr(ext4_meta, "metadata_runs", lacking)
    before = card.read_bytes()
    logs = []
    assert _new(card, jobs, logs) is None
    assert card.read_bytes() == before
    assert any("slower way" in m for m in logs)


def _holds_root_dir(card, off, bs, run):
    out = subprocess.run(["debugfs", "-R", "blocks /", "%s?offset=%d" % (card, off)],
                         capture_output=True, text=True).stdout.split()
    root = {int(x) for x in out}
    a, n = run
    return any(a <= r < a + n for r in root)


def test_the_script_keeps_undo_files_only_for_a_local_run():
    s = ext4_grow._pinned_script(OFF, [("g/x", "/src/a")], "/x/card.raw", EPOCH)
    assert 'debugfs -w $Z1 -f "$LOG.cmd"' in s and "e2fsck -fy $Z3" in s
    assert '[ -z "${PAD_Z:-}" ] ||' in s           # unset: no -z, no copies
    local = ext4_grow._pinned_script(OFF, [("g/x", "/src/a")], "", EPOCH, dev='"$PAD_Z/fs.img"')
    assert 'DEV="$PAD_Z/fs.img"' in local


def test_only_a_plain_check_lets_the_blocks_back():
    good = "\n".join("PAD_LOCAL_FSCKLOG " + line for line in [
        "Pass 1: Checking inodes, blocks, and sizes", "Pass 5: Checking group summary information",
        "Free blocks count wrong for group #0 (100, counted=90).", "Fix? yes", "",
        "Free inodes count wrong (4000, counted=3990).", "Directories count wrong for group #0 (5, counted=6).",
        "", "/var/tmp/pad_local_x/fs.img: ***** FILE SYSTEM WAS MODIFIED *****",
        "/var/tmp/pad_local_x/fs.img: 16/4096 files (0.0% non-contiguous), 1234/16384 blocks",
        "Overwriting existing filesystem; this can be undone using the command:",
        "    e2undo /var/tmp/pad_local_x/f.undo /var/tmp/pad_local_x/fs.img"])
    assert ext4_grow._local_fsck_odd(good + "\nPAD_GROW_DONE fsck=1") == []
    bad = good + "\nPAD_LOCAL_FSCKLOG Entry 'x' in / (2) has deleted/unused inode 13.  Clear? yes"
    assert ext4_grow._local_fsck_odd(bad) == ["Entry 'x' in / (2) has deleted/unused inode 13.  Clear? yes"]


def _sb_image(tmp_path, incompat=0x2 | 0x40, ro=0x1, compat=0x4):
    sb = bytearray(1024)
    struct.pack_into("<7I", sb, 0, 4096, 16384, 0, 0, 0, 0, 2)
    struct.pack_into("<I", sb, 0x20, 32768)
    struct.pack_into("<I", sb, 0x28, 4096)
    struct.pack_into("<H", sb, 0x38, 0xEF53)
    struct.pack_into("<I", sb, 0x4C, 1)
    struct.pack_into("<IH", sb, 0x54, 11, 256)
    struct.pack_into("<III", sb, 0x5C, compat, incompat, ro)
    p = tmp_path / "sb.raw"
    p.write_bytes(bytes(1024) + sb + bytes(8192))
    return p


@pytest.mark.parametrize("kw, why", [
    (dict(incompat=0x2 | 0x40 | 0x4), "needs recovery"),          # journal to replay
    (dict(incompat=0x2 | 0x40 | 0x10), "features"),               # meta_bg
    (dict(ro=0x1 | 0x200), "features"),                           # bigalloc
    (dict(ro=0x1 | 0x100), "features"),                           # quota
])
def test_a_filesystem_the_walker_does_not_know_goes_the_old_way(tmp_path, kw, why):
    with open(_sb_image(tmp_path, **kw), "rb") as f:
        with pytest.raises(ext4_meta.Ext4MetaUnsupported, match=why):
            ext4_meta.metadata_runs(f, 0)


def test_the_local_copy_is_for_an_image_file_on_windows(tmp_path, monkeypatch):
    img = tmp_path / "card.raw"
    img.write_bytes(b"x")
    monkeypatch.setattr(ext4_grow.sys, "platform", "win32")
    monkeypatch.delenv("PAD_PINNED_LOCAL", raising=False)
    assert ext4_grow._local_copy_wanted(str(img))
    assert not ext4_grow._local_copy_wanted(str(tmp_path / "missing.raw"))
    monkeypatch.setenv("PAD_PINNED_LOCAL", "0")
    assert not ext4_grow._local_copy_wanted(str(img))
    monkeypatch.setattr(ext4_grow.sys, "platform", "linux")
    monkeypatch.delenv("PAD_PINNED_LOCAL")
    assert not ext4_grow._local_copy_wanted(str(img))
