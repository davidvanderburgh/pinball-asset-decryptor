/* padvm_s1early.c - custom modes (PAD-2516) inside Stern's first Spike 1 program: Transformers The Pin.
 *
 * The card's program (`gamer`) is one static ARM program with its own symbols, as every Spike 1 game's is, but an
 * older one: none of the sys_* calls padvm_s1.c hooks, two rows of characters for a display, and one thread that runs
 * the whole game by turns.  tools/padvm/s1grow.py grows this file into it and turns the calls named in
 * spike1_early.py's HOOKS into calls of ours.  The rules are the shared core (tools/padvm/padrules.h);
 * padrules_data.h is the person's modes, compiled.
 *
 * The rules tick inside the game's own pass, just before it works out the lamps: the switch edges it read are still
 * good there, and a lamp written there is the one that shows.
 *
 * Not here: coils (the program only names the ones that move the ball), text and the settings page (no dot display).
 */
#include <stdint.h>

extern int g_open(const char *p, int fl, int mode) __asm__("open");
extern int g_write(int fd, const void *b, unsigned n) __asm__("write");
extern int g_close(int fd) __asm__("close");
extern int g_snprintf(char *s, unsigned n, const char *f, ...) __asm__("snprintf");
extern void *memcpy(void *d, const void *s, unsigned n);
extern void *memset(void *d, int c, unsigned n);

/* ARM's EABI copy helpers the compiler may call; the game's libc has memcpy, not these */
void __aeabi_memcpy4(void *d, const void *s, unsigned n) { memcpy(d, s, n); }
void __aeabi_memcpy8(void *d, const void *s, unsigned n) { memcpy(d, s, n); }
void __aeabi_memcpy(void *d, const void *s, unsigned n) { memcpy(d, s, n); }
void __aeabi_memclr(void *d, unsigned n) { memset(d, 0, n); }
void __aeabi_memclr4(void *d, unsigned n) { memset(d, 0, n); }
void __aeabi_memclr8(void *d, unsigned n) { memset(d, 0, n); }

/* ------------------------------------------------------------------ the game's own calls and data -- */

extern int sw_turning_on(int id) __asm__("_Z18SWITCH_IsTurningOni");        /* closed in this pass */
extern void lamp_update(void) __asm__("_Z11LAMP_Updatev");
extern void score_reset(void) __asm__("_Z20SCORE_ResetAllScoresv");
extern void bonus_init(void) __asm__("_Z19BonusIndicator_Initv");
extern void lights_off(void) __asm__("_Z21Shot_TurnOffAllLightsv");
extern void hiscores(void) __asm__("_Z23HISCORE_AddAnyNewScoresv");
/* (which channel it took, wave, volume, speed); the program passes floats in core registers */
extern int play_wave(int *ch, int wave, uint32_t vol, uint32_t rate) __asm__("_Z27SOUND_PlayOnAnySoundChannelPijff");
#define F_1 0x3f800000u
#define F_2 0x40000000u                  /* the volume the game plays its own effects at */

extern volatile uint64_t g_systimem;     /* the game's clock, ms */
extern volatile uint32_t g_scores[];     /* 13 words a player from word 6: the score, then the bonus and the rest */
extern volatile int g_curPlayer, g_curTurn, g_nPlayers;                      /* from 0; how many */
extern volatile uint8_t g_bTilt;
extern volatile uint8_t g_bBallSaveEnable;
extern volatile uint64_t g_tBallSaveExpires;
/* the one feature that has the machine: 1 Collect Transformers, 2 Allspark, 3 Megatron, 4 the Cyberlock multiball */
extern int mode_lock(void) __asm__("_Z12ModeLock_Getv");
extern volatile uint8_t lampCurPriority[], lampCurLevel[];

#define PLAYER_UP g_curPlayer
#define BALL g_curTurn
#define PLAYERS g_nPlayers
#define TILTED g_bTilt
#define BALLS 3
#define NLAMP 80
#define NSW 64

/* ------------------------------------------------------------------ the log -- */

