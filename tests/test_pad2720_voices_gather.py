"""PAD-2720 Voices as a picture while Find voices listens (core.voice_groups.Live, webui/voices.py, tabs/voices_gather.js).
The picture may never change what the project keeps, end a run or slow it down.  The page's part runs in a real browser."""

import json
import os
import random

import pytest

from pinball_decryptor.core import voice_groups
from pinball_decryptor.core.voice_groups import Live, Voices
from tests.test_pad2299_row_slide import browser, files  # noqa: F401 - fixtures
from tests.test_pad2335_voices import NAMES, _find, _keys, _print, ears  # noqa: F401 - fixture
from tests.test_webui_audio import _open, _project, _svc, _wait
from tests.webui_harness import web_app


class _Clock:
    now = 0.0

    def __call__(self):
        return self.now


def _crowd(sizes, seed=1):
    who = [w for w, n in sizes.items() for _ in range(n)]
    random.Random(seed).shuffle(who)
    return who


def _feed(live, who, every=10, clock=None):
    """Hear one line after the other, looking now and then: [(groups, placed)]."""
    seen = []
    for i, w in enumerate(who):
        live.add("audio/idx%04d" % i, _print(w, i))
        if clock:
            clock.now += 0.01
        if i % every == every - 1:
            live.look()
            seen.append(live.take(8))
    return seen


# --------------------------------------------------------------------------- the picture
def test_the_groups_appear_grow_and_keep_their_number():
    who = _crowd({1: 90, 2: 60, 3: 40, 4: 30})
    live = Live(None, len(who) + 1)
    seen = _feed(live, who)
    assert seen[0] == ([], [])
    final = seen[-1][0]
    assert len(final) == 4 and sum(n for _v, _name, n in final) > 200
    order = [v for v, _name, _n in final]
    for groups, placed in seen:                                             # nobody changes place, chips are on their way there
        assert [v for v, _name, _n in groups] == order[:len(groups)]
        assert len(placed) <= 8
    speaker = {}
    for key, vid in live.at.items():
        assert speaker.setdefault(vid, who[int(key[-4:])]) == who[int(key[-4:])]
    assert any(len({v for _k, v in placed}) >= 3 for _g, placed in seen)    # a batch is spread over the voices


def test_known_voices_and_moved_lines_are_shown_as_they_are(tmp_path):
    v = Voices(str(tmp_path))
    v.regroup(_keys(12), [[0, 1, 2, 3, 4, 5], [6, 7, 8, 9]])
    v.rename(2, "Mayor")
    v.move(["audio/idx0000.wav"], 2)
    before = (dict(v.names), dict(v.lines), set(v.moved))
    live = Live(v, 20)
    for i in range(12):
        live.add("audio/idx%04d" % i, _print(1 if i < 6 else 2, i), False)
    assert live.take(8) == ([], [])                                         # nothing is new so far
    live.add("audio/idx0012", _print(2, 12))
    live._last = 99                                                         # no look at all of them: its centres do
    live.look()
    live._centre()
    live.add("audio/idx0013", _print(2, 13))
    groups, placed = live.take(8)
    assert ("Mayor", 6) in [(name, n) for _v, name, n in groups] and placed == [("audio/idx0013", 2)]
    live._last = 0
    live._keys += ["x%d" % i for i in range(20)]
    assert (v.names, v.lines, v.moved) == before and not os.path.exists(v.path)
    with pytest.raises(RuntimeError):
        live._v.save()


def test_a_look_waits_until_it_is_cheap():
    clock = _Clock()
    live = Live(None, 5000, clock)
    for i in range(700):
        live.add("audio/idx%04d" % i, _print(i % 3, i))
    assert not live.look()                                                  # 0.07 s of work after no time at all
    clock.now = 60.0
    assert live.look() and not live.look()                                  # and not again for the same lines
    done = Live(None, 40)
    for i in range(40):
        done.add("audio/idx%04d" % i, _print(1, i))
    assert not done.look()                                                  # all heard: the real grouping is next


def test_each_final_voice_has_one_mark():
    live = Live(None, 99)
    live.at = {"a": 1, "b": 1, "c": 1, "d": 2, "e": 2, "f": 3}
    assert live.match({"a": 1, "b": 1, "c": 2, "d": 2, "e": 2, "f": 0}) == {1: 1, 2: 2}
    assert voice_groups.spread({1: list("abc"), 2: ["d"]}, 3) == [("a", 1), ("d", 2), ("b", 1)]


# --------------------------------------------------------------------------- the tab
MANY = ["audio/idx%04d - Line %d.wav" % (i, i) for i in range(1, 61)]


