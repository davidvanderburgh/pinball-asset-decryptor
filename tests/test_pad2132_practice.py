"""PAD-2132: practice mode on JJP, Spooky and Pinball Brothers. The rows' steps (core/practice.py), each runtime's
menu, practice ball and feed skip, the prebuilt Unity DLLs, pinHeck left out with its reason, and MODES.md."""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
UNITY = os.path.join(ROOT, "tools", "spooky_emu", "modes", "unity")
TITLES = ["scooby_doo", "beetlejuice", "halloween_78", "ultraman", "texas_chainsaw", "evil_dead"]

from pinball_decryptor.core import practice as P      # noqa: E402


def _src(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", errors="replace") as f:
        return f.read().replace("\r\n", "\n")


def test_row_steps():
    assert P.save_values() == list(range(0, 61, 5))
    assert P.quit_values() == list(range(0, 121, 5))
    assert P.QUIT_DEFAULT == 15 and P.QUIT_DEFAULT in P.quit_values()


def test_unity_runtime_uses_the_same_steps_and_keys():
    s = _src("tools", "spooky_emu", "modes", "unity", "PadModes.cs")
    assert "PrEn = 1, PrSave = 0, PrQuit = 15;" in s
    assert "Enumerable.Range(0, 25).Select(i => i * 5)" in s            # 0..120
    for k in ('"Practice Mode"', '"Practice Ball Save"', '"Practice Auto Quit"', "public static class Practice",
              '"FLIPPERS: CHOOSE" + (menu.Folders', "was a practice game - not posted", "Practice.GameStart(this)",
              "Practice.BallStart(this)", "Practice.Tick(this)"):
        assert k in s, k


@pytest.mark.parametrize("glue", ["glue_scooby.cs", "glue_bj.cs", "glue_pc.cs", "glue_ed.cs"])
def test_every_unity_glue_can_make_the_ball_the_last(glue):
    s = _src("tools", "spooky_emu", "modes", "unity", glue)
    assert "LastBall()" in s and "LastBallUndo()" in s


@pytest.mark.parametrize("title", TITLES)
def test_every_prebuilt_dll_carries_practice(title):
    with open(os.path.join(UNITY, "prebuilt", title, "PadModes.dll"), "rb") as f:
        data = f.read()
    flat = data.replace(b"\x00", b"")
    assert data[:2] == b"MZ"
    for s in (b"Practice Auto Quit", b"prquit = ", b"practice_row", b"not posted"):
        assert s in flat, (title, s)


def test_pb_runtime_menu_survives_to_the_game_start():
    """The menu tick runs before the game-start latch in the same tick: it must leave an open menu for
    pr_game_start to read the pick (the rig proof's first run played a normal game without it)."""
    s = _src("tools", "padvm", "pbmodes.h")
    assert 'if (PR.open && !in_game) pr_close(PL.open ? "the settings page opened" : "another menu");' in s
    assert s.index("pr_menu_tick(g);") < s.index("if (g && !PM.last_in_game) pr_game_start();")
    assert "the practice game is over (not posted, no high score)" in s


def test_pb_practice_game_is_one_ball():
    """Rig proof: the game copies balls per game at Start, so it is set to 1 while a pick shows, and the
    ball number is only ever raised (writing it back down served another ball)."""
    s = _src("tools", "padvm", "pbmodes.h")
    assert "static void pr_balls(int one)" in s
    assert "balls per game back to %d" in s
    assert "if (*PM.ball_up < *pr_game_balls)" in s
    assert "the ball save ends with the practice ball" in s


def test_pb_feed_and_jjp_feed_skip_practice():
    assert "practice" in _src("tools", "padvm", "pb_feed.h")
    assert "practice" in _src("tools", "jjp_emu", "jjp_feed.c")


def test_jjp_runtime():
    s = _src("tools", "jjp_emu", "jjpmodes.c")
    for k in ('picked - a practice game (ball save %d s, auto quit %d s)', "s with no flipper - the game ends",
              "FLIPPERS LIVE (%s): the ball plays till it drains"):
        assert k in s, k
    # GNR serves the ball some 15 s after the ball starts: the pick waits for a playfield switch (every
    # switch is heard while practice is on), 30 s at most, and the game's ball saver ends with it
    for k in ("static int pr_live_sw(int si)", "#define PR_WAIT_MS 30000", "every_switch_add();",
              "practice: the ball is on %s", "the ball save ends with the practice ball"):
        assert k in s, k
    for bad in ("strtol(", "sscanf(", "atoi("):          # glibc 2.38's __isoc23_ names are not in the image
        assert bad not in s, bad


def test_pinheck_is_left_out_with_a_reason():
    sys.path.insert(0, os.path.join(ROOT, "tools", "spooky_emu", "modes"))
    import mkspkmodes as M
    assert "pinheck" not in M.PRACTICE_ENGINES
    for e in ("proc", "freewpc", "unity", "godot"):
        assert e in M.PRACTICE_ENGINES


def test_modes_md_documents_it():
    s = _src("tools", "jjp_emu", "MODES.md")
    i = s.index("## Practice mode (PAD-2132)")
    sec = s[i:s.index("\n## ", i + 5)]
    for k in ("`practice = on`", "Practice Ball Save", "Practice Auto Quit", "not posted", "pinHeck", "Alien 4.1.2"):
        assert k in sec, k


@pytest.mark.parametrize("path,keys", [
    (("tools", "spooky_emu", "modes", "godot", "pad_modes.gd"),
     ('"Practice Auto Quit"', '"FLIPPERS: CHOOSE%s   START: PLAY   %d"', "_Game.balls_per_game = _Game.ball",
      "_Game.balls_per_game = pr_balls_old", "was a practice game - not posted")),
    (("tools", "spooky_emu", "modes", "proc", "padmodes_proc.py"),
     ('"Practice Auto Quit"', '"FLIPPERS: CHOOSE   START: PLAY"', "self.game.enable_flippers(False)",
      'self.game.balls_per_game = P["old_balls"]', "was a practice game - not posted")),
])
def test_godot_and_proc_runtimes(path, keys):
    s = _src(*path)
    for k in keys:
        assert k in s, k
