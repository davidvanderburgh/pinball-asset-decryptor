"""PAD-2840: a stick macOS itself holds is unmounted by force, then erased.

``diskutil eraseDisk`` only asks for the unmount.  On a brand new stick
loginwindow said no, and making the stick ended there."""
import plistlib
import types

import pytest

from pinball_decryptor.core import rawdevice
from pinball_decryptor.core.pipeline_base import PipelineError
from pinball_decryptor.plugins.jjp import usbstick

HELD = ("Started erase on disk5\nUnmounting disk\nThe volume on disk5 "
        "couldn't be unmounted because it is in use by process 424 "
        "(loginwindow)\nError: -69888: Couldn't unmount disk")
DEV = "/dev/disk5"


class Mac:
    """diskutil with a stick that is held: a polite unmount is refused, and
    a forced one works from the *gives_in*-th on."""

    def __init__(self, gives_in=1, system=False, erase_error=HELD):
        self.gives_in, self.system = gives_in, system
        self.erase_error = erase_error
        self.held, self.forced, self.calls = True, 0, []

    def run(self, args, **kw):
        assert args[0] == "diskutil"
        self.calls.append(args[1:])
        rc, out = 0, ""
        if args[1] == "info" and "-plist" in args:
            out = plistlib.dumps({"MountPoint": "/Volumes/JJPUSB"}).decode()
        elif args[1] == "info":
            out = ("   Part of Whole: disk5\n" if self.system
                   else "   Part of Whole: disk3\n") if args[2] == "/" else (
                "   Device Identifier: disk5\n   Device Location: External\n"
                "   Removable Media: Removable\n   Protocol: USB\n")
        elif args[1:3] == ["unmountDisk", "force"]:
            self.forced += 1
            self.held = self.forced < self.gives_in
            rc, out = ((1, "Forced unmount of disk5 failed") if self.held
                       else (0, "Forced unmount of all volumes on disk5 was "
                                "successful"))
        elif args[1] in ("unmountDisk", "eraseDisk") and self.held:
            rc, out = 1, self.erase_error
        return types.SimpleNamespace(returncode=rc, stdout=out, stderr="")

    def count(self, verb):
        return sum(c[0] == verb for c in self.calls)


@pytest.fixture
def mac(monkeypatch):
    def make(**kw):
        m = Mac(**kw)
        for mod in (rawdevice, usbstick):
            monkeypatch.setattr(mod.sys, "platform", "darwin")
            monkeypatch.setattr(mod.subprocess, "run", m.run)
            monkeypatch.setattr(mod.time, "sleep", lambda s: None)
        return m
    return make


def _format(log=None):
    return usbstick.format_stick_macos(
        DEV, lambda m, l="info": (log if log is not None else []).append(m))


def test_a_held_stick_is_unmounted_by_force_and_formatted(mac):
    m, log = mac(), []
    assert _format(log) == "/Volumes/JJPUSB"
    assert m.count("eraseDisk") == 2 and m.forced == 1
    assert any("loginwindow" in line for line in log)


def test_a_free_stick_is_never_forced(mac):
    m = mac()
    m.held = False
    assert _format() == "/Volumes/JJPUSB"
    assert m.count("eraseDisk") == 1 and m.forced == 0


def test_it_keeps_trying_while_the_force_is_refused_too(mac):
    m = mac(gives_in=5)
    assert _format() == "/Volumes/JJPUSB"
    assert m.forced == 5


def test_a_stick_never_let_go_says_so_plainly(mac):
    m = mac(gives_in=999)
    with pytest.raises(PipelineError) as e:
        _format()
    said = str(e.value)
    assert "would not let go of the USB stick" in said
    assert said.count("loginwindow") == 1
    assert "don't need to build it again" in said
    assert "diskutil" not in said and "-69888" not in said
    assert m.count("eraseDisk") == usbstick._MAC_ERASE_TRIES


def test_another_failure_is_not_retried(mac):
    m = mac(erase_error="Error: -69825: Wiping volume data failed")
    with pytest.raises(PipelineError, match="-69825"):
        _format()
    assert m.count("eraseDisk") == 1 and m.forced == 0


def test_the_macs_own_disk_is_never_touched(mac):
    m = mac(system=True)
    with pytest.raises(PipelineError, match="this Mac's own disk"):
        _format()
    assert rawdevice.macos_force_unmount(DEV)[0] is False
    assert m.count("eraseDisk") == 0 and m.forced == 0


def test_flashing_a_held_card_forces_the_unmount(mac):
    m, log = mac(gives_in=2), []
    with rawdevice._disk_offline_for_write(
            DEV, log=lambda s, l="info": log.append((l, s))):
        assert not m.held
    assert m.forced == 2
    assert not any(level == "warning" for level, _s in log)
