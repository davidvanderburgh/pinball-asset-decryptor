"""PAD-2299: rows slide to their new place when a list is sorted or filtered, and a group rolls out of its header.

js/core/rowslide.js and the Table of js/core/ui.js, in a real browser on a bare page with a 6,000-row list. What must
hold: the rows end exactly where the list puts them with nothing left behind, only rows in view move, and with less
motion asked for (or no click behind the change) the list just changes.
"""

import functools
import http.server
import os
import threading

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEBUI = os.path.join(ROOT, "pinball_decryptor", "webui")

# navigator.webdriver switches the motion off (tests and captures settle at once), so these pages hide it
INIT = "Object.defineProperty(Navigator.prototype, 'webdriver', { get: () => false });"

PAGE = """<!doctype html><link rel="stylesheet" href="/static/css/app.css"><body>
<div id="app" style="height:400px;display:flex;flex-direction:column"></div>
<script type="module">
import { html, render, Table, Twist } from "/static/js/core/ui.js";
const Name = ({ r }) => html`<span class="nm">${r.k}</span>`;          // a component, as Audio's name cell
const cols = [{ key: "k", label: "Name", width: "200px", render: (r) => html`<${Name} r=${r} />` },
              { key: "n", label: "N", render: (r) => r.n }];
const root = document.getElementById("app");
window.all = Array.from({ length: 6000 }, (_, i) => ({ k: "r" + i, n: (i * 7919) % 6000 }));
window.show = (rows) => { window.now = rows; render(html`<${Table} columns=${cols} rows=${rows} rowKey=${(r) => r.k}
  landing=${window.landing} selected=${window.picked} style="flex:1 1 auto" />`, root); };
window.twist = (open) => render(html`<${Twist} open=${open} />`, document.body.appendChild(document.createElement("i")));
window.box = () => document.querySelector(".tbl .scroller");
window.rowEls = () => [...document.querySelectorAll(".tbl .tr:not(.th)")].filter((e) => !e.closest(".row-ghosts"));
window.ghosts = () => [...document.querySelectorAll(".row-ghosts .tr")];
window.moving = () => document.getAnimations().filter((a) => !(a instanceof CSSTransition)).length;
window.touch = () => window.dispatchEvent(new Event("pointerdown"));
window.wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
window.byN = () => [...all].sort((a, b) => b.n - a.n);
// after a move: every row where its index puts it, the right rows on show, nothing set by hand left
window.settled = async () => {
  await wait(450);
  const top = box().getBoundingClientRect().top + document.querySelector(".tbl .th").getBoundingClientRect().height;
  const bad = rowEls().filter((e) => {
    const i = now.findIndex((r) => r.k === e.querySelector(".nm").textContent);
    return i < 0 || Math.abs(e.getBoundingClientRect().top - top + box().scrollTop - i * 34) > 1
      || e.style.background || e.style.zIndex;
  }).length;
  return { bad, ghosts: document.querySelectorAll(".row-ghosts").length, moving: moving(), any: rowEls().length > 0 };
};
show(all);
await wait(100);
window.ready_ = true;
</script>"""
REST = {"bad": 0, "ghosts": 0, "moving": 0, "any": True}


class _Files(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] == "/":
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


class _Server(http.server.ThreadingHTTPServer):
    request_queue_size = 128                            # a page asks for 40 files at once; Windows refuses what the usual 5 can't hold


@pytest.fixture(scope="module")
def files():
    srv = _Server(("127.0.0.1", 0), functools.partial(_Files, directory=WEBUI))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d/" % srv.server_port
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def bare(browser, files):
    pages = []

    def make(motion="no-preference", init=INIT, query=""):
        ctx = browser.new_context(reduced_motion=motion, viewport={"width": 900, "height": 700})
        page = ctx.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.add_init_script(init)
        page.goto(files + query)
        page.wait_for_function("window.ready_ === true", timeout=15000)
        pages.append(page)
        return page
    yield make
    for p in pages:
        assert not p.errors
        p.context.close()


SORT = "async () => { touch(); show(byN()); const m = moving(); return [m, await settled()]; }"


def test_a_sort_slides_only_the_rows_in_view_and_leaves_nothing_behind(bare):
    n, end = bare().evaluate(SORT)
    assert 10 <= n <= 30                                # ~11 lines in view: those that go and those that come
    assert end == REST


def test_a_row_going_out_keeps_its_text(bare):
    # Preact empties the component cells of a row it takes away: the copy has to be made before
    page = bare()
    text = page.evaluate("() => { touch(); show(byN()); return ghosts().map((g) => g.querySelector('.nm').textContent); }")
    assert text and all(t.startswith("r") for t in text)
    assert page.evaluate("settled()") == REST


def test_a_dropped_file_finds_the_row_and_not_its_copy(bare):
    # PAD-2297 flies the file to [data-rk] and sweeps .row-set: neither may be on a copy going out
    page = bare()
    got = page.evaluate("""async () => {
      landing = { list: { current: null }, row: "r1" }; show([...all]);
      const before = document.querySelectorAll("[data-rk=r1].row-set").length;
      touch(); show(byN());
      return [before, ghosts().length > 0, document.querySelectorAll(".row-ghosts [data-rk], .row-ghosts .row-set").length,
              await settled()]; }""")
    assert got == [1, True, 0, REST]


