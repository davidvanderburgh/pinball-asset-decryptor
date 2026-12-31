"""PAD-2722: the Sound and video log as a ticker - the newest row slides in at the top, a playing row's bar runs for its
length from where the sound has got to, a playing clip's picture plays, a replaced file is marked, a list scrolled down
holds still, and with less motion asked for it is the plain table."""

import importlib.util
import json
import os
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_pad2299_row_slide import browser, files  # noqa: E402,F401  (a browser, and the page's files served)

from pinball_decryptor.plugins.stern import emulator_log as EL  # noqa: E402


def _tool(name):
    spec = importlib.util.spec_from_file_location(name + "_2722", os.path.join(ROOT, "tools", "spike2_emu", name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write(path, *events):
    with open(path, "a", encoding="utf-8") as f:
        for ev in events:
            f.write(json.dumps(ev) + "\n")


@pytest.fixture
def log(tmp_path):
    return EL.Log(str(tmp_path), 0, "")


def _sounds(tmp_path, *events):
    _write(EL.sounds_file(str(tmp_path), 0), *events)


def _clips(tmp_path, *events):
    _write(EL.clips_file(str(tmp_path), 0), *events)


# ---- when a row started ------------------------------------------------------------------------------------------
def test_a_batch_read_at_once_keeps_the_games_own_spacing(tmp_path, log):
    _sounds(tmp_path, *[{"request": n, "n": 0, "ms": ms, "boot": "b", "t": 1000.0}
                        for n, ms in ((1, 5000), (2, 5100), (3, 5240))])
    log.poll(now=1000.0)
    assert [round(r["t"], 3) for r in log.rows] == [999.76, 999.86, 1000.0]
    # the promptest look so far says how the clocks lie: a later, slower one is put right by it
    _sounds(tmp_path, {"request": 4, "n": 0, "ms": 6240, "boot": "b", "t": 1001.2})
    log.poll(now=1001.2)
    assert log.rows[-1]["t"] == pytest.approx(1001.0)


def test_a_log_read_late_from_its_first_line_still_has_the_right_spacing(tmp_path, log):
    _sounds(tmp_path, {"request": 1, "n": 0, "ms": 1000, "boot": "b", "t": 2000.0},
            {"request": 2, "n": 0, "ms": 61000, "boot": "b", "t": 2000.0})
    log.poll(now=2000.0)
    assert [r["t"] for r in log.rows] == [1940.0, 2000.0]


def test_a_clock_that_stood_still_or_went_back_starts_the_count_again(tmp_path, log):
    ev = {"n": 0, "boot": "b"}
    _sounds(tmp_path, {**ev, "request": 1, "ms": 5000, "t": 1000.0})
    log.poll(now=1000.0)
    _sounds(tmp_path, {**ev, "request": 2, "ms": 5500, "t": 1030.0})       # 30 s on the wall, half a second in the game
    log.poll(now=1030.0)
    assert log.rows[-1]["t"] == 1030.0


def test_a_clip_starts_when_the_video_host_served_it_and_old_records_keep_their_time(tmp_path, log):
    _clips(tmp_path, {"path": "a", "s": 10.0, "dur": 4, "ch": 1, "t": 500.0},
           {"path": "b", "s": 12.0, "dur": 4, "ch": 2, "t": 502.2}, {"path": "old", "t": 503.0})
    log.poll(now=503.0)
    assert [(r["name"], round(r["t"], 2), r["ch"]) for r in log.rows] == [("a", 500.0, 1), ("b", 502.0, 2), ("old", 503.0, None)]


def test_a_restarted_game_ends_what_the_boot_before_it_played(tmp_path, log):
    _sounds(tmp_path, {"request": 1, "n": 0, "ms": 9000, "boot": "a", "t": 100.0}, {"paused": True, "t": 101.0})
    log.poll(now=101.0)
    assert log.page()["since"] == 0 and log.page()["pauses"] == [[101.0, None]]
    _sounds(tmp_path, {"log": "on", "ms": 900, "boot": "b", "t": 140.0})
    log.poll(now=140.0)
    assert log.page()["since"] == 140.0 and log.page()["pauses"] == [[101.0, 140.0]]


def test_pauses_reach_the_page_and_are_no_rows(tmp_path, log):
    seen = EL.sounds_file(str(tmp_path), 0)
    w = _tool("soundwatch").SoundWatch(str(tmp_path / "mode.log"), seen)
    for on in (False, True, True, False, False):
        w.pause(on)
    assert [json.loads(ln)["paused"] for ln in open(seen, encoding="utf-8")] == [True, False]
    log.poll()
    page = log.page()
    assert page["rows"] == [] and len(page["pauses"]) == 1 and page["pauses"][0][1] >= page["pauses"][0][0]
    assert abs(page["now"] - time.time()) < 5
    log.reset()
    assert log.page()["pauses"] == []


def test_the_playfield_window_records_the_pause_it_sees():
    src = open(os.path.join(ROOT, "tools", "spike2_emu", "playfield.py"), encoding="utf-8").read()
    assert "self.sounds.pause(self.run.paused)" in src


def test_the_clip_watch_writes_the_hosts_seconds_and_the_channel(tmp_path):
    p, seen = tmp_path / "padvid.log", tmp_path / "seen.jsonl"
    p.write_text("".join("[padvid %7.2f] ch3 serving 1360x768 60 frames /g/scene.assets/a.mp4 (30 fps)\n" % s
                         for s in (12.5, 14.5)), encoding="utf-8")
    cw = _tool("clipwatch").ClipWatch(str(p), seen_path=str(seen), names={})
    cw.poll(1.0)
    evs = [json.loads(ln) for ln in open(seen, encoding="utf-8")]
    assert [(e["s"], e["ch"], e["dur"], e.get("loop", False)) for e in evs] == [(12.5, 3, 2.0, False), (14.5, 3, 2.0, True)]


# ---- the user's own files ----------------------------------------------------------------------------------------
@pytest.fixture
def project(tmp_path):
    from pinball_decryptor.core.checksums import generate_checksums
    p = tmp_path / "project"
    for rel in ("audio/idx0001.wav", "audio/idx0002.wav", "video/a.mp4", "video/b.mp4", "images/x.png"):
        (p / rel).parent.mkdir(parents=True, exist_ok=True)
        (p / rel).write_bytes(rel.encode())
    generate_checksums(str(p))
    for rel in ("audio/idx0002.wav", "video/b.mp4", "images/x.png"):
        (p / rel).write_bytes(b"mine")
    (p / "audio" / "idx0003.wav").write_bytes(b"not one of the card's")
    return str(p)


def test_replaced_is_what_differs_from_the_card_less_what_the_run_leaves_out(project):
    assert EL.replaced_rels(project) == {"audio/idx0002.wav", "video/b.mp4"}
    assert EL.replaced_rels(project, ["sounds"]) == {"video/b.mp4"}
    assert EL.replaced_rels(project, ["videos", "sounds"]) == set()


def test_rows_of_replaced_files_are_marked_also_after_an_app_restart_until_the_next_start(tmp_path):
    d = str(tmp_path)
    EL.write_replaced(d, 0, {"video/b.mp4"})
    _clips(tmp_path, {"path": "a", "rel": "video/a.mp4", "t": 1.0}, {"path": "b", "rel": "video/b.mp4", "t": 2.0})
    lg = EL.Log(d, 0, "")
    lg.poll(now=5.0)
    assert [bool(r.get("replaced")) for r in lg.rows] == [False, True]
    assert "your version" in lg.rows[1]["tip"][-1]
    EL.clear_sounds(d, 0)
    assert EL.read_replaced(d, 0) == set()


def test_a_request_that_did_not_sound_is_never_marked(tmp_path, log):
    log.replaced = {"audio/idx0002.wav"}
    log.pending = [{"t": 1.0, "kind": "sound", "rel": "audio/idx0002.wav", "what": "#1", "tip": ["x"], "hold": True, "played": None}]
    log.poll(now=9.0)
    assert log.rows[0]["unplayed"] and "replaced" not in log.rows[0]


def test_songs_are_the_listed_ones_and_the_long_parts_that_follow_them(tmp_path):
    from pinball_decryptor.plugins.stern import dj_mixer
    proj = tmp_path / "p"
    proj.mkdir()
    (proj / dj_mixer.SONGS_TSV).write_text("request\tidx\tname\n67\t996\tSong\n", encoding="utf-8")
    log = EL.Log(str(tmp_path), 0, str(proj))
    assert log.names.songs == {996}
    row = lambda **k: log._is_song(dict({"idxs": [5], "secs": 3.0}, **k))               # noqa: E731
    assert row(idxs=[996]) and row(part=True, secs=124.8)
    assert not row() and not row(secs=95.0) and not row(part=True) and not row(idxs=[996], unplayed=True)


def test_a_run_with_your_edits_notes_them_and_a_later_starts_are_not_mixed_in(tmp_path, monkeypatch, project):
    from pinball_decryptor.webui.emulate_log import EmulateLogMixin
    import threading

    class Tab(EmulateLogMixin):
        def __init__(self):
            self._elog, self._elog_lock = None, threading.Lock()

        def _elog_dir_slot(self):
            return str(tmp_path), 0
    tab = Tab()
    tab._elog_new_run(project)
    tab._elog_replaced(project).join(30)
    assert tab._elog.replaced == EL.read_replaced(str(tmp_path), 0) == {"audio/idx0002.wav", "video/b.mp4"}
    real = EL.replaced_rels
    monkeypatch.setattr(EL, "replaced_rels", lambda *a: (tab._elog_new_run(project), real(*a))[1])
    tab._elog_replaced(project).join(30)                       # Start was pressed again while it looked
    assert tab._elog.replaced == EL.read_replaced(str(tmp_path), 0) == set()


# ---- the window --------------------------------------------------------------------------------------------------
INIT = r"""
window.feed = { rows: [], pauses: [], since: 0, running: true, replaced: [] };
window.asked = [];
const real = window.fetch;
window.fetch = async (url, opt) => {
  const u = String(url);
  const send = (x) => new Response(JSON.stringify(x), { status: 200, headers: { "Content-Type": "application/json" } });
  if (u.startsWith("/api/state")) return send({ state: { shell: { theme: "dark" } }, seq: 0, log: [] });
  if (u.startsWith("/api")) {
    const { m, a } = JSON.parse(opt.body);
    if (m !== "emulate.log_rows") return send({ ok: true, r: true });
    const f = window.feed;
    return send({ ok: true, r: { first: 0, rows: f.rows.filter((r) => r.i > a[0]), status: "on", why: "", counts: {}, project: "p",
      root: "C:/p", running: f.running, now: Date.now() / 1000, since: f.since, pauses: f.pauses } });
  }
  return real(url, opt);
};
window.EventSource = class { close() {} addEventListener() {} };
const pic = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, "src");
Object.defineProperty(HTMLImageElement.prototype, "src", { get() { return pic.get.call(this); }, set(v) {
  const u = String(v);
  if (u.includes("/clip?")) {
    asked.push(u);
    const c = document.createElement("canvas"), n = u.includes("strip=1") ? 24 : 1;
    c.width = 90 * n; c.height = 50;
    pic.set.call(this, c.toDataURL());
  } else pic.set.call(this, v); } });
window.add = (r) => feed.rows.push({ i: feed.rows.length, at: "12:00:00", kind: "sound", name: "row " + feed.rows.length, what: "#1", rel: "audio/a.wav",
  len: "", tip: ["x"], secs: 30, t: Date.now() / 1000, ...r });
window.wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
window.box = () => document.querySelector(".tbl .scroller");
window.trs = () => [...document.querySelectorAll(".tbl .tr:not(.th)")].filter((e) => !e.closest(".row-ghosts"))
  .sort((a, b) => a.offsetTop - b.offsetTop);
window.names = () => trs().map((e) => e.querySelector(".elog-name").textContent);
window.shown = async (n) => { for (let k = 0; k < 100 && !names().some((x) => x.endsWith(n)); k++) await wait(20); };
window.bar = (n) => { const e = trs().find((x) => x.querySelector(".elog-name").textContent.endsWith(n)); const b = e && e.querySelector(".elog-bar-run");
  return b && b.getBoundingClientRect().width / e.getBoundingClientRect().width; };
window.slides = () => document.getAnimations().filter((a) => a.effect.target.classList && a.effect.target.classList.contains("tr")).length;
"""


@pytest.fixture
def page(browser, files):                                          # noqa: F811
    made = []

    def make(motion="no-preference", query="?motion=1", before=""):
        ctx = browser.new_context(reduced_motion=motion, viewport={"width": 900, "height": 480})
        p = ctx.new_page()
        p.errors = []
        p.on("pageerror", lambda e: p.errors.append(str(e)))
        p.add_init_script(INIT + before)
        p.goto(files + "static/js/tabs/emulate_log.html" + query)
        p.wait_for_selector(".elog", timeout=15000)
        made.append(p)
        return p
    yield make
    for p in made:
        assert not p.errors
        p.context.close()


def test_new_rows_slide_in_at_the_top(page):
    p = page(before="for (let k = 0; k < 40; k++) add({ secs: null });")
    p.evaluate("async () => { await shown('row 39'); await wait(400); }")
    out = p.evaluate("""async () => {
      add({ name: "A" }); add({ name: "B" });
      await shown("B");
      const first = trs()[0].getBoundingClientRect().top, moving = slides();
      await wait(500);
      return { moving, started: first < trs()[0].getBoundingClientRect().top, left: slides(), names: names().slice(0, 3), top: box().scrollTop };
    }""")
    assert out["moving"] > 5 and out["started"] and out["left"] == 0
    assert out["names"] == ["B", "A", "row 39"] and out["top"] == 0


def test_scrolled_down_the_rows_hold_still_and_a_button_goes_back(page):
    p = page(before="for (let k = 0; k < 60; k++) add({ secs: null });")
    out = p.evaluate("""async () => {
      await shown("row 59");
      box().scrollTop = 330; await wait(100);
      const at = () => { const y = box().getBoundingClientRect().top + 60;
        const e = trs().find((x) => x.getBoundingClientRect().bottom > y); return [e.querySelector(".elog-name").textContent, Math.round(e.getBoundingClientRect().top)]; };
      const was = at();
      for (let k = 0; k < 3; k++) { add({ name: "N" + k }); await wait(350); }
      const now = at(), words = document.querySelector(".elog-new").textContent, moved = slides();
      const box_ = [...document.querySelectorAll(".elog-bar .chk")].find((x) => x.textContent.includes("Follow")).querySelector("input");
      const ticked = box_.checked;
      document.querySelector(".elog-new button").click(); await wait(300);
      return { was, now, words, moved, ticked, top: box().scrollTop, first: names()[0], again: box_.checked, gone: !document.querySelector(".elog-new") };
    }""")
    assert out["was"] == out["now"] and out["moved"] == 0
    assert out["words"].strip() == "3 new" and out["ticked"] is False
    assert out["top"] == 0 and out["first"] == "N2" and out["again"] and out["gone"]


def test_a_picked_row_at_the_top_stays_put(page):
    p = page(before="for (let k = 0; k < 40; k++) add({ secs: null });")
    out = p.evaluate("""async () => {
      await shown("row 39");
      trs()[0].click(); await wait(100);
      const y = () => Math.round(trs().find((e) => e.classList.contains("sel")).getBoundingClientRect().top), was = y();
      add({ name: "N" }); await wait(900);
      return [was, y(), document.querySelector(".elog-new").textContent.trim()];
    }""")
    assert out[0] == out[1] and out[2] == "1 new"


def test_a_bar_is_where_the_sound_has_got_to_and_goes_when_it_is_over(page):
    p = page(before="add({ name: 'long', secs: 10, t: Date.now() / 1000 - 4 }); add({ name: 'none', secs: null }); add({ name: 'over', secs: 2, t: Date.now() / 1000 - 3 });"
                    "add({ name: 'silent', unplayed: true }); add({ name: 'short', secs: 1.2 });")
    out = p.evaluate("""async () => {
      await shown("short"); await wait(200);
      const t = feed.rows[0].t, got = [], want = [];
      for (let k = 0; k < 4; k++) { got.push(bar("long")); want.push((Date.now() / 1000 - t) / 10); await wait(150); }
      const none = [bar("none"), bar("over"), bar("silent")], short = bar("short");
      await wait(900);
      return { got, want, none, short, later: bar("short"), left: document.querySelectorAll(".elog-now").length };
    }""")
    assert all(abs(a - b) < 0.01 for a, b in zip(out["got"], out["want"])), out
    assert out["none"] == [None, None, None] and 0 < out["short"] < 1
    assert out["later"] is None and out["left"] == 1


def test_a_paused_game_stops_the_bars_and_they_go_on_from_there(page):
    p = page(before="add({ name: 'song', secs: 10, t: Date.now() / 1000 - 2 });")
    out = p.evaluate("""async () => {
      await shown("song"); await wait(100);
      const from = Date.now() / 1000;
      feed.pauses = [[from, null]]; await wait(500);
      const a = bar("song"); await wait(500);
      const b = bar("song"), to = Date.now() / 1000;
      feed.pauses = [[from, to]]; await wait(600);
      return { a, b, stop: (from - feed.rows[0].t) / 10, c: bar("song"), want: (Date.now() / 1000 - feed.rows[0].t - (to - from)) / 10 };
    }""")
    assert out["a"] == pytest.approx(out["b"], abs=0.001) and out["a"] == pytest.approx(out["stop"], abs=0.005)
    assert out["c"] == pytest.approx(out["want"], abs=0.01) and out["c"] > out["b"] + 0.03


def test_nothing_plays_once_the_run_is_over_or_the_game_was_restarted(page):
    p = page(before="add({ name: 'song', secs: 60 });")
    out = p.evaluate("""async () => {
      await shown("song"); await wait(100);
      const a = !!bar("song");
      feed.since = Date.now() / 1000; await wait(500);
      const b = !!bar("song"); feed.since = 0; await wait(500);
      const c = !!bar("song"); feed.running = false; await wait(500);
      return [a, b, c, !!bar("song")];
    }""")
    assert out == [True, False, True, False]


def test_a_song_is_over_when_the_next_song_starts_and_effects_do_not_end_it(page):
    p = page(before="add({ name: 'one', secs: 60, song: true });")
    out = p.evaluate("""async () => {
      await shown("one"); add({ name: "hit", secs: 9 }); await shown("hit"); await wait(100);
      const a = !!bar("one");
      add({ name: "two", secs: 60, song: true }); await shown("two"); await wait(100);
      return [a, !!bar("one"), !!bar("two"), !!bar("hit")];
    }""")
    assert out == [True, False, True, True]


def test_a_playing_clips_picture_plays_until_its_channel_is_given_away(page):
    p = page(before="const v = { kind: 'video', rel: 'video/a.mp4' }; add({ ...v, name: 'loop', secs: 1, loop: true, ch: 1, t: Date.now() / 1000 - 5 });"
                    "add({ ...v, name: 'other', rel: 'video/b.mp4', secs: 8, ch: 2 }); add({ ...v, name: 'gone', rel: '', secs: 8, ch: 3 });")
    out = p.evaluate("""async () => {
      await shown("gone"); await wait(500);
      const row = (n) => trs().find((e) => e.querySelector(".elog-name").textContent === n);
      const sheet = (n) => row(n).querySelector(".elog-cell img");
      const x = () => new DOMMatrix(getComputedStyle(sheet("loop")).transform).m41, seen = new Set();
      for (let k = 0; k < 12; k++) { seen.add(Math.round(x() / 45)); await wait(60); }
      const both = [!!sheet("loop"), !!sheet("other"), row("gone").textContent.includes("Clip")];
      add({ kind: "video", rel: "video/c.mp4", name: "next", secs: 8, ch: 1 }); await shown("next"); await wait(300);
      return { both, seen: seen.size, after: [!!sheet("loop"), !!row("loop").querySelector(".elog-still"), !!sheet("other"), !!bar("loop")],
        sheets: asked.filter((u) => u.includes("strip=1")).length };
    }""")
    assert out["both"] == [True, True, True] and out["seen"] > 5
    assert out["after"] == [False, True, True, False]
    assert 3 <= out["sheets"] <= 6                                   # one a playing clip, twice each: asked for, then drawn


def test_a_burst_of_clips_asks_for_two_pictures_at_a_time(page):
    p = page(before="""window.most = 0; let open = 0; const wasImage = window.Image;
      window.Image = function () { const im = new wasImage(); open += 1; most = Math.max(most, open);
        im.addEventListener("load", () => { open -= 1; }); return im; };
      for (let k = 0; k < 30; k++) add({ kind: "video", rel: "video/" + k + ".mp4", secs: 5, ch: k });""")
    assert p.evaluate("async () => { await shown('row 29'); await wait(900); return [most, asked.length > 20]; }") == [2, True]


@pytest.mark.parametrize("motion,query", [("reduce", "?motion=1"), ("no-preference", "")])
def test_with_less_motion_it_is_the_plain_table(page, motion, query):
    p = page(motion, query, before="for (let k = 0; k < 40; k++) add({}); add({ kind: 'video', rel: 'video/a.mp4', replaced: true, secs: 9, name: 'clip' });")
    out = p.evaluate("""async () => {
      await shown("clip");
      add({ name: "A", replaced: true }); await shown("A");
      const moving = document.getAnimations().filter((a) => !(a instanceof CSSTransition)).length;
      return { moving, bars: document.querySelectorAll(".elog-bar-run, .elog-pic, .elog-now").length, names: names().slice(0, 3),
        marks: trs().slice(0, 3).map((e) => e.textContent.includes("Yours")), kinds: trs().slice(0, 2).map((e) => e.querySelector(".chip").textContent), asked: asked.length };
    }""")
    assert out == {"moving": 0, "bars": 0, "names": ["A", "clip", "row 39"], "marks": [True, True, False], "kinds": ["Sound", "Clip"], "asked": 0}
