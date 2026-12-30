/* padrules.h - PAD's custom-mode rules, the same C on every host that has no mode runtime of its own (PAD-2162):
 * Stern Spike 1 (linked into the grown game program beside the video mode, tools/padvm/s1/padvm_s1.c) and Chicago
 * Gaming's remakes (compiled into pad_video_modes.so, plugins/cgc/vm_cgc_runtime.h).  The keys are the shared mode
 * files' (tools/jjp_emu/MODES.md), compiled by pinball_decryptor/core/padrules.py into padrules_data.h: a table of
 * struct pr_mode, the title's ids already resolved (switches, lamps, coils, sounds are the host's own numbers).
 *
 * The rules are pinHeck's (tools/spooky_emu/modes/pinheck/padheck.c) on wider ids: a Spike 1 node bus has more than 64
 * switches and its LEDs run into the hundreds.  One custom mode runs at a time, and none starts while the game says it
 * is busy (prh_busy: a multiball or a mode of its own, where the host can tell).  A mode ends on time, on completion,
 * on an end shot, when the ball ends (drain or tilt) and when the game ends.
 *
 * The host defines, before including this file:
 *
 *   uint32_t prh_ms(void)              a millisecond clock
 *   int prh_player(void)               the player up, 0..3
 *   int prh_players(void)              players in this game, 1..4
 *   int prh_ball(void)                 the ball in play, 1.. (0: none)
 *   int prh_balls(void)                balls a game (0: not known: last_ball never fires)
 *   uint64_t prh_score(void)           the player up's score
 *   void prh_award(uint32_t points)    pay the player up, through the game's own scoring
 *   void prh_lamp(int id, int on, uint32_t rgb)    on 1 / 0 while a mode owns the lamp; -1 hands it back
 *   void prh_coil(int id, int ms)      one pulse of the game's own coil (the compiler allowed only safe ones)
 *   void prh_hold(int id, int on)      a hold coil on or off (only the port's hold coils)
 *   void prh_sound(int id)             one of the game's own sounds, by its number
 *   int prh_ball_save(int seconds)     start the game's ball save; 0 when this host cannot
 *   int prh_busy(void)                 1 while a game multiball or game mode runs (0 when it cannot tell)
 *   void prh_say(const char *line)     a log line (without a newline)
 *   int prh_clock(int *hh, int *mm)    only with PR_HOST_QUIET: the machine's own time of day; the year (0: not known)
 *   void prh_quiet_edge(int on)        only with PR_HOST_QUIET: quiet hours came on (1) or went off (0)
 *
 *   void prh_timers(void)              only with PR_HOST_TIMERS: called at every tick while the modes' clocks wait:
 *                                      the game's own timers wait a moment longer
 *
 * and may define PR_SNPRINTF (default snprintf).  It calls pr_switch(id) on each closing edge, pr_tick() often (every
 * frame or every ms), and pr_game_start / pr_ball_start / pr_ball_end / pr_tilt / pr_game_end on the game's own
 * events.  pr_panel() says what to draw; pr_lamp_state(id) is for a host that asks per lamp instead of being told.
 * Everything is static: no allocator, no start-up code.
 */
#ifndef PADRULES_H
#define PADRULES_H
#include <stdint.h>
#include "lamp_map.h"            /* PAD-2635: the project's own lamp colours */

#ifndef PR_SNPRINTF
#define PR_SNPRINTF snprintf
#endif

#define PR_MAX_MODES 24
#define PR_SW 8                 /* switches in one list */
#define PR_LAMPS 24             /* lamps one mode lights */
#define PR_NONE (-1)

/* start_on bits (MODES.md "start_on") */
#define PR_EV_BALL_START 1
#define PR_EV_FIRST_BALL 2
#define PR_EV_LAST_BALL 4
#define PR_EV_VALID_PLAYFIELD 8
/* start_once */
#define PR_ONCE_BALL 1
#define PR_ONCE_GAME 2
/* panel */
#define PR_PANEL_NONE 0
#define PR_PANEL_MIDDLE 1
#define PR_PANEL_BOTTOM 2
#define PR_PANEL_TOP 3
/* lamp_pattern */
#define PR_PAT_SOLID 0
#define PR_PAT_BLINK 1
#define PR_PAT_PULSE 2
#define PR_PAT_CHASE 3
/* coil_hold_on */
#define PR_HOLD_ON_SHOTS 0
#define PR_HOLD_ON_START 1
#define PR_HOLD_ON_SWITCHES 2
/* coop (title.cfg) */
#define PR_COOP_OFF 0
#define PR_COOP_ON 1
#define PR_COOP_TEAMS 2

struct pr_sw { uint8_t n; int16_t id[PR_SW]; };
struct pr_lrow { uint16_t seconds, complete, start_count; uint8_t ball_save; };

