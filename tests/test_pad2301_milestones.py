"""PAD-2301: the few real milestones - a finished Extract, a Build, a card written, a build sent to
the machine - form from dots like a DMD (static/js/core/dmd.js).  Here: each says its words once,
everything else stays plain, the words reach the page, and the display has dots for them in every
language."""

import json
import os
import shutil
import subprocess

import pytest

import pinball_decryptor.app as app_mod
from pinball_decryptor.webui import multiboot_core as mt
from tests.webui_harness import web_app

STATIC = os.path.join(os.path.dirname(__file__), os.pardir, "pinball_decryptor", "webui", "static")
WORDS = ["Extract finished", "Build finished", "Card ready", "Sent to the machine"]


@pytest.fixture
def ended(tmp_path, monkeypatch):
    """end(mode, success, **app attributes) -> the milestones that finish said, as (where, words)."""
    with web_app(tmp_path, mfr="stern") as w:
        app, said = w.app, []
        for box in ("showinfo", "showwarning", "showerror"):
            monkeypatch.setattr(app_mod.messagebox, box,
                                lambda *a, **k: k.get("milestone") and said.append(("dialog", k["milestone"])))
        monkeypatch.setattr(app_mod.messagebox, "askyesno", lambda *a, **k: False)
        monkeypatch.setattr(app.window, "milestone", lambda text: said.append(("bar", text)))
        monkeypatch.setattr(app, "_run_chained_extract", lambda *a: None)
        monkeypatch.setattr(app, "_start_flash_image", lambda *a, **k: None)
        monkeypatch.setattr(app, "_start_send", lambda *a, **k: None)

        def end(mode, success=True, **attrs):
            said.clear()

            def go():
                app._active_mode = mode
                app._staging_failures = []
                app._last_extract_io = None
                for k, v in attrs.items():
                    setattr(app, k, v)
                app._on_done(success, "summary")
            w.run(go)
            w.drain()
            return list(said)
        yield end


def test_each_milestone_says_its_words_once(ended):
    assert ended("extract") == [("bar", "Extract finished")]
    assert ended("write") == [("dialog", "Build finished")]
    assert ended("write", _flash_run_active=True) == [("dialog", "Card ready")]
    assert ended("write", _send_active=True, _send_kind="") == [("dialog", "Sent to the machine")]


def test_everything_else_stays_plain(ended):
    for mode in ("extract", "write"):
        assert ended(mode, False) == []
        assert ended(mode, False, _cancel_requested=True) == []
    assert ended("write", False, _flash_run_active=True) == []
    assert ended("write", False, _send_active=True, _send_kind="", pipeline=None) == []
    assert ended("write", _send_active=True, _send_kind="grow") == []
    assert ended("write", _port_active=True) == []
    # the skipped-replacements warning reads as a warning
    assert ended("write", _staging_failures=[("a.wav", "too long")]) == []
    # only the last of a chain: a build whose flash follows, the first card of Extract Both
    assert ended("write", _chain_flash_after_build=("dev", "img.raw", True)) == []
    assert ended("extract", _chain_extract_next=("b.raw", "outb")) == []


def test_the_words_reach_the_page(tmp_path, monkeypatch):
    with web_app(tmp_path, mfr="stern") as w:
        dialogs, specs, events = w.ctx.dialogs, [], []
        monkeypatch.setattr(dialogs, "ask", lambda spec: specs.append(spec) or "ok")
        monkeypatch.setattr(w.ctx.bus, "publish", lambda name, **k: events.append((name, k)))
        app_mod.messagebox.showinfo("Write Complete", "done", milestone="Card ready")
        app_mod.messagebox.showinfo("Other", "plain")
        w.window.milestone("Extract finished")
        assert specs[0]["milestone"] == "Card ready" and "milestone" not in specs[1]
        assert ("milestone", {"text": "Extract finished"}) in events


@pytest.mark.parametrize("rc,after,cancelled,want", [
    (0, False, False, ["Build finished"]), (0, True, False, []), (1, False, False, []), (1, False, True, [])])
