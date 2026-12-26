"""PAD-2528: the Game controller card on every maker's Emulate tab - each one beside its own rig, one at a time."""
import collections
import json
import os
import sys
import threading
import time
import types

import pytest

sys.path.insert(0, os.path.dirname(__file__))
from pinball_decryptor.core import gamepad as GP                                 # noqa: E402
from pinball_decryptor.plugins.stern.spike1_emulate import addr                   # noqa: E402
from pinball_decryptor.webui import emulate_core                                 # noqa: E402
from pinball_decryptor.webui import gamepad_inapp as I                           # noqa: E402
from pinball_decryptor.webui.emulate_jjp_spike1view import SwitchModel           # noqa: E402
from pinball_decryptor.webui.emulate_tabs import TABS                            # noqa: E402
from test_pad2464_gamepad import web_app                                         # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIGS = [("ap", "ap"), ("bof", "bof"), ("dp", "dp"), ("spooky", "spooky"), ("cgc", "cgc"), ("pb", "pb"),
        ("pedretti", "pedretti")]


class Reader:
    def __init__(self, *_a, **_k):
        self.mix = type("Mix", (), {"clear": lambda s: None})()
        self.live = False

    def start(self):
        self.live = True

    def stop(self):
        self.live = False


def test_every_emulate_tab_plays_with_a_controller():
    assert set(GP.PLAYS) == set(TABS)


@pytest.mark.parametrize("mfr,rig", RIGS)
def test_the_helper_runs_beside_the_makers_own_rig(tmp_path, monkeypatch, mfr, rig):
    monkeypatch.setattr(GP, "Reader", Reader)
    monkeypatch.setattr(sys, "platform", "win32")
    with web_app(tmp_path, mfr=mfr) as w:
        ns = TABS[(mfr, "")][0] if (mfr, "") in TABS else TABS[(mfr, None)][0]
        assert w.window.ctx.store.get(ns, "pad")["on"]
        svc = w.window.service(ns)
        cmd = " ".join(svc._pad_cmd())
        assert "ap_emu/padstream.sh" in cmd.replace("\\", "/")
        assert cmd.rstrip("'\" ").endswith(rig)
        monkeypatch.setattr(svc, "_pad_quiet", lambda: False)
        for other in ("emulate_ap", "emulate_dp"):
            if other != ns:
                monkeypatch.setattr(w.window.service(other), "_pad_quiet", lambda: False)
                w.window.service(other)._pad_sync()
                assert w.window.service(other)._pad_reader is None         # one controller, one game
        svc._last_up = True
        svc._pad_sync()
        assert svc._pad_reader.live
        svc._pad_stop()
        assert svc._pad_reader is None


# ------------------------------------------------- the games the app runs itself
@pytest.fixture(autouse=True)
def _real_tools(monkeypatch):
    monkeypatch.setattr(emulate_core, "rig_dir", lambda: os.path.join(ROOT, "tools", "spike2_emu"))


def _until(what, seconds=3.0):
    end = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < end, "never came"
        time.sleep(0.005)


def _lines(pipe):
    got = []

    def read():
        for raw in iter(pipe.readline, b""):
            got.append(raw.decode("utf-8").strip())
        got.append("END")
    threading.Thread(target=read, daemon=True).start()
    return got


class Player:
    def __init__(self):
        self.fired, self.sent, self.code = collections.deque(), [], None
        self.proc = types.SimpleNamespace(poll=lambda: self.code)

    def send(self, **d):
        self.sent.append(d)
        return True


SAM_INFO = {"names": {"26": "LEFT SLINGSHOT", "27": "RIGHT SLINGSHOT", "30": "LEFT POP BUMPER", "23": "SHOOTER LANE",
                      "21": "TROUGH #1", "40": "LEFT RAMP", "41": "NOT USED", "71": "FIRE BUTTON", "65": "LEFT COIN"},
            "trough": [21], "lane": 23}


def test_a_sam_game_is_played_and_felt():
    p = Player()
    h = I.InApp(I.SamGame(p, I.SamGame.of(SAM_INFO)), I.SAM_COILS)
    got = _lines(h.stdout)
    _until(lambda: len(got) == 2)
    d = json.loads(got[1].partition(" ")[2])
    assert d["extra"] == [["key:LEFT RAMP", "LEFT RAMP"]]
    assert "pause" in d["missing"] and not {"launch", "drain", "start", "action", "pop"} & set(d["missing"])
    h.stdin.write(b"do left 1\ndo start 1\ndo launch 1\ndo launch 0\ndo action 1\ndo lsling 1\ndo pause 1\n")
    _until(lambda: len(p.sent) == 5)
    assert p.sent == [{"do": "switch", "n": 84, "down": True}, {"do": "key", "key": "start", "down": True},
                      {"do": "launch"}, {"do": "switch", "n": 71, "down": True},
                      {"do": "switch", "n": 26, "down": True}]
    p.fired.extend([25, 15, 20])                    # what the slingshot fired, a flipper, a flasher
    _until(lambda: len(got) == 4)
    assert [ln.split()[1] for ln in got[2:]] == ["sling", "flipper"]
    h.stdin.close()
    _until(lambda: got[-1] == "END")
    assert h.wait(1) == 0
    assert {"do": "switch", "n": 84, "down": False} in p.sent and {"do": "key", "key": "start", "down": False} in p.sent


def test_the_sam_helper_ends_with_the_game():
    p = Player()
    h = I.InApp(I.SamGame(p, I.SamGame.of(SAM_INFO)), I.SAM_COILS)
    got = _lines(h.stdout)
    p.code = 0
    _until(lambda: got and got[-1] == "END")
    with pytest.raises(OSError):
        h.stdin.write(b"do left 1\n")


class S1IO:
    def __init__(self):
        self.closed, self.cmds, self.coils = [], [], [0] * 64

    def write_injected(self, slots, _seq):
        self.closed.append(set(slots))

    def append_ball_cmd(self, cmd):
        self.cmds.append(cmd)
        return True

    def read_state(self):
        return types.SimpleNamespace(coils=list(self.coils))

    def read_switch_names(self):
        return {(1, 0): "L. FLIPPER BUTTON", (1, 1): "R. FLIPPER BUTTON", (1, 2): "START BUTTON", (8, 3): "LEFT SLINGSHOT",
                (8, 4): "LEFT RAMP"}


def test_a_spike_1_game_is_played_through_the_switch_panels_model():
    io = S1IO()
    model = SwitchModel(io, after=lambda ms, fn: None, on_change=lambda **k: None)
    left, sling = addr(1, 0), addr(8, 3)
    h = I.InApp(I.Spike1Game(model, io, lambda: True))
    got = _lines(h.stdout)
    _until(lambda: len(got) == 2)
    assert ["key:LEFT RAMP", "LEFT RAMP"] in json.loads(got[1].partition(" ")[2])["extra"]
    h.stdin.write(b"do left 1\ndo launch 1\ndo select 1\ndo drain 1\n")
    _until(lambda: len(io.cmds) == 3)
    assert io.closed[-1] == {left} and io.cmds == ["plunge", "svc select", "drain"]
    model.press_key("1")                            # the keyboard and the controller, both held
    assert io.closed[-1] == {left, addr(1, 2)}
    h.stdin.write(b"do lsling 1\n")
    _until(lambda: sling in io.closed[-1])
    io.coils[7] = 1
    _until(lambda: len(got) == 3)
    assert got[2].startswith("R sling")
    h.stdin.close()
    h.wait(1)
    assert io.closed[-1] == {addr(1, 2)}            # the controller's are let go, the key is still down
