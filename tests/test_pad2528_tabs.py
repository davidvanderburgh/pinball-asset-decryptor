"""PAD-2528: the Game controller card on every maker's Emulate tab - each one beside its own rig, one at a time."""
import collections
import importlib.util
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
_spec = importlib.util.spec_from_file_location("nodebus", os.path.join(ROOT, "tools", "spike1_emu", "nodebus.py"))
nodebus = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nodebus)
RIGS = [("ap", "ap"), ("bof", "bof"), ("dp", "dp"), ("spooky", "spooky"), ("cgc", "cgc"), ("pb", "pb"),
        ("pedretti", "pedretti"), ("pinball2000", "p2k")]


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


@pytest.mark.skipif(sys.platform != "win32", reason="the commands are wsl.exe's")
@pytest.mark.parametrize("mfr,rig", RIGS)
def test_the_helper_runs_beside_the_makers_own_rig(tmp_path, monkeypatch, mfr, rig):
    monkeypatch.setattr(GP, "Reader", Reader)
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
        self.info = SAM_INFO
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
        self.closed, self.cmds, self.coils, self.pad = [], [], [0] * 64, None

    def write_injected(self, slots, _seq):
        self.closed.append(set(slots))

    def append_ball_cmd(self, cmd):
        self.cmds.append(cmd)
        return True

    def read_state(self):
        return types.SimpleNamespace(coils=list(self.coils))

    def read_pad(self):
        return self.pad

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


def _frame(cmd, text):
    return bytes([cmd]) + bytes.fromhex(text) + b"\0"


def test_the_spike_1_wire_says_which_coils_kick_and_which_the_boards_fire(tmp_path):
    """Frames of Ghostbusters LE 1.17: the right flipper's rule, the trough, two flashers, the coin meter."""
    pad = nodebus.PadFeel(str(tmp_path / "s1pad.json"))
    read = lambda: json.loads((tmp_path / "s1pad.json").read_text())
    pad.frame(8, _frame(0x41, "00ff00001e00000000000000000000000000005800005f0000000000000000050000"))
    pad.frame(8, _frame(0x40, "01ff00000000000000"))
    pad.frame(8, _frame(0x40, "03ff0200ff02000000"))
    pad.frame(9, _frame(0x40, "04ff0000ff00000000"))
    pad.frame(1, _frame(0x40, "02ff0000ff00000000"))
    pad.flush()
    assert read() == {"rules": {str(addr(8, 0)): addr(8, 24)}, "kicks": [[1, addr(8, 1)]]}
    pad.frame(8, _frame(0x41, "00" + "00" * 33))        # the ball is over: the flippers go dead
    for _ in range(40):
        pad.frame(8, _frame(0x40, "01ff00000000000000"))
    pad.flush()
    assert read()["rules"] == {} and len(read()["kicks"]) == pad.KEEP and read()["kicks"][-1][0] == 41


def test_a_spike_1_flipper_is_felt_while_the_board_has_it_armed():
    io = S1IO()
    io.pad = {"rules": {}, "kicks": [[5, 70]]}
    model = SwitchModel(io, after=lambda ms, fn: None, on_change=lambda **k: None)
    game = I.Spike1Game(model, io, lambda: True)
    h = I.InApp(game, game)
    got = _lines(h.stdout)
    _until(lambda: len(got) == 2)
    time.sleep(0.1)
    h.stdin.write(b"do left 1\ndo left 0\n")
    _until(lambda: len(io.closed) >= 2)
    time.sleep(0.1)
    assert len(got) == 2                            # no ball: the flippers are dead, and the old kick is not told again
    io.pad = {"rules": {str(addr(1, 8)): addr(1, 0), str(addr(8, 9)): addr(8, 3)}, "kicks": [[5, 70], [6, 71]]}
    _until(lambda: len(got) == 3)
    assert got[2].startswith("R kick")
    h.stdin.write(b"do left 1\n")
    _until(lambda: len(got) == 4)
    assert got[3].startswith("R flipper")
    h.stdin.write(b"do lsling 1\n")
    _until(lambda: len(got) == 5)
    assert got[4].startswith("R sling")
    h.stdin.close()


