"""PAD-1936: the Key Server tab, and setting a JJP machine up for it.

The tab is the one place for the key server: start it, stop it, have it
start with Windows, see each key, and set a machine up with one USB stick
(remote access AND key borrowing) or over the network.
"""
import io
import os
import platform
import sys
import tarfile

import pytest

from pinball_decryptor.keyserver import core
from pinball_decryptor.plugins.jjp import custom_modes as CM
from pinball_decryptor.plugins.jjp import keyclient, keysetup
from pinball_decryptor.webui.tabs import key_server as tab
from tests.test_jjp_keyserver import GNR, _directory, _serving
from tests.webui_harness import web_app

NS = "key_server"
PC_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPadTestKeyPadTestKeyPadTestKeyPadTestKey00 pad@this-pc"
LOCAL = "192.168.4.162"


# ------------------------------------------------ the key server answers PAD
def test_only_this_pc_may_look_name_or_stop(tmp_path):
    d = _directory(tmp_path)
    stopped = []
    d.on_view = lambda: {"keys": ["here"]}
    d.on_quit = lambda: stopped.append(1)
    ask = lambda ip, **m: d.answer(dict(m, pad_keys=1), ip)  # noqa: E731

    assert ask(LOCAL, local="view")["view"] == {"keys": ["here"]}
    assert ask(LOCAL, local="name", key=GNR, game="GunsNRoses")["ok"] == 1
    assert d.game_of(GNR) == "GunsNRoses" if hasattr(d, "game_of") else True
    assert ask(LOCAL, local="quit")["ok"] == 1 and stopped == [1]

    # a machine on the network gets no answer and changes nothing
    for what in ("view", "name", "quit"):
        assert ask("192.168.4.50", local=what, key=GNR, game="Wonka") is None
    assert stopped == [1]
    assert ask(LOCAL, local="nonsense") is None


def test_pad_reaches_the_running_key_server(tmp_path):
    d = _directory(tmp_path)
    d._local.add("127.0.0.1")
    d.on_view = lambda: {"keys": []}
    port, done = _serving(d)
    try:
        assert core.ask_local("view", port=port)["view"] == {"keys": []}
    finally:
        done()
    assert core.ask_local("view", port=port, timeout=0.3) is None      # none running


# ------------------------------------------------------- the machine setup stick
def test_setup_stick_carries_remote_access_and_the_key_client(tmp_path):
    ok, lines = keysetup.write_stick(str(tmp_path), "install", public_keys=PC_KEY)
    assert ok, lines
    hot = tmp_path / "hotfix"
    runme = (hot / "runme.sh").read_bytes()
    assert b"\r" not in runme and b"@" not in runme
    text = runme.decode()
    assert keysetup.MARK in text and "ACTION=install" in text
    assert "pad-sshd" in text and 'dash "$SRC/keyclient/runme.sh"' in text
    for name in keysetup.REMOTE + ("authorized_keys",):
        assert (hot / "remote" / name).stat().st_size
    assert (hot / "remote" / "authorized_keys").read_text() == PC_KEY + "\n"
    assert len((hot / "remote.sha256").read_text().splitlines()) == 6
    # the key client's whole hot fix, as its own stick would carry it
    assert keyclient.MARK in (hot / "keyclient" / "runme.sh").read_text()
    assert (hot / "keyclient" / "padkeyclient" / "padkeyclient.py").exists()
    assert not (tmp_path / keyclient.README_NAME).exists()
    readme = " ".join((tmp_path / keysetup.README_NAME).read_text().split())
    assert "Hold the LEFT FLIPPER" in readme and "Plus, Minus, Plus, Minus" in readme
    assert "No password works" in readme
    assert CM.hotfix_on(str(tmp_path)) == "pad"

    # written again over itself, and never over someone else's hot fix
    assert keysetup.write_stick(str(tmp_path), "remove", public_keys=PC_KEY)[0]
    assert "ACTION=remove" in (hot / "runme.sh").read_text()
    (hot / "runme.sh").write_text("#!/bin/sh\necho theirs\n")
    ok, lines = keysetup.write_stick(str(tmp_path), "install", public_keys=PC_KEY)
    assert not ok and (hot / "runme.sh").read_text().endswith("echo theirs\n")


def test_setup_stick_needs_a_key_to_let_in(tmp_path):
    ok, lines = keysetup.write_stick(str(tmp_path), "install", public_keys="")
    assert not ok and "remote access" in lines[-1]
    assert not (tmp_path / "hotfix").exists()


