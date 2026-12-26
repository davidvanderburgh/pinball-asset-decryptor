"""PAD-2464: a game controller plays the emulator.

The shared reader (core/gamepad.py) on fake Windows libraries, the Spike 2 helper's own logic
(tools/spike2_emu/padjoy.py) on fake blocks, and the Emulate tab's card in the in-process harness.
Nothing here opens a real controller or a rig.
"""
import os
import struct
import sys
import threading
import time
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(ROOT, "tools", "spike2_emu")
if RIG not in sys.path:
    sys.path.insert(0, RIG)

from pinball_decryptor.core import gamepad as GP   # noqa: E402
from tests.webui_harness import web_app            # noqa: E402


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


class FakePad:
    """A backend whose held controls the test sets."""
    name, rumbles = "Test pad", True

    def __init__(self):
        self.held, self.shaken, self.there = set(), [], True

    def open(self):
        return self.there

    def read(self):
        return set(self.held) if self.there else None

    def rumble(self, low, high):
        self.shaken.append((low, high))

    def close(self):
        pass


# ---------------------------------------------------------------- readers
def _obj(ref):
    return ref._obj


def test_xinput_reads_buttons_triggers_and_rumbles():
    now = {"slot": 2, "buttons": 0x1000 | 0x0004, "lt": 255, "rt": 0}
    sent = []

    class Dll:
        def XInputGetState(self, slot, ref):
            if slot.value != now["slot"]:
                return 1167
            g = _obj(ref).Gamepad
            g.wButtons, g.bLeftTrigger, g.bRightTrigger = now["buttons"], now["lt"], now["rt"]
            return 0

        def XInputSetState(self, slot, ref):
            sent.append((slot.value, _obj(ref).low, _obj(ref).high))
    x = GP.XInput(Dll())
    assert x.open() and x.slot == 2 and x.rumbles
    assert x.read() == {"a", "left", "lt"}
    now.update(buttons=0, lt=80)                # 0.31: between the two marks, still held
    assert x.read() == {"lt"}
    now.update(lt=50)
    assert x.read() == set()
    now.update(lt=80)                           # ...and not pressed again from there
    assert x.read() == set()
    x.rumble(1.0, 0.5)
    assert sent == [(2, 65535, 32767)]
    now["slot"] = 0                             # unplugged from where it was
    assert x.read() is None


def _winmm(mid, buttons=0, pov=65535, count=12):
    class Dll:
        def joyGetNumDevs(self):
            return 16

        def joyGetPosEx(self, i, ref):
            if i.value != 1:
                return 167
            _obj(ref).dwButtons, _obj(ref).dwPOV = buttons, pov
            return 0

        def joyGetDevCapsW(self, i, ref, size):
            _obj(ref).wMid, _obj(ref).wNumButtons = mid, count
            return 0
    return GP.WinMM(Dll())


@pytest.mark.parametrize("mid,name,first", [
    (GP.SONY, "PlayStation controller", "x"), (GP.NINTENDO, "Switch controller", "a"), (0x1234, "Game controller", "x")])
def test_other_pads_on_windows(mid, name, first):
    w = _winmm(mid, buttons=0b11000001, pov=4500)
    assert w.open() and w.name == name and not w.rumbles
    assert w.read() == {first, "lt", "rt", "up", "right"}


def test_pads_the_fallback_leaves_alone():
    assert not _winmm(GP.MICROSOFT).open()      # XInput's
    assert not _winmm(0x1234, count=3).open()   # a pedal set


def test_offered_on_spike_2_and_never_on_a_mac(monkeypatch):
    s2 = types.SimpleNamespace(key="stern", _era="spike2")
    monkeypatch.setattr(sys, "platform", "win32")
    assert GP.offered(s2)
    assert GP.offered(types.SimpleNamespace(key="jjp"))
    for other in (types.SimpleNamespace(key="stern", _era="sold"), types.SimpleNamespace(key="williams"), None):
        assert not GP.offered(other)
    monkeypatch.setattr(sys, "platform", "darwin")
    assert GP.supports(s2) and not GP.offered(s2)