struct pr_mode {
    const char *name, *title;
    struct pr_sw start, shots, end_shots, combo, hold_on;
    uint16_t start_count, seconds, complete;
    uint8_t reset_ball, once, start_on, panel, start_max, cooldown, rising, combo_s;
    int8_t needs, needs_ball;           /* start_needs: our mode (PR_NONE none); 1: that mode this ball */
    uint32_t points, complete_points, start_score;
    int16_t snd_start, snd_shot, snd_complete, snd_end;
    uint8_t shot_every, n_at, n_sp, n_also;
    struct { uint16_t secs; int16_t snd; } at[8];
    struct { struct pr_sw sw; uint32_t points; } sp[8];
    struct { struct pr_sw sw; uint8_t count; } also[3];
    uint8_t n_lamps, pattern, blink, ball_save;
    int16_t lamps[PR_LAMPS];
    uint32_t lamp_rgb;
    int16_t coil[3];                    /* coil_start, coil_shot, coil_complete (PR_NONE none) */
    uint16_t coil_ms[3];
    int16_t hold_coil;
    uint16_t hold_ms;
    uint8_t hold_mode, levels;          /* levels: 1 use lv[] (handicap / difficulty), per player up */
    struct pr_lrow lv[4];
};

struct pr_data {
    uint32_t magic;                     /* PR_MAGIC */
    uint8_t count, coop;
    const char *game;                   /* the port's title and version, for the log */
    const struct pr_mode *mode;
    uint8_t n_cab;                      /* the cabinet's switches (buttons, coin door, tilt): any other is the
                                           playfield, for valid_playfield */
    const int16_t *cab;
    uint8_t idle_pause, colour_blind;   /* title.cfg (PAD-2513): 1 the clocks wait with the ball; PR_CVD_* */
    uint8_t n_rest;                     /* playfield switches a ball rests on or a flipper works (trough, shooter lane, */
    const int16_t *rest;                /* flipper opto): no play, so they neither hold up the wait nor end it */
    uint8_t quiet;                      /* title.cfg (PAD-2545): 1 the hours below are set */
    int16_t quiet_start, quiet_end;     /* minutes after midnight */
    int16_t quiet_volume;               /* the loudest it plays then, as the host counts volume; -1 half of now */
    int16_t quiet_coil[2];              /* the knocker and the shaker, where a mode can pulse them (PR_NONE none) */
    const char *lamp_colours;           /* title.cfg (PAD-2635), as lamp_map.h's lc_parse reads it; 0 none */
};
#define PR_MAGIC 0x34524450u            /* "PDR4" */
#define PR_IDLE_MS 6000                 /* core/idle_pause.py SECONDS */
#define PR_CVD_RED_GREEN 1
#define PR_CVD_BLUE_YELLOW 2

#ifndef PR_PAGE_KEYS
#define PR_PAGE_KEYS 9                  /* 14 on Stern Spike 1: captions and their place (PAD-2489), practice (PAD-2745) */
#endif
struct pr_page {                        /* the settings page's rows (padpage.h), from title.cfg */
    uint16_t rows;                      /* PG_HANDICAP | PG_DIFFICULTY | PG_COOP | PG_IDLE_ROW | PG_CVD | PG_QUIET |
                                         * PG_CAPTIONS | PG_CAPPLACE | PG_PRAC | PG_PRAC_SAVE; 0 = no page */
    int8_t start[PR_PAGE_KEYS];         /* what each row starts at: four handicaps, difficulty 0-4, co-op 0-2,
                                         * inactivity pause 0-1, insert colors 0-2, quiet hours 0-1, captions 0-1,
                                         * their place 0-1, practice 0, its ball save and auto quit in fives */
    int16_t left, right;                /* the flipper buttons, by the machine's own numbers */
    uint32_t takes;                     /* bit i: mode i takes the levels (no use_handicap = no) */
    uint8_t share[7];                   /* PAD-2496: the time share of each handicap level, -3 to +3, percent */
};

/* ------------------------------------------------------------------ the state */
struct pr_mst {                         /* one mode's progress for one side */
    uint16_t hits, ran_ball, ran_game;
    uint8_t combo_i, once_ball, once_game, runs, got[3], score_done;
    uint32_t combo_ms, ended_at;
};

static struct {
    const struct pr_data *d;
    int active;                         /* the running mode, PR_NONE */
    int side;                           /* the side whose progress it is */
    uint32_t started, ends_at, total, last_shot_ms, hold_until, minute_at;
    uint16_t made;                      /* scoring shots this run */
    uint8_t at_done, in_game, holding, blink_on;
    int8_t lamp_last[PR_LAMPS];
    uint32_t coil_last[PR_MAX_MODES * 4];   /* per (mode, which) when we last pulsed it */
    uint8_t pulses_this_minute;
    struct pr_mst st[4][PR_MAX_MODES];
    uint64_t co_total;
    uint32_t play_ms, idle_at;          /* the last sign of play; when the clocks stopped (idle) */
    uint8_t idle;
    int8_t up;                          /* who was up as the running mode started, 0..3: the run is theirs */
} PR;

#define PRD (PR.d->mode)
static char pr_line[160];
#define PR_SAY(...) do { PR_SNPRINTF(pr_line, sizeof pr_line, __VA_ARGS__); prh_say(pr_line); } while (0)

