"""PAD-2300: a tab that loads shows grey bones in its own shape, from the first frame until its data is there.

One module (static/js/core/skeleton.js), one shimmer (app.css).  The wiring is read from the source; the hand-over from
bones to page runs in a real browser on the real app, with the tab's module held back.
"""

import functools
import http.server
import os
import re
import site
import sys
import threading

import pytest

from pinball_decryptor.webui import tabs as tab_registry

WEBUI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pinball_decryptor", "webui")
STATIC = os.path.join(WEBUI, "static")


def _read(*parts):
    with open(os.path.join(STATIC, *parts), encoding="utf-8") as f:
        return f.read()


def _all(ext):
    for root, _dirs, names in os.walk(STATIC):
        for n in names:
            if n.endswith(ext) and "vendor" not in root:
                with open(os.path.join(root, n), encoding="utf-8") as f:
                    yield n, f.read()


def test_every_tab_has_a_shape():
    src = _read("js", "core", "skeleton.js")
    src = src[src.index("export const SHAPES"):]
    src = src[:src.index("\n};")]
    shapes = set(re.findall(r"^  (\w+):", src, re.M)) | set(re.findall(r"(\w+): EMU\b", src))
    tabs = {ns for _module, ns, *_ in tab_registry.TABS if os.path.exists(os.path.join(STATIC, "js", "tabs", ns + ".js"))}
    tabs.discard("shellx")                              # the app's own frame and dialogs, never a page
    assert len(tabs) > 25
    assert tabs - shapes == set(), "a new tab needs its shape in js/core/skeleton.js"


def test_one_shimmer_in_the_app():
    frames = [(n, k) for n, s in _all(".css") for k in re.findall(r"@keyframes\s+([\w-]*(?:shimmer|skel)[\w-]*)", s)]
    assert frames == [("app.css", "skel-shimmer")]
    for ext in (".css", ".js"):
        for n, s in _all(ext):
            assert not re.search(r"\b(?:c|vpx)-skel", s), n


@pytest.mark.parametrize("tab,call", [
    ("audio", "skelRows("), ("video", "skelRows("), ("images", "skelRows("), ("text", "skelRows("), ("write", "skelRows("),
    ("defaults", "<${SkelForm}"), ("scenes", '<${SkelBody} ns="scenes"'), ("svcmenu", '<${SkelBody} ns="svcmenu"'),
    ("attract", '<${SkelBody} ns="attract"'), ("lights", '<${SkelBody} ns="lights"'), ("extract", "<${SkelKv}"),
    ("write_dialogs", "<${SkelKv}"), ("card", "<${SkelKv}"), ("modes", "<${ModeBones}"), ("vpx", "<${Bone}")])
def test_the_tabs_that_read_draw_bones(tab, call):
    assert call in _read("js", "tabs", tab + ".js")


def test_a_rescan_keeps_the_list_that_is_on_screen():
    """Going back to Write scans again: the list already there stays, bones are for a list never read."""
    from types import SimpleNamespace as NS
    from pinball_decryptor.webui.tabs.write import WriteTab

    class Tab:
        _begin_scan_ui, _publish_rows = WriteTab._begin_scan_ui, WriteTab._publish_rows
        _sorted_rows, sort = WriteTab._sorted_rows, WriteTab.sort
        _scan_t0 = _scan_reason = None
        _sort, _scanning, ns = (None, False), False, "write"

        def __init__(self):
            self.state, self._rows = {}, []
            self.window = NS(set_tab_badge=lambda *a: None)

        def set(self, **kw):
            self.state.update(kw)

        def _log_scan(self, text):
            pass

        def _sync_buttons(self):
            pass

    t = Tab()
    t._begin_scan_ui()
    assert t.state["rows"] == [] and t.state["scanning"]        # never read: bones
    t._rows, t._scanning = [("b.wav", "audio", "Modified", "modified")], False
    t._publish_rows()
    t._begin_scan_ui(keep=True)
    t.sort("file")
    assert [r["file"] for r in t.state["rows"]] == ["b.wav"] and t.state["scanning"]
    t._begin_scan_ui()
    assert t.state["rows"] == []                                # another project's list never lingers
    with open(os.path.join(WEBUI, "tabs", "write.py"), encoding="utf-8") as f:
        assert "_begin_scan_ui(keep=assets_path == self._rows_folder)" in f.read()


# ---------------------------------------------------------------- in a browser
PAGE = """<!doctype html><html><head><link rel="stylesheet" href="/static/css/app.css"></head>
<body><div id="app" style="height:700px;display:flex;flex-direction:column"></div><script type="module">
import { html, Table, Empty } from "/static/js/core/ui.js";
import { render } from "/static/js/vendor/preact-htm.js";
import { SHAPES, TabSkeleton, skelRows } from "/static/js/core/skeleton.js";
const app = document.getElementById("app");
window.tab = (ns) => { render(null, app); render(html`<${TabSkeleton} ns=${ns} title="Title" />`, app); };
window.shapes = Object.keys(SHAPES);
const columns = [{ key: "th", label: "", width: "40px" }, { key: "o", label: "Name" }, { key: "n", label: "Size", width: "90px", num: true }];
window.table = (reading, rows) => render(html`<${Table} columns=${columns} rows=${rows}
  empty=${reading ? skelRows("Scanning…") : html`<${Empty}>None found.<//>`} />`, app);
window.ready_ = true;
</script></body></html>"""


