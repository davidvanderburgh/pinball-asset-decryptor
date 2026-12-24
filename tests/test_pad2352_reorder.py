"""PAD-2352: one way to reorder a list by dragging (js/core/reorder.js), and what each list saves when a row is dropped.

The sums run in Node. The drag itself runs in a real browser on a bare page of eight rows: the row lifts, the others make
room, it settles where it was dropped, Escape sends it home, and with less motion asked for nothing slides. The saving is
the pages' own: the build queue, the attract items and the Jersey Jack attract page.
"""
import functools
import http.server
import json
import os
import shutil
import subprocess
import threading

import pytest

from pinball_decryptor.core import build_queue
from tests.test_webui_attract import _open, _seq, _stub
from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEBUI = os.path.join(ROOT, "pinball_decryptor", "webui")


# ---------------------------------------------------------------------------------------------- the sums
def _node(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    url = "file:///" + os.path.join(WEBUI, "static", "js", "core", "reorder.js").replace("\\", "/").lstrip("/")
    js = "globalThis.window ??= globalThis;\nconst R = await import(%s);\n%s" % (json.dumps(url), body)
    r = subprocess.run([node, "--input-type=module", "-e", js], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# four rows of 30 with 10 between them, the third one taller
ROWS = """
const els = [["a", 0, 30], ["b", 40, 70], ["c", 80, 130], ["d", 140, 170]]
  .map(([id, top, bottom]) => ({ id, zone: "", stop: true, top, bottom }));
const zones = [{ name: "", top: 0, bottom: 170 }];
const out = (x) => console.log(JSON.stringify(x));
"""


def test_a_row_lands_at_the_nearest_spot():
    got = _node(ROWS + """
      const at = (p, top) => { const t = R.landing(els, zones, p, top, () => "place"); return [t.q, t.by, t.after]; };
      out([at(0, 5), at(0, 45), at(0, 139), at(3, 100), at(3, 2), at(2, 78)]);""")
    assert got == [[0, None, False], [2, "b", True], [4, "d", True], [2, "c", False], [0, "a", False], [2, None, False]]


def test_the_rows_it_passed_close_up_behind_it():
    got = _node(ROWS + """
      const room = R.roomOf(els, 0);
      out([room, R.shifts(els, 0, 3, room), R.shifts(els, 3, 1, 40), R.shifts(els, 1, 1, 40),
           R.landTop(els, 0, 4), R.landTop(els, 3, 1)]);""")
    assert got == [40, [0, -40, -40, 0], [0, 40, 40, 0], [0, 0, 0, 0], 140, 40]


def test_a_row_dragged_into_a_folder():
    got = _node("""
      const row = (id, zone, top) => ({ id, zone, stop: true, top, bottom: top + 30 });
      const els = [row("a", "", 0), row("b", "", 40), row("x", "F", 120), row("y", "F", 160)];
      const zones = [{ name: "", top: 0, bottom: 70 }, { name: "F", top: 80, bottom: 200 }];
      const at = (top, how) => { const t = R.landing(els, zones, 0, top, how); return [t.q, t.zone, t.by, t.after, t.into]; };
      console.log(JSON.stringify([at(118, () => "place"), at(170, () => "place"), at(118, () => "into"), at(118, () => "")]));""")
    assert got == [[2, "F", "x", False, False], [4, "F", "y", True, False], [0, "F", None, False, True],
                   [2, "", "b", True, False]]


def test_the_new_order_and_the_ids_kept_through_it():
    got = _node("""
      let n = 0; const fresh = () => "n" + (n += 1);
      const one = R.matchIds([], ["p", "q", "q"], fresh);
      const moved = R.matchIds(one, ["q", "q", "p"], fresh);
      const typed = R.matchIds(one, ["p", "Q!", "q"], fresh);
      const more = R.matchIds(one, ["p", "new", "q", "q"], fresh);
      const ids = (x) => x.map((k) => k.id);
      console.log(JSON.stringify([R.besideOf(["a", "b", "c"], "a", "c", true), R.besideOf(["a", "b", "c"], "c", "a", false),
                                  ids(one), ids(moved), ids(typed), ids(more)]));""")
    assert got == [["b", "c", "a"], ["c", "a", "b"], ["n1", "n2", "n3"], ["n2", "n3", "n1"], ["n1", "n2", "n3"],
                   ["n1", "n4", "n2", "n3"]]


# ---------------------------------------------------------------------------------------------- the drag
INIT = "Object.defineProperty(Navigator.prototype, 'webdriver', { get: () => false });"     # scripted pages are still

PAGE = """<!doctype html><link rel="stylesheet" href="/static/css/app.css"><body>
<div id="app" style="width:400px;margin:20px"></div>
<script type="module">
import { html, render, useState } from "/static/js/core/ui.js";
import { besideOf, useReorder } from "/static/js/core/reorder.js";
window.saved = []; window.answer = true;
const List = () => {
  const [ids, set] = useState(["a", "b", "c", "d", "e", "f", "g", "h"]);
  const ro = useReorder({ order: ids, canDrag: (id) => id !== "h", onDrop: async (id, to) => {
    saved.push([id, to.by, to.after, to.steps]);
    await new Promise((ok) => setTimeout(ok, 40));
    if (answer) set(besideOf(ids, id, to.by, to.after));
    return answer;
  } });
  return html`<div ...${ro.list}>${ids.map((id) => html`<div key=${id} id=${id} ...${ro.row(id)}
    style="height:30px;margin-bottom:10px;background:var(--card)">${id} <button>x</button></div>`)}</div>`;
};
render(html`<${List} />`, document.getElementById("app"));
window.order = () => [...document.querySelectorAll("[data-ro]")].map((e) => e.id).join("");
window.top_ = (id) => Math.round(document.getElementById(id).getBoundingClientRect().top - 20);
window.left_ = () => document.querySelectorAll("[data-ro-state], .ro-line, [style*='translate']").length
  + (document.documentElement.hasAttribute("data-ro-drag") ? 1 : 0);
window.ready_ = true;
</script>"""


class _Files(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] != "/":
            super().do_GET()
            return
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
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Files, directory=WEBUI))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    b.url = "http://127.0.0.1:%d/" % srv.server_port
    yield b
    b.close()
    pw.stop()
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def bare(browser):
    made = []

    def make(motion="no-preference"):
        ctx = browser.new_context(reduced_motion=motion, viewport={"width": 600, "height": 500})
        made.append(ctx)
        page = ctx.new_page()
        page.errors = []
        page.on("pageerror", lambda e: page.errors.append(str(e)))
        page.add_init_script(INIT)
        page.goto(browser.url)
        page.wait_for_function("window.ready_")
        page.wait_for_timeout(100)
        return page

    yield make
    for ctx in made:
        ctx.close()


