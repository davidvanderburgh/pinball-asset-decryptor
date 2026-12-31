"""PAD-2792 (DoomWalrus666, Split Flipper Battle): every ball of a round is saved until it ends, the added ones too; the
balls are home and the shooter lane empty before the combos' turns begin; and the game a battle ends keeps its count of
players, so the score panel at the match draws player 2's box as player 2's."""
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDK = os.path.join(ROOT, "tools", "spike2_emu", "modes", "sdk")
CC = shutil.which("gcc") or shutil.which("cc") or shutil.which("clang")
needs_cc = pytest.mark.skipif(not CC or os.name == "nt", reason="needs a C compiler (WSL or Linux)")


def _read(name):
    with open(os.path.join(SDK, name), encoding="utf-8") as f:
        return f.read()


def _lift(src, signature):
    i = src.index(signature)
    while src.find(";", i) < src.find("{", i):
        i = src.index(signature, i + 1)
    depth = 0
    for k in range(src.index("{", i), len(src)):
        depth += {"{": 1, "}": -1}.get(src[k], 0)
        if depth == 0:
            return src[i:k + 1]
    raise AssertionError("unbalanced braces after " + signature)


def _run(tmp_path, code):
    (tmp_path / "t.c").write_text(code, encoding="utf-8")
    r = subprocess.run([CC, "-std=gnu17", "-Wall", "-Wno-unused", "-o", str(tmp_path / "t"), str(tmp_path / "t.c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, timeout=20).stdout.split()


BATTLE = r"""
#include <stdio.h>
#include <string.h>
static void pm_log(const char *f, ...) { (void)f; }
enum { P_IDLE, P_READY, P_ROUND, P_COMBO, P_TIE };
enum { PM_HELD_LANE = 1, PM_HELD_SCOOP };
static struct { int phase, round, guard, trough, draining, home, sg, regive; unsigned want;
    unsigned long round_t0, round_ms, guard_at, kept_at, save_until, short_t0, clear_t0, lane_t0, drain_t0; } b;
static unsigned long T;
static int play, lane, knows = 1, launches, held_on, trh, refuse;
static long left;
static unsigned asked, asked_s;
static unsigned long now_ms(void) { return T; }
static int pm_balls_in_play(void) { return play; }
static long pm_ball_save_left(void) { return left; }
static int pm_multiball_start(unsigned n, unsigned s) { if (refuse) return 0; asked = n; asked_s = s; left = s * 1000; return 1; }
static int pm_ball_save(unsigned s) { return refuse ? 0 : (asked = 1, asked_s = s, left = s * 1000, 1); }
static int pm_trough_hold(int on) { trh = on; return 1; }
static int pm_trough_kept(void) { return trh && play == 0; }
static int pm_ball_in_shooter_lane(void) { return lane; }
static int pm_ball_held(void) { return lane == 1 && play < 2 ? PM_HELD_LANE : 0; }
static int pm_in_game(void) { return 1; }
static int pm_lane_launch(void) { if (!knows) return -1; if (lane != 1) return 0; launches++; lane = 0; return 1; }
static void hold(int on) { held_on = b.sg = on; }
"""


def _battle():
    src = _read("battle_mode.c")
    out = [BATTLE]
    for line in ("#define SERVE_STOP_MS", "#define SAVE_AHEAD_MS", "#define CLEAR_MS"):
        i = src.index(line)
        out.append(src[i:src.index("\n", i)].split("/*")[0])
    for sig in ("static unsigned serve_secs(", "static int round_save(", "static int serve_more(",
                "static void guard_off(", "static void guard_tick(", "static void regive_off(",
                "static void drain_tick("):
        out.append(_lift(src, sig))
    return "\n".join(out)


@needs_cc
def test_every_ball_of_the_round_is_saved_added_ones_too(tmp_path):
    out = _run(tmp_path, _battle() + r"""
int main(void)
{
    int r;
    b.phase = P_ROUND; b.want = 2; b.round_t0 = 0; b.round_ms = 60000; play = 2;
    round_save(serve_secs(60)); printf("%u/%u ", asked, asked_s);
    T = 30000; r = serve_more(3); printf("%d %u %u/%u ", r, b.want, asked, asked_s);      /* 2 + 3, to the round's end */
    play = 5; left = 0; asked = 0; b.guard = 1; guard_tick(); printf("%u ", asked);  /* all in play: nothing asked */
    T = 40000; play = 3; guard_tick(); printf("%u ", asked);
    T = 40600; guard_tick(); printf("%u/%u ", asked, asked_s);                     /* cut short: all five come back */
    T = 45000; play = 2; asked = 0; guard_tick(); T = 46000; guard_tick(); printf("%u ", asked);  /* its save runs */
    left = 0; T = 57500; guard_tick(); T = 58600; guard_tick(); printf("%u ", asked);  /* none served as it ends */
    T = 50000; refuse = 1; r = serve_more(1); printf("%d %u ", r, b.want); refuse = 0;
    r = serve_more(4); printf("%d %u ", r, b.want);                                       /* six at most */
    b.phase = P_COMBO; printf("%d", serve_more(1));                                /* no round plays */
    return 0;
}
""")
    assert out == ["2/58", "1", "5", "5/28", "0", "0", "5/18", "0", "0", "0", "5", "1", "6", "0"]


@needs_cc
def test_the_balls_are_home_and_the_lane_empty_before_the_combos(tmp_path):
    out = _run(tmp_path, _battle() + r"""
static void go(unsigned long ms) { unsigned long e = T + ms; for (; T < e; T += 16) drain_tick(); }
static void start(int balls, int in_lane) { memset(&b, 0, sizeof b); b.phase = P_COMBO; b.trough = trh = 1;
    b.draining = 1; b.drain_t0 = T; play = balls; lane = in_lane; launches = held_on = 0; }
int main(void)
{
    T = 1000;
    start(1, 1); go(1000); printf("%d%d%d ", launches, b.home, lane);     /* the lane ball goes out: not home yet */
    play = 0; go(1000); printf("%d", b.home); go(700); printf("%d%d ", b.home, held_on);
    lane = 1; go(100); printf("%d%d ", launches, lane);                   /* one that comes later goes out as well */
    start(0, 0); go(1000); play = 1; lane = 1; go(1000); printf("%d", b.home); play = 0; go(1700); printf("%d ", b.home);
    start(1, 0); go(24000); printf("%d", b.home); go(2000); printf("%d ", b.home);   /* a stuck ball: 25 s */
    knows = 0; start(1, 1); go(4000); printf("%d", b.home); go(1500); printf("%d ", b.home);   /* no launch known */
    knows = 1; start(1, 1); b.trough = trh = 0; hold(1); go(1000); printf("%d%d", launches, b.home);   /* others: the lane is home */
    return 0;
}
""")
    assert out == ["100", "011", "20", "01", "01", "01", "01"]


@needs_cc
def test_only_the_player_change_sees_fewer_players(tmp_path):
    rt = _read("pad_mode_runtime.c")
    out = _run(tmp_path, r"""
#include <stdio.h>
#define say(...) ((void)0)
static unsigned char count = 2; static int chg_over_set = 1; static unsigned up = 1, seen, answer;
static unsigned pm_player(void) { return up; }
static void *data(const char *n) { (void)n; return &count; }
static unsigned game(unsigned a, unsigned b, unsigned c, unsigned d) { seen = count; return answer; }
static unsigned (*coop_change_game)(unsigned, unsigned, unsigned, unsigned) = game;
""" + _lift(rt, "static unsigned chg_over_change(") + r"""
int main(void)
{
    answer = 1; chg_over_change(0, 0, 0, 0); printf("%u%u%d ", seen, count, chg_over_set);   /* an extra ball */
    answer = 0; chg_over_change(0, 0, 0, 0); printf("%u%u%d ", seen, count, chg_over_set);   /* over */
    up = 2; chg_over_change(0, 0, 0, 0); printf("%u%u", seen, count);
    return 0;
}
""")
    assert out == ["121", "120", "22"]


def test_the_sources():
    src, rt = _read("battle_mode.c"), _read("pad_mode_runtime.c")
    assert "serve_more(" in _lift(src, "static void apply_kind(") and "pm_multiball_add(" not in src
    assert "(b.home || !b.draining)) combo_turn(0);" in _lift(src, "static void step_combo(")
    assert "cfg.combo_intro || b.draining" in _lift(src, "static void combo_start(")
    end = _lift(src, "static void round_end(")
    assert end.index("pm_ball_save_end();") < end.index("} else hold(1);")       # the plunger fires until they are home
    wrap = _lift(rt, "static unsigned coop_change_wrap(")
    assert wrap.index("chg_over_change(") < wrap.index("if (!n) return")
    stop = _lift(rt, "int pm_challenge_end_game(void)")
    assert stop.index("chg_change_ready()") < stop.index("= (unsigned char)p;")  # written only where it cannot be wrapped
    assert "lane_going()" in _lift(rt, "static int sg_fire_held(") and "lane_going()" in _lift(rt, "static void sg_wait_hold(")
    hdr, doc = _read("pad_mode.h"), _read("MODE_PARAMETERS.md") + _read("MODE_SDK.md")
    for name in ("pm_lane_launch", "pm_ball_save_left", "pm_ball_save_end"):
        assert " %s(void);" % name in hdr and "`%s()`" % name in doc, name


@needs_cc
@pytest.mark.skipif(sys.platform == "darwin", reason="Apple clang refuses PM_REGISTER's ELF section name")
def test_the_battle_compiles(tmp_path):
    """Its C is built with each card, not with the runtime: a slip here only showed as a card that would not build."""
    (tmp_path / "t.c").write_text('static const char BATTLE_CFG[] = "";\n#include "battle_mode.c"\n')
    r = subprocess.run([CC, "-std=gnu17", "-fsyntax-only", "-I", SDK, str(tmp_path / "t.c")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