static int pr_in(const struct pr_sw *s, int id)
{
    for (int k = 0; k < s->n; k++)
        if (s->id[k] == id)
            return 1;
    return 0;
}

/* PAD-2450: a host whose operator can change them at the machine (the settings page, padpage.h) answers these itself:
 *   static const struct pr_lrow *prh_levels(int i)   mode i's values for the player up, 0 = as the mode is written
 *   static int prh_coop(void)                        PR_COOP_* for the game being played
 *   static int prh_idle(void)                        1: the clocks wait while the ball does
 *   static int prh_cvd(void)                         PR_CVD_*, 0 the colours as they are
 *   static int prh_quiet(void)                       1: quiet hours are switched on */
#ifndef PR_HOST_LEVELS
static const struct pr_lrow *prh_levels(int i)
{
    const struct pr_mode *m = &PRD[i];
    return m->levels ? &m->lv[prh_player() & 3] : 0;
}
static int prh_coop(void) { return PR.d->coop; }
static int prh_idle(void) { return PR.d->idle_pause; }
static int prh_cvd(void) { return PR.d->colour_blind; }
static int prh_quiet(void) { return PR.d->quiet; }
#endif
#ifndef PR_HOST_TIMERS
static void prh_timers(void) {}         /* the game's own timers: this host cannot hold them */
#endif

/* ------------------------------------------------------------------ quiet hours (PAD-2545) */
/* Between two times of day, by the machine's own clock, the game plays no louder than a night volume and its knocker and
 * shaker are not fired. The core says when; the host turns the sound down (prh_quiet_edge, pq_level or pq_s16) and asks
 * pq_hold as the game is about to fire either one. The game's own volume setting is never written. */
#ifdef PR_HOST_QUIET
#define PQ_KNOCKER 0
#define PQ_SHAKER 1
static struct {
    volatile int on;                    /* it is quiet now */
    volatile int held[2];               /* the knocker / the shaker was not fired since it came on */
    uint8_t said[2], noclock, ticked;
    uint32_t next;
    int32_t gain;                       /* pq_s16's, 1 << 20 is all of it */
} PQ = {.gain = 1 << 20};

/* the loudest it may play now, for a game that asked for `asked` */
static int pq_level(int asked)
{
    int v;
    if (!PQ.on || !PR.d) return asked;
    v = PR.d->quiet_volume < 0 ? asked / 2 : PR.d->quiet_volume;
    return v < asked ? v : asked;
}

/* 1: it is quiet, do not fire it (PQ_KNOCKER, PQ_SHAKER). Any thread may ask. */
static int pq_hold(int which)
{
    if (!PQ.on) return 0;
    PQ.held[which] = 1;
    return 1;
}

/* the host's sound on its way out, for a game whose own volume cannot be reached: `frames` of `ch` samples. quiet_volume
 * is a percent of what the machine is set to; its square is the share of each sample, so 50 sounds about half as loud.
 * The share moves over a quarter of a second, so an edge makes no click. */
static void pq_s16(int16_t *s, int frames, int ch)
{
    int p = !PQ.on || !PR.d ? 100 : PR.d->quiet_volume < 0 ? 50 : PR.d->quiet_volume > 100 ? 100 : PR.d->quiet_volume;
    int32_t to = (int32_t)((int64_t)(1 << 20) * p * p / 10000);
    if (PQ.gain == 1 << 20 && to == 1 << 20) return;
    for (int i = 0; i < frames; i++) {
        int32_t d = to - PQ.gain;
        PQ.gain += d > 95 ? 95 : d < -95 ? -95 : d;
        for (int c = 0; c < ch; c++, s++) *s = (int16_t)(((int64_t)*s * PQ.gain) >> 20);
    }
}

/* often, game or no game, on one thread */
static void pq_tick(void)
{
    static const char *const what[2] = {"knocker", "shaker"};
    int hh = 0, mm = 0, year, m, in, a, b;
    uint32_t now;
    if (!PR.d || !PR.d->quiet) return;
    now = prh_ms();
    if (PQ.ticked && (int32_t)(now - PQ.next) < 0) return;
    PQ.ticked = 1;
    PQ.next = now + 500;
    for (int i = 0; i < 2; i++)
        if (PQ.held[i] && !PQ.said[i]) { PQ.said[i] = 1; PR_SAY("[pad] quiet hours: %s not fired", what[i]); }
    year = prh_clock(&hh, &mm);
    if (year < 2024 && !PQ.noclock) {
        PQ.noclock = 1;
        prh_say("[pad] quiet hours: this machine's clock was never set, so it is not quiet");
    }
    m = hh * 60 + mm; a = PR.d->quiet_start; b = PR.d->quiet_end;
    in = year >= 2024 && (a <= b ? m >= a && m < b : m >= a || m < b) && prh_quiet();
    if (in == PQ.on) return;
    if (in) PQ.held[0] = PQ.held[1] = PQ.said[0] = PQ.said[1] = 0;
    PQ.on = in;
    if (!in) PR_SAY("[pad] quiet hours: off (%02d:%02d)", hh, mm);
    else if (PR.d->quiet_volume < 0) PR_SAY("[pad] quiet hours: on (%02d:%02d, half volume)", hh, mm);
    else PR_SAY("[pad] quiet hours: on (%02d:%02d, volume %d)", hh, mm, PR.d->quiet_volume);
    prh_quiet_edge(in);
}
#endif

