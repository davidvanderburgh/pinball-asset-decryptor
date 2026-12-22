"""PAD-2303: counts and sizes roll to their new value like a score reel (webui/static/js/core/roll.js)."""

import functools
import http.server
import json
import os
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "pinball_decryptor", "webui", "static")


class _Quiet(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript"}

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.split("?")[0] != "/blank":
            return super().do_GET()
        body = (b'<!doctype html><link rel="stylesheet" href="/css/app.css"><body>'
                b'<span id="chip" class="chip"></span><p id="mono" class="mono"></p></body>')
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def site():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=STATIC))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d" % srv.server_address[1]
    srv.shutdown()
    srv.server_close()


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    try:
        pw = sync_api.sync_playwright().start()
    except Exception as e:                              # noqa: BLE001
        pytest.skip("no playwright: %s" % e)
    got = None
    for kw in ({}, {"channel": "msedge"}, {"channel": "chrome"}):
        try:
            got = pw.chromium.launch(**kw)
            break
        except Exception:                               # noqa: BLE001
            continue
    if got is None:
        pw.stop()
        pytest.skip("no browser")
    yield got
    got.close()
    pw.stop()


SETUP = """
async (mapping) => {
  const { html, render, useState } = await import("/js/vendor/preact-htm.js");
  const { Roll, rollPlan } = await import("/js/core/roll.js");
  const i18n = await import("/js/core/i18n.js");
  if (mapping) await i18n.setLanguage("de", mapping);
  window.rollPlan = rollPlan;
  window.lang = i18n.setLanguage;
  window.wait = (ms) => new Promise((r) => setTimeout(r, ms));
  window.put = {};
  for (const id of ["chip", "mono"]) {
    const App = () => { const [w, set] = useState(null); window.put[id] = set; return w && html`<${Roll}>${w}<//>`; };
    render(html`<${App} />`, document.getElementById(id));
  }
  // {rest: the text itself, over: what the reels end on, or null}
  window.see = (id = "chip") => {
    const el = document.getElementById(id), o = el.querySelector(".roll-o");
    let over = null;
    if (o) { const c = o.cloneNode(true); c.querySelectorAll(".roll-strip").forEach((s) => s.remove()); over = c.textContent; }
    return { rest: el.querySelector(".roll-t").textContent, over, reels: o ? o.querySelectorAll(".roll-d").length : 0 };
  };
}
"""


def _page(browser, site, query="?motion", mapping=None, motion="no-preference"):
    page = browser.new_page(reduced_motion=motion)
    page.goto(site + "/blank" + query)
    page.evaluate(SETUP, mapping)
    return page


def _change(page, was, now, where="chip"):
    """The page 50 ms after *was* became *now*."""
    return page.evaluate("""async ([id, was, now]) => {
      put[id](was); await wait(50);
      const first = see(id);
      put[id](now); await wait(50);
      return [first, see(id)];
    }""", [where, was, now])


def test_the_plan_of_a_change(browser, site):
    page = _page(browser, site)
    try:
        def plan(was, now):
            return page.evaluate("([a, b]) => rollPlan(a, b)", [was, now])

        def way(p):                                     # a reel's digits in the order they pass
            a, b = p["from"], p["to"]
            return "".join(p["cells"][a:b + 1] if a < b else p["cells"][b:a + 1][::-1])

        def flat(p):
            return [x if isinstance(x, str) else (x["ch"], way(x)) for x in p]

        # up rolls on through the digits, a digit that was not there comes from blank
        assert flat(plan("9 changes", "12 changes")) == [("1", "1"), ("2", "9012"), " changes"]
        assert flat(plan("1 change for it", "2 changes for it")) == [("2", "12"), " changes for it"]
        # down rolls back; a digit that stays is still
        assert flat(plan("12 items", "11 items")) == ["1", ("1", "21"), " items"]
        assert flat(plan("10 items", "9 items")) == [("9", "09"), " items"]
        # only the number that changed
        assert flat(plan("1284 images, 98 changed", "1284 images, 103 changed")) == [
            "1284 images, ", ("1", "1"), ("0", "90"), ("3", "890123"), " changed"]
        # by place, around the decimal point
        assert flat(plan("9.8 GB", "12.4 GB")) == [("1", "1"), ("2", "9012"), ".", ("4", "8901234"), " GB"]
        assert flat(plan("999 files", "1,000 files"))[:2] == [("1", "1"), ","]
        # 900 MB to 1.2 GB is up, 1.2 GB to 900 MB is down
        assert flat(plan("900 MB", "1.2 GB")) == [("1", "01"), ".", ("2", "12"), " GB"]
        assert way(plan("5 GB", "7 MB")[0]) == "543210987"
        # nothing to roll
        for was, now in (("12 items", "12 items"), (None, "12 items"), ("", "12 items"), ("Scanning", "12 items"),
                         ("3 games", "4 pictures"), ("Godzilla 1.16.0", "Godzilla 1.17.0"), ("12 items", "none")):
            assert plan(was, now) is None, (was, now)
        # whatever rolls, the text it ends on is the new one, and every reel has a cell past its landing
        for was, now in (("8 GB of 32 GB", "7.19 GB of 32 GB"), ("1 of 9 slots", "1000 of 9 slots"),
                         ("0 B", "1.5 TB"), ("19.2 GB free", "16.6 GB free")):
            p = plan(was, now)
            assert "".join(x if isinstance(x, str) else x["ch"] for x in p) == now
            for x in p:
                if not isinstance(x, str):
                    assert x["cells"][x["to"]] == x["ch"]
                    assert 0 < x["to"] < len(x["cells"]) - 1
    finally:
        page.close()


