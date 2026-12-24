"""PAD-2437: Jersey Jack modes: the flippers stay off after a challenge ends, a lock gives the ball back while a
mode holds the game off, and no ball of a mode's multiball waits for a plunge."""
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JJP = os.path.join(ROOT, "tools", "jjp_emu")
sys.path.insert(0, JJP)


def _src(name="jjpmodes.c"):
    with open(os.path.join(JJP, name), encoding="utf-8") as f:
        return f.read()


def _body(c, head):
    """the function whose definition starts with `head`, to its closing brace"""
    i = c.index(head)
    while c[c.index(")", i):].split("\n", 1)[0].rstrip().endswith(";"):      # a prototype
        i = c.index(head, i + 1)
    return c[i:c.index("\n}", i) + 2]


def _run(tmp_path, prog):
    gcc = shutil.which("gcc")
    if not gcc:
        pytest.skip("no gcc here (runs under WSL)")
    p = tmp_path / "t.c"
    p.write_text(prog, encoding="utf-8", newline="\n")
    subprocess.run([gcc, "-std=gnu11", "-Wall", "-o", str(tmp_path / "t"), str(p)], check=True)
    return subprocess.run([str(tmp_path / "t")], check=True, capture_output=True, text=True).stdout.split("\n")


HEAD = """#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <stdarg.h>
static long T; static long now_ms(void) { return T; }
static int GAME = 1; static int in_game(void) { return GAME; }
static void lg(const char *f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); printf("\\n"); }
"""


# ---- 1. the flippers --------------------------------------------------------

def test_nothing_uses_the_question_as_a_switch():
    """jjpe_flippers_active(bool) only answers; calling it with 0 left the flippers live."""
    for f in ("jjpmodes.c", "jjp_vmode.c"):
        s = _src(f)
        assert "fl_active" not in s and "b14_flip" not in s and "vm_flippers_active" not in s
    assert _src().count('sym("_Z20jjpe_flippers_activeb")') == 1


def test_the_flag_is_read_off_the_games_code(tmp_path):
    c = _src()
    prog = HEAD + _body(c, "static const unsigned char *call_target(") + "\n" + _body(c, "static int fl_flag_off(") + r"""
static unsigned char b[64], act[1];
static void call(int at) { int32_t r = (int32_t)(act - (b + at + 5)); b[at] = 0xe8; memcpy(b + at + 1, &r, 4); }
static void load(int at, int d) { b[at] = 0x0f; b[at+1] = 0xb6; b[at+2] = 0x7b; b[at+3] = (unsigned char)d; }
int main(void) {
    memset(b, 0x90, 64); load(10, 0x3d); call(14); load(30, 0x3d); call(34); printf("%d\n", fl_flag_off(b, 64, act));
    load(30, 0x3c); printf("%d\n", fl_flag_off(b, 64, act));                         /* two places differ */
    memset(b, 0x90, 64); call(14); printf("%d\n", fl_flag_off(b, 64, act));          /* no byte read before it */
    memset(b, 0x90, 64); b[10] = 0x0f; b[11] = 0xb6; b[12] = 0xbb; b[13] = 0x40; b[14] = 1; b[15] = b[16] = 0; call(17);
    printf("%d\n", fl_flag_off(b, 64, act));                                         /* a far byte: disp32 */
    return 0;
}"""
    assert _run(tmp_path, prog)[:4] == [str(0x3d), "-2", "-1", str(0x140)]


def _flip_prog(main):
    c = _src()
    a = c.index("#define FL_CHALLENGE")
    decl = c[a:c.index("static size_t fl_work_sz;")]
    return (HEAD + decl + "\n".join(_body(c, h) for h in (
        "static const char *fl_owner(", "static int fl_set(", "static void fl_tick(")) + main)


def test_the_flippers_stay_off_till_the_last_owner_lets_go(tmp_path):
    out = _run(tmp_path, _flip_prog(r"""
static unsigned char f[3] = {1, 0, 1};
#define SHOW() printf("=%d%d%d\n", f[0], f[1], f[2])
int main(void) {
    printf("=%d\n", fl_set(FL_CODE, 1, "x"));                 /* none found: cannot */
    for (nflp = 0; nflp < 3; nflp++) flp[nflp].b = &f[nflp];
    fl_set(FL_CHALLENGE, 1, "x"); SHOW();
    fl_set(FL_VIDEO, 1, "x"); fl_set(FL_VIDEO, 0, "x"); SHOW();
    f[2] = 1; fl_tick(); SHOW();                              /* the game turned one on */
    fl_set(FL_CHALLENGE, 0, "x"); SHOW();                     /* as they were */
    fl_set(FL_CODE, 1, "x"); GAME = 0; T = 1000; fl_tick(); T = 5000; fl_tick(); SHOW(); T = 6100; fl_tick(); SHOW();
    return 0;
}"""))
    assert [x for x in out if x.startswith("=")] == ["=0", "=000", "=000", "=000", "=101", "=000", "=101"]