# ---------------------------------------------------------------- Spike 3
def test_a_spike3_run_has_the_helper_on_its_own_slot(tmp_path, monkeypatch):
    monkeypatch.setattr(emulate_core, "_s3_argv", lambda *a: list(a))
    with web_app(tmp_path, "stern", monkeypatch) as w:
        svc = w.window.service("emulate")
        svc._s3_slot = 4
        assert svc._pad_cmd() == ["--pad", 4]
        svc._s3_slot = None
        assert "padjoy.sh" in " ".join(str(a) for a in svc._pad_cmd())


def test_a_spike3_slots_coils_are_under_the_titles_own_name(tmp_path, monkeypatch):
    sys.path.insert(0, os.path.join(ROOT, "tools", "spike2_emu"))
    import padjoy as J
    monkeypatch.setattr(J.s3ballask, "spike3_dir", lambda: str(tmp_path))
    monkeypatch.setenv("PAD_TABLES", str(tmp_path))
    monkeypatch.setenv("PAD_GAME", "game")
    for title, name in (("game", "switch_list.txt"), ("pokemon_le", "switch_list.txt"), ("pokemon_le", "device_xy.txt")):
        (tmp_path / title).mkdir(exist_ok=True)
        (tmp_path / title / name).write_text("")
    coils, switches = J.Tables(binds="none")._paths()
    assert (os.path.basename(os.path.dirname(coils)), os.path.basename(os.path.dirname(switches))) == ("pokemon_le", "game")


# ---------------------------------------------------------------- pinHeck
class Pipe:
    def __init__(self):
        self.said = []

    def write(self, data):
        self.said.append(data.decode().strip())

    def flush(self):
        pass


def test_a_pinheck_game_is_played_down_its_windows_pipe():
    proc, fired = types.SimpleNamespace(stdin=Pipe(), poll=lambda: None), collections.deque(["OLD"])
    h = I.InApp(I.PinheckGame(proc, fired), I.PinheckFeel)
    got = _lines(h.stdout)
    _until(lambda: len(got) == 2)
    missing = json.loads(got[1][8:])["missing"]
    assert {"lsling", "rsling", "pop"} <= set(missing) and not {"launch", "drain", "pause", "start", "left"} & set(missing)
    for ln in ("do start 1", "do start 0", "do launch 1", "do launch 0", "do pause 1", "do pause 0", "do left 1"):
        h.write(ln.encode() + b"\n")
    _until(lambda: "pad sw lflip 1" in proc.stdin.said)
    fired.extend(["LFLIP HIGH", "LFLIP LOW", "BTTM POP", "BALL STOP"])
    _until(lambda: len(got) == 4)
    assert [ln.split()[1] for ln in got[2:]] == ["flipper", "pop"]
    h.close()
    h.wait(3)
    said = proc.stdin.said                  # a release may come late: every press is held long enough to be seen
    assert said[0] == "pad watch" and said[-1] == "pad sw lflip 0"
    assert sorted(said) == sorted(["pad watch", "pad sw start 1", "pad sw start 0", "pad launch", "pad pause",
                                   "pad sw lflip 1", "pad sw lflip 0"])


def test_the_pinheck_window_does_what_the_controller_says():
    window = pytest.importorskip("tools.pinheck_emu.window")
    did = []
    m = types.SimpleNamespace(game={"launch": 2}, paused=False, hits=collections.deque(), drain=lambda: did.append("drain"),
                              press=lambda s: did.append(("press", s)), release=lambda s: did.append(("release", s)),
                              tap=lambda s, ms: did.append(("tap", s)), plunge=lambda: did.append("plunge"))
    app = types.SimpleNamespace(machine=m, telling=True)
    for ln in ("pad sw start 1\n", "pad sw start 0\n", "pad launch\n", "pad drain\n", "pad pause\n", "\n", "x\n", "pad\n"):
        window.pad_line(app, ln)
    m.game = {"launch": None}               # Domino's: a hand plunger
    window.pad_line(app, "pad launch\n")
    assert did == [("press", "start"), ("release", "start"), ("tap", "launch"), "drain", "plunge"] and m.paused


def test_every_makers_emulate_help_tells_about_the_controller():
    from pinball_decryptor.webui.help_content import HELP_CONTENT
    for tab, sections in HELP_CONTENT.items():
        if tab == "Emulate" or tab.startswith("Emulate "):
            told = [body for title, body in sections if title == "Play with a game controller"]
            assert len(told) == 1, tab
            assert ("**Rumble**" in told[0][0]) == (tab != "Emulate DP")
