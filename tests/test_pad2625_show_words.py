"""PAD-2625: an expression light show written with an AI chat.

silentcorp_co: "export my light shows in a format that I can use common language AI prompts to help craft a specific show
for a specific song ... "at the chorus please use red/pink lights and rotate the speaker lights in a circular pattern"."
The text for the AI says what the patterns really do, a show goes out and comes back the same, and an answer the app
cannot use is refused in words that can be pasted back.
"""
import json
import math
import os
import re
import wave

import pytest

from pinball_decryptor.plugins import maker_lights as ML
from pinball_decryptor.plugins.stern import cab_auto as CA
from pinball_decryptor.plugins.stern import cab_shows as CS
from pinball_decryptor.plugins.stern import cab_words as CW
from pinball_decryptor.webui.tabs import lights as LT
from tests.test_pad1516_copy_shows import _Win
from tests.test_pad646_light_shows import _node_run

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "cabfx.js")
LIGHTS = [{"lane": 0, "side": s, "u": u, "name": "b"} for s in (-1, 1) for u in (0, 500, 999)] + \
         [{"lane": 1, "side": s, "u": u, "name": "s"} for s in (-1, 1) for u in range(50, 1000, 100)]
BASE = CS.norm_show(dict(CS.preset("rock"), name="Mine", slot=12))
INFO = {"bpm": 120.0, "beat_ms": 500, "beats": list(range(0, 60000, 500)), "bars": list(range(0, 60000, 2000)),
        "level": [0.5] * 30, "length_ms": 60000,
        "sections": [{"start": 0, "end": 20000, "kind": "quiet", "drop": False},
                     {"start": 20000, "end": 60000, "kind": "loud", "drop": True}]}


def _said(show):
    """*show* as it comes back: pace 0 is said as the 100 ms it means, and only a pattern's own fields are kept."""
    out = CS.norm_show(json.loads(json.dumps(show)))
    for lane in CS.LANES:
        for st in out[lane]:
            uses = CS.FX[st["fx"]][2]
            st["rate"] = (st["rate"] or 100) if "r" in uses else 0
            st["a"] = st["a"].lower() if "a" in uses else "#ffffff"
            st["b"] = st["b"].lower() if "b" in uses else "#000000"
    return out


def _back(show, **kw):
    return CW.read("Here you go!\n```json\n%s\n```\nEnjoy {it}." % CW.show_json(show), show, **kw)


def _ans(**kw):
    return json.dumps(kw)


def _no(text, **kw):
    with pytest.raises(CW.WordsError) as e:
        CW.read(text, BASE, **kw)
    return e.value.problems


# ---- out and back ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("key", [p[0] for p in CS.PRESETS if p[0] != "blank"])
def test_every_ready_made_show_comes_back_the_same(key):
    show = CS.norm_show(dict(CS.preset(key), slot=7))
    got, notes = _back(show)
    assert CS.norm_show(got) == _said(show) and notes == []


def test_the_games_steps_and_recordings_come_back_the_same():
    lane = [CS.game_step(66, 5000, "remix", 1234), CS.norm_step({"fx": "rec", "ms": 700, "rec": "My rec", "from": 20}),
            CS.step("solid", 1001, "#010203", blend=40)]
    show = CS.norm_show({"name": "G", "slot": -5, "loop": True, "blades": lane, "speakers": lane[:1]})
    got, notes = _back(show, requests={66}, recs={"My rec"})
    assert CS.norm_show(got) == _said(show) and notes == []


def test_a_full_show_of_every_pattern_comes_back_the_same():
    keys = [k for k in CS.FX if k not in (CS.GAME, CS.REC)]
    lane = [CS.step(keys[i % len(keys)], 333 + i, "#%06x" % (i * 777), "#%06x" % (i * 555), i + 1, i % 7)
            for i in range(CS.STEPS_MAX)]
    show = CS.norm_show({"name": "All", "slot": 1, "loop": False, "blades": lane, "speakers": lane})
    assert CS.norm_show(_back(show)[0]) == _said(show)


# ---- the text ----------------------------------------------------------------------------------------------------
def test_every_pattern_is_described():
    assert set(CW.FX_WORDS) == set(CS.FX) - {CS.GAME, CS.REC} == set(ML.FX_KEYS) - {CS.REC}


