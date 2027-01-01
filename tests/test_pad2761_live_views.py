"""PAD-2761: the Timeline, Story, Node graph, Rule cards and the other views run with the game.

The arithmetic and the painting are run in Node on a made-up page; scripts/rig_pad2761.py and look_pad2761.py show and
measure the real one while the emulator plays the mode.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "pinball_decryptor", "webui", "static")
TABS = os.path.join(STATIC, "js", "tabs")

_UI = r"""
// hooks that last from one drawing to the next, effects run after it when what they hang on changed
let cells = [], at = 0, due = [];
const cell = (make) => { const i = at++; return cells[i] || (cells[i] = make()); };
export const useState = (init) => { const c = cell(() => ({ v: typeof init === "function" ? init() : init }));
  return [c.v, (v) => { c.v = typeof v === "function" ? v(c.v) : v; }]; };
export const useRef = (v) => cell(() => ({ current: v }));
export const useEffect = (fn, deps) => { const c = cell(() => ({ deps: null }));
  if (!c.deps || deps.some((d, i) => d !== c.deps[i])) due.push(() => { if (c.off) c.off(); c.deps = deps; c.off = fn(); }); };
export const begin = () => { cells = []; };
export const draw = (fn) => { at = 0; due = []; const r = fn(); due.forEach((f) => f()); return r; };
export const unmount = () => { cells.forEach((c) => c.off && c.off()); cells = []; };
export const html = (text, ...vals) => vals;
export const Button = null, tip = () => ({}), cx = (...a) => a.filter(Boolean).join(" "), call = () => {};
"""

_RUN = r"""
const V = await import("./tabs/modes_views.js");
const ui = await import("./core/ui.js");
const store = await import("./core/store.js");
const W = await import("./tabs/modes_watch.js");
const out = {};
out.clock = [[30, 30, 0], [30, 30, 500], [30, 29, 0], [30, 1, 1000], [30, 1, 5000], [30, 33, 900], [30, 0, 400]].map((a) => V.clockAt(...a));

const num = (v) => ({ k: "num", v });
const prog = { seconds: 30, vars: [{ name: "co|m\"bo" }], timers: [{ name: "bonus" }], scripts: [
  { hat: { kind: "shot", shot: "Left ramp" }, do: [{ op: "start_mode" }] },
  { hat: { kind: "mode_start" }, do: [{ op: "set", var: "co|m\"bo", value: num(1) },
    { op: "if", cond: null, then: [{ op: "timer_start", timer: "bonus", ms: num(1) }, { op: "log", text: "a" }],
      else: [{ op: "if", cond: null, then: [{ op: "set_hits", shot: "Left ramp", value: num(0) }], else: null }] }] },
  { hat: { kind: "every", seconds: 5 }, do: [{ op: "score", points: num(1) }] }] };
out.clips = V.timelineOf(prog).clips.map((c) => [c.path, c.cond]);
const get = (path) => path.split("/").reduce((b, k) => b[k], prog);
out.real = out.clips.every(([p]) => !!get(p).op);
out.sets = ["scripts/1/hat", "scripts/1/do/0", "scripts/1/do/1", "scripts/1/do/1/then/0", "scripts/1/do/1/then/1", "scripts/1/do/1/else/0/then/0",
  "scripts/9/do/0"].map((p) => V.wiresSet(prog, p));
out.keys = V.sharedUses(prog).filter((t) => t.uses.some((u) => u.how === "sets")).map((t) => t.key);

// the Story's box, report by report: [on, paused, ms]
const life = (steps, slug = "m") => { let was = null; return steps.map(([on, paused, t]) => (was = V.lifeNext(was, { slug, on, paused }, t)).box); };
out.life = life([[0, 0, 0], [1, 0, 100], [1, 1, 200], [0, 0, 300], [0, 0, 4200], [0, 0, 4400], [1, 0, 5000]]);
out.held = life([[1, 0, 0], [0, 0, 100], [0, 1, 1100], [0, 1, 60000], [0, 0, 60100], [0, 0, 62900], [0, 0, 63200]]);
out.late = life([[0, 0, 0], [0, 0, 10]]);
out.other = V.lifeNext({ slug: "a", box: "running", left: 0, at: 0 }, { slug: "b", on: false }, 5).box;

