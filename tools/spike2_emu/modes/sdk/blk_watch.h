/* blk_watch.h - says which block of a Blocks mode runs, and stops at one when asked (PAD-2338)
 *
 * Only Try it's own build of a blocks mode has this in it (block_modes.to_c(..., probes=True)). A card's never does.
 *
 * The mode keeps one small file, /dump/blk_<slug>, that modes/blkwatch.py reads:
 *
 *   u32  0 magic 'BLKW'   1 version   2 BLK_N   3 BLK_V   4 BLK_T   5 running   6 seconds left (~0 = no clock)
 *        7 player up      8 seq       9 last id 10 pm_ms  11 0
 *       12 cmd (1 = stop at the next block; blkwatch writes it, the mode takes it)
 *       13 held (id + 1 of the block it waits before; the mode writes it, blkwatch clears it)   14, 15 0
 *   u32 hits[BLK_N]   i32 timers[BLK_T] (ms left, -1 = off)   (to 8 bytes)   i64 vars[BLK_V]
 *
 * NEVER KEPT OPEN OR MAPPED: a boot is saved and loaded again later (PAD-2281), and a process that holds a file which
 * is gone by then does not load. The file is opened for each write, and made again when it is not there.
 *
 * A STOP is the mode's half of a handshake. It says held and waits; blkwatch.py sees that and freezes the whole game
 * (PAD-204's Pause, which hides the frozen time from every clock the game reads), and clears held as it lets the game
 * go on. With nobody there it goes on by itself after two seconds, long before the game's 10 s watchdog.
 *
 * SPIKE 3 (PAD-2392) is not frozen: its Pause holds the game's clock and the game runs on (tools/spike3_emu/s3speed.py).
 * The two seconds are the game's own, so a mode that is stopped there waits for as long as the clock is held.
 */
#ifndef BLK_WATCH_H
#define BLK_WATCH_H

#define BLK_FILE_MAGIC 0x424c4b57u
#define BLK_HOLD_MS    2000u
#define BLK_HOLD_SPINS 1000000u         /* a clock that stands still must not hold the game */
#ifndef BLK_DIR
#define BLK_DIR "/dump"
#endif

extern int open(const char *, int, ...);
extern int close(int);
extern int fchmod(int, unsigned);
extern long pread(int, void *, unsigned long, long);
extern long pwrite(int, const void *, unsigned long, long);

static struct {
    uint32_t head[12], ctl[4];
    uint32_t hits[BLK_N];
    int32_t timers[BLK_T];
    long long vars[BLK_V] __attribute__((aligned(8)));
} blk;
static const char blk_path[] = BLK_DIR "/blk_" BLK_SLUG;
static unsigned blk_said;               /* the tick count since it was last written */

static void blk_values(void);           /* the mode's own: fills blk.head[5..7], timers and vars */

static int blk_open(void)
{
    int fd = open(blk_path, 2 /* O_RDWR */);
    if (fd >= 0) return fd;
    fd = open(blk_path, 2 | 64 /* O_CREAT */, 0666);
    if (fd < 0) return -1;
    fchmod(fd, 0666);                   /* the game may be root, blkwatch.py is not */
    blk.ctl[0] = blk.ctl[1] = 0;
    if (pwrite(fd, &blk, sizeof blk, 0) != (long)sizeof blk) { close(fd); return -1; }
    return fd;
}

static void blk_write(int fd)           /* all but cmd and held */
{
    blk.head[0] = BLK_FILE_MAGIC;
    blk.head[1] = 1;
    blk.head[2] = BLK_N;
    blk.head[3] = BLK_V;
    blk.head[4] = BLK_T;
    blk.head[8]++;
    blk.head[10] = (uint32_t)pm_ms();
    if (pwrite(fd, blk.hits, sizeof blk - __builtin_offsetof(__typeof__(blk), hits),
               (long)__builtin_offsetof(__typeof__(blk), hits)) > 0
        && pwrite(fd, blk.head, sizeof blk.head, 0) > 0)
        blk_said = 0;
}

#if defined(__aarch64__)
static void blk_nap(void)               /* 5 ms of real time: a libc sleep would wait for the held clock */
{
    long ts[2] = {0, 5000000};
    register long x8 __asm__("x8") = 101;       /* nanosleep */
    register long x0 __asm__("x0") = (long)ts;
    register long x1 __asm__("x1") = 0;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1) : "memory");
}
#endif

static void blk_hold(int fd, unsigned id)
{
    uint32_t ctl[2] = {0, id + 1};
    unsigned long t0 = pm_ms();
#if !defined(__aarch64__)
    unsigned n;
#endif
    blk_values();
    blk_write(fd);
    if (pwrite(fd, ctl, sizeof ctl, 48) != (long)sizeof ctl) return;
#if defined(__aarch64__)
    for (; pm_ms() - t0 < BLK_HOLD_MS; blk_nap())
#else
    for (n = 0; n < BLK_HOLD_SPINS && pm_ms() - t0 < BLK_HOLD_MS; n++)
#endif
        if (pread(fd, &ctl[1], 4, 52) != 4 || !ctl[1]) return;
    ctl[1] = 0;
    if (pwrite(fd, &ctl[1], 4, 52) != 4) return;
}

/* before each block (and first in each script): it runs now */
static void blk_at(unsigned id)
{
    uint32_t cmd = 0;
    int fd;
    blk.hits[id]++;
    blk.head[9] = id;
    blk_said = 1000;                    /* written at the end of this tick */
    fd = blk_open();
    if (fd < 0) return;
    if (pread(fd, &cmd, 4, 48) == 4 && cmd == 1) blk_hold(fd, id);
    close(fd);
}

/* the end of each tick: what changed, and every quarter second that it is alive */
static void blk_tick_end(void)
{
    static uint32_t was;
    const unsigned char *p;
    const unsigned char *end = (const unsigned char *)(&blk + 1);
    uint32_t sum = 2166136261u;
    int fd;
    blk_values();
    sum = (sum ^ blk.head[5]) * 16777619u;
    sum = (sum ^ blk.head[6]) * 16777619u;
    sum = (sum ^ blk.head[7]) * 16777619u;
    for (p = (const unsigned char *)blk.vars; p < end; p++) sum = (sum ^ *p) * 16777619u;
    if (sum == was && ++blk_said < 15) return;
    was = sum;
    fd = blk_open();
    if (fd < 0) return;
    blk_write(fd);
    close(fd);
}

#ifdef PM_LIVE
/* PAD-2704: this mode can be given to the running game again. In the build the game started with it is listed for the
 * runtime (lswap_tick); compiled by itself (PM_LIVE_SWAP) it is what the runtime takes from the new object. */
static int blk_busy(void);              /* the mode's own: 2 = it runs, 1 = it is finishing */
#undef PM_REGISTER
#ifdef PM_LIVE_SWAP
#define PM_REGISTER(m)                                                                 \
    extern const struct pm_live_id pad_live_offer;                                    \
    __attribute__((used, visibility("default")))                                      \
    const struct pm_live_id pad_live_offer = { &(m), BLK_SLUG, blk_busy }
#else
#define PM_REGISTER(m)                                                                 \
    static const struct pm_mode *const pm__register_##m                               \
        __attribute__((used, section("pm_modes"))) = &(m);                            \
    static const struct pm_live_id pm__live_##m = { &(m), BLK_SLUG, blk_busy };       \
    static const struct pm_live_id *const pm__live_at_##m                             \
        __attribute__((used, section("pm_live_ids"))) = &pm__live_##m
#endif
#endif
#endif
