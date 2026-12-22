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
    """PAD-2078 round 20: the tournament is a step of the battle's entry, so the map has the battle alone."""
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
    PMn.save(project, [own], unused=[tour], from_map=True)
    assert "BATTLE TOURNAMENT" not in [n for _k, n in _names(PMn.shown_tree(project) + PMn.load_unused(project))]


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