def _hold(page, row, down):
    """Press on a row and move the pointer *down* px, still held."""
    box = page.locator("#" + row).bounding_box()
    x, y = box["x"] + 200, box["y"] + 15
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x, y + (8 if down > 0 else -8))
    page.mouse.move(x, y + down, steps=4)
    page.wait_for_timeout(350)


def test_the_others_make_room_and_the_row_settles_where_it_is_dropped(bare):
    page = bare()
    _hold(page, "b", 90)
    assert page.evaluate("order()") == "abcdefgh"                                # nothing is moved in the page yet
    assert page.evaluate("[top_('a'), top_('c'), top_('d'), top_('e')]") == [0, 40, 80, 160]
    assert page.evaluate("top_('b')") == 130 and page.evaluate("document.getElementById('b').dataset.roState") == "lift"
    page.mouse.up()
    page.wait_for_function("order() === 'acdbefgh'")
    page.wait_for_timeout(400)
    assert page.evaluate("saved") == [["b", "d", True, 2]]
    assert page.evaluate("['a','c','d','b','e'].map(top_)") == [0, 40, 80, 120, 160]
    assert page.evaluate("left_()") == 0 and not page.errors


def test_escape_or_a_refused_save_sends_it_home(bare):
    page = bare()
    _hold(page, "f", -130)
    page.keyboard.press("Escape")
    page.mouse.up()
    page.wait_for_timeout(400)
    assert page.evaluate("[saved.length, order(), top_('f'), left_()]") == [0, "abcdefgh", 200, 0]
    page.evaluate("answer = false")
    _hold(page, "f", -130)
    page.mouse.up()
    page.wait_for_timeout(600)
    assert page.evaluate("[saved.length, order(), top_('f'), left_()]") == [1, "abcdefgh", 200, 0]
    assert not page.errors


def test_a_click_a_button_and_a_fixed_row_do_not_drag(bare):
    page = bare()
    page.click("#c")
    _hold(page, "h", -90)
    assert page.evaluate("left_()") == 0
    page.mouse.up()
    b = page.locator("#c button").bounding_box()
    page.mouse.move(b["x"] + 3, b["y"] + 5)
    page.mouse.down()
    page.mouse.move(b["x"] + 3, b["y"] + 90, steps=4)
    page.wait_for_timeout(60)
    assert page.evaluate("left_()") == 0
    page.mouse.up()
    assert page.evaluate("[saved.length, order()]") == [0, "abcdefgh"]


