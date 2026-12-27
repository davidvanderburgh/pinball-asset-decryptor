"""PAD-2562: a new draft shows the movie as a strip of film, cut into scenes that fly to the rows they were picked for."""
import json
import os
import re
import shutil
import subprocess
import threading
import time

import pytest

from pinball_decryptor.core import film_draft as fd
from tests import test_pad2299_row_slide as slide
from tests.test_pad2299_row_slide import browser, files  # noqa: F401 - fixtures
from tests.test_pad2468_film_draft import (LONG, SHOTS, Eyes, _draft, _fake_film, _make, _model, _review,  # noqa: F401
                                           film, needs_ffmpeg, open_draft, project)

JS = os.path.join(slide.WEBUI, "static", "js")


# ---------------------------------------------------------------- the scenes
def _whole(pieces, seconds):
    assert pieces[0]["from"] == 0 and pieces[-1]["to"] == pytest.approx(seconds)
    for a, b in zip(pieces, pieces[1:]):
        assert a["to"] == pytest.approx(b["from"], abs=0.002)
    assert all(p["to"] > p["from"] for p in pieces)


def test_the_scenes_are_the_whole_film_in_its_order_and_meet_at_its_cuts():
    film = _fake_film([0] * 5 + [1] * 5 + [2] * 10)             # cuts at 10.1 and 20.1, 40 seconds
    got = fd.scenes(film, [("late", 25.0), ("early", 3.0), ("mid", 14.0)])
    assert [p["key"] for p in got] == ["early", "mid", "late"]
    assert [p["at"] for p in got] == [3.0, 14.0, 25.0]
    assert [round(p["from"], 1) for p in got] == [0, 10.1, 20.1]
    _whole(got, 40)


def test_scenes_without_a_cut_between_them_meet_half_way():
    got = fd.scenes(_fake_film([0] * 20), [("a", 10.0), ("b", 20.0)])
    assert got[0]["to"] == 15.0
    _whole(got, 40)


def test_two_slots_with_the_same_part_get_a_piece_each():
    got = fd.scenes(_fake_film([0] * 20), [("a", 10.0), ("b", 10.0), ("c", 30.0)])
    assert [p["key"] for p in got] == ["a", "b", "c"]
    _whole(got, 40)
    assert got[0]["to"] - got[0]["from"] == pytest.approx(got[1]["to"] - got[1]["from"])
    assert len(fd.scenes(_fake_film([0] * 20), [("a", 10.0)])) == 1


