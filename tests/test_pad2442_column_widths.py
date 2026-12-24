"""PAD-2442: a dragged column moves with the pointer at every app zoom, and only it is saved (plus the stretching
columns before it, held where they were).  js/core/ui.js' Table with keepOthers, in a real browser on a bare page."""

import mimetypes
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEBUI = os.path.join(ROOT, "pinball_decryptor", "webui")

PAGE = """<!doctype html><link rel="stylesheet" href="/static/css/app.css"><body>
<div id="app" style="width:900px;height:300px;display:flex;flex-direction:column"></div>
<script type="module">
import { html, render, Table } from "/static/js/core/ui.js";
import { rowMin } from "/static/js/core/colfit.js";
const cols = [{ key: "name", label: "Name", width: "minmax(220px,1.25fr)", render: (r) => r.k },
              { key: "len", label: "Length", width: "90px", render: () => "1" },
              { key: "rep", label: "Replacement", width: "minmax(110px,1fr)", render: () => "2" },
              { key: "lvl", label: "Level", width: "minmax(60px,60px)", render: () => "3" }];
window.saved = {}; window.sent = [];
const show = () => render(html`<${Table} columns=${cols} rows=${[{ k: "a" }]} rowKey=${(r) => r.k} resizable keepOthers
  widths=${{ ...saved }} onResize=${(w) => { sent.push(w); Object.assign(saved, w); show(); }} />`,
  document.getElementById("app"));
window.widths = () => { const z = parseFloat(document.documentElement.style.zoom) || 1;
  return [...document.querySelectorAll(".tbl .th > *")].map((e) => Math.round(e.getBoundingClientRect().width / z)); };
window.rowMin = (w) => rowMin(cols, w);
show();
window.ready_ = true;
</script>"""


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


def _serve(route):
    path = re.sub(r"^https?://[^/]+/", "", route.request.url).split("?")[0]
    if not path:
        return route.fulfill(body=PAGE, content_type="text/html; charset=utf-8")
    full = os.path.join(WEBUI, *path.split("/"))
    if not os.path.isfile(full):
        return route.fulfill(status=404, body="")
    kind = "text/javascript" if full.endswith(".js") else mimetypes.guess_type(full)[0]
    return route.fulfill(path=full, content_type=kind or "application/octet-stream")


def _drag(page, n, dx):
    b = page.locator(".tbl .th .col-grip").nth(n).bounding_box()
    x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx / 2, y)
    page.mouse.move(x + dx, y)
    page.mouse.up()
    page.wait_for_timeout(60)


@pytest.mark.parametrize("zoom", [0.8, 1, 1.25])
def test_a_drag_moves_and_saves_one_column(browser, zoom):
    page = browser.new_page(viewport={"width": 1300, "height": 600})
    try:
        page.route("**/*", _serve)
        page.goto("http://pad.test/")
        page.wait_for_function("window.ready_ === true")
        page.evaluate("z => { document.documentElement.style.zoom = z; }", zoom)
        name, length, rep, _ = page.evaluate("widths()")
        # Length: the name before it stretches, so it is held where it was
        _drag(page, 1, 40 * zoom)
        now = page.evaluate("widths()")
        assert abs(now[1] - (length + 40)) <= 1 and abs(now[0] - name) <= 1
        assert set(page.evaluate("sent[0]")) == {"name", "len"}
        # the name: nothing but the name is saved, and Length stays
        _drag(page, 0, 50 * zoom)
        after = page.evaluate("widths()")
        assert abs(after[0] - (now[0] + 50)) <= 1 and after[1] == now[1]
        assert set(page.evaluate("sent[1]")) == {"name"}
        # Replacement stretched until now: the drag holds
        _drag(page, 2, -30 * zoom)
        last = page.evaluate("widths()")
        assert abs(last[2] - (after[2] - 30)) <= 1 and last[:2] == after[:2]
        # a press that doesn't move saves nothing
        _drag(page, 1, 0)
        assert page.evaluate("widths()") == last
        # name min 220, len 90, rep min 110, level 60, three gaps, padding
        assert page.evaluate("rowMin({})") == 220 + 90 + 110 + 60 + 30 + 20
        assert page.evaluate("rowMin({ name: 500 })") == 500 + 90 + 110 + 60 + 30 + 20
    finally:
        page.close()