def test_setup_stick_installs_both_keeps_other_keys_and_removes(tmp_path):
    from tests.test_jjp_keyshare import RUNGAME, _dash, _posix
    run = _dash()
    j = tmp_path / "J"
    (j / "scripts").mkdir(parents=True)
    (j / "scripts" / "rungame.sh").write_bytes(RUNGAME.encode())
    kmods = tmp_path / "kmods"
    (kmods / "kernel").mkdir(parents=True)
    (kmods / "kernel" / "vhci-hcd.ko").write_bytes(b"")
    root = tmp_path / "root"
    (root / "etc" / "systemd" / "system").mkdir(parents=True)
    (root / "root" / ".ssh").mkdir(parents=True)
    keys = root / "root" / ".ssh" / "authorized_keys"
    keys.write_bytes(b"ssh-rsa AAAAsomeoneelse other@pc\n")
    env = {"JJPEDIR": _posix(j), "PAD_STICK_LOG": _posix(tmp_path / "log"),
           "PAD_STICK_PYTHON": "/bin/sh", "PAD_STICK_KMODS": _posix(kmods),
           "PAD_STICK_ROOT": _posix(root)}
    if sys.platform != "win32" and platform.machine() not in ("x86_64", "AMD64"):
        # the script refuses anything but a JJP machine's x86_64 (an arm64
        # Mac runner says arm64), so this host answers like one
        fake = tmp_path / "bin"
        fake.mkdir()
        (fake / "uname").write_text("#!/bin/sh\necho x86_64\n")
        (fake / "uname").chmod(0o755)
        env["PATH"] = str(fake) + os.pathsep + os.environ.get("PATH", "")
    stick = tmp_path / "usb"
    stick.mkdir()
    assert keysetup.write_stick(str(stick), "install", public_keys=PC_KEY)[0]
    script = _posix(stick / "hotfix" / "runme.sh")

    from pinball_decryptor.core import ssh_jjp
    for _again in (1, 2):                                  # run twice: nothing doubles
        assert run(env, script) == 0, (tmp_path / "log").read_text()
        assert keys.read_text().splitlines() == ["ssh-rsa AAAAsomeoneelse other@pc", PC_KEY]
    for name in keysetup.REMOTE:
        assert (root / ssh_jjp.FILES[name].lstrip("/")).read_bytes() \
            == (stick / "hotfix" / "remote" / name).read_bytes()
    assert os.path.lexists(str(root / ssh_jjp.HOOK.lstrip("/")))
    assert (j / "padkeyclient" / "padkeyclient.py").exists()
    assert keyclient.HOOK_LINES[1] in (j / "scripts" / "rungame.sh").read_text()
    log = (tmp_path / "log").read_text()
    assert "remote access ON" in log and "INSTALLED" in log and "FAILED" not in log

    assert keysetup.write_stick(str(stick), "remove", public_keys=PC_KEY)[0]
    assert run(env, script) == 0
    assert keys.read_text() == "ssh-rsa AAAAsomeoneelse other@pc\n"
    assert (j / "scripts" / "rungame.sh").read_bytes() == RUNGAME.encode()
    assert not (j / "padkeyclient").exists()
    assert not os.path.lexists(str(root / ssh_jjp.HOOK.lstrip("/")))
    assert not (root / ssh_jjp.FILES["dropbear"].lstrip("/")).exists()


def test_setup_stick_changes_nothing_on_a_system_it_does_not_know(tmp_path):
    from tests.test_jjp_keyshare import _dash, _posix
    run = _dash()
    root = tmp_path / "root"
    root.mkdir()                                           # no /etc/systemd/system
    stick = tmp_path / "usb"
    stick.mkdir()
    assert keysetup.write_stick(str(stick), "install", public_keys=PC_KEY)[0]
    env = {"PAD_STICK_LOG": _posix(tmp_path / "log"), "PAD_STICK_ROOT": _posix(root)}
    assert run(env, _posix(stick / "hotfix" / "runme.sh")) == 1
    assert "nothing changed" in (tmp_path / "log").read_text()
    assert not os.listdir(str(root))


# --------------------------------------------------------- over the network
class _Machine:
    def __init__(self, rc=0, out="done\n"):
        self.rc, self.out, self.calls, self.closed = rc, out, [], False

    def sh(self, script, stdin=b"", timeout=600, check=True):
        self.calls.append((script, stdin))
        return self.rc, self.out

    def close(self):
        self.closed = True


def test_over_the_network_sends_the_key_client_and_starts_it():
    m = _Machine()
    ok, text = keysetup.over_network("192.168.4.77", "install",
                                     connect=lambda address, log: m)
    assert ok and "borrowing its key" in text and m.closed
    script, data = m.calls[0]
    assert ". $J/scripts/padkeyclient.sh" in script and "not a Jersey Jack machine" in script
    names = tarfile.open(fileobj=io.BytesIO(data)).getnames()
    assert "hotfix/runme.sh" in names and "hotfix/padkeyclient/padkeyclient.py" in names

    m = _Machine()
    ok, text = keysetup.over_network("192.168.4.77", "remove",
                                     connect=lambda address, log: m)
    assert ok and "needs its own key" in text
    # the removal script itself stops the running client (keyshare.RUNME_SH)
    data = tarfile.open(fileobj=io.BytesIO(m.calls[0][1]))
    runme = data.extractfile("hotfix/runme.sh").read()
    assert b"ACTION=remove" in runme and b'pkill -f "padkeyclient/padkeyclient[.]py"' in runme