def test_the_text_holds_the_request_the_song_and_the_show_and_no_folder():
    wish = "at the chorus please use red/pink lights and rotate the speaker lights in a circular pattern"
    song = {"name": "idx0012", "file": "Pat Benatar - Shadows.mp3", "path": r"C:\Users\someone\Music\x.mp3", "seconds": 60}
    text = CW.brief(BASE, LIGHTS, wish, song, INFO)
    assert wish in text and '"Pat Benatar - Shadows"' in text and "Length: 1:00.000" in text and "120 BPM" in text
    assert "0:20.000 to 1:00.000: loud, a drop" in text and "bar 9: 0:16.000" in text
    assert "3 on the left, 3 on the right" in text and "10 on the left, 10 on the right" in text
    for k in CW.FX_WORDS:
        assert "\n- %s: " % k in text
    assert "someone" not in text and "Users" not in text and "\u2014" not in text
    assert json.loads(re.search(r"```json\n(.*?)\n```", text, re.S).group(1))["name"] == "Mine"
    assert "- game:" not in text                          # only a show that plays the game's own names it
    # the song's own file name when a slot was given a path for a name
    assert CW.song_title({"name": r"C:\a\b\Song"}) == "Song" and CW.song_title({"name": "x", "file": "/q/w/Hit 7.1.wav"}) == "Hit 7.1"
    assert [CW.song_title({"name": n}) for n in ("idx0415 - RAMBLE ON", "music_cat01_0001", "idx0022 - music - Kashmir")] == \
        ["RAMBLE ON", "unknown", "Kashmir"]


def test_the_text_without_a_song_or_its_beat_says_so():
    assert "No song is picked" in CW.brief(BASE, LIGHTS, "x")
    t = CW.brief(BASE, LIGHTS, "x", {"name": "S", "seconds": 61.5}, None)
    assert "could not measure" in t and "1:01.500" in t


def test_another_makers_text_names_its_own_rows():
    t = CW.brief(BASE, LIGHTS, "x", None, None, (1,), True, ML.FX_KEYS)
    assert '"backbox"' in t and '"blades"' not in t and '"cabinet"' not in t and "clockwise" not in t
    got, _ = CW.read(_ans(backbox=[{"at": 0, "pattern": "rainbow"}], backbox_end="0:05"), BASE, lanes=(1,),
                     lane_words=ML.LANE_WORDS, fx_keys=ML.FX_KEYS)
    assert got["blades"] == [] and got["speakers"][0]["ms"] == 5000


def test_the_patterns_do_what_the_text_says(tmp_path, monkeypatch):
    """The claims an AI places its steps by, against the page's arithmetic (the runtime's)."""
    monkeypatch.delenv("FORCE_COLOR", raising=False)            # Node would colour the words it prints
    src = open(JS, encoding="utf-8").read().replace("export ", "")
    js = "\n".join([src,
        "const N = 1000, A = 0xff0000, B = 0x0000ff, U = [...Array(N).keys()];",
        "const st = (fx, ms, rate) => ({ fx: CX_NAMES.indexOf(fx), ms, a: A, b: B, rate, blend: 0 });",
        "const row = (s, t) => U.map((u) => cxColour(s, -1, u, 0, t));",
        "const eq = (x, y) => x.every((v, i) => v === y[i]);",
        "const first = (s, t) => row(s, t).findIndex((c, i, r) => c === A && r[(i + N - 1) % N] !== A);",
        "const groups = (r) => r.filter((c, i) => c === A && r[(i + N - 1) % N] !== A).length;",
        "const up = st('chase_up', 60000, 200), dn = st('chase_down', 60000, 200);",
        "console.log(groups(row(up, 0)), first(up, 40) > first(up, 0), first(dn, 40) < first(dn, 8));",
        # a group is at the next one's place after one pace: 8 paces the whole way round
        "console.log(eq(row(up, 0), row(up, 200)), !eq(row(up, 0), row(up, 100)));",
        "const sw = st('sweep_up', 4000, 0), lead = (t) => row(sw, t).lastIndexOf(A);",
        "console.log(lead(800) < lead(1600) && lead(1600) < lead(2400), row(sw, 3999).every((c) => c !== A), row(sw, 0).every((c) => c !== A));",
        "const al = st('alternate', 9000, 300), side = (k, t) => cxColour(al, k, 5, 0, t);",
        "console.log(side(1, 0) === A, side(-1, 0) === B, side(1, 300) === B, side(-1, 300) === A);",
        "const pu = st('pulse', 9000, 250);",
        "console.log(cxColour(pu, 0, 0, 0, 0) === B, cxColour(pu, 0, 0, 0, 250) === A, cxColour(pu, 0, 0, 0, 500) === B);",
        "const ra = st('rainbow', 9000, 100);",
        "console.log(eq(row(ra, 0), row(ra, 1000)), !eq(row(ra, 0), row(ra, 500)));",
        "const fi = st('fill_up', 1000, 0), cr = st('crossfade', 1000, 0);",
        "console.log(eq(row(fi, 1000), U.map(() => A)), cxColour(cr, 0, 0, 0, 0) === A, cxColour(cr, 0, 0, 0, 1000) === B);",
        "const far = (fx, t) => Math.max(...row(st(fx, 1000, 0), t).map((c, i) => (c === A ? Math.abs(i - 500) : 0)));",
        "console.log(far('center_out', 250) < far('center_out', 500), far('center_in', 500) > far('center_in', 750));", ""])
    got = _node_run(tmp_path, js)
    assert got[0] == "8" and set(got[1:]) == {"true"}, " ".join(got)


