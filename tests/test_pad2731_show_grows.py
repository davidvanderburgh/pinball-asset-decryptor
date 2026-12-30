"""PAD-2731: a light show grows out of its song: what the page is told while a show is made (webui/tabs/lights.py ``grow``),
and the order and pace the steps land in (static/js/tabs/lights_grow.js, under Node)."""
import json
import os
import re
import types

import pytest

from pinball_decryptor.plugins.stern import cab_auto as CA
from pinball_decryptor.plugins.stern import cab_shows as CS
from pinball_decryptor.webui.tabs import lights as LT
from tests.test_pad1516_copy_shows import _Win
from tests.test_pad2625_show_words import BASE, GOOD, INFO, LIGHTS
from tests.test_pad646_light_shows import _node_run

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs")
HEARD = {"beats": INFO["beats"], "bars": INFO["bars"], "loud": [[20000, 60000, True]]}


@pytest.fixture
def tab(tmp_path, monkeypatch):
    """The page's server half on a project of two shows, its song measured as INFO; ``.told``: every grow and shows it set."""
    t = LT.LightsTab(_Win(str(tmp_path), {}))
    t._project = str(tmp_path)
    t._shows = [CS.norm_show(BASE), CS.norm_show(dict(BASE, name="Other"))]
    song = tmp_path / "song.wav"
    song.write_bytes(b"x")
    monkeypatch.setattr(t, "_maker", lambda: "")
    monkeypatch.setattr(LT, "_wav_for", lambda p: p)
    monkeypatch.setattr(CA, "analyse", lambda p: json.loads(json.dumps(INFO)))
    # the worker runs where it is asked for
    monkeypatch.setattr(LT.threading, "Thread", lambda target, **k: types.SimpleNamespace(start=target))
    t.set(lights=LIGHTS, songs=[{"slot": 12, "name": "idx0012 - Song", "seconds": 60.0, "path": str(song), "file": ""}])
    t.told, was = [], t.set

    def told(**kw):
        t.told += [(k, json.loads(json.dumps(kw[k]))) for k in ("grow", "shows") if k in kw]
        was(**kw)
    monkeypatch.setattr(t, "set", told)
    return t


def test_the_page_is_told_what_was_heard_and_then_that_the_show_is_done(tab):
    assert tab.auto_show(0, "rock")
    kinds = [v["state"] if k == "grow" else k for k, v in tab.told]
    assert kinds == ["listen", "heard", "done", "shows"]               # done before the steps, so they are never there first
    grows = [v for k, v in tab.told if k == "grow"]
    assert {g["id"] for g in grows} == {grows[0]["id"]} and {g["i"] for g in grows} == {0}
    assert grows[0]["beats"] == [] and all(g[k] == HEARD[k] for g in grows[1:] for k in HEARD)
    assert all(g["project"] == tab._project and g["how"] == "auto" for g in grows)


def test_the_show_is_the_one_the_app_always_made(tab):
    tab.auto_show(0, "rock")
    made, _info = CA.make("x", "rock", name="Mine", slot=12)
    assert tab._shows[0] == tab._with_steps(CS.norm_show(BASE), dict(made, loop=False))


def test_nothing_grows_when_the_song_has_no_beat(tab, monkeypatch):
    def no(_p):
        raise CA.AutoError("no beat")
    monkeypatch.setattr(CA, "analyse", no)
    tab.auto_show(0, "rock")
    assert tab.get("grow") is None and not tab.get("making") and tab._shows[0] == CS.norm_show(BASE)


def test_a_show_made_for_a_project_no_longer_open_goes_nowhere(tab):
    made, _info = CA.make("x", "rock", name="Mine", slot=12)
    tab._grow("listen", 0, "auto")
    tab._auto_done(0, "Mine", made, "", "another project")
    assert tab.get("grow") is None and tab._shows[0] == CS.norm_show(BASE)


def test_an_ais_show_grows_where_it_ends_up_with_the_beats_the_dialog_heard(tab):
    tab.ai_start(0)
    tab.told.clear()
    assert tab.ai_apply(0, GOOD)["ok"]
    assert [k for k, _v in tab.told] == ["grow", "shows"]
    a = tab.get("grow")
    assert (a["state"], a["how"], a["i"]) == ("done", "ai", 0) and all(a[k] == HEARD[k] for k in HEARD)
    assert tab.ai_apply(0, GOOD, "new")["i"] == 1
    assert tab.get("grow")["i"] == 1 and tab.get("grow")["id"] != a["id"]


def test_an_ais_show_with_nothing_heard_grows_without_beats(tab):
    assert tab.ai_apply(0, GOOD)["ok"]
    assert tab.get("grow")["beats"] == [] == tab.get("grow")["loud"]


