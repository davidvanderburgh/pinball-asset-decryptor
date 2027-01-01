"""PAD-2558: a theme picked fades each preview from what it showed into what the theme shows (core/themefade.js)."""
import json
import re
import shutil
import subprocess

import pytest

from tests.test_pad2294_motion import STATIC, read

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
JS = STATIC / "js"

# As much of a page as the fade asks for: a box with one picture in it, and the copy's canvas over that.
PAGE = """
globalThis.window = globalThis;
globalThis.SLOW = "240ms";
globalThis.getComputedStyle = (el) => el.cs || { display: "block", visibility: "visible", opacity: "1",
  backgroundColor: "rgb(0, 0, 0)", objectFit: "contain", filter: "none", getPropertyValue: (n) => (n === "--dur-slow" ? SLOW : "") };
const drawn = [];
const pen = () => new Proxy({}, { get: (t, k) => (k === "drawImage" ? (pic) => drawn.push(pic.name || "copy") : t[k] || (() => {})), set: () => true });
const canvas = (name) => ({ name, tagName: "CANVAS", style: { visibility: "hidden" }, width: 0, height: 0, getContext: pen,
  getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 60 }), classList: { contains: () => false }, closest: () => null });
globalThis.document = { hidden: false, documentElement: { classList: { contains: () => false } }, addEventListener() {}, body: {}, createElement: () => canvas("copy"),
  querySelector: () => null, querySelectorAll: () => [] };
globalThis.addEventListener = globalThis.addEventListener || (() => {});
globalThis.matchMedia = () => ({ matches: false, addEventListener() {} });
globalThis.location = { search: "?motion=1", href: "http://x/?motion=1", hash: "" };
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const T = await import(%s);

const picture = { ...canvas("old"), tagName: "IMG", naturalWidth: 640, naturalHeight: 360 };
const pictures = [picture];
const box = { cs: null, querySelectorAll: () => [...pictures, cv] };
const cv = canvas("fade");
const runs = [];
cv.parentElement = box;
cv.compareDocumentPosition = () => 2;
cv.animate = (frames, how) => { const a = { frames, how, cancel() { a.cancelled = true; } }; runs.push(a); return a; };
const f = T.fader(cv);
f.limit = 2500;
f.now("night", false, "row", 2500);
const up = () => cv.style.visibility === "visible";
"""


