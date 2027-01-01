"""PAD-2758: the EQ window draws its curve and bends it (webui/static/js/core/eqcurve.js, core/eqview.js), and the de-esser
really takes S sounds down (core/audio_eq.py)."""

import json
import os
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np
import pytest

from pinball_decryptor.core import audio_eq
from pinball_decryptor.core.audio import find_ffmpeg
from tests.test_pad2303_reels import browser, site  # noqa: F401

STATIC = Path(__file__).resolve().parents[1] / "pinball_decryptor" / "webui" / "static"
CURVE = (STATIC / "js" / "core" / "eqcurve.js").as_uri()
needs_ffmpeg = pytest.mark.skipif(not find_ffmpeg(), reason="needs ffmpeg")
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
RATE = 44100


def node(body, given):
    src = ("import { clean, curveLines, response, PITCHES } from %s;\nconst d = %s;\nconst out = (() => { %s })();\n"
           "console.log(JSON.stringify(out));" % (json.dumps(CURVE), json.dumps(given), body))
    r = subprocess.run(["node", "--input-type=module"], input=src, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# ---- the page's own sums are the machine's ------------------------------------------------------------------------------

@needs_node
def test_the_page_works_out_the_curve_the_build_uses():
    eqs = [{}] + [v for _n, v in audio_eq.PRESETS]
    for k, (lo, hi) in audio_eq.LIMITS.items():
        eqs += [{k: lo}, {k: hi}, {k: hi * 9}, {k: -5}, {k: 0}]
    eqs += [{"hp": 1000, "lp": 1000, "ls_g": 12, "ls_f": 600, "b1_g": -12, "b1_q": 8, "b2_g": 12, "b2_q": .3, "hs_g": -12},
            {"b1_g": 6, "b1_q": 0, "b1_f": 1}, {"hp": 100.5, "b2_f": 2501.5, "b2_g": 1.234}, {"hp": "120", "ls_g": None, "gain": ""}]
    got = node("return d.eqs.map((e) => { const n = clean(e, d.defaults, d.draw); return { n, r: response(n, PITCHES, d.draw.rate) }; })",
               {"eqs": eqs, "defaults": audio_eq.DEFAULTS, "draw": audio_eq.drawing()})
    pitches = 30 * (18000 / 30) ** (np.arange(241) / 240)
    for eq, g in zip(eqs, got):
        assert g["n"] == audio_eq.normalize(eq), eq
        assert np.abs(np.array(g["r"]) - audio_eq.response_db(eq, pitches)).max() < .05, eq


@needs_node
def test_every_field_moves_the_curve():
    base = {"hp": 100, "ls_g": 3, "b1_g": 3, "b2_g": 3, "hs_g": 3, "lp": 9000, "comp": 1}
    other = {"hp": 200, "ls_f": 300, "ls_g": 6, "b1_f": 800, "b1_g": -3, "b1_q": 4, "b2_f": 4000, "b2_g": -3, "b2_q": 4,
             "hs_f": 3000, "hs_g": -3, "lp": 5000, "deess": 1, "comp": 2, "gain": 4}
    assert set(other) == set(audio_eq.DEFAULTS)
    got = node("""const at = (e) => { const l = curveLines(e, d.defaults, d.draw, null); return [l.curve, l.low].map((p) => p.map((q) => q[1])); };
      const was = at(d.base);
      return Object.fromEntries(Object.entries(d.other).map(([k, v]) => { const now = at({ ...d.base, [k]: v });
        return [k, Math.max(...now.flatMap((l, i) => l.map((y, j) => Math.abs(y - was[i][j]))))]; }));""",
               {"base": base, "other": other, "defaults": audio_eq.DEFAULTS, "draw": audio_eq.drawing()})
    assert all(v > .02 for v in got.values()), got


@needs_node
def test_the_scale_and_the_shapes():
    c = np.array(audio_eq._CENTRES)
    stock = [float(v) for v in -3 * np.log2(c / 1000)]                     # level on the chart
    eq = {"b2_f": 1000, "b2_g": 6, "gain": 9}
    rep = [float(a - b - 20) for a, b in zip(stock, audio_eq.response_db(eq))]   # what this EQ turns into the stock sound
    got = node("""const of = (e, t) => curveLines(e, d.defaults, d.draw, t);
      return { on: of(d.eq, { stock: d.stock, rep: d.rep }), off: of({}, { stock: d.stock, rep: d.rep }),
        quiet: of({ gain: -18 }, null), loud: of({ gain: 18, ls_g: 12 }, null) };""",
               {"eq": eq, "stock": stock, "rep": rep, "defaults": audio_eq.DEFAULTS, "draw": audio_eq.drawing()})
    ys = lambda pts: np.array([p[1] for p in pts])                          # noqa: E731
    assert np.abs(ys(got["on"]["stock"]) - ys(got["on"]["rep"])).max() < .005          # matched: one shape
    assert np.abs(ys(got["off"]["stock"]) - ys(got["off"]["rep"])).max() > .05
    assert set(ys(got["off"]["curve"])) == {.5}                                        # no EQ: a level line
    for g in got.values():                                                             # the curve stays in the chart
        assert -.001 < ys(g["curve"]).min() and ys(g["curve"]).max() < 1.001
    assert got["off"]["g6"][0][1] == .25 and got["quiet"]["g12"][0][1] == .25 and got["loud"]["g24"][0][1] == .25
    assert got["quiet"].keys() == got["off"].keys() - {"stock", "rep"}


# ---- the de-esser -------------------------------------------------------------------------------------------------------

def _wav(path, x, rate=RATE):
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, rate, 0, "NONE", ""))
        f.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    return str(path)


