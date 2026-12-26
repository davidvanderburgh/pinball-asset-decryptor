"""PAD-1804: a game played on a Spike 3 machine, recorded by the mode runtime and replayed on a Spike 3 rig."""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import zipfile

from pinball_decryptor.core import machine_care as mc
from pinball_decryptor.core import machine_replay as mr

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S3REPLAY = os.path.join(ROOT, "tools", "spike3_emu", "s3replay.py")

# a Spike 3 trace as its runtime writes it: the [swmap] line says where each switch comes in (board.bit)
TRACE_S3 = """[trace] 30000 ms game 1 start at 1796176000 - star_wars_elg 1.10, switches 1..80
[swstate] 30000 ms closed 60,62,63
[swmap] 30000 ms 53:8.28,60:8.35,62:8.40,63:8.41,9:0.9
[sw] 20000 ms +53h
[sw] 29500 ms -60h
[sw] 29600 ms +60h
[sw] 31000 ms -62h +53h
[sw] 32000 ms +9h
[trace] 40000 ms ball_end 1 player 1 scores 1000 0 0 0
[swmap] 41000 ms 53:8.28,60:8.35,62:8.40,63:8.41,9:0.9
[trace] 41000 ms game 1 over scores 1500 0 0 0
"""
MODE_LOG = "       0 [pad] port /dump/game.port: star_wars_elg 1.10\n"


def _zip(tmp_path, trace=TRACE_S3, title="star_wars_elg"):
    tb = io.BytesIO()
    with tarfile.open(fileobj=tb, mode="w") as t:
        ti = tarfile.TarInfo("nv/%s/SYS_NVRAM/00000000" % title)
        ti.size, ti.mode = 4, 0o4040            # the mode the machine gives a whole record
        t.addfile(ti, io.BytesIO(b"\1\2\3\4"))
    p = tmp_path / "logs.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("dump/pad_input_trace", trace)
        z.writestr("dump/mode.log", MODE_LOG)
        z.writestr("nv.tar", tb.getvalue())
        z.writestr("pad-machine-settings.json", json.dumps({"title": title}))
    return str(p), tb.getvalue()


def _s3replay():
    spec = importlib.util.spec_from_file_location("s3replay_t", S3REPLAY)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_a_spike3_game_is_known_by_its_switch_map(tmp_path):
    logs = mr.read_logs(_zip(tmp_path)[0])
    (g,) = logs.games
    assert mr.platform_of(g) == "spike3" and g.complete and g.scores == (1500, 0, 0, 0)
    from tests.test_machine_replay import _zip as zip2
    logs2 = mr.read_logs(zip2(tmp_path)[0])
    assert {mr.platform_of(x) for x in logs2.games} == {"spike2"}


def test_a_spike3_recording_keeps_the_machines_tar(tmp_path):
    path, raw = _zip(tmp_path)
    logs = mr.read_logs(path)
    modes = tmp_path / "stage"
    modes.mkdir()
    (modes / "mode64.so").write_bytes(b"\x7fELF\x02")
    dest = str(tmp_path / "rec")
    mr.build_recording(logs, logs.games[0], dest, "/mnt/x/sw.raw", modes_dir=str(modes))
    info = json.load(open(os.path.join(dest, "run.json")))
    assert info["platform"] == "spike3" and "PAD_MODE_SO" not in info["env"]
    # the tar as the machine wrote it: s3replay.sh unpacks it as root, modes and all
    assert open(os.path.join(dest, "nvram", "nv.tar"), "rb").read() == raw
    assert os.path.exists(os.path.join(dest, "nvram", "nv", "star_wars_elg", "SYS_NVRAM", "00000000"))


def test_a_spike2_recording_is_as_it_was(tmp_path):
    from tests.test_machine_replay import _zip as zip2
    logs = mr.read_logs(zip2(tmp_path)[0])
    modes = tmp_path / "stage"
    modes.mkdir()
    (modes / "pad_mode.so").write_bytes(b"so")
    dest = str(tmp_path / "rec")
    mr.build_recording(logs, logs.games[0], dest, "/c.raw", modes_dir=str(modes))
    info = json.load(open(os.path.join(dest, "run.json")))
    assert info["platform"] == "spike2" and info["env"]["PAD_MODE_SO"] == "/lib/pad_mode.so"
    assert not os.path.exists(os.path.join(dest, "nvram", "nv.tar"))


def test_the_feeder_reads_the_trace_and_its_map(tmp_path):
    s3 = _s3replay()
    p = tmp_path / "switches.log"
    p.write_text(TRACE_S3)
    edges, swstate, swmap = s3.read_trace(str(p))
    assert swstate == (30000, {60, 62, 63})
    assert swmap == {53: (8, 28), 60: (8, 35), 62: (8, 40), 63: (8, 41), 9: (0, 9)}
    assert edges[0] == (20000, 53, True) and (31000, 62, False) in edges and (31000, 53, True) in edges
    edges, start, _m, dropped = s3.plan(str(p))
    # the 20000 ms edge is more than 2 s before the start: not fed; Start was up before its 29600 ms press
    assert dropped == 1 and edges[0] == (29500, 60, False) and start == {60, 62, 63}


