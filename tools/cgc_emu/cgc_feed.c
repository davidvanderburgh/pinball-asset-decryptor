/* cgc_feed.c - PAD-2383: the score feed on a Chicago Gaming remake (Medieval Madness, Attack from Mars, Monster Bash,
 * Cactus Canyon 1.13 and Pulp Fiction 1.0.2), a library of its own the game's start script preloads.
 *
 * The same contract as every other maker's (tools/jjp_emu/jjp_feed.c, PAD-2101): each game's final scores, and with
 * `live` each thing that happens while it is played, posted to the owner's own server.  The JSON, the send queue and
 * the thread that posts are jjp_feed.c's own, included here; what differs is how the game is seen.
 *
 * Nothing in the game is hooked and nothing of it is written: a thread of this library's looks at the game's memory
 * every POLL_MS.  So it works beside a video mode's library or the player rules' (both of which hook the game's loop).
 * The players' names (cgc_names.h, PAD-2467) go on the frame and into the sound on their way out of the program.
 *
 *   MM, AFM, MB   the 6809's RAM (the program's symbol CPU1Memory): players, player up, ball, the BCD scores
 *   CC 1.13       the program's own state `sys`, nvram_read(0x44) and NVP_get_scores()
 *   PF 1.0.2      fixed addresses in its one program (it has no symbols), used only when two of its functions are
 *                 byte for byte the ones the addresses were read from
 *
 * A program that is none of these is left alone, and the preload line also reaches the script's own nice and sleep:
 * there the library does nothing at all.
 *
 * Settings: pad_mods/scorefeed.cfg in the game's folder (plugins/cgc/score_feed.py writes it).  What it did:
 * /run/pad-feed.log on the machine, or $PAD_FEED_LOG.  Built once by build_feed.py; the app ships cgc_feed.so.
 *
 * Pedretti's Tales of the Arabian Nights (PAD-2736) is Cactus Canyon's engine built for a 64-bit Raspberry Pi.  There
 * this file is part of the modes' library (tools/pedretti_emu/modes/build_totan.py, -DPED_FEED): the settings come from
 * the end of the game program, and padrules_z5.c starts it and hands it the frames and the sound.  What it did:
 * /tmp/pad_vm/feed.log. */
#define _GNU_SOURCE
#include <ctype.h>
#include <dlfcn.h>
#include <elf.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <sys/stat.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define POLL_MS     20
#define LOG_CAP     65536       /* /run is memory: the log starts over past this */
#ifdef PED_FEED
#define FEED_LOG    "/tmp/pad_vm/feed.log"
#else
#define FEED_LOG    "/run/pad-feed.log"
#endif

/* ---- what jjp_feed.c needs from its host ---------------------------------------------------------------------- */
static long now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static pthread_mutex_t log_mu = PTHREAD_MUTEX_INITIALIZER;
static FILE *log_f;

static void lg(const char *fmt, ...)
{
    va_list ap;
    long t = now_ms();
    pthread_mutex_lock(&log_mu);
    if (!log_f) {
        const char *p = getenv("PAD_FEED_LOG");
#ifdef PED_FEED
        mkdir("/tmp/pad_vm", 0755);     /* the modes make it too, but later */
#endif
        log_f = fopen(p && *p ? p : FEED_LOG, "we");
        if (!log_f) log_f = stderr;
    }
    if (log_f != stderr && ftell(log_f) > LOG_CAP) { rewind(log_f); if (ftruncate(fileno(log_f), 0)) { } }
    fprintf(log_f, "[%ld.%03ld] ", t / 1000, t % 1000);
    va_start(ap, fmt);
    vfprintf(log_f, fmt, ap);
    va_end(ap);
    fputc('\n', log_f);
    fflush(log_f);
    pthread_mutex_unlock(&log_mu);
}

