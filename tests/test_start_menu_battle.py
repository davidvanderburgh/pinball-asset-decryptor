"""Simon (2026-12-21: the Split Flipper Battle must be movable on the start menu map, as every outcome): the battle's
entry (and its tournament's) shows on the map while the battle is on, lands where the card would put it, and the card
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


def test_with_its_tournament_both_sit_in_the_battles_folder(project):
    _battle(project, tournament=True)
    tree = PMn.shown_tree(project)
    folder = tree[-1]
    assert folder["kind"] == "folder" and folder["name"] == "SPLIT FLIPPER KAIJU"     # battle_mode.c's 23 letters
    assert [(n["kind"], n["name"]) for n in folder["items"]] == [
        ("pmode", "SPLIT FLIPPER KAIJU BATTLE"), ("pmode", "BATTLE TOURNAMENT")]


def test_where_the_map_put_it_stays(project):
    _battle(project)
    PMn.save(project, [{"name": "TRAINING", "kind": "folder", "items": [
        {"name": "SPLIT FLIPPER KAIJU BATTLE", "kind": "pmode", "orig": "SPLIT FLIPPER KAIJU BATTLE"}]}], from_map=True)
    names = _names(PMn.shown_tree(project))
    assert names.count(("pmode", "SPLIT FLIPPER KAIJU BATTLE")) == 1
    training = [n for _p, n in PMn._walk(PMn.shown_tree(project)) if n["name"] == "TRAINING"][0]
    assert [n["name"] for n in training["items"]] == ["SPLIT FLIPPER KAIJU BATTLE"]


def test_the_folder_cut_matches_the_cards():
    assert PMn.battle_folder("SPLIT FLIPPER KAIJU BATTLE") == "SPLIT FLIPPER KAIJU"
    assert PMn.battle_folder("SHORT BATTLE") == "SHORT BATTLE"
    assert PMn.battle_folder("ABCDEFGHIJKLMNOPQRSTUVWXYZ") == "ABCDEFGHIJKLMNOPQRSTUVW"


def test_the_runtime_keeps_the_maps_place_when_the_operator_switches_it_back_on():
    with open(RUNTIME, encoding="utf-8") as f:
        c = f.read()
    assert "if (!own_challenge[k].fn && own_placed[k] && !own_challenge[k].stock && str_eq(own_key_of(k), name)) {" in c
    assert "if (!own_challenge[k].fn && !own_placed[k] && free_k < 0) free_k = k;" in c
    assert "if (!own_placed[k]) own_challenge[k].folder[0] = 0;" in c
