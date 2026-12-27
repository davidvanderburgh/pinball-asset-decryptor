"""PAD-2376: the Replay a machine's game card on the American Pinball, Barrels of Fun, Dutch Pinball and Pinball
Brothers Emulate tabs (webui/emulate_replay_makers.py), and the speed, pause and jump of the Jersey Jack one."""
import importlib
import json
import os
import subprocess
import sys

import pytest

from pinball_decryptor.webui import emulate_replay as ER
from pinball_decryptor.webui import emulate_replay_makers as M
from tests.test_pad2376_machine_replay import CASES, TRACE, logs_zip
from tests.test_webui_emulate_jjp_mreplay import lib  # noqa: F401 - a fixture
from tests.test_webui_emulate_mreplay import _wait
from tests.webui_harness import web_app

#: each maker's update box, and one title of it
VARS = {"ap": "ap_emulate_pkg_var", "bof": "bof_emulate_fun_var", "dp": "dp_emulate_zip_var",
        "pb": "pb_emulate_file_var"}
ONE = [next(c for c in CASES if c[0] == k) for k in VARS]
ids = [c[0] for c in ONE]


class Card:
    """The card of one maker's tab, with its machine's logs and update at hand and no rig behind it."""

    def __init__(self, w, case, tmp_path, monkeypatch):
        self.w, self.case, self.ns = w, case, "emulate_" + case[0]
        self.svc = w.window.service(self.ns)
        self.cmds = []
        self.update = tmp_path / "lib" / case[6]
        self.update.parent.mkdir()
        self.update.write_bytes(b"x")
        self.image = tmp_path / "lib" / "TBL_machine.img"
        self.image.write_bytes(b"x")
        monkeypatch.setattr(ER, "replay_dir", lambda: str(tmp_path / "replays"))
        monkeypatch.setattr(ER.sys, "platform", "win32")          # these cards refuse on a Mac: a test of its own
        core = importlib.import_module("pinball_decryptor.webui." + M.MAKERS[case[0]]["core"])
        monkeypatch.setattr(core, "rig_cmd_root",
                            lambda script, *a, **kw: ["bash", script, *map(str, a), "env", *kw.get("env", ())])
        monkeypatch.setattr(self.svc, "_popen", self.popen)
        self.zip = logs_zip(tmp_path / "logs.zip", case)

    def popen(self, cmd, **kw):
        self.cmds.append(cmd)
        out = self.svc._mr_paths["out"]
        maker, title, version, runtime = self.case[:4]
        with open(os.path.join(out, "pad_input_trace"), "w") as f:
            f.write(TRACE.format(maker=maker, title=title, version=version, runtime=runtime))
        script = ("print('[replay 1 ms] rig 2 (the title is the machine s)');"
                  "print('[replay 2 ms] handing the game the record', flush=True); import time; time.sleep(3)")
        return subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    def st(self):
        return self.w.state(self.ns).get("mreplay") or {}

    def pick(self, path=None):
        self.w.answers[:] = [str(path or self.zip)]
        self.w.call(self.ns + ".mreplay_pick")
        _wait(self.w, lambda: not self.st().get("busy") and (self.st().get("games") or self.st().get("why")))


@pytest.fixture
def card(request, tmp_path, monkeypatch):
    case = request.param
    with web_app(tmp_path, mfr=case[0]) as w:
        c = Card(w, case, tmp_path, monkeypatch)
        w.run(lambda: getattr(c.svc, VARS[case[0]]).set(str(c.update)))
        if case[0] == "dp":
            w.run(lambda: c.svc.dp_emulate_img_var.set(str(c.image)))
        yield c


every = pytest.mark.parametrize("card", ONE, ids=ids, indirect=True)


@every
def test_a_game_is_replayed_and_compared(card):
    w, ns, st = card.w, card.ns, card.st
    assert st()["speeds"] == [0.5, 1.0, 2.0, 4.0]
    card.pick()
    _wait(w, lambda: st().get("card") == str(card.update))
    assert len(st()["games"]) == 1 and st()["cards"] == [str(card.update)] and st()["why"] == ""
    assert w.call(ns + ".mreplay_start") is True, st()["why"]
    cmd = card.cmds[0]
    assert cmd[1] == "../replay/replayrun.sh" and "--ctl" in cmd and "--state" in cmd
    assert any(str(x).startswith("BOF_KEYS=") for x in cmd) == (card.case[0] == "bof")
    with open(os.path.join(card.svc._mr_paths["rec"], "run.json"), encoding="utf-8") as f:
        info = json.load(f)
    boots = [info["update"]] + info.get("updates", [])
    assert [os.path.basename(b) for b in boots] == [card.image.name] * (card.case[0] == "dp") + [card.update.name]
    _wait(w, lambda: (st()["run"] or {}).get("slot") == 2 and st()["run"]["state"] == "running")
    assert w.call(ns + ".mreplay_speed", 2) is True and w.call(ns + ".mreplay_speed", 3) is False
    assert w.call(ns + ".mreplay_pause") is True and w.call(ns + ".mreplay_jump", 10) is True
    assert w.call(ns + ".mreplay_stop") is True
    with open(card.svc._mr_paths["ctl"]) as f:
        assert f.read().split("\n")[:4] == ["speed 2", "pause", "jump 52000", "stop"]
    _wait(w, lambda: st()["report"] is not None)
    assert "match" in st()["report"]["text"]


