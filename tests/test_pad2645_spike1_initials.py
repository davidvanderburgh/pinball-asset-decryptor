"""PAD-2645: the Spike 1 score feed asks the players whether to send, and for their initials, after each game."""
import json
import os
import re
import shutil
import subprocess
import sys
import types

import pytest

from pinball_decryptor.plugins.stern import score_feed as SF
from pinball_decryptor.plugins.stern import spike1_score_feed as F
from pinball_decryptor.plugins.stern import spike1_video_modes as S1V

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S1 = os.path.join(REPO, "tools", "padvm", "s1")
ENGINE = os.path.join(REPO, "pinball_decryptor", "core", "video_mode", "engine")

on_linux = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="needs gcc on Linux")


# ---- the machine's code ----------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    exe = str(tmp_path_factory.mktemp("initials") / "harness")
    subprocess.run(["gcc", "-O1", "-Wall", "-Werror", "-Wno-unused-function", "-I", S1, "-I", ENGINE, "-o", exe,
                    os.path.join(REPO, "tests", "s1_initials_harness.c"), "-lutil"], check=True)
    return exe


@pytest.fixture
def machine(harness, tmp_path):
    def run(*words):
        out = subprocess.run([harness, *words], check=True, capture_output=True, text=True, timeout=60, cwd=tmp_path).stdout
        assert "LEAKS 0" in out and "NO PAGE" not in out and "PAGE STILL UP" not in out, out
        run.sent = [json.loads(x) for x in re.findall(r"(?m)^\{.*\}$", out)]
        return out
    return run


JIM = "r" * 9 + "s" + "l" + "s" + "r" * 4 + "s"


@on_linux
def test_yes_sends_each_player_then_the_whole_game(machine):
    machine("s=500,70", "k=s" + JIM + "rsss", "over", "read")
    one, two, game = machine.sent
    assert (one["event"], one["player"], one["score"], one["initials"]) == ("player_score", 1, 500, "JIM")
    assert (two["event"], two["player"], two["score"], two["initials"]) == ("player_score", 2, 70, "BBB")
    assert "event" not in game and game["names"] == ["JIM", "BBB"]
    for r in machine.sent:
        assert r["source"] == "PAD score feed" and r["scores"] == [500, 70] and r["players"] == 2
        assert r["game_number"] == 1 and r["time"] == one["time"]
    assert list(game) == list(json.loads(F.contract("", True)["body"]))
    assert set(one) == set(F.PLAYER_SAMPLE)


@on_linux
def test_four_players_are_all_sent(machine):
    machine("s=1,2,3,4", "k=s" + "sss" * 4, "over", "read")
    assert [r.get("player") for r in machine.sent] == [1, 2, 3, 4, None]
    assert machine.sent[-1]["names"] == ["AAA"] * 4


@on_linux
@pytest.mark.parametrize("keys", ["ls", "lls", "lrls", "", "r"])
def test_no_or_no_answer_sends_nothing(machine, keys):
    out = machine("s=500", "k=" + keys, "over", "read")
    assert machine.sent == [] and "game 1 is not to be sent" in out
    # the harness presses Start once more when the asking is over: that one is the game's, and no other
    assert out.count("THE GAME SEES START") == 1 and out.index("TOOK") < out.index("THE GAME SEES START")


@on_linux
@pytest.mark.parametrize("keys", ["rs", "lrs", "rrs"])
def test_the_right_flipper_picks_yes(machine, keys):
    machine("s=500", "k=" + keys + "sss", "over", "read")
    assert machine.sent[0]["initials"] == "AAA"


W, H = 128, 32


def _sent(folder):
    data = (folder / "pictures.bin").read_bytes()
    return [data[i:i + W * H] for i in range(0, len(data), W * H)]


def _box(pic, x0, x1, y0, y1):
    """The lit dots of that part of the panel: their box and their shades."""
    at = [(x, y, pic[y * W + x]) for y in range(y0, y1) for x in range(x0, x1) if pic[y * W + x]]
    return (min(a[0] for a in at), min(a[1] for a in at), max(a[0] for a in at), max(a[1] for a in at)), {a[2] for a in at}


