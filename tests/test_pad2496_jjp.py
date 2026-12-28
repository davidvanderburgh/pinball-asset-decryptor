"""PAD-2496 on Jersey Jack: the awards that end a co-op or teams game, its characters, and a handicap level's own ball
save. The real runtime (jjpmodes.c with jjp_cards.c) around a scripted game (tests/jjp_rules_harness.c)."""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs Linux gcc")
MODE = ("name = Alpha\nseconds = 20\npoints = 1000\nstart = switch_ramp_enter\nshots = switch_lane\ncomplete = 4\n"
        "complete_points = 0\n")


@pytest.fixture(scope="module")
def host(tmp_path_factory):
    out = str(tmp_path_factory.mktemp("host") / "host")
    vm = os.path.join(ROOT, "pinball_decryptor", "core", "video_mode", "engine")
    subprocess.run(["gcc", "-O1", "-w", "-std=gnu11", "-rdynamic", "-I" + vm, "-o", out,
                    os.path.join(HERE, "jjp_rules_harness.c"), os.path.join(vm, "vm_engine.c"), "-ldl", "-lpthread", "-lm"],
                   check=True)
    return out


@pytest.fixture
def play(host, tmp_path):
    def run(title, script, mode=MODE):
        d = tmp_path / "modes"
        d.mkdir(exist_ok=True)
        (d / "alpha.mode").write_text(mode)
        (d / "title.cfg").write_text(title)
        r = subprocess.run([host, str(d)], input="\n".join(s.strip() for s in script.split(";")) + "\n", text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60,
                           env=dict(os.environ, JJP_MODS_LOG="/dev/stdout", JJP_MODS_PERM=str(tmp_path)))
        assert r.returncode == 0, r.stdout[-3000:]
        return r.stdout
    return run


def in_order(log, *lines):
    at = 0
    for s in lines:
        k = log.find(s, at)
        assert k >= 0, "%r missing (in order) in:\n%s" % (s, log[-5000:])
        at = k + len(s)


CO = "coop = on\ncharacters = on\n"


def test_each_player_picks_and_the_ability_counts(play):
    log = play(CO, "coop 2; wait 50; state 5; wait 200; right; press dswitch_start; press dswitch_action_button; wait 100; "
                   "launched; sw switch_ramp_enter; wait 200; state 4; player 2; wait 100; state 5; wait 200; launched; "
                   "wait 200; sw switch_ramp_enter; wait 200")
    in_order(log, "characters: player 1 picks from 4", "press dswitch_start: the game's", "press dswitch_action_button: swallowed",
             "characters: player 1 is THE ACE (fewer_shots)", "20 s, shots to finish 3", "characters: player 2 picks from 3",
             "the ball is in play", "characters: player 2 is THE CLOCK (more_time)", "25 s, shots to finish 4",
             '"Alpha" STARTED for 25 s')
    assert log.count("picks from") == 2


def test_one_player_and_an_ordinary_game_are_not_asked(play):
    assert "picks from" not in play(CO, "coop 1; state 5; wait 300")
    assert "picks from" not in play("characters = on\n", "coop 2; state 5; wait 300")


def test_double_points_and_a_mode_ball_save(play):
    log = play(CO + "character1 = Bob | double_points\n", "coop 2; state 5; wait 200; press dswitch_action_button; wait 100; "
               "sw switch_ramp_enter; wait 200; sw switch_lane; wait 100")
    in_order(log, "player 1 is BOB (double_points)", "+2000 (hits 1, mode total 2000)")
    log = play(CO + "character1 = Bob | mode_save | x\n", "coop 2; state 5; wait 200; press dswitch_action_button; wait 100; "
               "sw switch_ramp_enter; wait 200")
    in_order(log, "player 1 is BOB (mode_save)", "SAVER asked for 1 ball(s), 1000 cs")


@pytest.mark.parametrize("level,own,want", [("-3", 10, "player 1's is 5 s"), ("+3", 10, "player 1's is 30 s"),
                                            ("-3", 3, "player 1's is 0 s")])
def test_a_level_changes_the_games_own_ball_save(play, level, own, want):
    log = play("handicap = %s\nhandicap_ball_save = -5 -3 -1 5 10 20\n" % level,
               "coop 1; state 5; wait 100; saver %d; launched; wait 300" % own)
    assert log.count("ball save: ") == 1
    in_order(log, want, "(now %d s)" % max(0, own + {"-3": -5, "+3": 20}[level]))


def test_a_game_with_no_ball_save_gets_one_for_a_plus_level_only(play):
    title = "handicap = %s\nhandicap_ball_save = -5 -3 -1 5 10 20\n"
    in_order(play(title % "+2", "coop 1; state 5; wait 100; launched; wait 2400"), "SAVER asked for 1 ball(s), 1000 cs")
    assert "SAVER" not in play(title % "-2", "coop 1; state 5; wait 100; launched; wait 2400")


def test_the_awards_follow_the_result(play):
    log = play("coop = on\nawards = points, modes_won: Best  closer, modes_started, mode_points\n",
               "coop 2; state 5; wait 100; score 500; sw switch_ramp_enter; wait 200; " + "sw switch_lane; wait 60; " * 4 +
               "wait 200; state 4; wait 100; player 2; state 5; wait 100; sw switch_ramp_enter; wait 100; score 9000; wait 100; "
               "state 4; wait 100; over; wait 11200; wait 4000")
    in_order(log, "award MOST POINTS: PLAYER 2 with 9000", "award BEST CLOSER: PLAYER 1 with 1",
             "award MOST MODES STARTED: ALL PLAYERS with 1", "award MOST CUSTOM MODE POINTS: PLAYER 1 with 4000",
             "the game's result on the screen", "award card 1 of 4", "award card 2 of 4")


def test_a_new_game_clears_the_awards(play):
    log = play("coop = on\nawards = points\n", "coop 2; state 5; wait 100; score 500; wait 100; state 4; over; wait 700; "
                                              "coop 2; state 5; wait 100; state 4; over; wait 200")
    assert log.count("award MOST POINTS") == 2 and "nobody has any" in log and "award card" not in log