/* the calls feed_install makes on a JJP game; feed_arm below is this library's install */
static int hook_add(const char *hook, void *fn, const char *name) { (void)hook; (void)fn; (void)name; return 0; }
static int feed_hook_ready(const char *hook) { (void)hook; return 1; }
static void *sym(const char *name) { (void)name; return NULL; }
static void feed_game_type(char *type, size_t tcap, char *chal, size_t ccap)
{
    snprintf(type, tcap, "standard");
    if (ccap) *chal = 0;
}
#ifdef PED_FEED                 /* jjp_feed.c opens its settings by name: here they are in memory */
static const char *ped_text;
static size_t ped_len;
static FILE *ped_open(const char *path, const char *mode)
{
    const char *at = strrchr(path, '/');
    if (!at || strcmp(at, "/scorefeed.cfg")) return fopen(path, mode);
    return fmemopen((void *)(uintptr_t)ped_text, ped_len, mode);
}
#define fopen ped_open
#endif
#include "../jjp_emu/jjp_feed.c"
#undef fopen
#include "cgc_names.h"

#ifndef PED_FEED                /* parity: pp exports its names, so none of its file is read */
/* ---- the program ---------------------------------------------------------------------------------------------- */
static uint8_t *exe;
static size_t exe_size;

static int exe_map(void)
{
    int fd = open("/proc/self/exe", O_RDONLY | O_CLOEXEC);
    off_t n;
    if (fd < 0) return 0;
    n = lseek(fd, 0, SEEK_END);
    if (n > (off_t)sizeof(Elf32_Ehdr)) {
        exe = mmap(NULL, (size_t)n, PROT_READ, MAP_PRIVATE, fd, 0);
        exe_size = (size_t)n;
        if (exe == MAP_FAILED) exe = NULL;
    }
    close(fd);
    return exe && !memcmp(exe, ELFMAG, SELFMAG) && exe[EI_CLASS] == ELFCLASS32;
}

/* a symbol of the program (none is position independent: the value is the address) */
static uint32_t exe_sym(const char *want)
{
    const Elf32_Ehdr *eh = (const Elf32_Ehdr *)exe;
    const Elf32_Shdr *sh = (const Elf32_Shdr *)(exe + eh->e_shoff);
    if (!eh->e_shoff || eh->e_shoff + (size_t)eh->e_shnum * sizeof *sh > exe_size) return 0;
    for (int i = 0; i < eh->e_shnum; i++) {
        if (sh[i].sh_type != SHT_SYMTAB || sh[i].sh_link >= eh->e_shnum
            || (size_t)sh[i].sh_offset + sh[i].sh_size > exe_size) continue;
        const Elf32_Sym *s = (const Elf32_Sym *)(exe + sh[i].sh_offset);
        const Elf32_Shdr *st = &sh[sh[i].sh_link];
        if ((size_t)st->sh_offset + st->sh_size > exe_size) continue;
        const char *str = (const char *)(exe + st->sh_offset);
        for (unsigned k = 0; k < sh[i].sh_size / sizeof *s; k++)
            if (s[k].st_value && s[k].st_name < st->sh_size && !strcmp(str + s[k].st_name, want)) return s[k].st_value;
    }
    return 0;
}

/* 1 when the program's file holds these bytes at that address */
static int exe_bytes(uint32_t addr, const uint8_t *want, size_t n)
{
    const Elf32_Ehdr *eh = (const Elf32_Ehdr *)exe;
    const Elf32_Phdr *ph = (const Elf32_Phdr *)(exe + eh->e_phoff);
    if (eh->e_phoff + (size_t)eh->e_phnum * sizeof *ph > exe_size) return 0;
    for (int i = 0; i < eh->e_phnum; i++)
        if (ph[i].p_type == PT_LOAD && addr >= ph[i].p_vaddr && addr + n <= ph[i].p_vaddr + ph[i].p_filesz
            && (size_t)ph[i].p_offset + ph[i].p_filesz <= exe_size)
            return !memcmp(exe + ph[i].p_offset + (addr - ph[i].p_vaddr), want, n);
    return 0;
}

#endif

