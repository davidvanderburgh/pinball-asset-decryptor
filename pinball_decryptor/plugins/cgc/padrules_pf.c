/* padrules_pf.c - custom modes (PAD-2516) inside Chicago Gaming's Pulp Fiction.
 *
 * The third host beside padrules_cgc.c (the WPC remakes) and padrules_z5.c (Cactus Canyon).  Pulp Fiction is a game of
 * its own on a BeagleBone: no Williams ROM, and a 32-bit Thumb program with no names in it.  The CGC Write builds this
 * into pad_mods/pad_rules.so and startup.sh preloads it.  The rules are the same core (tools/padvm/padrules.h);
 * padrules_data.h is the project's modes, compiled; cgr_title.h is the title's program and name.
 *
 * Everything is used by its address in one version of pin, from cgr_title.h.  The program is not position
 * independent, so an address is the same on every machine with that version; the first eight bytes of each routine are
 * checked before any of them is touched, and a program that differs in one of them keeps its stock game.
 *
 * The rules tick on the game's own thread: the start of the game's loop routine (PF_LOOP, called once a pass) is
 * turned to pf_loop below, which runs the routine and then the rules.  Its first eight bytes hold no address, so they
 * run just as well from the copy.
 *
 * Lamps: the program keeps a 12-byte record per lamp and works out the lamp board's output from it on each pass.  A
 * mode's lamp is written there every tick, over the game's own setting, which is kept and put back as the mode lets go.
 *
 * There is no settings page and no text: the picture on this machine's screen output is only the maker's service
 * monitor, and the score displays belong to the game.
 */
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "cgr_title.h"

#define CGR_LOG "/tmp/pad_vm/rules.log"
#define CGR_GAP 250                      /* ms without a tick that is a pause, not a slow loop */

/* cgr_title.h gives the addresses for this version (cgcsyms.py PF_BUILDS):
 *   PF_LOOP      one pass of the game
 *   PF_SWITCH    (n): 1 = switch n is closed as a person means it
 *   PF_ADD       (data, points, multiplier, what for): the score of the player up
 *   PF_SAVE      (ms, 1, 0, 1): start the ball save, or add to it; 0 = it could not
 *   PF_COIL      (coil, ms)
 *   PF_SOUND     (bank, id): one event of a sound bank
 *   PF_STATE     1 attract, 2 a game; the next word points at the game being played, 0 in attract
 *   PF_BALLS     the operator's balls a game
 *   PF_LAMPS     12 bytes a lamp: +0 on, +3 dimmed, +6 how bright
 *   PF_COILS     8 bytes a coil: +0 on, +6 passes it is still sent weakly after it goes off
 *   PF_SENT      runs after every coil is worked out and before they are sent, once a pass
 *   PF_CODE      each routine with its first eight bytes */
#define PF_DATA (PF_STATE + 4)
#define PF_NLAMP 225
#define PF_NSW 80
#define PF_NCOIL 16
#define PF_COIL_MAX 150                  /* the longest pulse PF_COIL itself allows */

/* in the game's data; PF_SCORE is the version's */
#define PF_BALL 0x0
#define PF_UP 0x4
#define PF_PLAYERS 0x8
#define PF_PLAYMODE 0xc

/* PF_PLAYMODE: what the game is in the middle of */
#define PF_PLAY_MODE 1                   /* plain play */
#define PF_PLAY_SERVE 5
#define PF_PLAY_OVER 6
#define PF_PLAY_TILT 7
#define PF_PLAY_INITIALS 14
#define PF_PLAY_ENDING 15

#define PF_U32(a) (*(volatile uint32_t *)(uintptr_t)(a))
#define PF_FN(type, a) ((type)(uintptr_t)((a) | 1u))      /* Thumb */

static const struct { uint32_t at; uint8_t first[8]; } pf_code[] = PF_CODE;

static void cgr_log(const char *line)
{
    FILE *f;
    mkdir("/tmp/pad_vm", 0755);
    if (!(f = fopen(CGR_LOG, "a"))) return;
    fprintf(f, "%s\n", line);
    fclose(f);
}

static uint32_t cgr_mono(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint32_t)(ts.tv_sec * 1000u + ts.tv_nsec / 1000000);
}

static uint32_t cgr_now;                 /* the rules' clock: stands still while the game's loop does */

/* ------------------------------------------------------------------ the game -- */

