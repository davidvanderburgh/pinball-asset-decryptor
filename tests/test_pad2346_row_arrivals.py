"""PAD-2346: a file the running Extract has just written sweeps its row once, its details fill in, and the tab counts it.

js/core/arrivals.js and the Table of js/core/ui.js in a real browser with a 2,560-row list, then the count the Audio and
Video tabs send.  What must hold: one sweep per file and only for rows in view, the reader's place is kept when rows come
in above it, and nothing moves for a computer set to less motion.
"""

import os
import threading
import time

import pytest

from pinball_decryptor.webui.tabs.audio import AudioTab
from tests import test_pad2299_row_slide as slide
from tests.test_pad2280_live_tabs import A, B, C, Run, _wav, live  # noqa: F401
from tests.test_webui_audio import _wait
from tests.webui_harness import web_app

browser, files, bare = slide.browser, slide.files, slide.bare       # its fixtures, on this file's page

PAGE = """<!doctype html><link rel="stylesheet" href="/static/css/app.css"><body>
<div id="app" style="height:400px;display:flex;flex-direction:column"></div>
<script type="module">
import { html, render, Table } from "/static/js/core/ui.js";
const cols = [{ key: "k", label: "Name", width: "200px", render: (r) => html`<span class="nm">${r.k}</span>` },
              { key: "len", label: "Length", width: "80px" }, { key: "fmt", label: "Format" }];
const root = document.getElementById("app");
const isWaiting = (r) => !!r.w;
window.mk = (k, w) => ({ k, w, len: "0:02", fmt: w ? "Waiting…" : "WAV" });
window.show = (rows) => { window.now = rows; render(html`<${Table} columns=${cols} rows=${rows} rowKey=${(r) => r.k}
  waiting=${isWaiting} landing=${window.landing} rowClass=${(r) => (r.w ? "row-waiting" : "")} style="flex:1 1 auto" />`, root); };
window.land = (...ids) => show(now.map((r) => (ids.includes(r.k) ? mk(r.k, false) : r)));
window.box = () => document.querySelector(".tbl .scroller");
window.wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
window.scroll = async (y) => { box().scrollTop = y; await wait(80); };
window.row = (k) => [...document.querySelectorAll(".tbl .tr:not(.th)")].find((e) => !e.closest(".row-ghosts") && e.querySelector(".nm").textContent === k);
window.yOf = (k) => row(k) && Math.round(row(k).getBoundingClientRect().top);
window.running = () => document.getAnimations().filter((a) => a.effect.getComputedTiming().duration > 1).length;
window.touch = () => window.dispatchEvent(new Event("pointerdown"));
window.sweeps = [];
document.addEventListener("animationstart", (e) => { if (e.animationName === "row-land") sweeps.push(e.target.querySelector(".nm").textContent); });
show(Array.from({ length: 2560 }, (_, i) => mk("r" + i, true)));
await wait(100);
window.ready_ = true;
</script>"""


@pytest.fixture(autouse=True)
def _page(monkeypatch):
    monkeypatch.setattr(slide, "PAGE", PAGE)


def test_a_landing_sweeps_its_row_once_and_fills_in_what_changed(bare):
    got = bare().evaluate("""async () => {
      land("r3"); await wait(60);
      const filled = [...row("r3").querySelectorAll(".fills")].map((e) => e.textContent), on = row("r3").classList.contains("row-landed");
      land("r5"); show([...now]);                      // redrawn on the way: r3 goes on, it does not start again
      await wait(1300);
      show([...now]); await wait(100);
      return [on, filled, sweeps, running(), document.querySelectorAll(".row-landed, .fills").length]; }""")
    assert got == [True, ["WAV"], ["r3", "r5"], 0, 0]       # the length was known before: it does not blink


def test_several_at_once_run_down_the_list(bare):
    got = bare().evaluate("""async () => { land("r1", "r2", "r4"); await wait(20);
      return ["r1", "r2", "r4"].map((k) => row(k).style.getPropertyValue("--land")); }""")
    assert got == ["0ms", "25ms", "50ms"]


def test_a_row_out_of_view_never_sweeps_and_a_seen_one_does_not_sweep_again(bare):
    got = bare().evaluate("""async () => {
      land("r2", "r15", "r900"); await wait(1200);         // r15: drawn, but below the edge
      await scroll(900 * 34); await scroll(0); await scroll(400); await wait(200);
      return [sweeps, row("r15").classList.contains("row-waiting")]; }""")
    assert got == [["r2"], False]


