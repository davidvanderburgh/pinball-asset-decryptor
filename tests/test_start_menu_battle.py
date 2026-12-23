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


def test_with_its_tournament_the_two_are_in_a_folder(project):
    """Simon (2026-12-23): two ordinary entries in an ordinary folder, on the map and on the card."""
    _battle(project, tournament=True)
    for tree in (PMn.shown_tree(project), PMn.load(project)):
        assert _names(tree)[-3:] == [("folder", "SPLIT FLIPPER"), ("pmode", "SPLIT FLIPPER NORMAL"),
                                     ("pmode", "SPLIT FLIPPER TOURNAMENT")]
    got = _cfg(project, PMn.load(project))
    assert "place SPLIT FLIPPER|SPLIT FLIPPER NORMAL" in got and "place SPLIT FLIPPER|SPLIT FLIPPER TOURNAMENT" in got
    _battle(project, tournament=False)
    assert _names(PMn.shown_tree(project))[-1] == ("pmode", "SPLIT FLIPPER KAIJU BATTLE")


def _pmode(name):
    return {"name": name, "kind": "pmode", "orig": name, "items": []}


BATTLE, TOUR = "SPLIT FLIPPER KAIJU BATTLE", "BATTLE TOURNAMENT"


def _kept(project, tree, unused=(), **mark):
    data = staged_changes.load(project)
    data[PMn.STAGED_KEY] = dict({"v": PMn.LAYOUT_V, "tree": tree, "unused": list(unused)}, **mark)
    staged_changes.save(project, data)
    return _names(PMn.shown_tree(project))


def test_a_layout_kept_while_it_was_a_step_gets_the_tournament(project):
    """Such a layout never had it as an entry, or in Not used as the battle's step."""
    _battle(project, tournament=True)
    pair = [("pmode", "SPLIT FLIPPER NORMAL"), ("pmode", "SPLIT FLIPPER TOURNAMENT")]
    own = {"name": "TRAINING", "kind": "folder", "items": [_pmode(BATTLE), _pmode("MY MODE")]}
    for unused in ([], [_pmode(TOUR)]):
        assert _kept(project, [_pmode(BATTLE), _pmode("MY MODE")], unused, tour=True) == \
            [("folder", "SPLIT FLIPPER")] + pair + [("pmode", "MY MODE")]           # where the battle was
        assert _kept(project, [own], unused, tour=True) == [("folder", "TRAINING")] + pair + [("pmode", "MY MODE")]
        assert TOUR not in [n["orig"] for n in PMn.load_unused(project) if n["kind"] == "pmode"]
    named = dict(_pmode(BATTLE), name="KAIJU")
    assert ("pmode", "KAIJU") in _kept(project, [named], tour=True)                  # the owner's name stays
    assert _kept(project, [], [_pmode(BATTLE)], tour=True) == []                     # the battle left off: both are
    assert _unused(project).count("SPLIT FLIPPER TOURNAMENT") == 1


def test_a_layout_that_had_it_as_an_entry_keeps_it(project):
    _battle(project, tournament=True)
    own = {"name": "TRAINING", "kind": "folder", "items": [_pmode(BATTLE), _pmode(TOUR)]}
    for mark in ({}, {"tour": True}, {"tour": PMn.TOUR_SEEN}):
        assert _kept(project, [own], **mark) == [("folder", "TRAINING"), ("pmode", BATTLE), ("pmode", TOUR)]
    # the battle nowhere: it goes beside it
    assert _kept(project, [_pmode(TOUR)], tour=True) == [("pmode", "SPLIT FLIPPER NORMAL"), ("pmode", TOUR)]