/* ---- the three readers ---------------------------------------------------------------------------------------- */
struct seen {
    int in_game, players, up, ball;     /* up and ball from 1; 0: not known */
    int idle;                           /* the game itself says no game is on */
    int balls;                          /* the balls a game has; 0: not known */
    long long score[FEED_PLAYERS + 1];
};

static void (*game_read)(struct seen *);

/* PAD-2529, room lights: what a title says beside its scores.  A count that is not known is -1. */
struct room { int balls; long tilts, jackpots; };
static void (*room_read)(struct room *);

#ifndef PED_FEED                /* parity: the remakes that are still the Williams ROM */
/* MM, AFM, MB: the Williams ROM's own RAM.  The players, the player and ball up and the scores all stay as they were
 * once a game is over; `over` is the ROM's own flag for that (1 in attract, 0 in a game).  The same addresses are in the
 * public PinMAME memory maps of these ROMs. */
static const struct wpc { const char *rom, *name, *data; uint16_t score, players, up, ball, over, balls; uint8_t bytes, stride;
                          uint16_t trough, jackpots[6]; } WPC[] = {
    { "mm_10.rom",   "Medieval Madness", "appdata", 0x16A0, 0x170D, 0x03B2, 0x03B3, 0x87, 0x1B8C, 5, 6, 0x08FE,
      { 0x1A2D, 0x1A33, 0x1AF9, 0x1AFF, 0x1B05 } },
    { "mars1_1.rom", "Attack from Mars", "afmdata", 0x16A0, 0x1711, 0x03B5, 0x03B6, 0x87, 0x1B7A, 6, 7, 0x0825,
      { 0x1A45, 0x1A4B, 0x1AAB } },
    { "mb_106b.bin", "Monster Bash",     "mbdata",  0x16A0, 0x1715, 0x03B2, 0x03B3, 0x8D, 0x1B20, 5, 6, 0x085A },     /* no audit of its jackpots */
};
static const struct wpc *wpc;
static const volatile uint8_t *ram;

#define WPC_TILTS   0x18CB          /* the TILTS audit, at one address in the three */
#define WPC_BALLS   4               /* in each of the three */

/* an audit: a 3-byte count, a 2-byte one that is added to it now and then, and a check byte; -1 while it is written */
static long wpc_audit(unsigned a)
{
    uint8_t b[6];
    unsigned sum = 0;
    for (int i = 0; i < 6; i++) b[i] = ram[a + (unsigned)i];
    for (int i = 0; i < 6; i++) sum += b[i];
    if ((sum & 0xff) != 0xff) return -1;
    return ((long)b[0] << 16 | b[1] << 8 | b[2]) + (b[3] << 8 | b[4]);
}

static void wpc_room(struct room *r)
{
    int n = wpc->trough ? ram[wpc->trough] : 0;
    r->balls = wpc->trough && n <= WPC_BALLS ? WPC_BALLS - n : -1;
    r->tilts = wpc_audit(WPC_TILTS);
    r->jackpots = wpc->jackpots[0] ? 0 : -1;
    for (int i = 0; i < 6 && wpc->jackpots[i]; i++) {
        long v = wpc_audit(wpc->jackpots[i]);
        if (v < 0) { r->jackpots = -1; break; }
        r->jackpots += v;
    }
}

static void wpc_read(struct seen *g)
{
    int n = ram[wpc->players];
    g->players = n >= 1 && n <= 4 ? n : 0;
    g->up = ram[wpc->up];
    g->ball = ram[wpc->ball];
    g->idle = ram[wpc->over] == 1;
    g->in_game = ram[wpc->over] == 0 && g->players > 0;
    n = ram[wpc->balls];
    g->balls = n >= 1 && n <= 10 ? n : 0;
    for (int p = 1; p <= FEED_PLAYERS; p++) {
        const volatile uint8_t *s = ram + wpc->score + (p - 1) * wpc->stride;
        long long v = 0;
        for (int i = 0; i < wpc->bytes; i++) {
            int hi = s[i] >> 4, lo = s[i] & 15;
            v = v * 100 + (hi > 9 ? 0 : hi) * 10 + (lo > 9 ? 0 : lo);
        }
        g->score[p] = p <= g->players ? v : 0;
    }
}