def test_a_multiboot_build(monkeypatch, tmp_path, rc, after, cancelled, want):
    form = mt.MultibootForm(images=[mt.ImageRow(path="a.raw", art="none"), mt.ImageRow(path="b.raw", art="none")],
                            sound_move="none", sound_confirm="none", out=str(tmp_path / "m.raw"), platform="stern")
    monkeypatch.setattr(mt, "validate_form", lambda f, **k: [])
    monkeypatch.setattr(mt, "rebuild_blockers", lambda f: [])
    panel = mt.MultibootPanel.__new__(mt.MultibootPanel)
    panel._loaded_card = panel._plan_step = None
    panel.form = lambda: form
    panel.media_dir = lambda: str(tmp_path / "media")
    panel._update_edit_status = lambda: None
    panel.run_cancelled = lambda: cancelled
    panel._ok = panel._error = panel._write = lambda *a: None
    said, flashed, runs = [], [], []
    panel._milestone_fn = said.append
    panel._run_commands = lambda cmds, on_step=None, on_done=None: runs.append(on_done) or True
    panel._build_card(after=(lambda: flashed.append(1)) if after else None)
    runs[0](rc, None if rc == 0 else "build", {})
    assert said == want and bool(flashed) == after


_RUN = r"""
const m = await import("./core/dmd.js");
const words = JSON.parse(process.argv[2]);
const pic = (g) => { const s = new Set(g.dots.map(String));
  return Array.from({ length: g.rows }, (_, y) => Array.from({ length: g.cols }, (_, x) => s.has(x + "," + y) ? "#" : ".").join("")); };
const late = Math.max(...words.flatMap((w) => { const g = m.layout(w); return g.dots.map(([x, y]) => m.litAt(x, y, g.cols)); }));
console.log(JSON.stringify({ missing: words.map(m.missing), odd: m.missing("a\u4e2d"), pic: pic(m.layout("Hi")),
  accent: pic(m.layout("\u00e9")), late, reveal: m.REVEAL,
  dialog: words.map((w) => m.pitchFor(m.layout(w), 520, 65, [5, 4, 3, 2])), none: m.pitchFor(m.layout(words[0]), 90, 30, [5, 4, 3, 2]) }));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_the_display_has_dots_for_every_language(tmp_path):
    words = list(WORDS)
    for lang in ("de", "es", "fr", "en-gb"):
        with open(os.path.join(STATIC, "i18n", lang + ".json"), encoding="utf-8") as f:
            cat = json.load(f)
        if lang != "en-gb":
            assert all(cat.get(k) for k in WORDS), lang
        words += [cat.get(k, k) for k in WORDS]
    core = tmp_path / "core"
    core.mkdir()
    for name in ("dmd.js", "dots.js"):
        shutil.copy(os.path.join(STATIC, "js", "core", name), str(core / name))
    (core / "ui.js").write_text("export const html = 0, useEffect = 0, useRef = 0;\n", encoding="utf-8")
    (core / "i18n.js").write_text("export const t = (s) => s;\n", encoding="utf-8")
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp_path / "run.js").write_text(_RUN, encoding="utf-8")
    run = subprocess.run([shutil.which("node"), str(tmp_path / "run.js"), json.dumps(words)],
                         capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=str(tmp_path))
    assert run.returncode == 0, run.stderr
    g = json.loads(run.stdout)
    assert not any(g["missing"]), list(zip(words, g["missing"]))
    assert g["odd"]                                             # a letter it cannot draw is said, not guessed
    assert g["pic"] == ["#...#..###.", "#...#...#..", "#...#...#..", "#####...#..", "#...#...#..",
                        "#...#...#..", "#...#..###."]
    assert g["accent"][:4] == ["...#.", "..#..", ".....", "#####"] and len(g["accent"]) == 10
    assert g["late"] <= g["reveal"] <= 1000                     # short, and every dot is lit by its end
    assert all(p >= 3 for p in g["dialog"]) and g["none"] == 0


# DmdReveal's own effect on a clock moved by hand: [ms, what happens] in, when each forming starts and ends out
_CLOCK = r"""
const [steps, still, stays] = JSON.parse(process.argv[2]);
let now = 1000, id = 0, jobs = [], on = {}, blank = 0, fills = 0;
globalThis.window = globalThis;
globalThis.devicePixelRatio = 1;
globalThis.matchMedia = () => ({ matches: still });
globalThis.addEventListener = (k, f) => { on[k] = f; };
globalThis.removeEventListener = (k) => { delete on[k]; };
globalThis.document = { documentElement: { style: {} } };
globalThis.getComputedStyle = () => ({ getPropertyValue: (n) => n });
const later = (f, ms) => { jobs.push({ id: ++id, at: now + ms, f }); return id; };
const drop = (i) => { jobs = jobs.filter((j) => j.id !== i); };
globalThis.setTimeout = later; globalThis.clearTimeout = drop;
globalThis.requestAnimationFrame = (f) => later(() => f(now), 20); globalThis.cancelAnimationFrame = drop;
const ctx = { clearRect() { fills = 0; }, fillRect() { if (this.fillStyle === "--dmd-on") fills++; }, beginPath() {}, arc() {},
  fill() { if (this.fillStyle === "--dmd-on") fills++; } };
