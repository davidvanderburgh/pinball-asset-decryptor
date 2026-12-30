"""PAD-2676: expression light shows saved to a .json file and loaded into any project.

silentcorp_co: "I'd love to have a way to back these up and/or easily repurpose them across projects."
"""
import base64
import json
import os
import types
import zlib

import pytest

from pinball_decryptor.plugins import maker_lights as ML
from pinball_decryptor.plugins.stern import cab_file as CF
from pinball_decryptor.plugins.stern import cab_rec as CR
from pinball_decryptor.plugins.stern import cab_shows as CS
from pinball_decryptor.webui import compat
from pinball_decryptor.webui.tabs import lights as LT
from tests.test_pad1516_copy_shows import _Win, RING, _rec_bytes, _show

SPLIT = CS.norm_show({"name": "Circles é", "slot": 12, "loop": True, "blades": [CS.step("solid", 500)],
                      "speakers": [CS.step("chase_up", 1000)], "speakers_r": [CS.step("chase_down", 900)]})
ADDED = CS.norm_show({"name": "Added", "slot": 12, "ver": "t2", "file": "mine.mp3", "blades": [CS.step("fire", 700)]})
RECORDED = CS.norm_show({"name": "Bond", "slot": 13, "speakers": [
    {"fx": "rec", "ms": 1000, "rec": "Bond"}, {"fx": "rec", "ms": 1000, "rec": "Bond", "from": 50}]})
ALL = [SPLIT, ADDED, RECORDED, _show("Kashmir", 156, game=True)]


@pytest.fixture
def world(tmp_path, monkeypatch):
    """Projects of two Stern games and two JJP titles; ``tab(name)`` opens the Expression lights page of one."""
    titles, said, box = {}, [], {"file": str(tmp_path / "shows.json")}
    monkeypatch.setattr(CS, "project_title", lambda f, probe=False: titles.get(f))
    monkeypatch.setattr(compat.messagebox, "showinfo", lambda t, m, **k: said.append(m))

    def tab(name, game="lz", maker="", lights=None):
        folder = str(tmp_path / name)
        os.makedirs(folder, exist_ok=True)
        titles[folder] = types.SimpleNamespace(key=game, label=game.upper())
        win = _Win(folder, {})
        win.toasts = []
        win.toast = lambda text, level="info": win.toasts.append(text)
        win.ask_save = lambda key, title, **k: box["file"]
        win.ask_open = lambda key, title, **k: box["file"]
        t = LT.LightsTab(win)
        t.win, t._project = win, folder
        monkeypatch.setattr(t, "_paint", lambda: None)
        monkeypatch.setattr(t, "_maker", lambda: maker)
        if maker:
            t._maker_label, t._maker_lights = game, lights or [
                {"name": "a", "lane": 0, "side": -1, "u": 0}, {"name": "b", "lane": 1, "side": 0, "u": 0}]
        return t

    def fill(t, shows):
        t._shows = [dict(s) for s in shows]
        t._save("made")
        return t
    return types.SimpleNamespace(tab=tab, fill=fill, box=box, said=said, tmp=tmp_path)


def _full(world):
    t = world.tab("A")
    CR.save(t._project, "Bond", "James Bond Pro 1.06", RING, _rec_bytes())
    return world.fill(t, ALL)


def test_every_show_comes_back_the_same_in_another_project(world):
    a, b = _full(world), world.tab("B")
    assert a.save_file() == world.box["file"]
    assert b.load_file() == 0
    assert CS.load(b._project) == CS.load(a._project) == ALL
    ra, rb = CR.find(a._project, "Bond"), CR.find(b._project, "Bond")
    assert open(ra["file"], "rb").read() == open(rb["file"], "rb").read()
    assert (ra["source"], ra["places"]) == (rb["source"], rb["places"])
    ids = CS.SongIds({12: [77], 13: [78], 156: [79]})
    assert CS.cfg_text(CS.load(a._project), ids, True) == CS.cfg_text(CS.load(b._project), ids, True)
    assert world.said == [] and b.win.toasts == ["Loaded 4 shows"]


def test_one_show_is_saved_with_only_what_it_plays(world):
    a = _full(world)
    a.save_file([0])
    d = json.loads(open(world.box["file"], encoding="utf-8").read())
    assert [s["name"] for s in d["shows"]] == ["Circles é"] and "recordings" not in d
    assert d["game"] == {"maker": "stern", "key": "lz", "label": "LZ"}
    a.save_file([2])
    assert list(json.loads(open(world.box["file"], encoding="utf-8").read())["recordings"]) == ["Bond"]