def _read(path):
    with wave.open(str(path), "rb") as f:
        return f.getframerate(), np.frombuffer(f.readframes(f.getnframes()), "<i2") / 32767


@needs_ffmpeg
def test_the_de_esser_takes_s_sounds_down_and_leaves_the_voice(tmp_path):
    n = RATE * 2
    rng, t = np.random.default_rng(1), np.arange(n) / RATE
    F, f = np.fft.rfft(rng.standard_normal(n)), np.fft.rfftfreq(n, 1 / RATE)
    F[(f < 5000) | (f > 9000)] = 0
    s = np.fft.irfft(F, n)
    voice = sum(np.sin(2 * np.pi * 130 * k * t) / k ** 1.5 for k in range(1, 24))
    at = lambda x, eq=None: audio_eq.measure(audio_eq.decode_mono(x, eq))["bands"]     # noqa: E731
    c = np.array(audio_eq._CENTRES)
    hiss, said = _wav(tmp_path / "s.wav", s / s.std() * .1), _wav(tmp_path / "v.wav", voice / voice.std() * .12)
    cut = (at(hiss) - at(hiss, {"deess": 1}))[(c > 5500) & (c < 8500)]
    assert cut.min() > 4 and abs(cut.mean() - audio_eq.drawing()["deess"]["cut"]) < 2, cut
    assert np.abs(at(said) - at(said, {"deess": 1}))[(c > 120) & (c < 3200)].max() < .5


@needs_ffmpeg
@pytest.mark.parametrize("rate", [6000, 8000, 22050, 44100, 48000])
def test_the_de_esser_on_any_rate(tmp_path, rate):
    """A file of a low rate must not turn to noise, and no file changes length."""
    x = np.sin(2 * np.pi * 440 * np.arange(rate) / rate) * .2
    src, dst = _wav(tmp_path / "a.wav", x, rate), tmp_path / "b.wav"
    assert audio_eq.render_wav(src, str(dst), {"deess": 1})
    got, y = _read(dst)
    assert abs(len(y) / got - 1) < .001
    assert abs(y.std() / x.std() - 1) < .03 and np.abs(y).max() < .25


@needs_ffmpeg
def test_a_build_takes_the_s_sounds_down_too(tmp_path):
    """What goes on the card, not only what Play sounds like."""
    from pinball_decryptor.core import audio_slots, checksums
    x = np.random.default_rng(3).standard_normal(RATE)
    F, f = np.fft.rfft(x), np.fft.rfftfreq(RATE, 1 / RATE)
    F[(f < 5000) | (f > 9000)] = 0
    s = np.fft.irfft(F, RATE)
    (tmp_path / "p" / "audio").mkdir(parents=True)
    _wav(tmp_path / "p" / "audio" / "c.wav", s * .5)
    checksums.generate_checksums(str(tmp_path / "p"))
    rel, mine, size = "audio/c.wav", _wav(tmp_path / "mine.wav", s / s.std() * .1), {}
    for eq in ({}, {"deess": 1}):
        slots = {v.rel_path: v for v in audio_slots.scan_audio_slots(str(tmp_path / "p"))}
        assert audio_slots.stage_replacements(slots, {rel: mine}, assets_dir=str(tmp_path / "p"),
                                              eq_by_rel={rel: eq} if eq else {}) == (1, [])
        size[bool(eq)] = _read(slots[rel].abs_path)[1].std()
    assert 5 < 20 * np.log10(size[False] / size[True]) < 11


