"""PAD-2759: the Auto loudness balancing window shows its files as bars that level to the ideal balancing point."""

import json
import os
import re

import pytest

from pinball_decryptor.core import audio_balance as AB
from tests.test_pad1916_audio_balance import JACK, LOOP, _events, _item, _m, _setup, _song, needs_ffmpeg
from tests.test_pad2303_reels import browser, site  # noqa: F401 - fixtures


# ------------------------------------------------------------------ the sums
def test_bars_before_and_after_a_plan():
    items = [_item("ideal", -16, (-10, -2)), _item("up", -20.3, (-9, -1)), _item("far", -40, (-12, -3)),
             _item("silent", -16, (None, None))]
    quiet = {"key": "kept", "mode": 1, "type": "Music", "clip": 0, "stock": _m(-60, -40), "rep": _m(-14, -4)}
    quiet["est"] = AB.estimate(quiet["stock"], quiet["rep"])
    items.append(quiet)
    was = AB.bars(items)
    assert {k: b["state"] for k, b in was.items()} == {
        "ideal": "ok", "up": "ok", "far": "ok", "silent": "none", "kept": "kept"}
    assert was["up"]["est"] == -20.3 and was["silent"]["est"] is None
    changes, short = AB.plan(items, items[0])
    now = AB.bars(items, changes, short)
    assert now["ideal"] == was["ideal"] and now["kept"] == was["kept"] and now["silent"] == was["silent"]
    assert now["up"] == {"est": -16.3, "state": "ok"}           # boosts are whole dB: where it really plays
    assert now["far"] == {"est": -28.0, "state": "short"}


def test_bars_count_the_project_wide_boost():
    a, b = _item("a", -10, (-10, -2)), _item("b", -20, (-10, -2))
    for it in (a, b):
        it["est"] = AB.estimate(it["stock"], it["rep"], 0, 6)
    changes, short = AB.plan([a, b], a, 6)
    assert changes == {"b": 6} and AB.bars([a, b], changes, short, 6)["b"] == {"est": -8.0, "state": "short"}


# ------------------------------------------------------------------ the tab
def _jjp(tmp_path):
    from pinball_decryptor.core import checksums
    proj, staged = str(tmp_path / "proj"), {}
    for k, (db, mine) in enumerate(((-6, -3), (-14, -10), (-30, -5), (-36, -4)), 1):
        rel = "audio/idx%04d - s%d.wav" % (k, k)
        _song(os.path.join(proj, rel), db, seconds=1, seed=k)
        staged[rel] = str(tmp_path / "mine" / ("m%d.wav" % k))
        _song(staged[rel], mine, seconds=1, seed=k + 9)
    checksums.generate_checksums(proj)
    with open(os.path.join(proj, ".staged_changes.json"), "w", encoding="utf-8") as fh:
        json.dump({"audio": staged}, fh)
    return proj