#endif

/* CC 1.13: CGC's own engine; and Arabian Nights, the same one, whose state has more before these */
#ifdef PED_FEED
#define CC_TILT 0x16c
#else
#define CC_TILT 0x11c
#endif
static const volatile uint8_t *cc_sys;
static uint32_t (*cc_nvram)(int, int);
static void *(*cc_scores)(void);

static void cc_read(struct seen *g)
{
    int n = (int)(cc_nvram(0x44, 1) & 0xff);
    const volatile uint8_t *s = cc_scores();
    g->players = n >= 1 && n <= 4 ? n : 0;
    g->in_game = g->players > 0 && !cc_sys[CC_TILT + 1];
    g->idle = !g->in_game;
    g->up = cc_sys[CC_TILT + 3];
    g->ball = cc_sys[CC_TILT + 4];
    for (int p = 1; p <= FEED_PLAYERS; p++)
        g->score[p] = s && p <= g->players ? *(const volatile int64_t *)(s + (p - 1) * 16) : 0;
}

#ifndef PED_FEED                /* parity: PAD-2529, what Arabian Nights says of its balls and jackpots is not known */
/* the audits that count a jackpot: gold mine, bionic, marshal, marshal super, drunken, showdown, high noon boss */
static const int CC_JACKPOTS[] = { 40, 78, 89, 91, 93, 96, 117 };
static uint32_t (*cc_audit)(int);

static void cc_room(struct room *r)
{
    int n = cc_sys[0x18c] - cc_sys[0x195];          /* the balls not locked, less the ones in the trough */
    r->balls = n >= 0 && n <= 8 ? n : -1;
    r->tilts = cc_sys[CC_TILT] != 0;                /* this ball tilted */
    r->jackpots = cc_audit ? 0 : -1;
    for (unsigned i = 0; cc_audit && i < sizeof CC_JACKPOTS / sizeof CC_JACKPOTS[0]; i++)
        r->jackpots += (long)(cc_audit(CC_JACKPOTS[i]) & 0xffffff);
}

/* PF 1.0.2: the game's state word, and its game data for the player up */
#define PF_STATE    0x4503b4u       /* 1 attract, 2 a game */
#define PF_DATA     0x4503b8u       /* -> the game data: +0 ball, +4 player up, +8 players, +0x484 the score */
#define PF_BANK     0x17f8u         /* the other players' game data, kept one after another behind the state word */
static const uint8_t PF_GET_SCORE[24] = {0x38, 0xb5, 0x05, 0x46, 0x0e, 0x48, 0x48, 0xf0, 0x13, 0xff, 0x0e, 0x4c,
                                         0x63, 0x68, 0x83, 0x42, 0x03, 0xd0, 0x0d, 0x48, 0x43, 0xf0, 0xc6, 0xf9};
static const uint8_t PF_GET_DATA[24]  = {0x10, 0xb5, 0x06, 0x48, 0x47, 0xf0, 0xf8, 0xfa, 0x05, 0x4c, 0x63, 0x68,
                                         0x83, 0x42, 0x03, 0xd0, 0x04, 0x48, 0x41, 0xf0, 0xab, 0xfd, 0x63, 0x68};

static void pf_read(struct seen *g)
{
    const volatile int32_t *d = *(const volatile int32_t *volatile *)(uintptr_t)PF_DATA;
    memset(g, 0, sizeof *g);
    g->idle = *(const volatile int32_t *)(uintptr_t)PF_STATE != 2;
    if (g->idle || !d) return;
    g->players = d[2] >= 1 && d[2] <= 4 ? d[2] : 0;
    g->in_game = g->players > 0;
    g->up = d[1] + 1;
    g->ball = d[0] + 1;
    for (int p = 0; p < g->players; p++)
        g->score[p + 1] = (uint32_t)(p == d[1] ? d[0x484 / 4]
                                     : *(const volatile int32_t *)(uintptr_t)(PF_STATE + PF_BANK * (unsigned)p + 0xbc));
}

