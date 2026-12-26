"""PAD-2466: champion photos on the P-ROC games (Spooky, American Pinball, Dutch Pinball): the list, the clock of the
screen, and the game's own high scores told to the app, against a server that answers as the app does."""
import http.server
import importlib.util
import json
import os
import sys
import threading
import time
import types

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC = os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")
DP = os.path.join(ROOT, "tools", "proc_modes", "padmodes_dp.py")
A, B, C = "a" * 12, "b" * 12, "c" * 12
JPG = b"\xff\xd8 a photo"


class _App:
    """The app: a list of photos (None: an app without the page), the photos, and what it was told."""
    def __init__(self, ids):
        app = self
        self.ids, self.rev, self.gets, self.posts, self.missing = ids, 1, [], [], set()

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                app.gets.append(self.path)
                if app.ids is None:
                    return self.answer(404, b"")
                if self.path.startswith("/champions?"):
                    return self.answer(200, ("PADPHOTOS1 %d %d\n" % (app.rev, len(app.ids)) +
                                             "".join(i + "\n" for i in app.ids)).encode())
                one = self.path.split("/")[2]
                ok = one in app.ids and one not in app.missing
                self.answer(200 if ok else 404, JPG + one.encode() if ok else b"")

            def do_POST(self):
                app.posts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode()))
                self.answer(204, b"")

            def answer(self, code, data):
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def set(self, *ids):
        self.ids, self.rev = list(ids), self.rev + 1


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def proc():
    mod = _load(PROC, "padmodes_photos")
    mod.lines = []
    mod.log = mod.lines.append
    return mod


