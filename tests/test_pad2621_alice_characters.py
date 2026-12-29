"""PAD-2621: co-op characters on Alice's Adventures in Wonderland, picked with the flippers, and PAD-2496's options on
every American Pinball and Dutch Pinball game."""
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in ("tools/dp_emu/modes", "tools/spooky_emu/modes"):
    sys.path.insert(0, os.path.join(ROOT, *p.split("/")))
import mkaaiwmodes as AW  # noqa: E402
import mkspkmodes as MS  # noqa: E402

KEYS = ("handicap", "handicap_levels", "handicap_ball_save", "coop", "awards", "characters", "character1", "character8")
DP = os.path.join(ROOT, "pinball_decryptor", "plugins", "dp")


def test_every_american_and_dutch_pinball_game_takes_every_option():
    from pinball_decryptor.plugins import title_store
    seen = []
    for maker in ("ap", "dp"):
        for label in (t["label"] for t in title_store.store(maker).titles()):
            assert not set(KEYS) - set(title_store.form(maker, label)), (maker, label)
            seen.append(label)
    assert "AAIW" in seen and "big_lebowski-1.15" in seen and len(seen) >= 10


def test_a_game_that_keeps_its_screen_still_says_no():
    spike1 = {"engine": "padrules", "host": "s1"}
    assert {"awards", "characters", "handicap_ball_save"} <= MS.keys_not_here(spike1)
    assert not set(KEYS) & set(AW.keys_not_here(AW.load_port()))


def _mode(tmp_path, name, more=""):
    (tmp_path / ("%s.mode" % name)).write_text(
        "name = %s\nstart = inlane_left_rollover\nstart_count = 1\nshots = pop_bumper_top\npoints = 10000\nseconds = 20\n%s"
        % (name, more), encoding="utf-8")


def _lines(tmp_path, title):
    (tmp_path / "title.cfg").write_text("game = x\n" + title, encoding="utf-8")
    data = AW.data(str(tmp_path), AW.load_port())
    return data[data.index(b"PRC1") + 4:].rstrip(b"\0").decode().split("\n") if b"PRC1" in data else []


def test_the_lines_the_build_writes(tmp_path):
    _mode(tmp_path, "a")
    _mode(tmp_path, "b", "use_handicap = no\n")
    assert _lines(tmp_path, "coop = on\ncharacters = on\ncharacter1 = Alice | double_points | Down we go\ncharacter3 = Hatter\n") == [
        "characters on", "character1 ALICE | double_points | Down we go", "character2 HATTER | none | ", "fixed 1"]
    usual = _lines(tmp_path, "coop = teams\ncharacters = on\n")
    assert len(usual) == 6 and usual[1] == "character1 THE CLOCK | more_time | Modes last longer"
    assert _lines(tmp_path, "characters = on\n") == []                       # they need co-op


def test_the_flippers_come_from_the_port():
    ids = AW.load_port()["switch_ids"]
    text = AW.title_h()
    assert "#define AAIW_LEFT %d\n" % ids["left_flipper"] in text and "#define AAIW_RIGHT %d\n" % ids["right_flipper"] in text


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs Linux gcc")
def test_two_players_pick_and_play(tmp_path):
    (tmp_path / "aaiw_title.h").write_text(AW.title_h(), encoding="utf-8")
    exe = str(tmp_path / "alice")
    subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-variable",
                    "-I", str(tmp_path), "-I", DP, "-I", os.path.join(ROOT, "tools", "padvm"), "-I", os.path.join(ROOT, "tools", "jjp_emu"),
                    "-o", exe, os.path.join(ROOT, "tests", "aaiw_characters_harness.c"), "-ldl", "-lpthread", "-lm"], check=True)
    got = subprocess.run([exe, "characters on\nfixed 1"], check=True, capture_output=True, text=True).stdout.splitlines()
    how = "Press both flippers to pick | 2"
    assert got == [
        "one player:  |  |  | 0",
        "no character: 40 s 4 shots save 3",
        "opened with a flipper held: <  THE CLOCK  > | PLAYER 1: MODES LAST LONGER | " + how,
        "let go: <  THE CLOCK  > | PLAYER 1: MODES LAST LONGER | " + how,
        "back: <  THE GUARD  > | PLAYER 1: LONGER BALL SAVE | " + how,
        "on twice: <  THE ACE  > | PLAYER 1: MODES NEED FEWER SHOTS | " + how,
        "both: THE ACE | PLAYER 1: MODES NEED FEWER SHOTS |  | 2",
        "picked 1",
        "ace: 40 s 3 shots save 3",
        "ace, use_handicap = no: 20 s 8 shots save 0",
        "later: THE ACE | PLAYER 1: MODES NEED FEWER SHOTS |  | 0",
        "player 2: <  THE CLOCK  > | PLAYER 2: MODES LAST LONGER | " + how,
        "launched: THE STAR | PLAYER 2: MODES SCORE DOUBLE |  | 2",        # player 1 has the ace: it is not offered
        "picked 2",
        "star: paid 2000, the mode's total 2000",
        "time is up: THE CLOCK | PLAYER 1: MODES LAST LONGER |  | 2",
        "clock: 50 s 4 shots save 3",
        "clock, use_handicap = no: 20 s 8 shots save 0",
        "after a tilt: 0 -1",
        "picked THE GUARD",
        "own save 10",
        "hint after: ''"]
