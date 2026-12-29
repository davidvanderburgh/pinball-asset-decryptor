"""PAD-2162: the shared custom-mode rules core (tools/padvm/padrules.h) and its compiler (core/padrules.py), the
runtime of the Spike 1 and Chicago Gaming mode makers.  The compiler runs everywhere; the C runs in gcc on Linux."""
import os
import shutil
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from pinball_decryptor.core import padrules  # noqa: E402

needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="needs gcc on Linux")

PORT = {
    "title": "Test Game", "version": "1.0", "maker": "s1m", "engine": "padrules",
    "switches": ["ramp_left", "ramp_right", "orbit", "inlane_left", "inlane_right", "start_button", "target_a"],
    "switch_ids": {"ramp_left": 10, "ramp_right": 11, "orbit": 12, "inlane_left": 20, "inlane_right": 21,
                   "start_button": 1, "target_a": 300},
    "lamps": ["ramp_arrow", "orbit_arrow"], "lamp_ids": {"ramp_arrow": 40, "orbit_arrow": 41},
    "coils": ["kicker", "magnet"], "coil_ids": {"kicker": 5, "magnet": 7}, "coil_pulse": {"kicker": 25, "magnet": 40},
    "coil_holds": ["magnet"],
    "sounds": ["jackpot", "hurry", "boom", "tick"], "sound_ids": {"jackpot": 100, "hurry": 101, "boom": 102,
                                                                  "tick": 103},
    "cabinet_ids": [1],
}

TITLE = "game = test\n"
RUSH = """name = Rush
title = RAMP RUSH
start = inlane_left inlane_right
start_count = 2
shots = ramp_left ramp_right
points = 250000
seconds = 20
complete = 3
complete_points = 2000000
sound_start = hurry
sound_shot = jackpot
sound_complete = boom
sound_at = 5 tick
lamps = ramp_arrow
lamp_color = #FF0000
coil_complete = kicker
"""
ORBIT = """name = Orbits
start = orbit
start_count = 1
start_needs = Rush
shots = orbit
points = 100000
seconds = 10
end_shots = target_a
coil_hold = magnet 500
coil_hold_on = start
"""


def _dir(tmp_path, title=TITLE, **modes):
    d = tmp_path / "modes"
    d.mkdir(parents=True)
    (d / "title.cfg").write_text(title)
    for i, (n, body) in enumerate(modes.items()):
        (d / ("%d_%s.mode" % (i + 1, n))).write_text(body)
    return str(d)


def _compile(tmp_path, title=TITLE, **modes):
    modes, problems = padrules.check(_dir(tmp_path, title, **modes), PORT)
    assert not problems, problems
    return padrules.data_h(modes, padrules.checked_port(PORT))


def test_the_compiler_resolves_the_games_numbers(tmp_path):
    h = _compile(tmp_path, TITLE + "coil_holds = on\n", rush=RUSH, orbit=ORBIT)
    assert '.name = "Rush", .title = "RAMP RUSH"' in h
    assert ".start = {2, {20, 21}}, .shots = {2, {10, 11}}" in h
    assert ".snd_start = 101, .snd_shot = 100, .snd_complete = 102, .snd_end = -1" in h
    assert ".at = {{5, 103}}" in h and ".lamps = {40}" in h and ".lamp_rgb = 0xFF0000" in h
    assert ".coil = {-1, -1, 5}, .coil_ms = {0, 0, 25}" in h
    assert ".needs = 0, .needs_ball = 0" in h                                   # Orbits needs Rush
    assert ".hold_coil = 7, .hold_ms = 500, .hold_mode = 1" in h
    assert ".end_shots = {1, {300}}" in h
    assert "PR_DATA = {PR_MAGIC, 2, 0," in h and "PR_DATA_CAB[1] = {1}" in h


def test_keys_the_core_cannot_do_are_refused_at_the_check(tmp_path):
    _modes, problems = padrules.check(_dir(tmp_path, rush=RUSH + "multiball = 2\nmusic = theme\n"), PORT)
    assert problems and any("multiball" in p for p in problems), problems
    pics = [p for p in padrules.check(_dir(tmp_path / "v", rush=RUSH + "video = intro.mp4\n"), PORT)[1] if "video" in p]
    assert pics and "Test Game" in pics[0] and "dots on the game's DMD" in pics[0], pics


def test_a_name_the_game_does_not_have_is_refused(tmp_path):
    _modes, problems = padrules.check(_dir(tmp_path, rush=RUSH.replace("ramp_arrow", "no_such_lamp")), PORT)
    assert problems, problems


def test_every_not_here_key_says_why():
    src = open(padrules.__file__, encoding="utf-8").read()
    block = src[src.index("NOT_HERE = ("):src.index("\n)\n", src.index("NOT_HERE = ("))]
    lines = [ln.strip() for ln in block.splitlines()[1:] if ln.strip()]
    assert lines[0].startswith("# parity:")
    assert all(ln.startswith(("# parity:", '"')) for ln in lines)


# ---- the C core ----

