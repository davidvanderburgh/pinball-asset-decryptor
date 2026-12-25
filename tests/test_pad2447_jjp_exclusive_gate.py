"""PAD-2447: Jersey Jack modes: while a mode of ours holds the game off, the multiballs it refuses are told that a
wizard mode runs, so their lock lights go off and Godfather's lift ramp comes down. Everybody else gets the game's
own answer, so the drop targets still come back up."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_pad2445_jjp_hold_gates import HEAD, _between, _run, _src  # noqa: E402

GATE = _between(_src(), "/* ---- exclusive gate (PAD-2447)", "\n/* ---- sound ---")

# The game: its own question in a page of machine code, and a small caller for each function that asks it.
GAME = HEAD.replace("typedef struct { char name[96]; } pm_t;",
                    "typedef struct { char name[96]; char allow[96]; int mb; } pm_t;") \
           .replace('static pm_t M = {"KTR"};', 'static pm_t M = {"KTR", "", 1}, M2 = {"OTHER", " sicily_mb ", 1};') \
           .replace("{ (void)mb; return H; }", "{ return H && (!mb || H->mb) ? H : NULL; }") + r"""
static int allow_has(pm_t *m, const char *n) { char k[160]; snprintf(k, sizeof k, " %s ", n); return strstr(m->allow, k) != NULL; }
static unsigned char *pg; static int answer, asked, updates;
static void upd(void) { updates++; }
static uintptr_t vt_s[4], vt_t[4], vt_b[4], sicily_mb[2], turf_war_mb[2], bad_guy[2], ti_mbr = 8, ti_s[4], ti_t[4], ti_b[4];
static struct { const char *n; int at; } fn[] = { %(FN)s };
#define NFN (int)(sizeof fn / sizeof *fn)
#define AT(i) (pg + 0x100 + 0x40 * (i))
static void *sym(const char *n) {
    if (!strcmp(n, "_Z32game_any_exclusive_modes_runningv")) return %(HAS)s ? pg : NULL;
    if (!strcmp(n, "_Z15update_all_soonv")) return (void *)upd;
    if (!strcmp(n, "_ZTV8SicilyMB")) return vt_s; if (!strcmp(n, "_ZTV9TurfWarMB")) return vt_t;
    return NULL; }
static int derives(uintptr_t t, uintptr_t b, int d) { (void)b; (void)d; return t == (uintptr_t)ti_s || t == (uintptr_t)ti_t; }
static void walk_dynsym(void (*cb)(const char *, uintptr_t, size_t)) {
    cb("_ZTI8SicilyMB", (uintptr_t)ti_s, 24); cb("_ZTI9TurfWarMB", (uintptr_t)ti_t, 24); cb("_ZTI6BadGuy", (uintptr_t)ti_b, 24);
    cb("sicily_mb", (uintptr_t)sicily_mb, 16); cb("turf_war_mb", (uintptr_t)turf_war_mb, 16); cb("bad_guy", (uintptr_t)bad_guy, 16); }
static void walk_dynsym_type(int t, void (*cb)(const char *, uintptr_t, size_t)) {
    (void)t; for (int i = 0; i < NFN; i++) if (fn[i].n) cb(fn[i].n, (uintptr_t)AT(i), 0x40);
    cb("_Z32game_any_exclusive_modes_runningv", (uintptr_t)pg, 0x40); }
static struct { char cls[64]; int lock; } awards[1]; static int nawards;
static int page_prot(uintptr_t a) { (void)a; return PROT_READ | PROT_WRITE | PROT_EXEC; }
static int code12(unsigned char *f, const unsigned char *b, int p) { (void)p; memcpy(f, b, 12); return 1; }
""" + _between(_src(), "static void jump12(", "\n}") + "\n}\n" + GATE + r"""
static int ask(const char *n) {
    for (int i = 0; i < NFN; i++) if (fn[i].n && !strcmp(fn[i].n, n)) return ((int (*)(void))(uintptr_t)AT(i))();
    printf("no %%s\n", n); exit(2); }
static void game(void) {
    pg = mmap(NULL, 65536, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0); CHECK(pg != MAP_FAILED);
    /* endbr64; sub rsp,8; mov edi,imm32; mov eax,[&answer]; add rsp,8; ret */
    unsigned char q[] = { 0xf3,0x0f,0x1e,0xfa, 0x48,0x83,0xec,0x08, 0xbf,1,2,3,4, 0xa1,0,0,0,0,0,0,0,0, 0x48,0x83,0xc4,0x08, 0xc3 };
    uintptr_t a = (uintptr_t)&answer; memcpy(q + 14, &a, 8); memcpy(pg, q, sizeof q);
    for (int i = 0; i < NFN; i++) {     /* sub rsp,8; movabs rax,pg; call rax; add rsp,8; ret */
        unsigned char c[] = { 0x48,0x83,0xec,0x08, 0x48,0xb8,0,0,0,0,0,0,0,0, 0xff,0xd0, 0x48,0x83,0xc4,0x08, 0xc3 };
        memcpy(c + 6, &pg, 8); memcpy(AT(i), c, sizeof c); }
    *sicily_mb = (uintptr_t)(vt_s + 2); *turf_war_mb = (uintptr_t)(vt_t + 2); *bad_guy = (uintptr_t)(vt_b + 2);
    (void)asked; }
