/* padspeed.c - GAME SPEED and a TRUE PAUSE for a game on a rig (PAD-2151, PAD-2376).
 *
 * One source, three builds: aarch64 as s3speed.so for the Spike 3 rig (s3build.sh), x86-64 as
 * padspeed_x86_64.so (build.sh here) for the replays on the PC's own processor: Jersey Jack, Spooky,
 * Barrels of Fun, Pinball Brothers, American Pinball and Dutch Pinball. A third, 32-bit ARM as
 * padspeed_arm.so (build_arm.sh), for Chicago Gaming's machines, whose Rewind takes the clock back
 * with it (PAD-2735). Written for Spike 3 first:
 *
 * Spike 2's hwshim.c runs the game's clock k times the wall's (PAD-484) and
 * stops it while the game is frozen (PAD-204); a machine's game replayed on
 * the Spike 2 rig uses both, for its speed buttons and its "Jump to". A Spike
 * 3 game had neither: its replay ran at 1x only, and a pause (SIGSTOP) left
 * every clock the game reads moved on by the frozen seconds when it woke.
 * This is the same clock, ported to the 64-bit guest, preloaded into the game
 * (s3run.sh, after the rig's other shims - all of them read time through
 * these symbols too, which is what they should do: the audio and video
 * schedules follow the game's clock).
 *
 *     game = real - paused + off(P),     off(P) = d0 + (k - 1) * (P - pa)
 *
 * P is the paused monotonic clock, k the speed, and (pa, d0) the moment k
 * last changed, so the clock is continuous across a change and never runs
 * back. Every way the game WAITS shrinks by the same k.
 *
 * WHAT READS AND WAITS ON TIME - the closed list of time imports of the game
 * and every library it loads (census of ac_dc_remastered 0.87.0, PAD-2151):
 * the game clock_gettime, gettimeofday, time, nanosleep, sleep, usleep,
 * select, pthread_cond_timedwait, timer_create/settime, syscall (libstdc++'s
 * futex waits); libstdc++, glib, gstreamer, libusb, curl, asound, libav*
 * clock_gettime, gettimeofday, time, nanosleep, clock_nanosleep, usleep,
 * poll, ppoll, select, pselect, pthread_cond_timedwait, syscall. libusb's
 * timerfd_settime is its own transfer timeouts, not the game's time.
 *
 * THE CONTROL BLOCK is a small file the host maps (PAD_SPEED on the PC's rigs; PAD_S3_SPEED,
 * bound at /run/padspeed by s3run.sh, on Spike 3; replayclock.py reads and writes it):
 *
 *     0  u32  magic "S3SP"
 *     4  u32  speed asked for, x1000 (0 = 1x)          host -> game
 *     8  u32  speed in effect, x1000                   game -> host
 *    12  u32  total ms the game has been held frozen   host -> game
 *
 * The host adds to the frozen total BEFORE it lets the game go on (SIGCONT),
 * and keeps it a hair short of the real gap, so the clock never steps back.
 *
 * NOTHING CHANGES UNTIL A SPEED OTHER THAN 1 OR A PAUSE IS ASKED FOR: w_on
 * stays 0 and every interposer takes exactly the path it took before.
 *
 * WHICH PROCESS. A launch line hands its preload to everything it starts. PAD_SPEED_EXE names
 * the game (part of its program's path or of its command line, several with |): any other process
 * keeps real time. Unset, every process it is preloaded into runs on the game's clock.
 *
 * CALLS THE PRELOAD NEVER SEES. A Sentinel envelope (Jersey Jack) looks some of the program's
 * imports up itself, straight in libc, and hides their names: GNR's millisecond loop slept and
 * read the time that way and ran at 1x whatever was asked. PAD_SPEED_GOT=1 has got_poll() below
 * point those slots of the program's own call table here too (PAD-2376).
 *
 * WHAT STAYS ON THE WALL CLOCK: the GL bridge's ring waits (glbridge.c's weak
 * pad_real_sleep_us) and s3vid.c's wait on the host's decoder (pad_real_us),
 * both waits on the HOST rather than the game.
 *
 * THE WATCHDOG GUARD. As on Spike 2, a timed wait of 5 s or more keeps its
 * real length (PAD_SPEED_GUARD_MS): a watchdog must not fire because a
 * CPU-bound stretch took its real time at 4x. While the clock is HELD such a
 * wait does not run at all (PAD-2392, struct lwait). */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <link.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

int sched_yield(void);

extern int *__errno_location(void);
extern int prctl(int, unsigned long, unsigned long, unsigned long, unsigned long);

struct shim_ts { long s, ns; };
struct shim_tv { long s, us; };
struct shim_its { struct shim_ts iv, val; };

#if defined(__x86_64__)
#define NR_FUTEX           202
#define NR_NANOSLEEP       35
#define NR_CLOCK_GETTIME   228
#define NR_CLOCK_NANOSLEEP 230
#define NR_GETTIMEOFDAY    96
/* The games' own systems are older than the one this is built on: ask for symbols they have. */
__asm__(".symver dlsym,dlsym@GLIBC_2.2.5");
__asm__(".symver dlvsym,dlvsym@GLIBC_2.2.5");
__asm__(".symver memcpy,memcpy@GLIBC_2.2.5");
extern void *dlvsym(void *, const char *, const char *);
/* x86-64's libc has two of each of these; dlsym may hand back the old one, whose objects are laid out otherwise */
#define NEXT_V(name, ver) ({ void *p_ = dlvsym(RTLD_NEXT, name, ver); p_ ? p_ : dlsym(RTLD_NEXT, name); })
#elif defined(__aarch64__)
/* asm-generic's */
#define NR_FUTEX           98
#define NR_NANOSLEEP       101
#define NR_CLOCK_GETTIME   113
#define NR_CLOCK_NANOSLEEP 115
#define NR_GETTIMEOFDAY    169
#define NEXT_V(name, ver)  dlsym(RTLD_NEXT, name)
#elif defined(__arm__)
/* 32-bit ARM (Chicago Gaming's machines, PAD-2735): `long` is 32 bits, and so is the time in these games' structs */
#define NR_FUTEX           240
#define NR_NANOSLEEP       162
#define NR_CLOCK_GETTIME   263
#define NR_CLOCK_NANOSLEEP 265
#define NR_GETTIMEOFDAY    78
#define NEXT_V(name, ver)  dlsym(RTLD_NEXT, name)
#else
#error "padspeed.c: x86-64, aarch64 or 32-bit ARM"
#endif