/* ------------------------------------------------------------------ inactivity pauses timers (PAD-2513) */
/* the modes' clock: it stands still while they wait. A hold coil's limit runs on prh_ms, never on this. */
static uint32_t pr_now(void) { return PR.idle ? PR.idle_at : prh_ms(); }

static void pr_idle_off(const char *why)
{
    uint32_t waited;
    if (!PR.idle)
        return;
    waited = prh_ms() - PR.idle_at;
    PR.idle = 0;
    PR.started += waited;
    if (PR.ends_at) {
        PR.ends_at += waited;
        PR.ends_at += !PR.ends_at;                      /* 0 is "no time" */
    }
    PR_SAY("idle_pause: timers resume (%s)", why);
}

static void pr_idle_tick(uint32_t ms)
{
    if (prh_busy()) {
        PR.play_ms = ms;
        pr_idle_off("a multiball");
    } else if (!PR.idle && prh_idle() && ms - PR.play_ms >= PR_IDLE_MS) {
        PR.idle_at = ms;
        PR.idle = 1;
        PR_SAY("idle_pause: no switch for %d s - timers paused (%s)", PR_IDLE_MS / 1000, PRD[PR.active].name);
    }
    if (PR.idle)
        prh_timers();
}

/* ------------------------------------------------------------------ insert colours for colour blind players (PAD-2513) */
/* core/accessibility.py remap(), as tools/jjp_emu/jjp_access.c has it: the hue moves, how bright and how full it is stay */
static uint32_t pr_cvd(uint32_t rgb, int preset)
{
    static const short map[2][9][2] = {
        { {0, -50}, {250, 1050}, {500, 1550}, {1200, 1900}, {1800, 2100}, {2400, 2600}, {2750, 3350}, {3000, 3400}, {3600, 3550} },
        { {0, 0}, {250, 250}, {500, 400}, {1200, 1350}, {1800, 2000}, {2400, 2300}, {2750, 2900}, {3000, 3050}, {3600, 3600} } };
    int c[3] = {(int)(rgb >> 16 & 255u), (int)(rgb >> 8 & 255u), (int)(rgb & 255u)}, r = c[0], g = c[1], b = c[2];
    int mx = r > g ? (r > b ? r : b) : (g > b ? g : b), mn = r < g ? (r < b ? r : b) : (g < b ? g : b);
    int d = mx - mn, h, o, f, rise, fall;
    if (preset < PR_CVD_RED_GREEN || preset > PR_CVD_BLUE_YELLOW || !d)
        return rgb & 0xffffffu;
    h = mx == r ? 600 * (g - b) / d : mx == g ? 600 * (b - r) / d + 1200 : 600 * (r - g) / d + 2400;
    h = (h % 3600 + 3600) % 3600;
    o = h;
    for (int i = 0; i < 8; i++) {
        const short *a = map[preset - 1][i], *z = map[preset - 1][i + 1];
        if (a[0] <= h && h < z[0]) {
            int dd = ((z[1] - a[1]) % 3600 + 3600) % 3600;
            if (dd > 1800)
                dd -= 3600;
            o = a[1] + dd * (h - a[0]) / (z[0] - a[0]);
            break;
        }
    }
    o = (o % 3600 + 3600) % 3600;
    f = o % 600;
    rise = mn + d * f / 600;
    fall = mx - d * f / 600;
    switch (o / 600) {
    case 0: r = mx; g = rise; b = mn; break;
    case 1: r = fall; g = mx; b = mn; break;
    case 2: r = mn; g = mx; b = rise; break;
    case 3: r = mn; g = fall; b = mx; break;
    case 4: r = rise; g = mn; b = mx; break;
    default: r = mx; g = mn; b = fall; break;
    }
    return (uint32_t)r << 16 | (uint32_t)g << 8 | (uint32_t)b;
}

static int pr_side_of(int player)
{
    if (!PR.d || prh_coop() == PR_COOP_OFF)
        return player & 3;
    return prh_coop() == PR_COOP_TEAMS ? (player & 1) : 0;
}

static const struct pr_lrow *pr_lrow(int i) { return prh_levels(i); }
static uint32_t pr_seconds(int i) { const struct pr_lrow *r = pr_lrow(i); return r ? r->seconds : PRD[i].seconds; }
static uint32_t pr_complete(int i) { const struct pr_lrow *r = pr_lrow(i); return r ? r->complete : PRD[i].complete; }
static uint32_t pr_ball_save_s(int i) { const struct pr_lrow *r = pr_lrow(i); return r ? r->ball_save : PRD[i].ball_save; }
static uint32_t pr_need(int i)
{
    const struct pr_lrow *r = pr_lrow(i);
    uint32_t n = r ? r->start_count : PRD[i].start_count;
    return n ? n : 1;
}

