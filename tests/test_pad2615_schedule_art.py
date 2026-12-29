"""PAD-2615: Quiet hours on a day dial, Play times on a week grid, Themes by date round a year.

The sums (js/core/schedule_math.js) run under Node over every minute and every day, and against the card's own rules
in core/. The pictures (js/core/schedule_art.js) are dragged in a real browser on a bare page: one save a drag, the
other value passed on as it was, a typed value moves the handle.
"""
import functools
import http.server
import itertools
import json
import math
import os
import shutil
import subprocess
import tempfile
import threading

import pytest

from pinball_decryptor.core import quiet_hours, theme_dates

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEBUI = os.path.join(ROOT, "pinball_decryptor", "webui")
MATH = os.path.join(WEBUI, "static", "js", "core", "schedule_math.js")


def _node(js):
    """What *js*, with the whole of schedule_math.js before it, prints as JSON."""
    node = shutil.which("node") or shutil.which("node.exe")
    if node is None:
        pytest.skip("needs Node.js")
    with open(MATH, encoding="utf-8") as f:
        text = f.read() + "\n" + js
    wsl = node.lower().endswith(".exe") and os.name != "nt"
    if wsl and not os.path.isdir("/mnt/c/tmp"):
        pytest.skip("Windows' node cannot reach a file here")
    d = tempfile.mkdtemp(prefix="pad2615-", dir="/mnt/c/tmp" if wsl else None)
    try:
        path = os.path.join(d, "sums.mjs")
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        if wsl:
            path = subprocess.run(["wslpath", "-w", path], capture_output=True, text=True, check=True).stdout.strip()
        return json.loads(subprocess.run([node, path], capture_output=True, text=True, check=True).stdout)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _drag(kind, start, end, which, delta):
    return _node("const w = { from: %r, to: %r }; console.log(JSON.stringify(valuesOf(%r, dragSpan(%r, spanOf(%r, w.from, w.to), %r, %r), w)));"
                 % (start, end, kind, kind, kind, which, delta))


def test_every_minute_and_every_day_come_back_as_they_were():
    got = _node("console.log(JSON.stringify({"
                "t: Array.from({ length: 1440 }, (_x, i) => [timeOf(i), minutesOf(timeOf(i))]),"
                "d: Array.from({ length: 366 }, (_x, i) => [dateOf(i), dayOf(dateOf(i))]) }));")
    assert got["t"] == [[quiet_hours.clock_text(i), i] for i in range(1440)]
    days = ["%02d-%02d" % (m + 1, d + 1) for m, n in enumerate(theme_dates.MONTH_DAYS) for d in range(n)]
    assert got["d"] == [[text, i] for i, text in enumerate(days)]


def test_the_picture_covers_the_days_the_card_does():
    some = ["01-01", "01-06", "02-28", "02-29", "03-01", "10-31", "12-01", "12-14", "12-31"]
    pairs = [list(p) for p in itertools.product(some, some)]
    got = _node("console.log(JSON.stringify(%s.map(([a, b]) => spanOf('dates', a, b).len)));" % json.dumps(pairs))
    assert got == [theme_dates.days({"from": a, "to": b}) for a, b in pairs]


def test_the_picture_shades_the_minutes_the_machine_is_quiet():
    pairs = [["22:00", "08:00"], ["08:00", "22:00"], ["09:30", "09:30"], ["00:00", "23:59"], ["23:59", "00:00"], ["22:07", "00:00"]]
    got = _node("console.log(JSON.stringify(%s.map(([a, b]) => { const s = spanOf('quiet', a, b), on = new Array(1440).fill(0);"
                " for (const [at, len] of pieces(s, 1440)) for (let i = at; i < at + len; i++) on[i]++; return on; })));" % json.dumps(pairs))
    for (a, b), on in zip(pairs, got):
        assert on == [int(quiet_hours.inside(m, quiet_hours.minutes(a), quiet_hours.minutes(b))) for m in range(1440)], (a, b)


