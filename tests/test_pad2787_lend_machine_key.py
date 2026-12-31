"""PAD-2787: the key stays in the JJP machine and PAD borrows it from there.

The Key Server tab's machine card asks where the key stays.  "In the machine"
writes a stick (or goes over the network) that turns on remote access and
makes the machine LEND its key; "In this PC" is PAD-1936's borrowing.  A
machine has one of the two at a time.
"""
import io
import os
import platform
import sys
import tarfile

import pytest

from pinball_decryptor.core import ssh_jjp, usb_sticks
from pinball_decryptor.plugins.jjp import keyclient, keysetup, keyshare
from pinball_decryptor.webui.tabs import key_server as tab
from tests.test_jjp_keyshare import RUNGAME, _dash, _posix
from tests.test_pad1936_key_server_tab import PC_KEY, _Machine
from tests.webui_harness import web_app

NS = "key_server"


class _Scratch:
    """A JJP machine as far as the stick can tell."""

    def __init__(self, tmp):
        self.tmp, self.run = tmp, _dash()
        self.j, self.root, self.kmods, self.stick = (
            tmp / n for n in ("J", "root", "kmods", "usb"))
        (self.j / "scripts").mkdir(parents=True)
        self.rungame = self.j / "scripts" / "rungame.sh"
        self.rungame.write_bytes(RUNGAME.encode())
        (self.root / "etc" / "systemd" / "system").mkdir(parents=True)
        self.kmods.mkdir()
        self.stick.mkdir()
        self.env = {"JJPEDIR": _posix(self.j), "PAD_STICK_LOG": _posix(tmp / "log"),
                    "PAD_STICK_PYTHON": "/bin/sh", "PAD_STICK_KMODS": _posix(self.kmods),
                    "PAD_STICK_ROOT": _posix(self.root),
                    "PAD_STICK_VHCI": _posix(tmp / "no_vhci")}
        if sys.platform != "win32" and platform.machine() not in ("x86_64", "AMD64"):
            fake = tmp / "bin"
            fake.mkdir()
            (fake / "uname").write_text("#!/bin/sh\necho x86_64\n")
            (fake / "uname").chmod(0o755)
            self.env["PATH"] = str(fake) + os.pathsep + os.environ.get("PATH", "")

    def drivers(self, *names):
        for f in self.kmods.iterdir():
            f.unlink()
        for n in names:
            (self.kmods / (n + ".ko")).write_bytes(b"")

    def put(self, action, role):
        ok, lines = keysetup.write_stick(str(self.stick), action, public_keys=PC_KEY, role=role)
        assert ok, lines
        return self.run(self.env, _posix(self.stick / "hotfix" / "runme.sh"))

    def roles(self):
        """What the machine does now, and that nothing of the rest is left."""
        text, got = self.rungame.read_text(), []
        for role, mark, name in (("borrow", keyclient.HOOK_MARK, "padkeyclient"),
                                 ("lend", keyshare.HOOK_MARK, "padkeyshare")):
            here = {text.count(mark), int((self.j / name / (name + ".py")).exists()),
                    int((self.j / "scripts" / (name + ".sh")).exists())}
            assert len(here) == 1, (role, here, text)
            if here == {1}:
                got.append(role)
        return got

    def remote(self):
        return os.path.lexists(str(self.root / ssh_jjp.HOOK.lstrip("/")))

    def log(self):
        return (self.tmp / "log").read_text()


@pytest.fixture
def machine(tmp_path):
    return _Scratch(tmp_path)


def test_the_lend_stick_turns_on_remote_access_and_lending(machine):
    machine.drivers("usbip-host")                          # needs no vhci-hcd
    for _again in (1, 2):
        assert machine.put("install", "lend") == 0, machine.log()
        assert machine.roles() == ["lend"] and machine.remote()
    assert "FAILED" not in machine.log() and "offers its security key" in machine.log()
    names = os.listdir(str(machine.stick))
    assert [n for n in names if n.endswith("README.txt")] == [keysetup.README_NAME]
    readme = " ".join((machine.stick / keysetup.README_NAME).read_text().split())
    assert "lend its security key" in readme and "No password works" in readme
    assert "On another PC (network)" in readme


def test_a_machine_has_one_role_at_a_time(machine):
    machine.drivers("usbip-host", "vhci-hcd")
    for role in ("lend", "borrow", "lend"):
        assert machine.put("install", role) == 0, machine.log()
        assert machine.roles() == [role] and machine.remote()


def test_a_role_that_cannot_be_set_up_leaves_the_one_it_had(machine):
    machine.drivers("vhci-hcd")
    assert machine.put("install", "borrow") == 0
    assert machine.put("install", "lend") == 1             # no usbip-host here
    assert machine.roles() == ["borrow"]
    assert "key lending was not set up" in machine.log()


