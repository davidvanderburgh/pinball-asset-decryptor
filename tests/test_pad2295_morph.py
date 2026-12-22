"""PAD-2295: a list thumbnail grows into its preview and a machine's card into its page.

js/core/morph.js (View Transitions) and the patch hold in js/core/store.js, in a real browser: first the two modules
on a bare page with a made-up event stream, then the served app itself. What must hold: the change lands exactly once
on every path, nothing stays named afterwards, and with less motion asked for there is no transition at all.
"""

import functools
import http.server
import json
import os
import re
import site
import sys
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEBUI = os.path.join(ROOT, "pinball_decryptor", "webui")

# navigator.webdriver switches the motion off (tests and captures settle at once), so these pages hide it
INIT = """
Object.defineProperty(Navigator.prototype, 'webdriver', { get: () => false });
window.__starts = 0;
if (document.startViewTransition) {
  const start = Document.prototype.startViewTransition;
  Document.prototype.startViewTransition = function (cb) { window.__starts += 1; return start.call(this, cb); };
}
window.EventSource = class { constructor() { window.__es = this; } addEventListener() {} close() {} };
"""

PAGE = """<!doctype html><link rel="stylesheet" href="/static/css/app.css"><body>
<main class="main"><img id="a" width="40" height="40"><img id="b" width="300" height="300" style="display:none"></main>
<script type="module">
import * as morph from "/static/js/core/morph.js";
import * as store from "/static/js/core/store.js";
const c = document.createElement("canvas"); c.width = c.height = 8; c.getContext("2d").fillRect(0, 0, 8, 8);
document.getElementById("a").src = document.getElementById("b").src = c.toDataURL();
Object.assign(window, { morph, store });
window.$ = (id) => document.getElementById(id);
window.open_ = () => { window.opened = (window.opened || 0) + 1; $("b").style.display = ""; };
window.click_ = { type: "click", detail: 1 };
window.wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
window.names = () => document.querySelectorAll("[style*=view-transition-name]").length
  + document.documentElement.classList.contains("morph-page");
store.connect();
let id = 0;
window.send = (ns, patch) => window.__es.onmessage({ data: JSON.stringify({ t: "state", ns, patch }), lastEventId: String(++id) });
window.ready_ = true;
</script>"""


class _Files(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            body = PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def guess_type(self, path):
        # Windows can have .js registered as text/plain, which a module script refuses
        return "text/javascript" if str(path).endswith(".js") else super().guess_type(path)

    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    try:
        pw = sync_api.sync_playwright().start()
    except Exception as e:                              # noqa: BLE001
        pytest.skip("no playwright: %s" % e)
    b = None
    for kw in ({}, {"channel": "msedge"}, {"channel": "chrome"}):
        try:
            b = pw.chromium.launch(**kw)
            break
        except Exception:                               # noqa: BLE001
            continue
    if b is None:
        pw.stop()
        pytest.skip("no browser for playwright")
    yield b
    b.close()
    pw.stop()


@pytest.fixture(scope="module")
def files():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Files, directory=WEBUI))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d/" % srv.server_port
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def bare(browser, files):
    pages = []

    def make(motion="no-preference", init=""):
        ctx = browser.new_context(reduced_motion=motion, viewport={"width": 900, "height": 700})
        page = ctx.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.add_init_script(INIT + init)
        page.goto(files)
        page.wait_for_function("window.ready_ === true", timeout=15000)
        pages.append(page)
        return page
    yield make
    for p in pages:
        assert not p.errors
        p.context.close()


GROW = """async () => {
  morph.growFrom('k', $('a'), click_);
  morph.arrive('k', () => $('b'), open_);
  await wait(500);
  return [__starts, opened, names()];
}"""


def test_a_clicked_thumbnail_grows_into_its_preview_once(bare):
    assert bare().evaluate(GROW) == [1, 1, 0]


def test_less_motion_opens_it_with_no_transition(bare):
    assert bare("reduce").evaluate(GROW) == [0, 1, 0]


def test_an_engine_without_the_api_just_opens_it(bare):
    page = bare(init="delete Document.prototype.startViewTransition;")
    assert page.evaluate(GROW) == [0, 1, 0]


@pytest.mark.parametrize("ev", [
    "{ type: 'keydown', detail: 0 }", "{ type: 'click', detail: 0 }", "{ type: 'click', detail: 1, shiftKey: true }",
    "{ type: 'click', detail: 1, ctrlKey: true }"])
def test_walking_or_marking_a_list_stays_instant(bare, ev):
    page = bare()
    assert page.evaluate("async () => { window.click_ = %s; return await (%s)(); }" % (ev, GROW)) == [0, 1, 0]


def test_a_preview_that_never_comes_still_opens_and_leaves_nothing_named(bare):
    assert bare().evaluate("""async () => {
      morph.morph({ from: $('a'), to: () => null, change: open_ });
      await wait(600);
      return [__starts, opened, names()];
    }""") == [1, 1, 0]