# ---- what the window asks for ---------------------------------------------------------------------------------------------

@needs_ffmpeg
@pytest.mark.parametrize("mfr", ["stern", "jjp"])
def test_the_window_gets_both_tones(tmp_path, mfr):
    from tests.test_webui_audio import _open, _project, _wait
    from tests.webui_harness import web_app
    folder, rel, rep = _project(tmp_path), "audio/idx0001 - Jackpot.wav", str(tmp_path / "mine.wav")
    _wav(rep, np.random.default_rng(2).standard_normal(RATE // 2) * .1)
    with web_app(tmp_path, mfr=mfr) as w:
        _open(w, folder)
        assert w.call("audio.eq_tone", rel) == {"stock": None, "rep": None}            # no file of yours yet
        w.answers.append(rep)
        w.call("audio.choose", rel)
        w.call("audio.select", [rel])
        assert _wait(w, lambda: w.state("audio")["eq_enabled"] is True)
        data = w.call("audio.eq_open", rel)
        assert data["draw"] == json.loads(json.dumps(audio_eq.drawing()))
        assert data["pane"] == "mine.wav"
        assert _wait(w, lambda: w.state("audio")["panes"]["rep"]["name"] == data["pane"])
        tone = w.call("audio.eq_tone", rel)
        assert tone["rep"] == audio_eq.tone(rep) and len(tone["stock"]) == len(data["draw"]["centres"]) == 28
        w.call("audio.eq_set", rel, {"hp": 300})
        assert w.call("audio.eq_tone", rel) == tone                                    # the page adds the EQ itself
        assert _wait(w, lambda: w.state("audio")["panes"]["rep"].get("eq"), timeout=20)
        assert w.state("audio")["panes"]["rep"]["name"] == data["pane"]                # the same name with its EQ on
        os.remove(rep)
        assert w.call("audio.eq_tone", rel) == {"stock": None, "rep": None}


@needs_ffmpeg
def test_a_mode_file_and_a_file_with_no_stock_sound(tmp_path):
    from tests.test_webui_audio import _open, _project, _wait
    from tests.webui_harness import web_app
    folder, rel = _project(tmp_path), "audio/idx0001 - Jackpot.wav"
    files = [_wav(tmp_path / ("f%d.wav" % i), np.random.default_rng(i).standard_normal(RATE // 4) * .1) for i in range(2)]
    with open(os.path.join(folder, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"sound_modes": {"attract": [files[1]], "names": ["A", "B"], "slots": {rel: {"2": files[0]}}}}, f)
    with web_app(tmp_path, mfr="stern") as w:
        _open(w, folder)
        svc = w.window.service("audio")
        w.run(lambda: svc._mode_pane_load(rel, 2, autoplay=False))
        data = w.call("audio.eq_open", rel)
        assert data["pane"] == w.state("audio")["panes"]["rep"]["name"] != "f0.wav"
        tone = w.call("audio.eq_tone", rel)
        assert tone["rep"] == audio_eq.tone(files[0]) and tone["stock"]
        data = w.call("audio.eq_open", "@attract:1")
        got = w.call("audio.eq_tone", "@attract:1")
        assert got == {"stock": None, "rep": audio_eq.tone(files[1])}
        assert w.call("audio.eq_play", "@attract:1") is True
        assert _wait(w, lambda: w.state("audio")["panes"]["rep"]["name"] == data["pane"])
        assert w.call("audio.eq_tone", "@attract:9") == {"stock": None, "rep": None}


# ---- the chart in motion ----------------------------------------------------------------------------------------------

SETUP = """
async (d) => {
  const { html, render } = await import("/js/vendor/preact-htm.js");
  const { EqCurve } = await import("/js/core/eqview.js");
  const box = document.createElement("div"); box.style.width = "520px"; document.body.append(box);
  let tone = null;
  window.put = (eq, slow) => render(html`<${EqCurve} eq=${{ ...d.defaults, ...eq }} data=${d} tone=${tone} slow=${slow} desc="" />`, box);
  window.tone = (t) => { tone = t; };
  // how high each line is at the middle of the chart, in px from the top
  const SVG = () => box.querySelector("svg");
  const high = (cls) => { const p = box.querySelector(cls); if (!p) return null;
    const all = p.getAttribute("d").match(/-?[\\d.]+(?:e-?\\d+)?/g).map(Number);
    let best = null; for (let i = 0; i + 1 < all.length; i += 2) if (best == null || Math.abs(all[i] - .6) < Math.abs(all[best] - .6)) best = i;
    return all[best + 1] * SVG().clientHeight; };
  window.look = () => ({ curve: high(".eqv-curve"), rep: high(".eqv-rep"), stock: high(".eqv-stock") });
  window.film = async (ms) => { const all = [], end = performance.now() + ms;
    while (performance.now() < end) { await new Promise(requestAnimationFrame); all.push({ t: performance.now(), ...look() }); } return all; };
}
"""


def open_chart(browser, site, motion="no-preference"):  # noqa: F811
    page = browser.new_page(viewport={"width": 700, "height": 500}, reduced_motion=motion)
    page.route("**/static/**", lambda r: r.continue_(url=r.request.url.replace("/static/", "/")))
    page.goto(site + "/blank?motion=1")
    page.evaluate(SETUP, {"defaults": audio_eq.DEFAULTS, "draw": audio_eq.drawing(), "extra": False})
    page.evaluate("put({})")
    page.wait_for_function("document.querySelector('.eqv-plot').clientHeight === 146")       # its stylesheet is in
    return page


def steps(frames, key="curve"):
    return [abs(b[key] - a[key]) for a, b in zip(frames, frames[1:])]


def test_a_change_bends_the_curve_and_never_jumps(browser, site):  # noqa: F811
    page = open_chart(browser, site)
    try:
        was = page.evaluate("look()")["curve"]
        film = page.evaluate("async () => { put({ b2_f: 1100, b2_g: 9 }); return film(900); }")
        end = film[-1]["curve"]
        assert was - end > 30 and film[-5]["curve"] == end
        between = [f for f in film if end + 1 < f["curve"] < was - 1]
        assert len(between) > 3, film
        # a second change half way: it goes on from where the curve is, never back to an end
        film = page.evaluate("""async () => { put({}); const a = await film(90); const at = look().curve; put({ b2_f: 1100, b2_g: -9 });
          return [a, at, look().curve, await film(900)]; }""")
        assert end + 1 < film[1] < was - 1 and abs(film[2] - film[1]) < .5, film[:3]
        assert film[3][-1]["curve"] > was + 20
    finally:
        page.close()


def test_a_match_is_one_move_of_the_curve_and_the_shape(browser, site):  # noqa: F811
    c = np.array(audio_eq._CENTRES)
    eq = {"b2_f": 1100, "b2_g": 9}
    stock = [float(v) for v in -3 * np.log2(c / 1000)]
    rep = [float(a - b) for a, b in zip(stock, audio_eq.response_db(eq))]
    page = open_chart(browser, site)
    try:
        page.evaluate("([t]) => { tone(t); put({}); }", [{"stock": stock, "rep": rep}])
        page.wait_for_timeout(500)
        was = page.evaluate("look()")
        film = page.evaluate("async (eq) => { put(eq, true); return film(1500); }", eq)
        end = film[-1]
        assert abs(end["rep"] - end["stock"]) < .5 < abs(was["rep"] - was["stock"])
        share = lambda f, k: (f[k] - was[k]) / (end[k] - was[k])                       # noqa: E731
        moving = [f for f in film if .02 < share(f, "curve") < .98]
        assert len(moving) > 5 and all(abs(share(f, "curve") - share(f, "rep")) < .03 for f in moving)
        assert moving[-1]["t"] - moving[0]["t"] > 400                                  # longer than a typed number's
        assert {f["stock"] for f in film} == {was["stock"]}
    finally:
        page.close()


def test_reduced_motion_changes_at_once(browser, site):  # noqa: F811
    page = open_chart(browser, site, motion="reduce")
    try:
        was = page.evaluate("look()")["curve"]
        now = page.evaluate("async () => { put({ b2_f: 1100, b2_g: 9 }, true); return [look().curve, await film(300)]; }")
        assert was - now[0] > 30 and {f["curve"] for f in now[1]} == {now[0]}
    finally:
        page.close()
