"""PAD-2376: the input trace a Pinball Brothers machine writes (tools/padvm/pbtrace.h), built alone in a small program
that plays two games, and read back as core/machine_replay.py reads a machine's.

Needs gcc on Linux; on Windows it skips (run it in WSL)."""
import os
import shutil
import subprocess
import sys

import pytest

from pinball_decryptor.core import machine_replay as MRP

PADVM = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "padvm")
needs_gcc = pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("gcc"),
                               reason="needs gcc on Linux")

HARNESS = r"""
#define _GNU_SOURCE
#include <dirent.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
static void (*ph_edge_also)(int, int);
static void (*say_also)(const char *);
static int level[256];
static int ph_level(int i) { return level[i]; }
static void say(const char *f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); putchar('\n'); }
#include "pbtrace.h"
static long sc[4];
static long score(int p) { return sc[p - 1]; }
static void sw(int n, int on) { level[n] = on; if (ph_edge_also) ph_edge_also(n, on); }
static void tick(int g, int tilt, int bonus, int up, int ball, int pf) { pbt_tick(g, tilt, bonus, up, ball, pf, score); }
int main(int c, char **v)
{
    snprintf(PT.game, sizeof PT.game, "predator 1.0.1");
    pbt_init(v[1], "fast");
    level[7] = 1;
    sw(3, 1);                                 /* the Start press, before the game is one */
    tick(0, 0, 0, 0, 0, 0);
    tick(1, 0, 0, 1, 1, 0);
    if (say_also) say_also("game event ball_start");
    tick(1, 0, 0, 1, 1, 1);                   /* on the playfield */
    sw(9, 1); sw(9, 0);
    sc[0] = 1200; tick(1, 0, 0, 1, 1, 1);
    tick(1, 0, 1, 1, 1, 0);                   /* the bonus, counted once it is over */
    sc[0] = 1500; tick(1, 0, 1, 1, 1, 0);
    tick(1, 0, 0, 1, 2, 0);
    tick(1, 0, 0, 1, 2, 1);
    tick(1, 1, 0, 1, 2, 1);                   /* tilted: the ball ends there */
    tick(1, 0, 0, 1, 2, 0);
    sc[0] = 0; tick(0, 0, 0, 0, 0, 0);
    if (say_also) say_also("not in a game");
    usleep(200000);                           /* the settings go on a thread of their own */
    pbt_flush();
    return 0;
}
"""


@pytest.fixture(scope="module")
def exe(tmp_path_factory):
    d = tmp_path_factory.mktemp("pbtrace")
    (d / "h.c").write_text(HARNESS)
    out = str(d / "h")
    r = subprocess.run(["gcc", "-O1", "-Wall", "-Wno-unused-function", "-I", PADVM, "-o", out, str(d / "h.c"),
                        "-lpthread"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return out


def play(exe, tmp_path, env=None):
    game, pad = tmp_path / "game", tmp_path / "vm"
    (game / "nvram").mkdir(parents=True)
    (game / "nvram" / "settings.bin").write_bytes(b"as it began")
    pad.mkdir()
    (pad / "pad_game_settings" / "nvram").mkdir(parents=True)
    (pad / "pad_game_settings" / "nvram" / "old.bin").write_bytes(b"the last game's")
    return game, pad, lambda: subprocess.run([exe, str(pad)], cwd=str(game), check=True, capture_output=True,
                                             text=True, env=dict(os.environ, **(env or {}))).stdout


@needs_gcc
def test_a_game_is_written_as_the_app_reads_it(exe, tmp_path):
    _game, pad, run = play(exe, tmp_path)
    run()
    text = (pad / "pad_input_trace").read_text()
    game, = MRP.games_in(text)
    assert (game.maker, game.title, game.version, game.runtime) == ("pb", "predator", "1.0.1", "fast")
    assert game.complete and game.scores[0] == 1500
    assert "+3h" in text.split("[trace]")[0]                       # the Start press came before the game
    assert " closed 3,7\n" in text
    assert "+9h" in text and "-9h" in text
    assert "game event ball_start" in text and "not in a game" not in text
    ends = [x for x in text.splitlines() if "ball_end" in x]
    assert [x.split("ms ")[1] for x in ends] == ["ball_end 1 player 1 scores 1500 0 0 0",
                                                 "ball_end 2 player 1 scores 1500 0 0 0"]
    assert os.listdir(str(pad / "pad_game_settings" / "nvram")) == ["settings.bin"]
    assert "[score]" not in text


@needs_gcc
def test_scores_are_written_for_a_video(exe, tmp_path):
    _game, pad, run = play(exe, tmp_path, {"PAD_TRACE_SCORES": "1"})
    run()
    assert "player 1 1200\n" in (pad / "pad_input_trace").read_text()


@needs_gcc
def test_a_file_switches_it_off(exe, tmp_path):
    _game, pad, run = play(exe, tmp_path)
    (pad / "no_input_trace").write_text("")
    assert "input trace: off" in run()
    assert not (pad / "pad_input_trace").exists()


@needs_gcc
def test_a_long_file_is_set_aside_as_a_game_starts(exe, tmp_path):
    _game, pad, run = play(exe, tmp_path)
    (pad / "pad_input_trace").write_text("x" * (2 * 1024 * 1024 + 1))
    run()
    assert (pad / "pad_input_trace.1").stat().st_size == 2 * 1024 * 1024 + 1
    assert len(MRP.games_in((pad / "pad_input_trace").read_text())) == 1


def test_a_game_is_recorded_with_no_modes_picked():
    """A replay without the player's modes still has its scores to compare, and a video its score."""
    with open(os.path.join(PADVM, "pbmodes.h"), encoding="utf-8") as f:
        text = f.read()
    leaves = text[text.index("if (!PM.n && (role == 2"):text.index("%s has no modes")]
    assert "&& !PT.game[0]" in leaves
