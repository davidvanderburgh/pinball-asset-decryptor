/* battle_desk.c - play Split Flipper Battles at the DESK, thousands a minute (PAD-2738).
 *
 * battle_mode.c itself, compiled for the PC with a fake clock, and two made-up players: every rule (what is lit, the
 * harm, the power bars, the abilities, the rounds) is the machine's own code. Only the balls are a model:
 *
 *   A ball comes to a flipper every CYCLE s or so, left or right. Its player aims at their best lit shot (4x first) and
 *   makes it as often as their skill says, less often with many balls in play; a miss drains, hits some other shot
 *   (it still counts for whoever's side that shot is on) or hits nothing. Two balls at once at one flipper: one is lost
 *   to chance. A frozen or mind-controlled flipper makes no aimed shot. A drained ball is back after a few seconds,
 *   as the ball save serves it. A spinner shot spins, a pop bumper bounces.
 *
 *   battle_desk <matches> <tournament 0|1> <rounds> <seed> <aim 1> <drain 1> <aim 2> <drain 2> <cycle s> [-v]
 *
 * The battle's settings are read from stdin (plugins/stern/split_battle.cfg_text). One line per round:
 *   R <match> <round> <health 1> <health 2> <full> <seconds played> <seconds planned> <abilities 1> <2> <hits 1> <2>
 *     <fighter 1> <2> <freeze+mind seconds>
 * and per match "M <match> <winner 1|2|0> <rounds played> <health 1> <health 2> <full>". Healths and harm in tenths.
 * scripts/battle_desk.py builds and runs it.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>
#include <math.h>

static char desk_cfg[1 << 17];
#define BATTLE_CFG desk_cfg
#include "../battle_mode.c"

static unsigned long clk = 1000;
static unsigned want_balls, frozen, verbose;
static int fired[2], disrupted;
static int left[3];                   /* a tournament round's healths as it is judged: the next round fills them again */

unsigned long pm_ms(void) { return clk; }
int pm_in_game(void) { return 1; }
unsigned pm_player(void) { return 1; }
int pm_balls_in_play(void) { return (int)want_balls; }
int pm_multiball_start(unsigned n, unsigned s) { (void)s; want_balls = n; return 1; }
int pm_multiball_add(unsigned n, unsigned s) { (void)s; want_balls += n; if (want_balls > 6) want_balls = 6; return 1; }
int pm_ball_save(unsigned s) { (void)s; return 1; }
int pm_flipper_freeze(unsigned m) { frozen = m; return 1; }
unsigned pm_flippers_frozen(void) { return frozen; }
int pm_flipper_follow(unsigned f, int by) { (void)f; (void)by; return 1; }
int pm_flippers(int on) { (void)on; return 1; }
int pm_cfg_setting(const char *n, int dflt) { (void)n; return dflt; }
void pm_log(const char *fmt, ...)
{
    char t[600];
    va_list ap;
    const char *p;
    va_start(ap, fmt);
    vsnprintf(t, sizeof t, fmt, ap);
    va_end(ap);
    if (strstr(t, "goes to player") || strstr(t, "is a draw (wins")) {
        left[0] = b.health[0]; left[1] = b.health[1]; left[2] = b.full;
    }
    if ((p = strstr(t, "'s power is full"))) fired[p[-1] == '2']++;
    if (verbose) printf("# %7.2f %s\n", (double)clk / 1000.0, t);
}
int pm_snprintf(char *o, unsigned long cap, const char *fmt, ...)
{
    va_list ap;
    int n;
    va_start(ap, fmt);
    n = vsnprintf(o, cap, fmt, ap);
    va_end(ap);
    return n;
}

/* ---- the balls ------------------------------------------------------------------------------------------------ */
static double u01(void) { return (double)random() / ((double)RAND_MAX + 1.0); }
static double spread(double mean) { return mean * (0.45 + 1.1 * u01()); }

static uint64_t spinners, pops, targets, all_shots;    /* from the "desk" lines */
struct ball { unsigned long due; int side; uint64_t shot; int spins; };   /* side -1: draining */
static struct ball ball[8];
static unsigned long busy[2];
static double aim[2], drains[2], cycle = 3.0;

