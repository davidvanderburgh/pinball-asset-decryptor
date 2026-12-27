"""PAD-2528: the controller helper for every rig that answers a ctl.sh (tools/ap_emu/padstream.py)."""
import io
import json
import os
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "ap_emu"))
import padstream as P                                                       # noqa: E402


def sw(n, name, label="", group="Playfield"):
    return {"n": n, "name": name, "label": label or name, "group": group}


def key(code, *ns):
    return {"codes": [code], "ns": list(ns), "label": code}


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def tables(rig, table):
    t = P.Tables(rig)
    t.use(table)
    return t


# ------------------------------------------------------------- which switch
def test_the_windows_keys_say_which_switch_is_which():
    m, _extra, hits = P.roles({"keymap": [key("Digit1", 3), key("Digit5", 9), key("ArrowLeft", 1, 11),
                                          key("ArrowRight", 2), key("Space", 7)],
                               "switches": [sw(n, "cab%d" % n, group="Cabinet") for n in (1, 2, 3, 7, 9, 11)]
                               + [sw(20, "leftSlingshotLeaf"), sw(21, "rightSling"), sw(30, "topPop"),
                                            sw(31, "ballPopper")]})
    assert m["start"] == [3] and m["coin"] == [9] and m["left"] == [1, 11] and m["upleft"] == [11]
    assert m["action"] == [7]                                   # Space alone: the launch button
    assert (m["lsling"], m["rsling"], m["pop"]) == ([20], [21], [30])
    assert hits == {"sling": {20, 21}, "pop": {30}}             # and a popper is no pop bumper


def test_a_table_without_keys_goes_by_name():
    m, _e, _h = P.roles({"switches": [sw(1, "Start Button"), sw(2, "Left Flipper"), sw(3, "Right Flipper"),
                                      sw(4, "Upper Right Flipper"), sw(5, "Coin Slot 1"), sw(6, "Launch Button")]})
    assert m["start"] == [1] and m["left"] == [2] and m["right"] == [3, 4] and m["upright"] == [4]
    assert m["coin"] == [5] and m["button"] == [6] and m["action"] == [6]


def test_pulp_fictions_kickers_are_its_slingshots():
    m, _e, _h = P.roles({"switches": [sw(1, "LEFT KICKER"), sw(2, "RIGHT KICKER")]})
    assert m["lsling"] == [1] and m["rsling"] == [2]


def test_a_barrels_of_fun_profile():
    path = os.path.join(ROOT, "tools", "bof_emu", "profiles", "dune.json")
    with open(path, encoding="utf-8") as f:
        t = tables("bof", P.profile_table(json.load(f)))
    assert 8 in t.map["left"] and t.map["lsling"] == [59] and t.map["rsling"] == [101]
    assert "pause" in t.describe()["missing"]


def test_what_a_rig_cannot_do_is_said():
    t = tables("dp", {"switches": [sw(1, "Start Button")]})
    assert {"drain", "launch", "pause", "left"} <= set(t.describe()["missing"])


# ------------------------------------------------------------- the presses
def test_a_quick_press_is_held_long_enough_to_be_seen():
    c, sent = Clock(), []
    h = P.Hold(sent.append, c)
    h.handle(("sw", 5, 1))
    c.t += 0.01
    h.handle(("sw", 5, 0))
    assert sent == ["sw 5 1"]
    c.t += P.MIN_HOLD_S
    h.tick()
    assert sent == ["sw 5 1", "sw 5 0"]


def test_a_second_press_inside_the_first_is_still_two():
    c, sent = Clock(), []
    h = P.Hold(sent.append, c)
    for level in (1, 0, 1):
        h.handle(("sw", 5, level))
    assert sent == ["sw 5 1", "sw 5 0", "sw 5 1"]
    c.t += 1
    h.tick()
    assert len(sent) == 3                                       # still held
    h.release()
    assert sent[-1] == "sw 5 0" and not h.down


# ------------------------------------------------------------- the rumble
def feel(rig, table, *states):
    c = Clock()
    f = P.Feel(rig, tables(rig, table), c)
    out = []
    for s in states:
        c.t += 0.5
        out.append([ln.split()[1] if ln.startswith("R ") else ln for ln in f.look(s)])
    return out


def test_named_coils_are_felt_and_lamps_and_holds_are_not():
    before = {"switches": {}, "coils": {"fires": {"leftSling": 1, "flipperLwLHold": 1, "Gi": 4, "topPop": 2}}}
    after = {"switches": {}, "coils": {"fires": {"leftSling": 2, "flipperLwLHold": 2, "Gi": 9, "topPop": 3}}}
    assert feel("ap", {}, before, after, after) == [[], ["sling", "pop"], []]


def test_a_paused_game_is_still():
    a = {"switches": {}, "coils": {"fires": {"leftSling": 1}}}
    b = {"switches": {}, "paused": True, "coils": {"fires": {"leftSling": 2}}}
    assert feel("ap", {}, a, b) == [[], []]


def test_a_rule_is_felt_only_while_it_is_armed():
    t = {"switches": [], "coils": {"19": "SLING_LEFT"}}
    s = {"switches": {}, "driver_log": []}
    hit = {"switches": {"59": 1}, "driver_log": []}
    assert feel("bof", t, s, dict(hit, armed={"13": 59})) == [[], ["sling"]]
    assert feel("bof", t, s, dict(hit, armed={})) == [[], []]


def test_fast_pulses_are_hits_and_a_flashing_lamp_is_not():
    t = {"switches": [], "coils": {"19": "SLING_LEFT", "3": "START"}}
    s = {"switches": {}, "driver_log": [[1.0, "3,02"]]}
    assert feel("bof", t, s, {"switches": {}, "driver_log": [[1.0, "3,02"], [2.0, "3,03"], [2.1, "13,01"]]}
                ) == [[], ["sling"]]