static uint8_t *pf_game(void) { return PF_U32(PF_STATE) == 2 ? (uint8_t *)(uintptr_t)PF_U32(PF_DATA) : 0; }
static uint32_t pf_get(uint32_t off) { uint8_t *g = pf_game(); return g ? *(volatile uint32_t *)(g + off) : 0; }
static int pf_players(void) { uint32_t n = pf_get(PF_PLAYERS); return n >= 1 && n <= 4 ? (int)n : 1; }
static int pf_up(void) { uint32_t n = pf_get(PF_UP); return n < (uint32_t)pf_players() ? (int)n : 0; }

/* ------------------------------------------------------------------ outputs the rules own -- */

#include "padrules_votes.h"               /* PAD-2580: what the chat's vote can have done */
__attribute__((visibility("default"))) struct pad_votes pad_votes;
static int8_t cgr_lamp_own[PF_NLAMP];    /* -1 the game's, 0 off, 1 on */
static struct { uint8_t held, game[3], ours[3]; } pf_lamp[PF_NLAMP];
static const uint8_t pf_part[3] = {0, 3, 6};
static const uint8_t pf_lit[2][3] = {{0, 0, 0}, {1, 0, 255}};

static void cgr_lamps(void)
{
    int n, k;
    for (n = 0; n < PF_NLAMP; n++) {
        volatile uint8_t *rec = (volatile uint8_t *)(uintptr_t)(PF_LAMPS + 12u * (uint32_t)n);
        int own = pad_votes.dark ? 0 : cgr_lamp_own[n];
        if (own < 0 && !pf_lamp[n].held) continue;
        for (k = 0; k < 3; k++) {
            uint8_t v = rec[pf_part[k]];
            if (!pf_lamp[n].held || v != pf_lamp[n].ours[k]) pf_lamp[n].game[k] = v;       /* the game's latest wish */
            pf_lamp[n].ours[k] = own < 0 ? pf_lamp[n].game[k] : pf_lit[own][k];
            rec[pf_part[k]] = pf_lamp[n].ours[k];
        }
        pf_lamp[n].held = own >= 0;
    }
}

/* ------------------------------------------------------------------ the rules' host -- */

static int cgr_in_game, cgr_live;        /* live: a ball in play (served, not tilted, not ending) */

static uint32_t prh_ms(void) { return cgr_now; }
static int prh_player(void) { return pf_up(); }
static int prh_players(void) { return pf_players(); }
static int prh_ball(void) { return cgr_live ? (int)pf_get(PF_BALL) + 1 : 0; }
static int prh_balls(void) { uint32_t n = PF_U32(PF_BALLS); return n >= 1 && n <= 10 ? (int)n : 0; }
static uint64_t prh_score(void) { return pf_get(PF_SCORE); }
static void prh_award(uint32_t p)
{
    uint8_t *g = pf_game();
    if (g) PF_FN(void (*)(uint8_t *, uint32_t, int, int), PF_ADD)(g, p, 1, 0);
}
static void prh_lamp(int id, int on, uint32_t rgb)
{
    (void)rgb;                           /* its lamps are single colour */
    if (id >= 0 && id < PF_NLAMP) cgr_lamp_own[id] = (int8_t)(on < 0 ? -1 : on ? 1 : 0);
}
static void prh_coil(int id, int ms)
{
    if (id >= 0 && id < PF_NCOIL && ms > 0)
        PF_FN(void (*)(int, int), PF_COIL)(id, ms > PF_COIL_MAX ? PF_COIL_MAX : ms);
}
static void prh_hold(int id, int on) { (void)id; (void)on; }          /* the port offers no coil to hold */
static void prh_sound(int id) { PF_FN(int (*)(int, int), PF_SOUND)(id >> 12, id & 0xfff); }
static int prh_ball_save(int s)
{
    return cgr_live && s > 0 && PF_FN(int (*)(int, int, int, int), PF_SAVE)(s * 1000, 1, 0, 1) != 0;
}
static int prh_busy(void) { return cgr_live && pf_get(PF_PLAYMODE) != PF_PLAY_MODE; }   /* its own mode or multiball */
static void prh_say(const char *l)
{
    char line[300];
    if (!strncmp(l, "[pad] ", 6)) l += 6;                    /* the core's own mark: one is enough */
    snprintf(line, sizeof line, "%s: %s", CGR_SLUG, l);
    cgr_log(line);
}

/* ------------------------------------------------------------------ quiet hours (PAD-2545) -- */

#define PR_HOST_QUIET
static int prh_clock(int *hh, int *mm)   /* the game sets the board's clock from its own at every start */
{
    time_t now = time(0);
    struct tm t;
    if (!localtime_r(&now, &t)) return 0;
    *hh = t.tm_hour; *mm = t.tm_min;
    return t.tm_year + 1900;
}
static void prh_quiet_edge(int on) { (void)on; }              /* pf_sent and the sound read PQ.on themselves */