def test_another_games_shows_come_without_songs_and_its_own_shows_stay(world):
    _full(world).save_file()
    b = world.tab("B", "maiden")
    assert b.load_file() == 0
    got = CS.load(b._project)
    assert [(s["name"], s["slot"]) for s in got] == [("Circles é", None), ("Added", None), ("Bond", None)]
    assert "ver" not in got[1] and got[0]["speakers_r"] == SPLIT["speakers_r"]
    assert "3 of 4 shows loaded." in world.said[0] and "Kashmir" in world.said[0] and "LZ" in world.said[0]


def test_loading_adds_and_twice_ends_with_a_long_name(world):
    long = dict(SPLIT, name="x" * CS.NAME_MAX)
    a = world.fill(world.tab("A"), [long])
    a.save_file()
    assert [a.load_file() for _ in range(11)] == list(range(1, 12))
    names = [s["name"] for s in CS.load(a._project)]
    assert len(set(names)) == 12 and max(map(len, names)) == CS.NAME_MAX and names[-1].endswith(" 12")


def test_a_recording_is_not_doubled_and_never_replaces_another(world):
    a = _full(world)
    a.save_file()
    a.load_file()
    assert [r["name"] for r in CR.listing(a._project)] == ["Bond"]
    b = world.tab("B")
    CR.save(b._project, "Bond", "Other", RING, _rec_bytes(5))
    b.load_file()
    b.load_file()
    assert sorted((r["name"], r["frames"]) for r in CR.listing(b._project)) == [("Bond", 5), ("Bond 2", 3)]
    assert {st["rec"] for s in CS.load(b._project) for st in s["speakers"] if st["fx"] == "rec"} == {"Bond 2"}


def test_a_full_project_says_what_was_left_out(world):
    a = world.fill(world.tab("A"), [dict(SPLIT, name="S%d" % i) for i in range(CS.SHOWS_MAX - 1)])
    world.fill(world.tab("C"), [SPLIT, ADDED]).save_file()
    assert a.load_file() == CS.SHOWS_MAX - 1
    assert len(CS.load(a._project)) == CS.SHOWS_MAX
    assert "\"Added\" was left out: this project has room for 128 shows" in world.said[0]


# ---- JJP, Spooky, Pinball Brothers, Barrels of Fun --------------------------------------------------------------
def _jjp(name, song):
    s = CS.norm_show({"name": name, "blades": [CS.step("pulse", 900)], "speakers": [CS.step("solid", 800)],
                      "blades_r": [CS.step("rainbow", 700)]})
    return dict(s, song=song, slot=ML.song_slot(song))


def test_a_jjp_title_keeps_its_songs_and_another_title_does_not(world):
    a = world.fill(world.tab("A", "gnr", "jjp"), [_jjp("One", "bg_main"), _jjp("Two", "bg_multiball")])
    a.save_file()
    b = world.tab("B", "gnr", "jjp")
    assert b.load_file() == 0
    assert ML.load(b._project) == ML.load(a._project) and ML.load(b._project)[1]["song"] == "bg_multiball"
    c = world.tab("C", "wonka", "jjp")
    assert c.load_file() == 0
    assert [s["song"] for s in ML.load(c._project)] == ["", ""]


def test_stern_shows_on_a_jjp_title(world):
    _full(world).save_file()
    b = world.tab("B", "gnr", "jjp")
    assert b.load_file() == 0
    assert [s["name"] for s in ML.load(b._project)] == ["Circles é", "Added", "Bond"]
    assert CR.find(b._project, "Bond") and "Kashmir" in world.said[0]


def test_a_title_without_backbox_lights_gets_no_steps_for_them(world):
    only = CS.norm_show({"name": "Speakers only", "speakers": [CS.step("solid", 100)]})
    world.fill(world.tab("A"), [SPLIT, only]).save_file()
    b = world.tab("B", "gnr", "jjp", [{"name": "a", "lane": 0, "side": -1, "u": 0}])
    b.load_file()
    got = ML.load(b._project)
    assert len(got) == 1 and got[0]["blades"] and not got[0]["speakers"] and "speakers_r" not in got[0]
    assert "no backbox lights" in world.said[0]


def test_a_jjp_title_takes_128_shows(world):
    world.fill(world.tab("A"), [dict(SPLIT, name="S%d" % i) for i in range(ML.SHOWS_MAX)]).save_file()
    b = world.fill(world.tab("B", "gnr", "jjp"), [SPLIT])
    b.load_file()
    assert len(ML.load(b._project)) == ML.SHOWS_MAX and "room for 128 shows" in world.said[0]


# ---- files that are not right ------------------------------------------------------------------------------------
GOOD = {"format": CF.FORMAT, "version": 1, "game": {"maker": "stern", "key": "lz", "label": "LZ"}, "shows": [SPLIT]}


