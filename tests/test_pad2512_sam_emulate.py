"""PAD-2512: the Emulate tab on Stern SAM - the switch table, the ball model, the player and the tab."""

import array
import base64
import io
import json
import struct
import sys
import types

import pytest

from pinball_decryptor.plugins.pinmame_classic import sam_play as P
from pinball_decryptor.plugins.pinmame_classic import sam_switches as S
from pinball_decryptor.webui import emulate_sam_core as C
from tests.webui_harness import web_app


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


# -- the switch names in a game's code -------------------------------------
def rom(names, junk=2):
    """A made-up game: *names* (number -> name) in a table like a SAM game's."""
    data, where = bytearray(b"\0" * 64), {}
    texts = ["OTHER %d" % i for i in range(junk)] + [names.get(n, "NOT USED") for n in range(1, 65)]
    for t in dict.fromkeys(texts):
        where[t] = len(data) + S.BASE
        data += t.encode() + b"\0"
    data += b"\0" * (-len(data) % 4 + 8)
    for t in texts:
        data += struct.pack("<6I", *([where[t]] * 5), 0)
    return bytes(data) + b"\0" * 64


def test_the_switch_table_is_read_from_the_code():
    names = {16: "START BUTTON", 17: "TROUGH #6 (L)", 18: "TROUGH #5", 19: "TROUGH #4", 20: "TROUGH #3",
             21: "TROUGH #2", 22: "TROUGH #1 (R)", 24: "TROUGH JAM", 47: "SHOOTER LANE"}
    m = S.read(rom(names))
    assert m.read and m.trough == (22, 21, 20, 19, 18, 17) and m.lane == 47
    assert m.names[16] == "START BUTTON" and m.names[64] == "NOT USED"


def test_a_file_without_a_table_gets_the_usual_places():
    m = S.read(b"\0" * 5000)
    assert (m.read, m.trough, m.lane) == (False, (21, 20, 19, 18), 23)


# -- where the balls are ---------------------------------------------------
def balls(**k):
    closed, now = set(), Clock()
    b = P.Balls((21, 20, 19, 18), 23, lambda n, on: (closed.add if on else closed.discard)(n), now, **k)
    b.fill()
    return b, closed, now


def test_a_ball_goes_from_the_trough_to_the_lane_into_play_and_back():
    b, closed, now = balls()
    assert closed == {18, 19, 20, 21}
    assert b.kick() and closed == {19, 20, 21}
    assert not b.kick()                         # still on its way
    now.t += 0.3
    b.tick()
    assert closed == {19, 20, 21, 23} and not b.kick()
    assert b.launch() and closed == {19, 20, 21} and not b.launch()
    assert b.as_dict() == {"home": 3, "lane": False, "play": 1}
    assert b.drain() and closed == {18, 19, 20, 21} and not b.drain()


def test_balls_behind_a_full_trough_roll_up():
    b, closed, now = balls(behind=1)
    b.kick()
    assert closed == {18, 19, 20, 21} and b.as_dict()["home"] == 4
    now.t += 1
    b.tick()
    b.launch()
    b.kick()
    assert closed == {19, 20, 21}
    b.in_play = 2
    assert b.drain() and b.drain() and b.as_dict()["home"] == 5 and closed == {18, 19, 20, 21}


def test_a_short_press_is_held_long_enough():
    now, seen = Clock(), []
    h = P.Held(lambda what, on: seen.append((what, on)), now)
    h.press("a")
    h.release("a")
    h.tick()
    assert seen == [("a", 1)]
    now.t += P.MIN_HOLD
    h.tick()
    assert seen == [("a", 1), ("a", 0)]
    h.press("a")
    h.release("a")
    h.press("a")                                # pressed again before it was let go
    now.t += 5
    h.tick()
    assert seen[2:] == [("a", 1)]


# -- the running game, on a stand-in for PinMAME ---------------------------
class Lib:
    def __init__(self):
        self.closed, self.on = {}, set()

    def PinmameSetSwitch(self, n, v):
        self.closed[n] = v

    def PinmameGetSwitch(self, n):
        return self.closed.get(n, 0)

    def PinmameGetSolenoid(self, n):
        return 255 if n in self.on else 0


def game(names=None):
    now, sent, lib = Clock(), [], Lib()
    g = P.Game(lib, S.SwitchMap(names or {16: "START BUTTON"}), sent.append, P.Sound(muted=True), now)
    g.balls.fill()

    def go(seconds, step=0.05):
        for _ in range(round(seconds / step)):
            now.t += step
            g.step()
    return g, lib, sent, go


