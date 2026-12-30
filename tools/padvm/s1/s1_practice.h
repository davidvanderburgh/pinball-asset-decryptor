/* s1_practice.h - Practice mode on a Stern Spike 1 game (PAD-2745): one ball of one mode, the game's own or one of ours.
 *
 * Included by padrules_s1.h when title.cfg has "practice = on". The way in is the settings page's top row
 * (../padpage.h): a mode picked there and Start pressed is a practice game. What each step rides on:
 *
 *   one ball each       sys_player_get_balls_per_game answers 1, so the game itself ends after the last player
 *   starting the mode   a game process of ours, made at ball start: it waits until the ball is in play, then calls the
 *                       mode's own start. The game's processes take turns, so nothing else runs during the call, and
 *                       the mode's "may I start" check (its vtable slot, or the call at the top of its start) answers
 *                       yes for that call alone
 *   ending it           the mode's own "running or grace" has been off for S1P_QUIET: the ball save stops, the flippers
 *                       go off and the ball drains, and the game does its own end of ball
 *   scores              the high score steps are passed over, and pad_game_end sends no score to the feed
 *
 * The modes are S1P_MODES (padrules_data.h, from the port's "practice" list): every name in it was found in this
 * program, and one that is missing is left out of the list, never guessed.
 */
#ifndef S1_PRACTICE_H
#define S1_PRACTICE_H

#define S1P_PID 0x7AD2          /* our process's number: above every one the games use */
#define S1P_TICKS 62            /* the games' process ticks in a second */
#define S1P_QUIET 1500          /* core/practice.py END_QUIET_MS */
#define S1P_STARTS 3000         /* ms a mode may take from its start call until it says it runs */

extern int g_proc_make(const char *file, int line, unsigned short pid, void (*fn)(void), unsigned short how, unsigned stack)
    __asm__("_Z29sys_proc_create_or_return_extPKcitPFvvEtj");
extern void g_proc_sleep(unsigned ticks) __asm__("_Z14sys_proc_sleepj");
extern int g_valid_playfield(void) __asm__("_Z31sys_switch_test_valid_playfieldv");
extern void g_ball_save_stop(void) __asm__("_Z28sys_ball_save_stop_ball_savev");
extern unsigned char g_balls_for(unsigned char player) __asm__("_Z29sys_player_get_balls_per_gameh");
extern unsigned g_extra_ball(void) __asm__("_Z30sys_extra_ball_take_extra_ballv");
extern int g_hstd_all(void) __asm__("_Z27sys_hstd_do_hstd_processingv");
extern int g_hstd_tour(void) __asm__("_Z44sys_tournament_do_tournament_hstd_processingv");

static struct {
    volatile int on;            /* the running game is a practice game: the row's value, 1 = the first mode */
    volatile unsigned ball;     /* counts ball starts and ends: a process of an older ball leaves */
    volatile int force;         /* during a mode's start call: its "may I start" is yes */
    volatile int ours;          /* a mode of ours to start, for the display thread: its index + 1 */
    volatile int again;         /* the game is over: the page comes back on this pick */
} S1P;

static int s1p_count(void) { return S1P_COUNT + PR_DATA.count; }
static const char *s1p_name(int v)
{
    return v < 1 ? "OFF" : v <= S1P_COUNT ? S1P_MODES[v - 1].name : PRD[v - 1 - S1P_COUNT].name;
}

/* the "may I start" checks of the starts that have one (s1grow turns only the call inside the start) */
static __attribute__((unused)) int s1p_may(int (*theirs)(void)) { return S1P.force ? 1 : theirs(); }
S1P_GATES

static int s1p_yes(void) { return 1; }

/* a mode object's start with its lit check answering yes: on a copy of its table of calls, for this call alone */
static void s1p_obj_start(const struct s1p_mode *m)
{
    static unsigned table[S1P_VT + 2];
    unsigned *obj = m->obj, *was = (unsigned *)obj[0];
    memcpy(table, was - 2, sizeof table);
    if (m->lit) table[2 + m->lit / 4] = (unsigned)s1p_yes;
    obj[0] = (unsigned)(table + 2);
    ((void (*)(void *, int))table[2 + m->start / 4])(obj, 0);
    if (obj[0] == (unsigned)(table + 2)) obj[0] = (unsigned)was;
}

