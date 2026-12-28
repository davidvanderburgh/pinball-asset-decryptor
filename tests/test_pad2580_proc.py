"""PAD-2580: the vote in a streamer's chat on the Python games (American Pinball, Dutch Pinball, Rick and Morty, Alice
Cooper): padmodes_proc.py with padchat_proc.py against a server that answers as the app does, on a stand-in game."""
import http.server
import importlib.util
import json
import os
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
PROC = os.path.join(TOOLS, "spooky_emu", "modes", "proc", "padmodes_proc.py")


class _App:
    def __init__(self):
        app = self
        self.chat, self.vote, self.asked, self.live, self.wait = 1, {"id": 0, "state": "idle"}, [], [], 0.0

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode())
                if self.path == "/chat":
                    time.sleep(app.wait)
                    app.asked.append(body)
                    out = dict(app.vote)
                    if "done" in body:
                        out.pop("do", None)
                else:
                    app.live.append((self.headers.get("X-PAD-Chat"), body))
                    out = {"chat": 1} if app.chat else {}
                data = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def win(self, n, act, name="THE NAME"):
        self.vote = {"id": n, "state": "won", "left": 0, "votes": 3, "opts": [[name, 2], ["OTHER", 1]], "win": 1, "do": act}


class _Mode:
    Game = None

    def __init__(self, game=None, priority=0, *a, **k):
        self.game, self.priority, self.layer = game, priority, None

    def mode_tick(self):
        pass

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None


class _P:
    score = extra_balls = 0


class _Switch:
    type = "NO"

    def __init__(self, n):
        self.number = n


class _Save:
    left = 0

    def start(self, balls, secs, now, many):
        self.left = secs

    def is_active(self):
        return self.left > 0

    def time_remaining(self):
        return self.left


class _Trough:
    num_balls_in_play, balls, gives = 1, 3, True

    def num_balls(self):
        return self.balls

    def add_balls(self, n):
        if self.gives:
            self.num_balls_in_play += n
            self.balls -= n


def _led_class():
    class LED:
        def __init__(self, name):
            self.name, self.addrs, self.current_color, self.board = name, [1, 2, 3], [0, 0, 0], [0, 0, 0]

        def color(self, color):
            self.board = self.current_color = list(color)

        def disable(self):
            self.color([0, 0, 0])
    return LED


class _Game:
    def __init__(self):
        LED = _led_class()
        self.players, self.current_player_index, self.ball, self.modes = [_P(), _P()], 0, 0, []
        self.trough, self.ball_save = _Trough(), _Save()
        self.leds = [LED("a"), LED("b"), LED("c")]
        self.switches = {"flipperLwL": _Switch(1), "flipperLwR": _Switch(2), "flipperUpR": _Switch(2)}
        self.rules, self.user_settings, self.state = {}, {"Standard": {"Max Number of Extra Balls": 1}}, {}
        self.fonts = {}

    def current_player(self):
        return self.players[self.current_player_index]

    def score(self, points, use_multiplier=True):
        self.current_player().score += points * (2 if use_multiplier else 1)

    def enable_flippers(self, enable):
        for coil, sw in (("L", "flipperLwL"), ("R", "flipperLwR")):
            self.rules[self.switches[sw].number] = coil if enable else None

    def getPlayerState(self, key):
        return self.state.get(key, 0)

    def extra_ball(self, play_message):
        self.state["extra_balls"] = 1
        self.current_player().extra_balls += 1


class _Frame:
    def __init__(self, w, h):
        self.width, self.height, self.drawn = w, h, []

    def fill_rect(self, x, y, w, h, c):
        assert x >= 0 and y >= 0 and x + w <= self.width and y + h <= self.height, (x, y, w, h)
        self.drawn.append((x, y, w, h, c))


class _Font:
    name = "f"

    def draw(self, frame, text, x, y, color, _bg=None, font_size=10):
        assert x >= 0 and y >= 0, (text, x, y)
        frame.drawn.append(text)


class _Dmd:
    Frame = _Frame

    class FrameLayer:
        def __init__(self, opaque=False, frame=None):
            self.frame, self.at = frame, None

        def set_target_position(self, x, y):
            self.at = x, y

    class GroupedLayer:
        def __init__(self, w, h, layers=None, opaque=False):
            self.layers = layers


