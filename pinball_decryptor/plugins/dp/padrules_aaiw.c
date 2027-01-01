/* padrules_aaiw.c - custom modes (PAD-2516) inside Dutch Pinball's Alice's Adventures in Wonderland (/opt/pinterface).
 *
 * The game is an x86-64 C++ program without names, on SDL2 and a P-ROC board.  This library is preloaded on the lines of
 * /opt/run.sh that start it.  The rules are the shared core (tools/padvm/padrules.h); the project's modes come as data
 * after this library, inside its own file.
 *
 * The program has no names, so everything here is a place in one exact build (aaiw_title.h, from the port): the library
 * adds up the program's whole code first and does nothing when the sum is not the one it knows.
 *
 * The game runs each of its own rules as a thread that sleeps between steps, and its parts (lamps, coils, sounds) take a
 * lock of their own.  The rules run the same way: one thread of ours.  Only these calls are taken from the game:
 * SDL_RenderPresent, to draw the mode's panel on the game's own drawing thread; Mix_VolumeChunk, to play a mode's sounds
 * as loud as the game plays its own; Mix_LoadWAV and Mix_PlayChannel, for the captions (aaiw_captions.h) and the room
 * lights' jackpots; Mix_OpenAudio,
 * for quiet hours; std::random_device and rand, so a recorded game can be played again with the same luck (aaiw_trace.h,
 * PAD-2543); and ftdi_write_data (the board), for quiet hours and for the coils the recorder notes.  With lamp colors or
 * a color blind choice, also the three calls that give the board's sender a lamp's red, green and blue (PAD-2635).
 * The score feed, mode boards and room lights (aaiw_feed.h, PAD-2755) only look at the game, and post from threads of
 * their own.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <link.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "aaiw_title.h"                  /* AAIW_*: the program's sum and places, the sound files by number */

#define AW_LOG "/tmp/pad_vm/rules.log"
#define AW_LOGS "/opt/pad_logs"           /* the input trace and what goes with it */
#define AW_STEP 5                        /* ms between ticks */
#define AW_GAP 250                       /* ms without a tick that is a pause */
#define AW_NSW 96
#define AW_NLAMP 160

/* the game's state */
#define AW_ST_PLUNGE 3                   /* the ball waits in the lane */
#define AW_ST_INGAME 4
#define AW_ST_BONUS 5
#define AW_ST_WIZARD 8
#define AW_ST_TILT 10
#define AW_IN_GAME(s) ((s) == AW_ST_PLUNGE || (s) == AW_ST_INGAME || (s) == AW_ST_BONUS || (s) == AW_ST_WIZARD || \
                       (s) == AW_ST_TILT)               /* 9 is the match and 6 game over */

struct shared { uint8_t *p; void *count; };             /* std::shared_ptr */
struct vec { struct shared *at, *end, *cap; };
struct players { struct vec list; int32_t up, count, max, a; int32_t ball; };      /* list[0] is nobody */

static uint8_t *aw_base;                 /* where the program was loaded */
#define AW_AT(a) (aw_base + (a))
#define aw_game ((volatile struct players *)AW_AT(AAIW_PLAYERS))

static void (*aw_add)(void *, int64_t, uint32_t), (*aw_score)(int);
static void (*aw_timer)(void *, int, int), (*aw_save_on)(void *, int), (*aw_fire)(void *, int);
static void (*aw_colour)(void *, int, int, int), (*aw_mode)(void *, int);
static uint32_t (*aw_setting)(void *, int);

static void aw_log(const char *line)
{
    FILE *f;
    mkdir("/tmp/pad_vm", 0755);
    if (!(f = fopen(AW_LOG, "ae"))) return;
    fprintf(f, "%s\n", line);
    fclose(f);
}

static uint32_t aw_mono(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint32_t)(ts.tv_sec * 1000u + ts.tv_nsec / 1000000);
}

static int aw_ready;                     /* 1 the rules run, so the panel may be drawn */
static uint32_t aw_now;                  /* the rules' clock: stands still while the machine does */

static int aw_state(void) { return *(volatile int32_t *)AW_AT(AAIW_STATE); }
static int aw_players(void) { int n = aw_game->count; return n >= 1 && n <= 4 ? n : 1; }
static int aw_up(void) { int n = aw_game->up; return n >= 1 && n <= aw_players() ? n - 1 : 0; }    /* the game counts from 1 */
static uint8_t *aw_me(void)
{
    struct shared *at = aw_game->list.at;
    int n = aw_up() + 1;
    return at && aw_game->list.end - at > n ? at[n].p : 0;
}

/* ------------------------------------------------------------------ the input trace -- */

#include "aaiw_trace.h"

static void at_say(const char *fmt, ...)
{
    char text[400], line[420];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(text, sizeof text, fmt, ap);
    va_end(ap);
    snprintf(line, sizeof line, "AAIW: %s", text);
    aw_log(line);
}

static uint32_t aw_real(void)            /* a number from the system's own pool, as std::random_device gives */
{
    uint32_t v = 0;
    int fd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);
    if (fd < 0 || read(fd, &v, sizeof v) != sizeof v) v = aw_mono() * 2654435761u;
    if (fd >= 0) close(fd);
    return v;
}

/* The place in the program that draws.  The rules draw through two helpers (a number between two others, one of a list);
 * for those it is who called the helper, read where its frame keeps the return address. */
static uint64_t aw_site(const void *ret, const uint8_t *sp)
{
    uint64_t at = (uint64_t)((const uint8_t *)ret - aw_base);
    if (at >= AAIW_LUCK_RANGE && at < AAIW_LUCK_RANGE_END) memcpy(&at, sp + AAIW_LUCK_RANGE_RET, 8);
    else if (at >= AAIW_LUCK_LIST && at < AAIW_LUCK_LIST_END) memcpy(&at, sp + AAIW_LUCK_LIST_RET, 8);
    else return at;
    return at - (uint64_t)(uintptr_t)aw_base;
}

static uint32_t aw_draw_luck(uint32_t real, const void *ret, const uint8_t *sp)
{
    uint64_t site;
    if (!__atomic_load_n(&aw_ready, __ATOMIC_ACQUIRE) || (const uint8_t *)ret < aw_base ||
        (const uint8_t *)ret >= aw_base + AAIW_CODE_END) return real;         /* a library's own draw */
    site = aw_site(ret, sp);
#ifdef AW_TRACE
    if (AW_IN_GAME(aw_state())) at_say("luck at %llx", (unsigned long long)site);
#endif
    return at_luck(AW_IN_GAME(aw_state()), site, real);
}

/* std::random_device::_M_getval() */
__attribute__((visibility("default"), noinline)) unsigned _ZNSt13random_device9_M_getvalEv(void *self)
{
    static unsigned (*next)(void *);
    unsigned (*real)(void *) = __atomic_load_n(&next, __ATOMIC_RELAXED);
    if (!real) {
        *(void **)&real = dlsym(RTLD_NEXT, "_ZNSt13random_device9_M_getvalEv");
        __atomic_store_n(&next, real, __ATOMIC_RELAXED);
    }
    return aw_draw_luck(real ? real(self) : aw_real(), __builtin_return_address(0),
                        (const uint8_t *)__builtin_frame_address(0) + 16);
}