def test_the_feeder_sets_node_and_cpu_switches(tmp_path, monkeypatch):
    s3 = _s3replay()
    monkeypatch.setattr(s3, "BASE", str(tmp_path / "slot%s"))
    d = tmp_path / "slot5"
    d.mkdir()
    (d / "nodesw").write_bytes(bytes(8 * 16))
    (d / "spi.in").write_bytes(b"\xff" * 8)
    inp = s3.Inputs(5)
    assert inp.ready()
    assert inp.set(8, 35, True) and inp.set(8, 40, True)
    nodesw = (d / "nodesw").read_bytes()
    assert nodesw[8 * 8 + 4] == 0x08 and nodesw[8 * 8 + 5] == 0x01      # 8.35 and 8.40, as the bridge reads them
    assert inp.set(8, 35, False) and (d / "nodesw").read_bytes()[8 * 8 + 4] == 0
    assert inp.set(0, 9, True) and (d / "spi.in").read_bytes()[0] == 0xfd   # CPU board: active low, bit = idx - 8
    assert inp.set(0, 3, True) is False                                     # below the CPU board's switches


def test_the_feeder_dry_run(tmp_path):
    p = tmp_path / "switches.log"
    p.write_text(TRACE_S3)
    out = subprocess.run([sys.executable, S3REPLAY, str(p), "--slot", "9", "--dry"], capture_output=True,
                         text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert "5 switch changes" in out.stdout and "1 lead-in change" in out.stdout


def test_grab_logs_lists_spike3_modes():
    assert "/games/pad/padmode" in mc.PADMODE_LIST and "/usr/local/padmode" in mc.PADMODE_LIST
    assert "/games/pad/padmode/mode.so" in mc.STATUS


def test_the_emulate_card_replays_a_spike3_game_on_its_rig(tmp_path, monkeypatch):
    from tests.test_webui_emulate_mreplay import NS, _mr, _wait
    from tests.webui_harness import web_app
    path, _raw = _zip(tmp_path)
    card = tmp_path / "star_wars_elg-1_10_0_spike3.Release.64G.sdcard-secure.raw"
    card.write_bytes(b"")
    with web_app(tmp_path, mfr="stern") as w:
        svc = w.window.service(NS)
        monkeypatch.setattr("pinball_decryptor.webui.emulate_replay.replay_dir", lambda: str(tmp_path / "replays"))
        cmds = []

        def popen(cmd, **kw):
            cmds.append(cmd)
            with open(svc._mr_paths["state"], "w") as f:
                json.dump(dict(at=svc._mr_paths["start_ms"] + 2000, speed=1.0, paused=False, fed=2, total=5), f)
            script = ("import time\nprint('[replay 1 ms] rig 6 (/root): replaying');"
                      "print('[replay 2 ms] handing the game the record', flush=True); time.sleep(3)")
            return subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, **{k: v for k, v in kw.items() if k == "stdin"})
        monkeypatch.setattr(svc, "_popen", popen)
        monkeypatch.setattr(svc, "_card", lambda: str(card))     # the card picked on the tab
        w.answers[:] = [path]
        w.call(NS + ".mreplay_pick")
        _wait(w, lambda: len(_mr(w)["games"]) == 1)
        w.call(NS + ".mreplay_select", 0)
        r = _mr(w)
        # PAD-2151: a Spike 3 game's replay has the speeds and the jump a Spike 2 one has
        assert r["platform"] == "spike3" and r["speeds"] == [0.5, 1.0, 2.0, 4.0] and r["kind"] == "card"
        assert r["card"] == str(card)
        assert w.call(NS + ".mreplay_start") is True
        cmd = " ".join(str(c) for c in cmds[0])
        assert "spike3_emu/s3replay.sh" in cmd and "--ctl" in cmd and "--state" in cmd
        assert json.load(open(os.path.join(svc._mr_paths["rec"], "run.json")))["platform"] == "spike3"
        _wait(w, lambda: (_mr(w)["run"] or {}).get("slot") == 6)
        assert w.call(NS + ".mreplay_speed", 2) is True and w.call(NS + ".mreplay_jump", 6) is True
        ctl = open(svc._mr_paths["ctl"]).read().split()
        assert ctl[:3] == ["speed", "2", "jump"] and int(ctl[3]) == svc._mr_paths["start_ms"] + 6000
        assert w.call(NS + ".mreplay_pause") is True and w.call(NS + ".mreplay_stop") is True


def test_the_first_boot_game_setup_screen_is_told_from_guided_setup(tmp_path):
    import pytest
    pytest.importorskip("numpy")
    pytest.importorskip("PIL.Image")
    from tests.test_pad1360_s3_guided_setup_title import P, frame
    gs = frame(str(tmp_path / "gs.png"), fp=P.GAME_SETUP_TITLE, x=P.GAME_SETUP_TITLE_X, cyan=False, values=False)
    guided = frame(str(tmp_path / "guided.png"))
    assert P.is_game_setup(gs) and not P.is_guided_setup(gs)
    assert not P.is_game_setup(guided)


def test_the_check_skips_how_the_machine_stood_before_the_game():
    # the replay boots with settings grabbed after the game: the last score still up ("not 0")
    m = mr._norm("game: in_game 0 -> 1, player 1 -> 1, player 1 score 0 -> 0")
    r = mr._norm("game: in_game 0 -> 1, player 1 -> 1, player 1 score not 0 -> 0")
    assert m == r
    assert mr._norm("new game (a game began with player 1's score at 0): how-often counts cleared") == \
        mr._norm("new game (player 1's score went back to 0): how-often counts cleared")
    # in a game the score is still compared
    assert mr._norm("game: in_game 1 -> 1, player 1 -> 1, player 1 score 0 -> not 0") != \
        mr._norm("game: in_game 1 -> 1, player 1 -> 1, player 1 score not 0 -> 0")