static void say(const char *s)
{
    int fd = g_open("padvm/padvm.log", 01 | 0100 | 02000, 0666), n = 0;      /* write, create, append */
    while (s[n]) n++;
    if (fd >= 0) { g_write(fd, s, (unsigned)n); g_write(fd, "\n", 1); g_close(fd); }
    g_write(2, "padvm: ", 7); g_write(2, s, (unsigned)n); g_write(2, "\n", 1);
}

/* ------------------------------------------------------------------ outputs the rules own -- */

static int8_t lamp_own[NLAMP];           /* -1 the game's, 0 off, 1 on */
static struct { uint8_t held, game; } lamp_was[NLAMP];

/* the game sets every lamp it wants once a pass, with a priority LAMP_Update clears again */
static void lamps_put(void)
{
    int n;
    for (n = 0; n < NLAMP; n++) {
        if (lamp_own[n] < 0 && !lamp_was[n].held) continue;
        if (!lamp_was[n].held || lampCurPriority[n]) lamp_was[n].game = lampCurLevel[n];
        lampCurLevel[n] = lamp_own[n] < 0 ? lamp_was[n].game : lamp_own[n] ? 255 : 0;
        lamp_was[n].held = lamp_own[n] >= 0;
    }
}

/* ------------------------------------------------------------------ the rules' host -- */

static int in_game, live;                /* live: a ball in play, not tilted */

static uint32_t prh_ms(void) { return (uint32_t)g_systimem; }
static int prh_players(void) { int n = PLAYERS; return n >= 1 && n <= 2 ? n : 1; }
static int prh_player(void) { int n = PLAYER_UP; return n >= 0 && n < prh_players() ? n : 0; }
static int prh_ball(void) { return live ? BALL + 1 : 0; }
static int prh_balls(void) { return BALLS; }
static uint64_t prh_score(void) { return g_scores[13 * prh_player() + 6]; }
/* SCORE_AddPoints multiplies by whatever the game is running; a mode's points are the points it says */
static void prh_award(uint32_t p) { if (in_game) g_scores[13 * prh_player() + 6] += p; }
static void prh_lamp(int id, int on, uint32_t rgb)
{
    (void)rgb;                           /* its lamps are single colour */
    if (id >= 0 && id < NLAMP) lamp_own[id] = (int8_t)(on < 0 ? -1 : on ? 1 : 0);
}
static void prh_coil(int id, int ms) { (void)id; (void)ms; }
static void prh_hold(int id, int on) { (void)id; (void)on; }
static void prh_sound(int id) { play_wave(0, id, F_2, F_1); }
static int prh_ball_save(int s)
{
    uint64_t till = g_systimem + (uint64_t)((uint32_t)s * 1000u);
    if (!live || s <= 0) return 0;
    if (!g_bBallSaveEnable || g_tBallSaveExpires < till) g_tBallSaveExpires = till;
    g_bBallSaveEnable = 1;
    return 1;
}
static int prh_busy(void) { return live && mode_lock() != 0; }
static void prh_say(const char *l) { say(l); }

#define PR_SNPRINTF g_snprintf
#include "padrules.h"
#include "padrules_data.h"

/* ------------------------------------------------------------------ the hooks -- */

static void ball_over(void) { if (live) { pr_ball_end(); live = 0; } }

void pad_lamp_update(void)
{
    static int begun;
    int n;
    if (!begun) {
        begun = 1;
        memset(lamp_own, -1, sizeof lamp_own);
        pr_init(&PR_DATA);
        PR_SAY("%d custom modes ready in the game program", PR_DATA.count);
    }
    if (live && TILTED) { pr_tilt(); live = 0; }
    if (live) for (n = 0; n < NSW; n++) if (sw_turning_on(n)) pr_switch(n);
    pr_tick();
    lamps_put();
    lamp_update();
}

void pad_score_reset(void)
{
    if (in_game) { ball_over(); pr_game_end(); }
    score_reset();
    in_game = 1; live = 0;
    pr_game_start();
}

void pad_ball_start(void)
{
    bonus_init();
    if (!in_game) return;
    ball_over();
    live = 1;
    pr_ball_start();
}

/* the ball is over, drained or tilted: before the game counts the bonus */
void pad_ball_end(void) { ball_over(); lights_off(); }

void pad_game_end(void)
{
    if (in_game) { ball_over(); in_game = 0; pr_game_end(); }
    hiscores();
}
