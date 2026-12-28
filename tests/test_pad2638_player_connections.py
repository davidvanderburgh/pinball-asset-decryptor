"""PAD-2638: replacing a few sounds and clips froze the app.  Paused players held every connection the window has to the
app's server, so no click arrived; and each picked clip was measured on the thread every tab waits for."""
import contextlib
import http.client
import os
import shutil
import subprocess
import threading
import time
import types
from urllib.parse import quote

import pytest

from pinball_decryptor.webui import server
from pinball_decryptor.webui.loop import UiLoop
from pinball_decryptor.webui.tabs import video
from pinball_decryptor.webui.video_undo import UndoMixin, undoable

JS = os.path.join(server.STATIC_DIR, "js")
CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0 Safari/537.36 Edg/143.0"
SAFARI = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko)"
PIECE = server.MEDIA_PIECE


@pytest.fixture
def ask():
    srv = server._Server(("127.0.0.1", 0), server._Handler)
    srv.pad = types.SimpleNamespace(token="tok")
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def go(path, rng=None, agent=CHROME):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
        c.request("GET", "/media?t=tok&p=" + quote(str(path)), headers={"User-Agent": agent, **({"Range": rng} if rng else {})})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, r.getheader("Content-Range"), body
    yield go
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def clip(tmp_path):
    p = tmp_path / "clip.mp4"
    p.write_bytes(bytes(range(251)) * 5000)         # 1.2 MB: two pieces and a bit
    assert 2 * PIECE < p.stat().st_size < 3 * PIECE
    return p


def test_a_player_gets_a_piece_and_asks_on(ask, clip):
    data, size, got = clip.read_bytes(), clip.stat().st_size, b""
    while len(got) < size:
        status, rng, body = ask(clip, "bytes=%d-" % len(got))
        assert status == 206 and 0 < len(body) <= PIECE
        assert rng == "bytes %d-%d/%d" % (len(got), len(got) + len(body) - 1, size)
        got += body
    assert got == data


def test_a_named_end_another_engine_and_a_plain_request_get_all_they_asked(ask, clip):
    data = clip.read_bytes()
    assert ask(clip, "bytes=10-%d" % (len(data) - 1))[2] == data[10:]
    assert ask(clip, "bytes=0-", SAFARI)[2] == data
    assert ask(clip)[::2] == (200, data)


@pytest.fixture
def pick(monkeypatch, tmp_path):
    """``pick(during)``: _read_first on a real loop, a slow ffprobe behind it, *during* run on the loop meanwhile."""
    from pinball_decryptor.core import video as core
    mine, stock = tmp_path / "mine.mp4", tmp_path / "stock.mp4"
    mine.write_bytes(b"1")
    stock.write_bytes(b"22")
    go_on, asked = threading.Event(), []

    def info(p):
        asked.append((os.path.basename(p), threading.current_thread().name))
        go_on.wait(5)
    monkeypatch.setattr(core, "detect_video_info", info)
    monkeypatch.setattr(core, "probe_duration", lambda p: 3.0)
    loop = UiLoop()
    loop.start()
    tab = types.SimpleNamespace(_scan_dir="a", _by_rel={"r": 1}, _secs={}, _file_key=video.VideoTab._file_key,
                                _u_apart=contextlib.nullcontext, _stock_path=lambda rel: str(stock), ctx=types.SimpleNamespace(loop=loop))
    tab._secs_of = types.MethodType(video.VideoTab._secs_of, tab)
    out = []

    def run(during=lambda tab: None):
        t = threading.Thread(target=lambda: out.append(loop.call(video.VideoTab._read_first, tab, "r", str(mine))))
        t.start()
        end = time.monotonic() + 5
        while not asked and time.monotonic() < end:
            time.sleep(0.01)
        loop.call(during, tab, timeout=3)           # answered while ffprobe is still at it
        assert not out
        go_on.set()
        t.join(5)
        return out[0], asked, tab
    yield run
    go_on.set()
    loop.stop()


def test_a_slow_ffprobe_holds_no_tab(pick):
    ok, asked, tab = pick()
    assert ok is True
    assert asked == [("mine.mp4", "video-pick"), ("stock.mp4", "video-pick")]
    assert sorted(tab._secs.values()) == [3.0, 3.0]             # what the questions after it find


def test_a_pick_is_dropped_when_the_project_changed_meanwhile(pick):
    assert pick(lambda tab: setattr(tab, "_scan_dir", "b"))[0] is False


def test_a_change_made_during_the_wait_is_an_undo_step_of_its_own():
    class Tab(UndoMixin):
        def __init__(self):
            self.picks, self.steps, self._u_busy, self._u_before = {}, [], False, None

        def _u_picks(self):
            return dict(self.picks)

        def _u_note(self, one, _many, before):
            self.steps.append((one, sorted(set(self.picks) - set(before))))

        @undoable("other")
        def other(self):
            self.picks["b"] = 1

        @undoable("pick")
        def pick(self):
            with self._u_apart():
                self.other()
            self.picks["a"] = 1

    tab = Tab()
    tab.pick()
    assert tab.steps == [("other", ["b"]), ("pick", ["a"])] and tab._u_busy is False


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_a_player_that_left_the_page_is_emptied(tmp_path):
    with open(os.path.join(JS, "core", "letgo.js"), encoding="utf-8") as f:
        src = f.read()
    (tmp_path / "t.mjs").write_text(src + """
let seen; globalThis.MutationObserver = class { constructor(f) { seen = f; } observe() {} };
const real = setTimeout; globalThis.setTimeout = (f) => real(f, 0);
const player = (isConnected) => ({ nodeType: 1, isConnected, src: true, log: [], matches: () => true, pause() { this.log.push("pause"); },
  hasAttribute() { return this.src; }, removeAttribute() { this.src = false; }, load() { this.log.push("load"); } });
const gone = player(false), inside = player(false), moved = player(true);
startLetGo({});
seen([{ removedNodes: [gone, { nodeType: 3 }, { nodeType: 1, matches: () => false, querySelectorAll: () => [inside] }, moved] }]);
await new Promise((ok) => real(ok, 20));
if (gone.src || inside.src || !moved.src) throw new Error("wrong players emptied");
if (gone.log.join() !== "pause,load" || moved.log.length) throw new Error("not let go: " + gone.log);
""", encoding="utf-8")
    run = subprocess.run(["node", str(tmp_path / "t.mjs")], capture_output=True, text=True, encoding="utf-8")
    assert run.returncode == 0, run.stderr