__attribute__((visibility("default"), noinline)) int rand(void)
{
    static int (*next)(void);
    int (*real)(void) = __atomic_load_n(&next, __ATOMIC_RELAXED);
    if (!real) {
        *(void **)&real = dlsym(RTLD_NEXT, "rand");
        __atomic_store_n(&next, real, __ATOMIC_RELAXED);
    }
    return (int)(aw_draw_luck(real ? (uint32_t)real() : aw_real(), __builtin_return_address(0),
                              (const uint8_t *)__builtin_frame_address(0) + 16) & 0x7fffffff);
}

/* The coils that send a ball on or stand targets up again: the switches they move are the game's own doing, so a replay
 * waits for its own game to fire the coil first.  The game asks its P-ROC over USB, whole bursts at a time (a word that
 * says where and how many, then that many words, high byte first); a coil's own word says for how many ms, 0 is off. */
#define AW_BURST 0x80000000u
#define AW_BURST_INIT 0x801f1122u        /* the P-ROC's wake-up word, no burst */
#define AW_COIL_SEL 3
#define AW_COIL_AT 0x400

static void aw_kicks(const unsigned char *buf, int size)
{
    static const struct { int coil; const char *name; } kicks[] = { AAIW_KICKS };
    uint32_t w, left = 0, sel = 0, at = 0;
    unsigned k;
    for (; size >= 4; buf += 4, size -= 4) {
        w = (uint32_t)buf[0] << 24 | (uint32_t)buf[1] << 16 | (uint32_t)buf[2] << 8 | buf[3];
        if (!left) {
            if (w & AW_BURST && w != AW_BURST_INIT) { left = w >> 20 & 0x7ff; sel = w >> 16 & 0xf; at = w & 0xffff; }
            continue;
        }
        for (k = 0; sel == AW_COIL_SEL && w & 0xff && k < sizeof kicks / sizeof kicks[0]; k++)
            if (at == AW_COIL_AT + 2u * (unsigned)kicks[k].coil) at_kick(kicks[k].name);
        left--; at++;
    }
}

/* ------------------------------------------------------------------ the lamps the rules own -- */

/* A lamp: +0x48 how it is lit (0 off, 1 on, the rest blink), its colours up to +0x68, +0x6c "leave it alone", +0x78 its
 * lock.  The game's rules reach a lamp through one pointer of the program.  While a mode owns the lamp that pointer goes
 * to a stand-in with the game's own values, so what the game wants meanwhile is kept and is back when the mode lets go. */
#define LAMP_SIZE 0xa0
#define LAMP_HOW 0x48
#define LAMP_LEFT_ALONE 0x6c
#define LAMP_LOCK 0x78
static struct lamp { uint8_t *real, *stand_in; int8_t own, was; uint32_t rgb, rgb_was; } aw_lamp[AW_NLAMP];

static void aw_lamps(void)
{
    int n;
    for (n = 0; n < AAIW_LAMPS; n++) {
        struct lamp *l = &aw_lamp[n];
        struct shared *at = (struct shared *)(void *)AW_AT(AAIW_LAMP0) + n;
        pthread_mutex_t *lock;
        if (l->own == l->was && l->rgb == l->rgb_was) continue;
        if (l->was < 0) {
            if (!at->p || (!l->stand_in && !(l->stand_in = calloc(1, LAMP_SIZE)))) continue;
            l->real = at->p;
            lock = (pthread_mutex_t *)(void *)(l->real + LAMP_LOCK);
            pthread_mutex_lock(lock);
            memcpy(l->stand_in, l->real, LAMP_LOCK);
            pthread_mutex_unlock(lock);
            __atomic_store_n(&at->p, l->stand_in, __ATOMIC_SEQ_CST);
        }
        lock = (pthread_mutex_t *)(void *)(l->real + LAMP_LOCK);
        pthread_mutex_lock(lock);
        l->real[LAMP_LEFT_ALONE] = 0;
        pthread_mutex_unlock(lock);
        if (l->own < 0) {
            pthread_mutex_t *other = (pthread_mutex_t *)(void *)(l->stand_in + LAMP_LOCK);
            __atomic_store_n(&at->p, l->real, __ATOMIC_SEQ_CST);
            pthread_mutex_lock(other);
            pthread_mutex_lock(lock);
            memcpy(l->real + LAMP_HOW, l->stand_in + LAMP_HOW, LAMP_LEFT_ALONE + 1 - LAMP_HOW);
            pthread_mutex_unlock(lock);
            pthread_mutex_unlock(other);
        } else {
            if (l->own && l->rgb) aw_colour(l->real, (int)(l->rgb >> 16 & 255), (int)(l->rgb >> 8 & 255), (int)(l->rgb & 255));
            aw_mode(l->real, l->own ? 1 : 0);
            pthread_mutex_lock(lock);
            l->real[LAMP_LEFT_ALONE] = 1;
            pthread_mutex_unlock(lock);
        }
        l->was = l->own;
        l->rgb_was = l->rgb;
    }
}

/* ------------------------------------------------------------------ sounds -- */

static int aw_loud = 128;                /* the volume the game last gave one of its sounds */
static int (*aw_volume)(void *, int);
__attribute__((visibility("default"))) int Mix_VolumeChunk(void *chunk, int volume)
{
    if (!aw_volume) *(void **)&aw_volume = dlsym(RTLD_NEXT, "Mix_VolumeChunk");
    if (volume >= 0) aw_loud = volume > 128 ? 128 : volume;
    return aw_volume ? aw_volume(chunk, volume) : 0;
}

static const char *const aw_sounds[] = { AAIW_SOUNDS };
static void aw_sound(int id)
{
    static void *kept[sizeof aw_sounds / sizeof aw_sounds[0]];
    static void *(*load)(void *, int), *(*file)(const char *, const char *);
    static int (*play)(int, void *, int, int);
    int loud = aw_loud;
    if (!play) {
        *(void **)&load = dlsym(RTLD_DEFAULT, "Mix_LoadWAV_RW");
        *(void **)&file = dlsym(RTLD_DEFAULT, "SDL_RWFromFile");
        *(void **)&play = dlsym(RTLD_DEFAULT, "Mix_PlayChannelTimed");
        if (!aw_volume) *(void **)&aw_volume = dlsym(RTLD_NEXT, "Mix_VolumeChunk");
    }
    if (!load || !file || !play || !aw_volume) return;
    if (!kept[id]) {
        void *f = file(aw_sounds[id], "rb");
        kept[id] = f ? load(f, 1) : 0;
    }
    if (!kept[id]) return;
    aw_volume(kept[id], loud);
    play(-1, kept[id], 0, -1);
}

/* ------------------------------------------------------------------ the rules' host -- */