#define PR_HOST_LEVELS                   /* PAD-2690: a player's name may bring their handicap */
struct pr_lrow;
static const struct pr_lrow *prh_levels(int i);
static int prh_coop(void);
static int prh_idle(void);
static int prh_cvd(void);
static int prh_quiet(void);

#include "padrules.h"
#include "padquiet_sdl.h"
#include "padrules_data.h"

static void pv_unpay(uint64_t points)
{
    uint8_t *g = pf_game();
    uint32_t v = pf_get(PF_SCORE);
    if (g) *(volatile uint32_t *)(g + PF_SCORE) = v > points ? v - (uint32_t)points : 0;
}
#define PV_HOST
#define PV_SAVE
#include "padrules_votes.h"

/* This game draws no settings page: title.cfg's values are the values, but for a player whose name brings a level. */
static int prh_difficulty(void) { return PR_PAGE.start[4]; }
static const struct pr_lrow *prh_levels(int i)
{
    const struct pr_lrow *r = prh_named(i);
    return r ? r : PR_DATA.mode[i].levels ? &PR_DATA.mode[i].lv[prh_player() & 3] : 0;
}
static int prh_coop(void) { return PR_DATA.coop; }
static int prh_idle(void) { return PR_DATA.idle_pause; }
static int prh_cvd(void) { return PR_DATA.colour_blind; }
static int prh_quiet(void) { return PR_DATA.quiet; }

/* ------------------------------------------------------------------ one tick on the game's thread -- */

static uint8_t cgr_sw_was[PF_NSW];
static int cgr_closed(int n) { return PF_FN(int (*)(int), PF_SWITCH)(n) != 0; }
static void cgr_seed(void) { int n; for (n = 0; n < PF_NSW; n++) cgr_sw_was[n] = (uint8_t)cgr_closed(n); }

static void cgr_ball_over(void)
{
    if (cgr_live) { pr_ball_end(); cgr_live = 0; }
}

static void cgr_tick(void)
{
    static uint32_t last, ball_was;
    static int begun, up_was;
    uint32_t t = cgr_mono(), gap = t - last;
    int n, playing = pf_game() != 0;

    if (!begun) {
        begun = 1; gap = 0;
        memset(cgr_lamp_own, -1, sizeof cgr_lamp_own);
        cgr_seed();
        pr_init(&PR_DATA);
        pv_init();
        PR_SAY("%d custom modes ready in the game program (" CGR_MAKER ")", PR_DATA.count);
    }
    last = t;
    if (gap > CGR_GAP) { cgr_seed(); gap = 1; }
    cgr_now += gap;

    if (playing && !cgr_in_game) {
        cgr_in_game = 1; cgr_live = 0;
        pr_game_start();
    } else if (!playing && cgr_in_game) {
        cgr_ball_over();
        cgr_in_game = 0;
        pr_game_end();
    }
    if (cgr_in_game) {
        uint32_t mode = pf_get(PF_PLAYMODE), ball = pf_get(PF_BALL);
        int in_play = mode && mode != PF_PLAY_SERVE && mode != PF_PLAY_OVER && mode != PF_PLAY_TILT &&
                      mode != PF_PLAY_INITIALS && mode != PF_PLAY_ENDING;
#ifdef PF_TRACE
        static uint32_t mode_was = 99;
        if (mode != mode_was) PR_SAY("play mode %u ball %u player %d", mode_was = mode, ball, pf_up());
#endif
        if (mode == PF_PLAY_TILT && cgr_live) { pr_tilt(); cgr_live = 0; }
        if (!in_play || (cgr_live && (ball != ball_was || pf_up() != up_was))) cgr_ball_over();
        if (in_play && !cgr_live) {
            cgr_live = 1; ball_was = ball; up_was = pf_up();
            pr_ball_start();
        }
    }
    for (n = 0; n < PF_NSW; n++) {
        int c = cgr_closed(n);
        if (c && !cgr_sw_was[n] && cgr_live) pr_switch(n);
        cgr_sw_was[n] = (uint8_t)c;
    }
    pq_tick();
    pr_tick();
    pv_tick();
    cgr_lamps();
}

/* ------------------------------------------------------------------ the hook -- */

typedef int (*pf_loop_fn)(int, int, int, int);
static pf_loop_fn pf_loop_real;          /* the routine's first eight bytes, then a jump to the rest of it */