class _Files(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def guess_type(self, path):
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


@pytest.fixture
def bare(browser):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Files, directory=WEBUI))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    ctxs = []

    def make(motion="no-preference"):
        ctx = browser.new_context(reduced_motion=motion, viewport={"width": 1200, "height": 700})
        page = ctx.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.goto("http://127.0.0.1:%d/" % srv.server_port)
        page.wait_for_function("window.ready_ === true", timeout=15000)
        ctxs.append((ctx, page))
        return page
    yield make
    for ctx, page in ctxs:
        assert not page.errors
        ctx.close()
    srv.shutdown()
    srv.server_close()


def test_every_shape_draws_and_stays_in_the_page(bare):
    page = bare()
    for ns in page.evaluate("window.shapes"):
        got = page.evaluate("""(ns) => { tab(ns); const p = document.querySelector('[data-tab-loading]');
          return [p.dataset.skel, p.querySelectorAll('.bone').length, p.scrollWidth - p.clientWidth,
                  p.querySelector('h1').textContent, !!p.querySelector('.spin'), p.innerHTML.includes('undefined')]; }""", ns)
        assert got[0] == ns and got[1] >= 8 and got[2] <= 0 and got[3:] == ["Title", False, False], got


def test_a_table_shows_bones_only_while_it_reads(bare):
    page = bare()
    page.evaluate("table(true, [])")
    assert page.locator(".skel-text").inner_text() == "Scanning…"
    lined = page.evaluate("""() => [...document.querySelectorAll('.th .c')].map((h, i) =>
      Math.abs(h.getBoundingClientRect().left - document.querySelectorAll('.skel-rows .tr')[2].children[i].getBoundingClientRect().left))""")
    assert len(lined) == 3 and max(lined) < 1.5                 # in the table's own columns
    page.evaluate("table(false, [])")
    assert page.locator(".bone").count() == 0 and "None found." in page.locator(".tbl").inner_text()
    page.evaluate("table(true, [1, 2])")                        # rows there: rows, whatever is being read
    assert page.locator(".bone").count() == 0


MOVES = "() => document.getAnimations().filter((a) => a.animationName === 'skel-shimmer').length"


def test_the_band_moves_unless_motion_is_off(bare):
    page = bare()
    page.evaluate("tab('audio')")
    assert page.evaluate(MOVES) > 0
    still = bare("reduce")
    still.evaluate("tab('audio')")
    assert still.evaluate(MOVES) == 0 and still.locator(".bone").count() > 20


# every frame's [tab's h1, bones?, opacity] of the page, from now on
FRAMES = """() => { const out = window.__frames = []; const see = () => { const p = document.querySelector('main.main > .page');
  if (p) out.push([(p.querySelector('h1') || {}).textContent || '', p.hasAttribute('data-tab-loading'), +getComputedStyle(p).opacity]);
  requestAnimationFrame(see); }; see(); }"""


def test_the_shell_hands_over_from_bones_to_a_styled_page(browser, tmp_path):
    """The real app: bones at once while the tab's module is held, still bones while its stylesheet is, then the page."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(WEBUI)), "scripts"))
    try:
        import webui_shot
    finally:
        sys.path.pop(0)
    env = {"PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    if sys.platform == "win32":                         # the scratch APPDATA hides plugins in the user's site-packages
        env["PYTHONPATH"] = site.getusersitepackages()
        env["PYTHONUSERBASE"] = os.path.join(os.environ.get("APPDATA", ""), "Python")
    proc, url = webui_shot.start_server(None, str(tmp_path), extra_env=env)
    ctx = browser.new_context(viewport={"width": 1300, "height": 850})
    try:
        page = ctx.new_page()
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "extract")
        js, css = [], []
        page.route("**/js/tabs/audio.js*", lambda r: js.append(r))         # noqa: PLW0108
        page.route("**/css/tabs/audio.css*", lambda r: css.append(r))      # noqa: PLW0108
        page.goto(url + ("&" if "?" in url else "/?" if not url.endswith("/") else "?") + "motion=1")
        page.wait_for_function("window.__padReady === true", timeout=60000)
        page.evaluate(FRAMES)
        webui_shot.api(url, "ui.select_tab", "audio")
        skel = page.locator("[data-tab-loading]")
        skel.wait_for(timeout=10000)
        assert skel.get_attribute("data-skel") == "audio" and skel.locator("h1").inner_text() == "Audio"
        for _ in range(100):                                   # the bones can be up before the held request is reported
            if js:
                break
            page.wait_for_timeout(20)
        js.pop().continue_()
        for _ in range(100):
            if css:
                break
            page.wait_for_timeout(20)
        assert css and skel.count() == 1                       # the page is not drawn bare
        page.wait_for_function("window.__frames.some((f) => f[0] === 'Audio' && f[1] && f[2] === 1)")     # all the way in
        css.pop().continue_()
        skel.wait_for(state="detached", timeout=10000)
        assert page.locator(".page h1").first.inner_text().startswith("Audio")
        # the bones fade in with the tab; the page that replaces them is there at full strength, never up from blank
        page.wait_for_timeout(300)
        seen = [f for f in page.evaluate("window.__frames") if f[0].startswith("Audio")]
        assert min(f[2] for f in seen if f[1]) < 1
        page_only = [f[2] for f in seen if not f[1]]
        assert page_only and min(page_only) == 1
        # a tab that loads while its bones still fade in carries on from there
        webui_shot.api(url, "ui.select_tab", "write")
        page.wait_for_function("window.__frames.some((f) => f[0].startsWith('Write') && !f[1] && f[2] === 1)")
        fade = [f[2] for f in page.evaluate("window.__frames") if f[0].startswith("Write")]
        assert fade[0] < 1 and all(b >= a - 0.02 for a, b in zip(fade, fade[1:])), fade
        page.unroute_all(behavior="ignoreErrors")
    finally:
        ctx.close()
        proc.kill()
        proc.wait(10)