int main(void) { game(); unsigned char was[64]; memcpy(was, pg, 64); ex_install();
#define SAME (!memcmp(was, pg, 64))
%(BODY)s
    return 0; }
"""

FNS = ["_ZN9TurfWarMB12lock_is_litEv", "_ZNK9TurfWarMB12is_availableEv", "_ZN9TurfWarMB11light_locksEi",
       "_Z36sicily_mb_qualifying_lift_ramp_checkRi", "", "_Z24hfb_sicily_mb_qualifyingv",
       "_Z24wonkavator_mb_light_lockv", "_ZN6BadGuy26wants_bad_guy_drop_controlEv",
       "_Z32narrow_escape_wants_drop_controlv", "_Z16not_sicily_mblerv",
       "_Z26turf_war_qualifying_is_litv", "_Z25bad_guy_qualifying_is_litv"]
TOLD = [FNS[0], FNS[1], FNS[10], FNS[3], FNS[5]]
REAL = [n for n in FNS if n and n not in TOLD]


def _go(tmp_path, body, has=1):
    fn = ", ".join("{%s, 0}" % ('"%s"' % n if n else "NULL") for n in FNS)
    p = GAME.replace("%%", "\0")
    for k, v in (("FN", fn), ("HAS", str(has)), ("BODY", body)):
        p = p.replace("%%(%s)s" % k, v)
    return "\n".join(_run(tmp_path, p.replace("\0", "%")))


def _each(names, want):
    return "\n".join('    CHECK(ask("%s") == %s);' % (n, want) for n in names)


def test_the_refused_multiballs_hear_a_wizard_mode_and_nobody_else(tmp_path):
    out = _go(tmp_path, _each(FNS[:4], 0) + "\n    ex_sync(); CHECK(SAME && !updates);\n    H = &M; ex_sync(); CHECK(!SAME && updates == 1);\n"
              + _each(TOLD, 1) + "\n" + _each(REAL, 0) + r"""
    CHECK(((int (*)(void))(uintptr_t)AT(4))() == 1);           /* no name of its own: the one before it is Sicily's */
    CHECK(((int (*)(void))(uintptr_t)pg)() == 0);              /* asked from outside the game's program */
    ex_sync(); CHECK(updates == 1);""")
    assert "exclusive gate on 5 function(s) of 2 multiball(s)" in out
    assert "lock lights off, ramps back" in out


def test_the_games_own_yes_is_still_a_yes(tmp_path):
    _go(tmp_path, "    H = &M; ex_sync(); answer = 1;\n" + _each(TOLD + REAL, 1))


def test_it_opens_again_byte_for_byte(tmp_path):
    out = _go(tmp_path, "    for (int i = 1; i < 4; i++) { H = &M; ex_sync(); CHECK(!SAME); H = NULL; ex_sync(); CHECK(SAME && updates == 2 * i); }\n"
              + _each(TOLD + REAL, 0))
    assert "have their lock lights and ramps back" in out


def test_a_multiball_the_mode_allows_keeps_its_lights(tmp_path):
    turf, sicily = TOLD[:3], TOLD[3:]
    _go(tmp_path, '    H = &M; strcpy(M.allow, " TurfWarMB "); ex_sync();\n' + _each(turf, 0) + "\n" + _each(sicily, 1)
        # another mode of ours takes over, with a list of its own: the game looks at its lamps again
        + "\n    H = &M2; ex_sync(); CHECK(updates == 2);\n" + _each(turf, 1) + "\n" + _each(sicily, 0))


def test_hold_multiballs_no_leaves_it_alone(tmp_path):
    _go(tmp_path, "    M.mb = 0; H = &M; ex_sync(); CHECK(SAME && !updates);\n" + _each(TOLD, 0))


def test_a_question_that_starts_otherwise_is_left_alone(tmp_path):
    body = r"""
    unsigned char o[] = { 0xf3,0x0f,0x1e,0xfa, 0x31,0xc0, 0xc3 }; memcpy(pg, o, sizeof o); memcpy(was, pg, 64);
    H = &M; ex_sync(); CHECK(SAME && !updates); ex_sync(); CHECK(SAME);"""
    out = _go(tmp_path, body)
    assert out.count("does not start as expected (f3 0f 1e fa 31 c0 c3") == 1


def test_a_title_without_it_says_so_once(tmp_path):
    out = _go(tmp_path, "    H = &M; ex_sync(); ex_sync(); CHECK(SAME && !updates);", has=0)
    assert out.count("this game has no game_any_exclusive_modes_running") == 1


def test_it_is_hooked_in():
    c = _src()
    inst = _between(c, "static void install_hold(void)", "\n}")
    assert inst.index("award_install();") < inst.index("ex_install();")
    assert "if (hold_wanted) ex_sync();" in c
    drain = _between(c, "static void drain_begin(const char *who)\n{", "\n}")
    assert drain.index("award_sync();") < drain.index("ex_sync();") < drain.index("mb_kill_saver();")
    assert "coil_lift_ramp" not in GATE.split("*/", 1)[1]           # the ramp moves by the game's own rule
