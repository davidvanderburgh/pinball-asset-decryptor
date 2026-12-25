"""PAD-2445: Jersey Jack modes: while a mode holds the game off, no game mode or multiball starts, not by a direct
call either; the lit mystery waits; and a hole gives the ball back in about 1.5 s."""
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


def _between(c, a, b):
    i = c.index(a)
    return c[i:c.index(b, i)]


def _run(tmp_path, prog):
    gcc = shutil.which("gcc")
    if not gcc or sys.platform != "linux" or os.uname().machine != "x86_64":
        pytest.skip("needs gcc on x86-64 Linux (runs under WSL)")
    p = tmp_path / "t.c"
    p.write_text(prog, encoding="utf-8", newline="\n")
    subprocess.run([gcc, "-std=gnu11", "-O1", "-Wall", "-Wno-unused", "-pthread", "-o", str(tmp_path / "t"), str(p)], check=True)
    r = subprocess.run([str(tmp_path / "t")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout.split("\n")


HEAD = r"""#define _GNU_SOURCE
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <stdarg.h>
#include <pthread.h>
#include <execinfo.h>
#include <elf.h>
#include <sys/mman.h>
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
static long T = 1000; static long now_ms(void) { return T; }
static void lg(const char *f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); printf("\n"); }
typedef struct { char name[96]; } pm_t;
static pm_t M = {"KTR"}; static pm_t *H; static pm_t *holder(int mb) { (void)mb; return H; }
"""

# ---- the function gate ------------------------------------------------------

# Three starts as the games have them, in a page of their own: the base's, a class's own start that only jumps to it
# (9 bytes, filled up to 16, as Godfather's SicilyMB::start), and a class's own that calls it; and a restart.
STARTS = r"""
typedef struct { uintptr_t vt; uintptr_t orig, orig_re; unsigned char mb; unsigned refused; long last_log; } hvt_t;
static hvt_t hvts[8]; static int nhvt;
static uintptr_t mode_start_fn, ti_mbr = 1;
static int base_runs, asked, refusing; static void *letgo;
static int count_start(void *self) { (void)self; base_runs++; return 1; }
__asm__(".pushsection .text\n"
        ".p2align 12\n"
        ".globl f_base, f_jump, f_call, f_re, f_tiny\n"
        "f_base: endbr64\n sub $8,%rsp\n mov $7,%eax\n call *count_start_p(%rip)\n add $8,%rsp\n ret\n .size f_base,.-f_base\n"
        ".p2align 4\nf_jump: endbr64\n .byte 0xe9\n .long f_base-.-4\n.p2align 4\n"
        "f_call: endbr64\n push %rbx\n mov %rdi,%rbx\n sub $16,%rsp\n mov %rbx,%rdi\n call f_base\n add $16,%rsp\n pop %rbx\n ret\n"
        ".p2align 4\nf_re: endbr64\n push %rbx\n mov %rdi,%rbx\n sub $16,%rsp\n call f_base\n add $16,%rsp\n pop %rbx\n ret\n"
        ".p2align 4\nf_tiny: xor %eax,%eax\n ret\n .p2align 12\n .popsection\n");
extern int f_base(void *), f_jump(void *), f_call(void *), f_re(void *), f_tiny(void *);
int (*count_start_p)(void *) = count_start;
static struct obj { uintptr_t vt; } sicily = {101}, turf = {102}, ours = {103}, stranger = {999};
static int is_ours(void *o) { return o == &ours; }
static hvt_t *hvt_of(uintptr_t vt) { for (int i = 0; i < nhvt; i++) if (hvts[i].vt == vt) return &hvts[i]; return NULL; }
static int refuse(void *self, hvt_t *h, const char *what) { (void)what; asked++; if (!H || self == letgo) return 0; h->refused++; return 1; }
static int page_prot(uintptr_t a) { (void)a; return PROT_READ | PROT_EXEC; }
static void *sym(const char *n) { return strstr(n, "13MultiballRule5start") ? (void *)f_base : NULL; }
static void walk_dynsym_type(int type, void (*cb)(const char *, uintptr_t, size_t))
{
    (void)type;
    cb("_ZN13MultiballRule5startEv", (uintptr_t)f_base, 32); cb("_ZN8SicilyMB5startEv", (uintptr_t)f_jump, 9);
    cb("_ZN9TurfWarMB5startEv", (uintptr_t)f_call, 28); cb("_ZN9TurfWarMB7restartEv", (uintptr_t)f_re, 25);
    cb("_ZN4None5startEv", (uintptr_t)f_tiny, 3);
}
static void hv(uintptr_t vt, void *f, void *re) { hvts[nhvt].vt = vt; hvts[nhvt].mb = 1; hvts[nhvt].orig = (uintptr_t)f; hvts[nhvt++].orig_re = (uintptr_t)re; }
"""


def _gate():
    return _between(_src(), "#define MAX_FG 96", "static void passed(void *self, hvt_t *h, const char *what, int r)\n{") \
        + "static void passed(void *self, hvt_t *h, const char *what, int r) { (void)self; (void)h; printf(\"passed %s %d\\n\", what, r); }\n"


def _fg(tmp_path, body):
    return _run(tmp_path, HEAD + STARTS + _gate() + r"""
static unsigned char was[4096];
static int same(void) { return !memcmp(was, (void *)f_base, sizeof was); }
int main(void) {
    hv(101, f_jump, NULL); hv(102, f_call, f_re); hv(104, f_tiny, NULL);
    memcpy(was, (void *)f_base, sizeof was);
    fg_install();
    CHECK(same());
""" + body + "\n    printf(\"done\\n\"); return 0; }\n")


def test_a_direct_start_is_refused_and_every_byte_goes_back(tmp_path):
    out = _fg(tmp_path, r"""
    H = &M; fg_sync(); CHECK(!same());
    CHECK(f_jump(&sicily) == 0 && f_call(&turf) == 0 && f_re(&turf) == 0 && f_base(&turf) == 0);
    CHECK(base_runs == 0 && asked == 4);
    CHECK(f_base(&stranger) == 0 && base_runs == 0);          /* a class the walk did not find */
    H = NULL; fg_sync(); CHECK(same());
    asked = 0; CHECK(f_jump(&sicily) == 1 && f_re(&turf) == 1 && base_runs == 2 && asked == 0);""")
    assert "done" in out
    # 9 bytes and padding is enough; 3 bytes is not, and the log names it
    assert any("function gate on 4 start and restart function(s)" in x and "_ZN4None5startEv(3)" in x for x in out)


def test_an_allowed_start_goes_all_the_way_with_one_question(tmp_path):
    """SicilyMB::start jumps on to MultiballRule::start, which is shut as well."""
    out = _fg(tmp_path, r"""
    H = &M; fg_sync(); letgo = &sicily;
    CHECK(f_jump(&sicily) == 1 && base_runs == 1 && asked == 1);
    CHECK(f_jump(&sicily) == 1 && base_runs == 2 && asked == 2);     /* and shut again behind it */
    CHECK(f_call(&turf) == 0 && base_runs == 2);
    CHECK(f_base(&ours) == 1 && base_runs == 3 && asked == 3);       /* a mode of ours is never asked about */
    CHECK(fg_call((uintptr_t)f_call, &turf) == 1 && base_runs == 4 && asked == 3);   /* the slot gate asked already */
    CHECK(f_call(&turf) == 0);
    H = NULL; fg_sync(); CHECK(same());""")
    assert out.count("passed start 1") == 2 and "done" in out


def test_what_an_allowed_start_starts_itself_goes_too(tmp_path):
    """Guns N' Roses' song starts its Rock Meter from its own setup: a mode that allows the song gets a whole song."""
    out = _fg(tmp_path, r"""
    static int inner; inner = 0;
    int nest(void *self) { base_runs++; if (self == &sicily) inner = f_call(&turf); return 1; }
    count_start_p = nest;
    H = &M; fg_sync(); letgo = &sicily;
    CHECK(f_jump(&sicily) == 1 && inner == 1 && base_runs == 2 && asked == 1);
    CHECK(f_call(&turf) == 0 && base_runs == 2);             /* on its own it is still refused */
    letgo = NULL; inner = 0;
    CHECK(f_jump(&sicily) == 0 && inner == 0 && base_runs == 2);
    H = NULL; fg_sync(); CHECK(same());""")
    assert "done" in out


def test_bytes_decrypted_between_two_holds_are_kept(tmp_path):
    out = _fg(tmp_path, r"""
    H = &M; fg_sync(); H = NULL; fg_sync(); CHECK(same());
    mprotect((void *)f_base, 4096, PROT_READ | PROT_WRITE | PROT_EXEC);
    unsigned char *c = (unsigned char *)f_call;
    c[0] = 0x0f; c[1] = 0x1f; c[2] = 0x40; c[3] = 0x00;       /* the envelope wrote other bytes: a 4-byte nop here */
    memcpy(was, (void *)f_base, 4096);
    H = &M; fg_sync(); CHECK(f_call(&turf) == 0); H = NULL; fg_sync();
    CHECK(same() && f_call(&turf) == 1);""")
    assert "done" in out


def test_a_start_killed_half_way_is_shut_again(tmp_path):
    out = _fg(tmp_path, r"""
    H = &M; fg_sync(); int i; for (i = 0; fgs[i].f != (unsigned char *)f_call; i++) {}
    fgl[0].self = &turf; fgl[0].th = pthread_self(); fgl[0].g = i; fgl[0].at = T; fg_open(i);     /* its proc is gone */
    fg_sync(); CHECK(!fgs[i].on);
    T += FG_STALE_MS + 1; fg_sync(); CHECK(fgs[i].on && f_call(&turf) == 0 && base_runs == 0);
    H = NULL; fg_sync(); CHECK(same());""")
    assert "done" in out


def test_every_start_of_ours_goes_past_the_function_gate():
    c = _src()
    # the only place that calls a game's start by its address
    assert not re.search(r"\(\(int \(\*\)\(void \*\)\)h->orig(_re)?\)\(self\)", c)
    assert "int r = fg_call(h->orig, self);" in c and "int r = fg_call(h->orig_re, self);" in c
    place = _between(c, "static void place_game_start(", "\n}")
    assert "fg_call(f, self)" in place
    assert c.count("fg_sync();") >= 2 and "if (hold_wanted) fg_sync();" in c


# ---- the awards -------------------------------------------------------------

def test_an_award_keeps_the_bytes_it_has_when_it_is_shut():
    sync = _between(_src(), "static void award_sync(void)", "\n}")
    assert sync.index("memcpy(awards[i].orig, awards[i].f, 12);") < sync.index("award_write(i, b)")


def _awards(tmp_path, names):
    c = _src()
    calls = " ".join('cb("%s", 0x%x, %d);' % (n, i * 64 + (1 << 20), sz) for i, (n, sz) in enumerate(names))
    prog = HEAD + r"""
#define MAX_AWARDS 48
static struct { char name[96]; unsigned char *f; size_t sz; unsigned char orig[12]; int lock; char cls[64], objs[200]; } awards[MAX_AWARDS];
static int nawards;
#define memcpy(a, b, n) ((void)(b))
/* the game's globals: sicily_mb is a multiball, coma a Mode */
typedef struct { uintptr_t vt; int mb; } hvt_t;
static hvt_t kinds[2] = { { 1, 1 }, { 2, 0 } };
static uintptr_t sicily = 1, coma = 2;
static void *sym(const char *n) { return !strcmp(n, "sicily_mb") ? &sicily : !strcmp(n, "coma") ? &coma : NULL; }
static hvt_t *hvt_of(uintptr_t v) { return v == 1 || v == 2 ? &kinds[v - 1] : NULL; }
static const char *class_name(uintptr_t v) { (void)v; return "SicilyMB"; }
""" + _between(c, "static int aw_mystery, aw_dispatch;", "\n/* the globals of a lock award's class") + r"""
static void walk(void (*cb)(const char *, uintptr_t, size_t)) { """ + calls + r""" }
int main(void) {
    walk(cb_awards);
    if (!aw_mystery) { aw_dispatch = 1; walk(cb_awards); }
    for (int i = 0; i < nawards; i++) printf("%s%s%s\n", awards[i].name, awards[i].lock == 2 ? awards[i].objs : "", awards[i].lock == 2 ? awards[i].cls : "");
    return 0; }
"""
    return [x for x in _run(tmp_path, prog) if x]


GF = [("_Z24family_select_award_funcb", 64), ("_Z20mystery_shot_collecty", 700), ("_Z20mystery_shot_collectv", 300),
      ("_Z21mystery_shot_dispatchv", 200), ("_ZN10CompoundMB11award_locksEi", 90), ("_ZN9ExtraBall5awardEv", 80)]
GNR = [("_Z21itf_button_award_funcv", 64), ("_Z25gnr_mystery_shot_dispatchv", 300), ("_ZN7Baptism10award_lockEv", 90)]


def test_the_mystery_is_an_award(tmp_path):
    gf = ["family_select_award_func", "mystery_shot_collect", "mystery_shot_collect", "CompoundMB::award_locks"]
    gnr = ["itf_button_award_func", "Baptism::award_lock", "gnr_mystery_shot_dispatch"]
    import jjpport

    class Elf:
        pass
    for names, want in ((GF, gf), (GNR, gnr)):
        e = Elf()
        e.syms = {n: (0x1000 + i, sz) for i, (n, sz) in enumerate(names)}
        e.funcs = set(e.syms)
        assert jjpport.award_functions(e) == want
        assert _awards(tmp_path, names) == want


def test_a_refused_multiball_stays_lit(tmp_path):
    names = GF + [("_Z26sicily_mb_qualifying_resetv", 167), ("_Z21coma_qualifying_resetv", 104),
                  ("_Z24nothing_qualifying_resetv", 50)]
    # it goes with its multiball, so a mode that lets sicily_mb run lets the reset run too
    assert _awards(tmp_path, names)[-1] == "sicily_mb_qualifying_reset sicily_mb SicilyMB"
    assert len(_awards(tmp_path, names)) == 5


# ---- the holes --------------------------------------------------------------

PROCS = r"""
#define VMJ_HOLDERS 16
#define PROC_TICKS 125
static unsigned (*p_cret)(unsigned, void (*)(unsigned), int);
static unsigned (*p_create)(unsigned, void (*)(unsigned), int, int);
static void (*p_sleep)(unsigned);
static int (*p_exists)(unsigned);
static int (*am_proc)(void);
static int hold_wanted = 1;
static struct { uintptr_t *vt; int slot; uintptr_t orig; } vm_kvts[VMJ_HOLDERS]; static int vm_nkvts;
static const char *hb_name(void *o) { (void)o; return "mbd_scoop"; }
static int byte_off_in(const char *v, const char *f) { (void)v; (void)f; return -1; }
static int derives(uintptr_t t, uintptr_t b, int d) { (void)t; (void)b; (void)d; return 1; }
static const char *class_name(uintptr_t vt) { (void)vt; return "Scoop"; }
static int store_slot(uintptr_t *s, uintptr_t v) { *s = v; return 1; }
static void *sym(const char *n) { (void)n; return NULL; }
static int proc_api(void) { return 1; }
static int ticks, takes, runs, ended, alive, kills; static unsigned pid; static void (*pfn)(unsigned);
static int hold_at = -1;
/* a proc of one kind: it runs `takes` ticks and is over, unless it is killed */
static int left;
static void t_sleep(unsigned n) { while (n--) { ticks++; T += 8; if (ticks == hold_at) H = &M; if (alive && --left <= 0) { pfn(pid); alive = 0; } } }
static int t_exists(unsigned id) { return alive && id == pid; }
static unsigned t_cret(unsigned id, void (*f)(unsigned), int s) { CHECK(s == 0x7f); pid = id; pfn = f; alive = 1; left = takes; return 1; }
static void t_kill(unsigned id) { CHECK(id == pid); alive = 0; kills++; }
static int t_am(void) { return 1; }
static long prekick(void *self, int n) { CHECK(n == 3); runs++; return 0; }
static long settle(void *self) { T += 400; return 1; }
static uintptr_t vt[2]; static struct { uintptr_t *vt; } scoop = { vt };
"""


def _pk(tmp_path, body):
    gate = _between(_src("jjp_vmode.c"), "#define PK_CAP ", "/* every device's kick, while no play holds it")
    return _run(tmp_path, HEAD + PROCS + gate + r"""
int main(void) {
    p_cret = t_cret; p_sleep = t_sleep; p_exists = t_exists; p_kill = t_kill; am_proc = t_am;
    pk_nvts = 1; pk_vts[0].vt = vt; pk_vts[0].orig = (uintptr_t)prekick; pk_vts[0].sorig = (uintptr_t)settle;
""" + body + "\n    printf(\"done\\n\"); return 0; }\n")


def test_the_cap_gives_the_ball_back(tmp_path):
    out = _pk(tmp_path, r"""
    H = &M; takes = 2001;
    CHECK(settle_gate(&scoop) == 1); pk_gate(&scoop, 3); dw_out(&scoop, 0);
    CHECK(ticks == PK_CAP && kills == 1 && runs == 0 && !alive);""")
    assert '"KTR": mbd_scoop gave the ball back after 1.29 s (the game was still waiting; let go at the cap)' in out


def test_a_prekick_that_is_done_early_is_not_cut(tmp_path):
    out = _pk(tmp_path, r"""
    H = &M; takes = 60; settle_gate(&scoop); pk_gate(&scoop, 3); dw_out(&scoop, 0);
    CHECK(ticks == 60 && runs == 1 && kills == 0);""")
    assert '"KTR": mbd_scoop gave the ball back after 0.88 s' in out


def test_the_games_own_play_waits_as_long_as_it_likes(tmp_path):
    out = _pk(tmp_path, r"""
    takes = 2001; settle_gate(&scoop); pk_gate(&scoop, 3); dw_out(&scoop, 0);
    CHECK(ticks == 2001 && runs == 1 && kills == 0);""")
    assert not any("gave the ball back" in x for x in out)


def test_a_mode_started_from_the_hole_caps_the_wait_too(tmp_path):
    _pk(tmp_path, r"""
    takes = 2001; hold_at = 300; pk_gate(&scoop, 3);
    CHECK(kills == 1 && ticks >= 300 + PK_CAP - 1 && ticks <= 300 + PK_CAP);""")


def test_without_a_proc_the_wait_is_short(tmp_path):
    _pk(tmp_path, r"""
    p_cret = NULL; pk_gate(&scoop, 3); CHECK(runs == 1 && ticks == 0);          /* the game's own play: its own prekick */
    H = &M; pk_gate(&scoop, 3); CHECK(runs == 1 && ticks == PK_PLAIN);""")


def test_the_ball_search_on_an_empty_hole_is_not_a_stay(tmp_path):
    """Seen live on Guns N' Roses: the settle ran at power-up, the ball search kicked a minute later."""
    out = _pk(tmp_path, """
    H = &M; settle_gate(&scoop); T += 60000; dw_out(&scoop, 0);
    dw_out(&scoop, 1);""")
    assert len([x for x in out if "gave the ball back" in x]) == 1


def test_a_ball_the_mode_holds_says_so(tmp_path):
    out = _pk(tmp_path, r"""
    H = &M; takes = 60; settle_gate(&scoop); pk_gate(&scoop, 3); dw_kept(&scoop); T += 5000; dw_out(&scoop, 0);""")
    assert '"KTR": mbd_scoop gave the ball back after 5.88 s (held by the mode)' in out
    v = _src("jjp_vmode.c")
    assert "if (hb.on && hb_keep(self, n)) { dw_kept(self); return 1; }" in v
    assert "if (hold_wanted) hb_install();" in _src()


def test_the_trough_and_the_plungers_are_left_alone():
    inst = _between(_src("jjp_vmode.c"), "static void pk_install(void)", "\n}")
    for n in ("_ZN6Trough7prekickEi", "_ZN9TroughJam7prekickEi", "_ZN11Autoplunger7prekickEi", '"lunger"'):
        assert n in inst
