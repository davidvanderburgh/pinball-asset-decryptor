"""PAD-1997: one USB stick for a JJP machine kept away from home: the custom modes with a version
the machine shows, PAD's remote access and key borrowing, removed by the same stick; logs capped;
a one-page sheet and a PC setup beside it; Status, Send and Grab logs say which version is on."""

import hashlib
import json
import os
import platform
import sys

import pytest

from pinball_decryptor.core import machine_care, remote_send_jjp, ssh_jjp
from pinball_decryptor.plugins.jjp import custom_modes, keyclient, keysetup, machinestick
from tests.test_jjp_keyshare import _dash, _posix
from tests.test_jjp_mode_sdk import PORT, RUNGAME, _load

PC_KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPadTestKeyPadTestKeyPadTestKeyPadTestKey00 pad@this-pc"
LABEL = "GunsNRoses-v03.03"
RIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "jjp_emu")


def _mods(tmp_path, version=None):
    mods = tmp_path / "mods"
    mods.mkdir(exist_ok=True)
    (mods / "title.cfg").write_text("game = GunsNRoses\n" + ("version = %s\n" % version if version else ""))
    (mods / "1_jam.mode").write_text("name = Jam Session\ngame_type = JAM OF THE NIGHT\n"
                                     "start = switch_target_jam\n")
    so = tmp_path / "jjpmodes.so"
    so.write_bytes(b"\x7fELF" + b"\0" * 60)
    return str(mods), str(so)


# ------------------------------------------------------------------ the version line
def test_the_version_names_the_modes_their_build_and_pad(tmp_path):
    mm = _load("mkjjpmodes")
    mods, _so = _mods(tmp_path)
    v = mm.content_version(mods, "1.751.0")
    assert v["label"] == "Jam of the Night"                      # the start menu's name, small words small
    assert v["content_version"] == "build " + v["content_sha256"][:8]
    assert v["version_line"] == "Jam of the Night build %s / PAD 1.751.0" % v["content_sha256"][:8]
    # any change to the folder is a new build; title.cfg's version wins over the hash
    with open(os.path.join(mods, "1_jam.mode"), "a") as f:
        f.write("points = 5\n")
    assert mm.content_version(mods, "1.751.0")["content_sha256"] != v["content_sha256"]
    _mods(tmp_path, version="1.2")
    assert mm.content_version(mods, "")["version_line"] == "Jam of the Night 1.2"
    assert "version" in mm.TITLE_KEYS                             # the checker knows the key


def test_the_stick_carries_the_version_file_and_build_record(tmp_path):
    mm = _load("mkjjpmodes")
    mods, so = _mods(tmp_path, version="2.0")
    out = tmp_path / "usb"
    assert mm.main(["stick", "--out", str(out), "--modes", mods, "--so", so, "--pad-version", "9.9.9"]) == 0
    hot = out / "hotfix"
    line = (hot / "padmodes" / "version.txt").read_text()
    assert line == "Jam of the Night 2.0 / PAD 9.9.9\n"
    build = json.loads((hot / "padmodes" / "build.json").read_text())
    assert build["content_version"] == "2.0" and build["pad_version"] == "9.9.9"
    assert build["version_line"] == line.strip() and len(build["content_sha256"]) == 64
    sums = dict(reversed(ln.split("  ", 1)) for ln in (hot / "padmodes.sha256").read_text().splitlines())
    assert sums["padmodes/version.txt"] == hashlib.sha256(line.encode()).hexdigest()
    text = (hot / "runme.sh").read_text()
    assert 'say "replaces: ' in text and 'say "version: ' in text and 'say "removes: ' in text


def test_the_runtime_shows_the_line_on_its_own_screens():
    src = open(os.path.join(RIG, "jjpmodes.c"), encoding="utf-8").read()
    assert "static void read_version_line(void)" in src and "read_version_line();" in src
    assert '"version.txt"' in src or "version.txt" in src
    # the high score screen in attract and the game type menu: no buttons needed to read it
    for fn in ("static void draw_table(", "static void draw_menu("):
        body = src[src.index(fn):]
        body = body[:body.index("\n}\n")]
        assert "draw_version();" in body, fn
    assert '!strcmp(k, "version")' in src                        # a .cfg key, not an unknown one


def test_the_card_and_send_carry_the_version_too():
    mm = open(os.path.join(RIG, "mkjjpmodes.py"), encoding="utf-8").read()
    stage = mm[mm.index("def stage_modes("):]
    stage = stage[:stage.index("\ndef ")]
    assert 'PADMODES_DIR + "/version.txt"' in stage and "content_version(mode_dir)" in stage


