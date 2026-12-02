"""PAD-1786: the Emulate tab's Replay a machine game card (webui/emulate_replay.py)."""
import json
import os
import subprocess
import sys
import time

from tests.test_machine_replay import MODE_LOG, TRACE_OLD, _zip
from tests.webui_harness import web_app

NS = "emulate"


def _wait(w, cond, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        if w.run(cond):
            return
        time.sleep(0.02)
    raise AssertionError("condition never came true")


def _mr(w):
    return w.state(NS).get("mreplay") or {}


def test_pick_lists_the_games_and_the_card(tmp_path):
    path, card = _zip(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        assert _mr(w)["games"] == [] and _mr(w)["speeds"] == [0.5, 1.0, 2.0, 4.0]
        w.answers[:] = [path]
        assert w.call(NS + ".mreplay_pick") == os.path.normpath(path)
        _wait(w, lambda: len(_mr(w)["games"]) == 2)
        r = _mr(w)
        assert r["sel"] == 1 and "(cut short)" in r["games"][1]["label"]
        assert r["cards"] == [card] and r["card"] == card and r["why"] == ""


def test_a_zip_without_games_says_why(tmp_path):
    path, _card = _zip(tmp_path, traces=False)
    with web_app(tmp_path, mfr="stern") as w:
        w.answers[:] = [path]
        w.call(NS + ".mreplay_pick")
        _wait(w, lambda: not _mr(w)["busy"])
        assert _mr(w)["games"] == [] and "none was played" in _mr(w)["why"]


def test_a_replay_runs_and_is_compared(tmp_path, monkeypatch):
    path, card = _zip(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        svc = w.window.service(NS)
        monkeypatch.setattr("pinball_decryptor.webui.emulate_replay.replay_dir", lambda: str(tmp_path / "replays"))
        cmds = []

        def popen(cmd, **kw):
            cmds.append(cmd)
            out = svc._mr_paths["out"]
            # the replay's own game: the machine's, one mode line different
            with open(os.path.join(out, "pad_input_trace"), "w") as f:
                f.write(TRACE_OLD)
            with open(os.path.join(out, "mode.log"), "w") as f:
                f.write(MODE_LOG.replace("3000 [mymode] shot 3 lit", "3000 [mymode] shot 4 lit"))
            with open(svc._mr_paths["state"], "w") as f:
                json.dump(dict(at=svc._mr_paths["start_ms"] + 4000, speed=2.0, paused=False, fed=2, total=3), f)
            script = ("import time\nprint('[replay 1 ms] rig 3 (/root): replaying');"
                      "print('[replay 2 ms] handing the game the record', flush=True); time.sleep(3)")
            return subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, **{k: v for k, v in kw.items() if k == "stdin"})
        monkeypatch.setattr(svc, "_popen", popen)
        w.answers[:] = [path]
        w.call(NS + ".mreplay_pick")
        _wait(w, lambda: _mr(w)["card"] == card)
        w.call(NS + ".mreplay_select", 0)
        assert w.call(NS + ".mreplay_start") is True
        cmd = " ".join(str(c) for c in cmds[0])
        assert "replayrun.sh" in cmd and "--show" in cmd and "--ctl" in cmd and "--state" in cmd
        rec = svc._mr_paths["rec"]
        assert json.load(open(os.path.join(rec, "run.json")))["machine"]["game"] == 0
        _wait(w, lambda: (_mr(w)["run"] or {}).get("slot") == 3 and _mr(w)["run"]["at"] == 4)
        assert _mr(w)["run"]["state"] == "running" and _mr(w)["run"]["speed"] == 2.0
        assert w.call(NS + ".mreplay_speed", 4) is True and w.call(NS + ".mreplay_speed", 3) is False
        assert w.call(NS + ".mreplay_jump", 6) is True and w.call(NS + ".mreplay_stop") is True
        assert open(svc._mr_paths["ctl"]).read().split("\n")[:3] == ["speed 4", "jump 7000", "stop"]
        _wait(w, lambda: _mr(w)["report"] is not None)
        rep = _mr(w)["report"]
        assert _mr(w)["run"]["state"] == "done"
        assert rep["parted"]["machine"] == ["[mymode] shot 3 lit"] and rep["parted"]["replay"] == ["[mymode] shot 4 lit"]
        assert "part 2.0 s into the game" in rep["text"] and "scores match" in rep["text"]
        assert w.call(NS + ".mreplay_speed", 1) is False      # nothing to drive once it is over