def test_rows_that_come_in_above_leave_the_reader_where_they_are(bare):
    got = bare().evaluate("""async () => {
      await scroll(1000 * 34 + 10);
      const was = yOf("r1003");
      show([...Array.from({ length: 40 }, (_, i) => mk("song" + i, false)), ...now]); await wait(100);
      const songs = yOf("r1003");
      touch(); show([mk("song x", false), ...now]); await wait(500);          // while they click about
      const clicked = yOf("r1003");
      show(now.filter((r) => r.k !== "r500")); await wait(1700);
      show(now.filter((r) => r.k !== "r1000" && r.k !== "r7")); await wait(100);   // the top row itself went
      return [was, songs, clicked, yOf("r1003"), document.querySelectorAll(".row-ghosts").length]; }""")
    was, songs, clicked, gone, ghosts = got
    assert was == songs == clicked and ghosts == 0
    assert was - gone in (0, 34)


def test_at_the_top_new_rows_just_show(bare):
    assert bare().evaluate("""async () => { show([mk("song", false), ...now]); await wait(80);
      return [box().scrollTop, !!row("song")]; }""") == [0, True]


def test_a_sort_by_hand_does_as_it_did(bare):
    assert bare().evaluate("""async () => { await scroll(3400); touch(); show([...now].reverse()); await wait(500);
      return [box().scrollTop, !!row("r" + (2559 - 103))]; }""") == [3400, True]


@pytest.mark.parametrize("kw", [{"motion": "reduce"}, {"query": "?settle"}])
def test_with_less_motion_the_details_are_just_there(bare, kw):
    got = bare(**kw).evaluate("""async () => { land("r1", "r2", "r3"); await wait(30);
      return [running(), sweeps, document.querySelectorAll(".row-landed").length,
              row("r1").textContent.includes("WAV"), getComputedStyle(row("r1").children[2]).opacity]; }""")
    if "motion" in kw:
        assert got == [0, [], 0, True, "1"]
    else:
        assert got[1:4] == [[], 0, True]


def test_a_replacement_set_as_the_file_lands_sweeps_once(bare):
    got = bare().evaluate("""async () => { landing = { list: { current: null }, row: "r2" }; land("r2"); await wait(60);
      return [sweeps, getComputedStyle(row("r2"), "::after").animationName]; }""")
    assert got == [[], "row-sweep"]


@pytest.mark.parametrize("tab,rels", [("audio", (A, B, C)), ("video", tuple("video/clip %d.mov" % i for i in range(3)))])
def test_the_tab_counts_the_files_as_they_land(tmp_path, tab, rels):
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        run = Run(w, str(tmp_path / "proj"))
        w.call("ui.select_tab", tab)
        run.feed.expect(tab, [(r, 2.0, 0) for r in rels])
        said = lambda: w.state(tab).get("arrived")
        assert _wait(w, lambda: said() == "0 of 3 extracted"), w.state(tab)
        for n, rel in enumerate(rels, 1):
            run.land(rel)
            assert _wait(w, lambda: said() == "%d of 3 extracted" % n), said()
        run.end()
        assert _wait(w, lambda: said() == "")


def test_rows_fill_in_as_their_files_are_read_and_the_count_follows(live, monkeypatch):  # noqa: F811
    """Hundreds of clips can land at once: the first ones do not wait for the last to be read."""
    w, run = live
    go, real = threading.Event(), AudioTab._live_info

    def slow(self, path):
        if path.endswith(os.path.basename(C)):
            go.wait(20)
        time.sleep(.25)
        return real(self, path)
    monkeypatch.setattr(AudioTab, "_live_info", slow)
    for rel in (A, B, C):
        _wav(os.path.join(run.folder, *rel.split("/")), seconds=.3)
        run.feed.landed(rel, final=True)
    run.feed.settle()
    try:
        assert _wait(w, lambda: w.state("audio")["arrived"] == "2 of 3 extracted"), w.state("audio")["arrived"]
        assert [bool(r.get("w")) for r in sorted(w.state("audio")["rows"], key=lambda r: (A, B, C).index(r["k"]))] == [
            False, False, True]
    finally:
        go.set()
    assert _wait(w, lambda: w.state("audio")["arrived"] == "3 of 3 extracted")


def test_a_file_that_failed_is_no_longer_counted_and_a_stopped_run_counts_nothing(live):  # noqa: F811
    w, run = live
    run.land(A)
    run.feed.failed(B)
    run.feed.settle()
    assert _wait(w, lambda: w.state("audio")["arrived"] == "1 of 2 extracted"), w.state("audio")["arrived"]
    run.end(False)
    assert _wait(w, lambda: w.state("audio")["arrived"] == "")


def test_another_project_folder_shows_no_count(live, tmp_path):  # noqa: F811
    w, run = live
    other = tmp_path / "other"
    os.makedirs(str(other))
    w.run(lambda: w.window.write_assets_var.set(str(other)))
    run.land(A)
    assert _wait(w, lambda: w.state("audio")["arrived"] == "")