def test_a_script_that_looks_at_the_motion_gets_it(bare):
    n, end = bare(init="", query="?motion=1").evaluate(SORT)
    assert n >= 10 and end == REST


@pytest.mark.parametrize("kw", [{"motion": "reduce"}, {"init": ""}, {"query": "?settle"}])
def test_less_motion_a_test_or_a_capture_just_changes(bare, kw):
    assert bare(**kw).evaluate(SORT) == [0, REST]


def test_a_change_with_no_click_behind_it_just_changes(bare):
    assert bare().evaluate("async () => { show(byN()); return [moving(), await settled()]; }") == [0, REST]


def test_the_same_order_sent_again_moves_nothing(bare):
    assert bare().evaluate("async () => { touch(); show([...all]); return [moving(), await settled()]; }") == [0, REST]


def test_another_list_altogether_just_changes(bare):
    assert bare().evaluate("""async () => { touch(); show(all.map((r) => ({ ...r, k: "x" + r.k })));
        return [moving(), await settled()]; }""") == [0, REST]


def test_two_quick_sorts_end_right(bare):
    page = bare()
    assert page.evaluate("""async () => { touch(); show(byN()); await wait(60); touch(); show([...all]);
        const layers = document.querySelectorAll('.row-ghosts').length;
        return [layers, await settled()]; }""") == [1, REST]


def test_a_filter_while_scrolled_far_down_and_its_clearing(bare):
    page = bare()
    page.evaluate("async () => { box().scrollTop = 150000; await wait(100); }")
    n, end = page.evaluate("""async () => { touch(); show(all.filter((r) => r.n % 100 === 0)); await wait(20);
        const m = moving(); return [m, await settled()]; }""")
    assert n > 0 and end == REST
    n, end = page.evaluate("async () => { touch(); show([...all]); const m = moving(); return [m, await settled()]; }")
    assert n > 0 and end == REST
    # to nothing and back
    page.evaluate("async () => { touch(); show([]); await wait(400); }")
    assert page.evaluate("document.querySelectorAll('.row-ghosts').length") == 0
    page.evaluate("touch(), show([...all])")
    assert page.evaluate("settled()") == REST


def test_a_group_rolls_out_of_its_header_and_back(bare):
    page = bare()
    page.evaluate("show(all.filter((r, i) => i < 3 || i >= 8)), settled()")         # r2 is the header of r3..r7
    got = page.evaluate("""async () => {
      touch(); show([...all]);
      const at = (k) => { const e = rowEls().find((x) => x.querySelector(".nm").textContent === k);
        return Math.round(e.getBoundingClientRect().top - box().getBoundingClientRect().top); };
      document.getAnimations().forEach((a) => { a.pause(); a.currentTime = 0; });
      const from = [at("r2"), at("r3"), at("r7")], still = [at("r0"), at("r1")];
      document.getAnimations().forEach((a) => a.play());
      return [from, still, await settled()]; }""")
    (head, a, b), (r0, r1), end = got
    assert head == a == b                               # all start behind the header
    assert r1 - r0 == 34 and head - r1 == 34            # what is above does not move
    assert end == REST
    n, end = page.evaluate("""async () => { touch(); show(all.filter((r, i) => i < 3 || i >= 8));
        const g = ghosts().length; return [g, await settled()]; }""")
    assert n == 5 and end == REST


def test_a_slide_never_gives_a_short_list_a_scrollbar(bare):
    page = bare()
    page.evaluate("show(all.slice(0, 5)), settled()")
    grew = page.evaluate("""async () => { touch(); show(all.slice(0, 5).reverse()); let grew = false;
        for (let i = 0; i < 12; i++) { grew = grew || box().scrollHeight > box().clientHeight; await wait(16); }
        return grew; }""")
    assert grew is False
    assert page.evaluate("settled()") == REST


def test_a_table_taken_off_the_page_mid_slide_is_no_error(bare):
    page = bare()
    page.evaluate("""async () => { const { html, render } = await import("/static/js/core/ui.js");
        touch(); show(byN()); render(null, document.getElementById("app")); await wait(300); }""")
    assert page.evaluate("moving()") == 0


def test_the_arrow_of_a_group_turns(bare):
    page = bare()
    page.evaluate("twist(false)")
    assert page.evaluate("getComputedStyle(document.querySelector('svg.twist')).transform") in ("none", "matrix(1, 0, 0, 1, 0, 0)")
    page.evaluate("twist(true)")
    page.evaluate("wait(300)")
    assert page.locator("svg.twist.open").count() == 1
    assert page.evaluate("getComputedStyle(document.querySelector('svg.twist.open')).transform").startswith("matrix(0, 1, -1, 0")


def test_the_changed_files_keep_their_key_when_sorted():
    # a key with the row's place in it would make every row a new one after a sort: nothing to slide
    src = open(os.path.join(WEBUI, "static", "js", "tabs", "write.js"), encoding="utf-8").read()
    assert "rowKey=${(r) => keys.get(r)}" in src and 'i + ":" + r.file' not in src