# ------------------------------------------------------------------ on the machine (dash)
def _machine(tmp_path):
    j = tmp_path / "J"
    (j / "scripts").mkdir(parents=True)
    (j / "GunsNRoses").mkdir()
    (j / "GunsNRoses" / "game").write_text("")
    (j / "scripts" / "rungame.sh").write_bytes(RUNGAME.encode())
    return j


def test_the_modes_stick_says_what_it_replaces(tmp_path):
    run = _dash()
    mm = _load("mkjjpmodes")
    j = _machine(tmp_path)
    log = tmp_path / "log"
    env = {"JJPEDIR": _posix(j), "PAD_STICK_LOG": _posix(log), "PAD_STICK_OFF": _posix(tmp_path / "off")}
    mods, so = _mods(tmp_path, version="1.0")
    out = tmp_path / "usb"
    for version in ("1.0", "1.1"):
        _mods(tmp_path, version=version)
        assert mm.main(["stick", "--out", str(out), "--force", "--modes", mods, "--so", so,
                        "--pad-version", "9.9.9"]) == 0
        assert run(env, _posix(out / "hotfix" / "runme.sh")) == 0, log.read_text()
    said = log.read_text()
    assert "replaces: nothing (first install)" in said
    assert "replaces: Jam of the Night 1.0 / PAD 9.9.9" in said
    assert "version: Jam of the Night 1.1 / PAD 9.9.9" in said
    assert (j / "padmodes" / "version.txt").read_text() == "Jam of the Night 1.1 / PAD 9.9.9\n"


def test_each_game_start_caps_the_logs_and_says_what_is_installed(tmp_path):
    run = _dash()
    mm = _load("mkjjpmodes")
    j = _machine(tmp_path)
    (j / "padmodes").mkdir()
    (j / "padmodes" / "version.txt").write_bytes(b"Jam of the Night 1.0 / PAD 9.9.9\n")
    logs = tmp_path / "temp"
    logs.mkdir()
    (logs / "game.log").write_bytes(b"x" * (3 << 20))            # over the cap
    (logs / "game.log.1").write_bytes(b"old")
    (logs / "jjpmodes.log").write_bytes(b"small\n")
    (j / "scripts" / "padmodes.sh").write_bytes(mm.PADMODES_SH.encode())
    start = tmp_path / "start.sh"
    start.write_bytes(b". $JJPEDIR/scripts/padmodes.sh\n. $JJPEDIR/scripts/padmodes.sh\n")
    assert run({"JJPEDIR": _posix(j), "PAD_LOG_DIR": _posix(logs)}, _posix(start)) == 0
    assert (logs / "game.log").stat().st_size == 0 and (logs / "game.log.1").stat().st_size == 3 << 20
    assert (logs / "jjpmodes.log").read_bytes() == b"small\n" and not (logs / "jjpmodes.log.1").exists()
    boots = (logs / "padboot.log").read_text().splitlines()
    assert len(boots) == 2 and boots[0].endswith("game start: Jam of the Night 1.0 / PAD 9.9.9")
    assert "_pl" not in mm.PADMODES_SH.split("unset _pl")[1]        # nothing left in rungame.sh's shell


# ------------------------------------------------------------------ the one stick
@pytest.fixture
def mode_folder(tmp_path, monkeypatch):
    root = tmp_path / "jjp_modes"
    (root / LABEL).mkdir(parents=True)
    ports = tmp_path / "ports"
    ports.mkdir()
    (ports / (LABEL + ".json")).write_text(json.dumps(PORT))
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(root))
    monkeypatch.setattr(custom_modes, "ports_dir", lambda: str(ports))
    monkeypatch.setattr(keysetup, "_public_keys", lambda: PC_KEY)
    monkeypatch.setattr(machinestick.os.path, "expanduser", lambda p: str(tmp_path / "home"))
    mods, so = _mods(tmp_path)
    for fn in os.listdir(mods):
        (root / LABEL / fn).write_bytes(open(os.path.join(mods, fn), "rb").read())
    return so


