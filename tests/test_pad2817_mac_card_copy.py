"""PAD-2817: a card on a drive that cannot list a file's used parts is copied whole, never as zeros."""
import errno
import os
import subprocess
import sys

import pytest

from pinball_decryptor.core import sparse_card as sc

MB = 1 << 20
posix = pytest.mark.skipif(sys.platform == "win32" or not hasattr(os, "SEEK_DATA"), reason="SEEK_DATA: Mac and Linux")


def _card(path):
    body = os.urandom(MB) + bytes(6 * MB) + os.urandom(MB) + bytes(3 * MB)
    with open(path, "wb") as f:
        f.write(body)
    return body


def _answer(monkeypatch, code):
    real = os.lseek

    def lseek(fd, pos, how):
        if how in (os.SEEK_DATA, os.SEEK_HOLE):
            raise OSError(code, os.strerror(code))
        return real(fd, pos, how)
    monkeypatch.setattr(os, "lseek", lseek)


# ENOTTY: Mac OS Extended.  ENOTSUP: a network share.  ENXIO from the first byte: a wrong "all hole".
@posix
@pytest.mark.parametrize("code", [errno.ENOTTY, errno.ENOTSUP, errno.EINVAL, errno.ENXIO])
def test_a_drive_that_cannot_say_is_read_whole(tmp_path, monkeypatch, code):
    body = _card(tmp_path / "card.raw")
    _answer(monkeypatch, code)
    with open(tmp_path / "card.raw", "rb") as f:
        assert sc.allocated_ranges(f, len(body)) == [(0, len(body))]
    sc.sparse_copy(str(tmp_path / "card.raw"), str(tmp_path / "out.raw"))
    assert (tmp_path / "out.raw").read_bytes() == body


@posix
def test_a_move_from_such_a_drive_keeps_the_card(tmp_path, monkeypatch):
    body = _card(tmp_path / "card.raw")
    (tmp_path / "to").mkdir()
    _answer(monkeypatch, errno.ENOTTY)
    monkeypatch.setattr(sc, "_same_volume", lambda a, b: False)     # another drive: a copy, then the original goes
    sc.move_card(str(tmp_path / "card.raw"), str(tmp_path / "to"))
    assert (tmp_path / "to" / "card.raw").read_bytes() == body


@posix
def test_holes_at_the_end_are_still_left_out(tmp_path):
    body = os.urandom(MB)
    with open(tmp_path / "card.raw", "wb") as f:
        f.write(body)
        f.truncate(64 * MB)
    sc.sparse_copy(str(tmp_path / "card.raw"), str(tmp_path / "out.raw"))
    assert (tmp_path / "out.raw").read_bytes() == body + bytes(63 * MB)
    if sys.platform.startswith("linux"):
        with open(tmp_path / "card.raw", "rb") as f:
            assert sum(n for _o, n in sc.allocated_ranges(f, 64 * MB)) < 2 * MB


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's own disks")
@pytest.mark.parametrize("fs", ["HFS+", "ExFAT", "MS-DOS", "APFS"])
def test_a_real_mac_disk_of_each_format(tmp_path, fs):
    dmg, mnt = str(tmp_path / "disk.dmg"), str(tmp_path / "mnt")
    os.mkdir(mnt)
    for cmd in (["create", "-size", "64m", "-fs", fs, "-volname", "PAD2817", dmg],
                ["attach", dmg, "-nobrowse", "-mountpoint", mnt]):
        got = subprocess.run(["hdiutil"] + cmd, capture_output=True, text=True, timeout=120)
        if got.returncode:
            pytest.skip("hdiutil could not make the disk: %s" % got.stderr.strip())
    try:
        body = _card(os.path.join(mnt, "card.raw"))
        sc.sparse_copy(os.path.join(mnt, "card.raw"), str(tmp_path / "out.raw"))
        assert (tmp_path / "out.raw").read_bytes() == body
    finally:
        subprocess.run(["hdiutil", "detach", mnt, "-force"], capture_output=True, timeout=120)