@pytest.mark.parametrize("raw, words", [
    (b"\xff\x00junk", "not a file of light shows"), (b"", "not a file of light shows"),
    (json.dumps(GOOD).encode()[:-20], "not a file of light shows"), (b"[1]", "not a file of light shows"),
    (b"[" * 200000, "not a file of light shows"), (json.dumps(dict(GOOD, format="x")).encode(), "not a file of light"),
    (json.dumps(dict(GOOD, version=2)).encode(), "newer version of PAD"),
    (json.dumps(dict(GOOD, shows=[])).encode(), "no light shows in it"),
    (json.dumps(dict(GOOD, shows=[3, None])).encode(), "no light shows in it")],
    ids=["binary", "empty", "cut", "list", "deep", "format", "newer", "none", "not-shows"])
def test_a_wrong_file_is_refused_in_words_and_changes_nothing(world, raw, words):
    b = world.fill(world.tab("B"), [SPLIT])
    with open(world.box["file"], "wb") as f:
        f.write(raw)
    assert b.load_file() == -1
    assert words in world.said[0] and CS.load(b._project) == [SPLIT]


def test_an_oversize_file_is_not_read(world, monkeypatch):
    world.fill(world.tab("A"), [SPLIT]).save_file()
    monkeypatch.setattr(CF, "FILE_MAX", 100)
    assert world.tab("B").load_file() == -1 and "not a file" in world.said[0]


def _file(world, **kw):
    with open(world.box["file"], "w", encoding="utf-8") as f:
        json.dump(dict(GOOD, **kw), f)


def test_odd_values_in_a_file_do_no_harm(world):
    bad = {"name": "A\nshow 1 evil\x00", "slot": 12, "song": "x\nlight 0", "blades": [
        {"fx": ["solid"], "ms": 1e999, "a": "#ffffff\n", "b": {"x": 1}}, 7], "speakers": "no",
        "speakers_r": [{"fx": "rec", "rec": "../../evil", "ms": 100}]}
    _file(world, shows=[bad])
    for t in (world.tab("B"), world.tab("C", "lz", "jjp")):
        assert t.load_file() == 0
        name = t._shows[0]["name"]
        assert "\n" not in name and "\x00" not in name
        assert t._shows[0]["blades"][0]["a"] == "#ffffff"
    assert not CR.listing(str(world.tmp / "B"))


def _packed(data, places=RING):
    return {"source": "x", "places": places, "data": base64.b64encode(zlib.compress(data)).decode()}


@pytest.mark.parametrize("rec", [
    None, 5, {"source": "x", "places": RING, "data": "%%%"}, _packed(b"not one"), _packed(_rec_bytes(), RING[:2]),
    _packed(_rec_bytes(), [1, 2, 3, 4]), dict(_packed(_rec_bytes()), data=_packed(_rec_bytes())["data"][:20])])
def test_a_damaged_recording_is_said_and_the_show_still_comes(world, rec):
    _file(world, shows=[RECORDED], recordings={"Bond": rec})
    b = world.tab("B")
    assert b.load_file() == 0 and CR.listing(b._project) == []
    assert "recording \"Bond\" is missing" in world.said[0]


def test_a_recording_is_unpacked_only_to_a_limit(monkeypatch):
    monkeypatch.setattr(CF, "REC_MAX", 1000)
    big = CR.pack(25, 4, [bytes(12)] * 5000)
    assert CF.recording({"recordings": {"Bond": _packed(big)}}, "Bond") is None


# ---- the file windows ----------------------------------------------------------------------------------------------
def test_a_cancelled_window_does_nothing(world):
    a = world.fill(world.tab("A"), [SPLIT])
    world.box["file"] = ""
    assert a.save_file() is None and a.load_file() == -1
    assert CS.load(a._project) == [SPLIT] and world.said == [] and a.win.toasts == []


def test_a_name_without_an_ending_gets_one_and_a_bad_folder_is_said(world):
    a = world.fill(world.tab("A"), [SPLIT])
    world.box["file"] = str(world.tmp / "mine")
    assert a.save_file().endswith("mine.json") and os.path.isfile(str(world.tmp / "mine.json"))
    world.box["file"] = str(world.tmp / "nowhere" / "x.json")
    assert a.save_file() is None and len(world.said) == 1


def test_nothing_to_save(world):
    a = world.tab("A")
    assert a.save_file() is None and a.save_file([4]) is None and not os.path.exists(world.box["file"])


def test_the_help_and_the_page_name_the_same_buttons():
    here = os.path.dirname(LT.__file__)
    js = open(os.path.join(here, "..", "static", "js", "tabs", "lights.js"), encoding="utf-8").read()
    text = open(os.path.join(here, "..", "help_content.py"), encoding="utf-8").read()
    assert "Save to file<//>" in js and "**Save to file**" in text
    assert 'label: "From a file…"' in js and "**From a file…**" in text