/* the balls in the trough, of four; the audit that counts the tilts; and how often each of the four jackpot effects was
 * started for the player up: Pawnshop, Cast Chaos, PF Frenzy, The Shot */
#define PF_TROUGH   0x4503bcu
#define PF_BALLS    4
#define PF_TILTS    0xedfe0u        /* audit 25 */
static const int PF_JACKPOTS[] = { 7 + 6, 7 + 21, 7 + 23, 7 + 28 };

static void pf_room(struct room *r)
{
    static int up = -1;
    static long last, total;
    const volatile int32_t *d = *(const volatile int32_t *volatile *)(uintptr_t)PF_DATA;
    int n = *(const volatile int32_t *)(uintptr_t)PF_TROUGH;
    long now = 0;
    r->balls = n >= 0 && n <= PF_BALLS ? PF_BALLS - n : -1;
    r->tilts = *(const volatile int32_t *)(uintptr_t)PF_TILTS;
    if (d) {
        for (unsigned i = 0; i < sizeof PF_JACKPOTS / sizeof PF_JACKPOTS[0]; i++) now += d[PF_JACKPOTS[i]];
        if (d[1] == up && now > last && now - last <= 2) total += now - last;      /* else another player's counts */
        up = d[1];
        last = now;
    }
    r->jackpots = total;
}

static const char *rom_in_use(void)
{
    /* the remake carries one title's ROM; the folder is the game's own (the start script changes to it) */
    static char p[96];
    for (unsigned i = 0; i < sizeof WPC / sizeof WPC[0]; i++) {
        snprintf(p, sizeof p, "%s/rom/%s", WPC[i].data, WPC[i].rom);
        if (access(p, R_OK) == 0) { wpc = &WPC[i]; return WPC[i].name; }
    }
    return NULL;
}

/* which game this is, or NULL */
static const char *game_find(void)
{
    uint32_t a = exe_sym("CPU1Memory");
    if (a) {
        const char *name = rom_in_use();
        if (name) { ram = (const volatile uint8_t *)(uintptr_t)a; game_read = wpc_read; room_read = wpc_room; }
        return name;
    }
    cc_sys = (const volatile uint8_t *)(uintptr_t)exe_sym("sys");
    cc_nvram = (uint32_t (*)(int, int))(uintptr_t)exe_sym("nvram_read");
    cc_scores = (void *(*)(void))(uintptr_t)exe_sym("NVP_get_scores");
    cc_audit = (uint32_t (*)(int))(uintptr_t)exe_sym("z5_aud_get_value");
    if (cc_sys && cc_nvram && cc_scores) { game_read = cc_read; room_read = cc_room; return "Cactus Canyon"; }
    if (exe_bytes(0x24674, PF_GET_SCORE, sizeof PF_GET_SCORE) && exe_bytes(0x25eac, PF_GET_DATA, sizeof PF_GET_DATA)) {
        game_read = pf_read;
        room_read = pf_room;
        return "Pulp Fiction";
    }
    return NULL;
}
#endif

/* ---- the thread ----------------------------------------------------------------------------------------------- */
static struct seen cur;                 /* the last steady look; the feed's callbacks read it under feed_mu */

static long long cf_score(int p) { return p >= 1 && p <= FEED_PLAYERS ? cur.score[p] : 0; }
static int cf_player_up(void) { return cur.up; }
static int cf_players(void) { return cur.players; }

/* the game writes while this reads: two looks 2 ms apart must agree */
static int steady(struct seen *g)
{
    struct seen b;
    for (int i = 0; i < 5; i++) {
        memset(g, 0, sizeof *g);
        memset(&b, 0, sizeof b);
        game_read(g);
        usleep(2000);
        game_read(&b);
        if (!memcmp(g, &b, sizeof b)) return 1;
    }
    return 0;
}