static int aw_in_game, aw_live;          /* live: a ball in play */

static uint32_t prh_ms(void) { return aw_now; }
static int prh_player(void) { return aw_up(); }
static int prh_players(void) { return aw_players(); }
static int prh_ball(void) { return aw_live ? aw_game->ball : 0; }
static int prh_balls(void)
{
    char box[16] = {0};
    uint32_t n = aw_setting(box, AAIW_SET_BALLS);
    return n <= 10 ? (int)n : 0;
}
static uint64_t prh_score(void) { uint8_t *me = aw_me(); return me ? *(volatile uint64_t *)(void *)me : 0; }
/* The points go in as the game's own do, without its multiplier.  The game draws the score only where it adds points of
 * its own, so that is asked for none; it keeps what it added last, which is put back. */
static uint32_t ac_points(uint32_t p);
static void ac_mode_points(uint32_t p);
static void prh_award(uint32_t p)
{
    uint8_t *me = aw_me();
    int32_t *last;
    int32_t was;
    if (!me) return;
    p = ac_points(p);
    ac_mode_points(p);
    aw_add(me, p, 1);
    if (!(last = *(int32_t **)(void *)(me + 0x20))) return;
    was = *last;
    aw_score(0);
    *last = was;
}
static void prh_lamp(int id, int on, uint32_t rgb)
{
    if (id < 0 || id >= AAIW_LAMPS) return;
    aw_lamp[id].own = (int8_t)(on < 0 ? -1 : on ? 1 : 0);
    if (on > 0) aw_lamp[id].rgb = rgb;
}
static void prh_coil(int id, int ms)
{
    static const uint32_t coils[] = { AAIW_COILS };
    uint8_t *coil = id >= 0 && id < (int)(sizeof coils / sizeof coils[0]) ? *(uint8_t **)(void *)AW_AT(coils[id]) : 0;
    if (coil && ms > 0) aw_fire(coil, 1);                    /* one pulse, as long as the game's own */
}
static void prh_hold(int id, int on) { (void)id; (void)on; }          /* the port offers no coil to hold */
static void prh_sound(int id)
{
    if (id >= 0 && id < (int)(sizeof aw_sounds / sizeof aw_sounds[0])) aw_sound(id);
}
static int aw_saved;                     /* the own ball save of this ball has been changed, or a mode started one */
static int prh_ball_save(int s)                              /* the three calls the game itself makes */
{
    if (!aw_live || s <= 0) return 0;
    aw_saved = 1;
    aw_timer(AW_AT(AAIW_TIMERS), 0, s);
    aw_timer(AW_AT(AAIW_TIMERS), 1, s + 2);
    aw_save_on(AW_AT(AAIW_TROUGH), 1);
    return 1;
}
static int prh_busy(void) { return 0; }
static void prh_say(const char *l)
{
    char line[300];
    if (!strncmp(l, "[pad] ", 6)) l += 6;                    /* the core's own mark: one is enough */
    at_line(l);
    snprintf(line, sizeof line, "AAIW: %s", l);
    aw_log(line);
}

/* Quiet hours (PAD-2545): the card has no time zone and takes the time from the internet, so the zone comes with the
 * start line (TZ=, mkaaiwmodes.py run_sh). */
#define PR_HOST_QUIET
static int prh_clock(int *hh, int *mm)
{
    time_t now = time(0);
    struct tm t;
    if (!localtime_r(&now, &t)) return 0;
    *hh = t.tm_hour; *mm = t.tm_min;
    return t.tm_year + 1900;
}
static void prh_quiet_edge(int on) { (void)on; }             /* the board's writes and the sound read PQ.on themselves */

/* Co-op's awards (PAD-2496) and characters (PAD-2621) */
#define PR_HOST_CARDS
static void prh_mode_started(void);
static void prh_mode_won(void);
#define PR_HOST_LEVELS
static const struct pr_lrow *prh_levels(int i);
static int prh_coop(void);
static int prh_idle(void);
static int prh_cvd(void);
static int prh_quiet(void);
static void af_ended(int mode, int player, int won, uint32_t points);
#define PR_ENDED(i, player, won, points) af_ended(i, player, won, points)        /* PAD-2755: aaiw_feed.h */

#include "padrules.h"
#include "padquiet_sdl.h"

/* Lamp colors and color blind (PAD-2635).  The board's sender asks a lamp for the red, green and blue it shows now, one
 * after the other (AAIW_RED..BLUE, called from there alone), with the lamp's blinking, fading and light shows already in
 * them.  These three answer in their place: the same three bytes, recoloured.  What the game keeps is never written.  A
 * lamp a mode lights in its own colour stays as it is; the rules have put the color blind choice in that one already. */
static uint8_t aw_shown[3];              /* the sender's thread alone */
static int aw_red(const uint8_t *l)
{
    int n, how;
    uint32_t rgb;
    memcpy(&how, l + LAMP_HOW, sizeof how);
    memset(aw_shown, 0, sizeof aw_shown);
    if (!l[0x44] && !l[0x60] && how != 0xb) return 0;
    memcpy(aw_shown, l + 0x54, sizeof aw_shown);
    rgb = (uint32_t)aw_shown[0] << 16 | (uint32_t)aw_shown[1] << 8 | aw_shown[2];
    if (!rgb || !__atomic_load_n(&PR.d, __ATOMIC_ACQUIRE)) return aw_shown[0];
    for (n = 0; n < AAIW_LAMPS; n++)
        if (aw_lamp[n].real == l || ((const struct shared *)(const void *)AW_AT(AAIW_LAMP0))[n].p == l) break;
    if (n == AAIW_LAMPS) return aw_shown[0];
    if (aw_lamp[n].was > 0 && aw_lamp[n].rgb) {
        if (lc_on && !prh_cvd()) pr_lamp_kept(n, rgb);
        return aw_shown[0];
    }
    rgb = prh_cvd() ? pr_cvd(rgb, prh_cvd()) : lc_on ? pr_lamp_map(n, rgb) : rgb;
    aw_shown[0] = (uint8_t)(rgb >> 16); aw_shown[1] = (uint8_t)(rgb >> 8); aw_shown[2] = (uint8_t)rgb;
    return aw_shown[0];
}
static int aw_green(const uint8_t *l) { (void)l; return aw_shown[1]; }
static int aw_blue(const uint8_t *l) { (void)l; return aw_shown[2]; }

/* As the library starts, before the program's own first line, so nothing runs what is being changed: a jump over the
 * start of each of the three, which are 32 bytes apart and take no more than 29. */
