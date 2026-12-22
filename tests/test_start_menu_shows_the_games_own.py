"""Simon (2026-12-22: "start menu should reflect the start menu on the game not something just made up - unused settings
should be docked or not there at all"; "we must be consistent with behaviour ... match the service menu system - this has
every possible setting listed"): with nothing switched on the map is the game's own menu, and Not used lists everything
else the start menu can have. The three entries are the emulator's on a Godzilla 1.17 card PAD wrote with no start menu
work: Stern lists the Time Attack only with a topper fitted."""
import types

import pytest

from pinball_decryptor.core import staged_changes
from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import practice_menu as P
from pinball_decryptor.plugins.stern import split_battle as SB

MODES = ["BATTLE VS EBIRAH", "BATTLE VS GIGAN"]


@pytest.fixture
def game(monkeypatch, tmp_path):
    """A Godzilla project with nothing switched on."""
    prof = types.SimpleNamespace(game_dir="godzilla_le")
    monkeypatch.setattr(CP, "project_title", lambda p, probe=False: prof)
    monkeypatch.setattr(CP, "title_refusal", lambda p: "")
    monkeypatch.setattr(CP, "load_characters", lambda p: {})
    monkeypatch.setattr(P, "_game_modes_safe", lambda p: list(MODES))
    monkeypatch.setattr(P, "game_has_comp", lambda p: True)
    monkeypatch.setattr(P, "game_challenges", lambda p: ["KING OF THE MONSTERS", "KING OF THE MONSTERS TIME ATTACK"])
    monkeypatch.setattr(P, "game_challenge_indexes", lambda p: [4, 5])
    monkeypatch.setattr(SB, "offered", lambda g: True)
    return str(tmp_path)


def names(tree):
    return [n["name"] for n in tree]


DOCK = ["KING OF THE MONSTERS TIME ATTACK", "GAME MODES", "FLIPPER TECHNIQUES", "CO-OP PLAY", "TEAM PLAY"]


def test_the_map_is_the_games_own_menu_and_not_used_has_the_rest(game):
    tree = P.load(game)
    assert [(n["name"], n["kind"], n["game"]) for n in tree] == [
        ("STANDARD", "coop", "own"), ("COMPETITION", "coop", "comp"), ("CHALLENGE", "coop", "chal0")]
    dock = P.load_unused(game)
    assert names(dock)[:5] == DOCK and len(dock) == 6 and dock[5]["kind"] == "pmode"      # the battle, last
    assert names(dock[1]["items"]) == MODES
    assert P.shown_tree(game) == tree                    # a battle that is off is not put on the map
    assert P.screen(game)["topper_game"] == "chal1" and P.screen(game)["battle"]["on"] is False


def test_what_is_switched_on_leaves_not_used(game, monkeypatch):
    monkeypatch.setattr(P, "_practice_on", lambda p: True)
    monkeypatch.setattr(P, "_flipper_on", lambda p: True)
    assert names(P.load(game))[3:] == ["GAME MODES", "FLIPPER TECHNIQUES"]
    assert names(P.load_unused(game))[:3] == ["KING OF THE MONSTERS TIME ATTACK", "CO-OP PLAY", "TEAM PLAY"]
    monkeypatch.setattr(P, "_practice_on", lambda p: False)      # the lengths need Practice Mode too
    assert names(P.load(game)) == ["STANDARD", "COMPETITION", "CHALLENGE"]


def test_what_pad_lists_there_is_not_kept(game, monkeypatch):
    P.save(game, P.load(game)[:2], P.load_unused(game), from_map=True)
    raw = staged_changes.load(game)[P.STAGED_KEY]
    assert not any(n.get("auto") for n in raw.get("unused") or []) and not raw.get("coop_added")
    assert "KING OF THE MONSTERS" in names(P.load_unused(game))  # an entry taken off and deleted can still be had
    monkeypatch.setattr(P, "_practice_on", lambda p: True)       # switched on later: on the kept map by itself
    assert names(P.load(game)) == ["STANDARD", "COMPETITION", "GAME MODES"]
    assert "GAME MODES" not in names(P.load_unused(game))


def test_a_box_placed_before_it_is_switched_on_stays_where_it_is(game, monkeypatch):
    dock = P.load_unused(game)
    P.save(game, [dock[1]] + P.load(game) + [dock[3]], dock[:1] + dock[2:3] + dock[4:], from_map=True)
    monkeypatch.setattr(P, "_practice_on", lambda p: True)
    assert names(P.load(game)) == ["GAME MODES", "STANDARD", "COMPETITION", "CHALLENGE", "CO-OP PLAY"]
    assert not any(n.get("auto") for n in P.load(game))
    assert "CO-OP PLAY" not in names(P.load_unused(game)) and "TEAM PLAY" in names(P.load_unused(game))


def test_the_topper_unlock_lists_the_time_attack(game):
    data = staged_changes.load(game)
    data["topper"] = {"unlocked": True}
    staged_changes.save(game, data)
    assert names(P.load(game))[2:] == ["KING OF THE MONSTERS", "KING OF THE MONSTERS TIME ATTACK"]
    assert "KING OF THE MONSTERS TIME ATTACK" not in names(P.load_unused(game))


def test_what_is_docked_never_reaches_the_card(game):
    text = "mode\tbattle 1\tBATTLE VS EBIRAH\n"
    out = P.arrange(text, P.load(game), unused=P.load_unused(game))
    assert "chal" not in out and "|CO-OP PLAY|" not in out and "unplace" not in out
    assert "coopgame |CHALLENGE|8|1" in out
