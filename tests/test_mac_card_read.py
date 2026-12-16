"""PAD-2176: reading a card on a Mac without root.

The app runs as the user and /dev/rdiskN is root-only, so a read of the card
in the reader failed with "[Errno 13] Permission denied" (sandro, 1.827.0).
Reads the person asked for now get macOS's password prompt through authopen,
once per card; everything else keeps the plain refusal.
"""
import errno
import os
import threading

import pytest

from pinball_decryptor.core import image_info
from pinball_decryptor.core import rawdevice as rd

CARD = "/dev/rdisk4"


@pytest.fixture
def mac(monkeypatch, tmp_path):
    """A Mac app running as the user, with a 'card' only authopen can open."""
    img = tmp_path / "card.img"
    img.write_bytes(bytes(range(256)) * 64)            # 16 KiB, sector aligned
    real_open = rd.os.open

    def _deny(path, flags, *a, **k):
        if str(path).startswith("/dev/"):
            raise PermissionError(errno.EACCES, "Permission denied", path)
        return real_open(path, flags, *a, **k)

    monkeypatch.setattr(rd.sys, "platform", "darwin")
    monkeypatch.setattr(rd.os, "geteuid", lambda: 501, raising=False)
    monkeypatch.setattr(rd.os, "open", _deny)
    if not hasattr(os, "pread"):                       # Windows test host
        lock = threading.Lock()

        def _pread(fd, n, pos):
            with lock:
                old = os.lseek(fd, 0, os.SEEK_CUR)
                os.lseek(fd, pos, os.SEEK_SET)
                try:
                    return os.read(fd, n)
                finally:
                    os.lseek(fd, old, os.SEEK_SET)
        monkeypatch.setattr(rd.os, "pread", _pread, raising=False)
    calls = []
    state = {"grant": True}

    def _authopen(path, flags, wait=30):
        calls.append((path, flags, wait))
        if not state["grant"]:
            return None
        return real_open(str(img), os.O_RDONLY | getattr(os, "O_BINARY", 0))

    monkeypatch.setattr(rd, "_authopen_fd", _authopen)
    monkeypatch.setattr(rd, "_mac_read_fds", {})
    monkeypatch.setattr(rd, "_mac_declined", {})
    yield {"calls": calls, "state": state, "img": img}
    for fd in rd._mac_read_fds.values():
        os.close(fd)


def test_plain_refusal_outside_an_asked_read(mac):
    """A flash preflight or disk check must never pop a password prompt."""
    with pytest.raises(PermissionError) as exc:
        rd._FdIO(CARD, writable=False)
    assert exc.value.errno == errno.EACCES
    assert mac["calls"] == []


def test_one_prompt_for_many_reads(mac):
    with rd.card_read_may_ask():
        a = rd._FdIO(CARD, writable=False)
        b = rd._FdIO(CARD, writable=False)
    try:
        assert len(mac["calls"]) == 1
        path, flags, wait = mac["calls"][0]
        assert path == CARD and flags == os.O_RDONLY and wait >= 120
        # each open reads at its own place, though they share one fd
        a.seek(512)
        b.seek(1024)
        assert a.read(4) == bytes([0, 1, 2, 3])
        assert b.read(2) == bytes([0, 1])
        assert a.read(2) == bytes([4, 5])
    finally:
        a.close()
        b.close()
    # approved once: later reads (even unasked ones) need no prompt
    c = rd._FdIO(CARD, writable=False)
    try:
        c.seek(3)
        assert c.read(1) == bytes([3])
    finally:
        c.close()
    assert len(mac["calls"]) == 1


def test_whole_device_reader_reads_the_card(mac):
    with rd.card_read_may_ask():
        with rd.RawDeviceFile("/dev/disk4") as dev:
            dev.seek(700)
            assert dev.read(3) == bytes([700 % 256, 701 % 256, 702 % 256])
    assert mac["calls"][0][0] == CARD


def test_writes_never_ask(mac):
    with rd.card_read_may_ask():
        with pytest.raises(PermissionError):
            rd._FdIO(CARD, writable=True)
    assert mac["calls"] == []


def test_cancelled_prompt_says_so_and_is_not_repeated(mac):
    mac["state"]["grant"] = False
    with rd.card_read_may_ask():
        with pytest.raises(PermissionError) as exc:
            rd._FdIO(CARD, writable=False)
        with pytest.raises(PermissionError):
            rd._FdIO(CARD, writable=False)
    assert len(mac["calls"]) == 1
    assert "password" in exc.value.strerror
    assert "Errno" not in exc.value.strerror
    assert rd.mac_card_read_declined("/dev/disk4")
    assert not rd.mac_card_read_declined("/dev/disk5")


def test_cancelled_prompt_is_asked_again_later(mac, monkeypatch):
    mac["state"]["grant"] = False
    with rd.card_read_may_ask():
        with pytest.raises(PermissionError):
            rd._FdIO(CARD, writable=False)
    rd._mac_declined[CARD] -= rd._MAC_DECLINE_HOLD_S + 1
    mac["state"]["grant"] = True
    with rd.card_read_may_ask():
        rd._FdIO(CARD, writable=False).close()
    assert len(mac["calls"]) == 2
    assert not rd.mac_card_read_declined(CARD)


def test_a_pulled_card_is_asked_for_again(mac, monkeypatch):
    with rd.card_read_may_ask():
        rd._FdIO(CARD, writable=False).close()
    monkeypatch.setattr(rd, "_fd_still_reads", lambda fd: False)
    with pytest.raises(PermissionError):
        rd._FdIO(CARD, writable=False)               # not asked: plain
    assert CARD not in rd._mac_read_fds
    with rd.card_read_may_ask():
        rd._FdIO(CARD, writable=False).close()
    assert len(mac["calls"]) == 2


def test_card_details_row_is_a_plain_sentence(mac):
    mac["state"]["grant"] = False
    title, rows = image_info._device_section("/dev/disk4")
    # _device_section alone is not an asked read: the bare refusal
    assert dict(rows)["Could not read the card"].startswith("[Errno 13]")
    sections = image_info.collect(None, "/dev/disk4")
    why = dict(sections[0][1])["Could not read the card"]
    assert why.startswith("macOS needs your password to read the card")
    assert "Errno" not in why


def test_card_details_read_the_card_once_approved(mac):
    sections = image_info.collect(None, "/dev/disk4")
    rows = dict(sections[0][1])
    assert "Could not read the card" not in rows
    assert len(mac["calls"]) == 1


def test_root_keeps_the_full_disk_access_path(mac, monkeypatch):
    monkeypatch.setattr(rd.os, "geteuid", lambda: 0, raising=False)
    mac["state"]["grant"] = False
    with pytest.raises(PermissionError) as exc:
        rd._FdIO(CARD, writable=False)
    assert "Full Disk Access" in str(exc.value)
