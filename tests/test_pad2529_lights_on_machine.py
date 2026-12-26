"""PAD-2529: the room lights as each maker's runtime plays them, against a light that answers as WLED does.  One story for
all of them: dim at the start, a pulse through a multiball, a flash on the game's own jackpot sound and on a tilt, and the
light as it was found at the game's end."""
import os
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import room_lights as RL
from tests.wled_stand_in import Wled

HERE = os.path.dirname(os.path.abspath(__file__))
needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"), reason="gcc on Linux")

#: the same game told to each runtime's harness.  "se_jackpot_shout" says a jackpot; "se_shoot_for_it" doesn't.
STORY = {
    "jjp": """start
ball 1
sleep 500
play se_shoot_for_it
sleep 700
play se_jackpot_shout
play se_jackpot_shout
sleep 1300
balls 2
sleep 1100
balls 1
sleep 900
tilt
sleep 900
ballend
attract
sleep 1200
""",
    "pb": """load 1 sfx/Se_Jackpot_Shout.wav
load 2 sfx/se_shoot_for_it.wav
tick 0 0 0 0 0 0
tick 1 0 0 1 1 1
sleep 500
play 2
sleep 700
play 1
play 1
sleep 1300
balls 2
sleep 1100
balls 1
sleep 900
tick 1 1 0 1 1 1
sleep 900
tick 1 0 0 1 1 1
tick 0 0 0 1 1 1
sleep 1200
""",
    "proc": """start
balls 1
sleep 500
play se_shoot_for_it
sleep 700
voice se_jackpot_shout
play se_jackpot_shout
sleep 1300
balls 2
sleep 1100
balls 1
sleep 900
tilt
sleep 900
ballend
over
sleep 1200
"""}

#: enough of a game to show no light was armed
QUIET = {"jjp": "start\nattract\n", "pb": "tick 0 0 0 0 0 0\n", "proc": "start\nover\n"}


def _command(key, d):
    """The harness of a runtime, built if it is C."""
    if key == "proc":
        return [sys.executable, os.path.join(HERE, "proc_feed_harness.py")]
    subprocess.run(["gcc", "-O1", "-g", "-Wall", "-Wextra", "-Wno-unused-function", "-Wno-unused-parameter",
                    "-fsanitize=address,undefined", "-fno-sanitize-recover", "-o", str(d / "h"),
                    os.path.join(HERE, key + "_feed_harness.c"), "-lpthread"], check=True)
    return [str(d / "h")]


@pytest.fixture(scope="module", params=[pytest.param(k, marks=needs_gcc if k in ("jjp", "pb") else ()) for k in sorted(STORY)])
def machine(request, tmp_path_factory):
    key = request.param
    d = tmp_path_factory.mktemp(key)
    cmd = _command(key, d)

    def run(cfg, story=None):
        (d / "scorefeed.cfg").write_text(cfg)
        (d / "s.txt").write_text(story or STORY[key])
        p = subprocess.run(cmd + [str(d), str(d / "s.txt")], capture_output=True, text=True, timeout=90,
                           env=dict(os.environ, PADVM_DIR=str(d), ASAN_OPTIONS="detect_leaks=0"))
        assert p.returncode == 0, p.stdout + p.stderr
        return p.stdout + p.stderr
    run.key = key
    return run


def _cfg(*addresses, **kw):
    rec = RL.default()
    rec["on"], rec["lights"] = True, [RL.new_light("wled", a, "") for a in addresses]
    return "\n".join(kw.get("head", ()) + tuple(RL.cfg_lines(rec)) + ("jackpot sound se_jackpot_shout",)) + "\n"


def _looks(w):
    return [(b.get("bri"), b["seg"][0].get("fx")) for _t, b, _s in w.changes if "seg" in b]


@pytest.mark.parametrize("head", [("off",), ()])
def test_a_whole_game_with_no_score_feed(machine, head):
    s = Wled().start()
    try:
        out = machine(_cfg(s.address, head=head))
        looks = _looks(s)
        assert "room lights: armed - 1 light" in out and "score feed: armed" not in out, out
        assert not s.bad and looks[0][0] == 64 and looks[1] == (255, 0), (looks, out)
        assert sum(1 for x in looks if x == (255, 0)) == 1, looks       # one flash for the two shouts, none for the prompt
        assert len(looks) >= 6 and s.as_first(), (looks, out)           # dim, flash, dim, pulse, dim, tilt, back
        assert s.changes[-1][0] - s.changes[0][0] < 7.5
    finally:
        s.stop()


def test_a_dead_light_holds_nothing_up(machine):
    s = Wled().start()
    try:
        machine(_cfg("127.0.0.1:1", s.address, "10.255.255.1"))
        assert s.as_first() and len(_looks(s)) >= 6
    finally:
        s.stop()


def test_a_cfg_without_lights_starts_none(machine):
    assert "room lights" not in machine("feed http://127.0.0.1:1/s\njackpot sound se_jackpot_shout\n",
                                        QUIET[machine.key])