@needs_ffmpeg
@pytest.mark.parametrize("mfr, era, modes", [("stern", "spike2", [2, 3]), ("jjp", None, [1])])
def test_every_file_gets_its_bar_then_levels_and_goes_back(tmp_path, monkeypatch, mfr, era, modes):
    from tests.test_webui_audio import _open, _wait
    from tests.webui_harness import web_app
    proj = _setup(tmp_path, monkeypatch)[0] if mfr == "stern" else _jjp(tmp_path)
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        _open(w, proj)
        assert w.call("audio.balance_ideal", modes, 7) is True
        assert _wait(w, lambda: _events(w, "balance_ideal"), timeout=60), _events(w, "balance_error")
        seq = [json.loads(t) for _s, t in w.ctx.bus.since(0)[0]]
        seq = [e for e in seq if str(e.get("t")).startswith("balance_")]
        assert seq[0]["t"] == "balance_bars" and seq[-1]["t"] == "balance_ideal" and {e["run"] for e in seq} == {7}
        keys = [f["key"] for f in seq[0]["files"]]
        assert keys == [f["key"] for f in w.call("audio.balance_files", modes)]
        bars = {}
        for e in seq[1:-1]:
            assert e["t"] == "balance_bar" and not set(bars) & set(e["bars"])
            bars.update(e["bars"])
        assert set(bars) == set(keys)
        ref = seq[-1]["key"]
        assert bars[ref]["est"] == seq[-1]["est"]

        assert w.call("audio.balance_apply", modes, ref, 7) is True
        assert _wait(w, lambda: _events(w, "balance_applied"), timeout=60), _events(w, "balance_error")
        got = _events(w, "balance_applied")[0]
        assert got["was"] == bars and got["run"] == 7 and set(got["bars"]) == set(keys)
        for k, b in got["bars"].items():
            off = abs(b["est"] - bars[ref]["est"])
            assert off <= 0.6 if b["state"] == "ok" else off > 0.5 or b == bars[k], (k, b)
        if mfr == "jjp":
            assert [b["state"] for b in got["bars"].values()] == ["ok", "ok", "short", "kept"]
            assert got["text"].startswith("Balanced 2 file(s) to ") and "0 already there. 1 could not get all the way" in got["text"]
            assert "1 kept their loudness, as their stock sounds are too quiet" in got["text"]

        # measured again, each file plays where its bar stood; Undo takes it back to where it was
        def again(run):
            assert w.call("audio.balance_measure", modes, run) is True
            assert _wait(w, lambda: not w.state("audio").get("bal_busy"), timeout=60)
            out = {}
            for e in _events(w, "balance_bar"):
                if e["run"] == run:
                    out.update(e["bars"])
            return {k: b["est"] for k, b in out.items()}
        assert again(8) == {k: b["est"] for k, b in got["bars"].items()}
        assert w.call("audio.balance_undo") is True
        assert again(9) == {k: b["est"] for k, b in bars.items()}
        assert len(_events(w, "balance_ideal")) == 1            # Manual's measuring picks nothing


# ------------------------------------------------------------------ the page
SHOW = """
async ([files, bars, ideal]) => {
  const { html, render, useState } = await import("/js/vendor/preact-htm.js");
  const { LoudBars } = await import("/js/core/loudbars.js");
  const link = document.createElement("link"); link.rel = "stylesheet"; link.href = "/css/tabs/audio.css";
  await new Promise((r) => { link.onload = r; document.head.append(link); });
  const box = document.createElement("div"); box.id = "box"; box.style.width = "800px"; document.body.append(box);
  const App = () => { const [p, set] = useState({ files, bars, ideal }); window.put = (x) => set((q) => ({ ...q, ...x }));
    return html`<${LoudBars} ...${p} />`; };
  render(html`<${App} />`, box);
  window.wait = (ms) => new Promise((r) => setTimeout(r, ms));
  window.tall = () => [...document.querySelectorAll(".lb-col")].map((c) => { const b = c.querySelector("b"); return b ? b.getBoundingClientRect().height : null; });
  await wait(500);
}
"""


def _show(browser, site, files, bars, ideal="", motion="no-preference", query="?motion=1"):  # noqa: F811
    page = browser.new_page(reduced_motion=motion)
    page.goto(site + "/blank" + query)
    page.evaluate(SHOW, [[{"key": k, "label": k} for k in files], bars, ideal])
    return page


def _b(est, state="ok"):
    return {"est": est, "state": state}


WAS = {"a": _b(-10), "b": _b(-20), "c": _b(-36), "d": _b(None, "none")}
NOW = {"a": _b(-20), "b": _b(-20), "c": _b(-24, "short"), "d": _b(None, "none")}


def test_bars_come_in_then_travel_to_the_line(browser, site):  # noqa: F811
    page = _show(browser, site, list("abcd"), {"a": WAS["a"]})
    try:
        assert page.evaluate("tall()") == [pytest.approx(119, abs=2), None, None, None]
        assert "Measured 1 of 4 files" in page.inner_text(".lb-read") and not page.query_selector(".lb-line")
        page.evaluate("([b]) => { put({bars: b, ideal: 'b'}); return wait(700); }", [WAS])
        a, b, c, _d = page.evaluate("tall()")
        assert a > b > c
        line, top = page.evaluate("""() => { const l = document.querySelector('.lb-line').getBoundingClientRect();
          return [l.top + l.height / 2, document.querySelector('.lb-col.ideal b').getBoundingClientRect().top]; }""")
        assert line == pytest.approx(top, abs=1.5) and page.query_selector(".lb-col.ideal .lb-mark")
        mid, end = page.evaluate("""async ([b]) => { put({bars: b, leveling: true}); await wait(200); const m = tall();
          await wait(1300); return [m, tall()]; }""", [NOW])
        assert end[0] < mid[0] < a and c < mid[2] < end[2]      # on its way, not there at once
        assert end[0] == pytest.approx(end[1], abs=.5) and end[2] < end[1]
        assert page.query_selector(".lb-col.short .lb-gap") and "1 stopped short of the line" in page.inner_text(".lb-read")
        back = page.evaluate("async ([b]) => { put({bars: b}); await wait(1400); return tall(); }", [WAS])
        assert back[0] == pytest.approx(a, abs=.5) and back[2] == pytest.approx(c, abs=.5)
        assert not page.query_selector(".lb-gap")
    finally:
        page.close()