def test_with_less_motion_a_line_shows_the_place_and_nothing_slides(bare):
    page = bare("reduce")
    _hold(page, "b", 90)
    assert page.evaluate("['a','b','c','d','e'].map(top_)") == [0, 40, 80, 120, 160]
    assert page.evaluate("Math.round(document.querySelector('.ro-line').getBoundingClientRect().top - 20)") == 154
    page.evaluate("""() => { window.ran = 0; const was = Element.prototype.animate;
      Element.prototype.animate = function (...a) { ran += 1; return was.apply(this, a); }; }""")
    page.mouse.up()
    page.wait_for_function("order() === 'acdbefgh'")
    assert page.evaluate("[ran, left_(), top_('b')]") == [0, 0, 120]
    assert not page.errors


# ---------------------------------------------------------------------------------------------- what is saved
def test_a_build_dropped_beside_another(tmp_path):
    path = str(tmp_path / "queue.json")
    q = build_queue.BuildQueue(path)
    q.rows = [{"id": k, "state": build_queue.WAITING} for k in "abcd"]

    def ids():
        return "".join(r["id"] for r in q.rows)
    assert q.place("a", "c", True) and ids() == "bcad"
    assert q.place("d", "b") and ids() == "dbca"
    q.rows[0]["state"] = build_queue.DONE
    for row, by in (("d", "a"), ("a", "d"), ("a", "a"), ("a", "zz"), ("zz", "a")):
        assert q.place(row, by) is False                 # one that has ended stays, and nothing goes beside it
    assert ids() == "dbca"
    with open(path, encoding="utf-8") as f:
        assert '"b"' in f.read()


def test_an_attract_item_dragged_past_one_just_like_it(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import attract_items as AI
    _stub(monkeypatch)
    proj = str(tmp_path / "proj")
    os.makedirs(proj)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        for _ in range(3):
            assert w.call("attract.add", "text", 1, 1, "after") is True
        w.call("attract.set_text", next(r["i"] for r in w.state("attract")["seq"] if r["t"] != "game"), "ONE")
        before = _seq(w)
        at = [k for k, s in enumerate(before) if s.startswith("Text")]
        assert len(at) == 3
        items = [r["i"] for r in w.state("attract")["seq"] if r["t"] != "game"]
        saves = []
        real = AI.save
        monkeypatch.setattr(AI, "save", lambda *a, **k: (saves.append(1), real(*a, **k))[1])
        assert w.call("attract.move_by", items[0], 2) is True
        assert len(saves) == 1                           # one drop, one save
        after = _seq(w)
        assert sorted(after) == sorted(before) and after != before
        assert [s for s in after if s.startswith("Text")] == [before[at[1]], before[at[2]], before[at[0]]]


def test_a_jersey_jack_attract_item_dragged(tmp_path, monkeypatch):
    monkeypatch.setenv("PAD_JJP_MODES_DIR", str(tmp_path / "jjp_modes"))
    card = tmp_path / "Godfather-v02.03.iso"
    card.write_bytes(b"")
    with web_app(tmp_path, mfr="jjp") as w:
        w.run(lambda: w.window.extract_input_var.set(str(card)))
        w.call("attract.refresh")
        for t in ("ONE", "TWO", "THREE"):
            assert w.call("attract.mk_add_text", t) is True

        def said():
            return [i["text"] for i in w.state("attract")["mk"]["items"]]
        assert w.call("attract.mk_move_by", 0, 2) is True and said() == ["TWO", "THREE", "ONE"]
        assert w.call("attract.mk_move_by", 2, -1) is True and said() == ["TWO", "ONE", "THREE"]
        for i, steps in ((0, 0), (0, -1), (2, 1), (9, -1)):
            assert w.call("attract.mk_move_by", i, steps) is False
        w.call("attract.refresh")
        assert said() == ["TWO", "ONE", "THREE"]


def test_the_flipper_codes_own_set_dragged(tmp_path, monkeypatch):
    from pinball_decryptor.plugins.stern import attract_items as AI
    _stub(monkeypatch)
    proj = str(tmp_path / "proj")
    os.makedirs(proj)
    clips = [str(tmp_path / ("c%d.mp4" % k)) for k in (1, 2, 3)]
    for f in clips:
        open(f, "wb").close()
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, proj)
        w.answers.append(clips)
        assert w.call("attract.code_add", "clip") is True
        assert w.call("attract.code_move_by", 0, 2) is True and w.call("attract.code_move_by", 1, 5) is False
        assert [r["file"] for r in w.state("attract")["code_set"]] == ["c2.mp4", "c3.mp4", "c1.mp4"]
        assert len(AI.load(proj).code_items) == 3

