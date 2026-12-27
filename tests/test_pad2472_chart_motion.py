"""PAD-2472: the Play statistics charts draw in when they are seen and change into the new numbers
(webui/static/js/core/chartmotion.js, js/tabs/playstats.js)."""

import functools
import http.server
import json
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from pinball_decryptor.core import play_stats as P
from tests.test_pad2303_reels import _Quiet, browser  # noqa: F401

STATIC = Path(__file__).resolve().parents[1] / "pinball_decryptor" / "webui" / "static"
CSS = (STATIC / "css" / "tabs" / "playstats.css").read_text(encoding="utf-8")


# ---- the line on its way -----------------------------------------------------------------------------------------------

@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_a_line_changes_into_one_with_other_games():
    src = "import { between, heightAt } from %s;\n" % json.dumps((STATIC / "js/core/chartmotion.js").as_uri()) + """
      const a = [[0, 0], [1, 1]], b = [[0, 1], [.5, 0], [1, 1]];
      console.log(JSON.stringify({ start: between(a, b, 0), half: between(a, b, .5), end: between(a, b, 1) === b,
        none: between(undefined, b, 0) === b, empty: between(a, [], .5), one: between([[.5, .4]], a, .5),
        at: [heightAt(b, .25), heightAt(b, -1), heightAt(b, 2), heightAt([[.5, .4]], .9)] }));"""
    r = subprocess.run(["node", "--input-type=module"], input=src, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got["start"] == [[0, 0], [.5, .5], [1, 1]]             # still the old line, bending where the new one will
    assert got["half"] == [[0, .5], [.5, .25], [1, 1]]
    assert got["end"] and got["none"]                             # it ends on the very numbers, no point too many
    assert got["empty"] == [] and got["one"] == [[0, .2], [.5, .45], [1, .7]]
    assert got["at"] == [.5, 1, 1, .4]


def test_what_waits_to_be_seen_is_hidden_by_one_class():
    waits = re.findall(r"\.ps-wait ([^{]+)\{([^}]*)\}", CSS)
    assert waits and all("hidden" in body or "paused" in body or "none" in body or "opacity: 0" in body for _, body in waits), waits
    for name in ("ps-draw", "ps-point", "ps-land"):
        assert "@keyframes %s" % name in CSS and re.search(r"animation: %s [^;]*var\(--dur" % name, CSS), name


# ---- the tab itself, with made-up games --------------------------------------------------------------------------------

class _Server(http.server.ThreadingHTTPServer):
    request_queue_size = 128                      # the tab asks for dozens of files at once: 5 may wait otherwise


@pytest.fixture(scope="module")
def site():
    srv = _Server(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(STATIC)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d" % srv.server_address[1]
    srv.shutdown()
    srv.server_close()


SETUP = """
async () => {
  const css = document.createElement("link"); css.rel = "stylesheet"; css.href = "/css/tabs/playstats.css";
  await new Promise((r) => { css.onload = r; document.head.append(css); });
  const { html, render, useState } = await import("/js/vendor/preact-htm.js");
  const { state } = await import("/js/core/store.js");
  const { default: Tab } = await import("/js/tabs/playstats.js");
  document.body.innerHTML = '<div id="app" style="height:100vh;display:flex"></div>';
  const page = (made, scores, hits) => ({ left: 0, titles: ["t"], title_names: { t: "T" }, title: "t", span: "all", player: "x",
    player_name: "X", players: [["x", "X"]], people: [], games: scores.length, unfinished: 0, game_s: 300, longest_s: 400, ball_s: 60,
    best: Math.max(...scores), shots: Object.entries(made).map(([name, m]) => ({ name, made: m, missed: null, spins: 0 })),
    hits: Object.entries(hits).map(([at, n]) => ({ at, name: at, n })),
    trend: scores.map((v, i) => ({ id: "g" + i, finished: true, all: [v], who: [["x", "X"]], scores: [v], seconds: v, ball_s: v / 3,
      when: "day " + i, file: "f" + i })) });
  const pic = { art: "data:image/gif;base64,R0lGODlhAQABAAAAACw=", w: 200, h: 400, at: { a: [50, 100], b: [150, 300] } };
  const put = (p) => { state.network = {}; state.playstats = { page: p, pic, busy: false, machine: "m", machines: [{ id: "m", label: "M", address: "x" }] }; };
  let again;
  const App = () => { const [n, set] = useState(0); again = () => set(n + 1); return html`<${Tab} n=${n} />`; };
  window.OLD = page({ Ramp: 100, Loop: 50 }, [100, 200, 300, 400], { a: 100, b: 10 });
  window.NEW = page({ Loop: 90, Ramp: 45 }, [400, 100], { b: 100, a: 10 });
  window.show = (p) => { put(p); if (again) again(); else render(html`<${App} />`, document.getElementById("app")); };
  const wide = (name) => { const b = document.querySelector(`[data-bar="${name}\\tmade"]`); return b ? b.getBoundingClientRect().width : 0; };
  window.look = () => { const c = [...document.querySelectorAll(".ps-dot")].map((d) => d.getBoundingClientRect().width);
    return { ramp: wide("Ramp"), loop: wide("Loop"), dots: c, reels: document.querySelectorAll(".ps-tiles .roll-d").length,
      line: (document.querySelector(".ps-line") || { getAttribute() {} }).getAttribute("points"),
      drawn: document.querySelector(".ps-line") && getComputedStyle(document.querySelector(".ps-line")).strokeDashoffset,
      waits: document.querySelectorAll(".ps-wait").length, runs: document.getAnimations().length }; };
  // what is on the screen in every frame for *ms*
  window.film = async (ms) => { const all = [], end = performance.now() + ms;
    while (performance.now() < end) { await new Promise(requestAnimationFrame); all.push(look()); } return all; };
}
"""


def open_tab(browser, site, motion="no-preference"):  # noqa: F811
    page = browser.new_page(viewport={"width": 1200, "height": 2400}, reduced_motion=motion)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(site + "/blank?motion=1")
    page.evaluate(SETUP)
    return page, errors


def between(frames, key, a, b):
    lo, hi = sorted((a, b))
    return [f[key] for f in frames if lo + 2 < f[key] < hi - 2]


def test_the_charts_draw_in_and_change_into_the_new_numbers(browser, site):  # noqa: F811
    page, errors = open_tab(browser, site)
    try:
        first = page.evaluate("async () => { show(OLD); return film(1600); }")
        rest = first[-1]
        assert rest["ramp"] > 50 and rest["waits"] == 0 and rest["runs"] == 0 and len(rest["dots"]) == 2
        assert between(first, "ramp", 0, rest["ramp"])                            # the bar grows
        assert len({f["drawn"] for f in first}) > 3                               # the line draws across
        assert any(f["reels"] for f in first) and not rest["reels"]               # the tiles roll
        big = page.evaluate("[...document.querySelectorAll('.ps-tile b, .ps-tile b *')].map((e) => getComputedStyle(e).fontSize)")
        assert len(big) >= 10 and len(set(big)) == 1, big                         # the label's small print is not the number's
        after = page.evaluate("async () => { show(NEW); return film(1300); }")
        end = after[-1]
        assert end["runs"] == 0 and end["loop"] > end["ramp"]
        assert between(after, "ramp", rest["ramp"], end["ramp"]) and between(after, "loop", rest["loop"], end["loop"])
        assert min(f["ramp"] for f in after) >= end["ramp"] - 1                   # from the old width, not from nothing
        assert len({f["line"] for f in after}) > 3
        assert len(end["line"].split()) == 2 and any(len(f["line"].split()) == 4 for f in after)
        assert any(abs(f["dots"][0] - rest["dots"][0]) > 1 and abs(f["dots"][0] - end["dots"][0]) > 1 for f in after)
        assert not errors, errors
    finally:
        page.close()


def test_nothing_moves_under_reduced_motion(browser, site):  # noqa: F811
    page, errors = open_tab(browser, site, "reduce")
    try:
        for what in ("OLD", "NEW"):
            frames = page.evaluate("async () => { show(%s); return film(700); }" % what)
            rest = frames[-1]
            assert rest["ramp"] > 20 and len(rest["dots"]) == 2 and rest["line"]
            # the app's stylesheet cuts what CSS moves to a hundredth of a millisecond: a frame or two at the most
            assert all({k: v for k, v in f.items() if k != "runs"} == {k: v for k, v in rest.items() if k != "runs"}
                       for f in frames[3:]), (frames[3], rest)
            assert not any(f["waits"] or f["reels"] for f in frames[1:])
        assert not errors, errors
    finally:
        page.close()


# ---- another game's numbers and picture --------------------------------------------------------------------------------

def test_another_games_picture_comes_with_its_numbers(tmp_path, monkeypatch):
    from tests.webui_harness import web_app

    def page(mid, title=None, span=None, within=None, player=None):
        return {"left": 0, "title": title or "one", "titles": ["one", "two"], "span": span or "all", "player": player or "", "games": 0,
                "own": False}
    monkeypatch.setattr(P, "page_state", page)
    monkeypatch.setattr(P, "picture", lambda title: {"of": title})
    with web_app(tmp_path / "a", mfr="stern") as w:
        tab = w.window.service("playstats")
        w.run(lambda: tab.set(machine="m", machines=[{"id": "m", "address": "", "label": "M"}],
                              page=page("m"), pic={"of": "one"}))
        w.drain()
        seen, was = [], tab.set

        def spy(**kw):
            was(**kw)
            seen.append(((tab.get("page") or {}).get("title"), (tab.get("pic") or {}).get("of")))
        monkeypatch.setattr(tab, "set", spy)
        w.run(lambda: tab._load("two"))
        end = time.time() + 10
        while time.time() < end and not (tab.get("page")["title"] == "two" and not tab.get("busy")):
            w.drain()
            time.sleep(.02)
        assert ("two", "two") in seen and all(a == b for a, b in seen), seen
