"""Simon (2026-12-16: "Yes, do them"): the game's own STANDARD and CHALLENGE take the folders' style drop-down - a style
turns one into a folder of the map's own (its entries play the game's STANDARD or a challenge of its own), put where the
game's entry stood (``ours_pos``); "As the game has it" puts the game's entry back."""
import os

import pytest

from pinball_decryptor.plugins.stern import coop_play as CP
from pinball_decryptor.plugins.stern import practice_menu as P

ROOT = os.path.join(os.path.dirname(__file__), "..")
SRC = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk", "pad_mode_runtime.c")
JS = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs", "practice_map.js")


@pytest.fixture
def game(monkeypatch, tmp_path):
    """A project with co-op's characters, every style of Standard and Normal only for the challenges, and two challenges."""
    monkeypatch.setattr(CP, "load", lambda p: True)
    monkeypatch.setattr(CP, "load_characters", lambda p: {"pick": True, "list": ["x"]})
    monkeypatch.setattr(CP, "load_grid", lambda p: sum(CP.grid_bit("standard", st) for st in CP.STYLES_DEFAULT)
                        | CP.grid_bit("challenge", "normal"))
    monkeypatch.setattr(P, "game_challenges", lambda p: ["KING OF THE MONSTERS", "KING OF THE MONSTERS TIME ATTACK"])
    monkeypatch.setattr(P, "game_challenge_indexes", lambda p: [4, 5])
    monkeypatch.setattr(P, "own_words_now", lambda p: {})
    return str(tmp_path)


def test_standard_and_challenge_as_folders(game):
    f = P.own_folders(game)
    std, ch = f["STANDARD"], f["CHALLENGE"]
    assert std["from"] == "STANDARD" and std["caption"] == "STANDARD" and std["kind"] == "folder"
    assert [(n["name"], n["game"], n["coop_style"]) for n in std["items"]] == [
        ("STANDARD NORMAL", "own", "normal"), ("STANDARD CHARACTERS", "own", "characters"),
        ("STANDARD ENHANCED", "own", "enhanced")]
    assert [(n["name"], n["game"]) for n in ch["items"]] == [("KING OF THE MONSTERS", "chal0"),
                                                             ("KING OF THE MONSTERS TIME ATTACK", "chal1")]


def test_a_hidden_challenge_is_left_out_and_no_styles_is_one_entry(game, monkeypatch):
    monkeypatch.setattr(CP, "load_characters", lambda p: {"pick": False, "list": []})
    f = P.own_folders(game, {"chal_hide": ["5"]})
    assert [n["name"] for n in f["STANDARD"]["items"]] == ["STANDARD"]
    assert [n["name"] for n in f["CHALLENGE"]["items"]] == ["KING OF THE MONSTERS"]


def test_the_card_lines(game):
    tree = P.clean([P.own_folders(game)["STANDARD"], P.own_folders(game)["CHALLENGE"]])
    assert tree[0]["from"] == "STANDARD"                                     # kept through clean
    out = P.arrange("", tree, opts={"own_hide": ["STANDARD", "CHALLENGE"], "ours_pos": 0}).splitlines()
    # Simon (2026-12-17): PAD draws the whole start menu - the folders stand where the tree has them, no own_hide or
    # ours_pos lines any more
    assert "takeover" in out and not any(ln.startswith(("ours_pos", "own_hide", "own_order")) for ln in out)
    assert "coopgame STANDARD|STANDARD CHARACTERS|7|2" in out
    assert "coopgame CHALLENGE|KING OF THE MONSTERS TIME ATTACK|9|1" in out


def test_the_game_s_own_games_are_not_co_op_games(game):
    tree = P.clean([P.own_folders(game)["STANDARD"]])
    assert not P.has_coop_games(tree)                                        # co-op's own entries still become folders
    assert P.clean_options({"ours_pos": 3})["ours_pos"] == 3
    assert P.clean_options({"ours_pos": 99})["ours_pos"] is None and P.clean_options({"ours_pos": True})["ours_pos"] is None


def test_the_map_turns_them_into_folders_and_back():
    # Simon (2026-12-17: "create this lot from scratch and replace the Stern system"): the game's entries are entries of
    # the tree (practice_menu.takeover_tree), so the map has no "As the game has it" switch nor an ours_pos of its own
    js = open(JS, encoding="utf-8").read()
    assert "ownToFolder" not in js and "folderToOwn" not in js
    assert "As the game has it" not in js and "ours_pos" not in js


def test_the_runtime_plays_the_game_s_own_games():
    src = open(SRC, encoding="utf-8").read()
    assert "#define FRAME_GAME_KIND 7u" in src and "FRAME_COOP_STOCK - 68" in src
    assert "static void frame_game_pick(unsigned *gpm, long slot_flag)" in src
    assert "frame_game_pick(gpm, flag);" in src and "frame_game_unpick(" in src
    assert 'str_starts(p, "ours_pos ")' in src and "MODE CHALLENGE moved up to entry" in src
    begin = src.split("static void frame_coop_begin(void)")[1][:2500]
    assert "tm.own = own;" in begin and "smn.go_style = sty_grid_style(own, style);" in begin