def test_a_change_rolls_and_leaves_the_plain_text(browser, site):
    page = _page(browser, site)
    try:
        first, mid = _change(page, "9 changes", "12 changes")
        assert first == {"rest": "9 changes", "over": None, "reels": 0}         # the first draw is plain
        assert mid == {"rest": "12 changes", "over": "12 changes", "reels": 2}
        # the reels lie on the text: same line, same place
        assert page.evaluate("""() => { const a = document.querySelector("#chip .roll-t").getBoundingClientRect(),
          b = document.querySelector("#chip .roll-o").getBoundingClientRect();
          return Math.abs(a.top - b.top) < 1.5 && Math.abs(a.height - b.height) < 3 && Math.abs(a.left - b.left) < 1; }""")
        page.wait_for_function("see().over === null", timeout=5000)
        assert page.evaluate("getComputedStyle(document.querySelector('#chip .roll-t')).opacity") == "1"
        assert page.inner_text("#chip") == "12 changes"
    finally:
        page.close()


def test_a_line_in_pieces_stays_on_its_line(browser, site):
    """The Write tab's footer: words, a number and words, in a box just wide enough."""
    page = _page(browser, site)
    try:
        got = page.evaluate("""async () => {
          const { html, render } = await import("/js/vendor/preact-htm.js");
          const { Roll } = await import("/js/core/roll.js");
          const box = document.createElement("div");
          box.style.cssText = "display:flex;width:600px;font-kerning:normal";
          document.body.append(box);
          const draw = (n) => render(html`<span><${Roll}>Total changes: ${n} \u00b7 click a column header to sort<//></span>`, box);
          draw(9); await wait(50); draw(12); await wait(50);
          const h = (c) => box.querySelector(c).getBoundingClientRect().height;
          return [box.querySelectorAll(".roll-d").length, box.querySelector(".roll-o").classList.contains("line"),
                  Math.abs(h(".roll-o") - h(".roll")) < 4];
        }""")
        assert got == [2, True, True]
    finally:
        page.close()


def test_a_change_on_the_way_waits_for_the_landing(browser, site):
    page = _page(browser, site)
    try:
        _change(page, "9 changes", "12 changes")
        assert page.evaluate("async () => { put.chip('15 changes'); await wait(50); return see(); }") == {
            "rest": "15 changes", "over": "12 changes", "reels": 2}
        page.wait_for_function("see().over === '15 changes' && see().reels === 1", timeout=5000)
        page.wait_for_function("see().over === null", timeout=5000)
    finally:
        page.close()


def test_a_size_rolls_from_the_one_before_the_measuring(browser, site):
    page = _page(browser, site)
    try:
        assert _change(page, "9.8 GB", "\u2026")[1]["over"] is None
        assert page.evaluate("async () => { put.chip('12.4 GB'); await wait(50); return see().reels; }") == 3
    finally:
        page.close()


@pytest.mark.parametrize("query, motion", [("?motion", "reduce"), ("", "no-preference"), ("?motion&settle", "reduce")])
def test_no_reels_when_the_page_is_to_be_still(browser, site, query, motion):
    """Reduced motion wins over everything; a capture or test (webdriver) is still unless it asks for motion."""
    page = _page(browser, site, query, motion=motion)
    try:
        assert _change(page, "9 changes", "12 changes")[1] == {"rest": "12 changes", "over": None, "reels": 0}
    finally:
        page.close()


def test_the_reels_speak_the_language_of_the_page(browser, site):
    with open(os.path.join(STATIC, "i18n", "de.json"), encoding="utf-8") as f:
        de = json.load(f)
    page = _page(browser, site, mapping=de)
    try:
        want = "{} {} für den nächsten Build"
        assert de["{} {} for the next build"] == want
        first, mid = _change(page, "9 changes for the next build", "12 changes for the next build")
        assert first["rest"].startswith("9 ") and first["rest"].endswith("für den nächsten Build")
        assert mid["rest"].startswith("12 ") and mid["rest"].endswith("für den nächsten Build")
        assert mid["over"] == mid["rest"] and mid["reels"] == 2
        # a .mono element is never translated, and neither are its reels
        assert _change(page, "9 items", "12 items", "mono")[1] == {"rest": "12 items", "over": "12 items", "reels": 2}
        # another language is not a change of number
        page.wait_for_function("see().over === null", timeout=5000)
        assert page.evaluate("async () => { await lang('en'); await wait(50); return see(); }") == {
            "rest": "12 changes for the next build", "over": None, "reels": 0}
    finally:
        page.close()