# ---- the answer ----------------------------------------------------------------------------------------------------
def test_the_answer_as_chat_ais_write_it():
    text = """Sure {here it is}. The "chorus:
    ```json
    {
      \u201cname\u201d: \u201cChorus show\u201d,   // mine
      "loop": false,
      "blades": [
        {"at": "0:10", "pattern": "Fade Up", "colour": "F0A"},
        {"at": 0, "pattern": "Left / right", "color": "#FF0000", "color2": "#0000FF", "pace": "250 ms",},
      ],
      "blades_end": "00:00:20",
      "speakers": [{"at": "0:00.000", "pattern": "chase-up", "color": "#ff0000", "pace": 90000}],
      "speakers_end": 20.5,
    }
    ```"""
    got, notes = CW.read(text, BASE)
    assert got["name"] == "Chorus show" and got["slot"] == 12 and got["loop"] is False
    assert got["blades"] == [CS.step("alternate", 10000, "#ff0000", "#0000ff", 250), CS.step("fade_in", 10000, "#ff00aa")]
    assert got["speakers"] == [CS.step("chase_up", 20500, "#ff0000", "#000000", CS.RATE_MAX)]
    assert len(notes) == 1 and "pace" in notes[0]


def test_a_corrected_answer_wins_and_one_in_a_list_is_found():
    a = _ans(blades=[{"at": 0, "pattern": "solid", "color": "#111111"}], blades_end=1)
    b = _ans(shows=[json.loads(a.replace("111111", "222222"))])
    got, notes = CW.read(a + "\nOops, corrected:\n" + b, BASE)
    assert got["blades"][0]["a"] == "#222222"
    assert got["speakers"] == BASE["speakers"] and "stay as they were" in notes[0]


@pytest.mark.parametrize("v,ms", [("1:02.5", 62500), ("1:02:03", 3723000), (2.25, 2250), ("7", 7000), ("7.5s", 7500),
                                  ("0:01,5", 1500), ("chorus", None), (None, None), (-1, None), (True, None)])
def test_times(v, ms):
    assert CW.parse_clock(v) == ms


