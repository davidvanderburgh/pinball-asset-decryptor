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


# Simon (2026-12-23: "All settings even when off must be available"): each on its own, none inside a folder
LENGTHS = ["10 MINUTES", "5 MINUTES", "1 MINUTE"]
TEAMS = ["TEAM PLAY 2 VS 2", "TEAM PLAY 2 VS 1", "TEAM PLAY 3 VS 1"]


def test_the_map_is_the_games_own_menu_and_not_used_has_the_rest(game):
    tree = P.load(game)
    assert [(n["name"], n["kind"], n["game"]) for n in tree] == [
        ("STANDARD", "coop", "own"), ("COMPETITION", "coop", "comp"), ("CHALLENGE", "coop", "chal0")]
    dock = P.load_unused(game)
    assert names(dock)[:-2] == ["KING OF THE MONSTERS TIME ATTACK"] + MODES + LENGTHS + ["CO-OP PLAY"] + TEAMS + ["ENHANCED STANDARD"]
    assert [n["kind"] for n in dock[-2:]] == ["pmode", "pmode"]   # the battle, then its tournament, last
    assert dock[-1]["name"] == "SPLIT FLIPPER TOURNAMENT" and not any(n["items"] for n in dock)
    assert P.shown_tree(game) == tree                    # a battle that is off is not put on the map
    assert P.screen(game)["topper_game"] == "chal1" and P.screen(game)["battle"]["on"] is False


def test_what_is_switched_on_leaves_not_used(game, monkeypatch):
    monkeypatch.setattr(P, "_practice_on", lambda p: True)
    monkeypatch.setattr(P, "_flipper_on", lambda p: True)
    assert names(P.load(game))[3:] == ["GAME MODES", "FLIPPER TECHNIQUES"]
    assert names(P.load_unused(game))[:5] == ["KING OF THE MONSTERS TIME ATTACK", "CO-OP PLAY"] + TEAMS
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
    modes = {"name": "GAME MODES", "kind": "folder", "items": [n for n in dock if n["kind"] == "mode"]}
    coop = next(n for n in dock if n["name"] == "CO-OP PLAY")
    P.save(game, [modes] + P.load(game) + [coop], [n for n in dock if n["kind"] != "mode" and n is not coop], from_map=True)
    monkeypatch.setattr(P, "_practice_on", lambda p: True)
    assert names(P.load(game)) == ["GAME MODES", "STANDARD", "COMPETITION", "CHALLENGE", "CO-OP PLAY"]
    assert not any(n.get("auto") for n in P.load(game))
    assert "CO-OP PLAY" not in names(P.load_unused(game)) and TEAMS[0] in names(P.load_unused(game))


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


@pytest.mark.parametrize("coop_on", (False, True))
def test_a_placed_co_op_box_is_on_the_card_only_with_co_op_on(game, monkeypatch, tmp_path, coop_on):
    """PR #103 review: a card with no coop.cfg reads as co-op always on, so with co-op off the machine listed the
    CO-OP PLAY box the map shows dimmed (emulator, Godzilla LE 1.17)."""
    import os

    from pinball_decryptor.plugins.stern import engine as E
    from pinball_decryptor.plugins.stern import mode_select as MS
    dock = P.load_unused(game)
    coop = {"name": "CO-OP PLAY", "kind": "folder", "items": [n for n in dock if n["name"] == "CO-OP PLAY"]}
    P.save(game, P.load(game) + dock[:1] + [coop], [n for n in dock[1:] if n not in coop["items"]], from_map=True)
    if coop_on:
        data = staged_changes.load(game)
        data[CP.STAGED_KEY] = {"on": True}
        staged_changes.save(game, data)
    monkeypatch.setattr(MS, "write_font", lambda p: False)
    monkeypatch.setattr(MS, "reset_of", lambda elf: {})
    monkeypatch.setattr(P, "own_words_now", lambda p: {})
    monkeypatch.setattr(P, "comp_flag_of", lambda elf: 0)
    ports = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "tools", "spike2_emu", "modes", "sdk", "ports")
    menu = types.SimpleNamespace(setting=types.SimpleNamespace(live=0x1000), ok=True, no_practice=True,
                                 log=lambda *a: None)
    path = E._mode_select_cfg(menu, str(tmp_path / "work"), os.path.join(ports, "godzilla_le-1.17.port"),
                              game_elf=b"x", project=game)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert "coopgame |CHALLENGE|8|1" in text and "coopgame |KING OF THE MONSTERS TIME ATTACK|9|1" in text
    assert ("CO-OP PLAY" in text) is coop_on


def test_every_game_the_drop_down_offers_is_on_the_map_or_in_not_used(game):
    """Simon (2026-12-23: "All settings even when off must be available"): Enhanced Standard was only in a box's own
    drop-down."""
    there = {n["game"] for n in P.load(game) + P.load_unused(game) if n["kind"] == "coop"}
    assert {g for g, _label in P.screen(game)["coop_games"]} <= there


def test_only_a_blank_entry_picks_its_game():
    """Simon (2026-12-23: "Why do we have this drop down?"): one that plays something is swapped from Not used."""
    import os
    js = open(os.path.join(os.path.dirname(P.__file__), "..", "..", "webui", "static", "js", "tabs", "practice_map.js"),
              encoding="utf-8").read()
    pick = js[js.index("function PlaysPick("):js.index("function TimeChip(")]
    assert '${n.kind === "hold" ? html`<select class="mm-val" value="" title=${tip}' in pick
    assert pick.count("<select") == 3 and "Start on it plays: ${playsWord(n, scr)}." in js