# ---------------------------------------------------------------- the loop
def _reader(pad):
    edges, pads, clock = [], [], Clock()
    r = GP.Reader(lambda c, v: edges.append((c, v)), lambda n, ok: pads.append(n), found=[pad], clock=clock)
    return r, edges, pads, clock


def test_edges_and_an_unplugged_pad_lets_go():
    pad = FakePad()
    r, edges, pads, _c = _reader(pad)
    pad.held = {"lt"}
    assert r.step() == GP.POLL_S
    pad.held = {"rt", "lt"}
    r.step()
    assert edges == [("lt", 1), ("rt", 1)] and pads == ["Test pad"]
    pad.there = False
    assert r.step() == GP.PROBE_S
    assert edges[2:] == [("lt", 0), ("rt", 0)] and pads == ["Test pad", ""]
    pad.there, pad.held = True, set()
    r.step()
    assert pads[-1] == "Test pad"


def test_rumble_mixes_ends_and_is_said_again():
    pad = FakePad()
    r, _e, _p, clock = _reader(pad)
    r.step()
    r.mix.pulse(0.9, 0.5, 120)
    r.mix.hold(0.3, 0.6)
    r.step()
    assert pad.shaken == [(0.9, 0.6)]
    clock.t += 0.2
    r.step()
    assert pad.shaken[-1] == (0.3, 0.6)
    n = len(pad.shaken)
    r.step()
    assert len(pad.shaken) == n                 # nothing new, nothing sent
    clock.t += 1.1
    r.step()
    assert len(pad.shaken) == n + 1             # a pad stops by itself: said again
    r.mix.clear()
    r.step()
    assert pad.shaken[-1] == (0.0, 0.0)


def test_a_stopped_reader_lets_go_and_stops_the_motors():
    pad = FakePad()
    pad.held = {"a"}
    down, edges = threading.Event(), []

    def edge(c, v):
        edges.append((c, v))
        down.set()
    r = GP.Reader(edge, found=[pad])
    r.start()
    assert down.wait(5)
    r.mix.hold(1.0, 1.0)
    end = time.time() + 5
    while not pad.shaken and time.time() < end:
        time.sleep(0.005)
    r.stop()
    assert edges[-1] == ("a", 0) and pad.shaken[-1] == (0.0, 0.0)


def test_two_controls_on_one_action_hold_it_together():
    m = GP.Mapper({"lt": "left", "lb": "left", "b": ""})
    assert m.edge("lt", 1) == [("left", 1)]
    assert m.edge("lb", 1) == []
    assert m.edge("lt", 0) == []
    assert m.edge("lb", 0) == [("left", 0)]
    assert m.edge("b", 1) == [] and m.edge("b", 0) == []
    m.edge("lt", 1)
    assert m.rebind({"lt": "right"}) == [("left", 0)]
    assert m.edge("lt", 0) == []                # the old press is over
    assert m.edge("lt", 1) == [("right", 1)]


def test_saved_buttons_are_cleaned():
    assert GP.clean({"a": "tilt", "zz": "x", "b": 3}, {"a": "launch", "b": ""}) == {"a": "tilt", "b": ""}
    assert GP.clean(None, {"a": "launch"}) == {"a": "launch"}


# ---------------------------------------------------------------- the helper
BINDS = [
    {"keys": ["Left"], "label": "Left flipper", "ids": [10]}, {"keys": ["Up"], "label": "Upper left", "ids": [12]},
    {"keys": ["Right"], "label": "Right flipper", "ids": [11]}, {"keys": ["1"], "label": "Start", "ids": [1]},
    {"keys": ["A"], "label": "Left slingshot", "ids": [20]}, {"keys": ["G"], "label": "Left ramp", "ids": [30]},
    {"keys": ["H"], "label": "Coin door", "ids": [31], "toggle": True},
    {"keys": ["J"], "label": "Not here", "ids": [], "na": True},
]


@pytest.fixture
def joy():
    import padjoy
    return padjoy


def _tables(joy, rows=BINDS):
    t = joy.Tables("none", "none")
    t.rows = [dict({"toggle": False, "na": False, "cabinet": False}, **r) for r in rows]
    return t


