"""PAD-2536: score_table on a mode of an ordinary game (no game_type) on Jersey Jack's games.  The checker, the form and the
parity page, and the real runtime (tools/jjp_emu/jjpmodes.c) around a scripted game (tests/jjp_rules_harness.c).  The rig's
proof is scripts/proof_pad2536_jjp.sh (Guns N' Roses)."""
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
JJP = os.path.join(ROOT, "tools", "jjp_emu")
sys.path[:0] = [JJP]
import mkjjpmodes as MK  # noqa: E402

needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs Linux gcc")
MODE = "name = %s\nseconds = %s\npoints = 1000\nshots = switch_lane\nstart = switch_ramp_enter\nscore_table = 3\n%s"


def _src():
    with open(os.path.join(JJP, "jjpmodes.c"), encoding="utf-8") as f:
        return f.read()


# ---- the build, the form, the parity page
def test_a_table_needs_no_game_type_but_game_over_does():
    row = {"file": "1.mode", "score_table": "5"}
    assert MK.game_type_problems([row]) == []
    assert "game_over without a game_type" in "\n".join(MK.game_type_problems([dict(row, game_over="yes")]))
    assert "1 to 10 places" in "\n".join(MK.game_type_problems([dict(row, score_table="11")]))


def test_the_form_has_the_table_in_a_group_of_its_own():
    from pinball_decryptor.plugins.jjp import custom_modes as cm
    groups = dict(cm.FORM_GROUPS)
    assert groups["Challenge game"] == ("game_over",)
    assert groups["High score table"][0] == "score_table" and len(groups["High score table"]) == 12


def test_the_parity_page_says_yes_for_jjp():
    with open(os.path.join(ROOT, "docs", "guide", "parity.md"), encoding="utf-8") as f:
        text = f.read()
    row = next(s for s in text.splitlines() if s.startswith("| High score table for your own modes"))
    head = next(s for s in text.splitlines() if s.startswith("|") and "JJP" in s)
    assert row.split("|")[head.split("|").index(next(c for c in head.split("|") if "JJP" in c))].strip() == "✓"


# ---- the runtime
def test_the_table_still_shows_straight_after_a_game():
    """A new place's table shows at once in attract: nothing before attract may forget that the game made one."""
    body = _src().split("static void ts_frame(void)\n{", 1)[1].split("\n}\n", 1)[0]
    before = body[:body.index("if (!ts_in_attract)")]
    assert not re.search(r"ch_game_ended\s*=\s*0", before)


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
    def run(modes, script):
        d, perm = tmp_path / "modes", tmp_path / "perm"
        d.mkdir(exist_ok=True)
        perm.mkdir(exist_ok=True)
        for name, (secs, more) in modes.items():
            (d / (name.lower() + ".mode")).write_text(MODE % (name, secs, more), encoding="utf-8")
        r = subprocess.run([host, str(d)], input="\n".join(s.strip() for s in script.split(";")) + "\n", text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60,
                           env=dict(os.environ, JJP_MODS_LOG="/dev/stdout", JJP_MODS_PERM=str(perm)))
        assert r.returncode == 0, r.stdout[-3000:]
        kept = {}
        for f in perm.rglob("*.scores"):
            kept[f.name.split(".")[0]] = [s for s in f.read_text().splitlines() if s and not s.startswith("#")]
        return r.stdout, kept
    return run


def _run(hits):
    """One run of a 1 s mode with so many hits of its shot."""
    return "sw switch_ramp_enter; wait 300; " + "sw switch_lane; wait 60; " * hits + "wait 1500; "


ONE = {"Alpha": (1, "")}
END = "state 4; wait 200; gameend ABC; attract; wait 100"


@needs_gcc
def test_each_players_best_run_of_a_game_counts_once(play):
    log, kept = play(ONE, "newgame -; state 5; wait 100; " + _run(2) + _run(3) + _run(1)
                     + "state 4; player 2; state 5; wait 100; " + _run(1) + END)
    assert kept == {"alpha": ["3000 ABC", "1000 ABC"]}, log[-3000:]
    assert log.count("INITIALS player 1") == log.count("INITIALS player 2") == 1


@needs_gcc
def test_one_entry_serves_two_tables(play):
    log, kept = play({"Alpha": (1, ""), "Beta": (1, "start = switch_scoop\n")},
                     "newgame -; state 5; wait 100; " + _run(2) + _run(1).replace("switch_ramp_enter", "switch_scoop") + END)
    assert kept == {"alpha": ["2000 ABC"], "beta": ["1000 ABC"]}, log[-3000:]
    assert log.count("INITIALS") == 1


@needs_gcc
def test_a_practice_game_counts_for_nothing(play):
    log, kept = play(ONE, "newgame practice; state 5; wait 100; " + _run(2) + END)
    assert 'table "Alpha" is off' in log and not any(kept.values()) and "INITIALS" not in log


@needs_gcc
def test_a_run_the_last_ball_left_going_counts(play):
    """ends_on = clock: the mode is finished in attract only, after the game took its scores."""
    log, kept = play({"Alpha": (30, "ends_on = clock\n")},
                     "newgame -; state 5; wait 100; sw switch_ramp_enter; wait 300; sw switch_lane; wait 60; sw switch_lane; wait 100; "
                     "state 4; wait 200; gameend ABC; attract; wait 300; newgame -; state 5; wait 200; " + END)
    assert kept == {"alpha": ["2000 ABC"]}, log[-3000:]
    assert "ENDED by the game's end" in log
    assert log.count("INITIALS") == 1            # its late end is not posted to the next game


@needs_gcc
def test_a_run_of_the_game_before_is_not_the_new_games(play):
    log, kept = play({"Alpha": (30, "ends_on = clock\n")},
                     "newgame -; state 5; wait 100; sw switch_ramp_enter; wait 300; sw switch_lane; wait 100; state 4; wait 100; "
                     "newgame -; game; wait 300; state 5; wait 200; " + END)
    assert "ENDED by a new game" in log
    assert not any(kept.values()) and "INITIALS" not in log


@needs_gcc
def test_a_mode_with_a_game_type_counts_its_own_games_only(play):
    modes = {"Alpha": (1, "game_type = ALPHA\n"), "Beta": (1, "start = switch_scoop\n")}
    beta = _run(1).replace("switch_ramp_enter", "switch_scoop")
    log, kept = play(modes, "newgame -; state 5; wait 100; " + beta + END)
    assert 'table "Alpha" is off' in log and 'table "Beta" is on' in log and kept == {"beta": ["1000 ABC"]}, log[-3000:]
    log, kept = play(modes, "newgame Alpha; state 5; wait 100; " + beta.replace("sw switch_lane; ", "sw switch_lane; wait 30; sw switch_lane; ")
                     + END)
    assert 'table "Alpha" is on' in log and 'table "Beta" is on' in log      # another mode's challenge game counts too
    assert kept["beta"][0] == "2000 ABC", log[-3000:]