def _run(tmp_path, h, script):
    inc = tmp_path / "inc"
    inc.mkdir(exist_ok=True)
    (inc / "padrules_data.h").write_text(h)
    exe = str(tmp_path / "prh")
    r = subprocess.run(["gcc", "-O1", "-Wall", "-Wno-unused-function", "-Werror", "-I", str(inc),
                        "-I", os.path.join(REPO, "tools", "padvm"), "-o", exe,
                        os.path.join(REPO, "tests", "padrules_harness.c")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    r = subprocess.run([exe], input=script, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


@needs_gcc
def test_a_mode_starts_scores_completes_and_hands_the_lamps_back(tmp_path):
    out = _run(tmp_path, _compile(tmp_path, rush=RUSH), "gs\nbs\nt 1000\nsw 20\nsw 21\nt 1100\npanel\nsw 10\n"
               "t 1400\nsw 11\nt 1700\nsw 10\nt 2000\nsw 10\n")
    assert "sound 101" in out and "lamp 40 1 FF0000" in out
    assert out.count("award 250000") == 3 and "award 2000000" in out and "sound 102" in out
    assert "coil 5 25" in out and "lamp 40 -1 000000" in out
    assert any(ln.startswith("panel 1 RAMP RUSH 0 2") for ln in out), out
    assert out.count("award 250000") == 3                                       # the 4th hit: no mode running


@needs_gcc
def test_time_runs_out_and_sound_at_fires_on_seconds_left(tmp_path):
    out = _run(tmp_path, _compile(tmp_path, rush=RUSH), "gs\nbs\nt 1000\nsw 20\nsw 21\nt 16000\nt 21500\nsw 10\n")
    assert "sound 103" in out
    assert any("time" in ln for ln in out if ln.startswith("say")), out
    assert "award 250000" not in out


@needs_gcc
def test_ball_end_and_tilt_end_the_mode(tmp_path):
    h = _compile(tmp_path, rush=RUSH)
    for ev in ("be", "tilt"):
        out = _run(tmp_path, h, "gs\nbs\nt 1000\nsw 20\nsw 21\n%s\nt 1500\nsw 10\n" % ev)
        assert "lamp 40 -1 000000" in out and "award 250000" not in out, (ev, out)


@needs_gcc
def test_start_needs_and_the_hold_coil(tmp_path):
    h = _compile(tmp_path, TITLE + "coil_holds = on\n", rush=RUSH, orbit=ORBIT)
    out = _run(tmp_path, h, "gs\nbs\nt 1000\nsw 12\n")                           # Rush not played yet
    assert "hold 7 1" not in out
    out = _run(tmp_path, h, "gs\nbs\nt 1000\nsw 20\nsw 21\nt 1300\nsw 10\nt 1600\nsw 11\nt 1900\nsw 10\n"
               "t 3000\nsw 12\nt 3100\nt 3700\nsw 300\n")
    assert "hold 7 1" in out and "hold 7 0" in out
    assert out.index("hold 7 1") < out.index("hold 7 0")


@needs_gcc
def test_an_end_shot_that_scores_pays_first(tmp_path):
    """PAD-2630, as MODES.md says: a scoring shot in end_shots pays and then ends the mode; another only ends it."""
    h = _compile(tmp_path, TITLE + "coil_holds = on\n", orbit=ORBIT.replace("start_needs = Rush\n", "").replace("end_shots = target_a",
                                                                                   "end_shots = target_a orbit"))
    out = _run(tmp_path, h, "gs\nbs\nt 1000\nsw 12\nt 1500\nsw 12\nt 2000\npanel\n")
    assert out.count("award 100000") == 1 and out[-1].startswith("panel 0"), out
    out = _run(tmp_path, h, "gs\nbs\nt 1000\nsw 12\nt 1500\nsw 300\nt 2000\npanel\n")
    assert "award 100000" not in out and out[-1].startswith("panel 0"), out


@needs_gcc
def test_busy_game_blocks_a_start(tmp_path):
    out = _run(tmp_path, _compile(tmp_path, rush=RUSH), "gs\nbs\nbusy 1\nt 1000\nsw 20\nsw 21\n")
    assert "sound 101" not in out


@needs_gcc
def test_handicap_gives_each_player_their_own_time(tmp_path):
    title = TITLE + "handicap = 0 2\n"
    modes, problems = padrules.check(_dir(tmp_path, title, rush=RUSH), PORT)
    assert not problems, problems
    h = padrules.data_h(modes, padrules.checked_port(PORT))
    assert ".levels = 1" in h
    out = _run(tmp_path, h, "np 2\ngs\nbs\nt 1000\nsw 20\nsw 21\nt 1100\npanel\nbe\np 1\nbs\nt 2000\nsw 20\n"
               "sw 21\nt 2100\npanel\n")
    left = [int(ln.split()[-1]) for ln in out if ln.startswith("panel")]
    assert len(left) == 2 and left[1] != left[0], out                        # player 2 plays at level 2


@needs_gcc
def test_coop_shares_the_progress(tmp_path):
    h = _compile(tmp_path, TITLE + "coop = on\n", rush=RUSH)
    assert "PR_DATA = {PR_MAGIC, 1, 1," in h
    out = _run(tmp_path, h, "np 2\ngs\nbs\nt 1000\nsw 20\nbe\np 1\nbs\nt 2000\nsw 21\n")
    assert "sound 101" in out                                                   # P1's lane + P2's lane = 2


# ---- PAD-2513: inactivity pauses timers, insert colors ----

COLOUR = dict(PORT, rgb_lamps=["ramp_arrow"], switches=PORT["switches"] + ["trough_1"],
              switch_ids=dict(PORT["switch_ids"], trough_1=30))
GO = "gs\nbs\nt 1000\nsw 20\nsw 21\nt 1100\n"                 # Rush runs from 1000 with 20 s
PAUSED, RESUMED = "timers paused (Rush)", "idle_pause: timers resume"


def _idle(tmp_path, script, title="idle_pause = on\n", port=COLOUR, **modes):
    d = _dir(tmp_path, title=TITLE + title, **(modes or {"rush": RUSH}))
    got, problems = padrules.check(d, port)
    assert not problems, problems
    return _run(tmp_path, padrules.data_h(got, port), script)


def _ticks(a, b, step=100):
    return "".join("t %d\n" % t for t in range(a, b, step))


def _left(out):
    return [int(ln.split()[-1]) for ln in out if ln.startswith("panel ")]


@needs_gcc
def test_the_clocks_wait_after_six_seconds_and_run_on(tmp_path):
    out = _idle(tmp_path, GO + _ticks(1100, 6900) + "panel\n" + _ticks(6900, 60000) + "panel\nsw 10\nt 60100\npanel\n"
                + _ticks(60100, 64000) + "panel\n")
    said = [ln for ln in out if "idle_pause" in ln]
    assert len(said) == 2 and PAUSED in said[0] and RESUMED in said[1], said
    before, waiting, after, later = _left(out)
    assert waiting == after and before - waiting <= 1 and later == after - 4, _left(out)
    assert "award 250000" in out and "timers" in out                       # the shot counts; the host's own timers held
    assert out.index("timers") > out.index(said[0]) and "timers" not in out[out.index(said[1]):]


@needs_gcc
def test_off_means_the_time_runs_out(tmp_path):
    out = _idle(tmp_path, GO + _ticks(1100, 22000), title="")
    assert not any("idle_pause" in ln for ln in out) and "timers" not in out
    assert any("time" in ln or "ended" in ln for ln in out if ln.startswith("say")), out[-4:]


@needs_gcc
@pytest.mark.parametrize("does,ends", [("sw 30", False), ("sw 1", False), ("sw 12", True), ("busy 1", True)])
def test_what_lets_the_clocks_run_again(tmp_path, does, ends):
    """A trough or cabinet switch is no play; a playfield switch and a multiball are."""
    out = _idle(tmp_path, GO + _ticks(1100, 9000) + does + "\n" + _ticks(9000, 9500))
    assert any(PAUSED in ln for ln in out) and any(RESUMED in ln for ln in out) == ends


@needs_gcc
def test_a_ball_end_a_tilt_and_a_game_end_still_end_the_mode(tmp_path):
    for i, does in enumerate(("be", "tilt", "ge")):
        (tmp_path / does).mkdir()
        out = _idle(tmp_path / does, GO + _ticks(1100, 9000) + does + "\nt 9100\nlit 40\npanel\n")
        assert any(PAUSED in ln for ln in out) and _left(out)[-1] == 0, (does, out[-6:])
        assert "lit 40 1" not in out


@needs_gcc
def test_the_insert_colors_are_the_apps_own(tmp_path):
    from pinball_decryptor.core import accessibility as AC
    import random
    rnd = random.Random(2513)
    rgbs = [0, 0xFFFFFF, 0xFF0000, 0x00FF00, 0x0000FF, 0xFFFF00, 0x808080] + [rnd.randrange(1 << 24) for _ in range(600)]
    asked = [(p, c) for p in (0, 1, 2, 3) for c in rgbs]
    out = _idle(tmp_path, "".join("cvd %d %06X\n" % x for x in asked))
    names = ("",) + AC.PRESET_ORDER + ("",)
    assert [ln for ln in out if len(ln) == 6] == ["%06X" % AC.remap(c, names[p]) for p, c in asked]


@needs_gcc
def test_a_modes_lamp_lights_in_the_moved_color(tmp_path):
    from pinball_decryptor.core import accessibility as AC
    out = _idle(tmp_path, GO, title="colour_blind = blue_yellow\n")
    assert "lamp 40 1 %06X" % AC.remap(0xFF0000, "blue_yellow") in out
    assert "lamp 40 1 FF0000" in _idle(tmp_path / "off", GO, title="")


def test_a_game_with_one_color_inserts_is_not_asked_for_colors(tmp_path):
    got, _p = padrules.check(_dir(tmp_path, title=TITLE + "colour_blind = red_green\nidle_pause = on\n", rush=RUSH), PORT)
    assert padrules.access_values({"colour_blind": "red_green", "idle_pause": "on"}, PORT) == (1, 0)
    assert padrules.access_values({"colour_blind": "red_green", "idle_pause": "on"}, COLOUR) == (1, 1)
    assert padrules.rest_ids(COLOUR) == [30]