class Hold:
    def __init__(self):
        self.got = []

    def handle(self, e):
        self.got.append(e)


def test_actions_become_this_titles_switches(joy):
    h = Hold()
    p = joy.Presses(h, _tables(joy))
    p.do("left", 1)
    assert h.got == [("sw", 10, 1), ("sw", 12, 1), ("cab", "left", 1)]
    p.do("upleft", 1)                           # held by both now
    del h.got[:]
    p.do("left", 0)
    assert h.got == [("sw", 10, 0), ("cab", "left", 0)]
    p.do("upleft", 0)
    assert h.got[-1] == ("sw", 12, 0)
    del h.got[:]
    p.do("key:Left ramp", 1)
    p.do("key:Coin door", 1)                    # a toggle is no shot
    assert h.got == [("sw", 30, 1)]


def test_the_list_says_what_the_title_has(joy):
    d = _tables(joy).describe()
    assert d["extra"] == [["key:Left ramp", "Left ramp"]]
    assert "upright" in d["missing"] and "lsling" not in d["missing"] and "left" not in d["missing"]
    assert _tables(joy, []).describe()["missing"] == []     # no key list yet: nothing is known to be missing


def test_lines(joy):
    assert joy.parse("do key:Left ramp 1\n") == ("key:Left ramp", 1)
    assert joy.parse("do left 0") == ("left", 0)
    assert joy.parse("do left") is None and joy.parse("nothing") is None


@pytest.mark.parametrize("name,kind", [
    ("LEFT SLINGSHOT", "sling"), ("LEFT FLIPPER", "flipper"), ("TOP POP BUMPER", "pop"), ("TROUGH EJECT", "kick"),
    ("SHAKER MOTOR", None), ("BUILDING MAGNET", None), ("COIN METER", None), ("LEFT RAMP GATE", None), ("?", None)])
def test_what_a_coil_feels_like(joy, name, kind):
    assert joy.kind_of(name) == kind


def _led(joy):
    import coilmap
    import padlink
    led = bytearray(coilmap.STEP_READ)
    led[0:4] = padlink.LED_MAGIC
    struct.pack_into("<I", led, 4, 8)
    return led


def test_a_slingshot_shakes_by_the_boards_own_rule(joy):
    import coilmap
    t, clock = _tables(joy), Clock()
    t.coils, t.sw = [(8, 3, "sling"), (9, 1, "kick")], {(8, 5): 20}
    led, mrg = _led(joy), bytearray(256)
    f = joy.Feel(t, clock)
    o = 8 * coilmap.COIL_N + 3
    led[coilmap.RULE_IN_OFF + o] = 0x40 | 5
    f.look(bytes(mrg), bytes(led))
    mrg[20] = 1
    assert f.look(bytes(mrg), bytes(led)) == []             # the rule is off: attract
    mrg[20] = 0
    led[coilmap.RULE_PWR_OFF + o] = 255
    f.look(bytes(mrg), bytes(led))
    clock.t += 1
    mrg[20] = 1
    assert [x.split()[:2] for x in f.look(bytes(mrg), bytes(led))] == [["R", "sling"]]
    clock.t += 0.02
    led[coilmap.COIL_OFF + o] += 1                          # the same hit, now on the counter
    assert f.look(bytes(mrg), bytes(led)) == []
    k = coilmap.COIL_OFF + 9 * coilmap.COIL_N + 1
    led[k] = 1
    assert [x.split()[1] for x in f.look(bytes(mrg), bytes(led))] == ["kick"]
    clock.t += 0.1
    led[k] = 2                                              # held by firing it again and again
    assert f.look(bytes(mrg), bytes(led)) == []


def test_the_shaker_follows_its_drive(joy):
    clock = Clock()
    s = joy.Shaker(clock)
    d = {"until": 5, "pulse_ms": 100, "hold_ms": 200, "pulse_pwr": 255, "hold_pwr": 51}
    assert s.level(d) == 0.0                                # old news when we come in
    d = dict(d, until=9)
    assert s.level(d) == 1.0
    clock.t += 0.15
    assert s.level(d) == pytest.approx(0.2)
    clock.t += 0.2
    assert s.level(d) == 0.0