static void aw_recolour(const struct pr_data *d)
{
    static const uint32_t from[3] = { AAIW_RED, AAIW_GREEN, AAIW_BLUE };
    int (*const to[3])(const uint8_t *) = { aw_red, aw_green, aw_blue };
    uintptr_t page = (uintptr_t)AW_AT(AAIW_RED) & ~(uintptr_t)4095;
    size_t len = (uintptr_t)AW_AT(AAIW_BLUE) + 32 - page;
    int n;
    if (!d->colour_blind && !d->lamp_colours) return;
    if (mprotect((void *)page, len, PROT_READ | PROT_WRITE)) { aw_log("AAIW: the lamps keep the game's colors"); return; }
    for (n = 0; n < 3; n++) {
        uint8_t jump[14] = {0xff, 0x25, 0, 0, 0, 0};         /* jmp to the address that follows */
        memcpy(jump + 6, &to[n], 8);
        memcpy(AW_AT(from[n]), jump, sizeof jump);
    }
    mprotect((void *)page, len, PROT_READ | PROT_EXEC);
}

static int aw_shared;                    /* the game being played is a co-op or teams game of two players or more */
#define PADCARDS_GAME aw_shared
#define PADCARDS_SAY PR_SAY
#include "../../../tools/jjp_emu/padcards.h"

#include "aaiw_pick.h"

static int prh_coop(void) { return PR.d->coop; }
static int prh_idle(void) { return PR.d->idle_pause; }
static int prh_cvd(void) { return PR.d->colour_blind; }
static int prh_quiet(void) { return PR.d->quiet; }

static uint8_t ac_fixed[PR_MAX_MODES];   /* 1 use_handicap = no: a character leaves its time and shots as written */

/* A mode's values for the player up: their handicap's row, or the mode as written, and then their character's. */
static const struct pr_lrow *prh_levels(int i)
{
    static struct pr_lrow own;
    const struct pr_mode *m = &PRD[i];
    const struct pr_lrow *row = m->levels ? &m->lv[prh_player() & 3] : 0;
    int up = prh_player() + 1, ability = cd_ability(up), n;
    if (ability != AB_TIME && ability != AB_SHOTS && ability != AB_MODE_SAVE) return row;
    if (row) own = *row;
    else { own.seconds = m->seconds; own.complete = m->complete; own.start_count = m->start_count; own.ball_save = m->ball_save; }
    if (!ac_fixed[i]) {
        n = cd_scale(own.seconds, up, 0);
        own.seconds = (uint16_t)(n > 65535 ? 65535 : n);
        own.complete = (uint16_t)cd_scale(own.complete, up, 1);
    }
    if (ability == AB_MODE_SAVE && own.ball_save < CR_SAVE) own.ball_save = CR_SAVE;
    return &own;
}

/* a mode's points for the player up; the core adds the written ones to its totals, so what a character adds goes in here */
static uint32_t ac_points(uint32_t p)
{
    uint32_t more = cd_ability(prh_player() + 1) == AB_POINTS ? p * (CR_POINTS - 1) : 0;
    PR.total += more;
    PR.co_total += more;
    return p + more;
}

static void ac_mode_points(uint32_t p) { cd_count(AW_MODE_POINTS, prh_player() + 1, p); }
static void prh_mode_started(void) { cd_count(AW_STARTED, prh_player() + 1, 1); }
static void prh_mode_won(void) { cd_count(AW_WON, prh_player() + 1, 1); }

static int aw_saves[4];                  /* seconds each player's handicap changes the game's own ball save by */
static long long aw_scores[5];           /* by player, 1 up, for the end of the game */
static int aw_most;                      /* its players */
static uint32_t aw_ball_at;

/* title.cfg's lines mkaaiwmodes.py writes after the modes' data; a library from before them reads only the data */
static void ac_lines(char *text)
{
    char *line, *rest = text;
    while ((line = strsep(&rest, "\n"))) {
        char *v = strchr(line, ' ');
        int s[4];
        if (!v) continue;
        *v++ = 0;
        if (!strcmp(line, "awards") || !strncmp(line, "character", 9)) cd_cfg(line, v);
        else if (!strcmp(line, "fixed"))
            for (; *v; v += *v == ' ') {
                long n = strtol(v, &v, 10);
                if (n >= 0 && n < PR_MAX_MODES) ac_fixed[n] = 1;
                if (*v && *v != ' ') break;
            }
        else if (!strcmp(line, "saves") &&
                 sscanf(v, "%d %d %d %d", s, s + 1, s + 2, s + 3) == 4)
            memcpy(aw_saves, s, sizeof s);
    }
}

/* The seconds left of one of the game's timers, rounded up; 0 when it has none.  They are a std::map<int, int> of
 * milliseconds behind a mutex, both at the front of the object aw_timer is given. */
static int ac_timer_left(int key)
{
    uint8_t *t = AW_AT(AAIW_TIMERS), *n;
    int ms = 0, deep = 0;
    pthread_mutex_lock((pthread_mutex_t *)(void *)t);
    for (n = *(uint8_t **)(void *)(t + 0x38); n && deep++ < 32; ) {
        int k = *(int32_t *)(void *)(n + 0x20);
        if (k == key) { ms = *(int32_t *)(void *)(n + 0x28); break; }
        n = *(uint8_t **)(void *)(n + (key < k ? 0x10 : 0x18));
    }
    pthread_mutex_unlock((pthread_mutex_t *)(void *)t);
    return ms > 0 ? (ms + 999) / 1000 : 0;
}

static void ac_game_start(void) { cd_new_game(); memset(&AP, 0, sizeof AP); memset(aw_scores, 0, sizeof aw_scores); }

static void ac_ball_over(void) { cd_count(AW_BALL, prh_player() + 1, (aw_now - aw_ball_at) / 1000); }

/* The game's own ball save: once a ball, when it runs; or, where the game gives none, started 2 s into the ball. */
static void ac_save_tick(void)
{
    int up = prh_player(), add = aw_saves[up & 3] + (cd_ability(up + 1) == AB_SAVE ? CR_SAVE : 0), own, want;
    if (!aw_live || aw_saved) return;
    own = *(volatile uint8_t *)AW_AT(AAIW_TROUGH + 0x18) ? ac_timer_left(0) : 0;
    if (!own && (int32_t)(aw_now - aw_ball_at) < 2000) return;
    aw_saved = 1;
    if (!add || (!own && add < 0)) return;
    want = own + add > 0 ? own + add : 0;
    aw_timer(AW_AT(AAIW_TIMERS), 0, want);
    aw_timer(AW_AT(AAIW_TIMERS), 1, want ? want + 2 : 0);
    aw_save_on(AW_AT(AAIW_TROUGH), want > 0);
    PR_SAY("[pad] ball save: player %d's is %d s, the game's own %d s and %+d", up + 1, want, own, add);
}

/* each tick of a game: who shares it, and the scores while the game still has them */
static void ac_game_tick(void)
{
    struct shared *at = aw_game->list.at;
    long have = at ? aw_game->list.end - at : 0;
    int n;
    aw_most = aw_players();
    aw_shared = aw_most >= 2 && prh_coop() != PR_COOP_OFF;
    for (n = 1; n <= aw_players() && n < have; n++)
        if (at[n].p && !((uintptr_t)at[n].p & 7)) aw_scores[n] = (long long)*(volatile uint64_t *)(void *)at[n].p;
}

/* ------------------------------------------------------------------ the modes' data -- */