@needs_ffmpeg
def test_the_frames_are_the_films_at_those_times(film):  # noqa: F811
    from PIL import Image
    seconds, size, box, hdr = fd.open_film(film)
    heard = []
    wanted = [(i * LONG + 1.0, box) for i in range(3)] + [(seconds + 60, box)]
    got = fd.frames(film, wanted, size, hdr, made=lambda i, p: heard.append((i, p)))
    assert got[3] == "" and sorted(heard) == [(i, got[i]) for i in range(3)]
    for path, main in zip(got, range(3)):                       # red, green, blue
        with Image.open(path) as im:
            assert max(im.size) <= 240 and im.size[0] / im.size[1] == pytest.approx(size[0] / size[1], abs=0.03)
            left = im.convert("RGB").getpixel((im.width // 8, im.height // 2))
        assert left[main] == max(left) and left[main] > 90, (SHOTS[main], left)
    before = os.stat(got[0]).st_size
    assert fd.frames(film, wanted[:3], size, hdr, cancelled=lambda: True) == got[:3]        # kept: not made again
    assert os.stat(got[0]).st_size == before
    assert fd.frames(film, [(2.5, box)], size, hdr, cancelled=lambda: True) == [""]


# ---------------------------------------------------------------- the draft
@needs_ffmpeg
def test_a_new_draft_brings_the_scenes_once_and_keeps_their_pictures(open_draft):  # noqa: F811
    w, _tab, rels = open_draft
    st = _make(w)
    strip, starts = st["fd_strip"], {r["key"]: r["start"] for r in st["fd_rows"]}
    assert len(strip["tiles"]) == fd.TILES and all(strip["tiles"])
    assert {s["key"]: s["at"] for s in strip["scenes"]} == starts and len(starts) == 3
    assert set(strip["pics"]) == set(starts) and all(os.path.isfile(p) for p in strip["pics"].values())
    w.call("video.draft_landed")
    now = w.state("video")["fd_strip"]
    assert now == {"tiles": [], "scenes": [], "pics": strip["pics"]}
    assert w.call("video.draft_another", rels["cyan"]) is True   # another place in the movie: not that picture any more
    assert set(w.state("video")["fd_strip"]["pics"]) == set(starts) - {rels["cyan"]}
    w.call("video.draft_restart")
    assert w.state("video")["fd_strip"] is None


@needs_ffmpeg
def test_scenes_wait_for_a_closed_window_and_a_kept_draft_has_none(open_draft):  # noqa: F811
    w, tab, _rels = open_draft
    Eyes.hold = threading.Event()
    w.call("video.draft_pick_film")
    w.call("video.draft_start")
    st = _draft(w, lambda d, s: s["fd_strip"] and all(s["fd_strip"]["tiles"]))
    assert st["film_draft"]["step"] == "work" and not st["fd_strip"]["scenes"]      # the strip is there while it is read
    w.call("video.draft_hide")
    Eyes.hold.set()
    st = _draft(w, _review)
    assert not st["film_draft"]["open"] and len(st["fd_strip"]["scenes"]) == 3
    w.call("video.draft_open", "mp4")
    assert len(w.state("video")["fd_strip"]["scenes"]) == 3
    w.call("video.draft_landed")
    w.call("video.draft_hide")
    w.call("video.draft_open", "mp4")
    assert w.state("video")["fd_strip"]["scenes"] == []
    w.run(tab._fd_end)                                          # as when the app is closed: the project keeps the draft
    w.call("video.draft_open", "mp4")
    st = w.state("video")
    assert st["film_draft"]["step"] == "review" and st["fd_rows"] and st["fd_strip"] is None


@needs_ffmpeg
def test_cancel_takes_the_strip_away(open_draft):  # noqa: F811
    w, _tab, _rels = open_draft
    Eyes.hold = threading.Event()
    w.call("video.draft_pick_film")
    w.call("video.draft_start")
    _draft(w, lambda d, s: s["fd_strip"] and any(s["fd_strip"]["tiles"]))
    assert w.call("video.draft_cancel") is True
    Eyes.hold.set()
    time.sleep(0.5)
    w.drain()
    st = w.state("video")
    assert st["film_draft"]["step"] == "pick" and st["fd_strip"] is None


@needs_ffmpeg
def test_a_draft_is_made_when_the_strip_cannot_be(open_draft, monkeypatch):  # noqa: F811
    w, _tab, _rels = open_draft

    def broken(*a, **k):
        raise OSError("no room")
    monkeypatch.setattr(fd, "frames", broken)
    st = _make(w)
    assert len(st["fd_rows"]) == 3 and st["fd_strip"] is None


# ---------------------------------------------------------------- the numbers of the animation
def _node(code):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs node")
    with open(os.path.join(JS, "core", "filmcut.js"), encoding="utf-8") as f:
        text = f.read()
    assert not re.search(r"^import ", text, re.M)
    out = subprocess.run([node, "--input-type=module", "-e", text + "\nconsole.log(JSON.stringify(%s));" % code],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr[-1500:]
    return json.loads(out.stdout)


SCENES = """Array.from({length: 12}, (_, i) => ({ key: "k" + i, at: i * 10 + 1, from: i ? i * 10 : 0, to: i * 10 + 10 }))"""


def test_scenes_out_of_view_leave_their_film_to_their_neighbours():
    got = _node("inView(%s, ['k9', 'k2', 'k5', 'other'])" % SCENES)
    assert [(s["key"], s["from"], s["to"]) for s in got] == [("k2", 0, 50), ("k5", 50, 90), ("k9", 90, 120)]
    assert _node("inView(%s, ['other'])" % SCENES) == []


@pytest.mark.parametrize("n,width,height", [(1, 1180, 290), (5, 1180, 290), (12, 1180, 290), (12, 560, 200), (4, 300, 90)])
def test_the_pieces_fill_the_strip_and_the_scenes_fit_beside_each_other(n, width, height):
    got = _node("layout(%s.slice(0, %d), %d, %d)" % (SCENES, n, width, height))
    assert got[0]["x"] == 0 and got[-1]["x"] + got[-1]["w"] == pytest.approx(width)
    assert all(a["x"] + a["w"] == pytest.approx(b["x"]) for a, b in zip(got, got[1:]))
    assert all(a["cx"] + a["cw"] < b["cx"] for a, b in zip(got, got[1:]))
    assert got[0]["cx"] >= -0.01 and got[-1]["cx"] + got[-1]["cw"] <= width + 0.01
    assert all(p["cy"] >= -0.01 and p["cy"] + p["ch"] <= height + 0.01 and p["w"] >= 14 for p in got)


def test_a_very_short_scene_still_gets_a_piece_to_see():
    got = _node("layout([{ from: 0, to: 0.01 }, { from: 0.01, to: 7000 }], 1180, 290)")
    assert got[0]["w"] >= 14


@pytest.mark.parametrize("n", [1, 2, 5, 12])
def test_it_is_over_in_about_three_seconds(n):
    t = _node("timing(%d)" % n)
    assert len(t["cuts"]) == n - 1 and len(t["fly"]) == n
    assert t["cuts"] == sorted(t["cuts"]) and all(c + 160 <= t["part"] + 0.01 for c in t["cuts"])
    assert t["part"] < t["go"] == t["fly"][0] and t["end"] <= 3200


def test_a_flight_ends_exactly_on_the_rows_picture():
    got = _node("flight({ x: 500, y: 80, w: 200, h: 113.6 }, { x: 110, y: 400, w: 88, h: 50 })")
    assert got[0]["transform"] == "translate(500.00px,80.00px) scale(1.0000,1.0000)"
    assert got[-1]["transform"] == "translate(110.00px,400.00px) scale(0.4400,0.4401)"


# ---------------------------------------------------------------- the window in a browser
PAGE = """<!doctype html><link rel="stylesheet" href="/static/css/app.css"><body><div id="app"></div>
<script type="module">
import { html, render } from "/static/js/core/ui.js";
import { FilmDraftModal } from "/static/js/tabs/film_draft.js";
const N = 40, key = (i) => "video/clip" + i + ".mp4";
const rows = Array.from({ length: N }, (_, i) => ({ key: key(i), name: "clip" + i, stock: "s" + i, seconds: 3, sure: "good",
  start: ((i * 7) % 12) * 10 + 1, end: 4, n: 0, of: 3, w: 1360, h: 768, sound: false }));
const scenes = Array.from({ length: 12 }, (_, i) => i).sort((a, b) => rows[a].start - rows[b].start)
  .map((r, i) => ({ key: key(r), at: rows[r].start, from: i * 10, to: i * 10 + 10 }));
const pics = Object.fromEntries(scenes.map((s) => [s.key, "pic-" + s.key]));
const d = { open: true, step: "review", film: { name: "m" }, songs: [], pct: 0, text: "", made: 0, of: N, error: "", note: "" };
window.show = (more, strip) => render(html`<${FilmDraftModal} d=${{ ...d, ...more }} rows=${rows} songs=${[]} left=${[]} keep=${{}} files=${{}}
  strip=${strip} proxyFormat=${() => "mp4"} />`, document.getElementById("app"));
window.whole = { tiles: Array.from({ length: 14 }, (_, i) => "tile" + i), scenes, pics };
window.log = [];
// where every flying scene is, against the picture of its row, frame by frame
window.watch = () => { const last = {}; window.last = last; const go = () => {
  for (const c of document.querySelectorAll(".fc-card")) {
    const row = document.querySelector(`[data-rk="${CSS.escape(c.dataset.key)}"] .fd-movie`);
    if (!row) continue;
    const a = c.getBoundingClientRect(), b = row.getBoundingClientRect();
    last[c.dataset.key] = [a.x - b.x, a.y - b.y, a.width - b.width, a.height - b.height].map((v) => Math.round(v * 10) / 10);
  }
  requestAnimationFrame(go); }; go(); };
window.now = () => ({ stage: document.querySelectorAll(".fc-stage").length, hidden: document.querySelectorAll(".fd-movie.wait").length,
  pics: [...document.querySelectorAll(".fd-movie")].filter((e) => e.style.backgroundImage.includes("pic-")).length,
  buttons: getComputedStyle(document.querySelector(".fd-side2")).visibility });
window.ready_ = true;
</script>"""
PIXEL = ('<svg xmlns="http://www.w3.org/2000/svg" width="160" height="90"><rect width="160" height="90" fill="#486"/></svg>')


@pytest.fixture
def window(browser, files, monkeypatch):  # noqa: F811
    monkeypatch.setattr(slide, "PAGE", PAGE)
    pages = []

    def make(motion="no-preference"):
        page = browser.new_context(reduced_motion=motion, viewport={"width": 1400, "height": 900}).new_page()
        page.errors, page.calls = [], []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.add_init_script(slide.INIT)
        page.route(re.compile(r"/(media|clip)\?"), lambda r: r.fulfill(content_type="image/svg+xml", body=PIXEL))

        def rpc(route):
            page.calls.append(route.request.post_data or route.request.url)
            route.fulfill(content_type="application/json", body='{"ok": true, "result": true}')
        page.route(re.compile(r"/api$"), rpc)
        page.goto(files)
        page.wait_for_function("window.ready_ === true", timeout=15000)
        pages.append(page)
        return page
    yield make
    for p in pages:
        assert not p.errors
        p.context.close()


def _landed(page):
    return sum("draft_landed" in c for c in page.calls)


def test_every_scene_lands_on_the_picture_of_its_own_row(window):
    page = window()
    page.evaluate("() => { show({}, whole); watch(); }")
    page.wait_for_function("document.querySelectorAll('.fc-card').length > 3")
    during = page.evaluate("now()")
    assert during["stage"] == 1 and during["hidden"] > 3 and during["buttons"] == "hidden"
    page.wait_for_function("!document.querySelector('.fc-stage')", timeout=9000)
    last, after = page.evaluate("window.last"), page.evaluate("now()")
    assert len(last) > 3
    for key, off in last.items():                               # the last frame before it is taken away
        assert all(abs(v) <= 1.5 for v in off), (key, off)
    assert after["hidden"] == page.evaluate("document.querySelectorAll('.fd-movie').length") - after["pics"]
    assert after["pics"] >= len(last) and after["buttons"] == "visible"
    page.wait_for_timeout(100)
    assert _landed(page) == 1


def test_a_press_ends_it_at_once_and_still_does_its_job(window):
    page = window()
    page.evaluate("() => show({}, whole)")
    page.wait_for_function("document.querySelectorAll('.fc-piece').length > 3")
    page.locator(".fd-bar button", has_text="Kept").click()
    page.wait_for_function("!document.querySelector('.fc-stage')", timeout=400)
    page.wait_for_timeout(100)
    assert page.locator(".fd-none").count() == 1 and _landed(page) == 1        # the list shows the kept ones: none


def test_a_window_closed_half_way_does_not_play_again(window):
    page = window()
    page.evaluate("() => show({}, whole)")
    page.wait_for_function("document.querySelectorAll('.fc-piece').length > 3")
    page.evaluate("() => show({ step: 'pick' }, null)")
    page.wait_for_timeout(200)
    assert _landed(page) == 1 and page.locator(".fc-stage").count() == 0


@pytest.mark.parametrize("how", ["still", "reduce"])
def test_nothing_moves_when_less_motion_is_asked_for(window, how):
    page = window(motion="reduce" if how == "reduce" else "no-preference")
    if how == "still":                                          # what the app's page is marked with (main.js, wantsStill)
        page.evaluate("document.documentElement.classList.add('still')")
    page.evaluate("() => { show({}, whole); window.first = now(); }")
    page.wait_for_timeout(200)
    first, now = page.evaluate("window.first"), page.evaluate("now()")
    assert first["stage"] == now["stage"] == 0 and now["pics"] > 3 and now["buttons"] == "visible"
    assert _landed(page) == 1


def test_a_draft_without_scenes_is_just_the_list(window):
    page = window()
    page.evaluate("() => show({}, null)")
    page.wait_for_timeout(150)
    assert page.evaluate("now()")["stage"] == 0 and _landed(page) == 0


def test_the_strip_fills_while_the_movie_is_read_and_songs_have_none(window):
    page = window()
    page.evaluate("() => show({ step: 'work', pct: 25 }, { ...whole, scenes: [], tiles: whole.tiles.map((t, i) => (i < 5 ? t : null)) })")
    assert page.locator(".fd-work .fc-tile").count() == 14 and page.locator(".fd-work .fc-tile img").count() == 5
    assert "0.75" in page.locator(".fc-unread").get_attribute("style")
    page.evaluate("() => show({ step: 'work', pct: 25, film: null }, null)")
    assert page.locator(".fc-strip").count() == 0
