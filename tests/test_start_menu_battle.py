"""Simon (2026-12-21: the Split Flipper Battle must be movable on the start menu map, as every outcome): the battle's
entry shows on the map while the battle is on, lands where the card would put it, and the card
keeps the map's place for it - also when the operator's SPLIT FLIPPER BATTLE row takes it off and puts it back."""
import os
import types

import pytest

from pinball_decryptor.core import staged_changes
from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import practice_menu as PMn

HERE = os.path.dirname(os.path.abspath(__file__))
RUNTIME = os.path.join(HERE, "..", "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(CP, "project_title", lambda _p: types.SimpleNamespace(game_dir="godzilla_le"))
    return str(tmp_path)


def _battle(project, **raw):
    data = staged_changes.load(project)
    data["battle"] = dict({"on": True}, **raw)
    staged_changes.save(project, data)


def _names(tree):
    return [(n["kind"], n["name"]) for _p, n in PMn._walk(tree)]


def test_no_battle_no_entry(project):
    assert PMn.battle_challenges(project) == []
    _battle(project, on=False)
    assert PMn.battle_challenges(project) == []


def test_the_battle_is_an_entry_at_the_end(project):
    _battle(project)
    assert PMn.battle_challenges(project) == [{"name": "SPLIT FLIPPER KAIJU BATTLE", "folder": ""}]
    tree = PMn.shown_tree(project)
    assert tree[-1] == {"name": "SPLIT FLIPPER KAIJU BATTLE", "kind": "pmode", "orig": "SPLIT FLIPPER KAIJU BATTLE",
                        "items": []}


def test_with_its_tournament_it_is_still_one_entry(project):
    """PAD-2078 round 20: the tournament is a step of the battle's entry, so the map has the battle alone until the
    owner places the tournament."""
    _battle(project, tournament=True)
    names = _names(PMn.shown_tree(project))
    assert names.count(("pmode", "SPLIT FLIPPER KAIJU BATTLE")) == 1
    assert ("pmode", "BATTLE TOURNAMENT") not in names and ("folder", "SPLIT FLIPPER KAIJU") not in names


def _pmode(name):
    return {"name": name, "kind": "pmode", "orig": name, "items": []}


def test_a_map_kept_with_the_tournaments_entry_loses_it(project):
    _battle(project, tournament=True)
    battle, tour = _pmode("SPLIT FLIPPER KAIJU BATTLE"), _pmode("BATTLE TOURNAMENT")
    pads = {"name": "SPLIT FLIPPER KAIJU", "kind": "folder", "items": [battle, tour]}
    own = {"name": "TRAINING", "kind": "folder", "items": [battle, tour]}
    assert PMn.without_tourney([pads]) == [battle]                       # PAD's own folder goes with it
    assert PMn.without_tourney([own]) == [dict(own, items=[battle])]     # one the owner made stays
    assert PMn.without_tourney([dict(pads, items=[tour])]) == []         # no empty folder is left behind
    data = staged_changes.load(project)                                  # (kept by a PAD that had it as an entry)
    data[PMn.STAGED_KEY] = {"v": PMn.LAYOUT_V, "tree": [own], "unused": [tour]}
    staged_changes.save(project, data)
    assert "BATTLE TOURNAMENT" not in [n for _k, n in _names(PMn.shown_tree(project))]
    assert [n.get("auto") for n in PMn.load_unused(project) if n["name"] == "BATTLE TOURNAMENT"] == [True]


# ---- Simon (2026-12-22: "check why the flipper tournament mode is not in the start menu"): the tournament in Not used,
# movable as every outcome; off the map it stays the battle's step ----------------------------------------------------
def _unused(project):
    return [n["name"] for n in PMn.load_unused(project)]


def _cfg(project, tree, unused=()):
    return PMn.arrange("", PMn.without_off_battle(project, PMn.clean(tree)), unused=list(unused)).splitlines()


def test_not_used_lists_the_tournament_whatever_is_on(project):
    for raw in ({"on": False}, {"on": True}, {"on": True, "tournament": True}):
        _battle(project, **raw)
        assert _unused(project).count("BATTLE TOURNAMENT") == 1, raw
    assert PMn.battle_entry(project) == {"name": "SPLIT FLIPPER KAIJU BATTLE", "on": True, "tournament": True,
                                         "tourney": "BATTLE TOURNAMENT"}


def test_the_owner_places_the_tournament_and_it_stays(project):
    _battle(project, tournament=True)
    tour = dict(_pmode("BATTLE TOURNAMENT"), name="BIG FIGHT")
    PMn.save(project, [{"name": "TRAINING", "kind": "folder", "items": [tour]}, _pmode("SPLIT FLIPPER KAIJU BATTLE")],
             unused=[], from_map=True)
    tree = PMn.shown_tree(project)
    assert _names(tree) == [("folder", "TRAINING"), ("pmode", "BIG FIGHT"), ("pmode", "SPLIT FLIPPER KAIJU BATTLE")]
    assert "BATTLE TOURNAMENT" not in _unused(project)
    assert "place TRAINING|BATTLE TOURNAMENT|BIG FIGHT" in _cfg(project, tree)


def test_off_the_map_it_stays_the_battles_step(project):
    """No `unplace`: that would take it off the machine altogether."""
    _battle(project, tournament=True)
    tour, battle = _pmode("BATTLE TOURNAMENT"), _pmode("SPLIT FLIPPER KAIJU BATTLE")
    got = _cfg(project, [battle], [tour])
    assert not [ln for ln in got if "BATTLE TOURNAMENT" in ln]
    assert "unplace SPLIT FLIPPER KAIJU BATTLE" in _cfg(project, [], [battle])


def test_the_card_leaves_out_what_is_off(project):
    """The map says so ("the card leaves it out"): an untaken place would be an entry that does nothing."""
    tour, battle = _pmode("BATTLE TOURNAMENT"), _pmode("SPLIT FLIPPER KAIJU BATTLE")
    tree = [battle, {"name": "FIGHTS", "kind": "folder", "items": [tour]}, _pmode("MY MODE")]
    _battle(project, on=False, tournament=True)
    assert _names(PMn.without_off_battle(project, tree)) == [("pmode", "MY MODE")]
    _battle(project, tournament=False)
    assert _names(PMn.without_off_battle(project, tree)) == [("pmode", battle["name"]), ("pmode", "MY MODE")]
    _battle(project, tournament=True)
    assert PMn.without_off_battle(project, tree) == tree


def test_the_runtime_gives_a_placed_tournament_an_entry_of_its_own():
    with open(RUNTIME, encoding="utf-8") as f:
        c = f.read()
    ver = c[c.index("int pm_challenge_version("):c.index("void pm_challenge_release(")]
    assert "if (own_placed[k] && !own_unused[k]) {" in ver
    assert ver.index("own_placed[k]") < ver.index("own_version_of[k] = (unsigned char)(b + 1);")
    place = c[c.index("static void msel_place("):c.index("static void msel_unplace(")]
    assert "own_version_of[k] = 0;" in place                             # the menu's file read after the battle's start
    with open(os.path.join(os.path.dirname(RUNTIME), "battle_mode.c"), encoding="utf-8") as f:
        b = f.read()
    sync = b[b.index("static void tourney_sync("):b.index("static void menu_sync(")]
    assert "!added && cfg.tourney_on" in sync                            # the operator's row Off at the start


def test_where_the_map_put_it_stays(project):
    _battle(project)
    PMn.save(project, [{"name": "TRAINING", "kind": "folder", "items": [
        {"name": "SPLIT FLIPPER KAIJU BATTLE", "kind": "pmode", "orig": "SPLIT FLIPPER KAIJU BATTLE"}]}], from_map=True)
    names = _names(PMn.shown_tree(project))
    assert names.count(("pmode", "SPLIT FLIPPER KAIJU BATTLE")) == 1
    training = [n for _p, n in PMn._walk(PMn.shown_tree(project)) if n["name"] == "TRAINING"][0]
    assert [n["name"] for n in training["items"]] == ["SPLIT FLIPPER KAIJU BATTLE"]


def test_the_runtime_keeps_the_maps_place_when_the_operator_switches_it_back_on():
    with open(RUNTIME, encoding="utf-8") as f:
        c = f.read()
    assert "if (!own_challenge[k].fn && own_placed[k] && !own_challenge[k].stock && str_eq(own_key_of(k), name)) {" in c
    assert "if (!own_challenge[k].fn && !own_placed[k] && free_k < 0) free_k = k;" in c
    assert "if (!own_placed[k]) own_challenge[k].folder[0] = 0;" in c
