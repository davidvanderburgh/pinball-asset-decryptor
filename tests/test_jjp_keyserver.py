"""PAD-1936: the JJP key server.  The security keys stay in one PC; machines
borrow theirs over the network.

Three parts: the machine's client (tools/jjp_emu/padkeyclient.py, the client
half of ``usbip attach`` in plain Python), the PC's directory
(pinball_decryptor/keyserver/core.py: which key is which game's, who has it)
and the stick that puts the client on a machine (plugins/jjp/keyclient.py).
The whole loop with the real key was proven by hand (ticket PAD-1936); these
pin the parts that can be checked anywhere.
"""
import hashlib
import importlib.util
import json
import os
import socket
import struct
import threading

import pytest

from pinball_decryptor.keyserver import core, tray
from pinball_decryptor.plugins.jjp import custom_modes as CM
from pinball_decryptor.plugins.jjp import keyclient, keyshare

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _client():
    spec = importlib.util.spec_from_file_location(
        "padkeyclient", os.path.join(ROOT, "tools", "jjp_emu", "padkeyclient.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


STATE = json.dumps({"Devices": [
    {"BusId": "10-3", "ClientIPAddress": None, "InstanceId": "USB\\VID_045E&PID_02FE\\1",
     "PersistedGuid": None},
    {"BusId": None, "ClientIPAddress": None,           # shared once, not plugged in now
     "InstanceId": "USB\\VID_0529&PID_0001\\A&0&7", "PersistedGuid": "g7"},
    {"BusId": "3-10", "ClientIPAddress": None,
     "InstanceId": "USB\\VID_0529&PID_0001\\A&0&10", "PersistedGuid": None},
    {"BusId": "3-9", "ClientIPAddress": "192.168.4.50",
     "InstanceId": "USB\\VID_0529&PID_0001\\A&0&9", "PersistedGuid": "g9"},
]})
GNR, WONKA = "USB\\VID_0529&PID_0001\\A&0&9", "USB\\VID_0529&PID_0001\\A&0&10"


def _directory(tmp_path, state=STATE, local=("192.168.4.162", "172.24.0.1")):
    d = core.Directory(labels_path=str(tmp_path / "labels.json"),
                       read=lambda: core.parse_state(state), local=set(local))
    d.refresh()
    return d


# ------------------------------------------------------------ the PC: its keys
def test_only_plugged_in_security_keys_are_listed_in_port_order():
    keys = core.parse_state(STATE)
    assert [(k.busid, k.shared, k.client) for k in keys] == [
        ("3-9", True, "192.168.4.50"), ("3-10", False, "")]
    assert core.parse_state("not json") == []


def test_a_key_keeps_its_game_for_its_usb_port(tmp_path):
    d = _directory(tmp_path)
    d.set_game(GNR, "GunsNRoses")
    again = _directory(tmp_path)
    assert again.key_for("GunsNRoses").busid == "3-9"
    assert again.key_for("Wonka") is None
    again.set_game(GNR, "")
    assert _directory(tmp_path).key_for("GunsNRoses") is None


def test_game_names_match_loosely():
    assert core.norm("TheGodfather") == core.norm("Godfather") == "godfather"
    assert core.norm("Guns N' Roses") == core.norm("GunsNRoses")
    assert core.display("GunsNRoses") == "Guns N' Roses"
    assert core.display("Godfather") == "The Godfather"
    assert core.display("SomethingNew") == "SomethingNew"


def test_wsl_on_this_pc_is_this_pc():
    local = {"192.168.4.162", "172.24.0.1"}
    assert core.is_this_pc("127.0.0.1", local)
    assert core.is_this_pc("192.168.4.162", local)
    assert core.is_this_pc("172.24.3.246", local)          # WSL's own network
    assert not core.is_this_pc("192.168.4.50", local)      # a machine on the LAN
    assert not core.is_this_pc("not an address", local)


# ----------------------------------------------------- the PC: what it answers
def test_a_machine_is_told_its_key_and_who_has_it(tmp_path):
    d = _directory(tmp_path)
    d.set_game(GNR, "GunsNRoses")
    d.set_game(WONKA, "Wonka")
    ask = lambda game, ip: d.answer({"pad_keys": 1, "game": game, "name": "m"}, ip)  # noqa: E731

    # the GnR machine holds its key: asking again says it is its own
    assert ask("GunsNRoses", "192.168.4.50")["state"] == "free"
    # another machine asking for the same key is told who has it
    a = ask("GunsNRoses", "192.168.4.77")
    assert (a["busid"], a["state"]) == ("3-9", "used")
    assert a["user"] == "The Guns N' Roses machine (m, 192.168.4.50)"
    # a key not shared with the network yet, and a game with no key here
    assert ask("Wonka", "192.168.4.60")["state"] == "unshared"
    none = ask("EltonJohn", "192.168.4.61")
    assert (none["busid"], none["state"], none["port"]) == ("", "none", 3240)
    # anything that is not ours gets no reply
    assert d.answer({"hello": 1}, "192.168.4.61") is None
    assert d.answer("x", "192.168.4.61") is None


def test_who_has_a_key_in_words(tmp_path):
    d = _directory(tmp_path)
    key = d.keys[0]
    assert d.user(key) == "A PC or machine at 192.168.4.50"
    key.client = "172.24.3.246"
    assert d.user(key) == "This PC (PAD's emulator)"
    key.client = ""
    assert d.user(key) == ""


def test_a_machine_asking_for_an_unnamed_key_is_shown(tmp_path):
    d = _directory(tmp_path)
    d.answer({"pad_keys": 1, "game": "PulpFiction", "name": "pf"}, "192.168.4.80")
    assert tray.waiting_text(d) == [
        "A PulpFiction machine (pf) is asking for its key. Pick PulpFiction "
        "for the right key."]
    assert d.game_choices()["PulpFiction"] == "PulpFiction"   # offered for a key
    d.set_game(GNR, "PulpFiction")
    assert tray.waiting_text(d) == []


def test_the_window_shows_each_key_and_offers_sharing(tmp_path):
    d = _directory(tmp_path)
    d.set_game(GNR, "GunsNRoses")
    v = tray.view(d, firewall=True)
    assert [(k["busid"], k["game"], k["status"], k["used"]) for k in v["keys"]] == [
        ("3-9", "GunsNRoses", "In use by: A PC or machine at 192.168.4.50", True),
        ("3-10", "", "Not shared with the network yet", False)]
    assert v["share"] and v["empty"] == ""
    assert ["GunsNRoses", "Guns N' Roses"] in v["games"]

    none = _directory(tmp_path, json.dumps({"Devices": []}))
    assert tray.view(none)["empty"] == tray.NO_KEYS and not tray.view(none)["share"]
    none.usbipd = False
    assert tray.view(none)["empty"] == tray.NO_USBIPD


def test_sharing_binds_each_port_and_opens_the_directory():
    script = core.share_script(r"C:\Program Files\usbipd-win\usbipd.exe",
                               ["3-9", "3-10", "bad; rm"])
    assert "bind --busid 3-9;" in script and "bind --busid 3-10;" in script
    assert "bad" not in script                              # only bus ids get in
    assert "protocol=UDP localport=3241 remoteip=localsubnet" in script


def test_the_page_can_only_call_what_it_should(tmp_path):
    api = tray.Api(_directory(tmp_path))
    public = sorted(n for n in dir(api) if not n.startswith("_"))
    assert public == ["add_other", "find_game", "forget_other", "name_key", "share",
                      "start_with_windows", "state", "take_back"]


def test_start_command_with_and_without_the_window():
    assert core.start_command().endswith(" --hidden")
    shown = core.start_command(hidden=False)
    assert "--hidden" not in shown and "key" in shown.lower()


# ------------------------------------------------------- the directory's port
def _serving(d):
    assert d.open(port=0, host="127.0.0.1")
    port = d.sock.getsockname()[1]
    stop = threading.Event()
    t = threading.Thread(target=d.serve, args=(stop, 3600), daemon=True)
    t.start()
    return port, lambda: (stop.set(), t.join(3), d.close())


def test_a_second_key_server_finds_the_port_taken(tmp_path):
    d = _directory(tmp_path)
    port, done = _serving(d)
    try:
        other = _directory(tmp_path)
        assert not other.open(port=port, host="127.0.0.1")
        shown = []
        d.on_show = lambda: shown.append(1)
        assert core.ask_show(port) and shown == [1]         # it shows the first's window
    finally:
        done()


# ------------------------------------------------------------- the machine
def test_the_machine_knows_its_own_game(tmp_path):
    c = _client()
    env = tmp_path / "setenv.sh"
    env.write_text("# made by corefiles.mk\nexport GAMENAME=GunsNRoses\n")
    assert c.game_name(str(env)) == "GunsNRoses"
    assert c.game_name(str(tmp_path / "none")) == ""


def _fake_machine(tmp_path, real=False):
    """A sysfs with no key (or a real one) and a network USB hub with port 0
    in use and port 1 free."""
    root = tmp_path / "sys"
    (root / "devices").mkdir(parents=True)
    if real:
        d = root / "devices" / "1-4"
        d.mkdir()
        (d / "idVendor").write_text("0529\n")
        (d / "idProduct").write_text("0001\n")
    vhci = tmp_path / "vhci_hcd.0"
    vhci.mkdir()
    (vhci / "status").write_text(
        "hub port sta spd dev      sockfd local_busid\n"
        "hs  0000 006 002 00030009 000003 1-1\n"
        "hs  0001 004 000 00000000 000000 0-0\n"
        "ss  0008 004 000 00000000 000000 0-0\n")
    return str(root), str(vhci)


class _UsbIp:
    """A USB/IP server offering one security key at bus id 3-9."""

    def __init__(self, c, status=0):
        self.c, self.status, self.asked = c, status, []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _record(self):
        return struct.pack(self.c.DEV_FMT, b"/sys/x", b"3-9", 3, 9, 2,
                           0x0529, 0x0001, 0x0100, 0, 0, 0, 1, 1, 1)

    def _run(self):
        while True:
            try:
                conn, _a = self.sock.accept()
            except OSError:
                return
            with conn:
                _v, code, _s = struct.unpack("!HHI", conn.recv(8))
                if code == self.c.OP_REQ_DEVLIST:
                    conn.sendall(struct.pack("!HHII", 0x0111, self.c.OP_REP_DEVLIST, 0, 1)
                                 + self._record() + bytes(4))
                else:
                    self.asked.append(conn.recv(32).split(b"\0")[0].decode())
                    conn.sendall(struct.pack("!HHI", 0x0111, self.c.OP_REP_IMPORT, self.status)
                                 + (self._record() if not self.status else b""))


def test_keys_in_the_machine_and_borrowed_ones_are_told_apart(tmp_path):
    c = _client()
    root, vhci = _fake_machine(tmp_path, real=True)
    assert c.keys(root) == (["1-4"], [])
    assert c.free_port(2, vhci) == 1                       # port 0 is taken
    assert c.free_port(5, vhci) == 8                       # a USB 3 device
    # a key in the machine itself wins: nothing is asked of the network
    cl = c.Client("GunsNRoses", ("127.0.0.1", 1), root=root, vhci=vhci)
    assert cl.step() == "local"


def test_a_plain_usbip_server_with_one_key_needs_no_directory(tmp_path, monkeypatch):
    c = _client()
    monkeypatch.setattr(c, "ask_directory", lambda *a, **k: None)
    srv = _UsbIp(c)
    root, vhci = _fake_machine(tmp_path)
    assert c.offered(("127.0.0.1", srv.port)) == ["3-9"]
    cl = c.Client("GunsNRoses", ("127.0.0.1", srv.port), root=root, vhci=vhci)
    assert cl.step() == "attached"
    port, fd, devid, speed = open(os.path.join(vhci, "attach")).read().split()
    assert (port, devid, speed) == ("1", str((3 << 16) | 9), "2") and int(fd) > 0
    assert srv.asked == ["3-9"]


def test_a_busy_key_is_waited_for(tmp_path, monkeypatch):
    c = _client()
    monkeypatch.setattr(c, "ask_directory", lambda *a, **k: None)
    srv = _UsbIp(c, status=c.ST_DEV_BUSY)
    root, vhci = _fake_machine(tmp_path)
    cl = c.Client("GunsNRoses", ("127.0.0.1", srv.port), root=root, vhci=vhci)
    assert cl.step() == "waiting"
    assert not os.path.exists(os.path.join(vhci, "attach"))


def test_the_machine_finds_its_key_through_the_directory(tmp_path):
    """The whole exchange on one PC: the machine asks the directory for its
    game, is told the bus id, and attaches it from the USB/IP server."""
    c = _client()
    srv = _UsbIp(c)
    free = json.dumps({"Devices": [
        {"BusId": "3-9", "ClientIPAddress": None, "InstanceId": GNR, "PersistedGuid": "g"}]})
    d = _directory(tmp_path, free)
    d.set_game(GNR, "GunsNRoses")
    dir_port, done = _serving(d)
    core.USBIP_PORT, keep = srv.port, core.USBIP_PORT       # where "usbipd" listens here
    try:
        root, vhci = _fake_machine(tmp_path)
        state = tmp_path / "server"
        state.write_text("127.0.0.1\n")                    # the PC it found last time
        cl = c.Client("GunsNRoses", name="gnr", root=root, vhci=vhci,
                      dir_port=dir_port, state_file=str(state))
        assert cl.step() == "attached"
        assert srv.asked == ["3-9"]
        assert d.hellos["127.0.0.1"]["name"] == "gnr"      # the window can name it

        wonka = c.Client("Wonka", root=root, vhci=vhci, dir_port=dir_port,
                         state_file=str(state))
        os.remove(os.path.join(vhci, "attach"))
        assert wonka.step() == "waiting"                    # no Wonka key in the PC
        assert not os.path.exists(os.path.join(vhci, "attach"))
    finally:
        core.USBIP_PORT = keep
        done()


# ------------------------------------------------------------------ the stick
def test_stick_carries_the_client_its_hook_and_sums(tmp_path):
    ok, lines = keyclient.write_stick(str(tmp_path), "install")
    assert ok, lines
    hot = tmp_path / "hotfix"
    src = (hot / "padkeyclient" / "padkeyclient.py").read_bytes()
    assert src == open(os.path.join(ROOT, "tools", "jjp_emu", "padkeyclient.py"), "rb").read()
    h, rel = (hot / "padkeyclient.sha256").read_text().split()
    assert rel == "padkeyclient/padkeyclient.py" and h == hashlib.sha256(src).hexdigest()
    runme = (hot / "runme.sh").read_bytes()
    assert b"\r" not in runme and b"@" not in runme.replace(b"@WRITTEN", b"")
    text = runme.decode()
    assert "ACTION=install" in text and keyclient.MARK in text
    assert "vhci-hcd.ko" in text and "padkeyshare" not in text and "usbip-host" not in text
    sh = (hot / "padkeyclient.sh").read_text()
    assert "systemd-run --unit=padkeyclient" in sh and "--server" not in sh
    assert "--state $JJPEDIR/padkeyclient/server" in sh
    readme = (tmp_path / keyclient.README_NAME).read_text()
    assert readme.startswith("PAD key server stick:") and "Hold the LEFT FLIPPER" in readme
    assert CM.hotfix_on(str(tmp_path)) == "pad"            # PAD's other sticks may replace it


def test_stick_can_name_the_pc_and_nothing_else(tmp_path):
    assert keyclient.write_stick(str(tmp_path), "install", server="eagle.local:3240")[0]
    assert "--server eagle.local:3240 " in (tmp_path / "hotfix" / "padkeyclient.sh").read_text()
    ok, lines = keyclient.write_stick(str(tmp_path), "install", server="pc; reboot")
    assert not ok and "not a PC's name" in lines[-1]


def test_the_key_sharing_stick_is_what_it_was(tmp_path):
    """The two sticks share one hot fix script; sharing's is unchanged."""
    assert keyshare.write_stick(str(tmp_path), "install")[0]
    text = (tmp_path / "hotfix" / "runme.sh").read_text()
    for said in ("# PAD key sharing stick (PAD-1416), written",
                 'say "PAD key sharing stick: $ACTION on $J"',
                 "has no usbip-host driver - nothing changed",
                 'fail "could not copy the key server"',
                 'say "INSTALLED: after the reboot the machine offers its security key '
                 'to PAD on port 3240"'):
        assert said in text, said


def test_runme_refuses_without_the_driver_installs_and_removes(tmp_path):
    from tests.test_jjp_keyshare import RUNGAME, _dash, _posix
    run = _dash()
    j = tmp_path / "J"
    (j / "scripts").mkdir(parents=True)
    (j / "scripts" / "rungame.sh").write_bytes(RUNGAME.encode())
    kmods = tmp_path / "kmods"
    kmods.mkdir()
    env = {"JJPEDIR": _posix(j), "PAD_STICK_LOG": _posix(tmp_path / "log"),
           "PAD_STICK_PYTHON": "/bin/sh", "PAD_STICK_KMODS": _posix(kmods)}
    stick = tmp_path / "usb"
    stick.mkdir()
    keyclient.write_stick(str(stick), "install")
    script = _posix(stick / "hotfix" / "runme.sh")

    assert run(env, script) == 1                           # no vhci-hcd: nothing changed
    assert (j / "scripts" / "rungame.sh").read_bytes() == RUNGAME.encode()
    assert "no vhci-hcd driver" in (tmp_path / "log").read_text()

    (kmods / "kernel").mkdir()
    (kmods / "kernel" / "vhci-hcd.ko").write_bytes(b"")
    assert run(env, script) == 0
    lines = (j / "scripts" / "rungame.sh").read_text().splitlines()
    at = lines.index("$JJPEDIR/scripts/runonce.sh")
    assert lines[at + 1:at + 4] == keyclient.HOOK_LINES
    assert (j / "padkeyclient" / "padkeyclient.py").exists()

    # taking it out hands a key the machine still holds straight back
    vhci = tmp_path / "vhci"
    vhci.mkdir()
    (vhci / "status").write_bytes(b"hub port sta spd dev      sockfd local_busid" + bytes([10])
                                  + b"hs  0000 004 000 00000000 000000 0-0" + bytes([10])
                                  + b"hs  0001 006 002 00010002 000003 1-1" + bytes([10]))
    (vhci / "detach").write_bytes(b"")
    keyclient.write_stick(str(stick), "remove")
    assert run(dict(env, PAD_STICK_VHCI=_posix(vhci)), script) == 0
    assert (j / "scripts" / "rungame.sh").read_bytes() == RUNGAME.encode()
    assert not (j / "padkeyclient").exists()
    assert (vhci / "detach").read_text().split() == ["1"]


def test_the_hook_starts_one_client_and_falls_back(tmp_path):
    """rungame.sh sources the hook on every game start: one client, and a
    systemd-run that fails does not leave the machine without one."""
    from tests.test_jjp_keyshare import _dash, _posix
    run = _dash()
    j = tmp_path / "J"
    (j / "padkeyclient").mkdir(parents=True)
    (j / "padkeyclient" / "padkeyclient.py").write_bytes(b"")
    fake = tmp_path / "bin"
    fake.mkdir()
    out = tmp_path / "out"
    for name, body in (("pgrep", "exit $PG"),
                       ("systemd-run", 'echo "unit $*" >> "$OUT"; exit $SD'),
                       ("setsid", 'echo "direct $*" >> "$OUT"')):
        (fake / name).write_bytes(("#!/bin/sh\n%s\n" % body).encode())
        os.chmod(str(fake / name), 0o755)
    (tmp_path / "hook.sh").write_bytes(keyclient.kind()["script"].encode())
    (tmp_path / "go.sh").write_bytes((
        'PATH="%s:$PATH"; export PG SD OUT\n. "%s"\nwait\n'
        % (_posix(fake), _posix(tmp_path / "hook.sh"))).encode())
    env = {"JJPEDIR": _posix(j), "OUT": _posix(out)}

    def started(pg, sd):
        if out.exists():
            out.unlink()
        assert run(dict(env, PG=str(pg), SD=str(sd)), _posix(tmp_path / "go.sh")) == 0
        return out.read_text().splitlines() if out.exists() else []

    assert started(0, 0) == []                             # already running
    one = started(1, 0)                                    # its own unit
    assert len(one) == 1 and one[0].startswith("unit --unit=padkeyclient ")
    two = started(1, 1)                                    # no unit: directly
    assert [l.split()[0] for l in two] == ["unit", "direct"]
    assert two[1].endswith("--state %s/padkeyclient/server" % _posix(j))


@pytest.mark.parametrize("text", [tray.INTRO, tray.GAME_TIP, tray.TAKE_BACK_TIP,
                                  tray.SHARE_TIP, tray.STARTUP_TIP])
def test_window_text_is_plain(text):
    assert ";" not in text and "see the" not in text.lower()