// a made-up page: what lights on it, drawn with a report after another
globalThis.document = { documentElement: { classList: { contains: () => false } } };
globalThis.matchMedia = () => ({ matches: false });
const lit = [];
const el = (name, attrs, svg) => ({ name, attrs: { ...attrs }, ownerSVGElement: svg || null, querySelector: () => null,
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }, hasAttribute(k) { return k in this.attrs; },
  setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; }, scrollIntoView() {},
  toggleAttribute(k, on) { if (on) this.attrs[k] = ""; else delete this.attrs[k]; },
  animate() { lit.push(name); return { cancel() {} }; } });
const els = [
  el("moment", { "data-watch-rule": "1" }), el("rule2", { "data-watch-rule": "2" }),
  el("again 20", { "data-watch-rule": "2", "data-watch-left": "20" }), el("again 10", { "data-watch-rule": "2", "data-watch-left": "10" }),
  el("clip", { "data-watch-at": "scripts/1/do/0" }), el("clip then", { "data-watch-at": "scripts/1/do/1/then/0" }),
  el("wire", { "data-watch-wire": "1|var:co|m\"bo" }), el("thing", { "data-watch-thing": "var:co|m\"bo" }),
  el("waiting", { "data-watch-box": "waiting" }), el("running", { "data-watch-box": "running" }), el("over", { "data-watch-box": "over" })];
const match = (q) => q.split(", ").flatMap((one) => { const [, k, v] = one.match(/^\[([\w-]+)(?:="(.*?)")?\](?::not\(.*\))?$/) || [];
  const want = v === undefined ? v : v.replace(/\\(.)/g, "$1");
  return els.filter((e) => e.hasAttribute(k) && (want === undefined || e.getAttribute(k) === want) && !(/:not/.test(one) && e.hasAttribute("data-watch-left"))); });
const root = { querySelector: (q) => match(q)[0] || null, querySelectorAll: match };
const box = { closest: () => root };
const pg = { prog, reveal() {} };
function report(w) {
  store.state.modes = { watch: w };
  lit.length = 0;
  ui.draw(() => W.WatchStrip({ pg }));
  return { lit: [...lit], box: els.filter((e) => e.hasAttribute("data-watch-lit")).map((e) => e.name) };
}
function mount() { ui.unmount(); ui.begin(); store.state.modes = {}; store.preset.box = box; }
const r = (ran, more = {}) => ({ slug: "m", on: true, secs: 20, paused: false, held: "", ran, ...more });
mount();
out.first = report(r({ "scripts/1/hat": 4, "scripts/1/do/0": 9 }));
out.ran = report(r({ "scripts/1/hat": 5, "scripts/1/do/0": 10 }));
const P = { slug: "m", paused: true, held: "scripts/1/do/0" }, S = { slug: "m", stale: true }, C = { text: "Sent", warn: false };
out.words = [[P, "rule", C], [P, "block", C], [P, "", C], [S, "", C], [S, "", { ...C, warn: true }], [S, ""]].map((x) => W.watchWords(...x));
out.same = report(r({ "scripts/1/hat": 5, "scripts/1/do/0": 10 }));
out.every = report(r({ "scripts/1/hat": 5, "scripts/1/do/0": 10, "scripts/2/hat": 11 }));
out.ended = report(r({ "scripts/1/hat": 5, "scripts/1/do/0": 10, "scripts/2/hat": 11 }, { on: false, secs: null }));
mount();
out.switched = report(r({ "scripts/1/hat": 5 }, { on: false, secs: null }));       // another view: still over
for (const [k, w] of [["absent", { slug: "m", absent: true }], ["stale", { slug: "m", stale: true, heard: true }], ["none", null]]) {
  report(r({ "scripts/1/hat": 5 }));
  out[k] = report(w);
  out[k + " back"] = report(r({ "scripts/1/hat": 8 })).lit;
}
out.pausedAt = (() => { report(r({ "scripts/1/hat": 8 }, { paused: true, held: "scripts/1/do/0" })); return new Promise((ok) => setTimeout(() => {
  ok([els.filter((e) => e.hasAttribute("data-bk-held")).map((e) => e.name), ui.draw(() => W.WatchStrip({ pg })).filter((x) => typeof x === "string")]); }, 120)); })();