/* what mkaaiwmodes.py puts at the end of this library */
struct aw_tail { uint64_t stock, lib_at, lib_len, data_at, data_len; char mark[8]; };

struct aw_blob { char mark[4]; uint32_t size_data, size_mode, size_page, page, relocs, at, len; uint32_t reloc[]; };
static const struct pr_data *aw_data;
static struct pr_page aw_page = {.start = {0, 0, 0, 0, 2}};  /* title.cfg's handicaps and difficulty (2 is Medium) */

static int aw_load_data(void)
{
    struct aw_tail t;
    struct aw_blob b;
    Dl_info me;
    uint8_t *m = 0, *d;
    uint64_t v;
    uint32_t i;
    off_t size;
    int ok = 0, fd = dladdr((void *)(uintptr_t)aw_load_data, &me) ? open(me.dli_fname, O_RDONLY | O_CLOEXEC) : -1;
    if (fd < 0) return 0;
    size = lseek(fd, 0, SEEK_END);
    if (size > (off_t)sizeof t && pread(fd, &t, sizeof t, size - (off_t)sizeof t) == (ssize_t)sizeof t &&
        !memcmp(t.mark, "PADRULES", 8) && t.data_len > sizeof b && t.data_len <= (uint64_t)size &&
        t.data_at <= (uint64_t)size - t.data_len && (m = malloc((size_t)t.data_len)) &&
        pread(fd, m, (size_t)t.data_len, (off_t)t.data_at) == (ssize_t)t.data_len) {
        memcpy(&b, m, sizeof b);
        ok = !memcmp(b.mark, "PRB2", 4) && b.size_data == sizeof(struct pr_data) &&
             b.size_mode == sizeof(struct pr_mode) && b.len >= sizeof(struct pr_data) && b.len <= t.data_len &&
             b.at <= t.data_len - b.len && b.at >= sizeof b && b.relocs <= (b.at - sizeof b) / 4;
    }
    close(fd);
    if (ok && t.data_len - b.at - b.len > 4 && !memcmp(m + b.at + b.len, "PRC1", 4)) {
        char *text = strndup((const char *)m + b.at + b.len + 4, (size_t)(t.data_len - b.at - b.len - 4));
        if (text) ac_lines(text);
        free(text);
    }
    d = ok ? malloc(b.len) : 0;
    if (d) {
        memcpy(d, m + b.at, b.len);
        if (b.size_page == sizeof aw_page && b.page <= b.len - sizeof aw_page) memcpy(&aw_page, d + b.page, sizeof aw_page);
        for (i = 0; ok && i < b.relocs; i++) {               /* "so far into the data": now addresses */
            uint32_t at;
            memcpy(&at, m + sizeof b + 4 * i, 4);
            ok = at <= b.len - 8;
            if (!ok) break;
            memcpy(&v, d + at, 8);
            ok = v < b.len;
            v += (uint64_t)(uintptr_t)d;
            memcpy(d + at, &v, 8);
        }
        if (ok) aw_data = (const struct pr_data *)(const void *)d;
        else free(d);
    }
    free(m);
    return aw_data != 0;
}

#include "aaiw_feed.h"

/* ------------------------------------------------------------------ the panel -- */

/* What the panel shows, handed from the rules' thread to the drawing one. */
static struct aw_panel { char title[80], line[64], hint[40]; int where; } aw_show;
static pthread_mutex_t aw_show_lock = PTHREAD_MUTEX_INITIALIZER;
#define AW_AFTER 2500                    /* ms a mode's total stays when it is over */
#define AW_NOTE 8000                     /* ms the word about the USB stick stays */

static void aw_points(char *out, size_t size, uint32_t n)
{
    if (n >= 1000000) snprintf(out, size, "%u,%03u,%03u", n / 1000000, n / 1000 % 1000, n % 1000);
    else if (n >= 1000) snprintf(out, size, "%u,%03u", n / 1000, n % 1000);
    else snprintf(out, size, "%u", n);
}

static void aw_screen(void)
{
    static struct aw_panel p;
    static uint32_t until, note, card;
    static int showing;
    const char *title;
    char points[24];
    uint32_t now_total;
    int secs, where = aw_in_game ? pr_panel(&title, &now_total, &secs) : 0;
    p.hint[0] = 0;
    if (aw_in_game && (AP.up || !where) &&
        ap_panel(p.title, sizeof p.title, p.line, sizeof p.line, p.hint, sizeof p.hint)) {
        p.where = PR_PANEL_BOTTOM;
        until = 0;
        where = 0;
    } else if (where) {
        snprintf(p.title, sizeof p.title, "%s", title);
        aw_points(points, sizeof points, now_total);
        if (secs >= 0) snprintf(p.line, sizeof p.line, "%s    %d s", points, secs);
        else snprintf(p.line, sizeof p.line, "%s", points);
        p.where = where;
        until = 0;
    } else if (showing) {
        aw_points(points, sizeof points, PR.total);       /* the last shot's points in it */
        snprintf(p.line, sizeof p.line, "TOTAL %s", points);
        until = (aw_now + AW_AFTER) | 1;
    } else if (!aw_in_game && until && (int32_t)(aw_now - until) < 0) {      /* the last mode's total, a moment more */
    } else if (card && !aw_in_game && (int32_t)(aw_now - card) < 0) {
    } else if (!aw_in_game && cd_next()) {
        snprintf(p.title, sizeof p.title, "%s", aw_q[aw_qi - 1].title);
        snprintf(p.line, sizeof p.line, "%s    %s", aw_q[aw_qi - 1].who, aw_q[aw_qi - 1].count);
        p.where = PR_PANEL_BOTTOM;
        until = 0;
        card = (aw_now + AW_MS) | 1;
    } else if (!aw_in_game && af_card(p.title, sizeof p.title, p.line, sizeof p.line)) {
        p.where = PR_PANEL_BOTTOM;
        until = 0;
        card = (aw_now + AW_MS) | 1;
    } else if (!aw_in_game && __atomic_exchange_n(&at_stick_told, 0, __ATOMIC_ACQ_REL)) {
        snprintf(p.title, sizeof p.title, "GAME RECORDINGS COPIED");
        snprintf(p.line, sizeof p.line, "You can take the USB stick out");
        p.where = PR_PANEL_BOTTOM;
        note = (aw_now + AW_NOTE) | 1;
    } else if (note && !aw_in_game && (int32_t)(aw_now - note) < 0) {
    } else if (p.where && (!aw_in_game || !until || (int32_t)(aw_now - until) >= 0))
        p.where = 0;
    showing = where != 0;
    pthread_mutex_lock(&aw_show_lock);
    aw_show = p;
    pthread_mutex_unlock(&aw_show_lock);
}