def test_a_second_pick_lands_after_the_first(bare):
    assert bare().evaluate("""async () => {
      const order = [];
      morph.morph({ from: $('a'), to: () => $('b'), change: () => { order.push(1); open_(); } });
      morph.morph({ from: $('a'), to: () => $('b'), change: () => order.push(2) });
      await wait(700);
      return [order, names()];
    }""") == [[1, 2], 0]


# ---- the patch hold ----------------------------------------------------------------------------------------------
HOLD = """async (o) => {
  const seen = [];
  store.subscribe('p', () => seen.push(store.state.p.v));
  send('p', { v: 0 });
  store.holdPatch((e) => e.ns === 'p' && e.patch.v === 1, (release) => { if (o.release) setTimeout(release, 20); },
    o.ready ? (e) => e.patch.v === 3 : null);
  const at = [];
  for (const v of o.send) { send('p', { v }); at.push(store.state.p.v); }
  await wait(o.wait);
  return [at, seen];
}"""


def test_held_patches_all_land_in_order(bare):
    at, seen = bare().evaluate(HOLD, {"release": True, "send": [1, 2, 3], "wait": 200})
    assert at == [0, 0, 0] and seen == [0, 1, 2, 3]


def test_a_page_in_pieces_waits_for_the_piece_that_fills_it(bare):
    page = bare()
    at, seen = page.evaluate(HOLD, {"release": True, "ready": True, "send": [1, 2], "wait": 400})
    assert at == [0, 0] and seen == [0]             # still waiting for v 3
    page.evaluate("send('p', { v: 3 })")
    page.wait_for_function("store.state.p.v === 3", timeout=1000)


@pytest.mark.parametrize("opts", [{"release": False, "wait": 700}, {"release": True, "ready": True, "wait": 2200}])
def test_a_hold_nobody_ends_ends_itself(bare, opts):
    _at, seen = bare().evaluate(HOLD, dict(opts, send=[1, 2]))
    assert seen == [0, 1, 2]


def test_a_refused_switch_holds_nothing(bare):
    at, seen = bare().evaluate(HOLD, {"release": True, "send": [5, 6], "wait": 50})
    assert at == [5, 6] and seen == [0, 5, 6]


# ---- the app itself ----------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def served(tmp_path_factory):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    try:
        import webui_shot
    finally:
        sys.path.pop(0)
    d = tmp_path_factory.mktemp("pad2295")
    st = d / "settings.json"
    st.write_text(json.dumps({"disclaimer_accepted": True}), encoding="utf-8")
    env = {"PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    if sys.platform == "win32":
        # the served app gets a scratch APPDATA, which hides plugins that live in the user's own site-packages
        env["PYTHONPATH"] = site.getusersitepackages()
        env["PYTHONUSERBASE"] = os.path.join(os.environ.get("APPDATA", ""), "Python")
    proc, url = webui_shot.start_server(str(st), str(d), extra_env=env)
    yield url
    webui_shot.stop_all()


@pytest.mark.parametrize("motion, starts", [("no-preference", 1), ("reduce", 0)])
def test_a_makers_card_opens_its_page_and_a_screenshot_its_big_picture(browser, served, motion, starts):
    import webui_shot                                   # loaded by the served fixture
    ctx = browser.new_context(reduced_motion=motion, viewport={"width": 1500, "height": 950})
    page = ctx.new_page()
    page.set_default_timeout(15000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(re.sub(r"window\.EventSource = .*", "", INIT)
                         + "localStorage.setItem('pad.hint.mymachines', '1');")
    page.goto(served)
    page.wait_for_function("window.__padReady === true")
    if page.locator(".sx-gs-close").count():
        page.locator(".sx-gs-close").click()
    if not page.locator(".mfrcard").count():            # the other run left the app on a maker's page
        webui_shot.api(served, "ui.back_to_picker")
    page.locator(".mfrcard", has_text="Stern").first.click()
    page.locator("main.main .page").first.wait_for()
    if starts:                      # what the card grew into is the page, not the empty one before its tabs are in
        assert "has no tabs" not in page.locator("main.main").inner_text()
    page.wait_for_function("!/has no tabs/.test(document.querySelector('main.main').textContent)")
    left = "document.querySelectorAll('[style*=view-transition-name], html.morph-page').length === 0"
    page.wait_for_function(left)
    assert page.evaluate("__starts") == starts

    webui_shot.api(served, "ui.select_tab", "plugins")
    shot = page.locator(".plg-shot").first
    shot.click()
    page.locator(".plg-big img").wait_for()
    page.wait_for_function(left)
    page.locator(".plg-big").click(position={"x": 20, "y": 20})
    page.locator(".plg-big").wait_for(state="detached")
    page.wait_for_function(left)
    assert page.evaluate("__starts") == 3 * starts
    assert not errors
    ctx.close()