#define IDLE_MS  1000   /* no game on for this long before the first one counts: the memory test writes anything */
#define HOLD_MS  500    /* a new game, player or ball holds this long before it is one */
#define OVER_MS  1500   /* no game on for this long is the end; Start held to start over is back sooner */

static void cur_set(const struct seen *g)
{
    pthread_mutex_lock(&feed_mu);
    cur = *g;
    pthread_mutex_unlock(&feed_mu);
}

static int sane(const struct seen *g)
{
    return g->in_game && g->up >= 1 && g->up <= g->players && g->ball >= 1 && g->ball <= 20;
}

/* the game is no longer on: *done*: it was the last player's last ball, as far as this can tell */
static void game_over(int done)
{
    pthread_mutex_lock(&feed_mu);
    if (feed.in_game && done) feed_game_end("the game says it is over");
    else if (feed.in_game) {
        lg("score feed: game %u stopped before its last ball (Start held to start over, or the service menu) - not "
           "reported", feed.games);
        feed.in_game = 0; feed.player = 0;
    }
    pthread_mutex_unlock(&feed_mu);
}

/* PAD-2529: the room lights.  Each look says the balls in play; a count that went up while a game is on is a tilt or a
 * jackpot. */
static int room_balls;                              /* -1 while not known: no multiball then */
static int room_balls_get(void) { return __atomic_load_n(&room_balls, __ATOMIC_RELAXED); }

static void room_look(int playing)
{
    static struct room was = { -1, -1, -1 };
    struct room a, b;
    if (!RL_ANY || !room_read) return;
    memset(&a, 0, sizeof a);
    memset(&b, 0, sizeof b);
    room_read(&a);
    usleep(1000);
    room_read(&b);
    if (memcmp(&a, &b, sizeof a)) return;           /* the game was writing: the next look has it */
    if (a.balls >= 0) __atomic_store_n(&room_balls, a.balls, __ATOMIC_RELAXED);
    if (playing && was.tilts >= 0 && a.tilts > was.tilts) jl_tilt();
    if (playing && was.jackpots >= 0 && a.jackpots > was.jackpots) jl_jackpot();
    if (a.tilts >= 0) was.tilts = a.tilts;
    if (a.jackpots >= 0) was.jackpots = a.jackpots;
}

static void room_arm(void)
{
    struct room r = { -1, -1, -1 }, now;
    if (!RL_ANY) return;
    for (int i = 0; room_read && i < 25; i++, usleep(20000)) {      /* a look can meet one being written */
        room_read(&now);
        if (now.balls > r.balls) r.balls = now.balls;
        if (now.tilts > r.tilts) r.tilts = now.tilts;
        if (now.jackpots > r.jackpots) r.jackpots = now.jackpots;
    }
    if (r.jackpots >= 0) jl.counts = "by the game's own counts";
    jl_arm(r.balls >= 0 ? room_balls_get : NULL, r.tilts >= 0);
}

#include "cgc_chat.h"

/* PAD-2633: the mode of the modes' library that runs now, for the live events (it runs one at a time); and to that
 * library the handicap that came with each player's name */
static void mode_look(int playing)
{
    static uint32_t told;                                 /* PAD-2750: the runs seen to */
    struct pad_votes *v = cv_modes();
    int i = v ? v->active : 0;
    const char *name = v && i >= 1 && i <= v->n && i <= PV_MODES ? v->name[i - 1] : NULL;
    __sync_synchronize();                                 /* `active` was read first: a run it has over is in `ends` */
    if (v && !playing) told = v->ends;
    for (; v && told != v->ends; told++) {
        if (v->ends - told > PV_ENDS) told = v->ends - PV_ENDS;
        i = v->end[told % PV_ENDS].mode;
        if (i < 0 || i >= v->n || i >= PV_MODES) continue;
        pthread_mutex_lock(&feed_mu);
        feed_live_result(v->name[i], v->end[told % PV_ENDS].player, v->end[told % PV_ENDS].points, v->end[told % PV_ENDS].won);
        pthread_mutex_unlock(&feed_mu);
    }
    if (!playing) return;
    feed_modes(&name, name != NULL);
    names_take_levels(v && v->levels);                    /* PAD-2690: the modes play at the level a name brings */
    for (i = 0; v && i < 4; i++) v->level[i] = (signed char)names_level(i + 1);
}