@pytest.mark.parametrize("kind, start, end, which, delta, want", [
    ("quiet", "22:00", "08:00", "start", -61, ("21:00", "08:00")),
    ("quiet", "22:07", "08:03", "start", 7, ("22:07", "08:03")),            # a click, or nearly
    ("quiet", "22:07", "08:03", "start", 8, ("22:15", "08:03")),            # onto the grid, the other end as typed
    ("quiet", "22:07", "08:03", "end", -8, ("22:07", "08:00")),
    ("quiet", "22:00", "08:00", "both", 180, ("01:00", "11:00")),
    ("quiet", "22:00", "08:00", "end", -900, ("22:00", "22:00")),           # past the start: never quiet, not all day
    ("quiet", "22:00", "08:00", "end", 5000, ("22:00", "21:45")),
    ("quiet", "22:00", "08:00", "start", -5000, ("08:15", "08:00")),
    ("quiet", "22:00", "22:00", "start", 60, ("22:00", "23:00")),           # both in one place: the way it is pulled
    ("quiet", "22:00", "22:00", "end", -60, ("21:00", "22:00")),
    ("play", "08:00", "21:00", "end", -5000, ("08:00", "08:15")),           # some hours always stay
    ("play", "08:00", "21:00", "end", 5000, ("08:00", "08:00")),            # all day: no hours limit
    ("play", "08:00", "08:00", "end", -60, ("08:00", "07:00")),
    ("play", "08:00", "08:00", "start", -60, ("08:00", "07:00")),
    ("play", "10:00", "01:00", "end", -120, ("10:00", "23:00")),
    ("dates", "12-14", "12-14", "end", -5, ("12-14", "12-14")),             # one day stays one, not a year
    ("dates", "12-14", "12-14", "start", 5, ("12-14", "12-14")),
    ("dates", "12-01", "12-31", "end", 6, ("12-01", "01-06")),
    ("dates", "02-28", "03-01", "start", 1, ("02-29", "03-01")),
    ("dates", "12-01", "12-31", "both", 31, ("01-01", "01-31")),
    ("dates", "01-01", "12-30", "end", 40, ("01-01", "12-31")),
])
def test_a_drag(kind, start, end, which, delta, want):
    got = _drag(kind, start, end, which, delta)
    assert (got["from"], got["to"]) == want


# ---------------------------------------------------------------- in a browser

PAGE = """<!doctype html><link rel="stylesheet" href="/static/css/app.css"><body>
<div id="tile" draggable="true" style="width:260px;padding:20px"></div><div id="themes" style="width:900px;padding:20px"></div>
<script type="module">
import { html, render, useState } from "/static/js/core/ui.js";
import { useSpan, DayDial, WeekGrid, YearRing } from "/static/js/core/schedule_art.js";
import { QuietHours } from "/static/js/core/title_options.js";
window.saves = []; window.tiles = 0; window.refuse = false; window.slow = 0;
addEventListener("dragstart", () => { window.tiles++; });
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
const KIND = new URLSearchParams(location.search).get("kind");
function Span() {
  const [v, setV] = useState(KIND === "play" ? ["08:00", "21:00"] : ["22:00", "08:00"]);
  const put = async (a, b) => { window.saves.push([a, b]); if (window.slow) await wait(window.slow); if (!window.refuse) setV([a, b]); };
  const sp = useSpan({ kind: KIND, from: v[0], to: v[1], put });
  return html`<input id="from" type="time" value=${sp.from} onChange=${(e) => sp.type({ from: e.target.value })} />
    <input id="to" type="time" value=${sp.to} onChange=${(e) => sp.type({ to: e.target.value })} />
    <${KIND === "play" ? WeekGrid : DayDial} sp=${sp} />`;
}
function Option() {
  const [v, setV] = useState("22:00 08:00 5");
  return html`<${QuietHours} value=${v} quiet=${{ start: "22:00", end: "08:00", volume: 5, volume_max: 63 }}
    put=${(x) => { window.saves.push(x); setV(x); }} />`;
}
function Themes() {
  const [list, setList] = useState([{ n: 1, name: "Usual" }, { n: 2, name: "Christmas", dates: { from: "12-01", to: "01-06" } },
    { n: 3, name: "Birthday", dates: { from: "12-14", to: "12-14" } }]);
  return html`<${YearRing} themes=${list} onLive=${(n, v) => { window.live = v; }} put=${(n, from, to) => { window.saves.push([n, from, to]);
    setList(list.map((t) => (t.n === n ? { ...t, dates: { from, to } } : t))); }} />`;
}
if (KIND === "dates") render(html`<${Themes} />`, document.getElementById("themes"));
else render(html`<${KIND === "option" ? Option : Span} />`, document.getElementById("tile"));
window.ready_ = true;
</script>"""


class _Files(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] != "/":
            return super().do_GET()
        body = PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def guess_type(self, path):
        # Windows can have .js registered as text/plain, which a module script refuses
        return "text/javascript" if str(path).endswith(".js") else super().guess_type(path)

    def log_message(self, *a):
        pass


class _Server(http.server.ThreadingHTTPServer):
    request_queue_size = 128                                # the page asks for its modules all at once; 5 turned some away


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
    srv = _Server(("127.0.0.1", 0), functools.partial(_Files, directory=WEBUI))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d/" % srv.server_port
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def show(browser, files):
    pages = []

    def make(kind, locale="en-US"):
        page = browser.new_context(viewport={"width": 1000, "height": 700}, locale=locale).new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.goto(files + "?kind=" + kind)
        page.wait_for_function("window.ready_ === true", timeout=15000)
        page.wait_for_selector(".sa")
        pages.append(page)
        return page
    yield make
    for p in pages:
        assert not p.errors
        p.context.close()


def _mid(loc):
    b = loc.bounding_box()
    return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2


def _round(page, knob, degrees, up=True, steps=12):
    """The *knob* pulled round the middle of its picture, clockwise."""
    (cx, cy), (x, y) = _mid(page.locator(".sa").first), _mid(knob)
    page.mouse.move(x, y)
    page.mouse.down()
    for i in range(1, steps + 1):
        a = math.radians(degrees * i / steps)
        page.mouse.move(cx + (x - cx) * math.cos(a) - (y - cy) * math.sin(a), cy + (x - cx) * math.sin(a) + (y - cy) * math.cos(a))
    if up:
        page.mouse.up()