@pytest.mark.parametrize("had", ["borrow", "lend", "old stick"])
@pytest.mark.parametrize("off", ["borrow", "lend"])
def test_any_take_off_stick_takes_everything_off(machine, had, off):
    machine.drivers("usbip-host", "vhci-hcd")
    if had == "old stick":                                 # the Emulate tab's, PAD-1416
        assert keyshare.write_stick(str(machine.stick), "install")[0]
        assert machine.run(machine.env, _posix(machine.stick / "hotfix" / "runme.sh")) == 0
        assert machine.roles() == ["lend"]
    else:
        assert machine.put("install", had) == 0
    assert machine.put("remove", off) == 0
    assert machine.rungame.read_bytes() == RUNGAME.encode()
    assert machine.roles() == [] and not machine.remote()


def test_an_unknown_role_is_refused(tmp_path):
    with pytest.raises(ValueError):
        keysetup.write_stick(str(tmp_path), "install", public_keys=PC_KEY, role="both")
    assert not os.listdir(str(tmp_path))


@pytest.mark.parametrize("role,part,other", [("lend", "keyshare", "keyclient"),
                                             ("borrow", "keyclient", "keyshare")])
def test_over_the_network_each_role_replaces_the_other(role, part, other):
    m = _Machine()
    ok, text = keysetup.over_network("192.168.4.77", "install", role=role,
                                     connect=lambda address, log: m)
    assert ok and ("lends its key" in text) == (role == "lend")
    script, data = m.calls[0]
    assert ". $J/scripts/pad%s.sh" % part in script
    assert "/hotfix/%s/runme.sh" % other in script
    # nothing in the script may match its own process search
    assert "pad%s/pad%s.py" % (part, part) not in script
    tar = tarfile.open(fileobj=io.BytesIO(data))
    assert "hotfix/pad%s/pad%s.py" % (part, part) in tar.getnames()
    assert b"ACTION=install" in tar.extractfile("hotfix/runme.sh").read()
    assert b"ACTION=remove" in tar.extractfile("hotfix/%s/runme.sh" % other).read()


# ----------------------------------------------------------------- the tab
def test_the_choice_changes_the_card_and_is_kept(tmp_path):
    with web_app(tmp_path, mfr="jjp") as w:
        s = w.state(NS)
        assert s["keeps"] == "pc" and s["after"] == tab.AFTER
        assert s["role_tips"]["stick"] == tab.STICK_TIP
        w.window.service(NS)._keeps_var.set("machine")
        s = w.state(NS)
        assert s["after"] == tab.LEND_AFTER and s["undo_after"] == tab.LEND_UNDO_AFTER
        assert s["role_tips"]["net"] == tab.LEND_NET_TIP
        assert w.window.service(NS)._pref(tab.KEEPS_PREF, str) == "machine"


def test_the_choice_reaches_the_stick_and_the_network(tmp_path, monkeypatch):
    stick = tmp_path / "usb"
    stick.mkdir()
    monkeypatch.setattr(keysetup, "_public_keys", lambda: PC_KEY)
    monkeypatch.setattr(usb_sticks, "list_sticks",
                        lambda: [usb_sticks.Stick(str(stick), "KEYS", 8 * 10 ** 9, "FAT32")])
    asked = []
    monkeypatch.setattr(keysetup, "over_network",
                        lambda address, action, role: asked.append((address, action, role)) or (True, "ok"))
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.service(NS)
        monkeypatch.setattr(svc, "_background", lambda work, name: bool(work()))
        w.run(svc.refresh)
        svc._machine_var.set("192.168.4.77")
        for keeps, role, part in (("machine", "lend", "keyshare"), ("pc", "borrow", "keyclient")):
            svc._keeps_var.set(keeps)
            assert w.run(svc.setup_stick, "install")
            assert (stick / "hotfix" / part / ("pad" + part) / ("pad" + part + ".py")).exists()
            assert w.run(svc.setup_network, "install")
            assert asked[-1] == ("192.168.4.77", "install", role)


def test_one_button_points_emulate_at_the_machine(tmp_path):
    with web_app(tmp_path, mfr="jjp") as w:
        svc, emu = w.window.service(NS), w.window.service("emulate_jjp")
        emu._key_busid_var.set("1-4")
        svc._machine_var.set("")
        assert w.run(svc.use_in_emulate) is False and "address first" in w.state(NS)["msg"]
        svc._machine_var.set("not an address")
        assert w.run(svc.use_in_emulate) is False and w.state(NS)["bad"]
        svc._machine_var.set("192.168.4.77")
        svc.window.tab_visible = lambda key: False
        assert w.run(svc.use_in_emulate) is False and "not available" in w.state(NS)["msg"]
        svc.window.tab_visible = lambda key: True
        assert emu._key_entry()["busid"] == "1-4"          # nothing changed until now
        assert w.run(svc.use_in_emulate)
        assert emu._key_entry() == {"where": "usbip", "server": "192.168.4.77", "busid": ""}
        assert w.state("shell")["tab"] == "emulate_jjp" and not w.state("emulate_jjp")["key_bad"]


@pytest.mark.parametrize("text", [
    tab.LEND_STICK_TIP, tab.LEND_UNDO_TIP, tab.LEND_AFTER, tab.LEND_UNDO_AFTER,
    tab.LEND_NET_TIP, tab.LEND_NET_UNDO_TIP, tab.KEEPS_TIP, tab.USE_TIP, tab.USE_TEXT])
def test_the_new_text_is_plain(text):
    assert ";" not in text and "see the" not in text.lower() and "as with" not in text