def test_every_end_turns_them_off_and_no_ball_comes_back():
    c = _src()
    for head, bit in (("static void ch_over(", "FL_CHALLENGE"), ("static void pr_finish(", "FL_PRACTICE")):
        b = _body(c, head)
        assert "drain_begin(" in b and "fl_set(%s, 1" % bit in b
    d = _body(c, "static void drain_begin(")
    assert "ch_draining = 1" in d and "mb_kill_saver()" in d and "mbw_stop(" in d
    # the game ends a ball only on a valid playfield, and its hook may start a ball save: valid first, then no saver
    assert d.index("pf_force_valid()") < d.index("mb_kill_saver()")
    assert "_Z%dvalid_playfield_force_valid_playfieldv" % len("valid_playfield_force_valid_playfield") in c
    for head in ("static void serve_multiball(", "static void add_a_ball(", "static void ball_save_start("):
        assert _body(c, head).split("\n")[2].strip().startswith("if (drain_no("), head
    assert "if (ch_draining) return &drain_pm;" in _body(c, "static pm_t *holder(")
    assert _body(c, "static void starts_tick(").index("fl_tick();") > 0
    t = _body(_src("jjp_vmode.c"), "static void drain_tick(")
    assert "balls_in_play() > 1" in t and "vm_search_pause()" in t and "saver_running()" in t


# ---- 2. the locks -----------------------------------------------------------

def test_a_lock_award_is_shut_only_for_a_multiball_the_mode_refuses():
    c = _src()
    sync = _body(c, "static void award_sync(void)")
    assert "awards[i].lock ? h1 && !lock_allowed(h1, i) : h0 != NULL" in sync
    assert "if (want[i] == awards[i].on) continue;" in sync
    assert '"11award_locksE", 14' in c and '"10award_lockE", 13' in c


def test_the_count_before_the_mode_is_kept_and_nothing_above_it(tmp_path):
    c = _src()
    a = c.index("#define MAX_LOCKDEV")
    decl = c[a:c.index("static uintptr_t lk_skip[8];")]
    out = _run(tmp_path, HEAD + "typedef struct { char name[96]; } pm_t; static pm_t M = {\"KTR\"}; static pm_t *H;\n"
               "static pm_t *holder(int mb) { return H; }\n"
               "static const char *object_name(void *o) { return \"lock\"; }\n"
               "static int lock_ours(void *o) { return ((long *)o)[1] != 9; }\n"
               "static int allowed(pm_t *m, void *o, uintptr_t v) { return ((long *)o)[1] == 5; }\n" + decl
               + _body(c, "static void lock_watch(") + r"""
static long d[4][3] = {{1, 0, 1}, {1, 0, 0}, {1, 5, 0}, {1, 9, 6}};   /* vtable, kind, count */
static void set(void *o, int n) { ((long *)o)[2] = n; }
static int get(void *o) { return (int)((long *)o)[2]; }
#define SHOW() printf("=%ld%ld%ld%ld\n", d[0][2], d[1][2], d[2][2], d[3][2])
int main(void) {
    static char nd[4][32]; static void *head;
    for (int i = 0; i < 4; i++) { *(void **)(nd[i] + 8) = d[i]; *(void **)(nd[i] + 24) = i < 3 ? nd[i + 1] : NULL; }
    head = nd[0]; lk_list = &head; lk_set = set; lk_get = get;
    lock_watch(); H = &M; lock_watch(); SHOW();
    d[0][2] = 2; d[1][2] = 1; d[2][2] = 1; d[3][2] = 7; lock_watch(); SHOW();   /* one locked before stays; allowed and trough alone */
    d[0][2] = 0; lock_watch(); d[0][2] = 1; lock_watch(); SHOW();               /* let go by the game: not put back */
    H = NULL; lock_watch(); d[1][2] = 2; lock_watch(); SHOW();                  /* the mode is over: the game's own locks */
    return 0;
}""")
    assert [x for x in out if x.startswith("=")] == ["=1006", "=1017", "=0017", "=0217"]


# ---- 3. the shooter lane ----------------------------------------------------

def test_a_ball_in_the_lane_is_launched_after_half_a_second_then_retried(tmp_path):
    v = _src("jjp_vmode.c")
    out = _run(tmp_path, HEAD + "\n".join(re.findall(r"#define MBW_\w+ .*", v)) + "\n" + _body(v, "static int lane_due(") + r"""
int main(void) {
    printf("%d%d%d\n", lane_due(9000, 0, 0, 0), lane_due(1499, 1000, 0, 0), lane_due(1500, 1000, 0, 0));
    printf("%d%d\n", lane_due(3999, 1000, 1500, 1), lane_due(4000, 1000, 1500, 1));
    printf("%d%d\n", lane_due(11000, 1000, 1500, 4), lane_due(11500, 1000, 1500, 4));
    return 0;
}""")
    assert out[:3] == ["001", "01", "01"]


def test_auto_launch_is_on_by_default_and_from_the_start():
    c = _src()
    assert "m->auto_launch = 1;" in c and '!strcmp(k, "auto_launch")' in c
    assert "if (m->mb_balls && m->auto_launch) mbw_start(m);" in _body(c, "static void start_mode(pm_t *m, int idx)")
    t = _body(_src("jjp_vmode.c"), "static void mbw_tick(")
    assert "!m->auto_launch || hb.on || vmp.on" in t


def test_the_editor_has_the_row_and_the_checker_the_key():
    import mkjjpmodes
    from pinball_decryptor.plugins.jjp import custom_modes as cm
    assert mkjjpmodes.KEYS["auto_launch"] == ("yes", "no")
    src = open(cm.__file__, encoding="utf-8").read()
    assert '"auto_launch": "Launch balls by itself"' in src and '"auto_launch": "yes"' in src