static int pf_loop(int a, int b, int c, int d)
{
    int r = pf_loop_real(a, b, c, d);
    cgr_tick();
    return r;
}

/* Quiet hours: the knocker (coil 6) and the shaker (23) are taken out of what is about to be sent. The game still
 * counts them as fired, and every other coil goes out as it was. */
static pf_loop_fn pf_sent_real;

static int pf_sent(int a, int b, int c, int d)
{
    static const uint8_t coil[2] = {6, 23};                   /* PQ_KNOCKER, PQ_SHAKER */
    int n;
    for (n = 0; PQ.on && n < 2; n++) {
        volatile uint8_t *rec = (volatile uint8_t *)(uintptr_t)(PF_COILS + 8u * coil[n]);
        if (!rec[0] && !rec[6]) continue;
        pq_hold(n);
        rec[0] = rec[6] = 0;
    }
    return pf_sent_real(a, b, c, d);
}

/* the game opens its sound: the mixer runs ours over every finished buffer */
int Mix_OpenAudio(int freq, uint16_t format, int ch, int chunk)
{
    static int (*real)(int, uint16_t, int, int);
    int r;
    if (!real) real = (int (*)(int, uint16_t, int, int))dlsym(RTLD_NEXT, "Mix_OpenAudio");
    r = real ? real(freq, format, ch, chunk) : -1;
    if (!r && pf_loop_real) pq_mix_opened();
    return r;
}

static void pf_jump(uint8_t *at, uint32_t to)
{
    static const uint8_t ldr_pc[4] = {0xdf, 0xf8, 0x00, 0xf0};              /* ldr.w pc, [pc]: the word after it */
    memcpy(at, ldr_pc, 4);
    memcpy(at + 4, &to, 4);
}

/* Is all of [at, at+n) part of the program?  The check must not fault on a program laid out another way. */
static int pf_mapped(uint32_t at, uint32_t n)
{
    unsigned long lo, hi;
    char line[300], prot[8];
    int ok = 0;
    FILE *f = fopen("/proc/self/maps", "r");
    if (!f) return 0;
    while (!ok && fgets(line, sizeof line, f))
        ok = sscanf(line, "%lx-%lx %7s", &lo, &hi, prot) == 3 && prot[0] == 'r' && at >= lo && at + n <= hi;
    fclose(f);
    return ok;
}

/* Turn the routine at *addr* to *ours*. *copy* gets its first eight bytes and a jump to the rest: the routine as it was. */
static pf_loop_fn pf_turn(uint32_t addr, pf_loop_fn ours, uint8_t *copy)
{
    long page = sysconf(_SC_PAGESIZE);
    uint8_t *at = (uint8_t *)(uintptr_t)addr, *start = (uint8_t *)((uintptr_t)at & ~(uintptr_t)(page - 1));
    if (mprotect(start, (size_t)page, PROT_READ | PROT_WRITE | PROT_EXEC)) return 0;
    memcpy(copy, at, 8);
    pf_jump(copy + 8, (addr + 8) | 1u);
    __builtin___clear_cache((char *)copy, (char *)copy + 16);
    pf_jump(at, (uint32_t)(uintptr_t)ours);
    __builtin___clear_cache((char *)at, (char *)at + 8);
    mprotect(start, (size_t)page, PROT_READ | PROT_EXEC);
    return PF_FN(pf_loop_fn, (uint32_t)(uintptr_t)copy);
}

__attribute__((constructor)) static void cgr_init(void)
{
    char exe[256];
    const char *base;
    unsigned i;
    long page = sysconf(_SC_PAGESIZE);
    uint8_t *copy;
    ssize_t n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n <= 0) return;
    exe[n] = 0;
    base = strrchr(exe, '/');
    if (strcmp(base ? base + 1 : exe, CGR_PROGRAM)) return;  /* the start script's nice, and anything else */
    for (i = 0; i < sizeof pf_code / sizeof pf_code[0]; i++)
        if (!pf_mapped(pf_code[i].at, 8) || memcmp((void *)(uintptr_t)pf_code[i].at, pf_code[i].first, 8)) {
            cgr_log(CGR_SLUG ": this program is not the version the modes were built for: they stay off");
            return;
        }
    copy = mmap(0, (size_t)page, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (copy == MAP_FAILED || !(pf_loop_real = pf_turn(PF_LOOP, pf_loop, copy))) {
        cgr_log(CGR_SLUG ": the game's loop could not be taken: the custom modes stay off");
        return;
    }
    if (PR_DATA.quiet) pf_sent_real = pf_turn(PF_SENT, pf_sent, copy + 16);
}