@pytest.fixture
def crowd(ears, monkeypatch):  # noqa: F811
    """60 callouts of three speakers, heard one after the other; every progress makes a picture."""
    import time as _t

    class Ear:
        def each(self, paths):
            for i, p in enumerate(paths):
                _t.sleep(0.004)
                n = int(os.path.basename(p)[3:7])
                yield i, _print(n % 3, n)

        def stop(self):
            pass
        close = stop
    from pinball_decryptor.webui import voices
    monkeypatch.setattr(voice_groups, "Listener", lambda log=None: Ear())
    monkeypatch.setattr(voice_groups, "_TOLD", 0.0)
    monkeypatch.setattr(voices, "_LIVE_EVERY", 0.0)
    shown = []
    was = voices.VoicesMixin._vg_show

    def show(self):
        was(self)
        shown.append(self.get("voices"))
    monkeypatch.setattr(voices.VoicesMixin, "_vg_show", show)
    return shown


def _final(folder):
    return json.loads(open(os.path.join(folder, "voices.json"), encoding="utf-8").read())


def test_the_page_is_told_and_the_result_is_the_same(tmp_path, crowd, monkeypatch):
    results = []
    for n, broken in enumerate((False, True)):
        root = tmp_path / str(n)
        root.mkdir()
        folder = _project(root, MANY)
        if broken:
            monkeypatch.setattr(Live, "add", lambda *a: 1 / 0)
        crowd.clear()
        with web_app(root, mfr="stern", era="spike2") as w:
            _open(w, folder)
            w.call("audio.menu_action", "settype_callouts", MANY[0], MANY)
            _find(w)
            assert _wait(w, lambda: os.path.exists(os.path.join(folder, "voices.json")))
            v = w.state("audio")["voices"]
            live = [s["live"] for s in crowd if s["live"]]
            if broken:
                assert live == [] and v["have"]
            else:
                assert len({s["seq"] for s in live}) > 3 and max(len(s["groups"]) for s in live if not s["end"]) == 3
                assert all(rel in _svc(w)._by_rel for s in live for rel, _id in s["placed"])
                assert all(len(s["placed"]) <= 8 for s in live)
                end = v["live"]
                assert end["end"] and sorted(g["n"] for g in end["groups"]) == [20, 20, 20]
                assert {g["name"] for g in end["groups"]} == {"Voice 1", "Voice 2", "Voice 3"}
                before = [g["id"] for g in [s for s in live if not s["end"]][-1]["groups"]]
                assert [g["id"] for g in end["groups"]] == before           # each voice keeps the mark it was found under
        results.append(_final(folder))
    assert results[0] == results[1]


def test_a_picture_that_cannot_end_still_keeps_the_voices(tmp_path, crowd, monkeypatch):
    def broken(self, lines):
        raise RuntimeError("no picture")
    monkeypatch.setattr(Live, "match", broken)
    folder = _project(tmp_path, MANY)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        w.call("audio.menu_action", "settype_callouts", MANY[0], MANY)
        _find(w)
        assert _wait(w, lambda: os.path.exists(os.path.join(folder, "voices.json")))
        v = w.state("audio")["voices"]
        assert v["have"] and not v["busy"] and v["live"] is None


def test_a_stop_takes_the_picture_away(tmp_path, crowd):
    folder = _project(tmp_path, MANY)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        w.call("audio.menu_action", "settype_callouts", MANY[0], MANY)
        w.answers.append("yes")
        w.call("audio.voices_find")
        assert _wait(w, lambda: (w.state("audio")["voices"]["live"] or {}).get("groups"))
        w.call("audio.voices_stop")
        assert _wait(w, lambda: not w.state("audio")["voices"]["busy"])
        assert w.state("audio")["voices"]["live"] is None


def test_a_move_by_hand_says_who_went_where(tmp_path, ears):  # noqa: F811
    folder = _project(tmp_path, NAMES)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        w.call("audio.menu_action", "settype_callouts", NAMES[0], NAMES)
        _find(w)
        assert w.state("audio")["voices"]["moved"] is None
        w.call("audio.menu_action", "voice_to_2", NAMES[0], [NAMES[0], NAMES[1], NAMES[6]])
        m = w.state("audio")["voices"]["moved"]
        assert m["rels"] == [NAMES[0], NAMES[1]]                            # the third was there already
        assert (m["to"]["name"], m["to"]["was"], m["to"]["now"]) == ("Voice 2", 4, 6)
        assert [(f["name"], f["was"], f["now"]) for f in m["from"]] == [("Voice 1", 5, 3)]
        w.call("audio.menu_action", "voice_to_2", NAMES[0], [NAMES[0]])
        assert w.state("audio")["voices"]["moved"]["seq"] == m["seq"]       # nothing went anywhere


