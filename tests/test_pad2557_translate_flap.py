"""PAD-2557: a Translate run turns each line over as it is done, and the list follows.

The real window (js/tabs/translate.js) in a real browser, with a made-up run behind it.  What must hold: lines turn once, in the
order they were done, and only for the translator's own work; the list follows until the user touches it and goes back at the end;
a finished run is the plain list; and nothing moves for a computer set to less motion.
"""

import os
import re

import pytest

from tests import test_pad2299_row_slide as slide

browser, files, bare = slide.browser, slide.files, slide.bare       # its fixtures, on this file's page

PAGE = """<!doctype html><link rel="stylesheet" href="/static/css/app.css"><body><div id="app"></div>
<script type="module">
let rev = 0;
const rows = Array.from({ length: 200 }, (_, i) => ({ key: "k" + i, en: "LINE " + i, to: "", source: "", state: "", size: 100, can: false,
  on: false, good: false, look: "", used: false, taken: false, rev: ++rev }));
window.asked = [];
window.fetch = async (path, o) => {
  const { m, a } = JSON.parse(o.body);
  asked.push(m);
  const r = m.endsWith("tr_rows") ? { rows: rows.filter((r) => r.rev > a[0]).map((r) => ({ ...r })), rev } : true;
  return { json: async () => ({ ok: true, r }) };
};
const { html, render } = await import("/static/js/core/ui.js");
const { state } = await import("/static/js/core/store.js");
const { TranslateModal } = await import("/static/js/tabs/translate.js");
let tr = { busy: "", lang: "de", langs: [{ value: "de", label: "German (Deutsch)" }, { value: "fr", label: "French" }], rev, done: 0, total: 0 };
window.show = (more) => { tr = { ...tr, ...more }; state.text = { tr }; render(html`<${TranslateModal} ns="text" />`, document.getElementById("app")); };
window.fill = (i, more) => Object.assign(rows[i], { to: "ZEILE " + i, source: "model", can: true, good: true, rev: ++rev }, more);
window.batch = (from, n, more) => { for (let i = from; i < from + n; i++) fill(i); show({ rev, total: 200, done: from + n, ...more }); };
window.latest = () => show({ rev });
window.run = async () => { show({ busy: "translate", total: 200 }); await wait(80); };
window.wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
window.box = () => document.querySelector(".tr-table .scroller");
window.cell = (i) => document.querySelector(`.tr-words[data-line="k${i}"]`);
window.nFlaps = () => document.querySelectorAll(".tr-flap").length;
window.turned = [];
document.addEventListener("animationstart", (e) => { if (e.animationName === "flap-fall") turned.push(e.target.textContent); });
show({});
await wait(150);
window.ready_ = true;
</script>"""


@pytest.fixture(autouse=True)
def _page(monkeypatch):
    monkeypatch.setattr(slide, "PAGE", PAGE)


def lines(*numbers):
    return ["LINE %d" % n for n in numbers]


def test_lines_turn_once_in_the_order_they_were_done_the_last_ones_too(bare):
    got = bare().evaluate("""async () => {
      await run();
      const waits = [cell(0).placeholder, cell(0).value];
      batch(0, 3); await wait(60);
      const mid = [nFlaps(), getComputedStyle(cell(0)).color, cell(0).value];
      await wait(340); batch(3, 2);
      await wait(400); batch(5, 2, { busy: "" });              // the run is over as its last lines come
      await wait(1100);
      return { waits, mid, turned, left: nFlaps(), value: cell(6).value, waiting: cell(9).placeholder, cls: cell(6).className,
               plain: getComputedStyle(cell(0)).color }; }""")
    assert got["waits"] == ["LINE 0", ""]
    assert got["mid"] == [3, "rgba(0, 0, 0, 0)", "ZEILE 0"]
    assert got["turned"] == lines(*range(7))
    assert got["left"] == 0 and got["value"] == "ZEILE 6" and got["waiting"] == "" and got["cls"] == "tr-words"
    assert got["plain"] != "rgba(0, 0, 0, 0)"


def test_only_the_translators_new_words_turn(bare):
    got = bare().evaluate("""async () => {
      fill(0); latest(); await wait(100);                                          // a change with no run
      await run();
      fill(1, { source: "you" }); fill(2, { source: "same", to: "" }); fill(3, { to: "LINE 3" }); fill(0, { to: "NEU" }); latest();
      await wait(150);
      cell(4).focus(); batch(4, 2); await wait(700);                                // the user is in line 4
      show({ busy: "" }); await wait(100);
      fill(6); latest(); await wait(100);                                          // after the run
      await run(); show({ busy: "load", lang: "fr" }); await wait(50);
      fill(7); show({ rev: 1e9, busy: "" }); await wait(150);                         // another language
      return [turned, cell(0).value]; }""")
    assert got == [lines(5), "NEU"]


