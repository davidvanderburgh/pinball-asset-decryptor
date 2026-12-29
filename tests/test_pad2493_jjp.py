"""PAD-2493: ends_on, light_shots and starts_on = select on Jersey Jack's games: the file the check writes beside the modes,
and the real runtime (tools/jjp_emu/jjpmodes.c with jjp_rules.c) around a scripted game (tests/jjp_rules_harness.c). The
rigs' proof is scripts/proof_pad2493_jjp.sh (Guns N' Roses and The Wizard of Oz)."""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
JJP = os.path.join(ROOT, "tools", "jjp_emu")
sys.path[:0] = [JJP]
import mkjjpmodes as MK  # noqa: E402

needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs Linux gcc")
MODE = "name = %s\nseconds = %s\npoints = 1000\nshots = switch_lane\n%s"


def _src(name):
    with open(os.path.join(JJP, name), encoding="utf-8") as f:
        return f.read()


# ---- the build's side
def test_the_shot_lamps_file(tmp_path, monkeypatch):
    monkeypatch.setattr(MK.TIES, "lit", lambda m, port: (["lamp_a", "lamp_b"], []))
    a = {"file": "a.mode", "start": "switch_ramp_enter switch_scoop", "light_shots": "#ff0000 chase", "starts_on": "select"}
    b = {"file": "b.mode", "start": "switch_ramp_enter", "starts_on": "select"}
    MK.write_shot_lamps(str(tmp_path), [a, b], {})
    path = tmp_path / MK.SHOT_LAMPS_CFG
    got = path.read_text(encoding="utf-8").splitlines()
    assert got[1:] == ["a.mode #ff0000 chase lamp_a lamp_b", "a.mode hold switch_scoop"]   # only the hole keeps the ball
    MK.write_shot_lamps(str(tmp_path), [dict(b, starts_on="shot")], {})
    assert not path.exists()


def test_the_runtime_is_shipped_with_its_rules():
    from pinball_decryptor.plugins.jjp import custom_modes as CM
    assert any(os.path.basename(p) == "jjp_rules.c" for p in CM.runtime_sources())
    assert '#include "jjp_rules.c"' in _src("jjpmodes.c")


# ---- the runtime's side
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
    def run(modes, script, shotlamps=""):
        d = tmp_path / "modes"
        d.mkdir(exist_ok=True)
        for name, (secs, more) in modes.items():
            (d / (name.lower() + ".mode")).write_text(MODE % (name, secs, more), encoding="utf-8")
        if shotlamps:
            (d / "shotlamps.cfg").write_text("# x\n" + shotlamps, encoding="utf-8")
        r = subprocess.run([host, str(d)], input="\n".join(s.strip() for s in script.split(";")) + "\n", text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60,
                           env=dict(os.environ, JJP_MODS_LOG="/dev/stdout", JJP_MODS_TRACE_LAMPS="1"))
        assert r.returncode == 0, r.stdout[-3000:]
        return r.stdout
    return run


def _in_order(log, *lines):
    at = 0
    for s in lines:
        k = log.find(s, at)
        assert k >= 0, "%r missing (in order) in:\n%s" % (s, log[-5000:])
        at = k + len(s)


PICK = {"Alpha": (20, "start = switch_ramp_enter\nstarts_on = select\nselect_title = PICK ONE\ntitle = FIRST\n"),
        "Beta": (20, "start = switch_ramp_enter switch_scoop\nstarts_on = select\n")}
UP = "wait 100; state 5; wait 100; "


@needs_gcc
def test_the_flippers_move_and_start_picks(play):
    log = play(PICK, UP + "sw switch_ramp_enter; wait 300; right; press dswitch_start; wait 200; press dswitch_start; wait 800; "
                          "press dswitch_start; sw switch_ramp_enter; wait 200")
    _in_order(log, 'mode list: "PICK ONE" open on switch_ramp_enter: FIRST, Beta (the flippers still flip)', "mode list: on Beta",
              "swallowed", "mode list: Beta picked", '"Beta" STARTED', "press dswitch_start: swallowed", "press dswitch_start: the game's")
    assert '"Alpha" STARTED' not in log
    assert log.count("open on") == 1                              # nothing opens while one of ours runs


@needs_gcc
def test_the_ball_is_held_on_a_scoop_and_the_time_picks(play):
    log = play(PICK, UP + "sw switch_scoop; wait 9600", "beta.mode hold switch_scoop\n")
    _in_order(log, "BALL HELD", "Beta (the ball held, the flippers off)", "the menu's time ran out", "mode list: Beta picked",
              '"Beta" STARTED')
    assert log.index("mode list: Beta picked") < log.index("BALL GOES ON")