def test_what_is_refused_and_how():
    assert _no("I can't do that.") == [CW.NOTHING] and _no("") == [CW.NOTHING]
    assert _no('{"blades": [{"at": "0:00", "patt') == [CW.CUT_OFF]
    assert "broken" in _no('{"blades": [{"at" "0:00"}]}')[0]
    p = _no(_ans(blades=[{"at": 0, "pattern": "spin", "color": "#ff0000"}, {"at": "0:01", "pattern": "solid", "color": "pink"},
                         {"at": "soon", "pattern": "solid", "color": "#ffffff"}, {"pattern": "solid"}, 7],
                 speakers=[{"at": 0, "pattern": "pulse", "color": "#ffffff", "pace": "fast"}]))
    assert p[0].startswith('Blades, the step at 0:00.000: there is no pattern "spin". The patterns are solid, ')
    assert p[1] == 'Blades, the step at 0:01.000: "pink" is not a color. Write it as #rrggbb.'
    assert '"soon" is not a time' in p[2] and "step 4 has no start time" in p[3] and 'needs a "color"' in p[4]
    assert "step 5 is not a step" in p[5] and p[6].startswith("Speaker lights") and '"fast" is not a pace' in p[6]
    two = [{"at": 3, "pattern": "rainbow"}, {"at": 3, "pattern": "rainbow"}]
    assert "two steps start at 0:03.000" in _no(_ans(blades=two))[0]
    many = [{"at": i, "pattern": "rainbow"} for i in range(CS.STEPS_MAX + 1)]
    assert "129 steps, and a row holds 128" in _no(_ans(blades=many, blades_end=500))[0]
    assert _no(_ans(blades=[], speakers=[])) == ["The show has no steps."]
    g = _ans(blades=[{"at": 0, "pattern": "game", "show": 9}])
    assert "no show 9 of its own" in _no(g, requests={66})[0]
    assert "no pattern" in _no(g, fx_keys=ML.FX_KEYS)[0]
    assert "no recording" in _no(_ans(blades=[{"at": 0, "pattern": "rec", "recording": "x"}]), recs=set())[0]


def test_what_is_brought_into_shape_and_said():
    one = {"pattern": "solid", "color": "#ffffff"}
    got, notes = CW.read(_ans(blades=[dict(one, at=2), dict(one, at=5), dict(one, at=11)], blades_end=30), BASE, song_ms=10000)
    assert [(s["a"], s["ms"]) for s in got["blades"]] == [("#000000", 2000), ("#ffffff", 3000), ("#ffffff", 5000)]
    assert "1 step after the end of the song left out" in notes[0] and "dark until the first step at 0:02.000" in notes[1]
    # no end: the song's, and a step longer than a step may be is cut
    got, notes = CW.read(_ans(blades=[dict(one, at=0, blend=700000)]), BASE, song_ms=1200010)
    assert sum(s["ms"] for s in got["blades"]) == 1200010 and CS.norm_show(got)["blades"] == got["blades"]
    assert any("cut in two" in n for n in notes) and any("no usable end time" in n for n in notes)
    # lights this game has none of
    got, notes = CW.read(_ans(blades=[dict(one, at=0)], speakers=[dict(one, at=0)], length=4), BASE, lanes=(1,))
    assert got["blades"] == [] and got["speakers"][0]["ms"] == 4000 and "no such lights" in notes[0]


# ---- the page ------------------------------------------------------------------------------------------------------
@pytest.fixture
def tab(tmp_path, monkeypatch):
    win = _Win(str(tmp_path), {})
    t = LT.LightsTab(win)
    t._project = str(tmp_path)
    t._shows = [CS.norm_show(BASE), CS.norm_show(dict(BASE, name="Other"))]
    monkeypatch.setattr(t, "_maker", lambda: "")
    t.set(lights=LIGHTS, songs=[{"slot": 12, "name": "idx0012 - Song", "seconds": 8.0, "path": "", "file": ""}])
    return t


GOOD = _ans(name="From the AI", loop=False, blades=[{"at": 0, "pattern": "solid", "color": "#ff0000"}], blades_end=8,
            speakers=[{"at": 0, "pattern": "chase_up", "color": "#ff40a0", "pace": 200}], speakers_end=8)


def test_an_answer_replaces_the_show_and_the_old_steps_can_come_back(tab):
    r = tab.ai_apply(0, GOOD)
    assert r["ok"] and r["i"] == 0 and len(tab._shows) == 2
    s = CS.load(tab._project)[0]
    assert s["name"] == "Mine" and s["slot"] == 12 and s["speakers"][0]["fx"] == "chase_up" and not s["loop"]
    assert tab.get("back")["i"] == 0 and not tab.bring_back(1)
    assert tab.bring_back(0) and CS.load(tab._project)[0] == CS.norm_show(BASE)
    assert tab.get("back") is None and not tab.bring_back(0)


def test_the_old_steps_are_not_put_into_another_show(tab):
    tab.ai_apply(1, GOOD)
    tab.delete(0)
    assert tab.get("back") is None and not tab.bring_back(1) and not tab.bring_back(0)


