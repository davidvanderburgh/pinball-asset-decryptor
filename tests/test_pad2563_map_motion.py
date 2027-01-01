"""PAD-2563: the Retheme map fills as it opens, and a row with something newly replaced lights up, alone
(webui/static/js/tabs/retheme.js)."""

import json
import shutil
import subprocess

import pytest

from tests.test_pad2303_reels import browser  # noqa: F401
from tests.test_pad2472_chart_motion import STATIC, site  # noqa: F401

SETUP = """
async () => {
  const css = document.createElement("link"); css.rel = "stylesheet"; css.href = "/css/tabs/retheme.css";
  await new Promise((r) => { css.onload = r; document.head.append(css); });
  const { html, render, useState } = await import("/js/vendor/preact-htm.js");
  const { state } = await import("/js/core/store.js");
  const { default: Tab } = await import("/js/tabs/retheme.js");
  document.body.innerHTML = '<div id="app" style="height:100vh;display:flex"></div>';
  const root = document.getElementById("app");
  const c = (replaced, total) => ({ replaced, total, left: total - replaced, needs: 0, checked: 0, unused: 0 });
  // the state as Python sends it: *music* songs replaced of 10, 20 clips of 40, and one mode's songs
  window.put = (music, project = "P") => { const m = c(music, 10), v = c(20, 40); state.retheme = { project, busy: false, error: "",
    blind: [], mode_note: "", reel: true, all: c(music + 20, 50), kinds: [{ kind: "music", label: "Music", ...m },
      { kind: "clips", label: "Clips", ...v }], modes: [{ mode: "a", label: "A", ...m, kinds: { music: m } },
      { mode: "b", label: "B", ...v, kinds: { clips: v } }] }; if (again) again(); };
  window.none = () => { state.retheme = { ...state.retheme, project: "", all: null, kinds: [], modes: [] }; if (again) again(); };
  // the first count of a project under way (PAD-2582)
  window.count = (modes = true) => { state.retheme = { project: "", busy: true, error: "", all: null, blind: [], mode_note: "", reel: false,
    kinds: [], modes: [], counting: { kinds: ["Music", "Clips"], modes, reel: true } }; if (again) again(); };
  let again;
  const App = () => { const [n, set] = useState(0); again = () => set((x) => x + 1); return html`<${Tab} n=${n} />`; };
  window.open_ = () => render(html`<${App} />`, root);
  window.leave = () => { render(null, root); again = null; };
  const bars = () => [...document.querySelectorAll(".rt-meter > i")].map((i) => i.getBoundingClientRect().width / i.parentNode.clientWidth);
  const name = (e) => (e.matches("tr") ? e.querySelector("th").textContent : "All");
  window.look = () => ({ bars: bars(), lit: [...document.querySelectorAll(".rt-lit")].map(name),
    glow: [...document.querySelectorAll(".rt-new")].map((b) => Number(getComputedStyle(b).opacity)),
    at: [...document.querySelectorAll(".rt-new")].map((b) => { const r = b.getBoundingClientRect(), m = b.parentNode.getBoundingClientRect();
      return [(r.left - m.left) / m.width, (r.right - m.left) / m.width]; }) });
  window.film = async (ms) => { const all = [], t0 = performance.now(); let t = 0;
    while (t < ms) { await new Promise(requestAnimationFrame); t = performance.now() - t0; all.push({ t, ...look() }); } return all; };
  // the rows whose elements or attributes the page touches meanwhile
  window.watch = () => { const hit = new Set(), o = new MutationObserver((l) => { for (const m of l) {
      const e = m.target.nodeType === 1 ? m.target : m.target.parentNode, r = e && e.closest("tr, .rt-hero"); if (r) hit.add(name(r)); } });
    o.observe(root, { subtree: true, childList: true, attributes: true, characterData: true }); window.touched = () => [...hit]; };
}
"""


@pytest.fixture
def tab(browser, site, request):  # noqa: F811
    page = browser.new_page(viewport={"width": 1200, "height": 900}, reduced_motion=getattr(request, "param", "no-preference"))
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(site + "/blank?motion=1")
    page.evaluate(SETUP)
    yield page
    page.close()
    assert not errors, errors


def test_opening_the_map_fills_every_bar_from_empty_and_lights_nothing(tab):
    for _again in range(2):                             # the first time, and each time it is come back to
        frames = tab.evaluate("async () => { put(4); open_(); return film(1500); }")
        end = frames[-1]["bars"]
        assert end == pytest.approx([.48, .4, .5, .4, .5], abs=.01)
        for i, full in enumerate(end):
            seen = [f["bars"][i] for f in frames]
            assert seen[0] < full / 2 and any(.02 < v < full - .02 for v in seen), i
        assert not any(f["lit"] for f in frames)
        mid = next(f["bars"] for f in frames if f["bars"][0] > .1)
        assert mid[0] / end[0] > mid[-1] / end[-1]      # from the top down
        tab.evaluate("leave()")