def test_left_off_it_stays_off(project):
    _battle(project, tournament=True)
    PMn.save(project, [_pmode(BATTLE)], unused=[_pmode(TOUR)], from_map=True)
    assert _names(PMn.shown_tree(project)) == [("pmode", BATTLE)] and _unused(project).count(TOUR) == 1
    PMn.save(project, [_pmode(BATTLE)], unused=[], from_map=True)                     # deleted there: back in Not used
    assert _names(PMn.shown_tree(project)) == [("pmode", BATTLE)]
    assert _unused(project).count("SPLIT FLIPPER TOURNAMENT") == 1
    # ticked after a layout was kept without it: it is new, so it goes on
    _battle(project, tournament=False)
    data = staged_changes.load(project)
    data.pop(PMn.STAGED_KEY)
    staged_changes.save(project, data)
    PMn.save(project, [_pmode(BATTLE)], unused=[], from_map=True)
    _battle(project, tournament=True)
    assert _names(PMn.shown_tree(project))[0] == ("folder", "SPLIT FLIPPER")


# ---- Simon (2026-12-22: "check why the flipper tournament mode is not in the start menu"): the tournament in Not used,
# movable as every outcome; off the map it stays the battle's step ----------------------------------------------------
def _unused(project):
    return [n["name"] for n in PMn.load_unused(project)]


def _cfg(project, tree, unused=()):
    return PMn.arrange("", PMn.without_off_battle(project, PMn.clean(tree)), unused=list(unused),
                       keys=PMn.card_keys(project)).splitlines()


def test_not_used_lists_the_tournament_until_it_is_on(project):
    for raw, n in (({"on": False}, 1), ({"on": True}, 1), ({"on": True, "tournament": True}, 0)):
        _battle(project, **raw)
        assert _unused(project).count("SPLIT FLIPPER TOURNAMENT") == n, raw
    assert PMn.battle_entry(project) == {"name": "SPLIT FLIPPER KAIJU BATTLE", "on": True, "tournament": True,
                                         "tourney": "BATTLE TOURNAMENT"}


def test_the_owner_places_the_tournament_and_it_stays(project):
    _battle(project, tournament=True)
    tour = dict(_pmode("BATTLE TOURNAMENT"), name="BIG FIGHT")
    PMn.save(project, [{"name": "TRAINING", "kind": "folder", "items": [tour]}, _pmode("SPLIT FLIPPER KAIJU BATTLE")],
             unused=[], from_map=True)
    tree = PMn.shown_tree(project)
    assert _names(tree) == [("folder", "TRAINING"), ("pmode", "BIG FIGHT"), ("pmode", "SPLIT FLIPPER KAIJU BATTLE")]
    assert not [n for n in _unused(project) if "TOURNAMENT" in n]
    assert "place TRAINING|SPLIT FLIPPER TOURNAMENT|BIG FIGHT" in _cfg(project, tree)


def test_in_not_used_it_is_off_the_machine(project):
    _battle(project, tournament=True)
    assert "unplace SPLIT FLIPPER TOURNAMENT" in _cfg(project, [_pmode(BATTLE)], [_pmode(TOUR)])
    assert "unplace SPLIT FLIPPER NORMAL" in _cfg(project, [], [_pmode(BATTLE)])
    _battle(project, tournament=False)
    assert "unplace SPLIT FLIPPER KAIJU BATTLE" in _cfg(project, [], [_pmode(BATTLE)])


def test_the_card_and_the_battle_use_the_same_names(project):
    with open(os.path.join(os.path.dirname(RUNTIME), "battle_mode.c"), encoding="utf-8") as f:
        c = f.read()
    for name, words in (("SPLIT_FOLDER", PMn.SPLIT_FOLDER), ("NORMAL_WORDS", PMn.SPLIT_NORMAL),
                        ("TOURNEY_WORDS", PMn.SPLIT_TOURNEY)):
        assert '#define %s "%s"' % (name, words) in c


def test_the_map_scrolls_while_a_box_is_dragged():
    """Simon (2026-12-23): near the top or bottom of the map, over a box too (capture)."""
    with open(os.path.join(HERE, "..", "pinball_decryptor", "webui", "static", "js", "tabs", "practice_map.js"),
              encoding="utf-8") as f:
        assert 'document.addEventListener("dragover", onOver, true);' in f.read()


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
