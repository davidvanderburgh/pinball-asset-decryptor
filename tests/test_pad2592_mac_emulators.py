"""PAD-2592: Pedretti, Pinball 2000 and Stern Spike 1 on a Mac, and Jersey Jack saying why it is not.
test_rigbox.py covers the container's script, test_macbox.py what every maker's tab shares."""
import base64
import importlib.util
import io
import json
import os
import sys

import pytest

from pinball_decryptor.webui import emulate_jjp_core as jjp
from pinball_decryptor.webui import emulate_pinball2000_core as p2k
from pinball_decryptor.webui import emulate_spike1_core as s1
from pinball_decryptor.webui import macbox
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spike1_emu")


def _tool(name):
    spec = importlib.util.spec_from_file_location("pad2592_" + name, os.path.join(RIG, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def mac(monkeypatch):
    monkeypatch.setattr(macbox, "in_box", lambda: True)
    monkeypatch.setattr(macbox, "platform_ok", lambda: True)
    monkeypatch.setattr(p2k, "in_box", lambda: True)
    for var in ("SPIKE1", "P2K"):
        monkeypatch.delenv("PAD_%s_EMU_DIR" % var, raising=False)
    monkeypatch.setenv("PAD_DOCKER", "no-such-docker")


# ---- s1io.py: the rig's files over a pipe -----------------------------------
def test_the_file_server_answers_each_question(tmp_path):
    s1io = _tool("s1io")
    (tmp_path / "cap").write_bytes(b"aaaabbbbcc")

    def ask(**req):
        out = io.BytesIO()
        s1io.serve(str(tmp_path), [json.dumps(req)], out)
        return out.getvalue()
    assert ask(op="size", name="cap") == b"10\n"
    assert ask(op="read", name="cap", offset=4, n=4) == b"4\nbbbb"
    assert ask(op="tail", name="cap", frame=4) == b"4\nbbbb"           # the last WHOLE block
    assert ask(op="tail", name="cap", frame=99) == b"-1\n"
    assert ask(op="read", name="none") == b"-1\n"
    assert ask(op="read", name="../x") == ask(op="nonsense") == b"-1\n"
    assert ask(op="append", name="cap", data=base64.b64encode(b"\n\0").decode()) == b"0\n"
    assert (tmp_path / "cap").read_bytes() == b"aaaabbbbcc\n\0"


@pytest.fixture
def box_io(tmp_path, monkeypatch):
    """The app's side, against the real s1io.py in a folder."""
    started = []

    def cmd(script, *_a, **_k):
        assert script == "s1io.py"
        started.append(1)
        return [sys.executable, "-u", os.path.join(RIG, script), str(tmp_path)]
    monkeypatch.setattr(s1, "rig_cmd", cmd)
    dio = s1._BoxDirIO("/var/tmp/pad_spike1", "box")
    yield dio, tmp_path, started
    dio.close()


def test_the_app_reads_and_writes_the_rigs_files(box_io):
    dio, folder, started = box_io
    (folder / "spi0.cap").write_bytes(bytes(range(256)) * 20)
    assert dio.size("spi0.cap") == 5120 and dio.size("none") is None
    assert dio.tail_frame("spi0.cap", 512) == bytes(range(256)) * 2
    assert dio.read("spi0.cap", 1, 3) == b"\1\2\3" and dio.read("none") is None
    assert dio.write("a.json", b'{"trough": 3}') and dio.read_json("a.json") == {"trough": 3}
    dio.write_injected({1, 2}, 7)
    assert (folder / "s1sw.input").read_bytes() == s1.SwitchInput.pack({1, 2}, 7)
    dio.append_ball_cmd("coin")
    dio.append_ball_cmd("start")
    assert (folder / "s1ball.cmd").read_bytes() == b"coin\nstart\n"
    assert len(started) == 1                 # one process for all of it


def test_a_container_that_went_away_is_no_answer_then_a_new_one(box_io):
    dio, folder, started = box_io
    (folder / "f").write_bytes(b"x")
    assert dio.read("f") == b"x"
    dio._proc.kill()
    dio._proc.wait()
    assert dio.read("f") is None             # not a start per frame
    dio._tried -= dio.RETRY_S
    assert dio.read("f") == b"x" and len(started) == 2
    dio.close()
    dio._tried = None
    assert dio.read("f") is None and len(started) == 2


def test_windows_still_opens_the_files_itself(monkeypatch):
    monkeypatch.setattr(macbox, "in_box", lambda: False)
    assert type(s1.run_dir_io("/w", "Ubuntu")) is s1._RunDirIO
    monkeypatch.setattr(macbox, "in_box", lambda: True)
    assert type(s1.run_dir_io("/w", "box")) is s1._BoxDirIO


# ---- the emulator that starts itself -----------------------------------------
def test_the_exec_patch_goes_in_once_or_says_so(tmp_path, monkeypatch, capsys):
    patch = _tool("patch_qemu_exec")
    src = tmp_path / "linux-user" / "syscall.c"
    src.parent.mkdir()
    src.write_bytes((patch.ANCHOR + "{\n" + patch.OLD + "}\n").encode())
    monkeypatch.setattr(sys, "argv", ["x", str(tmp_path)])
    assert patch.main() == 0
    done = src.read_text(encoding="utf-8")
    assert done.count("s1_self_argv(") == 2 and patch.NEW in done
    assert patch.main() == 0 and src.read_text(encoding="utf-8") == done
    src.write_text("int other;\n", encoding="utf-8")
    assert patch.main() == 1 and "NOT FOUND" in capsys.readouterr().err


def test_only_the_containers_build_has_that_patch():
    """Windows' emulator is a checked download, built without it."""
    with open(os.path.join(RIG, "build_qemu.sh"), encoding="utf-8") as f:
        lines = f.read().splitlines()
    i = next(n for n, ln in enumerate(lines) if "patch_qemu_exec.py" in ln and not ln.lstrip().startswith("#"))
    assert "S1_QEMU_SELF" in "\n".join(lines[max(0, i - 3):i + 1])


# ---- the tabs ----------------------------------------------------------------
@pytest.mark.parametrize("core,rig,start", [(s1, "spike1", "start.sh"), (p2k, "p2k", "watch.sh")])
def test_every_script_goes_to_the_container(mac, core, rig, start):
    for make in (core.rig_cmd, core.rig_cmd_root):
        cmd = make(start, "/Users/me/game", env=["PAD_VISIBLE=1"])
        assert cmd[:2] == ["/usr/bin/env", "PAD_VISIBLE=1"] and "wsl.exe" not in cmd
        assert cmd[-3:] == [rig, start, "/Users/me/game"]
        assert cmd[-4].endswith(os.path.join("tools", "rigbox", "rigbox.sh"))


def test_spike1_on_a_mac(mac, monkeypatch, tmp_path):
    monkeypatch.setattr(s1, "rig_available", lambda: True)
    assert s1.platform_ok() and s1.state_text({"wsl": "0"}) == macbox.NO_DOCKER
    assert s1.EXIT_TEXT[macbox.NOCUSE] == macbox.NOCUSE_TEXT
    # no container is up: that is not "no game extracted"
    assert "xtracted" not in " ".join(s1.state_text({"wsl": "1", "qemu_built": "1", "hwshim_built": "1"}))
    with web_app(tmp_path, mfr="stern") as w:
        w.run(w.window.set_era, "spike1")
        st = w.state("emulate_spike1")
        assert st["note"] == "" and "Windows only" not in st["intro"]


def test_pinball_2000_on_a_mac_shows_its_game_in_screen_sharing(mac, monkeypatch, tmp_path):
    monkeypatch.setattr(p2k, "rig_available", lambda: True)
    opened = []
    monkeypatch.setattr(macbox, "open_screen", lambda *a, **k: opened.append((a, k)) or True)
    from pinball_decryptor.core import rigslot
    monkeypatch.setattr(rigslot, "hidden", lambda: False)
    with web_app(tmp_path, mfr="pinball2000") as w:
        st = w.state("emulate_pinball2000")
        assert st["playfield"] and st["switches_label"] == "Game window"
        svc = w.window.service("emulate_pinball2000")
        assert svc._open_switches({"running": "1", "slot": "0", "switches_json": "/s.json"})
    (args, kw), = opened
    assert args[2] == "p2k" and "playfield" in args[3] and kw["shows"]


def test_jersey_jacks_status_check_keeps_the_reason(monkeypatch):
    monkeypatch.setattr(jjp, "platform_ok", lambda: False)
    for info in (None, {}, {"wsl": "0"}):
        assert jjp.state_text(info) == (jjp.NOT_HERE_STATE, jjp.NOT_HERE)
    monkeypatch.setattr(jjp, "platform_ok", lambda: True)
    assert jjp.state_text({})[0] == "Checking…"


def test_jersey_jack_says_why_and_starts_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(jjp, "platform_ok", lambda: False)
    monkeypatch.setattr(jjp, "rig_available", lambda: True)
    with web_app(tmp_path, mfr="jjp") as w:
        st = w.state("emulate_jjp")
        assert not st["go_enabled"] and not st["fix_enabled"]
        assert st["state_hint"] == jjp.NOT_HERE and "USB" in jjp.NOT_HERE and not st["note"]
        svc = w.window.service("emulate_jjp")
        started = []
        monkeypatch.setattr(svc, "_start_async", lambda *a, **k: started.append(1))
        svc.toggle()
        assert svc.launch_iso("/x/gnr.iso") is False
        assert not started