static int s1p_runs(int v)
{
    const struct s1p_mode *m;
    if (v > S1P_COUNT) return S1P.ours || PR.active == v - 1 - S1P_COUNT;
    m = &S1P_MODES[v - 1];
    if (m->run) return (m->run() & 255) != 0;
    return (((int (*)(void *))(*(unsigned **)m->obj)[m->running / 4])(m->obj) & 255) != 0;
}

static void s1p_start(int v)
{
    const struct s1p_mode *m;
    if (v > S1P_COUNT) { S1P.ours = v - S1P_COUNT; return; }
    m = &S1P_MODES[v - 1];
    S1P.force = 1;
    if (m->obj) s1p_obj_start(m);
    else m->go(0, 1);                                    /* KISS's songs: (chosen, first time); the others take none */
    S1P.force = 0;
}

/* the ball of a practice game, as a process of the game's */
static void s1p_proc(void)
{
    unsigned ball = S1P.ball;
    int v = S1P.on, quit = PG.v[PG_PRQUIT] * 5000, save = PG.v[PG_PRSAVE] * 5;
    int64_t at, ran;
    const char *why = "it ended";
#define S1P_MINE (S1P.on == v && S1P.ball == ball)
    while (S1P_MINE && !g_valid_playfield()) g_proc_sleep(4);
    g_proc_sleep(S1P_TICKS / 2);
    if (!S1P_MINE) return;
    if (!s1p_runs(v)) s1p_start(v);
    at = now_ms();
    while (S1P_MINE && !s1p_runs(v) && now_ms() - at < S1P_STARTS) g_proc_sleep(4);
    if (!S1P_MINE) return;
    if (!s1p_runs(v)) {
        SAY("[pad] practice: %s did NOT start, the ball plays on", s1p_name(v));
        return;
    }
    SAY("[pad] practice: %s runs", s1p_name(v));
    if (save && prh_ball_save(save)) SAY("[pad] practice: ball save %d s", save);
    ran = now_ms();
    s1p_flip = (unsigned)ran;
    while (S1P_MINE) {
        int64_t now = now_ms();
        if (s1p_runs(v)) ran = now;
        else if (now - ran >= S1P_QUIET) break;
        if (quit && (int)((unsigned)now - s1p_flip) >= quit) { why = "no flipper press"; break; }
        g_proc_sleep(4);
    }
    if (!S1P_MINE) return;
    SAY("[pad] practice: %s is over (%s), the ball drains", s1p_name(v), why);
    g_ball_save_stop();
    while (S1P_MINE) { g_flippers_off(); g_proc_sleep(S1P_TICKS / 4); }
#undef S1P_MINE
}

/* ---- the game's steps ---- */
static void s1p_game_start(void)                         /* before the game's own, which starts ball 1 inside */
{
    S1P.on = PG.open ? PG.v[PG_PRACTICE] : 0;
    S1P.again = S1P.ours = 0;
    practising = S1P.on != 0;
    if (S1P.on) SAY("[pad] practice: a game of %s", s1p_name(S1P.on));
}
static void s1p_ball_start(void)
{
    S1P.ball++;
    if (S1P.on && !g_proc_make("pad", 1, S1P_PID, s1p_proc, 2, 0x4000)) SAY("[pad] practice: no process for the ball");
}
static void s1p_ball_end(void) { S1P.ball++; }
static void s1p_game_over(void)                          /* after the game's own */
{
    if (!S1P.on) return;
    SAY("[pad] practice: over, back to the page");
    S1P.again = S1P.on;
    S1P.on = practising = 0;
}
unsigned char pad_balls_for(unsigned char player) { return S1P.on ? 1 : g_balls_for(player); }
unsigned pad_extra_ball(void) { return S1P.on ? 0 : g_extra_ball(); }
int pad_hstd_all(void) { return S1P.on ? 0 : g_hstd_all(); }     /* pad_hstd (s1_initials.h) when that is in */
int pad_hstd_tour(void) { return S1P.on ? 0 : g_hstd_tour(); }

/* the display thread, each new picture: a mode of ours is started where our modes run */
static void s1p_frame(void)
{
    int i = S1P.ours - 1;
    if (i < 0) return;
    if (S1P.on && i < PR_DATA.count && PR.active < 0) pr_start(i, "practice");
    S1P.ours = 0;
}
#endif