def test_a_mashed_launch_is_not_queued_forever(joy):
    go, ran, said = threading.Event(), [], []

    def run(verb):
        ran.append(verb)
        go.wait(5)
        return "ok\nmore"
    b = joy.Balls(said.append, run)
    for _ in range(20):
        b.ask("plunge")
    go.set()
    time.sleep(0.2)
    assert 1 <= len(ran) <= 3 and set(said) == {"SAY ok"}


# ---------------------------------------------------------------- the card
class Helper:
    """padjoy.sh as the app sees it: two pipes."""

    def __init__(self):
        r, w = os.pipe()
        self.stdout, self.tell = os.fdopen(r, "rb", 0), os.fdopen(w, "wb", 0)
        self.sent, self.closed = [], False
        me = self

        class In:
            def write(self, b):
                me.sent.append(b.decode())

            def close(self):
                if not me.closed:
                    me.closed = True
                    me.tell.close()
        self.stdin = In()

    def say(self, text):
        self.tell.write((text + "\n").encode())

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


def _wait(w, cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if w.run(cond):
            return
        time.sleep(0.01)
    raise AssertionError("condition never came true")


@pytest.fixture
def card(tmp_path, monkeypatch):
    from pinball_decryptor.webui import emulate_rig
    monkeypatch.setattr(emulate_rig, "rig_available", lambda: True)
    monkeypatch.setattr(sys, "platform", sys.platform if sys.platform != "darwin" else "linux")
    pad, made = FakePad(), []
    monkeypatch.setattr(GP, "backends", lambda: [pad])
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        svc = w.window.service("emulate")

        def popen(cmd, **kw):
            made.append((cmd, Helper()))
            return made[-1][1]
        monkeypatch.setattr(svc, "_popen", popen)
        monkeypatch.setattr(svc, "_pad_quiet", lambda: False)
        yield types.SimpleNamespace(w=w, svc=svc, pad=pad, made=made, s=lambda: svc.ctx.store.get("emulate", "pad"))
        w.run(svc._pad_stop)


def _up(c, up=True):
    def go():
        c.svc._last_up = up
        c.svc._pad_sync()
    c.w.run(go)


def _row(c, control):
    return next(r for r in c.s()["rows"] if r["id"] == control)


def test_card_plays_and_rumbles(card):
    c = card
    _up(c)
    _wait(c.w, lambda: c.made)
    h = c.made[0][1]
    assert any("padjoy.sh" in str(a) for a in c.made[0][0])
    h.say("HELLO padjoy 1")
    h.say('ACTIONS {"extra": [["key:Left ramp", "Left ramp"]], "missing": ["upright"]}')
    _wait(c.w, lambda: any(o["value"] == "key:Left ramp" for o in c.s()["options"]))
    assert c.s()["live"] and c.s()["name"] == "Test pad"
    assert any(o["label"] == "Upper right flipper only (not on this game)" for o in c.s()["options"])
    c.pad.held = {"lt"}
    _wait(c.w, lambda: _row(c, "lt")["held"])
    assert h.sent == ["do left 1\n"]
    c.pad.held = set()
    _wait(c.w, lambda: not _row(c, "lt")["held"])
    assert h.sent[-1] == "do left 0\n"
    h.say("R sling 0.90 0.50 120")
    _wait(c.w, lambda: (0.9, 0.5) in c.pad.shaken)
    h.say("S 0.10")
    _wait(c.w, lambda: any(0.29 < x[0] < 0.31 for x in c.pad.shaken))
    c.w.call("emulate.pad_rumble", False)
    _wait(c.w, lambda: c.pad.shaken[-1] == (0.0, 0.0))
    n = len(c.pad.shaken)
    h.say("R sling 0.90 0.50 120")
    time.sleep(0.1)
    assert len(c.pad.shaken) == n


def test_card_changes_and_keeps_buttons(card):
    c = card
    _up(c)
    _wait(c.w, lambda: c.made)
    h = c.made[0][1]
    h.say("HELLO padjoy 1")
    _wait(c.w, lambda: c.s()["live"])
    c.pad.held = {"a"}
    _wait(c.w, lambda: h.sent == ["do launch 1\n"])
    assert c.w.call("emulate.pad_bind", "a", "left")
    assert h.sent[-1] == "do launch 0\n"                   # what it held is let go
    assert _row(c, "a")["action"] == "left" and c.s()["changed"]
    assert c.svc._pref("gamepad_map", dict)["a"] == "left"
    assert not c.w.call("emulate.pad_bind", "a", "no such thing")
    c.w.call("emulate.pad_reset")
    assert _row(c, "a")["action"] == "launch" and not c.s()["changed"]


def test_card_off_and_no_controller(card):
    c = card
    c.pad.there = False
    _up(c)
    time.sleep(0.1)
    assert c.made == [] and c.s()["name"] == ""            # no controller: nothing runs beside the game
    c.w.call("emulate.pad_enable", False)
    assert c.svc._pad_reader is None and not c.s()["on"]
    c.pad.there = True
    c.w.call("emulate.pad_enable", True)
    _wait(c.w, lambda: c.made)
    c.w.call("emulate.pad_enable", False)
    assert c.made[0][1].closed and c.svc._pad_proc is None


def test_helper_that_ends_is_started_again(card, monkeypatch):
    from pinball_decryptor.webui import gamepad_card
    monkeypatch.setattr(gamepad_card, "AGAIN_MS", 20)
    c = card
    _up(c)
    _wait(c.w, lambda: c.made)
    c.made[0][1].stdin.close()
    _wait(c.w, lambda: len(c.made) == 2)
    _up(c, False)
    assert c.made[1][1].closed
    time.sleep(0.1)
    assert len(c.made) == 2


@pytest.mark.parametrize("mfr,era", [("jjp", None), ("bof", None)])
def test_only_the_tab_on_screen_has_a_card(tmp_path, mfr, era):
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        assert not w.window.ctx.store.get("emulate", "pad")


def test_defaults_name_real_controls_and_actions():
    from pinball_decryptor.webui import gamepad_card as C
    import padjoy
    known = {a for a, _t in C.ACTIONS}
    assert set(C.DEFAULTS) == set(GP.NAMES) and set(C.DEFAULTS.values()) - {""} <= known
    assert known == set(padjoy.HOLDS) | set(padjoy.BALL) | {"pause"}


def test_the_helper_waits_out_a_long_card_copy_and_ends_when_the_app_hangs_up(monkeypatch, tmp_path):
    """A first start copies the card for minutes before the game has switches: no giving up, no alarm in the log."""
    import padjoy

    class Never:
        def __init__(self, *_a): pass
        def open(self): return False
        def close(self): pass

    class Looks:
        eof, n = False, 0

        def get(self, _s):
            self.n += 1
            self.eof = self.n > 5000            # far past any old limit: only the app ends the wait
            return []
    monkeypatch.setattr(padjoy.padlink, "Block", Never)
    looks = Looks()
    assert padjoy.open_blocks(looks) is None and looks.n == 5001


def test_a_pad_that_comes_back_plays_at_once(card):
    """Unplugged with a flipper held: the flipper is let go, and the helper stays for the pad's return."""
    c = card
    _up(c)
    _wait(c.w, lambda: c.made)
    h = c.made[0][1]
    h.say("HELLO padjoy 1")
    _wait(c.w, lambda: c.s()["live"])
    c.pad.held = {"lt"}
    _wait(c.w, lambda: h.sent == ["do left 1\n"])
    c.pad.there = False
    _wait(c.w, lambda: c.s()["name"] == "")
    assert h.sent == ["do left 1\n", "do left 0\n"] and not h.closed
    c.pad.held = set()
    c.pad.there = True
    _wait(c.w, lambda: c.s()["name"])
    c.pad.held = {"rt"}
    _wait(c.w, lambda: h.sent[-1] == "do right 1\n")
    assert len(c.made) == 1
    _up(c, False)
    assert h.closed