@every
def test_another_makers_logs_are_sent_to_their_tab(card, tmp_path):
    other = next(c for c in CASES if c[0] != card.case[0])
    card.pick(logs_zip(tmp_path / "other.zip", other))
    assert card.st()["games"] == [] and "Pick " in card.st()["why"] and "Emulate tab" in card.st()["why"]


@every
def test_a_mac_says_the_replays_do_not_run_there(card, monkeypatch):
    card.pick()
    _wait(card.w, lambda: card.st().get("card") == str(card.update))
    monkeypatch.setattr(ER.sys, "platform", "darwin")
    assert card.w.call(card.ns + ".mreplay_start") is False
    assert "do not run on a Mac" in card.st()["why"] and card.cmds == []


@pytest.mark.parametrize("card", [ONE[ids.index("dp")]], ids=["dp"], indirect=True)
def test_a_dutch_pinball_update_needs_the_disk_image(card):
    card.pick()
    _wait(card.w, lambda: card.st().get("card") == str(card.update))
    card.w.run(lambda: card.svc.dp_emulate_img_var.set(""))
    assert card.w.call(card.ns + ".mreplay_start") is False
    assert "disk image" in card.st()["why"] and card.cmds == []


@pytest.mark.parametrize("case", ONE, ids=ids)
def test_the_modes_a_replay_boots_with(tmp_path, case):
    maker, title, version = case[:3]
    game = type("Game", (), dict(title=title, version=version))
    spec, base = M.MAKERS[maker], tmp_path / "try"
    dest, what = M.modes_stage(maker, game, str(tmp_path / "a" / "stage"), str(base))
    cfg = os.path.join(dest, *spec["cfg"].split("/"))
    assert "without your modes" in what and M._records(cfg)
    tried = base / ("%s-%s" % (title, version)) / spec["tried"][1]
    at = tried.joinpath(*spec["cfg"].split("/"))
    at.parent.mkdir(parents=True)
    with open(cfg, encoding="utf-8") as f:
        at.write_text(f.read(), encoding="utf-8")
    (at.parent / "mine.mode").write_text("mine")
    dest, what = M.modes_stage(maker, game, str(tmp_path / "b" / "stage"), str(base))
    assert "last Try it" in what and any("mine.mode" in f for _d, _s, f in os.walk(dest))
    at.write_text("name = x\n")                    # staged by a PAD that wrote no games down
    dest, what = M.modes_stage(maker, game, str(tmp_path / "c" / "stage"), str(base))
    assert "without your modes" in what


@pytest.mark.parametrize("case", ONE, ids=ids)
def test_a_version_with_no_modes_says_so(tmp_path, case):
    game = type("Game", (), dict(title=case[1], version="0.0.0"))
    with pytest.raises(ER.MRP.ReplayError, match="no modes for"):
        M.modes_stage(case[0], game, str(tmp_path / "stage"))


def test_a_jersey_jack_replay_takes_speed_pause_and_jump(tmp_path, lib, monkeypatch):  # noqa: F811
    from tests.test_jjp_replay import jjp_zip
    ns = "emulate_jjp"
    runtime = tmp_path / "rt.so"
    runtime.write_bytes(b"so")
    with web_app(tmp_path, mfr="jjp") as w:
        svc = w.window.service(ns)
        monkeypatch.setattr(svc, "_mr_runtime", lambda iso: str(runtime))
        monkeypatch.setattr(svc, "_attach_dongle", lambda *a, **k: True)
        monkeypatch.setattr("pinball_decryptor.webui.emulate_jjp_replay.mode_folder", lambda iso: "")
        st = lambda: w.state(ns).get("mreplay") or {}               # noqa: E731

        def popen(paths):
            with open(paths["state"], "w") as f:
                json.dump(dict(phase="feeding", at_s=4.2, fed=2, edges=5, speed=2.0, paused=True), f)
            return subprocess.Popen([sys.executable, "-c", "import time; print('up', flush=True); time.sleep(3)"],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        monkeypatch.setattr(svc, "_mr_popen", popen)
        assert st()["speeds"] == [0.5, 1.0, 2.0, 4.0]
        w.answers[:] = [jjp_zip(tmp_path / "logs.zip")]
        w.call(ns + ".mreplay_pick")
        _wait(w, lambda: st().get("iso"))
        assert w.call(ns + ".mreplay_start") is True
        _wait(w, lambda: (st()["run"] or {}).get("paused") is True and st()["run"]["speed"] == 2.0)
        assert w.call(ns + ".mreplay_speed", 4) is True and w.call(ns + ".mreplay_speed", 3) is False
        assert w.call(ns + ".mreplay_pause") is True and w.call(ns + ".mreplay_jump", 10) is True
        with open(svc._mr_paths["ctl"]) as f:
            assert f.read().split("\n")[:3] == ["speed 4", "resume", "jump %d" % (svc._mr_paths["start_ms"] + 10000)]
        w.call(ns + ".mreplay_stop")
        _wait(w, lambda: st()["run"]["state"] not in ("starting", "running"))