def presses(g, go, seconds):
    """How often Start goes down in *seconds*."""
    n = was = 0
    for _ in range(round(seconds / 0.05)):
        go(0.05)
        on = P.KEYS["start"] in g.keys
        n += on and not was
        was = on
    return n


def test_an_early_start_is_pressed_again_until_a_ball_is_kicked():
    g, _lib, sent, go = game()
    for down in (True, False):
        g.command({"do": "key", "key": "start", "down": down})
    assert P.KEYS["start"] in g.keys
    assert presses(g, go, 3) == 1 and presses(g, go, 9) >= 2
    assert [s for s in sent if s["t"] == "state"][-1]["waiting"]
    while g._now() - g._start_at > 0.5:
        go(0.05)
    g.coils.append(P.COIL_KICKER)               # the game took this one
    go(0.5)
    assert g.kicked and presses(g, go, 20) == 0 and not sent[-1].get("waiting")
    assert g.balls.in_lane


def test_a_game_looking_for_a_ball_has_not_started():
    g, _lib, _sent, go = game()
    g.coils.append(P.COIL_KICKER)
    go(0.5)
    assert not g.kicked
    g.command({"do": "key", "key": "start", "down": True})
    go(3)
    g.coils.append(P.COIL_KICKER)               # long after the press
    go(0.1)
    assert not g.kicked


def test_the_buttons_coils_and_quit():
    g, lib, sent, go = game()
    g.command({"do": "switch", "n": 84, "down": True})
    assert lib.closed[84] == 1
    go(0.2)
    assert 84 in [s for s in sent if s["t"] == "state"][-1]["closed"]
    g.command({"do": "switch", "n": 84, "down": False})
    go(0.2)
    assert lib.closed[84] == 0
    for bad in ({"do": "switch", "n": 0, "down": True}, {"do": "key", "key": "nope", "down": True}, {}):
        assert g.command(bad)
    assert not g.keys and g.command({"do": "quit"}) is False
    g.balls.kick()
    go(0.3)
    g.coils.append(P.COIL_AUTO_LAUNCH)
    go(0.1)
    assert g.balls.in_play == 1 and {"t": "coil", "n": 2} in sent
    g.command({"do": "drain"})
    assert g.balls.as_dict()["home"] == 4


def test_switches_that_pinmame_opens_while_starting_are_closed_again():
    g, lib, _sent, go = game()
    lib.closed.clear()                          # its start-up came after ours
    go(0.2)
    assert [n for n in range(1, 65) if lib.closed.get(n)] == [18, 19, 20, 21]


ARK = {39: "ARK ENTER (OPTO)", 50: "ARK MOTOR (UP)", 51: "ARK MOTOR (DN)", 52: "TEMPLE MOTOR (UP)",
       53: "TEMPLE MOTOR (DN)", 63: "SWORDSMAN-BACK", 64: "SWORDSMAN-FORWARD"}


def test_indiana_jones_loads_its_ark_and_lets_the_balls_out():
    g, lib, _sent, go = game(ARK)
    go(0.1)
    assert lib.closed[50] and lib.closed[52] and lib.closed[63] and not lib.closed.get(51)
    lib.on = {27}                               # the Ark goes down
    go(1.0)
    lib.on = set()
    go(0.5)
    assert lib.closed[51] and not lib.closed[50]
    for i in range(4):
        g.coils.extend((1, 7))
        go(0.3)
        assert lib.closed[39] == 1 and g.ark.held == i + 1
        go(0.5)
        assert lib.closed[39] == 0
    assert g.balls.as_dict()["home"] == 4 and not g.balls.in_lane
    g.coils.append(1)                           # the diverter is shut: this one is to play with
    go(0.5)
    assert g.balls.in_lane and g.ark.held == 4
    lib.on = {27}                               # up again: multiball
    go(1.0)
    assert g.ark.held == 0 and g.balls.in_play == 4


def test_only_indiana_jones_has_an_ark():
    assert game()[0].ark is None
    assert P.Ark.of({n: t for n, t in ARK.items() if n != 64}, None) is None


# -- sound -----------------------------------------------------------------
def test_a_muted_run_never_opens_the_speakers_but_says_how_loud_the_game_is(tmp_path, monkeypatch):
    ctl = tmp_path / "ctl.json"
    ctl.write_text(json.dumps({"gain": 1.0, "muted": False}))
    opened = []
    monkeypatch.setattr(P.Sound, "_open", lambda self: opened.append(1))
    s = P.Sound(str(ctl), muted=True)
    s.poll()
    s.add(array.array("h", [0, -900, 500]).tobytes())
    assert not opened and s.peaks() == (900, 0) and s.peaks() == (0, 0)