static void *watch(void *arg)
{
    struct seen g, was;
    int ready = 0, live = 0, pend = 0, ended = 0;
    long now, idle = 0, on = 0, off = 0, held = 0;
    pthread_t th;
    (void)arg;
    /* the game runs at the highest priority and what it starts inherits that: this only looks */
    setpriority(PRIO_PROCESS, (id_t)syscall(SYS_gettid), -5);
    if (pthread_create(&th, NULL, feed_thread, NULL) != 0) { lg("score feed: FAIL - no thread to post from"); return NULL; }
    pthread_detach(th);
    feed.armed = 1;
    memset(&was, 0, sizeof was);
    cv_on();
    for (;; usleep((POLL_MS - 2) * 1000)) {
        if (!steady(&g)) continue;
        now = now_ms();
        if (!ready) {                           /* power-on: wait for the game to say it is idle */
            if (!g.idle) idle = 0;
            else if (!idle) idle = now;
            else if (now - idle >= IDLE_MS) { ready = 1; lg("game: ready"); room_arm(); }
            continue;
        }
        room_look(live);
        if (g.in_game != was.in_game || g.players != was.players || g.up != was.up || g.ball != was.ball)
            lg("game: %s, %d player(s), player %d up, ball %d of %d - %lld %lld %lld %lld", g.in_game ? "on" : "off",
               g.players, g.up, g.ball, g.balls, g.score[1], g.score[2], g.score[3], g.score[4]);
        was = g;
        cv_step(&g, live);
        mode_look(live);
        if (!live) {
            if (!sane(&g)) { on = 0; continue; }
            if (!on) on = now;
            if (now - on < HOLD_MS) continue;
            on = 0; off = 0; live = 1; ended = 0;
            cur_set(&g);
            feed_hk_game_start(NULL);
            feed_hk_ball_start(NULL);
            continue;
        }
        if (g.in_game && g.ball < cur.ball && sane(&g) && !off) {       /* back to an earlier ball: a new game */
            if (!pend) { pend = 1; held = now; }
            if (now - held < HOLD_MS) continue;
            pend = 0; live = 0;
            game_over(0);
            continue;
        }
        if (!g.in_game) {
            pend = 0;
            if (!off) {
                /* the last ball's bonus can be counted in the same moment: keep the higher look */
                struct seen last = cur;
                off = now;
                for (int p = 1; p <= last.players; p++) if (g.score[p] > last.score[p]) last.score[p] = g.score[p];
                cur_set(&last);
                feed_hk_score(NULL);
                if (!ended) { ended = 1; feed_hk_ball_end(NULL); }
            }
            if (now - off < OVER_MS) continue;
            off = 0; live = 0;
            game_over(cur.up == cur.players && (!cur.balls || cur.ball >= cur.balls));
            continue;
        }
        if (off) {                              /* back on in under OVER_MS: started over */
            off = 0; live = 0;
            game_over(0);
            continue;
        }
        if (!sane(&g)) continue;
        if (g.up != cur.up || g.ball != cur.ball) {
            /* the scores are this look's, the player whose ball ended is still the one before */
            if (!ended) {
                struct seen last = g;
                last.up = cur.up; last.ball = cur.ball;
                cur_set(&last);
                ended = 1;
                feed_hk_ball_end(NULL);
            }
            if (!pend) { pend = 1; held = now; }
            if (now - held < HOLD_MS) continue;
            pend = 0; ended = 0;
            cur_set(&g);
            feed_hk_ball_start(NULL);
            continue;
        }
        pend = 0;
        cur_set(&g);
        feed_hk_score(NULL);
    }
    return NULL;
}

