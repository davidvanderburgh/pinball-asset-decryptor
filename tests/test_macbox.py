"""PAD-2501, PAD-2592: eight makers' Emulate tabs on a Mac.  Every rig script goes to
tools/rigbox/rigbox.sh, and the game's window and playfield are shown through
Screen Sharing.  test_rigbox.py covers what rigbox.sh does with them."""
import importlib
import os
import subprocess

import pytest

from pinball_decryptor.webui import macbox
from tests.webui_harness import web_app

MAKERS = ("ap", "bof", "cgc", "dp", "pb", "pedretti")
REAL_IN_BOX = macbox.in_box          # before conftest's stub
#: what each rig's status.sh tells the tab about a game that is up
RUNNING = {"running": "1", "wsl": "1", "slot": "0",
           "switches_json": "/var/tmp/rig0/switches.json", "title": "labyrinth"}


def _core(mfr):
    return importlib.import_module(
        "pinball_decryptor.webui.emulate_%s_core" % mfr)


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(macbox, "in_box", lambda: True)
    monkeypatch.setattr(macbox, "platform_ok", lambda: True)
    # the repo's own rig folders, not conftest's empty one; no real Docker
    for var in ("AP", "BOF", "CGC", "CGCPF", "DP", "PB", "PBIO", "PEDRETTI", "P2K", "SPIKE1"):
        monkeypatch.delenv("PAD_%s_EMU_DIR" % var, raising=False)
    monkeypatch.setenv("PAD_DOCKER", "no-such-docker")


@pytest.mark.parametrize("mfr", MAKERS)
def test_every_script_goes_to_the_container(mac, monkeypatch, mfr):
    core = _core(mfr)
    assert core.in_box() and core.platform_ok()
    monkeypatch.setenv("PAD_SLOT", "0")
    for make in (core.rig_cmd, core.rig_cmd_root):
        cmd = make("watch.sh", "/Users/me/game", env=["PAD_VISIBLE=1"])
        assert cmd[0] == "/usr/bin/env" and "wsl.exe" not in cmd
        i = cmd.index("bash")
        assert "PAD_VISIBLE=1" in cmd[:i]
        assert cmd[i + 1].endswith(os.path.join("tools", "rigbox", "rigbox.sh"))
        assert cmd[i + 2:] == [mfr, "watch.sh", "/Users/me/game"]


@pytest.mark.parametrize("mfr,kind", [("cgc", "cgcpf"), ("pb", "pbio")])
def test_a_makers_second_rig_is_named(mac, mfr, kind):
    cmd = _core(mfr).rig_cmd("status.sh", kind=kind)
    assert cmd[-2:] == [kind, "status.sh"]


@pytest.mark.parametrize("mfr", MAKERS)
def test_no_docker_is_said_as_docker(mac, mfr):
    core = _core(mfr)
    assert core.state_text({"wsl": "0"}) == macbox.NO_DOCKER


@pytest.mark.parametrize("plat,ok", [("win32", True), ("darwin", True),
                                     ("linux", False)])
def test_a_linux_desktop_still_cannot_run_them(monkeypatch, plat, ok):
    monkeypatch.setattr(macbox.sys, "platform", plat)
    assert macbox.platform_ok() is ok
    assert REAL_IN_BOX() is (plat == "darwin")


def test_a_game_file_docker_cannot_see_has_a_plain_answer():
    for mfr in MAKERS:
        core = _core(mfr)
        assert core.EXIT_TEXT[macbox.UNSEEN] == macbox.UNSEEN_TEXT
    assert _core("pb").PBIO_EXIT_TEXT[macbox.UNSEEN] == macbox.UNSEEN_TEXT


@pytest.mark.parametrize("mfr", MAKERS)
def test_ready_opens_the_playfield_in_the_box_and_screen_sharing(
        mac, monkeypatch, tmp_path, mfr):
    tab = importlib.import_module(
        "pinball_decryptor.webui.tabs.emulate_%s" % mfr)
    ran, opened, said = [], [], []

    class Done:
        returncode = 0
        stdout = b""

    from pinball_decryptor.webui import theme
    monkeypatch.setattr(theme, "detect_system_theme", lambda: "light")
    monkeypatch.setattr(_core(mfr), "rig_available", lambda: True)
    monkeypatch.setattr("pinball_decryptor.core.rigslot.hidden", lambda: False)
    with web_app(tmp_path, mfr=mfr) as w:
        svc = w.window.service("emulate_" + mfr)
        assert w.state("emulate_" + mfr)["note"] == ""
        monkeypatch.setattr(svc, "_log", said.append)
        monkeypatch.setattr(subprocess, "run",
                            lambda cmd, **k: ran.append(cmd) or Done())
        monkeypatch.setattr(subprocess, "Popen",
                            lambda cmd, **k: opened.append(cmd))
        assert svc._open_switches(dict(RUNNING))
        (cmd,) = [c for c in ran if "playfield" in c]
        assert cmd[cmd.index("playfield") - 1] == mfr
        assert opened == [["open", macbox.vnc_url(mfr)]]
        assert svc._sw_proc is None
        assert "Screen Sharing" in said[-1]


@pytest.mark.parametrize("mfr", MAKERS)
def test_no_game_running_opens_nothing(mac, monkeypatch, mfr):
    opened, said = [], []
    monkeypatch.setattr(macbox.subprocess, "Popen", opened.append)
    assert macbox.open_screen(said.append, "X", mfr, None) is False
    assert not opened and "not running" in said[0]


def test_a_linux_desktop_is_told_where_it_runs(monkeypatch, tmp_path):
    core = _core("cgc")
    monkeypatch.setattr(core, "rig_available", lambda: True)
    monkeypatch.setattr(core, "platform_ok", lambda: False)
    with web_app(tmp_path, mfr="cgc") as w:
        s = w.state("emulate_cgc")
        assert not s["go_enabled"]
        assert "on Windows and on a Mac" in s["note"]


def test_the_mac_app_carries_the_box():
    """Everything rigbox.sh copies out of an installed app is in the bundle."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "installer", "build_macos.sh"),
              encoding="utf-8") as fh:
        build = fh.read()
    for d in ("rigbox", "ap_emu", "bof_emu", "cgc_emu", "cgcpf_emu", "dp_emu",
              "pb_emu", "pbio_emu", "proc_emu", "spooky_emu", "jjp_emu",
              "padvm", "proc_modes", "spike2_emu", "replay", "pedretti_emu",
              "p2k_emu", "spike1_emu"):
        assert '"$ROOT_DIR/tools/%s:tools/%s"' % (d, d) in build, d
        assert os.path.isdir(os.path.join(root, "tools", d)), d
    for f in ("rigboard.sh", "blkwatch_core.py", "modebot_core.py"):
        assert '"$ROOT_DIR/tools/%s:tools"' % f in build, f