@needs_gcc
def test_two_balls_hold_nothing_and_the_ball_end_closes_it(play):
    log = play(PICK, UP + "balls 2; sw switch_scoop; wait 200; state 4; wait 200; state 5; wait 300", "beta.mode hold switch_scoop\n")
    _in_order(log, "Beta (the flippers still flip)", "mode list: closed, nothing picked (the ball ended)")
    assert "BALL HELD" not in log and "STARTED" not in log


@needs_gcc
def test_counts_and_a_rule_put_a_mode_on_the_list(play):
    modes = {"Alpha": (20, "start = switch_ramp_enter\nstart_count = 2\nstarts_on = select\n"),
             "Beta": (20, "start_on = extra_ball\nstarts_on = select\n")}
    log = play(modes, UP + "sw switch_ramp_enter; wait 100; sw switch_ramp_enter; wait 200; press dswitch_action_button; wait 200; "
                           "event extra_ball; wait 200; state 4; wait 200; state 5; wait 100; event extra_ball; wait 200")
    _in_order(log, "1 of 2", "open on switch_ramp_enter: Alpha", '"Alpha" STARTED', '"Beta" start earned (extra_ball)',
              "not opened (one of your modes runs): Beta", '"Beta" start dropped', "open on a rule: Beta")


@needs_gcc
def test_a_mode_runs_on_into_the_next_ball(play):
    modes = {"Alpha": (6, "start = switch_ramp_enter\nends_on = clock\n")}
    log = play(modes, UP + "sw switch_ramp_enter; wait 1200; sw switch_lane; wait 100; state 4; wait 1200; state 5; wait 300; "
                           "sw switch_lane; wait 4500", "alpha.mode #00ff00 solid lamp_a lamp_b\n")
    _in_order(log, '"Alpha" STARTED', "LAMP lamp_a 00ff00", "hits 1", "the ball ended and it runs on", "LAMP lamp_a back",
              "goes on in the new ball", "LAMP lamp_a 00ff00", "hits 2, mode total 2000", "ENDED by time", "LAMP lamp_a back")
    assert log.count('"Alpha" STARTED') == 1


@needs_gcc
@pytest.mark.parametrize("script, why", [
    ("state 4; wait 300; player 2; state 5; wait 300", "ENDED by player 2 is up"),
    ("state 4; wait 6000", "ENDED by time, between balls"),
    ("state 4; wait 300; state 0; wait 300", "ENDED by the game's end"),
    ("state 4; wait 300; game; wait 300", "ENDED by a new game")])
def test_a_carried_mode_ends(play, script, why):
    log = play({"Alpha": (5, "start = switch_ramp_enter\nends_on = clock\n")}, UP + "sw switch_ramp_enter; wait 500; " + script)
    _in_order(log, "the ball ended and it runs on", why)
    assert "goes on in the new ball" not in log


@needs_gcc
def test_a_drain_ends_a_mode_that_does_not_ask(play):
    log = play({"Alpha": (9, "start = switch_ramp_enter\nends_on = drain\n")},
               UP + "sw switch_ramp_enter; wait 500; state 4; wait 300; state 5; wait 300")
    assert '"Alpha" over: 0 hits' in log and "it runs on" not in log, log


@needs_gcc
def test_a_game_event_ends_it_and_does_not_start_it_again(play):
    log = play({"Alpha": (30, "start = switch_ramp_enter\nstart_on = extra_ball\nends_on = event extra_ball\n")},
               UP + "sw switch_ramp_enter; wait 400; event extra_ball; wait 600; event extra_ball; wait 300")
    _in_order(log, "STARTED", "ENDED by game event extra_ball", "start raised: extra_ball", "STARTED")
    assert log.count("STARTED") == 2


@needs_gcc
def test_the_shots_lamps_have_their_own_pattern(play):
    log = play({"Alpha": (9, "start = switch_ramp_enter\nlamps = lamp_c lamp_a\nlamp_color = #0000ff\nlamp_pattern = solid\n")},
               UP + "sw switch_ramp_enter; wait 1500", "alpha.mode #ff0000 chase lamp_a lamp_b\n")
    assert "2 lamp(s) in #ff0000, chase" in log
    for s in ("LAMP lamp_a ff0000", "LAMP lamp_a 000000", "LAMP lamp_b ff0000", "LAMP lamp_c 0000ff"):
        assert s in log, s


@needs_gcc
def test_no_seconds_is_no_clock(play):
    """PAD-2630: seconds = 0 runs until the ball ends, on a mode without a multiball too (it was one second)."""
    log = play({"A": ("0", "start = switch_ramp_enter\n")},
               "state 5; wait 50; sw switch_ramp_enter; wait 2500; sw switch_lane; wait 100; state 4; wait 200")
    _in_order(log, '"A" STARTED (no clock: the ball\'s end ends it)', "> sw switch_lane", "1000", "> state 4")
    assert "ENDED" not in log[:log.index("> state 4")].upper(), log