def test_one_stick_holds_everything_and_says_its_version(tmp_path, mode_folder):
    out = tmp_path / "usb"
    out.mkdir()
    ok, lines = machinestick.write_stick(str(out), LABEL, "install", so=mode_folder, public_keys=PC_KEY)
    assert ok, lines
    hot = out / "hotfix"
    for part in ("machine/runme.sh", "machine/keyclient/runme.sh", "machine/remote.sha256",
                 "modes/runme.sh", "modes/padmodes/version.txt", "modes/padmodes.sha256"):
        assert (hot / part).exists(), part
    top = (hot / "runme.sh").read_bytes()
    assert b"\r" not in top and b"@" not in top
    text = top.decode()
    vline = (hot / "modes" / "padmodes" / "version.txt").read_text().strip()
    assert vline.startswith("Jam of the Night build ") and vline in text and vline in lines[-1]
    # remote access first: a stick whose modes fail still leaves a machine that can be reached
    inst = text[text.index("install)"):text.index("remove)")]
    assert inst.index("part machine") < inst.index("part modes")
    assert custom_modes.hotfix_on(str(out)) == "pad"
    assert not (out / keysetup.README_NAME).exists() and not (out / "PADMODES_README.txt").exists()
    # written again over itself; never over someone else's hot fix
    assert machinestick.write_stick(str(out), LABEL, "remove", so=mode_folder, public_keys=PC_KEY)[0]
    assert "ACTION=remove" in (hot / "runme.sh").read_text()
    (hot / "runme.sh").write_text("#!/bin/sh\necho theirs\n")
    ok, lines = machinestick.write_stick(str(out), LABEL, "install", so=mode_folder, public_keys=PC_KEY)
    assert not ok and (hot / "runme.sh").read_text().endswith("echo theirs\n")


def test_the_sheet_is_one_plain_page_with_no_names(tmp_path, mode_folder):
    out = tmp_path / "usb"
    out.mkdir()
    assert machinestick.write_stick(str(out), LABEL, "install", so=mode_folder, public_keys=PC_KEY)[0]
    raw = (out / machinestick.SHEET_NAME).read_bytes()
    assert b"\r\n" in raw                                         # Notepad
    text = raw.decode()
    lines = text.splitlines()
    assert len(lines) <= 60 and all(len(ln) <= 80 for ln in lines)
    assert "SECURITY KEY MISSING" in text and "Jam of the Night high scores" in text
    assert (out / "hotfix" / "modes" / "padmodes" / "version.txt").read_text().strip() in text
    for step in keysetup.STEPS:                                   # the same hot fix steps as every stick
        assert " ".join(step.split()) in " ".join(text.split())
    assert "Set up this PC" in text and machinestick.PC_DIR in text
    low = text.lower()
    for word in ("david", "dad", "chuwi", "pad-1997", "ssh"):
        assert word not in low, word


def test_the_pc_setup_lets_in_only_tailscale_and_known_keys(tmp_path, mode_folder):
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    (home / ".ssh" / "id_ed25519.pub").write_text("ssh-ed25519 AAAAmine me@pc\n")
    out = tmp_path / "usb"
    out.mkdir()
    assert machinestick.write_stick(str(out), LABEL, "install", so=mode_folder, public_keys=PC_KEY)[0]
    pc = out / machinestick.PC_DIR
    keys = (pc / "authorized_keys.txt").read_text().splitlines()
    assert keys == [PC_KEY, "ssh-ed25519 AAAAmine me@pc"]
    cmd = (pc / "Set up this PC.cmd").read_bytes()
    assert b"\r\n" in cmd and b"pc_setup.ps1" in cmd and b"-Check" in (pc / "Check this PC.cmd").read_bytes()
    ps1 = (pc / "pc_setup.ps1").read_bytes()
    assert ps1.startswith(b"\xef\xbb\xbf") and b"@WHEN@" not in ps1 and b"@PAD@" not in ps1
    ps = ps1.decode("utf-8-sig")
    assert "'100.64.0.0/10'" in ps and "-RemoteAddress $Tailnet" in ps
    assert "Disable-NetFirewallRule" in ps and "PasswordAuthentication', 'no'" in ps
    assert "standby-timeout-ac 0" in ps and "hibernate-timeout-ac 0" in ps
    # the key server's sign-in start is the one PAD's own tick box writes
    from pinball_decryptor.keyserver import core as ks
    assert "'%s'" % ks.RUN_NAME in ps and ks.RUN_KEY.split("\\")[-1] in ps
    # a remove stick carries neither the sheet nor the PC setup
    assert machinestick.write_stick(str(out), LABEL, "remove", so=mode_folder, public_keys=PC_KEY)[0]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell")
