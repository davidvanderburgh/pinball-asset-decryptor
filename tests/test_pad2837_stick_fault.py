"""PAD-2837: a stick that fails partway through the copy says so plainly.

A Mac stopped 4 minutes into the copy with only "[Errno 5] Input/output
error".  The stick is a folder here; the faults are raised where the system
raises them (writing a file, closing it, flushing it)."""
import builtins
import errno
import os
import shutil

import pytest

from pinball_decryptor.plugins.jjp import usbstick

BAD = "home/partimag/b/sda3.aa"


def _iso(root):
    for rel, n in (("syslinux/isolinux.bin", 50), ("live/vmlinuz", 900),
                   ("home/partimag/a/sda3.aa", 5000), (BAD, 7000)):
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * n)
    return root


class _Faulty:
    """An open file whose *where* call fails with *err*."""

    def __init__(self, f, where, err, then):
        self._f, self._where, self._err, self._then = f, where, err, then

    def _go(self, name, *a):
        if name == self._where:
            self._then()
            raise OSError(self._err, os.strerror(self._err))
        return getattr(self._f, name)(*a)

    def read(self, *a):
        return self._go("read", *a)

    def write(self, *a):
        return self._go("write", *a)

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        self._f.close()
        self._go("close")


def _run(tmp_path, monkeypatch, where=None, err=errno.EIO, mode="wb",
         then=lambda: None):
    monkeypatch.setattr(usbstick, "_GONE_WAIT_S", 0)
    iso, stick = _iso(tmp_path / "iso"), tmp_path / "stick"
    stick.mkdir(exist_ok=True)
    real = builtins.open

    def fake(path, m="r", *a, **k):
        f = real(path, m, *a, **k)
        if where and m == mode and str(path).replace(os.sep, "/").endswith(BAD):
            return _Faulty(f, where, err, then)
        return f
    monkeypatch.setattr(builtins, "open", fake)
    logs, out = [], {}
    usbstick.UsbStickPreparePipeline(
        str(iso), str(stick), lambda m, _l="": logs.append(m),
        lambda *_a: None, lambda *_a: None,
        lambda ok, msg="": out.update(ok=ok, msg=msg)).run()
    monkeypatch.setattr(builtins, "open", real)
    return out, logs, stick


@pytest.mark.parametrize("where", ["write", "close"])
def test_a_refused_write_blames_the_stick(tmp_path, monkeypatch, where):
    out, logs, stick = _run(tmp_path, monkeypatch, where)
    assert out["ok"] is False
    assert "Unexpected error" not in out["msg"]
    assert "The USB stick failed partway" in out["msg"]
    assert "The ISO is fine" in out["msg"]
    assert "don't use it in the machine" in out["msg"]
    assert any(BAD in m and "Errno" in m for m in logs)     # for a report
    assert not (stick / usbstick.MANIFEST).exists()


def test_a_stick_that_went_away_says_disconnected(tmp_path, monkeypatch):
    real = os.listdir

    def pulled():
        def gone(path="."):
            if str(path) == str(tmp_path / "stick"):
                raise OSError(errno.ENXIO, "Device not configured")
            return real(path)
        monkeypatch.setattr(os, "listdir", gone)
    out, _logs, _stick = _run(tmp_path, monkeypatch, "write", then=pulled)
    assert "The USB stick disconnected partway" in out["msg"]


def test_a_mount_that_is_now_an_empty_folder_is_gone(tmp_path, monkeypatch):
    monkeypatch.setattr(usbstick, "_GONE_WAIT_S", 0)
    assert usbstick._stick_gone(str(tmp_path), True) is True
    assert usbstick._stick_gone(str(tmp_path), False) is False


def test_a_stick_that_lied_about_its_size(tmp_path, monkeypatch):
    out, _logs, _stick = _run(tmp_path, monkeypatch, "write", errno.ENOSPC)
    assert "holds less than it says" in out["msg"]


def test_an_iso_that_cannot_be_read_is_not_the_sticks_fault(tmp_path,
                                                            monkeypatch):
    out, _logs, _stick = _run(tmp_path, monkeypatch, "read", mode="rb")
    assert "The ISO could not be read" in out["msg"]
    assert "ISO is fine" not in out["msg"]


def test_a_fault_at_the_flush_is_not_called_ready(tmp_path, monkeypatch):
    """The system takes writes into memory: a bad stick can fail after the
    last file was 'copied'.  That used to be swallowed."""
    def bad(_fd):
        raise OSError(errno.EIO, os.strerror(errno.EIO))
    monkeypatch.setattr(os, "fsync", bad)
    out, _logs, stick = _run(tmp_path, monkeypatch)
    assert out["ok"] is False
    assert "The USB stick failed partway" in out["msg"]
    assert not (stick / usbstick.MANIFEST).exists()


def test_the_next_try_after_a_fault_makes_a_whole_stick(tmp_path, monkeypatch):
    out, _logs, stick = _run(tmp_path, monkeypatch, "write")
    assert out["ok"] is False
    shutil.rmtree(stick)                # the real run formats it
    out, _logs, stick = _run(tmp_path, monkeypatch)
    assert out["ok"] is True
    assert (stick / BAD).read_bytes() == b"x" * 7000
