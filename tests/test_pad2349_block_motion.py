"""PAD-2349: blocks part to show where a dragged one will land, and it slides into that place when let go.

The arithmetic and the editor's own drop are run in Node; scripts/shot_pad2349.py drags in the real page, where it also
measures a 200-block mode.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from tests.test_pad2195_palette_tips import _src
from tests.test_pad612_mode_views import _UI, _stage

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pinball_decryptor", "webui", "static")

_RUN = r"""
const B = await import("./tabs/modes_blocks.js");
const M = await import("./core/blockmotion.js");
const out = {};
let seed = 7;
const rnd = (n) => { seed = (seed * 1103515245 + 12345) % 2147483648; return Math.floor(seed / 65536) % n; };
const key = (p) => p.join("/");
const at = (d, p) => p.reduce((x, k) => x[k], d);

// the grip's own dragstart, dug out of what the stack draws
const calls = (x) => (Array.isArray(x) ? x.flatMap(calls) : typeof x === "function" ? [x] : []);
function take(ed, stack, i, el = null) {
  const stmt = calls(B.Stack({ list: at(ed.prog, stack), path: stack, ed })).find((f) => f.name === "Stmt");
  const start = calls(stmt({ b: { op: "log", text: "" }, path: [...stack, i], ed })).find((f) => /dragging = \{ from: stack/.test(String(f)));
  start({ stopPropagation() {}, currentTarget: { closest: () => el }, dataTransfer: { setData() {}, setDragImage() {} } });
}
const grow = (deep) => Array.from({ length: 1 + rnd(4) }, () => (deep && rnd(3) === 0
  ? { op: "if", cond: null, then: rnd(4) ? grow(deep - 1) : [], else: rnd(2) ? grow(deep - 1) : null } : { op: "log", text: "x" }));
const stacks = (prog) => {
  const found = [];
  const walk = (list, p) => { found.push(p); list.forEach((b, i) => ["then", "else"].forEach((k) => b[k] && walk(b[k], [...p, i, k]))); };
  prog.scripts.forEach((s, i) => walk(s.do, ["scripts", i, "do"]));
  return found;
};
// every block, and every stack, is where movedPath says it went, over many made-up moves and copies
out.wrong = []; out.moves = 0;
for (let n = 0; n < 4000; n++) {
  const prog = { name: "x", scripts: [{ hat: {}, do: grow(3) }, { hat: {}, do: grow(2) }] };
  const ed = B.useEd({ slug: "x", prog, edit: (f) => f(prog), folds: { set() {} } }, {});
  const all = stacks(prog), full = all.filter((p) => at(prog, p).length);
  const from = full[rnd(full.length)], i = rnd(at(prog, from).length);
  const copy = rnd(4) === 0;
  const own = key([...from, i]);
  const to = all[rnd(all.length)];
  if ((key(to) + "/").startsWith(own + "/")) continue;             // not into itself: the page never offers it
  const j = rnd(at(prog, to).length + 1);
  const was = new Map();
  for (const p of all) { was.set(at(prog, p), p); at(prog, p).forEach((b, k) => was.set(b, [...p, k])); }
  const block = at(prog, [...from, i]), text = JSON.stringify(block), before = JSON.stringify(prog);
  const move = { from: copy ? null : from, i, to, j };
  take(ed, from, i);
  ed.dropAt(to, j, copy);
  out.moves++;
  let bad = JSON.stringify(at(prog, M.landPath(move))) !== text || (at(prog, M.landPath(move)) === block) === copy;
  for (const [x, p] of was) { try { bad = bad || at(prog, M.movedPath(p, move)) !== x; } catch (e) { bad = true; } }
  if (bad) out.wrong.push([before, move]);
}
out.wrong = out.wrong.slice(0, 2);

// an open gap does not change which line the pointer picks
const rest = [0, 30, 60, 74, 110, 140].map((top, i) => ({ i, top, bottom: top + 5 }));
out.picks = [];
for (const lit of rest) {
  const mid = lit.top + 2.5, extra = 40;
  const pick = (y) => B.nearestLine(M.aimY(y, { mid, extra }), rest).i;
  for (let y = -5; y < 150; y++) if (pick(y > mid ? y + extra : y) !== B.nearestLine(y, rest).i) out.picks.push([lit.i, y]);
  for (let y = 0; y <= extra; y++) if (pick(mid + y) !== lit.i) out.picks.push([lit.i, "inside", y]);
}
out.room = [0, 20, 50, 900].map(M.roomFor);
out.sizes = [M.LINE, M.LINE_EMPTY, M.ROOM_MIN];

// the drop area itself, with motion and without: entered is as good as over, and a block's own place never opens
const box = (top, bottom) => ({ top, bottom, left: 0, right: 500, width: 500 });
const plain = { contains: () => false, toggle() {}, add() {}, remove() {} };
const gap = (i, top) => ({ dataset: { bkGap: "scripts/0/do", i: String(i) }, classList: plain, parentElement: { classList: plain },
  getBoundingClientRect: () => box(top, top + 5) });
function drag(quiet) {
  globalThis.window = { matchMedia: () => ({ matches: quiet }), location: { search: "?motion=1" }, innerHeight: 900 };
  globalThis.matchMedia = window.matchMedia; globalThis.location = window.location;
  globalThis.document = { documentElement: { classList: plain }, querySelector: () => null };
  globalThis.getComputedStyle = () => ({ getPropertyValue: () => "160ms" });
  const prog = { name: "x", scripts: [{ hat: {}, do: [1, 2, 3, 4].map((n) => ({ op: "log", text: "b" + n })) }] };
  const ed = B.useEd({ slug: "x", prog, edit: (f) => f(prog), folds: { set() {} } }, {});
  const gaps = [100, 130, 160, 190, 220].map((top, i) => gap(i, top));
  const zone = { contains: () => true, closest: () => null, classList: plain, style: { setProperty() {} }, isConnected: false, querySelector: () => null,
    querySelectorAll: (q) => (q === "[data-bk-gap]" ? gaps : []), getBoundingClientRect: () => box(90, 600) };
  const z = B.dropZone(ed);
  const e = (y) => ({ currentTarget: zone, clientX: 50, clientY: y, dataTransfer: {}, preventDefault() {}, stopPropagation() {} });
  take(ed, ["scripts", 0, "do"], 0);
  const lit = [];
  z.onDragOver(e(132)); lit.push(ed.aim.get());
  z.onDragEnter(e(192)); lit.push(ed.aim.get());
  z.onDrop(e(192));
  return { lit, after: prog.scripts[0].do.map((b) => b.text) };
}
out.moving = drag(false);
out.quiet = drag(true);
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not here")
    tmp = tmp_path_factory.mktemp("motion")
    stubs = _stage(tmp, ("modes_blocks.js", "modes_myblocks.js", "modes_shownum.js", "modes_palette_help.js", "modes_views.js"))
    names = set().union(*stubs.values()) - {"useState", "useRef", "useEffect", "call", "html"}
    ui = _UI.replace("export const html = () => null;", "export const html = (text, ...vals) => vals;")
    assert ui != _UI
    (tmp / "core" / "ui.js").write_text(ui + "".join("export const %s = () => null;\n" % n for n in sorted(names)), encoding="utf-8")
    for name in ("colsort.js", "blockmotion.js", "motion.js", "undomark.js", "lightfx.js"):
        shutil.copy(os.path.join(STATIC, "js", "core", name), str(tmp / "core" / name))
    (tmp / "tabs" / "modes_dialogs.js").write_text("export const PlayButton = () => null;\n", encoding="utf-8")
    (tmp / "tabs" / "modes_watch.js").write_text("export const useWatching = () => null, VarNow = null, TimerNow = null, WatchStrip = null, ClockLine = null;\n", encoding="utf-8")
    (tmp / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp / "run.js").write_text(_RUN, encoding="utf-8")
    r = subprocess.run([node, "run.js"], cwd=str(tmp), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def test_every_block_is_followed_through_a_drop(got):
    """A block moved into an If lower in its own stack stopped with an error: the move shifts that If's place."""
    assert got["moves"] > 2000 and got["wrong"] == []


def test_an_open_gap_does_not_change_the_pick(got):
    assert got["picks"] == []


def test_the_gap_opens_and_the_block_lands_in_it(got):
    assert got["moving"]["lit"] == [{"path": ["scripts", 0, "do"], "i": 1},                    # its own place: nothing to open
                                    {"path": ["scripts", 0, "do"], "i": 3, "open": True}]      # entered, never "over"
    assert got["moving"]["after"] == ["b2", "b3", "b1", "b4"]


def test_with_reduced_motion_the_line_only_lights(got):
    assert got["quiet"]["lit"][1] == {"path": ["scripts", 0, "do"], "i": 3}
    assert got["quiet"]["after"] == got["moving"]["after"]
    with open(os.path.join(STATIC, "css", "tabs", "modes.css"), encoding="utf-8") as f:
        assert "@media (prefers-reduced-motion: reduce) { .bk-gap { transition: none; } }" in f.read()


def test_the_heights_are_the_style_sheets(got):
    with open(os.path.join(STATIC, "css", "tabs", "modes.css"), encoding="utf-8") as f:
        css = f.read()
    line, empty, room = got["sizes"]
    assert re.search(r"^\.bk-gap \{ height: %dpx;" % line, css, re.M)
    assert re.search(r"\.bk-stack\.bk-empty > \.bk-gap \{[^}]*height: %dpx" % empty, css)
    assert "var(--bk-room, %dpx)" % room in css
    assert got["room"] == [34, 34, 50, 72]


def test_the_strip_for_a_new_script_is_one_piece():
    assert "<${NewScript} ed=${ed}" in _src("modes_blocks.js") and "<${NewScript} ed=${ed}" in _src("modes_jjp.js")
    for name in ("modes_blocks.js", "modes_jjp.js", "modes_rules.js"):
        assert "ed.over" not in _src(name)                          # what is lit is ed.aim, not a redraw of the editor