def test_the_pc_setup_parses(tmp_path):
    import subprocess
    machinestick.write_pc_setup(str(tmp_path), public_keys=PC_KEY)
    ps1 = str(tmp_path / "pc_setup.ps1")
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        "$e=$null; [System.Management.Automation.Language.Parser]::ParseFile('%s',[ref]$null,"
                        "[ref]$e) | Out-Null; $e.Count" % ps1], capture_output=True, text=True, timeout=120)
    assert r.stdout.strip() == "0", r.stdout + r.stderr


def test_the_one_stick_installs_all_and_removes_all(tmp_path, mode_folder):
    run = _dash()
    j = _machine(tmp_path)
    kmods = tmp_path / "kmods"
    (kmods / "kernel").mkdir(parents=True)
    (kmods / "kernel" / "vhci-hcd.ko").write_bytes(b"")
    root = tmp_path / "root"
    (root / "etc" / "systemd" / "system").mkdir(parents=True)
    log = tmp_path / "log"
    env = {"JJPEDIR": _posix(j), "PAD_STICK_LOG": _posix(log), "PAD_STICK_OFF": _posix(tmp_path / "off"),
           "PAD_STICK_PYTHON": "/bin/sh", "PAD_STICK_KMODS": _posix(kmods), "PAD_STICK_ROOT": _posix(root)}
    if sys.platform != "win32" and platform.machine() not in ("x86_64", "AMD64"):
        fake = tmp_path / "bin"
        fake.mkdir()
        (fake / "uname").write_text("#!/bin/sh\necho x86_64\n")
        (fake / "uname").chmod(0o755)
        env["PATH"] = str(fake) + os.pathsep + os.environ.get("PATH", "")
    out = tmp_path / "usb"
    out.mkdir()
    assert machinestick.write_stick(str(out), LABEL, "install", so=mode_folder, public_keys=PC_KEY)[0]
    assert run(env, _posix(out / "hotfix" / "runme.sh")) == 0, log.read_text()
    said = log.read_text()
    assert "remote access and key borrowing: done" in said and "custom modes: done" in said
    assert "ALL DONE" in said and "FAILED" not in said
    hooked = (j / "scripts" / "rungame.sh").read_text()
    assert keyclient.HOOK_LINES[1] in hooked and "padmodes.sh" in hooked
    assert (j / "padmodes" / "version.txt").exists() and (j / "padkeyclient" / "padkeyclient.py").exists()
    assert os.path.lexists(str(root / ssh_jjp.HOOK.lstrip("/")))
    assert (root / "root" / ".ssh" / "authorized_keys").read_text().splitlines() == [PC_KEY]
    # the stick's own record of each part lands on the stick too
    assert (out / "padstick_install.log").exists()

    assert machinestick.write_stick(str(out), LABEL, "remove", so=mode_folder, public_keys=PC_KEY)[0]
    assert run(env, _posix(out / "hotfix" / "runme.sh")) == 0, log.read_text()
    assert (j / "scripts" / "rungame.sh").read_bytes() == RUNGAME.encode()  # as shipped
    for gone in ("padmodes", "padkeyclient", "scripts/padmodes.sh", "scripts/padkeyclient.sh"):
        assert not (j / gone).exists(), gone
    for name in keysetup.REMOTE:
        assert not (root / ssh_jjp.FILES[name].lstrip("/")).exists(), name
    assert not os.path.lexists(str(root / ssh_jjp.HOOK.lstrip("/")))
    assert not (root / "root" / ".ssh").exists()             # made by the install, empty again: gone
    assert "removes: Jam of the Night build" in log.read_text()


def test_a_failing_part_does_not_stop_the_other(tmp_path, mode_folder):
    run = _dash()
    j = _machine(tmp_path)
    log = tmp_path / "log"
    # no vhci-hcd, no systemd: the machine part refuses; the modes still go in
    env = {"JJPEDIR": _posix(j), "PAD_STICK_LOG": _posix(log), "PAD_STICK_OFF": _posix(tmp_path / "off"),
           "PAD_STICK_ROOT": _posix(tmp_path / "nothing")}
    out = tmp_path / "usb"
    out.mkdir()
    assert machinestick.write_stick(str(out), LABEL, "install", so=mode_folder, public_keys=PC_KEY)[0]
    assert run(env, _posix(out / "hotfix" / "runme.sh")) == 1
    said = log.read_text()
    assert "remote access and key borrowing: FAILED" in said and "custom modes: done" in said
    assert "FINISHED WITH A FAILURE" in said and (j / "padmodes" / "version.txt").exists()