static uint64_t some_bit(uint64_t m) { int n = bits(m); return n ? bit_n(m, (int)(u01() * n)) : 0; }
static int out_of_it(int s)                     /* s's flipper is not theirs */
{
    return b.until_freeze[!s] > clk || b.until_mind[!s] > clk;
}
static void hit(struct ball *q, uint64_t shot)
{
    q->shot = shot;
    q->spins = shot & spinners ? 4 + (int)(u01() * 13) : shot & pops ? 2 + (int)(u01() * 5) : 1;
}
/* the more balls, the longer until one comes to a flipper that can use it (the real matches: 6 to 7 separate lit shots
 * a player a minute with one ball, 8 to 9 with three) */
/* measured with the bot on the emulator: past two balls, more of them bring hardly any more hits */
static double wait_s(unsigned in) { return cycle * (1.0 + 0.6 * (double)(in > 1 ? in - 1 : 0)); }
static void flip(struct ball *q, unsigned inplay)
{
    int s = q->side;
    double a = aim[s] * pow(0.93, (double)(inplay > 1 ? inplay - 1 : 0)), r = u01();
    uint64_t mine = b.until_all[s] > clk ? shots_of(s) : b.lit[s], best = 0;
    if (busy[s] > clk) a *= 0.35;               /* another ball just needed this flipper */
    busy[s] = clk + 700;
    if (out_of_it(s)) {
        if (u01() < 0.6) { q->side = -1; q->due = clk + (unsigned long)(1000 * spread(5.0)); return; }
        a = 0;
    }
    best = b.bon[s][2] ? b.bon[s][2] : b.bon[s][1] ? b.bon[s][1] : b.bon[s][0];
    if (!(best & mine)) best = mine;
    if (r < a && best) hit(q, some_bit(best & mine ? best & mine : best));
    else if (u01() < drains[s]) { q->side = -1; q->due = clk + (unsigned long)(1000 * spread(5.0)); return; }
    else if (u01() < 0.55) hit(q, some_bit(all_shots));
    q->side = u01() < 0.5;
    q->due = clk + (unsigned long)(1000 * spread(wait_s(inplay))) + (q->shot ? 500 : 0);
}
static void balls_tick(void)
{
    unsigned i, in = 0;
    for (i = 0; i < want_balls; i++) in += ball[i].side >= 0;
    for (i = 0; i < want_balls && b.phase == P_ROUND; i++) {
        struct ball *q = &ball[i];
        if (q->spins > 0) {
            uint64_t sh = q->shot;
            static unsigned long next[8];
            if (clk < next[i]) continue;
            next[i] = clk + (sh & pops ? 260 : 90);
            if (--q->spins == 0) q->shot = 0;
            on_shot(sh);
            continue;
        }
        if (clk < q->due) continue;
        if (q->side < 0) { q->side = u01() < 0.5; q->due = clk + (unsigned long)(1000 * spread(wait_s(in))); continue; }
        flip(q, in);
    }
}

