/* PAD-2493: tools/padvm/pbselect.h on its own (tests/test_pad2493_pb.py builds and runs it): the list of modes a start shot
 * opens and a mode that runs on after its ball, with a stand-in game and a clock moved by hand.  Prints "ok" last, or the
 * first check that failed. */
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#ifdef PB_CARDS                                                  /* tests/test_pad2496_pb.py: pbcards.h too */
#define main select_main
#endif

#define PM_MAX 8
#define PB_LIST PM_MAX
#define PB_MITEMS 12
enum { PMR_PULSE = 1, PMR_CHASE };
enum { PM_ENDS_DRAIN, PM_ENDS_CLOCK, PM_ENDS_EVENT };
typedef struct { int pat, cleared; } pmr_t;
typedef struct {
    char title[48], name[48], select_title[40], vmode[8], music[8];
    int on, carried, order, run_up, clock, ends_kind, select, pend, all_due, one_ball, mb_phase, mb_seen, mb_told;
    int lamps[4], nlamps, nl0, shot_pat, shot_has_rgb, has_rgb, saved[4], nstart_at, nvkick, vkick_sw[2], hold_coil;
    int select_hold[4], nselect_hold, save_pre, save_ours, count[4];
    long score_seen[4];
    uint32_t saved_rgb[4], saved_leff[4], saved_leff_rgb[4];
    double t_end, one_since, hold_end, save_t0;
    int hc_off, seconds, complete, start_count, ball_save, b_seconds, b_complete, b_start_count, b_ball_save;   /* PAD-2496 */
    pmr_t r;
} pm_mode_t;
static uint32_t lm[8], lc[8];
static int live_balls = 1, playing, play_mode = -1, pm_firing_sw = -1;
static void lamp_set(unsigned l, unsigned m) { lm[l] = m; }
static struct { int on, running, seq, co_on, runs[PM_MAX]; } SH;
static struct {
    pm_mode_t m[PM_MAX];
    int n, music_of, fast, *live_balls;
    volatile uint8_t *player_up;
    void (*save_add)(unsigned);
    __typeof__(SH) *sh;
    uint32_t *lamp_modes, *lamp_colors, *leff_modes, *leff_colors;
    void (*lamp_set)(unsigned, unsigned), (*sol_stop)(unsigned), *tm_running, *ball_save_mode;
} PM = {.music_of = -1, .live_balls = &live_balls, .sh = &SH, .lamp_modes = lm, .lamp_colors = lc, .lamp_set = lamp_set};
static struct { int btn[3], menu_i, menu_k, menu_sel, menu_held; double menu_secs, menu_dead, menu_last; } PB = {.btn = {77, 78, 75}, .menu_i = -1};
static struct { int n, mode[PB_MITEMS]; char item[PB_MITEMS][40], title[40]; } PB_L;
static struct { int on, nkept; double sw_t; } PG;
static struct { int hold_by; double hold_t; } PX = {.hold_by = -1};
static struct { int open, hc_on, df_on, game; } PL, PR;
static struct { int ok; } C;
static pthread_mutex_t wr_mx = PTHREAD_MUTEX_INITIALIZER;
static char L[8000];                                              /* what was said since the last look */
__attribute__((format(printf, 1, 2))) static void say(const char *f, ...)
{
    va_list a;
    size_t n = strlen(L);
    va_start(a, f); vsnprintf(L + n, sizeof L - n, f, a); va_end(a);
    strncat(L, "\n", sizeof L - strlen(L) - 1);
}
static double T = 100;
static double now_s(void) { return T; }
static int co_side(int up) { return up; }
static int pm_in(const int *v, int n, int x) { while (n-- > 0) if (*v++ == x) return 1; return 0; }
static uint32_t ac_orig(int t, int l) { (void)t; return lc[l]; }
static void ac_put(int t, int l, uint32_t v) { (void)t; lc[l] = v; }
static void pm_lamp_paint(pm_mode_t *m, int k, double now, int first) { (void)now; (void)first; lm[m->lamps[k]] = 4; lc[m->lamps[k]] = 0xff0000; }
static uint8_t *save_at;
static uint8_t *pm_save_timer(void) { return save_at && *save_at ? save_at : NULL; }
static void px_end(int i) { (void)i; }
static void px_apply(void) { }
static void px_let_go(const char *why) { say("let go: %s", why); PG.on = 0; PX.hold_by = -1; }
static void pb_flips(void) { }
static void coils(int on) { (void)on; }
static const char *pm_music_file(pm_mode_t *m) { return m->music; }
static void pm_music_play(int i) { PM.music_of = i; }
static void pm_music_next(void) { PM.music_of = -1; }
static int pm_newest(void) { for (int i = 0; i < PM.n; i++) if (PM.m[i].on && !PM.m[i].carried) return i; return -1; }
static void pm_panel(int i) { SH.on = i >= 0; }
static void pmr_clear_also(pmr_t *r, int s) { (void)s; r->cleared++; }
static void pb_menu_share(void) { }
static void sel_closed(int pick);
static void pb_menu_close(int pick) { int was = PB.menu_i; PB.menu_i = -1; PB.menu_held = 0; if (was == PB_LIST) sel_closed(pick); }
static int blocked = -1;
static void pm_earned(int i, int up, const char *why, int picked);
static struct { int game, players; long long sc[5]; } CO;          /* PAD-2496 */
#define PADCARDS_SAY say
#define PADCARDS_GAME CO.game
#include "../jjp_emu/padcards.h"
#include "pbselect.h"