# ------------------------------------------------------------------ from the PC
def test_status_says_which_modes_and_whether_the_key_is_borrowed():
    text = ("game Godfather\njjpmodes Kiss the Ring build 2a1e332f / PAD 1.751.0\njjpmodesoff yes\n"
            "keyclient running 2026-12-08 10:00:01 key attached from 192.168.4.20\n")
    rows = dict(machine_care.parse_status(text))
    assert rows["Custom modes"] == "Kiss the Ring build 2a1e332f / PAD 1.751.0 (switched off)"
    assert rows["Key borrowing"].startswith("borrows its key from the PC") and "192.168.4.20" in rows["Key borrowing"]
    rows = dict(machine_care.parse_status("game Godfather\njjpmodes ?\nkeyclient stopped \n"))
    assert rows["Custom modes"] == "installed, from before version lines"
    assert rows["Key borrowing"] == "set up, but not running now"
    rows = dict(machine_care.parse_status("game Godfather\n"))
    assert "Custom modes" not in rows and "Key borrowing" not in rows
    assert "version.txt" in machine_care.JJP_STATUS and "/jjpe/gen1/padmodes/version.txt" in machine_care.JJP_LOG_LIST
    assert "/jjpe/temp/*.log*" in machine_care.JJP_LOG_LIST          # padboot.log and the capped .1 files
    # both parts listed, the logs partition's room shown, one disk named twice shown once
    text = ("game Godfather\njjpmodes Kiss the Ring build 2a1e332f / PAD 1.751.0\nkeyclient stopped \n"
            "disk / 3000000 3100000\ndisk / 3000000 3100000\ndisk /jjpe/temp 900000 1000000\n")
    rows = machine_care.parse_status(text)
    names = dict(rows)["From PAD on this card"]
    assert "Custom modes" in names and "Key borrowing from the PC" in names
    assert [r[0] for r in rows].count("Room on the disk, system") == 1
    assert "Room on the disk, logs" in dict(rows)
    assert "/jjpe/temp" in machine_care.JJP_STATUS


def test_send_says_what_it_replaces(tmp_path, monkeypatch):
    class M:
        def sh(self, cmd, timeout=None):
            assert remote_send_jjp.MODES_VERSION in cmd
            return 0, "Kiss the Ring build 11111111 / PAD 1.750.1\n"
    assert remote_send_jjp.machine_modes_version(M()) == "Kiss the Ring build 11111111 / PAD 1.750.1"

    class Dead:
        def sh(self, cmd, timeout=None):
            raise OSError("gone")
    assert remote_send_jjp.machine_modes_version(Dead()) == ""
    d = tmp_path / "set"
    d.mkdir()
    (d / "f1").write_text("Kiss the Ring build 22222222 / PAD 1.751.0\n")
    monkeypatch.setattr(remote_send_jjp, "set_dir", lambda iso: str(d))
    puts = [{"path": "/x", "file": "f0"}, {"path": remote_send_jjp.MODES_VERSION, "file": "f1"}]
    assert remote_send_jjp.build_modes_version("x.iso", puts) == "Kiss the Ring build 22222222 / PAD 1.751.0"
    assert remote_send_jjp.build_modes_version("x.iso", puts[:1]) == ""


def test_modes_go_over_the_network_and_the_game_restarts(tmp_path, mode_folder):
    import tarfile
    import io
    seen = {}

    class Machine:
        def sh(self, cmd, stdin=None, timeout=None, check=True):
            seen["cmd"], seen["tar"] = cmd, stdin
            return 0, "2026-12-08 10:00 replaces: Jam of the Night build 00000000 / PAD 1.750.1\nversion: x\n"

        def restart_game(self):
            seen["restarted"] = True

        def close(self):
            seen["closed"] = True

    ok, said = machinestick.modes_over_network("127.0.0.1:2222", LABEL, so=mode_folder,
                                               connect=lambda a, log: Machine())
    assert ok and seen.get("restarted") and seen.get("closed"), said
    assert "in place of Jam of the Night build 00000000" in said
    names = tarfile.open(fileobj=io.BytesIO(seen["tar"])).getnames()
    assert "hotfix/runme.sh" in names and "hotfix/padmodes/version.txt" in names
    assert "dash /tmp/pad_machinestick/hotfix/runme.sh" in seen["cmd"]
