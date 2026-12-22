"""PAD-2294: one motion system - the tokens, who uses them, and the rules core/motion.js decides by."""
import json
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
STATIC = ROOT / "pinball_decryptor" / "webui" / "static"
TOKENS = ("dur-fast", "dur", "dur-slow", "ease-out", "ease-in")
node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def read(path):
    return path.read_text(encoding="utf-8")


def token(css, name):
    m = re.search(r"--%s:\s*([^;]+);" % name, css)
    assert m, "no --%s" % name
    return m[1].strip()


def run(script):
    src = "import * as M from %s;\n" % json.dumps((STATIC / "js" / "core" / "motion.js").as_uri())
    r = subprocess.run(["node", "--input-type=module"], input=src + script, capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_the_playfield_window_has_the_apps_times():
    app = read(STATIC / "css" / "app.css")
    pf = read(ROOT / "tools" / "spike2_emu" / "pfpage" / "pf.css")
    assert token(app, "dur") == "160ms"
    for name in TOKENS:
        assert token(app, name) == token(pf, name)
    ms = int(token(app, "dur-fast")[:-2])                      # pf.js takes its dialog away when the fade is over
    assert "? 0 : %d);" % ms in read(ROOT / "tools" / "spike2_emu" / "pfpage" / "pf.js")


def test_short_motion_uses_the_tokens():
    """A fade or a slide written with its own time is how each tab came to move differently.  Long shows (a flash, the
    donation reel) and loops are their own."""
    raw = []
    for path in sorted((STATIC / "css").rglob("*.css")):
        css = re.sub(r"/\*.*?\*/", "", read(path), flags=re.S)
        for decl in re.findall(r"(?<![\w-])(?:animation|transition):[^;}]*", css):
            if "infinite" in decl or "var(--dur" in decl:
                continue
            times = [float(n) * (1 if u == "ms" else 1000) for n, u in re.findall(r"(?<![\w.])(\d*\.?\d+)(ms|s)\b", decl)]
            if any(1 < t < 500 for t in times):
                raw.append("%s: %s" % (path.name, decl))
    assert not raw, "use var(--dur-fast), var(--dur) or var(--dur-slow): %s" % raw


def test_what_leaves_is_not_found_as_open():
    """The fading picture of a dialog or menu must not match the lookups for an open one."""
    css, js = read(STATIC / "css" / "app.css"), read(STATIC / "js" / "core" / "motion.js")
    assert ".scrim-out" in css and ".menu-out" in css
    assert 'for (const c of ["scrim", "menu"])' in js and "inert = true" in js


def test_a_growing_picture_is_the_only_motion():
    """While a thumbnail grows into its preview (morph.js) the page and dialog it opens must not fade in as well, nor the
    one it closes leave a fading picture."""
    js = STATIC / "js" / "core"
    morph, motion = read(js / "morph.js"), read(js / "motion.js")
    assert 'root.classList.add("morphing")' in morph and 'root.classList.remove("morphing", "morph-page")' in morph
    enter = motion[motion.index("export function enterPage"):]
    assert "!morphing()" in enter[:enter.index("}")]
    change = motion[motion.index("export function onChange"):]
    assert change.index("if (morphing(doc)) return;") < change.index("leave(n, parent)")
    assert ".plg-big[data-morph] > figure { animation: none; }" in read(STATIC / "css" / "app.css")


def test_reduced_motion_covers_everything():
    css = read(STATIC / "css" / "app.css")
    assert re.search(r"@media \(prefers-reduced-motion: reduce\)", css) and "html.still" in css
    assert "startMotion();" in read(STATIC / "js" / "main.js")


@node
def test_a_page_a_script_drives_stands_still_unless_asked():
    assert run("""const w = (d, s) => M.wantsStill({ webdriver: d }, s);
    console.log(JSON.stringify([w(false, ""), w(true, "?t=1"), w(false, "?settle"), w(true, "?motion=1"), w(false, "?settle=1&motion=1")]));"""
               ) == [False, True, True, False, False]


@node
def test_tokens_read_as_ms():
    assert run('console.log(JSON.stringify([" 120ms", ".16s", "0s", "", undefined, "fast"].map(M.toMs)));') == [120, 160, 0, 0, 0, 0]


@node
def test_a_tick_needs_an_answer_that_says_it_worked():
    assert run("""console.log(JSON.stringify([true, "C:/a.csv", { ok: true }, { path: "x" },
      undefined, null, false, "", { ok: false }, { error: "no" }, { cancelled: true }].map(M.worked)));""") == [True] * 4 + [False] * 7


@node
def test_a_message_that_left_stays_in_its_place_while_it_goes():
    got = run("""const t = (id) => ({ id }); const s = (r) => r.map((x) => x.item.id + (x.out ? "-" : "")).join(" ");
    let r = M.keepLeaving([], [t("a"), t("b")], 120, 1000); const out = [s(r)];
    r = M.keepLeaving(r, [t("b"), t("c")], 120, 2000); out.push(s(r));
    r = M.keepLeaving(r, [t("b"), t("c")], 120, 2060); out.push(s(r));      // looking again does not start it over
    r = M.keepLeaving(r, [t("b"), t("c")], 120, 2121); out.push(s(r));
    out.push(s(M.keepLeaving(r, [t("c")], 0, 3000)));                       // nothing moves: gone at once
    console.log(JSON.stringify(out));""")
    assert got == ["a b", "a- b c", "a- b c", "b c", "c"]


@node
def test_a_closed_dialog_is_put_together_again():
    """Preact takes the pieces out before the dialog, so its picture has to be refilled, in order."""
    got = run("""class N { constructor(id, kids = []) { this.id = id; this.kids = []; this.parentNode = null; kids.forEach((k) => this.insertBefore(k, null)); }
      get isConnected() { return false; }
      contains(n) { for (; n; n = n.parentNode) if (n === this) return true; return false; }
      removeChild(n) { this.kids.splice(this.kids.indexOf(n), 1); n.parentNode = null; }
      insertBefore(n, next) { const i = next ? this.kids.indexOf(next) : this.kids.length; this.kids.splice(i, 0, n); n.parentNode = this; }
      show() { return this.id + (this.kids.length ? "(" + this.kids.map((k) => k.show()).join(" ") + ")" : ""); } }
    const [a, b, c, d] = "abcd".split("").map((x) => new N(x)); const foot = new N("foot", [c, d]); const root = new N("root", [a, b, foot]);
    const was = root.show(), records = [];
    const take = (n) => { const p = n.parentNode, i = p.kids.indexOf(n); records.push({ target: p, removedNodes: [n], addedNodes: [], nextSibling: p.kids[i + 1] || null }); p.removeChild(n); };
    [a, c, d, b, foot].forEach(take); const empty = root.show();
    M.refill(records, root); console.log(JSON.stringify([was, empty, root.show()]));""")
    assert got == ["root(a b foot(c d))", "root", "root(a b foot(c d))"]