@pytest.mark.parametrize("motion, query", [("reduce", "?motion=1"), ("no-preference", "")])
def test_nothing_travels_with_reduced_motion(browser, site, motion, query):  # noqa: F811
    page = _show(browser, site, list("abcd"), WAS, "b", motion, query)
    try:
        if not query:
            page.evaluate("document.documentElement.classList.add('still')")
        got = page.evaluate("async ([b]) => { put({bars: b, leveling: true}); await wait(60); return tall(); }", [NOW])
        assert got[0] == pytest.approx(got[1], abs=.5)
    finally:
        page.close()


def test_200_files_fit_and_the_pointer_names_each(browser, site):  # noqa: F811
    files = ["f%d" % i for i in range(200)]
    page = _show(browser, site, files, {f: _b(-12 - i % 20) for i, f in enumerate(files)}, "f7")
    try:
        over, widths = page.evaluate("""() => { const v = document.querySelector('.lb-view');
          return [v.scrollWidth - v.clientWidth, [...document.querySelectorAll('.lb-col b')].map((b) => b.getBoundingClientRect().width)]; }""")
        assert over <= 0 and min(widths) >= 1.5
        for i in (0, 57, 199):
            r = page.evaluate("(i) => { const b = document.querySelectorAll('.lb-col')[i].getBoundingClientRect(); return [b.left + b.width / 2, b.top + 5]; }", i)
            page.mouse.move(*r)
            page.wait_for_function("(f) => document.querySelector('.lb-read div').textContent === f", arg=files[i], timeout=3000)
        assert re.search(r"Plays at -31\.0 LUFS, 12\.0 dB under the line\.", page.inner_text(".lb-read"))
        page.mouse.move(5, 5)
        page.focus(".lb-view")
        page.keyboard.press("Home")
        page.keyboard.press("ArrowRight")
        page.wait_for_function("document.querySelector('.lb-read div').textContent === 'f1'", timeout=3000)
    finally:
        page.close()


WINDOW = """
async () => {
  const calls = window.calls = [];
  window.fetch = async (_u, o) => { const q = JSON.parse(o.body); calls.push(q);
    const r = q.m === "audio.balance_files" ? [{ key: "a", label: "a.wav" }, { key: "b", label: "b.wav" }] : true;
    return { ok: true, json: async () => ({ ok: true, r }) }; };
  window.EventSource = class { constructor() { window.es = this; } addEventListener() {} close() {} };
  const link = document.createElement("link"); link.rel = "stylesheet"; link.href = "/css/tabs/audio.css"; document.head.append(link);
  const { html, render } = await import("/js/vendor/preact-htm.js");
  const { BalanceModal } = await import("/js/tabs/audio.js");
  const { connect } = await import("/js/core/store.js");
  connect();
  const data = { modes: [{ m: 1, label: "Mode 1", files: 2 }, { m: 2, label: "Mode 2", files: 1 }], shown: 3, type: "All types", voice: "", search: "" };
  const box = document.createElement("div"); document.body.append(box);
  render(html`<${BalanceModal} data=${data} s=${{}} onClose=${() => {}} onReload=${() => {}} />`, box);
  let n = 0;
  window.tell = async (t, e) => { es.onmessage({ lastEventId: String(++n), data: JSON.stringify({ t, ...e }) }); await wait(60); };
  window.wait = (ms) => new Promise((r) => setTimeout(r, ms));
  window.sent = (m) => calls.filter((c) => c.m === "audio." + m);
  await wait(100);
}
"""