@on_linux
def test_yes_and_no_are_as_small_as_the_rest_and_yes_is_on_the_right(machine, tmp_path):
    machine("s=500", "pictures", "k=ls", "over")
    pics = _sent(tmp_path)
    title = _box(pics[0], 0, W, 0, 8)[0]
    for pic, no, yes in ((pics[0], 4, 15), (pics[-1], 15, 4)):
        left, right = _box(pic, 0, 64, 9, 19), _box(pic, 64, W, 9, 19)
        assert (left[1], right[1]) == ({no}, {yes})
        for box, _shades in (left, right):
            assert box[3] - box[1] == title[3] - title[1]                          # as tall as SEND SCORES?
        assert right[0][2] - right[0][0] > left[0][2] - left[0][0]                 # three letters on the right, two left
        line = _box(pic, 0, W, 19, 24)[0]
        assert line[0] >= 64 if yes == 15 else line[2] < 64                        # the line is under the one picked


@on_linux
@pytest.mark.parametrize("words", [["s=500,70", "k=s" + JIM + "Rsss"], ["s=500", "k="], ["s=500", "k=lrlrs"], ["s=500", "k=s"],
                                   ["s=500", "die", "k=l"]])
def test_every_picture_is_sent_three_times_or_more(machine, tmp_path, words):
    """PAD-2700: an aftermarket color display knows a picture by seeing it again."""
    machine(words[0], "pictures", *words[1:], "over")
    runs, last = [], None
    for pic in _sent(tmp_path):
        if pic == last:
            runs[-1] += 1
        else:
            runs.append(1)
        last = pic
    assert len(runs) > 3 or "die" in words
    assert min(runs) >= 3, runs


@on_linux
def test_a_player_who_types_nothing_is_sent_without_initials(machine):
    out = machine("s=500", "k=s", "over", "read")
    assert machine.sent[0]["initials"] == "" and "names" not in machine.sent[1]
    assert 30 <= int(re.search(r"TOOK (\d+)", out).group(1)) <= 34


@on_linux
def test_what_was_typed_before_the_time_ran_out_counts(machine):
    machine("s=500", "k=srs", "over", "read")
    assert machine.sent[0]["initials"] == "B"


@on_linux
def test_a_letter_is_taken_back(machine):
    machine("s=500", "k=s" + "rs" + "lls" + "rsss", "over", "read")            # B, back to it, C, C, C
    assert machine.sent[0]["initials"] == "CCC"


@on_linux
def test_spaces_and_digits(machine):
    machine("s=500", "k=s" + "ls" + "ls" + "s", "over", "read")              # space, 9, 9
    assert machine.sent[0]["initials"] == " 99"


@on_linux
def test_a_held_flipper_runs_through_the_letters(machine):
    machine("s=500", "k=sRsss", "over", "read")
    assert "D" <= machine.sent[0]["initials"][0] <= "J"


@on_linux
def test_a_bouncing_flipper_moves_one_letter(machine):
    machine("s=500", "k=sb-sss", "over", "read")
    assert machine.sent[0]["initials"] == "BBB"


@on_linux
def test_a_high_score_is_not_asked_twice(machine):
    out = machine("s=500,70", "hs=1:KAT", "k=s" + "sss", "over", "read")
    assert "HIGH SCORE player 1 KAT" in out
    assert [r.get("initials") for r in machine.sent] == ["KAT", "AAA", None]


@on_linux
def test_a_practice_game_sets_no_high_score_and_asks_nobody(machine):
    out = machine("practice", "s=500,70", "hs=1:KAT", "k=s" + "sss", "over", "read")
    assert "HIGH SCORE" not in out and machine.sent == [] and "TOOK 0 s" in out


@on_linux
def test_high_score_letters_cannot_break_the_line(machine):
    machine("s=500", 'hs=1:A"\\', "k=s", "over", "read")
    assert machine.sent[0]["initials"] == "A"


@on_linux
def test_start_held_since_before_the_question_is_no_answer(machine):
    machine("s=500", "early", "k=ls", "over", "read")
    assert machine.sent == []


@on_linux
def test_the_game_stopping_it_gives_the_buttons_back(machine):
    out = machine("s=500", "die", "over", "read", "s=600", "k=s" + "sss", "over", "read")
    assert "the game ended the asking" in out
    assert [r.get("player") for r in machine.sent] == [1, None] and machine.sent[0]["score"] == 600


@on_linux
def test_buttons_not_found_sends_as_before(machine):
    out = machine("nobuttons", "s=500", "over", "read")
    assert "nobody is asked" in out and len(machine.sent) == 1 and "event" not in machine.sent[0]


@on_linux
def test_the_operator_row_is_on_and_is_kept(machine, tmp_path):
    out = machine("menu", "set=0", "menu", "s=500", "over", "read")
    assert "MENU 10-50 and 100-100 title 7 value 1 default 1 type 9 stock 5 1" in out
    assert "MENU 10-50 and 100-100 title 7 value 0" in out
    assert len(machine.sent) == 1 and "event" not in machine.sent[0] and "names" not in machine.sent[0]
    assert (tmp_path / "row.cfg").read_text() == "initials 0\n" and not (tmp_path / "row.cfg.new").exists()
    out = machine("menu", "s=500", "over", "set=1", "k=s", "over", "read")                  # after a restart
    assert "value 0" in out and [r.get("event") for r in machine.sent] == [None, "player_score", None]