out.pausedAt = await out.pausedAt;
report(r({ "scripts/1/hat": 8 }));
out.goesOn = els.filter((e) => e.hasAttribute("data-bk-held")).length;
ui.unmount();
console.log(JSON.stringify(out));
process.exit(0);
"""


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not here")
    tmp = tmp_path_factory.mktemp("live")
    (tmp / "core").mkdir()
    (tmp / "tabs").mkdir()
    for name in ("modes_views.js", "modes_watch.js"):
        shutil.copy(os.path.join(TABS, name), str(tmp / "tabs" / name))
    shutil.copy(os.path.join(STATIC, "js", "core", "motion.js"), str(tmp / "core" / "motion.js"))
    # the strip's own element is the first ref it asks for that starts as null
    ui = _UI.replace("export const useRef = (v) => cell(() => ({ current: v }));",
                     'import { preset } from "./store.js";\n'
                     "export const useRef = (v) => cell(() => { const c = { current: v }; if (preset.box) { c.current = preset.box; preset.box = null; } return c; });")
    (tmp / "core" / "ui.js").write_text(ui, encoding="utf-8")
    (tmp / "core" / "store.js").write_text("export const state = {}, preset = {};\nexport const useNs = (ns) => state[ns] || {};\n"
                                           "export const subscribe = () => () => {};\n", encoding="utf-8")
    (tmp / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp / "run.js").write_text(_RUN, encoding="utf-8")
    r = subprocess.run([node, "run.js"], cwd=str(tmp), capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def test_the_line_is_inside_the_second_the_mode_says(got):
    #                      the start, half a second in, the next, the last one's end, held there, time added, none left
    assert got["clock"] == [0, 0.5, 1, 30, 30, 0, 30]


def test_every_clip_names_its_block(got):
    assert got["clips"] == [["scripts/1/do/0", False], ["scripts/1/do/1/then/0", True], ["scripts/1/do/1/then/1", True],
                            ["scripts/1/do/1/else/0/then/0", True], ["scripts/2/do/0", False]]
    assert got["real"]


def test_a_block_lights_the_wire_it_sets(got):
    assert got["sets"] == [[], ['var:co|m"bo'], [], ["timer:bonus"], [], ["hits:Left ramp"], []]
    assert sorted(got["keys"]) == sorted(['var:co|m"bo', "timer:bonus", "hits:Left ramp"])


def test_the_story_box_follows_the_mode(got):
    assert got["life"] == ["waiting", "running", "running", "over", "over", "waiting", "running"]
    assert got["held"] == ["running", "over", "over", "over", "over", "over", "waiting"]       # a pause holds Over
    assert got["late"] == ["waiting", "waiting"] and got["other"] == "waiting"


def test_what_ran_lights_and_nothing_else(got):
    assert got["first"] == {"lit": [], "box": ["running"]}                    # what ran before the look is no news
    assert got["ran"]["lit"] == ["moment", "clip", "wire", "thing"]
    assert got["same"]["lit"] == []
    assert got["every"]["lit"] == ["rule2", "again 20"]                       # the moment the line is at, not the next one
    assert got["ended"] == {"lit": [], "box": ["over"]}
    assert got["switched"] == {"lit": [], "box": ["over"]}


@pytest.mark.parametrize("why", ["absent", "stale", "none"])
def test_nothing_lights_for_a_mode_not_in_the_run(got, why):
    assert got[why] == {"lit": [], "box": []}
    assert got[why + " back"] == []


def test_a_paused_mode_is_outlined_and_the_words_fit_what_is(got):
    outlined, words = got["pausedAt"]
    assert outlined == ["moment", "clip"] and "Paused in the outlined rule" in words
    assert got["goesOn"] == 0


def test_the_strip_says_what_is_outlined_and_what_became_of_a_change(got):
    waiting, old = ("Your change is not in the game yet. Blocks light up again when it is.",
                    "You changed this mode since the game started. Press Try it to watch it as it is now.")
    assert got["words"] == ["Paused in the outlined rule", "Paused before the outlined block", "Paused", waiting, old, old]


def test_every_view_that_shows_rules_has_the_strip():
    with open(os.path.join(TABS, "modes_rules.js"), encoding="utf-8") as f:
        src = f.read()
    for view in ("RuleCardsView", "StoryView", "ShotTableView", "TimelineView", "NodeGraphView"):
        body = re.search(r"export function %s\(.*?\n}\n" % view, src, re.S).group(0)
        assert body.count("data-watch-root") == 1 and body.count("<${WatchStrip}") == 1, view
    assert src.count("<${ClockLine}") == 1