/* ---- PAD_S3_SPEED_LOG=1: what the game times with, on its stderr ------- */
static int dbg_on = -1;
static int skip_me;                        /* not the game: no block, no log */
static void dbg(const char *fmt, ...)
{
    char b[256];
    va_list ap;
    int n;
    if (dbg_on < 0) { const char *e = getenv("PAD_S3_SPEED_LOG"); dbg_on = e && *e == '1'; }
    if (!dbg_on || skip_me) return;
    va_start(ap, fmt);
    n = vsnprintf(b, sizeof b - 1, fmt, ap);
    va_end(ap);
    if (n < 0) return;
    if (n > (int)sizeof b - 2) n = sizeof b - 2;
    b[n++] = '\n';
    if (write(2, b, n) < 0) return;
}
static volatile unsigned char dbg_seen[600];
static int dbg_first(int k)
{
    if (k < 0 || k >= (int)sizeof dbg_seen || dbg_seen[k]) return 0;
    dbg_seen[k] = 1;
    return 1;
}
static void dbg_wait(const char *what, long long us)
{
    static long long seen[24];
    int i;
    if (us < 900000 || !dbg_on) return;
    for (i = 0; i < 24 && seen[i]; i++) if (seen[i] == us) return;
    if (i < 24) seen[i] = us;
    dbg("[padspeed] a %s of %lld us", what, us);
}

/* ---- the control block ------------------------------------------------- */
struct s3sp { uint32_t magic, req, now, paused_ms; };
#define S3SP_MAGIC 0x50533353u            /* "S3SP" */
/* A request of 1 (0.001x) is HOLD: the game's clock stands still while the game
 * runs on, its waits come back in 50 ms slices and its POSIX timers are put by
 * with what game time they had left. A pause that never stops the process: the
 * kernel would run a SIGSTOPped game's watchdog timer on, and the game ends
 * itself the moment it is let go ("GAME EXIT DISPATCH TIMEOUT by watchdog"). */
#define S3SP_HOLD 1u
static volatile struct s3sp *blk;
static volatile int blk_tried;

/* Is this process the game? One of `names` (a|b) in its program's path or its command line. */
static int is_game(const char *names)
{
    char b[4096];
    int n = readlink("/proc/self/exe", b, 1024), fd, i, got;
    if (n < 0) n = 0;
    b[n++] = 0;
    fd = open("/proc/self/cmdline", O_RDONLY | O_CLOEXEC);
    if (fd >= 0) {
        got = read(fd, b + n, sizeof b - 1 - n);
        close(fd);
        for (i = 0; i < got; i++) if (!b[n + i]) b[n + i] = ' ';
        if (got > 0) n += got;
    }
    b[n] = 0;
    while (*names) {
        const char *e = names;
        size_t len;
        while (*e && *e != '|') e++;
        len = e - names;
        for (i = 0; len && i + (int)len <= n; i++) if (!memcmp(b + i, names, len)) return 1;
        names = *e ? e + 1 : e;
    }
    return 0;
}