static void pm_earned(int i, int up, const char *why, int picked)
{
    if (!picked && sel_lists(&PM.m[i])) { sel_want(i, why); return; }
    say("start %s (%s) %d", PM.m[i].title, why, pm_firing_sw);
    PM.m[i].on = 1; PM.m[i].run_up = up;
}
static void pm_end(int i, int result, const char *why) { (void)result; PM.m[i].on = PM.m[i].carried = 0; say("end %s (%s)", PM.m[i].title, why); }
static int pm_eligible(int i) { (void)i; return 1; }
static const char *pm_blocked(pm_mode_t *m, int up) { (void)up; return m == PM.m + blocked ? "it ran this ball" : NULL; }

#define CK(x) do { if (!(x)) { printf("line %d: %s [%s]\n", __LINE__, #x, L); return 1; } } while (0)
#define SAID(x) CK(strstr(L, x))
static pm_mode_t *mode(int i, const char *title, const char *name)
{
    pm_mode_t *m = &PM.m[i];
    memset(m, 0, sizeof *m);
    snprintf(m->title, sizeof m->title, "%s", title); snprintf(m->name, sizeof m->name, "%s", name);
    m->hold_coil = -1; m->order = i;
    if (PM.n <= i) PM.n = i + 1;
    return m;
}
static void hit(int sw, int up)                                   /* a switch both listed modes start on */
{
    L[0] = 0;
    for (int i = 0; i < PM.n; i++) if (PM.m[i].select) { PM.m[i].count[up - 1]++; pm_firing_sw = sw; pm_earned(i, up, "switch", 0); }
    pm_firing_sw = -1;
    sel_open(1, up);
}