def run(script, module="themefade.js", page=True):
    at = json.dumps((JS / "core" / module).as_uri())
    src = PAGE % at if page else "const T = await import(%s);\n" % at
    r = subprocess.run(["node", "--input-type=module"], input=src + script + "\nprocess.exit(0);", capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_the_old_picture_stays_up_until_the_new_one_is_in_and_then_fades_for_a_third_of_a_second():
    got = run("""f.hold(); const held = [up(), runs.length, drawn[0]];
      f.now("night", true, "row", 2500); const loading = [up(), runs.length];
      f.now("forest", false, "row", 2500); const going = [up(), runs.length, runs[0].how.duration, runs[0].frames];
      runs[0].onfinish(); console.log(JSON.stringify({ held, loading, going, after: up() }));""")
    assert got["held"] == [True, 0, "old"]
    assert got["loading"] == [True, 0]
    assert got["going"] == [True, 1, 320, [{"opacity": 1}, {"opacity": 0}]]
    assert got["after"] is False


def test_a_picture_that_never_comes_does_not_hold_the_old_one_for_ever():
    assert run("""f.limit = 60; f.hold(); f.now("night", true, "row", 60); const at = runs.length; await wait(150);
      console.log(JSON.stringify([at, runs.length]));""") == [0, 1]


def test_a_theme_with_the_same_picture_does_not_fade():
    assert run("""f.hold(); f.settle(); console.log(JSON.stringify([up(), runs.length]));""") == [False, 0]


def test_a_picture_still_on_its_way_is_not_settled_away():
    assert run("""f.hold(); f.now("night", true, "row", 2500); f.settle(); console.log(JSON.stringify(up()));""") is True


def test_another_row_shows_at_once():
    assert run("""f.hold(); f.now("other", false, "row 2", 2500); console.log(JSON.stringify([up(), runs.length]));""") == [False, 0]


def test_a_new_picture_without_a_pick_shows_at_once():
    assert run("""f.now("replaced", false, "row", 2500); console.log(JSON.stringify([up(), runs.length]));""") == [False, 0]


def test_a_second_pick_half_way_goes_on_from_what_is_on_screen():
    """The new copy is the picture under it with what is left of the old copy over that, so nothing jumps."""
    got = run("""f.hold(); f.now("forest", false, "row", 2500); picture.name = "forest"; drawn.length = 0;
      cv.cs = { ...getComputedStyle({}), opacity: "0.5" }; f.hold();
      const parts = drawn.slice(); f.now("day", false, "row", 2500);
      console.log(JSON.stringify({ parts, first: !!runs[0].cancelled, runs: runs.length, up: up() }));""")
    assert got["parts"][:2] == ["forest", "fade"]
    assert got["first"] and got["runs"] == 2 and got["up"]


def test_a_second_pick_before_the_picture_came_keeps_the_first_copy():
    assert run("""f.hold(); f.now("night", true, "row", 2500); drawn.length = 0; f.hold();
      console.log(JSON.stringify([drawn.length, up(), runs.length]));""") == [0, True, 0]


def test_words_alone_are_not_held_and_the_picture_does_not_fade_out_of_nothing_early():
    assert run("""pictures.length = 0; f.hold(); console.log(JSON.stringify([up(), runs.length]));""") == [False, 0]


def test_a_scene_that_was_playing_hands_its_copy_to_the_still():
    got = run("""f.id = "scene"; f.hold(); f.leave();
      const g = T.fader(cv); Object.assign(g, { id: "scene", what: "row", limit: 2500 }); cv.style.visibility = "hidden"; g.adopt();
      const kept = up(); g.now("forest", false, "row", 2500);
      f.what = "row"; f.hold(); f.leave(); cv.style.visibility = "hidden";
      const h = T.fader(cv); Object.assign(h, { id: "scene", what: "another scene", limit: 2500 }); h.adopt();
      console.log(JSON.stringify([kept, runs.length, up()]));""")
    assert got == [True, 1, False]


def test_with_motion_off_nothing_moves():
    assert run("""SLOW = "0ms"; f.hold(); f.now("forest", false, "row", 2500);
      console.log(JSON.stringify([T.themeMs(), up(), runs.length]));""") == [0, False, 0]


def test_the_colors_ease_between_themes_of_one_file_and_not_between_files():
    got = run("""const s = (rel, more) => T.profileKeys({ project: "p", per_file: true, mode: "assets", theme_look: 0,
        file: rel ? { kind: "images", rel, count: 1 } : null, ...more });
      const same = (a, b) => [a[0] === b[0], a[1] === b[1]];
      console.log(JSON.stringify({ themes: same(s("a.png"), s("@3:a.png")), files: same(s("a.png"), s("@3:b.png")),
        looks: same(s(null, { theme_look: 1 }), s(null, { theme_look: 2 })), open: same(s(null), s(null, { theme_look: 2 })) }));""",
              "lookease.js", page=False)
    assert got == {"themes": [False, True], "files": [False, False], "looks": [False, True], "open": [False, False]}


def test_every_way_to_change_the_theme_fades():
    calls = [(p.name, ln.strip()) for p in sorted(JS.rglob("*.js")) for ln in read(p).splitlines()
             if re.search(r"""["']imgsets\.pick["']""", ln)]
    assert [name for name, _ in calls] == ["themefade.js"], "use pickTheme (core/themefade.js): %s" % calls


def test_the_previews_have_it():
    tabs = {"images.js": 1, "video.js": 2, "text_scenes.js": 4}
    for name, n in tabs.items():
        assert read(JS / "tabs" / name).count("<${ThemeFade}") == n, name
    assert "canvas.theme-fade {" in read(STATIC / "css" / "app.css")