const el = { clientWidth: 480, clientHeight: 30, style: {} };
globalThis.__refs = [{ current: el }, { current: { getContext: () => ctx } }];
const m = await import("./core/dmd.js");
const total = m.layout("Extract finished").dots.length, log = [];
m.DmdReveal({ text: "Extract finished", onDone: stays ? null : () => log.push(["done", now - 1000]) });
let full = false;
const run = (to) => { for (;;) {
  const j = jobs.filter((x) => x.at <= to).sort((a, b) => a.at - b.at)[0];
  if (!j) break;
  drop(j.id); now = j.at; j.f();
  const f = fills === total;
  if (f !== full) { full = f; log.push([f ? "formed" : "forming", now - 1000]); }
} now = to; };
for (const [ms, type, x] of steps) { run(1000 + ms); if (on[type]) on[type]({ type, screenX: x || 0, screenY: 0 }); }
console.log(JSON.stringify({ log, pending: jobs.length, listening: Object.keys(on).length }));
"""


def _clock(tmp_path, steps, still=False, stays=False):
    core = tmp_path / "core"
    core.mkdir(exist_ok=True)
    for name in ("dmd.js", "dots.js"):
        shutil.copy(os.path.join(STATIC, "js", "core", name), str(core / name))
    (core / "ui.js").write_text("export const html = () => null, useEffect = (f) => f();\n"
                                "export const useRef = (v) => globalThis.__refs.shift() || { current: v };\n",
                                encoding="utf-8")
    (core / "i18n.js").write_text("export const t = (s) => s;\n", encoding="utf-8")
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp_path / "clock.js").write_text(_CLOCK, encoding="utf-8")
    run = subprocess.run([shutil.which("node"), str(tmp_path / "clock.js"), json.dumps([steps, still, stays])],
                         capture_output=True, text=True, encoding="utf-8", timeout=60, cwd=str(tmp_path))
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node.js")
def test_it_forms_again_until_someone_is_there(tmp_path):
    def kinds(r):
        return [k for k, _ in r["log"]]
    # someone there from the start: once, then the plain status is back
    r = _clock(tmp_path, [[300, "keydown"], [30000, ""]])
    assert kinds(r) == ["formed", "done"] and r["log"][-1][1] < 4000 and not r["pending"]
    # nobody: again and again, never over; a pointer that "moves" on the spot is nobody
    r = _clock(tmp_path, [[300, "pointermove", 5], [900, "pointermove", 5], [30000, ""]])
    assert kinds(r).count("forming") >= 3 and "done" not in kinds(r)
    # back while it waits: it forms at once, once, and is over
    r = _clock(tmp_path, [[300, "pointermove", 5], [5000, "pointermove", 9], [30000, ""]])
    assert kinds(r) == ["formed", "forming", "formed", "done"]
    assert 5000 < r["log"][1][1] < 5100 and not r["pending"] and not r["listening"]
    # in a dialog it then stays lit
    r = _clock(tmp_path, [[5000, "focus"], [30000, ""]], stays=True)
    assert kinds(r) == ["formed", "forming", "formed"] and not r["pending"]
    # reduced motion: nothing repeats, but it waits to be seen
    r = _clock(tmp_path, [[20000, "keydown"], [30000, ""]], still=True)
    assert kinds(r) == ["formed", "done"] and r["log"][-1][1] > 20000