@pytest.fixture
def clock(proc, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(proc, "time", types.SimpleNamespace(time=lambda: now[0], sleep=lambda s: None))
    return now


def _photos(proc, app, title="Rick and Morty"):
    return proc.Photos("127.0.0.1", app.srv.server_port, "/scores", title, (1920, 1080), thread=False)


def _run(ph, clock, secs, attract=True, press=False):
    """*secs* of the game at ten ticks a second: [(the second a photo came up, its id)]."""
    ups, was, t0 = [], ph.shown and ph.shown[0], clock[0]
    for _ in range(int(secs * 10)):
        got = ph.tick(clock[0], attract, press)
        press = False
        one = got and got[0]
        if one and one != was:
            ups.append((round(clock[0] - t0, 1), one))
        was = one
        while ph.step(clock[0]):
            pass
        clock[0] += 0.1
    return ups


def test_the_list_is_read_whole_or_not_at_all(proc):
    assert proc.ph_read(("PADPHOTOS1 7 2\n%s\n%s\n" % (A, B)).encode()) == (7, [A, B])
    assert proc.ph_read(("PADPHOTOS1 7 1\r\n%s\r\n" % A).encode()) == (7, [A])
    assert proc.ph_read(b"PADPHOTOS1 7 0\n") == (7, [])
    assert proc.ph_read(("PADPHOTOS1 7 3\n%s\n%s\n" % (A, B)).encode()) == "half an answer"
    assert proc.ph_read(("PADPHOTOS1 7 1\n%s\n" % A[:9]).encode()) == "half an answer"
    assert proc.ph_read(b"") == "half an answer"
    assert proc.ph_read(b"<html>hello</html>") == "the answer is no list of photos"
    assert len(proc.ph_read(("PADPHOTOS1 1 90\n" + (A + "\n") * 90).encode())[1]) == proc.PH_IDS


def test_the_title_is_escaped(proc):
    assert proc.ph_escape("Rick and Morty") == "Rick%20and%20Morty"
    assert proc.ph_escape(u"Bob & Zo\xeb/50%?") == "Bob%20%26%20Zo%C3%AB%2F50%25%3F"
    assert proc.ph_escape(u"Barry-O's_BBQ.~1") == "Barry-O%27s_BBQ.~1"


def test_a_new_row_goes_to_the_player_with_its_score(proc):
    old = [("AAA", 500), ("BBB", 400)]
    assert proc.ph_new(old, old, [{500}]) == ([], [])
    assert proc.ph_new(old, [("CAB", 700)] + old, [{100}, {700}]) == ([(2, "CAB", 700)], [])
    # the same initials and score twice; two players with one score; a row with no initials yet; one nobody has
    assert proc.ph_new(old, [("AAA", 500)] + old, [{500}])[0] == [(1, "AAA", 500)]
    assert proc.ph_new(old, [("X", 900), ("Y", 900)] + old, [{900}, {900}])[0] == [(1, "X", 900), (2, "Y", 900)]
    assert proc.ph_new(old, [("", 900)] + old, [{900}]) == ([], [])
    assert proc.ph_new(old, [("LOP", 9)] + old, [{900}]) == ([], [("LOP", 9)])


def test_photos_take_turns_and_a_button_takes_one_off(proc, clock):
    app = _App([A, B])
    ph = _photos(proc, app)
    ups = _run(ph, clock, 100)
    assert [i for _t, i in ups] == [A, B, A] and ups[0][0] < 1
    assert ups[1][0] - ups[0][0] == pytest.approx(45, abs=0.3)
    assert app.gets[0] == "/champions?game=Rick%20and%20Morty&scores=table"
    assert set(app.gets[1:]) - {app.gets[0]} == {"/champions/%s/1920x1080.jpg" % i for i in (A, B)}
    assert sum("?" in g for g in app.gets) in (6, 7)
    # up for 7 s, fading in and out, never nothing while it is up
    _run(ph, clock, 60)
    ph = _photos(proc, app)
    _run(ph, clock, 1)
    parts = [ph.tick(clock[0] + t / 10.0, True) for t in range(90)]
    up = [p[2] for p in parts if p]
    assert max(up) == 1.0 and 0 < min(up) and 58 <= len(up) <= 70
    # a button: off at once, and nothing for 15 s
    ph = _photos(proc, app)
    _run(ph, clock, 2)
    assert ph.shown and ph.tick(clock[0], True, True) is None
    quiet = _run(ph, clock, 60)
    assert quiet and quiet[0][0] >= 15
    # a game: off, and nothing during it
    ph = _photos(proc, app)
    _run(ph, clock, 2)
    n = len(app.gets)
    assert ph.shown and ph.tick(clock[0], False) is None and _run(ph, clock, 60, attract=False) == []
    assert len(app.gets) == n


def test_a_new_photo_shows_at_once_and_a_removed_one_goes(proc, clock):
    app = _App([A])
    ph = _photos(proc, app)
    _run(ph, clock, 10)
    app.set(B, A)
    ups = _run(ph, clock, 20)
    assert [i for _t, i in ups] == [B]
    _run(ph, clock, 40)
    ph = _photos(proc, app)
    _run(ph, clock, 1)
    app.set(A)
    ph.list_at = clock[0]
    _run(ph, clock, 0.3)
    assert ph.shown is None and any("%s was removed" % B in x for x in proc.lines)
    app.set()
    assert B not in [i for _t, i in _run(ph, clock, 15)]
    _run(ph, clock, 10)
    assert _run(ph, clock, 90) == []


def test_no_app_means_nothing_shown_nothing_sent_and_no_log(proc, clock):
    app = _App(None)
    ph = _photos(proc, app)
    ph.high(1, 1, "CAB", 700, clock[0])
    assert _run(ph, clock, 700) == [] and not app.posts and not ph.highs
    assert all(g.startswith("/champions?") for g in app.gets) and len(app.gets) <= 48
    assert len(proc.lines) == 1
    # one that was there and went away: one line
    app.set(A)
    _run(ph, clock, 20)
    n = len(proc.lines)
    app.ids = None
    ups = _run(ph, clock, 90)
    assert not [u for u in ups if u[0] > 16] and len(proc.lines) <= n + 2
    assert sum("none now" in x for x in proc.lines) == 1


def test_a_broken_picture_is_left_out(proc, clock, monkeypatch):
    app = _App([A, B])
    real = proc.http_ask

    def ask(host, port, how, path, *a, **k):
        st, why, body = real(host, port, how, path, *a, **k)
        return (st, why, b"half") if A in path else (st, why, body)
    monkeypatch.setattr(proc, "http_ask", ask)
    ph = _photos(proc, app)
    assert {i for _t, i in _run(ph, clock, 60)} == {B}
    assert sum("could not be fetched" in x for x in proc.lines) == 1


class _Feed:
    in_game, games, scores = False, 0, []


def test_the_games_table_is_told_once_with_the_right_player(proc):
    rows, told, fd = [("AAA", 500), ("BBB", 400)], [], _Feed()
    s = proc.PhScores(lambda: list(rows), lambda *a: told.append(a[:4]))
    s.tick(0, fd, [], True)
    fd.in_game, fd.games = True, 3
    s.tick(1, fd, [0, 0], False)
    fd.in_game, fd.scores = False, [100, 690]
    s.tick(2, fd, [100, 700], False)                    # an end-of-game bonus on top of what the feed sent
    rows.insert(0, (None, 700))                         # the letters are still being picked
    s.tick(4, fd, [100, 700], False)
    assert told == []
    rows[0] = (b"CAB", 700)
    for t in range(5, 60):
        s.tick(t, fd, [100, 700], t > 8)
    assert told == [(3, 2, "CAB", 700)] and s.end is None
    # the same table through a second game: nothing new
    fd.in_game, fd.games = True, 4
    s.tick(70, fd, [0], False)
    fd.in_game, fd.scores = False, [90]
    for t in range(71, 99):
        s.tick(t, fd, [90], True)
    assert len(told) == 1


def test_a_high_score_reaches_the_app(proc, clock):
    app = _App([])
    ph = _photos(proc, app, u"Bob's \"BBQ\"")
    ph.high(4, 2, u"Zo\xeb", 12345678901, clock[0])
    _run(ph, clock, 3)
    assert app.posts == [{"source": "PAD score feed", "v": 1, "event": "high_score", "game": "Bob's \"BBQ\"",
                          "game_number": 4, "player": 2, "initials": u"Zo\xeb", "score": 12345678901}]


# ------------------------------------------------------------------------- the mode in the game
class _Base(object):
    def __init__(self, game=None, priority=0, mode_type=1):
        self.game, self.priority, self.heard = game, priority, 0

    def handle_event(self, event):
        self.heard += 1
        return False


class _Screen(object):
    size = 1920, 1080

    def __init__(self, mode):
        self.mode, mode.did = mode, []

    def up(self, data):
        self.mode.did.append("up")

    def show(self, part):
        self.mode.did.append(part)

    def off(self):
        self.mode.did.append("off")


class _Modes(list):
    add = list.append


class _Game(object):
    def __init__(self):
        self.modes, self.attract, self.players = _Modes(), True, []
        self.switches = {1: types.SimpleNamespace(name="flipperLwL"), 2: types.SimpleNamespace(name="flipperLwL_EOS"),
                         3: types.SimpleNamespace(name="trough1")}


@pytest.fixture
def mode(proc, clock, monkeypatch):
    monkeypatch.setattr(proc, "ph_attract", lambda g: g.attract)
    monkeypatch.setattr(proc, "_all_scores", lambda g: [])
    monkeypatch.setattr(proc, "ph_rows", lambda g: [])
    real = proc.Photos
    monkeypatch.setattr(proc, "Photos", lambda *a: real(*a, thread=False))
    app, fd, g = _App([A]), _Feed(), _Game()
    fd.host, fd.port, fd.path, fd.title = "127.0.0.1", app.srv.server_port, "/scores", "Houdini"
    m = proc._photos_class(_Base)(g, fd, _Screen)
    m.go = lambda secs: _go(m, clock, secs)
    return m


def _go(m, clock, secs):
    for _ in range(int(secs * 30)):
        m.mode_tick()
        while m.photos.step(clock[0]):
            pass
        clock[0] += 1 / 30.0


def test_the_mode_fades_a_photo_and_takes_it_off(proc, mode):
    assert mode in mode.game.modes
    mode.go(9)
    d = mode.did
    assert d[0] == "up" and d[-1] == "off" and 1.0 in d and d.count("up") == 1
    parts = [x for x in d if not isinstance(x, str)]
    assert len(parts) <= 34 and parts.index(1.0) > 2           # a step is drawn once, not at every tick
    mode.go(41)
    assert mode.up == A
    for n in (2, 3):
        mode.handle_event({"type": 1, "value": n})
    mode.handle_event({"type": 2, "value": 1})
    assert mode.up == A                                       # end of stroke, trough, and a button let go
    mode.handle_event({"type": 1, "value": 1})
    assert mode.up is None and mode.did[-1] == "off" and mode.heard == 4
    mode.go(14)
    assert mode.up is None
    mode.go(30)
    assert mode.up == A
    mode.game.attract = False
    mode.mode_tick()
    assert mode.up is None


def test_a_photo_that_cannot_be_drawn_is_logged_once(proc, mode, monkeypatch):
    def bad(data):
        raise ValueError("no such picture")
    monkeypatch.setattr(mode.screen, "up", bad)
    mode.go(100)
    assert sum("cannot be drawn" in x for x in proc.lines) == 1 and mode.up is None


def test_attract_is_the_games_own_and_not_an_open_menu(proc, monkeypatch):
    g = types.SimpleNamespace(modes=types.SimpleNamespace(modes=[]), attract_mode=object())
    for n in ("_in_game", "_service_on", "_entering_initials"):
        monkeypatch.setattr(proc, n, lambda g: False)
    assert not proc.ph_attract(g)
    g.modes.modes.append(g.attract_mode)
    assert proc.ph_attract(g)

    class HighScoreEntryMode(object):
        modestarted = 0
    e = HighScoreEntryMode()
    g.modes.modes.append(e)
    assert proc.ph_attract(g)                                  # Alice Cooper's stays queued when it is not up
    e.modestarted = 1
    assert not proc.ph_attract(g)
    e.modestarted = 0
    monkeypatch.setitem(proc._state, "page", types.SimpleNamespace(open=True, st_up=lambda: False))
    assert not proc.ph_attract(g)


def test_the_buttons(proc):
    for n in ("flipperLwL", "startButton", "launchBall", "coin1", "credit1", "enter", "magnaSave", "tilt"):
        assert proc.PH_BUTTON.search(n), n
    for n in ("trough1", "leftInlane", "slingL", "spinner", "shooter", "leftOrbitTop"):
        assert not proc.PH_BUTTON.search(n), n


def test_dutch_pinball_gives_its_own_scores_and_attract(monkeypatch):
    monkeypatch.syspath_prepend(os.path.dirname(PROC))
    try:
        dp = _load(DP, "padmodes_dp_photos")
    except ImportError as e:
        pytest.skip(str(e))
    rows = [{"initials": "CAB", "firstname": "Cabbage", "score": 9}, {"initials": None, "firstname": "Walter", "score": 5}]
    at = types.SimpleNamespace(is_active=True, get_high_scores=lambda _n: rows)
    monkeypatch.setitem(sys.modules, "game.modes.attract", types.SimpleNamespace(Attract=types.SimpleNamespace(instance=at)))
    assert dp._attract_runs() and dp._high_scores() == [("CAB", 9), ("Walter", 5)]
    at.is_active = False
    assert not dp._attract_runs()
    monkeypatch.delitem(sys.modules, "game.modes.attract")
    assert dp._attract_runs() is False


# ---------------------------------------------------------------- pictures a player of the game's draws
MODES = os.path.join(os.path.dirname(os.path.dirname(PROC)))


def _alice(proc, tmp_path, entry=True):
    sys.path.insert(0, MODES)
    try:
        mk = _load(os.path.join(MODES, "mkspkmodes.py"), "mkspkmodes_photos")
    finally:
        sys.path.remove(MODES)
    text = '[\r\n  {\r\n    "key": "missing",\r\n    "file": "missing.png"\r\n  }\r\n]'
    listed = tmp_path / "asset_list.json"
    listed.write_text(mk.patch_asset_list(text)[0] if entry else text)
    sent = []
    tcp = types.SimpleNamespace(BUFFER_SIZE=255, server=types.SimpleNamespace(send=sent.append),
                                update_image=lambda *a: sent.append(("move",) + a), unload_assets=lambda: sent.append(("clear",)))
    return mk, text, listed, tcp, sent


def test_alice_coopers_picture_list_gets_the_photos_entries(proc, tmp_path):
    mk, text, _l, _t, _s = _alice(proc, tmp_path)
    port = {"engine": "proc", "load": "pinproc_class", "screen": "unity_player"}
    new, n = mk.patch_file("config/asset_list.json", text.encode(), port)
    got = json.loads(new.decode())
    assert n == 1 and [x["key"] for x in got] == ["missing"] + list(proc.PhUnity.KEYS) and got[1]["file"] == got[2]["file"]
    assert proc.PhUnity.size == (proc.UNITY_W, proc.UNITY_H)   # the player cannot stretch a picture
    # from the game's assets/dmd the entry is the very file the runtime writes
    assert os.path.normpath("/game/code/assets/dmd/" + got[1]["file"]).replace("\\", "/") == proc.PhUnity.FILE
    assert mk.patch_file("config/asset_list.json", new, port) == (new, 0)             # built again
    assert "asset_list.json" in mk.patched_names(port)
    other = dict(port, screen="dmd")
    assert mk.patch_file("config/asset_list.json", text.encode(), other) == (text.encode(), 0)
    assert "asset_list.json" not in mk.patched_names(other)


@pytest.mark.skipif(os.name == "nt", reason="a rename over a file and /dev/shm: the machine's side")
def test_alice_cooper_shows_the_photo_and_leaves_no_copy(proc, tmp_path, monkeypatch):
    _mk, _x, listed, tcp, sent = _alice(proc, tmp_path)
    monkeypatch.setattr(proc, "unity_client", lambda g: tcp)
    monkeypatch.setattr(proc.PhUnity, "LIST", str(listed))
    monkeypatch.setattr(proc.PhUnity, "FILE", str(tmp_path / "pad_photo.jpg"))
    s = proc.PhUnity(types.SimpleNamespace(game=None))
    s.up(b"one")
    assert (tmp_path / "pad_photo.jpg").read_bytes() == b"one"

    def up():                                                 # the player's screen, when the clearing leaves the photo there
        on = {}
        for x in sent:
            if isinstance(x, str):
                assert len(x) == 255 and x.startswith("||{")
                p = json.loads(x[2:].rstrip("#").replace("'", '"'))
                assert p["cmd"] == "APPEND_IMAGE" and p["image"] != p["name"]
                on.pop(p["name"], None)
                on[p["image"]] = int(p["x"])
            elif x[0] == "move" and x[1] in on:
                on[x[1]] = x[2]
        return [k for k, x in on.items() if -342 < x < 684 + 342]
    assert len(up()) == 1
    tcp.unload_assets()                                       # the game clears its screen: the photo is sent again
    tcp.unload_assets()
    assert sum(isinstance(x, str) for x in sent) == 3 and len(up()) == 1
    s.off()
    assert up() == []
    s.up(b"two")
    s.forget()                                                # the first one's clean-up, after the second went up
    assert (tmp_path / "pad_photo.jpg").read_bytes() == b"two"
    s.off()
    s.forget()
    assert not (tmp_path / "pad_photo.jpg").exists()


def test_alice_cooper_without_the_entry_says_so(proc, tmp_path, monkeypatch):
    _mk, _x, listed, tcp, sent = _alice(proc, tmp_path, entry=False)
    monkeypatch.setattr(proc, "unity_client", lambda g: tcp)
    monkeypatch.setattr(proc.PhUnity, "LIST", str(listed))
    s = proc.PhUnity(types.SimpleNamespace(game=None))
    with pytest.raises(ValueError, match="put the modes on the machine again"):
        s.up(b"one")
    s.off()
    assert sent == []


def test_a_box_that_cannot_be_seen_is_not_sent_to_american_pinballs_player():
    """BBQ's player draws a colour ending in 00 solid: the photo's fade ended in a black screen."""
    av = _load(os.path.join(os.path.dirname(PROC), "padapiav.py"), "padapiav_photos")
    sent = []
    screen = av.Screen(sent.extend)

    def box(alpha):
        return types.SimpleNamespace(prims=lambda: [{"kind": "Rectangle", "x": 0, "y": 0, "w": 9, "h": 9, "color": (0, 0, 0, alpha)}])
    screen.show("photos", box(255))
    screen.show("photos", box(16))
    screen.show("photos", box(0))
    assert sent[0]["Rectangle"]["fillColor"] == "000000FF" and sent[1]["setAttribute"]["fillColor"] == "00000010"
    assert sent[2]["setAttribute"] == {"id": sent[0]["Rectangle"]["id"], "enabled": False}
    screen.show("photos", box(8))                              # fading out: the same box, back
    assert sent[3]["setAttribute"] == {"id": sent[0]["Rectangle"]["id"], "enabled": True, "fillColor": "00000008"}
