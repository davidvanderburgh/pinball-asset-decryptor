"""PAD-2467: the players' names on the P-ROC games (Spooky, American Pinball, Dutch Pinball): padmodes_proc.py's feed
against a server that answers as the app does, with the panel and the mixer looked at in place of a game's."""
import http.server
import importlib.util
import json
import os
import sys
import struct
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROC = os.path.join(ROOT, "tools", "spooky_emu", "modes", "proc", "padmodes_proc.py")


def _wav(frames, chans=1):
    n = frames * 2 * chans
    return (b"RIFF" + struct.pack("<I", 36 + n) + b"WAVEfmt " + struct.pack(
        "<IHHIIHH", 16, 1, chans, 22050, 44100 * chans, 2 * chans, 16) + b"data" + struct.pack("<I", n) + b"\1\2" * (n // 2))


class _App:
    """The app: answers a live event that asks for names, and hands out their voices."""
    def __init__(self, names, levels=None):
        app = self
        self.levels, self.asked = levels, []            # PAD-2690: each one's handicap, for a game that asks
        self.names, self.posts, self.gets, self.wav, self.wait = names, [], [], _wav(2205), 0.0

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode())
                app.posts.append((self.headers.get("X-PAD-Names"), body))
                app.asked.append(self.headers.get("X-PAD-Levels"))
                time.sleep(app.wait)
                if app.names and self.headers.get("X-PAD-Names"):
                    plain = [n.replace("ë", "e") for n in app.names]
                    doc = {"rev": 9, "names": app.names, "show": plain, "voice": "/names/voice/9/"}
                    if app.levels is not None and app.asked[-1]:
                        doc["levels"] = app.levels
                    self.answer(200, json.dumps(doc, ensure_ascii=False).encode())
                else:
                    self.answer(204, b"")

            def do_GET(self):
                app.gets.append(self.path)
                self.answer(404 if self.path.endswith("/2") else 200, app.wav)

            def answer(self, code, data):
                self.send_response(code)
                if data:
                    self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture
def proc(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("padmodes_names", PROC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.said, mod.lines = [], []
    mod.log = mod.lines.append          # for good: a report still being tried outlives the test, and would log beside the source
    monkeypatch.setattr(mod, "play_voice", lambda path, key: mod.said.append(open(path, "rb").read()) or 0.1)
    monkeypatch.setattr(mod, "panel_layer", lambda g, m, secs, scr=None: (m["title"], m["total"]))
    monkeypatch.setattr(mod, "unity_client", lambda g: None)
    monkeypatch.setattr(mod.Names, "BANNER", 0.3)
    return mod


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
    score = 0


class _Game:
    def __init__(self):
        self.players, self.current_player_index, self.ball, self.modes = [], 0, 0, []


def _wait(rt, pred, secs=4):
    end = time.time() + secs
    while time.time() < end:
        rt.mode_tick()
        if pred():
            return True
        time.sleep(0.02)
    return False


def _start(proc, tmp_path, app):
    (tmp_path / "scorefeed.cfg").write_text("feed http://127.0.0.1:%d/scores\nlive\n" % app.srv.server_port)
    fd = proc.make_feed(str(tmp_path))
    g = _Game()
    g.players = [_P() for _ in range(4)]
    return fd, g, proc._runtime_class(_Mode)(g, [], {})


def _ball(g, rt, p, n=1):
    g.current_player_index, g.ball = p - 1, n
    rt.evt_ball_starting()


def test_each_turn_shows_and_speaks_the_right_name(proc, tmp_path):
    app = _App(["Ann", "Bob", "Zoë", ""])
    fd, g, rt = _start(proc, tmp_path, app)
    rt.evt_game_starting()
    seen = []
    for p in (1, 1, 2, 3, 4, 1):
        _ball(g, rt, p)
        _wait(rt, lambda: rt.layer is not None, 0.6 if seen else 2)
        seen.append(rt.layer)
        assert _wait(rt, lambda: rt.layer is None)
    assert seen == [("PLAYER 1", "Ann"), None, ("PLAYER 2", "Bob"), ("PLAYER 3", "Zoe"), None, ("PLAYER 1", "Ann")]
    assert len(proc.said) == 3 and set(proc.said) == {app.wav}          # Bob's voice is a 404: shown only
    assert app.gets == ["/names/voice/9/1", "/names/voice/9/2", "/names/voice/9/3"]
    rt.evt_game_ending()
    assert _wait(rt, lambda: any("event" not in b for _h, b in app.posts))
    assert app.posts[-1][0] is None and app.posts[-1][1]["names"] == ["Ann", "Bob", "Zoë", ""]
    assert all(h == "plain" for h, _b in app.posts[:-1])


def test_the_name_is_larger_than_its_label_on_a_solid_box(proc):
    cfg = proc.NAME_PANEL
    title, value = proc.place(cfg, "title_at"), proc.place(cfg, "value_at")
    assert value[3] >= 2 * title[3] and title[1] + title[3] <= value[1]
    assert proc.colour(cfg["panel_color"]) == (0, 0, 0, 255)


def test_no_names_and_an_app_that_is_away_show_nothing(proc, tmp_path):
    app = _App([])
    fd, g, rt = _start(proc, tmp_path, app)
    fd.names.got = {"rev": 1, "names": [u"Old"], "show": ["Old"], "voice": "", "wavs": {}}      # of the last game
    rt.evt_game_starting()
    _ball(g, rt, 1)
    assert not _wait(rt, lambda: rt.layer is not None, 0.5) and fd.names.got is None
    assert "names" not in app.posts[-1][1] or app.posts[-1][1]["names"] != [""]
    app.srv.shutdown()
    app.srv.server_close()
    fd.names.got = {"rev": 1, "names": [u"Old"], "show": ["Old"], "voice": "", "wavs": {}}
    rt.evt_game_ending()
    rt.evt_game_starting()
    _ball(g, rt, 1)
    assert not _wait(rt, lambda: rt.layer is not None, 3) and not proc.said


@pytest.mark.parametrize("body", [b"", b"{", b"[]", b'{"rev":1}', b'{"rev":0,"names":["A"]}', b'{"rev":1,"names":[""]}',
                                  b'{"rev":1,"names":"A"}', b'{"rev":"x","names":["A"]}', b"\xff\xfe", b'{"rev":1,"names":[3]}'])
def test_an_answer_that_is_none_is_no_names(proc, body):
    assert proc.Names.read(body) is None


def test_a_voice_only_from_the_feeds_own_server_and_only_a_voice(proc):
    for path in ("http://1.2.3.4/names/voice/1/", "/names/voice/../1/", "/names/voice/1/\n", 5):
        got = proc.Names.read(json.dumps({"rev": 1, "names": ["A"], "voice": path}).encode())
        assert got["voice"] == ""
    path, secs = proc.Names.keep(_wav(22050 * 5), 1)
    assert secs == 3.0 and os.path.getsize(path) == 44 + 22050 * 6
    os.remove(path)
    for bad in (b"junk", _wav(100, 2), _wav(0)):
        with pytest.raises(Exception):
            proc.Names.keep(bad, 1)


def test_a_voice_is_read_by_a_python_with_no_wave_module(proc, monkeypatch):
    """Dutch Pinball's own Python has none: every voice failed there and no name was spoken."""
    data = _wav(2205)
    monkeypatch.setitem(sys.modules, "wave", None)
    path, secs = proc.Names.keep(data, 2)
    with open(path, "rb") as f:
        assert f.read() == data and round(secs, 2) == 0.1
    os.remove(path)