struct rect { int x, y, w, h; };
struct colour { uint8_t r, g, b, a; };
static struct {
    void *(*open_font)(const char *, int), *(*render)(void *, const char *, struct colour), *(*texture)(void *, void *);
    int (*size)(void *, int *, int *), (*query)(void *, uint32_t *, int *, int *, int *), (*started)(void);
    int (*copy)(void *, void *, const struct rect *, const struct rect *), (*fill)(void *, const struct rect *);
    int (*get_colour)(void *, uint8_t *, uint8_t *, uint8_t *, uint8_t *), (*get_blend)(void *, int *);
    int (*set_colour)(void *, uint8_t, uint8_t, uint8_t, uint8_t), (*set_blend)(void *, int);
    void *(*get_target)(void *);
    void (*drop_texture)(void *), (*drop_surface)(void *);
} sdl;

static int aw_sdl(void)
{
    static int state;                    /* 0 not looked, 1 all there, -1 not */
    static const struct { void *to; const char *name; } names[] = {
        {&sdl.open_font, "TTF_OpenFont"}, {&sdl.render, "TTF_RenderUTF8_Blended"},
        {&sdl.texture, "SDL_CreateTextureFromSurface"}, {&sdl.size, "SDL_GetRendererOutputSize"},
        {&sdl.query, "SDL_QueryTexture"}, {&sdl.started, "TTF_WasInit"}, {&sdl.copy, "SDL_RenderCopy"},
        {&sdl.fill, "SDL_RenderFillRect"}, {&sdl.get_colour, "SDL_GetRenderDrawColor"},
        {&sdl.get_blend, "SDL_GetRenderDrawBlendMode"}, {&sdl.set_colour, "SDL_SetRenderDrawColor"},
        {&sdl.set_blend, "SDL_SetRenderDrawBlendMode"}, {&sdl.get_target, "SDL_GetRenderTarget"},
        {&sdl.drop_texture, "SDL_DestroyTexture"}, {&sdl.drop_surface, "SDL_FreeSurface"}};
    unsigned k;
    if (state) return state > 0;
    state = 1;
    for (k = 0; k < sizeof names / sizeof names[0]; k++)
        if (!(*(void **)names[k].to = dlsym(RTLD_DEFAULT, names[k].name))) state = -1;
    return state > 0;
}

struct text { char was[80]; void *pic; int w, h; };
static void aw_text(void *r, void *font, struct text *t, const char *s, struct colour c)
{
    void *flat;
    if (t->pic && !strcmp(t->was, s)) return;
    if (t->pic) sdl.drop_texture(t->pic);
    t->pic = 0;
    t->w = t->h = 0;
    snprintf(t->was, sizeof t->was, "%s", s);
    if (!*s || !(flat = sdl.render(font, s, c))) return;
    t->pic = sdl.texture(r, flat);
    sdl.drop_surface(flat);
    if (t->pic) sdl.query(t->pic, 0, 0, &t->w, &t->h);
}

/* The game's window is 1366 x 768 and its picture the top 512 lines of it: all the machine's wide screen shows. */
#define AW_SEEN(h) ((h) * 512 / 768)

static void aw_draw(void *r)
{
    static void *big, *small, *ours;
    static struct text title, line, hint;
    static const struct colour gold = {255, 214, 92, 255}, white = {255, 255, 255, 255},
                               grey = {176, 182, 196, 255};
    struct aw_panel p;
    struct rect box, at;
    uint8_t c[4];
    int w = 0, h = 0, blend = 0, wide;
    float fit;
    if (ours && ours != r) return;
    if (sdl.size(r, &w, &h) || w < 1000 || sdl.get_target(r)) return;     /* the round apron screen is 480 wide */
    pthread_mutex_lock(&aw_show_lock);
    p = aw_show;
    pthread_mutex_unlock(&aw_show_lock);
    if (!p.where) return;
    if (!big) {
        if (!sdl.started()) return;
        big = sdl.open_font(AAIW_FONT, h * 9 / 100);
        small = sdl.open_font(AAIW_FONT, h * 6 / 100);
        if (!big || !small) { sdl.open_font = 0; ours = (void *)1; return; }
        ours = r;
    }
    aw_text(r, big, &title, p.title, gold);
    aw_text(r, small, &line, p.line, white);
    aw_text(r, small, &hint, p.hint, grey);
    wide = title.w > line.w ? title.w : line.w;
    if (hint.w > wide) wide = hint.w;
    fit = wide > w * 8 / 10 ? (float)(w * 8 / 10) / (float)wide : 1.0f;
    box.w = (int)((float)wide * fit) + w / 20;
    box.h = (int)((float)(title.h + line.h + hint.h) * fit) + h / 25;
    box.x = (w - box.w) / 2;
    box.y = p.where == PR_PANEL_TOP ? h / 20 : p.where == PR_PANEL_BOTTOM ? AW_SEEN(h) - h / 20 - box.h : (h - box.h) / 2;
    sdl.get_colour(r, &c[0], &c[1], &c[2], &c[3]);
    sdl.get_blend(r, &blend);
    sdl.set_blend(r, 1);
    sdl.set_colour(r, 0, 0, 0, 190);
    sdl.fill(r, &box);
    at = (struct rect){(w - (int)((float)title.w * fit)) / 2, box.y + h / 50, (int)((float)title.w * fit), (int)((float)title.h * fit)};
    if (title.pic) sdl.copy(r, title.pic, 0, &at);
    at.y += at.h;
    at.w = (int)((float)line.w * fit);
    at.h = (int)((float)line.h * fit);
    at.x = (w - at.w) / 2;
    if (line.pic) sdl.copy(r, line.pic, 0, &at);
    at.y += at.h;
    at.w = (int)((float)hint.w * fit);
    at.h = (int)((float)hint.h * fit);
    at.x = (w - at.w) / 2;
    if (hint.pic) sdl.copy(r, hint.pic, 0, &at);
    sdl.set_blend(r, blend);
    sdl.set_colour(r, c[0], c[1], c[2], c[3]);
}

#include "aaiw_captions.h"

__attribute__((visibility("default"))) void SDL_RenderPresent(void *r)
{
    static void (*next)(void *);
    if (!next) *(void **)&next = dlsym(RTLD_NEXT, "SDL_RenderPresent");
    if (__atomic_load_n(&aw_ready, __ATOMIC_ACQUIRE) && aw_sdl()) aw_draw(r);
    if (ac_n && aw_sdl()) ac_draw(r);
    if (next) next(r);
}

/* ------------------------------------------------------------------ quiet hours -- */

__attribute__((visibility("default"))) int Mix_OpenAudio(int freq, uint16_t format, int channels, int chunk)
{
    static int (*next)(int, uint16_t, int, int);
    int r;
    if (!next) *(void **)&next = dlsym(RTLD_NEXT, "Mix_OpenAudio");
    r = next ? next(freq, format, channels, chunk) : -1;
    if (!r) pq_mix_opened();
    return r;
}

/* The coil's number on the board, by its place in the program; -1 before the program has made it. */
static int aw_driver(int which)
{
    static const uint32_t at[2] = { AAIW_QUIET_COILS };
    const uint8_t *coil = *(uint8_t *const volatile *)(void *)AW_AT(at[which]);
    return coil ? *(const int32_t *)(const void *)(coil + 0x20) : -1;
}