def test_a_first_count_shows_the_page_itself_with_bones_only_for_what_is_counted(tab):
    """PAD-2582: headings, columns, kinds and buttons are there at once, and nothing moves when the numbers land."""
    look = """() => ({ words: document.querySelector(".page").innerText, off: [...document.querySelectorAll("button")].map((b) => b.disabled),
      bones: document.querySelectorAll(".bone").length, bars: document.querySelectorAll(".rt-meter > i").length,
      tops: [...document.querySelectorAll(".card, .rt-fact, tr")].slice(0, 13).map((e) => Math.round(e.getBoundingClientRect().top)) })"""
    tab.evaluate("() => { count(); open_(); }")
    was = tab.evaluate(look)
    for word in ("Retheme map", "Click a number to see those rows.", "Counting…", "Share reel…", "Apron cards…", "Translite…", "Count again", "Replaced", "Left to do",
                 "Needs work", "Checked", "All", "By kind", "Kind", "Music", "Clips", "By mode", "Mode"):
        assert word in was["words"], word
    assert was["off"] == [True] * 4 and was["bones"] and not was["bars"]
    assert "0" not in was["words"]                      # a number not known yet is never a nought
    frames = tab.evaluate("async () => { put(4); return film(1500); }")
    now = tab.evaluate(look)
    assert now["tops"] == was["tops"] and not now["bones"] and "Counting…" not in now["words"]
    assert frames[-1]["bars"][0] == pytest.approx(.48, abs=.01)
    assert frames[0]["bars"][0] < .24 and not any(f["lit"] for f in frames)     # the bars still fill, and nothing lights


def test_a_maker_that_cannot_tell_modes_is_not_promised_them(tab):
    tab.evaluate("() => { count(false); open_(); }")
    words = tab.evaluate("document.querySelector('.page').innerText")
    assert "By kind" in words and "By mode" not in words


def test_a_new_replacement_lights_its_rows_and_no_other_is_touched(tab):
    tab.evaluate("async () => { put(4); open_(); await film(1300); watch(); }")
    frames = tab.evaluate("async () => { put(5); return film(2300); }")
    assert frames[0]["lit"] == ["All", "Music", "A"]
    assert set(tab.evaluate("touched()")) == {"All", "Music", "A"}
    clips = [f["bars"][2] for f in frames]
    assert max(clips) - min(clips) < .001
    assert min(f["bars"][1] for f in frames) > .39      # it grows from where it was
    assert frames[-1]["bars"][1] == pytest.approx(.5, abs=.01)
    peak = max(frames, key=lambda f: sum(f["glow"]))
    assert min(peak["glow"]) > .9
    assert peak["at"][1] == pytest.approx([.4, .5], abs=.01)      # the new part of the bar
    assert not frames[-1]["lit"] and not frames[-1]["glow"]


def test_picked_while_away_the_light_comes_when_the_bars_have_filled(tab):
    tab.evaluate("async () => { put(4); open_(); await film(1200); leave(); open_(); await film(150); }")
    frames = tab.evaluate("async () => { put(5); return film(3300); }")
    assert frames[0]["lit"] == ["All", "Music", "A"]
    first = next(f for f in frames if f["glow"] and max(f["glow"]) > .05)
    assert first["bars"][2] == pytest.approx(.5, abs=.01) and first["t"] > 500
    assert not frames[-1]["lit"]


def test_another_project_or_one_replaced_less_lights_nothing(tab):
    tab.evaluate("async () => { put(4); open_(); await film(50); }")
    for js in ("put(3)", "put(9, 'Q')", "none(); await film(50); put(10, 'Q')"):
        assert not any(f["lit"] for f in tab.evaluate("async () => { %s; return film(200); }" % js)), js


@pytest.mark.parametrize("tab", ["reduce"], indirect=True)
def test_under_reduced_motion_the_row_is_marked_but_nothing_moves(tab):
    tab.evaluate("async () => { put(4); open_(); await film(1200); }")
    frames = tab.evaluate("async () => { put(5); return film(3300); }")
    assert all(f["bars"] == frames[-1]["bars"] for f in frames[3:])
    lit = [f for f in frames if f["lit"]]
    assert lit and all(min(f["glow"]) == 1 for f in lit) and not frames[-1]["lit"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_risen_names_only_the_rows_that_went_up():
    text = (STATIC / "js/tabs/retheme.js").read_text(encoding="utf-8")
    fn = text[text.index("export function risen"):]
    fn = fn[:fn.index("\n}\n") + 3]
    src = fn + """
      const was = { project: "P", had: { all: 4, a: 4, b: 2 } };
      console.log(JSON.stringify([risen(null, "P", { all: 1 }), risen(was, "Q", { all: 9 }), risen(was, "P", was.had),
        risen(was, "P", { all: 5, a: 5, b: 1, c: 3 })]));"""
    r = subprocess.run(["node", "--input-type=module"], input=src, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [None, None, None, {"all": 4, "a": 4}]


def test_a_sounds_length_is_read_once_until_the_file_changes(tmp_path, monkeypatch):
    """Counting again must not open every sound: that crawls while a new pick is being converted."""
    import wave
    from pinball_decryptor.core import audio, retheme_map as RM

    def write(seconds):
        with wave.open(str(tmp_path / "a.wav"), "wb") as w:
            w.setnchannels(1), w.setsampwidth(2), w.setframerate(8000)
            w.writeframes(bytes(2 * 8000 * seconds))

    reads, real = [], audio.detect_audio_info
    monkeypatch.setattr(audio, "detect_audio_info", lambda p: reads.append(p) or real(p))
    write(2)
    assert [RM._length(str(tmp_path), "a.wav") for _ in range(3)] == [2, 2, 2]
    assert len(reads) == 1
    write(5)
    assert RM._length(str(tmp_path), "a.wav") == 5
    assert len(reads) == 2
    assert RM._length(str(tmp_path), "gone.wav") == 0
