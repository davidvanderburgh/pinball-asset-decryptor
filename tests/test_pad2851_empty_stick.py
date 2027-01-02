"""PAD-2851: a Mac made a JJP install stick with no files and called it ready.

The mounted ISO listed nothing, the walk over it hid why, and 0 files copied
and verified fine.  The ISO is now read directly (nothing mounted) off Windows,
and an ISO whose files cannot all be listed is refused before the stick is
formatted."""
import io
import os
import struct
import types

import pytest

from pinball_decryptor.core import iso9660
from pinball_decryptor.plugins.jjp import usbstick
from tests import _backup_fake as fake

FILES = {
    "/syslinux/isolinux.bin": b"s" * 50,
    "/live/vmlinuz": b"k" * 900,
    "/live/empty.txt": b"",
    "/EFI/boot/bootx64.efi": b"e" * 700,
    "/home/partimag/img/sda3.ext4-ptcl-img.gz.aa": bytes(range(256)) * 40,
}


def _platform(monkeypatch, name):
    monkeypatch.setattr(usbstick, "sys", types.SimpleNamespace(platform=name))


def _run(iso, stick):
    logs, out = [], {}
    usbstick.UsbStickPreparePipeline(
        str(iso), str(stick), lambda m, _l="": logs.append(m),
        lambda *_a: None, lambda *_a: None,
        lambda ok, msg="": out.update(ok=ok, msg=msg)).run()
    return logs, out


def _on(stick):
    return {"/" + os.path.relpath(p, stick).replace(os.sep, "/"):
            open(p, "rb").read() for p in usbstick._iter_files(str(stick))
            if not p.endswith(usbstick.MANIFEST)}


@pytest.fixture
def iso(tmp_path):
    p = tmp_path / "game.iso"
    p.write_bytes(fake.iso(FILES, extent=4096))     # one file in 3 extents
    return p


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_the_stick_gets_every_file_with_nothing_mounted(
        tmp_path, monkeypatch, iso, platform):
    _platform(monkeypatch, platform)
    monkeypatch.setattr(usbstick, "_run_cmd",
                        lambda a, **k: pytest.fail("ran %s" % a))
    stick = tmp_path / "stick"
    stick.mkdir()
    logs, out = _run(iso, stick)
    assert out["ok"], out
    assert "(5 files" in out["msg"]
    assert _on(stick) == FILES


def test_the_empty_stick_this_left_behind_is_filled(tmp_path, monkeypatch, iso):
    _platform(monkeypatch, "darwin")
    stick = tmp_path / "stick"
    stick.mkdir()
    usbstick._write_manifest(str(stick), {})
    _logs, out = _run(iso, stick)
    assert out["ok"], out
    assert _on(stick) == FILES


def test_a_second_write_copies_only_what_changed(tmp_path, monkeypatch, iso):
    _platform(monkeypatch, "darwin")
    stick = tmp_path / "stick"
    stick.mkdir()
    _run(iso, stick)
    now = dict(FILES, **{"/live/vmlinuz": b"K" * 950})
    iso.write_bytes(fake.iso(now, extent=4096))
    logs, out = _run(iso, stick)
    assert out["ok"], out
    assert any("Copying 1 of 5 files" in m for m in logs)
    assert _on(stick) == now


def _refused_before_the_format(monkeypatch, iso):
    touched = []
    monkeypatch.setattr(usbstick, "is_device_path", lambda p: True)
    P = usbstick.UsbStickPreparePipeline
    monkeypatch.setattr(P, "_stick_size", lambda s: None)
    monkeypatch.setattr(P, "_find_stick", lambda s: touched.append("find"))
    monkeypatch.setattr(P, "_format_stick", lambda s, t=None: touched.append("format"))
    _logs, out = _run(iso, "/dev/disk9")
    assert out["ok"] is False and touched == []
    assert "Nothing was written to the stick" in out["msg"]
    return out["msg"]