/* Everything the game tells the board comes through here, as 32-bit words, high byte first.  A write starts with a
 * header: bit 31, how many words follow (bits 20-30), the part of the board (16-19), the first address (0-15).  Driver n
 * is two words of part 3 at 0x400 + 2n, and bit 9 of the first switches it on: in quiet hours the knocker's and the
 * shaker's is taken out, whichever part of the game asked for it. */
__attribute__((visibility("default"))) int ftdi_write_data(void *ctx, const unsigned char *buf, int size)
{
    static int (*next)(void *, const unsigned char *, int);
    static uint32_t left, part, addr;    /* the game holds a lock of its own around its writes */
    unsigned char *mine = 0;
    int i, r;
    if (!next) *(void **)&next = dlsym(RTLD_NEXT, "ftdi_write_data");
    if (!next) return -1;
    if (__atomic_load_n(&aw_ready, __ATOMIC_ACQUIRE)) aw_kicks(buf, size);      /* the recorder, PAD-2543 */
    for (i = 0; i + 4 <= size; i += 4) {
        uint32_t w = (uint32_t)buf[i] << 24 | (uint32_t)buf[i + 1] << 16 | (uint32_t)buf[i + 2] << 8 | buf[i + 3];
        if (!left) {
            if (w >> 31 && w != 0x801F1122u) {               /* not the pattern that wakes the board */
                left = w >> 20 & 0x7ff; part = w >> 16 & 15; addr = w & 0xffff;
            }
            continue;
        }
        if (PQ.on && part == 3 && addr >= 0x400 && !(addr & 1) && w & 0x200) {
            int n = (int)(addr - 0x400) / 2, k;
            for (k = 0; k < 2; k++) {
                if (n != aw_driver(k) || !pq_hold(k)) continue;
                if (!mine && (mine = malloc((size_t)size))) memcpy(mine, buf, (size_t)size);
                if (mine) mine[i + 2] &= 0xfd;
            }
        }
#ifdef AW_TRACE
        if (part == 3 && addr >= 0x400 && !(addr & 1) && w & 0x200) {
            char line[80];
            snprintf(line, sizeof line, "driver %d on%s", (int)(addr - 0x400) / 2, mine && !(mine[i + 2] & 2) ? " HELD" : "");
            aw_log(line);
        }
#endif
        left--; addr++;
    }
    r = next(ctx, mine ? mine : buf, size);
    free(mine);
    return r;
}

/* ------------------------------------------------------------------ one tick -- */

static uint8_t aw_sw_was[AW_NSW];
#define aw_switches ((volatile struct vec *)AW_AT(AAIW_SWITCHES))

/* A switch: +0 its number, +8 its name, +0x28 how it reads at rest, +0x38 how it reads now. */
static int aw_nsw(void)
{
    long n = aw_switches->end - aw_switches->at;
    return n < 0 ? 0 : n > AW_NSW ? AW_NSW : (int)n;
}
static int aw_closed(int n)
{
    const uint8_t *sw = aw_switches->at[n].p;
    return sw && *(const volatile uint32_t *)(const void *)(sw + 0x38) != *(const volatile uint32_t *)(const void *)(sw + 0x28);
}
static void aw_seed(void) { int n; for (n = 0; n < aw_nsw(); n++) aw_sw_was[n] = (uint8_t)aw_closed(n); }

/* The input trace has the switches as the P-ROC reads them (0 closed), by its own numbers.  A row the game does not use
 * says number 0. */
static void aw_trace_switches(void)
{
    int n;
    for (n = 0; n < aw_nsw(); n++) {
        const uint8_t *sw = aw_switches->at[n].p;
        if (sw && *(const volatile int32_t *)(const void *)sw == n)
            at_switch(n, *(const volatile int32_t *)(const void *)(sw + 0x38) == 0);
    }
}

static void aw_trace(int st)
{
    struct at_now g;
    int n;
    memset(&g, 0, sizeof g);
    g.in_game = AW_IN_GAME(st);
    g.plunge = st == AW_ST_PLUNGE;
    g.in_play = st == AW_ST_INGAME || st == AW_ST_WIZARD;
    g.closing = st == AW_ST_BONUS || st == AW_ST_TILT;
    g.up = aw_up() + 1;
    g.ball = aw_game->ball;
    if (g.in_game) {
        struct shared *at = aw_game->list.at;
        long have = at ? aw_game->list.end - at : 0;
        for (n = 1; n <= 4 && n < have; n++)
            if (at[n].p && !((uintptr_t)at[n].p & 7)) g.score[n - 1] = *(volatile uint64_t *)(void *)at[n].p;
    }
    at_tick(&g, aw_real);
}

static void aw_ball_over(void) { if (aw_live) { pr_ball_end(); ac_ball_over(); aw_live = 0; } }

#ifdef AW_TRACE
static void aw_dump(void)
{
    char line[160];
    int n;
    for (n = 0; n < aw_nsw(); n++) {
        const uint8_t *sw = aw_switches->at[n].p;
        snprintf(line, sizeof line, "Switches %d id %d name %.60s w", n, sw ? *(const int *)(const void *)sw : -1,
                 sw ? *(const char *const *)(const void *)(sw + 8) : "-");
        aw_log(line);
        if (!sw) continue;
        snprintf(line, sizeof line, "Reads %d id %d rest %d now %d", n, *(const int *)(const void *)sw,
                 *(const int *)(const void *)(sw + 0x28), *(const int *)(const void *)(sw + 0x38));
        aw_log(line);
    }
    for (n = 0; n < AAIW_LAMPS; n++) {
        const uint8_t *l = ((const struct shared *)(const void *)AW_AT(AAIW_LAMP0))[n].p;
        snprintf(line, sizeof line, "Lamps %d id %d name %.60s w", n, n, *(const char *const *)(const void *)(l + 0x10));
        aw_log(line);
    }
}
#endif