static int list(void)
{
    pm_mode_t *a = mode(0, "RUSH", "Rush one"), *b = mode(1, "RUSH", "Rush two"), *c = mode(2, "PLAIN", "Plain");
    a->select = b->select = 1; a->nselect_hold = 1; a->select_hold[0] = 10;
    hit(35, 1);
    CK(PB.menu_i == PB_LIST && PB_L.n == 2 && !PG.on && PB.menu_secs == 10);
    SAID("\"CHOOSE A MODE\" open on switch 35: Rush one, Rush two (the flippers still flip)");      /* two that read the same */
    PB.menu_sel = 1; L[0] = 0; pb_menu_close(1);
    SAID("Rush two picked"); SAID("start RUSH (switch) 35");
    CK(b->on && !a->on && !a->count[0] && !b->count[0] && a->r.cleared == 1);        /* every listed one's count is spent */
    hit(35, 1);
    CK(PB.menu_i == -1 && a->count[0] == 1); SAID("not opened (one of your modes runs)");
    b->on = 0; snprintf(b->select_title, sizeof b->select_title, "PICK ONE"); snprintf(a->title, sizeof a->title, "DASH");
    hit(10, 1);                                                   /* a hole: the ball is held */
    CK(PG.on && PX.hold_by == PB_LIST && PB.menu_secs == 9); SAID("\"PICK ONE\" open on switch 10: DASH, RUSH (the ball held, the flippers off)");
    L[0] = 0; sel_tick(1, 0, 1, 1); CK(PB.menu_i == PB_LIST && !L[0]);
    sel_tick(1, 0, 0, 1); SAID("closed, nothing picked (the ball ended)"); SAID("let go");
    CK(PB.menu_i == -1 && !PG.on && a->count[0] == 2);            /* the starts stay earned */
    live_balls = 2; hit(10, 1); CK(!PG.on && PB.menu_i == PB_LIST); live_balls = 1;
    c->on = 1; L[0] = 0; sel_tick(1, 0, 1, 1); SAID("another of your modes started"); c->on = 0;
    hit(35, 1); L[0] = 0; sel_tick(1, 1, 0, 1); SAID("(a tilt)");
    hit(35, 1); L[0] = 0; sel_tick(1, 0, 1, 2); SAID("(the ball ended)");
    blocked = 0; hit(35, 1); CK(PB_L.n == 1); SAID("DASH is not listed: it ran this ball"); blocked = -1; pb_menu_close(0);
    playing = 1; hit(35, 1); SAID("not opened (a video mode plays)"); playing = 0;
    PL.open = 1; hit(35, 1); SAID("not opened (a menu is up)"); PL.open = 0;
    a->pend = 1; b->pend = 1; hit(35, 1); CK(PB.menu_i == -1); a->pend = b->pend = 0;
    pm_firing_sw = -1; L[0] = 0; pm_earned(0, 1, "start_score", 0); sel_open(1, 1); SAID("open on an event");
    a->score_seen[0] = 5; pb_menu_close(0); CK(!a->score_seen[0]);                   /* a score is asked for again */
    PB.btn[2] = -1; hit(35, 1); CK(a->on && b->on && PB.menu_i == -1); PB.btn[2] = 75;     /* no buttons: the shot starts it */
    return 0;
}

static int carry(void)
{
    PM.n = 0;
    pm_mode_t *a = mode(0, "CARRY", ""), *b = mode(1, "DRAIN", ""), *c = mode(2, "LATE", "");
    lm[3] = 1; lc[3] = 0x00ff00;
    a->on = b->on = c->on = 1; a->run_up = b->run_up = c->run_up = 1;
    a->clock = c->clock = 1; a->ends_kind = c->ends_kind = PM_ENDS_CLOCK; a->t_end = T + 20; c->t_end = T + 3; b->t_end = T + 60;
    a->nlamps = 1; a->lamps[0] = 3; a->shot_has_rgb = 1; a->mb_phase = 2; strcpy(a->music, "m.wav");
    pm_lamps_take(a, T); CK(lm[3] == 4 && lc[3] == 0xff0000);
    L[0] = 0; pm_ball_over("the ball ended");
    CK(a->on && a->carried && !b->on && c->carried && a->mb_phase == 0 && a->one_ball);
    SAID("CARRY: the ball ended and it runs on, 20 s left (ends_on = clock)"); SAID("end DRAIN");
    CK(lm[3] == 1 && lc[3] == 0x00ff00 && !SH.on);                 /* the game has its lamp back between the balls */
    L[0] = 0; pm_ball_over("next ball"); CK(!L[0]);
    lm[3] = 2; T += 5; pm_carry_on(1);
    SAID("CARRY: goes on in the new ball, 15 s left"); SAID("end LATE (time)");
    CK(!a->carried && lm[3] == 4 && a->saved[0] == 2 && PM.music_of == 0);
    L[0] = 0; pm_ball_over("a tilt"); pm_carry_on(2); SAID("end CARRY (player 2 is up)");
    a->on = 1; a->t_end = T + 9; playing = 1; play_mode = 0; L[0] = 0; pm_ball_over("the ball ended"); SAID("end CARRY (the ball ended)");
    playing = 0; a->on = 1; a->t_end = T - 1; L[0] = 0; pm_ball_over("the ball ended"); SAID("end CARRY (the ball ended)");
    return 0;
}

int main(void)
{
    if (list() || carry()) return 1;
    puts("ok");
    return 0;
}