def test_a_line_out_of_view_just_changes(bare):
    got = bare().evaluate("""async () => {
      await run();
      box().dispatchEvent(new WheelEvent("wheel", { bubbles: true }));
      const top = box().scrollTop;
      fill(1); fill(150); latest(); await wait(700);
      return [turned, box().scrollTop === top]; }""")
    assert got == [lines(1), True]


def test_a_big_batch_has_all_started_before_the_next(bare):
    got = bare().evaluate("""async () => {
      const { flaps } = await import("/static/js/core/flap.js");
      const f = flaps(() => false), keys = Array.from({ length: 30 }, (_, i) => "a" + i);
      f.add(keys, 1000);
      const at = keys.map((k) => f.at(k, 1000));
      f.add(["a0", "b"], 1100);                          // sooner than expected: a0 goes on, b waits for the others
      return [at[0], Math.max(...at) <= 1400, at.every((t, i) => !i || t >= at[i - 1]), f.at("a0", 1100), f.at("b", 1100) >= at[29],
              f.at("a0", 1480), f.left(5000)]; }""")
    assert got == [1000, True, True, 1000, True, None, 0]


FOLLOW = """async (touch) => {
  box().scrollTop = 40; await wait(60);
  await run();
  batch(0, 30); await wait(900);
  const at = box().scrollTop, y = cell(29).getBoundingClientRect().top - box().getBoundingClientRect().top;
  if (touch === "wheel") box().dispatchEvent(new WheelEvent("wheel", { bubbles: true }));
  if (touch === "filter") { [...document.querySelectorAll(".tr-tools button")].find((b) => b.textContent === "Ticked").click(); await wait(80); }
  const held = box().scrollTop;
  batch(30, 20); await wait(900);
  const on = box().scrollTop;
  show({ busy: "" }); await wait(1700);
  return { at, mid: y / box().clientHeight, held, on, end: box().scrollTop }; }"""


def test_the_list_follows_and_goes_back(bare):
    got = bare().evaluate(FOLLOW, "")
    assert got["at"] > 500 and .4 < got["mid"] < .65 and got["on"] > got["at"] + 600 and got["end"] == 40


@pytest.mark.parametrize("touch", ["wheel", "filter"])
def test_the_list_is_the_users_once_touched(bare, touch):
    got = bare().evaluate(FOLLOW, touch)
    assert got["on"] == got["held"] == got["end"]


@pytest.mark.parametrize("kw", [{"motion": "reduce"}, {"query": "?settle"}])
def test_nothing_moves_with_less_motion(bare, kw):
    got = bare(**kw).evaluate("""async () => { await run(); batch(0, 30); await wait(60);
      const now = [nFlaps(), cell(0).value, getComputedStyle(cell(0)).color !== "rgba(0, 0, 0, 0)"];
      await wait(300); return [...now, turned, box().scrollTop]; }""")
    assert got == [0, "ZEILE 0", True, [], 0]


def test_the_flap_lies_on_the_boxs_own_letters(bare):
    """Its first and last picture are the plain row, so nothing jumps as it comes and goes."""
    page = bare()
    page.evaluate("async () => { await run(); }")
    clip = page.evaluate("""() => { const b = cell(0).closest(".tr-to").getBoundingClientRect();
      return { x: b.x, y: b.y, width: b.width, height: b.height }; }""")
    shot = lambda: page.screenshot(clip=clip, animations="allow")
    before = shot()
    page.evaluate("""() => new Promise((ok) => {
      const hold = () => { const all = document.getAnimations().filter((a) => a.effect.target.closest(".tr-flap"));
        if (!all.length) return requestAnimationFrame(hold);
        window.held = all; for (const a of all) { a.pause(); a.currentTime = 0; } ok(); };
      fill(0); latest(); hold(); })""")
    first = shot()
    page.evaluate("() => { for (const a of held) a.currentTime = a.effect.getComputedTiming().endTime - .01; }")
    last = shot()
    page.evaluate("() => wait(700)")
    after = shot()
    assert page.evaluate("nFlaps()") == 0
    assert _apart(before, first) <= 12 and _apart(last, after) <= 12


def _apart(a, b):
    """The biggest difference of a pixel (0-255): letters on a layer of their own are smoothed a little differently."""
    import io

    from PIL import Image, ImageChops
    a, b = (Image.open(io.BytesIO(x)).convert("RGB") for x in (a, b))
    return max(hi for _, hi in ImageChops.difference(a, b).getextrema())


def test_the_time_of_a_turn_is_the_stylesheets():
    root = os.path.join(slide.WEBUI, "static")
    with open(os.path.join(root, "css", "app.css"), encoding="utf-8") as f:
        slow = int(re.search(r"--dur-slow: (\d+)ms", f.read()).group(1))
    with open(os.path.join(root, "js", "core", "flap.js"), encoding="utf-8") as f:
        assert int(re.search(r"FLAP_MS = (\d+)", f.read()).group(1)) == 2 * slow
