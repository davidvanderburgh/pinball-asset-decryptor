"""PAD-1805: the Emulate JJP tab's Replay a machine game card (webui/emulate_jjp_replay.py)."""
import json
import os
import subprocess
import sys
import time
import zipfile

import pytest

from tests.test_jjp_replay import MODE_LOG, TRACE, jjp_zip
from tests.webui_harness import web_app

NS = "emulate_jjp"
MOD = "pinball_decryptor.webui.emulate_jjp_replay"


@pytest.fixture(autouse=True)
def _on_windows(monkeypatch):
    """These are about the tab on Windows, on every test machine (PAD-2592: elsewhere it says why not)."""
    monkeypatch.setattr("pinball_decryptor.webui.emulate_jjp_core.platform_ok", lambda: True)


def _wait(w, cond, timeout=15.0):
    end = time.time() + timeout
    while time.time() < end:
        if w.run(cond):
            return
        time.sleep(0.02)
    raise AssertionError("condition never came true")


def _mr(w):
    return w.state(NS).get("mreplay") or {}


@pytest.fixture
def lib(tmp_path, monkeypatch):
    """A stock ISO library of its own: never this PC's D:\\Pinball."""
    d = tmp_path / "JJP"
    d.mkdir()
    for n in ("Wonka-v03.03.iso", "Wonka-v03.02.iso", "Wonka-v03.03.modes.iso"):
        (d / n).write_bytes(b"iso")
    monkeypatch.setattr(MOD + ".iso_folders", lambda iso="": [str(d)])
    monkeypatch.setattr(MOD + ".replay_dir", lambda: str(tmp_path / "replays"))
    monkeypatch.setattr("pinball_decryptor.webui.emulate_jjp_core.rig_available", lambda: True)
    # a Mac is told that JJP games do not run there; these tests are about where they do
    monkeypatch.setattr("pinball_decryptor.webui.multiboot_docker.enabled", lambda: False)
    return d


def test_pick_lists_the_games_and_the_iso(tmp_path, lib):
    path = jjp_zip(tmp_path / "logs.zip")
    with web_app(tmp_path, mfr="jjp") as w:
        assert _mr(w)["games"] == []
        w.answers[:] = [path]
        assert w.call(NS + ".mreplay_pick") == os.path.normpath(path)
        _wait(w, lambda: len(_mr(w)["games"]) == 1)
        r = _mr(w)
        assert r["sel"] == 0 and r["isos"] == [str(lib / "Wonka-v03.03.iso")] and r["iso"] == r["isos"][0]
        assert r["why"] == ""


def test_a_stern_zip_is_sent_to_the_stern_tab(tmp_path, lib):
    p = tmp_path / "s.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("dump/pad_input_trace", "[trace] 1 ms game 1 start at 5 - godzilla_le 1.16, switches 1..98\n"
                                          "[trace] 9 ms game 1 over scores 1 0 0 0\n")
    with web_app(tmp_path, mfr="jjp") as w:
        w.answers[:] = [str(p)]
        w.call(NS + ".mreplay_pick")
        _wait(w, lambda: not _mr(w)["busy"])
        assert _mr(w)["games"] == [] and "Stern machine" in _mr(w)["why"]


def test_no_iso_says_which_to_pick(tmp_path, lib):
    (lib / "Wonka-v03.03.iso").unlink()          # only other versions in the library
    path = jjp_zip(tmp_path / "logs.zip")
    with web_app(tmp_path, mfr="jjp") as w:
        w.answers[:] = [path]
        w.call(NS + ".mreplay_pick")
        _wait(w, lambda: len(_mr(w)["games"]) == 1)
        assert _mr(w)["iso"] == "" and "Wonka 03.03 ISO" in _mr(w)["why"]
        assert w.call(NS + ".mreplay_start") is False


def test_a_replay_waits_for_a_free_rig(tmp_path, lib):
    path = jjp_zip(tmp_path / "logs.zip")
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.service(NS)
        w.answers[:] = [path]
        w.call(NS + ".mreplay_pick")
        _wait(w, lambda: _mr(w)["iso"] != "")
        w.run(lambda: setattr(svc, "_last_up", True))
        assert w.call(NS + ".mreplay_start") is False
        assert "Stop the game on the rig first" in _mr(w)["why"] and _mr(w)["run"] is None


def test_a_replay_runs_and_is_compared(tmp_path, lib, monkeypatch):
    path = jjp_zip(tmp_path / "logs.zip")
    runtime = tmp_path / "rt.so"
    runtime.write_bytes(b"so")
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.service(NS)
        monkeypatch.setattr(svc, "_mr_runtime", lambda iso: str(runtime))
        monkeypatch.setattr(svc, "_attach_dongle", lambda *a, **k: True)
        monkeypatch.setattr(MOD + ".mode_folder", lambda iso: "")
        launched = []

        def popen(paths):
            launched.append(dict(paths))
            out = paths["out"]
            # the replay's own game: the machine's, one mode line different
            with open(os.path.join(out, "pad_input_trace.log"), "w") as f:
                f.write(TRACE)
            with open(os.path.join(out, "jjpmodes.log"), "w") as f:
                f.write(MODE_LOG.replace("shot switch_l_slingshot", "shot switch_r_slingshot"))
            with open(paths["state"], "w") as f:
                json.dump(dict(phase="feeding", at_s=4.2, fed=2, edges=5), f)
            script = "import time\nprint('jjpreplay: Wonka 03.03', flush=True); time.sleep(2)"
            return subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT)
        monkeypatch.setattr(svc, "_mr_popen", popen)
        w.answers[:] = [path]
        w.call(NS + ".mreplay_pick")
        _wait(w, lambda: _mr(w)["iso"] != "")
        assert w.call(NS + ".mreplay_start") is True
        assert w.state(NS)["go_enabled"] is False            # the rig is the replay's
        _wait(w, lambda: (_mr(w)["run"] or {}).get("state") == "running")
        r = _mr(w)["run"]
        assert (r["at"], r["fed"], r["total"]) == (4, 2, 5) and "Replaying" in r["line"]
        info = json.load(open(os.path.join(launched[0]["rec"], "run.json")))
        assert info["maker"] == "jjp" and info["iso"].endswith("Wonka-v03.03.iso")
        assert info["modes"][0].endswith("rt.so")
        assert w.call(NS + ".mreplay_stop") is True
        assert open(launched[0]["ctl"]).read().strip() == "stop"
        _wait(w, lambda: _mr(w)["report"] is not None)
        rep = _mr(w)["report"]
        assert _mr(w)["run"]["state"] == "done"
        assert rep["parted"]["machine"] == ["[jjpmodes] shot switch_l_slingshot"]
        assert rep["parted"]["replay"] == ["[jjpmodes] shot switch_r_slingshot"]
        assert "scores match" in rep["text"]
        _wait(w, lambda: w.state(NS)["go_enabled"] is True)  # the rig is free again