def test_an_iso_with_no_files_never_costs_the_stick(tmp_path, monkeypatch):
    _platform(monkeypatch, "darwin")
    iso = tmp_path / "empty.iso"
    iso.write_bytes(fake.iso({}))
    assert "lists no files" in _refused_before_the_format(monkeypatch, iso)


def test_a_cut_short_iso_never_costs_the_stick(tmp_path, monkeypatch, iso):
    _platform(monkeypatch, "darwin")
    f = io.BytesIO(iso.read_bytes())
    last = max(o + n for e in iso9660.list_files(f) for o, n in e.segments)
    iso.write_bytes(f.getvalue()[:last - 1])
    assert "cut short" in _refused_before_the_format(monkeypatch, iso)


@pytest.mark.parametrize("fault", ["empty", "unreadable"])
def test_a_mount_that_shows_nothing_is_refused_and_let_go(
        tmp_path, monkeypatch, iso, fault):
    """Windows still mounts the ISO: the same empty view is refused there."""
    _platform(monkeypatch, "win32")
    monkeypatch.setattr(usbstick, "iso_has_joliet", lambda p: True)
    view, closed = tmp_path / "view", []
    if fault == "empty":
        view.mkdir()
    monkeypatch.setattr(usbstick, "mount_iso_windows",
                        lambda p, log: (str(view), lambda: closed.append(1)))
    _refused_before_the_format(monkeypatch, iso)
    assert closed == [1]


# ---- the full names ---------------------------------------------------------

def _joliet_iso(names, joliet=True):
    """A one-folder ISO without Rock Ridge: short names, and Joliet's."""
    sector = iso9660.SECTOR

    def rec(name, lba, size, folder=False):
        r = bytearray(33) + name + (b"" if len(name) % 2 else b"\0")
        r[0] = len(r)
        struct.pack_into("<I", r, 2, lba)
        struct.pack_into("<I", r, 10, size)
        r[25], r[32] = 2 if folder else 0, len(name)
        return bytes(r)

    def volume(kind, lba):
        v = bytearray(sector)
        v[0], v[1:6] = kind, b"CD001"
        v[156:190] = rec(b"\0", lba, sector, True)
        if kind == 2:
            v[88:91] = b"%/E"
        return bytes(v)

    def folder(encoded):
        return b"".join(rec(n, 30 + i, 3) for i, n in enumerate(encoded)
                        ).ljust(sector, b"\0")
    out = bytearray(sector * (30 + len(names)))

    def put(at, data):
        out[at * sector:at * sector + len(data)] = data
    put(16, volume(1, 20))
    put(17, volume(2, 21) if joliet else b"\xffCD001")
    put(18, b"\xffCD001")
    put(20, folder([b"F%d.AA;1" % i for i in range(len(names))]))
    put(21, folder([(n + ";1").encode("utf-16-be") for n in names]))
    for i in range(len(names)):
        put(30 + i, b"%03d" % i)
    return io.BytesIO(bytes(out))


def test_joliet_names_are_used_without_rock_ridge():
    names = ["sda3.ext4-ptcl-img.gz.aa", "sda3.ext4-ptcl-img.gz.ab"]
    got = iso9660.list_every_file(_joliet_iso(names))
    assert [e.path for e in got] == ["/" + n for n in names]
    assert [e.size for e in got] == [3, 3]


def test_an_iso_with_only_short_names_is_refused():
    with pytest.raises(iso9660.IsoError, match="shortened"):
        iso9660.list_every_file(_joliet_iso(["a.b.c"], joliet=False))


def test_a_name_that_climbs_out_of_the_stick_is_refused():
    data = fake.iso({"/ab": b"x"}).replace(b"ab", b"..")
    with pytest.raises(iso9660.IsoError):
        iso9660.list_every_file(io.BytesIO(data))


def test_a_folder_that_cannot_be_read_is_not_skipped(tmp_path):
    with pytest.raises(OSError):
        list(usbstick._iter_files(str(tmp_path / "gone")))
