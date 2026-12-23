"""PAD-2403: a tick box inside something that redraws on the same click still does what was clicked.

js/core/ticks.js with the Check of js/core/ui.js, in a real browser: the "else" box of an If block sits in a stack that
picks itself on every click. The Blocks page itself is driven by scripts/shot_pad2403.py.
"""

import functools
import http.server
import os
import threading

import pytest

from tests.test_pad2299_row_slide import WEBUI, _Files, browser  # noqa: F401

PAGE = """<!doctype html><body><div id="app"></div><script type="module">
import { html, render, Check, useState } from "/static/js/core/ui.js";
import { startTicks } from "/static/js/core/ticks.js";
if (!location.search.includes("off")) startTicks();
window.calls = [];
function App() {
  const [on, setOn] = useState(false);
  const [, pick] = useState(null);
  const change = (v) => { calls.push(v); setOn(v); };
  return html`<div onClick=${() => pick([])}><${Check} checked=${on} label="else" onChange=${change} /></div>`;
}
render(html`<${App} />`, document.getElementById("app"));
window.ready_ = true;
</script>"""


class _Page(_Files):
    def do_GET(self):
        if self.path.split("?")[0] != "/":
            return super().do_GET()
        body = PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def url():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Page, directory=WEBUI))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d/" % srv.server_port
    srv.shutdown()
    srv.server_close()


def _open(browser, url):  # noqa: F811
    page = browser.new_page()
    page.goto(url)
    page.wait_for_function("window.ready_ === true", timeout=15000)
    return page


def test_box_word_and_space_each_flip_the_tick(browser, url):  # noqa: F811
    page = _open(browser, url)
    box = page.locator("input")
    ways = [box.click, page.locator("label span").click, lambda: box.press("Space"), box.click]
    for n, way in enumerate(ways, 1):
        way()
        want = n % 2 == 1
        page.wait_for_function("n => calls.length === n", arg=n, timeout=3000)
        page.wait_for_function("on => document.querySelector('input').checked === on", arg=want, timeout=3000)
    assert page.evaluate("calls") == [True, False, True, False]
    page.close()


def test_without_the_guard_the_click_is_lost(browser, url):  # noqa: F811
    """The fault itself, so the test above is known to bite."""
    page = _open(browser, url + "?off")
    page.locator("input").click()
    page.wait_for_function("calls.length === 1", timeout=3000)
    assert page.evaluate("calls") == [False]
    page.close()


def test_the_app_starts_it():
    with open(os.path.join(WEBUI, "static", "js", "main.js"), encoding="utf-8") as f:
        assert "\n  startTicks();" in f.read()