static void aw_tick(void)
{
    static uint32_t last;
    static int begun, ball_was, up_was;
    uint32_t t = aw_mono(), gap = t - last;
    int n, st = aw_state(), in_play = st == AW_ST_INGAME || st == AW_ST_WIZARD;

    if (!begun) {
        begun = 1; gap = 0;
        for (n = 0; n < AW_NLAMP; n++) aw_lamp[n].own = aw_lamp[n].was = -1;
        aw_seed();
        pr_init(aw_data);
        af_arm();
        cd_ready(aw_data->coop);
        PR_SAY("%d custom modes ready in the game program (Dutch Pinball)", aw_data->count);
#ifdef AW_TRACE
        aw_dump();
        PR_SAY("quiet hours %d: knocker driver %d, shaker driver %d", aw_data->quiet, aw_driver(0), aw_driver(1));
#endif
    }
    last = t;
    if (gap > AW_GAP) { aw_seed(); gap = 1; }
    aw_now += gap;
    aw_trace(st);
#ifdef AW_TRACE
    {
        static int was[6] = {-1};
        int is[6] = {st, aw_game->up, aw_game->count, aw_game->ball, *(volatile int32_t *)AW_AT(AAIW_TROUGH + 0x1c),
                     *(volatile uint8_t *)AW_AT(AAIW_TROUGH + 0x18)};
        if (memcmp(is, was, sizeof is))
            PR_SAY("t %u state %d up %d count %d ball %d of %d out %d save %d score %llu", aw_now, is[0], is[1], is[2], is[3],
                   prh_balls(), is[4], is[5], (unsigned long long)prh_score());
        memcpy(was, is, sizeof is);
    }
#endif
    if (AW_IN_GAME(st) && !aw_in_game) {
        aw_in_game = 1; aw_live = 0;
        pr_game_start();
        ac_game_start();
    } else if (!AW_IN_GAME(st) && aw_in_game) {
        aw_ball_over();
        aw_in_game = 0;
        pr_game_end();
        af_over();
        if (aw_shared) cd_game_end(aw_most, aw_scores);
    }
    if (aw_in_game) {
        ac_game_tick();
        ap_tick(aw_now, st == AW_ST_PLUNGE, in_play, aw_up() + 1, aw_closed(AAIW_LEFT), aw_closed(AAIW_RIGHT));
        if (st == AW_ST_TILT && aw_live) { pr_tilt(); ac_ball_over(); aw_live = 0; }
        if (!in_play || (aw_live && (aw_game->ball != ball_was || aw_up() != up_was))) aw_ball_over();
        if (in_play && !aw_live) {
            aw_live = 1; ball_was = aw_game->ball; up_was = aw_up();
            aw_saved = 0; aw_ball_at = aw_now;
            pr_ball_start();
        }
        af_tick(st, in_play, st == AW_ST_PLUNGE);
    }
    for (n = 0; n < aw_nsw(); n++) {
        int c = aw_closed(n);
#ifdef AW_TRACE
        if (c != aw_sw_was[n]) PR_SAY("t %u switch %d %s", aw_now, n, c ? "closed" : "open");
#endif
        if (c && !aw_sw_was[n] && aw_live) pr_switch(n);
        aw_sw_was[n] = (uint8_t)c;
    }
    pr_tick();
    if (aw_in_game) ac_save_tick();
    pq_tick();
    aw_screen();
    aw_lamps();
}

/* The program fills its tables of parts as it starts: all there, and still the same a second later. */
static int aw_up_and_running(void)
{
    const struct shared *lamp = (const struct shared *)(const void *)AW_AT(AAIW_LAMP0);
    int n;
    if (aw_nsw() < AAIW_NSW || !aw_state() || !aw_game->list.at) return 0;
    for (n = 0; n < AAIW_NSW; n++) if (n && !aw_switches->at[n].p) return 0;
    for (n = 0; n < AAIW_LAMPS; n++) if (!lamp[n].p) return 0;
    return 1;
}

static void *aw_run(void *unused)
{
    static const struct timespec step = {0, 1000000}, second = {1, 0};
    uint32_t ticked = 0;
    (void)unused;
    do {
        while (!aw_up_and_running()) nanosleep(&second, 0);
        nanosleep(&second, 0);
    } while (!aw_up_and_running());
    __atomic_store_n(&aw_ready, 1, __ATOMIC_RELEASE);
    for (;;) {                                               /* the trace's switches each ms, the rules each AW_STEP */
        aw_trace_switches();
        if (aw_mono() - ticked >= AW_STEP) { ticked = aw_mono(); aw_tick(); }
        nanosleep(&step, 0);
    }
    return 0;
}

/* ------------------------------------------------------------------ the start -- */

/* The captions' words, at the end of this library. */
static void ac_load(void)
{
    struct aw_tail t;
    Dl_info me;
    off_t size;
    int fd = dladdr((void *)(uintptr_t)ac_load, &me) ? open(me.dli_fname, O_RDONLY | O_CLOEXEC) : -1;
    if (fd < 0) return;
    size = lseek(fd, 0, SEEK_END);
    if (size > (off_t)sizeof t && pread(fd, &t, sizeof t, size - (off_t)sizeof t) == (ssize_t)sizeof t &&
        !memcmp(t.mark, "PADRULES", 8)) ac_read(fd, (uint64_t)size - sizeof t);
    close(fd);
}

/* The program is the first object listed: its load address, and the sum of its code. */
static int aw_program(struct dl_phdr_info *info, size_t size, void *sum)
{
    uint64_t h = 0xcbf29ce484222325ull;
    int i;
    (void)size;
    aw_base = (uint8_t *)(uintptr_t)info->dlpi_addr;
    for (i = 0; i < info->dlpi_phnum; i++) {
        const uint8_t *p = aw_base + info->dlpi_phdr[i].p_vaddr;
        uint64_t n = info->dlpi_phdr[i].p_filesz;
        if (info->dlpi_phdr[i].p_type != PT_LOAD || !(info->dlpi_phdr[i].p_flags & PF_X)) continue;
        while (n--) h = (h ^ *p++) * 0x100000001b3ull;
    }
    *(uint64_t *)sum = h;
    return 1;
}

__attribute__((constructor)) static void aw_init(void)
{
    char name[64] = "";
    pthread_t thread;
    uint64_t sum = 0;
    int fd = open("/proc/self/comm", O_RDONLY | O_CLOEXEC);
    if (fd >= 0) {
        if (read(fd, name, sizeof name - 1) < 0) name[0] = 0;
        close(fd);
    }
    if (strcmp(name, "pinterface\n")) return;                /* a program the game starts, or the shell */
    unsetenv("LD_PRELOAD");                                  /* not for the programs it starts */
    ac_load();
    dl_iterate_phdr(aw_program, &sum);
    if (sum != AAIW_SUM) {
        aw_log("AAIW: this program is not the version the modes were built for: they stay off");
        return;
    }
    af_load();                                               /* before the game loads its sounds */
    if (!aw_load_data()) { aw_log("AAIW: the modes in this library could not be read: they stay off"); return; }
    *(void **)&aw_add = AW_AT(AAIW_ADD);
    *(void **)&aw_score = AW_AT(AAIW_SCORE);
    *(void **)&aw_timer = AW_AT(AAIW_TIMER);
    *(void **)&aw_save_on = AW_AT(AAIW_SAVE_ON);
    *(void **)&aw_fire = AW_AT(AAIW_FIRE);
    *(void **)&aw_colour = AW_AT(AAIW_COLOUR);
    *(void **)&aw_mode = AW_AT(AAIW_MODE);
    *(void **)&aw_setting = AW_AT(AAIW_SETTING);
    aw_recolour(aw_data);
    at_init(AW_LOGS, "aaiw " AAIW_VERSION, "/opt/eeprom", AW_LOG);
    if (pthread_create(&thread, 0, aw_run, 0)) { aw_log("AAIW: the modes could not be started"); return; }
    pthread_detach(thread);
}
