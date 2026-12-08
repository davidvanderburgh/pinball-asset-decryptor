"""PAD-1978: the playfield page's PLAY & FILM helpers (tools/spike2_emu/pfplay.py) -
films saved a chunk at a time, the auto-player's log as one-line captions, and the
auto-player process stopped through its stop file."""
import base64
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(os.path.dirname(HERE), "tools", "spike2_emu")
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import pfplay  # noqa: E402


def _b(data):
    return base64.b64encode(data).decode("ascii")


def test_film_saves_chunks_in_order(tmp_path):
    f = pfplay.Film("Godzilla", folder=str(tmp_path))
    name = f.begin("video/mp4;codecs=avc1")
    assert name.startswith("Godzilla ") and name.endswith(".mp4") and f.on
    assert f.chunk(0, _b(b"abc"))
    assert not f.chunk(2, _b(b"zzz"))      # one went missing: refused, not written
    assert f.chunk(1, _b(b"def"))
    path = f.end()
    assert not f.on and path == f.path
    assert open(path, "rb").read() == b"abcdef"
    assert not [p for p in os.listdir(tmp_path) if p.endswith(".part")]


def test_film_with_nothing_recorded_is_not_kept(tmp_path):
    f = pfplay.Film("X", folder=str(tmp_path))
    f.begin("video/mp4")
    assert f.end() is None
    assert os.listdir(tmp_path) == []
    assert f.end() is None                 # nothing on: still None
    assert not f.chunk(0, _b(b"a"))


def test_film_cancel_and_webm_without_ffmpeg(tmp_path, monkeypatch):
    monkeypatch.setattr(pfplay, "find_ffmpeg", lambda: None)
    f = pfplay.Film("X", folder=str(tmp_path))
    f.begin("video/webm;codecs=vp9")
    f.chunk(0, _b(b"1"))
    f.cancel()
    assert os.listdir(tmp_path) == [] and not f.on
    f.begin("video/webm")
    f.chunk(0, _b(b"12"))
    assert f.end().endswith(".webm")       # no ffmpeg: kept as it came


def test_film_name_is_safe():
    t = time.mktime((2026, 12, 7, 14, 5, 9, 0, 0, -1))
    assert pfplay.film_name('Star Wars: "Pro"/LE', "mp4", t) == "Star Wars Pro LE 2026-12-07 14.05.09.mp4"
    assert pfplay.film_name("", "webm", t).startswith("Playfield ")


def test_captions():
    c = pfplay.caption
    assert c("auto: plunge") == "Plunged the ball"
    assert c("12.5 auto: shot 3: left_ramp") == "Shot 3: left ramp"
    assert c("auto: ball 2 missed on the left flipper") == "Missed: the ball drained"
    assert c("auto: starting a game") == "Starting a game"
    assert c("auto: waiting for a ball (start a game)") == "Waiting for a ball: start a game"
    assert c("auto: stopped") == "Stopped"
    assert c("auto: 18 shots, 3 missed, 3 plunged; left_ramp 4") == "Done: 18 shots, 3 missed"
    assert c("ball 1 in play") is None
    assert c("auto: something else") is None


def test_autoproc_stops_through_its_stop_file(tmp_path):
    stop = str(tmp_path / "padauto.stop")
    child = ("import os,sys,time\n"
             "print('auto: starting a game', flush=True)\n"
             "while not os.path.exists(sys.argv[1]): time.sleep(0.05)\n"
             "print('auto: stopped', flush=True)\n")
    lines, ends = [], []
    p = pfplay.AutoProc([sys.executable, "-c", child, stop], stop,
                        on_line=lines.append, on_end=ends.append, grace=10)
    p.start()
    t = time.time() + 10
    while not lines and time.time() < t:
        time.sleep(0.05)
    assert p.running() and lines == ["auto: starting a game"]
    assert p.stop()
    while not ends and time.time() < t:
        time.sleep(0.05)
    assert ends == [0] and lines[-1] == "auto: stopped" and not p.running()
    assert not p.stop()                    # already gone


class _Srv:
    """The page server's state the PLAY & FILM handlers use, without a rig."""

    def __init__(self, pf, tmp_path, cmd):
        import threading
        self.lock = threading.RLock()
        self.auto, self._auto_text = None, ""
        self.film = pfplay.Film("Godzilla Pro", folder=str(tmp_path))
        self.events = []
        self._cmd = cmd
        self._stop = str(tmp_path / "padauto.stop")
        for name in ("play_dyn", "_play_said", "api_auto", "_auto_line", "_auto_end", "api_film"):
            setattr(self, name, getattr(pf.Playfield, name).__get__(self))

    def routes_file(self):
        return "godzilla_pro.json"

    def auto_stop_file(self):
        return self._stop

    def auto_cmd(self, stop):
        return self._cmd + [stop]

    def publish(self, etype, data):
        self.events.append((etype, dict(data)))


def _until(cond, s=10):
    t = time.time() + s
    while not cond() and time.time() < t:
        time.sleep(0.05)
    return cond()


def test_page_auto_play_and_stop(tmp_path):
    pf = __import__("pytest").importorskip("playfield")
    child = ("import os,sys,time\n"
             "print('auto: starting a game', flush=True)\n"
             "print('auto: shot 1: left_ramp', flush=True)\n"
             "while not os.path.exists(sys.argv[1]): time.sleep(0.05)\n"
             "print('auto: stopped', flush=True)\n")
    s = _Srv(pf, tmp_path, [sys.executable, "-c", child])
    assert s.api_auto(True)
    assert _until(lambda: s._auto_text == "Shot 1: left ramp")
    p = s.play_dyn()
    assert p["auto"] and p["on"] and p["starts"] is True
    assert s.events[-1][0] == "play"
    assert s.api_auto(False)
    assert _until(lambda: not s.play_dyn()["on"] and s._auto_text == "Stopped")


def test_page_auto_play_error_is_said(tmp_path):
    pf = __import__("pytest").importorskip("playfield")
    s = _Srv(pf, tmp_path, [sys.executable, "-c", "import sys; sys.exit(3)"])
    assert s.api_auto(True)
    assert _until(lambda: "error" in s._auto_text)


def test_page_film_calls(tmp_path):
    pf = __import__("pytest").importorskip("playfield")
    s = _Srv(pf, tmp_path, [])
    name = s.api_film("begin", "video/mp4;codecs=avc1")
    assert s.play_dyn()["filming"]
    assert s.api_film("chunk", 0, _b(b"film"))
    path = s.api_film("end")
    assert os.path.basename(path) == name and open(path, "rb").read() == b"film"
    p = s.play_dyn()
    assert not p["filming"] and p["film"] == name and p["films"] == str(tmp_path)