static void pr_sound(int snd)
{
    if (snd >= 0)
        prh_sound(snd);
}

/* ------------------------------------------------------------------ coils: our pulses stay rare and short */
#define PR_COIL_GAP_MS 250              /* never the same pulse twice within this */
#define PR_PULSES_A_MINUTE 40           /* every mode together */
static void pr_pulse(int i, int which)
{
    const struct pr_mode *m = &PRD[i];
    int c = m->coil[which];
#ifdef PR_HOST_QUIET
    for (int k = 0; c >= 0 && k < 2; k++)
        if (c == PR.d->quiet_coil[k] && pq_hold(k)) return;
#endif
    uint32_t now = prh_ms(), *last = &PR.coil_last[i * 4 + which];
    if (c < 0)
        return;
    if (now - PR.minute_at >= 60000) {
        PR.minute_at = now;
        PR.pulses_this_minute = 0;
    }
    if ((*last && now - *last < PR_COIL_GAP_MS) || PR.pulses_this_minute >= PR_PULSES_A_MINUTE) {
        PR_SAY("[pad] %s: coil %d not pulsed (too soon)", m->name, c);
        return;
    }
    *last = now ? now : 1;
    PR.pulses_this_minute++;
    prh_coil(c, m->coil_ms[which]);
    PR_SAY("[pad] %s: coil %d pulsed %d ms", m->name, c, m->coil_ms[which]);
}

static void pr_hold_off(const char *why)
{
    if (!PR.holding || PR.active < 0)
        return;
    prh_hold(PRD[PR.active].hold_coil, 0);
    PR.holding = 0;
    PR_SAY("[pad] %s: hold off (%s)", PRD[PR.active].name, why);
}

static void pr_hold_on(int i)
{
    const struct pr_mode *m = &PRD[i];
    if (m->hold_coil < 0 || PR.holding)
        return;
    prh_hold(m->hold_coil, 1);
    PR.holding = 1;
    PR.hold_until = prh_ms() + (m->hold_ms ? m->hold_ms : 1000);
    PR_SAY("[pad] %s: hold coil %d on for %d ms", m->name, m->hold_coil, m->hold_ms);
}

/* ------------------------------------------------------------------ lamps */
static void pr_lamps_release(void)
{
    if (PR.active < 0)
        return;
    const struct pr_mode *m = &PRD[PR.active];
    for (int k = 0; k < m->n_lamps; k++) {
        if (PR.lamp_last[k] != -1)
            prh_lamp(m->lamps[k], -1, 0);
        PR.lamp_last[k] = -1;
    }
}

/* whether lamp k of the running mode is lit at `now` */
static int pr_lit(const struct pr_mode *m, int k, uint32_t now)
{
    uint32_t t = now - PR.started;
    int rate = m->blink ? m->blink : 2;
    switch (m->pattern) {
    case PR_PAT_BLINK:
        return (t * 2 * rate / 1000) % 2 == 0;
    case PR_PAT_PULSE:                  /* a long on, a short off: a lamp with no levels breathing */
        return (t % 1000) < 700;
    case PR_PAT_CHASE:
        return m->n_lamps ? (int)((t / 150) % m->n_lamps) == k : 0;
    default:
        return m->blink ? (t * 2 * m->blink / 1000) % 2 == 0 : 1;
    }
}

static void pr_lamps_tick(uint32_t now)
{
    if (PR.active < 0)
        return;
    const struct pr_mode *m = &PRD[PR.active];
    for (int k = 0; k < m->n_lamps; k++) {
        int on = pr_lit(m, k, now);
        if (PR.lamp_last[k] != on) {
            PR.lamp_last[k] = (int8_t)on;
            prh_lamp(m->lamps[k], on, pr_cvd(m->lamp_rgb, prh_cvd()));
        }
    }
}

/* A game lamp's colour as the project's map has it (PAD-2635); the host asks only while no colour blind choice is on and
 * never for a lamp a mode lights. The first few are logged from pr_tick: the host may ask on another thread. */
static struct { unsigned char n, said, own_n; short id[8], own, own_said; uint32_t from[8], to[8], own_rgb; } PR_LC;
static inline uint32_t pr_lamp_map(int id, uint32_t rgb)
{
    uint32_t to = lc_remap(rgb);
    int k = PR_LC.n;
    if (to != rgb && k < 8) {
        for (int i = 0; i < k; i++) if (PR_LC.id[i] == id) return to;
        PR_LC.id[k] = (short)id; PR_LC.from[k] = rgb; PR_LC.to[k] = to;
        PR_LC.n = (unsigned char)(k + 1);
    }
    return to;
}
/* a lamp a mode lights, seen with the map on: it keeps the mode's colour */
static inline void pr_lamp_kept(int id, uint32_t rgb)
{
    if (rgb && PR_LC.own != id && PR_LC.own_n < 8) { PR_LC.own_n++; PR_LC.own_rgb = rgb; PR_LC.own = (short)id; }
}
static void pr_lamp_map_say(void)
{
    if (PR_LC.own != PR_LC.own_said) {
        PR_LC.own_said = PR_LC.own;
        PR_SAY("[pad] lamp colours: lamp %d keeps the mode's own %06lx", PR_LC.own, (unsigned long)PR_LC.own_rgb);
    }
    for (; PR_LC.said < PR_LC.n; PR_LC.said++)
        PR_SAY("[pad] lamp colours: lamp %d shown %06lx for the game's %06lx", PR_LC.id[PR_LC.said],
               (unsigned long)PR_LC.to[PR_LC.said], (unsigned long)PR_LC.from[PR_LC.said]);
}