def test_the_apps_volume_and_mute_reach_the_game(tmp_path, monkeypatch):
    import os
    ctl = tmp_path / "ctl.json"

    def opened(self):
        self._stream = types.SimpleNamespace(abort=lambda: None, close=lambda: None)
    monkeypatch.setattr(P.Sound, "_open", opened)
    s = P.Sound(str(ctl))

    def say(at, **d):
        ctl.write_text(json.dumps(d))
        os.utime(ctl, (at, at))
        s.poll()
    say(1000, gain=0.5, muted=False)
    s.add(array.array("h", [1000, -1000]).tobytes())
    assert s.peaks() == (1000, 500)
    say(2000, gain=0.5, muted=True)
    s.add(array.array("h", [1000]).tobytes())
    assert s._stream is None and s.peaks() == (1000, 0)


# -- the app's half --------------------------------------------------------
def test_the_command_that_starts_the_player(monkeypatch):
    cmd, cwd = C.player_cmd("g.bin", muted=True)
    assert cmd[1:4] == ["-m", "pinball_decryptor", "--sam-play"] and cmd[-1] == "--muted" and cwd
    assert "--muted" not in C.player_cmd("g.bin")[0]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert C.player_cmd("g.bin") == ([sys.executable] + C.player_cmd("g.bin")[0][1:], None)


def test_the_display_is_a_picture_of_its_dots():
    from PIL import Image
    data = C.png(128, 32, bytes([0, 15] * 2048))
    im = Image.open(io.BytesIO(base64.b64decode(data.split(",", 1)[1]))).convert("RGB")
    assert im.size == (128, 32) and im.getpixel((1, 0))[0] > 240 and im.getpixel((0, 0))[0] < 20


def test_a_player_process_talks_and_stops(tmp_path, monkeypatch):
    child = tmp_path / "child.py"
    child.write_text(
        "import sys, json\n"
        "def say(**d): print(json.dumps(d), flush=True)\n"
        "say(t='ready', title='Example', names={}, trough=[21], lane=23)\n"
        "say(t='frame', w=2, h=1, dots='AA8=')\n"
        "say(t='state', closed=[21], balls={'home': 1}, waiting=True)\n"
        "for line in sys.stdin:\n"
        "    if json.loads(line)['do'] == 'quit': break\n")
    monkeypatch.setattr(C, "player_cmd", lambda path, muted, play_log: ([sys.executable, str(child)], None))
    import threading
    got, waiting, over = [], threading.Event(), threading.Event()

    def event(_who, kind, _d):
        got.append(kind)
        {"waiting": waiting, "ended": over}.get(kind, threading.Event()).set()
    p = C.Player("g.bin", event)
    assert waiting.wait(20)
    v = p.view(0)
    assert v["closed"] == [21] and v["png"].startswith("data:image/png") and "png" not in p.view(v["sig"])
    p.stop()
    assert over.wait(10) and got == ["ready", "waiting", "ended"] and p.proc.returncode == 0
    assert p.send(do="launch") is False


# -- the tab ---------------------------------------------------------------
class FakePlayer:
    def __init__(self, path, event, muted=None, play_log=False):
        self.path, self.event, self.sent, self.stopped, self.error = path, event, [], False, ""
        FakePlayer.last = self

    def send(self, **d):
        self.sent.append(d)
        return True

    def view(self, since=0):
        return {"sig": 1}

    def stop(self):
        self.stopped = True
        self.event(self, "ended", {"code": 0})


READY = {"title": "Example (V1.0)", "trough": [21, 20], "lane": 23,
         "names": {"16": "START BUTTON", "20": "TROUGH #2", "21": "TROUGH #1", "23": "SHOOTER LANE",
                   "30": "LEFT BUMPER", "31": "NOT USED"}}