@pytest.fixture
def proc(monkeypatch):
    spec = importlib.util.spec_from_file_location("padmodes_chat", PROC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.lines = []
    mod.log = mod.lines.append
    monkeypatch.setattr(mod, "unity_client", lambda g: getattr(g, "tcp", None))
    monkeypatch.setattr(mod, "_font", lambda g, n: _Font())
    monkeypatch.setattr(mod, "_fit", lambda f, t, w, s, h=0: (s, (min(w, len(t) * s // 2), s)))
    monkeypatch.setattr(mod.AV, "dmd_of", lambda g: _Dmd)
    monkeypatch.setattr(mod.CHAT, "POLL", 0.03)
    monkeypatch.setattr(mod.CHAT, "TRY", 0.02)
    for name in ("WAIT", "ADD_WAIT"):      # a test shortens these: put back after it, the module may be shared
        monkeypatch.setattr(mod.CHAT, name, getattr(mod.CHAT, name))
    return mod


def _mode(name, **k):
    return dict({"name": name, "file": name, "running": False, "cfg": {}}, **k)


class _Rig:
    def __init__(self, proc, tmp_path, modes=(), game=None, chat=1):
        self.proc, self.app, self.g = proc, _App(), game or _Game()
        self.app.chat = chat
        (tmp_path / "scorefeed.cfg").write_text("feed http://127.0.0.1:%d/scores\nlive\n" % self.app.srv.server_port)
        self.fd = proc.make_feed(str(tmp_path))
        self.rt = proc._runtime_class(_Mode)(self.g, [], {})
        proc.join_chat(self.rt, self.g, self.fd)
        self.chat = self.rt.pad_chat
        # the vote stands on the modes' list alone: their own ticks have tests of their own
        self.rt.pad_modes = self.modes = list(modes)
        self.rt.mode_tick = lambda: (self.rt.pad_feed("tick"), self.rt.pad_vote())
        self.rt.pad_earned = self.start

    def start(self, m, why, picked=False):
        assert picked and why == "chat voted for it"
        m["running"] = m["ran_ball"] = True

    def play(self):
        self.g.enable_flippers(True)
        self.rt.pad_feed("game_start")
        self.ball()

    def ball(self):
        self.rt.ball_live = True
        self.rt.pad_feed("ball_start", self.g.current_player_index + 1, 1)

    def until(self, pred, secs=4):
        end = time.time() + secs
        while time.time() < end:
            self.rt.mode_tick()
            if pred():
                return True
            time.sleep(0.01)
        return False

    def does(self, n, act):
        """*act* wins -> what the machine reports."""
        self.app.win(n, act)
        assert self.until(lambda: any(a.get("done", {}).get("id") == n for a in self.app.asked)), self.proc.lines[-4:]
        return [a["done"] for a in self.app.asked if a.get("done", {}).get("id") == n][0]


def test_it_asks_only_once_the_app_has_votes_on(proc, tmp_path):
    r = _Rig(proc, tmp_path, chat=0)
    r.play()
    assert r.until(lambda: len(r.app.live) >= 2)
    assert {h for h, _b in r.app.live} == {"1"}
    assert not r.until(lambda: r.app.asked, 0.4)
    r.app.chat = 1
    r.g.score(500)
    assert r.until(lambda: len(r.app.asked) >= 2)
    first = r.app.asked[0]
    assert first["in_play"] == 1 and first["player"] == 1 and isinstance(first["game"], str) and first["ball"] == 1
    assert first["can"] and "can" not in r.app.asked[-1]                    # once, until it is asked for again
    r.app.vote = {"id": 0, "state": "idle", "want": 1}
    n = len(r.app.asked)
    assert r.until(lambda: any("can" in a for a in r.app.asked[n + 1:]))
    r.rt.pad_feed("game_end")
    assert r.until(lambda: r.app.asked[-1].get("over") == 1) and r.app.asked[-1]["in_play"] == 0
    n = len(r.app.asked)
    assert not r.until(lambda: len(r.app.asked) > n, 0.3)


def test_a_game_with_no_live_feed_is_left_alone(proc):
    g = _Game()
    rt = proc._runtime_class(_Mode)(g, [], {})
    proc.join_chat(rt, g, None)
    assert rt.pad_chat is None and "enable_flippers" not in vars(g)


def test_what_the_chat_may_vote_for_is_what_this_game_has(proc, tmp_path):
    r = _Rig(proc, tmp_path, [_mode("Mouse Hunt"), _mode("Once", once="ball", ran_ball=True), _mode("Second")])
    want = [["mode 0", "Mouse Hunt"], ["mode 2", "Second"]] + [[a, ""] for a in (
        "award points", "award save", "award ball", "award extra", "handicap points", "handicap flippers", "handicap lights")]
    assert r.chat.can() == want
    r.g.state["extra_balls"] = 1                                            # the operator's limit
    r.chat.ops.dark.can = r.chat.ops.flips.can = False
    assert [a for a, _n in r.chat.can()][2:] == ["award points", "award save", "award ball", "handicap points"]


def test_points_are_a_tenth_and_not_multiplied(proc, tmp_path):
    r = _Rig(proc, tmp_path)
    r.play()
    p = r.g.players[0]
    p.score = 54321
    assert r.does(1, "award points") == {"id": 1, "ok": 1, "why": ""} and p.score == 154321
    p.score = 23456789
    assert r.does(2, "award points")["ok"] and p.score == 23456789 + 2345670
    p.score = 12345
    assert r.does(3, "handicap points")["ok"] and p.score == 12345 - 1230
    p.score = 90
    assert r.does(4, "handicap points") == {"id": 4, "ok": 0, "why": "there was no score to take from"} and p.score == 90


def test_each_win_is_done_once_however_often_it_is_said(proc, tmp_path):
    r = _Rig(proc, tmp_path)
    r.play()
    r.app.win(7, "award extra")
    assert r.until(lambda: len(r.app.asked) > 8)
    assert r.g.players[0].extra_balls == 1


def test_a_ball_and_a_save(proc, tmp_path):
    r = _Rig(proc, tmp_path)
    r.play()
    assert r.does(1, "award save")["ok"] and r.g.ball_save.left == 15
    assert r.does(2, "award ball")["ok"] and r.g.trough.num_balls_in_play == 2
    r.g.trough.gives, proc.CHAT.ADD_WAIT, proc.CHAT.WAIT = False, 0.2, 0.2
    asked = []
    r.rt.pad_add_balls = lambda m, n: asked.append(n)
    assert r.does(3, "award ball") == {"id": 3, "ok": 0, "why": "the game refused another ball"} and asked == [1]


def test_a_mode_waits_for_the_one_that_runs_and_then_starts(proc, tmp_path):
    r = _Rig(proc, tmp_path, [_mode("A", running=True), _mode("B")])
    r.play()
    r.app.win(1, "mode 1")
    assert not r.until(lambda: r.modes[1]["running"], 0.4) and r.app.asked[-1]["busy"] == 1
    r.modes[0]["running"] = False
    assert r.until(lambda: r.modes[1]["running"]) and "chat: the vote's mode started" in proc.lines
    r.modes[1]["running"] = False
    r.rt.ball_live, proc.CHAT.WAIT = False, 0.2
    assert r.does(2, "mode 0") == {"id": 2, "ok": 0, "why": "the game was between balls"}
    assert r.does(3, "mode 9")["ok"] == 0


def test_the_flippers_cross_and_come_back(proc, tmp_path):
    r = _Rig(proc, tmp_path)
    r.play()
    assert r.g.rules == {1: "L", 2: "R"}
    assert r.does(1, "handicap flippers")["ok"] and r.g.rules == {2: "L", 1: "R"}
    r.g.enable_flippers(False)
    r.g.enable_flippers(True)                                               # the game's own, while it lasts
    assert r.g.rules == {2: "L", 1: "R"} and r.g.switches["flipperLwL"].number == 1
    r.chat.back["flippers"] = 0
    r.rt.mode_tick()
    assert r.g.rules == {1: "L", 2: "R"}
    assert r.does(2, "handicap flippers")["ok"]
    r.rt.pad_feed("ball_end")
    assert r.g.rules == {1: "L", 2: "R"}


def test_no_crossing_where_the_buttons_are_not_alike(proc, tmp_path):
    g = _Game()
    g.switches["flipperLwR"].type = "NC"
    r = _Rig(proc, tmp_path, game=g)
    assert "handicap flippers" not in [a for a, _n in r.chat.can()]


def test_lights_out_and_back_as_the_game_wants_them(proc, tmp_path):
    r = _Rig(proc, tmp_path)
    r.play()
    a, b, c = r.g.leds
    a.color([9, 9, 9])
    b.color([8, 8, 8])
    c.color([7, 7, 7])
    assert r.does(1, "handicap lights")["ok"]
    assert [x.board for x in r.g.leds] == [[0, 0, 0]] * 3 and a.current_color == [9, 9, 9]
    b.color([1, 2, 3])
    c.disable()
    assert b.board == [0, 0, 0] and b.current_color == [1, 2, 3]
    r.rt.pad_feed("game_end")
    assert [x.board for x in r.g.leds] == [[9, 9, 9], [1, 2, 3], [0, 0, 0]]


def test_the_panel_shows_the_vote_and_goes(proc, tmp_path):
    r = _Rig(proc, tmp_path)
    r.play()
    r.app.vote = {"id": 4, "state": "open", "left": 9, "votes": 4, "opts": [["Mouse Hunt", 3], ["LIGHTS OUT", 1]]}
    glass = r.chat.glass
    assert r.until(lambda: r.chat.view.a == 1 and r.chat.view.bar == [0.75, 0.25] and "3" in glass.layer.frame.drawn)
    words = [d for d in glass.layer.frame.drawn if isinstance(d, str)]
    assert words == ["CHAT VOTE", words[1], "1", "Mouse Hunt", "3", "2", "LIGHTS OUT", "1", "TYPE THE NUMBER IN CHAT"]
    assert int(words[1]) in (8, 9) and glass.layer in r.rt.layer.layers
    assert glass.layer.at[0] + glass.layer.frame.width <= 1280
    r.app.win(4, "handicap points", "LOSE 10% OF THE SCORE")                 # with no score: it cannot be done
    assert r.until(lambda: "NOT THIS TIME" in glass.layer.frame.drawn)
    r.app.vote = {"id": 0, "state": "idle"}
    assert r.until(lambda: glass.layer is None) and r.rt.layer is None


def test_an_app_that_goes_away_or_hangs_leaves_the_game_alone(proc, tmp_path):
    r = _Rig(proc, tmp_path)
    r.play()
    r.app.vote = {"id": 4, "state": "open", "left": 9, "votes": 0, "opts": [["A", 0], ["B", 0]]}
    assert r.until(lambda: r.chat.glass.layer is not None)
    r.app.wait = 0.5
    t, most = time.time(), 0.0
    while time.time() - t < 1:
        t0 = time.time()
        r.rt.mode_tick()
        most = max(most, time.time() - t0)
        time.sleep(0.005)
    assert most < 0.25
    r.app.srv.shutdown()
    r.app.srv.server_close()
    assert r.until(lambda: not r.chat.on, 12) and r.until(lambda: r.chat.glass.layer is None)
    assert any("the app is not there" in x for x in proc.lines)


def test_votes_switched_off_stop_the_asking(proc, tmp_path):
    r = _Rig(proc, tmp_path)
    r.play()
    assert r.until(lambda: r.app.asked)
    r.app.chat, r.app.vote = 0, {"id": 0, "state": "off"}
    assert r.until(lambda: "chat: votes are off" in proc.lines)
    n = len(r.app.asked)
    assert not r.until(lambda: len(r.app.asked) > n + 1, 0.3)


class _Tcp:
    def __init__(self):
        self.up, self.sent, self.used = {}, 0, set()

    def append_text(self, name, x, y, z, text, size, r, g, b, justify="", layer=""):
        assert name not in self.used, "a name is used once: the player takes the old one off later"
        self.used.add(name)
        self.up[name], self.sent = text, self.sent + 1

    def remove_text(self, name):
        self.up.pop(name, None)


def test_alice_coopers_vote_is_lines_of_text(proc, tmp_path):
    g = _Game()
    g.tcp = _Tcp()
    r = _Rig(proc, tmp_path, game=g)
    r.play()
    r.app.vote = {"id": 4, "state": "open", "left": 9, "votes": 4, "opts": [["Alice's Mode", 3], ["LIGHTS OUT", 1]]}
    assert r.until(lambda: len(g.tcp.up) == 8)
    words = list(g.tcp.up.values())[::2]
    assert words[0].startswith("CHAT VOTE - ") and words[1:] == ["1: Alices Mode (3)", "2: LIGHTS OUT (1)", "TYPE THE NUMBER IN CHAT"]
    r.app.vote = {"id": 0, "state": "idle"}
    assert r.until(lambda: not g.tcp.up)


@pytest.mark.parametrize("bad", [[], {"opts": 5, "state": "open"}, {"opts": [["A"]]}, {"id": "x"}, None])
def test_an_answer_that_cannot_be_read_is_refused(proc, bad):
    with pytest.raises((ValueError, TypeError, KeyError, IndexError, AttributeError)):
        proc.CHAT.clean(bad)


def test_every_staged_game_gets_the_file():
    for name in (("spooky_emu", "modes", "mkspkmodes.py"), ("dp_emu", "mkdpmulti.py"), ("dp_emu", "run_game.sh")):
        with open(os.path.join(TOOLS, *name), encoding="utf-8") as f:
            assert "padchat_proc.py" in f.read(), name