# ---- the build -------------------------------------------------------------------------------------------------------
def test_the_tick_reaches_the_program_and_off_leaves_it_out():
    base = dict(S1V.NO_WIRING)
    on = S1V.data_header("x", "x", b"", b"", 0, [], (1, 0), base, {"ask": 9}, feed={"game": "g", "port": "p", "initials": True})
    off = S1V.data_header("x", "x", b"", b"", 0, [], (1, 0), base, {"ask": 9}, feed={"game": "g", "port": "p"})
    assert "#define S1_FEED_INITIALS 1" in on and "#define S1_FEED_ROW_TYPE 9" in on
    assert "#define S1_FEED_INITIALS 0" in off


def test_every_hook_is_a_function_of_the_blob():
    with open(os.path.join(S1, "s1_initials.h"), encoding="utf-8") as f:
        src = f.read()
    for hook in S1V.ASK_HOOKS:
        assert re.search(r"\b%s\(" % hook.split("=")[1], src), hook


def test_one_thread_sends_the_reports():
    """The game's thread draws and the panel's thread writes: with both at the sender, Primus sent a report twice."""
    with open(os.path.join(S1, "padvm_s1.c"), encoding="utf-8") as f:
        src = f.read()
    calls = re.findall(r"#if (.*?)(?:/\*.*\*/)?\n\s*feed_tick\(\);", src)
    assert [c.strip() for c in calls] == ["S1_SCOREFEED && !S1_FEED_INITIALS"] * 2 + ["S1_FEED_INITIALS"]
    assert src.count("feed_tick();") == 3


# ---- the app ---------------------------------------------------------------------------------------------------------
def test_the_tick_is_kept_beside_the_address(tmp_path):
    p = str(tmp_path)
    assert F.initials_on(p) is False and F.initials_on("") is False
    SF.save(p, True, "http://192.168.1.50:8080/scores")
    assert F.save_initials(p, True) is False
    SF.save_live(p, True)
    SF.save(p, False)
    assert F.initials_on(p) and SF.live_on(p) and SF.own(p) == (False, "http://192.168.1.50:8080/scores")
    assert F.save_initials(p, False) is True and SF.live_on(p)


def test_the_contract_shows_the_reports_only_when_asked():
    plain, asked = F.contract(""), F.contract("", True)
    assert plain["live"] is None and "names" not in plain["body"]
    assert json.loads(asked["body"])["names"] == F.NAMES
    assert json.loads(asked["live"]["body"])["event"] == "player_score"
    assert asked["live"]["title"]


def test_the_network_tab_sets_it(tmp_path):
    from pinball_decryptor.webui.tabs import modes as M
    said, shown = [], []
    tab = types.SimpleNamespace(_project_feed=lambda: F, _title_feed=lambda: None, project=lambda: str(tmp_path), _say=said.append,
                                _publish_feed=shown.append)
    set_it = M.ModesTab.set_score_feed_initials
    set_it = getattr(set_it, "__wrapped__", set_it)
    assert set_it(tab, True) and F.initials_on(str(tmp_path)) and shown == [str(tmp_path)]
    tab._project_feed = lambda: SF                          # Spike 2 has no such tick
    assert set_it(tab, True) is False


# ---- what PAD's own pages make of the reports ------------------------------------------------------------------------
def _reports():
    plain = json.loads(F.contract("", True)["body"])
    return plain, json.loads(F.contract("", True)["live"]["body"])


def test_a_players_report_is_not_a_game_being_played():
    from pinball_decryptor.core import league, phone_page
    whole, player = _reports()
    board = phone_page.ScoreBoard()
    assert board.take("a", player) and board.view() == phone_page.ScoreBoard().view()
    board.take("a", whole)
    before = board.view()
    assert board.take("a", player) and board.view() == before
    night = league.Night()
    assert night.take("a", player) == ("", None) and not night._alive


def test_the_tv_page_shows_the_initials():
    from pinball_decryptor.core import live_pages
    whole, player = _reports()
    records = live_pages.Records(today=lambda: "2026-12-28")
    assert not records.heard("a", player) and records.heard("a", whole)
    top = records.view()["today"][0]["top"]
    assert sorted(p["who"] for p in top) == sorted(F.NAMES[:whole["players"]])