def test_the_tab_starts_plays_and_stops_a_game(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "Player", FakePlayer)
    monkeypatch.setattr(C, "has_pinmame", lambda: True)
    f = tmp_path / "game.bin"
    f.write_bytes(b"x")
    ns = "emulate_sam"
    with web_app(tmp_path, mfr="stern", era="sam") as w:
        monkeypatch.setenv("PAD_UI_NO_RIG", "0")
        tab = w.window.service(ns)
        assert w.window.tab_visible("Emulate SAM") and not w.window.tab_visible("Emulate")
        w.run(w.window.sam_emulate_file_var.set, str(f))
        w.call(ns + ".toggle")
        assert w.state(ns)["starting"] and w.state(ns)["go_label"] == "Stop game"
        p = FakePlayer.last
        assert not w.call(ns + ".key_down", "1")            # not up yet
        p.event(p, "ready", READY)
        w.drain()
        s = w.state(ns)
        assert s["up"] and s["game"] == "Example (V1.0)"
        assert [(r["n"], r["ball"]) for r in s["switches"]] == [(16, False), (20, True), (21, True), (23, True),
                                                                (30, False)]
        for k in ("5", "Left", "Return"):
            assert w.call(ns + ".key_down", k) and w.call(ns + ".key_up", k)
        assert not w.call(ns + ".key_down", "q")
        assert p.sent == [{"do": "key", "key": "coin", "down": True}, {"do": "key", "key": "coin", "down": False},
                          {"do": "switch", "n": 84, "down": True}, {"do": "switch", "n": 84, "down": False},
                          {"do": "key", "key": "select", "down": True},
                          {"do": "key", "key": "select", "down": False}]
        del p.sent[:]
        assert w.call(ns + ".switch", 30, True) and not w.call(ns + ".switch", 21, True)
        assert w.call(ns + ".switch", 16, True)             # PinMAME reads Start as a button
        w.call(ns + ".keys_release")
        assert {"do": "switch", "n": 30, "down": False} in p.sent
        assert {"do": "key", "key": "start", "down": False} in p.sent
        w.call(ns + ".key_down", "c")
        assert w.state(ns)["door"]
        p.event(p, "waiting", {"waiting": True})
        w.drain()
        assert "40 seconds" in w.state(ns)["hint"]
        w.call(ns + ".toggle")
        for _ in range(100):
            w.drain()
            if not w.state(ns)["go_busy"]:
                break
        s = w.state(ns)
        assert p.stopped and not s["up"] and s["go_label"] == "Start game" and s["hint"] == "" and not s["door"]
        assert tab._player is None


def test_a_game_that_dies_says_why(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "Player", FakePlayer)
    f = tmp_path / "game.bin"
    f.write_bytes(b"x")
    with web_app(tmp_path, mfr="stern", era="sam") as w:
        monkeypatch.setenv("PAD_UI_NO_RIG", "0")
        w.run(w.window.sam_emulate_file_var.set, str(f))
        w.call("emulate_sam.toggle")
        p = FakePlayer.last
        p.error = "This isn't a Stern SAM game file."
        p.event(p, "ended", {"code": 1})
        w.drain()
        s = w.state("emulate_sam")
        assert s["hint"] == p.error and s["tone"] == "warn" and not s["starting"]


@pytest.mark.parametrize("era", ["spike2", "whitestar"])
def test_other_stern_games_keep_their_own_tab(tmp_path, era):
    with web_app(tmp_path, mfr="stern", era=era) as w:
        assert not w.window.tab_visible("Emulate SAM")


def test_without_pinmame_the_tab_says_how_to_get_it(monkeypatch):
    for plat, word in (("win32", ".dll"), ("darwin", "brew"), ("linux", "Build")):
        monkeypatch.setattr(C.sys, "platform", plat)
        assert word in C.missing_text()


def test_an_edited_file_is_known_whatever_it_is_called():
    from pinball_decryptor.plugins.pinmame_classic import sam
    families = {}
    for size, hits in sam._BY_SIZE.items():
        families[size] = {key for key, _rs in hits}
    assert all(len(f) == 1 for f in families.values())      # what the lookup by size rests on
    for romset, name in (("ij4_210", "IND_V2-1_A-modified.BIN"), ("twd_156h", "TWD156LE.BIN"), ("st_161h", "STLE0161.bin"),
                         ("im_183ve", "im_183ve-modified.bin"), ("im_183ve", "my iron man.bin")):
        key, size = next((k, r[romset][2]) for k, i in sam.SAM_GAME_DB.items()
                         for r in [i["romsets"]] if romset in r)
        m = sam._match(1, size, name, "")
        assert m.key == key and m.runnable and not m.exact
        if name != "my iron man.bin":
            assert m.romset == romset
    assert sam._match(1, 12345678, "notes.bin", "") is None


def test_a_held_flipper_shows_as_held():
    g, lib, sent, go = game()
    lib.PinmameGetSwitch = lambda n: n < 65 and bool(lib.closed.get(n))      # as PinMAME does
    g.command({"do": "switch", "n": 84, "down": True})
    go(0.3)
    assert 84 in [d for d in sent if d["t"] == "state"][-1]["closed"]
    g.command({"do": "switch", "n": 84, "down": False})
    go(0.5)
    assert 84 not in [d for d in sent if d["t"] == "state"][-1]["closed"]