@pytest.fixture
def window(browser, site):  # noqa: F811
    page = browser.new_page(viewport={"width": 1300, "height": 1000})
    page.goto(site + "/blank")
    page.evaluate(WINDOW)
    yield page
    page.close()


def _menu(page, pick):
    page.get_by_role("button", name="Set ideal balancing point").click()
    page.get_by_text(pick).click()
    page.wait_for_timeout(150)


FILES = [{"key": "a", "label": "a.wav"}, {"key": "b", "label": "b.wav"}]


def test_the_window_drops_what_an_older_selection_still_measures(window):
    page = window
    _menu(page, "Automatic: PAD picks the file")
    run = page.evaluate("sent('balance_ideal')[0].a[1]")
    page.evaluate("([r, f]) => tell('balance_bars', { run: r, files: f })", [run, FILES])
    page.evaluate("(r) => tell('balance_bar', { run: r, bars: { a: { est: -12, state: 'ok' } } })", run)
    assert page.locator(".lb-col").count() == 2 and page.locator(".lb-col b").count() == 1
    page.get_by_text("Mode 2 · 1 file").click()                 # another selection while that one is measured
    page.wait_for_timeout(80)
    assert page.locator(".lb").count() == 0
    page.evaluate("(r) => tell('balance_bar', { run: r, bars: { b: { est: -12, state: 'ok' } } })", run)
    page.evaluate("(r) => tell('balance_ideal', { run: r, key: 'a', label: 'a.wav', why: 'x', est: -12 })", run)
    assert page.locator(".lb").count() == 0 and page.get_by_text("Not set yet").count() == 1


def test_picking_by_hand_measures_once_and_apply_and_undo_move_the_bars(window):
    page = window
    _menu(page, "Manual: I pick the file")
    run = page.evaluate("sent('balance_measure')[0].a[1]")
    was = {"a": _b(-12), "b": _b(-32)}
    page.evaluate("([r, f]) => tell('balance_bars', { run: r, files: f })", [run, FILES])
    page.evaluate("([r, b]) => tell('balance_bar', { run: r, bars: b })", [run, was])
    page.locator(".modal select").select_option("a")
    page.wait_for_timeout(80)
    assert page.get_by_text("plays at -12.0 LUFS").count() == 1 and page.locator(".lb-line").count() == 1
    page.get_by_role("button", name="Auto balance loudness").click()
    page.wait_for_timeout(80)
    assert page.evaluate("sent('balance_apply')[0].a") == [[1, 2], "a", run]
    now = {"a": _b(-12), "b": _b(-20, "short")}
    page.evaluate("([r, w, n]) => tell('balance_applied', { run: r, text: 'Balanced', changed: 1, undo: true, was: w, bars: n })",
                  [run, was, now])
    assert page.locator(".lb-col.short").count() == 1
    page.get_by_role("button", name="Undo balancing").click()
    page.wait_for_timeout(120)
    assert page.locator(".lb-col.short").count() == 0 and page.locator(".lb-line").count() == 1
    assert page.locator(".lb-col").nth(1).get_attribute("style").startswith("--h: 20%") or \
        "--h:20%" in page.locator(".lb-col").nth(1).get_attribute("style")
    _menu(page, "Manual: I pick the file")                       # the bars are there: nothing to measure again
    assert page.evaluate("sent('balance_measure').length") == 1 and page.locator(".lb-col b").count() == 2


def test_the_bars_stay_put_while_the_text_under_them_grows(window):
    page = window
    _menu(page, "Automatic: PAD picks the file")
    run = page.evaluate("sent('balance_ideal')[0].a[1]")
    page.evaluate("([r, f]) => tell('balance_bars', { run: r, files: f })", [run, FILES])
    top = page.locator(".lb").bounding_box()["y"]
    bars = {"a": _b(-12), "b": _b(-32)}
    page.evaluate("([r, b]) => tell('balance_bar', { run: r, bars: b })", [run, bars])
    page.evaluate("(r) => tell('balance_ideal', { run: r, key: 'a', label: 'a.wav', why: 'Because. '.repeat(40), est: -12 })", run)
    page.evaluate("([r, b]) => tell('balance_applied', { run: r, text: 'Balanced. '.repeat(30), undo: true, was: b, bars: b })", [run, bars])
    assert page.locator(".lb").bounding_box()["y"] == pytest.approx(top, abs=.5)
