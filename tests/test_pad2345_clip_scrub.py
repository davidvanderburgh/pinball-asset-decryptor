"""PAD-2345: a clip follows the pointer over its Video row.

core/clip_strip.py makes the pictures, GET /clip serves them, webui/clip_hover.py says which files a row stands for,
js/core/clipscrub.js shows them (in a real browser, on a bare page with a stand-in service).
"""

import functools
import http.client
import http.server
import io
import json
import os
import subprocess
import threading
import time
import types
from urllib.parse import parse_qs, quote, urlparse

import pytest

pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from pinball_decryptor.core import clip_strip, staged_originals, thumb_cache, video  # noqa: E402
from pinball_decryptor.webui import server  # noqa: E402
from tests.test_pad2299_row_slide import WEBUI, _Files, browser  # noqa: E402,F401
from tests.test_webui_video import _mine, _project, _scan  # noqa: E402
from tests.webui_harness import web_app  # noqa: E402

N = clip_strip.N
FFMPEG = video.find_ffmpeg()
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="no ffmpeg")


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    folder = tmp_path / "clips"
    monkeypatch.setenv("PAD_CLIP_CACHE", str(folder))
    monkeypatch.setattr(clip_strip, "_trimmed", True)
    monkeypatch.setattr(clip_strip, "_failed", {})
    return folder


def opened(data):
    im = Image.open(io.BytesIO(data))
    im.load()
    return im.convert("RGB")


def clip(path, greys, fps=10, size="320x180"):
    """A clip whose frame *i* is plain grey ``greys[i]``."""
    w, h = (int(x) for x in size.split("x"))
    raw = b"".join(bytes([g]) * (w * h) for g in greys)
    subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", size, "-r", str(fps), "-i", "-",
                    "-c:v", "mpeg4", "-q:v", "2", str(path)], input=raw, check=True, timeout=60)
    return str(path)