def test_an_answer_that_cannot_be_used_grows_nothing(tab):
    assert not tab.ai_apply(0, "no")["ok"] and tab.get("grow") is None


@pytest.mark.parametrize("act", [lambda t: t.bring_back(0), lambda t: t.delete(1), lambda t: t.duplicate(0),
                                 lambda t: t.forget_project()], ids=["bring-back", "delete", "duplicate", "forget"])
def test_it_is_over_when_the_shows_move(tab, act):
    tab.auto_show(0, "rock")
    assert tab.get("grow")
    act(tab)
    assert tab.get("grow") is None


# ---- the page's half ------------------------------------------------------------------------------------------------
def _page(tmp_path, body):
    out = []
    for n in ("cabfx.js", "lights_grow.js"):
        with open(os.path.join(JS, n), encoding="utf-8") as f:
            src = f.read()
        out.append(re.sub(r"^export ", "", re.sub(r"^import .*?;\n", "", src, flags=re.M), flags=re.M))
    got = _node_run(tmp_path, "\n".join(out) + "\nconst L = ['blades', 'speakers'];\n"
                    + "console.log(JSON.stringify((() => { %s })()));" % body)
    return json.loads("".join(got))


SHOW = {"blades": [{"ms": 1000}, {"ms": 3000}, {"ms": 500}], "speakers": [{"ms": 2000}, {"ms": 2500}]}


def test_the_steps_land_in_the_songs_order(tmp_path):
    got = _page(tmp_path, "return landing(order(%s, L));" % json.dumps(SHOW))
    assert [(s["k"], s["i"], s["at"]) for s in got["steps"]] == [
        ("blades", 0, 0), ("speakers", 0, 0), ("blades", 1, 1000), ("speakers", 1, 2000), ("blades", 2, 4000)]
    assert [s["wait"] for s in got["steps"]] == [0, 0, 238, 475, 950] and got["span"] == 950


def test_every_show_is_down_within_three_seconds(tmp_path):
    got = _page(tmp_path, """
      const long = { blades: Array.from({ length: 128 }, () => ({ ms: 1500 })), speakers: [{ ms: 9 }] };
      return { most: DOWN_BY, span: landing(order(long, L)).span, one: landing(order({ blades: [{ ms: 5 }] }, L)),
               none: landing(order({}, L)) };""")
    assert got["most"] < 3000 and got["span"] == 1600
    assert got["one"]["span"] == 0 and got["one"]["steps"][0]["wait"] == 0 and got["none"]["steps"] == []


def test_the_cabinet_has_each_lanes_newest_step(tmp_path):
    got = _page(tmp_path, """
      const s = landing(order(%s, L)).steps;
      return [0, 200, 420, 5000].map((x) => { const g = landed(s, x); return Object.keys(g).map((k) => [k, g[k].i]); });""" % json.dumps(SHOW))
    assert got == [[], [["blades", 0], ["speakers", 0]], [["blades", 1], ["speakers", 0]], [["blades", 2], ["speakers", 1]]]


def test_the_stages_follow_the_servers_word(tmp_path):
    got = _page(tmp_path, """
      const run = { t0: 0, beats: null, land: null, span: 1000 }, g = { beats: [1], bars: [], state: 'listen' }, out = [];
      const at = (now, state) => { g.state = state; hear(run, g, now, true); out.push(stageOf(run, now)); };
      at(100, 'listen'); at(5000, 'listen'); at(5100, 'heard'); at(5200, 'done'); at(5650, 'done'); at(6800, 'done'); at(6850, 'done');
      const quick = { t0: 0, beats: null, land: null, span: 0 };
      hear(quick, { beats: [], bars: [], state: 'done' }, 10, true);
      const mute = { t0: 0, beats: null, land: null, span: 0 };
      hear(mute, { beats: [], bars: [], state: 'done' }, 10, false);
      return [out, quick.land, mute.land];""")
    assert got == [["listen", "listen", "beats", "beats", "land", "land", "over"], 600, 10]


def test_a_long_songs_marks_do_not_run_together(tmp_path):
    g = {"beats": list(range(0, 240000, 500)), "bars": list(range(0, 240000, 2000))}
    got = _page(tmp_path, "const g = %s; return [marks(g, 240000, 200), marks(g, 240000, 2000).length, marks({}, 1000, 200)];" % json.dumps(g))
    assert got[0][:3] == [0, 4000, 8000] and got[1] == 480 and got[2] == []


def test_no_spinner_while_the_song_is_listened_to_and_nothing_moves_when_still():
    with open(os.path.join(JS, "lights.js"), encoding="utf-8") as f:
        assert "s.making ? html`<${Spinner}" not in f.read()
    with open(os.path.join(JS, "lights_grow.js"), encoding="utf-8") as f:
        assert "if (still() ||" in f.read()
