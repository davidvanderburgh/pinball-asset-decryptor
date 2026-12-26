"""PAD-2493: starts_on = select, ends_on and light_shots on Pinball Brothers' games: the lines the build writes, the list and
the carried mode in tools/padvm/pbselect.h with a stand-in game, and their places in the engine. The rigs' proof is
scripts/proof_pad2493_pb.sh (Queen and Predator)."""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PADVM = os.path.join(ROOT, "tools", "padvm")
sys.path[:0] = [os.path.join(ROOT, "tools", "pb_modes")]
import mkpbmodes as MK  # noqa: E402

needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs Linux gcc")
PORT = MK.load_port("queen-2.1G")


def _src(name):
    with open(os.path.join(PADVM, name), encoding="utf-8") as f:
        return f.read()


def test_the_lines_the_build_writes():
    m = {"name": "A", "start": "left_spinner right_vuk", "shots": "guitar_target_high", "ends_on": "clock", "seconds": "30",
         "light_shots": "#ff0000 chase", "starts_on": "select", "select_title": "PICK ONE"}
    got = MK.big_rule_lines(m, PORT)
    assert "ends_on 1 0" in got and "select 1" in got and "select_title PICK ONE" in got
    assert "select_hold %d" % PORT["switch_ids"]["right_vuk"] in got          # only the hole keeps the ball
    lamps = next(ln for ln in got if ln.startswith("shot_lamps ")).split()[1:]
    assert set(map(int, lamps)) == {PORT["lamp_ids"][n] for n in ("TARGET_GUITAR_TARGET_HIGH", "GUITAR_TARGET_HIGH")}
    assert "shot_lamp_pattern chase 4" in got
    assert MK.list_buttons([m], PORT) == ["select_buttons 77 78 75"]


def test_a_mode_without_the_rules_writes_nothing_new():
    m = {"name": "A", "start": "left_spinner", "shots": "left_inlane"}
    assert MK.big_rule_lines(m, PORT) == [] and MK.list_buttons([m], PORT) == []


@pytest.mark.parametrize("event, bit", [("valid_playfield", 4), ("ball_saved", 16), ("extra_ball", 32), ("multiball_end", 64)])
def test_the_end_events_are_the_engines(event, bit):
    assert MK.big_rule_lines({"start": "left_spinner", "ends_on": "event " + event}, PORT) == ["ends_on 2 %d" % bit]


def test_every_line_is_read_by_the_engine():
    h = _src("pbmodes.h")
    for k in ("select_buttons", "ends_on", "shot_lamps", "shot_lamp_mode", "shot_lamp_rgb", "shot_lamp_pattern", "select",
              "select_title", "select_hold"):
        assert '"%s"' % k in h, k


def test_the_places_in_the_engine():
    h = _src("pbmodes.h")
    tick = h[h.index("static void pm_tick(void)\n{"):]
    assert tick.index("pm_carry_on(") < tick.index("sel_tick(") < tick.index("sel_open(")
    assert '#include "pbselect.h"' in h


@needs_gcc
def test_the_list_and_the_carried_mode(tmp_path):
    exe = str(tmp_path / "h")
    subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Werror", "-Wno-unused-function", "-fsanitize=address,undefined", "-I", PADVM,
                    "-o", exe, os.path.join(HERE, "pb_select_harness.c"), "-lpthread"], check=True)
    r = subprocess.run([exe], capture_output=True, text=True)
    assert r.stdout.strip() == "ok", r.stdout + r.stderr