# --------------------------------------------------------------------------- the page
PAGE = """async (still) => {
  const { html, render } = await import("/static/js/vendor/preact-htm.js");
  const G = await import("/static/js/tabs/voices_gather.js");
  const rows = Array.from({ length: 200 }, (_, i) => ({ k: `audio/idx${String(i).padStart(4, "0")} - Line ${i}.wav` }));
  document.head.insertAdjacentHTML("beforeend", '<link rel="stylesheet" href="/static/css/app.css"><link rel="stylesheet" href="/static/css/tabs/audio.css">');
  await new Promise((r) => setTimeout(r, 300));
  const at = document.createElement("div"); at.style.width = "600px"; document.body.appendChild(at);
  const wrap = { current: null };
  window.G = G; window.rows = rows;
  window.show = (v, list = rows) => render(html`<div><span class="aud-voices">picker</span><${G.VoiceGather} v=${v} rows=${list} wrapRef=${wrap} rowH=${32} />
    <div ref=${wrap}><div class="scroller" style="height:300px;overflow:auto"><div class="th" style="height:30px"></div>
    <div style="height:6400px"><span class="aud-name">x</span></div></div></div></div>`, at);
  const pic = (seq, n, placed, end = false) => ({ live: { seq, end, placed, groups: [1, 2, 3].map((id) => ({ id, n: n * id, name: end ? "Voice " + id : "" })) } });
  window.pic = pic; window.show({});
}"""


@pytest.fixture
def page(browser, files):  # noqa: F811
    made = []

    def make(motion="no-preference"):
        ctx = browser.new_context(reduced_motion=motion, viewport={"width": 900, "height": 700})
        pg = ctx.new_page()
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        pg.goto(files + "?motion=1")
        pg.evaluate(PAGE)
        made.append((ctx, pg))
        return pg
    yield make
    for ctx, pg in made:
        errors = pg.errors
        ctx.close()
        assert not errors


COUNTS = "[...document.querySelectorAll('.vox-strip .vox-n .roll-t')].map((e) => e.textContent)"


def test_callouts_fly_to_their_marks_and_the_strip_goes(page):
    pg = page()
    pg.evaluate("show(pic(1, 4, [[rows[0].k, 1], [rows[150].k, 2], ['audio/gone.wav', 3]]))")
    pg.wait_for_function("document.querySelectorAll('.vox-chip').length === 2")     # the one not in the list doesn't travel
    assert pg.evaluate("[...document.querySelectorAll('.vox-chip')].map((e) => e.textContent)") == ["Line 0", "Line 150"]
    assert pg.evaluate("document.querySelectorAll('.vox-strip .vox').length") == 3
    pg.wait_for_function("!document.querySelector('.vox-flight')", timeout=5000)
    pg.evaluate("show(pic(2, 5, [], true))")
    pg.wait_for_function(COUNTS + ".join() === '5,10,15'")
    pg.wait_for_function("!document.querySelector('.vox-strip')", timeout=5000)
    pg.evaluate("show({ ...pic(2, 5, [], true), pick: '1' })")                      # told again: it has had its turn
    pg.wait_for_timeout(200)
    assert pg.evaluate("!document.querySelector('.vox-strip')")


def test_a_moved_line_flies_from_the_row_it_had(page):
    pg = page()
    side = "{ id: %d, name: 'Voice %d', was: %d, now: %d }"
    pg.evaluate("show({ moved: { seq: 4, rels: [rows[3].k], from: [%s], to: %s } }, rows.filter((r, i) => i !== 3))"
                % (side % (1, 1, 5, 4), side % (2, 2, 4, 5)))
    pg.wait_for_function("document.querySelectorAll('.vox-panel .vox').length === 2 && document.querySelector('.vox-chip')")
    assert pg.evaluate("document.querySelectorAll('.vox-panel .roll.on').length") == 0     # the old counts just stand there
    pg.wait_for_function("[...document.querySelectorAll('.vox-panel .vox-n .roll-t')].map((e) => e.textContent).join() === '4,5'")
    pg.wait_for_function("!document.querySelector('.vox-panel') && !document.querySelector('.vox-chip')", timeout=5000)