def test_a_wpc_game_names_its_coils_except_the_flippers():
    a = {"switches": {}, "coils": {"fires": {"Left Slingshot": 1, "coil 29": 1, "coil 22": 1}}}
    b = {"switches": {}, "coils": {"fires": {"Left Slingshot": 2, "coil 29": 2, "coil 22": 2}}}
    assert sorted(feel("cgc", {}, a, b)[1]) == ["flipper", "sling"]


def test_pulp_fictions_numbered_coils_are_felt():
    t = {"switches": [sw(16, "LEFT KICKER"), sw(18, "RIGHT KICKER")]}
    a = {"switches": {}, "coils": {"fires": {"coil 0": 1, "coil 11": 1}}}
    hit = {"switches": {"16": 1}, "coils": {"fires": {"coil 0": 2, "coil 11": 1}}}
    trough = {"switches": {}, "coils": {"fires": {"coil 0": 2, "coil 11": 2}}}
    flip = {"switches": {}, "coils": {"fires": {"coil 0": 2, "coil 11": 2, "coil 17": 1}}}
    assert feel("cgcpf", t, a, hit, trough, flip) == [[], ["sling"], ["kick"], ["flipper"]]


def test_the_shaker_runs_as_long_as_it_is_on():
    a = {"switches": {}, "coils": {"fires": {}, "on": []}}
    b = {"switches": {}, "coils": {"fires": {}, "on": ["shakerMotor"]}}
    got = feel("ap", {}, a, b, b, a)
    assert got[0] == [] and got[1] == ["S %.2f" % P.SHAKE] and got[2] == [] and got[3] == ["S 0.00"]


# ------------------------------------------------------- the board's side
@pytest.fixture
def board():
    sys.path.insert(0, os.path.join(ROOT, "tools", "bof_emu"))
    try:
        import bofhw
    except ImportError as e:                # its serial ports are Linux's
        pytest.skip(str(e))
    cls = next(v for v in vars(bofhw).values() if isinstance(v, type) and hasattr(v, "arm"))
    hw = object.__new__(cls)
    hw.armed, hw.rule_switch = {}, {}
    return hw


def test_the_board_arms_and_disarms_its_rules(board):
    board.arm("13,81,3B,10,0A".split(","))
    assert board.armed == {}                                    # bit 7: waits for the game's word
    board.arm(["13", "0"], told=True)
    assert board.armed == {"13": 59}
    board.arm(["13", "01"], told=True)
    assert board.armed == {"13": 59}                            # a pulse leaves the rule alone
    board.arm(["13", "02"], told=True)
    assert board.armed == {}
    board.arm("10,41,38,10".split(","))
    assert board.armed == {"10": 56}


def test_american_pinballs_pause_is_seen_by_every_window(tmp_path, monkeypatch):
    if not os.path.isdir("/proc/self"):         # apctl runs in Linux (on a Mac in the box) and reads /proc
        pytest.skip("signals and /proc")
    import subprocess
    import apctl
    monkeypatch.setattr(apctl, "ROOT", str(tmp_path))
    (tmp_path / "rig3").mkdir()
    game = subprocess.Popen(["sleep", "30"])
    try:
        mine, other = apctl.Ctl("3"), apctl.Ctl("3")
        monkeypatch.setattr(mine, "slot_pids", lambda: [game.pid])
        assert mine.pause(True)
        for _ in range(100):
            if other.frozen():
                break
            time.sleep(0.02)
        st = other.run(["state"])
        assert st["paused"] is True and st["up"] is True
        mine.pause(False)
        assert other.run(["state"])["paused"] is False
    finally:
        game.kill()
        game.wait()


# ------------------------------------------------------- the whole helper
class FakeStream:
    made = []

    def __init__(self, rig, on_reply):
        self.on_reply, self.gone, self.lines = on_reply, False, []
        FakeStream.made.append(self)

    def ask(self, line):
        self.lines.append(line)
        if line == "state":
            self.on_reply(line, {"up": True, "switches": {}, "coils": {"fires": {}}})

    def close(self):
        self.gone = True


@pytest.mark.skipif(sys.platform == "win32", reason="the helper runs on Linux: it selects on its pipe")
def test_do_lines_reach_the_rig_and_hanging_up_lets_go(tmp_path, monkeypatch):
    import threading
    import time
    rigdir = tmp_path / "rig0"
    rigdir.mkdir()
    (rigdir / "switches.json").write_text(json.dumps(
        {"keymap": [key("Digit1", 3), key("ArrowLeft", 1)], "switches": [sw(1, "l"), sw(3, "s")]}))
    monkeypatch.setenv("AP_ROOT", str(tmp_path))
    monkeypatch.setenv("PAD_SLOT", "0")
    FakeStream.made = []
    r, w = os.pipe()
    out = io.StringIO()
    t = threading.Thread(target=P.main, args=(["ap"], os.fdopen(r), out, FakeStream))
    t.start()
    end = time.monotonic() + 10
    while "ACTIONS" not in out.getvalue() and time.monotonic() < end:
        time.sleep(0.02)
    os.write(w, b"do left 1\ndo launch 1\ndo launch 0\ndo pause 1\n")
    while "pause 1" not in FakeStream.made[-1].lines and time.monotonic() < end:
        time.sleep(0.02)
    os.close(w)
    t.join(10)
    assert not t.is_alive()
    assert FakeStream.made[-1].lines == ["sw 1 1", "plunge", "pause 1", "sw 1 0"]
    assert out.getvalue().startswith("HELLO padstream ap\nACTIONS ")