def cells(data):
    im = opened(data)
    w = im.width // N
    assert im.width == w * N
    return [im.getpixel((w * k + w // 2, im.height // 2))[0] for k in range(N)]


# ---- the pictures ------------------------------------------------------------------------------------------------
@needs_ffmpeg
def test_the_sheet_goes_from_the_first_frame_to_the_last(tmp_path):
    greys = [20 + 4 * i for i in range(50)]
    p = clip(tmp_path / "a.mp4", greys)
    assert opened(clip_strip.first(p, 160, 160)).size == (160, 90)
    got = cells(clip_strip.strip(p, 160, 160))
    assert abs(got[0] - greys[0]) <= 4 and abs(got[-1] - greys[-1]) <= 4
    assert got == sorted(got)
    want = [greys[min(49, round(k * 50 / (N - 1)))] for k in range(N)]
    assert max(abs(g - x) for g, x in zip(got, want)) <= 8


@needs_ffmpeg
def test_a_long_clip_is_read_in_places_and_shows_the_same(tmp_path, monkeypatch):
    greys = [20 + 4 * i for i in range(50)]
    p = clip(tmp_path / "a.mp4", greys)
    monkeypatch.setattr(clip_strip, "LONG", 1.0)
    monkeypatch.setattr(clip_strip, "_decode", None)
    got = cells(clip_strip.strip(p, 160, 160))
    assert abs(got[0] - greys[0]) <= 4 and abs(got[-1] - greys[-1]) <= 8 and got == sorted(got)


@needs_ffmpeg
@pytest.mark.parametrize("greys", [[90], [40, 200], [30, 90, 150]])
def test_a_clip_of_a_few_frames_fills_the_sheet(tmp_path, greys):
    got = cells(clip_strip.strip(clip(tmp_path / "a.mp4", greys), 160, 160))
    assert abs(got[0] - greys[0]) <= 4 and abs(got[-1] - greys[-1]) <= 4


@needs_ffmpeg
def test_made_once_and_again_when_the_file_changes(tmp_path, monkeypatch):
    p = clip(tmp_path / "a.mp4", [40] * 5)
    one = clip_strip.first(p, 160, 160)
    with monkeypatch.context() as m:
        m.setattr(clip_strip, "_first", None)
        assert clip_strip.first(p, 160, 160) == one
    clip(p, [200] * 6)
    assert abs(opened(clip_strip.first(p, 160, 160)).getpixel((80, 45))[0] - 200) <= 4


def test_a_broken_clip_gives_nothing_and_is_not_tried_over_and_over(tmp_path, monkeypatch):
    p = tmp_path / "bad.mp4"
    p.write_bytes(b"\0" * 5000)
    assert clip_strip.first(str(p), 160, 160) is None and clip_strip.strip(str(p), 160, 160) is None
    monkeypatch.setattr(clip_strip, "_first", lambda *a: pytest.fail("tried again"))
    assert clip_strip.first(str(p), 160, 160) is None
    assert clip_strip.first(str(tmp_path / "gone.mp4"), 160, 160) is None


def test_a_makers_own_format_goes_through_its_reader(tmp_path, monkeypatch):
    asked = []

    class Reader:
        def info(self, path):
            return types.SimpleNamespace(duration=10.0)

        def frame_png(self, path, at, w, h):
            asked.append(at)
            out = io.BytesIO()
            Image.new("RGB", (160, 90), (int(at * 20), 0, 0)).save(out, "PNG")
            return out.getvalue()
    monkeypatch.setattr(video, "backend_for", lambda p: Reader())
    p = tmp_path / "a.cdmd"
    p.write_bytes(b"x")
    got = cells(clip_strip.strip(str(p), 160, 160))
    assert len(asked) == N and asked[0] == 0.0 and 9.9 < asked[-1] < 10.0
    assert abs(got[0]) <= 4 and abs(got[-1] - 199) <= 6
    assert clip_strip.first(str(p), 160, 160)


def test_a_first_frame_does_not_wait_for_sheets(tmp_path, monkeypatch):
    go = threading.Event()
    monkeypatch.setattr(clip_strip, "_strip", lambda *a: go.wait(20) and None)
    monkeypatch.setattr(clip_strip, "_first", lambda *a: b"\xff\xd8x\xff\xd9")
    files = []
    for i in range(5):
        files.append(tmp_path / ("%d.mp4" % i))
        files[-1].write_bytes(b"x")
    ts = [threading.Thread(target=clip_strip.strip, args=(str(f), 9, 9), daemon=True) for f in files]
    [t.start() for t in ts]
    got = []
    t = threading.Thread(target=lambda: got.append(clip_strip.first(str(files[0]), 9, 9)), daemon=True)
    t.start()
    t.join(10)
    go.set()
    [x.join(20) for x in ts]
    assert got == [b"\xff\xd8x\xff\xd9"]


def test_trimming_the_clips_leaves_other_files_alone(cache):
    (cache / "aa").mkdir(parents=True)
    for name in ("old.clip", "old.txt"):
        (cache / "aa" / name).write_bytes(b"x" * 100)
    thumb_cache.trim(max_bytes=0, folder=str(cache), ext=".clip")
    assert os.listdir(cache / "aa") == ["old.txt"]


# ---- the server --------------------------------------------------------------------------------------------------
def test_clip_route(tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(clip_strip, "_first", lambda p, w, h: made.append((w, h)) or b"\xff\xd8f\xff\xd9")
    monkeypatch.setattr(clip_strip, "_strip", lambda p, w, h, d: made.append((w, h, d)) or b"\xff\xd8s\xff\xd9")
    p = tmp_path / "a 100%41 é.mp4"
    p.write_bytes(b"x")
    srv = server._Server(("127.0.0.1", 0), server._Handler)
    srv.pad = types.SimpleNamespace(token="tok")
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def ask(path, extra="", token="tok", **headers):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
        c.request("GET", "/clip?t=%s&p=%s%s" % (token, quote(str(path), safe=""), extra),
                  headers={k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r, body
    try:
        r, body = ask(p, "&w=240&h=136&v=1f-2")
        assert (r.status, body, r.getheader("Content-Type")) == (200, b"\xff\xd8f\xff\xd9", "image/jpeg")
        r2, body = ask(p, "&w=240&h=136&strip=1&d=2.5&v=1f-2")
        assert (r2.status, body) == (200, b"\xff\xd8s\xff\xd9")
        assert made == [(240, 136), (240, 136, 2.5)]
        assert r.getheader("ETag") != r2.getheader("ETag")
        assert ask(p, "&w=240&h=136&strip=1", If_None_Match=r2.getheader("ETag"))[0].status == 304
        assert ask(p, "&w=240&h=136&strip=1&d=nan")[0].status == 200
        assert ask(p, token="no")[0].status == 403
        assert ask(tmp_path / "gone.mp4")[0].status == 404
        monkeypatch.setattr(clip_strip, "_first", lambda *a: None)
        assert ask(p, "&w=99&h=99")[0].status == 404            # nothing to show
    finally:
        srv.shutdown()
        srv.server_close()


# ---- which files a row stands for --------------------------------------------------------------------------------
A, B, C = "video/attract.mp4", "video/intro.mp4", "video/sub/boss.mp4"


def same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(str(b)))


def test_a_row_shows_the_files_its_players_show(tmp_path):
    proj, mine = _project(tmp_path), _mine(tmp_path)
    with web_app(tmp_path, mfr="stern") as w:
        _scan(w, proj)
        w.answers.append(str(mine))
        assert w.call("video.choose", A) is True
        # B was built: its slot holds the replacement, its snapshot the game's own clip
        staged_originals.snapshot(str(proj), B, None)
        (proj / B).write_bytes(b"built over")
        got = w.call("video.hover", [A, B, C, "nope"])
        assert same(got[A]["orig"]["path"], proj / A) and same(got[A]["rep"]["path"], mine)
        assert same(got[B]["orig"]["path"], staged_originals.snapshot_path(str(proj), B))
        assert same(got[B]["rep"]["path"], proj / B)
        assert set(got[C]) == {"orig"} and got["nope"] == {}
        for rel in (A, B):
            w.call("video.select", rel)
            w.drain()
            view = w.state("video")["preview"]
            for side in ("orig", "rep"):
                assert same(got[rel][side]["path"], view[side]["path"]), (rel, side)
        old = got[A]["rep"]["ver"]
        mine.write_bytes(b"another clip")
        assert w.call("video.hover", [A])[A]["rep"]["ver"] != old


def test_rows_in_view_are_made_ahead_until_something_else_starts(tmp_path, monkeypatch):
    from pinball_decryptor.webui.clip_hover import ClipHoverMixin
    proj = _project(tmp_path)
    done, hold = [], threading.Event()
    monkeypatch.setattr(clip_strip, "first", lambda p, w, h: done.append(("first", os.path.basename(p))))

    def strip(p, w, h, d, ahead=False):
        assert ahead
        done.append(("strip", os.path.basename(p)))
        hold.wait(10)
    monkeypatch.setattr(clip_strip, "strip", strip)

    def until(n):
        end = time.time() + 10
        while len(done) < n and time.time() < end:
            time.sleep(0.01)
        time.sleep(0.1)
        return list(done)
    tab = ClipHoverMixin()
    tab._hover_row = lambda rel: {"orig": {"path": str(proj / rel), "dur": 1.0}}
    assert set(tab.hover([A, B], 240, 136)) == {A, B} and until(0) == []      # one row asked for: nothing ahead
    assert set(tab.hover([A, B], 240, 136, True, [C])) == {A, B, C}
    got = until(4)
    # every first frame, the one of the row nearby too; one sheet at a time, none for the row nearby
    assert sorted(got) == sorted([("first", "attract.mp4"), ("first", "intro.mp4"), ("first", "boss.mp4"),
                                  ("strip", "attract.mp4")])
    tab._hover_stop()
    hold.set()
    assert len(until(5)) == 4 and tab._hv_workers == 0
    tab._running = True                                                       # a build: nothing is made ahead
    tab.hover([A, B], 240, 136, True)
    assert len(until(5)) == 4


# ---- the page ----------------------------------------------------------------------------------------------------
PAGE = """<!doctype html><link rel="stylesheet" href="/static/css/app.css">
<link rel="stylesheet" href="/static/css/tabs/video.css"><body>
<div id="app" style="height:400px;display:flex;flex-direction:column;padding-top:200px"></div>
<script type="module">
import { html, render, Table } from "/static/js/core/ui.js";
import { useLanding } from "/static/js/core/dropmotion.js";
import { useClipScrub } from "/static/js/core/clipscrub.js";
const cols = [{ key: "rel", label: "Name", width: "300px", render: (r) => r.rel }];
const rows = Array.from({ length: 300 }, (_, i) => ({ rel: "r" + i }));
const Filter = ({ id, steps }) => steps.length ? html`<svg><filter id=${id}></filter></svg>` : null;
function App({ news }) {
  const wrap = useClipScrub("video", Filter, [news]), landing = useLanding();
  return html`<div ref=${wrap} style="display:contents"><${Table} columns=${cols} rows=${rows} rowKey=${(r) => r.rel}
    landing=${landing} style="flex:1 1 auto" /></div>`;
}
window.show = (news) => render(html`<${App} news=${news} />`, document.getElementById("app"));
window.end = () => render(null, document.getElementById("app"));
show(0);
</script>"""
INIT = "Object.defineProperty(Navigator.prototype, 'webdriver', { get: () => false });"

STILL = "document.addEventListener('DOMContentLoaded', () => document.documentElement.classList.add('still'));"


class _Service(_Files):
    """r1 has a replacement, r2 has no picture, r3 has colours."""
    def do_GET(self):
        at = urlparse(self.path)
        if at.path == "/":
            return self.answer(PAGE.encode("utf-8"), "text/html; charset=utf-8")
        if at.path != "/clip":
            return http.server.SimpleHTTPRequestHandler.do_GET(self)
        q = parse_qs(at.query)
        self.server.clips.append((q["p"][0], "strip" in q))
        if q["p"][0] == "r2":
            return self.send_error(404)
        n = N if "strip" in q else 1
        im = Image.new("RGB", (240 * n, 135))
        for k in range(n):
            im.paste((k * 10, 0, 0), (240 * k, 0, 240 * k + 240, 135))
        out = io.BytesIO()
        im.save(out, "PNG")
        return self.answer(out.getvalue(), "image/png")

    def do_POST(self):
        ask = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if ask["m"] != "video.hover":
            return self.answer(b'{"ok": true, "r": null}', "application/json")
        self.server.asks.append(ask["a"])
        rels, near = ask["a"][0], (ask["a"] + [[]] * 5)[4]
        side = lambda p, look=(): {"path": p, "ver": self.server.ver, "dur": 2, "look": list(look)}   # noqa: E731
        r = {rel: {"orig": side(rel, [{"m": [1]}] if rel == "r3" else ())} for rel in rels + near}
        if "r1" in r:
            r["r1"]["rep"] = side("mine")
        return self.answer(json.dumps({"ok": True, "r": r}).encode(), "application/json")

    def answer(self, body, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _Server(http.server.ThreadingHTTPServer):
    request_queue_size = 128            # with the usual 5, a busy PC refuses some of a page's requests


@pytest.fixture
def service():
    srv = _Server(("127.0.0.1", 0), functools.partial(_Service, directory=WEBUI))
    srv.asks, srv.clips, srv.ver = [], [], "1-1"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def bare(browser, service):  # noqa: F811
    pages = []

    def go(motion="no-preference", init=INIT):
        page = browser.new_page(viewport={"width": 900, "height": 700}, reduced_motion=motion)
        pages.append(page)
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.add_init_script(init)
        page.goto("http://127.0.0.1:%d/" % service.server_port)
        page.wait_for_selector(".tr[data-rk]")
        return page
    yield go
    for p in pages:
        assert p.errors == []
        p.close()


SHEET = ".clip-scrub figure.on img[style*=translateX]"


def spot(page, rel, x=0.5):
    b = page.locator('.tr[data-rk="%s"]' % rel).bounding_box()
    s = page.locator(".scroller").bounding_box()
    return s["x"] + s["width"] * x, b["y"] + b["height"] / 2


def cell(page):
    """Which frame of the sheet is in the box."""
    return page.evaluate("""() => { const im = document.querySelector('.clip-scrub img'), b = im.parentNode;
      return Math.round((b.getBoundingClientRect().left - im.getBoundingClientRect().left) / b.getBoundingClientRect().width); }""")


def test_the_clip_follows_the_pointer_from_first_frame_to_last(bare):
    page = bare()
    page.mouse.move(*spot(page, "r0", 0.01))
    page.wait_for_selector(SHEET)
    seen = []
    for x in (0.01, 0.25, 0.5, 0.75, 0.97):
        px, py = spot(page, "r0", x)
        page.mouse.move(px, py)
        page.wait_for_timeout(60)
        b = page.locator(".clip-scrub").bounding_box()
        assert b["y"] + b["height"] <= py and b["x"] >= 0 and b["x"] + b["width"] <= 900
        seen.append(cell(page))
    assert seen[0] == 0 and seen[-1] == N - 1 and seen == sorted(seen) and abs(seen[2] - N // 2) <= 1
    assert page.locator(".clip-scrub").evaluate("(e) => getComputedStyle(e).pointerEvents") == "none"
    assert page.locator(".clip-scrub figcaption").count() == 0
    page.mouse.move(450, 5)
    page.wait_for_timeout(50)
    assert page.locator(".clip-scrub").count() == 0


def test_a_replaced_row_shows_both_and_a_clip_without_a_picture_shows_none(bare):
    page = bare()
    page.mouse.move(*spot(page, "r1"))
    page.wait_for_function("document.querySelectorAll('.clip-scrub figure.on').length === 2")
    assert page.locator(".clip-scrub figcaption").all_inner_texts() == ["Original", "Replacement"]
    page.mouse.move(*spot(page, "r2"))
    page.wait_for_timeout(300)
    assert page.locator(".clip-scrub").count() == 0
    page.mouse.move(*spot(page, "r3"))
    page.wait_for_selector(SHEET)
    assert "clip-scrub-orig" in page.locator(".clip-scrub-frame").get_attribute("style")


def test_nothing_is_asked_while_the_list_scrolls(bare, service):
    page = bare()
    page.mouse.move(*spot(page, "r0"))
    page.wait_for_selector(SHEET)
    page.evaluate("""() => { const s = document.querySelector('.scroller'); let n = 0; window.during = -1;
      window.gone = null;
      const t = setInterval(() => { s.scrollTop += 60; n += 1;
        if (n === 3) window.gone = document.querySelectorAll('.clip-scrub').length;
        if (n === 20) { clearInterval(t); window.over = true; } }, 30); }""")
    page.wait_for_timeout(200)
    asks, clips = len(service.asks), len(service.clips)
    page.wait_for_function("window.over")
    assert (len(service.asks), len(service.clips)) == (asks, clips) and page.evaluate("window.gone") == 0
    page.wait_for_selector(SHEET)                       # at rest: the row now under the pointer
    # one question for the rows in view, one more at most for the row itself
    assert 1 <= len(service.asks) - asks <= 2 and service.asks[asks][3] is True


@pytest.mark.parametrize("how", ["the PC's setting", "the app's switch"])
def test_less_motion_means_no_picture_and_no_question(bare, service, how):
    page = bare("reduce") if how == "the PC's setting" else bare(init=INIT + STILL)
    page.wait_for_timeout(800)
    for rel in ("r0", "r1", "r3"):
        page.mouse.move(*spot(page, rel))
        page.wait_for_timeout(150)
    page.evaluate("() => window.show(1)")
    page.wait_for_timeout(800)
    assert page.locator(".clip-scrub").count() == 0 and service.asks == [] and service.clips == []


def test_a_press_a_key_and_leaving_the_tab_take_it_away(bare):
    page = bare()
    for rel, act in (("r0", page.mouse.down), ("r3", lambda: page.keyboard.press("Shift")),
                     ("r4", lambda: page.evaluate("() => window.end()"))):
        page.mouse.up()
        page.mouse.move(*spot(page, rel))
        page.wait_for_selector(SHEET)
        act()
        page.wait_for_timeout(40)
        assert page.locator(".clip-scrub").count() == 0, rel


def test_a_changed_list_keeps_the_picture_unless_its_clip_changed(bare, service):
    page = bare()
    page.mouse.move(*spot(page, "r0"))
    page.wait_for_selector(SHEET)
    page.evaluate("() => { document.querySelector('.clip-scrub').dataset.old = '1'; window.show(1); }")
    page.wait_for_timeout(500)
    assert page.locator(".clip-scrub[data-old]").count() == 1
    service.ver = "2-2"
    page.evaluate("() => window.show(2)")
    page.wait_for_function("document.querySelector('.clip-scrub:not([data-old]) figure.on img[style*=translateX]')")


def test_the_first_screen_is_made_before_the_pointer_comes(bare, service):
    bare()
    end = time.time() + 5
    while not service.asks and time.time() < end:
        time.sleep(0.05)
    rels, _w, _h, ahead, near = service.asks[0]
    assert rels == [] and ahead is True and near[0] == "r0" and len(near) < 20