/* -1: the mode doesn't own it; else whether it is lit now (for a host that asks per lamp, e.g. at its output) */
static int pr_lamp_state(int id)
{
    if (PR.active < 0)
        return -1;
    const struct pr_mode *m = &PRD[PR.active];
    for (int k = 0; k < m->n_lamps; k++)
        if (m->lamps[k] == id)
            return pr_lit(m, k, pr_now());
    return -1;
}

/* ------------------------------------------------------------------ start and stop */
#ifndef PR_HOST_CARDS                   /* PAD-2496: a host with co-op's awards counts the modes */
static void prh_mode_started(void) {}
static void prh_mode_won(void) {}
#endif
#ifndef PR_ENDED                        /* PAD-2750: a host with a score feed tells it how each run went */
#define PR_ENDED(i, player, won, points) ((void)(i), (void)(player), (void)(won), (void)(points))
#endif
/* won: completed, its end shot made, or its time run out when it has neither to reach (as every maker's modes) */
static int pr_won(int i, const char *why)
{
    return *why == 'c' || *why == 'e' || (why[0] == 't' && why[1] == 'i' && why[2] == 'm'
                                          && !pr_complete(i) && !PRD[i].end_shots.n);
}
static void pr_stop(const char *why)
{
    int i = PR.active;
    if (i < 0)
        return;
    const struct pr_mode *m = &PRD[i];
    pr_idle_off(why);
    pr_hold_off(why);
    pr_lamps_release();
    PR.st[PR.side][i].ended_at = prh_ms() ? prh_ms() : 1;
    if (*why != 'c')                    /* "complete" played its own sound */
        pr_sound(m->snd_end);
    if (*why == 'c')
        prh_mode_won();
    PR_SAY("[pad] %s ended (%s): %lu points from %u shots", m->name, why, (unsigned long)PR.total, PR.made);
    if (PR.in_game)
        PR_ENDED(i, PR.up, pr_won(i, why), PR.total);
    PR.active = PR_NONE;
}

static void pr_start(int i, const char *how)
{
    const struct pr_mode *m = &PRD[i];
    struct pr_mst *s = &PR.st[PR.side = pr_side_of(prh_player())][i];
    uint32_t now = prh_ms(), secs = pr_seconds(i);
    PR.active = i;
    PR.up = (int8_t)(prh_player() & 3);
    prh_mode_started();
    PR.started = PR.play_ms = now;
    PR.ends_at = secs ? now + secs * 1000 : 0;
    PR.total = 0;
    PR.made = 0;
    PR.at_done = 0;
    PR.last_shot_ms = 0;
    for (int k = 0; k < PR_LAMPS; k++)
        PR.lamp_last[k] = -1;
    s->hits = 0;
    s->runs++;
    s->once_ball = s->once_game = 1;
    s->ran_ball = s->ran_game = 1;
    for (int k = 0; k < 3; k++)
        s->got[k] = 0;
    PR_SAY("[pad] %s started (%s): %lu s, %lu shots to complete", m->name, how, (unsigned long)secs,
           (unsigned long)pr_complete(i));
    pr_sound(m->snd_start);
    pr_pulse(i, 0);
    if (m->hold_mode == PR_HOLD_ON_START)
        pr_hold_on(i);
    if (pr_ball_save_s(i)) {
        if (prh_ball_save((int)pr_ball_save_s(i)))
            PR_SAY("[pad] %s: ball save %lu s", m->name, (unsigned long)pr_ball_save_s(i));
    }
    pr_lamps_tick(now);
}

/* why mode i may not start now, or 0 */
static const char *pr_blocked(int i)
{
    const struct pr_mode *m = &PRD[i];
    const struct pr_mst *s = &PR.st[pr_side_of(prh_player())][i];
    if (!PR.in_game || !prh_ball())
        return "no ball in play";
    if (PR.active >= 0)
        return PRD[PR.active].name;
    if (prh_busy())
        return "a game mode or multiball";
    if ((m->once == PR_ONCE_BALL && s->once_ball) || (m->once == PR_ONCE_GAME && s->once_game))
        return "start_once";
    if (m->start_max && s->runs >= m->start_max)
        return "start_max";
    if (m->cooldown && s->ended_at && prh_ms() - s->ended_at < (uint32_t)m->cooldown * 1000)
        return "cooldown";
    if (m->needs >= 0) {
        const struct pr_mst *n = &PR.st[pr_side_of(prh_player())][m->needs];
        if (!(m->needs_ball ? n->ran_ball : n->ran_game))
            return "start_needs";
    }
    for (int k = 0; k < m->n_also; k++)
        if (s->got[k] < m->also[k].count)
            return "start_also";
    return 0;
}

