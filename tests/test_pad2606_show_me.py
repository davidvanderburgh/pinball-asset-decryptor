"""PAD-2606: Show me - a guided walk through the real controls, started from
a task of the Getting started page (webui/shellx_show_me.py, static/js/core/
walk.js, walk_steps.js)."""

import json
import os
import re
import shutil
import subprocess
import time
import wave

import pytest

from pinball_decryptor.webui import getting_started as GS
from tests.webui_harness import web_app

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(REPO, "pinball_decryptor", "webui", "static")
JS = os.path.join(STATIC, "js")
STEPS = os.path.join(JS, "core", "walk_steps.js")

MAKERS = [("stern", "spike2"), ("stern", "spike3"), ("stern", "spike1"), ("stern", "sam"), ("jjp", None), ("spooky", None),
          ("pb", None), ("bof", None), ("cgc", None), ("dp", None), ("ap", None), ("williams", None), ("pedretti", None),
          ("data_east", None)]

node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def _read(*p):
    with open(os.path.join(*p), encoding="utf-8") as f:
        return f.read()


def _node(tmp_path, body, data=None):
    """Run *body* (a module; ``W`` is walk_steps.js, ``D`` is *data*), give
    what it logs as json."""
    src = tmp_path / "t.mjs"
    url = "file://" + ("" if STEPS.startswith("/") else "/") + STEPS.replace("\\", "/").replace(" ", "%20")
    src.write_text("import * as W from %s;\nconst D = %s;\n%s" % (json.dumps(url), json.dumps(data), body), encoding="utf-8")
    r = subprocess.run(["node", str(src)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# ------------------------------------------------------------- the steps
FAKE = """
const S = { picked: {}, has: () => false, shell: { view: "picker", tabs: [], last_run: { n: 0 }, mfr: null }, extract: {}, card: {},
  video: { sel: [] }, images: {}, audio: {}, text: {}, write: { flash: true }, multiboot: { rows: [] }, modpack: {} };
let now = 0;
const rail = (...ns) => ns.map((n) => ({ ns: n, label: n, visible: true }));
const run = (id) => new W.Runner(W.stepsFor(id), S, now);
// let the walk look at the app for *ms*
const pass = (r, ms = 2000) => { for (let t = 0; t < ms; t += 200) { now += 200; r.tick(S, now); } return r.over ? "over" : r.step.id; };
const out = [];
"""


@node
def test_a_first_extract_is_followed_step_by_step(tmp_path):
    got = _node(tmp_path, FAKE + """
const r = run("extract");
out.push(pass(r));
S.shell.view = "mfr"; S.shell.mfr = { display: "Stern" }; S.shell.tabs = rail("card", "extract", "video", "write");
out.push(pass(r));
S.extract.input = "card.raw"; out.push(pass(r));
S.extract.output = "proj"; S.shell.project_state = { extracted: false }; out.push(pass(r));
S.shell.running = true; S.shell.run_mode = "extract"; out.push(pass(r));
S.shell.running = false; S.shell.last_run = { n: 1, ok: false }; out.push(pass(r), !!r.note);     // stopped: back to the button, with why
S.shell.running = true; out.push(pass(r));
S.shell.running = false; S.shell.last_run = { n: 2, ok: true }; S.shell.project_state = { extracted: true }; out.push(pass(r));
const c = r.count(S);
out.push(c.i === c.n, W.nextTask(r.step, S, [{ id: "video", tab: "video" }]).id);
r.go(S, now); out.push(r.over);
console.log(JSON.stringify(out));""")
    assert got == ["maker", "card", "project", "run", "extracting", "run", True, "extracting", "extracted", True, "video", True]


@node
def test_what_is_done_already_says_so_and_waits_for_next(tmp_path):
    got = _node(tmp_path, FAKE + """
S.shell.view = "mfr"; S.shell.tabs = rail("card", "extract", "video", "write"); S.shell.project_state = { extracted: true };
S.extract = { input: "card.raw", output: "proj" };
const r = run("extract");
for (const id of ["card", "project", "run", "extracted"]) {
  out.push(pass(r) === id && (r.step.end || W.viewOf(r.step, S).next === true)); r.go(S, now);
}
console.log(JSON.stringify(out));""")
    assert got == [True] * 4


@node
def test_a_swap_waits_for_the_users_own_click_and_file(tmp_path):
    got = _node(tmp_path, FAKE + """
S.shell.view = "mfr"; S.shell.tabs = rail("card", "extract", "video", "write"); S.shell.project_state = { extracted: true };
S.video = { scanning: true };
const r = run("video"); S.shell.tab = "video";
out.push(pass(r));
S.video = { preview: { rel: "first" } }; out.push(pass(r));               // the tab's own pick once its list is in
S.video = { preview: { rel: "mine" } }; out.push(pass(r)); out.push(!!W.viewOf(r.step, S).next);
S.video.preview.has_pick = true; out.push(pass(r)); out.push(!!W.viewOf(r.step, S).next);       // it had a file before the walk
S.picked = { video: 1 }; out.push(pass(r));
console.log(JSON.stringify(out));""")
    assert got == ["row", "row", "choose", False, "choose", True, "look"]


@node
def test_a_build_is_never_called_ready_when_it_failed(tmp_path):
    got = _node(tmp_path, FAKE + """
S.shell.view = "mfr"; S.shell.tabs = rail("card", "extract", "write"); S.shell.project_state = { extracted: true };
const r = run("build");
out.push(pass(r));
S.write.flash_dlg = { build: true, write: false }; out.push(pass(r));
S.write.flash_dlg = null; out.push(pass(r, 1000), pass(r, 3000));              // Cancel: back to the button
S.write.flash_dlg = { build: true, write: false }; pass(r); r.go(S, now); r.go(S, now); out.push(r.step.id);
S.write.flash_dlg = null; S.shell.last_run = { n: 1, ok: false };             // over before it was seen running
out.push(pass(r, 1000)); out.push(pass(r, 3000), !!r.note);
S.shell.running = true; S.shell.run_mode = "write"; out.push(pass(r));
S.shell.running = false; S.shell.last_run = { n: 2, ok: true }; out.push(pass(r));
console.log(JSON.stringify(out));""")
    assert got == ["press", "what", "what", "press", "start", "building", "press", True, "building", "built"]


@node
def test_the_card_never_leaves_the_window_or_hides_a_place_it_can_miss(tmp_path):
    got = _node(tmp_path, """
const bad = [];
for (const [vw, vh] of [[1600, 900], [1067, 600], [700, 500], [420, 700]])
  for (let l = 0; l < vw - 40; l += 90) for (let t = 0; t < vh - 30; t += 70) for (const [w, h] of [[120, 32], [500, 300]]) {
    const box = { l, t, w: Math.min(w, vw - l), h: Math.min(h, vh - t) }, W0 = Math.min(340, vw - 24);
    const p = W.placeCard(box, W0, 180, vw, vh, { aside: true });
    if (p.left < 0 || p.top < 0 || p.left + W0 > vw || p.top + 180 > vh) bad.push(["out", vw, box, p]);
    const over = p.left < box.l + box.w && p.left + W0 > box.l && p.top < box.t + box.h && p.top + 180 > box.t;
    if (over && w === 120 && vw > 1000) bad.push(["over", vw, box, p]);
  }
console.log(JSON.stringify(bad.slice(0, 3)));""")
    assert got == []


@node
@pytest.mark.parametrize("mfr,era", MAKERS, ids=lambda x: x or "")
def test_every_maker_every_task_has_a_walk_or_a_reason(tmp_path, mfr, era):
    """On the maker's real tabs: a task either starts on a tab the maker has,
    the one its Open button opens, or its button says why not."""
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        sh = w.state("shell")
        data = {"shell": {k: sh.get(k) for k in ("view", "tabs", "mfr", "project_state", "spike3_key")},
                "extract": {k: w.state("extract").get(k) for k in ("ssd", "input", "output", "direct")},
                "write": {"flash": w.state("write").get("flash")},
                "tasks": GS.TASKS, "go": {t["id"]: w.run(w.window.service("shellx")._gs_tab, t["tab"]) if t["tab"] else "" for t in GS.TASKS}}
        for ns in {t["ns"] for t in sh["tabs"] if t["ns"].startswith("emulate")}:
            data[ns] = {k: w.state(ns).get(k) for k in ("card", "pkg", "fun", "file", "img", "iso", "setup_btn")}
    got = _node(tmp_path, """
const S = { ...D, picked: {}, has: () => false }, out = {};
for (const t of D.tasks) {
  const can = W.canWalk(t, S.shell), steps = W.stepsFor(t.id), r = new W.Runner(steps, S, 0), v = W.viewOf(r.step, S);
  out[t.id] = { ok: can.ok, why: can.why, tab: t.tab ? W.tabFor(t.tab, S.shell.tabs) : "", first: v.tab, step: v.id,
    said: !!v.head && !!v.say, ends: steps[steps.length - 1].end, n: steps.length };
}
console.log(JSON.stringify(out));""", data)
    rail = {t["ns"] for t in data["shell"]["tabs"] if t["visible"]}
    for t in GS.TASKS:
        g = got[t["id"]]
        assert g["n"] > 1 and g["ends"], t["id"]
        assert g["tab"] == data["go"][t["id"]], (t["id"], g)
        if not g["ok"]:
            assert g["why"] and not g["tab"], (t["id"], g)
            continue
        assert g["said"] and g["step"] not in ("maker", "notab"), (t["id"], g)
        assert t["id"] == "install" or g["first"] in rail, (t["id"], g)


# ------------------------------------------------------------- the page
def test_every_control_a_step_lights_is_marked_in_the_page():
    src = "".join(_read(d, f) for d, _, fs in os.walk(JS) for f in fs if f.endswith(".js") and not f.startswith("walk"))
    want = set(re.findall(r'data-guide="([\w-]+)"', _read(STEPS)))
    want |= {k + "-choose" for k in ("audio", "video", "images")}
    assert len(want) > 25
    for g in want:
        assert '"%s"' % g in src or (g[:8] == "extract-" and '"extract-" + k' in src), g


def test_the_words_are_plain_and_translated():
    """Every sentence of every card is in the German, Spanish and French
    catalogs, whole or sentence by sentence."""
    cats = {l: json.loads(_read(STATIC, "i18n", l + ".json")) for l in ("de", "es", "fr")}
    words = []
    for f in (STEPS, os.path.join(JS, "core", "walk.js")):
        src = re.sub(r"(?m)^\s*//.*$|\s// .*$", "", _read(f))
        words += [t.strip() for t in re.findall(r'"([A-Z][^"\\\n]*)"', src) if " " in t.strip()]
        words += [re.sub(r"\$\{[^}]*\}", "{}", t) for t in re.findall(r"`(There is [^`]*|Go to [^`]*)`", src)]
    words += ["{} has no tab for this job.", "Show me", "Leave", "Put it back", "Keep it", "Go on", "Next", "Done",
              "Keep what you picked?", "Lights each control in turn and waits for you to use it.",
              "You picked something during this walk. Put it back, and it is as it was before."]
    assert len(words) > 100
    text = " ".join(words)
    assert "—" not in text
    assert not re.search(r"\b(colour|favourite|organise|centre)\b", text, re.I)
    for lang, cat in cats.items():
        missing = [s for t in words if t not in cat for s in re.split(r"(?<=[.?!])\s+", t) if s not in cat]
        assert not missing, (lang, missing[:5])


def test_one_walk_draws_both():
    """The editor's tour runs on the walk's own code."""
    tour = _read(JS, "tabs", "vmodes_tour.js")
    assert "core/walk.js" in tour and "getBoundingClientRect" not in tour
    assert ".vmt-" not in _read(STATIC, "css", "tabs", "vmodes.css")


# ------------------------------------------------------------- leaving
def _wait(w, pred, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        w.drain()
        if pred():
            return
        time.sleep(0.03)
    raise AssertionError("timed out")


def _project(tmp_path):
    from PIL import Image
    from pinball_decryptor.core import checksums, text_manifest
    folder = tmp_path / "proj"
    for d in ("audio", "images", "video"):
        (folder / d).mkdir(parents=True)
    for i in (1, 2):
        with wave.open(str(folder / "audio" / ("idx000%d.wav" % i)), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(22050)
            f.writeframes(b"\0\1" * 4000 * i)
        Image.new("RGB", (32, 16), (40 * i, 0, 0)).save(str(folder / "images" / ("p%d.png" % i)))
        (folder / "video" / ("v%d.mp4" % i)).write_bytes(b"\0" * 64 * i)
    text_manifest.save(str(folder), [{"path": "/g/a/scene.radium", "original": "BALL ONE", "replacement": ""},
                                     {"path": "/g/a/scene.radium", "original": "BALL TWO", "replacement": "OLDER"}])
    checksums.generate_checksums(str(folder))
    return str(folder)


ATTR = {"audio": "_assign", "video": "_assign", "images": "_assignments"}


def _open(w, folder):
    w.run(lambda: w.window.write_assets_var.set(folder))
    for ns in ("audio", "video", "images", "text"):
        w.call("ui.select_tab", ns)
        _wait(w, lambda: not w.state(ns).get("scanning") and (getattr(w.window.service(ns), "_scan_dir", None)
                                                             or getattr(w.window.service(ns), "_text_scan_dir", None)))


def _put(w, ns, rel, path):
    w.run(lambda: getattr(w.window.service(ns), ATTR[ns]).__setitem__(rel, path))


def test_leaving_puts_back_what_was_picked_and_nothing_older(tmp_path):
    folder = _project(tmp_path)
    mine = {n: str(tmp_path / n) for n in ("old", "new")}
    for p in mine.values():
        open(p, "wb").close()
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        for ns, ext in (("audio", "wav"), ("images", "png"), ("video", "mp4")):
            one = {"audio": "audio/idx000%d.wav", "images": "images/p%d.png", "video": "video/v%d.mp4"}[ns]
            _put(w, ns, one % 1, mine["old"])
        w.call("ui.select_tab", "card")
        w.call("shellx.getting_started_open")
        w.call("shellx.show_me_begin")
        assert w.state("shellx")["getting_started"]["open"] is False
        assert not any(w.call("shellx.show_me_changed").values())
        w.call("ui.select_tab", "video")
        for ns, one in (("audio", "audio/idx000%d.wav"), ("images", "images/p%d.png"), ("video", "video/v%d.mp4")):
            _put(w, ns, one % 1, mine["new"])                 # over an older pick
            _put(w, ns, one % 2, mine["new"])                 # and a new one
        text = w.window.service("text")
        w.run(lambda: text._text_rows[0].__setitem__("replacement", "NEW"))
        assert {k: w.call("shellx.show_me_changed")[k] for k in ("audio", "video", "images", "text")} == {
            "audio": 2, "video": 2, "images": 2, "text": 1}
        assert w.call("shellx.show_me_leave", True) is True
        w.drain()
        for ns, one in (("audio", "audio/idx000%d.wav"), ("images", "images/p%d.png"), ("video", "video/v%d.mp4")):
            assert getattr(w.window.service(ns), ATTR[ns]) == {one % 1: mine["old"]}, ns
        assert [r["replacement"] for r in text._text_rows] == ["", "OLDER"]
        assert w.state("shell")["tab"] == "card"
        assert w.call("shellx.show_me_changed") == {} and w.call("shellx.show_me_leave", True) is False


def test_leaving_can_keep_it(tmp_path):
    folder = _project(tmp_path)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        w.call("ui.select_tab", "card")
        w.call("shellx.show_me_begin")
        w.call("ui.select_tab", "video")
        _put(w, "video", "video/v1.mp4", "mine")
        w.call("shellx.show_me_leave", False)
        assert w.window.service("video")._assign == {"video/v1.mp4": "mine"}
        assert w.state("shell")["tab"] == "card"


def test_leaving_puts_the_paths_back_and_goes_back_to_the_picker(tmp_path):
    img = tmp_path / "a.raw"
    img.write_bytes(b"\0" * 1024)
    new = tmp_path / "newproj"
    new.mkdir()
    with web_app(tmp_path) as w:
        assert w.state("shell")["view"] == "picker"
        w.call("shellx.show_me_begin")
        w.call("ui.pick_manufacturer", "stern")
        w.call("extract.use_recent", "output", str(new))
        w.drain()
        assert w.state("extract")["output"] == str(new)
        assert w.call("shellx.show_me_changed")["paths"] == 1
        w.call("shellx.show_me_leave", True)
        w.drain()
        assert not w.state("extract")["output"]
        assert w.state("shell")["view"] == "picker"


def test_a_run_says_how_it_ended(tmp_path):
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        n = (w.state("shell").get("last_run") or {}).get("n", 0)
        w.run(w.window.end_card, False)
        w.run(w.window.end_card, True)
        last = w.state("shell")["last_run"]
        assert last["n"] == n + 2 and last["ok"] is True


def test_open_opens_every_makers_own_emulate_tab(tmp_path):
    with web_app(tmp_path, mfr="spooky") as w:
        w.call("shellx.getting_started_open")
        assert w.call("shellx.getting_started_go", "emulate") == "emulate_spooky"
        assert w.state("shell")["tab"] == "emulate_spooky"


@node
def test_a_window_on_top_is_called_what_it_is(tmp_path):
    """The Write Complete message, a file window, a progress box and a real question each get their own words: only a
    question is called one."""
    got = _node(tmp_path, """
const btn = (...ids) => ids.map((id) => ({ id }));
console.log(JSON.stringify([
  W.topKind({ kind: "file" }, false), W.topKind({ kind: "message", buttons: btn("ok") }, false), W.topKind({ kind: "message" }, false),
  W.topKind({ kind: "message", buttons: btn("yes", "no", "cancel") }, false), W.topKind({ kind: "prompt" }, false),
  W.topKind({ kind: "pick", buttons: [] }, true), W.topKind(undefined, true), W.topKind(null, false), Object.keys(W.TOP_SAYS)]));""")
    assert got == ["file", "message", "message", "question", "question", "question", "busy", "question",
                   ["file", "message", "busy", "question"]]


@node
def test_the_row_a_tab_picks_as_it_opens_is_not_a_click(tmp_path):
    """Opened again, the Video tab goes back to its first clip a moment later; the walk still waits for a click."""
    got = _node(tmp_path, FAKE + """
Object.assign(S.shell, { view: "mfr", mfr: { key: "stern", era: "spike2" }, tab: "getting", tabs: rail("extract", "video", "write"),
  project_state: { extracted: true } });
S.video.preview = { rel: "b.mov" };
const r = run("video");
out.push(pass(r, 400));
S.shell.tab = "video"; out.push(pass(r, 200));
S.video.preview = { rel: "a.mov" }; out.push(pass(r, 2000));
S.video.preview = { rel: "b.mov" }; out.push(pass(r, 2000));
console.log(JSON.stringify(out));""")
    assert got == ["row", "row", "row", "choose"]


def test_the_extract_button_is_on_before_the_other_tabs_open_the_folder(tmp_path):
    """Opening the project on every tab takes a moment: the button must not ask for a folder meanwhile."""
    img, new, seen = tmp_path / "a.raw", tmp_path / "newproj", []
    img.write_bytes(b"\0" * 1024)
    new.mkdir()
    with web_app(tmp_path) as w:
        w.call("ui.pick_manufacturer", "stern")
        w.call("extract.use_recent", "input", str(img))
        w.drain()
        assert w.state("extract")["block_reason"] == "Choose an output folder first."
        w.window.write_assets_var.trace_add("write", lambda *_a: seen.append(w.window.ctx.store.get("extract", "block_reason")))
        w.call("extract.use_recent", "output", str(new))
        w.drain()
    assert seen and "Choose an output folder first." not in seen
