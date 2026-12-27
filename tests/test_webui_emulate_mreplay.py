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


# ---------------------------------------------------------------- PAD-1806: the Emulate Spooky tab's card
def test_spooky_card_replays_a_stick_game(tmp_path, monkeypatch):
    from tests.test_machine_replay import SPK_TRACE, _stick
    stick = _stick(tmp_path)
    lib = tmp_path / "lib"
    lib.mkdir()
    upd = lib / "2025.10.08.looney"
    upd.write_bytes(b"x")
    (lib / "2025.10.08.ed").write_bytes(b"x")
    ns = "emulate_spooky"
    with web_app(tmp_path, mfr="spooky") as w:
        svc = w.window.service(ns)
        st = lambda: w.state(ns).get("mreplay") or {}               # noqa: E731
        assert st()["kind"] == "usb" and st()["speeds"] == [0.5, 1.0, 2.0, 4.0]
        w.run(lambda: svc.spooky_emulate_file_var.set(str(upd)))
        monkeypatch.setattr("pinball_decryptor.webui.emulate_replay.replay_dir", lambda: str(tmp_path / "replays"))
        monkeypatch.setattr(svc, "_mr_stage", lambda g, dest: (None, "runtime alone"))
        from pinball_decryptor.webui import emulate_spooky_core as spk
        if sys.platform != "win32":      # the Spooky rig's root launcher is WSL's
            monkeypatch.setattr(spk, "rig_cmd_root", lambda script, *a, **kw: ["bash", script] + [str(x) for x in a])
        cmds = []

        def popen(cmd, **kw):
            cmds.append(cmd)
            out = svc._mr_paths["out"]
            with open(os.path.join(out, "pad_input_trace"), "w") as f:
                f.write(SPK_TRACE.replace("shot carrot lit", "shot fuse lit"))
            script = ("print('[replay 1 ms] rig 2 (the title is the machine s)');"
                      "print('[replay 2 ms] handing the game the record', flush=True); import time; time.sleep(3)")
            return subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, **{k: v for k, v in kw.items() if k == "stdin"})
        monkeypatch.setattr(svc, "_popen", popen)
        w.answers[:] = [str(stick / "info.txt")]
        w.call(ns + ".mreplay_pick")
        _wait(w, lambda: st().get("card") == str(upd))
        assert [g["label"] for g in st()["games"]] and st()["cards"] == [str(upd)]
        with monkeypatch.context() as mac:                          # PAD-2376: a Mac says so instead
            mac.setattr("pinball_decryptor.webui.emulate_replay.sys.platform", "darwin")
            assert w.call(ns + ".mreplay_start") is False
            assert "do not run on a Mac" in st()["why"] and cmds == []
        monkeypatch.setattr("pinball_decryptor.webui.emulate_replay.sys.platform", "win32")
        assert w.call(ns + ".mreplay_start") is True
        cmd = " ".join(str(c) for c in cmds[0])
        assert "spkreplayrun.sh" in cmd and "--ctl" in cmd and "--state" in cmd
        _wait(w, lambda: (st()["run"] or {}).get("slot") == 2 and st()["run"]["state"] == "running")
        assert w.call(ns + ".mreplay_pause") is True and w.call(ns + ".mreplay_stop") is True
        assert open(svc._mr_paths["ctl"]).read().split("\n")[:2] == ["pause", "stop"]
        _wait(w, lambda: st()["report"] is not None)
        rep = st()["report"]
        assert rep["parted"]["machine"] == ["[pad] shot carrot lit"] and rep["parted"]["replay"] == ["[pad] shot fuse lit"]


def test_spooky_update_names_no_card_when_missing(tmp_path):
    from tests.test_machine_replay import _stick
    stick = _stick(tmp_path)
    with web_app(tmp_path, mfr="spooky") as w:
        w.answers[:] = [str(stick)]
        w.call("emulate_spooky.mreplay_pick")
        _wait(w, lambda: (w.state("emulate_spooky").get("mreplay") or {}).get("games"))
        r = w.state("emulate_spooky")["mreplay"]
        assert r["cards"] == [] and "update file" in r["why"]


def test_spooky_stage_runs_the_runtime_alone(tmp_path):
    from pinball_decryptor.webui import emulate_replay as ER
    upd = tmp_path / "2025.10.08.looney"
    upd.write_bytes(b"x")
    dest, what = ER.spooky_modes_stage(str(upd), str(tmp_path / "stage"))
    assert os.path.isfile(os.path.join(dest, "pad_modes.gd")) and "without your modes" in what


def test_the_two_mode_logs_show_while_the_replay_plays(tmp_path, monkeypatch):
    """PAD-1807: before the replay is over, the card shows the machine's mode log and the replay's so far, from the
    copy swreplay.py makes (mode.live.log) placed on the game's time by its shift."""
    from pinball_decryptor.webui import emulate_replay as ER
    path, card = _zip(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        svc = w.window.service(NS)
        monkeypatch.setattr(ER, "replay_dir", lambda: str(tmp_path / "replays"))

        def popen(cmd, **kw):
            p = svc._mr_paths
            shift = 70000                       # the rig's clock is the record's plus 70 s
            with open(os.path.join(p["out"], "mode.live.log"), "w") as f:
                f.write("      12 [pad] port /dump/game.port\n   71200 [mymode] started\n   73000 [mymode] shot 4 lit\n")
            with open(p["state"], "w") as f:
                json.dump(dict(at=p["start_ms"] + 4000, speed=1.0, paused=False, fed=2, total=3, shift=shift), f)
            script = "import time\nprint('[replay 2 ms] handing the game the record', flush=True); time.sleep(4)"
            return subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, **{k: v for k, v in kw.items() if k == "stdin"})
        monkeypatch.setattr(svc, "_popen", popen)
        w.answers[:] = [path]
        w.call(NS + ".mreplay_pick")
        _wait(w, lambda: _mr(w)["card"] == card)
        w.call(NS + ".mreplay_select", 0)
        assert w.call(NS + ".mreplay_start") is True
        _wait(w, lambda: _mr(w)["live"] is not None)
        lv = _mr(w)["live"]
        assert _mr(w)["report"] is None and _mr(w)["run"]["state"] == "running"
        assert [x[1] for x in lv["machine"]] == ["[mymode] started", "[mymode] shot 3 lit"]
        assert [x[1] for x in lv["replay"]] == ["[mymode] started", "[mymode] shot 4 lit"]
        assert lv["parted"]["machine_index"] == 1 and "part 2.0 s into the game" in lv["text"]
        _wait(w, lambda: _mr(w)["report"] is not None)       # the full check still comes at the end
