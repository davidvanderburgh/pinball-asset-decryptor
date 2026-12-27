/* blk_rt.h - says which block of a Blocks mode runs, and waits before one when asked (PAD-2392)
 *
 * The Modes tab's Try it, on the makers whose game is an ordinary Linux process: Pinball Brothers (tools/padvm/pbblocks.h)
 * and Jersey Jack (the C++ made from a program). Only a watched build asks for it, and only a rig sets PAD_BLK_DIR: with
 * either one missing nothing here makes a file. The file is the one of Spike 2's modes/sdk/blk_watch.h, read by
 * tools/blkwatch_core.py:
 *
 *   u32  0 magic   1 version   2 blocks   3 variables   4 timers   5 running   6 seconds left (~0 = no clock)   7 player
 *        8 seq     9 last id  10 ms      11 0
 *       12 cmd (1 = stop at the next block)   13 held (id + 1 of the block it waits before; the helper clears it)
 *       14 frozen (ms the game has stood still in all; the helper's)   15 0
 *   u32 hits[blocks]   i32 timers[] (ms left, -1 = off)   (to 8 bytes)   i64 vars[]
 *
 * The file is made anew and mapped once. A STOP is a handshake: the mode says held and waits; the helper sees that,
 * freezes the whole game, and clears held as it lets the game go on. With nobody there it goes on after two seconds.
 */
#ifndef BLK_RT_H
#define BLK_RT_H
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define BLK_RT_HOLD_MS 2000

typedef struct {
    volatile uint32_t *f;                 /* the file, 0 when nothing is watched */
    volatile uint32_t *hits;
    volatile int32_t *timers;
    volatile long long *vars;
    int nb, nv, nt;
} blk_rt;

static long long blk_rt_raw(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000LL + t.tv_nsec / 1000000;
}

/* 1 when the file <PAD_BLK_DIR>/blk_<key> is there and mapped */
static int blk_rt_open(blk_rt *w, const char *key, int nb, int nv, int nt)
{
    const char *dir = getenv("PAD_BLK_DIR");
    char p[600];
    int hw = (64 + 4 * (nb + nt) + 7) & ~7, fd;
    size_t len = (size_t)(hw + 8 * nv);
    void *m;
    if (w->f) return 1;
    if (!dir || !dir[0] || nb <= 0 || nv < 0 || nt < 0) return 0;
    snprintf(p, sizeof p, "%s/blk_%s", dir, key);
    unlink(p);
    fd = open(p, O_RDWR | O_CREAT | O_CLOEXEC, 0666);
    if (fd < 0) return 0;
    if (fchmod(fd, 0666) != 0 || ftruncate(fd, (off_t)len) != 0) { close(fd); return 0; }
    m = mmap(0, len, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (m == MAP_FAILED) return 0;
    w->nb = nb; w->nv = nv; w->nt = nt;
    w->f = (volatile uint32_t *)m;
    w->hits = w->f + 16;
    w->timers = (volatile int32_t *)(w->hits + nb);
    w->vars = (volatile long long *)((char *)m + hw);
    for (int k = 0; k < nt; k++) w->timers[k] = -1;
    w->f[1] = 1;
    w->f[2] = (uint32_t)nb;
    w->f[3] = (uint32_t)nv;
    w->f[4] = (uint32_t)nt;
    w->f[6] = ~0u;
    __sync_synchronize();
    w->f[0] = 0x424c4b57u;                /* last: read by nobody before it is whole */
    return 1;
}

/* the ms the game has stood still. READ THE CLOCK FIRST: the helper adds a pause before it lets the game go on */
static uint32_t blk_rt_frozen(const blk_rt *w) { return w->f ? w->f[14] : 0; }

/* the caller has filled timers and vars: this run, now */
static void blk_rt_say(blk_rt *w, int running, long secs, int player, long long ms)
{
    if (!w->f) return;
    w->f[5] = (uint32_t)(running != 0);
    w->f[6] = secs < 0 ? ~0u : (uint32_t)secs;
    w->f[7] = (uint32_t)player;
    w->f[10] = (uint32_t)ms;
    __sync_synchronize();
    w->f[8] = w->f[8] + 1;
}

/* before block id: it runs now -> 1 when the mode should fill its values in and call blk_rt_hold */
static int blk_rt_at(blk_rt *w, int id)
{
    if (!w->f || id < 0 || id >= w->nb) return 0;
    w->hits[id] = w->hits[id] + 1;
    w->f[9] = (uint32_t)id;
    return w->f[12] == 1;
}

static void blk_rt_hold(blk_rt *w, int id)
{
    long long t0 = blk_rt_raw();
    w->f[12] = 0;
    __sync_synchronize();
    w->f[13] = (uint32_t)id + 1;
    while (w->f[13] && blk_rt_raw() - t0 < BLK_RT_HOLD_MS) usleep(1000);
    w->f[13] = 0;
}

/* PAD-2579: the bot that plays a mode (tools/replay/boardbot.py) reads what a run did from <PAD_BLK_DIR>/mode.log and
 * asks for a start or a stop with a file <key>.start or <key>.stop there. Nothing of it without PAD_BLK_DIR. */
static const char *blk_bot_dir(void)
{
    static const char *dir;
    static int asked;
    if (!asked) { asked = 1; dir = getenv("PAD_BLK_DIR"); if (dir && !dir[0]) dir = NULL; }
    return dir;
}

/* "<ms> [title] text": the title without quotes and backslashes, a character that is not plain text as one ? */
static void blk_bot_log(long long ms, const char *title, const char *text)
{
    const char *dir = blk_bot_dir();
    char p[600], line[700], t[128];
    size_t n = 0;
    int fd, len;
    if (!dir) return;
    for (const unsigned char *c = (const unsigned char *)title; *c && n < sizeof t - 1; c++) {
        if (*c == '\\' || *c == '"' || (*c & 0xc0) == 0x80) continue;
        t[n++] = *c >= 32 && *c < 127 ? (char)*c : '?';
    }
    t[n] = 0;
    len = snprintf(line, sizeof line, "%lld [%s] %s\n", ms, t, text);
    if (len >= (int)sizeof line) { len = sizeof line - 1; line[len - 1] = '\n'; }
    snprintf(p, sizeof p, "%s/mode.log", dir);
    fd = open(p, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0666);
    if (fd < 0) return;
    if (write(fd, line, (size_t)len) < 0) { }
    close(fd);
}

/* the game went into play or out of it: said once per change */
static void blk_bot_game(long long ms, int in_game)
{
    static int was = -1;
    char s[64];
    in_game = in_game != 0;
    if (!blk_bot_dir() || in_game == was) return;
    snprintf(s, sizeof s, "game: in_game %d -> %d", was > 0, in_game);
    was = in_game;
    blk_bot_log(ms, "mode", s);
}

/* 1 when the file <key>.<what> was there: it is taken away */
static int blk_bot_asked(const char *key, const char *what)
{
    const char *dir = blk_bot_dir();
    char p[600];
    if (!dir || !key || !key[0]) return 0;
    snprintf(p, sizeof p, "%s/%s.%s", dir, key, what);
    return unlink(p) == 0;
}
#endif