static void blk_open(void)
{
    const char *p, *g;
    int fd;
    void *m;
    if (blk_tried) return;
    blk_tried = 1;
    p = getenv("PAD_SPEED");
    if (!p || !*p) p = getenv("PAD_S3_SPEED");
    if (!p || !*p) return;
    g = getenv("PAD_SPEED_EXE");
    if (g && *g && !is_game(g)) { skip_me = 1; return; }
    fd = open(p, O_RDWR | O_CLOEXEC);
    if (fd < 0) return;
    m = mmap(0, sizeof(struct s3sp), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (m == MAP_FAILED) return;
    blk = m;
    if (blk->magic != S3SP_MAGIC) blk->magic = S3SP_MAGIC;
}

static unsigned speed_req_x1000(void)
{
    blk_open();
    return blk ? blk->req : 0;
}

static unsigned pause_total_ms(void)
{
    blk_open();
    return blk ? blk->paused_ms : 0;
}

/* The clocks a pause stops and a speed runs: REALTIME, MONOTONIC,
 * MONOTONIC_RAW, the COARSE ones, BOOTTIME, the ALARM ones and TAI. Not the
 * CPU-time clocks: a stopped process burns no CPU. */
static int pause_clock(int clk)
{
    return clk == 0 || clk == 1 || (clk >= 4 && clk <= 9) || clk == 11;
}

/* ---- the real clock ---------------------------------------------------- */
static int (*real_cg)(int, struct shim_ts *);
static int (*real_nsl)(const struct shim_ts *, struct shim_ts *);

static void real_time_init(void)
{
    if (!real_cg) real_cg = dlsym(RTLD_NEXT, "clock_gettime");
    if (!real_nsl) real_nsl = dlsym(RTLD_NEXT, "nanosleep");
}

static long long ts_us(const struct shim_ts *t)
{
    return (long long)t->s * 1000000LL + t->ns / 1000;
}

static void us_ts(long long us, struct shim_ts *t)
{
    if (us < 0) us = 0;
    t->s = (long)(us / 1000000LL);
    t->ns = (long)(us % 1000000LL) * 1000L;
}

static long long real_clk_us(int clk)
{
    struct shim_ts t = { 0, 0 };
    real_time_init();
    real_cg(clk, &t);
    return ts_us(&t);
}

/* ---- the warp (hwshim.c's, PAD-484) ------------------------------------ */
static volatile unsigned w_seq;            /* odd while a change is written */
static long long w_pa, w_d0;               /* where k last changed, and off() there */
static volatile unsigned w_k = 1000;       /* the speed in effect, x1000 */
static volatile int w_on;                  /* a speed other than 1, or a pause, was ever asked */
static volatile int w_lock;
static volatile unsigned w_seen = 1000;    /* the request last acted on */

static void wt_rearm(unsigned was, unsigned now);

static long long warp_P(void)
{
    return real_clk_us(1) - (long long)pause_total_ms() * 1000LL;
}

/* The game's MONOTONIC. It never steps back, not by a microsecond: a Godot game
 * whose frame came out shorter than nothing wrapped its physics timer and never
 * ticked again (PAD-2376). So the reading is taken inside the sequence, one
 * older than a change counts as the change, and the +1 covers the nanoseconds
 * the real clock gave before the warp was on. */
static long long warp_mono(void)
{
    unsigned s, k;
    long long P, pa, d0;
    do {
        s = w_seq;
        __sync_synchronize();
        P = warp_P();
        pa = w_pa; d0 = w_d0; k = w_k;
        __sync_synchronize();
    } while ((s & 1u) || s != w_seq);
    if (P < pa) P = pa;
    return P + d0 + ((long long)k - 1000LL) * (P - pa) / 1000LL + 1;
}

/* How far another clock is ahead of MONOTONIC, measured once and kept: two
 * clocks read one after the other would jitter against each other, and in a
 * hold that is a clock going back. MONOTONIC is read first, so what the game
 * was told before is never ahead of what it is told now. */
static long long clk_ahead(int clk)
{
    static long long ahead[12];
    static volatile int known[12];     /* 1 while it is measured, 2 once it stands */
    if (known[clk] != 2) {
        if (__sync_bool_compare_and_swap(&known[clk], 0, 1)) {
            long long m = real_clk_us(1);
            ahead[clk] = real_clk_us(clk) - m + 1;
            __sync_synchronize();
            known[clk] = 2;
        } else {
            while (known[clk] != 2) sched_yield();
        }
    }
    return ahead[clk];
}

static long long game_clk_us(int clk)
{
    return clk == 1 ? warp_mono() : warp_mono() + clk_ahead(clk);
}

static unsigned speed_clamp(unsigned k)
{
    if (!k) return 1000;
    if (k == S3SP_HOLD) return 0;
    if (k < 100) return 100;
    if (k > 64000) return 64000;
    return k;
}

static void got_poll(void);

/* A new speed (or the first pause), taken up by whichever thread notices it
 * first. Cheap when nothing changed: two reads of the shared block. */
static void warp_poll(void)
{
    unsigned raw = speed_req_x1000(), req = speed_clamp(raw);
    got_poll();
    /* On from the first request, even of 1x: a wait the game began before the
     * warp was on is the kernel's, on the real clock, and a hold cannot stop it
     * (the game's 10 s dispatch wait ran out in the first pause that way). */
    if (!w_on && (raw || pause_total_ms())) {
        w_on = 1;
        /* the answer a feeder waits for (replayclock.py's answered()): on the clock, at 1x so far */
        if (blk && !blk->now) blk->now = w_k;
    }
    if (req == w_seen) return;
    if (__sync_lock_test_and_set(&w_lock, 1)) return;
    if (req != w_seen) {
        long long P, d;
        unsigned was = w_k;
        w_seq++;
        __sync_synchronize();
        P = warp_P();
        if (P < w_pa) P = w_pa;
        d = w_d0 + ((long long)was - 1000LL) * (P - w_pa) / 1000LL;
        w_pa = P; w_d0 = d; w_k = req;
        __sync_synchronize();
        w_seq++;
        w_seen = req;
        dbg("[padspeed] speed %u -> %u (x1000)", was, req);
        if (req != 1000) w_on = 1;
        wt_rearm(was, req);
        if (blk) blk->now = req ? req : S3SP_HOLD;
    }
    __sync_lock_release(&w_lock);
}

static long long guard_us(void)
{
    static long long g = -1;
    if (g < 0) {
        const char *e = getenv("PAD_SPEED_GUARD_MS");
        long long v = 5000;
        if (e && *e >= '0' && *e <= '9') {
            v = 0;
            while (*e >= '0' && *e <= '9') v = v * 10 + (*e++ - '0');
        }
        g = v * 1000LL;
    }
    return g;
}

/* How long, REAL, a wait of `left` game microseconds gets. */
static long long warp_budget(long long left)
{
    long long r;
    if (left <= 0) return 0;
    dbg_wait("wait", left);
    if (!w_k) return left >= guard_us() ? left : 50000;   /* held: a slice, then look again */
    r = left * 1000LL / (long long)w_k;
    if (left >= guard_us() && r < left) r = left;
    return r;
}

/* PAD-2392: A LONG WAIT WHILE THE CLOCK IS HELD. The game's dispatch thread
 * polls for up to 10 s and ends the game (exit 5, DISPATCH TIMEOUT) when
 * nothing came: a Pause of longer than that ended a game in play. So a
 * poll or select of the guard's length counts only the real time the clock is
 * NOT held, whether the hold came before it or while it waited: it waits in
 * slices, each at most a second, 50 ms while held. `left`: what remains. */
struct lwait { long long left, slice, from; int held; };
static void lwait_next(struct lwait *w, struct shim_ts *ts)
{
    warp_poll();
    w->held = w_on && !w_k;
    w->slice = w->held ? 50000 : w->left < 1000000 ? w->left : 1000000;
    w->from = real_clk_us(1);
    us_ts(w->slice, ts);
}
/* The slice ran out with nothing there: is the whole wait over? */
static int lwait_over(struct lwait *w)
{
    warp_poll();
    if (!w->held && !(w_on && !w_k)) w->left -= real_clk_us(1) - w->from;
    return w->left <= 0;
}

/* Sleep `d` game microseconds, in slices of at most 50 ms real, each one
 * re-reading the game clock, so a change of speed or a pause mid-sleep is
 * honoured. A signal ends it with EINTR and what is left in `rem`. */
static int warp_sleep(long long d, struct shim_ts *rem)
{
    long long end = game_clk_us(1) + d;
    dbg_wait("sleep", d);
    real_time_init();
    prctl(29 /* PR_SET_TIMERSLACK */, 1, 0, 0, 0);
    for (;;) {
        long long left = end - game_clk_us(1), r;
        struct shim_ts ts;
        if (left <= 0) return 0;
        r = w_k ? left * 1000LL / (long long)w_k : 50000;
        if (r > 50000) r = 50000;
        if (r < 1) r = 1;
        us_ts(r, &ts);
        if (real_nsl(&ts, 0) != 0 && *__errno_location() == 4 /* EINTR */) {
            if (rem) us_ts(end - game_clk_us(1), rem);
            return -1;
        }
        warp_poll();
    }
}

/* The wall clock and a wall-clock sleep, for what waits on the HOST. */
long long pad_real_us(void)
{
    return real_clk_us(1);
}

void pad_real_sleep_us(long long us)
{
    struct shim_ts ts;
    real_time_init();
    us_ts(us, &ts);
    real_nsl(&ts, 0);
}

/* ---- the clocks -------------------------------------------------------- */
int shim_clock_gettime(int clk, struct shim_ts *t) __asm__("clock_gettime");
int shim_clock_gettime(int clk, struct shim_ts *t)
{
    real_time_init();
    if (dbg_first(500 + (clk & 63))) dbg("[padspeed] clock %d first read (from %p)", clk, __builtin_return_address(0));
    warp_poll();
    if (w_on && t && pause_clock(clk)) {
        us_ts(game_clk_us(clk), t);
        return 0;
    }
    return real_cg(clk, t);
}

int shim_gettimeofday(struct shim_tv *tv, void *tz) __asm__("gettimeofday");
int shim_gettimeofday(struct shim_tv *tv, void *tz)
{
    static int (*real)(struct shim_tv *, void *);
    if (!real) real = dlsym(RTLD_NEXT, "gettimeofday");
    warp_poll();
    if (w_on && tv) {
        long long us;
        if (tz) real(tv, tz);
        us = game_clk_us(0);
        tv->s = (long)(us / 1000000LL);
        tv->us = (long)(us % 1000000LL);
        return 0;
    }
    return real(tv, tz);
}

long shim_time(long *out) __asm__("time");
long shim_time(long *out)
{
    struct shim_tv tv = { 0, 0 };
    shim_gettimeofday(&tv, 0);
    if (out) *out = tv.s;
    return tv.s;
}

/* ---- the waits --------------------------------------------------------- */
/* An absolute deadline's clock shows in the number: REALTIME is ~1.8e9 s,
 * MONOTONIC the uptime. */
static int warp_dl_clock(long long dl)
{
    return dl > 1000000000LL * 1000000LL ? 0 : 1;
}

/* ONE real deadline, and a timeout handed back only once the game's clock has
 * reached the game's deadline - never a spurious wake (hwshim.c, PAD-484). */
int shim_cond_timedwait(void *c, void *m, const struct shim_ts *t) __asm__("pthread_cond_timedwait");
int shim_cond_timedwait(void *c, void *m, const struct shim_ts *t)
{
    static int (*real)(void *, void *, const struct shim_ts *);
    long long dl, left;
    int clk, r;
    struct shim_ts k;
    if (!real) real = NEXT_V("pthread_cond_timedwait", "GLIBC_2.3.2");
    warp_poll();
    if (!t) return real(c, m, t);
    dl = ts_us(t);
    clk = warp_dl_clock(dl);
    if (!w_on) {                     /* a hold may come while this waits: then its time is not up */
        r = real(c, m, t);
        warp_poll();
        if (r != 110 || !w_on || game_clk_us(clk) >= dl) return r;
    }
    for (;;) {
        left = dl - game_clk_us(clk);
        us_ts(real_clk_us(clk) + warp_budget(left), &k);
        r = real(c, m, &k);
        if (r != 110 /* ETIMEDOUT */ || game_clk_us(clk) >= dl) return r;
    }
}

int shim_nanosleep(const struct shim_ts *req, struct shim_ts *rem) __asm__("nanosleep");
int shim_nanosleep(const struct shim_ts *req, struct shim_ts *rem)
{
    real_time_init();
    warp_poll();
    if (!w_on || !req) return real_nsl(req, rem);
    return warp_sleep(ts_us(req), rem);
}

unsigned shim_sleep(unsigned s) __asm__("sleep");
unsigned shim_sleep(unsigned s)
{
    static unsigned (*real)(unsigned);
    struct shim_ts rem = { 0, 0 };
    if (!real) real = dlsym(RTLD_NEXT, "sleep");
    warp_poll();
    if (!w_on) return real(s);
    if (warp_sleep((long long)s * 1000000LL, &rem) == 0) return 0;
    return (unsigned)rem.s + (rem.ns ? 1u : 0u);
}

/* glibc's usleep calls its own nanosleep, not the interposed one */
int shim_usleep(unsigned us) __asm__("usleep");
int shim_usleep(unsigned us)
{
    static int (*real)(unsigned);
    if (!real) real = dlsym(RTLD_NEXT, "usleep");
    warp_poll();
    if (!w_on) return real(us);
    return warp_sleep((long long)us, 0);
}

/* Returns the error itself, not -1 - clock_nanosleep's own convention. */
int shim_clock_nanosleep(int clk, int flags, const struct shim_ts *req,
                         struct shim_ts *rem) __asm__("clock_nanosleep");
int shim_clock_nanosleep(int clk, int flags, const struct shim_ts *req,
                         struct shim_ts *rem)
{
    static int (*real)(int, int, const struct shim_ts *, struct shim_ts *);
    long long d;
    if (!real) real = dlsym(RTLD_NEXT, "clock_nanosleep");
    warp_poll();
    if (!w_on || !req || !pause_clock(clk)) return real(clk, flags, req, rem);
    d = (flags & 1 /* TIMER_ABSTIME */) ? ts_us(req) - game_clk_us(clk) : ts_us(req);
    if (warp_sleep(d, (flags & 1) ? 0 : rem) == 0) return 0;
    return 4 /* EINTR */;
}

int shim_select(int n, void *r, void *w, void *e, struct shim_tv *tv) __asm__("select");
int shim_select(int n, void *r, void *w, void *e, struct shim_tv *tv)
{
    static int (*real)(int, void *, void *, void *, struct shim_tv *);
    long long g, b, left;
    struct shim_tv k;
    int ret;
    if (!real) real = dlsym(RTLD_NEXT, "select");
    warp_poll();
    if (tv && (long long)tv->s * 1000000LL + tv->us >= guard_us() && n >= 0 && n <= 1024) {
        struct lwait lw = { (long long)tv->s * 1000000LL + tv->us, 0, 0, 0 };
        void *set[3] = { r, w, e };
        unsigned long was[3][16];
        size_t len = ((size_t)n + 63) / 64 * 8;
        int i;
        for (i = 0; i < 3; i++) if (set[i]) memcpy(was[i], set[i], len);
        for (;;) {
            struct shim_ts ts;
            lwait_next(&lw, &ts);
            k.s = ts.s;
            k.us = ts.ns / 1000;
            ret = real(n, r, w, e, &k);
            if (ret || lwait_over(&lw)) break;
            for (i = 0; i < 3; i++) if (set[i]) memcpy(set[i], was[i], len);
        }
        left = ret ? lw.left - (lw.held ? 0 : lw.slice - ((long long)k.s * 1000000LL + k.us)) : 0;
        if (left < 0) left = 0;
        tv->s = (long)(left / 1000000LL);
        tv->us = (long)(left % 1000000LL);
        return ret;
    }
    if (!w_on || !tv) return real(n, r, w, e, tv);
    g = (long long)tv->s * 1000000LL + tv->us;
    b = warp_budget(g);
    k.s = (long)(b / 1000000LL);
    k.us = (long)(b % 1000000LL);
    ret = real(n, r, w, e, &k);
    left = (long long)k.s * 1000000LL + k.us;   /* what was left, on the game's clock */
    left = b ? left * g / b : 0;
    tv->s = (long)(left / 1000000LL);
    tv->us = (long)(left % 1000000LL);
    return ret;
}

int shim_pselect(int n, void *r, void *w, void *e, const struct shim_ts *ts,
                 const void *mask) __asm__("pselect");
int shim_pselect(int n, void *r, void *w, void *e, const struct shim_ts *ts,
                 const void *mask)
{
    static int (*real)(int, void *, void *, void *, const struct shim_ts *, const void *);
    struct shim_ts k;
    if (!real) real = dlsym(RTLD_NEXT, "pselect");
    warp_poll();
    if (!w_on || !ts) return real(n, r, w, e, ts, mask);
    us_ts(warp_budget(ts_us(ts)), &k);
    return real(n, r, w, e, &k, mask);
}

static int (*real_ppoll)(void *, unsigned long, const struct shim_ts *, const void *);

static int long_ppoll(void *fds, unsigned long nfds, long long us, const void *mask)
{
    struct lwait lw = { us, 0, 0, 0 };
    struct shim_ts ts;
    int ret;
    do {
        lwait_next(&lw, &ts);
        ret = real_ppoll(fds, nfds, &ts, mask);
    } while (!ret && !lwait_over(&lw));
    return ret;
}

/* poll's whole milliseconds are too coarse at speed: a wait goes to ppoll */
int shim_poll(void *fds, unsigned long nfds, int ms) __asm__("poll");
int shim_poll(void *fds, unsigned long nfds, int ms)
{
    static int (*real)(void *, unsigned long, int);
    struct shim_ts k;
    if (!real) real = dlsym(RTLD_NEXT, "poll");
    warp_poll();
    if (!real_ppoll) real_ppoll = dlsym(RTLD_NEXT, "ppoll");
    if (real_ppoll && ms * 1000LL >= guard_us()) return long_ppoll(fds, nfds, ms * 1000LL, 0);
    if (!w_on || ms <= 0) return real(fds, nfds, ms);
    if (!real_ppoll) return real(fds, nfds, ms);
    us_ts(warp_budget((long long)ms * 1000LL), &k);
    return real_ppoll(fds, nfds, &k, 0);
}

int shim_ppoll(void *fds, unsigned long nfds, const struct shim_ts *ts,
               const void *mask) __asm__("ppoll");
int shim_ppoll(void *fds, unsigned long nfds, const struct shim_ts *ts,
               const void *mask)
{
    struct shim_ts k;
    if (!real_ppoll) real_ppoll = dlsym(RTLD_NEXT, "ppoll");
    warp_poll();
    if (ts && ts_us(ts) >= guard_us()) return long_ppoll(fds, nfds, ts_us(ts), mask);
    if (!w_on || !ts) return real_ppoll(fds, nfds, ts, mask);
    us_ts(warp_budget(ts_us(ts)), &k);
    return real_ppoll(fds, nfds, &k, mask);
}

/* ---- PAD-2376: the waits of the x86-64 games (mono, Godot, Python, Go, Allegro), glibc 2.30's
 * clock-named ones too ----------------------------------------------------- */
static int next_dl(int clk, long long dl, struct shim_ts *k)
{
    us_ts(real_clk_us(clk) + warp_budget(dl - game_clk_us(clk)), k);
    return 0;
}

int shim_cond_clockwait(void *c, void *m, int clk, const struct shim_ts *t) __asm__("pthread_cond_clockwait");
int shim_cond_clockwait(void *c, void *m, int clk, const struct shim_ts *t)
{
    static int (*real)(void *, void *, int, const struct shim_ts *);
    struct shim_ts k;
    long long dl;
    int r;
    if (!real) real = dlsym(RTLD_NEXT, "pthread_cond_clockwait");
    if (!real) return shim_cond_timedwait(c, m, t);
    warp_poll();
    if (!t) return real(c, m, clk, t);
    dl = ts_us(t);
    if (!w_on) {
        r = real(c, m, clk, t);
        warp_poll();
        if (r != 110 || !w_on || game_clk_us(clk) >= dl) return r;
    }
    for (;;) {
        next_dl(clk, dl, &k);
        r = real(c, m, clk, &k);
        if (r != 110 || game_clk_us(clk) >= dl) return r;
    }
}

static int sem_wait_on(void *s, int clk, const struct shim_ts *t, int clocked)
{
    static int (*real_t)(void *, const struct shim_ts *);
    static int (*real_c)(void *, int, const struct shim_ts *);
    struct shim_ts k;
    long long dl = t ? ts_us(t) : 0;
    int r;
    if (!real_t) real_t = dlsym(RTLD_NEXT, "sem_timedwait");
    if (!real_c) real_c = dlsym(RTLD_NEXT, "sem_clockwait");
    warp_poll();
    if (!w_on || !t) {
        r = clocked && real_c ? real_c(s, clk, t) : real_t(s, t);
        if (r == 0 || !t || *__errno_location() != 110) return r;
        warp_poll();
        if (!w_on || game_clk_us(clk) >= dl) { *__errno_location() = 110; return r; }
    }
    for (;;) {
        next_dl(clk, dl, &k);
        r = clocked && real_c ? real_c(s, clk, &k) : real_t(s, &k);
        if (r == 0 || *__errno_location() != 110) return r;
        if (game_clk_us(clk) >= dl) { *__errno_location() = 110; return r; }
    }
}

int shim_sem_timedwait(void *s, const struct shim_ts *t) __asm__("sem_timedwait");
int shim_sem_timedwait(void *s, const struct shim_ts *t)
{
    return sem_wait_on(s, 0, t, 0);
}

int shim_sem_clockwait(void *s, int clk, const struct shim_ts *t) __asm__("sem_clockwait");
int shim_sem_clockwait(void *s, int clk, const struct shim_ts *t)
{
    return sem_wait_on(s, clk, t, 1);
}

/* epoll's whole milliseconds: at speed a wait rounds up, never to a busy 0 */
static int epoll_ms(int ms)
{
    long long b;
    warp_poll();
    if (!w_on || ms <= 0) return ms;
    b = (warp_budget((long long)ms * 1000LL) + 999) / 1000;
    return b < 1 ? 1 : (int)b;
}

int shim_epoll_wait(int fd, void *ev, int n, int ms) __asm__("epoll_wait");
int shim_epoll_wait(int fd, void *ev, int n, int ms)
{
    static int (*real)(int, void *, int, int);
    if (!real) real = dlsym(RTLD_NEXT, "epoll_wait");
    return real(fd, ev, n, epoll_ms(ms));
}

int shim_epoll_pwait(int fd, void *ev, int n, int ms, const void *mask) __asm__("epoll_pwait");
int shim_epoll_pwait(int fd, void *ev, int n, int ms, const void *mask)
{
    static int (*real)(int, void *, int, int, const void *);
    if (!real) real = dlsym(RTLD_NEXT, "epoll_pwait");
    return real(fd, ev, n, epoll_ms(ms), mask);
}

/* syscall(): glib's and libstdc++'s futex waits pass their timeouts straight
 * to the kernel. On aarch64 Linux a variadic call passes its arguments in
 * x0..x7 as a fixed one does, so forwarding seven longs is exact. */
long shim_syscall(long n, long a, long b, long c, long d, long e, long f, long g)
    __asm__("syscall");
long shim_syscall(long n, long a, long b, long c, long d, long e, long f, long g)
{
    static long (*real)(long, ...);
    if (!real) real = dlsym(RTLD_NEXT, "syscall");
    if (dbg_first((int)n)) dbg("[padspeed] syscall %ld first (from %p)", n, __builtin_return_address(0));
    if (w_on) {
        if (n == NR_FUTEX && d) {
            int cmd = (int)b & ~(128 | 256);   /* PRIVATE, CLOCK_REALTIME */
            struct shim_ts k;
            if (cmd == 0 /* FUTEX_WAIT: relative */) {
                us_ts(warp_budget(ts_us((const struct shim_ts *)d)), &k);
                return real(n, a, b, c, (long)&k, e, f, g);
            }
            if (cmd == 9 /* FUTEX_WAIT_BITSET: absolute */) {
                int clk = (b & 256) ? 0 : 1;
                long long left = ts_us((const struct shim_ts *)d) - game_clk_us(clk);
                us_ts(real_clk_us(clk) + warp_budget(left), &k);
                return real(n, a, b, c, (long)&k, e, f, g);
            }
        }
        if (n == NR_CLOCK_GETTIME)
            return shim_clock_gettime((int)a, (struct shim_ts *)b);
        if (n == NR_GETTIMEOFDAY)
            return shim_gettimeofday((struct shim_tv *)a, (void *)b);
        if (n == NR_NANOSLEEP)
            return shim_nanosleep((const struct shim_ts *)a, (struct shim_ts *)b);
        if (n == NR_CLOCK_NANOSLEEP) {
            int r = shim_clock_nanosleep((int)a, (int)b, (const struct shim_ts *)c, (struct shim_ts *)d);
            if (!r) return 0;
            *__errno_location() = r;
            return -1;
        }
    }
    return real(n, a, b, c, d, e, f, g);
}

/* ---- the POSIX timers: each one's GAME interval is kept, so a change of
 * speed can re-arm it ----------------------------------------------------- */
#define WT_N 32
static struct { void *id; int clk, armed, held; long long g_iv, g_left; } wt[WT_N];
static int (*real_tset)(void *, int, const struct shim_its *, struct shim_its *);
static int (*real_tget)(void *, struct shim_its *);

static void wt_init(void)
{
    if (!real_tset) real_tset = NEXT_V("timer_settime", "GLIBC_2.3.3");
    if (!real_tget) real_tget = NEXT_V("timer_gettime", "GLIBC_2.3.3");
}

static int wt_find(void *id, int make)
{
    int i, free_i = -1;
    for (i = 0; i < WT_N; i++) {
        if (wt[i].id == id) return i;
        if (!wt[i].id && free_i < 0) free_i = i;
    }
    if (make && free_i >= 0) {
        wt[free_i].id = id;
        wt[free_i].clk = 1;
        wt[free_i].armed = 0;
        wt[free_i].g_iv = 0;
        wt[free_i].held = 0;
        wt[free_i].g_left = 0;
    }
    return make ? free_i : -1;
}

/* a nonzero game time never shrinks to zero, which would DISARM the timer */
static void wt_scale(const struct shim_ts *in, struct shim_ts *out, long long num, long long den)
{
    long long us = ts_us(in);
    int set = in->s || in->ns;
    us = us * num / den;
    if (set && us < 1) us = 1;
    us_ts(us, out);
}

int shim_timer_create(int clk, void *sev, void **id) __asm__("timer_create");
int shim_timer_create(int clk, void *sev, void **id)
{
    static int (*real)(int, void *, void **);
    int r, i;
    if (!real) real = NEXT_V("timer_create", "GLIBC_2.3.3");
    r = real(clk, sev, id);
    dbg("[padspeed] timer_create clk %d notify %d signo %d -> %p (from %p)", clk,
        sev ? ((int *)sev)[3] : -1, sev ? ((int *)sev)[2] : -1, id ? *id : 0, __builtin_return_address(0));
    if (r == 0 && id && (i = wt_find(*id, 1)) >= 0) wt[i].clk = clk;
    return r;
}

int shim_timer_delete(void *id) __asm__("timer_delete");
int shim_timer_delete(void *id)
{
    static int (*real)(void *);
    int i;
    if (!real) real = NEXT_V("timer_delete", "GLIBC_2.3.3");
    if ((i = wt_find(id, 0)) >= 0) wt[i].id = 0;
    return real(id);
}

int shim_timer_settime(void *id, int flags, const struct shim_its *nv,
                       struct shim_its *ov) __asm__("timer_settime");
int shim_timer_settime(void *id, int flags, const struct shim_its *nv,
                       struct shim_its *ov)
{
    struct shim_its k;
    int i, r, clk;
    wt_init();
    warp_poll();
    i = wt_find(id, 1);
    clk = i >= 0 ? wt[i].clk : 1;
    if (nv && (ts_us(&nv->val) >= 900000 || ts_us(&nv->iv) >= 900000) && dbg_first(400 + (i & 63)))
        dbg("[padspeed] timer %p set: flags %d, %lld us, every %lld us, at %ux (from %p)", id, flags,
            ts_us(&nv->val), ts_us(&nv->iv), w_k, __builtin_return_address(0));
    if (i >= 0 && nv) {
        wt[i].g_iv = ts_us(&nv->iv);
        wt[i].armed = nv->val.s || nv->val.ns;
    }
    if (!w_on || !nv || !pause_clock(clk)) return real_tset(id, flags, nv, ov);
    if (!w_k && i >= 0) {
        /* held: put by, kept disarmed; armed for real on the release */
        long long v = ts_us(&nv->val);
        if (wt[i].armed && (flags & 1)) v -= game_clk_us(clk);
        if (ov) {
            us_ts(wt[i].held ? wt[i].g_iv : 0, &ov->iv);
            us_ts(wt[i].held ? wt[i].g_left : 0, &ov->val);
        }
        wt[i].held = wt[i].armed;
        wt[i].g_left = v > 0 ? v : 1;
        memset(&k, 0, sizeof k);
        return real_tset(id, 0, &k, 0);
    }
    wt_scale(&nv->iv, &k.iv, 1000, w_k);
    if (!(nv->val.s || nv->val.ns)) {
        k.val = nv->val;
    } else if (flags & 1 /* TIMER_ABSTIME */) {
        long long left = ts_us(&nv->val) - game_clk_us(clk);
        us_ts(left > 0 ? left * 1000LL / w_k : 0, &k.val);
        if (!k.val.s && !k.val.ns) k.val.ns = 1000;
        flags &= ~1;
    } else {
        wt_scale(&nv->val, &k.val, 1000, w_k);
    }
    r = real_tset(id, flags, &k, ov);
    if (r == 0 && ov) {
        wt_scale(&ov->iv, &ov->iv, w_k, 1000);
        wt_scale(&ov->val, &ov->val, w_k, 1000);
    }
    return r;
}

int shim_timer_gettime(void *id, struct shim_its *cur) __asm__("timer_gettime");
int shim_timer_gettime(void *id, struct shim_its *cur)
{
    int r;
    wt_init();
    r = real_tget(id, cur);
    if (r == 0 && cur && !w_k) {
        int i = wt_find(id, 0);
        us_ts(i >= 0 && wt[i].held ? wt[i].g_iv : 0, &cur->iv);
        us_ts(i >= 0 && wt[i].held ? wt[i].g_left : 0, &cur->val);
    } else if (r == 0 && cur && w_on) {
        wt_scale(&cur->iv, &cur->iv, w_k, 1000);
        wt_scale(&cur->val, &cur->val, w_k, 1000);
    }
    return r;
}

static void wt_rearm(unsigned was, unsigned now)
{
    int i;
    wt_init();
    if (!real_tset || !real_tget) return;
    for (i = 0; i < WT_N; i++) {
        struct shim_its cur, k;
        if (!wt[i].id || !wt[i].armed || !pause_clock(wt[i].clk)) continue;
        if (!was) {                 /* the release of a hold: armed again with what it had left */
            if (!wt[i].held) continue;
            wt[i].held = 0;
            us_ts(wt[i].g_left * 1000LL / now, &k.val);
            if (!k.val.s && !k.val.ns) k.val.ns = 1000;
            us_ts(wt[i].g_iv * 1000LL / now, &k.iv);
            if (wt[i].g_iv && !k.iv.s && !k.iv.ns) k.iv.ns = 1000;
            real_tset(wt[i].id, 0, &k, 0);
            continue;
        }
        if (real_tget(wt[i].id, &cur) != 0) continue;
        if (!now) {                 /* a hold: put by with the game time it had left */
            if (!cur.val.s && !cur.val.ns) { wt[i].armed = 0; continue; }
            wt[i].g_left = ts_us(&cur.val) * (long long)was / 1000LL;
            if (wt[i].g_left < 1) wt[i].g_left = 1;
            wt[i].held = 1;
            dbg("[padspeed] hold: timer %p put by, %lld us left", wt[i].id, wt[i].g_left);
            memset(&k, 0, sizeof k);
            real_tset(wt[i].id, 0, &k, 0);
            continue;
        }
        if (!cur.val.s && !cur.val.ns) { wt[i].armed = 0; continue; }
        wt_scale(&cur.val, &k.val, was, now);
        us_ts(wt[i].g_iv * 1000LL / now, &k.iv);
        if (wt[i].g_iv && !k.iv.s && !k.iv.ns) k.iv.ns = 1000;
        real_tset(wt[i].id, 0, &k, 0);
    }
}

/* who ends the game, and from where (PAD_S3_SPEED_LOG) */
void shim_exit(int code) __asm__("exit");
void shim_exit(int code)
{
    static void (*real)(int);
    if (!real) real = dlsym(RTLD_NEXT, "exit");
    dbg("[padspeed] exit(%d) from %p", code, __builtin_return_address(0));
    real(code);
    for (;;) ;
}

/* ---- PAD_SPEED_GOT=1: the program's hidden imports ---------------------- */
int shim_ppoll(void *, unsigned long, const struct shim_ts *, const void *);
static const struct { const char *name; void *ours; } GOT_FN[] = {
    { "clock_gettime", shim_clock_gettime }, { "gettimeofday", shim_gettimeofday }, { "time", shim_time },
    { "nanosleep", shim_nanosleep }, { "clock_nanosleep", shim_clock_nanosleep }, { "sleep", shim_sleep },
    { "usleep", shim_usleep }, { "select", shim_select }, { "poll", shim_poll }, { "ppoll", shim_ppoll },
    { "pthread_cond_timedwait", shim_cond_timedwait }, { "pthread_cond_clockwait", shim_cond_clockwait },
    { "sem_timedwait", shim_sem_timedwait }, { "sem_clockwait", shim_sem_clockwait },
    { "epoll_wait", shim_epoll_wait }, { "epoll_pwait", shim_epoll_pwait },
};
#define GOT_N ((int)(sizeof GOT_FN / sizeof GOT_FN[0]))

/* The program's call table: DT_PLTGOT and what follows. The envelope's relocations name only the slots it did
 * not hide (GNR: 199 of 776). A JJP game has megabytes of data behind it, so a fixed length stays inside. */
#define GOT_SLOTS 2048
static uintptr_t *got_table(void)
{
    const struct link_map *m = _r_debug.r_map;      /* the program itself comes first */
    const ElfW(Dyn) *d;
    if (!m || !m->l_ld) return 0;
    for (d = m->l_ld; d->d_tag != DT_NULL; d++)
        if (d->d_tag == DT_PLTGOT)
            return (uintptr_t *)(d->d_un.d_ptr < m->l_addr ? d->d_un.d_ptr + m->l_addr : d->d_un.d_ptr);
    return 0;
}

/* Once a second, from whatever the program's libraries wait on: the envelope fills the table in its own time. */
static void got_poll(void)
{
    static int want = -1;
    static volatile int busy;
    static volatile long long next;
    static uintptr_t *got;
    static void *libc_fn[GOT_N];
    long long now;
    int i, k;
    if (!want) return;
    now = real_clk_us(1);
    if (now < next || __sync_lock_test_and_set(&busy, 1)) return;
    next = now + 1000000;
    if (want < 0) {
        const char *e = getenv("PAD_SPEED_GOT");
        if (!(e && *e == '1' && blk && (got = got_table()))) want = 0;
        else {
            for (i = 0; i < GOT_N; i++) libc_fn[i] = dlsym(RTLD_NEXT, GOT_FN[i].name);
            want = 1;
        }
    }
    if (want) for (k = 0; k < GOT_SLOTS; k++) {
        void *v = *(void *volatile *)&got[k];
        for (i = 0; v && i < GOT_N; i++) {
            if (v != libc_fn[i]) continue;
            mprotect((void *)((uintptr_t)&got[k] & ~(uintptr_t)4095), 4096, PROT_READ | PROT_WRITE | PROT_EXEC);
            if (__sync_bool_compare_and_swap((void **)&got[k], v, GOT_FN[i].ours))
                dbg("[padspeed] a hidden %s of the program's runs on the game's clock", GOT_FN[i].name);
            break;
        }
    }
    __sync_lock_release(&busy);
}