def _boxes(page):
    return [page.locator("#from").input_value(), page.locator("#to").input_value()]


def test_the_dial_dragged_saves_once_and_the_box_follows(show):
    page = show("quiet")
    start = page.get_by_role("slider", name="Start of the quiet hours")
    _round(page, start, -15, up=False)
    assert _boxes(page) == ["21:00", "08:00"] and page.evaluate("saves") == []
    page.mouse.up()
    assert page.evaluate("saves") == [["21:00", "08:00"]]
    page.locator("#from").fill("20:07")
    assert start.get_attribute("aria-valuenow") == str(20 * 60 + 7)
    assert start.get_attribute("aria-valuetext").replace("\u202f", " ") == "8:07 PM"
    _round(page, page.get_by_role("slider", name="End of the quiet hours"), 30)
    assert page.evaluate("saves")[1:] == [["20:07", "08:00"], ["20:07", "10:00"]]
    assert page.evaluate("tiles") == 0


def test_escape_and_a_click_save_nothing(show):
    page = show("quiet")
    start = page.get_by_role("slider", name="Start of the quiet hours")
    _round(page, start, 60, up=False)
    assert _boxes(page)[0] == "02:00"
    page.keyboard.press("Escape")
    page.mouse.up()
    page.mouse.click(*_mid(start))
    assert _boxes(page) == ["22:00", "08:00"] and page.evaluate("saves") == []


def test_held_arrow_keys_save_once(show):
    page = show("quiet")
    page.get_by_role("slider", name="End of the quiet hours").focus()
    for _ in range(3):
        page.keyboard.down("ArrowRight")
    page.keyboard.up("ArrowRight")
    assert page.evaluate("saves") == [["22:00", "08:45"]]


def test_a_refused_time_goes_back_and_a_slow_save_does_not(show):
    page = show("quiet")
    page.evaluate("window.slow = 2200")
    start = page.get_by_role("slider", name="Start of the quiet hours")
    _round(page, start, -15)
    page.wait_for_timeout(1900)                                             # still being saved
    assert _boxes(page) == ["21:00", "08:00"]
    _round(page, start, -15)                                                # the first save's answer comes in meanwhile
    page.wait_for_timeout(700)
    assert _boxes(page) == ["20:00", "08:00"]
    page.wait_for_function("document.querySelector('#from').value === '20:00' && saves.length === 2")
    page.wait_for_timeout(3500)
    assert _boxes(page) == ["20:00", "08:00"]
    page.evaluate("window.slow = 0; window.refuse = true")
    _round(page, start, -15)
    page.wait_for_function("document.querySelector('#from').value === '20:00'", timeout=5000)


def test_the_week_grid(show):
    page = show("play")
    week = page.locator(".sa-week").bounding_box()
    x, y = _mid(page.get_by_role("slider", name="End of the play times").locator(".sa-grip"))
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + week["width"] / 232 * 192 / 24 * 2, y, steps=6)
    page.mouse.up()
    assert page.evaluate("saves") == [["08:00", "23:00"]] and page.evaluate("tiles") == 0
    assert page.locator(".sa-play").count() == 7
    page.locator("#to").fill("02:00")                                       # over midnight: two parts a day
    assert page.locator(".sa-play").count() == 14


def test_the_clock_is_the_one_the_boxes_show(show):
    assert "12 AM" in show("play").locator(".sa-week").text_content()
    page = show("play", locale="de-DE")
    assert "AM" not in page.locator(".sa-week").text_content()
    assert page.get_by_role("slider", name="End of the play times").get_attribute("aria-valuetext") == "21:00"


def test_the_other_makers_value_keeps_its_volume(show):
    page = show("option")
    _round(page, page.get_by_role("slider", name="Start of the quiet hours"), -15)
    page.locator("input[type=time]").nth(1).fill("07:20")
    assert page.evaluate("saves") == ["21:00 08:00 5", "21:00 07:20 5"]


def test_the_year_ring(show):
    page = show("dates")
    day = 360 / 366
    _round(page, page.get_by_role("slider", name="Last day of Christmas"), 25 * day, up=False)
    assert page.evaluate("live") == {"from": "12-01", "to": "01-31"} and page.evaluate("saves") == []
    page.mouse.up()
    assert page.evaluate("saves") == [[2, "12-01", "01-31"]]
    # a birthday's two handles stand apart, and its last day pulled back past its first stays that day
    first, last = page.get_by_role("slider", name="First day of Birthday"), page.get_by_role("slider", name="Last day of Birthday")
    (x1, y1), (x2, y2) = _mid(first), _mid(last)
    assert math.hypot(x1 - x2, y1 - y2) > first.bounding_box()["width"] * 0.9
    _round(page, last, -20 * day)
    assert len(page.evaluate("saves")) == 1
    _round(page, last, 2 * day)
    assert page.evaluate("saves")[1:] == [[3, "12-14", "12-16"]]