def test_an_answer_added_as_a_new_show(tab):
    assert tab.ai_apply(0, GOOD, "new")["i"] == 1 and tab.ai_apply(0, GOOD, "new")["i"] == 1
    assert [s["name"] for s in tab._shows] == ["Mine", "From the AI 2", "From the AI", "Other"]
    assert tab._shows[1]["slot"] == 12 and tab._shows[0] == CS.norm_show(BASE)
    tab._shows = [CS.norm_show(BASE)] * CS.SHOWS_MAX
    assert "Delete one first" in tab.ai_apply(0, GOOD, "new")["problems"][0] and tab.ai_apply(0, GOOD)["ok"]


def test_a_bad_answer_changes_nothing(tab):
    r = tab.ai_apply(0, "no show here")
    assert not r["ok"] and r["problems"] == [CW.NOTHING] and tab._shows[0] == CS.norm_show(BASE)
    assert not tab.ai_apply(9, GOOD)["ok"]


def test_the_song_is_listened_to_once_and_its_timing_goes_along(tab, tmp_path, monkeypatch):
    wav = tmp_path / "song.wav"
    wav.write_bytes(b"x")
    heard = []
    monkeypatch.setattr(CA, "analyse", lambda p: heard.append(p) or INFO)
    monkeypatch.setattr(LT.threading, "Thread", lambda target, **k: type("T", (), {"start": lambda self: target()})())
    tab.set(songs=[{"slot": 12, "name": "idx0012", "seconds": 60.0, "path": str(wav), "file": "Hit.wav"}])
    assert tab.ai_start(0) and tab.ai_start(0) and len(heard) == 1
    assert tab.get("ai")["busy"] is False and "120 BPM" in tab.get("ai")["note"]
    text = tab.ai_brief(0, "red please")
    assert "red please" in text and '"Hit"' in text and "bar 9:" in text and str(tmp_path) not in text
    assert tab.ai_brief(9, "x") == ""


def test_another_makers_show_takes_only_the_lights_it_has(tab, monkeypatch):
    saved = []
    monkeypatch.setattr(tab, "_maker", lambda: "bof")
    monkeypatch.setattr(tab, "_save", saved.append)
    tab.set(lights=[x for x in LIGHTS if x["lane"] == 1], songs=[{"slot": 12, "key": "k", "name": "S", "seconds": 8.0}])
    r = tab.ai_apply(0, GOOD.replace("speakers", "backbox").replace("blades", "cabinet"))
    assert r["ok"] and "no such lights" in r["notes"][0] and saved
    assert tab._shows[0]["blades"] == [] and tab._shows[0]["speakers"][0]["fx"] == "chase_up"
    assert tab._shows[0]["song"] == "k"
    assert '"backbox"' in tab.ai_brief(0, "")


# ---- the beat finder ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("seed", [104, 107])
def test_the_beats_of_a_song_never_go_back_in_time(tmp_path, seed):
    """Led Zeppelin's Rock and Roll came out with a beat 13 s after the next: a peak was "refined" on a slope, where the
    parabola's top is anywhere. Swells between loose hits make such slopes; before the fix song 104 had no tempo at all
    (a ValueError) and song 107 a beat 19 beats early."""
    np = pytest.importorskip("numpy")
    rng = np.random.default_rng(seed)
    sr, n = 22050, 22050 * 40
    t = np.arange(n) / sr
    x = 0.05 * rng.standard_normal(n) * (1 + np.sin(2 * math.pi * 0.37 * t))
    for k in range(78):
        a = int((k * 0.5 + rng.uniform(-0.09, 0.09)) * sr)
        if a >= 0 and rng.random() < 0.7:
            m = min(n - a, 4000)
            x[a:a + m] += 0.6 * np.exp(-np.arange(m) / rng.uniform(200, 3000)) * rng.standard_normal(m)
    p = str(tmp_path / "s.wav")
    with wave.open(p, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32000).astype("<i2").tobytes())
    info = CA.analyse(p)
    gaps = np.diff(info["beats"])
    assert gaps.min() > info["beat_ms"] * 0.5 and gaps.max() < info["beat_ms"] * 1.5
    assert all(s["start"] < s["end"] for s in info["sections"])