def test_reduced_motion_keeps_the_marks_and_moves_nothing(page):
    pg = page("reduce")
    pg.evaluate("""() => { window.moved = 0; new MutationObserver(() => {
      moved += document.querySelectorAll('.vox-chip, .vox-panel').length; }).observe(document.body, { childList: true, subtree: true }); }""")
    pg.evaluate("show(pic(1, 4, [[rows[0].k, 1]]))")
    pg.wait_for_function(COUNTS + ".join() === '4,8,12'")
    side = "{ id: 1, name: 'A', was: 5, now: 4 }"
    pg.evaluate("show({ ...pic(2, 5, [[rows[1].k, 1]]), moved: { seq: 9, rels: [rows[3].k], from: [%s], to: %s } })" % (side, side))
    pg.wait_for_function(COUNTS + ".join() === '5,10,15'")
    pg.wait_for_timeout(300)
    assert pg.evaluate("moved") == 0


def test_marks_and_places(page):
    pg = page()
    assert pg.evaluate("new Set(Array.from({ length: 200 }, (_, i) => JSON.stringify(G.faceDots(i)))).size") == 200
    fit = pg.evaluate("G.fitMarks(Array.from({ length: 15 }, (_, i) => ({ id: i + 1, n: 1 })), 20)")
    assert len(fit["shown"]) == 11 and fit["rest"] == {"more": 4, "n": 4}
    assert pg.evaluate("G.fitMarks([{ id: 1, n: 1 }], 9).rest") is None
    assert pg.evaluate("[G.rowPlace(2, 32, 0, 320), G.rowPlace(0, 32, 640, 320), G.rowPlace(99, 32, 0, 320)]") == [
        {"y": 64, "seen": True}, {"y": 0, "seen": False}, {"y": 288, "seen": False}]


# --------------------------------------------------------------------------- PAD-2804: every maker, not only Stern
def _makers():
    """Every maker and era the app has, so a new one is in this test the day it is registered."""
    from pinball_decryptor.core import registry
    registry.load_plugins()
    return [(m.key, e) for m in registry.all_manufacturers() for e in ([e[0] for e in getattr(m, "eras", ())] or [None])]


@pytest.mark.parametrize("mfr,era", _makers())
def test_every_maker_with_voices_has_the_picture(tmp_path, crowd, mfr, era):
    with web_app(tmp_path, mfr=mfr, era=era) as w:
        if not voice_groups.offered(_svc(w).mfr):
            assert not w.state("audio")["voices"]["offered"]
            return
        dirs = getattr(_svc(w).mfr, "audio_slot_dirs", None)                    # some makers keep their sounds elsewhere
        home = os.path.basename((dirs and dirs(str(tmp_path / "proj")) or ["audio"])[0])
        names = [n.replace("audio/", (home if home != "proj" else "audio") + "/") for n in MANY]
        folder = _project(tmp_path, names)
        _open(w, folder)
        w.call("audio.menu_action", "settype_callouts", names[0], names)
        _find(w)
        live = [s["live"] for s in crowd if s["live"]]
        assert max(len(s["groups"]) for s in live if not s["end"]) == 3         # the marks are there while it listens
        placed = {rel for s in live for rel, _id in s["placed"]}
        keys = {r["k"] for r in w.state("audio")["rows"]}
        assert placed and placed <= keys                                        # each one slides from a row the list has
        assert live[-1]["end"] and sorted(g["n"] for g in live[-1]["groups"]) == [20, 20, 20]
        groups = {o["label"]: o["value"] for o in w.state("audio")["voices"]["options"]}
        to = next(v for k, v in groups.items() if k.startswith("Voice 2"))
        mine = [r["k"] for r in w.state("audio")["rows"] if r.get("vo") == "Voice 1"][:2]
        assert w.call("audio.menu_action", "voice_to_" + to, mine[0], mine)
        moved = w.state("audio")["voices"]["moved"]
        assert sorted(moved["rels"]) == sorted(mine)
        assert (moved["to"]["was"], moved["to"]["now"]) == (20, 22)


@pytest.mark.parametrize("gone", [True, False])
def test_nothing_heard_is_said_and_the_voices_stay(tmp_path, crowd, monkeypatch, gone):
    folder = _project(tmp_path, MANY)
    with web_app(tmp_path, mfr="stern", era="spike2") as w:
        _open(w, folder)
        w.call("audio.menu_action", "settype_callouts", MANY[0], MANY)
        _find(w)
        was = _final(folder)
        if gone:
            monkeypatch.setattr(type(_svc(w)), "_stock_path", lambda self, rel: None)
        else:
            monkeypatch.setattr(voice_groups, "listen", lambda *a, **k: {})
        n = len(w.asked)
        w.answers += ["yes", "ok"]
        assert w.call("audio.voices_find") is True
        assert _wait(w, lambda: len(w.asked) > n + 1 and not w.state("audio")["voices"]["busy"])
        assert ("original sounds are missing" if gone else "no sound the app can read") in w.asked[-1]["message"]
        assert _final(folder) == was and w.state("audio")["voices"]["live"] is None