int main(int argc, char **argv)
{
    int n = atoi(argv[1]), tour = atoi(argv[2]), rounds = atoi(argv[3]), m, s, i;
    static struct pm_input in;
    static __typeof__(cfg) fresh;
    size_t got = fread(desk_cfg, 1, sizeof desk_cfg - 1, stdin);
    char *line;
    desk_cfg[got] = 0;
    aim[0] = atof(argv[5]); drains[0] = atof(argv[6]); aim[1] = atof(argv[7]); drains[1] = atof(argv[8]);
    cycle = atof(argv[9]);
    verbose = argc > 10;
    srandom((unsigned)atoi(argv[4]));
    rng = (unsigned)atoi(argv[4]) * 7919u + 1u;
    if ((line = strstr(desk_cfg, "\ndesk "))) {
        unsigned long long a, bb, c, d;
        if (sscanf(line, "\ndesk %llx %llx %llx %llx", &a, &bb, &c, &d) == 4) {
            spinners = a; pops = bb; targets = c; all_shots = d;
        }
    }
    parse();
    if (tour) play_load(&play_tour);
    fresh = cfg;
    for (m = 0; m < n; m++) {
        int done = 0;
        cfg = fresh;
        memset(&b, 0, sizeof b);
        b.mind_by[0] = b.mind_by[1] = -1;
        b.ally[0] = b.ally[1] = -1;
        running = 1; b.tourney = tour; b.powers = 1; b.nrounds = (unsigned)rounds; b.combo = cfg.combo_on;
        for (s = 0; s < 2; s++) {
            int order[NF], nf = (int)cfg.nf[s];
            for (i = 0; i < nf; i++) order[i] = i;
            for (i = nf - 1; i > 0; i--) { int j = (int)(u01() * (i + 1)), t = order[i]; order[i] = order[j]; order[j] = t; }
            for (i = 0; i < NROUND; i++) b.picks[s][i] = order[i % (nf ? nf : 1)];
            b.pick[s] = b.picks[s][0];
            if (cfg.allies_on && cfg.na[s]) ally_take(s, (int)(u01() * cfg.na[s]));     /* PAD-2801 */
        }
        b.full = full_health();
        b.health[0] = b.health[1] = b.full;
        if (tour) tourney_round();
        while (!done) {
            int k = (int)b.round, h0[2], pw[2];
            unsigned long t0, act_at[2];
            fired[0] = fired[1] = 0; disrupted = 0; frozen = 0;
            for (s = 0; s < 2; s++) { h0[s] = b.hits[s]; pw[s] = b.pick[s]; }
            want_balls = 1;
            clk += 5000;
            round_begin();
            t0 = clk;
            for (i = 0; i < 8; i++) {           /* the first ball needs a plunge, the next ones follow it */
                ball[i].side = u01() < 0.5; ball[i].shot = 0; ball[i].spins = 0;
                ball[i].due = clk + 2500 + (unsigned long)(i * 1200);
            }
            busy[0] = busy[1] = 0;
            for (s = 0; s < 2; s++) act_at[s] = clk + (unsigned long)(1000 * spread(30.0));
            int was = (int)want_balls;          /* a ball an ability adds is served as any other (PAD-2801) */
            while (b.phase == P_ROUND) {
                clk += 30;
                if (out_of_it(0) || out_of_it(1)) disrupted++;
                /* PAD-2801: an ally on the Action button is called every half a minute or so */
                for (s = 0; s < 2; s++) {
                    int call = clk >= act_at[s];
                    if (call) act_at[s] = clk + (unsigned long)(1000 * spread(30.0));
                    in.b[s ? PM_BTN_RIGHT : PM_BTN_LEFT].down = call;
                    if (!s) in.b[PM_BTN_ACTION].pressed = 0;
                    if (call) in.b[PM_BTN_ACTION].pressed = 1;
                }
                step_round(&in);
                if (b.phase == P_ROUND) for (i = was; i < (int)want_balls; i++) {
                    ball[i].side = 0; ball[i].spins = 0; ball[i].due = clk + 2500 + (unsigned long)((i - was) * 1200);
                }
                was = (int)want_balls;
                balls_tick();
            }
            if (!tour) { left[0] = b.health[0]; left[1] = b.health[1]; left[2] = b.full; }
            printf("R %d %d %d %d %d %.1f %u %d %d %d %d %d %d %.1f\n", m, k + 1, left[0], left[1], left[2],
                   (double)(clk - t0) / 1000.0, cfg.r[k].secs, fired[0], fired[1], b.hits[0] - h0[0], b.hits[1] - h0[1],
                   pw[0], pw[1], disrupted * 0.03);
            if (b.phase == P_COMBO) {
                b.combo_won[0] = (int)(u01() * (cfg.combo_count + 1)); b.combo_won[1] = (int)(u01() * (cfg.combo_count + 1));
                combo_over();
                if (tour) tourney_round();
            } else if (b.phase != P_READY) done = 1;
            if (b.phase == P_TIE) {             /* round 26: the tiebreaker - about 0.25 s to react, a jumpy one at times */
                static struct pm_input press, none;
                unsigned long at[2] = { 0, 0 };
                int stage = -1;
                b.draining = 0; b.home = 1;
                while (b.phase == P_TIE) {
                    clk += 16;
                    if (b.tie_stage != stage) {
                        stage = b.tie_stage;
                        for (s = 0; s < 2; s++)
                            at[s] = stage == TI_ATTACK ? clk + 180 + (unsigned long)(140 * u01())
                                    : stage == TI_COUNT && u01() < 0.05 ? clk + (unsigned long)(u01() * b.tie_wait) : 0;
                    }
                    press = none;
                    press.b[PM_BTN_LEFT].pressed = at[0] && clk >= at[0];
                    press.b[PM_BTN_RIGHT].pressed = at[1] && clk >= at[1];
                    step_tie(&press);
                }
            }
        }
        printf("M %d %d %d %d %d %d\n", m, b.winner + 1, (int)b.round + 1, b.health[0], b.health[1], b.full);
    }
    return 0;
}