/* one start rule fired for mode i (a start switch, an event, the score, a combo) */
static void pr_raise(int i, const char *how)
{
    const struct pr_mode *m = &PRD[i];
    struct pr_mst *s = &PR.st[pr_side_of(prh_player())][i];
    const char *why = pr_blocked(i);
    if (why) {
        if (PR.active != i && PR.in_game && prh_ball())
            PR_SAY("[pad] %s: %s not counted (yielded to %s)", m->name, how, why);
        return;
    }
    if (++s->hits < pr_need(i)) {
        PR_SAY("[pad] %s: %s, %u of %lu", m->name, how, s->hits, (unsigned long)pr_need(i));
        return;
    }
    pr_start(i, how);
}

/* ------------------------------------------------------------------ the running mode's shots */
static void pr_shot(int sw)
{
    int i = PR.active;
    const struct pr_mode *m = &PRD[i];
    uint32_t pts = 0;
    int scores = pr_in(&m->shots, sw);
    for (int k = 0; k < m->n_sp; k++)
        if (pr_in(&m->sp[k].sw, sw)) {
            pts = m->sp[k].points;
            scores = 1;
            break;
        }
    int ends = pr_in(&m->end_shots, sw);
    if (ends && !scores) {
        pr_stop("end shot");
        return;
    }
    if (m->hold_mode == PR_HOLD_ON_SWITCHES && pr_in(&m->hold_on, sw))
        pr_hold_on(i);
    if (!scores)
        return;
    if (!pts)
        pts = m->points;
    PR.made++;
    if (m->rising)
        pts *= PR.made;
    prh_award(pts);
    PR.total += pts;
    PR.co_total += pts;
    PR_SAY("[pad] %s: shot %d +%lu (%u made, total %lu)", m->name, sw, (unsigned long)pts, PR.made,
           (unsigned long)PR.total);
    if (!m->shot_every || PR.made % m->shot_every == 0)
        pr_sound(m->snd_shot);
    pr_pulse(i, 1);
    if (m->hold_mode == PR_HOLD_ON_SHOTS)
        pr_hold_on(i);
    if (pr_complete(i) && PR.made >= pr_complete(i)) {
        if (m->complete_points) {
            prh_award(m->complete_points);
            PR.total += m->complete_points;
            PR.co_total += m->complete_points;
        }
        pr_sound(m->snd_complete);
        pr_pulse(i, 2);
        PR_SAY("[pad] %s complete: +%lu", m->name, (unsigned long)m->complete_points);
        pr_stop("complete");
    } else if (ends)                            /* PAD-2630: it pays, then it ends the mode */
        pr_stop("end shot");
}

/* ------------------------------------------------------------------ the host's calls */
static void pr_init(const struct pr_data *d)
{
    PR.d = (d && d->magic == PR_MAGIC) ? d : 0;
    PR.active = PR_NONE;
    lc_parse(PR.d && PR.d->lamp_colours ? PR.d->lamp_colours : "");
    if (lc_on)
        PR_SAY("[pad] lamp colours: %s", PR.d->lamp_colours);
    if (PR.d)
        PR_SAY("[pad] rules: %d mode(s) for %s%s", PR.d->count, PR.d->game,
               prh_coop() == PR_COOP_TEAMS ? ", teams" : prh_coop() == PR_COOP_ON ? ", co-op" : "");
    else
        prh_say("[pad] rules: no modes");
}

static void pr_playfield(void);
static void pr_switch(int sw)
{
    if (!PR.d || !PR.in_game || !prh_ball())
        return;
    int cab = 0, rest = 0;
    for (int k = 0; k < PR.d->n_cab; k++)
        cab |= PR.d->cab[k] == sw;
    for (int k = 0; k < PR.d->n_rest; k++)
        rest |= PR.d->rest[k] == sw;
    if (!cab && !rest) {
        PR.play_ms = prh_ms();
        pr_idle_off("a playfield switch");
    }
    if (!cab)
        pr_playfield();
    int was = PR.active;
    if (was >= 0)
        pr_shot(sw);
    int side = pr_side_of(prh_player());
    for (int i = 0; i < PR.d->count; i++) {
        const struct pr_mode *m = &PRD[i];
        struct pr_mst *s = &PR.st[side][i];
        if (i == PR.active)
            continue;
        for (int k = 0; k < m->n_also; k++)         /* start_also: the other switches it needs, counted any time */
            if (pr_in(&m->also[k].sw, sw) && s->got[k] < 255)
                s->got[k]++;
        if (m->combo.n >= 2) {
            uint32_t now = prh_ms();
            if (s->combo_i && m->combo_s && now - s->combo_ms > (uint32_t)m->combo_s * 1000)
                s->combo_i = 0;
            if (m->combo.id[s->combo_i] == sw) {
                s->combo_i++;
                s->combo_ms = now;
                if (s->combo_i >= m->combo.n) {
                    s->combo_i = 0;
                    pr_raise(i, "combo");
                }
            } else if (m->combo.id[0] == sw) {
                s->combo_i = 1;
                s->combo_ms = now;
            }
        }
        if (pr_in(&m->start, sw) && PR.active < 0 && was < 0)  /* the hit that ended a mode starts none */
            pr_raise(i, "start switch");
    }
}