/* the settings are read: what the feed asks the game, and what it can do with a name */
static void feed_wire(const char *name)
{
    if (feed.post) lg("score feed: %s, posting to %s%s", name, feed.url, feed.live ? ", also during the game" : "");
    else lg("room lights: %s", name);
    RL_ROOM("ready");                   /* PAD-2616 */
    feed_score_get = cf_score;
    feed_player_up = cf_player_up;
    feed_num_players = cf_players;
    if (feed.live) { names_voice_here = cn_voice; names_on("plain", 1, 1); }      /* the dots have no accented letters */
}

static void feed_go(void)
{
    sigset_t all, old;
    pthread_t th;
    sigfillset(&all);                   /* the game's signals stay the game's threads' */
    pthread_sigmask(SIG_SETMASK, &all, &old);
    if (pthread_create(&th, NULL, watch, NULL) == 0) pthread_detach(th);
    else lg("score feed: FAIL - no thread to look from");
    pthread_sigmask(SIG_SETMASK, &old, NULL);
}

#ifdef PED_FEED
/* ---- Arabian Nights: what padrules_z5.c calls ------------------------------------------------------------------- */
static int ped_on;

/* as the library is loaded, before the program opens its sound */
void ped_feed_load(const char *text, size_t len)
{
    ped_text = text;
    ped_len = len;
    *(void **)&cc_sys = dlsym(RTLD_DEFAULT, "sys");
    *(void **)&cc_nvram = dlsym(RTLD_DEFAULT, "z5_nvram_read");
    *(void **)&cc_scores = dlsym(RTLD_DEFAULT, "NVP_get_scores");
    if (!cc_sys || !cc_nvram || !cc_scores || !feed_load("")) return;
    game_read = cc_read;
    feed_wire("Tales of the Arabian Nights");
    ped_on = 1;
}

/* a picture about to be shown, and its memory (NULL: not one of the program's own) */
void ped_feed_frame(uint32_t fb, uint8_t *p, uint32_t pitch, uint32_t w, uint32_t h)
{
    if (!ped_on) return;
    if (ped_on == 1) { ped_on = 2; feed_go(); }         /* the program is up: its state can be read */
    if (!fb || !(names.ask || chat_wanted())) return;
    for (int i = 0; p && i < CN_BUFS; i++) {
        struct cn_buf *b = &cn_buf[i];
        if (b->id == fb) break;
        if (b->id) continue;
        *b = (struct cn_buf){.id = fb, .pitch = pitch, .w = w, .h = h, .tried = 1};
        if (cn_room(b)) b->p = p;
        break;
    }
    cn_frame(-1, fb);
}

/* the request the program opens its sound with: ours with the voices mixed in, or *want* as it is */
const void *ped_feed_sound(const void *want, void *mine)
{
    const cn_spec *w = want;
    cn_spec *m = mine;
    if (!ped_on || !names.ask || !w || !w->callback) return want;
    if (w->format != 0x8010 || w->freq < 8000 || w->channels < 1 || w->channels > 8) {
        lg("names: the game's sound is format 0x%x at %d Hz: names are not spoken here", w->format, w->freq);
        return want;
    }
    *m = *w;
    cn.game = w->callback; cn.freq = w->freq; cn.channels = w->channels; cn.ok = 1;
    m->callback = cn_sound;
    lg("names: spoken over the game's sound (%d Hz, %d channel(s))", cn.freq, cn.channels);
    return m;
}
#else
__attribute__((constructor)) static void cgc_feed_init(void)
{
    const char *dir = getenv("PAD_FEED_DIR"), *name;
    if (!exe_map()) return;
    name = game_find();
    if (name) {
        if (!feed_load(dir && *dir ? dir : "pad_mods")) name = NULL;
    }
    munmap(exe, exe_size);
    exe = NULL;
    if (!name) return;
    feed_wire(name);
    feed_go();
}
#endif
