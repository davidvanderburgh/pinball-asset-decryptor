"""PAD-1943: the Key Server tab's machine setup stick is written to a USB
stick picked from the ones plugged in (not a folder), and the card shows the
steps to run it on the machine - the same steps as the stick's text file."""
import os
import sys

import pytest

from pinball_decryptor.core import usb_sticks
from pinball_decryptor.plugins.jjp import keysetup
from tests.webui_harness import web_app

NS = "key_server"
PC_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPadTestKeyPadTestKeyPadTestKeyPadTestKey00 pad@this-pc"


def _plugged(monkeypatch, *sticks):
    monkeypatch.setattr(usb_sticks, "list_sticks", lambda: list(sticks))


def test_the_card_carries_the_stick_steps(tmp_path):
    with web_app(tmp_path, mfr="jjp") as w:
        s = w.state(NS)
        assert s["steps"] == list(keysetup.STEPS)
        assert "SECURITY KEY MISSING" in s["after"]
        assert "Plus, Minus, Plus, Minus" in " ".join(s["steps"])


@pytest.mark.parametrize("action", ["install", "remove"])
def test_the_stick_text_file_has_the_same_steps(action):
    text = " ".join(keysetup.readme(action).split())
    for i, step in enumerate(keysetup.STEPS, 1):
        assert "%d. %s" % (i, " ".join(step.split())) in text
    assert ("Afterwards" in text) == (action == "install")
    assert all(len(ln) <= 74 for ln in keysetup.readme(action).splitlines())


def test_no_stick_plugged_in_writes_nothing(tmp_path, monkeypatch):
    _plugged(monkeypatch)
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.service(NS)
        w.run(svc.refresh)
        assert w.state(NS)["sticks"] == [] and w.state(NS)["stick"] == ""
        assert w.run(svc.setup_stick, "install") is False
        assert w.state(NS)["bad"] and w.state(NS)["msg"] == w.state(NS)["no_stick"]


def test_two_sticks_wait_to_be_picked_and_a_pulled_stick_is_dropped(tmp_path, monkeypatch):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    monkeypatch.setattr(keysetup, "_public_keys", lambda: PC_KEY)
    two = [usb_sticks.Stick(str(a), "A", 0, "FAT32"), usb_sticks.Stick(str(b), "B", 0, "NTFS")]
    _plugged(monkeypatch, *two)
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.service(NS)
        w.run(svc.refresh)
        s = w.state(NS)
        assert [d["path"] for d in s["sticks"]] == [str(a), str(b)] and s["stick"] == ""
        assert [d["fat"] for d in s["sticks"]] == [True, False]
        assert w.run(svc.setup_stick, "install") is False
        assert "Pick the USB stick first" in w.state(NS)["msg"]
        # an NTFS stick is written (the card warns about it), like the Custom Modes stick
        svc._stick_var.set(str(b))
        assert w.run(svc.setup_stick, "remove")
        assert (b / "hotfix" / "runme.sh").exists() and not (a / "hotfix").exists()
        assert "remove" in (b / "hotfix" / "runme.sh").read_text()
        # the stick is pulled out: the pick goes with it
        _plugged(monkeypatch, two[0])
        w.run(svc.refresh)
        assert w.state(NS)["stick"] == str(a)


def test_a_stick_reads_as_one_line():
    s = usb_sticks.Stick("E:\\" if os.name == "nt" else "/media/u/KEYS", "KEYS", 7_600_000_000, "FAT32")
    assert s.fat and s.label.endswith("KEYS (7.6 GB, FAT32)")
    assert not usb_sticks.Stick("F:\\", "", 0, "exFAT").fat
    assert usb_sticks.Stick("/x", "", 0, "").label == "/x"


def test_listing_this_computers_sticks_never_fails():
    found = usb_sticks.list_sticks()
    assert isinstance(found, list)
    for s in found:
        assert os.path.isdir(s.path)


@pytest.mark.skipif(sys.platform == "win32", reason="mount points of macOS / Linux")
def test_mounted_volumes_under_media_are_sticks(tmp_path, monkeypatch):
    base = tmp_path / "media"
    (base / "KEYS").mkdir(parents=True)
    (base / "empty").mkdir()
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("USER", "nobody-here")
    real_listdir = os.listdir
    monkeypatch.setattr(usb_sticks.os, "listdir",
                        lambda p: real_listdir(str(base)) if p == "/media" else real_listdir(p))
    monkeypatch.setattr(usb_sticks.os.path, "ismount", lambda p: p.endswith("KEYS"))
    real_statvfs = os.statvfs
    monkeypatch.setattr(usb_sticks.os, "statvfs", lambda p: real_statvfs(str(tmp_path)))
    monkeypatch.setattr(usb_sticks, "_mounts", lambda: {"/media/KEYS": "vfat"})
    got = usb_sticks._unix_sticks()
    assert [(s.path, s.name, s.fs) for s in got] == [("/media/KEYS", "KEYS", "FAT32")]