static void pr_events(int ev)
{
    if (!PR.d)
        return;
    for (int i = 0; i < PR.d->count && PR.active < 0; i++)
        if (PRD[i].start_on & ev)
            pr_raise(i, ev == PR_EV_BALL_START ? "ball_start" : ev == PR_EV_FIRST_BALL ? "first_ball" :
                     ev == PR_EV_LAST_BALL ? "last_ball" : "valid_playfield");
}

static uint8_t pr_valid_seen;
static void pr_playfield(void)          /* the host calls it on any playfield switch: valid_playfield */
{
    if (PR.d && PR.in_game && !pr_valid_seen) {
        pr_valid_seen = 1;
        pr_events(PR_EV_VALID_PLAYFIELD);
    }
}

static void pr_tick(void)
{
    pr_lamp_map_say();
    if (!PR.d || !PR.in_game)
        return;
    uint32_t now = prh_ms();
    for (int i = 0; i < PR.d->count && PR.active < 0; i++) {     /* start_score */
        const struct pr_mode *m = &PRD[i];
        struct pr_mst *s = &PR.st[pr_side_of(prh_player())][i];
        int bit = 1 << (prh_player() & 3);
        if (m->start_score && !(s->score_done & bit) && prh_ball() && prh_score() >= m->start_score) {
            s->score_done |= bit;
            pr_raise(i, "start_score");
        }
    }
    if (PR.active < 0)
        return;
    const struct pr_mode *m = &PRD[PR.active];
    if (PR.holding && (int32_t)(now - PR.hold_until) >= 0)
        pr_hold_off("time");
    pr_idle_tick(now);
    now = pr_now();
    if (PR.ends_at) {
        uint32_t left = (int32_t)(PR.ends_at - now) > 0 ? (PR.ends_at - now + 999) / 1000 : 0;
        for (int k = 0; k < m->n_at && k < 8; k++)
            if (!(PR.at_done & (1 << k)) && left <= m->at[k].secs) {
                PR.at_done |= 1 << k;
                pr_sound(m->at[k].snd);
            }
        if ((int32_t)(now - PR.ends_at) >= 0) {
            pr_stop("time");
            return;
        }
    }
    pr_lamps_tick(now);
}

static void pr_game_start(void)
{
    if (!PR.d)
        return;
    pr_stop("game start");
    for (int s = 0; s < 4; s++)
        for (int i = 0; i < PR_MAX_MODES; i++) {
            struct pr_mst z = {0};
            PR.st[s][i] = z;
        }
    PR.co_total = 0;
    PR.in_game = 1;
    prh_say("[pad] rules: game started");
}

static void pr_ball_start(void)
{
    if (!PR.d || !PR.in_game)
        return;
    int side = pr_side_of(prh_player()), ball = prh_ball();
    pr_valid_seen = 0;
    for (int i = 0; i < PR.d->count; i++) {
        struct pr_mst *s = &PR.st[side][i];
        s->once_ball = 0;
        s->ran_ball = 0;
        s->combo_i = 0;
        if (PRD[i].reset_ball)
            s->hits = 0;
    }
    PR_SAY("[pad] rules: ball %d, player %d", ball, prh_player() + 1);
    pr_events(PR_EV_BALL_START);
    if (ball == 1)
        pr_events(PR_EV_FIRST_BALL);
    if (prh_balls() && ball == prh_balls())
        pr_events(PR_EV_LAST_BALL);
}

static void pr_ball_end(void) { pr_stop("ball end"); }
static void pr_tilt(void) { pr_stop("tilt"); }

static void pr_game_end(void)
{
    if (!PR.d)
        return;
    pr_stop("game end");
    if (PR.in_game && prh_coop() != PR_COOP_OFF)
        PR_SAY("[pad] rules: %s total %lu", prh_coop() == PR_COOP_TEAMS ? "teams" : "co-op",
               (unsigned long)PR.co_total);
    PR.in_game = 0;
}

/* what the panel shows: 0 none, else PR_PANEL_*; the mode's title, its total and its seconds left (-1: no time) */
static int pr_panel(const char **title, uint32_t *total, int *secs_left)
{
    if (!PR.d || PR.active < 0 || PRD[PR.active].panel == PR_PANEL_NONE)
        return 0;
    const struct pr_mode *m = &PRD[PR.active];
    uint32_t now = pr_now();
    *title = m->title;
    *total = PR.total;
    *secs_left = PR.ends_at ? ((int32_t)(PR.ends_at - now) > 0 ? (int)((PR.ends_at - now + 999) / 1000) : 0) : -1;
    return m->panel;
}

static int pr_active(void) { return PR.active; }
#endif