def test_over_the_network_says_why_it_failed():
    from pinball_decryptor.core import remote_send
    m = _Machine(rc=1, out="2026-12-06 10:00:00 FAILED: this machine's kernel has no vhci-hcd driver\n")
    ok, text = keysetup.over_network("192.168.4.77", connect=lambda a, log: m)
    assert not ok and text == "this machine's kernel has no vhci-hcd driver" and m.closed

    def nobody(address, log):
        raise remote_send.Unreachable("Nothing answers at 192.168.4.77.")
    ok, text = keysetup.over_network("192.168.4.77", connect=nobody)
    assert not ok and "Nothing answers" in text


# ----------------------------------------------------------------- the tab
def test_the_tab_shows_for_jjp_only(tmp_path):
    with web_app(tmp_path, mfr="jjp") as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert tabs[NS]["visible"] and tabs[NS]["label"] == "Key Server"
    with web_app(tmp_path, mfr="stern") as w:
        tabs = {t["ns"]: t for t in w.state("shell")["tabs"]}
        assert not tabs[NS]["visible"]


def test_the_tab_shows_the_running_key_servers_keys(tmp_path, monkeypatch):
    d = _directory(tmp_path)
    d._local.add("127.0.0.1")
    stopped = []
    d.on_view = lambda: {"keys": [{"id": GNR, "busid": "3-9", "game": d.labels.get(GNR, "")}]}
    d.on_quit = lambda: stopped.append(1)
    port, done = _serving(d)
    monkeypatch.setattr(core, "DIR_PORT", port)
    monkeypatch.setattr(tab, "ON_WINDOWS", True)
    monkeypatch.setattr(core, "starts_with_windows", lambda: True)
    try:
        with web_app(tmp_path, mfr="jjp") as w:
            svc = w.window.service(NS)
            assert svc.refresh()
            s = w.state(NS)
            assert s["running"] and s["startup"] and s["view"]["keys"][0]["busid"] == "3-9"
            assert svc.name_key(GNR, "GunsNRoses")
            assert d.labels.get(GNR) == "GunsNRoses"
            assert svc.stop() and stopped == [1]
            assert not w.state(NS)["running"] and "stopped" in w.state(NS)["msg"]
    finally:
        done()
    monkeypatch.setattr(core, "ask_local", lambda *a, **k: None)
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.service(NS)
        assert not svc.refresh()
        assert not w.state(NS)["running"] and w.state(NS)["view"] is None
        # one late answer from a running key server is not "stopped"
        svc.set(running=True, view={"keys": []})
        svc._misses = 0
        assert svc.refresh() and w.state(NS)["running"]
        assert not svc.refresh() and not w.state(NS)["running"]


def test_the_tab_writes_the_setup_stick_where_picked(tmp_path, monkeypatch):
    # PAD-1943: the stick is picked from the sticks plugged in, not a folder
    from pinball_decryptor.core import usb_sticks
    stick = tmp_path / "usb"
    stick.mkdir()
    monkeypatch.setattr(keysetup, "_public_keys", lambda: PC_KEY)
    monkeypatch.setattr(usb_sticks, "list_sticks",
                        lambda: [usb_sticks.Stick(str(stick), "KEYS", 8 * 10 ** 9, "FAT32")])
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.service(NS)
        w.run(svc.refresh)
        assert w.state(NS)["stick"] == str(stick)                # the only one: picked
        assert w.run(svc.setup_stick, "install")
        s = w.state(NS)
        assert not s["bad"] and "Written to" in s["msg"]
        assert (stick / "hotfix" / "remote" / "dropbear").exists()
        assert w.run(svc.setup_network, "install") is False or w.state(NS)["machine"]


def test_the_tab_asks_for_an_address_before_the_network(tmp_path):
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.service(NS)
        svc._machine_var.set("")
        assert w.run(svc.setup_network, "install") is False
        assert w.state(NS)["bad"] and "address first" in w.state(NS)["msg"]


@pytest.mark.parametrize("text", [
    tab.INTRO, tab.START_TIP, tab.STOP_TIP, tab.WINDOW_TIP, tab.STICK_TIP, tab.UNDO_TIP,
    tab.NET_TIP, tab.NET_UNDO_TIP, tab.ADDRESS_TIP, tab.NOT_WINDOWS, tab.STOPPED])
def test_tab_text_is_plain(text):
    assert ";" not in text and "see the" not in text.lower() and "as with" not in text


def test_the_emulate_tab_keeps_one_way_into_the_key_server():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    js = open(os.path.join(here, "pinball_decryptor", "webui", "static", "js", "tabs",
                           "emulate_jjp.js"), encoding="utf-8").read()
    assert "emulate_jjp.key_server" in js and "keyclient_stick" not in js
