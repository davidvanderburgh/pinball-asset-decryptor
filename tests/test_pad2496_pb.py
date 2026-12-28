"""PAD-2496: awards, characters and the game's own ball save on Pinball Brothers' games: the lines the build writes, and
tools/padvm/pbcards.h with a stand-in game."""
import os
import re
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PADVM = os.path.join(ROOT, "tools", "padvm")
sys.path[:0] = [os.path.join(ROOT, "tools", "pb_modes")]
import mkpbmodes as MK  # noqa: E402

PORT = MK.load_port("queen-2.1G")


def test_the_lines_the_build_writes():
    t = {"coop": "teams", "awards": "points: top  dog, longest_ball", "characters": "on", "character1": "Ann | ball_save | saves"}
    got = MK.coop_lines([t])
    assert got[:3] == ["coop 2", "awards points: top dog, longest_ball", "characters on"]
    assert len(got) == 4 and got[3].lower() == "character ann | ball_save | saves"
    assert MK.list_buttons([t], PORT) == ["select_buttons 77 78 75"]
    usual = MK.coop_lines([{"coop": "on", "characters": "on"}])
    assert len(usual) == 6 and usual[2].startswith("character THE CLOCK | more_time | ")
    assert MK.coop_lines([{"awards": "on", "characters": "on"}]) == [] == MK.list_buttons([{"characters": "on"}], PORT)


def test_the_shared_words_are_the_checkers():
    mj = MK.ms().MJ
    with open(os.path.join(ROOT, "tools", "jjp_emu", "padcards.h"), encoding="utf-8") as f:
        h = f.read()
    assert re.findall(r'\{ "(\w+)", "([^"]+)", (\d) \}', h) == [(k, w, str(int(on))) for k, w, on, _d in mj.AWARDS]
    keys = re.search(r"AB_KEYS\[AB_KINDS\] = \{ (.*?) \}", h).group(1)
    assert tuple(re.findall(r'"(\w+)"', keys)) == tuple(a[0] for a in mj.ABILITIES)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs Linux gcc")
def test_a_scripted_co_op_game(tmp_path):
    exe = str(tmp_path / "cards")
    subprocess.run(["gcc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-variable",
                    "-Wno-format-truncation", "-I", PADVM, "-o", exe, os.path.join(HERE, "pb_cards_harness.c"), "-lpthread"], check=True)
    got = subprocess.run([exe], capture_output=True, text=True, timeout=60)
    assert got.stdout.strip() == "ok", got.stdout
