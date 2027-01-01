/* hwshim.c - LD_PRELOAD shim that fakes Spike 2 peripheral hardware.
 *
 * The game is a plain dynamically linked armhf ELF, so every hardware touch
 * goes through libc: open() on /dev/spidev1.0, /dev/i2c-1, /dev/ttymxc1 and
 * then ioctl()/read()/write(). Intercepting those is enough to stand in for
 * the SPI display processor, the i2c NVRAM and the node bus.
 *
 * Explicit asm labels are used so the definitions do not collide with glibc's
 * _FILE_OFFSET_BITS=64 redirect of open -> open64.
 */
#define _GNU_SOURCE
#include <stdarg.h>
#include <stddef.h>
#include <setjmp.h>   /* the scan fault guard - see scan_guard_check() */

extern void *dlsym(void *, const char *);
#define RTLD_NEXT ((void *)-1L)
extern long write(int, const void *, unsigned long);
extern char *strstr(const char *, const char *);
extern size_t strlen(const char *);
extern int snprintf(char *, unsigned long, const char *, ...);
extern char *getenv(const char *);
extern long syscall(long, ...);   /* raw gettid, from a signal handler */

#define MAXFD 4096
static char faked[MAXFD];

static int (*real_open)(const char *, int, int);
static int (*real_open64)(const char *, int, int);
static int (*real_ioctl)(int, unsigned long, void *);

static unsigned long pad_ms(void);       /* defined with the periodic dumps */
/* PAD_PEEK - read arbitrary guest globals. Defined after addr_readable(),
 * declared here because the usleep interposer is the periodic site that drives
 * it and that sits far above. */
static void pad_peek_tick(void);

/* PAD_LOG_TIME=1 - prefix every shim log line with "[SSS.mmm] ", milliseconds
 * since the shim started.
 *
 * OPT-IN, deliberately. Every analysis script in this rig greps log lines by
 * their leading tag ("^\[nb\]", "^\[scenebytes\]", ...) and a timestamp in
 * front of them breaks all of it at once, so this must never be the default.
 * With it on, use the un-anchored forms.
 *
 * It exists because timing questions used to be answered by counting bus writes
 * or by reading the "[eglshim] N frames in M ms" lines as a clock, and both are
 * indirect: the first is not a clock at all (the service loop's rate swings by
 * 4x), and the second only resolves to the nearest 20 frames. Attributing the
 * boot's ~30 s to a phase needed better than that.
 *
 * The timestamp is a SEPARATE write() from the line, so two threads logging at
 * once can interleave a stamp with someone else's text. That is already true of
 * the lines themselves in this rig - the existing logs contain spliced lines -
 * so it is not a new failure mode, but do not read a single odd stamp as
 * evidence of anything. */
static void logmsg(const char *s)
{
    static int want = -1;
    unsigned long n = 0;
    if (want < 0) {
        const char *e = getenv("PAD_LOG_TIME");
        want = (e && *e && *e != '0') ? 1 : 0;
    }
    if (want) {
        char t[24];
        unsigned long ms = pad_ms();
        int k = snprintf(t, sizeof t, "[%lu.%03lu] ", ms / 1000ul, ms % 1000ul);
        if (k > 0) write(2, t, (unsigned long)k);
    }
    while (s[n]) n++;
    write(2, s, n);
}

/* alsastub.c's say() routes through here, so ALSA lines carry the PAD_LOG_TIME
 * stamp like everything else. They did not, which is why the mixer-open cadence
 * - the one number that would have settled whether the audio retrigger is
 * volume being re-applied - could not be read off a log at all. The two files
 * are separate translation units linked into one hwshim.so, so a plain
 * non-static function crosses, the same way pad_pcm_frames already does. */
void pad_say(const char *s) { logmsg(s); }

/* Defined with the GAME VALIDATION dump further down. It is called from the
 * stdio hooks because the validation module does all of its work through
 * fopen/fseek/ftell/fread, so those calls ARE its trace - and its failing
 * transitions happen long before the first node bus write, which is what the
 * periodic dump alone can sample. */
static void val_probe(const char *what, unsigned long ra,
                      unsigned long a, unsigned long b, unsigned long c);
static void val_sample(void);

static void init(void)
{
    if (real_ioctl) return;
    real_open   = dlsym(RTLD_NEXT, "open");
    real_open64 = dlsym(RTLD_NEXT, "open64");
    real_ioctl  = dlsym(RTLD_NEXT, "ioctl");
}

static char classify(const char *p)
{
    if (!p) return 0;
    if (strstr(p, "/dev/spidev"))  return 'S';
    if (strstr(p, "/dev/i2c"))     return 'I';
    if (strstr(p, "/dev/ttymxc"))  return 'T';
    if (strstr(p, "/dev/mxc_vpu")) return 'V';
    if (strstr(p, "/dev/rtc"))     return 'R';
    return 0;
}

static void nv_load(void);

/* PAD_OPEN_LOG=1 - log every file the game opens, and every open that FAILS.
 * The Tech Alerts screen reports GAME VALIDATION ERROR #2/#3, so the first
 * question is which files the validator actually touches and whether any of
 * them are missing here. Successful opens under /assets/ are skipped unless
 * PAD_OPEN_LOG=2, because scene loading alone is thousands of them. */
static void openlog(const char *path, int ok, unsigned long from,
                    unsigned long dur_ms)
{
    static int mode = -1;
    char b[300];
    if (mode < 0) {
        char *p = getenv("PAD_OPEN_LOG");
        mode = (p && p[0] >= '0' && p[0] <= '9') ? p[0] - '0' : 0;
    }
    if (!mode) return;
    if (ok && mode < 2 && path && strstr(path, "/assets/")) return;
    /* ITEM 17: t= and dur= joined this line for the maintenance-cycle hunt.
     * The bus thread's 681 ms hole is a usleep(100000) loop at 0x5a5f90
     * polling fstream is_open() on the bus object's +0x5d0 member, so the
     * question became WHICH file another thread opens once per cycle and
     * when. pad_ms is the same clock every [nbts] frame is stamped with. */
    snprintf(b, sizeof b, "[open] t=%lu dur=%lu %-6s %s  (from 0x%lx)\n",
             pad_ms(), dur_ms, ok ? "ok" : "FAIL",
             path ? path : "(null)", from);
    logmsg(b);
}

/* PAD_STR_WATCH=<substring> - report the caller of every string the game turns
 * into text containing <substring>, from several angles at once. The
 * "GAME VALIDATION ERROR" rows are reached by index and nothing in the whole
 * binary holds their address, so no static search can find who raises them.
 * A source inside the loaded image (VA < 0x800000) is the .rodata literal
 * itself; anything else is already a copy, i.e. a consumer not the raiser. */
static const char *strwatch_want(void)
{
    static const char *want = (const char *)-1;
    if (want == (const char *)-1) want = getenv("PAD_STR_WATCH");
    return want;
}

static void strwatch_hit(const char *tag, const char *s, unsigned long ra)
{
    static int wbudget = 4000;
    static int busy;
    const char *want = strwatch_want();
    char b[320];
    unsigned long p = (unsigned long)s;
    if (busy || !want || !want[0] || !s) return;
    if (!strstr(s, want) || wbudget-- <= 0) return;
    busy = 1;
    snprintf(b, sizeof b, "[strwatch] %-6s %s ra=0x%lx src=0x%lx \"%.110s\"\n",
             tag, p < 0x800000 ? "IMAGE" : "heap ", ra, p, s);
    logmsg(b);
    busy = 0;
}

static void note(int fd, const char *path)
{
    char buf[256];
    char c = classify(path);
    if (fd >= 0 && fd < MAXFD) faked[fd] = c;
    if (c == 'I') nv_load();
    /* BUDGETED, and saturating. The game re-opens /dev/i2c-1 about 450 times a
     * second for the whole run - 208814 opens in one 8-minute session - so this
     * one unbudgeted line was ~450 write syscalls a second and most of the log's
     * volume. Per device class, so the first few of each are still visible.
     * `if (n++ < X)` would wrap at INT_MAX and come back to life; this does not. */
    if (c) {
        static int seen[128];
        unsigned ci = (unsigned char)c & 127u;
        if (seen[ci] > 8) return;            /* saturated: never comes back */
        seen[ci]++;
        if (seen[ci] == 9) {
            snprintf(buf, sizeof buf,
                     "[hwshim] open class %c: further opens not logged\n", c);
            logmsg(buf);
            return;
        }
    }
    if (c) {
        snprintf(buf, sizeof buf, "[hwshim] open %s -> fd %d class %c\n", path, fd, c);
        logmsg(buf);
    }
}

/* Logging the caller's return address turns any open() into a pointer straight
 * at the code responsible, which is how the scene loader was located. */
static int radium_trace = 14;

/* ---- scene file lifecycle -------------------------------------------- *
 * "The game loaded a scene" means bytes were read out of a scene.radium, not
 * merely that it was opened: the loader opens every scene during enumeration.
 * Tracking each FILE* from fopen/fopen64 through to fclose gives the same
 * number fdstat.py extracts from a QEMU_STRACE log, without the 1.6 GB log.
 */
#define SCENEMAX 128
struct scenef {
    void *f;
    int fd;
    unsigned long bytes, ra;
    unsigned int reads, seeks;
    char path[176];
};
static struct scenef scenes[SCENEMAX];
static int scene_budget = 600;
static int scene_opens, scene_overflow;

static void copystr(char *d, const char *s, int max)
{
    int n = 0;
    while (s[n] && n < max - 1) { d[n] = s[n]; n++; }
    d[n] = 0;
}

/* One dump of the guest memory map: scene.radium is opened from a return
 * address in a shared library, not in the game, and this says which one. */
static void dump_maps(void)
{
    static int done;
    char buf[1024];
    long n;
    int fd;
    long (*real_read)(int, void *, unsigned long);
    if (done) return;
    done = 1;
    init();
    real_read = dlsym(RTLD_NEXT, "read");
    fd = real_open("/proc/self/maps", 0, 0);
    if (fd < 0 || !real_read) return;
    logmsg("[maps] --- guest memory map ---\n");
    while ((n = real_read(fd, buf, sizeof buf - 1)) > 0) {
        buf[n] = 0;
        logmsg(buf);
    }
    logmsg("[maps] --- end ---\n");
}

/* The fopen64 return address lands in libstdc++ (std::ifstream), so the game
 * function responsible is only visible by scanning the stack for words inside
 * the game's own .text - the same trick the SIGSEGV reporter uses. */
static void scene_backtrace(const char *path)
{
    unsigned long *w = (unsigned long *)__builtin_frame_address(0);
    char b[240];
    int i, shown = 0;
    snprintf(b, sizeof b, "[scenebt] opener of %s\n", path);
    logmsg(b);
    for (i = 0; i < 512 && shown < 20; i++) {
        unsigned long v = w[i];
        if (v > 0x16a00 && v < 0x5d3168 && (v & 3) == 0) {
            snprintf(b, sizeof b, "[scenebt]   stack[%3d] = 0x%lx\n", i, v);
            logmsg(b);
            shown++;
        }
    }
}

static void scene_open(void *f, const char *path, unsigned long ra)
{
    static int (*real_fileno)(void *);
    static int bt_auto, bt_demand;
    int i;
    if (!f || !path || !strstr(path, ".radium")) return;
    scene_opens++;
    dump_maps();
    if (strstr(path, "auto_loaded") ? !bt_auto++ : !bt_demand++)
        scene_backtrace(path);
    if (!real_fileno) real_fileno = dlsym(RTLD_NEXT, "fileno");
    for (i = 0; i < SCENEMAX; i++) {
        if (!scenes[i].f) {
            scenes[i].f = f;
            /* Scenes are opened by libstdc++ (std::ifstream), and its reads go
             * straight to read() on the underlying fd rather than through
             * fread, so bytes have to be counted per fd as well. */
            scenes[i].fd = real_fileno ? real_fileno(f) : -1;
            scenes[i].bytes = 0;
            scenes[i].reads = 0;
            scenes[i].seeks = 0;
            scenes[i].ra = ra;
            copystr(scenes[i].path, path, sizeof scenes[i].path);
            {
                static int n;
                if (n++ < 4) {
                    char b[240];
                    snprintf(b, sizeof b, "[sceneopen] FILE*=%p fd=%d slot=%d %s\n",
                             f, scenes[i].fd, i, path);
                    logmsg(b);
                }
            }
            return;
        }
    }
    scene_overflow++;
}

static struct scenef *scene_find(void *f)
{
    int i;
    if (!f) return 0;
    for (i = 0; i < SCENEMAX; i++)
        if (scenes[i].f == f) return &scenes[i];
    return 0;
}

static struct scenef *scene_find_fd(int fd)
{
    int i;
    if (fd < 0) return 0;
    for (i = 0; i < SCENEMAX; i++)
        if (scenes[i].f && scenes[i].fd == fd) return &scenes[i];
    return 0;
}

/* The game imports fopen, fopen64 and open. Radium's FileStream uses the
 * large-file variant, which is why scene loading was invisible until fopen64
 * was interposed too. */
void *shim_fopen(const char *path, const char *mode) __asm__("fopen");
void *shim_fopen(const char *path, const char *mode)
{
    static void *(*real_fopen)(const char *, const char *);
    void *f;
    unsigned long t0 = pad_ms();
    if (!real_fopen) real_fopen = dlsym(RTLD_NEXT, "fopen");
    f = real_fopen(path, mode);
    openlog(path, f != 0, (unsigned long)__builtin_return_address(0),
            pad_ms() - t0);
    scene_open(f, path, (unsigned long)__builtin_return_address(0));
    val_sample();
    if (path && strstr(path, "radium") && radium_trace-- > 0) {
        char b[200];
        snprintf(b, sizeof b, "[trace] fopen(%s,%s) from 0x%lx -> %s\n",
                 path, mode ? mode : "?",
                 (unsigned long)__builtin_return_address(0), f ? "ok" : "NULL");
        logmsg(b);
    }
    return f;
}

void *shim_fopen64(const char *path, const char *mode) __asm__("fopen64");
void *shim_fopen64(const char *path, const char *mode)
{
    static void *(*real_fopen64)(const char *, const char *);
    void *f;
    unsigned long t0 = pad_ms();
    if (!real_fopen64) real_fopen64 = dlsym(RTLD_NEXT, "fopen64");
    f = real_fopen64(path, mode);
    openlog(path, f != 0, (unsigned long)__builtin_return_address(0),
            pad_ms() - t0);
    scene_open(f, path, (unsigned long)__builtin_return_address(0));
    val_sample();
    if (path && strstr(path, "radium") && radium_trace-- > 0) {
        char b[200];
        snprintf(b, sizeof b, "[trace] fopen64(%s,%s) from 0x%lx -> %s\n",
                 path, mode ? mode : "?",
                 (unsigned long)__builtin_return_address(0), f ? "ok" : "NULL");
        logmsg(b);
    }
    return f;
}

/* ---- scene load queue -------------------------------------------------- *
 * Every scene.radium is opened and closed by the enumerator thread (0x444e14)
 * without a single byte being read, so the open pass is a probe and the real
 * work belongs to the "LoadSceneCache" thread (0x447440). Logging the
 * condvar/semaphore traffic with the caller's return address says whether that
 * thread is idle-waiting on a queue nothing ever fills.
 */
static int sync_budget = 400;

static void synclog(const char *op, void *obj, unsigned long ra)
{
    char b[160];
    if (sync_budget-- <= 0) return;
    snprintf(b, sizeof b, "[sync] %-14s obj=%p from=0x%lx\n", op, obj, ra);
    logmsg(b);
}

#define SYNCWRAP(name, sym)                                                   \
    int shim_##name(void *o) __asm__(sym);                                    \
    int shim_##name(void *o)                                                  \
    {                                                                         \
        static int (*real)(void *);                                           \
        unsigned long ra = (unsigned long)__builtin_return_address(0);        \
        if (!real) real = dlsym(RTLD_NEXT, sym);                              \
        if (ra > 0x16a00 && ra < 0x5d3168) synclog(sym, o, ra);               \
        return real(o);                                                       \
    }

SYNCWRAP(cond_signal,    "pthread_cond_signal")
SYNCWRAP(cond_broadcast, "pthread_cond_broadcast")
SYNCWRAP(sem_post,       "sem_post")
SYNCWRAP(sem_wait,       "sem_wait")

int shim_cond_wait(void *c, void *m) __asm__("pthread_cond_wait");
int shim_cond_wait(void *c, void *m)
{
    static int (*real)(void *, void *);
    unsigned long ra = (unsigned long)__builtin_return_address(0);
    if (!real) real = dlsym(RTLD_NEXT, "pthread_cond_wait");
    if (ra > 0x16a00 && ra < 0x5d3168) synclog("pthread_cond_wait", c, ra);
    return real(c, m);
}

/* ---- PAD-204: A TRUE PAUSE - THE GAME'S CLOCK STANDS STILL WHILE FROZEN ----
 *
 * padglhost freezes the game with SIGSTOP (Pause / F9). The first release
 * stopped at that, and it froze the PICTURE but not TIME: every clock the game
 * reads had moved on by the frozen seconds when it woke, so the clip's frame
 * schedule (gstvid.c, paced off CLOCK_MONOTONIC) caught up in one burst and the
 * game's own timers jumped with it. The frame held, then the show leapt to
 * where it would have been - "not resuming from there" (tester, v1.6.0).
 *
 * So the guest reads a clock that did not run while it was frozen: every wall
 * and monotonic clock, minus the total time padglhost has held it (padsw's
 * paused_ms, which padglhost adds to BEFORE the SIGCONT and keeps a hair
 * SHORT of the real gap, so these clocks can never step backwards). The game
 * then cannot tell a pause happened, and nothing in it has to be taught one.
 *
 * WHAT READS TIME, measured off godzilla_pro's imports: clock_gettime,
 * gettimeofday and time (game, libstdc++, boost, dbus), all through the PLT,
 * so all land here. The game's `syscall` is gettid (224) only and
 * libstdc++'s is futex (240) with a relative timeout computed off
 * gettimeofday; neither reads a clock behind our back. gstvid.c and
 * alsastub.c live in this .so and call these same symbols, so the video
 * schedule and the audio bucket follow the paused clock too - which is the
 * point. pad_ms() does NOT: it binds the real clock through RTLD_NEXT, because
 * host tools line the `[sw]` stamps up against their own CLOCK_MONOTONIC.
 *
 * THE OTHER HALF IS EVERY ABSOLUTE DEADLINE. A deadline the game computes off
 * its paused clock is behind the kernel's clock by paused_ms, so it is handed
 * on moved out by exactly that - pthread_cond_timedwait is the only absolute
 * wait any of these ELFs import. Its 10 s dispatch watchdog (exit 5, PAD-200)
 * is the one that proved it matters. */
static unsigned pause_total_ms(void);

struct shim_ts { long s, ns; };

static void ts_add_ms(struct shim_ts *t, unsigned ms)
{
    t->s += ms / 1000;
    t->ns += (long)(ms % 1000) * 1000000L;
    if (t->ns >= 1000000000L) { t->s++; t->ns -= 1000000000L; }
}

static void ts_sub_ms(struct shim_ts *t, unsigned ms)
{
    t->s -= ms / 1000;
    t->ns -= (long)(ms % 1000) * 1000000L;
    if (t->ns < 0) { t->s--; t->ns += 1000000000L; }
}

/* The clocks a pause stops: REALTIME, MONOTONIC, MONOTONIC_RAW, the two
 * COARSE ones, BOOTTIME, the two ALARM ones and TAI. Not the CPU-time clocks
 * (2, 3, and the negative per-thread ids): a stopped process burns no CPU,
 * so they already agree. */
static int pause_clock(int clk)
{
    return clk == 0 || clk == 1 || (clk >= 4 && clk <= 9) || clk == 11;
}

/* ---- PAD-484: GAME SPEED - the game's clock runs k times the wall's -------
 *
 * David, 2026-10-09: "Need a way of sweeping a spike 2 image much much
 * faster ... Consider how long PAD-420 took to finish (over 2 days)" - 581
 * rig jobs, 52 rig-hours. Measured before anything was built: a hidden rig in
 * a game costs about HALF A CORE (the guest ~26% of one, its busiest thread,
 * the node bus, ~5%), so the game is not starved, it is WAITING - on its own
 * timers: a Tech Alerts screen, ball-save windows, a 30 s mode, a drain. The
 * GPU cannot run ARM code; what makes a sweep faster is the game's clock
 * running faster than the wall's, and the CPU it was idling on doing the work.
 *
 * So the game reads a GAME clock: every clock the pause above stops, plus an
 * offset that grows (k - 1) times as fast as real time passes,
 *
 *     game = real - paused + off(P),     off(P) = d0 + (k - 1) * (P - pa)
 *
 * P is the paused monotonic clock, k the speed, and (pa, d0) the moment k
 * last changed - so the clock is continuous across a change and never runs
 * back. Every way the game WAITS shrinks by the same k: usleep, nanosleep,
 * sleep, clock_nanosleep, select/pselect, poll/ppoll, the futex timeouts glib
 * and libstdc++ pass through syscall(), pthread_cond_timedwait and the POSIX
 * timers - the closed list of time imports of the game and every library it
 * loads (PAD-484's census: libc, librt, glib, gstreamer, libusb, dbus, curl,
 * libstdc++).
 *
 * THE SPEED IS ASKED FOR THROUGH THE KEYBOARD BLOCK (padsw.h speed_req), by
 * padspeed.py, at any moment; watch.sh's PAD_SPEED=k asks once the game is up,
 * so the boot - the part that IS CPU-bound - runs at 1x. The shim answers in
 * speed_now and in /dump/padspeed, which the host's harness reads to shorten
 * its own physical delays (a ball rolling, a button held) by the same k.
 *
 * NOTHING CHANGES UNTIL A SPEED OTHER THAN 1 IS ASKED FOR: w_on stays 0 and
 * every interposer takes exactly the path it took before this ticket.
 *
 * WHAT STAYS ON THE WALL CLOCK is anything that waits for the HOST rather than
 * for the game: eglshim's swap pacing and the GL bridge's ring (pad_real_us /
 * pad_real_sleep_us below). The picture is built 30 times a REAL second at
 * any speed - the game skips a frame build while the renderer is busy, as on a
 * machine with a slow GPU (PAD-301) - so a sweep does not pay k times the
 * renderer for frames nobody looks at.
 *
 * THE WATCHDOG GUARD. A timed wait of 5 s or more (PAD_SPEED_GUARD_MS) keeps
 * its REAL length: the dispatch loop's 10 s condvar wait is a watchdog (exit 5,
 * PAD-200), and at 8x a 1.25 s stall in a CPU-bound load would end the game.
 * It times out on the game's clock as before, k times later in game time.
 * Nothing the game TIMES waits that long on a condvar: its timers run on the
 * 60 Hz tick. */
extern int *__errno_location(void);
extern int prctl(int, unsigned long, unsigned long, unsigned long, unsigned long);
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

/* A REAL clock, in microseconds: no pause, no speed. */
static long long real_clk_us(int clk)
{
    struct shim_ts t = { 0, 0 };
    real_time_init();
    real_cg(clk, &t);
    return ts_us(&t);
}

static volatile unsigned w_seq;            /* odd while a change is written */
static long long w_pa, w_d0;               /* where k last changed, and off() there */
static volatile unsigned w_k = 1000;       /* the speed in effect, x1000 */
static volatile int w_on;                  /* a speed other than 1 was ever asked */
static volatile int w_lock;
static volatile unsigned w_seen = 1000;    /* the request last acted on */

static unsigned speed_req_x1000(void);     /* with the keyboard block, below */
static void speed_publish(unsigned k, unsigned was, long long game_ms);
static void wt_rearm(unsigned was, unsigned now);

/* off(P), read consistently against a change being written */
static long long warp_off(long long P)
{
    unsigned s, k;
    long long pa, d0;
    do {
        s = w_seq;
        __sync_synchronize();
        pa = w_pa; d0 = w_d0; k = w_k;
        __sync_synchronize();
    } while ((s & 1u) || s != w_seq);
    return d0 + ((long long)k - 1000LL) * (P - pa) / 1000LL;
}

/* P: the paused monotonic clock */
static long long warp_P(void)
{
    return real_clk_us(1) - (long long)pause_total_ms() * 1000LL;
}

/* The GAME's reading of a pausable clock, in microseconds. */
static long long game_clk_us(int clk)
{
    long long P = warp_P();
    if (clk == 1) return P + warp_off(P);
    return real_clk_us(clk) - (long long)pause_total_ms() * 1000LL + warp_off(P);
}

static unsigned speed_clamp(unsigned k)
{
    if (!k) return 1000;
    if (k < 100) return 100;               /* x0.1: slow motion */
    if (k > 64000) return 64000;
    return k;
}

/* A new speed, taken up by whichever thread notices it first. Cheap when
 * nothing changed: one read of the shared block. */
static void warp_poll(void)
{
    unsigned req = speed_clamp(speed_req_x1000());
    if (req == w_seen) return;
    if (__sync_lock_test_and_set(&w_lock, 1)) return;
    if (req != w_seen) {
        long long P = warp_P(), d = warp_off(P);
        unsigned was = w_k;
        w_seq++;
        __sync_synchronize();
        w_pa = P; w_d0 = d; w_k = req;
        __sync_synchronize();
        w_seq++;
        w_seen = req;
        if (req != 1000) w_on = 1;
        wt_rearm(was, req);
        speed_publish(req, was, (P + d) / 1000);
    }
    __sync_lock_release(&w_lock);
}

/* PAD_SPEED_GUARD_MS: a wait at least this long keeps its real length. */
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
    r = left * 1000LL / (long long)w_k;
    if (left >= guard_us() && r < left) r = left;
    return r;
}

/* Sleep `d` game microseconds: in slices of at most 50 ms real, each one
 * re-reading the game clock, so a change of speed - or a pause - mid-sleep
 * is honoured within a slice. A signal ends it early with EINTR, as the
 * kernel's own sleep would, with what is left on the game's clock in `rem`. */
static int warp_sleep(long long d, struct shim_ts *rem)
{
    long long end = game_clk_us(1) + d;
    real_time_init();
    /* 1 us of timer slack, not Linux's 50: at 8x the node bus's 1 ms sleep is
     * 125 us real, and 50 us of slack on it would be the speed lost. A
     * thread's own setting, so each sleeping thread makes it. */
    prctl(29 /* PR_SET_TIMERSLACK */, 1, 0, 0, 0);
    for (;;) {
        long long left = end - game_clk_us(1), r;
        struct shim_ts ts;
        if (left <= 0) return 0;
        r = left * 1000LL / (long long)w_k;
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

/* The wall clock and a wall-clock sleep, for what waits on the HOST (the GL
 * bridge, eglshim's swap pacing). Exported: eglshim.c and glbridge.c are a
 * separate library and find these through the dynamic linker. */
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

int shim_clock_gettime(int clk, struct shim_ts *t) __asm__("clock_gettime");
int shim_clock_gettime(int clk, struct shim_ts *t)
{
    static int (*real)(int, struct shim_ts *);
    unsigned p;
    int r;
    if (!real) real = dlsym(RTLD_NEXT, "clock_gettime");
    warp_poll();
    if (w_on && t && pause_clock(clk)) {
        us_ts(game_clk_us(clk), t);
        return 0;
    }
    r = real(clk, t);
    if (r == 0 && t && pause_clock(clk) && (p = pause_total_ms()) != 0)
        ts_sub_ms(t, p);
    return r;
}

struct shim_tv { long s, us; };

/* PAD-2339: THE MACHINE'S TIME OF DAY MOVED, for a run that must see an hour of the day: /dump/clock_offset holds whole
 * seconds (a minus sign for back), read again at most once a real second, so a job can move the clock while the game
 * runs. Only gettimeofday and time() move (the game's own date and time reads them, nothing else); clock_gettime does
 * not. A condvar deadline built from a moved gettimeofday is moved back below. No file, no change. */
extern int close(int);
static long clock_moved(void)
{
    static long (*rd)(int, void *, unsigned long);
    static long off;
    static long long next;
    long long now = real_clk_us(1);
    if (now >= next) {
        char b[24];
        long v = 0, neg = 0;
        int fd, n = 0, k = 0;
        next = now + 1000000LL;
        if (!rd) rd = dlsym(RTLD_NEXT, "read");
        /* PAD-2550: the mode runtime asks for the date as it loads, before this shim's own init() */
        if (!real_open) real_open = dlsym(RTLD_NEXT, "open");
        fd = real_open && rd ? real_open("/dump/clock_offset", 0, 0) : -1;
        if (fd >= 0) {
            n = (int)rd(fd, b, sizeof b - 1);
            close(fd);
        }
        if (n > 0 && b[0] == '-') { neg = 1; k = 1; }
        for (; k < n && b[k] >= '0' && b[k] <= '9'; k++) v = v * 10 + (b[k] - '0');
        off = neg ? -v : v;
    }
    return off;
}

/* a REALTIME deadline (us) nearer the moved clock than the real one was built from it */
static long long clock_unmove(long long dl)
{
    long long off = clock_moved() * 1000000LL, now, a, b;
    if (!off || dl < 1000000000LL * 1000000LL) return dl;
    now = real_clk_us(0);
    a = dl - now; b = a - off;
    if (a < 0) a = -a;
    if (b < 0) b = -b;
    return b < a ? dl - off : dl;
}

static int real_gettimeofday_us(struct shim_tv *tv, void *tz);
int shim_gettimeofday(struct shim_tv *tv, void *tz) __asm__("gettimeofday");
int shim_gettimeofday(struct shim_tv *tv, void *tz)
{
    int r = real_gettimeofday_us(tv, tz);
    if (r == 0 && tv) tv->s += clock_moved();
    return r;
}

/* the game's clock as it was before PAD-2339: real, warped or paused */
static int real_gettimeofday_us(struct shim_tv *tv, void *tz)
{
    static int (*real)(struct shim_tv *, void *);
    unsigned p;
    int r;
    if (!real) real = dlsym(RTLD_NEXT, "gettimeofday");
    warp_poll();
    if (w_on && tv) {
        long long us;
        if (tz) real(tv, tz);              /* the (obsolete) zone, as before */
        us = game_clk_us(0);
        tv->s = (long)(us / 1000000LL);
        tv->us = (long)(us % 1000000LL);
        return 0;
    }
    r = real(tv, tz);
    if (r == 0 && tv && (p = pause_total_ms()) != 0) {
        tv->s -= p / 1000;
        tv->us -= (long)(p % 1000) * 1000L;
        if (tv->us < 0) { tv->s--; tv->us += 1000000L; }
    }
    return r;
}

long shim_time(long *out) __asm__("time");
long shim_time(long *out)
{
    struct shim_tv tv = { 0, 0 };
    shim_gettimeofday(&tv, 0);
    if (out) *out = tv.s;
    return tv.s;
}

/* PAD-484: which clock an absolute deadline is on shows in the number -
 * REALTIME is ~1.8e9 s, MONOTONIC the uptime. A condvar's is REALTIME unless
 * pthread_condattr_setclock (which the game imports) said MONOTONIC. */
static int warp_dl_clock(long long dl)
{
    return dl > 1000000000LL * 1000000LL ? 0 : 1;
}

/* A condvar wait with the game running at speed: ONE real deadline, the game's
 * time left divided by k, and a timeout handed back only once the game's clock
 * has reached the game's deadline - the speed went down or a pause came during
 * the wait, and it waits on for what is left, as the pause path above does.
 *
 * NEVER A SPURIOUS WAKE. The first build sliced these waits at 50 ms real and
 * returned 0 when a slice ended early: POSIX allows a spurious wake, but only a
 * caller that loops on its predicate survives one, and nothing says every
 * caller in a game program does - so the shim never makes one up. (The crash
 * that first raised the doubt, Godzilla Pro 1.16 at game+0x526f0, was the boot
 * run fast instead - padspeed.py UP_STATES - and came back the same with this.) */
static int warp_cond_wait(int (*real)(void *, void *, void *), void *c, void *m,
                          const struct shim_ts *t)
{
    long long dl = ts_us(t), left;
    int clk = warp_dl_clock(dl), r;
    struct shim_ts k;
    for (;;) {
        left = dl - game_clk_us(clk);
        us_ts(real_clk_us(clk) + warp_budget(left), &k);
        r = real(c, m, &k);
        if (r != 110 /* ETIMEDOUT */ || game_clk_us(clk) >= dl) return r;
    }
}

int shim_cond_timedwait(void *c, void *m, void *t) __asm__("pthread_cond_timedwait");
int shim_cond_timedwait(void *c, void *m, void *t)
{
    static int (*real)(void *, void *, void *);
    unsigned long ra = (unsigned long)__builtin_return_address(0);
    unsigned p0 = pause_total_ms(), p1;
    struct shim_ts dl;
    int r;
    if (!real) real = dlsym(RTLD_NEXT, "pthread_cond_timedwait");
    if (ra > 0x16a00 && ra < 0x5d3168) synclog("pthread_cond_timedwait", c, ra);
    if (!t) return real(c, m, t);
    us_ts(clock_unmove(ts_us((const struct shim_ts *)t)), &dl);    /* PAD-2339: the time of day a run moved */
    dl.ns += ((const struct shim_ts *)t)->ns % 1000;
    warp_poll();
    if (w_on) return warp_cond_wait(real, c, m, &dl);
    /* the game's (paused) clock -> the kernel's */
    ts_add_ms(&dl, p0);
    r = real(c, m, &dl);
    /* a pause that began DURING the wait moves the deadline out again */
    while (r == 110 /* ETIMEDOUT */ && (p1 = pause_total_ms()) != p0) {
        ts_add_ms(&dl, p1 - p0);
        p0 = p1;
        r = real(c, m, &dl);
    }
    return r;
}

/* ---- PAD-484: the rest of the ways the game waits, at speed ---------------
 * Each is the real call until a speed is asked for (w_on), so a run at 1x
 * takes exactly the path it took before. */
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

/* ★ PAD-603: THE NODE BUS IS ALWAYS READY TO BE READ. The shim answers every
 * read() on /dev/ttymxc1 itself, so as far as the game can tell a reply is
 * waiting the moment it has asked. But the fd underneath is a pty nobody
 * writes to, and the real select/poll says "not readable" - which older
 * builds believe: deadpool_le 0.99's ASYNCSERIAL_ReadBytes waits in
 * select(1024, ...) before every read, timed out on every exchange ("short
 * response (got 0, expected 12)"), never called read(), and the game stopped
 * at "LOCATING NODE BOARDS - 1 8 9 NODES NOT FOUND". Later builds read
 * without asking, which is why only older code met it. So when a node bus
 * fd is in the read set, the other fds are asked without waiting and the bus
 * fd is reported ready. *done says whether a bus fd was involved; when it
 * was not, the caller takes its normal path. */
static int nb_fd_set_has(int n, const void *set, int fd)
{
    return set && fd < n &&
           ((((const unsigned *)set)[fd >> 5] >> (fd & 31)) & 1u);
}

static int nb_select_ready(int n, void *r, void *w, void *e,
                           int (*real)(int, void *, void *, void *,
                                       struct shim_tv *), int *done)
{
    unsigned char want[MAXFD / 8];
    struct shim_tv zero = { 0, 0 };
    int fd, any = 0, ret, top = n < MAXFD ? n : MAXFD;
    for (fd = 0; fd < top; fd++) {
        int is = faked[fd] == 'T' && nb_fd_set_has(n, r, fd);
        if (is) any = 1;
        want[fd >> 3] = (unsigned char)((want[fd >> 3] & ~(1u << (fd & 7)))
                                        | ((unsigned)is << (fd & 7)));
    }
    *done = any;
    if (!any) return 0;
    ret = real(n, r, w, e, &zero);
    if (ret < 0) return ret;
    for (fd = 0; fd < top; fd++)
        if ((want[fd >> 3] >> (fd & 7)) & 1u) {
            if (!nb_fd_set_has(n, r, fd)) ret++;
            ((unsigned *)r)[fd >> 5] |= 1u << (fd & 31);
        }
    return ret;
}

struct nb_pollfd { int fd; short events; short revents; };

static int nb_poll_ready(void *fds, unsigned long nfds,
                         int (*real)(void *, unsigned long, int), int *done)
{
    struct nb_pollfd *p = fds;
    unsigned long i;
    int any = 0, ret;
    for (i = 0; p && i < nfds; i++)
        if (p[i].fd >= 0 && p[i].fd < MAXFD && faked[p[i].fd] == 'T' &&
            (p[i].events & 1 /* POLLIN */))
            any = 1;
    *done = any;
    if (!any) return 0;
    ret = real(fds, nfds, 0);
    if (ret < 0) return ret;
    for (i = 0; i < nfds; i++)
        if (p[i].fd >= 0 && p[i].fd < MAXFD && faked[p[i].fd] == 'T' &&
            (p[i].events & 1)) {
            if (!p[i].revents) ret++;
            p[i].revents |= 1;
        }
    return ret;
}

static int real_poll_ms(void *fds, unsigned long nfds, int ms)
{
    static int (*real)(void *, unsigned long, int);
    if (!real) real = dlsym(RTLD_NEXT, "poll");
    return real(fds, nfds, ms);
}

int shim_select(int n, void *r, void *w, void *e, struct shim_tv *tv) __asm__("select");
int shim_select(int n, void *r, void *w, void *e, struct shim_tv *tv)
{
    static int (*real)(int, void *, void *, void *, struct shim_tv *);
    long long g, b, left;
    struct shim_tv k;
    int ret, done;
    if (!real) real = dlsym(RTLD_NEXT, "select");
    warp_poll();
    ret = nb_select_ready(n, r, w, e, real, &done);
    if (done) return ret;
    if (!w_on || !tv) return real(n, r, w, e, tv);
    g = (long long)tv->s * 1000000LL + tv->us;
    b = warp_budget(g);
    k.s = (long)(b / 1000000LL);
    k.us = (long)(b % 1000000LL);
    ret = real(n, r, w, e, &k);
    /* Linux writes back what was left of the wait - on the game's clock */
    left = (long long)k.s * 1000000LL + k.us;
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
    static int (*real_sel)(int, void *, void *, void *, struct shim_tv *);
    struct shim_ts k;
    int ret, done;
    if (!real) real = dlsym(RTLD_NEXT, "pselect");
    if (!real_sel) real_sel = dlsym(RTLD_NEXT, "select");
    warp_poll();
    ret = nb_select_ready(n, r, w, e, real_sel, &done);
    if (done) return ret;
    if (!w_on || !ts) return real(n, r, w, e, ts, mask);
    us_ts(warp_budget(ts_us(ts)), &k);
    return real(n, r, w, e, &k, mask);
}

static int (*real_ppoll)(void *, unsigned long, const struct shim_ts *, const void *);

/* poll's timeout is whole milliseconds, too coarse for 1 ms at 8x: a wait at
 * speed goes to ppoll with the shrunk time in microseconds. */
int shim_poll(void *fds, unsigned long nfds, int ms) __asm__("poll");
int shim_poll(void *fds, unsigned long nfds, int ms)
{
    static int (*real)(void *, unsigned long, int);
    struct shim_ts k;
    int ret, done;
    if (!real) real = dlsym(RTLD_NEXT, "poll");
    warp_poll();
    ret = nb_poll_ready(fds, nfds, real_poll_ms, &done);
    if (done) return ret;
    if (!w_on || ms <= 0) return real(fds, nfds, ms);
    if (!real_ppoll) real_ppoll = dlsym(RTLD_NEXT, "ppoll");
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
    int ret, done;
    if (!real_ppoll) real_ppoll = dlsym(RTLD_NEXT, "ppoll");
    warp_poll();
    ret = nb_poll_ready(fds, nfds, real_poll_ms, &done);
    if (done) return ret;
    if (!w_on || !ts) return real_ppoll(fds, nfds, ts, mask);
    us_ts(warp_budget(ts_us(ts)), &k);
    return real_ppoll(fds, nfds, &k, mask);
}

/* syscall(): glib's g_cond_wait_until and libstdc++'s futex waits pass their
 * timeouts straight to the kernel, and a clock read could come this way too.
 * Declared with seven fixed arguments: on ARM EABI a variadic call passes its
 * words exactly as a fixed one does, and forwarding all seven words keeps any
 * 64-bit argument's register pair where the caller put it. Nothing in here may
 * be unsafe in a signal handler for the calls it only forwards - the shim's own
 * raw gettid comes from one. */
long shim_syscall(long n, long a, long b, long c, long d, long e, long f, long g)
    __asm__("syscall");
long shim_syscall(long n, long a, long b, long c, long d, long e, long f, long g)
{
    static long (*real)(long, ...);
    if (!real) real = dlsym(RTLD_NEXT, "syscall");
    if (w_on) {
        if (n == 240 /* futex */ && d) {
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
        if (n == 263 /* clock_gettime */)
            return shim_clock_gettime((int)a, (struct shim_ts *)b);
        if (n == 78 /* gettimeofday */)
            return shim_gettimeofday((struct shim_tv *)a, (void *)b);
        if (n == 162 /* nanosleep */)
            return shim_nanosleep((const struct shim_ts *)a, (struct shim_ts *)b);
    }
    return real(n, a, b, c, d, e, f, g);
}

/* The POSIX timers (librt): each one's GAME interval is kept, so a change of
 * speed can re-arm it - a periodic timer the kernel runs on its own would
 * otherwise go on at the speed it was set at. */
struct shim_its { struct shim_ts iv, val; };
#define WT_N 32
static struct { void *id; int clk, armed; long long g_iv; } wt[WT_N];
static int (*real_tset)(void *, int, const struct shim_its *, struct shim_its *);
static int (*real_tget)(void *, struct shim_its *);

static void wt_init(void)
{
    if (!real_tset) real_tset = dlsym(RTLD_NEXT, "timer_settime");
    if (!real_tget) real_tget = dlsym(RTLD_NEXT, "timer_gettime");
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
    if (!real) real = dlsym(RTLD_NEXT, "timer_create");
    r = real(clk, sev, id);
    if (r == 0 && id && (i = wt_find(*id, 1)) >= 0) wt[i].clk = clk;
    return r;
}

int shim_timer_delete(void *id) __asm__("timer_delete");
int shim_timer_delete(void *id)
{
    static int (*real)(void *);
    int i;
    if (!real) real = dlsym(RTLD_NEXT, "timer_delete");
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
    if (i >= 0 && nv) {
        wt[i].g_iv = ts_us(&nv->iv);
        wt[i].armed = nv->val.s || nv->val.ns;
    }
    if (!w_on || !nv || !pause_clock(clk)) return real_tset(id, flags, nv, ov);
    wt_scale(&nv->iv, &k.iv, 1000, w_k);
    if (!(nv->val.s || nv->val.ns)) {
        k.val = nv->val;                    /* zero: disarm, as asked */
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
    if (r == 0 && cur && w_on) {
        wt_scale(&cur->iv, &cur->iv, w_k, 1000);
        wt_scale(&cur->val, &cur->val, w_k, 1000);
    }
    return r;
}

/* Called by warp_poll, with the speed changed from `was` to `now`: every armed
 * timer gets what is left of its game time, and its game interval, at `now`. */
static void wt_rearm(unsigned was, unsigned now)
{
    int i;
    wt_init();
    if (!real_tset || !real_tget) return;
    for (i = 0; i < WT_N; i++) {
        struct shim_its cur, k;
        if (!wt[i].id || !wt[i].armed || !pause_clock(wt[i].clk)) continue;
        if (real_tget(wt[i].id, &cur) != 0) continue;
        if (!cur.val.s && !cur.val.ns) { wt[i].armed = 0; continue; }   /* spent */
        wt_scale(&cur.val, &k.val, was, now);
        us_ts(wt[i].g_iv * 1000LL / now, &k.iv);
        if (wt[i].g_iv && !k.iv.s && !k.iv.ns) k.iv.ns = 1000;
        real_tset(wt[i].id, 0, &k, 0);
    }
}

/* ---- libstdc++ read path ---------------------------------------------- *
 * cereal's loadBinary asks the streambuf for exactly 1 byte (the endianness
 * marker), so a 1-byte xsgetn is a distinctive signature. Hooking all three
 * layers says where the scene reads disappear:
 *   basic_filebuf::xsgetn  -> basic_filebuf::underflow -> __basic_file::xsgetn
 * and only the last one actually calls read()/fread().
 */
static int fb_xsgetn_calls, fb_underflow_calls, bf_xsgetn_calls;
static int fb_xsgetn_small;

/* Per-scene accounting keyed on the filebuf, which is the only handle common to
 * every layer: the ifstream ctor gives path -> rdbuf, cereal's reads arrive at
 * basic_filebuf::xsgetn(rdbuf, ...) and the disk reads at
 * __basic_file::xsgetn(rdbuf + 0x38, ...). Keying on the FILE* or the fd was
 * what made scene reads look like zero. */
#define SBMAX 64
struct sbent {
    void *rdbuf;
    unsigned long asked, fromdisk;
    unsigned int calls, fills;
    int verbose;
    long tid;               /* the thread that read it, taken on its first read */
    unsigned long seq;      /* sb_seq at its latest read */
    char path[176];
};
static struct sbent sbs[SBMAX];
static unsigned long sb_seq;

static struct sbent *sb_find(void *rdbuf, int off)
{
    int i;
    for (i = 0; i < SBMAX; i++)
        if (sbs[i].rdbuf && (char *)sbs[i].rdbuf + off == (char *)rdbuf)
            return &sbs[i];
    return 0;
}

static void sb_report(struct sbent *e)
{
    char b[300];
    snprintf(b, sizeof b,
             "[scenebytes] %8lu asked in %u calls, %8lu off disk in %u fills  %s\n",
             e->asked, e->calls, e->fromdisk, e->fills, e->path);
    logmsg(b);
}

/* Stack-allocated ifstreams reuse the same address for every scene, so flush
 * the previous tenant's totals when a new one claims the slot. */
static void sb_register(void *rdbuf, const char *path)
{
    int i;
    struct sbent *e = sb_find(rdbuf, 0);
    if (e) { sb_report(e); e->rdbuf = 0; }
    for (i = 0; i < SBMAX; i++) {
        if (!sbs[i].rdbuf) {
            sbs[i].rdbuf = rdbuf;
            sbs[i].asked = sbs[i].fromdisk = 0;
            sbs[i].calls = sbs[i].fills = 0;
            sbs[i].tid = 0;
            sbs[i].seq = 0;
            copystr(sbs[i].path, path, sizeof sbs[i].path);
            {   /* PAD_SCENE_VERBOSE=<substring of a scene path> dumps every
                 * field cereal pulls out of that one scene, which is how the
                 * 85-byte header gets decoded. */
                char *want = getenv("PAD_SCENE_VERBOSE");
                sbs[i].verbose = (want && *want && strstr(path, want)) ? 1 : 0;
                if (sbs[i].verbose) {
                    char b[240];
                    snprintf(b, sizeof b, "[hdr] === %s ===\n", path);
                    logmsg(b);
                    /* Ground truth: read the same file straight through the
                     * shim's own open()/read(), bypassing libstdc++ entirely. */
                    {
                        static const char hex[] = "0123456789abcdef";
                        long (*rd)(int, void *, unsigned long) = dlsym(RTLD_NEXT, "read");
                        unsigned char buf[16];
                        int fd2;
                        init();
                        fd2 = real_open(path, 0, 0);
                        if (fd2 >= 0 && rd) {
                            long got = rd(fd2, buf, sizeof buf);
                            char *p;
                            snprintf(b, sizeof b, "[hdr] SHIM-DIRECT read %ld : ", got);
                            p = b; while (*p) p++;
                            {
                                int k;
                                for (k = 0; k < got && k < 16; k++) {
                                    *p++ = hex[buf[k] >> 4];
                                    *p++ = hex[buf[k] & 15];
                                    *p++ = ' ';
                                }
                            }
                            *p++ = '\n'; *p = 0;
                            logmsg(b);
                        }
                        if (fd2 >= 0) {
                            int (*cl)(int) = dlsym(RTLD_NEXT, "close");
                            if (cl) cl(fd2);
                        }
                    }
                }
            }
            return;
        }
    }
}

int shim_fb_xsgetn(void *self, char *s, int n)
    __asm__("_ZNSt13basic_filebufIcSt11char_traitsIcEE6xsgetnEPci");
int shim_fb_xsgetn(void *self, char *s, int n)
{
    static int (*real)(void *, char *, int);
    static int budget = 20;
    int r;
    if (!real) real = dlsym(RTLD_NEXT, "_ZNSt13basic_filebufIcSt11char_traitsIcEE6xsgetnEPci");
    r = real(self, s, n);
    fb_xsgetn_calls++;
    {
        struct sbent *e = sb_find(self, 0);
        if (e && r > 0) {
            if (e->verbose) {
                static const char hex[] = "0123456789abcdef";
                char b[160], *p = b;
                int k;
                const char *pre = "[hdr]  +";
                while (*pre) *p++ = *pre++;
                p += 0; /* offset printed below via snprintf for clarity */
                snprintf(b, sizeof b, "[hdr]  +%-5lu n=%-3d ", e->asked, n);
                p = b;
                while (*p) p++;
                for (k = 0; k < r && k < 16; k++) {
                    *p++ = hex[(unsigned char)s[k] >> 4];
                    *p++ = hex[(unsigned char)s[k] & 15];
                    *p++ = ' ';
                }
                *p++ = ' ';
                for (k = 0; k < r && k < 16; k++)
                    *p++ = (s[k] >= 32 && s[k] < 127) ? s[k] : '.';
                *p++ = '\n';
                *p = 0;
                logmsg(b);
            }
            /* Which thread, once per scene (a gettid per read would be
             * thousands of syscalls per scene): a load reads its stream on
             * one thread, and a new ifstream re-registers with calls at 0. */
            if (!e->calls) e->tid = syscall(224);
            e->seq = ++sb_seq;
            e->asked += (unsigned long)r;
            e->calls++;
        }
    }
    if (n <= 8) {
        fb_xsgetn_small++;
        if (budget-- > 0) {
            char b[160];
            snprintf(b, sizeof b, "[fb] filebuf::xsgetn(this=%p, n=%d) -> %d\n", self, n, r);
            logmsg(b);
        }
    }
    return r;
}

int shim_fb_underflow(void *self)
    __asm__("_ZNSt13basic_filebufIcSt11char_traitsIcEE9underflowEv");
int shim_fb_underflow(void *self)
{
    static int (*real)(void *);
    static int budget = 20;
    int r;
    if (!real) real = dlsym(RTLD_NEXT, "_ZNSt13basic_filebufIcSt11char_traitsIcEE9underflowEv");
    r = real(self);
    fb_underflow_calls++;
    if (budget-- > 0) {
        char b[160];
        snprintf(b, sizeof b, "[fb] filebuf::underflow(this=%p) -> 0x%x\n", self, r);
        logmsg(b);
    }
    return r;
}

int shim_bf_xsgetn(void *self, char *s, int n)
    __asm__("_ZNSt12__basic_fileIcE6xsgetnEPci");
int shim_bf_xsgetn(void *self, char *s, int n)
{
    static int (*real)(void *, char *, int);
    static int budget = 20;
    int r;
    if (!real) real = dlsym(RTLD_NEXT, "_ZNSt12__basic_fileIcE6xsgetnEPci");
    r = real(self, s, n);
    bf_xsgetn_calls++;
    {
        struct sbent *e = sb_find(self, 0x38);
        if (e && r > 0) {
            if (e->verbose) {
                static const char hex[] = "0123456789abcdef";
                char b[160], *p;
                int k;
                snprintf(b, sizeof b, "[hdr] DISK n=%d -> %d : ", n, r);
                p = b; while (*p) p++;
                for (k = 0; k < r && k < 16; k++) {
                    *p++ = hex[(unsigned char)s[k] >> 4];
                    *p++ = hex[(unsigned char)s[k] & 15];
                    *p++ = ' ';
                }
                *p++ = '\n'; *p = 0;
                logmsg(b);
            }
            e->fromdisk += (unsigned long)r;
            e->fills++;
        }
    }
    if (budget-- > 0) {
        char b[160];
        snprintf(b, sizeof b, "[fb] __basic_file::xsgetn(this=%p, n=%d) -> %d\n", self, n, r);
        logmsg(b);
    }
    return r;
}

/* Each scene is opened and closed again with no read in between and no error
 * message, and the loader has __cxa_end_cleanup blocks, which is what a thrown
 * exception caught per scene looks like. __cxa_throw carries the type_info, so
 * the type name and (for anything deriving from std::runtime_error) the
 * message can both be printed here. */
/* A SCENE THE GAME COULD NOT READ, BY NAME (PAD-159). A user's run ended in
 *   terminate called after throwing an instance of 'cereal::Exception'
 *     what(): Error while trying to deserialize a polymorphic pointer.
 *             Could not find type id 993416120
 * and nothing in the log said WHICH of 194 scene.radium files it was, or
 * whether it was one PAD had written into his override set. cereal throws on
 * the thread that is reading the stream, so the scene this thread read last is
 * the one that broke, and `asked` is how far into it cereal got. Always said,
 * outside the [throw] budget below: the game throws other things first. */
static void scenefail_report(const char *msg)
{
    static int budget = 20;
    struct sbent *mine = 0, *any = 0;
    long me = syscall(224);
    char b[520];
    int i;
    if (budget-- <= 0) return;
    for (i = 0; i < SBMAX; i++) {
        struct sbent *e = &sbs[i];
        if (!e->rdbuf || !e->seq) continue;
        if (!any || e->seq > any->seq) any = e;
        if (e->tid == me && (!mine || e->seq > mine->seq)) mine = e;
    }
    if (mine)
        snprintf(b, sizeof b, "[scenefail] %s at byte %lu: %s\n",
                 mine->path, mine->asked, msg);
    else if (any)
        snprintf(b, sizeof b, "[scenefail] %s at byte %lu (read last, on "
                 "another thread): %s\n", any->path, any->asked, msg);
    else
        snprintf(b, sizeof b, "[scenefail] (no scene read yet): %s\n", msg);
    logmsg(b);
}

void shim_cxa_throw(void *obj, void *tinfo, void *dest) __asm__("__cxa_throw");
void shim_cxa_throw(void *obj, void *tinfo, void *dest)
{
    static void (*real_throw)(void *, void *, void *);
    static int budget = 6;
    if (!real_throw) real_throw = dlsym(RTLD_NEXT, "__cxa_throw");
    if (tinfo) {
        const char *name = *(const char **)((char *)tinfo + 4);
        if (name && strstr(name, "cereal")) {
            const char *m = obj ? *(const char **)((char *)obj + 4) : 0;
            scenefail_report(m > (const char *)0x10000 ? m : "");
        }
    }
    if (budget-- > 0) {
        char b[400];
        const char *name = "?";
        const char *msg = "";
        if (tinfo) {
            const char **np = (const char **)((char *)tinfo + 4);
            if (*np) name = *np;
        }
        /* std::runtime_error/logic_error keep a std::string right after the
         * vptr, and its data pointer is NUL-terminated. */
        if (obj) {
            const char *m = *(const char **)((char *)obj + 4);
            if (m > (const char *)0x10000) msg = m;
        }
        snprintf(b, sizeof b, "[throw] type=%s msg=\"%s\"\n", name, msg);
        logmsg(b);
        {
            unsigned long *w = (unsigned long *)__builtin_frame_address(0);
            int i, shown = 0;
            for (i = 0; i < 400 && shown < 8; i++) {
                unsigned long v = w[i];
                if (v > 0x16a00 && v < 0x5d3168 && (v & 3) == 0) {
                    snprintf(b, sizeof b, "[throw]   stack[%3d] = 0x%lx\n", i, v);
                    logmsg(b);
                    shown++;
                }
            }
        }
    }
    real_throw(obj, tinfo, dest);
}

/* 0x273bd8 is the return address of the operator new(372) inside 0x273bb8,
 * which only the "radium" branch of the loader reaches, and 0x4440bc that of
 * the operator new(52) in the caller. Seeing them proves how far the loader
 * actually gets. */
void *shim_op_new(unsigned long n) __asm__("_Znwj");
void *shim_op_new(unsigned long n)
{
    static void *(*real_new)(unsigned long);
    static int budget = 10;
    unsigned long ra = (unsigned long)__builtin_return_address(0);
    if (!real_new) real_new = dlsym(RTLD_NEXT, "_Znwj");
    if ((ra == 0x273bd8 || ra == 0x4440bc) && budget-- > 0) {
        char b[120];
        snprintf(b, sizeof b, "[new] %lu bytes from 0x%lx\n", n, ra);
        logmsg(b);
    }
    return real_new(n);
}

/* scene.radium is a cereal PortableBinaryInputArchive. The loader at 0x26aa58
 * picks a branch by comparing the file extension against "radium" and then
 * "json", building each literal with std::string(const char*, allocator).
 * 0x26aab8 is the return address of the "radium" construction and 0x26ac2c of
 * the "json" one, so seeing which fires says which branch the loader took
 * without needing a debugger. */
void *shim_string_ctor(void *self, const char *s, const void *a)
    __asm__("_ZNSsC1EPKcRKSaIcE");
void *shim_string_ctor(void *self, const char *s, const void *a)
{
    static void *(*real_ctor)(void *, const char *, const void *);
    static int budget = 40;
    unsigned long ra = (unsigned long)__builtin_return_address(0);
    if (!real_ctor) real_ctor = dlsym(RTLD_NEXT, "_ZNSsC1EPKcRKSaIcE");
    if (ra >= 0x26aa58 && ra <= 0x26ad00 && budget-- > 0) {
        char b[160];
        snprintf(b, sizeof b, "[branch] loader compares against \"%s\" (ra=0x%lx)\n",
                 s ? s : "?", ra);
        logmsg(b);
    }
    strwatch_hit("strctor", s, ra);
    return real_ctor(self, s, a);
}

/* The scene loader's very first act is `if (stream.rdstate() != 0) return ""`,
 * so a stream that opened at the OS level but is not in goodbit state loads
 * nothing and reports no error. Interposing the ifstream constructor is the
 * only way to see that state: read it back out of the basic_ios subobject the
 * same way the game does (vtable[-3] is the virtual-base offset, and
 * _M_streambuf_state sits 20 bytes into ios_base). */
void *shim_ifstream_ctor(void *self, void *str, int mode)
    __asm__("_ZNSt14basic_ifstreamIcSt11char_traitsIcEEC1ERKSsSt13_Ios_Openmode");
void *shim_ifstream_ctor(void *self, void *str, int mode)
{
    static void *(*real_ctor)(void *, void *, int);
    static int budget = 250;
    void *r;
    if (!real_ctor)
        real_ctor = dlsym(RTLD_NEXT,
            "_ZNSt14basic_ifstreamIcSt11char_traitsIcEEC1ERKSsSt13_Ios_Openmode");
    r = real_ctor(self, str, mode);
    {
        const char *path = str ? *(const char **)str : 0;
        if (path && strstr(path, ".radium") && budget-- > 0) {
            char b[300];
            char *vptr = *(char **)self;
            long vbase = *(long *)(vptr - 12);
            char *ios = (char *)self + vbase;
            /* _M_streambuf sits 120 bytes into basic_ios - the offset the game
             * itself uses at 0x273188 to reach rdbuf(). If it does not point
             * into this ifstream object, the archive is not reading the file. */
            snprintf(b, sizeof b,
                     "[ifs] mode=%d rdstate=%d self=%p rdbuf=%p (self+%d)  %s\n",
                     mode, *(int *)(ios + 20), self, *(void **)(ios + 120),
                     (int)((char *)*(void **)(ios + 120) - (char *)self), path);
            logmsg(b);
        }
        if (path && strstr(path, ".radium")) {
            char *vptr = *(char **)self;
            char *ios = (char *)self + *(long *)(vptr - 12);
            sb_register(*(void **)(ios + 120), path);
        }
    }
    return r;
}

/* stdio, not read(): glibc's fopen64/fread reach the kernel through internal
 * calls that LD_PRELOAD cannot see, so the byte counts have to be taken at the
 * stdio layer. */
unsigned long shim_fread(void *p, unsigned long sz, unsigned long n, void *f) __asm__("fread");
unsigned long shim_fread(void *p, unsigned long sz, unsigned long n, void *f)
{
    static unsigned long (*real_fread)(void *, unsigned long, unsigned long, void *);
    unsigned long r;
    struct scenef *s;
    if (!real_fread) real_fread = dlsym(RTLD_NEXT, "fread");
    r = real_fread(p, sz, n, f);
    if ((s = scene_find(f)) != 0) { s->bytes += r * sz; s->reads++; }
    val_probe("fread", (unsigned long)__builtin_return_address(0), sz, n, r);
    {
        static int budget = 25;
        if (budget-- > 0) {
            char b[160];
            snprintf(b, sizeof b, "[fread] FILE*=%p sz=%lu n=%lu -> %lu from 0x%lx\n",
                     f, sz, n, r, (unsigned long)__builtin_return_address(0));
            logmsg(b);
        }
    }
    return r;
}

int shim_fseek(void *f, long off, int wh) __asm__("fseek");
int shim_fseek(void *f, long off, int wh)
{
    static int (*real_fseek)(void *, long, int);
    struct scenef *s;
    if (!real_fseek) real_fseek = dlsym(RTLD_NEXT, "fseek");
    if ((s = scene_find(f)) != 0) s->seeks++;
    val_probe("fseek", (unsigned long)__builtin_return_address(0),
              (unsigned long)off, (unsigned long)wh, 0);
    return real_fseek(f, off, wh);
}

long shim_ftell(void *f) __asm__("ftell");
long shim_ftell(void *f)
{
    static long (*real_ftell)(void *);
    long r;
    if (!real_ftell) real_ftell = dlsym(RTLD_NEXT, "ftell");
    r = real_ftell(f);
    val_probe("ftell", (unsigned long)__builtin_return_address(0), 0, 0,
              (unsigned long)r);
    return r;
}

int shim_fseeko64(void *f, long long off, int wh) __asm__("fseeko64");
int shim_fseeko64(void *f, long long off, int wh)
{
    static int (*real_fseeko64)(void *, long long, int);
    struct scenef *s;
    if (!real_fseeko64) real_fseeko64 = dlsym(RTLD_NEXT, "fseeko64");
    if ((s = scene_find(f)) != 0) s->seeks++;
    return real_fseeko64(f, off, wh);
}

int shim_fclose(void *f) __asm__("fclose");
int shim_fclose(void *f)
{
    static int (*real_fclose)(void *);
    struct scenef *s = scene_find(f);
    if (!real_fclose) real_fclose = dlsym(RTLD_NEXT, "fclose");
    if (s) {
        if (scene_budget-- > 0) {
            char b[300];
            snprintf(b, sizeof b, "[scene] %8lu bytes  %u reads  %u seeks  from 0x%lx  %s\n",
                     s->bytes, s->reads, s->seeks, s->ra, s->path);
            logmsg(b);
        }
        s->f = 0;
    }
    return real_fclose(f);
}

/* The boot step at 0x4f0720 waits for a readiness flag with usleep(250000) in
 * a 480-iteration loop (2 minutes) before it gives up and shows the UI anyway.
 * Seeing that loop run to exhaustion is the difference between "scenes are
 * still loading" and "scene loading never completes". */
/* ★ ITEM 52: THE TWO NODE-BUS SLEEP SITES ARE RECOGNISED BY SHAPE, NOT BY
 * ADDRESS. Both substitutions below (recovery 5 ms pair -> 250 us, reset
 * 2 s -> 1 s) used to key on Godzilla Pro 1.15.0 return addresses
 * (0x59eb94, 0x1d6ec4). On stranger_things the same code lives at 0x4eb5cc
 * and 0x204f5c, the literals matched nothing, and BOTH sleeps ran at the
 * game's own full length - measured 2026-08-18: ST's node-bus service loop
 * ran ONE pass every 3.3 s against godzilla's ~100 Hz tick, every switch
 * closure waited 0.5-2.9 s for its node's scan, and a 113 ms tap read as
 * seconds of hold. The pass itself took 1 ms; the other 3.3 s were these
 * two sleeps at their real-hardware lengths, paid on every failed exchange
 * (ST re-asks its absent node 4 every pass) and every bus reset.
 *
 * The recognisers read the CALLER'S CODE at the return address, which is the
 * same on every title because it is the same source:
 *
 *   recovery  ...; bl X(port,1); mov r0,#5000; bl usleep      <- ra here:
 *             ldr r0,[r4]; mov r1,#0; bl X(port,0); mov r0,#5000; b usleep
 *             so at ra: `ldr r0,[r4]` (e5940000) then `mov r1,#0` (e3a01000)
 *             and the sleep is 5000. The tail-call twin is caught by `armed`
 *             exactly as before.
 *   reset     bl X(assert); movw/movt r0,#2000000; bl usleep   <- ra here:
 *             <release arg>; bl X(release) - so at ra: `mov r0, r5`
 *             (e1a00005, stranger_things) or `mov r0, #1` (e3a00001,
 *             godzilla) followed by a `bl` (top byte 0xeb), sleep 2000000.
 *
 * Verified against both disassemblies (godzilla 0x59eb94 = e5940000
 * e3a01000, 0x1d6ec4 = e3a00001 eb0f35a5; ST 0x4eb5ec = e5940000 e3a01000,
 * 0x204f60 = e1a00005 eb0baf91), so the labelled example keeps exactly the
 * timings it was tuned to. Reads are
 * addr_readable-guarded because a return address into a library that faults
 * would be a crash in usleep. */
static int addr_readable(const void *p);   /* defined with the fault reporter */
static int nb_sleep_site_recover(unsigned long ra)
{
    const unsigned *p = (const unsigned *)ra;
    if (ra < 0x8000ul || ra >= 0x02000000ul) return 0;   /* game image only */
    if (!addr_readable(p) || !addr_readable(p + 1)) return 0;
    return p[0] == 0xe5940000u && p[1] == 0xe3a01000u;
}
static int nb_sleep_site_reset(unsigned long ra)
{
    const unsigned *p = (const unsigned *)ra;
    if (ra < 0x8000ul || ra >= 0x02000000ul) return 0;
    if (!addr_readable(p) || !addr_readable(p + 1)) return 0;
    /* the release argument is `mov r0, r5` on stranger_things and
     * `mov r0, #1` on godzilla - both then `bl` the release */
    return (p[0] == 0xe1a00005u || p[0] == 0xe3a00001u) && (p[1] >> 24) == 0xebu;
}

int shim_usleep(unsigned int us) __asm__("usleep");
int shim_usleep(unsigned int us)
{
    static int (*real_usleep)(unsigned int);
    static unsigned int n;
    if (!real_usleep) real_usleep = dlsym(RTLD_NEXT, "usleep");
    /* 0x4f09a0 is the return address of the usleep(64000) issued at 0x4f099c
     * (0x4f0998 is the mov that sets up its argument), the
     * last thing the boot step does before dispatch(96) and the UI bring-up.
     * Stretching just that one call hands the scene loader thread as much time
     * as it wants, which separates "the load queue is empty" from "the main
     * thread simply wins the race". PAD_BOOT_DELAY=<seconds>. */
    if ((unsigned long)__builtin_return_address(0) == 0x4f09a0) {
        char *d = getenv("PAD_BOOT_DELAY");
        char m[96];
        snprintf(m, sizeof m, "[boot] reached 0x4f0998 usleep(%u); PAD_BOOT_DELAY=%s\n",
                 us, d ? d : "(unset)");
        logmsg(m);
        if (d) {
            int secs = 0, i;
            char b[96];
            for (i = 0; d[i] >= '0' && d[i] <= '9'; i++) secs = secs * 10 + (d[i] - '0');
            snprintf(b, sizeof b, "[sleep] boot hold: %d s before UI bring-up\n", secs);
            logmsg(b);
            for (i = 0; i < secs * 2; i++) real_usleep(500000);
        }
    }
    pad_peek_tick();   /* PAD_PEEK - the periodic site every thread passes through */
    {
        unsigned long ra = (unsigned long)__builtin_return_address(0);
        n++;
        if (n <= 40 || (n % 500) == 0) {
            char b[128];
            snprintf(b, sizeof b, "[sleep] #%u usleep(%u) from 0x%lx\n", n, us, ra);
            logmsg(b);
        }
        /* PAD_SLEEP_CENSUS=<n> - every n sleeps, print total time asked for per
         * call site. The 1-in-500 sampling above is fine for "who sleeps at all"
         * and useless for "where does the boot go": a site called 15000 times
         * for 1 ms costs more than one called 10 times for 200 ms, and sampling
         * ranks them the wrong way round. Totals, not samples. */
        {
            static struct { unsigned long ra; unsigned us; unsigned long n, total; } cs[24];
            static int ncs, every = -1;
            int i;
            if (every < 0) {
                const char *e = getenv("PAD_SLEEP_CENSUS");
                every = 0;
                if (e && *e) { while (*e >= '0' && *e <= '9') every = every * 10 + (*e++ - '0'); }
            }
            if (every > 0) {
                for (i = 0; i < ncs; i++) if (cs[i].ra == ra && cs[i].us == us) break;
                if (i == ncs && ncs < (int)(sizeof cs / sizeof cs[0])) {
                    cs[ncs].ra = ra; cs[ncs].us = us; ncs++;
                }
                if (i < (int)(sizeof cs / sizeof cs[0])) {
                    cs[i].n++;
                    cs[i].total += us;
                }
                if ((n % (unsigned)every) == 0) {
                    char b[160];
                    /* ASKED FOR, not slept. This census runs BEFORE the two
                     * substitutions below, on purpose: it has to keep showing
                     * the game's own timing so a site stays comparable across
                     * runs with and without them. A line reading
                     * "usleep(2000000) x 6 = 12000 ms" with PAD_NB_RESET_US at
                     * its default means 6 resets that actually slept 0.6 s. */
                    logmsg("[slpcensus] --- total microseconds ASKED FOR (pre-substitution) ---\n");
                    for (i = 0; i < ncs; i++) {
                        snprintf(b, sizeof b,
                                 "[slpcensus] 0x%08lx usleep(%7u) x %-7lu = %lu ms\n",
                                 cs[i].ra, cs[i].us, cs[i].n, cs[i].total / 1000ul);
                        logmsg(b);
                    }
                }
            }
        }
        /* THE NODE BUS RECOVERY SLEEP - the single biggest cost of booting.
         *
         * 0x59eb74 is the exchange wrapper's recovery path, run after a failed
         * exchange, and it is two 5 ms sleeps around a line-state toggle:
         *
         *     59eb88  bl 5a7ba0(port, 1)      ; assert
         *     59eb90  bl usleep(5000)         ; <- return address 0x59eb94
         *     59eb9c  bl 5a7ba0(port, 0)      ; release
         *     59eba8  b  usleep(5000)         ; TAIL CALL, so its return
         *                                     ;   address is the CALLER's
         *
         * On a real machine that is a physical RS485 bus settling. Here there is
         * no bus: the shim answers out of memory, instantly. Every failed
         * exchange therefore buys 10 ms of pure wall clock for nothing, and the
         * boot spends ~1520 of them on node 2 alone - the board a Godzilla Pro
         * does not have and which can never answer.
         *
         * The second sleep is a TAIL CALL, so it cannot be recognised by its
         * return address - that address belongs to whoever called 0x59eb74.
         * `armed` carries the recognition across the pair instead. The node bus
         * lives on one dedicated thread so the pair is not interleaved; if two
         * threads ever did land here at once the only consequence is one extra
         * 5 ms sleep somewhere being shortened, which is the same class of
         * change as the intended one.
         *
         * PAD_NB_RECOVER_US=<us> sets the replacement (default 250).
         * PAD_NB_RECOVER_US=5000 restores the game's own timing exactly. */
        {
            static int rec_us = -1;
            static int armed;
            if (rec_us < 0) {
                const char *e = getenv("PAD_NB_RECOVER_US");
                rec_us = 250;
                if (e && *e) {
                    int v = 0;
                    while (*e >= '0' && *e <= '9') v = v * 10 + (*e++ - '0');
                    rec_us = v;
                }
            }
            if (us == 5000 && (nb_sleep_site_recover(ra) || armed)) {
                armed = nb_sleep_site_recover(ra);
                if (rec_us < (int)us) us = (unsigned int)rec_us;
            } else {
                armed = 0;
            }
        }

        /* THE NODE BUS RESET PULSE - the other half, and the bigger half.
         *
         * 0x1d6e98(ms) is a broadcast bus reset:
         *
         *     1d6ea8  bl 5a4564(0)            ; assert - frame {.., 7, 1, 0, 0}
         *     1d6ec0  bl usleep(2000000)      ; <- return address 0x1d6ec4
         *     1d6ec8  bl 5a4564(1)            ; release
         *     1d6ee4  b  usleep(ms * 1000)    ; caller's own settle time
         *
         * TWO WHOLE SECONDS, and its three callers - 0x1d73b4, 0x1d7474 and
         * 0x1d7510 - are all inside bring-up 0x1d734c and its 5-pass retry loop,
         * i.e. squarely on the critical path. Measured with PAD_SLEEP_CENSUS:
         * five calls, 10.0 s of the boot, the single largest item.
         *
         * On a real machine that is a node board actually rebooting and needing
         * time to come back. Here the "boards" are a few hundred bytes in this
         * process and are back before the call returns.
         *
         * PAD_NB_RESET_US=<us> sets the replacement. PAD_NB_RESET_US=2000000
         * restores the game's own timing exactly.
         *
         * DEFAULT 1000000 (1 s), AND THE VALUE IS LOAD-BEARING FOR THE SOUND,
         * not just for the clock. At 0.1 s the boot buzzes: the mixer voice
         * underruns and restarts ~15 times a second for seven seconds - see
         * "ONE SOUND STUTTERING" in the handoff. Measured, restarts of that
         * voice against time-to-attract:
         *
         *     0.1 s  -> 118 restarts, buzz to 10.8 s,  boot 14.5 s
         *     0.5 s  -> 135 restarts, buzz to 11.5 s   (WORSE - it is a race)
         *     1.0 s  ->   3 restarts, buzz to  3.9 s,  boot 14.5 s   <- default
         *     2.0 s  ->  17 restarts, buzz to  4.8 s,  boot 21.8 s
         *
         * 1 s costs NOTHING in boot time - these sleeps overlap the node 2 retry
         * storm instead of extending the critical path - and it is the whole
         * difference between a boot that sounds broken and one that does not.
         * Three consecutive runs at 1 s gave 3 restarts every time.
         *
         * DO NOT "optimise" this back down without re-running the restart count.
         * 0.5 s being worse than 0.1 s is the warning: this is not monotonic,
         * it is a race between the audio producer catching up and the next burst
         * of bring-up work.
         *
         * It is also deliberately not 0: the reset is a real protocol step, the
         * boards' own state is torn down and rebuilt around it, and there is no
         * reason to find out the hard way what needs a non-zero gap. */
        {
            static int rst_us = -1;
            if (rst_us < 0) {
                const char *e = getenv("PAD_NB_RESET_US");
                rst_us = 1000000;
                if (e && *e) {
                    int v = 0;
                    while (*e >= '0' && *e <= '9') v = v * 10 + (*e++ - '0');
                    rst_us = v;
                }
            }
            if (us == 2000000 && nb_sleep_site_reset(ra) && rst_us < (int)us)
                us = (unsigned int)rst_us;
        }
    }
    if (!us) return 0;
    warp_poll();
    if (w_on) return warp_sleep((long long)us, 0);   /* PAD-484: at speed */
    return real_usleep(us);
}

/* ★ A printf GIVEN TEXT WHERE A %s POINTER BELONGS NO LONGER KILLS THE RUN
 * (sword_of_rage_le 1.18.0, David's sweep, 2026-09-06).
 *
 * The crash: SIGSEGV in strlen() under libc's vfprintf(), r0 = 0x2e312f31 -
 * the BYTES "1/1." - the game handed a %s conversion four characters of text
 * where a pointer to text belonged, about 40 s in, right after the node bus
 * address scan ended and the audio restarted. Two 2-minute re-runs did not
 * repeat it: the argument is garbage (uninitialised, or a stale stack slot),
 * and garbage USUALLY points at something readable, so the same printf
 * usually prints junk and lives. The machine rolls the same dice.
 *
 * So the printf family is interposed here and every %s argument is checked
 * against readable memory before the real function runs. A bad one REFUSES
 * the whole message and logs the format string, the pointer's bytes as text
 * and the caller (lr) - which is also the evidence this crash needed, and
 * which no stack walk under vfprintf's 1200-byte frame could supply. All
 * else passes through untouched: a form this walker does not speak
 * (positional %1$s, %n, wide %ls) passes too, exactly as before. Refusing is
 * only ever done on a pointer PROVEN unreadable. PAD_PRINTF_GUARD=0 = off. */
extern void *stdout;

static int pf_guard_on(void)
{
    static int on = -1;
    if (on < 0) {
        const char *e = getenv("PAD_PRINTF_GUARD");
        on = !(e && e[0] == '0' && !e[1]);
    }
    return on;
}

/* Walk the conversions, consuming a COPY of the arguments by type, so the %s
 * pointers can be inspected without disturbing the real call. 1 = every %s
 * readable, 0 = one is not (*bad = it, spec = its conversion text), -1 = a
 * form not walked (the caller trusts the format). ARM EABI: int and long are
 * 32 bits, long long and double 64 and 8-aligned - va_arg does the aligning,
 * which is why the walk must consume every argument, not only the strings. */
static int pf_args_ok(const char *fmt, va_list ap, unsigned long *bad,
                      char *spec, int specsz)
{
    va_list cp;
    const char *p;
    int r = 1;
    va_copy(cp, ap);
    for (p = fmt; *p && r == 1; p++) {
        const char *start;
        int ll = 0, ldbl = 0, lflag = 0, done = 0;
        if (*p != '%') continue;
        start = p++;
        if (*p == '%') continue;
        while (*p == '-' || *p == '+' || *p == ' ' || *p == '#' || *p == '0'
               || *p == '\'') p++;
        if (*p == '*') { (void)va_arg(cp, int); p++; }
        else while (*p >= '0' && *p <= '9') p++;
        if (*p == '$') { r = -1; break; }
        if (*p == '.') {
            p++;
            if (*p == '*') { (void)va_arg(cp, int); p++; }
            else while (*p >= '0' && *p <= '9') p++;
        }
        while (!done) {
            switch (*p) {
            case 'h': p++; break;
            case 'l': if (++lflag >= 2) ll = 1; p++; break;
            case 'q': case 'j': ll = 1; p++; break;
            case 'L': ldbl = 1; p++; break;
            case 'z': case 't': p++; break;
            default: done = 1;
            }
        }
        switch (*p) {
        case 'd': case 'i': case 'u': case 'x': case 'X': case 'o': case 'c':
            if (ll) (void)va_arg(cp, long long); else (void)va_arg(cp, int);
            break;
        case 'f': case 'F': case 'e': case 'E': case 'g': case 'G':
        case 'a': case 'A':
            if (ldbl) (void)va_arg(cp, long double); else (void)va_arg(cp, double);
            break;
        case 'p': (void)va_arg(cp, void *); break;
        case 'm': break;                       /* strerror(errno): no argument */
        case 's': {
            const char *str = va_arg(cp, const char *);
            if (lflag) { r = -1; break; }      /* %ls is wide: not walked */
            if (str && !addr_readable(str)) {
                int k = 0;
                *bad = (unsigned long)str;
                while (start + k <= p && k < specsz - 1) { spec[k] = start[k]; k++; }
                spec[k] = 0;
                r = 0;
            }
            break; }
        default: r = -1; break;   /* %n, %C, %S, a dangling % - not walked */
        }
        if (!*p) break;
    }
    va_end(cp);
    return r;
}

/* Three lines per format, then silence, so a message the game raises every
 * frame cannot flood the log; the last line of the three says so. */
static void pf_refuse(const char *who, const char *fmt, unsigned long bad,
                      const char *spec, unsigned long ra)
{
    static const char *seen[24];
    static int hits[24], nseen;
    char b[448], t[5];
    int i, k = -1;
    for (i = 0; i < nseen; i++) if (seen[i] == fmt) { k = i; break; }
    if (k < 0) {
        if (nseen >= 24) return;
        k = nseen++;
        seen[k] = fmt;
    }
    if (++hits[k] > 3) return;
    for (i = 0; i < 4; i++) {
        unsigned c = (unsigned)(bad >> (8 * i)) & 0xffu;
        t[i] = (c >= 0x20 && c < 0x7f) ? (char)c : '.';
    }
    t[4] = 0;
    snprintf(b, sizeof b,
             "[printf] REFUSED a %.12s whose %.14s argument is not a pointer: "
             "0x%08lx = the bytes \"%s\" - format \"%.140s\" from lr=0x%lx"
             " (the message is dropped; the machine would crash or print junk)%s\n",
             who, spec, bad, t, fmt, ra,
             hits[k] == 3 ? " - last report for this format" : "");
    logmsg(b);
}

int shim_vfprintf(void *fp, const char *f, va_list ap) __asm__("vfprintf");
int shim_vfprintf(void *fp, const char *f, va_list ap)
{
    static int (*real_vfprintf)(void *, const char *, va_list);
    unsigned long bad = 0; char spec[16];
    if (!real_vfprintf) real_vfprintf = dlsym(RTLD_NEXT, "vfprintf");
    if (pf_guard_on() && pf_args_ok(f, ap, &bad, spec, sizeof spec) == 0) {
        pf_refuse("vfprintf", f, bad, spec, (unsigned long)__builtin_return_address(0));
        return 0;
    }
    return real_vfprintf(fp, f, ap);
}

int shim_vprintf(const char *f, va_list ap) __asm__("vprintf");
int shim_vprintf(const char *f, va_list ap)
{
    static int (*real_vfprintf)(void *, const char *, va_list);
    unsigned long bad = 0; char spec[16];
    if (!real_vfprintf) real_vfprintf = dlsym(RTLD_NEXT, "vfprintf");
    if (pf_guard_on() && pf_args_ok(f, ap, &bad, spec, sizeof spec) == 0) {
        pf_refuse("vprintf", f, bad, spec, (unsigned long)__builtin_return_address(0));
        return 0;
    }
    return real_vfprintf(stdout, f, ap);
}

int shim_printf(const char *f, ...) __asm__("printf");
int shim_printf(const char *f, ...)
{
    static int (*real_vfprintf)(void *, const char *, va_list);
    unsigned long bad = 0; char spec[16];
    va_list ap; int r;
    if (!real_vfprintf) real_vfprintf = dlsym(RTLD_NEXT, "vfprintf");
    va_start(ap, f);
    if (pf_guard_on() && pf_args_ok(f, ap, &bad, spec, sizeof spec) == 0) {
        pf_refuse("printf", f, bad, spec, (unsigned long)__builtin_return_address(0));
        r = 0;
    } else
        r = real_vfprintf(stdout, f, ap);
    va_end(ap);
    return r;
}

int shim_fprintf(void *fp, const char *f, ...) __asm__("fprintf");
int shim_fprintf(void *fp, const char *f, ...)
{
    static int (*real_vfprintf)(void *, const char *, va_list);
    unsigned long bad = 0; char spec[16];
    va_list ap; int r;
    if (!real_vfprintf) real_vfprintf = dlsym(RTLD_NEXT, "vfprintf");
    va_start(ap, f);
    if (pf_guard_on() && pf_args_ok(f, ap, &bad, spec, sizeof spec) == 0) {
        pf_refuse("fprintf", f, bad, spec, (unsigned long)__builtin_return_address(0));
        r = 0;
    } else
        r = real_vfprintf(fp, f, ap);
    va_end(ap);
    return r;
}

/* The six validation messages are printf format strings (#4/#5 carry two
 * numbers, #6 three), so whoever raises them almost certainly formats them.
 * The game imports snprintf and vsnprintf; its own sprintf at 0x1c2a4 is local
 * code but reaches vsnprintf through the PLT, so both routes land here. Both
 * also carry the %s guard above: a refused message leaves an EMPTY string. */
int shim_vsnprintf(char *b, unsigned long n, const char *f, va_list ap) __asm__("vsnprintf");
int shim_vsnprintf(char *b, unsigned long n, const char *f, va_list ap)
{
    static int (*real_vsnprintf)(char *, unsigned long, const char *, va_list);
    unsigned long bad = 0; char spec[16];
    if (!real_vsnprintf) real_vsnprintf = dlsym(RTLD_NEXT, "vsnprintf");
    strwatch_hit("vsnprf", f, (unsigned long)__builtin_return_address(0));
    if (pf_guard_on() && pf_args_ok(f, ap, &bad, spec, sizeof spec) == 0) {
        pf_refuse("vsnprintf", f, bad, spec, (unsigned long)__builtin_return_address(0));
        if (n) b[0] = 0;
        return 0;
    }
    return real_vsnprintf(b, n, f, ap);
}

int shim_snprintf(char *b, unsigned long n, const char *f, ...) __asm__("snprintf");
int shim_snprintf(char *b, unsigned long n, const char *f, ...)
{
    static int (*real_vsnprintf)(char *, unsigned long, const char *, va_list);
    unsigned long bad = 0; char spec[16];
    va_list ap; int r;
    if (!real_vsnprintf) real_vsnprintf = dlsym(RTLD_NEXT, "vsnprintf");
    strwatch_hit("snprf", f, (unsigned long)__builtin_return_address(0));
    va_start(ap, f);
    if (pf_guard_on() && pf_args_ok(f, ap, &bad, spec, sizeof spec) == 0) {
        pf_refuse("snprintf", f, bad, spec, (unsigned long)__builtin_return_address(0));
        if (n) b[0] = 0;
        r = 0;
    } else
        r = real_vsnprintf(b, n, f, ap);
    va_end(ap);
    return r;
}

/* ---- /dev/mxc_vpu mmap: the i.MX6 VPU's shared control block ------------
 *
 * The boot video is the first thing that ever exercised the hardware decoder,
 * and it faults immediately: pc = libpthread+0x91c4 with r0 = 0, which is
 * `pthread_mutex_timedlock(NULL)` at its very first instruction
 * (`ldr ip, [r0, #12]`). The only importer of that symbol in the whole rootfs
 * is usr/lib/libvpu.so.4, so the caller is Freescale's VPU userspace library
 * taking the lock on its shared semaphore block - a block it gets by mmap()ing
 * the VPU device. With no interposer, that mmap fails and the semaphore
 * pointer is NULL.
 *
 * Handing it an anonymous zeroed mapping is the right shape rather than a
 * dodge: a zero-filled pthread_mutex_t IS a valid default-initialised mutex on
 * glibc, so the lock succeeds instead of faulting, and every other field the
 * library reads reads as zero rather than as a wild address.
 *
 * This does NOT make the VPU decode anything. It clears one null and lets the
 * failure move to wherever the library actually needs real hardware.
 * PAD_VPU_MMAP=0 turns it off to get the old behaviour back for comparison. */
static void *(*real_mmap)(void *, unsigned long, int, int, int, long);
static void *(*real_mmap64)(void *, unsigned long, int, int, int, long long);

static void *vpu_anon(unsigned long len)
{
    void *r;
    char b[140];
    if (!real_mmap) real_mmap = dlsym(RTLD_NEXT, "mmap");
    if (!real_mmap) return (void *)-1;
    /* PROT_READ|PROT_WRITE, MAP_PRIVATE|MAP_ANONYMOUS */
    r = real_mmap(0, len, 1 | 2, 0x02 | 0x20, -1, 0);
    {
        static int budget = 6;
        if (budget > 0) {
            budget--;
            snprintf(b, sizeof b, "[vpu] anonymous mmap len=%lu -> %p\n", len, r);
            logmsg(b);
        }
    }
    return r;
}

static int vpu_mmap_on(void)
{
    static int on = -1;
    if (on == -1) { char *q = getenv("PAD_VPU_MMAP"); on = !(q && *q == '0'); }
    return on;
}

void *shim_mmap(void *a, unsigned long len, int prot, int flags, int fd, long off) __asm__("mmap");
void *shim_mmap(void *a, unsigned long len, int prot, int flags, int fd, long off)
{
    init();
    if (fd >= 0 && fd < MAXFD && faked[fd] == 'V' && vpu_mmap_on())
        return vpu_anon(len);
    if (!real_mmap) real_mmap = dlsym(RTLD_NEXT, "mmap");
    return real_mmap(a, len, prot, flags, fd, off);
}

void *shim_mmap64(void *a, unsigned long len, int prot, int flags, int fd, long long off) __asm__("mmap64");
void *shim_mmap64(void *a, unsigned long len, int prot, int flags, int fd, long long off)
{
    init();
    if (fd >= 0 && fd < MAXFD && faked[fd] == 'V' && vpu_mmap_on())
        return vpu_anon(len);
    if (!real_mmap64) real_mmap64 = dlsym(RTLD_NEXT, "mmap64");
    if (real_mmap64) return real_mmap64(a, len, prot, flags, fd, off);
    if (!real_mmap) real_mmap = dlsym(RTLD_NEXT, "mmap");
    return real_mmap(a, len, prot, flags, fd, (long)off);
}

int shim_open(const char *path, int flags, ...) __asm__("open");
int shim_open(const char *path, int flags, ...)
{
    va_list ap; int m; int fd;
    unsigned long t0;
    init();
    va_start(ap, flags); m = va_arg(ap, int); va_end(ap);
    t0 = pad_ms();
    fd = real_open(path, flags, m);
    openlog(path, fd >= 0, (unsigned long)__builtin_return_address(0),
            pad_ms() - t0);
    if (path && strstr(path, "radium") && radium_trace-- > 0) {
        char b[200];
        snprintf(b, sizeof b, "[trace] open(%s) called from 0x%lx\n",
                 path, (unsigned long)__builtin_return_address(0));
        logmsg(b);
    }
    note(fd, path);
    return fd;
}

int shim_open64(const char *path, int flags, ...) __asm__("open64");
int shim_open64(const char *path, int flags, ...)
{
    va_list ap; int m; int fd;
    unsigned long t0;
    init();
    va_start(ap, flags); m = va_arg(ap, int); va_end(ap);
    t0 = pad_ms();
    fd = real_open64 ? real_open64(path, flags, m) : real_open(path, flags, m);
    openlog(path, fd >= 0, (unsigned long)__builtin_return_address(0),
            pad_ms() - t0);
    if (path && strstr(path, "radium") && radium_trace-- > 0) {
        char b[200];
        snprintf(b, sizeof b, "[trace] open64(%s) called from 0x%lx\n",
                 path, (unsigned long)__builtin_return_address(0));
        logmsg(b);
    }
    note(fd, path);
    return fd;
}

/* The game runs its game-loop threads at SCHED_RR. An unprivileged host user
 * cannot grant real-time priority, and the failure is fatal (error 229). */
int shim_sched_setscheduler(int pid, int policy, const void *p) __asm__("sched_setscheduler");
int shim_sched_setscheduler(int pid, int policy, const void *p)
{
    (void)pid; (void)policy; (void)p;
    return 0;
}

int shim_pthread_setschedparam(unsigned long t, int policy, const void *p) __asm__("pthread_setschedparam");
int shim_pthread_setschedparam(unsigned long t, int policy, const void *p)
{
    (void)t; (void)policy; (void)p;
    return 0;
}

/* Threads are requested with an explicit SCHED_RR policy, which glibc applies
 * from inside pthread_create through a non-interposable internal call. Forcing
 * the attribute back to PTHREAD_INHERIT_SCHED (0) stops it from trying, while
 * leaving the policy the caller set visible to its own sanity checks. */
static int (*real_pthread_create)(unsigned long *, void *, void *(*)(void *), void *);
static int (*real_attr_setinheritsched)(void *, int);

#define THMAX 128
static struct { void *(*fn)(void *); void *arg; int id; } thslot[THMAX];

/* ---- IS THIS ABSOLUTE ADDRESS MAPPED? -----------------------------------
 *
 * Every hard-coded address in this shim came out of ONE title's binary, and in
 * another title's it is very likely not mapped at all. Dereferencing one does
 * not produce a wrong answer, it kills the process - and it did: the first
 * attempt to boot a second title (TMNT 1.59) died at 0.06 s inside the shim's
 * own [thread] log line, because that line prints the audio gate byte from
 * 0x7acb54 and TMNT's image ends around 0x6e8000. The crash looked like a
 * threading bug and was a printf.
 *
 * write() to /dev/null returns EFAULT for an unreadable buffer rather than
 * faulting, so this asks the kernel instead of assuming. The result is cached
 * for the last address asked about, which is enough: these are asked per thread
 * start and per log line, always about the same one or two addresses.
 *
 * ANY new absolute address in this file must go through here.
 *
 * ★★★ AND THE ONE-ADDRESS CACHE IS FINE UNTIL SOMETHING SCANS, at which point
 * it is a catastrophe, which is what it turned out to be for stranger_things.
 * sw_find_table() walks every writable region of the guest at a 4-BYTE step and
 * asks about `e` and `e+28` per candidate - two different pointers, so the
 * `p == last` memo never hits and every 4 bytes of address space costs two to
 * four real write(2) syscalls under qemu-user. Godzilla never pays it
 * (sw_configured_ok() validates on tick 0 and the search is never called); a
 * title whose configured address does not validate pays it on bus-write ticks
 * 0, 8, 16, 24.
 *
 * THAT SEARCH RUNS INSIDE THE GUEST'S write() TO THE NODE BUS, so the bus
 * thread is blocked for its whole duration. Measured on stranger_things: three
 * dead windows of 38.8 s, 43.7 s and 43.4 s, each beginning at exactly a search
 * tick and at no other frame - about 126 s of a 180 s run. The game asked its
 * first discovery question at t=57 s and the shim answered "bus empty", because
 * the node-directory seed cannot exist until the FOURTH search failure, which
 * is t=145 s. The game gave up at 155 s. None of that is the game's doing and
 * none of it is a protocol problem; it is this cache.
 *
 * ▼▼▼ THE PAGE CACHE IS BACK, AND ONLY BECAUSE THE FAULT GUARD EXISTS. The
 * first attempt cached the probe per page with no guard, and it worked as
 * intended - the four dead windows collapsed, the node-directory seed moved
 * from t=145 s to t=20 s, TX went 149 -> 990 - and then took a SIGSEGV inside
 * sw_entry_ok, twice, at two different pcs, in runs where no pre-change build
 * had ever taken one. The half of "readability" that is not a page property
 * is WHEN: the scan walks a /proc/self/maps snapshot while the guest
 * allocates and frees scene memory, so a page probed readable early in a scan
 * can be gone by the time the walk reaches it, and the cache then hands
 * sw_entry_ok a yes for memory that is no longer there.
 *
 * The answer to WHEN is not a fresher probe - any probe is stale by the time
 * the read lands - it is to make the stale yes SURVIVABLE. sw_find_table
 * wraps the scan in a sigsetjmp guard hooked into the SIGSEGV handlers this
 * file already owns: a fault on the scanning thread aborts the scan (counted
 * as a failed search, retried on a later tick) instead of killing the
 * process. The cache below is armed only while that guard is (pr_gen != 0),
 * so nothing outside a guarded scan can ever act on a scan-lifetime answer,
 * and outside a scan this function is exactly the one-address memo it always
 * was. */
#define PR_SLOTS 2048
static struct pr_slot { unsigned page, gen; unsigned char ok; } pr_tab[PR_SLOTS];
static unsigned pr_gen;            /* nonzero while a guarded scan runs */

static int addr_readable(const void *p)
{
    static long (*w)(int, const void *, unsigned long);
    static int nullfd = -2;
    static const void *last;
    static int lastok;
    if (!p) return 0;
    if (!pr_gen && p == last) return lastok;
    if (nullfd == -2) {
        int (*ro)(const char *, int, ...) = dlsym(RTLD_NEXT, "open");
        w = dlsym(RTLD_NEXT, "write");
        nullfd = ro ? ro("/dev/null", 1 /*O_WRONLY*/, 0) : -1;
    }
    if (pr_gen) {
        unsigned page = (unsigned)(unsigned long)p >> 12;
        struct pr_slot *c = &pr_tab[(page ^ (page >> 11)) & (PR_SLOTS - 1)];
        if (c->gen == pr_gen && c->page == page) return c->ok;
        c->page = page;
        c->gen  = pr_gen;
        c->ok   = (unsigned char)(nullfd >= 0 && w && w(nullfd, p, 1) == 1);
        return c->ok;
    }
    last = p;
    lastok = (nullfd >= 0 && w && w(nullfd, p, 1) == 1);
    return lastok;
}

/* PAD_PEEK=<hexaddr>[:<len>][,<hexaddr>[:<len>]]... - LOG GUEST GLOBALS WHEN
 * THEY CHANGE. The shim shares the guest's address space, so a global the game
 * keeps in .bss is just a pointer here.
 *
 * WHY THIS EXISTS, and it is the lesson of item 52's frequency pass: a whole
 * day went into "what does the code do?", which disassembly answers, and the
 * question that actually mattered was "what did the game MEASURE?", which it
 * cannot. Every earlier attempt at that question took the form of changing an
 * input and re-running to see whether the symptom moved - one bit of evidence
 * per rig run, on a rig that is a mutex between sessions. This reads the answer
 * directly. `len` defaults to 4 and caps at 64; up to 8 addresses.
 *
 * Deduped on value, so a static global prints once and a changing one prints
 * its transitions - the same discipline the screen oracle uses, and for the
 * same reason: an undeduped 5 Hz dump is thousands of identical lines.
 *
 * A leading `*` DEREFERENCES: `*0x724608:176` reads the pointer at 0x724608 and
 * dumps 176 bytes from wherever it points. Half of what this rig wants to look
 * at is reached that way - a game table is a pointer in .data or .bss and the
 * table itself is on the heap, so without this every question costs two runs
 * (one to learn the pointer, one to read through it) and the second run gets a
 * different heap.
 */
#define PEEK_MAX   8
#define PEEK_BYTES 192
static struct peek_slot {
    unsigned addr, len;
    int deref;
    unsigned char last[PEEK_BYTES];
    int primed;
} peek_slot[PEEK_MAX];
static int peek_n = -1;

static void peek_init(void)
{
    const char *p = getenv("PAD_PEEK");
    char m[120];
    peek_n = 0;
    if (!p || !*p) return;
    while (*p && peek_n < PEEK_MAX) {
        unsigned a = 0, l = 4;
        int got = 0, deref = 0;
        while (*p == ',' || *p == ' ') p++;
        if (*p == '*') { deref = 1; p++; }
        if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) p += 2;
        for (;;) {
            int d;
            if (*p >= '0' && *p <= '9')      d = *p - '0';
            else if (*p >= 'a' && *p <= 'f') d = *p - 'a' + 10;
            else if (*p >= 'A' && *p <= 'F') d = *p - 'A' + 10;
            else break;
            a = a * 16u + (unsigned)d; p++; got = 1;
        }
        if (!got) break;
        if (*p == ':') {
            p++; l = 0;
            while (*p >= '0' && *p <= '9') l = l * 10u + (unsigned)(*p++ - '0');
        }
        if (l == 0 || l > PEEK_BYTES) l = 4;
        peek_slot[peek_n].addr  = a;
        peek_slot[peek_n].len   = l;
        peek_slot[peek_n].deref = deref;
        peek_n++;
        while (*p && *p != ',') p++;
    }
    snprintf(m, sizeof m, "[peek] watching %d address(es)\n", peek_n);
    logmsg(m);
}

static void pad_peek_tick(void)
{
    static unsigned long next_ms;
    int i, j;
    if (peek_n < 0) peek_init();
    if (peek_n <= 0) return;
    if (pad_ms() < next_ms) return;
    next_ms = pad_ms() + 200;
    for (i = 0; i < peek_n; i++) {
        struct peek_slot *s = &peek_slot[i];
        const unsigned char *g;
        unsigned char cur[PEEK_BYTES];
        char m[700];
        unsigned at = s->addr;
        int o, same = 1;
        if (!addr_readable((const void *)(unsigned long)at)) continue;
        if (s->deref) {
            at = *(const unsigned *)(unsigned long)at;
            if (!at || !addr_readable((const void *)(unsigned long)at)) continue;
        }
        g = (const unsigned char *)(unsigned long)at;
        if (!addr_readable(g + s->len - 1)) continue;
        for (j = 0; j < (int)s->len; j++) cur[j] = g[j];
        for (j = 0; j < (int)s->len; j++)
            if (cur[j] != s->last[j]) { same = 0; break; }
        if (s->primed && same) continue;
        for (j = 0; j < (int)s->len; j++) s->last[j] = cur[j];
        s->primed = 1;
        o = snprintf(m, sizeof m, "[peek] t=%lu %s0x%08x%s:", pad_ms(),
                     s->deref ? "*" : "", s->addr, s->deref ? "" : "");
        if (s->deref)
            o += snprintf(m + o, sizeof m - (unsigned)o, " ->0x%08x", at);
        for (j = 0; j < (int)s->len && o < (int)sizeof m - 6; j++)
            o += snprintf(m + o, sizeof m - (unsigned)o, " %02x", cur[j]);
        snprintf(m + o, sizeof m - (unsigned)o, "\n");
        logmsg(m);
    }
}

/* Declared here because the SEGV report, far above where these are defined,
 * asks "is this the title those addresses came from?" before printing any of
 * them. Non-zero means the configured Godzilla Pro addresses are mapped. */
static unsigned a_sw_struct(void);

/* The audio streaming worker's start gate: a byte the worker reads ONCE and
 * then spins on in a register. 0x7acb54 is where Godzilla Pro 1.15.0 keeps it.
 * PAD_AUDIO_GATE=<hex> moves it for another title; unset and unmapped are
 * treated the same, which is "there is no gate here" rather than a guess. */
static unsigned char *gate_addr(void)
{
    static unsigned char *v;
    static int done;
    if (!done) {
        const char *e = getenv("PAD_AUDIO_GATE");
        unsigned long a = 0x7acb54UL;
        done = 1;
        if (e && *e) {
            /* Parsed here rather than with the file's ishex/hexval, which are
             * defined a thousand lines further down. */
            a = 0;
            if (e[0] == '0' && (e[1] == 'x' || e[1] == 'X')) e += 2;
            for (; *e; e++) {
                int c = *e;
                if (c >= '0' && c <= '9') c -= '0';
                else if (c >= 'a' && c <= 'f') c -= 'a' - 10;
                else if (c >= 'A' && c <= 'F') c -= 'A' - 10;
                else break;
                a = a * 16 + (unsigned long)c;
            }
        }
        v = (a && addr_readable((void *)a)) ? (unsigned char *)a : 0;
    }
    return v;
}

/* The gate's value, or -1 when this title has no gate we know of. */
static int gate_val(void)
{
    unsigned char *g = gate_addr();
    return g ? (int)*(volatile unsigned char *)g : -1;
}

/* An address of one of the GAME's own tables, from the environment if this
 * title's is known, and 0 if what we have is not mapped - see the TITLE_ADDR
 * block further down for the list and for why it exists. */
static unsigned title_addr(const char *env, unsigned dflt)
{
    const char *e = getenv(env);
    unsigned long a = dflt;
    if (e && *e) {
        a = 0;
        if (e[0] == '0' && (e[1] == 'x' || e[1] == 'X')) e += 2;
        for (; *e; e++) {
            int c = *e;
            if (c >= '0' && c <= '9') c -= '0';
            else if (c >= 'a' && c <= 'f') c -= 'a' - 10;
            else if (c >= 'A' && c <= 'F') c -= 'A' - 10;
            else break;
            a = a * 16 + (unsigned long)c;
        }
    }
    return (a && addr_readable((const void *)a)) ? (unsigned)a : 0u;
}

/* Resolve once, on first use, and remember - including remembering 0. */
#define TITLE_ADDR(fn, env, dflt)                           \
    static unsigned fn(void)                                \
    {                                                       \
        static unsigned v;                                  \
        static int done;                                    \
        if (!done) { done = 1; v = title_addr(env, dflt); } \
        return v;                                           \
    }

/* READ ONE OF THE GAME'S TABLES SAFELY. A TITLE_ADDR is 0 when this title's
 * address is unknown or unmapped, and `*(unsigned *)0` is as fatal as reading
 * some other title's address - it is how the second boot attempt died, in
 * sw_force(), which loads three of them before its first check.
 *
 * Every reader downstream already rejects a zero with sw_ok() or an equivalent
 * bounds test, so returning 0 turns "we do not know where this title keeps its
 * switch table" into "there is no switch state", which is true and survivable.
 * Reading at an offset needs its own form: SW_STRUCT + 4 is 4, not 0, when the
 * base is unknown, and 4 is just as unmapped and far less obvious. */
static unsigned tread_at(unsigned base, unsigned off)
{
    return base ? *(const unsigned *)(unsigned long)(base + off) : 0u;
}

static unsigned tread(unsigned addr) { return tread_at(addr, 0); }

static int thentry_enabled(void)
{
    char *p = getenv("PAD_THREAD_ENTRY");
    return p && p[0] == '1';
}

static int ungate_enabled(void)
{
    char *p = getenv("PAD_AUDIO_UNGATE");
    return p && p[0] == '1';
}

static void *th_tramp(void *p)
{
    struct { void *(*fn)(void *); void *arg; int id; } *s = p;
    char b[120];
    /* Several thread bodies open with `ldrb r3,[0x7acb54]; cmp r3,#0; bne .-4`,
     * which loads the byte once and then spins on the register - so what
     * matters is the value at the instant the thread starts, not at the crash.
     * The audio streaming worker (body 0x459604) is one of them. */
    snprintf(b, sizeof b, "[thread] #%d ENTERED body=0x%lx gate=%d\n",
             s->id, (unsigned long)s->fn, gate_val());
    logmsg(b);
    /* The audio streaming worker reads 0x7acb54 once and spins on the register,
     * so starting while the byte is 1 wedges it permanently even though the
     * byte is 0 seconds later. Do the re-reading wait the code meant to do,
     * on its own thread, before handing control over. */
    if (ungate_enabled() && (unsigned long)s->fn == 0x459604 && gate_addr()) {
        static int (*real_usleep)(unsigned long);
        volatile unsigned char *g = gate_addr();
        int waited = 0;
        if (!real_usleep) real_usleep = dlsym(RTLD_NEXT, "usleep");
        while (*g && waited < 5000) {
            if (real_usleep) real_usleep(1000);
            waited++;
        }
        snprintf(b, sizeof b,
                 "[thread] #%d waited %d ms for gate; gate now %d\n",
                 s->id, waited, (int)*g);
        logmsg(b);
    }
    {
        void *r = s->fn(s->arg);
        snprintf(b, sizeof b, "[thread] #%d RETURNED body=0x%lx\n",
                 s->id, (unsigned long)s->fn);
        logmsg(b);
        return r;
    }
}

/* PAD-1979: KING KONG'S EVENT-133 LIST, GIVEN ROOM BEFORE THE GAME'S THREADS RUN.
 *
 * King Kong keeps a global std::vector<obj*> (0x8a497c on king_kong_le 1.01,
 * 0x89445c on king_kong_pro 1.01) that objects push themselves onto from the
 * main thread (push_back at 0x7c5e0 LE, grown by _M_realloc_insert 0x7c72c),
 * and nothing ever removes from. Event 133's handler (0x7c1e8 LE, 0x7b94c Pro)
 * walks it from the game's worker thread (entry 0x314f2c LE) with no lock and
 * reads byte +0x3c of each element. When a push_back grows the vector while
 * the walk is on, the walk reads the freed old block, whose first word glibc
 * has turned into a free-list link - often NULL - and the game dies:
 * segv at 0x7c240 / 0x7b9a4, r0=0, lr in the bus dispatch. On a busy rig it
 * took 3 of 11 LE starts and 2 of 4 Pro starts, at boot or at Start.
 *
 * Reserving the vector up front means it never grows, so it never frees a block
 * under the walk. Done at the game's first pthread_create: static init (which
 * zeroes the vector at 0x7c818) is over and no other guest thread runs yet.
 * Each build is matched on the handler's own code (movw/movt of the vector,
 * ldrb [r0,#60]), so another build is left alone. PAD_KONG_LIST=0 turns it off. */
static const struct { const char *name; unsigned handler, vec; } kong_list_tab[] = {
    { "king_kong_le 1.01",  0x7c1e8, 0x8a497c },
    { "king_kong_pro 1.01", 0x7b94c, 0x89445c },
};
#define KONG_LIST_ROOM 65536u
extern void *calloc(unsigned long, unsigned long);
extern void free(void *);

static unsigned arm_movw_imm(unsigned w) { return ((w >> 4) & 0xf000u) | (w & 0xfffu); }

static void kong_list_presize(void)
{
    const char *g = getenv("PAD_GAME"), *e = getenv("PAD_KONG_LIST");
    char b[200];
    unsigned i;
    if (e && e[0] == '0') return;
    if (!g) return;
    for (i = 0; "king_kong"[i]; i++)
        if (g[i] != "king_kong"[i]) return;
    for (i = 0; i < sizeof kong_list_tab / sizeof kong_list_tab[0]; i++) {
        const unsigned *h = (const unsigned *)(unsigned long)kong_list_tab[i].handler;
        unsigned v = kong_list_tab[i].vec;
        void ***vec;
        void **nb, **ob;
        unsigned long n, k;
        if ((h[1] & 0xfff0f000u) != 0xe3004000u || (h[2] & 0xfff0f000u) != 0xe3404000u
            || (arm_movw_imm(h[1]) | (arm_movw_imm(h[2]) << 16)) != v || h[22] != 0xe5d0303cu)
            continue;
        vec = (void ***)(unsigned long)v;
        ob = vec[0];
        n = (unsigned long)(vec[1] - vec[0]);
        if ((unsigned long)(vec[2] - vec[0]) >= KONG_LIST_ROOM) return;
        nb = calloc(KONG_LIST_ROOM, sizeof *nb);
        if (!nb) return;
        for (k = 0; k < n; k++) nb[k] = ob[k];
        vec[0] = nb;
        vec[1] = nb + n;
        vec[2] = nb + KONG_LIST_ROOM;
        if (ob) free(ob);
        snprintf(b, sizeof b, "[kong] event-133 list at 0x%x (%s) given room for %u before the game's threads "
                 "start (held %lu) - it no longer grows under the worker's walk (PAD-1979)\n",
                 v, kong_list_tab[i].name, KONG_LIST_ROOM, n);
        logmsg(b);
        return;
    }
    snprintf(b, sizeof b, "[kong] %s: no known event-133 list in this build - left as it is (PAD-1979)\n", g);
    logmsg(b);
}

int shim_pthread_create(unsigned long *th, void *attr, void *(*fn)(void *), void *arg) __asm__("pthread_create");
int shim_pthread_create(unsigned long *th, void *attr, void *(*fn)(void *), void *arg)
{
    {
        static int kong_once;
        if (__sync_bool_compare_and_swap(&kong_once, 0, 1)) kong_list_presize();
    }
    if (!real_pthread_create) {
        real_pthread_create = dlsym(RTLD_NEXT, "pthread_create");
        real_attr_setinheritsched = dlsym(RTLD_NEXT, "pthread_attr_setinheritsched");
    }
    if (attr && real_attr_setinheritsched)
        real_attr_setinheritsched(attr, 0);
    {
        static int n;
        char b[160];
        /* pthread_create is called from several threads at once, so the
         * counter has to be atomic and the slot index has to come from this
         * thread's own increment - reading `n` again races and hands two
         * threads the same slot, which sends one of them into the wrong body. */
        int myn = __sync_fetch_and_add(&n, 1) + 1;
        if (myn <= 80) {
            snprintf(b, sizeof b, "[thread] #%d start=0x%lx from=0x%lx\n",
                     myn, (unsigned long)fn,
                     (unsigned long)__builtin_return_address(0));
            logmsg(b);
        }
        /* QEMU_LOG=in_asm turned out to log only a subset of threads - the
         * whole scene-loading path and even main() are absent from it - so it
         * cannot answer "did this thread run?". Wrapping the start routine
         * can. Off by default: substituting the entry point is a real change
         * to the guest, so the validation baseline must not depend on it. */
        if (thentry_enabled()) {
            int slot = myn - 1;
            if (slot >= 0 && slot < THMAX) {
                int rc;
                thslot[slot].fn = fn;
                thslot[slot].arg = arg;
                thslot[slot].id = myn;
                rc = real_pthread_create(th, attr, th_tramp, &thslot[slot]);
                snprintf(b, sizeof b, "[thread] #%d create rc=%d\n", myn, rc);
                logmsg(b);
                return rc;
            }
        }
    }
    return real_pthread_create(th, attr, fn, arg);
}

/* ---------------- survivable null page (diagnostic) ------------------- *
 * The game calls virtual methods on lookup results without checking them, so
 * one missing object stops everything. Mapping guest address 0 turns those
 * calls into no-ops: word 0 points at a fake vtable full of pointers to a
 * `bx lr` stub, so `ldr r3,[r0]; ldr r3,[r3,#N]; blx r3` returns harmlessly.
 *
 * This masks real bugs and is strictly a probe for what lies beyond the first
 * null. Opt in with PAD_NULL_PAGE=1.
 */
extern void *mmap(void *, unsigned long, int, int, int, long);
extern char *getenv(const char *);

__attribute__((constructor))
static void map_null_page(void)
{
    char b[120];
    unsigned int *p;
    void *r;
    char *e = getenv("PAD_NULL_PAGE");
    if (!(e && e[0] == '1')) return;

    r = mmap((void *)0, 0x3000, 1 | 2 | 4, 0x02 | 0x10 | 0x20, -1, 0);
    if (r != (void *)0) {
        snprintf(b, sizeof b, "[nullpage] mmap at 0 failed (got %p)\n", r);
        logmsg(b);
        return;
    }
    p = (unsigned int *)0;
    p[0] = 0x1000;                        /* object -> fake vtable        */
    for (p = (unsigned int *)0x1000; p < (unsigned int *)0x2000; p++)
        *p = 0x2000;                      /* every slot -> the stub       */
    for (p = (unsigned int *)0x2000; p < (unsigned int *)0x3000; p++)
        *p = 0xe12fff1e;                  /* bx lr                        */
    logmsg("[nullpage] guest address 0 mapped; null virtual calls are no-ops\n");
}

/* ---------------- exit reporter (item 111) ----------------------------- *
 * Beatles ends within seconds of starting, CLEANLY: no fault, no signal, no
 * qemu "uncaught target signal" - the game's own exit(), and nothing said
 * from where. The fault reporter below only sees deaths that are faults, so
 * a decision to exit had no signature at all. This logs the status, the
 * caller and the stack words that lie in the game's text (the scene_backtrace
 * trick: the return address is usually in libstdc++ or libc, the game
 * function that decided is the word further up), then calls the real exit -
 * libc's exit, not _exit: the atexit chain and the stdio flush are what the
 * game asked for. The text bounds are wide (0x8000..0x600000) because every
 * title's game is linked at 0x8000 and none has reached 6 MB of text. */
extern void _exit(int);
extern int setenv(const char *, const char *, int);
extern int atoi(const char *);
/* The game's own pid, carried in the ENVIRONMENT: a system()/popen() child execs a
 * new shell that loads this shim afresh, so a static set by a constructor would only
 * ever hold the child's own pid. The first process to load the shim with the variable
 * unset is the game; everything that inherits it is not. */
static int shim_is_child(void)
{
    static int is_child = -1;
    if (is_child == -1) {
        char *p = getenv("PAD_SHIM_GAME_PID"), b[24];
        long me = syscall(20);
        if (p && *p) is_child = atoi(p) != me;
        else { snprintf(b, sizeof b, "%ld", me); setenv("PAD_SHIM_GAME_PID", b, 1); is_child = 0; }
    }
    return is_child;
}
__attribute__((constructor)) static void note_main_pid(void) { shim_is_child(); }

void shim_exit(int status) __asm__("exit");
void shim_exit(int status)
{
    static void (*real_exit)(int);
    unsigned long *w = (unsigned long *)__builtin_frame_address(0);
    char b[200];
    int i, shown = 0;
    if (!real_exit) real_exit = dlsym(RTLD_NEXT, "exit");
    if (shim_is_child()) {
        /* the shell a system()/popen() forked, exiting: one line, no stack - its text
         * is busybox's and the words would only mislead */
        snprintf(b, sizeof b, "[exit] status=%d (a child process, pid %ld)\n", status, (long)syscall(20));
        logmsg(b);
        if (real_exit) real_exit(status);
        _exit(status);
    }
    snprintf(b, sizeof b, "[exit] status=%d from 0x%lx tid=%ld\n", status,
             (unsigned long)__builtin_return_address(0), (long)syscall(224));
    logmsg(b);
    /* the game's text AND the libraries' (0x40xxxxxx under qemu-user): the exit
     * wrapper at 0x17b530 is called from a callback whose frame is in a library */
    for (i = 0; i < 640 && shown < 40; i++) {
        unsigned long v = w[i];
        if (((v >= 0x8000 && v < 0x600000) || (v >= 0x40000000 && v < 0x42000000)) && (v & 3) == 0) {
            snprintf(b, sizeof b, "[exit]   stack[%3d] = 0x%lx\n", i, v);
            logmsg(b);
            shown++;
        }
    }
    if (real_exit) real_exit(status);
    _exit(status);
}

/* ---------------- system()/popen() (item 111) --------------------------- *
 * The game runs shell commands - `/bin/mount -oremount,async /data` on every
 * title, and Beatles a personality bind under /mnt/microsd - and in the rig
 * they fail: the guest is not root outside its user namespace and there is no
 * MicroSD. Every command and its status is logged. With PAD_FAKE_MOUNT (on by
 * default) a mount/umount is NOT run and reports success: on the machine
 * those succeed, and Beatles takes a failed one as a reason to exit(4) a
 * moment later. fdisk/mkfs/reboot are never faked: a failure there is the
 * right answer in a rig with no card to format. */
extern int strncmp(const char *, const char *, unsigned long);

static int fake_mount_on(void)
{
    static int on = -1;
    if (on == -1) { char *q = getenv("PAD_FAKE_MOUNT"); on = !(q && *q == '0'); }
    return on;
}

static int is_mount_cmd(const char *cmd)
{
    const char *p = cmd;
    while (*p == ' ') p++;
    if (!strncmp(p, "/bin/mount", 10) || !strncmp(p, "mount ", 6) || !strncmp(p, "mount\0", 6)) return 1;
    if (!strncmp(p, "/bin/umount", 11) || !strncmp(p, "umount ", 7)) return 1;
    return 0;
}

int shim_system(const char *cmd) __asm__("system");
int shim_system(const char *cmd)
{
    static int (*real_system)(const char *);
    char b[320];
    int rc;
    if (!real_system) real_system = dlsym(RTLD_NEXT, "system");
    if (cmd && fake_mount_on() && is_mount_cmd(cmd)) {
        snprintf(b, sizeof b, "[system] \"%.240s\" -> 0 (faked: PAD_FAKE_MOUNT)\n", cmd);
        logmsg(b);
        return 0;
    }
    rc = real_system ? real_system(cmd) : -1;
    snprintf(b, sizeof b, "[system] \"%.240s\" -> %d\n", cmd ? cmd : "(null)", rc);
    logmsg(b);
    return rc;
}

/* ★ PAD-603: THE CPU BOARD SAYS WHAT IT IS IN /proc/cpuinfo, and older
 * builds ask. The node bus library in deadpool_le 0.99 (2019) picks its
 * platform in a static constructor, PLATFORMUTIL_getPlatform: it popens
 * `/bin/cat /proc/cpuinfo | /bin/grep Hardware` and looks for
 * "Freescale i.MX6" (Spike 2, platform 2) or "Atmel AT91SAM9M10G45"
 * (Spike 1, platform 1). Under qemu-user that file is the HOST's, which has
 * neither, so the platform read 0 and NODEBUS_Init took the Spike 1 branch -
 * open("/dev/gpio") - which fails here: the node bus control thread returned
 * at once, /dev/ttymxc1 was never opened, and the game sat at "bringing up
 * node boards" for good. Later builds dropped the probe (deadpool_le 1.16,
 * venom_le 0.95 have no "cpuinfo" string at all), which is why only older
 * code hit it. So a `cat /proc/cpuinfo` in a command answers the board's
 * own Hardware line, and the rest of the pipeline runs as written. */
#define SPIKE2_CPUINFO_HW "Hardware\t: Freescale i.MX6 Quad/DualLite (Device Tree)"

static const char *cpuinfo_cmd(const char *cmd, char *out, unsigned long n)
{
    const char *p, *s;
    if (!cmd || !(p = strstr(cmd, "cat /proc/cpuinfo"))) return cmd;
    for (s = p; s > cmd && s[-1] != ' ' && s[-1] != '|' && s[-1] != ';'
                && s[-1] != '&' && s[-1] != '('; s--) ;     /* "/bin/" too */
    snprintf(out, n, "%.*secho '%s'%s", (int)(s - cmd), cmd, SPIKE2_CPUINFO_HW,
             p + sizeof "cat /proc/cpuinfo" - 1);
    return out;
}

void *shim_popen(const char *cmd, const char *mode) __asm__("popen");
void *shim_popen(const char *cmd, const char *mode)
{
    static void *(*real_popen)(const char *, const char *);
    char b[320], swapped[512];
    const char *run;
    void *f;
    if (!real_popen) real_popen = dlsym(RTLD_NEXT, "popen");
    run = cpuinfo_cmd(cmd, swapped, sizeof swapped);
    if (run != cmd) {
        snprintf(b, sizeof b, "[popen] /proc/cpuinfo answered as the Spike 2 "
                 "CPU board's: \"%.200s\"\n", run);
        logmsg(b);
    }
    f = real_popen ? real_popen(run, mode) : 0;
    snprintf(b, sizeof b, "[popen] \"%.240s\" (%s) -> %s\n", cmd ? cmd : "(null)", mode ? mode : "?", f ? "ok" : "NULL");
    logmsg(b);
    return f;
}

/* ---------------- fault reporter -------------------------------------- *
 * The game installs its own SIGSEGV handler that returns, so a null deref
 * turns into an endless fault loop with nothing to show for it. Taking the
 * handler over reports the faulting PC once and stops.
 *
 * TWO MODES, because those are two different jobs (item 41, 2026-08-11):
 *
 *   HEADER mode (on by default) reports and gets out of the way. It prints
 *   pc/lr/r0/fault and the /proc/self/maps line containing the pc, then hands
 *   the fault onward exactly as it would have gone without us - to the game's
 *   own handler if it registered one, otherwise to SIG_DFL. So it changes
 *   NOTHING about how a run lives or dies; it only means the death has a
 *   signature. Turn it off with PAD_SEGV_HEADER=0.
 *
 *   FULL mode (PAD_SEGV_REPORT=1) is the old behaviour: take the handler over
 *   completely, dump the mixer/loader/event state below, and _exit(99).
 *
 * WHY HEADER MODE HAD TO EXIST. Everything below only ever ran when the GAME
 * called sigaction(11) - we installed ours by interposing that call. Item 41's
 * two turtles_pro crashes died with `qemu: uncaught target signal 11`, which is
 * qemu-user saying the guest had NO handler registered, so the interpose never
 * fired and the most informative crash reporter in the rig sat unused through
 * the exact fault it was built for. A reporter that depends on the faulting
 * program asking for it is not a reporter. This one installs itself from a
 * constructor.
 */
extern void _exit(int);
extern char *getenv(const char *);

static int (*real_sigaction)(int, const void *, void *);

/* IS THIS STILL LIBC'S sigaction, OR SOMETHING THAT LANDED ON TOP OF IT?
 *
 * PAD-102, godzilla_le 1.16 (stock AND the Heisei retheme; 1.13 and the 1.15
 * Heisei are clean): about four seconds into boot, this cached pointer stops
 * being libc's sigaction and reads 0x000f0fff, an address inside the GAME's
 * own read-only text. game_segv_fn, eight bytes away in the same .bss, goes
 * the same way in the same window. Measured under gdb through the real rig:
 * at the game's _start it is 0x40ac1f54, by its first sigaction() call it is
 * 0x000f0fff, and no signal/sigaction path of ours writes it in between - both
 * assignments below are guarded by `if (!real_sigaction)`, so a non-NULL value
 * is never replaced. Whatever does the write is not yet named.
 *
 * WHAT IT COSTS IS OUT OF ALL PROPORTION TO A STRAY WORD, and that part IS
 * ours. GCC tail-calls `return real_sigaction(...)` - `ldr r3,[r3,#208]` then
 * `bx r3` with lr still holding the GAME's return address - and 0x000f0fff has
 * BIT 0 SET, so `bx` switches the CPU into THUMB state and starts decoding the
 * game's ARM text as Thumb. Two instructions later it is executing
 * `str r4,[r3,r0]` at 0xf0660 and storing into read-only text: SIGSEGV, dead
 * guest, four seconds after Start, on every run. cpsr=0xb0030 (T bit set) and
 * r3=0x000f0fff in the crash report are that jump, recorded.
 *
 * So: never BRANCH to this pointer on trust. An address inside the game image
 * is impossible for a libc function - the game is a fixed EXEC at 0x8000 and
 * libc is mapped high - which makes the test title-agnostic and exact. It
 * deliberately does NOT test bit 0 on its own: a Thumb libc would set it
 * legitimately, and rejecting that would break every rootfs that has one. */
static unsigned long game_text_end(void);   /* defined with the crash reporter */

static int sigaction_ptr_ok(void)
{
    unsigned long a = (unsigned long)(void *)real_sigaction;
    if (!a) return 0;
    if (a >= 0x8000ul && a < game_text_end()) return 0;   /* the game's image */
    return addr_readable((const void *)(a & ~1ul));
}

/* Re-resolve when the cached pointer has stopped being believable, and say so
 * once. Returns 0 when there is nothing safe to call. */
static int sigaction_ready(void)
{
    static int complained;
    if (sigaction_ptr_ok()) return 1;
    if (!complained) {
        char b[200];
        complained = 1;
        snprintf(b, sizeof b,
                 "[segv] real_sigaction was 0x%lx, which is inside the game's "
                 "own image - not calling it; re-resolving\n",
                 (unsigned long)(void *)real_sigaction);
        logmsg(b);
    }
    real_sigaction = dlsym(RTLD_NEXT, "sigaction");
    if (sigaction_ptr_ok()) return 1;
    real_sigaction = 0;
    return 0;
}

/* FULL mode: take the handler over and dump everything. Off by default,
 * because with the game's own handler left in place the faulting thread spins
 * but the others keep running, which is what you want when watching whether a
 * later stage recovers - and because the dump below reads Godzilla Pro's
 * addresses. */
static int getenv_pad(void)
{
    char *p = getenv("PAD_SEGV_REPORT");
    return p && p[0] == '1';
}

/* HEADER mode: report and delegate. On unless explicitly disabled. */
static int segv_header_on(void)
{
    char *p = getenv("PAD_SEGV_HEADER");
    return !(p && p[0] == '0');
}

/* What the game asked for, recorded rather than installed once we hold the
 * signal. sa_handler/sa_sigaction share slot 0 of struct sigaction on ARM
 * Linux; slot 132 is sa_flags, and SA_SIGINFO (4) says which shape it is. */
static void *game_segv_fn;
static int   game_segv_flags;
static void *game_bus_fn;       /* SIGBUS, same arrangement - see bus_header_handler */
static int   game_bus_flags;
static int   segv_reports;      /* header prints, capped - see below */

/* The universal half: true on any title, invents nothing. Kept separate from
 * the dump below so that a title this shim has never seen still gets the one
 * thing every crash report needs - where it faulted. */
static void segv_print_header(unsigned long *uc)
{
    char b[200];

    snprintf(b, sizeof b, "[segv] pc=0x%lx lr=0x%lx r0=0x%lx fault=0x%lx\n",
             uc[23], uc[22], uc[8], uc[25]);
    logmsg(b);

    /* NAME THE PC. A pc inside a loaded library is otherwise just a number, and
     * guessing which .so it belongs to from the load order wastes a run. Walk
     * /proc/self/maps and print the mapping that contains it (and the one that
     * contains lr, when lr looks like a code address). Uses raw open/read
     * because this runs from a signal handler. */
    {
        long (*rd)(int, void *, unsigned long) = dlsym(RTLD_NEXT, "read");
        int fd;
        /* real_open is resolved LAZILY, by init(), on the first interposed
         * call. A guest that faults before it has opened anything therefore
         * reaches here with real_open still NULL - and calling it would fault
         * INSIDE the signal handler, killing the process with the report half
         * written. That is not hypothetical: it is what the offline segv test
         * did, and it cost the delegation step below. The game opens files
         * constantly so it never showed up there, which is exactly why an
         * early crash is the one that would have lost its report. */
        if (!real_open) init();
        if (!real_open) {
            logmsg("[segv] (no maps: open not resolved yet)\n");
            rd = 0;
        }
        fd = real_open ? real_open("/proc/self/maps", 0 /*O_RDONLY*/, 0) : -1;
        if (fd >= 0 && rd) {
            static char m[16384];
            long got, off = 0;
            char *line;
            while ((got = rd(fd, m + off, sizeof m - 1 - (unsigned long)off)) > 0) {
                off += got;
                if ((unsigned long)off >= sizeof m - 1) break;
            }
            m[off] = 0;
            for (line = m; *line; ) {
                char *eol = line, *q = line;
                unsigned long lo = 0, hi = 0;
                int ispc, islr;
                while (*eol && *eol != '\n') eol++;
                while ((*q >= '0' && *q <= '9') || (*q >= 'a' && *q <= 'f'))
                    lo = lo * 16 + (unsigned long)(*q <= '9' ? *q - '0' : *q - 'a' + 10), q++;
                if (*q == '-') q++;
                while ((*q >= '0' && *q <= '9') || (*q >= 'a' && *q <= 'f'))
                    hi = hi * 16 + (unsigned long)(*q <= '9' ? *q - '0' : *q - 'a' + 10), q++;
                ispc = uc[23] >= lo && uc[23] < hi;
                islr = uc[22] >= lo && uc[22] < hi;
                if (ispc || islr) {
                    char save = *eol;
                    *eol = 0;
                    /* %.170s: a maps line can be pathological and clipping
                     * one in a crash log is fine - gcc's format-truncation
                     * warning here printed as a wall of "errors" in the app
                     * log on every shim rebuild (tester report, 2026-08-25),
                     * which is the bug this precision fixes. Same story on
                     * every other %.Ns in a log line below. */
                    snprintf(b, sizeof b, "[segv] map %.170s%s\n", line,
                             ispc ? "   <-- PC" : "   <-- LR");
                    logmsg(b);
                    if (ispc) {
                        snprintf(b, sizeof b,
                                 "[segv] pc = mapping + 0x%lx\n", uc[23] - lo);
                        logmsg(b);
                    }
                    *eol = save;
                }
                line = *eol ? eol + 1 : eol;
            }
        }
    }
}

/* ---- item 52: the scan fault guard --------------------------------- *
 * sw_find_table() runs a whole-heap scan whose readability answers are
 * page-cached for speed and can therefore be stale (see addr_readable's
 * note). Rather than trying to out-probe the guest's allocator, the scan
 * runs under this guard: when the SCANNING THREAD faults, the two handlers
 * below land here first and siglongjmp back into sw_find_table, which
 * closes the scan's fd, counts a failed search and moves on. Any other
 * thread's fault, and any fault while no scan runs, falls through to the
 * reporting and delegation below unchanged.
 *
 * The tid check is load-bearing: the jump buffer belongs to the scanning
 * thread's stack, and a longjmp taken on another thread's fault would be a
 * second, far stranger crash. gettid is a raw syscall (ARM EABI 224)
 * because this runs inside a signal handler and because the shim resolves
 * libc lazily. */
static sigjmp_buf sw_scan_env;
static volatile long sw_scan_tid;          /* nonzero = the guard is armed */
static volatile int  scan_guard_busy;      /* one guarded scan at a time */
static volatile unsigned long sw_scan_pc, sw_scan_addr;    /* for the log */
static int sw_scan_fd = -1;   /* the scan's maps fd, closed on an abort */
static int segv_guard_ready;  /* the constructor really took SIGSEGV */

static void scan_guard_check(unsigned long *uc)
{
    if (!sw_scan_tid || syscall(224) != sw_scan_tid) return;
    sw_scan_tid = 0;
    if (uc) { sw_scan_pc = uc[23]; sw_scan_addr = uc[25]; }
    siglongjmp(sw_scan_env, 1);
}

/* HEADER mode's handler: print, then put the fault back where it was going.
 *
 * "Where it was going" is the whole point - this must not change whether a run
 * survives, only whether its death is legible. Two cases:
 *   - the game registered a handler: call it, with its own calling convention,
 *     and let its semantics (including returning, and therefore looping) stand;
 *   - it did not: restore SIG_DFL and return, so the faulting instruction
 *     re-executes and the process dies exactly as it does today, with qemu
 *     printing `uncaught target signal 11` - now preceded by our line.
 *
 * The print is CAPPED. A game handler that returns re-faults immediately and
 * forever; item 23 measured that shape as a hang. Three reports name the fault
 * without turning a hang into a gigabyte of log.
 */
/* The second half of HEADER mode, shared by SIGSEGV and SIGBUS: hand the
 * fault to the handler the game registered (recorded by shim_sigaction /
 * shim_signal), or let it kill the process the way it would have.
 *
 * "THE WAY IT WOULD HAVE" HAS A HOLE UNDER PAD_PIVOT, found on led_zeppelin_le
 * (item 80, 2026-09-01). run_game.sh puts the guest in its own pid namespace
 * and exec's qemu as its init - pid 1 in there. Restoring SIG_DFL and
 * returning re-executes the faulting instruction, qemu sees a guest signal
 * with no handler and does what qemu does: prints `uncaught target signal N`
 * and kill()s ITSELF with the host signal. But a pid namespace's init cannot
 * be killed from inside its own namespace by any signal it has no handler for
 * - the kernel drops it (SIGNAL_UNKILLABLE) - so the kill is a no-op, qemu
 * parks the faulting thread in sigsuspend() forever, and the 19 other threads
 * it had already stopped for the core dump never run again. The game is dead,
 * the process is alive, `pgrep -x game` says so, and watch.sh waits for a
 * "game exited" that never comes: David's run sat 20 minutes at a black
 * screen with no line saying why. (The "core dumped" qemu prints there is
 * also untrue: RLIMIT_CORE is 0, so it wrote nothing.) So when this guest IS
 * pid 1 - and only then - the end is an explicit exit, with the signal in the
 * status the way a shell would report it. Anywhere else the old path stands.
 */
static void fault_pass_on(int sig, void *info, void *ucv)
{
    void **fn    = sig == 7 ? &game_bus_fn    : &game_segv_fn;
    int   *flags = sig == 7 ? &game_bus_flags : &game_segv_flags;

    if (*fn) {
        char d[80];
        snprintf(d, sizeof d, "[segv] delegating to guest handler %p flags=0x%x\n",
                 *fn, *flags);
        logmsg(d);
        if (*flags & 4)                 /* SA_SIGINFO: three-argument form */
            ((void (*)(int, void *, void *))*fn)(sig, info, ucv);
        else
            ((void (*)(int))*fn)(sig);
        return;
    }
    logmsg("[segv] no guest handler recorded; falling through to SIG_DFL\n");

    if (syscall(20) == 1) {             /* getpid: init of a pid namespace */
        char d[160];
        snprintf(d, sizeof d, "[segv] this guest is pid 1 of its pid namespace, "
                 "where SIG_DFL cannot end it (qemu's own kill() is dropped and "
                 "the run wedges) - exiting %d instead\n", 128 + sig);
        logmsg(d);
        _exit(128 + sig);
    }

    /* Nobody else wants it: die the way we would have died anyway. */
    if (sigaction_ready()) {
        unsigned char dfl[160];
        int i;
        for (i = 0; i < 160; i++) dfl[i] = 0;   /* sa_handler = SIG_DFL (0) */
        real_sigaction(sig, dfl, 0);
    }
}

static void segv_header_handler(int sig, void *info, void *ucv)
{
    unsigned long *uc = ucv;

    scan_guard_check(uc);   /* never returns if the guarded scan faulted */

    if (uc && segv_reports < 3) {
        segv_reports++;
        segv_print_header(uc);
        if (segv_reports == 3)
            logmsg("[segv] (further faults will not be reported)\n");
    }
    fault_pass_on(sig, info, ucv);
}

/* ---------------- unaligned LDRD/STRD/LDM/STM: the kernel's fixup, here ----
 *
 * led_zeppelin_le 1.22.0, item 80's sweep (2026-09-01): every game start died
 * `qemu: uncaught target signal 7 (Bus error)` on the sound-preload thread, at
 *
 *     20937c:  e18320d7   ldrd r2, r3, [r3, r7]      r3 = 8, r7 = 0x6ce22fca
 *
 * r7 points into the game's mmap of image.bin - a sound-bank table of 8-byte
 * records that the file lays down on a 2-byte boundary - and the compiler
 * reached for LDRD to fetch a record. The ARMv7 architecture alignment-faults
 * LDRD/STRD/LDM/STM on any non-word address whatever SCTLR.A says; on the real
 * machine that fault goes to the kernel, whose alignment handler
 * (arch/arm/mm/alignment.c, UM_FIXUP - the default on v6+) performs the
 * access on the program's behalf and resumes it. Nobody at Stern ever saw
 * this: it costs a trap and works. qemu-user models the architecture and has
 * no kernel above it, so the same fault reaches the GUEST as
 * SIGBUS(BUS_ADRALN) and, with no handler, ends the run.
 *
 * This is the kernel's half, done from the SIGBUS handler: decode the
 * instruction, perform the access a byte at a time, write the registers back
 * into the signal frame, step the pc, return. Exactly the instructions the
 * kernel fixes for user mode - LDRD/STRD and LDM/STM, ARM and Thumb
 * encodings - and nothing more: an alignment fault on anything else (VLDR /
 * VLD1 with an alignment qualifier, LDREX) is one the kernel would kill the
 * program for too, and it goes to the report like any other fault.
 *
 * PAD_ALIGN_FIXUP=0 turns it off, to see the raw fault. The first fixups are
 * logged with their pc, then every 4096th, so a hot loop cannot fill game.out
 * (the kernel keeps the same kind of count in /proc/cpu/alignment).
 */
static int align_on(void)
{
    static int v = -1;
    if (v < 0) {
        const char *p = getenv("PAD_ALIGN_FIXUP");
        v = !(p && p[0] == '0');
    }
    return v;
}

static unsigned long align_fixups;
static const char *align_what;
static unsigned long align_ea;

static unsigned long ld32u(unsigned long a)
{
    const unsigned char *p = (const unsigned char *)a;
    return p[0] | (unsigned long)p[1] << 8 | (unsigned long)p[2] << 16
         | (unsigned long)p[3] << 24;
}
static unsigned ld16u(unsigned long a)
{
    const unsigned char *p = (const unsigned char *)a;
    return p[0] | (unsigned)p[1] << 8;
}
static void st32u(unsigned long a, unsigned long v)
{
    unsigned char *p = (unsigned char *)a;
    p[0] = (unsigned char)v;         p[1] = (unsigned char)(v >> 8);
    p[2] = (unsigned char)(v >> 16); p[3] = (unsigned char)(v >> 24);
}

/* Every page the access touches must be mapped before anything is touched: a
 * fixup that faults faults INSIDE a signal handler, which is a second death
 * with no report. addr_readable probes a byte with write(2) to /dev/null. */
static int align_span_ok(unsigned long a, unsigned long n)
{
    unsigned long p;
    for (p = a; p < a + n; p = (p & ~0xfffUL) + 0x1000)
        if (!addr_readable((const void *)p)) return 0;
    return 1;
}

/* A load INTO the pc (LDM with pc in the list) is an interworking branch:
 * the T bit follows bit 0. */
static void align_set_pc(unsigned long *uc, unsigned long v)
{
    uc[8 + 15] = v & ~1UL;
    uc[24] = (uc[24] & ~0x20UL) | ((v & 1) << 5);
}

/* Returns 0 = not done, 1 = done (step the pc), 2 = done and the pc is set. */
static int align_ldm_stm(unsigned long *uc, int P, int U, int W, int L, int Rn,
                         unsigned list, unsigned long pc_stored)
{
    unsigned long *r = uc + 8;
    unsigned long rn = r[Rn], a, n = 0, vals[16];
    int i;
    for (i = 0; i < 16; i++) if (list & (1u << i)) n++;
    if (!n) return 0;
    a = U ? (P ? rn + 4 : rn) : (P ? rn - 4 * n : rn - 4 * n + 4);
    align_ea = a;
    if (!align_span_ok(a, 4 * n)) return 0;
    if (L) {
        for (i = 0; i < 16; i++) if (list & (1u << i)) { vals[i] = ld32u(a); a += 4; }
        for (i = 0; i < 15; i++) if (list & (1u << i)) r[i] = vals[i];
    } else {
        for (i = 0; i < 16; i++) if (list & (1u << i)) {
            st32u(a, i == 15 ? pc_stored : r[i]);
            a += 4;
        }
    }
    /* LDM with Rn in the list: the loaded value stands (writeback there is
     * UNPREDICTABLE, and the kernel lets the load win). */
    if (W && !(L && (list & (1u << Rn)))) r[Rn] = U ? rn + 4 * n : rn - 4 * n;
    if (L && (list & 0x8000)) { align_set_pc(uc, vals[15]); return 2; }
    return 1;
}

static int align_ldrd_strd(unsigned long *uc, int P, int U, int W, int L,
                           int Rn, int Rt, int Rt2, unsigned long rn,
                           unsigned long off)
{
    unsigned long *r = uc + 8;
    unsigned long ea = P ? (U ? rn + off : rn - off) : rn;
    unsigned long v0, v1;
    if (Rt == 15 || Rt2 == 15) return 0;
    align_ea = ea;
    if (!align_span_ok(ea, 8)) return 0;
    if (L) {
        v0 = ld32u(ea); v1 = ld32u(ea + 4);   /* both loads before any write */
        r[Rt] = v0; r[Rt2] = v1;
    } else {
        st32u(ea, r[Rt]); st32u(ea + 4, r[Rt2]);
    }
    if (!P || W) r[Rn] = U ? rn + off : rn - off;
    return 1;
}

/* 1 when the faulting instruction was emulated and the frame stepped past it;
 * 0 when it is not one the kernel would fix, so the fault is reported. */
static int align_fixup(unsigned long *uc)
{
    unsigned long *r = uc + 8;
    unsigned long pc = r[15];
    int thumb = (uc[24] >> 5) & 1;
    int rc = 0, ilen = 4;

    align_what = 0; align_ea = 0;
    if (!align_span_ok(pc, 4)) return 0;
    if (!thumb) {
        unsigned long insn = ld32u(pc);
        int P = (insn >> 24) & 1, U = (insn >> 23) & 1, W = (insn >> 21) & 1;
        int Rn = (insn >> 16) & 15;
        if ((insn >> 28) == 0xf) return 0;                /* unconditional space */
        if ((insn & 0x0e1000d0) == 0x000000d0) {          /* LDRD (1101) / STRD (1111) */
            int L = !((insn >> 5) & 1);
            int Rt = (insn >> 12) & 15;
            unsigned long off = (insn & (1UL << 22))
                ? (((insn >> 4) & 0xf0) | (insn & 0xf))    /* immediate form */
                : r[insn & 15];                            /* register form  */
            unsigned long rn = Rn == 15 ? pc + 8 : r[Rn];
            if (Rt & 1) return 0;                          /* UNPREDICTABLE */
            align_what = L ? "LDRD" : "STRD";
            rc = align_ldrd_strd(uc, P, U, W, L, Rn, Rt, Rt + 1, rn, off);
        } else if ((insn & 0x0e400000) == 0x08000000) {    /* LDM / STM, S=0 */
            int L = (insn >> 20) & 1;
            align_what = L ? "LDM" : "STM";
            rc = align_ldm_stm(uc, P, U, W, L, Rn, insn & 0xffff, pc + 8);
        }
    } else {
        unsigned hw1 = ld16u(pc), hw2;
        if ((hw1 & 0xf000) == 0xc000) {                    /* 16-bit STMIA / LDMIA */
            int L = (hw1 >> 11) & 1, Rn = (hw1 >> 8) & 7;
            unsigned list = hw1 & 0xff;
            ilen = 2;
            align_what = L ? "LDM" : "STM";
            rc = align_ldm_stm(uc, 0, 1, L ? !(list & (1u << Rn)) : 1, L, Rn, list, 0);
        } else if ((hw1 & 0xe000) == 0xe000 && (hw1 & 0x1800)) {   /* 32-bit */
            hw2 = ld16u(pc + 2);
            if ((hw1 & 0xfe40) == 0xe840 && (((hw1 >> 8) & 1) || ((hw1 >> 5) & 1))) {
                /* LDRD/STRD T1 (P or W set; both clear is the exclusive/TBB space) */
                int P = (hw1 >> 8) & 1, U = (hw1 >> 7) & 1, W = (hw1 >> 5) & 1;
                int L = (hw1 >> 4) & 1, Rn = hw1 & 15;
                int Rt = hw2 >> 12, Rt2 = (hw2 >> 8) & 15;
                unsigned long off = (hw2 & 0xff) << 2;
                unsigned long rn = Rn == 15 ? ((pc + 4) & ~3UL) : r[Rn];
                align_what = L ? "LDRD" : "STRD";
                rc = align_ldrd_strd(uc, P, U, W, L, Rn, Rt, Rt2, rn, off);
            } else if ((hw1 & 0xffd0) == 0xe880 || (hw1 & 0xffd0) == 0xe890) {
                int L = (hw1 >> 4) & 1;                    /* STM.W / LDM.W (IA) */
                align_what = L ? "LDM" : "STM";
                rc = align_ldm_stm(uc, 0, 1, (hw1 >> 5) & 1, L, hw1 & 15, hw2, 0);
            } else if ((hw1 & 0xffd0) == 0xe900 || (hw1 & 0xffd0) == 0xe910) {
                int L = (hw1 >> 4) & 1;                    /* STMDB / LDMDB */
                align_what = L ? "LDM" : "STM";
                rc = align_ldm_stm(uc, 1, 0, (hw1 >> 5) & 1, L, hw1 & 15, hw2, 0);
            }
        }
    }
    if (!rc) return 0;
    if (rc == 1) r[15] = pc + ilen;
    align_fixups++;
    if (align_fixups <= 8 || (align_fixups & 0xfff) == 0) {
        char b[200];
        snprintf(b, sizeof b, "[align] fixup #%lu: %s at pc=0x%lx addr=0x%lx%s "
                 "(the kernel would do this on the machine)\n",
                 align_fixups, align_what, pc, align_ea, thumb ? " (thumb)" : "");
        logmsg(b);
    }
    return 1;
}

/* SIGBUS. An alignment fault (BUS_ADRALN, si_code 1) on an instruction the
 * kernel fixes up is fixed up and the thread resumes; anything else is a real
 * fault and gets the same report and the same fate as a SIGSEGV. It is
 * reported on the [segv] channel deliberately - that is the crash-report
 * channel the app pane forwards and watch.sh greps at exit - with the signal
 * named on the first line so nobody reads a bus error as a segfault. */
static void bus_header_handler(int sig, void *info, void *ucv)
{
    unsigned long *uc = ucv;
    const int *si = info;

    scan_guard_check(uc);   /* never returns if the guarded scan faulted */

    if (uc && si && si[2] == 1 && align_on() && align_fixup(uc))
        return;

    if (uc && segv_reports < 3) {
        char b[240];
        segv_reports++;
        snprintf(b, sizeof b, "[segv] SIGBUS (si_code %d%s)%s\n",
                 si ? si[2] : -1,
                 si && si[2] == 1 ? " = BUS_ADRALN, an alignment fault" : "",
                 si && si[2] == 1 && !align_on() ? " - PAD_ALIGN_FIXUP=0, not fixed up" :
                 si && si[2] == 1 ? " on an instruction the kernel would not fix either" : "");
        logmsg(b);
        segv_print_header(uc);
        snprintf(b, sizeof b,
                 "[segv] r0=%08lx r1=%08lx r2=%08lx r3=%08lx r4=%08lx r5=%08lx\n"
                 "[segv] r6=%08lx r7=%08lx r8=%08lx r9=%08lx sl=%08lx fp=%08lx\n"
                 "[segv] ip=%08lx sp=%08lx lr=%08lx pc=%08lx\n",
                 uc[8], uc[9], uc[10], uc[11], uc[12], uc[13],
                 uc[14], uc[15], uc[16], uc[17], uc[18], uc[19],
                 uc[20], uc[21], uc[22], uc[23]);
        logmsg(b);
        if (segv_reports == 3)
            logmsg("[segv] (further faults will not be reported)\n");
    }
    fault_pass_on(sig, info, ucv);
}

__attribute__((constructor))
static void segv_install(void)
{
    unsigned char mine[160];
    int i;

    if (!segv_header_on()) return;
    if (!real_sigaction) real_sigaction = dlsym(RTLD_NEXT, "sigaction");
    if (!sigaction_ready()) return;

    for (i = 0; i < 160; i++) mine[i] = 0;
    *(void **)mine = (void *)segv_header_handler;
    *(int *)(mine + 132) = 4;              /* SA_SIGINFO */
    if (real_sigaction(11, mine, 0) == 0)
        segv_guard_ready = 1;   /* sw_find_table's guard can land */
    /* SIGBUS: the alignment fixup above, then the same report. */
    *(void **)mine = (void *)bus_header_handler;
    real_sigaction(7, mine, 0);
}

/* IS THIS THE TITLE THE HARDCODED ADDRESSES CAME FROM?
 *
 * Everything in the dump below reads addresses read out of GODZILLA PRO
 * 1.15.0, and until 2026-09-01 the test guarding them was a_sw_struct(), which
 * does NOT answer that question - title_addr() only checks that 0x7a958c is
 * MAPPED, which is true of any binary big enough to cover it. The file already
 * records EHOH being caught by exactly that (a switch table read out of
 * somebody else's data, no error to see); the crash reporter had the same hole
 * and it cost a run.
 *
 * james_bond_le 1.06.0, David's item-80 sweep: the game faulted for its own
 * reasons, this handler took the fault, printed Godzilla's loader gate and
 * event table against BOND's memory as fact - "event 93 handler[0] =
 * 0x20474f4c", which is the ASCII "LOG " - then followed one of those invented
 * pointers and FAULTED A SECOND TIME inside the signal handler. That is why
 * the run ended `qemu: uncaught target signal 11 ... core dumped` instead of
 * this function's own _exit(99), and why nothing after the event walk (the
 * registers, the stack backtrace - the title-agnostic half that would have
 * named the game's fault) ever printed.
 *
 * NO TITLE TEST CAN BE RIGHT HERE, so there is not one. The gate is:
 *   PAD_GZ_ADDRS=1  an operator saying "I have checked that these addresses
 *                   are right for what I am running" - the same escape hatch
 *                   PAD_SW_STRUCT gives;
 *   anything else   off.
 * The mapping test is kept as well: an address that is right for the build and
 * still unmapped is unusable either way.
 *
 * WHY NOT MATCH THE TITLE NAME. Two passes tried to. The first matched the
 * first eight characters of PAD_GAME, so `godzilla_le` passed a test meant for
 * `godzilla_pro` - and those are not variants, they are different generations
 * of the binary (item 60's survey: "godzilla_le sharing nothing with working
 * sibling godzilla_pro is the clearest tell"). Measured off the card images:
 * godzilla_pro 1.15.0 loads 0x8000..0x6ed2c0 exec + 0x6f52c0..0x842b9c data,
 * godzilla_le 1.13.0 loads 0x8000..0x683bc0 + 0x68c000..0x7d856c, so the event
 * table at 0x7e4d48 is not even inside the le image. On a user's larger 1.16
 * build (PAD-102) every one of these addresses was somebody else's data that
 * happened to be mapped, and the walk stated what it found as fact:
 *   [segv] loader_gate[0x7e1a10]=0 boot_ready[0x7e1974]=0 thread_run=1
 *   [segv] event 93 has NO handlers            <- read off le's memory
 *   [audio] pool head[+74]=0x65746164          <- ASCII "date"
 * then faulted a SECOND time inside this handler and truncated the report.
 *
 * The obvious repair was to match the WHOLE name, `godzilla_pro`. That is
 * still wrong, just later: these addresses were reverse-engineered out of
 * godzilla_pro 1.15.0 SPECIFICALLY, and the day Stern ships godzilla_pro 1.16
 * the name matches, the addresses do not, and this is the same bug one version
 * on - with nothing in the log to say so. A name is not a build. There is no
 * fingerprint here that survives a rebuild either (the .text bound moves, and
 * the copy this rig has already differs from the library image by 27992
 * bytes), so the honest gate is an operator assertion and nothing else.
 *
 * What is lost is one diagnostic on one title unless somebody asks for it by
 * name; what is kept is that no run ever again reports another build's memory
 * as fact. The skip lines below say which addresses were skipped and how to
 * turn them on. */
static int gz_addrs_ok(void)
{
    static int v, done;
    if (!done) {
        const char *e = getenv("PAD_GZ_ADDRS");
        done = 1;
        v = (e && e[0] == '1');
        /* Right for the title and still unmapped is unusable either way. */
        if (v && !a_sw_struct()) v = 0;
    }
    return v;
}

/* Read a word only if its address is mapped. A crash reporter that faults is
 * worse than one that says less: the second fault is delivered on a stack that
 * is already inside a signal handler, so it does not report anything at all -
 * it just kills the process. Every walk below goes through this. */
static int gz_word(unsigned long a, unsigned long *out)
{
    if (a < 0x1000ul || (a & 3)) return 0;
    if (!addr_readable((const void *)a)) return 0;
    *out = *(volatile unsigned long *)a;
    return 1;
}

/* Where does THIS title's .text end? Every Spike 2 game is a fixed-address
 * EXEC image loaded at 0x8000, so its own ELF header is sitting in memory at
 * that address and can simply be read: the end of the executable PT_LOAD is
 * the end of .text. Cached; falls back to Godzilla Pro's known end when the
 * header does not parse, which keeps the old behaviour rather than inventing
 * a bound. */
static unsigned long game_text_end(void)
{
    static unsigned long v;
    if (!v) {
        unsigned long base = 0x8000ul;
        unsigned long w, phoff, phnum, phentsz, i;
        v = 0x5d3168ul;                            /* the old, Godzilla bound */
        if (gz_word(base, &w) && w == 0x464c457ful /* "\x7fELF" */
            && gz_word(base + 28, &phoff)
            && gz_word(base + 40, &w)         /* e_ehsize | e_phentsize<<16 */
            && gz_word(base + 44, &phnum)) {  /* e_phnum in the low half   */
            phentsz = (w >> 16) & 0xffff; phnum &= 0xffff;
            for (i = 0; i < phnum && i < 16; i++) {
                unsigned long ph = base + phoff + i * phentsz;
                unsigned long type, vaddr, memsz, flags;
                if (!gz_word(ph, &type) || !gz_word(ph + 8, &vaddr)
                    || !gz_word(ph + 20, &memsz) || !gz_word(ph + 24, &flags))
                    break;
                if (type == 1 && (flags & 1))      /* PT_LOAD, PF_X */
                    if (vaddr + memsz > v) v = vaddr + memsz;
            }
        }
    }
    return v;
}

/* THE FRAME THAT NAMES THE CALLER CAN SIT PAST 512 WORDS, AND PAST THE
 * GAME'S .TEXT (sword_of_rage_le 1.18.0, 2026-09-06). That crash was strlen()
 * under vfprintf() - a printf given text where a %s pointer belonged - and
 * vfprintf's own frame is ~1200 bytes, so the game-side return address lay
 * beyond the 512-word walk above, and the one "hit" its 24 slots showed was a
 * rodata typeinfo pointer. Nothing in the report said who called printf.
 *
 * This second walk goes 4096 words deep and names EVERY executable mapping a
 * word lands in - the game, libc, libstdc++, the shims - because a return
 * address into a library is exactly what tells "the game called printf" from
 * "a library's own thread did", and because Thumb return addresses carry bit
 * 0 set, which the (v & 3) == 0 test above throws away (libc-2.21 is Thumb-2).
 * Reads /proc/self/maps raw, as segv_print_header() does, for the same
 * signal-handler reason. Noisy by construction - a data word can land in a
 * code range - so read it as candidates, innermost first, not as a stack. */
static void segv_stack_libs(unsigned long sp)
{
    long (*rd)(int, void *, unsigned long) = dlsym(RTLD_NEXT, "read");
    static char m[16384];
    static struct { unsigned long lo, hi; const char *name; } ex[96];
    char b[240];
    int nex = 0, fd, i, shown = 0;
    long got, off = 0;
    char *line;
    if (!real_open || !rd) return;
    fd = real_open("/proc/self/maps", 0 /*O_RDONLY*/, 0);
    if (fd < 0) return;
    while ((got = rd(fd, m + off, sizeof m - 1 - (unsigned long)off)) > 0) {
        off += got;
        if ((unsigned long)off >= sizeof m - 1) break;
    }
    m[off] = 0;
    for (line = m; *line && nex < 96; ) {
        char *eol = line, *q = line, *nm, save;
        unsigned long lo = 0, hi = 0;
        while (*eol && *eol != '\n') eol++;
        save = *eol;
        *eol = 0;
        while ((*q >= '0' && *q <= '9') || (*q >= 'a' && *q <= 'f'))
            lo = lo * 16 + (unsigned long)(*q <= '9' ? *q - '0' : *q - 'a' + 10), q++;
        if (*q == '-') q++;
        while ((*q >= '0' && *q <= '9') || (*q >= 'a' && *q <= 'f'))
            hi = hi * 16 + (unsigned long)(*q <= '9' ? *q - '0' : *q - 'a' + 10), q++;
        if (*q == ' ' && q[1] == 'r' && q[3] == 'x') {      /* "r-xp" */
            nm = eol;
            while (nm > q && nm[-1] != ' ') nm--;
            ex[nex].lo = lo; ex[nex].hi = hi;
            ex[nex].name = (nm < eol) ? nm : "(anon)";
            nex++;
        }
        line = save ? eol + 1 : eol;
    }
    for (i = 0; i < 4096 && shown < 40; i++) {
        unsigned long v, a;
        int k;
        if (!gz_word(sp + (unsigned long)i * 4, &v)) break;
        a = v & ~1ul;
        for (k = 0; k < nex; k++) {
            if (a >= ex[k].lo && a < ex[k].hi) {
                snprintf(b, sizeof b, "[segv]   deep[%4d] = 0x%08lx  %.120s+0x%lx\n",
                         i, v, ex[k].name, a - ex[k].lo);
                logmsg(b);
                shown++;
                break;
            }
        }
    }
    snprintf(b, sizeof b, "[segv]   deep walk: %d candidate(s) in %d words\n", shown, i);
    logmsg(b);
}

static void segv_handler(int sig, void *info, void *ucv)
{
    unsigned long *uc = ucv;
    char b[240];            /* the 16-register dump is 217 bytes - 200 was
                             * genuinely truncating pc= off the crash log   */
    (void)sig; (void)info;
    scan_guard_check(uc);   /* never returns if the guarded scan faulted */
    if (!uc) { logmsg("[segv] no context\n"); _exit(99); }

    segv_print_header(uc);

    /* THE TITLE-AGNOSTIC HALF FIRST, because it is the half that is true on
     * every title and the half a crash report cannot do without. It used to
     * sit below the Godzilla-address dumps - the registers inside the audio
     * block, the backtrace at the very end - so on james_bond_le, where those
     * dumps faulted, the one crash this rig most needed to read printed a pc
     * and nothing else. Nothing between here and the header can fault now. */
    snprintf(b, sizeof b,
             "[segv] r0=%08lx r1=%08lx r2=%08lx r3=%08lx r4=%08lx r5=%08lx\n"
             "[segv] r6=%08lx r7=%08lx r8=%08lx r9=%08lx sl=%08lx fp=%08lx\n"
             "[segv] ip=%08lx sp=%08lx lr=%08lx pc=%08lx\n",
             uc[8], uc[9], uc[10], uc[11], uc[12], uc[13],
             uc[14], uc[15], uc[16], uc[17], uc[18], uc[19],
             uc[20], uc[21], uc[22], uc[23]);
    logmsg(b);

    /* No frame pointers, so approximate a backtrace by scanning the stack for
     * words that land inside the game's .text. Noisy but enough to see which
     * subsystem is on the call chain.
     *
     * THE BOUNDS ARE THE TITLE'S OWN, NOT GODZILLA'S (2026-09-01). This scan
     * used 0x16a00..0x5d3168, Godzilla Pro's .text - and james_bond_le's
     * .text runs to 0x79f5b4, so on the first Bond crash every real return
     * address was EXCLUDED and the "backtrace" was 24 round data words that
     * happened to fall in the stale window. game_text_end() reads the bound
     * off the ELF header the game itself is mapped at, so it is right on
     * every title. */
    {
        unsigned long sp = uc[21];
        unsigned long tend = game_text_end();
        int i, shown = 0;
        for (i = 0; i < 512 && shown < 24; i++) {
            unsigned long v;
            if (!gz_word(sp + (unsigned long)i * 4, &v)) break;
            if (v > 0x8000 && v < tend && (v & 3) == 0) {
                snprintf(b, sizeof b, "[segv]   stack[%3d] = 0x%lx\n", i, v);
                logmsg(b);
                shown++;
            }
        }
        segv_stack_libs(sp);
    }

    /* The scene loader thread (0x447440) does no work at all unless the gate
     * byte at 0x7e1a10 is set, and the boot step waits on 0x7e1974. The shim
     * shares the guest address space, so both can just be read here. */
    {
        /* GODZILLA PRO 1.15.0 ADDRESSES, and the danger on another title is not
         * a crash - it is a LIE. EHOH printed "loader_gate=171 boot_ready=93"
         * off unrelated data of its own, in a crash report, as fact. A report
         * that invents findings is worse than one that says less, so these are
         * printed only for the title they came from. */
        unsigned char *gate  = (unsigned char *)0x7e1a10;
        unsigned char *ready = (unsigned char *)0x7e1974;
        unsigned char *run   = (unsigned char *)0x794af5;
        if (gz_addrs_ok() && addr_readable(gate) && addr_readable(ready)
            && addr_readable(run))
            snprintf(b, sizeof b,
                     "[segv] loader_gate[0x7e1a10]=%d boot_ready[0x7e1974]=%d "
                     "thread_run[0x794af5]=%d scene_opens=%d\n",
                     *gate, *ready, *run, scene_opens);
        else
            snprintf(b, sizeof b,
                     "[segv] scene_opens=%d (loader-gate addresses are one"
                     " build's; PAD_GZ_ADDRS=1 to report them)\n", scene_opens);
        logmsg(b);
        snprintf(b, sizeof b,
                 "[segv] filebuf::xsgetn=%d (small=%d) filebuf::underflow=%d "
                 "__basic_file::xsgetn=%d\n",
                 fb_xsgetn_calls, fb_xsgetn_small, fb_underflow_calls,
                 bf_xsgetn_calls);
        logmsg(b);
        {
            int i;
            for (i = 0; i < SBMAX; i++)
                if (sbs[i].rdbuf) sb_report(&sbs[i]);
        }
    }

    /* The boot step at 0x4f0720 runs the whole game init only if dispatch(93)
     * is not vetoed. Statically there is one listener for 93 and it always
     * returns 1, so whatever returns 0 is registered at run time. The event
     * table at 0x7e4d48 is indexed by event id and each entry is a linked list
     * of {handler, priority, next}, so it can just be walked here. */
    {
        /* Also Godzilla Pro 1.15.0's. Walking it on another title produced
         * "[segv] event 93 has NO handlers", which is not a finding about that
         * title - it is this shim reading someone else's memory and stating the
         * result. Same rule as the block above. */
        unsigned long tbl = 0x7e4d48;
        int ev;
        for (ev = 93; gz_addrs_ok() && ev <= 94; ev++) {
            unsigned long node, fn, next;
            int k = 0;
            if (!gz_word(tbl + (unsigned long)ev * 4, &node)) break;
            /* Every dereference is checked. The walk used to trust the list it
             * found, which is fine on the title it was written for and fatal
             * on any other - see gz_addrs_ok() above. */
            while (node && k < 12) {
                if (!gz_word(node, &fn) || !gz_word(node + 8, &next)) {
                    snprintf(b, sizeof b,
                             "[segv] event %d handler[%d]: list node 0x%lx is not"
                             " readable - stopping the walk\n", ev, k, node);
                    logmsg(b);
                    break;
                }
                snprintf(b, sizeof b, "[segv] event %d handler[%d] = 0x%lx prio=%d\n",
                         ev, k, fn, *(unsigned char *)(node + 4));
                logmsg(b);
                node = next;
                k++;
            }
            if (!k) {
                snprintf(b, sizeof b, "[segv] event %d has NO handlers\n", ev);
                logmsg(b);
            }
        }
    }

    /* The wall is in the audio mixer. The mixer walks a static array of eight
     * 64-byte voice slots at 0x7b90c0 (= audio state 0x7b8990 + 0x730), and
     * pulls PCM from the producer/consumer queue at voice+0x38. Frame layout,
     * checked against the reported stack indices:
     *
     *   0x30ed20  push {9 regs}; sub sp,#76   -> its sp = S0 - 112
     *   0x4db74c  push {9 regs}; sub sp,#20   -> entered with sp = S0
     *   pthread_mutex_lock pushes 3 more      -> handler sp = S0 - 68
     *
     * so the voice pointer 0x30ed20 kept at [sp,#44] is stack word 28, and its
     * saved lr is word 44 - which is exactly where 0x2a24ac was reported. */
    if (!gz_addrs_ok()) {
        logmsg("[segv] mixer/loader dump skipped: those addresses were read"
               " out of godzilla_pro 1.15.0 and hold for no other build"
               " (PAD_GZ_ADDRS=1 if you have checked they fit)\n");
    } else {
        unsigned long sp = uc[21];
        unsigned long obj = 0;
        unsigned long base = 0x7b90c0;
        int n;

        /* EVERY READ FROM HERE DOWN GOES THROUGH gz_word(), for the reason
         * stated at that function: a crash reporter that faults reports
         * nothing at all, because the second fault arrives on a stack that is
         * already inside a signal handler. The event walk above was hardened
         * when Bond hit exactly that; this block was left trusting its own
         * addresses and took a user's report down mid-line the next time a
         * wrong title got through the gate (PAD-102). Right title or forced
         * with PAD_GZ_ADDRS=1, nothing below reads differently - the checks
         * only decide whether the report STOPS or FINISHES. */
        if (!gz_word(sp + 28 * 4, &obj)) {
            logmsg("[audio] stack is not readable at sp+112 - no mixer dump\n");
            goto mixer_done;
        }

        snprintf(b, sizeof b,
                 "[audio] mixer voice = 0x%lx  index %ld  queue(r4)=0x%lx "
                 "bytes_wanted(fp)=%lu\n",
                 obj, (long)((obj - base) / 64), uc[12], uc[19]);
        logmsg(b);

        /* r5 holds the out descriptor, which each mixer clone places at a
         * different offset in its own frame, so r5 identifies the clone
         * exactly. The registers themselves are printed above, for every
         * title. */
        snprintf(b, sizeof b, "[audio] out-desc r5 is at caller_sp + %ld\n",
                 (long)(uc[13] - (sp + 68)));
        logmsg(b);
        {
            int i, k, ok;
            unsigned long q[4];
            for (i = 20; i < 52; i += 4) {
                for (k = 0, ok = 1; k < 4; k++)
                    if (!gz_word(sp + (unsigned long)(i + k) * 4, &q[k]))
                        ok = 0;
                if (!ok) break;
                snprintf(b, sizeof b,
                         "[audio] stack[%2d..%2d] = %08lx %08lx %08lx %08lx\n",
                         i, i + 3, q[0], q[1], q[2], q[3]);
                logmsg(b);
            }
        }

        for (n = 0; n < 8; n++) {
            unsigned char *v = (unsigned char *)(base + n * 64);
            unsigned long *vw = (unsigned long *)v;
            if (!addr_readable(v) || !addr_readable(v + 63)) {
                snprintf(b, sizeof b,
                         "[audio] voice[%d] at 0x%lx is not readable - "
                         "stopping the voice dump\n", n, base + n * 64);
                logmsg(b);
                break;
            }
            snprintf(b, sizeof b,
                     "[audio] voice[%d] stream=0x%08lx mixA=0x%08lx mixB=0x%08lx "
                     "pos=%lu queue=0x%08lx en=%d mask=0x%02x vol=%d/%d ch=%d\n",
                     n, vw[0], vw[1], vw[2], vw[3], vw[14],
                     v[0x35], v[0x34],
                     *(short *)(v + 0x30), *(short *)(v + 0x32), v[0x1a]);
            logmsg(b);
        }

        /* voice+0 is a stream/format descriptor: +0x10 is the total length the
         * mixer compares the cursor against. Print it for whichever voice the
         * mixer was on. */
        if (obj >= base && obj < base + 512) {
            unsigned long st;
            if (!gz_word(obj, &st)) {
                snprintf(b, sizeof b, "[audio] faulting voice 0x%lx is not "
                         "readable\n", obj);
                logmsg(b);
                goto mixer_pool;
            }
            snprintf(b, sizeof b, "[audio] faulting voice stream desc = 0x%lx\n", st);
            logmsg(b);
            if (st > 0x10000 && st < 0xb0000000) {
                unsigned long s[8];
                int i, ok;
                for (i = 0, ok = 1; i < 8; i++)
                    if (!gz_word(st + (unsigned long)i * 4, &s[i])) ok = 0;
                if (ok) {
                    snprintf(b, sizeof b,
                             "[audio]   +00=0x%08lx +04=0x%08lx +08=0x%08lx +0c=0x%08lx\n"
                             "[audio]   +10=0x%08lx(len) +14=0x%08lx +18=0x%08lx +1c=0x%08lx\n",
                             s[0], s[1], s[2], s[3], s[4], s[5], s[6], s[7]);
                    logmsg(b);
                }
            }
        }

    mixer_pool:

        /* 0x7b8990+0x100 is the object the teardown path at 0x2a2044 hands the
         * queue back to, i.e. the queue pool/owner. */
        {
            unsigned long pool = 0;
            if (!gz_word(0x7b8990 + 0x100, &pool)) {
                logmsg("[audio] no queue pool pointer at 0x7b8a90 in this"
                       " title\n");
                goto mixer_done;
            }
            snprintf(b, sizeof b, "[audio] queue pool [0x7b8a90] = 0x%lx\n", pool);
            logmsg(b);
            /* 0x458e98 returns NULL when the free ring is empty, which it
             * tests as [pool+0x84] == [pool+0x74] before it ever gets as far
             * as open()ing the sound file. Print the ring so the two NULL
             * paths can be told apart. */
            if (pool > 0x10000 && pool < 0xb0000000) {
                unsigned long p[0xc0 / 4];
                int i, ok;
                for (i = 0, ok = 1; i < (int)(sizeof p / sizeof p[0]); i++)
                    if (!gz_word(pool + (unsigned long)i * 4, &p[i])) {
                        p[i] = 0; ok = 0;
                    }
                if (!ok) {
                    snprintf(b, sizeof b, "[audio] queue pool 0x%lx is not "
                             "fully readable - stopping the pool dump\n", pool);
                    logmsg(b);
                    goto mixer_done;
                }
                snprintf(b, sizeof b,
                         "[audio] pool head[+74]=0x%08lx limit[+7c]=0x%08lx "
                         "end[+84]=0x%08lx  free_ring_empty=%d\n",
                         p[0x74 / 4], p[0x7c / 4], p[0x84 / 4],
                         p[0x84 / 4] == p[0x74 / 4]);
                logmsg(b);
                snprintf(b, sizeof b,
                         "[audio] pool +60=%08lx +64=%08lx +68=%08lx +6c=%08lx "
                         "+70=%08lx +78=%08lx +80=%08lx +bc=%08lx\n",
                         p[0x60 / 4], p[0x64 / 4], p[0x68 / 4], p[0x6c / 4],
                         p[0x70 / 4], p[0x78 / 4], p[0x80 / 4], p[0xbc / 4]);
                logmsg(b);

                /* The streaming worker (thread body 0x459184) does, before
                 * anything else:
                 *     ldrb r3,[0x7acb54]; cmp r3,#0; bne .-4
                 * The byte is loaded ONCE and the branch targets the compare,
                 * so a non-zero read spins that thread forever. If the worker
                 * never runs, queues are never recycled and the pool of 16
                 * empties permanently. */
                {
                    snprintf(b, sizeof b,
                             "[audio] worker spin gate = %d "
                             "(non-zero at thread start = worker wedged; "
                             "-1 = this title has no gate at PAD_AUDIO_GATE)\n",
                             gate_val());
                    logmsg(b);
                }

                /* Three lists hang off the pool: +0x94 the worker's working
                 * list, +0x9c the in-use list 0x458e98 pushes onto, +0xa4 the
                 * released list 0x458674 pushes onto. Count them. */
                {
                    int off[3]; int k;
                    off[0] = 0x94; off[1] = 0x9c; off[2] = 0xa4;
                    for (k = 0; k < 3; k++) {
                        unsigned long head = pool + off[k];
                        unsigned long node = 0;
                        int cnt = 0, broke = 0;
                        if (!gz_word(head, &node)) {
                            snprintf(b, sizeof b, "[audio] pool list +%02x : head "
                                     "0x%lx is not readable\n", off[k], head);
                            logmsg(b);
                            continue;
                        }
                        while (node && node != head && cnt < 64) {
                            unsigned long q, qw[4], next;
                            if (!gz_word(node + 8, &q)) { broke = 1; break; }
                            if (cnt < 4 && q > 0x10000 && q < 0xb0000000
                                && gz_word(q + 8, &qw[0])
                                && gz_word(q + 16, &qw[1])
                                && gz_word(q + 0x30, &qw[2])
                                && gz_word(q + 0x44, &qw[3])) {
                                snprintf(b, sizeof b,
                                         "[audio]   list+%02x[%d] queue=0x%lx fd=%ld "
                                         "total=%lu avail=%ld pops=%lu\n",
                                         off[k], cnt, q, (long)qw[0], qw[1],
                                         (long)qw[2], qw[3]);
                                logmsg(b);
                            }
                            if (!gz_word(node, &next)) { broke = 1; break; }
                            node = next;
                            cnt++;
                        }
                        snprintf(b, sizeof b, "[audio] pool list +%02x : %d entries%s\n",
                                 off[k], cnt,
                                 broke ? " (walk stopped: unreadable node)" : "");
                        logmsg(b);
                    }
                }
            }
        }
    mixer_done:
        logmsg("[audio] --- end of the mixer dump ---\n");
    }

    /* The stack backtrace used to be here. It is printed right after the
     * header now, so that a title whose dumps above are skipped or stopped
     * still gets it - see the note there. */
    _exit(99);
}

int shim_sigaction(int sig, const void *act, void *old) __asm__("sigaction");
int shim_sigaction(int sig, const void *act, void *old)
{
    if (!real_sigaction) real_sigaction = dlsym(RTLD_NEXT, "sigaction");
    /* THE TAIL CALL AT THE FOOT OF THIS FUNCTION IS A BRANCH, NOT A CALL, and
     * on godzilla_le 1.16 the pointer it branches to had been overwritten with
     * a game-text address whose bit 0 flipped the CPU into Thumb - see
     * sigaction_ptr_ok(). Check before every path that can reach it. Refusing
     * the registration costs the guest one handler; taking the branch cost it
     * the whole run, four seconds after Start, every time. */
    if (!sigaction_ready()) return -1;
    if (sig == 11 && getenv_pad()) {   /* SIGSEGV */
        unsigned char mine[160];
        int i;
        for (i = 0; i < 160; i++) mine[i] = 0;
        *(void **)mine = (void *)segv_handler;
        *(int *)(mine + 132) = 4;          /* SA_SIGINFO */
        return real_sigaction(sig, mine, old);
    }
    /* HEADER mode holds SIGSEGV, so the game's own registration is RECORDED
     * rather than installed - otherwise it would overwrite our handler and we
     * would be back to reporting nothing. It still runs, from ours; see
     * segv_header_handler. Reporting an old handler the game never installed
     * would be a lie, so `old` gets what we are holding on its behalf. */
    if ((sig == 11 || sig == 7) && act && segv_header_on()) {
        void **fn    = sig == 7 ? &game_bus_fn    : &game_segv_fn;
        int   *flags = sig == 7 ? &game_bus_flags : &game_segv_flags;
        if (old) {
            unsigned char *o = old;
            int i;
            for (i = 0; i < 160; i++) o[i] = 0;
            *(void **)o = *fn;
            *(int *)(o + 132) = *flags;
        }
        *fn    = *(void **)act;
        *flags = *(const int *)((const unsigned char *)act + 132);
        return 0;
    }
    return real_sigaction(sig, act, old);
}

void *shim_signal(int sig, void *h) __asm__("signal");
void *shim_signal(int sig, void *h)
{
    static void *(*real_signal)(int, void *);
    if (!real_signal) real_signal = dlsym(RTLD_NEXT, "signal");
    if (sig == 11 || sig == 7) {
        /* NOTE, found while building item 41's reporter: this path used to
         * DROP h on the floor - it called sigaction(11, NULL, NULL), which
         * installs nothing, so a game that registers its SIGSEGV handler via
         * signal() rather than sigaction() ended up with no handler at all.
         * That is one way a fault becomes qemu's `uncaught target signal 11`
         * with nothing logged. Record it now so header mode can delegate to
         * it, exactly as the sigaction path does. SIGBUS is held the same way. */
        void **fn    = sig == 7 ? &game_bus_fn    : &game_segv_fn;
        int   *flags = sig == 7 ? &game_bus_flags : &game_segv_flags;
        void *prev = *fn;
        if (h && segv_header_on()) { *fn = h; *flags = 0; }
        else                       { shim_sigaction(sig, 0, 0); }
        return prev;
    }
    return real_signal(sig, h);
}

extern int usleep(unsigned);

/* GStreamer element creation returns NULL for anything the platform cannot
 * provide, and a missing hardware decoder is the likeliest source of a null
 * object in this container. */
void *shim_gst_element_factory_make(const char *fac, const char *name) __asm__("gst_element_factory_make");
void *shim_gst_element_factory_make(const char *fac, const char *name)
{
    static void *(*real_make)(const char *, const char *);
    void *r;
    char b[200];
    if (!real_make) real_make = dlsym(RTLD_NEXT, "gst_element_factory_make");
    r = real_make(fac, name);
    /* BUDGETED and saturating: once the game reaches attract mode it rebuilds
     * the video pipeline about 200 times a SECOND (600 element creations/s)
     * because vpudec can never succeed, so this line alone was the log's
     * dominant cost. The running total is still the health signal - see task
     * 1a - so keep counting it, just stop writing it out. */
    {
        static unsigned long n;
        static int keep = -1;
        if (keep == -1) { char *p = getenv("PAD_GST_LOG"); keep = p && p[0] == '1'; }
        if (keep || n < 64) {
            if (n < 64) n++;
            snprintf(b, sizeof b, "[gst] factory_make(\"%s\",\"%s\") -> %s\n",
                     fac ? fac : "?", name ? name : "?", r ? "ok" : "NULL");
            logmsg(b);
        } else if (n == 64) {
            n++;
            logmsg("[gst] further factory_make calls not logged; use "
                   "PAD_GST_LOG=1 to keep them\n");
        }
    }
    /* THROTTLE THE RETRY. The game has no back-off: the pipeline fails, it is
     * torn down and immediately rebuilt, ~200 times a second forever. That
     * burns CPU and leaks about 6.5 MB/s of RSS - the guest went from 1.0 GB to
     * 2.7 GB and kept climbing - which is the real answer to "why does it use so
     * much memory". Sleeping in the decoder's own factory call caps the retry
     * rate without touching anything else. It does NOT fix video (see task 3);
     * it stops a failure that cannot succeed from consuming the machine.
     * PAD_GST_US=0 restores the free-run. */
    if (fac && fac[0] == 'v' && fac[1] == 'p' && fac[2] == 'u') {
        static int us = -1;
        if (us == -1) {
            char *p = getenv("PAD_GST_US");
            us = 100000;                    /* 10 rebuilds a second, not 200 */
            if (p) { us = 0; while (*p >= '0' && *p <= '9') us = us * 10 + (*p++ - '0'); }
        }
        if (us > 0) usleep((unsigned)us);
    }
    return r;
}

/* ---------------- virtual i2c NVRAM ----------------------------------- *
 * The board's persistent storage hangs off /dev/i2c-1. Modelled here as a
 * set of plain EEPROM-style pages: a write message carries an address then
 * data, a read message returns bytes from the current pointer.
 */
#define I2C_SLAVE       0x0703
#define I2C_SLAVE_FORCE 0x0706
#define I2C_FUNCS       0x0705
#define I2C_RDWR        0x0707
#define I2C_M_RD        0x0001

#define NSLOT     8
#define SLOTSIZE  65536
static unsigned char store[NSLOT][SLOTSIZE];
static int slot_addr[NSLOT];
static int slot_used;
static int cur_slot[MAXFD];
static unsigned int cur_ptr[NSLOT];
/* ITEM 17: env-tunable. The fixed 120 was spent inside the first second of
 * boot on every run this rig ever made, so the RUNTIME i2c traffic - the 250
 * transfers per 924 ms maintenance cycle that hold the node bus thread for
 * 681 ms - had never once been seen. PAD_I2C_LOG=<n> sets it. */
static int i2c_log_budget = 120;
static void i2c_log_init(void)
{
    static int done;
    char *p;
    if (done) return;
    done = 1;
    p = getenv("PAD_I2C_LOG");
    if (p && *p) {
        int v = 0;
        while (*p >= '0' && *p <= '9') v = v * 10 + (*p++ - '0');
        i2c_log_budget = v;
    }
}

struct i2c_msg { unsigned short addr, flags, len; unsigned char *buf; };
struct i2c_rdwr { struct i2c_msg *msgs; unsigned int nmsgs; };

/* A termios image for the node bus port. c_cflag starts at B115200|CS8|CREAD|
 * CLOCAL so a read-back before any TCSETS still looks like a working port. */
static unsigned char tio[64] = {
    0,0,0,0,   0,0,0,0,   0xb2,0x18,0,0,   0,0,0,0
};
static int tio_seen;
static int tio_log = 12;

/* struct serial_struct, 60 bytes on 32-bit: type=1 at +0, xmit_fifo_size=32
 * at +20, baud_base=4000000 at +28. Everything else starts zeroed. */
static unsigned char ser[96] = {
    1,0,0,0,   0,0,0,0,   0,0,0,0,   0,0,0,0,
    0,0,0,0,   32,0,0,0,  0,0,0,0,   0x00,0x09,0x3d,0x00
};
static int ser_seen;

/* ITEM 17: the cabinet SPI transfer counter (PAD_CAB_PROBE=1). File scope so
 * the node bus read path can stamp [nbsilent] lines with it - this counter is
 * the one timebase BOTH logs can see (ringwatch reads it out of NodeRec.cur,
 * the shim prints it), so a cabinet-poll gap and a silent-read train can be
 * joined EXACTLY, with no cross-clock alignment step at all. */
static unsigned cab_ctr;

/* ══ PAD_CAB_DIP=<n> - THE CPU BOARD'S COUNTRY DIP SWITCHES (PAD-149) ═══════
 *
 * A Spike 2 CPU board carries an 8-position DIP bank, SW1, and Stern's own
 * SPIKE system manual names what it is for: "8 bank dip switch for setting
 * the country codes". The game reads it as switch ids 17..24 "DIP 1".."DIP 8"
 * at NODE 0, BITS 0..7 - byte 0 of the cabinet word - ACTIVE LOW.
 *
 * <n> is the bank as the game sees it: bit k set = DIP k+1 ON (closed). The
 * wire therefore carries ~n, and that is MEASURED, not assumed: stranger_things
 * 1.12.0 with PAD_CAB_DIP=6 (byte 0 = f9) holds 0x0608 in its switch word at
 * 0x7b9bee, and its country init (0x41c71c) reads (word >> 8) & 0x7f = 6 as
 * the reported country, 0xff meaning "no DIP bank". So all eight OFF - the rig's
 * at-rest ff, and a US machine from the factory - reports 0, which is U.S.A.
 * in the game's own 30-entry country table (0 U.S.A. ... 6 FRANCE ... 29
 * INDONESIA).
 *
 * What the game does with it is ITS business, and that is the point of feeding
 * the switches rather than writing its settings: on a change it records the new
 * DIP country (0x7e2cb8), runs its coinage resets (0x37c3f0, 0x412070) and
 * marks the stored country for the operator to confirm, exactly as it would on
 * a machine whose switches were moved.
 *
 * Applied to EVERY cabinet word handed over - a rebuilt one, a tapped one and
 * the synthesized at-rest one - because the first version of this knob lived
 * only in the synthesized branch, which is the one only a title with no
 * findable switch table ever reaches. */
static int cab_dip_on = -1;
static unsigned char cab_dip_wire;

static void cab_dip_apply(unsigned char *bits)
{
    if (cab_dip_on == -1) {
        const char *dp = getenv("PAD_CAB_DIP");
        unsigned v = 0;
        int any = 0;
        cab_dip_on = 0;
        if (dp && *dp) {
            if (dp[0] == '0' && (dp[1] == 'x' || dp[1] == 'X')) {
                for (dp += 2; *dp; dp++) {
                    if (*dp >= '0' && *dp <= '9') v = v * 16 + (unsigned)(*dp - '0');
                    else if (*dp >= 'a' && *dp <= 'f') v = v * 16 + (unsigned)(*dp - 'a' + 10);
                    else if (*dp >= 'A' && *dp <= 'F') v = v * 16 + (unsigned)(*dp - 'A' + 10);
                    else break;
                    any = 1;
                }
            } else {
                for (; *dp >= '0' && *dp <= '9'; dp++) {
                    v = v * 10 + (unsigned)(*dp - '0');
                    any = 1;
                }
            }
            if (any && v <= 0xffu) {
                char m[200];
                cab_dip_on = 1;
                cab_dip_wire = (unsigned char)(~v & 0xffu);
                snprintf(m, sizeof m,
                         "[cabdip] CPU DIP switches SW1 = %u: the game reads "
                         "country %u (cabinet byte 0 = %02x, active low)\n",
                         v, v & 0x7fu, cab_dip_wire);
                logmsg(m);
            } else {
                logmsg("[cabdip] PAD_CAB_DIP is not a number 0..255; "
                       "the DIP switches stay as they are\n");
            }
        }
    }
    if (cab_dip_on == 1) bits[0] = cab_dip_wire;
}

static int slot_for(int addr)
{
    int i;
    for (i = 0; i < slot_used; i++) if (slot_addr[i] == addr) return i;
    if (slot_used < NSLOT) { slot_addr[slot_used] = addr; return slot_used++; }
    return 0;
}

static void hex(char *out, const unsigned char *p, int n)
{
    static const char d[] = "0123456789abcdef";
    int i;
    if (n > 16) n = 16;
    for (i = 0; i < n; i++) { *out++ = d[p[i] >> 4]; *out++ = d[p[i] & 15]; }
    *out = 0;
}

/* hex() caps at 16 bytes, and EVERY node bus frame longer than that has been
 * silently cut off in every log this rig has ever written. The census entries
 * "86 <64 bytes>" and "41 <12 bytes>" were read off truncated lines and are
 * wrong about the payload. Anything that logs a whole frame uses this instead.
 *
 * AND THEN THE SAME TRAP CAME BACK AT THE NEW LIMIT. This capped at 64, so the
 * LED frames on nodes 7/12/14 - whose own length byte says up to 118 - were
 * still being cut off, and every one of them logged as exactly 64 bytes. That
 * produced a confident and wrong conclusion: "everything caps at 64 bytes and a
 * long update is chunked" is a description of THIS FUNCTION, not of the
 * protocol. It also made the strip-board mask/data split impossible to find,
 * because the data was simply missing.
 *
 * The test that catches it costs nothing and is worth keeping in mind for any
 * framed protocol: a frame's own length field must agree with how many bytes
 * were logged. Here `len == plen + 3`, and 3573 frames disagreed - every single
 * one of them observed at exactly the cap.
 *
 * 255 is past the 118 seen and past what a 0x100-byte length byte can express.
 * Callers must give it HEXBUF bytes. */
#define HEXMAX 255
#define HEXBUF (HEXMAX * 2 + 1)
static void hex64(char *out, const unsigned char *p, int n)
{
    static const char d[] = "0123456789abcdef";
    int i;
    if (n > HEXMAX) n = HEXMAX;
    for (i = 0; i < n; i++) { *out++ = d[p[i] >> 4]; *out++ = d[p[i] & 15]; }
    *out = 0;
}

/* The NVRAM is the machine's identity, settings, audits and scores, so it has
 * to survive a restart the way the real board does. */
#define NV_PATH "/data/nvram.bin"

/* ...AND IT IS ONE MACHINE'S, NOT ONE DISK'S. A real Spike 2 EEPROM sits on the
 * CPU board of a cabinet that runs ONE game; this rig has one rootfs that runs
 * every title, so a single /data/nvram.bin meant godzilla, TMNT and
 * stranger_things all read and wrote the SAME 64 KB - each interpreting the
 * other's bytes at its own adjustment offsets. The game's own file-based stores
 * under /data/nv/<title>/ were already per-title; this one was the outlier.
 *
 * The split is still right for the reason above. But the ATTRIBUTION that was
 * written here on 2026-08-17 was WRONG, and it is corrected rather than deleted
 * because it was believed long enough to aim a day's work:
 *
 *   CLAIMED: two godzilla runs, then stranger_things put "THIS MACHINE WILL NOT
 *   OPERATE IN THIS COUNTRY" on the glass, so the COUNTRY CODE adjustment was
 *   read out of bytes another title wrote.
 *
 *   MEASURED, 2026-08-18, by actually comparing the two files: /data/nvram.bin
 *   is ITSELF a stranger_things EEPROM - it contains "SPI-STR-19358604" at
 *   0x100 and the string "stranger_things_le" at 0x150 - and ST's per-title
 *   copy differs from it in SIXTEEN BYTES out of 65536 (a serial and two
 *   timestamps, at 0x10d, 0x13f..0x14d and 0x18c). There is no godzilla content
 *   in it to misread. Cross-title contamination is NOT what causes the refusal,
 *   and going per-title neither caused nor could have fixed it.
 *
 *   What the EEPROM actually shows: an ident block and a date, and an
 *   adjustment area that is ALL ZEROS. The machine is unconfigured, not
 *   mis-configured.
 *
 * A missing per-title file is SEEDED from the shared one rather than started
 * blank, because that file holds real settings and real high scores and this
 * change must not be the thing that loses them. PAD_NV_BLANK=1 skips the seed
 * for a deliberately fresh machine - but note that stranger_things does NOT
 * survive a fresh one: on both an all-zero and an all-0xFF chip it aborts in
 * cereal ("unregistered polymorphic type (Bitmap)") before the node bus starts,
 * which is its own defect and not this function's. */
static const char *nv_path(void)
{
    static char p[160];
    const char *g, *c;
    int safe = 1;
    if (p[0]) return p;
    g = getenv("PAD_GAME");
    /* No string.h here - this object is built -nostdlib. A title name with a
     * slash in it would escape /data, so check by hand. */
    for (c = g; c && *c; c++)
        if (*c == '/') { safe = 0; break; }
    if (g && *g && safe)
        snprintf(p, sizeof p, "/data/nvram-%s.bin", g);
    else
        snprintf(p, sizeof p, "%s", NV_PATH);
    return p;
}
static int nv_loaded;

/* ★ THE CABINET IDENTITY RECORD, EEPROM BYTES 0..51 - AND WHY A BLANK ONE
 * SWITCHED STRANGER THINGS' PROJECTOR OFF (item 80 sweep, 2026-09-05).
 *
 * The engine keeps the cabinet's identity in the first 52 bytes of the i2c
 * EEPROM (slave 0x50), encoded: word 0 seeds a linear congruential generator
 * (state = state * 0x19660d + 1, key = state >> 8, a zero key reads as 1 -
 * stranger_things 1.12.0 0x37d738), and each of the next twelve words holds
 * one record byte as byte * key + junk, decoded by plain division
 * (0x50b670 is __aeabi_uidiv). The twelve bytes: [0..3] serial, [4..7] the
 * MODEL CODE, [8..9] a u16, [10..11] the 16-bit byte sum of [0..9]
 * inverted. Reader 0x238de4; the model codes it is compared with are
 * Stern's cabinet codes - Q1/Y1 read as Pro, Q2 as Premium, Q3/Y2 as LE
 * (checker 0x81110, the table it fills at 0x770c1c+0x50) - and a model
 * beginning "999" is a WILDCARD: the reader substitutes the build's own
 * compiled-in model (0x71ada4 -> "Q3" on the LE build).
 *
 * The donor EEPROM this rig seeds every title from has that record ALL
 * ZERO - an unconfigured machine. Zeros decode to zeros, the sum check
 * fails, and the reader burns a retry counter (0x71e994, starts at 5) and
 * then, for the rest of the run, RETURNS WITHOUT WRITING ITS OUTPUT. The
 * model checker (0x81110) then compares uninitialised stack against the
 * codes, lands on "non-empty, unknown" = Pro, and the projector class
 * (0x811cc, the only caller of the renderer setter 0x3b44b0) clears the
 * renderer's display-2 byte +0x104 - the same gate mando's topper hangs on
 * (item 67). Measured live: renderer +0x104 = 0, the identity cache flag
 * 0x778f44 = 0, the retry counter 0, one 52-byte read of zeros at t=58.
 *
 * So: when the record is blank, write one - serial from the ident string
 * the donor left at 0x100 ("SPI-STR-19358356"), model "999" so the GAME
 * picks its own model for the card it is (the LE build says LE, a Pro
 * build says Pro; nothing here names a title), junk 0 so decode is exact.
 * The format is the engine's, not this title's: the same generator and the
 * same "999" string sit in the Dungeons & Dragons build. A configured
 * EEPROM (any non-zero byte in the record) is left alone. */
static void nv_ident_seed(void)
{
    unsigned char *e = store[0];
    unsigned char rec[12];
    unsigned serial = 0, state, key, sum = 0, w, i;
    char m[240];
    for (i = 0; i < 52; i++) if (e[i]) return;
    for (i = 0x100; i < 0x120 && e[i]; i++)
        serial = (e[i] >= '0' && e[i] <= '9') ? serial * 10 + (unsigned)(e[i] - '0') : 0;
    rec[0] = (unsigned char)serial;        rec[1] = (unsigned char)(serial >> 8);
    rec[2] = (unsigned char)(serial >> 16); rec[3] = (unsigned char)(serial >> 24);
    rec[4] = '9'; rec[5] = '9'; rec[6] = '9'; rec[7] = 0;
    rec[8] = 0; rec[9] = 0;
    for (i = 0; i < 10; i++) sum += rec[i];
    sum = ~sum & 0xffffu;
    rec[10] = (unsigned char)sum; rec[11] = (unsigned char)(sum >> 8);
    state = 0x50414400u ^ serial;                       /* any seed; "PAD" */
    e[0] = (unsigned char)state;         e[1] = (unsigned char)(state >> 8);
    e[2] = (unsigned char)(state >> 16); e[3] = (unsigned char)(state >> 24);
    for (i = 0; i < 12; i++) {
        state = state * 0x19660du + 1u;
        key = state >> 8;
        if (!key) key = 1;
        w = rec[i] * key;
        e[4 + 4 * i]     = (unsigned char)w;
        e[4 + 4 * i + 1] = (unsigned char)(w >> 8);
        e[4 + 4 * i + 2] = (unsigned char)(w >> 16);
        e[4 + 4 * i + 3] = (unsigned char)(w >> 24);
    }
    snprintf(m, sizeof m, "[i2c] cabinet identity record was blank (an "
             "unconfigured machine): wrote one - serial %u, model 999 = the "
             "game uses its own build's model - so the model check reads this "
             "card's model, not uninitialised stack\n", serial);
    logmsg(m);
}

/* ══ PAD_NV_POKE ═════════════════════════════════════════════════════════
 *
 * PAD_NV_POKE=<lo>[-<hi>]:<val>[,...]   (all hex, e.g. "40-ff:01,200:1e")
 *
 * Overwrite EEPROM bytes after load, before the game sees them. This exists to
 * find ONE number: the offset stranger_things keeps its COUNTRY CODE at. The
 * static route is exhausted - the country table (0x731aac, 30 records, stride
 * 36, +24 name msgid, +32 index 0..29) is reached through the table registry at
 * 0x719b54, whose base 0x719b48 has 674 references and is therefore no
 * shortcut. But the shim OWNS the EEPROM and the screen oracle can now read the
 * glass, so the offset can simply be searched for: fill a range, see whether
 * the refusal screen changes, bisect.
 *
 * SAVES ARE DISABLED WHENEVER THIS IS SET, and that is not a detail. The file
 * being probed holds real settings and real high scores, and nv_save() runs on
 * every EEPROM write the game makes - so without this, one probe run would
 * write its own poked bytes back over the machine's actual NVRAM and the
 * evidence and the data would be destroyed together. A probe must not be able
 * to damage the thing it is measuring. */
static int nv_poke_on(void)
{
    const char *p = getenv("PAD_NV_POKE");
    return p && *p;
}

/* Hex parse in place; *nd is the digit count, so "no digits" is distinguishable
 * from a legitimate zero. No string.h here - this object is built -nostdlib. */
static unsigned nv_hex(const char **s, int *nd)
{
    unsigned v = 0;
    *nd = 0;
    for (;;) {
        char c = **s;
        unsigned d;
        if (c >= '0' && c <= '9') d = (unsigned)(c - '0');
        else if (c >= 'a' && c <= 'f') d = (unsigned)(c - 'a') + 10u;
        else if (c >= 'A' && c <= 'F') d = (unsigned)(c - 'A') + 10u;
        else break;
        v = v * 16u + d;
        (*s)++;
        (*nd)++;
    }
    return v;
}

static void nv_poke_apply(void)
{
    const char *p = getenv("PAD_NV_POKE");
    char m[240];
    unsigned total = 0;
    int nd;
    if (!p || !*p) return;
    while (*p) {
        unsigned lo, hi, val, i;
        lo = nv_hex(&p, &nd);
        if (!nd) break;
        hi = lo;
        if (*p == '-') { p++; hi = nv_hex(&p, &nd); if (!nd) break; }
        if (*p != ':') break;
        p++;
        val = nv_hex(&p, &nd);
        if (!nd) break;
        if (hi < lo || hi >= SLOTSIZE) {
            snprintf(m, sizeof m, "[i2c] POKE 0x%04x..0x%04x REFUSED: out of "
                     "range (EEPROM is 0x%x bytes)\n", lo, hi, SLOTSIZE);
            logmsg(m);
            break;
        }
        for (i = lo; i <= hi; i++) store[0][i] = (unsigned char)val;
        total += hi - lo + 1u;
        snprintf(m, sizeof m, "[i2c] POKE 0x%04x..0x%04x = 0x%02x\n",
                 lo, hi, val & 0xffu);
        logmsg(m);
        if (*p == ',') p++; else break;
    }
    snprintf(m, sizeof m, "[i2c] %u EEPROM bytes poked; SAVES ARE DISABLED for "
             "this run so the real NVRAM file cannot be damaged by a probe\n",
             total);
    logmsg(m);
}

/* ══ PAD_FACTORY_HZ=50|60 - WHICH MAINS THE CPU BOARD WAS BUILT FOR (PAD-149) ═
 *
 * The Spike 2 CPU board was sold in a 60 Hz version for US games and a 50 Hz
 * version for European ones, and the game refuses to run a 60 Hz board on 50
 * Hz mains: "THIS MACHINE WILL NOT OPERATE IN THIS COUNTRY". The board says
 * which it is in bytes [8..9] of the cabinet identity record (see
 * nv_ident_seed above for the encoding). READ OFF THE INSTRUCTIONS in
 * stranger_things 1.12.0's mains check 0x23996c, same shape in deadpool_pro
 * 1.16.0 (0x1506e4) and godzilla_pro 1.16.0 (0x3eaeb4):
 *
 *   measured 57..63 Hz                 -> passes, whatever the board says
 *   anything else                      -> passes only if [8..9] == 50
 *   otherwise                          -> flag 3, refusal screen 8 or 9
 *
 * So 50 makes a European board, and 60 - what the field means for anything
 * that is not 50 - makes a US one again. The rig's own seeded record carries
 * 0, which reads as US. The mains the board is plugged into is run_game.sh's
 * PAD_MAINS_HZ; this is only the board.
 *
 * Written into the loaded EEPROM image, so it is saved with it like any other
 * board state; a later run that does not set the variable keeps the board it
 * had, and a 60 Hz mains passes on either kind. A record that does not decode
 * to a valid checksum is left alone rather than rewritten into one. */
static unsigned nv_udiv(unsigned n, unsigned d)
{
    /* No libgcc division helper in this object; shift-and-subtract. */
    unsigned q = 0;
    int b;
    for (b = 31; b >= 0; b--) {
        if ((n >> b) >= d) {
            n -= d << b;
            q |= 1u << b;
        }
    }
    return q;
}

/* The record's twelve bytes out of the EEPROM, or 0 when it does not decode
 * or fails its check (*seed gets word 0, the generator's start). */
static int nv_ident_decode(unsigned char *rec, unsigned *seed)
{
    unsigned char *e = store[0];
    unsigned state, key, w, sum, i;
    *seed = (unsigned)e[0] | (unsigned)e[1] << 8 | (unsigned)e[2] << 16 |
            (unsigned)e[3] << 24;
    state = *seed;
    for (i = 0; i < 12; i++) {
        state = state * 0x19660du + 1u;
        key = state >> 8;
        if (!key) key = 1;
        w = (unsigned)e[4 + 4 * i] | (unsigned)e[5 + 4 * i] << 8 |
            (unsigned)e[6 + 4 * i] << 16 | (unsigned)e[7 + 4 * i] << 24;
        w = nv_udiv(w, key);
        if (w > 0xffu) {
            logmsg("[i2c] cabinet identity record does not decode; the board "
                   "is left as it is\n");
            return 0;
        }
        rec[i] = (unsigned char)w;
    }
    for (sum = 0, i = 0; i < 10; i++) sum += rec[i];
    if (((unsigned)rec[10] | (unsigned)rec[11] << 8) != (~sum & 0xffffu)) {
        logmsg("[i2c] cabinet identity record fails its checksum; the board "
               "is left as it is\n");
        return 0;
    }
    return 1;
}

/* Fix the check and write the record back under the same seed. */
static void nv_ident_encode(unsigned char *rec, unsigned seed)
{
    unsigned char *e = store[0];
    unsigned state = seed, key, w, sum, i;
    for (sum = 0, i = 0; i < 10; i++) sum += rec[i];
    sum = ~sum & 0xffffu;
    rec[10] = (unsigned char)sum;
    rec[11] = (unsigned char)(sum >> 8);
    for (i = 0; i < 12; i++) {
        state = state * 0x19660du + 1u;
        key = state >> 8;
        if (!key) key = 1;
        w = rec[i] * key;
        e[4 + 4 * i]     = (unsigned char)w;
        e[4 + 4 * i + 1] = (unsigned char)(w >> 8);
        e[4 + 4 * i + 2] = (unsigned char)(w >> 16);
        e[4 + 4 * i + 3] = (unsigned char)(w >> 24);
    }
}

static void nv_factory_hz_apply(void)
{
    const char *p = getenv("PAD_FACTORY_HZ");
    unsigned char rec[12];
    unsigned seed, want, had;
    char m[240];
    if (!p || !*p) return;
    if (p[0] == '5' && p[1] == '0' && !p[2]) want = 50;
    else if (p[0] == '6' && p[1] == '0' && !p[2]) want = 60;
    else {
        logmsg("[i2c] PAD_FACTORY_HZ must be 50 or 60; the board is left as "
               "it is\n");
        return;
    }
    if (!nv_ident_decode(rec, &seed)) return;
    had = (unsigned)rec[8] | (unsigned)rec[9] << 8;
    if ((had == 50) == (want == 50)) {
        snprintf(m, sizeof m, "[i2c] CPU board is already a %u Hz board "
                 "(identity record says %u)\n", want, had);
        logmsg(m);
        return;
    }
    rec[8] = (unsigned char)want;
    rec[9] = 0;
    nv_ident_encode(rec, seed);
    snprintf(m, sizeof m, "[i2c] CPU board made a %u Hz board (identity record "
             "line frequency %u -> %u)\n", want, had, want);
    logmsg(m);
}

/* ══ PAD_MODEL=<code> - WHICH MODEL THE MACHINE IS: Pro, Premium, LE, SLE (PAD-519) ═
 *
 * One Premium/LE card runs every Premium, LE and SLE of a title; the machine
 * says which it is with the MODEL CODE in bytes [4..7] of the cabinet identity
 * record (see nv_ident_seed above). The game's classifier takes three code
 * strings per class (batman 1.14.0 0x2b53c0: LE "I0", Premium "I2", SLE "I3");
 * a Pro build answers Pro for every code. The service menu names the machine
 * by it (Batman on "I3": "BATMAN SLE", code I3), and a class's alternate code
 * can carry a title of its own (Elvira "X2": "ELVIRA'S BLOOD RED KISS LE").
 * The boot screen does NOT follow it (its title is compiled in: Batman on
 * "I3" still boots "BATMAN PRE"). "999" is
 * the engine's wildcard - the build's own compiled-in model, what the seeded
 * record says.
 * The codes a card takes are read off its binary by the app
 * (plugins/stern/cabinet_model.py); this only writes the one it was given:
 * one to three letters or digits, zero-padded to the record's four bytes.
 *
 * Saved with the EEPROM like PAD_FACTORY_HZ, so a run that does not set it
 * keeps the model the board has; the Emulate tab always sends one (999 for
 * the card's own). A record that does not decode is left alone. */
static void nv_model_apply(void)
{
    const char *p = getenv("PAD_MODEL");
    unsigned char rec[12], want[4] = {0, 0, 0, 0};
    unsigned seed, i, same;
    char m[200], had[5];
    if (!p || !*p) return;
    for (i = 0; p[i]; i++) {
        char c = p[i];
        if (i >= 3 || !((c >= '0' && c <= '9') || (c >= 'A' && c <= 'Z'))) {
            logmsg("[i2c] PAD_MODEL must be a model code of one to three "
                   "capitals or digits (I2, 999); the board is left as it "
                   "is\n");
            return;
        }
        want[i] = (unsigned char)c;
    }
    if (!nv_ident_decode(rec, &seed)) return;
    for (i = 0, same = 1; i < 4; i++) {
        had[i] = (char)rec[4 + i];
        if (rec[4 + i] != want[i]) same = 0;
    }
    had[4] = 0;
    if (same) {
        snprintf(m, sizeof m, "[i2c] board model is already %s\n", p);
        logmsg(m);
        return;
    }
    for (i = 0; i < 4; i++) rec[4 + i] = want[i];
    nv_ident_encode(rec, seed);
    snprintf(m, sizeof m, "[i2c] board model set to %s (identity record said "
             "%s)\n", p, had[0] ? had : "nothing");
    logmsg(m);
}

/* ══ PAD_COUNTRY=<n> - THE COUNTRY THE MACHINE IS SET TO (PAD-149) ═════════
 *
 * THE DIP SWITCHES ARE NOT WHAT THE GAME SHOWS. MEASURED on dungeons_and_
 * dragons_le 1.00.0: with PAD_CAB_DIP=9 (Denmark) reaching the game, its boot
 * screen still said U.S.A. That screen's builder (0x2bc32c) asks get_country
 * (0x3acbf0 -> 0x3acb90), which returns byte 0 of the country record at EEPROM
 * 0x140 - {country, flags, ~(country + flags) as a u16} - and nothing else.
 * The DIP handler (stranger_things 1.12.0 0x41c71c, same record there) only
 * notes a new DIP country, runs its resets and sets the record's flag bit 0;
 * the country BYTE is written by one setter alone (ST 0x41cae0, D&D 0x3ad2f8),
 * the operator confirming a country. So a machine SET to Denmark is this
 * record holding 9, and this writes it the way that setter does: the country,
 * the flags byte kept (2, the setter's own value, on a record that does not
 * check), the check fixed. Saved with the EEPROM like any operator setting,
 * so it stays until something sets it again. */
static void nv_country_apply(void)
{
    const char *p = getenv("PAD_COUNTRY");
    unsigned char *e = store[0];
    unsigned v = 0, sum, flags;
    int any = 0, valid;
    char m[200];
    if (!p || !*p) return;
    for (; *p >= '0' && *p <= '9' && v <= 0xffu; p++) {
        v = v * 10 + (unsigned)(*p - '0');
        any = 1;
    }
    if (!any || *p || v > 0x7fu) {
        logmsg("[i2c] PAD_COUNTRY must be a country number 0..127; the stored "
               "country is left as it is\n");
        return;
    }
    sum = (unsigned)e[0x140] + (unsigned)e[0x141];
    valid = ((unsigned)e[0x142] | (unsigned)e[0x143] << 8) == (~sum & 0xffffu);
    if (valid && e[0x140] == v) {
        snprintf(m, sizeof m, "[i2c] stored country is already %u\n", v);
        logmsg(m);
        return;
    }
    flags = valid ? (unsigned)e[0x141] : 2u;
    snprintf(m, sizeof m, "[i2c] stored country set to %u (EEPROM 0x140 said "
             "%u%s)\n", v, (unsigned)e[0x140],
             valid ? "" : ", in a record that did not check");
    e[0x140] = (unsigned char)v;
    e[0x141] = (unsigned char)flags;
    sum = ~(v + flags) & 0xffffu;
    e[0x142] = (unsigned char)sum;
    e[0x143] = (unsigned char)(sum >> 8);
    logmsg(m);
}

static long (*real_read)(int, void *, unsigned long);
static long (*real_write)(int, const void *, unsigned long);
static int (*real_close)(int);

static void io_init(void)
{
    if (real_close) return;
    real_read  = dlsym(RTLD_NEXT, "read");
    real_write = dlsym(RTLD_NEXT, "write");
    real_close = dlsym(RTLD_NEXT, "close");
}

static void nv_load(void)
{
    int fd;
    unsigned long got = 0;
    long r;
    char m[220];
    const char *path = nv_path();
    int seeded = 0;
    if (nv_loaded) return;
    nv_loaded = 1;
    init(); io_init();
    fd = real_open(path, 0 /* O_RDONLY */, 0);
    if (fd < 0 && !getenv("PAD_NV_BLANK")) {
        /* First run of this title since the EEPROM went per-title: inherit the
         * shared file so nothing that was already saved is lost. */
        fd = real_open(NV_PATH, 0, 0);
        seeded = fd >= 0;
    }
    if (fd < 0) {
        snprintf(m, sizeof m, "[i2c] no saved NVRAM at %s, starting blank\n", path);
        logmsg(m);
        nv_ident_seed();
        nv_factory_hz_apply();
        nv_model_apply();
        nv_country_apply();
        nv_poke_apply();     /* a poke must land on a blank chip too */
        return;
    }
    while (got < SLOTSIZE && (r = real_read(fd, store[0] + got, SLOTSIZE - got)) > 0)
        got += (unsigned long)r;
    real_close(fd);
    snprintf(m, sizeof m, "[i2c] loaded saved NVRAM from %.130s%s\n",
             seeded ? NV_PATH : path,
             seeded ? " (seeding this title's own EEPROM; it is per-title now)"
                    : "");
    logmsg(m);
    nv_ident_seed();
    nv_factory_hz_apply();
    nv_model_apply();
    nv_country_apply();
    nv_poke_apply();
}

static void nv_save(void)
{
    int fd;
    /* A PROBE MUST NOT DAMAGE WHAT IT MEASURES. nv_save() runs on every EEPROM
     * write the game makes, so without this one line a PAD_NV_POKE run would
     * write its own poked bytes back over the machine's real settings and high
     * scores - losing the data and the experiment in the same stroke. */
    if (nv_poke_on()) return;
    io_init();
    fd = real_open(nv_path(), 0x241 /* O_WRONLY|O_CREAT|O_TRUNC */, 0644);
    if (fd < 0) return;
    real_write(fd, store[0], SLOTSIZE);
    real_close(fd);
}

/* ITEM 17, THE ROOT CAUSE FIX. Two i2c MCUs, slaves 0x0a and 0x2a, present
 * 0x0111 in register 0x24 after a reset, or the game holds the NODE BUS
 * THREAD hostage forever.
 *
 * The chain, measured end to end (runs 11-18):
 *   - The cabinet switch word is forwarded to NodeRec.cur only when the bus
 *     service thread's sweep reaches node 0, and that thread was blind for
 *     681 ms of every 924 ms - the 39% press loss David reported as item 17.
 *   - 163 of 163 blind windows were bracketed by the same broadcast group:
 *     `0a 0a 07 01 01 08 01 01` ... 681 ms ... `0b 01 06` (PAD_NB_TRACE=2).
 *   - 100% of the run's steady-state /dev/i2c-1 traffic sat INSIDE those
 *     windows: exactly 250 poll-pairs per window of register 0x24 from
 *     slaves 0x0a and 0x2a (PAD_OPEN_LOG + PAD_I2C_LOG).
 *   - The game side is 0x1fa9c8: pulse the reset lines via 0x5a9eac (the
 *     07/08 broadcasts ride along), then up to 250 tries of
 *     { usleep(1000); read reg 0x24 from both } until BOTH have read
 *     0x0111 once (r5 = #250 and r7 = #0x111 are literals in the loop).
 *     Success runs once: usleep(750000), then 0x1fa8c0 programs a register
 *     table into both devices - A TABLE THAT INCLUDES reg 0x24 itself
 *     (0x0020 into 0x0a, 0x0022 into 0x2a: the RUN-state value).
 *     Exhaustion returns plain, and a supervisor re-runs the whole init
 *     ~every 924 ms until it succeeds - that retry loop IS the deafness.
 *   - The periodic health check at 0x1fb38c re-reads reg 0x24 and treats
 *     == 0x0111 as "the device reset itself": full re-init. Healthy is the
 *     CONFIG value persisting. So 0x0111 must appear after a reset and
 *     must NOT survive the config write.
 *
 * Runs 15-18 each killed one wrong version of this model, and the wrong
 * versions are worth recording because they LOOK right:
 *   - sticky 0x0111 (a write-transform re-arming it on any write covering
 *     0x24) turned the health check into a 1 Hz re-init loop - the 681 ms
 *     exhaustion hole became an 834 ms success hole (run 16);
 *   - read-clear consumed the seed once and nothing ever re-armed it, so
 *     every health-check-triggered re-init exhausted its 250 tries again
 *     (runs 17/18).
 *
 * The model that matches the device: power-on state 0x0111 (the seed
 * below); ALL writes stick verbatim (the config value is what the health
 * check wants to see); and the `08 01 01` bus-reset broadcast - which this
 * shim can see on the tty - re-arms 0x0111, because that broadcast rides
 * the same reset the waiter polls the aftermath of. PAD_I2C_READY=0
 * restores the blank store. */
static void i2c_ready_arm(void)
{
    static int on = -1;
    int s;
    if (on == -1) {
        char *p = getenv("PAD_I2C_READY");
        on = !(p && *p == '0');
    }
    if (!on) return;
    for (s = 0; s < 2; s++) {
        int slot = slot_for(s ? 0x2a : 0x0a);
        store[slot][0x24] = 0x01;      /* reg 0x24 reads back 0x0111, the  */
        store[slot][0x25] = 0x11;      /* value 0x1fa9c8 polls 250x for    */
    }
}

static void i2c_seed_ready(void)
{
    static int done;
    if (done) return;
    done = 1;
    i2c_ready_arm();
}

static void do_msg(int slot, struct i2c_msg *m)
{
    char line[256], h[40];
    unsigned int p = cur_ptr[slot];
    i2c_log_init();
    i2c_seed_ready();
    if (m->flags & I2C_M_RD) {
        unsigned int i;
        for (i = 0; i < m->len; i++) m->buf[i] = store[slot][(p + i) % SLOTSIZE];
        cur_ptr[slot] = (p + m->len) % SLOTSIZE;
        if (i2c_log_budget-- > 0) {
            hex(h, m->buf, m->len);
            snprintf(line, sizeof line, "[i2c] t=%lu addr=0x%02x READ  @0x%04x len=%u %s\n",
                     pad_ms(), m->addr, p, m->len, h);
            logmsg(line);
        }
    } else {
        unsigned int i, off = 0;
        if (m->len >= 2) { p = ((unsigned)m->buf[0] << 8) | m->buf[1]; off = 2; }
        else if (m->len == 1) { p = m->buf[0]; off = 1; }
        for (i = off; i < m->len; i++) store[slot][(p + i - off) % SLOTSIZE] = m->buf[i];
        cur_ptr[slot] = (p + (m->len - off)) % SLOTSIZE;
        if (slot == 0 && m->len > off) nv_save();
        if (i2c_log_budget-- > 0) {
            hex(h, m->buf, m->len);
            snprintf(line, sizeof line, "[i2c] t=%lu addr=0x%02x WRITE @0x%04x len=%u %s\n",
                     pad_ms(), m->addr, p, m->len, h);
            logmsg(line);
        }
    }
}

/* Defined with the rest of the switch model, forward-declared because the
 * CABINET switches do not come over the node bus at all - they arrive as the
 * RX half of an SPI transfer, and that is handled here in ioctl(). */
static int sw_scan_bytes(unsigned nid, unsigned char out[8]);
static int sw_scan_enabled(void);
/* "This title has no findable switch table, and waiting will not help" - ONE
 * definition, used by the cabinet at-rest word here and by the node-bus
 * discovery fallback in nb_nodes_init(). Both are item 52 fallbacks and both
 * must agree about when to give up, or one fires while the other waits. */
static int sw_table_hopeless(void);
static void sw_prime(unsigned nid, const unsigned char bits[8]);
static unsigned long pad_ms(void);
/* pad_ms()'s CLOCK_MONOTONIC origin, at file scope rather than a static inside
 * it so the switch block can publish it. A host-side script that knows this
 * origin can compute the same millisecond every `[sw]` line is stamped with,
 * off its own CLOCK_MONOTONIC, with no log to tail - see guest_t0_ms in
 * padsw.h, and swreplay.py, which schedules a whole session against it. */
static unsigned long pad_ms_base;
static void sw_tap(void);
static void sw_changes(void);
static void sw_pend_trace(void);
static unsigned sw_shm_gen(void);
static void sw_shm_edges(void);
static void audio_maybe_dump(void);
static void voice_trace(void);
extern int usleep(unsigned);

/* The keyboard/switch shared block, and the one-shot tap that rides on it.
 *
 * MUST MATCH struct padsw_shm IN padsw.h FIELD FOR FIELD. This file is built
 * -nostdlib with its own minimal declarations and does not include that header,
 * so the two are kept in step by hand: a field added there has to be added here
 * as well. Both are declared HERE rather than down with the rest of the switch
 * code because the SPI ioctl, which is where a tap is served, is earlier in this
 * file than that section. */
struct padsw_shm {
    unsigned magic; unsigned gen; unsigned char held[256];
    unsigned tap_gen; unsigned tap_id; unsigned tap_reads;
    unsigned scr_gen; unsigned char scr_held[256];
    unsigned mrg_gen; unsigned char mrg[256];
    unsigned kbd_src; unsigned scr_src; unsigned guest_t0_ms;
    unsigned spin_gen; unsigned char spin[256];
    /* the boot menu's buttons by name (padsw.h): nothing here reads them, they
     * are kept so the struct stays padsw.h's field for field */
    unsigned char cab[8]; unsigned char scr_cab[8];
    /* PAD-204: padglhost's pause - see shim_cond_timedwait */
    unsigned paused; unsigned paused_ms; unsigned pause_req;
    /* PAD-204 round 3: the root hand that stops the game (pausekeep.py) */
    unsigned stop_want; unsigned stop_gen; unsigned stop_n; unsigned stop_ack;
    /* PAD-484: the game's speed, x1000 - see warp_poll */
    unsigned speed_req; unsigned speed_now;
    /* PAD-2547: rewind (padrewind.c). Nothing here reads them. */
    unsigned rw_on; unsigned rw_snap; unsigned rw_gen; unsigned rw_to; unsigned rw_busy;
    unsigned rw_avail_ms; unsigned rw_back_ms; unsigned rw_none; unsigned rw_key; unsigned rw_req;
    /* PAD-2709: a video being recorded - see pad_filming */
    unsigned film; unsigned film_swaps; unsigned film_late;
};
#define PADSW_MAGIC 0x53444150u

/* NOT const: mrg[]/mrg_gen are written from here. Everything else in the block
 * is read-only to the guest, and stays that way - see padsw.h for which of the
 * three regions each writer owns. */
static volatile struct padsw_shm *sw_shm;

/* PAD-204: total ms padglhost has held the game frozen, 0 before the block is
 * mapped. Read by the clock interposers and shim_cond_timedwait, which sit far
 * above this struct. */
static unsigned pause_total_ms(void)
{
    return sw_shm ? sw_shm->paused_ms : 0;
}

/* PAD-484: the speed padspeed.py asked for, x1000; 0 = none (1x). Read only
 * once the block carries the field: a block an older padglhost made is the
 * pause fields' 1112 bytes in a 4096-byte file, and the rest reads zero. */
static unsigned speed_req_x1000(void)
{
    return sw_shm ? sw_shm->speed_req : 0;
}

/* PAD-2709: eglshim.c's look at the block. Is a video being recorded, and one
 * more swap counted for it. */
int pad_filming(void)
{
    return sw_shm && sw_shm->film == 1;
}

void pad_film_swap(int late)
{
    if (!sw_shm) return;
    sw_shm->film_swaps++;
    if (late) sw_shm->film_late++;
}

/* The answer: speed_now in the block, and /dump/padspeed for the shell
 * scripts of the harness, which read it to shorten their own waits by the
 * same k ("x4.000 game_ms=123456"). One line, rewritten on each change. */
static void speed_publish(unsigned k, unsigned was, long long game_ms)
{
    char b[96];
    int fd, n;
    if (sw_shm) sw_shm->speed_now = k;
    n = snprintf(b, sizeof b, "x%u.%03u game_ms=%lld\n", k / 1000, k % 1000, game_ms);
    init();
    fd = real_open("/dump/padspeed", 01 | 0100 | 01000 /* WRONLY|CREAT|TRUNC */, 0644);
    if (fd >= 0) {
        int (*rc)(int) = dlsym(RTLD_NEXT, "close");
        write(fd, b, (unsigned long)n);
        if (rc) rc(fd);
    }
    snprintf(b, sizeof b, "[speed] the game's clock runs x%u.%03u (was x%u.%03u) at game %lld ms\n",
             k / 1000, k % 1000, was / 1000, was % 1000, game_ms);
    logmsg(b);
}

/* A tap in flight. `pad_tap_id` is consulted by sw_scan_bytes() exactly as if
 * the switch were held; `tap_left` counts down the transfers it still has to
 * appear in. padsw.h says why the unit is transfers and not milliseconds. */
static int pad_tap_id = -1;
static unsigned tap_left;

/* Microseconds to hold each faked SPI transfer; see the long comment at the
 * ioctl site. 640 us is the real machine's 8 bytes at 100 kHz. PAD_SPI_US=0
 * restores the free-run. */
static int spi_pace_us(void)
{
    static int us = -1;
    if (us == -1) {
        char *p = getenv("PAD_SPI_US");
        us = 640;
        if (p) { us = 0; while (*p >= '0' && *p <= '9') us = us * 10 + (*p++ - '0'); }
    }
    return us;
}

/* Microseconds per byte for a faked i2c transfer. 90 us is roughly a byte plus
 * its ack at 100 kHz. PAD_I2C_US=0 restores the free-run. */
static int i2c_pace_us(void)
{
    static int us = -1;
    if (us == -1) {
        char *p = getenv("PAD_I2C_US");
        us = 90;
        if (p) { us = 0; while (*p >= '0' && *p <= '9') us = us * 10 + (*p++ - '0'); }
    }
    return us;
}
/* Bumped whenever the held-switch set changes, so the SPI path can cache. */
static unsigned sw_gen;

int shim_ioctl(int fd, unsigned long req, ...) __asm__("ioctl");
int shim_ioctl(int fd, unsigned long req, ...)
{
    va_list ap; void *arg; char buf[160];
    static int n;
    init();
    va_start(ap, req); arg = va_arg(ap, void *); va_end(ap);
    if (fd < 0 || fd >= MAXFD || !faked[fd])
        return real_ioctl(fd, req, arg);

    if (faked[fd] == 'I') {
        if (req == I2C_SLAVE || req == I2C_SLAVE_FORCE) {
            int addr = (int)(long)arg;
            cur_slot[fd] = slot_for(addr);
            if (i2c_log_budget-- > 0) {
                snprintf(buf, sizeof buf, "[i2c] select slave 0x%02x -> slot %d\n",
                         addr, cur_slot[fd]);
                logmsg(buf);
            }
            return 0;
        }
        if (req == I2C_FUNCS) {
            /* I2C_FUNC_I2C | I2C_FUNC_SMBUS_BYTE_DATA | _WORD_DATA | _BLOCK_DATA */
            if (arg) *(unsigned long *)arg = 0x0001 | 0x00080000 | 0x00200000 | 0x03000000;
            return 0;
        }
        if (req == I2C_RDWR) {
            struct i2c_rdwr *d = arg;
            unsigned int i;
            unsigned bytes = 0;
            if (d && d->msgs)
                for (i = 0; i < d->nmsgs; i++) {
                    do_msg(slot_for(d->msgs[i].addr), &d->msgs[i]);
                    bytes += d->msgs[i].len + 2;      /* + address and ack */
                }
            /* Same fidelity fix as the SPI loop: a real 100 kHz i2c transfer
             * takes ~90 us per byte and the shim answers instantly, so whatever
             * polls the bus runs far faster than the machine ever could. The
             * game re-opens /dev/i2c-1 about 450 times a second all run long.
             * PAD_I2C_US=0 restores the free-run; the default is per byte. */
            if (i2c_pace_us() > 0 && bytes)
                usleep((unsigned)i2c_pace_us() * bytes);
            return d ? (int)d->nmsgs : 0;
        }
    }

    /* The serial port must behave like a tty or the game refuses to use the
     * bus at all: it sets the line parameters and then reads them back to
     * confirm, so TCGETS has to return exactly what TCSETS was given. */
    if (faked[fd] == 'T') {
        unsigned char *u = arg;
        int i;
        if (tio_log-- > 0) {
            snprintf(buf, sizeof buf, "[nb] ioctl req=0x%lx\n", req);
            logmsg(buf);
        }
        if (req == 0x5401 && u) {                        /* TCGETS   */
            for (i = 0; i < 36; i++) u[i] = tio[i];
            return 0;
        }
        if ((req == 0x5402 || req == 0x5403 || req == 0x5404) && u) {   /* TCSETS/W/F */
            for (i = 0; i < 36; i++) tio[i] = u[i];
            if (!tio_seen) { tio_seen = 1; logmsg("[nb] line parameters accepted\n"); }
            return 0;
        }
        if (req == 0x802C542A && u) {                    /* TCGETS2  */
            for (i = 0; i < 44; i++) u[i] = tio[i];
            return 0;
        }
        if ((req == 0x402C542B || req == 0x402C542C || req == 0x402C542D) && u) { /* TCSETS2/W2/F2 */
            for (i = 0; i < 44; i++) tio[i] = u[i];
            if (!tio_seen) { tio_seen = 1; logmsg("[nb] line parameters accepted (termios2)\n"); }
            return 0;
        }
        /* The node bus runs at a non-standard rate, so the game reads the
         * serial_struct, sets ASYNC_SPD_CUST with its own divisor and writes
         * it back. Both directions have to round-trip or it gives up. */
        if (req == 0x541E && u) {                        /* TIOCGSERIAL */
            for (i = 0; i < 60; i++) u[i] = ser[i];
            return 0;
        }
        if (req == 0x541F && u) {                        /* TIOCSSERIAL */
            for (i = 0; i < 60; i++) ser[i] = u[i];
            if (!ser_seen) {
                ser_seen = 1;
                snprintf(buf, sizeof buf,
                         "[nb] serial params accepted: flags=0x%x divisor=%d base=%d\n",
                         *(unsigned *)(ser + 16), *(int *)(ser + 24), *(int *)(ser + 28));
                logmsg(buf);
            }
            return 0;
        }
        if (req == 0x541B && arg) { *(int *)arg = 0; return 0; }        /* FIONREAD */
        if (req == 0x5415 && arg) { *(int *)arg = 0x1a6; return 0; }    /* TIOCMGET */
        return 0;
    }

    /* ---- SPI_IOC_MESSAGE on /dev/spidev1.0: THE CABINET SWITCHES --------
     *
     * "cpuspi" is not a peripheral the game merely pokes - it is the input path
     * for every switch the playfield node boards do NOT carry. The thread at
     * 0x5a9b60 opens /dev/spidev1.0 at 100 kHz mode 3 and loops forever on an
     * 8-byte full-duplex transfer, copying the RX half into 0x842108 and the
     * outputs out of 0x84214c. 0x5a9df8 then hands those 8 bytes to
     * 0x1e78f4(0, buf) - the SAME distributor the node bus feeds - so node 0 is
     * a real node in the switch model that simply lives on a different wire.
     *
     * Bits are ACTIVE LOW: 0x5a9e50 returns !((buf[bit>>3] >> (bit&7)) & 1).
     * Answering with the zeros this stub used to leave meant every cabinet
     * switch read as PERMANENTLY MADE - Service Select included, which is
     * exactly why pressing it could never produce an edge.
     *
     * This is also the whole of the SPI busy-poll: the loop has no sleep, and
     * on real hardware an 8-byte transfer at 100 kHz paces it to ~640 us. The
     * stub returns instantly, so the thread spins. Not fixed here, but it is
     * now explained rather than mysterious.
     *
     * struct spi_ioc_transfer (32 bytes): +0 tx_buf u64, +8 rx_buf u64,
     * +16 len u32, +20 speed_hz, +24 delay_usecs, +26 bits, +27 cs_change. */
    if (faked[fd] == 'S' && arg && ((req >> 8) & 0xffu) == 0x6b &&
        (req & 0xffu) == 0 && ((req >> 16) & 0x3fffu) >= 32 &&
        sw_scan_enabled()) {
        unsigned long msgs = ((req >> 16) & 0x3fffu) / 32;
        static unsigned char bits[8];
        static unsigned long spin;
        static unsigned seen_gen = (unsigned)-1;
        static unsigned seen_kbd = (unsigned)-1;
        static int have;
        /* Sticky, because `have` is: once the at-rest word is synthesized it
         * stays in bits[] until a real scan replaces it, and sw_prime() must
         * keep its hands off for exactly that long. */
        static int cab_synth;
        unsigned long k;
        /* The thread spins with no pacing, so rebuilding the 88-entry walk on
         * every call would dominate the run. Rebuild when the held set changes
         * and, cheaply, every so often so a table built later still lands. */
        /* The tap schedule is evaluated HERE as well as on the node bus write
         * path, because the bus traffic dries up once the game settles into a
         * menu: a tap scheduled for 45 s fired, the same tap at 55 s never did,
         * and the difference was simply that nothing called sw_tap() any more.
         * This loop never stops. sw_tap() is idempotent - it tracks the slot
         * and direction it last applied - so being driven from two threads
         * costs nothing. */
        /* The periodic tick is counted in LOOP ITERATIONS, so pacing the loop
         * also slows every instrument hanging off it. 4096 iterations was ~18 ms
         * at the old 230 kHz free-run and would be 2.6 s at the paced 1.5 kHz -
         * which would quietly turn PAD_SW_CHANGES and PAD_SW_PEND from live
         * traces into useless ones. Scale the mask with the pacing so the
         * wall-clock cadence stays put. */
        if ((spin & (spi_pace_us() > 0 ? 0x1fu : 0xfffu)) == 0) {
            sw_tap(); sw_changes();
            /* Driven from HERE as well as the node bus write path, for the same
             * reason the tap schedule is: node bus traffic dries up once the
             * game settles into a menu, and this loop never stops. */
            audio_maybe_dump();
        }
        /* PAD_SW_PEND IS OFF THE PERIODIC TICK, on purpose and against the
         * comment above. That tick is ~32 paced iterations, i.e. ~20 ms, and
         * this trace's whole job is to say how WIDE a switch closure looked to
         * the game - so sampling it at 20 ms cannot see a 30 ms press at all,
         * which is item 17's measurement. It self-gates twice (a cached getenv
         * that returns before pad_ms() when PAD_SW_PEND is unset, then one line
         * per millisecond per changed id), so calling it on every transfer costs
         * a pointer compare in a normal run and gives the 1 ms resolution the
         * handoff has always claimed for it. */
        sw_pend_trace();
        /* The keyboard generation is checked on EVERY call, not on the periodic
         * tick: a flipper has to answer the moment the key goes down, and the
         * rebuild itself is still gated behind the comparison. */
        voice_trace();
        if (seen_gen != sw_gen || seen_kbd != sw_shm_gen() ||
            (spin++ & 0xfffu) == 0) {
            unsigned char was[8];
            int hadb = have;
            for (k = 0; k < 8; k++) was[k] = bits[k];
            seen_gen = sw_gen;
            seen_kbd = sw_shm_gen();
            sw_shm_edges();
            have = sw_scan_bytes(0, bits);
            cab_dip_apply(bits);          /* PAD-149: before the diff, so a */
                                          /* held DIP is not a change per pass */
            if (have) cab_synth = 0;      /* a real word replaced the synthetic */
            /* EVERY change to the cabinet word, with a timestamp. The menu
             * cursor was seen wandering on its own, and inferring the cause
             * from the screen is exactly the mistake this rig keeps making:
             * this is the input the game is actually being handed. */
            if (have) {
                int diff = !hadb;
                for (k = 0; k < 8; k++) if (was[k] != bits[k]) diff = 1;
                if (diff) {
                    static int cbudget = 200;
                    if (cbudget > 0) {
                        char m3[200];
                        cbudget--;
                        snprintf(m3, sizeof m3,
                                 "[cabchg] %lu ms %02x%02x%02x%02x%02x%02x%02x%02x"
                                 " (was %02x%02x%02x%02x%02x%02x%02x%02x)\n",
                                 pad_ms(), bits[0], bits[1], bits[2], bits[3],
                                 bits[4], bits[5], bits[6], bits[7], was[0],
                                 was[1], was[2], was[3], was[4], was[5],
                                 was[6], was[7]);
                        logmsg(m3);
                    }
                }
            }
        }
        /* ---- ONE-SHOT TAP, applied HERE and nowhere else ------------------
         *
         * This is the point at which the cabinet word is actually handed to the
         * game, so it is the only place a press can be counted in transfers.
         * Doing it where the word is REBUILT would not work: the game reads the
         * same `bits` many times between rebuilds, so the switch would stay made
         * for however long that happened to be - which is exactly the lottery
         * this replaces. */
        {
            static unsigned tap_seen;
            if (sw_shm && sw_shm->magic == PADSW_MAGIC &&
                sw_shm->tap_gen != tap_seen) {
                tap_seen  = sw_shm->tap_gen;
                pad_tap_id = (int)sw_shm->tap_id;
                tap_left   = sw_shm->tap_reads ? sw_shm->tap_reads : 1u;
                have = sw_scan_bytes(0, bits);      /* word WITH the tap made */
                cab_dip_apply(bits);
                seen_gen = sw_gen;                  /* do not fight the rebuild */
                seen_kbd = sw_shm_gen();
            }
        }
        /* ★ ITEM 52: WITH NO SWITCH TABLE, THE GAME WAS READING ITS OWN BUFFER
         * AND SEEING EVERY CABINET SWITCH MADE.
         *
         * sw_scan_bytes() builds the cabinet word from the GAME'S OWN entry
         * table. On a title whose table never resolves - stranger_things, whose
         * device table is empty and whose in-memory table sw_find_table()
         * rejects - it returns 0, and the `if (have)` below then skipped the
         * RX write ENTIRELY: no `[cabspi]` line, nothing written into the
         * transfer's rx buffer, so the game read whatever was already there.
         * That is its own zeroed buffer, and THE CABINET BITS ARE ACTIVE LOW,
         * so all-zero means ALL SWITCHES MADE - a machine booting with its
         * cabinet shorted. Measured: godzilla logs `[cabspi]
         * bits=ff0f0f0000000000` and `[swrest] machine at rest: coin door
         * shut`; stranger_things logs NEITHER, not once in a 289 s run.
         *
         * The at-rest word is a PLATFORM constant, not godzilla's alone: the
         * handoff records the node 0/1/4 cabinet layout measured identical
         * across star_wars_le 1.30.0, godzilla_pro 1.15.0 and john_wick_le
         * 1.01.0 (2017-2024), and ff 0f 0f 00 00 00 00 00 is what every one of
         * them idles at. Handing that to a title we cannot build a word for is
         * strictly better than handing it nothing, because "nothing" is not
         * neutral here - it is the all-made word.
         *
         * ★ ITEM 63, 2026-08-21: THIS USED TO BE GATED ON sw_table_hopeless(),
         * AND THAT GATE IS WHY EVERY BOOT LANDED ON THE TECH ALERTS SCREEN.
         * hopeless() is `sw_find_fails >= 4` - it only becomes true after four
         * failed find attempts, i.e. for a title whose table NEVER resolves.
         * But a normal title (godzilla) has an EARLY-BOOT WINDOW - from the
         * first SPI transfer until its switch table resolves at ~3.5 s
         * (measured: first [cabspi] ff0f0f... at line ~2107 of a clean boot,
         * right after [swrest]) - during which sw_scan_bytes() ALSO returns 0,
         * hopeless() is still false, so this fallback did NOT fire and the RX
         * buffer was left untouched = the all-made word. Active low, all-made =
         * every cabinet switch pressed, INCLUDING the service/MENU button. The
         * game's input decoder (QrOfflineListener) reads that as a MENU press
         * and opens the operator menu (MenuPageLandingPage = the "Tech Alerts"
         * screen) - the game's boot default is attract, so a spurious
         * service-button press at power-up is the whole reason we land on Tech
         * Alerts. A 6-agent RE workflow proved the menu's bit 0x100 has exactly
         * one setter, reachable at boot only via that opcode-19 MENU event.
         * FIRING ON `!have` ALONE presents the at-rest word (service buttons
         * OPEN) through that window too, so the game never sees the phantom
         * press and boots straight to attract. The word is the correct at-rest
         * state (nothing is pressed at power-up), so it is strictly better than
         * the all-made buffer for the early window exactly as it is for a
         * hopeless title. Priming is still skipped (cab_synth), which is what
         * the old crash-at-6.5s was about. PAD_CAB_IDLE=0 disables it for an
         * A/B and restores the old land-on-Tech-Alerts behaviour. */
        if (!have) {
            static int on = -1;
            if (on == -1) {
                char *q = getenv("PAD_CAB_IDLE");
                on = !(q && *q == '0');
            }
            if (on) {
                static const unsigned char idle[8] =
                    { 0xff, 0x0f, 0x0f, 0, 0, 0, 0, 0 };
                static int said;
                for (k = 0; k < 8; k++) bits[k] = idle[k];
                /* ▼ THE PARAGRAPH THAT USED TO BE HERE WAS WRONG, and it cost
                 * four passes. It said the country dips live in byte 0 of this
                 * word and that "THIS MACHINE WILL NOT OPERATE IN THIS COUNTRY"
                 * meant no country was selected. IT IS NOT A COUNTRY PROBLEM AT
                 * ALL. Message ids 765/766 are "50/60 HZ" and "60 HZ" and sit
                 * immediately before 767-770, and the check that raises that
                 * screen (0x23996c) tests the MAINS FREQUENCY: it wanted 57..63
                 * and our own run_game.sh was reporting 1 Hz, because the game
                 * divides in_power_frequency by 100 and we wrote "60". The
                 * country the game read was a valid U.S.A. throughout. See
                 * run_game.sh where the two iio values are written.
                 *
                 * What survives from that paragraph, because it was measured
                 * and is still true: stranger_things' switch table (entry base
                 * *(0x724608), stride 44, count *(0x7bc86c) = 100; node+bit via
                 * the device table *(0x7260b8), stride 24) names switch ids
                 * 17..24 "DIP 1".."DIP 8" at NODE 0, BITS 0..7 - byte 0 here -
                 * ACTIVE LOW, so the 0xff above rests them all open. That is a
                 * correct at-rest level and there is no reason to move it.
                 *
                 * PAD-149 CORRECTS THE REST: those dips ARE the country - the
                 * CPU board's SW1 - and PAD_CAB_DIP sets them on every title
                 * now, not only here. See cab_dip_apply(). They are still not a
                 * remedy for the refusal screen, which is the mains check. */
                cab_dip_apply(bits);
                have = 1;
                cab_synth = 1;
                if (!said) {
                    said = 1;
                    logmsg("[cabspi] this title has no findable switch table: "
                           "handing the game the platform AT-REST cabinet word "
                           "ff0f0f0000000000 instead of leaving its buffer "
                           "untouched (which reads as every switch MADE)\n");
                }
            }
        }
        if (have) {
            unsigned char out8[8];
            unsigned j0;
            /* NOT primed when the word is synthesized. sw_prime() writes into
             * the GAME'S OWN NodeRec through SW_STRUCT, and a title with no
             * findable switch table has no trustworthy SW_STRUCT either -
             * sw_ok() only range-checks the pointer, so priming there writes
             * into whatever happens to be mapped. Doing it unconditionally is
             * what crashed godzilla at 6.5 s on the first cut of this change:
             * the fallback fired during early boot, before the table existed,
             * and primed a structure that was not built yet. */
            if (!cab_synth) sw_prime(0, bits);
            for (j0 = 0; j0 < 8; j0++) out8[j0] = bits[j0];
            /* ---- ITEM 17: THE CABINET POLL-RATE PROBE (PAD_CAB_PROBE=1) ---
             *
             * The whole item now turns on ONE unmeasured number: how often
             * does the game actually read this word? It takes the reply on
             * every transfer (~1560/s) but only forwards it to the recorder
             * when the runtime sweep reaches node 0, and node 0 is the
             * sweep's terminator - so the forward rate is invisible from
             * both sides. Capture rates only let you INFER it (300 ms
             * presses land 12/20, so T is about 500 ms); this measures it.
             *
             * Stamp a 16-bit transfer counter into reply bytes 6 and 7. The
             * game copies the reply into NodeRec.cur unconditionally
             * (0x1e7988), so cur[6..7] then holds the counter value AS OF
             * THE POLL: every change of those bytes is one poll, its
             * timestamp is the poll time, and the delta is how many
             * transfers went by in between. Watch live 0x7b95b6/b7.
             *
             * SAFE because bits 48-63 carry no node-0 switch: sw_scan_bytes
             * builds `bits` from the GAME'S OWN entry table and never sets
             * a bit above 23 (the idle word is ff 0f 0f 00 00 00 00 00), and
             * the decoder drops changed bits whose switch id is 0 (0x1e79bc)
             * before they can reach an entry. 16 bits so it does not wrap
             * inside a poll interval - one byte would wrap every 164 ms.
             *
             * This is an INSTRUMENT, not a fix: default off, and it must not
             * be left on in a measuring run of anything else. */
            {
                static int on = -1;
                if (on == -1) {
                    char *q = getenv("PAD_CAB_PROBE");
                    on = q && *q == '1';
                }
                if (on) {
                    cab_ctr++;
                    out8[6] = (unsigned char)(cab_ctr & 0xffu);
                    out8[7] = (unsigned char)((cab_ctr >> 8) & 0xffu);
                }
            }
            for (k = 0; k < msgs; k++) {
                const unsigned char *m = (const unsigned char *)arg + k * 32;
                unsigned rx  = *(const unsigned *)(m + 8);
                unsigned len = *(const unsigned *)(m + 16);
                unsigned j;
                if (!rx || !len) continue;
                if (len > 8) len = 8;
                for (j = 0; j < len; j++)
                    ((unsigned char *)(unsigned long)rx)[j] = out8[j];
            }
            {
                static int budget = 8;
                if (budget > 0) {
                    char m2[160];
                    budget--;
                    snprintf(m2, sizeof m2,
                             "[cabspi] msgs=%lu bits=%02x%02x%02x%02x"
                             "%02x%02x%02x%02x\n", msgs, bits[0], bits[1],
                             bits[2], bits[3], bits[4], bits[5], bits[6],
                             bits[7]);
                    logmsg(m2);
                }
            }
            /* The tap has now appeared in one more transfer. When its count is
             * spent, drop it and rebuild so the very next transfer is clean. */
            if (pad_tap_id >= 0 && tap_left && --tap_left == 0) {
                char m4[80];
                snprintf(m4, sizeof m4, "[tap] id=%d served %u transfer(s)\n",
                         pad_tap_id, sw_shm ? (sw_shm->tap_reads ?
                                               sw_shm->tap_reads : 1u) : 1u);
                logmsg(m4);
                pad_tap_id = -1;
                have = sw_scan_bytes(0, bits);
                cab_dip_apply(bits);
            }
        }
        /* ---- PACE THE SPI LOOP. This is the single biggest CPU cost in the
         * whole rig, and it is a FIDELITY bug, not a performance trade-off.
         *
         * 0x5a9b60 loops forever on an 8-byte full-duplex SPI_IOC_MESSAGE with
         * no sleep of its own. On the real machine an 8-byte transfer at 100 kHz
         * paces it to ~640 us, i.e. about 1560 iterations a second. Here the shim
         * answers instantly AND answers from inside the guest - no host syscall
         * is made at all - so the loop runs as fast as qemu can translate ARM.
         * Measured: 138 million calls in 600 s (~230 kHz, 150x the real rate),
         * one guest thread pinned at 113% CPU, and it never idles because the
         * thread is always "running" and never in a syscall, which is why it
         * does not show up in any syscall-based profile.
         *
         * Sleeping the real transfer time costs nothing the machine would not
         * also cost, and hands back most of a core. PAD_SPI_US=0 restores the
         * old free-run for comparison. */
        if (spi_pace_us() > 0) usleep((unsigned)spi_pace_us());
        return 0;
    }

    /* SATURATE, don't keep counting. `if (n++ < 40)` looks budgeted and is not:
     * the counter wraps at INT_MAX and the budget comes back to life. The game
     * busy-polls SPI_IOC_MESSAGE on /dev/spidev1.0 (class 'S') hard enough to
     * get there inside ten minutes, and a 600 s run wrote a 7.1 GB log of this
     * one line. Every `budget-- > 0` in this file has the same latent bug; this
     * is the only one on a hot enough path to reach it. */
    if (n < 40) {
        n++;
        snprintf(buf, sizeof buf, "[hwshim] ioctl fd=%d class=%c req=0x%lx -> faked OK\n",
                 fd, faked[fd], req);
        logmsg(buf);
    }
    /* How hard is it actually spinning? One line per 16M calls turns "the log
     * exploded" into a rate, which is the difference between a logging bug and
     * a fidelity bug in the SPI stub. */
    {
        static unsigned long spin;
        if ((++spin & 0xffffffu) == 0) {
            snprintf(buf, sizeof buf,
                     "[hwshim] %lu faked ioctls so far (last fd=%d class=%c req=0x%lx)\n",
                     spin, fd, faked[fd], req);
            logmsg(buf);
        }
    }
    return 0;
}

/* ---------------- node bus instrument -------------------------------- *
 * Switches, coils and lamps all live behind /dev/ttymxc1. Handling it here
 * rather than behind a pty means the count passed to read() is visible, and
 * that count IS the reply length the game expects for the request it just
 * sent. That turns the bus into a self-documenting protocol oracle.
 */
/* THE REAL CAP, and the one that hid behind hex64's. Widening the hex dumper
 * changed nothing while this stayed at 64, because the shim only ever KEPT the
 * first 64 bytes of a request - so a node 7/12/14 LED frame whose own length
 * byte says 118 was already gone by the time anything tried to print it.
 * Two caps in series, and fixing the visible one is not enough.
 * The copy that fills this uses `sizeof nb_req`, so the size lives here alone. */
static unsigned char nb_req[256];
static int nb_req_len;

/* PAD-237: a node board's motor status (cmd 52) reports that board's own
 * switch inputs; see the reply builder. The inputs are the ones the last 0x11
 * poll of the node was answered with, kept here rather than recomputed because
 * sw_scan_bytes() counts owed closures and rip phases per call. */
static unsigned char nb_motor_in[64][8];
static unsigned char nb_motor_in_ok[64];
static unsigned char nb_motor_cfg[64];

static int nb_motor_on(void)
{
    static int v = -1;
    if (v < 0) {
        const char *e = getenv("PAD_NB_MOTOR");
        v = (e && e[0] == '0') ? 0 : 1;
    }
    return v;
}
static void motor_note(const unsigned char *p, int n);
static void motor_tick(unsigned nid);
static void stepper_publish(unsigned nid, unsigned k, long pos);
static int nb_log_budget = 400;
static int nb_reply = 1;           /* 0 = stay silent, 1 = answer with zeros */

/* PAD_NB_LOG=<n> raises the [nb] line budget. It matters more than it looks:
 * at the default 400 the log stops about 6 s into a 60 fps run, which reads
 * exactly like the game giving up on the bus and is nothing of the kind. */
static int nb_budget_init(void)
{
    char *p = getenv("PAD_NB_LOG");
    int v = 0;
    if (!p) return nb_log_budget;
    while (*p >= '0' && *p <= '9') v = v * 10 + (*p++ - '0');
    return v > 0 ? v : nb_log_budget;
}

static int ishex(char c)
{
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
}

static int hexval(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    return c - 'A' + 10;
}

/* PAD-1780: A BOARD'S CHIP ID, THE `fc` REPLY.
 *
 * `fc` asks a node board for 16 bytes (0x696fc8 on king_kong_le 1.01:
 * [node|0x80, 1, fc, 16]), the LPC chip's unique ID. King Kong makes each
 * Kong board's serial number from it (0x6e134 topper node 13, 0x2bf8f0
 * playfield node 10): the four LE32 words XORed, bit 31 cleared. It keeps
 * that serial as a key (adjustment 425 topper, 417 playfield) meaning "this
 * board's calibration is already copied in". A key of 0, or one that differs
 * from the board's serial, makes the game copy the board's calibration over
 * the Kong limit adjustments, store the serial and save (0x71b50, which also
 * appends to /dump/kong_mech_topper_adjustment.txt; 0x2bf964).
 *
 * The rig answered fc with zeros, so the serial was 0, the key stayed 0, and
 * every boot copied the calibration in again: a limit changed in the service
 * menu was put back at the next boot, and the topper's log grew by an entry.
 * A real chip's ID is never zero. Every board now answers with a fixed ID of
 * its own, so the game stores the key once and the next boot matches it.
 * The game reads fc for nothing else on this build (the per-node copy at
 * 0x9508a0 is only ever cleared). PAD_NB_RT's test pattern still wins;
 * PAD_NB_UID=0 answers zeros again. */
static void nb_chip_uid(unsigned nid, unsigned char *p)
{
    static const unsigned char tag[16] = {
        'P', 'A', 'D', ' ', 'R', 'I', 'G', ' ',
        'L', 'P', 'C', ' ', 'U', 'I', 'D', ' '
    };
    unsigned k;
    for (k = 0; k < 16; k++) p[k] = tag[k];
    p[4] = (unsigned char)(nid & 0x3f);     /* word 1 differs per node */
}

/* PAD_NB_FILL=<2 hex digits> fills the reply body with a constant instead of
 * zeros. The Tech Alerts screen names each board's state, so changing the body
 * and reading the screen back says which bytes the game actually grades. */
static int nb_fill(void)
{
    static int v = -2;
    char *p;
    int i, x = 0;
    if (v != -2) return v;
    p = getenv("PAD_NB_FILL");
    if (!p || !p[0]) { v = -1; return v; }
    for (i = 0; i < 2 && p[i]; i++) {
        char c = p[i];
        x <<= 4;
        if (c >= '0' && c <= '9') x |= c - '0';
        else if (c >= 'a' && c <= 'f') x |= c - 'a' + 10;
        else if (c >= 'A' && c <= 'F') x |= c - 'A' + 10;
        else { v = -1; return v; }
    }
    v = x & 0xff;
    return v;
}

/* PAD_NB_PART / PAD_NB_HWID / PAD_NB_FW - the identity a node board claims.
 *
 * 0x5a2e10 is "identify node id and register it". It sends the 0xfe request,
 * and on success parses the 11-byte reply payload as
 *
 *     [0]     bit 7 -> a one-bit flag kept in the per-board record
 *     [1..3]  firmware version, one byte each
 *     [4..7]  LE32 MCU part id
 *     [8..9]  LE16 board id
 *     [10]    kept in the record, otherwise unused here
 *
 * [4..7] is then linear-scanned against the 28-entry table of 28-byte
 * descriptors at 0x69cc24 (NXP LPC part ids - "LPC1112FHN33/103",
 * "LPC812M101JD20", "RP235x", ...). A HIT stores that descriptor in the
 * registry at 0x70a474+0x28+id*4; a miss stores 0x69cc24-28 = 0x69cc08, the
 * "Unknown" default whose +20 is 0 - and +20 is exactly what the exchange
 * wrapper tests at 0x59ec1c before it will send a board any subcommand at or
 * below 0xef. So an unrecognised part id is why nothing below 0xef is ever
 * sent: the board is never registered.
 *
 * [8..9] must be NON-ZERO: 0x5a2f44 caches it as the board's id and re-asks
 * for as long as it reads zero.
 */
static unsigned nb_env_hex(const char *name, unsigned def)
{
    char *p = getenv(name);
    unsigned v = 0;
    int any = 0;
    if (!p) return def;
    if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X')) p += 2;
    for (; *p; p++) {
        char c = *p;
        if (c >= '0' && c <= '9') v = v * 16 + (unsigned)(c - '0');
        else if (c >= 'a' && c <= 'f') v = v * 16 + (unsigned)(c - 'a' + 10);
        else if (c >= 'A' && c <= 'F') v = v * 16 + (unsigned)(c - 'A' + 10);
        else return def;
        any = 1;
    }
    return any ? v : def;
}

/* Default part id 0x00020023 = "LPC1112FHN33/103", entry 4 of the table. Any
 * entry opens the registry gate; this one is only a plausible small node-board
 * MCU. PAD_NB_PART sweeps the rest. */
#define NB_PART_DEFAULT 0x00020023u
/* ★ IDENTITY [8..9] IS A PERCENT, NOT ONLY AN ID, AND 1 MADE EVERY LAMP BLACK.
 *
 * The comment above calls this the board id, which is how 0x5a2f44 uses it
 * (cache it, re-ask while it reads zero) - and that reading is not wrong, it is
 * INCOMPLETE. The swelf-generation lamp library reads the SAME two bytes as a
 * per-node BRIGHTNESS PERCENT and scales every lamp value it sends by it:
 *
 *   0x51b558  parses the 11-byte 0xfe reply and stores [8..9] as a u16 into
 *             the per-node config record at 0x816dac + node*12 + 8
 *   0x51b68c  returns that u16 (ldrh [0x816da8 + node*12, #12] - the same
 *             address), re-fetching once while it reads 0
 *   0x51c2b4  the cmd 0x70 single-lamp builder: bl 0x51b68c, then
 *               A' = min(255, chA * scale / 100)     (mul, umull by the
 *               0x10624dd3 /100 magic, lsr #6, movcs #255)
 *               B' = min(255, chB * scale / 100)
 *             and it RETURNS WITHOUT SENDING when the scale reads 0.
 * Eleven builders in 0x51b79c..0x51c510 - the whole 0x70 family - do this.
 *
 * So a claimed 1 means every lamp goes out at chA/100: anything the game
 * computes below 100 lands on the wire as EXACTLY ZERO. Measured on David's
 * live batman run (2026-08-26): 479,553 LED writes decoded, ~95/s sustained,
 * and every one of the 1536 val[] bytes zero the whole time - not one nonzero
 * value in 12 samples over 5 s. The frames were arriving and decoding
 * perfectly; they carried black.
 *
 * 100 IS THE UNITY VALUE, and that is the whole argument for it: it is the
 * scale at which the wire carries the game's OWN computed lamp values
 * unmodified, so the playfield window shows what the game intends rather than
 * what our identity did to it. It stays non-zero, so 0x5a2f44's id consumer is
 * unaffected. What a REAL board reports here is NOT known - nothing in this
 * rig has ever seen one - so this is chosen for its arithmetic, not measured;
 * PAD_NB_HWID still overrides for a sweep.
 *
 * The newer (godzilla) generation drives its show through the a2/a6 indexed
 * builders, which never call 0x51b68c - which is why this went unnoticed:
 * godzilla speaks 0x70 only 27-81 times per RUN, batman ~109 times per SECOND. */
#define NB_HWID_DEFAULT 0x0064u
#define NB_FW_DEFAULT   0x000100u      /* 0.1.0, as major<<16 | minor<<8 | patch */

/* PER-NODE IDENTITY. A single global identity cannot work, because the game
 * grades each board against the FIRMWARE FILE for that board's node type, and
 * the type differs per node.
 *
 * The chain, all of it measured rather than guessed:
 *   - the game's own node directory says node 1/8/9 are `pinnode`, 2/7/12/14
 *     are `ws2812node` and 4 is `node4`. That shows up as board[+88], the
 *     CRC32 of the type name: dcc6afb2 / d2a9be05 / f585d1cf.
 *   - the firmware file it wants is ./<type>-<CLASS>-1_35_[0-9]*.hex, where
 *     CLASS comes from the MCU part id the board claims: the part table at
 *     0x69cc24 maps part id -> class index at +8, and 0x59e9bc maps that index
 *     to the string in the filename (1 LPC1112_101, 2 LPC1112_201,
 *     3 LPC1113_302, 4 LPC1124_303, 5 LPC1313, 6 LPC812, 7 RP235x).
 *   - so a board may only claim a part id whose CLASS has a firmware file for
 *     ITS type. Only ws2812node-LPC1313 exists, so every ws2812node board must
 *     claim an LPC1313 part or its lookup misses and it stays "Runtime Info".
 *   - then 0x1d5780 compares the board's claimed firmware version and variant
 *     byte against the ones inside that decrypted .hex. Those are printed by
 *     the [nbhex] dump, and the values below are copied straight from it.
 *
 * node4 misbehaved, and the 2026-08-22 revisit found the misread (the old
 * note here reproduced "what 0x5a8644 actually reads" - 124.107.0 - off the
 * image BUFFER at flash 0x1008). 0x5a8644 has TWO paths: when the image
 * node's [+32] selector is set - true on BOTH node4 images, false on every
 * other type - it grades against the parsed HEADER (the encrypted 06/07 hex
 * records: maj/min/patch at node+16/18/20, variant at node+26), and node4's
 * header says 1.35.0 variant 0x03, same as the FILENAME. The buffer bytes on
 * a node4 image are simply not a version block. The 0x98/124.107.0 claim is
 * why every [nbobj] dump ever taken shows slot 4 at status 7 = Checksum,
 * and why godzilla_le (whose build answers a Checksum grade with an endless
 * "UPDATING NODE BOARD RUNTIME" walk over attract) crawled. Measured live
 * with hexreg.py on the Heisei card; nb_hexreg below reads both paths. */
/* `tcrc` is CRC32 of the board's TYPE NAME - the key the game's own hex-image
 * registry is indexed by (see nb_hexreg below). File-derived entries carry it
 * from node_ident.txt's type= field; the built-in rows leave it 0 (positional
 * initializers), which just means the registry cannot correct them. */
struct nb_ident {
    unsigned char id;
    unsigned part;          /* MCU part id (LPC chip id) - the class key      */
    unsigned char variant;
    unsigned fw;
    unsigned tcrc;
    unsigned partno;        /* STERN board part number x100, 520853000 =
                             * "520-8530-00"; 0 = unknown, answered as zero
                             * (item 67, see nb_partno_answer)               */
};
static const struct nb_ident nb_idents[] = {
    /* id   part id      variant  fw (maj<<16|min<<8|patch)   type / firmware  */
    {  1, 0x00020023u, 0x01, 0x012300u },  /* pinnode    LPC1112_101  1.35.0 */
    {  8, 0x00020023u, 0x01, 0x012300u },
    {  9, 0x00020023u, 0x01, 0x012300u },
    {  2, 0x2c40102bu, 0x05, 0x012300u },  /* ws2812node LPC1313      1.35.0 */
    {  7, 0x2c40102bu, 0x05, 0x012300u },
    { 12, 0x2c40102bu, 0x05, 0x012300u },
    { 14, 0x2c40102bu, 0x05, 0x012300u },
    {  4, 0x00140040u, 0x03, 0x012300u },  /* node4      LPC1124_303  1.35.0
                                              (HEADER values - see above)   */
};

/* THE FIRMWARE VERSION IS THE TITLE'S, AND IT IS WRITTEN ON THE TIN.
 *
 * 1.35.0 above is Godzilla Pro 1.15.0's, and claiming it at a title that ships
 * anything else earns "Check Node Board N : Version Mismatch" on Tech Alerts -
 * which is what TMNT 1.59 did, because TMNT ships 1.33.0. The game grades each
 * board against the .hex images sitting beside its own binary, and those images
 * carry the version IN THEIR FILENAMES:
 *
 *     pinnode-LPC1313-1_35_0.hex      Godzilla Pro 1.15.0
 *     pinnode-LPC1313-1_33_0.hex      TMNT 1.59
 *
 * So read the directory. The guest chdir()s into its own game directory before
 * exec, so "." is the right place and no title name has to be plumbed in.
 *
 * Only the boards whose table entry says 1.35.0 are moved: node 4's two images
 * report versions that are not 1.x at all (124.107.0 and 146.13.128) and those
 * are reproduced deliberately, not corrected. */
static unsigned nb_fw_title(void)
{
    static unsigned v;
    static int done;
    void *(*ropendir)(const char *);
    void *(*rreaddir)(void *);
    int (*rclosedir)(void *);
    void *d;

    if (done) return v;
    done = 1;
    v = 0x012300u;                                   /* 1.35.0, the old value */
    ropendir  = dlsym(RTLD_NEXT, "opendir");
    rreaddir  = dlsym(RTLD_NEXT, "readdir");
    rclosedir = dlsym(RTLD_NEXT, "closedir");
    if (!ropendir || !rreaddir) return v;
    d = ropendir(".");
    if (!d) return v;
    for (;;) {
        /* readdir's struct dirent puts d_name at +11 on this ABI (32-bit
         * d_ino and d_off, d_reclen, d_type at +10; the game reads d_type
         * there too). +19 is readdir64's: it used to stand here, and only
         * worked because it dropped the name's first 8 characters and the
         * version is read off the tail, past the last '-' (PAD-1976
         * measured both layouts in the guest's own libc). */
        const char *nm;
        void *e = rreaddir(d);
        int i, n, dot = -1, dash = -1;
        if (!e) break;
        nm = (const char *)e + 11;
        for (n = 0; n < 120 && nm[n]; n++) {
            if (nm[n] == '-') dash = n;
            if (nm[n] == '.') dot = n;
        }
        if (n >= 120 || dash < 0 || dot <= dash + 1) continue;
        if (nm[dot] != '.' || nm[dot + 1] != 'h' || nm[dot + 2] != 'e'
            || nm[dot + 3] != 'x' || nm[dot + 4]) continue;
        {   /* expect <maj>_<min>_<patch> between the last '-' and ".hex" */
            unsigned part[3] = { 0, 0, 0 };
            int k = 0, any = 0;
            for (i = dash + 1; i < dot; i++) {
                if (nm[i] >= '0' && nm[i] <= '9') {
                    part[k] = part[k] * 10 + (unsigned)(nm[i] - '0');
                    any = 1;
                } else if (nm[i] == '_' && k < 2) {
                    k++;
                } else {
                    any = 0;
                    break;
                }
            }
            if (any && k == 2 && part[0] < 256 && part[1] < 256 && part[2] < 256) {
                unsigned f = (part[0] << 16) | (part[1] << 8) | part[2];
                if (f != v) {
                    char m[120];
                    snprintf(m, sizeof m,
                             "[nbfw] node firmware %u.%u.%u, from %s\n",
                             part[0], part[1], part[2], nm);
                    logmsg(m);
                }
                v = f;
                break;
            }
        }
    }
    if (rclosedir) rclosedir(d);
    return v;
}

/* ---- PAD-1976: A DIRECTORY ENTRY'S TYPE, AS A MACHINE'S KERNEL GIVES IT ----
 *
 * "Rush Pro always boots with a Rush album cover chosen at random. Not so
 * with PAD; it shows the '74 self-titled cover on every emulation start."
 *
 * Rush's DisplayRenderer picks its "Startup In Progress" picture from
 * assets/lcd/GameLogos (19 covers): it counts the entries whose d_type is
 * DT_REG (8), rewinds, seeds its RNG with time() and takes the n-th such
 * entry. Only when it counts none does it fall back to GameLogo.png, which on
 * the card is byte for byte GameLogos/Rush_logo.png - the 1974 cover.
 *
 * On a machine the card is a kernel ext4 mount and every entry carries its
 * type. Here a card run reads the title through fuse2fs, whose readdir hands
 * the kernel no file type, so every entry arrives DT_UNKNOWN (0): the count
 * was 0 on every boot, and so was the fallback. Measured in the guest's own
 * libc (2.21): d_type 0 for all 21 entries of GameLogos, mode 0100664 from a
 * stat of the same name.
 *
 * So a DT_UNKNOWN entry is given its real type here, from a no-follow stat
 * relative to the directory (what d_type means, symlinks included), the way
 * the kernel would have. A known type is never touched, and an entry the
 * stat cannot see stays DT_UNKNOWN, which POSIX allows. errno is put back:
 * a caller that zeroes it before a readdir loop reads it at the NULL that
 * ends the loop, and a failed stat between must not look like a read error.
 *
 * Layouts on this ABI (measured, see nb_fw_title): readdir's dirent has
 * d_type at +10 and d_name at +11, readdir64's at +18 and +19. glibc 2.21
 * has no fstatat symbol: __fxstatat64(_STAT_VER 3, ...) is it, and its
 * struct stat64 has st_mode at +16. */
static void dt_fill(void *dir, unsigned char *type, const char *name)
{
    static int (*rdirfd)(void *);
    static int (*rstatat)(int, int, const char *, void *, int);
    static int (*rfstatat64)(int, const char *, void *, int);
    static int tried;
    unsigned st[40];                     /* struct stat64 is 104 bytes here */
    int fd, keep, r = -1;

    if (*type) return;
    if (!tried) {
        rdirfd  = dlsym(RTLD_NEXT, "dirfd");
        rstatat = dlsym(RTLD_NEXT, "__fxstatat64");
        /* glibc 2.33+ keeps __fxstatat64 only as a compat symbol, which
         * dlsym does not find; its fstatat64 fills the same struct stat64 */
        if (!rstatat) rfstatat64 = dlsym(RTLD_NEXT, "fstatat64");
        tried = 1;
    }
    if (!rdirfd || (!rstatat && !rfstatat64) || !name[0]) return;
    keep = *__errno_location();
    fd = rdirfd(dir);
    if (fd >= 0)                         /* 0x100 = AT_SYMLINK_NOFOLLOW */
        r = rstatat ? rstatat(3, fd, name, st, 0x100)
                    : rfstatat64(fd, name, st, 0x100);
    if (r == 0)
        *type = (unsigned char)((st[4] & 0170000u) >> 12);
    *__errno_location() = keep;
}

void *shim_readdir(void *d) __asm__("readdir");
void *shim_readdir(void *d)
{
    static void *(*real)(void *);
    unsigned char *e;
    if (!real) real = dlsym(RTLD_NEXT, "readdir");
    if (!real) return 0;
    e = real(d);
    if (e) dt_fill(d, e + 10, (const char *)e + 11);
    return e;
}

void *shim_readdir64(void *d) __asm__("readdir64");
void *shim_readdir64(void *d)
{
    static void *(*real)(void *);
    unsigned char *e;
    if (!real) real = dlsym(RTLD_NEXT, "readdir64");
    if (!real) return 0;
    e = real(d);
    if (e) dt_fill(d, e + 18, (const char *)e + 19);
    return e;
}

int shim_readdir_r(void *d, void *ent, void **res) __asm__("readdir_r");
int shim_readdir_r(void *d, void *ent, void **res)
{
    static int (*real)(void *, void *, void **);
    int r;
    if (!real) real = dlsym(RTLD_NEXT, "readdir_r");
    if (!real) return 9;                 /* EBADF */
    r = real(d, ent, res);
    if (r == 0 && res && *res)
        dt_fill(d, (unsigned char *)*res + 10, (const char *)*res + 11);
    return r;
}

int shim_readdir64_r(void *d, void *ent, void **res) __asm__("readdir64_r");
int shim_readdir64_r(void *d, void *ent, void **res)
{
    static int (*real)(void *, void *, void **);
    int r;
    if (!real) real = dlsym(RTLD_NEXT, "readdir64_r");
    if (!real) return 9;                 /* EBADF */
    r = real(d, ent, res);
    if (r == 0 && res && *res)
        dt_fill(d, (unsigned char *)*res + 18, (const char *)*res + 19);
    return r;
}

/* ★ ITEM 51: THE TITLE'S OWN NODE DIRECTORY, WHEN THE RIG HAS DERIVED IT.
 *
 * nb_idents[] above is godzilla's node set measured once and claimed at
 * every title - which star_wars_le answered with "UPDATING NODE BOARD
 * RUNTIME 12 / UPDATE FAILED" looping over attract, and 215+ identity
 * re-asks per node in five minutes: it has nodes 10/11/13/15 the table
 * never heard of (claimed as fw 0.1.0 pinnodes) and its 11/12 are
 * coil4nodes the table claims as ws2812node. The truth is a static
 * structure in each title's game ELF; nbdir.py reads it before the run and
 * writes /dump/tables/<title>/node_ident.txt, and this loads that file -
 * derived per title, nothing committed, the same shape as the census and
 * mktables. The built-in table stays as the fallback for a run whose
 * derivation failed, which is exactly the old behaviour.
 *
 * Read with dlsym(RTLD_NEXT) rather than plain fopen for the same reason
 * nb_fw_title() reads the directory that way: the shim hooks the libc I/O
 * the GAME uses, and going through its own hooks would recurse. */
static struct nb_ident nb_fident[64];      /* file-derived, by node id      */
static unsigned char   nb_fident_have[64];
static int             nb_fident_state;    /* 0 unloaded, 1 loaded, -1 none */

/* No <stdio.h> in this file, so no sscanf: find `key` in `line` and parse
 * the number after it. Decimal and hex variants; both demand at least one
 * digit and return 0 on a missing key or empty number. */
static int nb_field_dec(const char *line, const char *key, unsigned *out)
{
    const char *s = strstr(line, key);
    unsigned v = 0;
    int any = 0;
    if (!s) return 0;
    for (s += strlen(key); *s >= '0' && *s <= '9'; s++) {
        v = v * 10 + (unsigned)(*s - '0');
        any = 1;
    }
    if (any) *out = v;
    return any;
}

static int nb_field_hex(const char *line, const char *key, unsigned *out)
{
    const char *s = strstr(line, key);
    unsigned v = 0;
    int any = 0;
    if (!s) return 0;
    for (s += strlen(key); ; s++) {
        char c = *s;
        if (c >= '0' && c <= '9') v = v * 16 + (unsigned)(c - '0');
        else if (c >= 'a' && c <= 'f') v = v * 16 + (unsigned)(c - 'a' + 10);
        else if (c >= 'A' && c <= 'F') v = v * 16 + (unsigned)(c - 'A' + 10);
        else break;
        any = 1;
    }
    if (any) *out = v;
    return any;
}

static void nb_fident_load(void)
{
    typedef void *FILEP;
    FILEP (*ropen)(const char *, const char *);
    char *(*rgets)(char *, int, FILEP);
    int  (*rclose)(FILEP);
    FILEP f;
    char path[192], line[256], msg[160];
    const char *p, *g;
    int n = 0;

    if (nb_fident_state) return;
    nb_fident_state = -1;
    p = getenv("PAD_NB_IDENT");
    g = getenv("PAD_GAME");
    if (p && *p)
        snprintf(path, sizeof path, "%s", p);
    else if (g && *g)
        snprintf(path, sizeof path, "/dump/tables/%s/node_ident.txt", g);
    else
        return;
    ropen  = dlsym(RTLD_NEXT, "fopen");
    rgets  = dlsym(RTLD_NEXT, "fgets");
    rclose = dlsym(RTLD_NEXT, "fclose");
    if (!ropen || !rgets || !rclose) return;
    f = ropen(path, "r");
    if (!f) return;
    while (rgets(line, sizeof line, f)) {
        unsigned id, part, var, fw;
        const char *t;
        if (line[0] == '#') continue;
        if (!nb_field_dec(line, "node=", &id) || id >= 64) continue;
        if (!nb_field_hex(line, "part=0x", &part)) continue;
        if (!nb_field_hex(line, "variant=0x", &var)) continue;
        if (!nb_field_hex(line, "fw=0x", &fw)) continue;
        nb_fident[id].id = (unsigned char)id;
        nb_fident[id].part = part;
        nb_fident[id].variant = (unsigned char)var;
        nb_fident[id].fw = fw;
        /* The TYPE NAME, as its CRC32 - the key into the game's own hex-image
         * registry (nb_hexreg below), so a derived claim can be corrected
         * against what the game actually decrypted. Absent field = 0 = never
         * corrected, which is exactly the old behaviour. */
        nb_fident[id].tcrc = 0;
        t = strstr(line, "type=");
        if (t) {
            unsigned c = 0xffffffffu;
            int k;
            for (t += 5; *t && *t != ' ' && *t != '\n'; t++) {
                c ^= (unsigned char)*t;
                for (k = 0; k < 8; k++)
                    c = (c >> 1) ^ (0xedb88320u & (0u - (c & 1u)));
            }
            nb_fident[id].tcrc = c ^ 0xffffffffu;
        }
        /* ITEM 67: the Stern part number of the board the directory expects
         * at this node, from the game's own catalog (nbdir.catalog_part).
         * Absent field (a table written before 2026-09-05) = 0 = the old
         * zero-filled f9 reply. */
        nb_fident[id].partno = 0;
        (void)nb_field_dec(line, "partno=", &nb_fident[id].partno);
        nb_fident_have[id] = 1;
        n++;
    }
    rclose(f);
    if (n > 0) {
        nb_fident_state = 1;
        snprintf(msg, sizeof msg,
                 "[nbid] %d node identities from %.110s\n", n, path);
        logmsg(msg);
    }
}

/* PAD_NB_PART / PAD_NB_VARIANT / PAD_NB_FW still override, globally, so the
 * table can be bypassed for a sweep without editing code. */
static unsigned nb_ident_fw(const struct nb_ident *i)
{
    if (!i) return NB_FW_DEFAULT;
    /* file-derived entries carry the title's own per-node version already -
     * only the built-in table's 1.35.0 placeholders go through the
     * filename-glob fallback */
    if (i >= nb_fident && i < nb_fident + 64) return i->fw;
    return i->fw == 0x012300u ? nb_fw_title() : i->fw;
}

static const struct nb_ident *nb_ident_for(unsigned id)
{
    unsigned i;
    nb_fident_load();
    if (id < 64 && nb_fident_have[id]) return &nb_fident[id];
    for (i = 0; i < sizeof nb_idents / sizeof nb_idents[0]; i++)
        if (nb_idents[i].id == id) return &nb_idents[i];
    return 0;
}

/* ---- THE GAME'S OWN HEX-IMAGE EXPECTATIONS, READ BACK OUT OF ITS MEMORY --
 *
 * The game grades every board's claimed identity against the DECRYPTED
 * <type>-<class>-*.hex image: variant at flash 0x1008, version at
 * 0x1009..0x100b (0x1d5780 / 0x5a8644, and nb_dump_hexlist's annotations).
 * A claim it rejects starts the RUNTIME UPDATE walk - "UPDATING NODE BOARD
 * RUNTIME / UPDATE FAILED / PLEASE WAIT" retried every ~15 s, and the game
 * sits on it before attract. MEASURED 2026-08-22 on the Heisei card
 * (godzilla_le): nbdir.py had to GUESS the tmc5041node variant (0x01, the
 * hex body is encrypted so the file cannot say), the game's decrypted image
 * carries 0x0d, and that one byte cost every boot ~80 s of failed updates
 * on node 10 before the game gave up and went to attract at t=104 s.
 *
 * The fix is to stop inventing what the game already knows: the decrypted
 * images are IN ITS MEMORY, in the hex-image registry (a linked list keyed
 * by CRC32 of the type name - zlib polynomial, verified against the keys at
 * the top of this file - and LPC class). The registry HEAD is a per-title
 * global (0x7e1b98 is godzilla_pro 1.15.0's, and walking that literal on
 * another title is the segfault item 52 recorded), but the NODES have a
 * rigid 64-byte shape, so they are found per title BY SHAPE, the same move
 * as nb_objs_addr():
 *
 *     w[0]  CRC32(type name)  - must be one of the 14 known type names
 *     w[1]  LPC class 1..7
 *     w[2]  char* path        - must point at readable memory ending .hex
 *     w[7]  decrypted image buffer (indexed by absolute flash address)
 *     w[10] image-kind flag == 1
 *     w[11] min flash address == 0x1000
 *     w[12] span > 11
 *
 * SAFE BY CONSTRUCTION, unlike the pro-literal walk: every candidate and
 * every pointer it carries is range-checked against /proc/self/maps (the
 * guest view - qemu-user serves the guest's own mappings there) before it
 * is dereferenced, so a false positive costs a skipped candidate, never a
 * fault. host-side twin: hexreg.py, which read the live game's registry
 * through /proc/<pid>/mem and produced the 0x0d measurement above.
 *
 * COST, because item 52's lesson was our own heap scan on the game's bus
 * thread: the scan runs on the fe (identity) path, at most once every 2 s
 * of RUN TIME and NB_HEXREG_TRIES attempts in total, only until it
 * succeeds, over rw regions capped at 16 MB each / 32 MB per attempt - the
 * registry lives in the low heap (found at guest 0x85xxxx), well inside the
 * caps. TIME-paced rather than per-N-requests on purpose: the update walk
 * hammers fe at ~18/s, and the first shape of this throttle (every 64th fe,
 * 20 tries) spent its whole budget inside the first minute of a boot -
 * "[nbexp] no hex-image registry found" on the very run whose walk was
 * using that registry to flash from. Bring-up is also when the bus thread
 * spends its time sleeping on probe timeouts, so a bounded scan there is
 * invisible next to the traffic.
 *
 * PAD_NB_HEXREG=0 disables the whole thing for an A/B; claims then come
 * from node_ident.txt / the built-in table exactly as before. */
#define NB_HEXREG_MAX   24
#define NB_HEXREG_TRIES 40

static struct { unsigned tcrc, klass, fw; unsigned char variant; }
    nb_hexreg[NB_HEXREG_MAX];
static int nb_hexreg_n;                 /* entries found; -1 = given up      */

static const char *const nb_hexreg_types[] = {
    "pinnode", "ws2812pinnode", "ws2812node", "coil4_lednode", "coil4node",
    "lcdnode", "hdminode", "hdmi_ws2812node", "afnode", "magsensornode",
    "node4", "tmc2590node", "tmc5041node", "netbridge",
};

static unsigned nb_hexreg_crc(const char *s)
{
    unsigned c = 0xffffffffu;
    int k;
    for (; *s; s++) {
        c ^= (unsigned char)*s;
        for (k = 0; k < 8; k++)
            c = (c >> 1) ^ (0xedb88320u & (0u - (c & 1u)));
    }
    return c ^ 0xffffffffu;
}

static int nb_hexreg_type_known(unsigned crc)
{
    static unsigned crcs[sizeof nb_hexreg_types / sizeof *nb_hexreg_types];
    static int done;
    unsigned i;
    if (!done) {
        for (i = 0; i < sizeof crcs / sizeof *crcs; i++)
            crcs[i] = nb_hexreg_crc(nb_hexreg_types[i]);
        done = 1;
    }
    for (i = 0; i < sizeof crcs / sizeof *crcs; i++)
        if (crcs[i] == crc) return 1;
    return 0;
}

/* /proc/self/maps, guest view. `rd` collects every readable region (for
 * pointer validation), the return value is how many; `rw` marks which are
 * also writable (scan candidates). Read through RTLD_NEXT like every other
 * shim-side file read, so it cannot recurse into our own hooks. */
#define NB_HEXREG_REGIONS 128
static int nb_hexreg_maps(unsigned lo[], unsigned hi[], unsigned char rw[])
{
    typedef void *FILEP;
    FILEP (*ropen)(const char *, const char *);
    char *(*rgets)(char *, int, FILEP);
    int (*rclose)(FILEP);
    FILEP f;
    /* 512, not a small buffer: a maps line longer than the buffer makes
     * fgets hand back the TAIL of the line as a second read, and a path
     * fragment that happens to parse as hex-dash-hex would put a fabricated
     * region into a list the scanner dereferences. The perms-shape check
     * below is the second lock on the same door. */
    char line[512];
    int n = 0;

    ropen  = dlsym(RTLD_NEXT, "fopen");
    rgets  = dlsym(RTLD_NEXT, "fgets");
    rclose = dlsym(RTLD_NEXT, "fclose");
    if (!ropen || !rgets || !rclose) return 0;
    f = ropen("/proc/self/maps", "r");
    if (!f) return 0;
    while (n < NB_HEXREG_REGIONS && rgets(line, sizeof line, f)) {
        unsigned a = 0, b = 0;
        const char *s = line;
        int any = 0;
        for (; (*s >= '0' && *s <= '9') || (*s >= 'a' && *s <= 'f'); s++) {
            a = a * 16 + (unsigned)(*s <= '9' ? *s - '0' : *s - 'a' + 10);
            any = 1;
        }
        if (!any || *s != '-') continue;
        for (s++; (*s >= '0' && *s <= '9') || (*s >= 'a' && *s <= 'f'); s++)
            b = b * 16 + (unsigned)(*s <= '9' ? *s - '0' : *s - 'a' + 10);
        if (*s != ' ' || b <= a || (a & 0xfff)) continue;
        /* the whole rwxp column has to look like one, not just its first
         * letter - see the buffer comment above */
        if (s[1] != 'r') continue;
        if (s[2] != 'w' && s[2] != '-') continue;
        if (s[3] != 'x' && s[3] != '-') continue;
        if (s[4] != 'p' && s[4] != 's') continue;
        lo[n] = a;
        hi[n] = b;
        rw[n] = s[2] == 'w';
        n++;
    }
    rclose(f);
    return n;
}

static int nb_hexreg_readable(const unsigned lo[], const unsigned hi[],
                              int n, unsigned addr, unsigned len)
{
    int i;
    if (!addr || addr + len < addr) return 0;
    for (i = 0; i < n; i++)
        if (addr >= lo[i] && addr + len <= hi[i]) return 1;
    return 0;
}

/* Last-scan facts for the give-up line: a scan that fails on some future
 * title must say what it looked at, or "not found" cannot be told apart from
 * "never really looked" (an empty maps parse, a giant heap skipped by the
 * caps) without another instrumented run. */
static unsigned nb_hexreg_stat_maps, nb_hexreg_stat_rw;
static unsigned long nb_hexreg_stat_bytes;

static void nb_hexreg_scan(void)
{
    static unsigned lo[NB_HEXREG_REGIONS], hi[NB_HEXREG_REGIONS];
    static unsigned char rw[NB_HEXREG_REGIONS];
    unsigned long scanned = 0;
    char m[200];
    int nmaps, r;

    nmaps = nb_hexreg_maps(lo, hi, rw);
    nb_hexreg_stat_maps = (unsigned)nmaps;
    nb_hexreg_stat_rw = 0;
    for (r = 0; r < nmaps; r++) nb_hexreg_stat_rw += rw[r];
    /* CAPS, and they are about the bus thread, not memory: this runs inside
     * an fe exchange, and the game's serial read timeout is ~10 ms - a scan
     * that stalls the reply for long enough reads as an absent board, on
     * EVERY title including the ones whose claims were already right. The
     * registry sits in the first MBs of the guest heap (measured at
     * 0x85xxxx), and maps come back in address order, so a 16 MB per-region
     * / 32 MB per-attempt budget reaches it with room to spare while keeping
     * one attempt to tens of emulated milliseconds. */
    for (r = 0; r < nmaps && nb_hexreg_n < NB_HEXREG_MAX; r++) {
        const unsigned *p, *end;
        if (!rw[r] || hi[r] - lo[r] > 16u * 1024 * 1024) continue;
        if (lo[r] >= 0xf0000000u) continue;
        if (scanned > 32u * 1024 * 1024) break;
        scanned += hi[r] - lo[r];
        p = (const unsigned *)(unsigned long)((lo[r] + 3u) & ~3u);
        end = (const unsigned *)(unsigned long)(hi[r] - 64u);
        for (; p <= end && nb_hexreg_n < NB_HEXREG_MAX; p++) {
            const unsigned char *buf, *path;
            int i;
            if (p[11] != 0x1000u) continue;     /* min flash addr, rarest    */
            if (p[10] != 1u) continue;          /* image-kind flag           */
            if ((int)p[12] <= 11) continue;     /* span                      */
            if (p[1] < 1u || p[1] > 7u) continue;
            if (!nb_hexreg_type_known(p[0])) continue;
            /* validated for the WHOLE walk below, not the first byte - a
             * string that runs to the very end of its mapping must not take
             * the walk over the edge */
            if (!nb_hexreg_readable(lo, hi, nmaps, p[2], 200)) continue;
            path = (const unsigned char *)(unsigned long)p[2];
            for (i = 0; i < 200 && path[i]; i++) ;
            if (i < 4 || i >= 200) continue;
            if (path[i-4] != '.' || path[i-3] != 'h'
                    || path[i-2] != 'e' || path[i-1] != 'x') continue;
            /* ★ TWO VERSION SOURCES, and the game's reader 0x5a8644 picks:
             * with the node's [+32] selector SET it grades against the
             * parsed HEADER (the encrypted 06/07 records - maj/min/patch at
             * node+16/18/20, variant at node+26); only with it clear does it
             * read the decrypted buffer at flash 0x1008. Both node4 images
             * carry the selector, and reading only the buffer is exactly the
             * misread that had node 4 claiming 124.107.0/0x98 against a
             * header saying 1.35.0/0x03 - status 7 on every boot ever
             * dumped. Mirror the game's choice, not one of its inputs. */
            {
                const unsigned char *nb = (const unsigned char *)p;
                unsigned char var, v0, v1, v2;
                const char *src;
                if (p[8]) {
                    var = nb[26]; v0 = nb[16]; v1 = nb[18]; v2 = nb[20];
                    src = "header";
                } else {
                    if (!nb_hexreg_readable(lo, hi, nmaps, p[7] + p[11], 12))
                        continue;
                    buf = (const unsigned char *)(unsigned long)(p[7] + p[11]);
                    var = buf[8]; v0 = buf[9]; v1 = buf[10]; v2 = buf[11];
                    src = "image";
                }
                /* One slot per (type, class): the answer path rescans when
                 * a claim misses (see nb_hexreg_answer), and a rescan walks
                 * the images the first look already recorded. Refresh those
                 * in place; only a NEW image takes a slot and a log line. */
                for (i = 0; i < nb_hexreg_n; i++)
                    if (nb_hexreg[i].tcrc == p[0] && nb_hexreg[i].klass == p[1])
                        break;
                if (i < nb_hexreg_n) {
                    nb_hexreg[i].variant = var;
                    nb_hexreg[i].fw = ((unsigned)v0 << 16)
                                    | ((unsigned)v1 << 8) | v2;
                    continue;
                }
                nb_hexreg[nb_hexreg_n].tcrc = p[0];
                nb_hexreg[nb_hexreg_n].klass = p[1];
                nb_hexreg[nb_hexreg_n].variant = var;
                nb_hexreg[nb_hexreg_n].fw = ((unsigned)v0 << 16)
                                          | ((unsigned)v1 << 8) | v2;
                nb_hexreg_n++;
                snprintf(m, sizeof m,
                         "[nbexp] %s class=%u variant=0x%02x version=%u.%u.%u  %s\n",
                         src, p[1], var, v0, v1, v2, (const char *)path);
                logmsg(m);
            }
        }
    }
    nb_hexreg_stat_bytes = scanned;
}

/* The board's MCU part id names its LPC class (the game's own table at
 * 0x69cc24); only the classes hwshim has measured part ids for are
 * ever claimed, so these entries are the whole mapping. */
static unsigned nb_hexreg_class(unsigned part)
{
    if (part == 0x00020023u) return 1;          /* LPC1112_101 */
    if (part == 0x00030030u) return 3;          /* LPC1113_302 (lcdnode) -
                                                 * measured off batman's own
                                                 * descriptor table, item 82 */
    if (part == 0x00140040u) return 4;          /* LPC1124_303 */
    if (part == 0x2c40102bu) return 5;          /* LPC1313     */
    return 0;
}

/* Correct a claim's (variant, fw) from the game's own registry, when the
 * registry has been found and carries this (type, class). Says so in the log
 * once per node when it actually changed something - the update overlay and
 * these lines are the oracle pair. */
static int nb_hexreg_find(unsigned tcrc, unsigned klass)
{
    int i;
    for (i = 0; i < nb_hexreg_n; i++)
        if (nb_hexreg[i].tcrc == tcrc && nb_hexreg[i].klass == klass)
            return i;
    return -1;
}

static void nb_hexreg_answer(unsigned nid, unsigned tcrc, unsigned part,
                             unsigned *var, unsigned *fw)
{
    static int on = -1, tries, misses;
    static unsigned long last_try;
    static unsigned long long said;
    int i;

    if (on == -1) { char *q = getenv("PAD_NB_HEXREG"); on = !(q && *q == '0'); }
    if (!on || !tcrc) return;
    if (nb_hexreg_n <= 0) {
        unsigned long now;
        if (tries < 0) return;                  /* given up                  */
        now = pad_ms();
        if (last_try && now - last_try < 2000) return;
        last_try = now;
        nb_hexreg_scan();
        if (nb_hexreg_n > 0) {
            char m[120];
            snprintf(m, sizeof m, "[nbexp] the game's hex-image registry: "
                     "%d decrypted image(s) found by shape\n", nb_hexreg_n);
            logmsg(m);
        } else if (++tries >= NB_HEXREG_TRIES) {
            char m[200];
            tries = -1;
            snprintf(m, sizeof m, "[nbexp] no hex-image registry found by "
                     "shape after %d scans (last: %u map lines, %u rw, "
                     "%lu bytes walked); claims stay file/table-derived\n",
                     NB_HEXREG_TRIES, nb_hexreg_stat_maps,
                     nb_hexreg_stat_rw, nb_hexreg_stat_bytes);
            logmsg(m);
            return;
        }
    }
    i = nb_hexreg_find(tcrc, nb_hexreg_class(part));
    /* THE REGISTRY GROWS, so one look is not a look. The game decrypts an
     * image when it first grades a board of that type, not at boot: on
     * mando_le 1.44.0 (2026-09-05, item 67) the scan at node 1's fe found
     * TWO images, and hexreg.py read SEVEN off the same process ten minutes
     * later - hdmi_ws2812node, the topper's board at node 12, among the late
     * five. This function then never scanned again, node 12 kept its 0x01
     * guess against a decrypted 0x0c, and the glass looped "UPDATING NODE
     * BOARD RUNTIME / UPDATE FAILED / 12" while the topper display stayed an
     * empty scene. Item 55 recorded the same silence on turtles' node 12 and
     * called it "worth its own look"; this is that look. A miss rescans,
     * paced and bounded exactly like the first look, and refreshes in place
     * (the scan de-duplicates by type and class), so an image that arrives
     * late is graded from the game's own bytes within ~2 s of its first fe. */
    if (i < 0 && misses >= 0 && nb_hexreg_n < NB_HEXREG_MAX) {
        unsigned long now = pad_ms();
        int before = nb_hexreg_n;
        if (last_try && now - last_try < 2000) return;
        last_try = now;
        nb_hexreg_scan();
        if (nb_hexreg_n > before) {
            char m[120];
            snprintf(m, sizeof m, "[nbexp] the game's hex-image registry "
                     "grew: %d decrypted image(s) now\n", nb_hexreg_n);
            logmsg(m);
            misses = 0;
        } else if (++misses >= NB_HEXREG_TRIES) {
            char m[160];
            misses = -1;
            snprintf(m, sizeof m, "[nbexp] node %u's image type is not in "
                     "the registry after %d rescans; its claim stays "
                     "file/table-derived\n", nid, NB_HEXREG_TRIES);
            logmsg(m);
        }
        i = nb_hexreg_find(tcrc, nb_hexreg_class(part));
    }
    if (i < 0) return;
    {
        if ((*var != nb_hexreg[i].variant || *fw != nb_hexreg[i].fw)
                && nid < 64 && !(said & (1ull << nid))) {
            char m[160];
            said |= 1ull << nid;
            snprintf(m, sizeof m, "[nbexp] node %u claim corrected from the "
                     "game's own image: variant 0x%02x->0x%02x fw %u.%u.%u->"
                     "%u.%u.%u\n", nid, *var, nb_hexreg[i].variant,
                     (*fw >> 16) & 0xff, (*fw >> 8) & 0xff, *fw & 0xff,
                     (nb_hexreg[i].fw >> 16) & 0xff,
                     (nb_hexreg[i].fw >> 8) & 0xff, nb_hexreg[i].fw & 0xff);
            logmsg(m);
        }
        *var = nb_hexreg[i].variant;
        *fw = nb_hexreg[i].fw;
        return;
    }
}

/* PAD_NB_DUMP=<n> - every n node bus writes, dump the node board registry.
 *
 * The addressed path of the bus exchange at 0x59ebfc indexes a table to decide
 * whether a board is worth talking to:
 *     r3 = req[0] & 0x3f              ; node id
 *     r3 = [0x70a474 + 0x28 + id*4]   ; board object
 *     if ([r3 + 20] == 0) skip the exchange
 * so 0x70a474+0x28 is a 64-entry array of board objects. The shim shares the
 * guest's address space, so it can just read them - no debugger needed. The
 * status strings ("No Errors", "Not Responding", ... "Not Initialized") are
 * message rows 3059..3069, i.e. a small integer somewhere in this object.
 */
#define NB_TABLE 0x70a474u
#define NB_SLOTS 0x28u

/* The per-board identity record 0x5a2e10 writes on success: 12 bytes at
 * 0x841a0c + id*12, i.e. the parsed reply payload. Printing it next to the
 * registry slot turns "did that board register?" into one line. */
#define NB_RECORDS 0x841a0cu

static void nb_dump_boards(void)
{
    char line[400];
    unsigned id;
    const unsigned *slots = (const unsigned *)(unsigned long)(NB_TABLE + NB_SLOTS);
    logmsg("[nbtbl] --- node board registry ---\n");
    for (id = 0; id < 16; id++) {
        unsigned obj = slots[id];
        const unsigned char *rec = (const unsigned char *)(unsigned long)(NB_RECORDS + id * 12);
        const unsigned *w;
        const char *name = "?";
        int i, k = 0;
        if (!obj) continue;
        if (obj < 0x400000u || obj >= 0xf0000000u || (obj & 3)) {
            snprintf(line, sizeof line, "[nbtbl] node %2u obj=0x%08x (not readable)\n", id, obj);
            logmsg(line);
            continue;
        }
        /* +0 is the part id it matched, +4 the descriptor's name, +20 the field
         * the exchange wrapper gates on (0 only for the "Unknown" default). */
        w = (const unsigned *)(unsigned long)obj;
        if (w[1] >= 0x8000u && w[1] < 0x6d63d4u) name = (const char *)(unsigned long)w[1];
        k = snprintf(line, sizeof line,
                     "[nbtbl] node %2u obj=0x%08x part=%08x gate[+20]=%08x %-24s rec:",
                     id, obj, w[0], w[5], name);
        for (i = 0; i < 12 && k < (int)sizeof line - 4; i++)
            k += snprintf(line + k, sizeof line - k, "%s%02x", (i % 4) ? "" : " ", rec[i]);
        snprintf(line + k, sizeof line - k, "\n");
        logmsg(line);
    }
}

/* The BOARD OBJECTS, which is a different and far better instrument than the
 * registry above. 0x39c9e0(id) is "first present board at or after id":
 *
 *     if (id > 31) return 0
 *     obj = 0x7bad88 + id*0xe0            ; 32 slots, stride 224
 *     while (!obj[12]) obj += 0xe0        ; [+12] != 0 means the slot is used
 *
 * and the state machine at 0x1d550c(obj, x) writes the ON-SCREEN STATUS INDEX
 * to [obj+24] - the same 0..11 enum the Tech Alerts line renders through
 * "Check Node Board %d : %s". Every literal it stores is visible in one place:
 *
 *     1d5708  3  Collision                 identity byte b[0] (bit 7 of payload[0]) != 0
 *     1d56f4  4  Not Initialized           the 0x44880c hex-image lookup came back empty
 *     1d55bc  8  Runtime Info              an identity exchange failed and none disagreed
 *     1d55fc  9  Boot                      two identity reads disagreed
 *     1d57a0  6  Hex Image Version not Found
 *     1d57bc  7  Checksum                  board version != hex image version
 *     1d580c  2  Not Registered            everything matched
 *
 * so reading [obj+24] answers "what does the screen say" without rendering a
 * frame, and reading it per board says WHICH board is stuck. This is the
 * cheapest available signal and it costs one memory read.
 *
 * Layout confirmed from the same function: [+0] byte node id, [+4] flags
 * (bit 1 = skip this board), [+12] present pointer, [+24] status, [+28..30]
 * firmware version bytes copied from the identity, [+32] object from
 * 0x59e904(part id), [+40..87] the 48-byte runtime-info record 0x5a2b88
 * builds, [+88] the hex-image owner, [+147]/[+148] two flags.
 */
/* ★ THIS INSTRUMENT ONLY TELLS THE TRUTH ON GODZILLA PRO 1.15.0, AND IT DOES
 * NOT SAY SO (item 52, 2026-08-16). 0x7bad88 is godzilla's address; nothing in
 * this rig ever sets PAD_NB_OBJS - no watch.sh line, no mktables output, no
 * per-title derivation - so on every other title a_nb_objs() returns the
 * built-in default whenever that address merely happens to be READABLE in that
 * guest, which is exactly the trap title_addr() carries and which already cost
 * a pass on the switch table ("EHOH's binary is big enough to cover Godzilla
 * Pro's 0x7a958c, so a_sw_struct() returned an address and the shim read a
 * switch table out of somebody else's data").
 *
 * So [nbobj]/[nbtbl] readings on stranger_things, star_wars, turtles - anything
 * but godzilla_pro - are somebody else's memory formatted as a status table.
 * They are not weak evidence, they are no evidence. NB_TABLE and NB_RECORDS
 * below are worse: plain #defines, not even overridable.
 *
 * This is what makes item 52 dear rather than cheap: the one instrument that
 * turns "what does the screen say" into a per-board memory read cannot judge
 * the title the item is about. Finding the array per title is the job - by
 * shape at runtime is the durable form (32 slots of 0xe0 where slot[i][+0]==i
 * and [+12] is non-zero for the populated ones), and godzilla is the labelled
 * example any finder must reproduce 0x7bad88 on before it is trusted. */
TITLE_ADDR(a_nb_objs, "PAD_NB_OBJS", 0x7bad88u)
#define NB_OBJ_SZ 0xe0u

/* ★ ITEM 52: FIND THE ARRAY BY SHAPE, so this instrument works on a title
 * other than the one it was measured on.
 *
 * THE SHAPE, taken from a measured godzilla dump rather than from prose - every
 * populated slot LABELS ITSELF with its own index:
 *
 *     [nbobj] slot  0 node  0 ... status=2      [nbobj] slot  8 node  8 ...
 *     [nbobj] slot  1 node  1 ... status=2      [nbobj] slot  9 node  9 ...
 *     [nbobj] slot  2 node  2 ... status=8      [nbobj] slot 12 node 12 ...
 *     [nbobj] slot  4 node  4 ... status=7      [nbobj] slot 14 node 14 ...
 *
 * so for 32 slots of stride 0xe0: [+12] non-zero means the slot is in use, and
 * every in-use slot has [+0] == its own index and [+24] a status below 12. The
 * self-labelling is what makes the base UNIQUE - a candidate off by one slot
 * has every id one out and dies immediately - so no alignment guess is needed.
 *
 * DELIBERATE DUPLICATION, and it is worth a line. This repeats sw_find_table()'s
 * /proc/self/maps walk instead of sharing it, because factoring that out would
 * edit the switch table's discovery path - which is load-bearing on exactly the
 * titles this pass is investigating, and which this pass has no way to
 * regression-test. If a THIRD one of these ever appears, factor all three then.
 *
 * Reads stay inside the region the maps line already proved mapped, so no
 * addr_readable() call is needed per candidate and the scan costs no
 * syscalls. ▼ AND "PROVED MAPPED" PROVES WHERE, NOT WHEN (2026-08-18): the
 * guest freed a region mid-walk and this scan died reading a slot's [+12]
 * in-use word, 16 s into the first run whose earlier scans were fast enough
 * to land here during boot's heaviest scene churn. The walk therefore runs
 * under the same fault guard as the switch scan - see nb_scan_objs() below,
 * the guarded wrapper this body was renamed _walk for. */
/* Returns the number of in-use slots if EVERY in-use slot is self-consistent,
 * and 0 the moment one is not. The count is the caller's to judge: three is
 * enough to act on, and one or two is reported as a near miss rather than
 * thrown away, because "an array with two boards in it" and "no array at all"
 * are completely different answers about a title that will not boot - and a
 * finder that cannot tell them apart is the kind of instrument this rig has
 * been burned by before. */
/* The shape test, parameterised by STRIDE so the stride sweep below can run the
 * exact same discriminator at every candidate size instead of a weaker one.
 * The [+12] in-use gate and the [+24] status gate are what make this reject a
 * plain incrementing byte table (which self-labels perfectly but has neither),
 * and dropping them was why the first sweep failed its own labelled example. */
static unsigned nb_objs_shape_ok_s(unsigned base, unsigned stride)
{
    unsigned i, present = 0;
    for (i = 0; i < 32; i++) {
        const unsigned char *o =
            (const unsigned char *)(unsigned long)(base + i * stride);
        if (!*(const unsigned *)(o + 12)) continue;      /* slot not in use */
        if (o[0] != (unsigned char)i) return 0;          /* must self-label */
        if (*(const unsigned *)(o + 24) >= 12u) return 0;   /* status is 0..11 */
        present++;
    }
    return present;
}

static unsigned nb_objs_shape_ok(unsigned base)
{
    return nb_objs_shape_ok_s(base, NB_OBJ_SZ);
}

/* NB_OBJS_MIN is what separates a hit from a near miss, and the difference
 * MATTERS TO THE SCAN ITSELF, not just to the report. A hit skips its own
 * 0x1c00 span, because an array cannot start inside another one; a near miss
 * must NOT, because weak 1-2 slot coincidences are common and each skip is
 * 0x1c00 bytes of address space unexamined. Letting them skip cost this pass a
 * godzilla regression: the scan matched a 2-slot coincidence, jumped its span,
 * and sailed straight over the real 9-slot array at 0x7bad88 that the previous
 * build had found. The labelled example caught it; that is what it is for. */
#define NB_OBJS_MIN 3u

/* ★ ITEM 52: THE STRIDE SWEEP - the one assumption the finder above cannot
 * test about itself. Defined ABOVE nb_scan_objs() because that is where it is
 * called from; C wants it declared first.
 *
 * nb_scan_objs() hard-codes NB_OBJ_SZ (0xe0), which is godzilla 1.15.0's board
 * struct size. Everything this branch concluded about stranger_things rests on
 * "ST creates no board objects" - but an array whose struct grew or shrank in a
 * newer firmware would be INVISIBLE to a 0xe0-stride scan, and the conclusion
 * would be an artefact of the instrument rather than a fact about the title.
 * That is exactly the class of mistake this rig keeps paying for, so test it.
 *
 * It runs the SAME discriminator as the real finder (nb_objs_shape_ok_s: self
 * -label + [+12] in-use + [+24] status < 12) at every stride 0x80..0x200, and
 * scores by in-use slot count. Self-labelling ALONE is far too weak - the first
 * cut of this sweep counted only `byte[a+i*s]==i`, and a plain incrementing
 * byte table (0,1,2,..) scores a perfect 32, which is exactly what it found:
 * 0x0079aca4 stride 0x118 slots 32, beating godzilla's real 9-slot array. It
 * FAILED its own labelled example, which is the whole reason the acceptance is
 * fixed in advance. The [+12]/[+24] gates are what kill those coincidences.
 *
 * On godzilla the answer must be (0x7bad88, 0xe0) with 9. Bounded to the low
 * 16 MB where a statically allocated board array lives on both titles (godzilla
 * 0x7bad88, ST static ends 0x8439dc) - the huge high mappings are all heap and
 * coincidence, and sweeping them is what made the first cut O(3 GB x strides).
 *
 * Gated behind PAD_NB_STRIDE_SWEEP=1 and run ONCE per process. */
#define NB_SWEEP_HI 0x1000000u
static int nb_sweep_on(void)
{
    static int on = -1;
    if (on == -1) {
        char *q = getenv("PAD_NB_STRIDE_SWEEP");
        on = q && *q == '1';
    }
    return on;
}

/* Accumulated across every rw region of ONE walk; reported by
 * nb_sweep_report(), which also latches sw_swept so the sweep runs exactly
 * once per process. nb_scan_objs() is re-entered on every dump tick while it
 * keeps failing, and an O(range x strides) scan on each of those would be its
 * own denial of service. */
static unsigned sw_best_a, sw_best_s, sw_best_n, sw_hits, sw_lo, sw_hi;
static int sw_swept;

static void nb_stride_sweep(unsigned lo, unsigned hi)
{
    unsigned a, s, best_a = 0, best_s = 0, best_n = 0, hits = 0;

    if (hi > NB_SWEEP_HI) hi = NB_SWEEP_HI;          /* low 16 MB only */
    if (lo >= hi) return;
    if (!sw_lo || lo < sw_lo) sw_lo = lo;
    if (hi > sw_hi) sw_hi = hi;
    for (a = lo; a + 32u * 0x200u <= hi; a += 4) {
        const unsigned char *p = (const unsigned char *)(unsigned long)a;
        if (p[0] != 0) continue;         /* slot 0 self-labels as 0 (cheap) */
        for (s = 0x80; s <= 0x200; s += 4) {
            unsigned n = nb_objs_shape_ok_s(a, s);
            if (n >= NB_OBJS_MIN) {
                hits++;
                if (n > best_n) { best_n = n; best_a = a; best_s = s; }
            }
        }
    }
    sw_hits += hits;
    if (best_n > sw_best_n) {
        sw_best_n = best_n; sw_best_a = best_a; sw_best_s = best_s;
    }
}

/* Called once the whole walk is done, so the verdict covers every rw region
 * rather than whichever one happened to be last. */
static void nb_sweep_report(void)
{
    char m[220];
    if (sw_swept || !nb_sweep_on()) return;
    sw_swept = 1;
    if (sw_best_n) {
        unsigned i, k;
        snprintf(m, sizeof m,
                 "[nbsweep] self-labelling array: base=0x%08x stride=0x%x "
                 "slots=%u (%u candidate(s) scored >=5 over 0x%08x-0x%08x)\n",
                 sw_best_a, sw_best_s, sw_best_n, sw_hits, sw_lo, sw_hi);
        logmsg(m);
        /* WHAT IS IN IT. The count alone cannot tell a real board array from a
         * coincidence that happens to pass the shape test; the node ids and
         * statuses can. A board array's in-use slots carry the title's DECLARED
         * node ids (ST: 0,1,2,4,8,9,12) - anything else is a false positive of
         * a wider struct search, and saying which is the whole point. */
        for (i = 0; i < 32; i++) {
            const unsigned char *o = (const unsigned char *)(unsigned long)
                                     (sw_best_a + i * sw_best_s);
            unsigned st;
            if (!*(const unsigned *)(o + 12)) continue;        /* not in use */
            st = *(const unsigned *)(o + 24);
            k = (unsigned)snprintf(m, sizeof m,
                     "[nbsweep]   slot %2u node %2u status %u flags=%08x "
                     "ver=%u.%u.%u raw:", i, o[0], st,
                     *(const unsigned *)(o + 4), o[28], o[29], o[30]);
            {
                unsigned j;
                for (j = 0; j < 32 && k < sizeof m - 4; j++)
                    k += (unsigned)snprintf(m + k, sizeof m - k, "%s%02x",
                                            (j % 4) ? "" : " ", o[j]);
            }
            snprintf(m + k, sizeof m - k, "\n");
            logmsg(m);
        }
    } else {
        snprintf(m, sizeof m,
                 "[nbsweep] NO self-labelling array at ANY stride 0x80-0x200 "
                 "over 0x%08x-0x%08x - so the board table is not merely a "
                 "DIFFERENT SIZE on this title, it is not populated at all\n",
                 sw_lo, sw_hi);
        logmsg(m);
    }
}

/* ★ THE WALK IS BOUNDED, IN SPACE AND IN TIME (Godzilla 1.17, 2026-12-20).
 *
 * Simon's 1.17 emulator runs froze about one start in ten: "hang: the game's
 * tick has not run for 5 s", game:procDispat asleep on the game's node-bus
 * mutex (LE 1.17 0x82a488, Pro 1.17 0x826e98) and game:nodebus running.
 * Sampled with a SIGPROF handler, the running bus thread was HERE, in this
 * walk - and the walk runs inside the game's own bus exchange (the `00` poll
 * -> nb_next_node -> nb_nodes_add_boards -> nb_objs_addr), so the game's bus
 * mutex is held for as long as it takes. 1.16 never gets here: watch.sh
 * hands it PAD_NB_OBJS, which nbobjs.py derives from the program's 0xe0
 * board-indexing idiom. 1.17's board struct grew to 0xe8 bytes (LE 1.17:
 * base 0x7b43f0, index*29*8), nbobjs.py finds nothing, and every 1.17 run
 * fell back to this scan - which misses all three tries (under QEMU it cannot
 * hit at all: the +0x10000 trap nbobjs.py describes) and walked every rw
 * region under 64 MB, the whole heap, each time. Measured: 28-30 s a scan,
 * three of them in the first 115 s of every 1.17 run (LE and Pro alike). A
 * game step that needed the bus inside one of those windows waited for it,
 * and past 5 s PAD's flight recorder called the run hung.
 *
 * So: (1) only regions that START in the low 16 MB, and only up to it - the
 * board array is statically allocated (godzilla 0x7bad88, stranger_things'
 * static data ends 0x8439dc; the same bound the stride sweep has always used),
 * and the heap above it is where the time went and where regions vanish
 * mid-walk (the "scan aborted by a fault" line every 1.17 run printed); (2) a
 * wall-clock budget, NB_OBJS_SCAN_MS, checked every 16384 candidates: a scan
 * that runs out of it stops, reports so and counts as a miss. Whatever a
 * title's memory looks like, the game's bus is never held longer than that. */
#define NB_OBJS_SCAN_HI 0x1000000u      /* static data, as NB_SWEEP_HI */
#define NB_OBJS_SCAN_MS 250ul
static int nb_scan_out_of_time;
static unsigned nb_scan_objs_walk(unsigned *best_out, unsigned *near, unsigned *near_n)
{
    char buf[8192];
    int fd, n;
    unsigned long t0 = pad_ms(), ticks = 0;
    int (*ro)(const char *, int, ...) = dlsym(RTLD_NEXT, "open");
    long (*rr)(int, void *, unsigned long) = dlsym(RTLD_NEXT, "read");
    int (*rc)(int) = dlsym(RTLD_NEXT, "close");
    unsigned best = 0, best_n = 0;

    nb_scan_out_of_time = 0;
    if (!ro || !rr) return 0;
    fd = ro("/proc/self/maps", 0, 0);
    if (fd < 0) return 0;
    sw_scan_fd = fd;      /* published so an aborted scan can close it */
    while (!nb_scan_out_of_time && (n = (int)rr(fd, buf, sizeof buf - 1)) > 0) {
        char *line = buf, *end = buf + n;
        buf[n] = 0;
        while (line < end) {
            char *nl = line, *p = line;
            unsigned long lo = 0, hi = 0;
            while (nl < end && *nl != '\n') nl++;
            if (nl >= end) break;
            *nl = 0;
            while (*p && *p != '-') {
                int c = *p++;
                if (c >= '0' && c <= '9') c -= '0';
                else if (c >= 'a' && c <= 'f') c -= 'a' - 10;
                else break;
                lo = lo * 16 + (unsigned long)c;
            }
            if (*p == '-') {
                p++;
                while (*p && *p != ' ') {
                    int c = *p++;
                    if (c >= '0' && c <= '9') c -= '0';
                    else if (c >= 'a' && c <= 'f') c -= 'a' - 10;
                    else break;
                    hi = hi * 16 + (unsigned long)c;
                }
            }
            if (hi > lo && hi - lo < 0x4000000UL && lo >= 0x8000UL
                && hi < 0xf0000000UL && p[0] == ' ' && p[1] == 'r'
                && p[2] == 'w') {
                unsigned a, span = 32u * NB_OBJ_SZ;
                /* item 52: the stride-independent cross-check, off by default
                 * and ONCE per process (sw_swept) - see its comment. */
                if (nb_sweep_on() && !sw_swept)
                    nb_stride_sweep((unsigned)lo, (unsigned)hi);
                if (lo >= NB_OBJS_SCAN_HI) { line = nl + 1; continue; }
                if (hi > NB_OBJS_SCAN_HI) hi = NB_OBJS_SCAN_HI;
                for (a = (unsigned)lo; (unsigned long)a + span <= hi; a += 4) {
                    unsigned cnt;
                    if (!(++ticks & 0x3fffu) && pad_ms() - t0 > NB_OBJS_SCAN_MS) {
                        nb_scan_out_of_time = 1;
                        break;
                    }
                    cnt = nb_objs_shape_ok(a);
                    if (!cnt) continue;
                    if (cnt < NB_OBJS_MIN) {          /* weak: keep scanning */
                        if (near && cnt > *near_n) { *near = a; *near_n = cnt; }
                        continue;
                    }
                    if (cnt > best_n) { best = a; best_n = cnt; }
                    a += span - 4;      /* a real hit consumes its own array */
                }
            }
            if (nb_scan_out_of_time) break;
            line = nl + 1;
        }
    }
    if (rc) rc(fd);
    sw_scan_fd = -1;
    if (nb_scan_out_of_time) best = best_n = 0;     /* a cut-short walk is a miss */
    nb_sweep_report();          /* item 52: verdict over ALL regions, once */
    if (best_out) *best_out = best_n;
    return best;
}

/* The guard, worn by BOTH maps walks - see scan_guard_check(). The run that
 * proved it needed to be: with the switch scan guarded and this one not, the
 * 2026-08-18 run died at 16 s with pc inside nb_objs_shape_ok's [+12] read -
 * the same region-freed-mid-walk race, in the walk whose own comment claimed
 * the snapshot could be trusted. The page cache is NOT armed here (this walk
 * never calls addr_readable); only the jump buffer and the latch are. */
static unsigned nb_scan_objs(unsigned *best_out, unsigned *near, unsigned *near_n)
{
    unsigned ret;

    if (!segv_guard_ready)
        return nb_scan_objs_walk(best_out, near, near_n);
    if (__sync_lock_test_and_set(&scan_guard_busy, 1)) {
        if (best_out) *best_out = 0;
        return 0;      /* another guarded scan is mid-flight; asked again */
    }
    if (sigsetjmp(sw_scan_env, 1) == 0) {
        sw_scan_tid = syscall(224);
        ret = nb_scan_objs_walk(best_out, near, near_n);
    } else {
        char m[160];
        int (*rc)(int) = dlsym(RTLD_NEXT, "close");
        if (sw_scan_fd >= 0 && rc) rc(sw_scan_fd);
        sw_scan_fd = -1;
        snprintf(m, sizeof m,
                 "[nbobj] scan aborted by a fault (pc=0x%lx addr=0x%lx) - a "
                 "region left while we walked it; asked again later\n",
                 (unsigned long)sw_scan_pc, (unsigned long)sw_scan_addr);
        logmsg(m);
        if (best_out) *best_out = 0;
        ret = 0;
    }
    sw_scan_tid = 0;
    __sync_lock_release(&scan_guard_busy);
    return ret;
}

/* ★ ITEM 52: WATCH the sweep's found array OVER TIME. The sweep reports once,
 * early, so it shows the boards' initial flags; this dumps the same (base,
 * stride) on every PAD_NB_DUMP tick, so the boards' LIFETIME is visible - in
 * particular whether the playfield boards ever reach flags bit 1 (the ~10 Hz
 * "serviced" heartbeat) the way godzilla's do, or stay stuck at flags=1. It is
 * the missing instrument: nb_dump_objs() reads a fixed 0xe0 stride and so is
 * blind to ST's 0x98 struct. Compact, one line per tick: node=flags/status. */
static void nb_sweep_watch(void)
{
    char m[300];
    unsigned i, k;
    if (!nb_sweep_on() || !sw_best_a || !sw_best_s) return;
    k = (unsigned)snprintf(m, sizeof m, "[nbwatch] 0x%08x/0x%x:",
                           sw_best_a, sw_best_s);
    for (i = 0; i < 32 && k < sizeof m - 24; i++) {
        const unsigned char *o = (const unsigned char *)(unsigned long)
                                 (sw_best_a + i * sw_best_s);
        if (!*(const unsigned *)(o + 12)) continue;
        k += (unsigned)snprintf(m + k, sizeof m - k, " n%u=f%us%u",
                                o[0], *(const unsigned *)(o + 4),
                                *(const unsigned *)(o + 24));
    }
    snprintf(m + k, sizeof m - k, "\n");
    logmsg(m);
}

/* item 52: FORCE A BOARD'S STATUS HEALTHY, to test the readiness gate.
 *
 * PAD_NB_FORCE_STATUS=<id>[,<id>...]  or  =all
 *
 * WHY, and it is a specific mechanism rather than a shotgun (the shotgun was
 * the first cut of this probe and it tested nothing in particular):
 * stranger_things' boot-readiness check at 0x205328 walks the board array and,
 * for each board with a directory entry whose type is not 38/1:
 *
 *      205388  ldr r0,[r3,#24] ; cmp r0,#2   -> status==2 is the OK path
 *      205394  ldr r0,[r2]     ; ands r0,#4  -> else, is the node OPTIONAL?
 *      2053a0  ldr r0,[r3,#4]  ; tst r0,#2   -> optional AND found...
 *      2053a8  movne r4,#0                   -> ...but not status 2 = NOT READY
 *
 * i.e. an OPTIONAL board that IS present but is NOT graded 2 pins readiness at
 * false forever. ST's node 4 (QR SCANNER, directory attr 0x4 = optional) is
 * graded status 7 and answers the bus, so it lands exactly there - and that
 * status is OUR doing: the shim has node 4 claim godzilla's node4 firmware
 * (124.107.0), which nbdir.py flags in a comment as "reproduced not corrected
 * ... worth revisiting if node 4 misbehaves". This forces the status the game
 * grades, so a run says whether that gate is what holds the boot.
 *
 * Requires PAD_NB_STRIDE_SWEEP=1 (the sweep resolves base/stride). Fields as
 * nb_sweep_watch reads them: o+0 id, o+12 in-use, o+24 status. Deliberately
 * does NOT touch flags: bit 1 is what the LOCATING screen's naming predicate
 * reads, and moving both at once would confound the two questions. */
static int nb_force_status_want(unsigned id)
{
    static int state = -1;          /* -1 unread, 0 off, 1 all, 2 list */
    static unsigned char want[64];
    if (state == -1) {
        const char *p = getenv("PAD_NB_FORCE_STATUS");
        state = 0;
        if (p && *p) {
            if (p[0] == 'a')                   /* "all" */
                state = 1;
            else {
                unsigned v = 0;
                int any = 0;
                state = 2;
                for (;; p++) {
                    if (*p >= '0' && *p <= '9') { v = v*10 + (unsigned)(*p-'0'); any = 1; }
                    else {
                        if (any && v < 64) want[v] = 1;
                        v = 0; any = 0;
                        if (!*p) break;
                    }
                }
            }
        }
    }
    if (state == 0) return 0;
    if (state == 1) return 1;
    return id < 64 && want[id];
}

static void nb_force_status(void)
{
    static int said;
    unsigned i;
    if (!sw_best_a || !sw_best_s) return;
    for (i = 0; i < 32; i++) {
        unsigned char *o = (unsigned char *)(unsigned long)
                           (sw_best_a + i * sw_best_s);
        unsigned id;
        if (!*(const unsigned *)(o + 12)) continue;   /* in-use slots only */
        id = o[0];
        if (!nb_force_status_want(id)) continue;
        if (*(const unsigned *)(o + 24) == 2u) continue;
        if (!said) {
            char m[160];
            said = 1;
            snprintf(m, sizeof m, "[nbforce] forcing status 2 (was %u) on node "
                     "%u and any other PAD_NB_FORCE_STATUS node\n",
                     *(const unsigned *)(o + 24), id);
            logmsg(m);
        }
        *(unsigned *)(o + 24) = 2u;
    }
}

/* The best sub-threshold candidate the last scan saw, for nb_dump_objs() to
 * report. Zero when the scan succeeded or saw nothing at all. */
static unsigned nb_near_base, nb_near_n;

/* Resolve once GENUINELY FOUND, and never cache a miss: the array is populated
 * as the game brings the bus up, so an early call must be allowed to fail and
 * be asked again. (TITLE_ADDR caches 0 forever, which is right for a fixed
 * address and wrong for a scan.) */
/* ★ ITEM 52: A MISS IS RATE-LIMITED, and this one line of policy was the
 * whole of stranger_things' unplayability. "Never cache a miss" (below) was
 * right about WHY - the array fills in as bring-up runs - and catastrophic
 * about HOW: NB_OBJS is read by nb_nodes_add_boards() at the top of EVERY
 * node-bus service cycle, ON THE GAME'S BUS THREAD, inside its `00` poll.
 * On a title whose array never resolves by shape (ST's is dense, not
 * self-labelling) that is a full /proc/self/maps heap walk per cycle - and
 * the walk is the whole cycle: measured 2026-08-18, `game:nodebus` was in
 * state R (running, wchan 0, no syscall) in 30 of 30 samples over 6 s while
 * the game got ONE service pass every ~2.8 s and every switch closure waited
 * up to 2.9 s for a scan. Godzilla resolves on the first try and caches
 * forever, which is why the labelled example never showed it. Every earlier
 * theory - node 4's silence, a bus timeout, a game-side gate, the video
 * churn - was measured and died; the profiler-by-/proc named the thread and
 * this function is what runs on it.
 *
 * Policy: after a miss, do not scan again for NB_OBJS_RETRY_MS of wall
 * clock, and after NB_OBJS_MAX_MISSES give up for the run. The numbers are
 * sized to the cost: ONE scan is ~2.8 s of the bus thread on ST, so a 2 s
 * retry (the first cut) still left the thread mostly scanning for the first
 * minute - measured, the last late closures landed at 60 s. Ten seconds
 * apart, three tries, covers bring-up (the array is populated within ~15 s
 * on godzilla) and then stops. A title whose array appears late is found on
 * a retry, and the near-miss report keeps its data. */
#define NB_OBJS_RETRY_MS   10000ul   /* a scan holds the bus <= NB_OBJS_SCAN_MS */
#define NB_OBJS_MAX_MISSES 3         /* bring-up populates within ~15 s */
/* "The array will never resolve on this title" as a fact other code can act
 * on, distinct from nb_objs_addr()'s 0 which also means "between retries".
 * nb_nodes_add_boards() keys its node-directory fallback on it. */
static int nb_objs_gave_up;
static unsigned nb_objs_addr(void)
{
    static unsigned found;
    static unsigned misses;
    static unsigned long next_try_ms;
    unsigned a, cnt = 0;
    char m[200];

    if (found) return found;
    a = a_nb_objs();                       /* PAD_NB_OBJS, else the built-in */
    if (getenv("PAD_NB_OBJS")) {           /* an explicit override is obeyed */
        found = a;
        return found;
    }
    if (misses >= NB_OBJS_MAX_MISSES) return 0;       /* gave up for the run */
    if (next_try_ms && pad_ms() < next_try_ms) return 0;   /* too soon */
    {
        unsigned near = 0, near_n = 0;
        unsigned long t0 = pad_ms();
        a = nb_scan_objs(&cnt, &near, &near_n);
        /* One line a scan (three at most a run): how long the game's bus
         * was held. 28-30 s each on 1.17 before the walk was bounded. */
        snprintf(m, sizeof m, "[nbobj] scan %u at %lu ms took %lu ms -> 0x%08x%s\n",
                 misses + 1, t0, pad_ms() - t0, a,
                 nb_scan_out_of_time ? " (stopped: out of time)" : "");
        logmsg(m);
        if (!a) {
            misses++;
            next_try_ms = pad_ms() + NB_OBJS_RETRY_MS;
            if (misses == NB_OBJS_MAX_MISSES) {
                nb_objs_gave_up = 1;
                snprintf(m, sizeof m, "[nbobj] no self-labelling board array "
                         "after %u scans - not scanning again this run (the "
                         "scan runs on the game's bus thread; see "
                         "nb_objs_addr)\n", misses);
                logmsg(m);
            }
            /* Hand the near miss to nb_dump_objs() to REPORT, rather than
             * printing a bare address here. On stranger_things this branch is
             * the whole result of the run - 11 ticks of "no table", best
             * candidate 2 slots at 0x0087429c - and "2 slots" alone does not
             * say WHICH boards, which is the next question every time. The
             * reporting lives in one place and below nb_status_name(), so it
             * can name the statuses too. */
            nb_near_base = near;
            nb_near_n = near_n;
            return 0;
        }
        nb_near_base = 0;
    }
    found = a;
    /* THE LABELLED-EXAMPLE CHECK, printed by the rig itself: on godzilla_pro
     * the scan must land on the address this file has always hard-coded. Any
     * other title has nothing to compare against, and says so. */
    snprintf(m, sizeof m,
             "[nbobj] board objects found by shape at 0x%08x, %u slots in use "
             "(built-in godzilla address 0x%08x: %s)\n",
             a, cnt, 0x7bad88u,
             a == 0x7bad88u ? "AGREES"
                            : "differs - correct unless this IS godzilla_pro");
    logmsg(m);
    return found;
}

/* ★ ITEM 52: IS THIS THE TITLE THE BUILT-IN NODE-BUS ADDRESSES WERE MEASURED
 * ON? NB_TABLE, NB_RECORDS and NB_HEXLIST are Godzilla Pro 1.15.0 literals -
 * two of them plain #defines with no override at all - and on any other title
 * they point into somebody else's data.
 *
 * That is not merely useless, it is DANGEROUS, and this pass proved it: with
 * PAD_NB_DUMP on, stranger_things read NB_HEXLIST, got a plausible-looking
 * 0x0086ce9c that passes every range check nb_dump_hexlist() makes, walked it,
 * and the GUEST SEGFAULTED. Item 51's ST run never crashed because it never
 * set PAD_NB_DUMP; turning the diagnostic on is what killed the title it was
 * meant to diagnose.
 *
 * The gate is the by-shape scan agreeing with the built-in base, which is a
 * MEASURED test rather than "is this address readable" - the readable test is
 * exactly the trap that once had the shim reading a switch table out of
 * another title's memory. */
static int nb_addrs_are_this_title(void)
{
    return nb_objs_addr() == 0x7bad88u;
}

#define NB_OBJS   nb_objs_addr()

static const char *nb_status_name(unsigned s)
{
    static const char *n[12] = {
        "No Errors", "Not Responding", "Not Registered", "Collision",
        "Not Initialized", "Version Mismatch", "Hex Image Version not Found",
        "Checksum", "Runtime Info", "Boot", "Ok", "Unused"
    };
    return s < 12 ? n[s] : "?";
}

/* What the near miss actually CONTAINS. "2 slots in use" is where the last ST
 * run stopped, and the next question was immediately "which two, and saying
 * what?" - so answer it in the same line rather than costing another run.
 * Printed ONCE: 11 identical ticks of this would be noise, and the array does
 * not change while the game is stuck. */
static void nb_report_near(void)
{
    char line[320];
    unsigned i, k;
    static int said;
    if (said || !nb_near_base) return;
    said = 1;
    k = (unsigned)snprintf(line, sizeof line,
                           "[nbobj] near miss at 0x%08x: %u self-consistent "
                           "slot(s), below the %u needed to act on -",
                           nb_near_base, nb_near_n, NB_OBJS_MIN);
    for (i = 0; i < 32 && k < sizeof line - 48; i++) {
        const unsigned char *o = (const unsigned char *)(unsigned long)
                                 (nb_near_base + i * NB_OBJ_SZ);
        unsigned st;
        if (!*(const unsigned *)(o + 12)) continue;
        st = *(const unsigned *)(o + 24);
        k += (unsigned)snprintf(line + k, sizeof line - k,
                                " slot %u node %u status %u (%s)",
                                i, o[0], st, nb_status_name(st));
    }
    snprintf(line + k, sizeof line - k, "\n");
    logmsg(line);
}

static void nb_dump_objs(void)
{
    char line[400];
    unsigned id;
    if (!NB_OBJS) {
        logmsg("[nbobj] no node-object table known for this title\n");
        nb_report_near();
        return;
    }
    logmsg("[nbobj] --- node board objects ---\n");
    for (id = 0; id < 32; id++) {
        const unsigned char *o =
            (const unsigned char *)(unsigned long)(NB_OBJS + id * NB_OBJ_SZ);
        unsigned status, present;
        int i, k;
        present = *(const unsigned *)(o + 12);
        if (!present) continue;
        status = *(const unsigned *)(o + 24);
        /* +144 is a halfword and it is the LAST thing keeping slot 2 on screen.
         * 0x39d554 special-cases the board whose [+0] is 2 when it sets the
         * flags: every other board gets flags = 1 unconditionally, but slot 2
         * gets flags = (halfword at [+144] != 0). With it zero, bit0 stays
         * clear, (flags & 3) can never reach 3, the board is never suppressed,
         * and it renders "Not Registered" forever. The board init at
         * 0x39d3ac..0x39d3d4 zeroes +124 through +143 and stops deliberately
         * short of +144, so something else is meant to fill it in. */
        k = snprintf(line, sizeof line,
                     "[nbobj] slot %2u node %2u flags=%08x status=%u %-28s "
                     "ver=%u.%u.%u p144=%u p146=%u f147=%u f148=%u "
                     "desc=%08x hex=%08x rec:",
                     id, o[0], *(const unsigned *)(o + 4), status,
                     nb_status_name(status), o[28], o[29], o[30],
                     *(const unsigned short *)(o + 144), o[146],
                     o[147], o[148], *(const unsigned *)(o + 32),
                     *(const unsigned *)(o + 88));
        for (i = 0; i < 48 && k < (int)sizeof line - 4; i++)
            k += snprintf(line + k, sizeof line - k, "%s%02x",
                          (i % 4) ? "" : " ", o[40 + i]);
        snprintf(line + k, sizeof line - k, "\n");
        logmsg(line);
    }
}

/* Per-command reply-length census, unbudgeted. The [nb] log is line-limited and
 * the interesting commands repeat thousands of times, so counting is the only
 * way to see the shape of the traffic over a whole run. It matters for `fe` in
 * particular: 0x5a2d84 asks for an 11-byte identity payload (wire reply_len 13)
 * and only on FAILURE retries with a 10-byte one (reply_len 12), so a non-zero
 * count at 12 is a direct readout of "the identity exchange is failing". */
static unsigned nb_cmd_n[256];
static unsigned nb_cmd_len[256][40];

static void nb_count(unsigned char cmd, unsigned long n)
{
    nb_cmd_n[cmd]++;
    if (n < 40) nb_cmd_len[cmd][n]++;
}

/* The HEX IMAGE REGISTRY, which is what actually blocks the boards.
 *
 * The state machine's last gate before it can grade a board is
 *     r0 = 0x44880c(board[+88], desc[+8])
 *     if (!r0 || !r0[28] || !r0[48]) -> status 4 (renders "Runtime Info")
 * and 0x44880c is a plain linked-list find: head at [0x7e1b98], next at
 * [node+60], matching node[0] == board[+88] and node[4] == desc[+8]. So a null
 * head, or a board whose [+88] key is 0, both dead-end in the same place.
 * Walking the list here answers which of the two it is without a debugger. */
#define NB_HEXLIST 0x7e1b98u

static void nb_dump_hexlist(void)
{
    char line[300];
    unsigned node;
    int n = 0;
    node = *(const unsigned *)(unsigned long)NB_HEXLIST;
    snprintf(line, sizeof line, "[nbhex] head [0x%08x] = 0x%08x\n", NB_HEXLIST, node);
    logmsg(line);
    while (node && n++ < 32) {
        const unsigned *w;
        if (node < 0x400000u || node >= 0xf0000000u || (node & 3)) {
            snprintf(line, sizeof line, "[nbhex]   0x%08x (not readable)\n", node);
            logmsg(line);
            break;
        }
        w = (const unsigned *)(unsigned long)node;
        /* Node layout, from 0x448558 (builder) and 0x5a8110 (Intel HEX parser):
         *   [+0]  CRC32 of the node type name  = the key board[+88] must equal
         *   [+4]  LPC part class 1..7          = the key desc[+8] must equal
         *   [+8]  char* path to the .hex file
         *   [+12..59] the parsed image struct, so in NODE offsets:
         *   [+28] data buffer (indexed by ABSOLUTE flash address)
         *   [+40] image-kind flag, must be 1 (set only when min addr == 0x1000)
         *   [+44] min flash address
         *   [+48] span; 0x5a8644 needs it > 11
         *   [+60] next
         * The .hex files are ENCRYPTED (record types 06/07), so the version is
         * only readable here, after the game has decrypted them into [+28].
         * 0x5a8644 reads buf[min+8]=variant and buf[min+9..11]=major.minor.patch
         * and 0x1d5780 compares those against the board's identity, which this
         * shim invents - so these four bytes are what PAD_NB_FW must match. */
        {
            const char *path = "?";
            unsigned buf = w[7], minad = w[11], span = w[12], kind = w[10];
            char ver[80];
            if (w[2] >= 0x8000u && w[2] < 0xf0000000u)
                path = (const char *)(unsigned long)w[2];
            ver[0] = 0;
            if (buf >= 0x8000u && buf < 0xf0000000u && (int)span > 11) {
                const unsigned char *b = (const unsigned char *)(unsigned long)buf;
                snprintf(ver, sizeof ver, "  variant=%02x VERSION=%u.%u.%u",
                         b[minad + 8], b[minad + 9], b[minad + 10], b[minad + 11]);
            }
            snprintf(line, sizeof line,
                     "[nbhex]   key0=%08x class=%u kind=%d min=%04x span=%d%s  %s\n",
                     w[0], w[1], (int)kind, minad, (int)span, ver, path);
        }
        logmsg(line);
        node = w[15];
    }
}

static void nb_dump_census(void)
{
    char line[400];
    unsigned c;
    logmsg("[nbcen] --- command census (reply lengths) ---\n");
    for (c = 0; c < 256; c++) {
        int k, i;
        if (!nb_cmd_n[c]) continue;
        k = snprintf(line, sizeof line, "[nbcen] %02x n=%-6u", c, nb_cmd_n[c]);
        for (i = 0; i < 40 && k < (int)sizeof line - 16; i++)
            if (nb_cmd_len[c][i])
                k += snprintf(line + k, sizeof line - k, " len%d=%u", i,
                              nb_cmd_len[c][i]);
        snprintf(line + k, sizeof line - k, "\n");
        logmsg(line);
    }
}

/* PAD_NB_POKE=1 - CALIBRATION ONLY, not a fix.
 *
 * The board object's [+24] is written by the state machine at 0x1d550c with the
 * literals 2,3,4,6,7,8,9, which looks exactly like the 12-entry status enum. It
 * is not, or not directly: with [+24] == 4 on all eight polled boards the Tech
 * Alerts screen renders "Runtime Info", which is index 8 in the enum as the
 * handoff recorded it. Rather than guess at the offset, write a DIFFERENT value
 * into each board and read the eight labels off one frame - that calibrates the
 * whole mapping in a single run. The poll loop rewrites [+24] constantly, so
 * the poke has to be re-applied on every bus write to win the race. */
static const unsigned char nb_poke_tbl[16] = {
    /* 0 */ 0xff, /* 1 */ 8, /* 2 */ 9, /* 3 */ 0xff,
    /* 4 */ 10,   /* 5 */ 0xff, /* 6 */ 0xff, /* 7 */ 2,
    /* 8 */ 1,    /* 9 */ 0,    /* 10 */ 0xff, /* 11 */ 0xff,
    /* 12 */ 3,   /* 13 */ 0xff, /* 14 */ 4,   /* 15 */ 0xff
};

static void nb_maybe_poke(void)
{
    static int on = -1;
    unsigned id;
    if (on == -1) { char *p = getenv("PAD_NB_POKE"); on = p && p[0] == '1'; }
    if (!on || !NB_OBJS) return;
    for (id = 0; id < 16; id++) {
        unsigned char *o = (unsigned char *)(unsigned long)(NB_OBJS + id * NB_OBJ_SZ);
        if (nb_poke_tbl[id] == 0xff) continue;
        if (!*(const unsigned *)(o + 12)) continue;
        *(unsigned *)(o + 24) = nb_poke_tbl[id];
    }
}

/* FLAGS WATCHER. The periodic [nbobj] dump samples board[+4] on node bus writes
 * and consistently shows 0x3, yet the Tech Alerts screen renders those same
 * boards with bit1 CLEAR. Sampling cannot settle that - a value that is set
 * most of the time and clear at the one instant that matters looks identical to
 * a value that is always set. So watch for CHANGES instead: called on every bus
 * write, it prints only transitions, which turns "what is the flag" into "what
 * is the flag's history" and shows whether anything clears it at all.
 *
 * Also prints the global at 0x706464, because the suppression condition is
 *     skip if status in {2,7} AND ((flags & 3) == 3 OR [0x706464] == 0)
 * so if that global is 0 the flags stop mattering entirely. */
TITLE_ADDR(a_nb_alert_gate, "PAD_NB_ALERT_GATE", 0x706464u)
#define NB_ALERT_GATE a_nb_alert_gate()

static void nb_watch_flags(void)
{
    static int on = -1;
    static unsigned last[32];
    static int primed;
    static unsigned last_gate = 0xffffffffu;
    unsigned id, gate;
    char line[200];

    if (on == -1) { char *p = getenv("PAD_NB_WATCH"); on = p && p[0] == '1'; }
    if (!on || !NB_OBJS) return;

    gate = tread(NB_ALERT_GATE);
    if (gate != last_gate) {
        snprintf(line, sizeof line, "[nbflag] [0x%06x] alert gate %u -> %u\n",
                 NB_ALERT_GATE, last_gate, gate);
        logmsg(line);
        last_gate = gate;
    }

    for (id = 0; id < 32; id++) {
        const unsigned char *o =
            (const unsigned char *)(unsigned long)(NB_OBJS + id * NB_OBJ_SZ);
        unsigned f, st;
        if (!*(const unsigned *)(o + 12)) continue;
        f  = *(const unsigned *)(o + 4);
        st = *(const unsigned *)(o + 24);
        /* Fold the status in, so a flags line also says whether the board was
         * suppressible at that moment - the two only matter together. */
        f |= st << 16;
        if (primed && f == last[id]) continue;
        snprintf(line, sizeof line,
                 "[nbflag] slot %2u flags=%u%u status=%u  %s\n",
                 id, (f >> 1) & 1, f & 1, (f >> 16) & 0xffff,
                 ((f & 3) == 3) ? "SUPPRESSIBLE (no alert line)"
                                : ((f & 1) ? "renders Not Responding"
                                           : "renders Not Registered"));
        logmsg(line);
        last[id] = f;
    }
    primed = 1;
}

/* ------------------------------------------------------------------------
 * THE ALERT PROVIDER LIST  (PAD_ALERT_DUMP)
 *
 * Every line on the Tech Alerts screen comes from a CALLBACK PROVIDER, not
 * from a string the raiser formatted at the raise site. That is why four
 * static searches for "GAME VALIDATION ERROR" came back empty: nothing in
 * .text ever names the message row.
 *
 * 0x2176e0 is the registrar. It mallocs 20 bytes and links the node into a
 * single list sorted by the priority byte, head at [0x7ac834]:
 *
 *     +0   fn       int fn(std::string *out, int idx)   1-BASED idx
 *                   returns non-zero while entry idx exists; with out != 0
 *                   it also formats that entry's line
 *     +4   fn2      per-alert action, read by 0x217948(n)
 *     +8   msgid    u16, read by 0x2179bc(n)
 *     +10  priority u8, the sort key
 *     +12  arg      read by 0x217a30(n)
 *     +16  next
 *
 * The shim shares the guest's address space, so the whole list is a plain
 * memory walk, and fn(0, idx) is exactly what the game's own counter at
 * 0x217788 does - so asking a provider "how many entries do you have right
 * now" is the game's own contract, not a new one invented here.
 * ------------------------------------------------------------------------ */
/* All five are GODZILLA PRO 1.15.0 addresses and all five are dereferenced, so
 * all five go through TITLE_ADDR: on a title whose addresses are unknown they
 * resolve to 0 and the alert text simply is not available, instead of the game
 * dying inside a log line. See the TITLE_ADDR block for the whole argument. */
TITLE_ADDR(a_alert_head, "PAD_ALERT_HEAD", 0x7ac834u)  /* the list head       */
TITLE_ADDR(a_msg_count,  "PAD_MSG_COUNT",  0x5ec0c8u)  /* u32, 3949           */
TITLE_ADDR(a_msg_remap,  "PAD_MSG_REMAP",  0x7b9654u)  /* msgid -> table index*/
TITLE_ADDR(a_msg_ptrs,   "PAD_MSG_PTRS",   0x744c60u)  /* index -> char *[5]  */
TITLE_ADDR(a_msg_lang,   "PAD_MSG_LANG",   0x708330u)  /* language slot       */

#define ALERT_HEAD  a_alert_head()
#define MSG_COUNT   a_msg_count()
#define MSG_REMAP   a_msg_remap()
#define MSG_PTRS    a_msg_ptrs()
#define MSG_LANG    a_msg_lang()

/* Every one of the tables above present and mapped. The readers below are
 * pure reads through several indirections and each one starts here. */
static int title_tables_ok(void)
{
    return MSG_COUNT && MSG_REMAP && MSG_PTRS && MSG_LANG;
}

/* msgid -> text, done by hand rather than by calling 0x34a764, because that
 * function's out-of-range path calls the game's error reporter. This is a
 * pure read: the same three indirections, with every pointer bounds-checked. */
static const char *msg_text(unsigned msgid)
{
    unsigned count;
    if (!title_tables_ok()) return 0;
    count = tread(MSG_COUNT);
    unsigned rt    = tread(MSG_REMAP);
    unsigned lang  = tread(MSG_LANG);
    unsigned idx, row, s;
    if (!count || count > 0x20000u || !rt) return 0;
    if (rt < 0x8000u || rt >= 0x10000000u) return 0;
    if (msgid >= count) return 0;
    idx = ((const unsigned short *)(unsigned long)rt)[msgid];
    if (idx >= count) return 0;
    row = ((const unsigned *)(unsigned long)MSG_PTRS)[idx];
    if (row < 0x8000u || row >= 0x800000u) return 0;
    s = ((const unsigned *)(unsigned long)row)[0];
    if (lang && lang < 5) {
        unsigned t = ((const unsigned *)(unsigned long)row)[lang];
        if (t >= 0x8000u && t < 0x800000u) s = t;
    }
    if (s < 0x8000u || s >= 0x800000u) return 0;
    return (const char *)(unsigned long)s;
}

/* Message text carries real newlines ("GAME VALIDATION ERROR\n#2 UPDATE SD
 * CARD"), which would split one dump line into two and break every grep. */
static const char *msg_esc(const char *s)
{
    static char b[240];
    int i = 0;
    if (!s) return "(no text)";
    while (*s && i < (int)sizeof b - 3) {
        if (*s == '\n') { b[i++] = '\\'; b[i++] = 'n'; s++; }
        else if (*s == '\r') { b[i++] = '\\'; b[i++] = 'r'; s++; }
        else if ((unsigned char)*s < 32) { b[i++] = '.'; s++; }
        else b[i++] = *s++;
    }
    b[i] = 0;
    return b;
}

/* Ask one provider how many entries it is claiming right now. PAD_ALERT_PROBE
 * gates it because it CALLS INTO THE GAME from the node bus thread, and the
 * renderer walks the same list every frame. Pure-read fields come out either
 * way, so a crash here costs the counts, not the dump. */
static int alert_probe_on(void)
{
    static int on = -1;
    if (on == -1) { char *p = getenv("PAD_ALERT_PROBE"); on = (p && *p != '0'); }
    return on;
}

static void alert_dump(void)
{
    char line[420];
    unsigned n;
    int guard = 0, probe = alert_probe_on(), total = 0;

    if (!ALERT_HEAD) {
        logmsg("[alert] no provider-list address known for this title\n");
        return;
    }
    n = *(const unsigned *)(unsigned long)ALERT_HEAD;

    snprintf(line, sizeof line,
             "[alert] --- providers, head [0x%08x] = 0x%08x ---\n", ALERT_HEAD, n);
    logmsg(line);
    while (n >= 0x8000u && n < 0x10000000u && !(n & 3) && guard++ < 64) {
        const unsigned      *w = (const unsigned *)(unsigned long)n;
        const unsigned char *b = (const unsigned char *)(unsigned long)n;
        unsigned fn = w[0], fn2 = w[1], arg = w[3], next = w[4];
        unsigned msgid = *(const unsigned short *)(b + 8);
        unsigned prio  = b[10];
        int active = -1;
        if (probe && fn >= 0x16a00u && fn < 0x5d3168u) {
            int (*f)(void *, int) = (int (*)(void *, int))(unsigned long)fn;
            int i;
            active = 0;
            for (i = 1; i <= 64; i++) { if (!f((void *)0, i)) break; active++; }
            total += active;
        }
        snprintf(line, sizeof line,
                 "[alert] fn=0x%06x fn2=0x%06x msgid=%-5u prio=%-3u arg=0x%08x "
                 "active=%-3d \"%s\"\n",
                 fn, fn2, msgid, prio, arg, active, msg_esc(msg_text(msgid)));
        logmsg(line);
        n = next;
    }

    /* The other half of the picture: what the RENDERER sees. 0x217788 is the
     * total count and 0x2179bc(i) is entry i's msgid, both 1-based. This says
     * which message rows are on the screen this instant, without a frame. */
    if (probe) {
        int  (*cnt)(void)   = (int (*)(void))(unsigned long)0x217788u;
        int  (*mid)(int)    = (int (*)(int))(unsigned long)0x2179bcu;
        int  (*act)(int)    = (int (*)(int))(unsigned long)0x217948u;
        int  (*ext)(int)    = (int (*)(int))(unsigned long)0x217a30u;
        int c = cnt(), i;
        snprintf(line, sizeof line, "[alert] live entries: %d (walk total %d)\n",
                 c, total);
        logmsg(line);
        for (i = 1; i <= c && i <= 32; i++) {
            unsigned m = (unsigned)mid(i);
            snprintf(line, sizeof line,
                     "[alert]   #%-2d msgid=%-5u fn2=0x%06x arg=0x%08x \"%s\"\n",
                     i, m, (unsigned)act(i), (unsigned)ext(i),
                     msg_esc(msg_text(m)));
            logmsg(line);
        }
    }
}

static void alert_maybe_dump(void)
{
    static int every = -1, n;
    if (every == -1) {
        char *p = getenv("PAD_ALERT_DUMP");
        int v = 0;
        while (p && *p >= '0' && *p <= '9') v = v * 10 + (*p++ - '0');
        every = v;
    }
    if (every <= 0) return;
    if (++n % every) return;
    alert_dump();
}

/* ------------------------------------------------------------------------
 * GAME VALIDATION  (PAD_VAL_DUMP)
 *
 * Alert provider 0x24a018 is the one raising GAME VALIDATION ERROR, and it is
 * a plain read of six fields of one object, V = [0x7b7c30]:
 *
 *     V[+42] in {2,3} -> #1     V[+43] in {2,3} -> #2     V[+44] in {2,3} -> #3
 *     [0x7b9308]  != 0 -> #4    V[+24] or V[+41]==1 -> #5  V[+12]|V[+16] -> #6
 *
 * The message strings are NOT message-table rows: 0x249f60(n) DECRYPTS them
 * out of an obfuscated blob at 0x6438bc into a scratch buffer at 0x7b7bf0 and
 * the provider sprintf's that. Nothing in .text ever names a row, which is why
 * four static searches for the raiser came back empty. n maps 2..7 -> #1..#6.
 *
 * The module's own status line calls the three tracks GE (+42), CE (+43) and
 * ZK (+44) and names the states from 0x66d9d8: 0 "S", 1 "P", 2 "F", 3 "E".
 *
 * ALL THREE TRACKS ARE INITIALISED TO 1 ("P"), NOT 3 ("E") - the module init
 * writes 1 to +42/+43/+44, on BOTH titles, instruction for instruction. A
 * track is set to 3 when its handler STARTS and to 1 or 2 when it finishes,
 * so on this screen "E" means IN PROGRESS at least as often as it means
 * failed. That is why godzilla's #2 "cleared itself" at ~70 s: CE was simply
 * running. Anything that stops the state machine ticking therefore leaves
 * every track reading "P" and SILENCES the banner rather than raising it.
 *
 * ONE OVERRIDE MOVES ALL FOUR, because V, the state byte and the worker
 * context are FIXED OFFSETS from the module base - +0xc0, +0xc5, +0xc8 - and
 * that layout was confirmed identical on a second title (item 62, 2026-08-23).
 * turtles_pro 1.59.0 puts the module at 0x681994 and godzilla_pro 1.15.0 at
 * 0x7b7b70; every landmark in between maps at a constant +0x970f8, and the
 * module's init, provider, decryptor and grade-setters are the same code. So
 * `PAD_VAL_MOD=0x681994` is the whole of what turtles needs, rather than four
 * addresses that could be given inconsistently.
 * ------------------------------------------------------------------------ */
TITLE_ADDR(a_val_mod, "PAD_VAL_MOD", 0x7b7b70u)  /* module globals           */
TITLE_ADDR(a_val_aud, "PAD_VAL_AUD", 0x7b9308u)  /* #4 term, audio block     */

#define VAL_MOD  a_val_mod()    /* module globals                            */
#define VAL_V    (VAL_MOD + 0xc0u)  /* the state object (a pointer to MOD)   */
#define VAL_ST   (VAL_MOD + 0xc5u)  /* the state-machine state               */
#define VAL_CTX  (VAL_MOD + 0xc8u)  /* the worker context                    */
#define VAL_AUD  a_val_aud()    /* the #4 term, inside the audio state block */

static const char *val_state(unsigned s)
{
    static const char *n[4] = { "S ok", "P pending", "F fail", "E error" };
    return s < 4 ? n[s] : "?";
}

/* ------------------------------------------------------------------------
 * SWITCHES AND BALL DEVICES  (PAD_SW_DUMP / PAD_SW_SET)
 *
 * This is the virtual playfield's landing point. The switch subsystem is one
 * struct at 0x7a958c:
 *
 *     [0x7a958c + 0]  entry[]      32 bytes each, indexed by switch id
 *     [0x7a958c + 4]  raw[]        ONE BYTE per switch id, the live state
 *     [0x7e43d8]      count
 *
 * per entry:  +8  cfg     +12 -> a struct whose +16 is the NAME message row
 *             +24 the logical state byte
 * per cfg:    +20 u16 the switch NUMBER printed on the Switch Test screen
 *             +28 u16 flags; bit 2 = polarity, bits 5..6 = hidden from the test
 *
 * 0x1e6d90(sw) reads entry[+24] and inverts it when (cfg[28] & 4) == 0;
 * 0x1e67c4(sw) reads raw[sw] and returns 0 when (cfg[28] & 0x60) != 0.
 * Note `raw` is NOT findable with findref.sh - it is the second field of the
 * struct, so every reference is built as [0x7a958c, #4] and no code ever names
 * 0x7a9590. Two of these globals were nearly missed that way.
 *
 * Ball devices are the other half, because "Device Malfunction" is what the
 * screen shows when a device kicks and no switch answers. Provider 0x3958c8
 * walks a table at 0x7446a4, stride 40, count [0x5ec030], 1-based:
 *     entry+0  -> device object, whose (u16)[+20] bit 0 means MALFUNCTION
 *     entry+32 -> the device's NAME message row
 * ------------------------------------------------------------------------ */
/* ---- THE GAME'S OWN TABLES, WHICH ARE PER TITLE -------------------------
 *
 * Every address here was read out of GODZILLA PRO 1.15.0 and means nothing in
 * another title's binary. That was fine while the rig ran one game and fatal
 * the first time it ran two: TMNT 1.59 died 0.06 s in, inside sw_scan_bytes,
 * loading from 0x7a958c - an address past the end of its image.
 *
 * So each is resolved ONCE, through the environment for a title whose addresses
 * are known, and then CHECKED. An address that is not mapped resolves to 0 and
 * the feature that needs it turns itself off. The game boots either way; what
 * it loses is the shim's view of the game's own switch table, which is a
 * convenience for this rig and not something the game needs to run.
 *
 *   PAD_SW_STRUCT  the switch struct: +0 entry array, +4 raw state bytes
 *   PAD_SW_COUNT   how many switches
 *   PAD_DEV_TABLE  device table, stride 40, 1-based
 *   PAD_DEV_COUNT  how many devices
 *   PAD_MSG_LANG   the current language slot, for msg_row()
 */
TITLE_ADDR(a_sw_struct, "PAD_SW_STRUCT", 0x7a958cu)
TITLE_ADDR(a_sw_count,  "PAD_SW_COUNT",  0x7e43d8u)
TITLE_ADDR(a_dev_table, "PAD_DEV_TABLE", 0x7446a4u)
TITLE_ADDR(a_dev_count, "PAD_DEV_COUNT", 0x5ec030u)

/* The runtime finder's answer, for a title whose address is not configured.
 * Two words of the shim's own, holding what the game's own SW_STRUCT and
 * SW_COUNT hold, so every reader downstream is unchanged - see the FINDING THE
 * SWITCH TABLE block below for how they get filled in. */
static void sw_dump(void);
static unsigned sw_shadow[2];            /* [0] entry[]  [1] raw[] (0 = none) */
static unsigned sw_shadow_count;

/* THE FOUND TABLE WINS OVER THE CONFIGURED ONE, because "configured" only ever
 * means "mapped". EHOH's binary is big enough to cover Godzilla Pro's
 * 0x7a958c, so a_sw_struct() returned an address, the finder was skipped as
 * unnecessary, and the shim read a switch table out of somebody else's data.
 * There was no error to see: no crash, no [swfind] line, just switches that
 * never worked. sw_find_maybe() validates the configured address rather than
 * trusting it, and puts its answer here when the configured one does not hold
 * up. */
static unsigned sw_struct_addr(void)
{
    if (sw_shadow[0]) return (unsigned)(unsigned long)&sw_shadow[0];
    return a_sw_struct();
}

static unsigned sw_count_addr(void)
{
    if (sw_shadow_count) return (unsigned)(unsigned long)&sw_shadow_count;
    return a_sw_count();
}

#define SW_STRUCT sw_struct_addr()
#define SW_COUNT  sw_count_addr()
#define DEV_TABLE a_dev_table()
#define DEV_COUNT a_dev_count()

/* 0x485918 in miniature: a message row is up to five const char*, one per
 * language, falling back to slot 0. */
static const char *msg_row(unsigned row)
{
    unsigned lang, s;
    if (!MSG_LANG) return 0;
    lang = tread(MSG_LANG);
    if (row < 0x8000u || row >= 0x800000u) return 0;
    s = ((const unsigned *)(unsigned long)row)[0];
    if (lang && lang < 5) {
        unsigned t = ((const unsigned *)(unsigned long)row)[lang];
        if (t >= 0x8000u && t < 0x800000u) s = t;
    }
    if (s < 0x8000u || s >= 0x800000u) return 0;
    return (const char *)(unsigned long)s;
}

static int sw_ok(unsigned p) { return p >= 0x8000u && p < 0xf0000000u; }

/* ---- the walking-bit sweep -------------------------------------------- *
 * PAD_NB_SWWALK=<samples per step> builds the whole node/bit -> switch map in
 * ONE run. It sets exactly one bit of one node's `ff` input word, holds it,
 * prints which switch ids went active, and moves on.
 *
 * A step must outlast the poll interval or the map is garbage: the service
 * loop visits one board about every 101 ms and there are eight of them, so a
 * given board is only asked every ~800 ms. Anything under ~1.5 s reads the
 * previous step's state and shifts the entire mapping by one.
 * ---------------------------------------------------------------------- */
static const unsigned char swwalk_nodes[] = { 1, 4, 7, 8, 9, 12, 14 };
#define SWWALK_NODES (sizeof swwalk_nodes / sizeof swwalk_nodes[0])
static unsigned swwalk_step;
static int swwalk_hold = -1;

static int swwalk_on(void)
{
    if (swwalk_hold == -1) {
        char *p = getenv("PAD_NB_SWWALK");
        int v = 0;
        while (p && *p >= '0' && *p <= '9') v = v * 10 + (*p++ - '0');
        swwalk_hold = v;
    }
    return swwalk_hold > 0;
}

/* The reply builder asks: what should THIS node's input word be right now? */
static unsigned swwalk_word(unsigned nid)
{
    unsigned idx = swwalk_step / 32, bit = swwalk_step % 32;
    if (!swwalk_on() || idx >= SWWALK_NODES) return 0;
    return (swwalk_nodes[idx] == nid) ? (1u << bit) : 0u;
}

/* THE TWO STORES ARE IN DIFFERENT UNITS, and that is the whole point.
 *
 *     entry[+24]  the ELECTRICAL level as read from the node board.
 *                 0x1e6d90 converts it to logical and INVERTS when
 *                 (cfg[28] & 4) is clear, which is most of this machine.
 *     raw[id]     the DEBOUNCED LOGICAL state. 0x1e67c4 returns it as-is.
 *
 * So with the shim answering the bus in all-zeros, every active-low switch -
 * 78 of the 88 - reads ACTIVE through 0x1e6d90 while reading INACTIVE through
 * 0x1e67c4. The game is being told the whole playfield is permanently made,
 * and the two views of it disagree. That is a rig artefact of exactly the
 * class this document keeps warning about, not a property of the game.
 *
 *   PAD_SW_IDLE=1        drive every switch to its INACTIVE level (the
 *                        honest resting state of a machine with no ball)
 *   PAD_SW_SET=<ids>     then make these ids ACTIVE - the "change one and
 *                        watch the game react" probe
 *
 * Both write the level the bus receive path would have written, so the game's
 * own debounce and edge detection still run on top.
 */
static int sw_inactive_level(unsigned cfg)
{
    /* polarity bit set -> active high, so inactive is 0; clear -> inverted. */
    if (!sw_ok(cfg)) return 0;
    return (*(const unsigned short *)(unsigned long)(cfg + 28) & 4) ? 0 : 1;
}

static void sw_force(void)
{
    static char *list = (char *)-1;
    static int idle = -1;
    unsigned st = tread(SW_STRUCT);
    unsigned raw = tread_at(SW_STRUCT, 4);
    unsigned n = tread(SW_COUNT);
    unsigned id;
    char *p;

    if (idle == -1) { char *q = getenv("PAD_SW_IDLE"); idle = (q && *q != '0'); }
    if (list == (char *)-1) list = getenv("PAD_SW_SET");
    if (!sw_ok(st) || !sw_ok(raw) || n > 4096) return;
    if (!idle && !(list && *list)) return;

    if (idle) {
        for (id = 1; id < n; id++) {
            unsigned char *e = (unsigned char *)(unsigned long)(st + id * 32);
            e[24] = (unsigned char)sw_inactive_level(*(const unsigned *)(e + 8));
            ((unsigned char *)(unsigned long)raw)[id] = 0;
        }
    }
    for (p = list ? list : ""; *p; ) {
        unsigned v = 0;
        while (*p >= '0' && *p <= '9') v = v * 10 + (*p++ - '0');
        if (v && v < n) {
            unsigned char *e = (unsigned char *)(unsigned long)(st + v * 32);
            e[24] = (unsigned char)!sw_inactive_level(*(const unsigned *)(e + 8));
            ((unsigned char *)(unsigned long)raw)[v] = 1;
        }
        while (*p && (*p < '0' || *p > '9')) p++;
    }
}

/* ---- FINDING THE SWITCH TABLE WITHOUT BEING TOLD WHERE IT IS -------------
 *
 * SW_STRUCT is a Godzilla Pro 1.15.0 address and no other title keeps its
 * switch table anywhere near it. Reversing each new title by hand is the
 * obvious answer and the wrong one: the table has a SHAPE, and the shape is the
 * same in every title because the code that walks it is the same. Look for the
 * shape instead, and a title nobody has opened works on the first run.
 *
 * WHAT IT LOOKS LIKE. entry[] is an array of 32-byte records, one per switch,
 * and these are the fields this shim already relies on:
 *
 *     +8   ptr  -> a config object   (+20 switch number, +28 flags)
 *     +12  ptr  -> a name object     (+16 message row)
 *     +18  u16  bit within the node's input word, always < 64
 *     +20  u8   node id, always a board that is really on the bus
 *     +24  u8   the logical level, 0 or 1
 *
 * Two live pointers, a small bit, a small node and a boolean, repeating every
 * 32 bytes for as long as the machine has switches.
 *
 * THE CONFIRMATION IS NOT THE SEARCH, which is what makes this trustworthy
 * rather than merely plausible. A run of the right shape is necessary and not
 * sufficient, so a candidate must also satisfy two things a coincidence will
 * not: every (node, bit) pair in the run is DISTINCT - two switches cannot
 * share one input line - and the nodes form a small set of distinct boards
 * rather than 24 different ones. A random stretch of heap that happens to
 * validate field by field fails both.
 *
 * WHAT IT DOES WITH THE ANSWER is deliberately boring: it fills in two words of
 * its own and points SW_STRUCT and SW_COUNT at them. Everything downstream then
 * reads the table exactly as it always has, through the same two indirections,
 * and there is no second code path to keep in step.
 *
 * raw[] is NOT found this way - it is the game's debounced state array and only
 * the dump and force instruments use it - so it stays 0 and those two say so.
 * Switch INPUT needs only entry[] and the count.
 */
static int sw_find_done;

/* The by-shape switch search has run and found nothing usable, this many times.
 * ZERO on godzilla and on every title whose table IS found: godzilla's
 * configured address checks out in sw_find_maybe so sw_find_table is never
 * called, and a found table sets sw_find_done and stops the search. Non-zero
 * only on a title whose switch table cannot be found by shape - which is what
 * item 52's node-directory discovery fallback (nb_nodes_init) keys on. */
static unsigned sw_find_fails;

static int sw_ptr_ok(unsigned v)
{
    return v >= 0x8000u && v < 0xf0000000u
           && addr_readable((const void *)(unsigned long)v);
}

static int sw_entry_ok(const unsigned char *e)
{
    unsigned p8, p12, bit, node, lvl;
    if (!addr_readable(e) || !addr_readable(e + 28)) return 0;
    p8   = *(const unsigned *)(e + 8);
    p12  = *(const unsigned *)(e + 12);
    bit  = *(const unsigned short *)(e + 18);
    node = e[20];
    lvl  = e[24];
    if (!sw_ptr_ok(p8) || !sw_ptr_ok(p12)) return 0;
    return bit < 64 && node < 16 && lvl <= 1;
}

static unsigned sw_run_len(unsigned base, unsigned cap)
{
    unsigned k = 0;
    while (k < cap
           && sw_entry_ok((const unsigned char *)(unsigned long)(base + k * 32)))
        k++;
    return k;
}

/* Distinct (node, bit) pairs and a small set of boards - see the header. */
static int sw_run_consistent(unsigned base, unsigned n)
{
    unsigned char seen[16][8];
    unsigned nodes = 0, i, j;
    for (i = 0; i < 16; i++)
        for (j = 0; j < 8; j++) seen[i][j] = 0;
    for (i = 0; i < n; i++) {
        const unsigned char *e =
            (const unsigned char *)(unsigned long)(base + i * 32);
        unsigned bit = *(const unsigned short *)(e + 18), node = e[20];
        unsigned m = 1u << (bit & 7);
        if (seen[node][bit >> 3] & m) return 0;      /* two switches, one line */
        seen[node][bit >> 3] |= (unsigned char)m;
    }
    for (i = 0; i < 16; i++)
        for (j = 0; j < 8; j++)
            if (seen[i][j]) { nodes++; break; }
    return nodes >= 2 && nodes <= 10;
}

/* Walk /proc/self/maps and try every writable region: the table is heap and the
 * heap moves, so nothing here assumes an address. */
static int sw_find_table_scan(void)
{
    char buf[8192];
    int fd, n;
    int (*ro)(const char *, int, ...) = dlsym(RTLD_NEXT, "open");
    long (*rr)(int, void *, unsigned long) = dlsym(RTLD_NEXT, "read");
    int (*rc)(int) = dlsym(RTLD_NEXT, "close");
    unsigned best = 0, best_n = 0;
    /* The longest run seen at all, accepted or not. When nothing qualifies this
     * is the only thing that says WHY - too short, or shaped right but
     * inconsistent - and without it a title that fails here is a blank. */
    unsigned near = 0, near_n = 0;

    if (!ro || !rr) return 0;
    fd = ro("/proc/self/maps", 0, 0);
    if (fd < 0) return 0;
    sw_scan_fd = fd;      /* published so an aborted scan can close it */

    while ((n = (int)rr(fd, buf, sizeof buf - 1)) > 0) {
        char *line = buf, *end = buf + n;
        buf[n] = 0;
        while (line < end) {
            char *nl = line, *p = line;
            unsigned long lo = 0, hi = 0;
            while (nl < end && *nl != '\n') nl++;
            if (nl >= end) break;
            *nl = 0;
            while (*p && *p != '-') {
                int c = *p++;
                if (c >= '0' && c <= '9') c -= '0';
                else if (c >= 'a' && c <= 'f') c -= 'a' - 10;
                else break;
                lo = lo * 16 + (unsigned long)c;
            }
            if (*p == '-') {
                p++;
                while (*p && *p != ' ') {
                    int c = *p++;
                    if (c >= '0' && c <= '9') c -= '0';
                    else if (c >= 'a' && c <= 'f') c -= 'a' - 10;
                    else break;
                    hi = hi * 16 + (unsigned long)c;
                }
            }
            /* rw-, inside the guest's own range, and not enormous. */
            if (hi > lo && hi - lo < 0x4000000UL && lo >= 0x8000UL
                && hi < 0xf0000000UL && p[0] == ' ' && p[1] == 'r' && p[2] == 'w') {
                unsigned a;
                for (a = (unsigned)lo; a + 32 * 32 < (unsigned)hi; a += 4) {
                    unsigned len;
                    if (!sw_entry_ok((const unsigned char *)(unsigned long)a))
                        continue;
                    len = sw_run_len(a, 2048);
                    if (len > near_n) { near = a; near_n = len; }   /* diagnosis */
                    if (len >= 24 && sw_run_consistent(a, len) && len > best_n) {
                        best = a;
                        best_n = len;
                    }
                    a += len * 32;
                }
            }
            line = nl + 1;
        }
    }
    if (rc) rc(fd);
    sw_scan_fd = -1;

    if (best) {
        char m[160];
        /* entry[0] is a dummy the game skips (`for id = 1`), so the run found
         * here starts at what the game calls index 1. Step the base back one
         * record so the ids this shim reports are the game's own. */
        sw_shadow[0] = best - 32;
        sw_shadow[1] = 0;
        sw_shadow_count = best_n + 1;
        snprintf(m, sizeof m,
                 "[swfind] found the switch table: entry[] at 0x%08x, "
                 "%u switches\n", sw_shadow[0], sw_shadow_count);
        logmsg(m);
        sw_dump();          /* print it, so the find can be judged not trusted */
        return 1;
    }
    if (near_n) {
        static int said;
        if (!said) {
            char m[160];
            said = 1;
            snprintf(m, sizeof m,
                     "[swfind] no switch table yet. Longest run of the right "
                     "shape: %u records at 0x%08x (%s)\n", near_n, near,
                     near_n < 24 ? "too short"
                                 : "long enough but (node,bit) not distinct");
            logmsg(m);
        }
    }
    /* Searched and found nothing usable. item 52's discovery fallback counts
     * these: enough of them, with no table ever found, means this title has no
     * switch table to seed the node-bus discovery walk from. */
    sw_find_fails++;
    return 0;
}

/* The seam, now filled - see addr_readable's note for the whole history.
 * The scan runs with the page-granular probe cache armed and the fault guard
 * around it. A stale cached yes - a region the guest freed mid-scan - faults,
 * scan_guard_check() longjmps back here, and the abort is simply a failed
 * search this tick: fd closed, fail counted, retried on a later tick. Armed
 * around the call and dead outside it, so nothing else in the shim can ever
 * act on a scan-lifetime readability answer. With PAD_SEGV_HEADER=0 there is
 * no handler to land in, so the scan runs the old way: unguarded, uncached,
 * slow, safe. */
static int sw_find_table(void)
{
    int ret;

    if (!segv_guard_ready)
        return sw_find_table_scan();

    if (__sync_lock_test_and_set(&scan_guard_busy, 1))
        return 0;      /* another guarded scan is mid-flight; this tick is
                        * simply lost and the cadence asks again soon */
    pr_gen++;
    if (!pr_gen) pr_gen = 1;                    /* 0 means disarmed */
    if (sigsetjmp(sw_scan_env, 1) == 0) {
        sw_scan_tid = syscall(224);             /* arm - see scan_guard_check */
        ret = sw_find_table_scan();
    } else {
        char m[160];
        int (*rc)(int) = dlsym(RTLD_NEXT, "close");
        if (sw_scan_fd >= 0 && rc) rc(sw_scan_fd);
        sw_scan_fd = -1;
        snprintf(m, sizeof m,
                 "[swfind] scan aborted by a fault (pc=0x%lx addr=0x%lx) - a "
                 "region left while we walked it; counted as a failed "
                 "search\n",
                 (unsigned long)sw_scan_pc, (unsigned long)sw_scan_addr);
        logmsg(m);
        sw_find_fails++;
        ret = 0;
    }
    sw_scan_tid = 0;
    pr_gen = 0;
    __sync_lock_release(&scan_guard_busy);
    return ret;
}

/* The predicate both item 52 fallbacks key on - see its forward declaration.
 * `!sw_find_done` means no table has been found by ANY route (configured or by
 * shape), and `sw_find_fails >= 4` means the by-shape search has actually RUN
 * and failed several times, so this is "hopeless" rather than "not yet". A
 * title whose table resolves - godzilla via sw_configured_ok(), star_wars by
 * shape at ~27 s - can never satisfy it. */
static int sw_table_hopeless(void)
{
    return !sw_find_done && sw_find_fails >= 4;
}

/* ★ ITEM 52: THE FILE TABLE - the third route to a switch table, for a title
 * whose in-memory table cannot be found by shape. stranger_things is why: its
 * entries are 44 bytes with node and bit in a separate device table, so the
 * by-shape hunt (32-byte godzilla records) can never succeed - and without a
 * table sw_scan_bytes() answers every 0x11 with "no switch state", which is a
 * playfield with no switches and a keyboard wired to nothing. Measured
 * 2026-08-18: bus fully up (0x11 at 53 s, 0x40 coils at 30 s), plunge.py
 * pressed coin, start and both flippers, and NOT ONE [nbchg] line - every
 * injection died at this table's absence.
 *
 * The table has existed on the host since swelf.py: mktables.py reads it
 * straight out of the title's ELF (validated against David's photographed
 * TECH ALERTS numbers) and writes /dump/tables/<game>/switch_list.txt. This
 * loads that file into godzilla-SHAPED 32-byte entries - +8 cfg pointer,
 * +18 bit, +20 node, the three fields the reply builder and the discovery
 * seed read - and publishes them through the same sw_shadow seam a by-shape
 * find uses, so every consumer downstream is unchanged. Tried only at
 * sw_table_hopeless(), so godzilla (configured, tick 0) and any title whose
 * in-memory table is found can never reach it.
 *
 * Absent ids are POISONED (node 0xff, bit 0xffff), not zeroed: an all-zero
 * entry reads as node 0 bit 0, and a held id with no row would close DIP 1
 * in the cabinet word. cfg is per-entry so the dump's num column stays real;
 * +28 polarity is left clear (active low) uniformly, which is godzilla's
 * shape for 78 of 88 - if ST's optos ever prove to need per-device polarity
 * it belongs in the file, not in a constant here.
 *
 * NOT sw_dump()ed on install, deliberately: mktables.py PREFERS a log dump
 * over the ELF walk, and this table would dump with every name "?" - the
 * next regeneration would trade the ELF's real names for question marks.
 * The file came from the host; publishing it back at the host is circular.
 * One log line says what was loaded and from where. */
#define SW_FTAB_MAX 512
static unsigned char sw_ftab[SW_FTAB_MAX][32];
static unsigned char sw_fcfg[SW_FTAB_MAX][32];
static int sw_ftab_state;          /* 0 untried, -1 tried and refused */
static int sw_ftab_installed;      /* the discovery seed keys on this */

static int sw_file_table(void)
{
    typedef void *FILEP;
    FILEP (*ropen)(const char *, const char *);
    char *(*rgets)(char *, int, FILEP);
    int  (*rclose)(FILEP);
    FILEP f;
    char path[192], line[300], msg[240];
    const char *p, *g;
    unsigned maxid = 0, n = 0, i;

    if (sw_ftab_state) return 0;
    sw_ftab_state = -1;
    p = getenv("PAD_SW_TABLE");
    g = getenv("PAD_GAME");
    if (p && *p)
        snprintf(path, sizeof path, "%s", p);
    else if (g && *g)
        snprintf(path, sizeof path, "/dump/tables/%s/switch_list.txt", g);
    else
        return 0;
    ropen  = dlsym(RTLD_NEXT, "fopen");
    rgets  = dlsym(RTLD_NEXT, "fgets");
    rclose = dlsym(RTLD_NEXT, "fclose");
    if (!ropen || !rgets || !rclose) return 0;
    f = ropen(path, "r");
    if (!f) {
        snprintf(msg, sizeof msg, "[swfind] no by-shape table and no file "
                 "table (%.140s): the playfield stays switchless this run\n",
                 path);
        logmsg(msg);
        return 0;
    }
    for (i = 0; i < SW_FTAB_MAX; i++) {
        sw_ftab[i][18] = 0xff;             /* poisoned - see the header */
        sw_ftab[i][19] = 0xff;
        sw_ftab[i][20] = 0xff;
    }
    while (rgets(line, sizeof line, f)) {
        unsigned v[4], k = 0;
        const char *q = line;
        if (line[0] == '#') continue;
        while (k < 4) {
            unsigned val = 0;
            int any = 0;
            while (*q == ' ' || *q == '\t') q++;
            while (*q >= '0' && *q <= '9') {
                val = val * 10 + (unsigned)(*q++ - '0');
                any = 1;
            }
            if (!any) break;
            v[k++] = val;
        }
        /* id num node bit NAME... - the name stays in the file (see header) */
        if (k < 4 || v[0] == 0 || v[0] >= SW_FTAB_MAX || v[2] >= 64
            || v[3] >= 256)
            continue;
        *(unsigned short *)(sw_ftab[v[0]] + 18) = (unsigned short)v[3];
        sw_ftab[v[0]][20] = (unsigned char)v[2];
        *(unsigned *)(sw_ftab[v[0]] + 8) =
            (unsigned)(unsigned long)sw_fcfg[v[0]];
        *(unsigned short *)(sw_fcfg[v[0]] + 20) = (unsigned short)v[1];
        if (v[0] > maxid) maxid = v[0];
        n++;
    }
    rclose(f);
    if (n < 16) {   /* a handful of rows is a parse accident, not a table */
        snprintf(msg, sizeof msg, "[swfind] file table %.140s parsed to only "
                 "%u row(s) - not trusted, not installed\n", path, n);
        logmsg(msg);
        return 0;
    }
    sw_shadow[0] = (unsigned)(unsigned long)&sw_ftab[0][0];
    sw_shadow[1] = 0;
    sw_shadow_count = maxid + 1;
    sw_ftab_installed = 1;
    snprintf(msg, sizeof msg,
             "[swfind] switch table loaded from %.120s: %u switches, ids to "
             "%u (ELF-derived; the names live in the file)\n", path, n, maxid);
    logmsg(msg);
    return 1;
}

/* Try, at most every 256 bus writes, until it works: the table does not exist
 * yet at the first ask, and a scan of the heap is not free. */
/* Does the CONFIGURED address really point at a switch table in THIS title?
 * Mapped is not correct - see sw_struct_addr(). Re-asked rather than cached,
 * because the table does not exist yet at the first bus write. */
static int sw_configured_ok(void)
{
    unsigned a = a_sw_struct(), st;
    if (!a || !a_sw_count()) return 0;
    st = *(const unsigned *)(unsigned long)a;
    if (!sw_ok(st)) return 0;
    /* Entry 0 is a dummy, so check from entry 1, and ask for rather less than
     * the finder does - this is a confirmation, not a search. */
    return sw_run_len(st + 32, 64) >= 8;
}

/* THE TABLE IS PUBLISHED EITHER WAY, and it was not: this used to accept the
 * configured address and return in silence, so the dump below - the ONLY route
 * the switch list has out of the guest - ran for a title that had to be
 * searched for and never for one that did not.
 *
 * That inverted exactly the wrong way round. Godzilla Pro 1.15.0 is the title
 * every address in this file was read out of, so it is the one title that takes
 * this branch, and it was therefore the one title whose virtual playfield could
 * never gain a clickable switch: mktables.py builds switch_list.txt from
 * `[sw] --- switches:` in the run log, that line never appeared, and the window
 * said "clickable switches will appear on the next run" on every run forever.
 * Six titles on this disk had a switch table cached; Godzilla, the one the rig
 * was built on, did not.
 *
 * Dumping here costs one pass over the table, once per run. */
static void sw_find_maybe(void)
{
    static unsigned tick;
    unsigned t;
    if (sw_find_done) return;
    /* DENSE EARLY, SPARSE LATER - and the spacing is load-bearing, not taste.
     *
     * A flat `tick % 256` costs one table pass per 256 node-bus frames, which
     * is the right price for a search that usually succeeds. But the "there is
     * no table on this title" VERDICT needs four failed searches
     * (sw_table_hopeless), so a flat 256 put that verdict 1024 frames away -
     * MEASURED at 178.4 s on stranger_things, where the discovery schedule
     * then seeded at 178.4 s and the boards went found at 181 s.
     *
     * The game does not wait that long and never re-asks: 0x2059ac raises the
     * LOCATING screen after 300 ms of failed location and gives up re-checking
     * seconds later, and the only clear of that screen bit lives inside the
     * loop that exits. So for the whole window in which stranger_things is
     * asking, the shim was answering "the bus is empty", and by the time the
     * truth arrived nothing was listening. The verdict has to be reachable in
     * the same seconds the game spends asking.
     *
     * Four searches inside the first 32 frames, then the old 256 spacing. Same
     * number of passes, front-loaded onto the frames the game actually cares
     * about - those first frames ARE the bare-00 discovery walk. */
    t = tick++;
    /* Ticks 0, 2, 4, 6 rather than 0, 8, 16, 24. The FOURTH failure is what
     * sw_table_hopeless() waits for, and everything item 52 built on top of it -
     * the node-directory discovery seed, the cabinet at-rest word - cannot exist
     * before then. At every eighth bus write that verdict lands on TX #25, and
     * the game asks its first discovery question at TX #12: the answer was
     * always going to be "bus empty" no matter how good it was. At every second
     * it lands on TX #7, five frames before the question. Only affordable
     * because addr_readable() no longer costs a syscall per candidate; before
     * that fix this line would have made things worse, not better.
     *
     * ▼ (t & 1) WAS TRIED, BACKED OUT, AND IS NOW BACK, in that order. With
     * the page cache making each scan complete in milliseconds, four scans at
     * ticks 0/2/4/6 all land inside the first seconds of boot - exactly when
     * the guest allocates and frees scene memory hardest - and the first
     * attempt took a SIGSEGV in sw_entry_ok at 79 s that no pre-change run
     * had ever taken. That race is closed now, the only way it can be: the
     * scan runs under sw_find_table's fault guard, so a scan that steps on a
     * freed region aborts and counts as a failed search rather than killing
     * the run. The dense cadence is therefore safe again - and it is the
     * difference between the hopeless verdict landing on TX #7, five frames
     * BEFORE the game's first discovery question at TX #12, and landing
     * after the game has stopped listening. */
    if (t < 8 ? (t & 1) != 0 : (t % 256) != 0) return;
    if (sw_configured_ok()) {                               /* the known title */
        char m[160];
        sw_find_done = 1;
        snprintf(m, sizeof m,
                 "[swfind] the configured switch table checks out: entry[] at "
                 "0x%08x, %u switches\n", tread(SW_STRUCT), tread(SW_COUNT));
        logmsg(m);
        sw_dump();      /* publish it, exactly as a found table is published */
        return;
    }
    if (sw_find_table()) { sw_find_done = 1; return; }
    /* Hopeless by shape (four failed searches) - the file is the last route,
     * and it is tried exactly once (sw_ftab_state). */
    if (sw_table_hopeless() && sw_file_table()) sw_find_done = 1;
}

static void sw_dump(void)
{
    char line[300];
    unsigned st  = tread(SW_STRUCT);
    unsigned raw = tread_at(SW_STRUCT, 4);
    unsigned n   = tread(SW_COUNT);
    unsigned dn  = tread(DEV_COUNT);
    unsigned id;

    snprintf(line, sizeof line,
             "[sw] --- switches: count=%u entry[]=0x%08x raw[]=0x%08x ---\n",
             n, st, raw);
    logmsg(line);
    /* raw[] IS NOT REQUIRED. It used to be, and that silently emptied this
     * whole dump for a title found by sw_find_table(), which locates entry[]
     * and deliberately does not claim to know where the debounced state array
     * is. One missing column is not a reason to print nothing. */
    if (sw_ok(st) && n <= 4096) {
        for (id = 1; id < n; id++) {
            const unsigned char *e =
                (const unsigned char *)(unsigned long)(st + id * 32);
            unsigned cfg = *(const unsigned *)(e + 8);
            unsigned nameobj = *(const unsigned *)(e + 12);
            const char *nm = 0;
            unsigned num = 0, fl = 0;
            char rawtxt[8];
            if (sw_ok(cfg)) {
                num = *(const unsigned short *)(unsigned long)(cfg + 20);
                fl  = *(const unsigned short *)(unsigned long)(cfg + 28);
            }
            if (sw_ok(nameobj))
                nm = msg_row(*(const unsigned *)(unsigned long)(nameobj + 16));
            if (sw_ok(raw))
                snprintf(rawtxt, sizeof rawtxt, "%u",
                         ((const unsigned char *)(unsigned long)raw)[id]);
            else
                rawtxt[0] = '?', rawtxt[1] = 0;
            snprintf(line, sizeof line,
                     "[sw] id=%-3u num=%-4u node=%-2u bit=%-2u raw=%s logical=%u "
                     "flags=0x%04x %s\n",
                     id, num, e[20], *(const unsigned short *)(e + 18),
                     rawtxt, e[24], fl, nm ? nm : "?");
            logmsg(line);
        }
    }

    snprintf(line, sizeof line, "[dev] --- ball devices: count=%u ---\n", dn);
    logmsg(line);
    if (dn <= 256) {
        for (id = 1; id < dn; id++) {
            const unsigned char *ent =
                (const unsigned char *)(unsigned long)(DEV_TABLE + id * 40);
            unsigned obj = *(const unsigned *)ent;
            unsigned flags = 0;
            const char *nm = msg_row(*(const unsigned *)(ent + 32));
            if (sw_ok(obj))
                flags = *(const unsigned short *)(unsigned long)(obj + 20);
            snprintf(line, sizeof line,
                     "[dev] %-2u obj=0x%08x flags=0x%04x%s %s\n",
                     id, obj, flags, (flags & 1) ? "  MALFUNCTION" : "",
                     nm ? nm : "?");
            logmsg(line);
        }
    }
}

/* PAD_SW_PRESS=<id>[,<id>...] - actually PRESS switches, through the game's own
 * input entry point.
 *
 * WRITING THE STATE ARRAYS DOES NOTHING, and that cost a run to learn. The
 * input-side producer is:
 *
 *     0x1da600(id, value)
 *         0x1e6e6c(id, value)          raw[id] = value, under mutex 0x7aa99c
 *         if (0x1e6bdc(id))            per-switch gate: [[entry+12]+8] != 0
 *             0x45feb8(id, value)      set/clear bit (id&15) of the packed
 *                                      bitmap at 0x7e29ec + 0x60 + (id>>4)*2
 *
 * Its only two callers are 0x1dad8c and 0x1db0c4, so this is the seam the real
 * node bus input arrives through, and calling it from the bus service thread
 * delivers input the same way the machine would.
 *
 * THIS IS STILL NOT ENOUGH, and the reason is recorded rather than guessed:
 * 0x45feb8 is a BITMAP SETTER, not an event dispatch - an earlier version of
 * this comment called it one, which was wrong. So 0x1da600 updates two of the
 * THREE switch representations and notifies nobody; it does not touch
 * entry[+24], the electrical level 0x1e6d90 reads. Pressing Service Select
 * (id 25) through it produced no visible reaction. What turns a state change
 * into a game reaction is the open question - see the handoff.
 *
 * Each id is pressed for PRESS_HOLD samples and released, one after another,
 * so the game sees a real edge pair rather than a level held forever.
 */
#define SW_INPUT  0x1da600u
#define PRESS_HOLD  16          /* samples held down, ~200 ms at ~80/s        */
#define PRESS_GAP  120          /* samples between presses, ~1.5 s           */

static void sw_press(void)
{
    static char *list = (char *)-1;
    static unsigned n, start;
    void (*input)(unsigned, unsigned) =
        (void (*)(unsigned, unsigned))(unsigned long)SW_INPUT;
    char *p;
    unsigned slot, k, i = 0;

    if (list == (char *)-1) {
        list = getenv("PAD_SW_PRESS");
        start = 0;
        {   char *q = getenv("PAD_SW_PRESS_AT");
            while (q && *q >= '0' && *q <= '9') start = start * 10 + (*q++ - '0');
            if (!start) start = 2400;      /* ~30 s in: let the boot settle   */
        }
    }
    if (!list || !*list) return;
    if (++n < start) return;
    slot = (n - start) / PRESS_GAP;
    k    = (n - start) % PRESS_GAP;
    if (k != 0 && k != PRESS_HOLD) return;

    for (p = list; *p; i++) {
        unsigned id = 0;
        while (*p >= '0' && *p <= '9') id = id * 10 + (*p++ - '0');
        while (*p && (*p < '0' || *p > '9')) p++;
        if (i != slot || !id) continue;
        {
            char line[120];
            snprintf(line, sizeof line, "[sw] %s switch %u via 0x%x\n",
                     k ? "RELEASE" : "PRESS  ", id, SW_INPUT);
            logmsg(line);
        }
        input(id, k ? 0u : 1u);
        return;
    }
}

/* Report the step that just finished, then advance. Reporting BEFORE the
 * advance is the whole correctness argument: the switch table reflects the bit
 * that was held, not the one about to be set. */
static void swwalk_tick(void)
{
    static unsigned n, started;
    char line[400];
    unsigned st, id, cnt, k;
    if (!swwalk_on()) return;
    if (++n < 2400) return;                 /* let the boot settle first */
    if (!started) { started = 1; n = 2400; }
    if ((n - 2400) % (unsigned)swwalk_hold) return;

    st = tread(SW_STRUCT);
    cnt = tread(SW_COUNT);
    if (sw_ok(st) && cnt <= 4096 && swwalk_step / 32 < SWWALK_NODES) {
        static unsigned char prev[512];
        static int primed;
        if (cnt > 512) cnt = 512;
        k = snprintf(line, sizeof line, "[swmap] node=%-2u bit=%-2u ->",
                     swwalk_nodes[swwalk_step / 32], swwalk_step % 32);
        /* DIFFERENTIAL, and it has to be. An absolute "which switches are
         * active" reading is useless here: switches the bus never writes keep
         * entry[+24] at 0, and for the 78 active-low ones that reads as
         * PRESSED, so the first version of this sweep reported ids 17..33 -
         * DIPs and service buttons, which are not on any node board - under
         * every single bit. Report only what THIS step changed. */
        for (id = 1; id < cnt && k < (unsigned)sizeof line - 10; id++) {
            const unsigned char *e =
                (const unsigned char *)(unsigned long)(st + id * 32);
            unsigned cfg = *(const unsigned *)(e + 8);
            unsigned char cur = e[24];
            if (primed && cur != prev[id])
                k += snprintf(line + k, sizeof line - k, " %c%u",
                              cur != (unsigned char)sw_inactive_level(cfg)
                                  ? '+' : '-', id);
            prev[id] = cur;
        }
        if (!primed) { primed = 1; k += snprintf(line + k, sizeof line - k, " (baseline)"); }
        snprintf(line + k, sizeof line - k, "\n");
        logmsg(line);
    }
    swwalk_step++;
}

/* ======================================================================
 * THE REAL SWITCH INPUT PATH: node bus command 0x11
 *
 * The `ff` probe is NOT it, and all eight of its callers now say so. Five
 * (0x1d619c 0x1d62a8 0x1d6370 0x1d6478 0x1d6590) are inside 0x1d6184, the node
 * board FLASH PROGRAMMER, which polls bit 7 of the reply's second word as a
 * "busy" flag while it erases and writes 96 sectors. Two (0x1d7630 0x1d7730)
 * are inside 0x1d734c, the bus enumeration, and both do only
 *     ldr r3,[reply+4]; eor r3,#0x80000; ubfx r3,#19,#1; strb r3,[0x7a908c+node+276]
 * i.e. ONE gate bit per node. The eighth, 0x1d8230, is the service loop's fault
 * read. Filling the `ff` reply moved 53 switches because those bits overlap the
 * fault mask - a fault response, exactly as the handoff warned.
 *
 * The actual chain, read end to end:
 *
 *   0x1d7d88  node service loop, one board per pass
 *     -> 0x1d6d94(node, 0)
 *          0x59f034(node, buf8)  -> 0x59ef60: sends { 0x80|node, 01, 11, 0a },
 *                                   10-byte reply; bytes 0..7 are the SWITCH
 *                                   BITS, bytes 8..9 a u16 extra
 *          gate: 0x7a908c[276 + node] must be non-zero  (set from `ff` bit 19,
 *                inverted - so an all-zero `ff` reply leaves it ENABLED)
 *       -> 0x1e78f4(node, buf8)   distribute
 *       -> 0x1d54b8(node, buf8, 0)
 *
 * 0x1e78f4 XORs the 8 new bytes against NodeRec.cur[8], and for every bit that
 * CHANGED looks up NodeRec.map[bit] to get a switch id, bumps entry[+22] and
 * links the entry onto a pending list at 0x7aa9b8. 0x1e7540 drains that list
 * and is what finally writes the electrical level:
 *
 *     level = (NodeRec.cur[bit>>3] >> (bit&7)) & 1
 *     if ((entry[+22] & 1) == 0) level ^= 1        // replays fast edges
 *     entry[+24] = level
 *
 * NodeRec is 160 bytes, array at 0x7a958c + 16, indexed by node id:
 *     +0 next   +4 board obj   +8 switch list   +12 prev[8]   +20 cur[8]
 *     +28 u16 map[64]   +156 queued
 * (node 0's first 12 bytes are the subsystem header - entries at +0, raw at +4 -
 * because nodes[] starts at +16 and the first 12 bytes of each record are unused.
 * That is why 0x7a958c reads as both a struct and an array base.)
 *
 * We do not need map[] at all: every switch entry carries its own coordinates.
 *     entry[+18]  u16  BIT number within the node   (0..63)
 *     entry[+20]  u8   NODE id
 *
 * Obfuscation: 0x59ef60 XORs the reply with a rotating key. The key is in the
 * REQUEST, so we never have to find it in memory - request[1]==2 means keyed
 * with request[3], request[1]==1 means plain. Read it off the wire.
 *
 * TWO THINGS BLOCK A CHANGE in 0x1e78f4 and both are ours to avoid:
 *     entry[+26] != 0   an inhibit byte
 *     raw[id]    != 0   PAD_SW_SET writes raw[], so PAD_SW_SET actively
 *                       SUPPRESSES real scan input. Do not combine them.
 * ====================================================================== */
#define SW_NODEREC(n)  (SW_STRUCT + 16u + (n) * 160u)
#define NB_GATE   0x7a908cu     /* +276+node = per-node scan enable          */

/* THE ONLY WAY TO REACH A NODE RECORD, and it can refuse.
 *
 * SW_NODEREC() is an offset from the switch STRUCT, and sw_struct_addr()
 * returns `&sw_shadow[0]` when the table was found by shape instead of
 * configured - an EIGHT-BYTE array in the shim's own .bss standing in for a
 * struct that does not exist. SW_NODEREC(0) is already 16 bytes past the end
 * of it, so anything read or written through it lands on whatever .bss
 * happens to follow sw_shadow.
 *
 * PAD-102 IS THAT WRITE. A user's godzilla_le 1.16 died four seconds into
 * every boot; the guest fault was our own doing, and this is the origin.
 * sw_prime() splats an eight-byte at-rest word into rec[12..19] and rec[20..27]
 * - the same eight bytes twice, eight bytes apart. Under a shadow that is
 * `&sw_shadow[0] + 28` and `+36`, which in the build that shipped it were
 * hwshim's own game_segv_fn and real_sigaction. The word is
 * `{0xff,0x0f,0x0f,0,0,0,0,0}` = {0x000f0fff, 0}, so real_sigaction became
 * 0x000f0fff - an odd address inside the GAME's text - and the tail call at
 * the foot of shim_sigaction `bx`ed to it, flipping the CPU into Thumb and
 * decoding the game's ARM text as Thumb until it stored into read-only memory.
 * Measured, not deduced: sw_shadow at module 0x200ac in that build, +28 =
 * 0x200c8 and +36 = 0x200d0, which are exactly the two guest addresses
 * (0x408610c8 / 0x408610d0) found corrupt under gdb.
 *
 * sw_prime() had a guard - `sw_ok(tread(SW_STRUCT))` - and it passed, because
 * under a shadow that reads sw_shadow[0], a perfectly valid entry[] pointer.
 * Validity is not the question; WHAT IT IS is. The [swread] path already knew
 * (`have_rec = !sw_shadow[0]`, and see its comment) and declined to read. It
 * was the only one of three users that did. So the check lives here now, once,
 * and every user goes through it - a fourth user cannot reintroduce this by
 * forgetting, because there is nothing to forget.
 *
 * Returns 0 when there is no real node record, and 0 is not "no switches":
 * the shadow's entry[] still works and every caller has a fallback. */
static unsigned char *sw_noderec(unsigned node)
{
    if (sw_shadow[0]) return 0;      /* a shadow is entry[], never a struct */
    if (node >= 32) return 0;
    if (!sw_ok(tread(SW_STRUCT))) return 0;
    return (unsigned char *)(unsigned long)SW_NODEREC(node);
}

/* Ids held ACTIVE right now: PAD_SW_HOLD plus whatever the tap sequence has
 * pressed. Byte per id. 128 was "more than the 88 this machine has" - but an
 * id is the TITLE'S table index and munsters/sword_of_rage index their whole
 * cabinet past 190 (door 198/201, trough 234..240), so 128 silently dropped
 * every one of their rows in sw_rest_resolve's guard (item 73's review
 * caught it). 256 = PADSW_MAX_ID, the shm held[] bound; every use is
 * sizeof-checked so this is the only line that names the size. */
static unsigned char sw_active[256];
static int sw_scan_on = -1;

/* The level the shim put on the wire for each id on the last word it built.
 * PAD_SW_PEND prints this next to the bit the game recorded in NodeRec.cur[],
 * and the two disagreeing is the signature of a reply-decode bug - which is
 * exactly how the XOR key was caught. */
static unsigned char sw_sent[256];


static int sw_scan_enabled(void)
{
    if (sw_scan_on == -1) {
        char *q = getenv("PAD_SW_SCAN");
        sw_scan_on = !(q && *q == '0');     /* default ON once built */
    }
    return sw_scan_on;
}

/* A MACHINE AT REST, and it is not cosmetic - it gates node bus bring-up.
 *
 * 0x446824 runs once from the boot chain (0x4f0910), reads the COIN DOOR
 * interlock with 0x5a9e50(23), and latches the answer into [0x706464].
 * Everything in bring-up hangs off that word: 0x1d6fb8 waits up to SIXTY
 * SECONDS for it (0x1d6fdc, r4 = 60000 counted down 100 ms at a time) and
 * bring-up's retry loop can enter that wait five times, so a door the game
 * believes is open costs up to five minutes before the service loop starts.
 * No service loop means no `ff`, so the per-node scan gate is never written,
 * so no 0x11 is ever sent and the playfield is dead for the whole run.
 *
 * That was the intermittent bring-up stall. It looked random because it is a
 * race: 0x446824 latches the door at one instant during boot, and whether the
 * shim had already filled the cabinet word by then decided the answer. The
 * screen said so all along - a stalled run draws `* 48V DISABLED *` - and it
 * got dismissed as normal for a measurement run.
 *
 * padglhost has always defaulted these ON (its `toggle` bindings: switch 33
 * coin door, 66..71 six balls in the trough), which is why watch.sh never hit
 * this and nbrun.sh hit it half the time. The default belongs HERE so every
 * run starts from the same machine, keyboard or not.
 *
 * Skipped when PAD_SW_SHM is set: the host then owns the latching switches and
 * forcing them here would make `C` unable to open the door again. PAD_SW_REST=0
 * disables it outright, which is how to reproduce the stall on purpose. */
static const unsigned char sw_rest_ids[] = { 33, 66, 67, 68, 69, 70, 71 };
static int sw_rest_on;   /* the set is wanted at all (PAD_SW_REST != 0) */

/* ★ ITEM 27: THE REST SET'S TROUGH IDS ARE PER TITLE, and this table was the
 * FOURTH copy of Godzilla's numbers to be found holding a wrong switch (after
 * plunge.py, padglhost's binds[], and nodecensus's case). It is also the one
 * that mattered most: the game decides during BOOT whether its ball devices
 * have their balls - before padglhost's window exists, which is the exact
 * window sw_rest_pending() covers - so on jaws_le the trough device was told
 * Godzilla's 66..71 were closed (its TROUGH JAM plus five phantoms) while its
 * real trough 60..65 read empty. The device model bakes there: a trough
 * filled correctly LATER changes nothing, Start finds a ball-less (and
 * jam-flagged) trough device and is refused without so much as a ball
 * search - measured 2026-08-10, CREDITS 1 on the game's own screen, Start
 * delivered on its own scan, no eject, no LOCATING PINBALLS.
 *
 * Resolution is by NAME from the derived table the guest can already see at
 * /dump/tables/$PAD_GAME/switch_list.txt (mktables writes it before the
 * guest starts; /dump is bound into the pivot). No file, or no PAD_GAME,
 * keeps the compiled Godzilla ids: exactly the old behaviour.
 *
 * ★ ITEM 73: THE DOOR RESOLVES TOO, BY WIRE. "The door stays 33 - a
 * platform switch, identical on every title measured" was true of the
 * WIRE (node 0 bit 23 on all 29 derived lists) and false of the ID, which
 * is a table index: 34 on aerosmith/avengers, 36 on batman, 198/201 on
 * munsters/sword_of_rage. Holding id 33 on those titles holds some other
 * switch while the interlock bit the game latches during bring-up
 * (0x5a9e50(23), the sixty-second stall above) is only covered by the
 * synthetic at-rest word for as long as no table has resolved. So the door
 * takes the id its (node,bit) = (0,23) has in the title's own list; the
 * name is not used because five titles' lists are all-'?'. */
extern long read(int, void *, unsigned long);   /* self-interposed; unknown
                                                 * fds pass through, same as
                                                 * open/close in the LED
                                                 * block (declared there too,
                                                 * which is below this use) */
extern int open(const char *, int, int);
extern int close(int);
static unsigned char sw_rest_set[8];
static unsigned sw_rest_n;

/* PAD-619: the id the RUNNING game's own table gives a wire, or `fallback`
 * when the table is not readable or has no such wire. A list read out of the
 * binary may number the switches another way than the game does (Aerosmith
 * 1.16: 93 of 93 ids moved, Star Wars LE 1.30: 70 of 103) until mktables
 * replaces it with this run's own dump - and the at-rest set is read before
 * that, so it goes by wire, which both numberings agree on. */
static unsigned sw_live_by_wire(unsigned node, unsigned bit, unsigned fallback)
{
    unsigned st, n, id;
    if (!SW_STRUCT || !SW_COUNT) return fallback;
    st = tread(SW_STRUCT);
    n  = tread(SW_COUNT);
    if (!sw_ok(st) || n > 4096) return fallback;
    for (id = 1; id < n && id < 256; id++) {
        const unsigned char *e = (const unsigned char *)(unsigned long)(st + id * 32);
        if (e[20] == node && *(const unsigned short *)(e + 18) == bit) return id;
    }
    return fallback;
}

static void sw_rest_resolve(void)
{
    static char buf[16384];
    static int done;
    const char *game;
    char path[256];
    long n;
    int fd, got = 0;
    unsigned i;
    char *p, *e;

    if (done) return;
    done = 1;
    for (i = 0; i < sizeof sw_rest_ids; i++) sw_rest_set[i] = sw_rest_ids[i];
    sw_rest_n = sizeof sw_rest_ids;

    game = getenv("PAD_GAME");
    if (!game || !*game) return;
    snprintf(path, sizeof path, "/dump/tables/%s/switch_list.txt", game);
    fd = open(path, 0 /*O_RDONLY*/, 0);
    if (fd < 0) return;
    n = read(fd, buf, sizeof buf - 1);
    close(fd);
    if (n <= 0) return;
    buf[n] = 0;

    /* Lines are `id num node bit NAME...`; find TROUGH 1..6 by name, case-
     * insensitively, taking the id from the front of that line - and the
     * door by wire, (node,bit) == (0,23) (item 73). */
    sw_rest_n = 1;                     /* slot 0 = the door, 33 until found */
    for (p = buf; *p; p = e) {
        unsigned id = 0, t, f;
        unsigned num[3] = { 0, 0, 0 }; /* num, node, bit */
        int seen[3] = { 0, 0, 0 };
        char *q = p;
        for (e = p; *e && *e != '\n'; e++) ;
        if (*e) e++;
        if (*q == '#') continue;
        while (*q >= '0' && *q <= '9') id = id * 10 + (unsigned)(*q++ - '0');
        if (!id || id >= sizeof sw_active) continue;
        for (f = 0; f < 3; f++) {
            while (*q == ' ' || *q == '\t') q++;
            while (*q >= '0' && *q <= '9') {
                num[f] = num[f] * 10 + (unsigned)(*q++ - '0');
                seen[f] = 1;
            }
            if (!seen[f]) break;
        }
        if (seen[1] && seen[2] && num[1] == 0 && num[2] == 23) {
            sw_rest_set[0] = (unsigned char)sw_live_by_wire(0, 23, id);   /* the door, per title */
            continue;
        }
        for (; q < e - 8; q++) {
            if ((q[0] == 'T' || q[0] == 't') &&
                (q[1] == 'R' || q[1] == 'r') &&
                (q[2] == 'O' || q[2] == 'o') &&
                (q[3] == 'U' || q[3] == 'u') &&
                (q[4] == 'G' || q[4] == 'g') &&
                (q[5] == 'H' || q[5] == 'h') && q[6] == ' ' &&
                q[7] >= '1' && q[7] <= '6' &&
                (q[8] == '\n' || q[8] == '\r' || q[8] == 0 || q[8] == ' ')) {
                t = (unsigned)(q[7] - '0');
                if (sw_rest_n < sizeof sw_rest_set && t) {
                    unsigned live = seen[1] && seen[2] ? sw_live_by_wire(num[1], num[2], id) : id;
                    sw_rest_set[sw_rest_n++] = (unsigned char)(live < sizeof sw_active ? live : id);
                    got++;
                }
                break;
            }
        }
    }
    if (got) {
        char m[128];
        int  o = 0;
        o = snprintf(m, sizeof m, "[swrest] trough resolved for %s:", game);
        for (i = 1; i < sw_rest_n && o < (int)sizeof m - 8; i++)
            o += snprintf(m + o, sizeof m - (unsigned)o, " %u", sw_rest_set[i]);
        snprintf(m + o, sizeof m - (unsigned)o, "\n");
        logmsg(m);
    } else {
        /* a list with no TROUGH rows: keep Godzilla's TROUGH ids, but say
         * so. The door slot is NOT reset - its wire resolution above stands
         * whatever the trough names look like (item 73). */
        for (i = 1; i < sizeof sw_rest_ids; i++)
            sw_rest_set[i] = sw_rest_ids[i];
        sw_rest_n = sizeof sw_rest_ids;
        logmsg("[swrest] no TROUGH rows in the switch list; "
               "trough rest set stays Godzilla's\n");
    }
    if (sw_rest_set[0] != sw_rest_ids[0]) {
        char m[96];
        snprintf(m, sizeof m, "[swrest] door resolved for %s: id %u "
                 "(node 0 bit 23), not 33\n", game, sw_rest_set[0]);
        logmsg(m);
    }
}

static void sw_hold_init(void)
{
    static int done;
    char *p;
    unsigned i;
    if (done) return;
    done = 1;
    sw_rest_resolve();
    p = getenv("PAD_SW_REST");
    sw_rest_on = !(p && *p == '0');
    if (!(p && *p == '0') && !getenv("PAD_SW_SHM")) {
        for (i = 0; i < sw_rest_n; i++)
            sw_active[sw_rest_set[i]] = 1;
        logmsg("[swrest] machine at rest: coin door shut, balls in trough\n");
    }
    p = getenv("PAD_SW_HOLD");
    while (p && *p) {
        unsigned id = 0;
        while (*p >= '0' && *p <= '9') id = id * 10 + (unsigned)(*p++ - '0');
        if (id && id < sizeof sw_active) sw_active[id] = 1;
        while (*p && (*p < '0' || *p > '9')) p++;
    }
    sw_gen++;
}

/* Build node `nid`'s 8 scan bytes from the live switch table. Every switch on
 * that node contributes its own bit at its own coordinates; an id in
 * sw_active[] gets the ACTIVE level, everything else the honest resting level.
 * A switch the table does not place on this node contributes nothing, so a bit
 * with no switch behind it stays 0 and 0x1e78f4 discards it (map[bit] == 0). */
/* Write the same 8 bytes into the node's own board mirror, so the FIRST reply
 * of a run does not read as 64 simultaneous switch changes.
 *
 * Measured: the first 0x11 for nodes 1/8/9 lands ~35 s in (the boards are not
 * enabled before that), and it flipped 27 playfield switches - Start Button,
 * both flipper buttons, Tilt Pendulum, the coin switches - to MADE and left
 * them there. They stayed wrong because of the replay rule in 0x1e7540:
 *     level = cur[bit>>3] >> (bit&7) & 1 ;  if ((entry[+22] & 1) == 0) level ^= 1
 * Switches whose change got deferred once were counted twice, landed on an even
 * count, and were stored inverted. The phantom Start/flipper presses that
 * followed are what was walking the operator menu cursor around on its own.
 *
 * Priming is the honest fix rather than a mask: NodeRec.cur[] IS the mirror of
 * what the board last reported, and at power-on the host and the board agree by
 * definition. Only genuine later changes then produce edges. */
/* ---- THE NODE SERVICE SCHEDULE -----------------------------------------
 *
 * `00` - a single unaddressed zero byte - is the bus master asking WHICH NODE
 * WANTS SERVICING. 0x59ef30 sends it and returns reply[0]; 0x1d7d88 then
 * services that node and asks again, looping while the answer is non-zero:
 *
 *     1d7d98  bl 0x59ef30            ; r4 = next node
 *     1d7dc0  cmp r4, #0 ; bne ...   ; non-zero -> playfield path
 *     1d7e7c  bl 0x1d6d94(r4)        ; <- the 0x11 SWITCH SCAN happens here
 *     1d7e5c  cmp r4, #0 ; bne 1d7d98
 *
 * The shim answered that poll with zeros, so the answer was always node 0. The
 * loop therefore serviced the cabinet and returned, every single time, and the
 * playfield was scanned exactly once per run - during enumeration, by a
 * different caller. Six 0x11 requests in 130 s against 5166 polls.
 *
 * That is a fidelity bug in the shim, not a gate in the game: on a real machine
 * the netbridge names a board that has input pending. Answering with a real
 * schedule is what turns the playfield from a one-shot snapshot into a live
 * scan.
 *
 * ZERO MUST COME UP REGULARLY. The loop only exits when the answer is 0 (or the
 * exchange fails), so a schedule that never returns 0 spins 0x1d7d88 forever
 * inside the guest - the exact runaway this rig must not create. Alternating
 * "one playfield node, then 0" is both the safe shape and the natural one: it
 * matches one outer invocation of the loop, and it keeps the cabinet buttons
 * responsive because 0 comes up every other poll.
 *
 * The node list is read from the game's own switch table rather than hardcoded,
 * so this works for any title: entry[+20] is the node each switch lives on.
 */
static unsigned char nb_nodes[16];
static int nb_nnodes = -1;

/* ★ ITEM 52: THE PRIORITY LANE. `nb_news[node]` is set by the switch merge
 * the instant a switch on that node moves and cleared when that node's 0x11
 * scan is answered; nb_next_node() names news-bearing nodes at the HEAD of
 * every service cycle. See the long comment on nb_next_node's lane. */
static volatile unsigned char nb_news[64];
static int nb_lane_on = -1;                    /* PAD_NB_LANE=0 disables */

/* Is `node` in PAD_NB_SILENT? One definition, because the node-bus RX handler
 * (shim_read) tests the same list to refuse an addressed reply, and item 52's
 * node-directory discovery fallback (nb_nodes_init) must not seed a node the
 * machine does not have - two places, one fact. The list is a comma/space
 * separated set of decimal ids; empty or unset means nothing is silenced. */
static int nb_is_silent(unsigned node)
{
    static const char *silent = (const char *)-1;
    const char *s;
    if (silent == (const char *)-1) silent = getenv("PAD_NB_SILENT");
    if (!silent) return 0;
    for (s = silent; *s; ) {
        unsigned v = 0;
        int any = 0;
        while (*s >= '0' && *s <= '9') { v = v * 10 + (unsigned)(*s++ - '0'); any = 1; }
        if (any && v == node) return 1;
        if (*s) s++;
    }
    return 0;
}

/* Does a SILENCED node still answer the `ff` status poll (item 52's
 * "silent for identity, present for status" carve-out)? PER NODE now, because
 * the global carve-out turned out to hold godzilla_le's whole boot hostage:
 *
 * MEASURED 2026-08-22 on the Heisei card (godzilla_le, node 2 silenced by the
 * census): with every silenced node answering `ff`, bring-up re-probed node
 * 2's identity in 90-probe bursts every ~15 s until t=100.4 s - 1530 refusals
 * in all - and the attract light show (and with it the playfield's LED block,
 * autoattract's `past` signal, everything) waited on the last burst. Item 17's
 * run 12, taken BEFORE the carve-out existed, is the control: "every
 * [nbsilent] train sits in the first 20 s". A board that answers status but
 * refuses identity reads as alive-but-unidentified, and the game keeps trying
 * to identify it; a board that answers nothing is written off at the first
 * storm's end, which is what a real absent board looks like and is the whole
 * point of the silence. So total silence is again the default, and the
 * carve-out applies only where its benefit was actually measured: the
 * OPTIONAL node4-class boards on stranger_things' coil/switch service path,
 * whose refused `ff` cost every service pass ~3.3 s (item 52).
 *
 * PAD_NB_SILENT_FF: a comma/space list of node ids = answer `ff` on exactly
 * those silenced nodes (watch.sh computes it from nodecensus.py, the same
 * place the silence list comes from); "0" = none, the pre-item-52 total
 * silence; "1" or unset = every silenced node, item 52's original shape, kept
 * as the A/B knob. Node ids 0 and 1 are the CPU bridge and the cabinet board,
 * never silenced, so the two flag values collide with no real list. */
static int nb_silent_ff(unsigned node)
{
    static const char *ff = (const char *)-1;
    const char *s;
    if (ff == (const char *)-1) ff = getenv("PAD_NB_SILENT_FF");
    if (!ff || !*ff || (ff[0] == '1' && !ff[1])) return 1;
    if (ff[0] == '0' && !ff[1]) return 0;
    for (s = ff; *s; ) {
        unsigned v = 0;
        int any = 0;
        while (*s >= '0' && *s <= '9') { v = v * 10 + (unsigned)(*s++ - '0'); any = 1; }
        if (any && v == node) return 1;
        if (*s) s++;
    }
    return 0;
}

static void nb_nodes_add(unsigned node, const char *src)
{
    char b[96];
    int i;
    if (!node || nb_nnodes < 0) return;
    if (nb_nnodes >= (int)sizeof nb_nodes) return;
    for (i = 0; i < nb_nnodes; i++) if (nb_nodes[i] == node) return;
    nb_nodes[nb_nnodes++] = (unsigned char)node;
    snprintf(b, sizeof b, "[nbsched] + node %u (%s)\n", node, src);
    logmsg(b);
}

/* THE SWITCH TABLE IS NOT THE WHOLE BUS, and believing it was cost ~25 s on
 * every single boot.
 *
 * nb_nodes_init() below derives the service schedule from the game's switch
 * table, one entry per switch, `entry[+20]` naming its node. That is a good
 * title-independent trick and it finds every board that carries a switch - on a
 * Godzilla Pro, nodes 4, 1, 8 and 9. It cannot find a board that carries none.
 *
 * The three LED boards - 7, 12 and 14 - carry no switches, so they were never
 * named by the `00` poll, so the service loop at 0x1d7d88 never serviced them,
 * so `0x1d8314` never set their `board[+4]` bit 1. That bit is a live ~10 Hz
 * "answered its last poll" heartbeat, and the Tech Alerts provider 0x39c6b8
 * only suppresses a board when `(flags & 3) == 3`. Three boards permanently
 * short of bit 1 means three permanent `Check Node Board N : Not Responding`
 * lines, and the game will not leave Tech Alerts while an alert is live.
 *
 * Measured: slots 7/12/14 sat at `flags=00000001` from 12.2 s and only reached
 * `00000003` at 35.3 s, by some slower path - and 35.3 s is exactly when a
 * Service Back hold started being accepted. That is the whole wait.
 *
 * So also take every board the GAME itself has registered. Two filters, and the
 * second one matters:
 *   - `[+12]` non-zero - the slot is in use at all.
 *   - `[+144]` non-zero - the board has devices assigned to it in the game's own
 *     static configuration. THIS IS WHAT KEEPS NODE 2 OUT. Node 2 is not fitted
 *     on a Godzilla Pro, its `[+144]` is 0, and servicing it would put the shim
 *     straight back into answering for an address the machine does not have -
 *     the exact fidelity bug PAD_NB_SILENT=2 exists to fix.
 *
 * Re-scanned rather than latched, because boards register over the first few
 * seconds and a one-shot scan at first use finds an empty table.
 * PAD_NB_SCHED_BOARDS=0 turns it off for an A/B. */
static void nb_nodes_add_boards(void)
{
    static int on = -1;
    unsigned id;
    if (on == -1) { char *q = getenv("PAD_NB_SCHED_BOARDS"); on = !(q && *q == '0'); }
    if (!on || nb_nnodes < 0) return;
    /* NB_OBJS is a Godzilla address; without it there is no board table to
     * scan and this must do nothing rather than walk from 0.
     *
     * ...EXCEPT when the by-shape scan has GIVEN UP, which is a different
     * fact: on such a title (dense, not self-labelling - stranger_things,
     * and now dungeons_and_dragons_le 1.00) there is no board table to take
     * boards from, and the LED-only boards the switch table cannot name are
     * stranded out of the `00`-poll rotation for the whole run. MEASURED
     * 2026-08-27 on dungeons_and_dragons_le: schedule stayed {4 1 8 9 10 12},
     * the discovery walk was never told about the directory's 2/7/14, and
     * node 2 sat at "Check Node Board 2 : Not Registered" on Tech Alerts -
     * which is the alert class that blocks game start, so Start was handed
     * to the game ([nbchg] showed the node-1 word flip) and refused. Same
     * chicken-and-egg the ST fallback in nb_nodes_init() breaks for a title
     * with no switch table at all; this breaks it for a title whose switch
     * table DID resolve from game memory, where that fallback is
     * deliberately unreachable. The directory minus the census silence is
     * exactly the set the machine really has. */
    if (!NB_OBJS) {
        if (nb_objs_gave_up) {
            nb_fident_load();
            for (id = 1; id < 64; id++)
                if (nb_fident_have[id] && !nb_is_silent(id))
                    nb_nodes_add(id, "node directory - no board array");
        }
        return;
    }
    for (id = 1; id < 32; id++) {
        const unsigned char *o =
            (const unsigned char *)(unsigned long)(NB_OBJS + id * NB_OBJ_SZ);
        if (!*(const unsigned *)(o + 12)) continue;            /* slot unused */
        if (!*(const unsigned short *)(o + 144)) continue;     /* not fitted */
        nb_nodes_add(o[0], "board table");
    }
}

/* ★ dungeons_and_dragons_le 1.00 (2026-08-27): REGISTER NODE 2.
 *
 * Stern's board registrar hardcodes a node-2 special case (DnD ELF 0x360854:
 * ldrb the node id, cmp #2). Every other board is marked registered - flags
 * bit 0 at board[+4] - UNCONDITIONALLY; node 2 only when its device-count
 * halfword board[+144] is non-zero (0x3608a0). On this build node 2 is
 * "Cabinet Lights" - declared in the title's own node directory and fitted on
 * the LE - but its static device config is empty, so board[+144] is 0, bit 0
 * stays clear, (flags & 3) never reaches 3, and the Tech Alerts provider never
 * suppresses "Check Node Board 2 : Not Registered". That alert class blocks
 * game start: MEASURED, a Start press reaches the game (the node-1 cabinet word
 * flips on the wire) and is refused. Confirmed by dumping the board objects
 * (PAD_NB_OBJS): node 2 alone carries flags=0x02, every other board 0x03+.
 *
 * The board drives cabinet lights and has no gameplay role; a production build
 * (or the physical board's own reported config) registers it, so the faithful
 * state for the emulator is node 2 registered. When the title's directory
 * declares node 2, its board object exists, and its flags bit 0 is clear, set
 * it - and set board[+144] to 1 so the game's own registrar agrees if bring-up
 * re-runs. Idempotent: once bit 0 is set this costs one compare per cycle.
 *
 * NEEDS THE BOARD-ARRAY BASE (NB_OBJS), which is a per-title guest address the
 * by-shape scan cannot find under QEMU guest_base (its /proc/self/maps walk
 * hands host addresses to a guest-address deref - the +0x10000 trap). nbdir
 * derives it from the ELF and watch.sh passes it as PAD_NB_OBJS; without it
 * this does nothing, exactly as before. Gated to a declared, non-silenced
 * node 2 so no other title is touched. PAD_NB_REG2=0 turns it off. */
static void nb_reg_node2(void)
{
    static int on = -1;
    unsigned id;
    if (on == -1) { char *q = getenv("PAD_NB_REG2"); on = !(q && *q == '0'); }
    if (!on || !NB_OBJS) return;
    nb_fident_load();
    if (!nb_fident_have[2] || nb_is_silent(2)) return;   /* not this machine */
    for (id = 0; id < 32; id++) {
        unsigned char *o =
            (unsigned char *)(unsigned long)(NB_OBJS + id * NB_OBJ_SZ);
        unsigned flags;
        if (o[0] != 2) continue;                    /* the node-2 slot */
        if (!*(const unsigned *)(o + 12)) return;   /* object not built yet */
        flags = *(const unsigned *)(o + 4);
        if (flags & 1) return;                      /* already registered */
        if (!*(const unsigned short *)(o + 144))
            *(unsigned short *)(o + 144) = 1;       /* the count it wanted */
        *(unsigned *)(o + 4) = flags | 1;           /* mark registered */
        {
            static int said;
            if (!said) {
                char m[176];    /* the message is 157 bytes; 140 truncated it
                                 * and splashed a 30-line GCC warning block
                                 * into the app pane on every rebuild */
                said = 1;
                snprintf(m, sizeof m,
                         "[nbreg] node 2 registered by the shim: flags "
                         "0x%08x -> 0x%08x (this build ships node 2 with no "
                         "device config; Stern gates its registration on that)\n",
                         flags, flags | 1);
                logmsg(m);
            }
        }
        return;
    }
}

static void nb_nodes_seed_log(const char *src)
{
    char b[180];
    int i, k = snprintf(b, sizeof b, "[nbsched] playfield nodes:");
    for (i = 0; i < nb_nnodes; i++)
        k += snprintf(b + k, sizeof b - (unsigned)k, " %u", nb_nodes[i]);
    snprintf(b + k, sizeof b - (unsigned)k, " (from %s)\n", src);
    logmsg(b);
}

static void nb_nodes_init(void)
{
    unsigned st = tread(SW_STRUCT);
    unsigned n  = tread(SW_COUNT);
    unsigned id;
    int i;
    if (nb_nnodes >= 0) return;

    /* PRIMARY: the switch table names every board that carries a switch
     * (entry[+20]). godzilla's path, and every title whose table resolves. */
    if (sw_ok(st) && n <= 4096) {
        nb_nnodes = 0;
        for (id = 1; id < n && nb_nnodes < (int)sizeof nb_nodes; id++) {
            unsigned node = ((const unsigned char *)(unsigned long)(st + id * 32))[20];
            if (!node) continue;                 /* 0 is the cabinet, over SPI */
            if (node == 0xffu) continue;         /* swelf poisons the ids its
                                                  * file table does not carry
                                                  * with node 0xff - a marker,
                                                  * not a board. batman seeded
                                                  * a bogus node 255 into the
                                                  * schedule off it (item 82) */
            if (nb_is_silent(node)) continue;    /* the machine does not have it
                                                  * - same fact, same filter as
                                                  * the fallback below */
            for (i = 0; i < nb_nnodes; i++) if (nb_nodes[i] == node) break;
            if (i == nb_nnodes) nb_nodes[nb_nnodes++] = (unsigned char)node;
        }
        /* item 52: a FILE table names only the boards that CARRY SWITCHES, so
         * seeding from it alone would strand the LED-only boards (ST: node 2
         * CABINET LIGHTS, node 12 TOPPER) - they are discovered on godzilla by
         * nb_nodes_add_boards(), which walks a board array that resolves by
         * shape there and can never resolve on ST (its array is dense, not
         * self-labelling). Merge the title's own declared directory, minus
         * the silenced - exactly the set the fallback below would have used.
         *
         * ALSO for a title whose table came from the BY-SHAPE FINDER
         * (sw_shadow in use), not only a file table. The old rule left those
         * to add_boards() on the theory that a game-memory table means a
         * resolvable board array; dungeons_and_dragons_le 1.00 disproved it
         * (table found by shape, array dense like ST's). Its directory nodes
         * 2/7/14 were stranded out of this seed, the discovery walk at
         * 0x1d6f28 - which runs ONCE, in bring-up's first seconds, and
         * treats its first zero as "that is the whole bus" - never heard of
         * them, and node 2 sat on Tech Alerts as "Not Registered", which is
         * the alert class that refuses game start. Adding the directory to
         * the schedule AFTER that walk (measured, via the give-up branch in
         * nb_nodes_add_boards) is too late: the game hammers the new node
         * with f0-20 at 100 Hz and never runs identity on it, because no
         * board object can be created outside the walk. The seed is the only
         * door. Titles whose CONFIGURED table checks out (godzilla pro, the
         * only one) keep the old shape exactly: array resolves, add_boards()
         * does this job. */
        if (sw_ftab_installed || sw_shadow[0]) {
            nb_fident_load();
            for (id = 1; id < 64 && nb_nnodes < (int)sizeof nb_nodes; id++) {
                if (!nb_fident_have[id] || nb_is_silent(id)) continue;
                for (i = 0; i < nb_nnodes; i++)
                    if (nb_nodes[i] == (unsigned char)id) break;
                if (i == nb_nnodes) nb_nodes[nb_nnodes++] = (unsigned char)id;
            }
            nb_nodes_seed_log("switch table + node directory");
            return;
        }
        nb_nodes_seed_log("switch table");
        return;
    }

    /* FALLBACK (item 52): a title with NO findable switch table - measured on
     * stranger_things, whose device table is empty and whose in-memory switch
     * table sw_find_table rejects as "(node,bit) not distinct". Without a seed
     * the bare-00 discovery walk (0x1d6f28) is told the bus is EMPTY on its
     * first ask, no board object is ever created, and bring-up wedges on
     * "LOCATING NODE BOARDS / <required> / NODES NOT FOUND" forever - even
     * though the game identifies every declared node correctly (its own static
     * directory drives that, and the shim answers all six of ST's with correct
     * replies). The boards are answerable; they were just never discovered.
     *
     * So seed the discovery schedule from the title's own NODE DIRECTORY - the
     * node_ident.txt nbdir.py derives and nb_fident_load() already reads - minus
     * any node the machine does not have (PAD_NB_SILENT). This breaks the
     * chicken-and-egg: board objects exist only after discovery, discovery ran
     * only from the switch/board tables, and both are empty until boards exist.
     *
     * IRONCLAD AGAINST TOUCHING A WORKING TITLE. `!sw_find_done` means no switch
     * table has been found by ANY route (configured or by-shape); godzilla sets
     * sw_find_done via sw_configured_ok before this is ever reached, and any
     * title whose table is found - even slowly - sets it too, so this branch is
     * permanently unreachable for them. sw_find_fails>=4 additionally keeps a
     * title whose table is merely a few searches late on the switch path. */
    if (sw_table_hopeless()) {
        nb_fident_load();
        nb_nnodes = 0;
        for (id = 1; id < 64 && nb_nnodes < (int)sizeof nb_nodes; id++) {
            if (!nb_fident_have[id]) continue;
            if (nb_is_silent(id)) continue;      /* the machine does not have it */
            nb_nodes[nb_nnodes++] = (unsigned char)id;
        }
        if (nb_nnodes == 0) {                    /* no directory either: keep waiting */
            nb_nnodes = -1;
            return;
        }
        nb_nodes_seed_log("node directory - no switch table");
        return;
    }
    /* still waiting: neither a switch table nor a settled directory fallback */
}

/* The answer to one `00` poll. */
/* The answer to the bare `00` poll, and it has TWO consumers that want
 * different things from it. Getting that wrong is what made bring-up
 * intermittent.
 *
 *   0x1d7d98, the service loop - services the node it is given and asks again,
 *     looping while the answer is non-zero. It only ever RETURNS on a zero, so
 *     a schedule that never says 0 spins the guest forever.
 *   0x1d6f28, the discovery walk inside bring-up - records the node it is given
 *     and asks again, and treats the first zero as "that is the whole bus".
 *     Whatever it has seen when the zero arrives IS the discovered set.
 *
 * The old schedule strictly alternated `node, 0, node, 0`. That is fine for the
 * service loop and WRONG for discovery: each walk saw exactly one node before
 * being told the bus was finished, so bring-up needed as many passes of its
 * loop at 0x1d73e4 as there are boards - and that loop is capped at 30 passes
 * with a 100 ms sleep and a full enumeration in each one. Whether it finished
 * inside a run was a race, and it lost about half the time: bring-up then never
 * reached the `ff` poll at 0x1d7630, so the per-node scan gate at
 * 0x7a908c+276+node was never written, no 0x11 was ever sent, and the game sat
 * on an empty Tech Alerts screen for the rest of the run.
 *
 * Emit the WHOLE list and then one zero. Discovery sees every board in a single
 * walk, and the service loop still gets its terminating zero every cycle - it
 * just services all of them per pass instead of one. */
static unsigned nb_next_node(void)
{
    static int on = -1, idx;
    if (on == -1) { char *q = getenv("PAD_NB_SCHED"); on = !(q && *q == '0'); }
    if (!on) return 0;
    nb_nodes_init();
    /* Pick up boards that registered since the last cycle. Done at the START of
     * a cycle, not mid-list, so the set the service loop walks cannot change
     * under it between the first node and the terminating zero. */
    if (idx == 0) { nb_nodes_add_boards(); nb_reg_node2(); }
    if (nb_nnodes <= 0) return 0;
    /* ★ ITEM 52: THE PRIORITY LANE - a node with unserved switch NEWS is
     * named before the round-robin resumes, every cycle, until its scan is
     * answered.
     *
     * WHY THIS IS THE FIX AND NOT A TUNING. The game's service loop
     * (0x1d7d88) fetches a node's 0x11 switch scan INSIDE servicing that
     * node, one board per pass, and it asks US which node to service (the
     * bare `00` poll). Its own cadence is what it is - measured on
     * stranger_things IN A GAME, closures waited 0.5-2.8 s for their node's
     * turn (swlatch id=64 waited=2785 ms with a ball in play), and in the
     * guided-setup wizard a 113 ms tap read as a 3-7 s hold because node 8's
     * turn came round every ~3.3 s. Every earlier answer to "the flippers
     * feel late" tuned the SHIM (hold longer, latch a closure, minscans) -
     * all of which trade width for delivery and none of which move WHEN the
     * game looks. This moves WHEN: the round-robin is ours to order, and a
     * board with news goes first. A real bus master does the same thing -
     * it services the board that raised its line.
     *
     * The lane is a queue, not a hijack: news nodes are drained one per
     * call and then the round-robin continues exactly where it was, and the
     * terminating zero (the CABINET's only clock - see below) still comes
     * once per cycle. Godzilla is unaffected in the common case (no news =
     * no lane) and helped in the same way when it has news. */
    if (nb_lane_on == -1) { char *q = getenv("PAD_NB_LANE"); nb_lane_on = !(q && *q == '0'); }
    if (nb_lane_on) {
        int i;
        for (i = 0; i < nb_nnodes; i++) {
            unsigned n = nb_nodes[i];
            if (n < 64 && nb_news[n] == 1) {
                nb_news[n] = 2;             /* named; cleared when 0x11 answers */
                return n;
            }
        }
    }
    if (idx >= nb_nnodes) {
        idx = 0;
        /* ITEM 17: THIS ZERO IS THE CABINET, AND THIS IS ITS ONLY CLOCK.
         *
         * The game's runtime sweep (0x1d7d88) asks us who needs service and
         * keeps looping until we answer 0. Node 0 is BOTH the terminator and
         * the cabinet, so 0x1d6d58 - the only path there is from the SPI word
         * to NodeRec.cur - runs exactly once per cycle of this list. Emitting
         * the whole list before the zero therefore divides the cabinet's poll
         * rate by the number of boards, which is the shape of item 17: a
         * 300 ms button press is seen about 60% of the time and a 2 s hold
         * always is.
         *
         * Measure the period rather than inferring it from capture rates.
         * PAD_NB_SWEEP=1. */
        {
            static int on = -1;
            static unsigned long prev_ms;
            static unsigned cyc, budget = 300;
            if (on == -1) {
                char *q = getenv("PAD_NB_SWEEP");
                on = q && *q == '1';
            }
            if (on && budget > 0) {
                unsigned long now = pad_ms();
                char m[120];
                budget--;
                snprintf(m, sizeof m,
                         "[nbsweep] %lu ms cycle=%u nodes=%d since=%lu ms\n",
                         now, ++cyc, nb_nnodes,
                         prev_ms ? now - prev_ms : 0);
                logmsg(m);
                prev_ms = now;
            }
        }
        return 0;
    }
    return nb_nodes[idx++];
}

static void sw_prime(unsigned nid, const unsigned char bits[8])
{
    static unsigned char primed[64];
    unsigned char *rec;
    unsigned i;
    if (nid >= 64 || primed[nid]) return;
    /* NOT marked primed on refusal: a shadow can be replaced by a real table
     * later in the run, and this node still wants priming when it is. */
    rec = sw_noderec(nid);
    if (!rec) return;
    primed[nid] = 1;
    for (i = 0; i < 8; i++) { rec[12 + i] = bits[i]; rec[20 + i] = bits[i]; }
    {
        char m[140];
        snprintf(m, sizeof m,
                 "[swprime] node=%u cur[]=prev[]=%02x%02x%02x%02x%02x%02x%02x%02x\n",
                 nid, bits[0], bits[1], bits[2], bits[3], bits[4], bits[5],
                 bits[6], bits[7]);
        logmsg(m);
    }
}

/* ---- the keyboard channel ----------------------------------------------
 *
 * padglhost owns the X11 window and is the only thing that can see a key
 * press; the switches are filled in here, inside the emulated game. The two
 * share a small file under /dump (padsw.h), exactly as they already share the
 * GL ring. PAD_SW_SHM names it; unset means no keyboard, and everything else
 * still works.
 *
 * Read with no lock: take gen, read the bytes, take gen again. A disagreement
 * means the host wrote mid-read, and the cost of using the older byte for one
 * scan is one frame of a switch being wrong - indistinguishable from the
 * contact bounce the game already debounces.
 */
/* Declared up with the other switch forward declarations, because the SPI
 * ioctl - which is where a tap is actually served - comes earlier in this file
 * than this section does. */

/* RETRIED, not tried once. watch.sh deletes the file and padglhost only creates
 * it inside win_open() - which runs when the WINDOW opens, i.e. on the game's
 * first rendered frame, tens of seconds after the guest starts. A single
 * attempt at the first switch scan can therefore land before the file exists
 * and kill the keyboard for the whole run. The retry is rate limited because
 * the caller is the unpaced SPI spin. */
static void sw_shm_init(void)
{
    static unsigned tick;
    char *path;
    int fd;
    void *m;
    if (sw_shm) return;
    if (tick++ & 0x3ffu) return;
    path = getenv("PAD_SW_SHM");
    if (!path || !*path) return;
    init();
    fd = real_open(path, 2 /* O_RDWR */, 0);
    if (fd < 0) return;
    if (!real_mmap) real_mmap = dlsym(RTLD_NEXT, "mmap");
    if (!real_mmap) return;
    /* PROT_READ|PROT_WRITE, MAP_SHARED - RDWR because a read-only private map
     * would not see the host's later writes at all, which is the whole point. */
    m = real_mmap(0, 4096, 1 | 2, 0x01, fd, 0);
    if (m == (void *)-1) return;
    sw_shm = (volatile struct padsw_shm *)m;
    {
        char b[160];
        snprintf(b, sizeof b, "[swshm] %s mapped at %p magic=0x%08x\n",
                 path, m, sw_shm->magic);
        logmsg(b);
    }
}

/* ---- THE MERGE. Two writers, one answer, and it is NOT an OR ------------
 *
 * padglhost owns held[] and rebuilds it from its key state on every key event;
 * the scripts own scr_held[]. Before the split there was one array and the
 * rebuild wiped the scripts' work on every key press - the scoop click that
 * did not register and the plunge that looked dead (REMAINING item 7).
 *
 * OR IS THE OBVIOUS MERGE AND IT IS WRONG. padglhost latches the coin door and
 * all six trough balls ON when its window opens, because that is a machine at
 * rest, so `held[66] == 1` for the whole run. Under an OR plunge.py could never
 * take a ball out of the trough again - it would have swapped a stomp for a
 * deadlock, and the deadlock is worse because it looks deliberate.
 *
 * LAST EDGE WINS, PER ID. Each side is compared against what it said last time;
 * only ids that MOVED are copied into the answer. A rebuild that re-asserts
 * held[66] = 1 has not moved anything, so it cannot touch a 66 the script just
 * opened - while pressing B, which really does move it, still wins immediately.
 * Same-poll ties go to the keyboard: the window is one SPI iteration, so a true
 * tie is a coincidence, and when a human and a script really do fight over one
 * switch the human should win.
 *
 * The merged bytes are published back into mrg[] so a reader outside the guest
 * can see what the game was handed rather than one of the two inputs. Nothing
 * in the input path reads mrg[] back; it is an output. */
static unsigned char sw_kbd_prev[256];
static unsigned char sw_scr_prev[256];
static unsigned char sw_mrg[256];
/* item 43: which ids have EVER seen a real edge through the merge. A fresh
 * block is all zeros and zeros carry no meaning - the door gate misread that
 * window as "door open" and refused every backdrop pipeline of an ordinary
 * boot. An id with no edge yet has NO known state. */
static unsigned char sw_edged[256];

/* ---- THE ONE-SCAN LATCH. REMAINING item 17, and the whole of it. -----------
 *
 * MEASURED 2026-08-06, and it is not what the item guessed. A ladder of script
 * pokes at 10/20/30/50/80/120/200/400/900 ms (swladder.py) was read off the
 * game's OWN entry[+24] with PAD_SW_PEND, and every single failure had ZERO
 * samples inside the closure - the game had not looked. Every closure it did
 * look at registered, down to 10 ms, off ONE scan with the switch made. So:
 *
 *   there is NO minimum closure width and NO debounce problem. There is a
 *   SAMPLING RATE, and it is the game's, not ours.
 *
 * The 0x11 switch scan is REQUEST-driven: the game asks per node when its own
 * service loop gets round to it, and the shim only answers. In attract that can
 * leave hundreds of milliseconds between two looks at one node - a 400 ms poke
 * on node 8 was missed 4 times out of 4 in the same run where a 10 ms poke on
 * node 1 landed 4 times out of 4. That is "hold the key longer and it works",
 * exactly as reported, and holding longer only helps because it buys more
 * chances to be looked at. It is a lottery with better odds, not a fix.
 *
 * So a closure is OWED a scan: when the merged state goes 1 -> 0 without ever
 * having been placed on the wire as made, the release is deferred and the next
 * scan of that switch's node reports it made once. One scan is enough - that is
 * the measurement above, not an assumption - and PAD_SW_MINSCANS raises it if a
 * title ever needs more.
 *
 * THIS IS NOT THE SAME AS `tap_reads`, and both are worth having. A tap is a
 * request for a press of a stated length, counted in SPI transfers, aimed at
 * the cabinet's menu auto-repeat. This is automatic, applies to every writer
 * including the keyboard, and is counted in scans OF THE SWITCH'S OWN NODE,
 * which is the only clock that decides whether the game sees anything.
 *
 * THE LIMIT, stated because it is the next thing that will be blamed: a closure
 * shorter than the merge's own poll (~640 us, the paced SPI loop) is invisible
 * here too, because both edges land between two reads of the shared block and
 * the merge never moves. No human keystroke is that short; a script could be.
 * PAD_SW_LATCH=0 turns the whole thing off for an A/B on one build. */
static int sw_latch_budget = 400;        /* [swlatch] lines; saturates, see below */
static unsigned char sw_owed[256];       /* a closure still waiting for a scan */
static unsigned char sw_src[256];        /* who moved it last; see padsw.h     */
static unsigned char sw_served[256];     /* it has been on the wire as made    */
static unsigned long sw_made_at[256];    /* when it closed, for the log line   */
static unsigned long sw_shut_at[256];    /* when it opened again               */

/* ---- THE RIP. Item 26, and padsw.h owns the why. ---------------------------
 *
 * While the host holds spin[id] set, the level reported for id ALTERNATES on
 * successive scans of its own node - a closure per two scans, the maximum rate
 * a diffed level can carry, at whatever rate the game actually scans. Nothing
 * here touches the merge, sw_owed[] or sw_served[]: those book-keep the merged
 * state, the rip rides above it, and when the flag clears the report falls
 * back to the merge - which is OPEN unless something else really holds the
 * switch, so a rip cannot strand a switch closed.
 *
 * The stop line is also a MEASUREMENT, and it is one this rig has never had:
 * closures delivered over the rip's own duration is the per-node scan rate of
 * a live game, directly, on whatever screen the game was showing. Item 17
 * measured 670 ms between scans of one node in attract; nobody has measured
 * during play, and item 46 wants the same number. */
static unsigned char sw_spin_on[256];    /* a rip was seen in progress         */
static unsigned char sw_spin_phase[256]; /* the level the NEXT scan reports    */
static unsigned sw_spin_scans[256];      /* scans of its node while ripping    */
static unsigned sw_spin_made[256];       /* how many of them reported MADE     */
static unsigned long sw_spin_t0[256];    /* pad_ms() when the rip began        */
static int sw_spin_budget = 20000;       /* [swspin] lines; saturates (PAD-764: a replay reads them) */

static int sw_latch_on(void)
{
    static int on = -1;
    if (on == -1) { char *q = getenv("PAD_SW_LATCH"); on = !(q && *q == '0'); }
    return on;
}

static unsigned sw_latch_scans(void)
{
    static unsigned n = (unsigned)-1;
    if (n == (unsigned)-1) {
        char *p = getenv("PAD_SW_MINSCANS");
        unsigned v = 0;
        while (p && *p >= '0' && *p <= '9') v = v * 10 + (unsigned)(*p++ - '0');
        n = v ? v : 1;
    }
    return n;
}

static void sw_shm_merge(void)
{
    static unsigned seen_k = (unsigned)-1, seen_s = (unsigned)-1;
    unsigned kg, sg, ktag, stag;
    int n, moved = 0;
    if (!sw_shm || sw_shm->magic != PADSW_MAGIC) return;
    kg = sw_shm->gen;
    sg = sw_shm->scr_gen;
    if (kg == seen_k && sg == seen_s) return;
    seen_k = kg; seen_s = sg;
    /* WHO SAID SO. Read here, once, alongside the generations that brought us
     * in - not per id, which would let a writer's tag change halfway down the
     * array and split one press across two names. padsw.h has the letters and
     * the one case this cannot resolve (two scripts inside one merge). */
    ktag = sw_shm->kbd_src ? sw_shm->kbd_src : '?';
    stag = sw_shm->scr_src ? sw_shm->scr_src : '?';
    for (n = 0; n < 256; n++) {
        unsigned char k = sw_shm->held[n] ? 1 : 0;
        unsigned char s = sw_shm->scr_held[n] ? 1 : 0;
        unsigned char want = sw_mrg[n];
        unsigned char src = 0;
        if (k != sw_kbd_prev[n])      { want = k; src = (unsigned char)ktag; }
        else if (s != sw_scr_prev[n]) { want = s; src = (unsigned char)stag; }
        sw_kbd_prev[n] = k;
        sw_scr_prev[n] = s;
        if (want != sw_mrg[n]) {
            sw_mrg[n] = want;
            sw_src[n] = src ? src : '?';
            sw_edged[n] = 1;                       /* item 43: state now known */
            moved = 1;
            /* item 52: RAISE THE NEWS for this switch's node - the priority
             * lane in nb_next_node() names it at the head of the next service
             * cycle. Read through the resolved table so it holds for a found,
             * configured or file table alike; node 0 is the cabinet (SPI, not
             * the bus) and is skipped. */
            {
                unsigned st = tread(SW_STRUCT), cnt = tread(SW_COUNT);
                if (sw_ok(st) && (unsigned)n < cnt && cnt <= 4096) {
                    unsigned node = ((const unsigned char *)(unsigned long)
                                     (st + (unsigned)n * 32))[20];
                    if (node && node < 64 && nb_news[node] != 1)
                        nb_news[node] = 1;
                }
            }
            /* The latch bookkeeping lives HERE because this is the only place
             * the merged answer moves, and the merged answer is what the game
             * is handed. Doing it at either input would count a keyboard
             * rebuild that re-asserted a byte as an edge. */
            if (want) {
                sw_served[n] = 0;
                sw_made_at[n] = pad_ms();
            } else if (!sw_served[n] && sw_latch_on()) {
                sw_owed[n] = (unsigned char)sw_latch_scans();
                sw_shut_at[n] = pad_ms();
            }
        }
    }
    if (!moved) return;
    for (n = 0; n < 256; n++) sw_shm->mrg[n] = sw_mrg[n];
    __sync_synchronize();
    sw_shm->mrg_gen++;
}

/* PAD_LATENCY=1 - the two ends of "why does it feel slow".
 *
 * This line is the moment the GUEST first observes a key/switch change the host
 * published. Pair it with alsastub's "[lat] pcm resumed" and, with
 * PAD_LOG_TIME=1 putting both on the one clock, the difference is the GAME's own
 * reaction time - the part no amount of buffer tuning can touch. Measure that
 * before shrinking anything, or you will tune the wrong term. */
static int lat_on(void)
{
    static int on = -1;
    if (on < 0) { const char *e = getenv("PAD_LATENCY"); on = (e && *e && *e != '0'); }
    return on;
}

/* The change counter the SPI path caches against. It is the SUM of the two
 * input generations because either writer moving is a reason to rebuild, and
 * both only ever count up, so the sum only ever counts up too. It is NOT the
 * "has the host published" test - that one wants the host's own counter and
 * asks sw_shm->gen directly; see sw_rest_pending(). */
static unsigned sw_shm_gen(void)
{
    static unsigned last;
    unsigned g;
    if (!sw_shm || sw_shm->magic != PADSW_MAGIC) return 0;
    g = sw_shm->gen + sw_shm->scr_gen;
    if (g != last) {
        last = g;
        if (lat_on()) {
            char b[80];
            snprintf(b, sizeof b, "[lat] switch gen=%u observed by the guest\n", g);
            pad_say(b);
        }
    }
    return g;
}

/* The merged answer, never one of the two inputs. Cheap: sw_shm_merge() returns
 * on an unchanged pair of generations, which is the common case by far. */
static int sw_shm_held(unsigned id)
{
    if (!sw_shm || sw_shm->magic != PADSW_MAGIC || id >= 256) return 0;
    sw_shm_merge();
    return sw_mrg[id] != 0;
}

/* item 43: gstvid.c (same .so, separate translation unit) asks about the coin
 * door to decide whether video pipelines may start - see the door gate in
 * pad_vid_prepare. The merged level, same answer the game gets - EXCEPT that
 * an id nobody has ever edged answers -1, "no known state", NOT 0. The block
 * starts as all zeros and those zeros carry no meaning; the gate's first
 * version read the boot window's zeros as "door open" and refused every
 * backdrop pipeline of a perfectly ordinary run - David's first try lost the
 * Tech Alerts / splash backgrounds to exactly this. The playfield window
 * stamps the door CLOSED (an edge) when it comes up, so a normal session
 * reaches a known 1 shortly after boot; PAD_DOOR_OPEN forces a 1->0 edge
 * before the game's video manager initialises. */
int pad_sw_level(unsigned id)
{
    if (id >= 256 || !sw_shm || sw_shm->magic != PADSW_MAGIC) return -1;
    sw_shm_merge();
    if (!sw_edged[id]) return -1;
    return sw_mrg[id] != 0;
}

/* ---- PAD-237: A NODE BOARD'S MOTOR, RUN TO ITS END STOPS ----------------
 *
 * The board runs the motor itself (see the cmd 52 reply): the game says "go
 * to that end" and watches the board's own switch inputs for the answer. So
 * this plays the car. cmd 51 names each end's STOP SWITCH by input bit
 * (0x40|bit - payload[1] for cmd 53's end, payload[2] for cmd 54's), cmd 53 or
 * 54 sends the motor there: the switch at the end it LEAVES opens at once,
 * and the one at the end it is sent to closes PAD_MOTOR_MS later (default
 * 600, inside the ~0.9 s the game waits before sending the move again - it
 * re-sends while the car has not arrived, and every send is a screech).
 *
 * Which end is which is measured, not guessed: on john_wick_le a reply
 * showing CAR MOTOR HOME made ended the cmd 53 retries and CAR MOTOR AWAY the
 * cmd 54 ones. The car starts BETWEEN the stops, which is what a machine
 * whose position is unknown reads as - the game homes it itself at boot.
 *
 * The edges go into the MERGE, the same answer the keyboard and the scripts
 * write, tagged `m`: the game, the [sw] log and every padsw reader (the
 * playfield window) see one switch state. Last edge wins as ever, so a human
 * holding a stop switch still overrides the car until its next move.
 *
 * NOT MODELLED: the car's ball optos (front/hold/back). Nothing carries a
 * ball into the car, so they stay open, which is a car with no ball in it.
 *
 * ---- PAD-249: AN ENCODER MOTOR (james_bond_le's JETPACK) ----
 *
 * A motor whose cmd 51 names ENCODER inputs (payload bytes 4 and 5 carry the
 * 0x40 flag: `51 | 00 41 00 00 43 42 ...` = home opto input 1, encoder optos
 * inputs 3 and 2) is not run to end stops. The game's EncoderMotor class
 * (JetPackMotor derives from it; james_bond_le 1.06, 0x33b6b8 / 0x1e05b8)
 * homes it and then sends it to a POSITION, and the board counts the encoder
 * itself. Read out of the game, not guessed:
 *
 *   cmd 53 `53 00 28 20 e8 03`     home: motor, speed, accel, LE16 time ms
 *   cmd 55 `55 00 0a 00 40 e8 03 00` go to position: motor, LE16 target
 *                                  (signed), speed, LE16 time ms, flags
 *   cmd 52 `52 00` -> 4 bytes      THIS MOTOR's status (the request names the
 *                                  motor): u16 bytes 0-1 = the position the
 *                                  board has counted, u16 bytes 2-3 = flags
 *
 * and the flags the game tests every tick: 0x01 moving, 0x08 homed and done,
 * 0x40 fault (three and the motor is disabled). A poll with none of the three
 * set makes the game configure and home it again from scratch - which is
 * what the zero reply did every tick (20586 x cmd 53 in 40 s from Start) and
 * what the node's raw switch byte did every ~0.7 s under the end-stop model.
 * So the board plays the jetpack: 53 homes it (moving, then at position 0
 * with the home opto made), 55 moves it (moving, the position stepping to
 * the target, the home opto open while away from 0), and 52 reports it.
 *
 * NO ENCODER PULSES. The item that filed this asked for them; the game does
 * not want them. It never counts the encoder optos - the board does - and
 * when it configures the motor it sends the node a cmd 71 whose 8-byte mask
 * is all ones except those two inputs (0x33b4e0 -> 0x5aa5f8): the board is
 * told to keep them to itself. The position in the reply is the answer. */
#define NB_MOTORS 4

struct nb_motor {
    unsigned char cfg;          /* cmd 51 seen for this motor              */
    signed char stop[2];        /* input bit per end: [0] cmd 53, [1] 54    */
    signed char at;             /* the place it is at; -1 between           */
    signed char going;          /* the place it is going to; -1 idle        */
    unsigned long due;          /* pad_ms() it arrives                     */
    /* PAD-249: an encoder motor - homed, then sent to positions */
    unsigned char enc;          /* cmd 51 named encoder inputs              */
    unsigned char homed;        /* a cmd 53 has finished                    */
    short pos;                  /* where it is, in encoder counts           */
    short from, to;             /* the move under way (going >= 0)          */
    unsigned long start;        /* pad_ms() that move began                 */
    unsigned char run55;        /* PAD-971: an end-stop motor sent a cmd 55 */
    /* PAD-1339: the position switches an end-stop motor passes on the way */
    signed char path_from, path_to;     /* input bits the move runs between; -1 none */
    signed char sweep_on;               /* the in-between input made right now; -1 none */
    /* PAD-1383: the move's own travel time and the inputs it runs between */
    unsigned long travel;               /* ms this move takes (due - start)  */
    signed char mv_from, mv_to;         /* input bits it left / goes to; -1 unknown */
};
static struct nb_motor nb_motors[64][NB_MOTORS];

/* An end-stop motor's place: 0 and 1 are its ends (cmd 53's and 54's stop),
 * 2 + bit a position switch a cmd 55 named, between them (PAD-955). */
static int motor_place_bit(const struct nb_motor *m, int place)
{
    return place < 2 ? m->stop[place] : place - 2;
}

static long motor_ms_env(void)
{
    static long v = -2;
    if (v == -2) {
        const char *e = getenv("PAD_MOTOR_MS");
        v = (e && *e) ? atoi(e) : -1;
        if (v < -1) v = 0;
    }
    return v;
}

static unsigned long motor_ms(void)
{
    long v = motor_ms_env();
    return v < 0 ? 600 : (unsigned long)v;
}

/* ---- PAD-1383: A MOVE TAKES THE TIME ITS SPEED SAYS ----------------------
 *
 * A cmd 55 to an end-stop motor carries the speed and the time the game gives
 * the move. Read off jaws_le 1.02 (PAD_NB_TRACE=1, rig 2, 2026-11-17) and its
 * builder (0x4c984):
 *
 *   55 mm | 40|in 00 | speed | LE16 limit (10 ms) | dir (2 up, 6 down)
 *   self-test to POSITION 7: 55 00 60 00 0f d0 07 02  speed 15, 20 s
 *   to POSITION 4:           55 00 63 00 53 8f 02 06  speed 83, 6.55 s
 *
 * The limit is the game's own 3000 + (1 - speed/118) x 12000 ms (speed held
 * to 10..128), a fault past it. batman 1.14's turntable and crane send the
 * same layout at speed 128 (limits 5 s and 2 s). Every move used to arrive in
 * PAD_MOTOR_MS (600) whatever its speed, so the harpoon fin - the one SLOW
 * move, speed 20, to POSITION 7 (0x1d1ad4) - crossed the track in 0.6 s and
 * was gone before the post let the ball go (Mike St P, PAD-1383); on the real
 * machine there is time for a second shot.
 *
 * So the full stop-to-stop run takes MOTOR_SPEED_K (150000) / speed ms (the drive
 * speed is the car's speed), never more than 85% of the game's limit, and a
 * shorter move its share of it: SLOW 7.5 s across the track, the self-test 10 s,
 * NORMAL (83) 1.8 s, batman's speed 128 1.2 s. PAD-1460: it was 120000 (SLOW
 * 6 s), a guess, never timed on a machine; Mike still found the harpoon fin
 * very hard to hit, so a quarter slower, well inside the game's 13 s limit. cmd 53/54 and a 55 with no
 * speed keep PAD_MOTOR_MS (john_wick_le's car is re-sent after ~0.9 s), and a
 * PAD_MOTOR_MS set in the environment still times every move. */
static unsigned long motor_travel(const struct nb_motor *m, const unsigned char *p,
                                  int n, int from_bit, int to_bit)
{
    const unsigned long MOTOR_SPEED_K = 150000;   /* ms x speed, stop to stop (PAD-1460) */
    unsigned long full, limit, span, dist;
    unsigned speed;
    if (motor_ms_env() >= 0 || p[2] != 0x55 || n < 10 || !p[6]) return motor_ms();
    speed = p[6] > 128 ? 128 : p[6];
    full = MOTOR_SPEED_K / speed;
    limit = 10UL * (p[7] | (p[8] << 8));
    if (limit && full > limit * 85 / 100) full = limit * 85 / 100;
    if (from_bit >= 0 && to_bit >= 0 && m->stop[0] >= 0 && m->stop[1] >= 0) {
        span = (unsigned long)(m->stop[0] > m->stop[1] ? m->stop[0] - m->stop[1] : m->stop[1] - m->stop[0]);
        dist = (unsigned long)(from_bit > to_bit ? from_bit - to_bit : to_bit - from_bit);
        if (span && dist <= span) full = full * dist / span;
    }
    return full < 50 ? 50 : full;
}

/* PAD-1383: the input bit an end-stop motor is at or nearest now, -1 unknown -
 * so a move sent while another is under way starts from where the car is. */
static int motor_bit_now(const struct nb_motor *m)
{
    long a = m->mv_from, b = m->mv_to, t, e;
    if (m->going < 0) return m->at >= 0 ? motor_place_bit(m, m->at) : -1;
    if (a < 0 || b < 0) return -1;
    t = (long)(m->due - m->start);
    e = (long)(pad_ms() - m->start);
    if (t <= 0 || e >= t) return (int)b;
    return (int)(a + ((b - a) * e * 2 + (b > a ? t : -t)) / (2 * t));
}

/* The place (0, 1 = the stops, 2 + bit between) an input bit is. */
static int motor_bit_place(const struct nb_motor *m, int bit)
{
    if (bit < 0) return -1;
    if (bit == m->stop[0]) return 0;
    if (bit == m->stop[1]) return 1;
    return 2 + bit;
}

/* The switch id behind (node, input bit), from the game's own table - the
 * same walk sw_scan_bytes() makes in the other direction. 0 = none. */
static unsigned motor_switch_id(unsigned nid, unsigned bit)
{
    unsigned st = tread(SW_STRUCT), n = tread(SW_COUNT), id;
    if (!sw_ok(st) || n > 4096) return 0;
    for (id = 1; id < n && id < 256; id++) {
        const unsigned char *e = (const unsigned char *)(unsigned long)(st + id * 32);
        if (e[20] == nid && *(const unsigned short *)(e + 18) == bit) return id;
    }
    return 0;
}

/* PAD-1339: the name the game's switch table gives (node, input bit), or 0. */
static const char *motor_switch_name(unsigned nid, unsigned bit)
{
    unsigned st = tread(SW_STRUCT), id = motor_switch_id(nid, bit), nameobj;
    if (!id || !sw_ok(st)) return 0;
    nameobj = *(const unsigned *)(unsigned long)(st + id * 32 + 12);
    if (!sw_ok(nameobj)) return 0;
    return msg_row(*(const unsigned *)(unsigned long)(nameobj + 16));
}

static int motor_sweep_on(void)
{
    static int v = -1;
    if (v < 0) {
        const char *e = getenv("PAD_MOTOR_SWEEP");
        v = !(e && e[0] == '0');
    }
    return v;
}

/* One edge into the merge, with the bookkeeping sw_shm_merge() does for its
 * own - the latch owes a scan to a short closure, the node gets the news. */
static void motor_switch(unsigned nid, int bit, int made)
{
    unsigned id, n;
    if (bit < 0 || !sw_shm || sw_shm->magic != PADSW_MAGIC) return;
    id = motor_switch_id(nid, (unsigned)bit);
    if (!id) return;
    sw_shm_merge();               /* settle the inputs' snapshots first */
    made = made ? 1 : 0;
    if (sw_mrg[id] == made) return;
    sw_mrg[id] = (unsigned char)made;
    sw_src[id] = 'm';
    sw_edged[id] = 1;
    if (nid < 64 && nb_news[nid] != 1) nb_news[nid] = 1;
    if (made) {
        sw_served[id] = 0;
        sw_made_at[id] = pad_ms();
    } else if (!sw_served[id] && sw_latch_on()) {
        sw_owed[id] = (unsigned char)sw_latch_scans();
        sw_shut_at[id] = pad_ms();
    }
    for (n = 0; n < 256; n++) sw_shm->mrg[n] = sw_mrg[n];
    __sync_synchronize();
    sw_shm->mrg_gen++;
}

static void motor_say(const char *s)
{
    static int budget = 400;
    if (budget > 0) {
        budget--;
        logmsg(s);
        if (!budget) logmsg("[motor] log budget spent\n");
    }
}

/* PAD-249: where an encoder motor is now, in counts - the move under way
 * pro rata over its travel time, the way the board's count would climb. */
static short motor_pos(const struct nb_motor *m)
{
    unsigned long t = motor_ms(), e;
    if (m->going < 0) return m->pos;
    e = pad_ms() - m->start;
    if (!t || e >= t) return m->to;
    return (short)(m->from + (long)(m->to - m->from) * (long)e / (long)t);
}

/* PAD-249: the cmd 52 reply for an encoder motor, into p[0..3]; 0 = not one,
 * leave the reply alone. Bytes 0-1 the position (LE16), byte 2 the flags the
 * game's EncoderMotor tests: 0x01 moving, 0x08 homed and done. Byte 3 and the
 * fault bit (0x40) stay clear: this jetpack never stalls. */
static int motor_status(unsigned nid, unsigned k, unsigned char *p)
{
    const struct nb_motor *m;
    short pos;
    if (nid >= 64 || k >= NB_MOTORS || !nb_motor_on()) return 0;
    m = &nb_motors[nid][k];
    /* PAD-1339: an end-stop motor whose stops are BOTH past input 7 gets its
     * status word from the start. The switch byte (inputs 0..7) answers
     * john_wick's car because its stops sit there; for jaws_le's fin (stops
     * 38 and 32) it was other switches' levels read as flags - 0x01 "moving"
     * held its self-test waiting, 0x40 counted an error toward FIN MOTOR
     * CONSECUTIVE / CUMULATIVE ERRORS/SHUTDOWN (jaws_le 1.02, 0x4ca48: bytes
     * 2-3 of this reply are FinMotor's flags). */
    if (!m->cfg) return 0;
    if (!m->enc && !m->run55 && !(m->stop[0] > 7 && m->stop[1] > 7)) {
        /* PAD-1904: john_wick_le's car (stops on inputs 4 and 3) was answered
         * with the node's switch byte, 0xeb at rest: 0x08 by luck, but with
         * 0x01, 0x40 and 0x80 set beside it. The game never saw its car
         * settled out, and its CAR FRONT OPTO handler (0x12b550, 1.02) counts
         * a hit only with the car at the CAR MOTOR AWAY end: every hit was
         * dropped. The word names the end the car is at - 0x08 the cmd 53 end
         * (HOME), 0x10 the cmd 54 end (AWAY, the car out) - and nothing while
         * it travels. Rig: the car goes out at game start, and a hit there
         * scores and sends it home; a hit at home does nothing, as on the
         * real game. 0x01 while travelling wedged the game at ball start. */
        if (m->stop[0] < 0 || m->stop[1] < 0) return 0;
        p[0] = p[1] = 0;
        p[2] = m->going >= 0 ? 0x00 : m->at == 0 ? 0x08 : m->at == 1 ? 0x10 : 0x00;
    } else if (m->enc) {
        pos = motor_pos(m);
        p[0] = (unsigned char)(pos & 0xff);
        p[1] = (unsigned char)((pos >> 8) & 0xff);
        p[2] = m->going >= 0 ? 0x01 : (m->homed ? 0x08 : 0x00);
    } else {
        /* PAD-971: an end-stop motor the game runs with cmd 55 (batman's
         * crane and turntable) waits for its move to FINISH: 0x01 while it
         * travels, 0x20 once it is there. At boot batman sends each one a
         * test move (crane to POS. #6 AWAY, turntable to POS. #2) and, on
         * 0x20, sends it HOME. The node's switch byte never said 0x20, so
         * both were left at the test move for good. Measured with
         * PAD_NB_CREPLY=52:0000<v>00, one bit at a time: 0x20 alone gives
         * the one clean test-then-home; 0x01 holds the game waiting. */
        p[0] = p[1] = 0;
        p[2] = m->going >= 0 ? 0x01 : 0x20;
    }
    p[3] = 0;
    {   /* what the game was told, each time the flags change */
        static unsigned char last[64][NB_MOTORS];
        if (last[nid][k] != (unsigned char)(p[2] | 0x80)) {
            char b[96];
            last[nid][k] = (unsigned char)(p[2] | 0x80);
            snprintf(b, sizeof b, "[motor] %lu ms node %u motor %u status "
                     "%02x %02x %02x %02x\n", pad_ms(), nid, k, p[0], p[1],
                     p[2], p[3]);
            motor_say(b);
        }
    }
    return 1;
}

/* ---- PAD-259: A SPINNING DISC (james_bond_60th_le's ODDJOB DISC) ---------
 *
 * The disc is read by an absolute angle sensor on a node board, and the game
 * never reads its ten `Angle Sensor 0..9` switch rows - driving those (item
 * 86's disc.py) moved nothing. It asks the board, and only when the board
 * says there is something to read. Read out of james_bond_60th_le 1.11:
 *
 *   cmd 61 `61 20 0f 00`  -> 4 bytes    builder 0x4b0164: the payload is the
 *                                       sensor's first input BIT on that node
 *                                       and a u16 threshold (15, clamped 4..512)
 *     reply u16 w0: & 0x3ff the angle, 1024 counts a turn (the test screen
 *                   shows w0 * 360 / 1024); 0xc00 set = throw the reading away
 *     reply s16 w1: speed; the test screen's Rpm is its peak * 4.6875
 *
 *   input bit+11 (Angle Sensor Threshold): 0x3ab37c, on every switch scan,
 *     compares it with the level it saw last; a 0->1 edge while the module is
 *     idle is "the angle moved past the threshold - read it", one cmd 61. It
 *     then forces the bit to 1 in its own copy, so the board has to drop it
 *     and raise it again for the next reading.
 *   input bit+10 (Weak): any change = resync, no motion. Left alone here.
 *   0x3ab498: a reading counts as motion only when the circular |angle - last|
 *     is over 15 counts, and 0xc0fec turns motion into disc steps (DISC SPIN
 *     DIFFICULTY / DISC SENSITIVITY THRESHOLD): about 250 counts a step at
 *     the defaults.
 *
 * So the board is played by the Threshold input: RIP it (swspin.py, or a
 * right-hold on it in the playfield window) and it toggles every scan of the
 * node; every rising edge is one cmd 61, and every cmd 61 that follows an edge
 * turns the disc PAD_DISC_STEP counts (default 24, so 15 < step: every read is
 * motion) and reports it. A cmd 61 with no edge before it is the game's
 * field-strength refresh (7 reads at boot with the FS output set) and keeps
 * the zero reply it always had, which the test screen reads as Field Strength
 * 0 (Normal).
 *
 * The node and bit come from the game's own request, so nothing here is per
 * title. PAD_DISC=0 restores the zero reply. */
static struct {
    unsigned char on;           /* a cmd 61 has named the sensor           */
    unsigned char nid, bit;     /* where: the node and its first input bit */
    unsigned char thr;          /* bit+11 as the last scan reported it     */
    unsigned char owed;         /* a rising edge went out, not yet read    */
    unsigned short angle;       /* 0..1023                                 */
    unsigned long reads, edges;
} nb_disc;

static int nb_disc_on(void)
{
    static int v = -1;
    if (v < 0) {
        const char *e = getenv("PAD_DISC");
        v = !(e && e[0] == '0');
    }
    return v;
}

static int nb_disc_step(void)
{
    static int v;
    if (!v) {
        const char *e = getenv("PAD_DISC_STEP");
        v = e && *e ? atoi(e) : 24;
        if (v == 0) v = 24;
        if (v > 511) v = 511;
        if (v < -511) v = -511;
    }
    return v;
}

/* The scan of the disc's node just went out: did the Threshold input rise? */
static void disc_scan(unsigned nid, const unsigned char bits[8])
{
    unsigned b;
    unsigned char lvl;
    if (!nb_disc.on || nid != nb_disc.nid) return;
    b = (unsigned)nb_disc.bit + 11;
    if (b >= 64) return;
    lvl = (unsigned char)((bits[b >> 3] >> (b & 7)) & 1);
    if (lvl && !nb_disc.thr) {
        nb_disc.owed = 1;
        nb_disc.edges++;
    }
    nb_disc.thr = lvl;
}

/* The cmd 61 reply, into p[0..3]. */
static void disc_reply(unsigned nid, const unsigned char *req, unsigned char *p)
{
    int step = nb_disc_step();
    if (!nb_disc_on() || nid >= 64) return;
    if (!nb_disc.on || nb_disc.nid != nid || nb_disc.bit != req[3]) {
        char b[128];
        nb_disc.on = 1;
        nb_disc.nid = (unsigned char)nid;
        nb_disc.bit = req[3];
        nb_disc.thr = 0;
        nb_disc.owed = 0;
        snprintf(b, sizeof b, "[disc] %lu ms node %u: angle sensor from input "
                 "%u, threshold input %u, step %d counts\n", pad_ms(), nid,
                 req[3], req[3] + 11u, step);
        logmsg(b);
    }
    nb_disc.reads++;
    if (!nb_disc.owed) return;          /* field-strength read: zeros */
    nb_disc.owed = 0;
    nb_disc.angle = (unsigned short)((nb_disc.angle + 1024 + step) & 0x3ff);
    p[0] = (unsigned char)(nb_disc.angle & 0xff);
    p[1] = (unsigned char)(nb_disc.angle >> 8);
    p[2] = (unsigned char)(step & 0xff);
    p[3] = (unsigned char)((step >> 8) & 0xff);
    {
        static int budget = 64;
        if (budget > 0 || (nb_disc.reads & 1023) == 0) {
            char b[112];
            if (budget > 0) budget--;
            snprintf(b, sizeof b, "[disc] %lu ms angle %u (read %lu, edge %lu)"
                     "\n", pad_ms(), nb_disc.angle, nb_disc.reads,
                     nb_disc.edges);
            logmsg(b);
        }
    }
}

/* ---- PAD-1339: AN END-STOP MOTOR PASSES ITS POSITION SWITCHES ----------
 *
 * jaws_le's fin (FinMotor, node 9 motor 0) runs between SHARK POSITION 1
 * (input 38, cmd 53's stop) and SHARK POSITION 7 (input 32, cmd 54's), with
 * POSITIONS 2..6 on inputs 37..33 between them. Its self-test (adjustment
 * FIN MOTOR SELF TEST ENABLED, on by default) sends it to POSITION 7 and back
 * to 1 and records every position switch it sees close on the way; unless
 * all seven closed, every later move is refused (jaws_le 1.02: the move,
 * 0x4b688, asks 0x4c2a8, which counts the bits of the seen mask and wants 7).
 * The model jumped from one stop to the other, so the fin was seen at 1 and 7
 * only and never moved again: it stood still in Attach A Barrel and every
 * other fin mode (Mike St P, PAD-1339; the 45-minute log: one test move at
 * 156 s, then not a single command).
 *
 * So a move made from a known place passes every input between the two, one
 * after another over the travel time, each made for the first half of its
 * stretch - the switches a real car runs over. Only when the stops and every
 * input between them are one unbroken run of the game's switch ids (motor_path):
 * an unrelated switch that happens to sit between two stop inputs is left
 * alone. PAD_MOTOR_SWEEP=0 turns it off (the comparison run).
 *
 * The status reply (motor_status) is the other half: before this, the fin's
 * cmd 52 got node 9's inputs 0..7 as its flags, and the self-test waited on a
 * "moving" bit that was some other switch's level. */
static void motor_sweep(unsigned nid, unsigned k, struct nb_motor *m)
{
    int a = m->path_from, b = m->path_to, step, n, want = -1;
    unsigned long t = m->due - m->start, e;          /* PAD-1383: this move's time */
    (void)k;
    if (a >= 0 && b >= 0 && a != b && m->going >= 0 && t) {
        step = b > a ? 1 : -1;
        n = (b - a) * step - 1;
        e = pad_ms() - m->start;
        if (n > 0 && e < t) {
            long h = (long)e * (n + 1) * 2 / (long)t;      /* half-stretches gone */
            if (h % 2 == 0 && h / 2 >= 1 && h / 2 <= n) want = a + step * (int)(h / 2);
        }
    }
    if (want == m->sweep_on) return;
    if (m->sweep_on >= 0) motor_switch(nid, m->sweep_on, 0);
    if (want >= 0) motor_switch(nid, want, 1);
    m->sweep_on = (signed char)want;
}

/* PAD-1339: set up the switches a move from place `from` to `to` passes. */
static void motor_path(unsigned nid, unsigned k, struct nb_motor *m, int from, int to)
{
    int a, b, step, bit, ida, idb, istep;
    char line[200];
    m->path_from = m->path_to = -1;
    if (m->sweep_on >= 0) motor_switch(nid, m->sweep_on, 0);
    m->sweep_on = -1;
    if (!motor_sweep_on() || from < 0 || to < 0) return;
    a = motor_place_bit(m, from);
    b = motor_place_bit(m, to);
    if (a < 0 || b < 0 || a == b || a > 63 || b > 63) return;
    step = b > a ? 1 : -1;
    if ((b - a) * step < 2) return;                 /* nothing in between */
    /* the inputs from one stop to the other are ONE run of the game's switch
     * ids (jaws_le: inputs 38..32 = SHARK POSITION 1..7 = ids 104..98): the
     * game declared them together, as one mech's positions. A switch that
     * merely sits between two stop inputs breaks the run and nothing is
     * swept. (The names would say it too, but jaws_le's table gives none.) */
    ida = (int)motor_switch_id(nid, (unsigned)a);
    idb = (int)motor_switch_id(nid, (unsigned)b);
    istep = idb > ida ? 1 : -1;
    if (!ida || !idb || (idb - ida) * istep != (b - a) * step) {
        static int said;
        if (said++ < 4) {
            snprintf(line, sizeof line, "[motor] node %u motor %u: passes no position "
                     "switches between inputs %d and %d (switch ids %d and %d are no "
                     "run of their own)\n", nid, k, a, b, ida, idb);
            motor_say(line);
        }
        return;
    }
    for (bit = a + step; bit != b; bit += step)
        if ((int)motor_switch_id(nid, (unsigned)bit) != ida + istep * (bit - a) * step)
            return;
    m->path_from = (signed char)a;
    m->path_to = (signed char)b;
    {
        const char *na = motor_switch_name(nid, (unsigned)a), *nb = motor_switch_name(nid, (unsigned)b);
        snprintf(line, sizeof line, "[motor] %lu ms node %u motor %u passes inputs "
                 "%d..%d on its way (switches %d..%d%s%s%s%s)\n", pad_ms(), nid, k,
                 a + step, b - step, ida + istep, idb - istep, na ? ", " : "",
                 na ? na : "", nb ? " .. " : "", nb ? nb : "");
    }
    motor_say(line);
}

/* PAD-1392: where an end-stop motor's car is, in thousandths of an input bit
 * (jaws_le's fin: 38000 at POSITION 1 .. 32000 at POSITION 7), part way along
 * the move under way at its own speed; -1 while it cannot say (never sent
 * anywhere, or a move from an unknown place). */
static long motor_milli_now(const struct nb_motor *m)
{
    long a = m->mv_from, b = m->mv_to, t, e;
    if (m->going < 0) {
        int bit = m->at >= 0 ? motor_place_bit(m, m->at) : -1;
        return bit < 0 ? -1 : bit * 1000L;
    }
    if (a < 0 || b < 0) return -1;
    t = (long)(m->due - m->start);
    e = (long)(pad_ms() - m->start);
    if (t <= 0 || e >= t) return b * 1000L;
    return a * 1000L + (b - a) * 1000L * e / t;
}

static void motor_tick(unsigned nid)
{
    unsigned k;
    if (nid >= 64 || !nb_motor_cfg[nid] || !nb_motor_on()) return;
    for (k = 0; k < NB_MOTORS; k++) {
        struct nb_motor *m = &nb_motors[nid][k];
        /* PAD-1392: the car's place, for a table that draws the mech moving
         * (the Jaws fin gliding along the chum line, not hopping from one
         * position switch to the next): the stepper plane's slot for this
         * node and motor, which no stepper of an end-stop motor's board uses */
        if (m->cfg && !m->enc && m->run55) {
            long v = motor_milli_now(m);
            if (v >= 0) stepper_publish(nid, k, v);
        }
        if (m->cfg && !m->enc && m->going >= 0) motor_sweep(nid, k, m);
        if (!m->cfg || m->going < 0 || pad_ms() < m->due) continue;
        if (!m->enc && m->sweep_on >= 0) {          /* PAD-1339: off the last one */
            motor_switch(nid, m->sweep_on, 0);
            m->sweep_on = -1;
        }
        if (m->enc) {                   /* PAD-249: homed, or at a position */
            char b[96];
            m->pos = m->to;
            if (m->going == 0) m->homed = 1;
            snprintf(b, sizeof b, "[motor] %lu ms node %u motor %u %s "
                     "position %d\n", pad_ms(), nid, k,
                     m->going == 0 ? "homed at" : "arrived at", m->pos);
            m->going = -1;
            if (m->pos == 0) motor_switch(nid, m->stop[0], 1);
            motor_say(b);
            continue;
        }
        motor_switch(nid, motor_place_bit(m, m->going), 1);
        m->at = m->going;
        m->going = -1;
        {
            char b[96];
            if (m->at < 2)
                snprintf(b, sizeof b, "[motor] %lu ms node %u motor %u arrived "
                         "at end %d (input %d made)\n", pad_ms(), nid, k, m->at,
                         m->stop[(int)m->at]);
            else
                snprintf(b, sizeof b, "[motor] %lu ms node %u motor %u arrived "
                         "at input %d (made)\n", pad_ms(), nid, k, m->at - 2);
            motor_say(b);
        }
    }
}

/* On the WRITE, because cmd 51 asks for no reply (its reply-length byte is
 * 00) and so never reaches the reply builder, which runs when the game reads. */
static void motor_note(const unsigned char *p, int n)
{
    unsigned nid, k;
    struct nb_motor *m;
    char b[128];
    if (n < 5 || !(p[0] & 0x80)) return;
    if (p[2] != 0x51 && p[2] != 0x53 && p[2] != 0x54 && p[2] != 0x55) return;
    nid = (unsigned)p[0] & 0x3f;
    k = p[3];
    if (nid >= 64 || k >= NB_MOTORS) return;
    m = &nb_motors[nid][k];
    if (p[2] == 0x51) {
        if (n < 7 || m->cfg) return;
        m->cfg = 1;
        m->stop[0] = (p[4] & 0x40) ? (signed char)(p[4] & 0x3f) : -1;
        m->stop[1] = (p[5] & 0x40) ? (signed char)(p[5] & 0x3f) : -1;
        m->at = -1;
        m->going = -1;
        m->path_from = m->path_to = m->sweep_on = -1;            /* PAD-1339 */
        m->mv_from = m->mv_to = -1;                              /* PAD-1383 */
        m->enc = n >= 9 && ((p[7] & 0x40) || (p[8] & 0x40));   /* PAD-249 */
        nb_motor_cfg[nid] = 1;
        if (m->enc)
            snprintf(b, sizeof b, "[motor] node %u motor %u: ENCODER motor, "
                     "home on input %d, encoder inputs %d and %d%s\n", nid, k,
                     m->stop[0], p[7] & 0x3f, p[8] & 0x3f,
                     nb_motor_on() ? "" : " - PAD_NB_MOTOR=0, not answered");
        else
            snprintf(b, sizeof b, "[motor] node %u motor %u: cmd 53 stops on "
                     "input %d, cmd 54 on input %d%s\n", nid, k, m->stop[0],
                     m->stop[1],
                     nb_motor_on() ? "" : " - PAD_NB_MOTOR=0, not answered");
        motor_say(b);
        /* PAD-1184: an end-stop motor powers up at rest at its cmd 53 end
         * (HOME), that stop's switch made - where the game left it, and
         * where a real mech sits. With no switch made batman 1.14 sends the
         * turntable its test move only on a Guided Setup boot; on every later
         * boot it never commands it again (no Bat Phone turn in a game), and
         * switch 77 (TURNTABLE POS. #1 HOME) stays open for good. */
        if (!m->enc && nb_motor_on() && m->stop[0] >= 0) {
            m->at = 0;
            motor_switch(nid, m->stop[0], 1);
            snprintf(b, sizeof b, "[motor] node %u motor %u at rest at end 0 "
                     "(input %d made)\n", nid, k, m->stop[0]);
            motor_say(b);
        }
        return;
    }
    if (!m->cfg || !nb_motor_on()) return;
    motor_tick(nid);
    if (m->enc) {
        /* PAD-249: 53 homes it, 55 sends it to a position. A re-send of the
         * move under way is not a new move, as for the end-stop motor. */
        short to;
        int going;
        if (p[2] == 0x53) {
            going = 0;
            to = 0;
        } else if (p[2] == 0x55 && n >= 6) {
            going = 1;
            to = (short)(p[4] | (p[5] << 8));
        } else {
            return;
        }
        if (m->going == going && m->to == to) return;
        if (going == 1 && m->going < 0 && m->pos == to) return;  /* there */
        m->from = motor_pos(m);
        m->to = to;
        m->going = (signed char)going;
        m->start = pad_ms();
        m->due = m->start + motor_ms();
        if (going == 0) m->homed = 0;
        if (m->from == 0 && to != 0) motor_switch(nid, m->stop[0], 0);
        snprintf(b, sizeof b, "[motor] %lu ms node %u motor %u %s %d (cmd "
                 "%02x), %lu ms\n", pad_ms(), nid, k,
                 going ? "sent to position" : "homing from position",
                 going ? to : m->from, p[2], motor_ms());
        motor_say(b);
        return;
    }
    {
        /* PAD-955: cmd 55 on an end-stop motor runs it until the input its
         * byte 4 names (0x40|bit) is made - batman's turntable to TURNTABLE
         * POS. #2 (input 3, between its stops 2 and 4), its crane to
         * positions #2..#5 (inputs 9..12, between 13 and 8). Ignored, the
         * game sent both in attract and neither ever arrived. */
        int end;
        char spd[16];
        if (p[2] == 0x55) {
            if (!(p[4] & 0x40)) return;
            m->run55 = 1;               /* PAD-971: it reports its status */
            end = 2 + (p[4] & 0x3f);
            if (end - 2 == m->stop[0]) end = 0;     /* an end by its input */
            else if (end - 2 == m->stop[1]) end = 1;
        } else {
            end = p[2] == 0x53 ? 0 : 1;
        }
        if (m->going == end || (m->going < 0 && m->at == end)) return;
        {
            /* PAD-1383: from where the car is now - a place, or part way
             * along the move under way - at the speed this move names */
            int from_bit = motor_bit_now(m), to_bit = motor_place_bit(m, end);
            int from = m->going < 0 ? m->at : motor_bit_place(m, from_bit);
            /* PAD-1339: from a known place it passes the switches between */
            motor_path(nid, k, m, from, end);
            if (m->going < 0 && m->at >= 0)           /* it leaves where it is */
                motor_switch(nid, motor_place_bit(m, m->at), 0);
            m->travel = motor_travel(m, p, n, from_bit, to_bit);
            m->mv_from = (signed char)from_bit;
            m->mv_to = (signed char)to_bit;
        }
        spd[0] = 0;
        m->at = -1;
        m->going = (signed char)end;
        m->start = pad_ms();
        m->due = m->start + m->travel;
        if (p[2] == 0x55 && n >= 10)
            snprintf(spd, sizeof spd, ", speed %u", p[6]);
        if (end < 2)
            snprintf(b, sizeof b, "[motor] %lu ms node %u motor %u sent to end "
                     "%d (cmd %02x%s), arrives in %lu ms\n", pad_ms(), nid, k,
                     end, p[2], spd, m->travel);
        else
            snprintf(b, sizeof b, "[motor] %lu ms node %u motor %u sent to "
                     "input %d (cmd %02x%s), arrives in %lu ms\n", pad_ms(), nid,
                     k, end - 2, p[2], spd, m->travel);
        motor_say(b);
    }
}

/* ---- PAD-393: A STEPPER THE BOARD RUNS (godzilla_le's BUILDING) ---------
 *
 * godzilla_le 1.16's building is BuildingStepper -> StepperMotor (object
 * 0x7bbe64, node 10 motor 0). The board counts the steps; the game sends it
 * moves and polls a status. Read out of the game (device_building_stepper.cpp,
 * the wire builders at 0x5af3c8..0x5b4dc4):
 *
 *   cmd 32 (23-byte frame)  configure: motor, ..., byte 7 = 0x40|input of
 *        `32 00 00 3a 20 41 40 ...`   switch 93 (BUILDING DOWN), byte 8 =
 *                                     0x40|input of switch 92 (BUILDING UP)
 *   cmd 34 `34 <motor> <dir>`         home (0x5b4dc4, from 0x1d7a48)
 *   cmd 31 `31 <motor> <s16 steps> <speed u32> <accel u32> <decel u32> ..`
 *                                     a RELATIVE move (0x5b404c, from
 *                                     BuildingStepper::v[11] 0x1d7878)
 *   cmd 38+motor, no payload -> 5     status (0x5af5f0): u16, u16, flags
 *
 * The flags the update loop 0x1dc234 tests: 0x02 moving (a move is done when
 * it clears), 0x04 homed (clears the fault count), 0x08/0x10 a fault.
 *
 * WHAT ZEROS DID: the home proc 0x1d7a48 sends 34, waits for "not moving",
 * and sends 34 again until the status says homed. Nothing ever did, so the
 * game homed the building ~3600 times a run, polled its status ~42000 times,
 * and never got as far as a floor (no cmd 31 at all).
 *
 * THE FLOORS (0x1d77d8): the game's positions are counts from home, all
 * negative - floor 0 = 0, 1 = -2500, 2 = -5000, 3 = -7500, each less the
 * offset adjustment 359 (BUILDING STEPPER BIAS, 150 on a stock card: floor 0
 * is -150). Home is next to floor 0, where the game keeps it at rest.
 *
 * So the board plays the building: 34 runs it home (moving, then position 0,
 * homed, its home switch made), 31 runs it by the steps asked (moving, the
 * position stepping there, the home switch open while away), at
 * PAD_STEPPER_SPS steps a second (default 5000: floor 0 to floor 3 in 1.5 s).
 * The far switch closes at PAD_STEPPER_TRAVEL steps from home (default 7500).
 *
 * WHICH SWITCH IS HOME: BUILDING UP (the config's byte 8), because home is
 * beside floor 0, where the building rests between games and the floors are
 * the damage it takes. PAD-393 could only guess; PAD-656 (D&D LE's dragon, the
 * same board with two axes, its switches named HOME) settled the rule: cmd
 * 34's direction byte picks the end (stepper_ends). PAD_STEPPER_HOME=down
 * swaps them. The building starts between the switches, position unknown, as
 * on a machine at power on.
 *
 * D&D LE 1.10's dragon (PAD-656): node 10 motor 0 = left-right (byte 7 LR
 * HOME, byte 8 LR AWAY), motor 1 = up-down (byte 7 UD HOME, no byte 8), both
 * configured and homed (34 <m> 01) at boot, then moved by small positive
 * steps (attract: up-down 0 <-> 69, left-right 35 <-> 50). With motor 1
 * refused (one input) and motor 0 homed onto LR AWAY, the game showed
 * "OPERATOR ALERT! Dragon Jam - DEVICE MALFUNCTION" after a Start.
 *
 * PAD_STEPPER=0 restores the zero reply and stops the model. */
#define NB_STEPPERS 6

struct nb_stepper {
    unsigned char cfg;          /* cmd 32 seen for this motor              */
    signed char sw[2];          /* input bit: [0] home end, [1] far end    */
    signed char in[2];          /* the config's byte 7 / byte 8 inputs     */
    unsigned char homed;
    signed char going;          /* -1 idle, 0 homing, 1 a move             */
    long pos;                   /* steps from home, either side (PAD-656)   */
    long from, to;              /* the move under way                       */
    unsigned long start, due;   /* pad_ms() it began / ends                 */
    unsigned long moves, homes; /* counts, for the log                      */
    unsigned char made[2];      /* the end switches as last set             */
};
static struct nb_stepper nb_steppers[64][NB_STEPPERS];
static unsigned char nb_stepper_cfg[64];
/* PAD-1228: where each stepper was last sent, into padled (version 8) for a
 * reader that shows the mechanism - defined beside led_shm below. */
static void stepper_publish(unsigned nid, unsigned k, long pos);

static int stepper_on(void)
{
    static int v = -1;
    if (v < 0) {
        const char *e = getenv("PAD_STEPPER");
        v = !(e && e[0] == '0');
    }
    return v;
}

static long stepper_env(const char *name, long dflt, long lo)
{
    const char *e = getenv(name);
    long v = (e && *e) ? (long)atoi(e) : dflt;
    return v < lo ? dflt : v;
}

static long stepper_sps(void)
{
    static long v;
    if (!v) v = stepper_env("PAD_STEPPER_SPS", 5000, 1);
    return v;
}

static long stepper_travel(void)
{
    static long v;
    if (!v) v = stepper_env("PAD_STEPPER_TRAVEL", 7500, 1);
    return v;
}

static long stepper_pos(const struct nb_stepper *s)
{
    unsigned long e;
    if (s->going < 0) return s->pos;
    if (pad_ms() >= s->due || s->due <= s->start) return s->to;
    e = pad_ms() - s->start;
    return s->from + (s->to - s->from) * (long)e / (long)(s->due - s->start);
}

/* The two end switches for where it is now: home made at 0, the far one at
 * or past the travel. */
static void stepper_switches(unsigned nid, struct nb_stepper *s)
{
    long pos = stepper_pos(s);
    int moving = s->going >= 0 && pad_ms() < s->due, e;
    unsigned char made[2];
    made[0] = pos == 0 && !(moving && s->from == 0);
    made[1] = (pos < 0 ? -pos : pos) >= stepper_travel() &&
              !(moving && (s->from < 0 ? -s->from : s->from) >= stepper_travel());
    for (e = 0; e < 2; e++) {
        motor_switch(nid, s->sw[e], made[e]);
        if (made[e] != s->made[e]) {
            char b[96];
            s->made[e] = made[e];
            snprintf(b, sizeof b, "[stepper] %lu ms node %u %s switch (input %d) %s\n",
                     pad_ms(), nid, e ? "far-end" : "home", s->sw[e], made[e] ? "made" : "open");
            motor_say(b);
        }
    }
}

static void stepper_tick(unsigned nid)
{
    unsigned k;
    if (nid >= 64 || !nb_stepper_cfg[nid] || !stepper_on()) return;
    for (k = 0; k < NB_STEPPERS; k++) {
        struct nb_stepper *s = &nb_steppers[nid][k];
        char b[128];
        if (!s->cfg || s->going < 0 || pad_ms() < s->due) continue;
        s->pos = s->to;
        if (s->going == 0) s->homed = 1;
        snprintf(b, sizeof b, "[stepper] %lu ms node %u motor %u %s, "
                 "position %ld\n", pad_ms(), nid, k,
                 s->going == 0 ? "homed" : "arrived", s->pos);
        s->going = -1;
        stepper_switches(nid, s);
        motor_say(b);
    }
}

/* A move from where it is now to `to`, timed by the distance. */
static void stepper_go(unsigned nid, unsigned k, int going, long to)
{
    struct nb_stepper *s = &nb_steppers[nid][k];
    long d;
    char b[160];
    s->from = stepper_pos(s);
    s->to = to;
    s->going = (signed char)going;
    s->start = pad_ms();
    d = s->to - s->from;
    if (d < 0) d = -d;
    s->due = s->start + (unsigned long)(d * 1000 / stepper_sps());
    if (s->due == s->start) s->due++;
    if (going == 0) s->homes++;
    else s->moves++;
    stepper_publish(nid, k, to);
    stepper_switches(nid, s);           /* it leaves the switch it was on */
    snprintf(b, sizeof b, "[stepper] %lu ms node %u motor %u %s %ld -> %ld "
             "(%ld steps), %lu ms\n", pad_ms(), nid, k,
             going == 0 ? "homing" : "move", s->from, s->to, s->to - s->from,
             s->due - s->start);
    motor_say(b);
}

/* Which configured input is home (PAD-656). cmd 34's last byte is the way
 * home: 1 runs it to byte 7's input, 0 to byte 8's. D&D LE homes both dragon
 * axes with 1, and its byte 7 inputs are the ones named HOME (LR HOME, UD
 * HOME; byte 8 = LR AWAY, and none on the up-down axis); godzilla_le homes the
 * building with 0, so its home is byte 8, BUILDING UP - PAD-393's pick. The
 * one-input steppers agree: Rush LE and John Wick home with 1 and name byte 7,
 * James Bond 60th LE's four with 0 and name byte 8. A direction with no input
 * there homes to the one there is. PAD_STEPPER_HOME=down turns the rule
 * round. Returns 1 when home moved to the other end. */
static int stepper_ends(struct nb_stepper *s, unsigned dir)
{
    const char *h = getenv("PAD_STEPPER_HOME");
    int e = dir ? 0 : 1, was = s->sw[0];
    if (h && (h[0] == 'd' || h[0] == 'D')) e = !e;
    if (s->in[e] < 0) e = !e;
    s->sw[0] = s->in[e];
    s->sw[1] = s->in[!e];
    return was != s->sw[0];
}

/* On the write: 32 configures, 34 homes, 31 moves. */
static void stepper_note(const unsigned char *p, int n)
{
    unsigned nid, k;
    struct nb_stepper *s;
    if (n < 5 || !(p[0] & 0x80)) return;
    if (p[2] != 0x31 && p[2] != 0x32 && p[2] != 0x34) return;
    nid = (unsigned)p[0] & 0x3f;
    k = p[3];
    if (nid >= 64 || k >= NB_STEPPERS) return;
    s = &nb_steppers[nid][k];
    if (p[2] == 0x32) {
        char b[160];
        /* only the 23-byte stepper frame, an end named as an input (PAD-656:
         * D&D LE's up-down axis has one, byte 7 = UD HOME, byte 8 = 00) */
        if (n < 23 || p[1] != 0x14 || !((p[7] | p[8]) & 0x40)) return;
        if (s->cfg) return;
        s->cfg = 1;
        s->in[0] = (p[7] & 0x40) ? (signed char)(p[7] & 0x3f) : -1;
        s->in[1] = (p[8] & 0x40) ? (signed char)(p[8] & 0x3f) : -1;
        stepper_ends(s, 0);             /* until a 34 says which way home is */
        s->going = -1;
        s->homed = 0;
        s->pos = -stepper_travel() / 2;     /* between the switches */
        nb_stepper_cfg[nid] = 1;
        snprintf(b, sizeof b, "[stepper] node %u motor %u: inputs %d (byte 7) "
                 "and %d (byte 8), far end %ld steps from home, %ld steps/s%s\n",
                 nid, k, s->in[0], s->in[1], stepper_travel(), stepper_sps(),
                 stepper_on() ? "" : " - PAD_STEPPER=0, not answered");
        motor_say(b);
        if (stepper_on()) stepper_switches(nid, s);
        return;
    }
    if (!s->cfg || !stepper_on()) return;
    stepper_tick(nid);
    if (p[2] == 0x34) {
        if (n >= 6 && stepper_ends(s, p[4])) {
            /* home is the other end from the one assumed: where it is now
             * is not known any more */
            char b[128];
            s->going = -1;
            s->homed = 0;
            s->pos = -stepper_travel() / 2;
            stepper_switches(nid, s);
            snprintf(b, sizeof b, "[stepper] %lu ms node %u motor %u: home "
                     "toward direction %u = input %d, far end input %d\n",
                     pad_ms(), nid, k, p[4], s->sw[0], s->sw[1]);
            motor_say(b);
        }
        if (s->going == 0) return;          /* already on its way home */
        stepper_go(nid, k, 0, 0);
        return;
    }
    if (n >= 6) {                           /* 31: relative steps */
        long steps = (short)(p[4] | (p[5] << 8)), to;
        if (!steps) return;
        to = stepper_pos(s) + steps;
        /* no stop at home: which side of it the positions lie is the
         * title's (godzilla's floors are negative, the dragon's and Bond
         * 60th's moves positive), and the game asks only for places it can
         * reach (PAD-656) */
        if ((to < 0 ? -to : to) > stepper_travel() + 2000)
            to = to < 0 ? -(stepper_travel() + 2000) : stepper_travel() + 2000;
        stepper_go(nid, k, 1, to);
    }
}

/* The cmd 38+motor reply, into p[0..4]; 0 = not a stepper here, leave it. */
static int stepper_status(unsigned nid, unsigned k, unsigned char *p)
{
    struct nb_stepper *s;
    long pos;
    if (nid >= 64 || k >= NB_STEPPERS || !stepper_on()) return 0;
    s = &nb_steppers[nid][k];
    if (!s->cfg) return 0;
    stepper_tick(nid);
    pos = stepper_pos(s);
    p[0] = (unsigned char)(pos & 0xff);
    p[1] = (unsigned char)((pos >> 8) & 0xff);
    p[2] = (unsigned char)(s->to & 0xff);
    p[3] = (unsigned char)((s->to >> 8) & 0xff);
    p[4] = (unsigned char)((s->going >= 0 ? 0x02 : 0) | (s->homed ? 0x04 : 0));
    {   /* what the game was told, each time the flags change */
        static unsigned char last[64][NB_STEPPERS];
        if (last[nid][k] != (unsigned char)(p[4] | 0x80)) {
            char b[96];
            last[nid][k] = (unsigned char)(p[4] | 0x80);
            snprintf(b, sizeof b, "[stepper] %lu ms node %u motor %u status "
                     "flags %02x position %ld\n", pad_ms(), nid, k, p[4], pos);
            motor_say(b);
        }
    }
    return 1;
}

/* ---- PAD-256: A COIL THAT RUNS A MOTOR UNTIL A SWITCH (jaws_le's SHARK) ----
 *
 * jaws_le 1.02's shark is not a board motor. SharkMotor derives from
 * SingleDirectionCoilMotor: an ordinary coil output (SHARK MOTOR UP/DOWN, node
 * 9 index 0) turns a cam one way round, and two switches say where it is
 * (SHARK UP-MAG SW input 12, SHARK DOWN-MAG SW input 13). The game does not
 * time the motor itself - it hands the board a coil RULE and lets the board
 * stop it. On the wire (rig 2 trace, 2026-09-28):
 *
 *   cmd 41 `41 00 5a e8 03 00 .. [26]=00 .. [30]=4c ..`  rule for coil 0:
 *          power 0x5a, and byte 30 = the input that STOPS it (0x40|12, UP)
 *   cmd 40 `40 00` (the short, 6-byte frame)             run coil 0 now
 *   cmd 41 `41 00 00 ...`                                rule cleared
 *
 * Byte 26 is the input that FIRES a coil - the same title's RIGHT POP BUMPER
 * rule carries 0x5d there, input 29, which is that pop bumper's switch - so a
 * rule with a stop input and no firing input is a motor run to a switch. The
 * game's move task (0x5134c) then waits up to 10 s for the target switch to
 * read active (0x571cdc), clears the rule, and retries. Nothing moved the
 * switches, so from Start it ran the shark for 10 s of every 12.5, for ever:
 * 11 runs in 120 s, the target DOWN every time after the first two (UP).
 *
 * So the board plays the cam: the short 40 starts the coil toward the rule's
 * stop input; the input the motor last stopped on opens at once (the cam
 * leaves it) and the stop input closes PAD_MOTOR_MS later, into the MERGE
 * tagged `m` like PAD-237's car. A rule cleared before that is the coil off:
 * the move is dropped where it is. The shark starts at neither switch, as the
 * car starts between its stops.
 *
 * NOT this: SHARK POSITION 1..7 (inputs 32..38), which the ticket that asked
 * for this expected here. They belong to the FIN (FinMotor, the "9g: Serial
 * Motor Driver Board"), a board-run motor configured by cmd 51 with stops on
 * inputs 38 and 32 - PAD-237's end-stop model already answers its cmd 53 / 54,
 * and 90 s from Start the game sent the fin no move at all.
 *
 * NOT a motor either (PAD-1239): a HELD coil that a switch lets go. Rush LE's
 * TROUGH LOCK (node 9 coil 0) is held up until a ball crosses SIDE SCOOP OPTO
 * (input 16), re-sent with a short 40 every ~258 ms while it waits:
 *
 *   cmd 41 `41 00 ff 03 00 50 2c 01 .. [26]=00 .. [30]=d0 ..`
 *          pulse ff for 3 ticks, then HOLD at 0x50 (byte 7, 300 ticks), and
 *          byte 30 = 0x80|0x40|16
 *
 * Played as a motor, the opto closed 600 ms after the ball landed on LOWER
 * SIDE SCOOP and stayed closed: the game never kicked the scoop and called
 * it SIDE SCOOP DEVICE MALFUNCTION (emulator, rush_le 1.19; the reporter's
 * photos). Every motor rule seen - jaws_le's shark `5a e8 03 00`, rush_le's
 * topper `46 e8 03 00` [30]=44, pokemon_le's balloon on Spike 3 - runs on a
 * 1000-tick pulse with NO hold and a plain 0x40 stop byte. So a rule with a
 * hold power, or 0x80 on its stop byte, is a coil the switch releases, and
 * the model leaves its switch to the ball.
 *
 * PAD_COIL_MOTOR=0 turns this off (the comparison run). */
#define COIL_MOTOR_IDX 16

struct coil_motor {
    signed char stop;           /* the rule's stop input; -1 = not a motor rule */
    signed char at;             /* the input it stopped on; -1 = none known     */
    signed char going;          /* the input it is running to; -1 = idle        */
    unsigned long due;          /* pad_ms() it gets there                       */
};
static struct coil_motor coil_motors[64][COIL_MOTOR_IDX];
static unsigned char coil_motor_any[64];

static int coil_motor_on(void)
{
    static int v = -1;
    if (v < 0) {
        const char *e = getenv("PAD_COIL_MOTOR");
        v = (e && e[0] == '0') ? 0 : 1;
    }
    return v;
}

static void coil_motor_tick(unsigned nid)
{
    unsigned k;
    if (nid >= 64 || !coil_motor_any[nid]) return;
    for (k = 0; k < COIL_MOTOR_IDX; k++) {
        struct coil_motor *c = &coil_motors[nid][k];
        char b[112];
        if (c->going < 0 || pad_ms() < c->due) continue;
        motor_switch(nid, c->going, 1);
        c->at = c->going;
        c->going = -1;
        snprintf(b, sizeof b, "[motor] %lu ms node %u coil %u reached its "
                 "stop switch (input %d made)\n", pad_ms(), nid, k, c->at);
        motor_say(b);
    }
}

/* On the write, beside motor_note: cmd 41 (a coil's rule) and the short
 * cmd 40 (run that coil now). The 14-byte cmd 40 is coil_publish()'s. */
static void coil_motor_note(const unsigned char *p, int n)
{
    unsigned nid, k;
    struct coil_motor *c;
    char b[128];
    if (n < 6 || !(p[0] & 0x80) || (p[2] != 0x41 && p[2] != 0x40)) return;
    nid = (unsigned)p[0] & 0x3f;
    k = p[3];
    if (nid >= 64 || k >= COIL_MOTOR_IDX || !coil_motor_on()) return;
    c = &coil_motors[nid][k];
    if (!coil_motor_any[nid]) {
        unsigned j;
        for (j = 0; j < COIL_MOTOR_IDX; j++)
            coil_motors[nid][j].stop = coil_motors[nid][j].at =
                coil_motors[nid][j].going = -1;
        coil_motor_any[nid] = 1;
    }
    coil_motor_tick(nid);
    if (p[2] == 0x41) {
        signed char stop = -1;
        /* a stop input, no firing input, no hold and no 0x80 on the stop:
         * a held coil a switch releases is not a motor (PAD-1239) */
        if (n >= 31 && (p[30] & 0x40) && !(p[30] & 0x80) && !(p[26] & 0x40) && !p[7])
            stop = (signed char)(p[30] & 0x3f);
        if (stop == c->stop) return;        /* the board re-init's re-send */
        if (stop >= 0) {
            snprintf(b, sizeof b, "[motor] %lu ms node %u coil %u: runs until "
                     "input %d\n", pad_ms(), nid, k, stop);
            motor_say(b);
        } else if (c->going >= 0) {
            snprintf(b, sizeof b, "[motor] %lu ms node %u coil %u: rule cleared "
                     "before input %d - stopped\n", pad_ms(), nid, k, c->going);
            motor_say(b);
            c->going = -1;
        }
        c->stop = stop;
        return;
    }
    if (p[1] != 3 || c->stop < 0) return;   /* only the short 40, on a motor */
    if (c->going == c->stop || (c->going < 0 && c->at == c->stop)) return;
    if (c->at >= 0) motor_switch(nid, c->at, 0);         /* the cam leaves it */
    c->at = -1;
    c->going = c->stop;
    c->due = pad_ms() + motor_ms();
    snprintf(b, sizeof b, "[motor] %lu ms node %u coil %u on, input %d in "
             "%lu ms\n", pad_ms(), nid, k, c->going, motor_ms());
    motor_say(b);
}

/* [sw] - every EDGE in the MERGED switch state, logged at the point the shim
 * consumes it. This is the switch-input instrument the rig lacked: a click on
 * the virtual playfield, a plunge.py sequence and a keyboard flipper all funnel
 * through here, and "the script pressed it" and "the game was handed it" are
 * different claims - only the second one is evidence.
 *
 * It reads the MERGED array on purpose, not held[]: the merge is what the game
 * is handed, so an edge here is an edge the game saw. That also keeps the
 * measurement comparable across the split - before it, held[] and the merge
 * were the same thing, so a before/after run compares like with like. Which is
 * how the two-writers clobber was finally measured rather than argued about:
 * with one array, a 3000 ms `swpoke.py 53` logged its `-53` at the next key
 * event instead of 3000 ms later, and plunge.py's `-66` was followed by a `+66`
 * nobody asked for.
 *
 * One line per generation bump that changed anything, and each edge carries the
 * LETTER OF WHOEVER MOVED IT: "[sw] 12345 ms +59k -66l" is a key press and a
 * plunge. padsw.h owns the alphabet. That letter is what makes the line
 * REPLAYABLE rather than merely readable - without it a replay cannot tell
 * David's flipper from autoattract's Service Back, and re-delivering the second
 * one fights the next run's own autoattract. `?` means nobody said, which is
 * either a writer that has not been taught to tag itself or an edge the merge
 * saw between two tags.
 *
 * PAD_SW_LOG=0 turns it off; the budget stops a runaway (a stuck writer
 * bumping gen forever) from flooding the log. watch.sh forwards these to its
 * [event] stream. */
static void sw_shm_edges(void)
{
    static unsigned char prev[256];
    static int primed;
    /* PAD-764: a recording (runrec.py) is this log, so it has to last a whole
     * session: David's ten minutes of Godzilla were 315 lines, and 2000 was an
     * hour's play. Still a bound for a writer bumping gen forever. */
    static int budget = 200000;
    static int pause_primed;
    static unsigned pause_seen;
    static int on = -1;
    char line[160];
    int n, len, count = 0;
    if (on == -1) { char *q = getenv("PAD_SW_LOG"); on = !(q && *q == '0'); }
    if (!sw_shm || sw_shm->magic != PADSW_MAGIC) return;
    /* The clock goes out even with the log off, because it is not part of the
     * log: swreplay.py needs the guest's millisecond to schedule against, and a
     * replay run has every reason to want PAD_SW_LOG on but no reason to
     * REQUIRE it. pad_ms() first, because the base is armed lazily. */
    (void)pad_ms();
    sw_shm->guest_t0_ms = (unsigned)pad_ms_base;
    /* PAD-764: THE TIME THE GAME SPENT FROZEN, beside the edges. Every [sw]
     * stamp is the raw CLOCK_MONOTONIC, but a Pause (padglhost, PAD-204) takes
     * its length off every clock the game reads, so a replay that times a
     * paused session's edges on the raw stamps hands every edge after the
     * pause late by the pause. The total as this boot first finds it (a
     * Restart game keeps the block, and the total, of the boot before) and
     * every change after: swreplay.py takes it off the stamps. The guest is
     * stopped while frozen, so a change is seen when it resumes. */
    if (!pause_primed || sw_shm->paused_ms != pause_seen) {
        char pl[96];
        pause_seen = sw_shm->paused_ms;
        snprintf(pl, sizeof pl, "[pause] %lu ms frozen %u ms in all%s\n",
                 pad_ms(), pause_seen, pause_primed ? "" : " (at boot)");
        pause_primed = 1;
        logmsg(pl);
    }
    if (!on || budget <= 0) return;
    sw_shm_merge();
    if (!primed) {
        for (n = 0; n < 256; n++) prev[n] = sw_mrg[n];
        primed = 1;
        return;
    }
    len = snprintf(line, sizeof line, "[sw] %lu ms", pad_ms());
    for (n = 0; n < 256; n++) {
        unsigned char cur = sw_mrg[n];
        if (cur == prev[n]) continue;
        prev[n] = cur;
        if (len < (int)sizeof line - 10)
            len += snprintf(line + len, sizeof line - len, " %c%d%c",
                            cur ? '+' : '-', n,
                            sw_src[n] ? sw_src[n] : '?');
        count++;
    }
    if (!count) return;
    snprintf(line + len, sizeof line - len, "\n");
    logmsg(line);
    if (--budget == 0) logmsg("[sw] edge budget spent (PAD_SW_LOG)\n");
}

/* THE HOST DOES NOT OWN THE LATCHING SWITCHES UNTIL IT HAS SPOKEN.
 *
 * sw_hold_init() skips sw_rest_ids[] whenever PAD_SW_SHM is set, on the theory
 * that padglhost defaults them ON so forcing them here would only stop `C` from
 * opening the door again. The first half of that is true; the timing is not.
 * padglhost latches its toggles and publishes inside win_open(), and win_open()
 * runs when the WINDOW opens - on the game's first rendered frame, which is
 * tens of seconds into the boot. Until then held[] is all zeroes, and all-zeroes
 * means COIN DOOR OPEN and TROUGH EMPTY, straight through the part of the boot
 * that latches the door into [0x706464] and decides whether the ball devices
 * have their balls.
 *
 * So the machine-at-rest set applies until gen becomes non-zero, and not one
 * scan longer: padglhost writes gen=1 in sw_shm_open() before it publishes
 * anything, so a non-zero gen means "the host is now authoritative" and `C`
 * works exactly as before. PAD_SW_REST=0 still disables the whole thing. */
static int sw_rest_pending(unsigned id)
{
    static int said;
    unsigned i;
    char *p;
    if (!sw_rest_on) return 0;
    /* Only meaningful when a HOST is expected. With PAD_SW_SHM unset the ids are
     * already in sw_active[] and this would just log a confusing line. */
    p = getenv("PAD_SW_SHM");
    if (!p || !*p) return 0;
    /* sw_shm->gen, NOT sw_shm_gen(): this asks specifically whether the HOST
     * has published, and sw_shm_gen() now also counts the script generation. A
     * script that wrote before padglhost's window opened would otherwise end
     * the machine-at-rest set early, which is the very window this exists for. */
    if (sw_shm && sw_shm->magic == PADSW_MAGIC && sw_shm->gen) {
        if (said == 1) {
            said = 2;
            logmsg("[swrest] host published - it now owns the door and the trough\n");
        }
        return 0;
    }
    if (!said) {
        said = 1;
        logmsg("[swrest] host has not published yet - holding the machine at rest\n");
    }
    sw_rest_resolve();                 /* item 27: per-title trough ids */
    for (i = 0; i < sw_rest_n; i++)
        if (sw_rest_set[i] == id) return 1;
    return 0;
}

/* ★ PAD-826: SPARE INPUTS - a board input the game has no switch on. The scan
 * above only ever places the game's own switches, so every other bit goes out 0,
 * and a mode reading a spare input (pad_mode_runtime.c, pm_spare_shot) could
 * never be shown one opening and closing. /dump/spare_in sets them: one line per
 * input, `<node> <bit> <level>` (level 0 or 1), re-read at most every 200 ms, so
 * a job flips an input by rewriting the file. Only bits the file names change,
 * and only on boards that already answer the scan; with no file nothing changes.
 * A real board's unwired input reads whatever its pull leaves it at - 1 on a
 * pulled-up input - which is what `<node> <bit> 1` stands in for.
 *
 * `pullup` on a line of its own: every input no switch of the game's is on
 * reads 1, as a Stern board's open inputs do. WITHOUT IT THE FIRST SCAN OF A
 * BOARD LOOKS LIKE A CLOSE (the PAD-826 sweep): the game keeps a board's bits
 * at 1 until it scans the board, and this shim scans a board only when it has
 * news, so on a board with no news for a while the first scan came seconds into
 * attract and took every unused input from 1 to 0 at once. The lines naming a
 * bit win over it. Write the file whole (a temporary name, then a rename): a
 * read between a truncate and the write sees no lines at all. */
#define SPARE_IN_MAX 16
static void sw_spare_in(unsigned nid, unsigned char out[8], const unsigned char named[8])
{
    static unsigned char sn[SPARE_IN_MAX], sb[SPARE_IN_MAX], sl[SPARE_IN_MAX];
    static int n_spare = -1, pullup;
    static unsigned long read_at;
    static unsigned char said[64][64];
    int i;
    if (n_spare < 0 || pad_ms() - read_at >= 200) {
        char buf[512];
        long r = 0;
        int fd = real_open("/dump/spare_in", 0, 0);
        read_at = pad_ms();
        n_spare = 0;
        pullup = 0;
        if (fd >= 0) {
            long (*rd)(int, void *, unsigned long) = dlsym(RTLD_NEXT, "read");
            if (rd) r = rd(fd, buf, sizeof buf - 1);
            real_close(fd);
        }
        if (r > 0) {
            char *p = buf;
            buf[r] = 0;
            while (*p && n_spare < SPARE_IN_MAX) {
                unsigned v[3] = { 0, 0, 0 }, k;
                while (*p == ' ' || *p == '\t') p++;
                if (!strncmp(p, "pullup", 6)) pullup = 1;
                for (k = 0; k < 3; k++) {
                    while (*p == ' ' || *p == '\t') p++;
                    if (*p < '0' || *p > '9') break;
                    while (*p >= '0' && *p <= '9') v[k] = v[k] * 10 + (unsigned)(*p++ - '0');
                }
                if (k == 3 && v[0] < 64 && v[1] < 64) {
                    sn[n_spare] = (unsigned char)v[0];
                    sb[n_spare] = (unsigned char)v[1];
                    sl[n_spare] = (unsigned char)(v[2] ? 1 : 0);
                    n_spare++;
                }
                while (*p && *p != '\n') p++;
                if (*p) p++;
            }
        }
    }
    if (pullup)
        for (i = 0; i < 8; i++) out[i] |= (unsigned char)~named[i];
    for (i = 0; i < n_spare; i++) {
        if (sn[i] != nid) continue;
        if (sl[i]) out[sb[i] >> 3] |= (unsigned char)(1u << (sb[i] & 7));
        else out[sb[i] >> 3] &= (unsigned char)~(1u << (sb[i] & 7));
        if (nid < 64 && said[nid][sb[i]] != sl[i] + 1) {
            char m[96];
            said[nid][sb[i]] = (unsigned char)(sl[i] + 1);
            snprintf(m, sizeof m, "[sparein] %lu ms node %u bit %u -> %u\n", pad_ms(), nid, sb[i], sl[i]);
            logmsg(m);
        }
    }
}

static int sw_scan_bytes(unsigned nid, unsigned char out[8])
{
    unsigned st, n, id;
    int placed = 0;
    unsigned char named[8] = { 0, 0, 0, 0, 0, 0, 0, 0 };

    out[0] = out[1] = out[2] = out[3] = 0;
    out[4] = out[5] = out[6] = out[7] = 0;
    /* THIS IS WHERE THE SECOND TITLE DIED. Both addresses are Godzilla Pro
     * 1.15.0's and TMNT's image stops well short of them, so the two loads at
     * the top of this function - before any check ran - killed the game 0.06 s
     * in. Resolve first, and answer "no switch state" for a title whose table
     * we cannot find, which costs the keyboard and costs the game nothing. */
    if (!SW_STRUCT || !SW_COUNT) return 0;
    st = tread(SW_STRUCT);
    n  = tread(SW_COUNT);
    if (!sw_ok(st) || n > 4096) return 0;
    sw_hold_init();
    sw_shm_init();

    for (id = 1; id < n; id++) {
        const unsigned char *e =
            (const unsigned char *)(unsigned long)(st + id * 32);
        unsigned bit  = *(const unsigned short *)(e + 18);
        unsigned node = e[20];
        unsigned cfg  = *(const unsigned *)(e + 8);
        int level;
        if (node != nid || bit >= 64) continue;
        level = sw_inactive_level(cfg);
        {
            int held = (id < sizeof sw_active && sw_active[id]) ||
                       sw_shm_held(id) || (int)id == pad_tap_id ||
                       sw_rest_pending(id);
            /* sw_shm_held() ran the merge, so sw_owed[] is current by the time
             * it is read - order matters and this is why the call is not
             * short-circuited away. An OWED closure is one whose release was
             * deferred because the game had not looked yet; report it made for
             * this scan and count the scan down. See the long comment on
             * sw_owed[] - this is item 17's whole fix. */
            if (!held && id < 256 && sw_owed[id]) {
                held = 1;
                if (--sw_owed[id] == 0 && sw_latch_budget > 0) {
                    char m[140];
                    sw_latch_budget--;
                    /* TWO numbers, because the first version printed one and
                     * mislabelled it. `closure` is how long the switch was
                     * really made; `waited` is how long it then sat owed before
                     * node `nid` was scanned at all - and THAT is the number
                     * this item is about, since it is the game's sampling gap
                     * measured directly. Printing press-to-scan as "the
                     * closure" made a 30 ms poke look like a 593 ms one. */
                    snprintf(m, sizeof m,
                             "[swlatch] %lu ms id=%u node=%u closure=%lu ms "
                             "waited=%lu ms for a scan (held %u)\n",
                             pad_ms(), id, nid,
                             sw_shut_at[id] - sw_made_at[id],
                             pad_ms() - sw_shut_at[id], sw_latch_scans());
                    logmsg(m);
                }
            } else if (held && id < 256) {
                /* On the wire as made, so nothing is owed for this closure. */
                sw_served[id] = 1;
                sw_owed[id] = 0;
            }
            /* THE RIP OVERRIDES A HOLD on purpose: the game diffs levels, so
             * "made forever" is one closure and a rip has to keep making
             * edges. See the long comment on sw_spin_on[]. */
            if (id < 256 && sw_shm && sw_shm->magic == PADSW_MAGIC &&
                sw_shm->spin[id]) {
                if (!sw_spin_on[id]) {
                    sw_spin_on[id] = 1;
                    sw_spin_phase[id] = 1;     /* first scan reports MADE */
                    sw_spin_scans[id] = 0;
                    sw_spin_made[id] = 0;
                    sw_spin_t0[id] = pad_ms();
                    if (sw_spin_budget > 0) {
                        char m[96];
                        sw_spin_budget--;
                        snprintf(m, sizeof m,
                                 "[swspin] %lu ms id=%u node=%u rip START\n",
                                 pad_ms(), id, nid);
                        logmsg(m);
                    }
                }
                held = sw_spin_phase[id];
                sw_spin_phase[id] ^= 1;
                sw_spin_scans[id]++;
                sw_spin_made[id] += held;
            } else if (id < 256 && sw_spin_on[id]) {
                /* The flag cleared: stop overriding - the merge is OPEN unless
                 * something really holds it - and state what was delivered.
                 * closures/s IS the per-node scan rate over two, measured on
                 * the live game; no other instrument has ever had it. */
                sw_spin_on[id] = 0;
                if (sw_spin_budget > 0) {
                    char m[160];
                    unsigned long dt = pad_ms() - sw_spin_t0[id];
                    sw_spin_budget--;
                    if (!dt) dt = 1;
                    snprintf(m, sizeof m,
                             "[swspin] %lu ms id=%u node=%u rip END: "
                             "%u closures in %lu ms (%lu/s; node scanned "
                             "%u times, %lu scans/s)\n",
                             pad_ms(), id, nid, sw_spin_made[id], dt,
                             (unsigned long)sw_spin_made[id] * 1000ul / dt,
                             sw_spin_scans[id],
                             (unsigned long)sw_spin_scans[id] * 1000ul / dt);
                    logmsg(m);
                }
            }
            if (held) level = !level;
        }

        /* ---- THE SELF-CORRECTING RESYNC IS GONE, AND MUST NOT COME BACK ---
         *
         * There used to be a phase machine here that read back entry[+24], and
         * on a persistent disagreement deliberately put the WRONG bit on the
         * wire for one reply so the next honest one would land with a fresh odd
         * pending count. It fired 210 times per run and it was chasing a defect
         * that lived in this file: the 0x11 reply was being XOR-scrambled with
         * rol8(frame checksum, c) while the game decoded with a key of zero.
         * See the key comment on the 0x11 branch of the reply builder.
         *
         * With the key right, the band-aid measured ZERO firings across a full
         * 115 s run - it had nothing left to correct - so it is deleted rather
         * than left switched off. Anything that starts injecting deliberate
         * extra edges again is papering over a new decode bug; find that
         * instead. PAD_SW_PEND is the instrument: it prints the bit the shim
         * sent next to the bit the game recorded in NodeRec.cur[], and those
         * two must be equal on every single sample. */
        if (id < 256) sw_sent[id] = (unsigned char)level;
        named[bit >> 3] |= (unsigned char)(1u << (bit & 7));   /* PAD-826: a switch of the game's is here */
        if (level) out[bit >> 3] |= (unsigned char)(1u << (bit & 7));
        placed = 1;
    }
    if (placed) sw_spare_in(nid, out, named);   /* PAD-826: inputs the game has no switch on */
    return placed;
}

/* PAD_SW_TAP=<ids> / PAD_SW_TAP_AT=<bus writes> - press and RELEASE each id in
 * turn, through the scan, so the game sees a real edge pair. Separate from the
 * old PAD_SW_PRESS, which calls 0x1da600 directly and is inert. */
/* PAD_SW_WATCH=<ids> - log the THREE representations of these ids on every bus
 * write, bounded. This is the instrument that says where a press stops:
 *   lvl   entry[+24], the electrical level the scan wrote
 *   log   0x1e6d90(id), the same thing converted to logical (inverting)
 *   raw   raw[id], the debounced state 0x1e67c4 returns
 *   bmp   bit (id&15) of the packed bitmap at 0x7e29ec+0x60+(id>>4)*2
 * A press that moves lvl but not raw/bmp has reached the scan and stopped at
 * the debounce; one that moves none of them never reached the game at all. */
static void sw_watch(void)
{
    static char *list = (char *)-1;
    static int budget = 600;
    static unsigned n;
    unsigned st, raw, cnt;
    char line[300];
    char *p;
    int k = 0;

    if (list == (char *)-1) list = getenv("PAD_SW_WATCH");
    if (!list || !*list || budget <= 0) return;
    if (++n % 20) return;
    st  = tread(SW_STRUCT);
    raw = tread_at(SW_STRUCT, 4);
    cnt = tread(SW_COUNT);
    if (!sw_ok(st) || !sw_ok(raw) || cnt > 4096) return;
    budget--;
    k = snprintf(line, sizeof line, "[swwatch] n=%-6u", n);
    for (p = list; *p && k < (int)sizeof line - 60; ) {
        unsigned id = 0;
        const unsigned char *e;
        unsigned cfg, lvl, lg, bmp;
        while (*p >= '0' && *p <= '9') id = id * 10 + (unsigned)(*p++ - '0');
        while (*p && (*p < '0' || *p > '9')) p++;
        if (!id || id >= cnt) continue;
        e   = (const unsigned char *)(unsigned long)(st + id * 32);
        cfg = *(const unsigned *)(e + 8);
        lvl = e[24];
        lg  = sw_ok(cfg) && (*(const unsigned short *)(unsigned long)(cfg + 28) & 4)
              ? lvl : (lvl ^ 1u);
        bmp = (*(const unsigned short *)(unsigned long)
                (0x7e29ecu + 0x60u + (id >> 4) * 2u) >> (id & 15)) & 1u;
        k += snprintf(line + k, sizeof line - (unsigned)k,
                      "  id=%u lvl=%u log=%u raw=%u bmp=%u", id, lvl, lg,
                      ((const unsigned char *)(unsigned long)raw)[id], bmp);
    }
    snprintf(line + k, sizeof line - (unsigned)k, "\n");
    logmsg(line);
}

/* Milliseconds since the first call. Bus-write counts looked like a clock and
 * are not one: the service loop's rate swings between ~50/s and ~212/s
 * depending on what the game is doing, so a tap scheduled at "write 8000"
 * landed at 38 s in one run and never fired at all in the next. Anything that
 * has to happen at a known MOMENT gets a real clock. */
static unsigned long pad_ms(void)
{
    static int (*cg)(int, void *);
    unsigned long t[2] = { 0, 0 };
    unsigned long ms;
    if (!cg) cg = dlsym(RTLD_NEXT, "clock_gettime");
    if (!cg) return 0;
    cg(1 /* CLOCK_MONOTONIC */, t);
    ms = t[0] * 1000ul + t[1] / 1000000ul;
    if (!pad_ms_base) pad_ms_base = ms;
    return ms - pad_ms_base;
}

/* ---- PAD_AUDIO_DUMP=<seconds> : the audio subsystem, without a crash --------
 *
 * Everything below already existed, but ONLY inside the SIGSEGV handler, which
 * means the one run that could report the state of the mixer was the one run
 * that had already fallen over. "the game writes no PCM" has been carried in
 * the handoff for several passes on the strength of that, i.e. on a snapshot
 * taken at the queue-null fault and never re-checked once the fault was gone.
 *
 * Time based, not bus-write based: a game sitting in a menu barely touches the
 * node bus, and a counter that stops looks exactly like a subsystem that
 * stopped. Driven from both the node bus write path and the SPI spin.
 *
 * What each line answers:
 *   [aud] writei    - has snd_pcm_writei EVER been called (frames + calls)
 *   [aud] voice[n]  - the 8 mixer slots: which have a stream and a queue
 *   [aud] pool      - the free ring, and whether it is empty (the old wall)
 *   [aud] list+XX   - the three queue lists, each queue's fd/total/avail/pops
 *   [aud] gate      - 0x7acb54, non-zero at worker start = worker wedged
 */
extern unsigned long pad_pcm_frames;   /* alsastub.c */
extern unsigned long pad_pcm_calls;    /* alsastub.c */
extern unsigned pad_pcm_rate;          /* alsastub.c - what the game ASKED for */
extern unsigned pad_pcm_channels;      /* alsastub.c */
extern unsigned long pad_pcm_played(void);
extern unsigned long pad_pcm_drops(void);
extern unsigned long pad_pcm_center(void);
extern unsigned long pad_pcm_backlog_ms(void);
extern unsigned long pad_pcm_buffer_ms(void);
extern unsigned long pad_pcm_fifo_ms(void);

/* A RANGE CHECK IS NOT A MAPPING CHECK, and this used to be only the former.
 * 0x10000..0xb0000000 says yes to every Godzilla address in this file, which is
 * correct on Godzilla and fatal on a title whose image is smaller: the audio
 * dump walks a voice table at 0x7b90c0 that TMNT does not have. Ask the kernel
 * as well - the range test stays because it is free and rejects the obvious. */
static int aud_readable(unsigned long p)
{
    return p > 0x10000 && p < 0xb0000000 && addr_readable((const void *)p);
}

static void audio_dump(void)
{
    char b[240];
    unsigned long pool;
    int n;

    snprintf(b, sizeof b,
             "[aud] --- %lu ms --- writei calls=%lu frames=%lu (%lu.%01lu s @ %u Hz "
             "x %u ch)  main played=%lu dropped=%lu  center=%lu  gate=%d"
             "  latency=%lu/%lu ms  fifo=%lu ms\n",
             pad_ms(), pad_pcm_calls, pad_pcm_frames,
             pad_pcm_rate ? pad_pcm_frames / pad_pcm_rate : 0,
             pad_pcm_rate ? (pad_pcm_frames * 10 / pad_pcm_rate) % 10 : 0,
             pad_pcm_rate, pad_pcm_channels,
             pad_pcm_played(), pad_pcm_drops(), pad_pcm_center(),
             gate_val(),
             pad_pcm_backlog_ms(), pad_pcm_buffer_ms(), pad_pcm_fifo_ms());
    logmsg(b);

    /* ★ EVERYTHING BELOW IS GODZILLA PRO 1.15.0's, AT FIXED ADDRESSES, AND THE
     * TITLE IS THE ONLY HONEST TEST FOR IT. This block already said "check
     * before walking rather than after crashing" and then checked the wrong
     * thing: aud_readable() asks whether an address can be READ, not whether
     * it holds what we think. On turtles_pro 0x7b90c0 and the queue pool are
     * perfectly readable - they are simply another title's data - so every
     * guard passed and the walk below dereferenced whatever happened to be
     * there.
     *
     * THAT IS ITEM 41'S CRASH, and it was OURS, not the game's. David's
     * captured signature: pc=hwshim.so+0x8e72, which is the `*(node + 8)` in
     * the pool-list walk further down. The app passes PAD_AUDIO_DUMP=30 on
     * every run, so this fires from ioctl() on the first audio ioctl after
     * each 30 s window - which is why it looked like "press a flipper on that
     * screen and it dies": the flipper makes a sound, the sound is an ioctl,
     * and the ioctl walked a stranger's linked list.
     *
     * THE GATE WAS a_sw_struct() AND THAT WAS NOT GOOD ENOUGH (2026-09-01).
     * It answers "0x7a958c is mapped", not "this is that title", so on any
     * title with a big enough binary this dump ran anyway and walked a
     * stranger's linked list - item 41's crash, re-armed. james_bond_le is
     * such a title, and the app passes PAD_AUDIO_DUMP=30 on every run, so this
     * was live during David's Bond run. gz_addrs_ok() is the identity test;
     * see it for what changed and why. */
    if (!gz_addrs_ok()) {
        logmsg("[aud] mixer/pool dump skipped: those addresses were read out"
               " of godzilla_pro 1.15.0 (PAD_GZ_ADDRS=1 to use them)\n");
        return;
    }

    for (n = 0; n < 8 && aud_readable(0x7b90c0UL); n++) {
        unsigned char *v = (unsigned char *)(0x7b90c0UL + n * 64);
        unsigned long *vw = (unsigned long *)v;
        if (!vw[0] && !vw[14]) continue;          /* empty slot, say nothing */
        snprintf(b, sizeof b,
                 "[aud] voice[%d] stream=0x%08lx pos=%lu queue=0x%08lx en=%d "
                 "vol=%d/%d ch=%d\n",
                 n, vw[0], vw[3], vw[14], v[0x35],
                 *(short *)(v + 0x30), *(short *)(v + 0x32), v[0x1a]);
        logmsg(b);
    }

    if (!aud_readable(0x7b8990UL + 0x100)) {
        logmsg("[aud] no queue pool pointer at 0x7b8a90 in this title\n");
        return;
    }
    pool = *(unsigned long *)(0x7b8990UL + 0x100);
    if (!aud_readable(pool)) {
        snprintf(b, sizeof b, "[aud] queue pool [0x7b8a90] = 0x%lx (not built yet)\n",
                 pool);
        logmsg(b);
        return;
    }
    {
        unsigned long *p = (unsigned long *)pool;
        snprintf(b, sizeof b,
                 "[aud] pool=0x%lx free ring head=0x%08lx end=0x%08lx empty=%d\n",
                 pool, p[0x74 / 4], p[0x84 / 4], p[0x84 / 4] == p[0x74 / 4]);
        logmsg(b);
    }
    {
        int off[3], k;
        off[0] = 0x94; off[1] = 0x9c; off[2] = 0xa4;
        for (k = 0; k < 3; k++) {
            unsigned long head = pool + off[k];
            unsigned long node = *(unsigned long *)head;
            int cnt = 0;
            while (node && node != head && cnt < 64) {
                unsigned long q;
                /* NODE ITSELF MUST BE READABLE BEFORE IT IS DEREFERENCED. This
                 * loop guarded `q` and not `node`, so the very first
                 * *(node + 8) faulted on a garbage list pointer - item 41's
                 * crash, at this instruction. The title gate above is the real
                 * fix; this is the belt to its braces, because a list can be
                 * torn mid-walk on the RIGHT title too, and a diagnostic that
                 * can kill the run it is diagnosing is worse than no
                 * diagnostic. */
                if (!aud_readable(node)) {
                    snprintf(b, sizeof b,
                             "[aud] pool list +%02x: stopping at unreadable node"
                             " 0x%lx after %d\n", off[k], node, cnt);
                    logmsg(b);
                    break;
                }
                q = *(unsigned long *)(node + 8);
                if (cnt < 4 && aud_readable(q)) {
                    unsigned long *qq = (unsigned long *)q;
                    snprintf(b, sizeof b,
                             "[aud]   list+%02x[%d] queue=0x%lx fd=%ld total=%lu "
                             "avail=%ld pops=%lu\n",
                             off[k], cnt, q, (long)qq[2], qq[4],
                             (long)qq[0x30 / 4], qq[0x44 / 4]);
                    logmsg(b);
                }
                node = *(unsigned long *)node;
                cnt++;
            }
            snprintf(b, sizeof b, "[aud] pool list +%02x : %d entries\n",
                     off[k], cnt);
            logmsg(b);
        }
    }
}

/* PAD_AUDIO_VOICES=1 - log every CHANGE to the 8 mixer voice slots.
 *
 * The periodic [aud] dump samples a few times a minute, which is fine for "is
 * anything playing" and useless for "what is retriggering at 20 Hz". This runs
 * off the SPI loop, which never stops and is paced at ~1.5 kHz, so a 20 Hz
 * event cannot hide between samples.
 *
 * It prints the voice's STREAM DESCRIPTOR pointer, which is the identity of the
 * sound. A sound being retriggered shows up as the same descriptor enabled over
 * and over; a stuck one never changes at all. That distinction is what the boot
 * buzz needs and what neither the screen, the switch tables nor the captured
 * PCM could give. */
static void voice_trace(void)
{
    static int on = -1;
    static unsigned long last_stream[8];
    static unsigned char last_en[8];
    static int budget = 400;
    static int primed;
    int n;
    if (on == -1) { char *q = getenv("PAD_AUDIO_VOICES"); on = (q && *q && *q != '0'); }
    if (!on || budget <= 0) return;
    if (!aud_readable(0x7b90c0UL)) return;
    for (n = 0; n < 8; n++) {
        unsigned char *v = (unsigned char *)(0x7b90c0UL + n * 64);
        unsigned long stream = *(unsigned long *)v;
        unsigned char en = v[0x35];
        if (!primed) { last_stream[n] = stream; last_en[n] = en; continue; }
        if (stream != last_stream[n] || en != last_en[n]) {
            char b[180];
            snprintf(b, sizeof b,
                     "[voice] %d: stream 0x%08lx->0x%08lx en %d->%d pos=%lu\n",
                     n, last_stream[n], stream, last_en[n], en,
                     *(unsigned long *)(v + 12));
            logmsg(b);
            last_stream[n] = stream;
            last_en[n] = en;
            budget--;
            if (budget <= 0) { logmsg("[voice] budget spent\n"); return; }
        }
    }
    primed = 1;
}

static void audio_maybe_dump(void)
{
    static int every = -1;
    static unsigned long next;
    if (every == -1) {
        char *p = getenv("PAD_AUDIO_DUMP");
        every = 0;
        while (p && *p >= '0' && *p <= '9') every = every * 10 + (*p++ - '0');
    }
    if (every <= 0) return;
    if (pad_ms() < next) return;
    next = pad_ms() + (unsigned long)every * 1000ul;
    audio_dump();
}

static unsigned tap_hold = 240;   /* bus writes held down, ~1.1 s at 212/s  */
static unsigned tap_gap  = 640;   /* bus writes per slot, ~3 s              */
static unsigned tap_at_s, tap_hold_s = 1500, tap_gap_s = 5000;   /* ms       */

static void sw_tap(void)
{
    static char *list = (char *)-1;
    static unsigned n, start;
    char *p;
    unsigned slot, k, i = 0;

    if (list == (char *)-1) {
        list = getenv("PAD_SW_TAP");
        start = 0;
        {   char *q = getenv("PAD_SW_TAP_AT");
            while (q && *q >= '0' && *q <= '9') start = start * 10 + (unsigned)(*q++ - '0');
            if (!start) start = 8000;   /* well past the 70 s validation settle */
        }
        {   char *q = getenv("PAD_SW_TAP_HOLD"); unsigned v = 0;
            while (q && *q >= '0' && *q <= '9') v = v * 10 + (unsigned)(*q++ - '0');
            if (v) tap_hold = v;
        }
        {   char *q = getenv("PAD_SW_TAP_GAP"); unsigned v = 0;
            while (q && *q >= '0' && *q <= '9') v = v * 10 + (unsigned)(*q++ - '0');
            if (v) tap_gap = v;
        }
        if (tap_gap <= tap_hold) tap_gap = tap_hold + 1;
        {   char *q = getenv("PAD_SW_TAP_AT_S"); unsigned v = 0;
            while (q && *q >= '0' && *q <= '9') v = v * 10 + (unsigned)(*q++ - '0');
            tap_at_s = v * 1000u;
        }
        {   char *q = getenv("PAD_SW_TAP_HOLD_MS"); unsigned v = 0;
            while (q && *q >= '0' && *q <= '9') v = v * 10 + (unsigned)(*q++ - '0');
            if (v) tap_hold_s = v;
        }
        {   char *q = getenv("PAD_SW_TAP_GAP_MS"); unsigned v = 0;
            while (q && *q >= '0' && *q <= '9') v = v * 10 + (unsigned)(*q++ - '0');
            if (v) tap_gap_s = v;
        }
        if (tap_gap_s <= tap_hold_s) tap_gap_s = tap_hold_s + 1;
    }

    /* PAD_SW_TAP_AT_S=<seconds> - the reliable form. Falls back to the
     * bus-write schedule when it is not set. */
    if (tap_at_s) {
        unsigned long now = pad_ms();
        static unsigned last_slot = (unsigned)-1;
        static int last_down = -1;
        unsigned s2, k2, want, j = 0;
        char *q;
        if (now < tap_at_s) return;
        s2 = (unsigned)((now - tap_at_s) / tap_gap_s);
        k2 = (unsigned)((now - tap_at_s) % tap_gap_s);
        want = k2 < tap_hold_s;
        if (s2 == last_slot && (int)want == last_down) return;
        last_slot = s2; last_down = (int)want;
        for (q = list; *q; j++) {
            unsigned id = 0;
            while (*q >= '0' && *q <= '9') id = id * 10 + (unsigned)(*q++ - '0');
            while (*q && (*q < '0' || *q > '9')) q++;
            if (j != s2 || !id || id >= sizeof sw_active) continue;
            sw_hold_init();
            sw_active[id] = (unsigned char)want;
            sw_gen++;
            {
                char line[140];
                snprintf(line, sizeof line, "[swtap] %s id=%u at %lu ms\n",
                         want ? "PRESS  " : "RELEASE", id, now);
                logmsg(line);
            }
            return;
        }
        return;
    }
    if (!list || !*list) return;
    if (++n < start) return;
    slot = (n - start) / tap_gap;
    k    = (n - start) % tap_gap;
    if (k != 0 && k != tap_hold) return;

    for (p = list; *p; i++) {
        unsigned id = 0;
        while (*p >= '0' && *p <= '9') id = id * 10 + (unsigned)(*p++ - '0');
        while (*p && (*p < '0' || *p > '9')) p++;
        if (i != slot || !id || id >= sizeof sw_active) continue;
        sw_hold_init();
        sw_active[id] = (unsigned char)(k ? 0 : 1);
        sw_gen++;
        {
            char line[140];
            snprintf(line, sizeof line,
                     "[swtap] %s id=%u (bus write %u)\n",
                     k ? "RELEASE" : "PRESS  ", id, n);
            logmsg(line);
        }
        return;
    }
}

/* PAD_SW_MAP=<n> - every n bus writes, print each switch's own (node, bit) and
 * cross-check it against NodeRec.map[]. This replaces the walking-bit sweep
 * entirely: the map is a live table, not something to infer from timing. */
static void sw_map_dump(void)
{
    char line[300];
    unsigned st = tread(SW_STRUCT);
    unsigned n  = tread(SW_COUNT);
    unsigned id;

    if (!sw_ok(st) || n > 4096) return;
    snprintf(line, sizeof line,
             "[swmap] --- switch coordinates (entry+20 node, entry+18 bit) ---\n");
    logmsg(line);
    for (id = 1; id < n; id++) {
        const unsigned char *e =
            (const unsigned char *)(unsigned long)(st + id * 32);
        unsigned bit  = *(const unsigned short *)(e + 18);
        unsigned node = e[20];
        unsigned cfg  = *(const unsigned *)(e + 8);
        unsigned nameobj = *(const unsigned *)(e + 12);
        const char *nm = 0;
        unsigned back = 0xffff, cur = 0, gate = 0;
        if (sw_ok(nameobj))
            nm = msg_row(*(const unsigned *)(unsigned long)(nameobj + 16));
        {
            /* Was unguarded: under a shadow this read `rec + 28 + bit*2` for
             * bit up to 63, i.e. up to 154 bytes past sw_shadow, and printed
             * the shim's own .bss as the game's switch map. */
            const unsigned char *rec = bit < 64 ? sw_noderec(node) : 0;
            if (rec) {
                back = *(const unsigned short *)(rec + 28 + bit * 2);
                cur  = (rec[20 + (bit >> 3)] >> (bit & 7)) & 1;
                gate = *(const unsigned char *)(unsigned long)(NB_GATE + 276 + node);
            }
        }
        snprintf(line, sizeof line,
                 "[swmap] id=%-3u node=%-2u bit=%-2u map=%-4u%s cur=%u gate=%u"
                 " idle=%d lvl=%u %s\n",
                 id, node, bit, back, back == id ? " ok " : " MISMATCH",
                 cur, gate, sw_inactive_level(cfg), e[24], nm ? nm : "?");
        logmsg(line);
    }
}

/* PAD_SW_CHANGES=1 - log EVERY change of entry[+24] across the whole table,
 * with a timestamp and the switch's name.
 *
 * This exists because the menu cursor was seen moving at moments nothing had
 * been injected, and reading the screen cannot say what input caused it. The
 * electrical level is the single point every source has to pass through - the
 * SPI cabinet word, the node bus 0x11 scan, and anything else - so watching it
 * for the whole table is the complete input trace. Sampled off the SPI loop
 * (which never stops) and rate-limited to ~20 ms, which is finer than the
 * game's own debounce.
 */
static void sw_changes(void)
{
    static int on = -1;
    static unsigned char prev[256];
    static int primed;
    static unsigned long last;
    unsigned long now;
    unsigned st, cnt, id;

    if (on == -1) { char *q = getenv("PAD_SW_CHANGES"); on = (q && *q != '0'); }
    if (!on) return;
    now = pad_ms();
    if (primed && now - last < 20) return;
    last = now;
    st  = tread(SW_STRUCT);
    cnt = tread(SW_COUNT);
    if (!sw_ok(st) || cnt > 256) return;
    for (id = 1; id < cnt; id++) {
        const unsigned char *e =
            (const unsigned char *)(unsigned long)(st + id * 32);
        unsigned lvl = e[24];
        if (primed && lvl != prev[id]) {
            static int budget = 400;
            if (budget > 0) {
                unsigned nameobj = *(const unsigned *)(e + 12);
                const char *nm = sw_ok(nameobj)
                    ? msg_row(*(const unsigned *)(unsigned long)(nameobj + 16)) : 0;
                char line[220];
                budget--;
                snprintf(line, sizeof line,
                         "[swchg] %lu ms id=%-3u node=%-2u bit=%-2u %u->%u"
                         " cnt=%u e26=%u idle=%d  %s\n",
                         now, id, e[20], *(const unsigned short *)(e + 18),
                         prev[id], lvl,
                         *(const unsigned short *)(e + 22), e[26],
                         sw_inactive_level(*(const unsigned *)(e + 8)),
                         nm ? nm : "?");
                logmsg(line);
            }
        }
        prev[id] = (unsigned char)lvl;
    }
    primed = 1;
}

/* PAD_SW_PEND=<ids> - the PENDING-COUNTER trace, and the instrument the latch
 * investigation actually needs.
 *
 * [swchg] prints entry[+22] only when the LEVEL moves, which is precisely the
 * moment the counter's history has already been spent. The latch is a parity
 * rule - 0x1e7540 stores the level INVERTED when (entry[+22] & 1) == 0 - so
 * what has to be watched is the counter itself, every value it takes, next to
 * the four other things in the chain:
 *
 *   sent  the bit the shim put on the wire for this id
 *   prev  NodeRec.prev[bit], last scan's copy
 *   cur   NodeRec.cur[bit],  what 0x1e78f4 recorded from this scan
 *   pend  entry[+22], the pending-change counter
 *   lvl   entry[+24], what 0x1e7540 finally wrote
 *
 * Sampled off the SPI loop (which never stops) at 1 ms, finer than both the
 * ~60 Hz drain and the ~38 Hz per-node scan, and printed only when one of the
 * fields moves. A run of `pend=2` immediately before a wrong `lvl` proves the
 * parity story; `pend=0` with a wrong `lvl` disproves it and points at cur[].
 */
/* WHAT THIS TRACE CAN ACTUALLY SEE, said out loud, once per change of answer.
 *
 * Item 46's pass set PAD_SW_PEND=34 on turtles_pro, verified it in the guest's
 * own /proc/<pid>/environ, and got ZERO lines all run - then had to record its
 * own named discriminator as "dead, unexplained" and could not tell a lost
 * press from a missing instrument. Both readings were available and the trace
 * said nothing, which is the one thing an instrument must never do.
 *
 * The category is re-evaluated rather than latched, because the table does not
 * exist at the first bus write: "no table" at 2 s followed by "configured
 * table" at 9 s is two true statements, not a contradiction. */
static void sw_pend_say(unsigned st, unsigned cnt)
{
    static int said = -1;
    int cat;
    char m[300];

    if (!sw_ok(st) || cnt > 4096)   cat = 0;
    else if (sw_ftab_installed)     cat = 1;
    else if (sw_shadow[0])          cat = 2;
    else                            cat = 3;
    if (cat == said) return;
    said = cat;

    if (cat == 0)
        snprintf(m, sizeof m,
                 "[swpend] NO TABLE YET: entry[]=0x%08x count=%u. Nothing to "
                 "watch; the trace prints nothing until a table is found.\n",
                 st, cnt);
    else if (cat == 1)
        snprintf(m, sizeof m,
                 "[swpend] SYNTHETIC TABLE (switch_list.txt, %u switches): "
                 "pend/lvl/prev/cur are the shim's own zeros, NOT the game's "
                 "counters. THIS ORACLE DOES NOT EXIST ON THIS TITLE - a quiet "
                 "trace here does not mean a press was lost.\n", cnt);
    else if (cat == 2)
        snprintf(m, sizeof m,
                 "[swpend] FOUND-BY-SHAPE TABLE, entry[] at 0x%08x, %u "
                 "switches: pend/lvl are the game's own, but the struct base "
                 "is unknown, so prev/cur/raw cannot be read and print '?'.\n",
                 sw_shadow[0], cnt);
    else
        snprintf(m, sizeof m,
                 "[swpend] configured table at 0x%08x, %u switches - every "
                 "field is live.\n", st, cnt);
    logmsg(m);
}

static void sw_pend_trace(void)
{
    static char *list = (char *)-1;
    static int budget = 6000;
    static unsigned long last;
    static unsigned char pv[256], lv[256], cv[256], rv[256], sv[256], ev[256];
    static unsigned char primed[256];
    unsigned long now;
    unsigned st, raw, cnt;
    int have_raw, have_rec;
    char *p;

    if (list == (char *)-1) list = getenv("PAD_SW_PEND");
    if (!list || !*list || budget <= 0) return;
    now = pad_ms();
    if (now == last) return;
    last = now;
    st  = tread(SW_STRUCT);
    raw = tread_at(SW_STRUCT, 4);
    cnt = tread(SW_COUNT);
    /* A SILENT INSTRUMENT IS THE WORST ONE. This guard used to include
     * !sw_ok(raw) and return, which muted the whole trace on EVERY title that
     * resolves its table through sw_shadow[] - both finder routes set
     * sw_shadow[1] = 0 (see its declaration: "[1] raw[] (0 = none)"), so raw
     * is 0 unless the CONFIGURED address checked out, i.e. unless the title is
     * Godzilla Pro 1.15.0. Item 46 spent a whole turtles_pro run with
     * PAD_SW_PEND=34 verified present in the guest's own environ and got zero
     * lines and no message, and the item recorded its own named discriminator
     * as "currently dead, unexplained". It was this line.
     *
     * raw[] feeds exactly ONE printed field. It is now optional, and the two
     * things that genuinely cannot be read under a shadow say so once rather
     * than by going quiet. */
    sw_pend_say(st, cnt);
    if (!sw_ok(st) || cnt > 4096) return;
    have_raw = sw_ok(raw);
    have_rec = !sw_shadow[0];

    for (p = list; *p; ) {
        unsigned id = 0;
        const unsigned char *e;
        unsigned pend, lvl, e26, rw, node, bit, cur = 0, prv = 0;
        while (*p >= '0' && *p <= '9') id = id * 10 + (unsigned)(*p++ - '0');
        while (*p && (*p < '0' || *p > '9')) p++;
        if (!id || id >= cnt || id >= 256) continue;
        e    = (const unsigned char *)(unsigned long)(st + id * 32);
        bit  = *(const unsigned short *)(e + 18);
        node = e[20];
        pend = *(const unsigned short *)(e + 22);
        lvl  = e[24];
        e26  = e[26];
        /* Both optional, and UNAVAILABLE IS NOT ZERO - printed as '?' below.
         * A shadow table gives the entry[] array but not the struct it hangs
         * off, and SW_NODEREC() is an offset from that struct: under a shadow
         * it addresses the shim's own .bss, so prev/cur would be neither the
         * game's nor obviously wrong. That is the shape of finding this rig
         * loses passes to, so it is not read at all rather than read badly. */
        rw = have_raw ? ((const unsigned char *)(unsigned long)raw)[id] : 0;
        if (have_rec && bit < 64) {
            const unsigned char *rec = sw_noderec(node);
            if (rec) {
                cur = (rec[20 + (bit >> 3)] >> (bit & 7)) & 1;
                prv = (rec[12 + (bit >> 3)] >> (bit & 7)) & 1;
            }
        }
        if (primed[id] && pv[id] == (unsigned char)pend &&
            lv[id] == (unsigned char)lvl && cv[id] == (unsigned char)cur &&
            rv[id] == (unsigned char)rw && sv[id] == sw_sent[id] &&
            ev[id] == (unsigned char)prv)
            continue;
        primed[id] = 1;
        pv[id] = (unsigned char)pend; lv[id] = (unsigned char)lvl;
        cv[id] = (unsigned char)cur;  rv[id] = (unsigned char)rw;
        sv[id] = sw_sent[id];         ev[id] = (unsigned char)prv;
        if (budget > 0) {
            char line[240], rs[8], ps[8], cs[8];
            budget--;
            if (have_raw) snprintf(rs, sizeof rs, "%u", rw);
            else          { rs[0] = '?'; rs[1] = 0; }
            if (have_rec) { snprintf(ps, sizeof ps, "%u", prv);
                            snprintf(cs, sizeof cs, "%u", cur); }
            else          { ps[0] = '?'; ps[1] = 0; cs[0] = '?'; cs[1] = 0; }
            snprintf(line, sizeof line,
                     "[swpend] %lu ms id=%-3u node=%-2u bit=%-2u sent=%u"
                     " prev=%s cur=%s pend=%u lvl=%u raw=%s e26=%u\n",
                     now, id, node, bit, sw_sent[id], ps, cs,
                     pend, lvl, rs, e26);
            logmsg(line);
        }
    }
}

static void sw_maybe_dump(void)
{
    static int every = -1, mevery = -1, n, mn;
    if (every == -1) {
        char *p = getenv("PAD_SW_DUMP");
        int v = 0;
        while (p && *p >= '0' && *p <= '9') v = v * 10 + (*p++ - '0');
        every = v;
    }
    if (mevery == -1) {
        char *p = getenv("PAD_SW_MAP");
        int v = 0;
        while (p && *p >= '0' && *p <= '9') v = v * 10 + (*p++ - '0');
        mevery = v;
    }
    sw_force();
    sw_press();
    sw_tap();
    sw_watch();
    swwalk_tick();
    if (mevery > 0 && ++mn % mevery == 0) sw_map_dump();
    if (every <= 0) return;
    if (++n % every) return;
    sw_dump();
}

static void val_dump(void)
{
    char line[420];
    const unsigned char *m;
    unsigned v, ctx;
    int i, k;

    /* 0 means this title's module base is unknown or not mapped. Every other
     * TITLE_ADDR reader bails the same way rather than dereferencing it. */
    if (!VAL_MOD || !VAL_AUD) return;
    m   = (const unsigned char *)(unsigned long)VAL_MOD;
    v   = *(const unsigned *)(unsigned long)VAL_V;
    ctx = *(const unsigned *)(unsigned long)VAL_CTX;

    snprintf(line, sizeof line,
             "[val] state=%u V=0x%08x ctx=0x%08x tick=%u ge_s=%u ce_s=%u zk_s=%u"
             " audio[0x7b9304]=%u [0x7b9308]=%u\n",
             m[0xc5], v, ctx, *(const unsigned *)(m + 0xe0),
             *(const unsigned *)(m + 0xcc), *(const unsigned *)(m + 0xd0),
             *(const unsigned *)(m + 0xd4),
             *(const unsigned *)(unsigned long)(VAL_AUD - 4),
             *(const unsigned *)(unsigned long)VAL_AUD);
    logmsg(line);

    if (v >= 0x8000u && v < 0x10000000u) {
        const unsigned char *o = (const unsigned char *)(unsigned long)v;
        k = snprintf(line, sizeof line,
                     "[val] GE(+42)=%-10s CE(+43)=%-10s ZK(+44)=%-10s f41=%u "
                     "n8=%u n12=%u n16=%u n20=%u n24=%u  raw:",
                     val_state(o[42]), val_state(o[43]), val_state(o[44]), o[41],
                     *(const unsigned *)(o + 8), *(const unsigned *)(o + 12),
                     *(const unsigned *)(o + 16), *(const unsigned *)(o + 20),
                     *(const unsigned *)(o + 24));
        for (i = 0; i < 48 && k < (int)sizeof line - 4; i++)
            k += snprintf(line + k, sizeof line - k, "%s%02x",
                          (i % 4) ? "" : " ", o[i]);
        snprintf(line + k, sizeof line - k, "\n");
        logmsg(line);
    }

    /* The worker context carries the path it is currently reading (a 4 KB
     * buffer strncpy'd just before every fopen) and the error code the failing
     * paths store at +0x51c4 - which is the difference between "the file is
     * wrong" and "the file would not open". */
    if (ctx >= 0x8000u && ctx < 0xf0000000u) {
        /* TWO path buffers, and they are not interchangeable. The asset sweep
         * (states 5/6) builds its path at ctx+0x4010, but the boot-partition
         * stage decrypts "/mnt/boot/zImage" to ctx+0 and fopens THAT, so
         * printing only +0x4010 shows an empty string for the one stage whose
         * open is failing. */
        const char *path = (const char *)(unsigned long)(ctx + 0x4010);
        const char *zp   = (const char *)(unsigned long)ctx;
        const unsigned *w = (const unsigned *)(unsigned long)(ctx + 0x5000);
        char safe[200], zsafe[120];
        for (i = 0; i < (int)sizeof safe - 1 && path[i]; i++)
            safe[i] = (path[i] >= 32 && path[i] < 127) ? path[i] : '.';
        safe[i] = 0;
        for (i = 0; i < (int)sizeof zsafe - 1 && zp[i]; i++)
            zsafe[i] = (zp[i] >= 32 && zp[i] < 127) ? zp[i] : '.';
        zsafe[i] = 0;
        snprintf(line, sizeof line,
                 "[val] file=0x%08x pos=%u size=%u left=%u crc=0x%08x sub=%u\n"
                 "[val] path=\"%s\" ctx0=\"%s\"\n",
                 w[0x1a8 / 4], w[0x1ac / 4], w[0x1b0 / 4], w[0x1b4 / 4],
                 w[0x1c0 / 4], w[0x1c4 / 4], safe, zsafe);
        logmsg(line);
    }
}

static int val_on(void)
{
    static int on = -1;
    if (on == -1) { char *p = getenv("PAD_VAL_DUMP"); on = (p && *p && *p != '0'); }
    return on;
}

/* Print only when something moved. The state machine settles inside the first
 * couple of seconds and then repeats the same failed record for the rest of the
 * run, so an unconditional periodic dump is thousands of identical lines and
 * still misses every transition. */
static void val_dump_changed(void)
{
    static unsigned char last[52];
    static int primed;
    unsigned char cur[52];
    const unsigned char *m;
    unsigned ctx;
    int i;

    if (!VAL_MOD) return;
    m   = (const unsigned char *)(unsigned long)VAL_MOD;
    ctx = *(const unsigned *)(unsigned long)VAL_CTX;
    for (i = 0; i < 48; i++) cur[i] = m[i];
    cur[48] = m[0xc5];
    cur[49] = (unsigned char)(ctx >> 24);
    cur[50] = cur[51] = 0;
    if (ctx >= 0x8000u && ctx < 0xf0000000u) {
        unsigned e = *(const unsigned *)(unsigned long)(ctx + 0x51c4);
        cur[50] = (unsigned char)e;
        cur[51] = (unsigned char)(e >> 8);
    }
    for (i = 0; i < 52; i++) if (cur[i] != last[i]) break;
    if (primed && i == 52) return;
    for (i = 0; i < 52; i++) last[i] = cur[i];
    primed = 1;
    val_dump();
}

/* The caller filter: only stdio coming from inside the validation module is
 * interesting, and everything else during boot is scene loading. Both bounds
 * are TITLE addresses - on turtles the same module sits at +0x970f8, so a
 * godzilla-shaped filter rejects every one of its calls and the probe reads a
 * confident silence over a module that is working perfectly. */
TITLE_ADDR(a_val_lo, "PAD_VAL_TEXT_LO", 0x249e00u)
TITLE_ADDR(a_val_hi, "PAD_VAL_TEXT_HI", 0x24c2c0u)

#define VAL_LO a_val_lo()
#define VAL_HI a_val_hi()

static void val_probe(const char *what, unsigned long ra,
                      unsigned long a, unsigned long b, unsigned long c)
{
    char line[220];
    if (!val_on()) return;
    if (ra < VAL_LO || ra >= VAL_HI) return;
    /* The hash pass is one 16 KB fread per chunk and a whole-file pass is ~480
     * of them, so log every 32nd - enough to see the rate and the end, without
     * burying the transitions that matter. */
    if (a == 16384) {
        static unsigned bulk;
        if (bulk++ % 32) { val_dump_changed(); return; }
        snprintf(line, sizeof line,
                 "[val] %s from 0x%lx  chunk #%u -> %lu\n", what, ra, bulk, c);
    } else {
        snprintf(line, sizeof line,
                 "[val] %s from 0x%lx  a=%lu b=%lu -> %lu\n", what, ra, a, b, c);
    }
    logmsg(line);
    val_dump_changed();
}

/* Sampled from the fopen hooks as well, because everything above only fires
 * once the validation module itself is doing stdio - and the states this is
 * chasing are already set by then. Scene loading opens thousands of files
 * during boot, so this covers the whole start-up window. */
static void val_sample(void)
{
    if (val_on()) val_dump_changed();
}

static void val_maybe_dump(void)
{
    if (!val_on()) return;
    val_dump_changed();
}

/* ══ WHICH GAME VALIDATION ERROR IS UP (PAD-178) ═════════════════════════
 *
 * "Game validation error, Update SD card" is ONE red banner for the SIX checks
 * the provider above reads, and nothing in a run's log ever said which one was
 * up. PAD-172 was closed on a deduction - "#4 is the only one a bypassed
 * program leaves, so his card must have longer sounds" - and the same user came
 * back with the same banner on the stock card and a log that could not settle
 * it either way. So the run says it: one line, forwarded to the app's log by
 * watch.sh, whenever the set of raised checks changes, naming each with the
 * values the game itself puts on Tech Alerts.
 *
 * Only when watch.sh EXPORTED both addresses (valsite.py derives them from the
 * title's own code): the compiled-in defaults are Godzilla Pro 1.15's, and on
 * any other title they are mapped memory that means something else, which is
 * worse than no line at all. A change is reported once it has HELD for 2 s: the
 * band build counts the sound bank over the first seconds of boot, so the #4
 * numbers are final by then, and a stock card's live tick passes through E
 * ("checking") on its tracks without that being worth a line each time. */
static void val_watch(void)
{
    /* the module's own letters (0x66d9d8 on Pro 1.15); 1 is a PASS - the
     * init writes it - and 3 is a track whose handler is still running */
    static const char *track[4] = { "S", "P (passed)", "F (failed)",
                                    "E (still checking)" };
    static int armed = -1;
    static unsigned shown, pend;
    static unsigned long since;
    char line[480];
    const unsigned char *o;
    unsigned v, mask = 0, valid, failed;
    int k;

    if (armed == -1)
        armed = getenv("PAD_VAL_MOD") && getenv("PAD_VAL_AUD")
                && VAL_MOD && VAL_AUD;
    if (!armed) return;
    v = *(const unsigned *)(unsigned long)VAL_V;
    if (v < 0x8000u || v >= 0x10000000u || !addr_readable((const void *)
                                                          (unsigned long)v))
        return;                         /* the module has not started yet */
    o = (const unsigned char *)(unsigned long)v;
    valid  = *(const unsigned *)(unsigned long)(VAL_AUD - 4);
    failed = *(const unsigned *)(unsigned long)VAL_AUD;
    if (o[42] == 2 || o[42] == 3) mask |= 1u;
    if (o[43] == 2 || o[43] == 3) mask |= 2u;
    if (o[44] == 2 || o[44] == 3) mask |= 4u;
    if (failed) mask |= 8u;
    if (*(const unsigned *)(o + 24) || o[41] == 1) mask |= 16u;
    if (*(const unsigned *)(o + 12) || *(const unsigned *)(o + 16)) mask |= 32u;

    if (mask != pend) { pend = mask; since = pad_ms(); return; }
    if (mask == shown || pad_ms() - since < 2000ul) return;
    shown = mask;
    if (!mask) {
        logmsg("[validation] the game raises no GAME VALIDATION ERROR now\n");
        return;
    }
    k = snprintf(line, sizeof line, "[validation] the game raises GAME "
                 "VALIDATION ERROR:");
    if (mask & 7u)
        k += snprintf(line + k, sizeof line - k, " #1-#3 its own file check"
                      " (GE %s, CE %s, ZK %s - only a program whose validator"
                      " runs grades these);", track[o[42] & 3],
                      track[o[43] & 3], track[o[44] & 3]);
    if ((mask & 8u) && k < (int)sizeof line)
        k += snprintf(line + k, sizeof line - k, " #4 %u:%u - the sound bank,"
                      " %u record(s) failed the game program's own check (a"
                      " bank this program was not built with);", valid,
                      failed, failed);
    if ((mask & 16u) && k < (int)sizeof line)
        k += snprintf(line + k, sizeof line - k, " #5 %u:%u;",
                      *(const unsigned *)(o + 20), *(const unsigned *)(o + 24));
    if ((mask & 32u) && k < (int)sizeof line)
        k += snprintf(line + k, sizeof line - k, " #6 %u:%u:%u;",
                      *(const unsigned *)(o + 8), *(const unsigned *)(o + 12),
                      *(const unsigned *)(o + 16));
    if (k >= (int)sizeof line - 1) k = (int)sizeof line - 2;
    line[k] = '\n';
    line[k + 1] = 0;
    logmsg(line);
}

/* ══ THE SCREEN ORACLE ═══════════════════════════════════════════════════
 *
 * PAD_SCREEN=1: log every distinct line of text the game draws, as it draws
 * it.
 *
 * WHY THIS EXISTS, and it is the most expensive lesson of item 52: this rig
 * has never been able to see its own screen. The LOCATING NODE BOARDS wedge
 * burned six passes partly because "what is displayed" could only be answered
 * by asking David to look, and the country-code dip sweep stopped dead on it -
 * that message is a TEXT OVERLAY drawn over video, so the LCD scene hash
 * cannot tell one screen from another and a blind A/B proves nothing at all.
 * A run that cannot report its own screen makes every screen question a
 * guess.
 *
 * THE FIRST CUT OF THIS PROBE WAS WRONG, AND WHY IS WORTH KEEPING. It read a
 * "character page" at 0x7c0114 + idx<<12, on the theory that the renderer
 * composes text into a 4 KB buffer that could simply be read out. It found a
 * page of zeros. Reading 0x3afd64 - the draw-one-message call - explained it:
 *
 *     0x3afd64(id, ctx, ...):   r0 = message id
 *         bl 0x233330           id -> const char *          (r0 = the string)
 *         r1 = 0x7c0114 + ctx<<12
 *         b  0x3afbc8
 *
 *     0x3afbc8(const char *s, target, font, flags, x, y, colour):
 *         walks s one BYTE at a time and blits each character as a SPRITE
 *         (bl 0x440d70 / 0x440ccc).
 *
 * There is no character buffer anywhere. 0x7c0114 + idx<<12 is a RENDER
 * TARGET handle that 0x3afbc8 passes straight through to the blitter, and the
 * old probe was reading a render target as if it were text.
 *
 * So the text is text at exactly ONE moment: on entry to 0x3afbc8, in r0.
 * That is the hook point, and it is the right one because the whole wrapper
 * family funnels into it - 0x3afd64 (draw by message id), 0x3afdec /
 * 0x3afe58 / 0x3afed4 / 0x3aff3c (vsprintf first, so counts and node numbers
 * are already substituted into the string) and 0x3afebc (draw a raw string).
 * The country refusal screen at 0x3c9658 uses 0x3afd64; the LOCATING NODE
 * BOARDS renderer at 0x3db054 uses 0x3afebc and 0x3afdec and would have been
 * missed by hooking 0x3afd64 alone. Hooking the bottleneck catches every
 * screen in the game and needs no message-table decode at all.
 *
 * HOW - an inline hook. The first two instructions of 0x3afbc8 are
 *     e92d4ff0  push {r4,r5,r6,r7,r8,r9,sl,fp,lr}
 *     e24dd01c  sub  sp, sp, #28
 * Neither is PC-relative, so both can be relocated. We overwrite them with
 * `ldr pc,[pc,#-4]; .word tramp`; the trampoline logs r0, re-executes those
 * two, and jumps to 0x3afbd0. The stack is left EXACTLY as the original
 * prologue would have left it, which matters here because the function reads
 * its remaining arguments at [sp,#64], [sp,#68] and [sp,#72] - offsets that
 * only work if 36 bytes of push and 28 of sub happened and nothing else.
 *
 * THE TRAMPOLINE IS GENERATED AS DATA rather than written in asm: a
 * `.word symbol` literal inside a -fPIC shared object is a text relocation,
 * and emitting six known instruction words costs less than arguing with the
 * linker about one. `blx` reaches the logger whichever instruction set it was
 * compiled to, so this does not care whether the shim is ARM or Thumb.
 *
 * THE ADDRESS IS STRANGER_THINGS' and is env-overridable, but the real guard
 * is not the title name - it is that the hook REFUSES to patch unless the two
 * instructions it is about to replace are the two it expects. Patching a byte
 * pattern rather than a byte address is what keeps this from corrupting some
 * other title's unrelated function. */
TITLE_ADDR(a_draw_text, "PAD_SCREEN_FN", 0x3afbc8u)

#define SCREEN_INSN0 0xe92d4ff0u    /* push {r4,r5,r6,r7,r8,r9,sl,fp,lr} */
#define SCREEN_INSN1 0xe24dd01cu    /* sub  sp, sp, #28                  */

#define PAD_PROT_READ  1
#define PAD_PROT_WRITE 2
#define PAD_PROT_EXEC  4
int mprotect(void *addr, unsigned long len, int prot);

/* One page of our own BSS, made executable, holding the generated trampolines.
 * A static buffer rather than mmap() because this file interposes mmap. */
static unsigned pad_hook_page[1024] __attribute__((aligned(4096)));
static int pad_hook_used;      /* trampolines handed out, 16 words each */

/* INSTALL AN INLINE HOOK at `fn`, calling `logger` on every entry.
 *
 * Refuses unless the two instructions it is about to replace are `want0` and
 * `want1` - a byte PATTERN match, not a byte address. That is the whole safety
 * story: the addresses here are stranger_things', and patching some other
 * title's unrelated function at the same offset would corrupt it silently.
 * BOTH RELOCATED INSTRUCTIONS MUST BE PC-INDEPENDENT; every caller below has
 * checked that by reading them.
 *
 * pass_lr=1 passes the CALLER's address to the logger instead of r0, which is
 * how "who dispatches this screen?" gets answered without a debugger.
 *
 * The layout is fixed so one builder serves every hook. `ldr rX,[pc,#n]` reads
 * from the instruction's own address + 8 + n, hence #20 at t[2] and #4 at t[7]. */
static int pad_hook(unsigned fn, unsigned want0, unsigned want1,
                    void *logger, int pass_lr, const char *tag)
{
    volatile unsigned *p;
    unsigned *t, page;
    char m[240];

    if (!fn || !addr_readable((const void *)(unsigned long)fn)) {
        snprintf(m, sizeof m, "[%s] not hooking: 0x%08x unreadable "
                 "(0 means addr_readable said no)\n", tag, fn);
        logmsg(m);
        return 0;
    }
    p = (volatile unsigned *)(unsigned long)fn;
    if (p[0] != want0 || p[1] != want1) {
        snprintf(m, sizeof m, "[%s] not hooking 0x%08x: expected %08x %08x, "
                 "found %08x %08x - wrong title, the function moved, or it is "
                 "already hooked\n", tag, fn, want0, want1, p[0], p[1]);
        logmsg(m);
        return 0;
    }
    if ((pad_hook_used + 1) * 16 > 1024) {
        snprintf(m, sizeof m, "[%s] not hooking: trampoline page full\n", tag);
        logmsg(m);
        return 0;
    }
    t = pad_hook_page + pad_hook_used * 16;
    pad_hook_used++;

    t[0] = 0xe92d500fu;   /* push {r0,r1,r2,r3,ip,lr}  - 24 bytes, stays 8-aligned */
    t[1] = pass_lr ? 0xe1a0000eu   /* mov r0, lr - lr is still the CALLER's here */
                   : 0xe1a00000u;  /* nop        - r0 is already the argument    */
    /* ...and the ENTRY sp as the second argument, which is how a logger walks
     * past a generic thunk. The refusal screen's immediate caller turned out to
     * be `push {r3,lr}; blx r1; pop {r3,pc}` - an invoke-through-a-pointer used
     * by every screen - so `lr` alone names the adapter, never the dispatcher.
     * With the entry sp the logger can read the frame the thunk pushed. */
    t[2] = pass_lr ? 0xe28d1018u   /* add r1, sp, #24 - undo our own push */
                   : 0xe1a00000u;  /* nop */
    t[3] = 0xe59fc014u;   /* ldr ip, [pc, #20]   -> t[10], the logger */
    t[4] = 0xe12fff3cu;   /* blx ip - interworks, so ARM or Thumb both fine */
    t[5] = 0xe8bd500fu;   /* pop  {r0,r1,r2,r3,ip,lr} - args and lr restored */
    t[6] = p[0];          /* the relocated prologue, read rather than assumed */
    t[7] = p[1];
    t[8] = 0xe59ff004u;   /* ldr pc, [pc, #4]    -> t[11], fn + 8 */
    t[9] = 0u;            /* never executed */
    t[10] = (unsigned)(unsigned long)logger;
    t[11] = fn + 8u;

    if (mprotect(pad_hook_page, sizeof pad_hook_page,
                 PAD_PROT_READ | PAD_PROT_WRITE | PAD_PROT_EXEC) != 0) {
        snprintf(m, sizeof m, "[%s] not hooking: mprotect of the trampoline "
                 "page failed\n", tag);
        logmsg(m);
        return 0;
    }
    page = fn & ~0xfffu;   /* two pages: the 8 bytes may straddle a boundary */
    if (mprotect((void *)(unsigned long)page, 0x2000,
                 PAD_PROT_READ | PAD_PROT_WRITE | PAD_PROT_EXEC) != 0) {
        snprintf(m, sizeof m, "[%s] not hooking: mprotect of 0x%08x failed\n",
                 tag, page);
        logmsg(m);
        return 0;
    }
    p[1] = (unsigned)(unsigned long)t;   /* the literal BEFORE the branch */
    p[0] = 0xe51ff004u;                  /* ldr pc, [pc, #-4] */
    __builtin___clear_cache((char *)t, (char *)(t + 16));
    __builtin___clear_cache((char *)(unsigned long)fn, (char *)(unsigned long)fn + 8);

    snprintf(m, sizeof m, "[%s] hooked 0x%08x -> trampoline %p, resuming at "
             "0x%08x\n", tag, fn, (void *)t, fn + 8u);
    logmsg(m);
    return 1;
}

/* Called from the trampoline with r0 = the string about to be drawn.
 *
 * DEDUPED, because a screen redraws its text every frame and an undeduped
 * hook here is the ~450-writes-a-second log flood this file warns about at
 * the top. A 64-entry ring is enough that a static screen prints its lines
 * once, while a screen CHANGE still shows up immediately as new lines. */
__attribute__((noinline, used))
static void screen_note(const char *s)
{
    static char seen[64][80];
    static int nseen, head, total, capped, busy;
    char m[200];
    int i, j, n;

    if (busy) return;                  /* never re-enter through logmsg */
    busy = 1;
    if (!s || !addr_readable(s)) { busy = 0; return; }
    for (n = 0; n < 79 && s[n] >= 32 && s[n] < 127; n++) ;
    if (n < 1) { busy = 0; return; }   /* empty or non-printable: not text */

    for (i = 0; i < nseen; i++) {
        for (j = 0; j < n && seen[i][j] == s[j]; j++) ;
        if (j == n && seen[i][n] == 0) { busy = 0; return; }   /* already said */
    }
    for (j = 0; j < n; j++) seen[head][j] = s[j];
    seen[head][n] = 0;
    head = (head + 1) & 63;
    if (nseen < 64) nseen++;

    if (++total > 500) {
        if (!capped) {
            capped = 1;
            logmsg("[screen] 500 distinct lines logged; suppressing the rest\n");
        }
        busy = 0;
        return;
    }
    snprintf(m, sizeof m, "[screen] %lu ms: %s\n", pad_ms(), seen[(head - 1) & 63]);
    logmsg(m);
    busy = 0;
}

static void screen_install(void)
{
    static int done;
    if (done) return;
    done = 1;
    if (!getenv("PAD_SCREEN")) return;
    if (pad_hook(a_draw_text(), SCREEN_INSN0, SCREEN_INSN1,
                 (void *)&screen_note, 0, "screen"))
        logmsg("[screen] every line of text this game draws will be logged once\n");
}

/* ── PAD_NO_COUNTRY_GATE=1 ────────────────────────────────────────────────
 *
 * A DIAGNOSTIC, NOT A FIX, and off unless asked for. 0x3c9658 is
 * stranger_things' country-refusal screen: it draws message ids 767..770
 * ("THIS MACHINE WILL NOT" / "OPERATE IN THIS COUNTRY" / "PLEASE" / "CONTACT
 * YOUR DISTRIBUTOR" - exactly the screen David photographed) and then spins
 * forever at 0x3c9704. It never returns, so reaching it is terminal.
 *
 * Making it `bx lr` answers one question a dip sweep cannot: is the country
 * gate the LAST thing standing between this rig and an attract mode, or only
 * the first of several? It does not make the country right, and a run with
 * this set is not evidence that anything is fixed. */
TITLE_ADDR(a_country_screen, "PAD_COUNTRY_FN", 0x3c9658u)
#define COUNTRY_INSN0 0xe92d4070u   /* push {r4, r5, r6, lr}  */
#define COUNTRY_INSN1 0xe30e4194u   /* movw r4, #0xe194       */

/* PAD_COUNTRY_TRACE=1: log WHO dispatches the refusal screen.
 *
 * This is the one question blocking item 52 and static reading could not
 * answer it. 0x3c9658 is entry 7 of the 375-entry {handler, attr} screen table
 * at 0x730ef4 (entry 14 is 0x3db054, the LOCATING renderer, which is what
 * confirms the table), but the table is referenced by NO movw/movt pair and NO
 * literal pool, so the dispatcher is not findable by grep. It IS findable by
 * asking the running game: hook the screen and report the caller. The country
 * test is one step upstream of whatever that turns out to be. */
__attribute__((noinline, used))
static void country_note(unsigned caller, const unsigned *entry_sp)
{
    static int said;
    char m[300];
    unsigned k = 0, i;
    if (said) return;              /* the dispatcher calls this every frame */
    said = 1;
    k = (unsigned)snprintf(m, sizeof m, "[country] refusal screen entered at "
            "%lu ms, lr=0x%08x", pad_ms(), caller);
    /* The immediate caller is the generic `blx r1` thunk, so print the words
     * it pushed too: [sp+4] is ITS return address, i.e. the dispatcher. The
     * rest is printed raw rather than guessed at - a wrong frame walk that
     * looks confident is worse than eight honest words. */
    if (entry_sp && addr_readable(entry_sp)) {
        k += (unsigned)snprintf(m + k, sizeof m - k, " sp=[");
        for (i = 0; i < 8 && k < sizeof m - 16; i++)
            k += (unsigned)snprintf(m + k, sizeof m - k, "%s%08x",
                                    i ? " " : "", entry_sp[i]);
        snprintf(m + k, sizeof m - k, "]\n");
    } else {
        snprintf(m + k, sizeof m - k, " (entry sp unreadable)\n");
    }
    logmsg(m);
}

static void country_trace(void)
{
    static int done;
    if (done) return;
    done = 1;
    if (!getenv("PAD_COUNTRY_TRACE")) return;
    pad_hook(a_country_screen(), COUNTRY_INSN0, COUNTRY_INSN1,
             (void *)&country_note, 1, "country");
}

/* ★ ITEM 52 INSTRUMENT: PAD_PASS_HOOK=<hexaddr> - log every ENTRY to one
 * function, with its caller and a timestamp. Generic on purpose: the pattern
 * guard is read from the function itself at arm time (both words must be
 * PC-independent - the caller of this knob has checked). First 200 calls
 * verbatim, then every 256th, so a 60 Hz caller stays legible. Written to
 * answer "how often does the stranger_things bus service pass (0x2064b0)
 * run, and from which branch of its loop" - a question three peeks and a
 * page of disassembly could not settle. */
__attribute__((noinline, used))
static void pass_note(unsigned caller, const unsigned *entry_sp)
{
    static unsigned n, busy;
    static unsigned long last_ms;
    char m[160];
    unsigned long now;
    (void)entry_sp;
    if (busy) return;
    busy = 1;
    n++;
    now = pad_ms();
    if (n <= 200 || (n & 255u) == 0) {
        snprintf(m, sizeof m, "[passhook] #%u %lu ms (+%lu) lr=0x%08x\n",
                 n, now, last_ms ? now - last_ms : 0ul, caller);
        logmsg(m);
    }
    last_ms = now;
    busy = 0;
}

static void pass_hook_arm(void)
{
    static int done;
    unsigned fn = 0;
    const char *e;
    volatile unsigned *p;
    if (done) return;
    done = 1;
    e = getenv("PAD_PASS_HOOK");
    if (!e || !*e) return;
    while (ishex(*e)) fn = fn * 16 + hexval(*e++);
    if (!fn || !addr_readable((const void *)(unsigned long)fn)) return;
    p = (volatile unsigned *)(unsigned long)fn;
    pad_hook(fn, p[0], p[1], (void *)&pass_note, 1, "passhook");
}

/* ★ ITEM 67 INSTRUMENT: PAD_REG_HOOK=<hexaddr> (and PAD_REG_HOOK2) - log the
 * REGISTERS at one address, not just the fact of arrival. pass_hook names the
 * caller of a function entry; this answers "what is r0 pointing at, and what
 * is r3 about to call" at any PC-independent instruction pair - built for the
 * renderer's display-2 draw loop on mando_le (`mov r1,#1; blx r3` at
 * 0x45278c: r0 is the element, r3 its draw virtual, r1 the display), where
 * the topper's list had elements every frame and none of them drew. The
 * trampoline pushes {r0,r1,r2,r3,ip,lr} and hands the logger the ENTRY sp, so
 * the saved registers sit just below it. Deduplicated on (vtable, r3, r1)
 * with a count, so the answer is "which classes, which draw functions", once
 * each, not sixty lines a second. */
struct reg_seen { unsigned vt, fn, r1, r0; unsigned long n; };
static void reg_note_common(const char *tag, struct reg_seen *seen, int *nseen,
                            unsigned lr, const unsigned *entry_sp)
{
    unsigned r0, r1, r3, vt = 0;
    int i;
    char m[200];
    if (!entry_sp || !addr_readable(entry_sp - 6)) return;
    r0 = entry_sp[-6]; r1 = entry_sp[-5]; r3 = entry_sp[-3];
    if (r0 && addr_readable((const void *)(unsigned long)r0))
        vt = *(const unsigned *)(unsigned long)r0;
    for (i = 0; i < *nseen; i++) {
        if (seen[i].vt != vt || seen[i].fn != r3 || seen[i].r1 != r1) continue;
        seen[i].n++;
        if ((seen[i].n & 1023u) == 0) {
            snprintf(m, sizeof m, "[%s] vtable=0x%08x r3=0x%08x r1=%u "
                     "seen x%lu\n", tag, vt, r3, r1, seen[i].n);
            logmsg(m);
        }
        return;
    }
    if (*nseen < 32) {
        seen[*nseen].vt = vt; seen[*nseen].fn = r3; seen[*nseen].r1 = r1;
        seen[*nseen].r0 = r0; seen[*nseen].n = 1;
        (*nseen)++;
    }
    snprintf(m, sizeof m, "[%s] NEW r0=0x%08x vtable=0x%08x r1=%u r3=0x%08x "
             "lr=0x%08x\n", tag, r0, vt, r1, r3, lr);
    logmsg(m);
}
__attribute__((noinline, used))
static void reg_note_a(unsigned lr, const unsigned *entry_sp)
{
    static struct reg_seen seen[32];
    static int n;
    reg_note_common("reghook", seen, &n, lr, entry_sp);
}
__attribute__((noinline, used))
static void reg_note_b(unsigned lr, const unsigned *entry_sp)
{
    static struct reg_seen seen[32];
    static int n;
    reg_note_common("reghook2", seen, &n, lr, entry_sp);
}
static void reg_hook_arm_one(const char *env, void *logger, const char *tag)
{
    unsigned fn = 0;
    const char *e = getenv(env);
    volatile unsigned *p;
    if (!e || !*e) return;
    while (ishex(*e)) fn = fn * 16 + hexval(*e++);
    if (!fn || !addr_readable((const void *)(unsigned long)fn)) return;
    p = (volatile unsigned *)(unsigned long)fn;
    pad_hook(fn, p[0], p[1], logger, 1, tag);
}
static void reg_hook_arm(void)
{
    static int done;
    if (done) return;
    done = 1;
    reg_hook_arm_one("PAD_REG_HOOK", (void *)&reg_note_a, "reghook");
    reg_hook_arm_one("PAD_REG_HOOK2", (void *)&reg_note_b, "reghook2");
}

static void country_gate_bypass(void)
{
    static int done;
    volatile unsigned *p;
    unsigned fn, page;
    char m[220];

    if (done) return;
    done = 1;
    if (!getenv("PAD_NO_COUNTRY_GATE")) return;

    fn = a_country_screen();
    if (!fn || !addr_readable((const void *)(unsigned long)fn)) {
        snprintf(m, sizeof m, "[country] not patching: 0x%08x unreadable\n", fn);
        logmsg(m);
        return;
    }
    p = (volatile unsigned *)(unsigned long)fn;
    if (p[0] != COUNTRY_INSN0) {
        snprintf(m, sizeof m, "[country] not patching 0x%08x: expected %08x, "
                 "found %08x - wrong title or wrong address\n",
                 fn, COUNTRY_INSN0, p[0]);
        logmsg(m);
        return;
    }
    page = fn & ~0xfffu;
    if (mprotect((void *)(unsigned long)page, 0x2000,
                 PAD_PROT_READ | PAD_PROT_WRITE | PAD_PROT_EXEC) != 0) {
        logmsg("[country] not patching: mprotect failed\n");
        return;
    }
    p[0] = 0xe12fff1eu;   /* bx lr */
    __builtin___clear_cache((char *)(unsigned long)fn, (char *)(unsigned long)fn + 4);
    snprintf(m, sizeof m, "[country] 0x%08x patched to return immediately. This "
             "HIDES the refusal screen, it does not set a country.\n", fn);
    logmsg(m);
}

static void nb_maybe_dump(void)
{
    static int every = -1, n;
    if (every == -1) {
        char *p = getenv("PAD_NB_DUMP");
        int v = 0;
        while (p && *p >= '0' && *p <= '9') v = v * 10 + (*p++ - '0');
        every = v;
    }
    if (every <= 0) return;
    if (++n % every) return;
    /* nb_dump_objs() finds its own array per title and is safe anywhere. The
     * other two are built on Godzilla Pro 1.15.0 literals and crashed
     * stranger_things when they were let loose on it - see
     * nb_addrs_are_this_title(). Say so rather than skipping in silence. */
    nb_dump_objs();
    nb_sweep_watch();       /* item 52: the 0x98-aware board watch, per tick */
    if (nb_addrs_are_this_title()) {
        nb_dump_boards();
        nb_dump_hexlist();
    } else {
        static int said;
        if (!said) {
            said = 1;
            logmsg("[nbtbl] skipped: the registry and hex-list dumps are "
                   "godzilla_pro 1.15.0 addresses and hold for no other "
                   "build (walking them segfaulted stranger_things); "
                   "PAD_GZ_ADDRS=1 to use them anyway\n");
        }
    }
    nb_dump_census();
}

/* ---- LIVE LED STATE (padled.h) -----------------------------------------
 *
 * The C twin of leddecode.py, and it must stay a twin: same three shapes, same
 * node restriction, same validity test. If one changes, change both.
 *
 *   body = [N idx][0x0f][N val]          len = 2N+1   (cmd 97 is the N=1 case)
 *   body = [N idx][B][N val][C]          len = 2N+2
 *   body = [N idx][B][0x0f][N val][C]    len = 2N+3
 *
 * ONLY NODES 1, 8 AND 9. The same command byte means something completely
 * different on the strip boards - cmd a6 on node 14 is a masked RGB-triple
 * frame, not this - and running it through here would produce confident
 * nonsense at plausible-looking indices. That restriction is the whole reason
 * this is safe to run against every frame.
 *
 * An index is only accepted if the board has enumerated it at boot (the 6-byte
 * 0x84/0x85 walk), which is what makes "is this really an index?" checkable
 * rather than assumed. */
struct padled_shm {
    unsigned magic, version, gen, decoded, skipped;
    unsigned char val[16][96];
    unsigned char coil[16][16];       /* wrapping fire counter, see coil_publish */
    unsigned char lvl[16][16];        /* last drive byte                         */
    unsigned coil_gen, coil_decoded;
    /* Version 3, the fade layer - the twin of padled.h, which carries the
     * meaning; keep the two in step. */
    unsigned fade_head;
    struct { unsigned ms;
             unsigned char node, start, end, from, to, rise, fall, pad;
    } fade[96];
    /* Version 4, the ADDRESSED plane - the twin of padled.h, which carries the
     * meaning; keep the two in step. */
    unsigned char seen[16][96];
    unsigned wide_decoded, wide_skipped;
    /* Version 5 (PAD-381), what a coil is DRIVEN to - the twin of padled.h,
     * which carries the meaning; keep the two in step. */
    unsigned drive_t0, drive_tps;
    unsigned drive_until[16][16];
    unsigned short drive_pulse_t[16][16], drive_hold_t[16][16];
    unsigned char drive_pulse_pwr[16][16], drive_hold_pwr[16][16];
    unsigned drive_fires, drive_offs, drive_rule_fires;
    /* Version 6 (PAD-500), a strip board's channels past its first 96 - the
     * twin of padled.h, which carries the meaning; keep the two in step. */
    unsigned char hi[16][4 * 96];
    /* PAD-658's paint plane is the MODE RUNTIME's (pad_mode_runtime.c), never
     * this shim's; it sits here only so the version-7 fields below land where
     * padled.h says they do (paint_magic 13500). */
    unsigned paint_magic, paint_gen;
    unsigned char paint[256][8];
    /* Version 7 (PAD-775), each coil's firing rule (cmd 41: power, and the
     * input the board fires it from) - the twin of padled.h; keep in step. */
    unsigned char rule_pwr[16][16], rule_in[16][16];
    unsigned rule_sets;
    /* Version 8 (PAD-1228), each node-board stepper's place - the twin of
     * padled.h, which carries the meaning; keep the two in step. */
    unsigned char step_cfg[16];
    int step_pos[16][4];
};
#define PADLED_MAGIC 0x44454c50u

static struct padled_shm *led_shm;
static unsigned led_shm_len;                 /* 4096 (v3), 8192 (v5), 16384 (v6) */

static void stepper_publish(unsigned nid, unsigned k, long pos)
{
    if (!led_shm || led_shm_len < 16384 || nid >= 16 || k >= 4) return;
    led_shm->step_pos[nid][k] = (int)pos;
    led_shm->step_cfg[nid] |= (unsigned char)(1u << k);
}
static unsigned char led_known[16][96];      /* seen in the boot enumeration */
/* The same enumeration IN ORDER, which is what a bitmap frame indexes into:
 * led_order[node][k] is the LED index the board announced k-th. */
static unsigned char led_order[16][96];
static unsigned char led_count[16];

static int led_insert_node(unsigned node) { return node == 1 || node == 8 || node == 9; }

/* THE COMMANDS THE GODZILLA-GENERATION SHAPES OWN, stated once. led_publish
 * tested this set in one place and the swelf dialect had to infer it in
 * another, which is how `cmd 86` on an insert board came to have no decoder at
 * all (PAD-129): the list said "not mine" and the return that followed was
 * read as "nobody's". */
static int led_gz_cmd(unsigned cmd)
{
    return cmd == 0x97 || (cmd >= 0xa2 && cmd <= 0xa6) ||
           cmd == 0xb4 || cmd == 0xb5;
}

/* Lamps the swelf layer has published. A base-layer `cmd 70` write no longer
 * overwrites one - see led_publish's cmd 70 branch for what that costs and
 * why it is not a preference. */
static unsigned char led_wide_owns[16][96];
static void led_show_note(unsigned node, unsigned cmd, unsigned weight);
/* The lamp commands the show announcer counts one per frame - the rest of the
 * swelf family is counted by the lamps it published (led_show_note). */
static int led_show_cmd(unsigned cmd)
{
    return cmd == 0x70 || cmd == 0x97 || (cmd >= 0xa2 && cmd <= 0xa6) ||
           cmd == 0xb4 || cmd == 0xb5;
}

/* DECLARED, because GCC 14 STOPPED GUESSING. `open` and `close` were called
 * here with no declaration in sight, which every compiler up to GCC 13 assumed
 * meant `int open()` and warned about. GCC 14 made that an ERROR by default,
 * and a user on a newer distro got a shim that would not build - reported as
 * eight lines of harmless -Wformat-truncation notes, because those were the
 * tail and the three errors were not (see _pad_build in ensurebuild.sh).
 *
 * They are the SHIM'S OWN open/close, and that is not a mistake: this library
 * is LD_PRELOADed, so `open` from inside it binds to shim_open() above, which
 * hands straight to real_open. Declaring what was already being called keeps
 * that exactly as it was - the alternative, real_open/real_close, would be a
 * behaviour change on the LED path for no reason, and real_close is a
 * different pointer here than it is inside shim_close. */
extern int open(const char *, int, int);
extern int close(int);
/* Same GCC 14 reason, and the same "the shim's own" note. off_t is long on
 * this 32-bit ARM target, which is what makes the plain `long` spelling
 * right; it is only ever asked for a file this shim's own watch.sh created. */
extern long lseek(int, long, int);

static void led_map(void)
{
    static int tried;
    const char *path;
    int fd;
    void *m;
    if (led_shm || tried) return;
    tried = 1;
    path = getenv("PAD_LED_SHM");
    if (!path || !*path) return;
    fd = open(path, 2 /*O_RDWR*/, 0);
    if (fd < 0) return;
    /* 8192, not 4096: version 4's `seen` plane crossed the page. An OLD
     * watch.sh creates a 4096-byte file, and mmap of two pages over it would
     * fault on the second the moment `seen` is written - so the size is taken
     * from the file rather than assumed, and the extra plane is simply not
     * published when the mapping is too small (see led_seen). */
    {
        long sz = lseek(fd, 0, 2 /*SEEK_END*/);
        led_shm_len = (sz >= 16384) ? 16384u : (sz >= 8192) ? 8192u : 4096u;
    }
    m = mmap(0, led_shm_len, 3, 1, fd, 0);
    close(fd);
    if (!m || m == (void *)-1) return;
    led_shm = (struct padled_shm *)m;
    led_shm->magic = PADLED_MAGIC;
    /* 4 adds the addressed plane, 5 the coil drive block (PAD-381), 6 the
     * strip boards' banks past the first (PAD-500), 7 each coil's firing rule
     * (PAD-775), 8 each stepper's place (PAD-1228); see padled.h. A reader
     * tells them apart by this number, so it must not claim one over a
     * mapping too small to hold it: 4 and 5 fit in two pages, 6 to 8 need
     * four. */
    led_shm->version = (led_shm_len >= 16384) ? 8 : (led_shm_len >= 8192) ? 5 : 3;
}

/* ★ A BANKED STRIP FRAME'S LEVELS, INTO VERSION 6's `hi` PLANE (PAD-500).
 *
 * Both swelf paths below walk a bank > 0 frame exactly and, until this, threw
 * the levels away: "walked and counted; no plane to put it in". That is where
 * the cabinet's expressive-lighting blades live past their first 32 pixels
 * (Rush 1.18's proof: "its expressive-lighting strip past bank 0 is not in the
 * plane"), and most of every topper. Channel 96 * bank + index lands at
 * hi[node][(bank - 1) * 96 + index], banks 1 to 4.
 *
 * LEVELS ONLY, ON PURPOSE. No led_val(), so the light-show announcer's move
 * count, `seen` and `decoded` see exactly the frames they saw before - a
 * cabinet strip running its own show must not be what decides a run reached
 * attract. A silent no-op on a mapping too small for the plane (an older
 * watch.sh), like led_seen. */
static void led_hi(unsigned node, int bank, const unsigned char *idx,
                   const unsigned char *val, unsigned cnt)
{
    unsigned i;
    if (!led_shm || led_shm_len < 16384 || node >= 16 || bank < 1 || bank > 4) return;
    for (i = 0; i < cnt; i++)
        if (idx[i] < 96)
            led_shm->hi[node][(unsigned)(bank - 1) * 96u + idx[i]] = val[i];
}

/* One bit of the version-4 roster. Silently a no-op on a short mapping, which
 * is what keeps a new shim safe under an old watch.sh.
 *
 * CALLED FROM EVERY DECODE PATH, not just the new one, and the first live run
 * is why. batman's nodes 8 and 9 stayed missing from the window even with the
 * wide decoder working, because their lamps arrive on the OLD cmd-0x70 path and
 * were all sitting at zero - so val[] never went non-zero, nothing marked them
 * addressed, and two boards the game talks to constantly did not exist as far
 * as a reader was concerned. That is exactly the fault this plane was added
 * for, so every path that resolves a lamp index calls it, whichever decoder
 * resolved it. */
static void led_seen(unsigned node, unsigned idx)
{
    if (!led_shm || led_shm_len < 8192) return;
    if (node < 16 && idx < 96) led_shm->seen[node][idx] = 1;
}

/* ★ WHAT THE GAME SAID BEFORE THE VOTE CAME IN (PAD-1093).
 *
 * Nothing in the swelf dialect is published until the title's 200-frame vote
 * (led_wide_dialect) is in, and the vote's own note says why that was thought
 * free: "200 frames is well under a second of attract". It is not on every
 * build. A Guardians LE 1.15 boot took 19 s to fill the sample (t=19074 ms,
 * PAD_NB_TRACE=1, rig 3), and at t=12909 ms - in the middle of it - the game
 * sent ONE long `8a` frame to each of nodes 8 and 9 that turns the playfield
 * GI on (BOTTOM/TOP RED, WHITE, BLUE GI, index 0..2, all 255) with a dozen
 * inserts beside it, and then never touched those six lamps again: a GI is
 * set once and held. The frame was walked, closed exactly, and was dropped
 * for the vote, so the GI read 0 for the whole run - in attract and in play -
 * and a Visual Pinball table behind the rig drew its playfield unlit.
 *
 * So a frame that closes exactly while the vote is still out is KEPT here,
 * the last level per lamp (bank 0 only: the `hi` banks are toppers, repainted
 * all the time), and applied the moment the title is ACCEPTED - as levels
 * only, like a strip's bulk frame, so the light-show announcer counts nothing
 * it did not count before. A title the vote REFUSES drops the lot: it never
 * wrote a lamp, which is what the vote is for. A lamp another path writes in
 * the meantime (cmd 70, the godzilla shapes) is newer than what is kept, and
 * is let go of here (led_val, led_strip_levels).
 *
 * "Newer" means a LATER frame. The older shapes further down led_publish
 * still get the very frame that was kept (that is how a title the vote will
 * refuse is read, unchanged), and on Guardians they read the GI frame as
 * zeros on those six lamps; a write from the frame that was kept is not
 * news about it (led_pub_seq, one count per frame). */
static unsigned char led_pend_val[16][96], led_pend_has[16][96];
static unsigned led_pend_seq[16][96];
static unsigned led_pend_n, led_pub_seq;

static void led_pend_drop(unsigned node, unsigned idx)
{
    if (led_pend_n && node < 16 && idx < 96 && led_pend_has[node][idx]
            && led_pend_seq[node][idx] != led_pub_seq) {
        led_pend_has[node][idx] = 0;
        led_pend_n--;
    }
}

static void led_pend_put(unsigned node, int bank, const unsigned char *idx,
                         const unsigned char *val, unsigned cnt)
{
    unsigned i;
    if (bank != 0 || node >= 16) return;
    for (i = 0; i < cnt; i++) {
        if (idx[i] >= 96) continue;
        if (!led_pend_has[node][idx[i]]) {
            led_pend_has[node][idx[i]] = 1;
            led_pend_n++;
        }
        led_pend_val[node][idx[i]] = val[i];
        led_pend_seq[node][idx[i]] = led_pub_seq;
    }
}

/* the vote is in: what was kept goes onto the plane (accepted) or away */
static void led_pend_settle(int accepted)
{
    unsigned node, i, n = 0;
    if (!led_pend_n) return;
    for (node = 0; node < 16; node++)
        for (i = 0; i < 96; i++) {
            if (!led_pend_has[node][i]) continue;
            led_pend_has[node][i] = 0;
            if (!accepted || !led_shm) continue;
            led_shm->val[node][i] = led_pend_val[node][i];
            led_seen(node, i);
            led_wide_owns[node][i] = 1;
            n++;
        }
    led_pend_n = 0;
    if (n && led_shm) {
        char m[120];
        led_shm->gen++;
        snprintf(m, sizeof m, "[ledwide] %u lamp level(s) the game sent before the vote applied now\n", n);
        logmsg(m);
    }
}

/* ★ A STRIP BOARD'S BULK FRAME, AS LEVELS ONLY (PAD-500) - bank 0 into val[]
 * (and `seen`), banks 1 to 4 into `hi` (led_hi). led_wide_publish's long-body
 * branch is the one caller; see it for why. Deliberately NOT led_val(): these
 * frames were dropped whole before, so the light-show announcer never counted
 * them, and a cabinet strip's own show must not start counting now - it is
 * the "past Tech Alerts" signal (led_show_gate). */
static void led_strip_levels(unsigned node, int bank, const unsigned char *idx,
                             const unsigned char *val, unsigned cnt)
{
    unsigned i;
    if (bank > 0) {
        led_hi(node, bank, idx, val, cnt);
        return;
    }
    if (!led_shm || node >= 16) return;
    for (i = 0; i < cnt; i++) {
        if (idx[i] >= 96) continue;
        led_shm->val[node][idx[i]] = val[i];
        led_seen(node, idx[i]);
        led_pend_drop(node, idx[i]);
    }
}

/* ★ WHEN THE PICTURE LAST MOVED - one timestamp, written by every path that
 * publishes a level and read only by the light-show announcer below.
 *
 * WHY IT HAD TO EXIST (PAD-129, 2026-09-11). The announcer counted lamp
 * COMMANDS, and a Home Edition hands it thirty of them in a third of a second
 * while still sitting on the Tech Alerts screen: `jurassic_park_the_pin` 1.05
 * writes its whole board - twenty `cmd 70` levels - as a boot sweep and then
 * REFRESHES those same twenty values about every 1.8 s for as long as the
 * machine is up. Measured over a whole capture: 4260 writes, 20 indices, and
 * the value of not one of them ever changes (star_wars_elg: 14241 writes, 44
 * indices, no change). So gs_past_alerts() said "attract" at 12.3 s,
 * autoattract.sh stood down without ever pressing Service Back, and the game
 * sat on the alerts screen for six minutes with nine lamps held up - which is
 * the ticket, word for word: the LEDs are lit and they never cycle.
 *
 * A REFRESH IS NOT A SHOW, and that is the whole discriminator. It is checked
 * against `seen` rather than against zero on purpose: the boot sweep's first
 * write of a lamp turns it ON, so "val changed" alone counts the sweep itself
 * as movement and fixes nothing. `seen` says the lamp had already been
 * addressed, so what is counted here is a lamp the game came BACK to and put
 * somewhere else.
 *
 * On a 4096-byte mapping there is no `seen` plane to ask (an old watch.sh),
 * so every value change counts - the pre-PAD-129 behaviour, which is the right
 * thing to degrade to.
 *
 * ★ AND IT IS A RATE, NOT A FLAG, once the insert boards are decoded too.
 * "Has anything moved recently" was enough while the only decoded layer on a
 * Home Edition was a base refresh that never moved at all; with the show
 * itself decoded, both states move and only the RATE separates them. Measured
 * per lamp write, which is what this function counts:
 *
 *   parked on Tech Alerts   jurassic_park_the_pin  54 moves in the WHOLE run,
 *   (six minutes, no press) star_wars_elg         114, all of them in one
 *                                                 boot burst; zero afterwards
 *   in attract              the same card         ~1900 per 10 s, and the
 *                                                 busiest 3 s windows across
 *                                                 godzilla, turtles, batman
 *                                                 and DnD run 508..1278
 *
 * So the busiest three seconds an alerts screen ever produced here is 114 and
 * the quietest attract is 508. MOVE_BURST sits in that gap with a margin
 * either side rather than on one edge of it. */
#define LED_MOVE_RING 200                /* = MOVE_BURST; see led_show_gate */
static unsigned long led_move_at[LED_MOVE_RING];
static unsigned led_moves;               /* moving lamp writes, ever */

/* PAD-965: a motor the board drives on two LED-class outputs, as cmd 50 left
 * it (see led_motor_publish); 0 = not driven, the lamp frames own the cell. */
static unsigned char led_motor_out[16][96];

static void led_val(unsigned node, unsigned idx, unsigned char v)
{
    if (!led_shm || node >= 16 || idx >= 96) return;
    if (led_motor_out[node][idx]) v = led_motor_out[node][idx];
    if (led_shm->val[node][idx] != v
            && (led_shm_len < 8192 || led_shm->seen[node][idx])) {
        led_move_at[led_moves % LED_MOVE_RING] = pad_ms();
        led_moves++;
    }
    led_shm->val[node][idx] = v;
    led_seen(node, idx);
    led_pend_drop(node, idx);
}

/* ---- PAD-965: A MOTOR ON TWO LED-CLASS OUTPUTS (cmd 50) ------------------
 *
 *     88 05 50 <A> <B> <SPEED> <cksum> 00
 *
 * beatles' spinning record (SpinningDiscMotor) has no coil. Its device records
 * are two LEDs, MOTOR A0 DRIVER and MOTOR A1 DRIVER (node 8, outputs 4 and
 * 5), and the game never writes them in a lamp frame: it sends cmd 50 naming
 * the pair and a speed - `50 04 05 ff` to run the record, `50 04 05 00` to
 * stop it. Measured on beatles 1.29 (PAD_NB_TRACE=1, rig 3, 2026-11-03): one
 * run at boot (the record's test spin, 14.5 s .. 17.7 s) and then one before
 * EVERY burst of MAGNET-RECORD, 15 ms ahead of the coil, stopped 5.2 s later
 * - six catches, six spins. The real record throws the ball it caught.
 *
 * Nothing read cmd 50, so outputs 4 and 5 sat at 0 in the LED plane, the
 * Visual Pinball table's record (lamp calls 1804/1805 -> PadRecordMotor) never
 * turned, and every ball the magnet caught dropped off it down the middle.
 * So the speed is published on output A while B is held at 0 - one side of
 * the bridge driven, which is the motor running - and the cells stay that
 * way against the lamp frames until the next cmd 50 says otherwise. Which
 * way round SPEED turns the disc is not known (only 00 and ff were ever
 * sent); the table only needs to know it runs. */
static void led_motor_publish(const unsigned char *p, int n)
{
    unsigned node, a, b;
    unsigned char v;
    char line[128];
    static int budget = 40;
    if (n < 6 || !(p[0] & 0x80) || p[2] != 0x50) return;
    node = p[0] & 0x3f;
    a = p[3];
    b = p[4];
    v = p[5];
    if (node >= 16 || a >= 96 || b >= 96 || a == b) return;
    led_motor_out[node][a] = 0;
    led_motor_out[node][b] = 0;
    led_val(node, a, v);
    led_val(node, b, 0);
    led_motor_out[node][a] = v;
    if (budget > 0) {
        budget--;
        snprintf(line, sizeof line, "[motor] %lu ms node %u outputs %u/%u: speed %02x%s\n",
                 pad_ms(), node, a, b, v, v ? " (running)" : " (stopped)");
        logmsg(line);
    }
}

/* Is the picture moving at show rate right now: LED_MOVE_RING lamp writes
 * that CHANGED something, inside the last three seconds. */
static int led_moving(unsigned long now)
{
    return led_moves >= LED_MOVE_RING
        && now - led_move_at[led_moves % LED_MOVE_RING] <= 3000;
}

/* Has anything moved at all in the last three seconds - the weaker question,
 * asked only to tell "a board refresh" apart from "a show we are not counting
 * fast enough", which are different things to say in a log. */
static int led_moved_recently(unsigned long now)
{
    unsigned n = led_moves < LED_MOVE_RING ? led_moves : LED_MOVE_RING;
    unsigned i;
    for (i = 1; i <= n; i++)
        if (now - led_move_at[(led_moves - i) % LED_MOVE_RING] <= 3000)
            return 1;
    return 0;
}

/* ---- COILS (padled.h, and the C twin of coildecode.py) ------------------
 *
 *     88 0b 40 <IDX> <PWR> 00 00 <B7> 00 00 00 00 <cksum> 00
 *
 * `cmd 0x40` on the coil boards addresses ONE COIL BY INDEX, and the index is
 * the device table's own: node 8 carries 0..8 and node 9 carries 6, which is
 * exactly the ten playfield coils the table lists under groups 6 and 7. Byte 4
 * is drive strength - the AUTO PLUNGER goes out at 0x96 where everything else
 * is 0xff, and the service menu's own "Trough Eject Power 225 (88%)" is the
 * same scale.
 *
 * HOW IT WAS PINNED DOWN, because the reasoning matters more than the layout.
 * Coils cannot be watched casually: 48V is interlocked to the coin door, and
 * the door has to be CLOSED for anything to fire (the game says so on screen,
 * "48V DISABLED / CLOSE COIN DOOR"). So: door closed, trough switches opened to
 * say the balls are gone, Start pressed. The game put up LOCATING PINBALLS and
 * ran a ball search on an 8.3 s cycle - and the frames that appeared carried
 * indices 2, 3, 4, 7 and 8, which are RIGHT SLINGSHOT, LEFT SLINGSHOT, AUTO
 * PLUNGER, POP BUMPER and RIGHT SCOOP. Those are precisely the coils a ball
 * search fires, and precisely NOT the three flippers or the trough eject. The
 * game labelled its own experiment.
 *
 * Byte 7 is the HOLD POWER and bytes 5-6 / 8-9 the pulse and hold times in
 * board ticks - named from the game's serialiser in PAD-381, see
 * coil_drive_note(), which publishes how long each command drives its coil.
 * THIS function still counts a coil being ADDRESSED, and the window still says
 * "addressed": a counter cannot say how long anything was on.
 *
 * The FIRST 0x40 for a given coil is its boot configuration - nine arrive back
 * to back on node 8 at startup, one on node 9 - so it seeds the record and does
 * not count as an event. Everything after it does.
 *
 * PAD-968: the SHORT form, 89 03 40 <IDX> <cksum> 00, fires the coil by the
 * rule a cmd 41 just set (Foo Fighters lets the Overlord's fork go that way:
 * a 20 ms FORK DOWN rule, then the short 40). It carries no power byte and is
 * never a boot configuration, so it only counts. Uncounted, a table played
 * through the controller never saw that coil fire and the ball stayed held. */
static void coil_publish(const unsigned char *p, int n)
{
    static unsigned char configured[16][16];
    unsigned node, idx;
    int brief = (n == 6 && p[1] == 0x03);

    if ((n != 14 && !brief) || !(p[0] & 0x80) || p[2] != 0x40) return;
    node = (unsigned)p[0] & 0x3f;
    /* EVERY NODE THE BLOCK HAS ROOM FOR, not just 8 and 9 (PAD-1739). King
     * Kong LE drives its three Kong servos - Body, L Arm, R Arm - as plain
     * cmd 40 frames to node 10 "Kong SPI Board", indices 5-7, the level byte
     * the servo's position; filtering on 8/9 kept them off the padled block,
     * so a table never saw Kong move while coil_drive_note() (any node < 16)
     * was publishing their drive times all along. */
    if (node >= 16) return;
    idx = p[3];
    if (idx >= 16) return;

    led_map();
    if (!led_shm) return;
    if (!brief) {
        led_shm->lvl[node][idx] = p[4];
        if (!configured[node][idx]) { configured[node][idx] = 1; return; }
    }
    led_shm->coil[node][idx]++;
    led_shm->coil_decoded++;
    led_shm->coil_gen++;
}

extern int atoi(const char *);           /* same GCC 14 reason as open/close */

/* ---- VILLAIN VISION (padlcd.h, item 83) --------------------------------
 *
 *     98 <ilen> f2 <sel> <payload...> <cksum> <replylen>
 *
 * The lcdnode's three playfield LCDs are driven by ASSET NUMBERS, not
 * pixels: the game names a stored clip in the card's villain-TV store and
 * the board plays it locally, so nothing image-shaped ever crosses this
 * bus. ONE logical display (fixture display count 1; 299/299 call sites on
 * the same device) feeds all three TVs.
 *
 * The payload's shape is chosen BY LENGTH - 4 a verb, 8 an asset, 14 and 24
 * an asset plus fields nobody has named yet. padlcd.h owns that table, the
 * addresses behind it, and the reason `aux` is not called a range end; this
 * struct is its C twin - keep them in step.
 *
 * Which node is the lcdnode differs per title, so PAD_LCD_NODE names it
 * (watch.sh derives it from node_ident.txt's type=lcdnode row); unset or 0
 * publishes nothing, which is every title without one. */
struct padlcd_shm {
    unsigned magic, version, gen, decoded;
    unsigned asset, aux, rate, verb, x1, x2, x3, bright, fade, ms;
    unsigned ring_head;
    struct {
        unsigned ms, last;
        unsigned short rep;
        unsigned char sel, len, b[22], pad[2];
    } ring[64];
};
#define PADLCD_MAGIC 0x44434c50u
#define PADLCD_VERSION 4u

static struct padlcd_shm *lcd_shm;

static unsigned lcd_node(void)
{
    static int n = -1;
    if (n < 0) {
        const char *e = getenv("PAD_LCD_NODE");
        n = (e && *e) ? atoi(e) : 0;
        if (n < 0 || n > 63) n = 0;
    }
    return (unsigned)n;
}

static void lcd_map(void)
{
    static int tried;
    const char *path;
    int fd;
    void *m;
    if (lcd_shm || tried) return;
    tried = 1;
    path = getenv("PAD_LCD_SHM");
    if (!path || !*path) return;
    fd = open(path, 2 /*O_RDWR*/, 0);
    if (fd < 0) return;
    m = mmap(0, 4096, 3, 1, fd, 0);
    close(fd);
    if (!m || m == (void *)-1) return;
    lcd_shm = (struct padlcd_shm *)m;
    /* Brightness BEFORE the magic: the panel blanks the screen when
     * bright < 128 (the game really does command 0 around clip swaps),
     * so a zero-initialised field would read as "the game said dark"
     * from the first poll until the first 0x80 frame. 255 here means 0
     * below only ever appears because the wire carried it. */
    lcd_shm->bright = 255;
    lcd_shm->magic = PADLCD_MAGIC;
    lcd_shm->version = PADLCD_VERSION;
}

/* Frame periods at 0x5c9340, in 1/1280 s -> fps. A range command carries the
 * INDEX's value, not an fps, and it is decoded here so no reader has to know
 * the table. An unknown value passes through as 0 rather than a wrong fps. */
static unsigned lcd_fps(unsigned period)
{
    static const unsigned char per[8] = { 43, 53, 64, 80, 84, 106, 128, 160 };
    static const unsigned char fps[8] = { 30, 24, 20, 16, 15, 12, 10, 8 };
    unsigned i;
    for (i = 0; i < 8; i++) if (per[i] == period) return fps[i];
    return 0;
}

static unsigned lcd_le32(const unsigned char *q)
{
    return (unsigned)q[0] | ((unsigned)q[1] << 8)
         | ((unsigned)q[2] << 16) | ((unsigned)q[3] << 24);
}

/* ---- PAD-1184: WHERE THE DISPLAY'S PLAYBACK IS ---------------------------
 *
 * The f2 90 reply's word0 is read back by the game's channel layer as the
 * playback position (see the 0x90 answer below), and a "play A..D" waits for
 * it to leave [A, D). So each display index (the low 2 bits of the selector)
 * keeps the position a real board would report:
 *   8-byte form  [0][u32 A]              a seek: at A, not moving
 *   4-byte form  [verb]                  1 = the next play loops, 2 = plays
 *                                        once; 3 and 4 hold where it is, 5
 *                                        carries on (their names are not
 *                                        traced - holding is what the old
 *                                        echo did for every one of them)
 *   14/24-byte   [flags][u32 A][u32 D][u16 rate]  plays A..D at the rate's
 *                                        fps (lcd_fps; 30 when unknown) -
 *                                        once ends AT D, a loop wraps to A
 * The clock is pad_ms(), the game's own, so a sped-up rig runs it with the
 * game. A position nothing has commanded is "not known" and the old asset
 * echo answers instead. */
static struct {
    unsigned known, run, loop, from, to, at, fps;
    unsigned long t0;
} lcd_pl[4];

static unsigned lcd_play_pos(unsigned idx)
{
    unsigned long steps;
    unsigned span;
    idx &= 3;
    if (!lcd_pl[idx].run) return lcd_pl[idx].at;
    if (lcd_pl[idx].to <= lcd_pl[idx].from) {
        lcd_pl[idx].run = 0;
        return lcd_pl[idx].at = lcd_pl[idx].to;
    }
    span = lcd_pl[idx].to - lcd_pl[idx].from;
    steps = (pad_ms() - lcd_pl[idx].t0) * lcd_pl[idx].fps / 1000ul;
    if (steps >= span) {
        if (!lcd_pl[idx].loop) {
            lcd_pl[idx].run = 0;
            return lcd_pl[idx].at = lcd_pl[idx].to;
        }
        steps %= span;
    }
    return lcd_pl[idx].at = lcd_pl[idx].from + (unsigned)steps;
}

static int lcd_play_known(unsigned idx)
{
    return lcd_pl[idx & 3].known;
}

static void lcd_play_note(const unsigned char *p, unsigned ilen, unsigned sel)
{
    unsigned idx = sel & 3, fps;
    if ((sel & 0xf8u) != 0x98u) return;
    if (ilen == 4) {
        if (p[4] == 1 || p[4] == 2) {
            lcd_pl[idx].loop = p[4] == 1;
        } else if (p[4] == 3 || p[4] == 4) {
            lcd_play_pos(idx);
            lcd_pl[idx].run = 0;
        } else if (p[4] == 5 && !lcd_pl[idx].run && lcd_pl[idx].known
                   && lcd_pl[idx].at < lcd_pl[idx].to) {
            /* carry on from where it was held */
            lcd_pl[idx].run = 1;
            fps = lcd_pl[idx].fps ? lcd_pl[idx].fps : 30;
            lcd_pl[idx].t0 = pad_ms()
                - (unsigned long)(lcd_pl[idx].at - lcd_pl[idx].from) * 1000ul / fps;
        }
    } else if (ilen == 8) {
        lcd_pl[idx].known = 1;
        lcd_pl[idx].run = 0;
        lcd_pl[idx].at = lcd_le32(p + 5);
    } else if (ilen == 14 || ilen == 24) {
        fps = lcd_fps((unsigned)p[13] | ((unsigned)p[14] << 8));
        lcd_pl[idx].known = 1;
        lcd_pl[idx].from = lcd_pl[idx].at = lcd_le32(p + 5);
        lcd_pl[idx].to = lcd_le32(p + 9);
        lcd_pl[idx].fps = fps ? fps : 30;
        lcd_pl[idx].t0 = pad_ms();
        lcd_pl[idx].run = 1;
    }
}

/* ★ WRITTEN AGAINST THE GAME'S OWN FRAME BUILDERS AND ITS DISPATCHER
 * (padlcd.h documents the table, the addresses, and what is still unnamed).
 *
 * Two mis-decodes are buried under this function and both are worth keeping
 * in view. v1 read the payload as u16 ids at stride 4 behind a display
 * index, inventing two screens and turning one command into three bogus
 * asset ids. v2 fixed the screens but kept inventing meaning: it named the
 * 14-byte form's two u32s "first" and "last" and called it a range, from a
 * single capture that happened to contain 54 and 928. The dispatcher at
 * 0x37e49c settles it - the u32 at payload offset 1 is the SAME struct
 * field the one-asset command sends as the asset, so it is the clip; the
 * other u32 is a field nobody has traced to a filler yet, and it is
 * published under a name that admits that.
 *
 * The 24-byte form is decoded here too. v2 dropped it as unknown while its
 * own header claimed it had no call sites; kind 3 of the dispatcher
 * (0x37e578 -> 0x51a86c) is that call site, and it carries the asset in the
 * same slot as the other two.
 *
 * Every cmd-f2 selector is ringed, decoded or not - v1 ringed only the
 * frames it already believed in, which is precisely how its mis-parse
 * survived a live capture that contained the evidence against it. */
static void lcd_publish(const unsigned char *p, int n)
{
    unsigned node, sel, ilen, slot, k, plen;
    if (n < 6 || !(p[0] & 0x80)) return;
    node = p[0] & 0x3f;
    if (!lcd_node() || node != lcd_node()) return;
    if (p[2] != 0xf2) return;
    sel = p[3];
    if (sel < 0x80u) return;      /* every LCD selector is >= 0x80          */
    ilen = p[1];                  /* cmd..cksum, so payload ends at p[1+ilen]*/
    if (ilen < 3 || (unsigned)n < ilen + 2) return;
    lcd_play_note(p, ilen, sel);  /* PAD-1184: with or without the panel   */
    lcd_map();
    if (!lcd_shm) return;

    /* THE RAW RING FIRST, so a mis-parse below is still on record - but
     * COALESCED (v4): a frame identical to the previous slot bumps that
     * slot's count instead of taking a new one. The first live reading
     * showed why this is not optional: the 0x90 poll arrives at 60 Hz
     * with a constant payload, so a raw ring held ~1 s of history and
     * every play command was flushed within a second of arriving. A 60 Hz
     * constant IS a count; recording it 64 times over is what destroyed
     * the evidence, not what kept it. */
    plen = ilen - 3;              /* bytes after the selector, before cksum */
    if (plen > 22) plen = 22;
    if (lcd_shm->ring_head) {
        slot = (lcd_shm->ring_head - 1u) % 64u;
        if (lcd_shm->ring[slot].sel == (unsigned char)sel
                && lcd_shm->ring[slot].len == (unsigned char)plen) {
            for (k = 0; k < plen; k++)
                if (lcd_shm->ring[slot].b[k] != p[4 + k]) break;
            if (k == plen) {
                lcd_shm->ring[slot].last = (unsigned)pad_ms();
                if (lcd_shm->ring[slot].rep < 0xffffu)
                    lcd_shm->ring[slot].rep++;
                goto ringed;
            }
        }
    }
    slot = lcd_shm->ring_head % 64u;
    lcd_shm->ring[slot].ms   = (unsigned)pad_ms();
    lcd_shm->ring[slot].last = lcd_shm->ring[slot].ms;
    lcd_shm->ring[slot].rep  = 1;
    lcd_shm->ring[slot].sel  = (unsigned char)sel;
    lcd_shm->ring[slot].len  = (unsigned char)plen;
    for (k = 0; k < plen; k++) lcd_shm->ring[slot].b[k] = p[4 + k];
    lcd_shm->ring_head++;
ringed:

    if ((sel & 0xf8u) == 0x98u) {           /* the play family              */
        if (ilen == 4) {
            /* [verb]. 1 and 2 precede content (play looping / play once);
             * 3, 4 and 5 arrive alone from dispatch kinds 7, 5 and 6. The
             * NUMBER is published: v2 stored these in a field called `mode`
             * whose reader only had words for 1 and 2, so a bare 3/4/5 -
             * every candidate for "stop" - reached the panel as silence. */
            lcd_shm->verb = p[4];
        } else if (ilen == 8) {             /* [0] [u32 A]                  */
            lcd_shm->asset = lcd_le32(p + 5);
            lcd_shm->aux = lcd_shm->rate = 0;
            lcd_shm->x1 = lcd_shm->x2 = lcd_shm->x3 = 0;
        } else if (ilen == 14 || ilen == 24) {
            /* [flags][u32 A][u32 D][u16 rate], and for 24 three more
             * fields after it. A is the clip either way. */
            lcd_shm->asset = lcd_le32(p + 5);
            lcd_shm->aux   = lcd_le32(p + 9);
            lcd_shm->rate  = lcd_fps((unsigned)p[13]
                                     | ((unsigned)p[14] << 8));
            if (ilen == 24) {
                lcd_shm->x1 = lcd_le32(p + 15);
                lcd_shm->x2 = lcd_le32(p + 19);
                lcd_shm->x3 = (unsigned)p[23] | ((unsigned)p[24] << 8);
            } else {
                lcd_shm->x1 = lcd_shm->x2 = lcd_shm->x3 = 0;
            }
        } else {
            return;                         /* ringed, not understood       */
        }
        lcd_shm->ms = (unsigned)pad_ms();
        lcd_shm->decoded++;
        lcd_shm->gen++;
    } else if ((sel & 0xf8u) == 0x80u && ilen >= 5) {
        lcd_shm->bright = p[4];             /* [brightness][fade]           */
        lcd_shm->fade   = p[5];
        lcd_shm->gen++;
    }
    /* 0x90 (status poll, wants a 12-byte reply) and the never-called 0x88 /
     * 0xb8 builders are ringed and left alone. (An earlier note here blamed
     * the 250 ms re-send on the unanswered poll; measured WITH the echo on,
     * every command is still double-issued 250 ms apart - pending clears on
     * SEND (0x37e484), it is the game's own habit. The echo stays only
     * because a correct-length reply keeps a raw bus dump readable.)
     * NOTE decoded++ fires ONLY for the play family above - never the 60 Hz
     * poll - so a reader can tell "the game re-commanded the display"
     * from "the block merely re-read". */
}

/* Budgeted like the skip log, and off unless PAD_LED_DEC_LOG is set. A run
 * decodes thousands of these; the point is a SAMPLE to compare against the
 * dropped frames, not a transcript. */
static int led_dec_log(void)
{
    static int budget = -1, used;
    if (budget < 0) {
        const char *e = getenv("PAD_LED_DEC_LOG");
        budget = e ? (*e ? atoi(e) : 200) : 0;
    }
    if (budget > 0 && used < budget) { used++; return 1; }
    return 0;
}

/* ---- THE SWELF-GENERATION LAMP DIALECT (batman) -------------------------
 *
 * WHY THERE IS A SECOND DECODER AT ALL. The three shapes above are godzilla's.
 * batman's light show speaks a different family entirely - 88 89 8a 8e 95 96
 * 98 9a 9e a0 a1 a2 a4 a5 a6 b4 b5 b7, ~109 frames/s through attract - and
 * every one of them comes out of ONE builder at 0x51896c in the game's own
 * ELF. There is no per-command builder to read, and no literal opcode byte
 * anywhere in the binary: the command IS a bitfield, assembled at 0x518ac4 as
 *
 *     cmd = 0x80 | f278 | f312 | f310
 *            bit5 ^      ^ bits4-2   ^ bits1-0
 *
 * and the same three fields then choose which blocks the body carries. So the
 * command byte is not a name to look up - it is the frame's own grammar,
 * and that is what makes this decodable at all.
 *
 *   A = cmd & 0x03   how the LEVEL is carried:
 *                    0 = every addressed lamp is 0x00   (no bytes spent)
 *                    1 = every addressed lamp is 0xff   (no bytes spent)
 *                    2 = one byte per addressed lamp    (0x518c1c)
 *                    3 = ONE byte shared by all of them (0x518af4)
 *   B = cmd & 0x1c   how channel B is carried (bitmap / uniform / two-value /
 *                    exception list). Channel B is NOT published - see the
 *                    note at the end of this comment. B == 0x10 is not this
 *                    body at all: it is the bank form, refused below.
 *   M = cmd & 0x20   picks the index-LIST body over the single-index one.
 *
 * A == 0 and A == 1 are the reason this decodes a light show rather than a
 * third of one, and they are invisible from a capture: the planner branches on
 * the shared level's VALUE at 0x51667c - 0x00 goes to 0x5169f8 and stores mode
 * 0, 0xff goes to 0x5169f4 and stores mode 1 - so all-off and all-on cost no
 * payload at all. Read as "carries no level" they lose every lamp the game
 * turns fully on, which on batman's node 8 is most of them.
 *
 * THE BODY, transcribed from 0x518aa4 (head), 0x518ad4 (short) and 0x518bb0
 * (value-block), with the branch that emits each part:
 *
 *   body[0] bit7 SET -> the index-bitmap form (0x518bb0):
 *     [0] flags   bit7 selected this form; bit6 is the FILL (see below);
 *                 bits5-0 say which middle bitmap bytes were transmitted
 *     [1] (first_group << 4) | last_group      0x518bd8, groups of 8 lamps
 *     [ ] the transmitted bitmap bytes                         0x518bf0
 *         bit k of the byte for group g = lamp g * 8 + k
 *     [ ] a channel-B selector bitmap, ceil(count/8) bytes, if B & 8  0x518c0c
 *     [ ] channel A: count bytes (A==2) or one byte (A==3), nothing for 0/1
 *     [ ] channel B tail: a full count-byte plane when B == 0, else an
 *         optional base byte (B & 0x10) and either one more byte
 *         (B & 0x0c == 8) or one per selector bit (B & 0x0c == 12)
 *
 *   THE BITMAP IS SPARSE, which is the part no capture would have shown. Only
 *   the first byte, the last byte, and the middles whose flag bit is set are
 *   on the wire; every other byte in the span is the FILL, all-ones or
 *   all-zeros by bit 6. A long run of identical bytes therefore costs nothing,
 *   which is how a frame addressing 45 lamps fits in 59 bytes.
 *
 *   body[0] bit7 CLEAR -> the short form (0x518ad4):
 *     [first index][middle indices...][last index | 0x80]  when M == 0x20
 *     [single index]                                       otherwise
 *     then channel A and the same channel-B tail.
 *
 * ★ THE EXACT-CLOSE RULE IS THE WHOLE SAFETY ARGUMENT. Nothing above is a
 * length the wire states outright; every block's size is derived from the
 * command bits and the bytes already read. So the walk must land EXACTLY on
 * the end of the body or the frame is refused - a mis-parse fails that test by
 * itself. It is the same trick the a6 bitmap split above uses, and it is what
 * makes this safe to run on boards the older decoder was never allowed near.
 *
 * Measured against the 20 commands of batman's own census (one real frame of
 * each, tests/test_spike2_led_wide.py): 19 close exactly. The twentieth is cmd
 * 70, which is not this family at all - bit 7 is clear and its own builder at
 * 0x51c2b4 owns it.
 *
 * NO NODE GATE, deliberately - it is the one real difference from the decoder
 * above. That decoder needs its nodes 1/8/9 restriction because its shapes are
 * loose enough to eat a strip frame and produce confident nonsense. This one
 * refuses anything that does not close exactly, so nodes 10 and 13 - a whole
 * LED-only board that carries no switches and had never appeared in the
 * window at all - can be read without inventing a rule about which boards are
 * allowed to be lamps. Frames that do not close are counted in wide_skipped.
 *
 * ★ CHANNEL B IS THE LAMP'S FADE TIME (PAD-1189), the time the board takes
 * to go from the lamp's level to the new one. Over 76,804 lamp writes in two
 * Spike 3 attracts (star_wars_2025_le, pokemon_le - the same grammar) it was
 * never 255 and never equal to a lit lamp's level, so not a second level a
 * lamp blinks to (a steady lamp would carry its own), only a small alphabet
 * 0..62; and the larger it is the longer the game holds the lamp before its
 * next change (2: ~35 ms, 6: ~170 ms, 20: ~0.67 s, 30: ~1 s). The board
 * ramps; the wire never carries the steps. led_wide_fades puts each change
 * that has one in the fade ring as a one-way envelope (old -> new, back in
 * 0), which the window already runs on top of val[]. The UNIT is not
 * established (the boards' firmware is encrypted): PAD_FADE_B_UNIT_MS,
 * default 10 - pokemon_le's B=60 chase steps every 0.600 s exactly.
 * leddecode.wide_fades is the twin.
 */
static unsigned popcount8(unsigned v)
{
    unsigned n = 0;
    for (v &= 0xff; v; v >>= 1) n += v & 1;
    return n;
}

/* ★ THE LONG INDEX-BITMAP BODY (item mode-leds, read off Godzilla Premium 1.16's
 * builder: the planner at 0x5ae3d8, the frame at 0x5b06ac). A bitmap window of
 * MORE than 8 groups cannot say which of its middle groups it sends in six flag
 * bits, so the planner switches form: the command gets M (0x20) and a THIRD header
 * byte follows the group nibbles. body[0] bits 0-3 say whether groups 0-3 of the
 * window are sent, body[2] bits 0-7 groups 4-11; a group not sent is the fill
 * byte (body[0] bit 6), and the first and last are NOT always sent. When every
 * group from 4 on is sent the planner drops the third byte and M (0x5ae5ec:
 * body[2] would have read 0xff), the only way a window over 8 groups comes
 * without M. The short walk refused both; in a Premium 1.16 game 838 of node 9's
 * frames were this form and every one closed exactly. leddecode.wide_long is the
 * twin. */
static int led_wide_long(unsigned cmd, const unsigned char *body, unsigned blen)
{
    if (!blen || !(body[0] & 0x80)) return 0;
    if (cmd & 0x20) return 1;
    return blen >= 2 && (int)(body[1] & 0x0f) - (int)(body[1] >> 4) + 1 > 8;
}

static int led_wide_walk(const unsigned char *body, unsigned blen, unsigned cmd,
                         unsigned char *idx, unsigned char *val, unsigned char *fade,
                         unsigned *nout)
{
    unsigned A = cmd & 0x03, B = cmd & 0x1c, M = cmd & 0x20;
    unsigned p = 0, cnt = 0, i, k, sel = 0, sl = 0;

    if (!blen) return 0;
    /* Path B (0x518b78) prefixes a BANK byte and addresses lamp bank*96+index,
     * which does not fit a [16][96] plane at all. Its commands are exactly the
     * ones with B == 0x10, so refusing them here is what stops a bank-4 lamp
     * being written over a bank-0 one. */
    if (B == 0x10) return 0;

    if (led_wide_long(cmd, body, blen)) {    /* the LONG bitmap body (above)  */
        unsigned first_g, last_g, span, hdr2, fill, sent;
        unsigned char win[12];
        if (blen < (M ? 3u : 2u) || (body[0] & 0x30)) return 0;
        first_g = body[1] >> 4;
        last_g  = body[1] & 0x0f;
        if (last_g < first_g || last_g > 11) return 0;
        span = last_g - first_g + 1;
        fill = (body[0] & 0x40) ? 0xff : 0x00;
        hdr2 = M ? body[2] : 0xff;
        p = M ? 3 : 2;
        for (i = 0; i < span; i++) {
            sent = i < 4 ? (body[0] >> i & 1) : (hdr2 >> (i - 4) & 1);
            if (sent) {
                if (p >= blen) return 0;
                win[i] = body[p++];
            } else {
                win[i] = (unsigned char)fill;
            }
        }
        for (i = 0; i < span; i++)
            for (k = 0; k < 8; k++)
                if (win[i] >> k & 1) {
                    unsigned e = (first_g + i) * 8 + k;
                    if (e >= 96 || cnt >= 96) return 0;
                    idx[cnt++] = (unsigned char)e;
                }
        if (!cnt) return 0;
        if ((idx[0] >> 3) != first_g || (idx[cnt - 1] >> 3) != last_g) return 0;
    } else if (body[0] & 0x80) {             /* the index-BITMAP body        */
        unsigned first_g, last_g, span, blk, t = 0, fill, flags;
        unsigned char win[12];
        /* M would put a further flags byte at body[2] whose bit base is not
         * established. Refused rather than stepped over. */
        if (blen < 2 || M) return 0;
        first_g = body[1] >> 4;
        last_g  = body[1] & 0x0f;
        if (last_g < first_g || last_g > 11) return 0;
        span = last_g - first_g + 1;
        if (span > 8) return 0;              /* would need >6 flag bits      */
        /* ★ THE BITMAP IS SPARSE: body[0]'s low bits say which of the MIDDLE
         * bytes were transmitted and bit 6 says what the omitted ones are, so
         * a run of identical bytes costs nothing. It is how a 45-lamp frame
         * fits in 59 bytes. First and last are always sent. */
        fill  = (body[0] & 0x40) ? 0xff : 0x00;
        flags = body[0] & 0x3f;
        blk = (span == 1) ? 1 : 2 + popcount8(flags);
        if (2 + blk > blen) return 0;
        for (i = 0; i < span; i++)
            win[i] = (i == 0 || i == span - 1 || (flags >> (i - 1) & 1))
                     ? body[2 + t++] : (unsigned char)fill;
        if (t != blk) return 0;
        p = 2 + blk;
        for (i = 0; i < span; i++)
            for (k = 0; k < 8; k++)
                if (win[i] >> k & 1) {
                    unsigned e = (first_g + i) * 8 + k;
                    if (e >= 96 || cnt >= 96) return 0;
                    idx[cnt++] = (unsigned char)e;
                }
        if (!cnt) return 0;
        /* The window must really be the span it claims, or the nibbles and the
         * bitmap disagree and one of them was misread. */
        if ((idx[0] >> 3) != first_g || (idx[cnt - 1] >> 3) != last_g) return 0;
    } else if (M) {                          /* [first][middles][last|0x80]  */
        for (;;) {
            if (p >= blen || cnt >= 96) return 0;
            idx[cnt++] = body[p] & 0x7f;
            if (body[p++] & 0x80) break;
        }
        if (cnt < 2) return 0;
    } else {                                 /* a single index, no terminator */
        if (body[0] > 95) return 0;
        idx[cnt++] = body[0];
        p = 1;
    }
    for (i = 1; i < cnt; i++)                /* the planner splits, never
                                              * reorders (0x516794)          */
        if (idx[i] <= idx[i - 1]) return 0;

    if (B & 0x08) {                          /* channel-B selector bitmap    */
        sl = (cnt + 7) / 8;
        if (p + sl > blen) return 0;
        sel = p;
        for (k = cnt; k < sl * 8; k++)       /* padding bits must be clear   */
            if (body[sel + (k >> 3)] >> (k & 7) & 1) return 0;
        p += sl;
    }

    /* ★ A == 0 AND A == 1 CARRY A LEVEL WITHOUT SPENDING A BYTE ON IT, and
     * this is the single most valuable line in the grammar. At 0x51667c the
     * planner reads the shared level and branches on its VALUE: 0x00 takes
     * 0x5169f8 and stores mode 0, 0xff takes 0x5169f4 and stores mode 1,
     * anything else keeps mode 3 and sends the byte. All-off and all-on - much
     * the commonest two states in a light show - are compressed into the
     * command byte itself. Reading 0 and 1 as "says nothing about brightness"
     * costs every lamp the game turns fully ON with one, which on batman's
     * node 8 is most of them. */
    if (A == 0) {
        for (i = 0; i < cnt; i++) val[i] = 0x00;
    } else if (A == 1) {
        for (i = 0; i < cnt; i++) val[i] = 0xff;
    } else if (A == 2) {                     /* one byte each (0x518c1c)     */
        if (p + cnt > blen) return 0;
        for (i = 0; i < cnt; i++) val[i] = body[p + i];
        p += cnt;
    } else {                                 /* one byte shared (0x518af4)   */
        if (p + 1 > blen) return 0;
        for (i = 0; i < cnt; i++) val[i] = body[p];
        p++;
    }

    /* Channel B: each lamp's FADE TIME (PAD-1189 - see the header), into
     * fade[] when the caller wants it (0 = the frame says none: snap). */
    if (B == 0) {                            /* one time each                */
        if (p + cnt > blen) return 0;
        if (fade) for (i = 0; i < cnt; i++) fade[i] = body[p + i];
        p += cnt;
    } else {
        unsigned char base = 0;
        if (B & 0x10) {                      /* the unselected lamps' time    */
            if (p + 1 > blen) return 0;
            base = body[p++];
        }
        if (fade) for (i = 0; i < cnt; i++) fade[i] = base;
        if ((B & 0x0c) == 0x08) {            /* one time for the selected     */
            if (p + 1 > blen) return 0;
            if (fade)
                for (k = 0; k < cnt; k++)
                    if (body[sel + (k >> 3)] >> (k & 7) & 1) fade[k] = body[p];
            p++;
        } else if ((B & 0x0c) == 0x0c) {     /* one time per selected lamp    */
            if (!sl) return 0;
            for (k = 0; k < cnt; k++)
                if (body[sel + (k >> 3)] >> (k & 7) & 1) {
                    if (p >= blen) return 0;
                    if (fade) fade[k] = body[p];
                    p++;
                }
        }
    }
    if (p != blen) return 0;                 /* ★ the whole safety net       */
    *nout = cnt;
    return 1;
}

/* ★ THE BANK FORM (item 165, read off Stranger Things LE 1.12's topper board,
 * node 12, and the builder's path B: batman 0x518b78, Stranger Things 0x4ece40).
 * A board with more than 96 lamps takes them in BANKS of 96: the command's B
 * field is set to 0x10 as a marker and the real B moves into a PREFIX byte with
 * the bank above it - body[0] = bank << 5 | B - and the body that follows is
 * the ordinary one for the command with that B, its indices within the bank.
 * Measured: every one of the eight commands the topper spoke (90 91 92 93 b0 b1
 * b2 b3, 72 RGB pixels = 216 channels in banks 0..2) closes exactly this way,
 * and until this was read every one of them was refused - which is what put a
 * whole board in wide_skipped. Returns the bank (0 for a frame with no prefix),
 * rewriting cmd, body and blen for the walk; -1 for a malformed prefix. Only
 * bank 0 fits the [16][96] plane: banks 1 to 4 are walked (they vote, and
 * count as decoded) and their levels go to version 6's `hi` plane (PAD-500,
 * led_hi). leddecode.wide_bank is the twin. */
static int led_wide_strip_bank(unsigned *cmd, const unsigned char **body, unsigned *blen)
{
    unsigned pre;
    if ((*cmd & 0x1c) != 0x10) return 0;
    if (*blen < 2) return -1;
    pre = (*body)[0];
    if (pre & 0x03) return -1;
    *cmd = (*cmd & ~0x1cu) | (pre & 0x1cu);
    (*body)++;
    (*blen)--;
    return (int)(pre >> 5);
}

/* Does this TITLE speak the swelf dialect? Fed one bit per frame that reached
 * the walk; answers "not yet / no / yes".
 *
 * The window is deliberately small and the threshold deliberately far from
 * both observed populations - measured over 200 frames, batman 200/200 and
 * godzilla_pro 0/200 - because the point is not to draw a fine line, it is to
 * refuse to draw one at all until the answer is obvious.
 * Until the sample fills, frames are walked and counted but NOTHING is
 * published: a title that turns out to be godzilla must never have written a
 * lamp value in the meantime, and 200 frames is well under a second of attract
 * on either generation.
 *
 * PAD_LED_WIDE=2 forces it on, for a title whose rate sits somewhere nobody
 * has seen yet; PAD_LED_WIDE=0 turns the whole decoder off. */
/* The verdict, once it exists, WITHOUT feeding the sample - see
 * led_wide_settled() below for why that distinction is load-bearing. */
static int led_wide_verdict = -1;             /* -1 undecided, 0 no, 1 yes   */

static int led_wide_dialect(int accepted)
{
    enum { SAMPLE = 200 };
    static unsigned seen, ok;
    static int forced = -1;

    if (forced < 0) {
        const char *e = getenv("PAD_LED_WIDE");
        forced = (e && *e == '2') ? 1 : 0;
    }
    if (forced) return 1;
    if (led_wide_verdict >= 0) return led_wide_verdict;

    seen++;
    ok += (unsigned)(accepted != 0);
    if (seen < SAMPLE) return 0;

    led_wide_verdict = (ok * 100 >= seen * 50);
    led_pend_settle(led_wide_verdict);           /* PAD-1093: before this frame publishes */
    {
        char m[160];
        snprintf(m, sizeof m,
                 "[ledwide] dialect %s: %u of %u frames parsed exactly\n",
                 led_wide_verdict ? "ACCEPTED - publishing lamps"
                         : "REFUSED - this title is not the swelf generation",
                 ok, seen);
        logmsg(m);
    }
    return led_wide_verdict;
}

/* ★ THE VERDICT WITHOUT VOTING ON IT (PAD-129). The insert boards' other
 * commands are offered to this grammar only once the answer is already in,
 * and asking through here is what keeps that true: the sample is still drawn
 * from exactly the frames it was drawn from before - the non-insert boards
 * and the godzilla commands that fall through - so every title's verdict is
 * the one it has today, and widening what gets DECODED cannot quietly change
 * what gets BELIEVED. */
static int led_wide_settled(void)
{
    static int forced = -1;
    if (forced < 0) {
        const char *e = getenv("PAD_LED_WIDE");
        forced = (e && *e == '2') ? 1 : 0;
    }
    return forced ? 1 : led_wide_verdict == 1;
}

/* Returns 1 ONLY when the frame was actually published. A refusal returns 0, so
 * the caller carries on exactly as it did before this function existed - the
 * old `skipped` counter and PAD_LED_SKIP_LOG keep seeing every frame that
 * nothing decoded, which is what keeps them comparable with older runs.
 * wide_decoded/wide_skipped answer the separate question "how did THIS decoder
 * do", and a frame can honestly appear in both. */
/* PAD-1189: the fade ring entries for one wide frame's lamps - each lamp
 * whose level changes with a fade time (channel B) goes FROM its level in
 * val[] (read BEFORE the frame lands there) TO the new one at that time, and
 * back in 0, so the window ramps it and lets go on val[]. Neighbours going
 * the same way at the same time share one entry (a range), so a chase step
 * of 45 lamps is a handful of entries in the 96-entry ring. The ring's rate
 * unit is the window's (playfield.py FADE_UNIT_MS, 12 ms); channel B's is
 * PAD_FADE_B_UNIT_MS (default 10). s3leds.PadLed._fades is the twin. */
static void led_fade_entry(unsigned node, unsigned start, unsigned end,
                           unsigned char from, unsigned char to, unsigned units)
{
    unsigned slot = led_shm->fade_head % 96u;
    led_shm->fade[slot].ms    = (unsigned)pad_ms();
    led_shm->fade[slot].node  = (unsigned char)node;
    led_shm->fade[slot].start = (unsigned char)start;
    led_shm->fade[slot].end   = (unsigned char)end;
    led_shm->fade[slot].from  = from;
    led_shm->fade[slot].to    = to;
    led_shm->fade[slot].rise  = (unsigned char)(to >= from ? units : 0);
    led_shm->fade[slot].fall  = (unsigned char)(to >= from ? 0 : units);
    led_shm->fade[slot].pad   = 0;
    led_shm->fade_head++;     /* AFTER the entry, single writer */
}

static void led_wide_fades(unsigned node, const unsigned char *idx,
                           const unsigned char *val, const unsigned char *fade,
                           unsigned cnt)
{
    static int unit10 = -1;                  /* channel-B unit, in 0.1 ms   */
    unsigned i, have = 0, s0 = 0, s1 = 0, u0 = 0;
    unsigned char f0 = 0, t0 = 0;
    if (!led_shm || node >= 16 || !fade) return;
    if (unit10 < 0) {                        /* "10", "12.5": tenths of a ms */
        const char *e = getenv("PAD_FADE_B_UNIT_MS");
        int v = 0, frac = -1;
        for (; e && *e; e++) {
            if (*e == '.' && frac < 0) { frac = 0; continue; }
            if (*e < '0' || *e > '9' || v > 100000) break;
            if (frac < 0) v = v * 10 + (*e - '0');
            else if (frac++ == 0) v = v * 10 + (*e - '0');
        }
        if (frac < 1) v *= 10;               /* no tenths digit given        */
        unit10 = v > 0 ? v : 100;
    }
    for (i = 0; i < cnt; i++) {
        unsigned char old, to = val[i];
        unsigned units;
        if (idx[i] >= 96 || !fade[i]) continue;
        old = led_shm->val[node][idx[i]];
        if (old == to) continue;
        units = (fade[i] * (unsigned)unit10 + 60) / 120;   /* -> 12 ms units */
        if (units < 1) units = 1;
        if (units > 255) units = 255;
        if (have && idx[i] == s1 + 1 && old == f0 && to == t0 && units == u0) {
            s1 = idx[i];
            continue;
        }
        if (have) led_fade_entry(node, s0, s1, f0, t0, u0);
        have = 1; s0 = s1 = idx[i]; f0 = old; t0 = to; u0 = units;
    }
    if (have) led_fade_entry(node, s0, s1, f0, t0, u0);
}

static int led_wide_publish(unsigned node, unsigned cmd,
                            const unsigned char *body, unsigned blen)
{
    unsigned char idx[96], val[96], fade[96];
    unsigned cnt = 0, i, cmd0 = cmd;
    int bank;

    /* 0x80..0xbf AND NOTHING ELSE, which is a bound the builder proves rather
     * than one chosen to be safe: cmd = 0x80 | ((M|B) & 0x7f) | A with M <=
     * 0x20, B <= 0x1c and A <= 3, so bit 6 can never be set (path B's 0x90|...
     * lands inside the same range). Everything at 0xc0 and up is link,
     * identity or config - 0xfe alone arrives ~200 times per node per five
     * minutes - and letting those reach the walk cost nothing but made
     * wide_skipped read 8381 against 267 on the first live run, which is a
     * counter measuring protocol chatter rather than lamp frames we failed. */
    if ((cmd & 0xc0) != 0x80 || blen < 1) return 0;
    bank = led_wide_strip_bank(&cmd, &body, &blen);

    /* The long bitmap body is refused on THIS path
     * item mode-leds: the per-title verdict and what it publishes stay exactly
     * what they were. The per-node path below (led_node_wide_publish) reads it. */
    if (bank < 0 || led_wide_long(cmd, body, blen) || !led_wide_walk(body, blen, cmd, idx, val, fade, &cnt)) {
        led_wide_dialect(0);
        led_map();
        /* ★ EXCEPT A STRIP BOARD'S, ONCE THE TITLE'S VERDICT IS IN (PAD-500).
         * That refusal is how a strip lost most of its picture: the long body
         * is the form a strip is repainted in bulk, and on a title that speaks
         * this dialect the per-node path never runs (it stands down once the
         * title has settled). A live John Wick LE 1.02 run sat with five blade
         * pixels lit for a minute while its traced game had sent 4361 long
         * frames to node 2 (of 7283; 557 of the speakers' 2385 on node 7, 1779
         * of the topper's 5036 on node 12), every one of which this walk
         * closes exactly. Read as LEVELS ONLY (led_strip_levels) and only after
         * the vote: the frame still votes no above, exactly as it always did,
         * so the verdict is drawn from the same frames; nothing that counts
         * toward the light-show announcer sees it.
         *
         * ★ AND THE INSERT BOARDS' TOO (PAD-658). A blocks mode's light show
         * paints every placed insert each tick (83 on Godzilla), and the game
         * sends that many held lamps as LONG bitmap frames - so on a title
         * whose verdict is in (Godzilla LE 1.16: 200 of 200) the show reached
         * the boards and never the view: the long frames fell through to the
         * godzilla shapes, which refuse or misread them, and David saw no show
         * at all on the playfield. The same levels-only read as the strips -
         * the announcer's moves and notes untouched - and the lamps marked as
         * the wide layer's, as a short frame's are, so a base `cmd 70` does
         * not put them back. */
        if (bank >= 0 && led_wide_settled() && led_shm
                && led_wide_long(cmd, body, blen)
                && led_wide_walk(body, blen, cmd, idx, val, 0, &cnt)) {
            if (led_insert_node(node) && bank == 0)
                for (i = 0; i < cnt; i++)
                    if (node < 16 && idx[i] < 96) led_wide_owns[node][idx[i]] = 1;
            led_strip_levels(node, bank, idx, val, cnt);
            if (led_shm_len >= 8192) led_shm->wide_decoded++;
            return 1;
        }
        /* PAD-1093: the vote is still out - keep what this long frame says */
        if (bank >= 0 && led_wide_verdict < 0 && !led_wide_settled()
                && led_wide_long(cmd, body, blen)
                && led_wide_walk(body, blen, cmd, idx, val, 0, &cnt))
            led_pend_put(node, bank, idx, val, cnt);
        if (led_shm && led_shm_len >= 8192) led_shm->wide_skipped++;
        return 0;
    }
    /* ★ THE TITLE HAS TO PROVE IT SPEAKS THIS DIALECT BEFORE ANY OF IT IS
     * PUBLISHED, and the first godzilla regression run is why this is here.
     *
     * The exact-close test is a strong filter but not a perfect one, and over
     * a whole run "not perfect" shows: godzilla's node-7 strip board threw
     * 1532 frames at this grammar and SEVEN closed exactly - 0.5%, every one a
     * coincidence, and every one about to write a confident lamp value onto a
     * board whose encoding this file has refused to guess at since it was
     * written.
     *
     * No per-frame test can separate those seven from the real thing. A
     * per-RUN one can, because the two populations are nowhere near each
     * other: batman accepts 83% of what it offers this grammar, godzilla 0.5%.
     * So nothing is published until the rate is in evidence, and once it says
     * no it says no for the rest of the run. Same reasoning as the light-show
     * announcer above - a rate, not a count. */
    if (!led_wide_dialect(1)) {
        /* PAD-1093: not yet decided - keep it; refused - nothing is kept */
        if (led_wide_verdict < 0) led_pend_put(node, bank, idx, val, cnt);
        return 0;
    }

    /* ★ NO ENUMERATION GATE HERE ANY MORE (item 165, Stranger Things LE 1.12).
     * This used to refuse a frame addressing any index the board "never
     * announced" in the 6-byte 0x84/0x85 walk. On this generation those frames
     * are not an inventory at all: they are single-lamp WRITES (0x84 off, 0x85
     * on - the grammar below reads them so), and the board sends them all game
     * long for whichever lamps its show touches one at a time. So led_known
     * held "the lamps written singly so far", and a bitmap frame carrying the
     * whole playfield was refused for the first lamp in it that had not yet
     * been. Measured on a traced Stranger Things game with a mode holding 81
     * inserts: node 8 sent one 36-lamp frame and node 9 one 29-lamp frame the
     * moment the hold began, the wire showed them, and the plane never moved -
     * every one of those frames died here. The exact-close rule and the title's
     * 200-frame vote are the safety; a frame that passes both and names a lamp
     * outside the walk costs a cell nobody maps, which is nothing beside a
     * board that never publishes. */
    led_map();
    if (!led_shm) return 0;
    if (bank > 0) {                          /* walked and counted; levels to `hi` (v6) */
        led_hi(node, bank, idx, val, cnt);
        if (led_shm_len >= 8192) led_shm->wide_decoded++;
        return 1;
    }
    led_wide_fades(node, idx, val, fade, cnt);    /* PAD-1189, before val[] moves */
    for (i = 0; i < cnt; i++) {
        if (node < 16 && idx[i] < 96) led_wide_owns[node][idx[i]] = 1;
        led_val(node, idx[i], val[i]);
    }
    led_shm->decoded += cnt;
    led_shm->gen++;
    if (led_shm_len >= 8192) led_shm->wide_decoded++;
    if (!led_show_cmd(cmd0)) led_show_note(node, cmd0, cnt);     /* PAD-255 */
    if (led_dec_log()) {
        char l[256];
        int q = 0;
        q += snprintf(l + q, sizeof l - q,
                      "[ledwide] node=%u cmd=%02x blen=%u leds=%u v0=%02x idx=",
                      node, cmd, blen, cnt, val[0]);
        for (i = 0; i < cnt && q < (int)sizeof l - 8; i++)
            q += snprintf(l + q, sizeof l - q, "%u,", idx[i]);
        snprintf(l + q, sizeof l - q, "\n");
        logmsg(l);
    }
    return 1;
}

/* ★ THE SAME GRAMMAR, PROVEN PER BOARD (item mode-leds, Godzilla Premium 1.16).
 *
 * The per-title vote above was drawn over EVERY board, and on godzilla that means
 * the strip boards (nodes 12, 14) that do not speak this grammar - godzilla_pro's
 * node 7 accepted 0.5%, and the title said no. That was right for Pro 1.15 and
 * wrong for Premium 1.16: its INSERT boards take their levels in exactly this
 * grammar (84 85 88 8a 94 95 96 97 9e a2 a6 aa b4 b5 ba ...), measured over a
 * whole traced game: node 8 2444 of 2444 frames closed exactly, node 9 7623 of
 * 7623 with the long bitmap body, node 1 589 of 589; node 12 36%, node 14 0%. So
 * the title vote refused, the insert levels were never decoded, and the virtual
 * playfield showed neither the game's in-play inserts nor a mode's.
 *
 * And the old godzilla shapes read those boards WRONG on this build: `97 4e d3 03`
 * is lamp 78 at 0xd3 with the builder's fade byte 03 (a mode's pulse, commanded as
 * 0xd3 and read back as that), which the indexed shape refuses for its missing
 * 0x0f gap; `a6 2a d0 a6 78` is lamps 42 AND 80, of which the shape keeps one.
 *
 * So each board votes for ITSELF, with its own frames, and only the ones that
 * cannot be a coincidence count: a frame that addresses two or more lamps and
 * closes exactly is a yes, a frame that does not close is a no, and a one-lamp
 * frame does not vote at all (almost any three bytes close as one lamp). 200
 * votes, and 90% yes. A board that says yes has EVERY command in 0x80..0xbf read
 * this way, the godzilla shapes included, before anything else sees the frame;
 * a frame the walk refuses falls through to what read it before. A board that
 * says no, or has not decided, is read exactly as before, and a title whose own
 * verdict is yes (batman) never comes here. Premium 1.16: nodes 1, 7, 8, 9 yes
 * (200 of 200 each, decided 53-76 s into the boot), 12 and 14 no. */
/* PAD-1093: an insert board's frame that led_publish turns away before the
 * title's vote is in - any command the godzilla shapes do not own (8a, 84,
 * 85, 96 ...) left at their gate, never reaching led_wide_publish. Guardians
 * LE turns its GI on with exactly such a frame (cmd 8a, nodes 8 and 9) twelve
 * seconds into a nineteen-second vote. It is walked and KEPT (led_pend_put),
 * and NOT voted on: the vote is drawn from the frames it always was (see
 * led_wide_settled), so this changes what a title shows once it is believed,
 * never whether it is. */
static void led_pend_offer(unsigned node, unsigned cmd,
                           const unsigned char *body, unsigned blen)
{
    static int wide = -1;
    unsigned char idx[96], val[96];
    unsigned cnt = 0;
    int bank;
    if (wide < 0) {
        const char *e = getenv("PAD_LED_WIDE");
        wide = (e && *e == '0') ? 0 : 1;
    }
    if (!wide || led_wide_verdict >= 0 || led_wide_settled()) return;
    if ((cmd & 0xc0) != 0x80 || blen < 1) return;
    bank = led_wide_strip_bank(&cmd, &body, &blen);
    if (bank < 0 || !led_wide_walk(body, blen, cmd, idx, val, 0, &cnt)) return;
    led_pend_put(node, bank, idx, val, cnt);
}

static signed char led_node_verdict[16];         /* 0 undecided, 1 yes, -1 no   */
static unsigned short led_node_votes[16], led_node_yes[16];

static int led_node_wide_publish(unsigned node, unsigned cmd,
                                 const unsigned char *body, unsigned blen)
{
    unsigned char idx[96], val[96], fade[96];
    unsigned cnt = 0, i, ok, cmd0 = cmd;
    int bank;
    if (node >= 16 || (cmd & 0xc0) != 0x80 || blen < 1 || led_wide_settled()) return 0;
    if (led_node_verdict[node] < 0) return 0;
    bank = led_wide_strip_bank(&cmd, &body, &blen);     /* item 165: a banked board's prefix */
    ok = bank >= 0 && led_wide_walk(body, blen, cmd, idx, val, fade, &cnt);
    if (!led_node_verdict[node]) {
        if (ok && cnt < 2) return 0;             /* one lamp: no vote           */
        led_node_votes[node]++;
        led_node_yes[node] += ok ? 1u : 0u;
        if (led_node_votes[node] < 200) return 0;
        led_node_verdict[node] = (signed char)(led_node_yes[node] * 100u >= led_node_votes[node] * 90u ? 1 : -1);
        {
            char m[200];
            snprintf(m, sizeof m, "[ledwide] node %u dialect %s: %u of %u multi-lamp frames parsed exactly\n",
                     node, led_node_verdict[node] > 0 ? "ACCEPTED - its lamps are read this way"
                                                      : "REFUSED - its lamps stay with the older shapes",
                     led_node_yes[node], led_node_votes[node]);
            logmsg(m);
        }
        return 0;
    }
    /* nothing is taken from the title's own vote while it is still drawing its sample */
    if (!ok || led_wide_verdict < 0) return 0;
    /* no enumeration gate: on a board that voted for this grammar the 0x84/0x85
     * six-byte frames were single-lamp writes, not an inventory - see the same
     * note in led_wide_publish (item 165) */
    led_map();
    if (!led_shm) return 0;
    if (bank > 0) {                              /* walked and counted; levels to `hi` (v6) */
        led_hi(node, bank, idx, val, cnt);
        if (led_shm_len >= 8192) led_shm->wide_decoded++;
        return 1;
    }
    led_wide_fades(node, idx, val, fade, cnt);    /* PAD-1189, before val[] moves */
    for (i = 0; i < cnt; i++) {
        led_wide_owns[node][idx[i]] = 1;
        led_val(node, idx[i], val[i]);
    }
    led_shm->decoded += cnt;
    led_shm->gen++;
    if (led_shm_len >= 8192) led_shm->wide_decoded++;
    if (!led_show_cmd(cmd0)) led_show_note(node, cmd0, cnt);     /* PAD-255 */
    return 1;
}

/* THE LEVEL A `cmd 70` LAMP WRITE CARRIES, AS THE 0..255 val[] TAKES.
 *
 * The frame is [node][05][70][idx][v16 lo][v16 hi][cksum][rlen] - item 50 read
 * that shape off turtles_pro's Single LED Test and wrote it down right there in
 * led_publish - and the decode then took p[4] ALONE. A whole byte of the level
 * was dropped and nothing noticed, because on every title measured then the
 * value was 0x0000: godzilla_pro sent 6579 of 6579 and turtles_pro 7755 of 7755
 * as ZEROS. This command was the base layer's own CLEAR on those titles and
 * never anything else, so the half that was read was always the right half.
 *
 * ★ A HOME EDITION DRIVES ITS WHOLE ATTRACT PICTURE THROUGH IT (PAD-125,
 * 2026-09-10), and that is what exposed the other half. jurassic_park_the_pin
 * 1.05 and star_wars_elg 1.10 have ONE playfield board and speak none of the
 * indexed shapes below to it at all: measured over two full runs with the bus
 * logged, node 8 took 4260 and 6468 `cmd 70` writes and 0 of 97/a2..a6/b4/b5.
 * The Pin holds nine lamps up - 0x0400 on LEFT RAMP H, LEFT RAMP RESCUE,
 * BRACHIOSAURUS MODE and 2X, 0x0500 on PTERANODON MODE and DOUBLE SCORE,
 * 0x0800 on BACKPANEL FLASH, 0x0702 on STEGOSAURUS MODE, 0x0303 on GALLIMIMUS
 * MODE - and read as p[4] those are 0, 0, 0, 2 and 3. SEVEN of the nine went
 * dark and the other two rendered at 2/255 and 3/255, which is the ticket, word
 * for word: "Jurassic Park only has 2 static LEDs lit in attract mode".
 *
 * ★ 0x800 IS FULL BRIGHTNESS, and the ladder is what says so rather than an
 * assumption about the field's width. Every `cmd 70` value on the wire across
 * both titles, 10728 writes on nodes 8 and 12:
 *
 *     0x0000  0x0200  0x0303  0x0400  0x0500  0x0600  0x0700  0x0702  0x0800
 *
 * The high byte walks 0..8 and STOPS at 8 - eighths of full, with 0x0303 and
 * 0x0702 sitting a hair off 3/8 and 7/8 - so the range is 0..0x800 and not the
 * 0..0xffff the two bytes could hold. Nothing above 0x800 has ever been seen;
 * the clamp keeps a title that sends one from wrapping into a dark lamp, which
 * is the failure this whole function exists to avoid.
 *
 * ★ AND IT IS NOT ONLY THE HOME EDITIONS. jurassic_park_le 1.16 - a full-size
 * cabinet with the ordinary three insert boards - lights 42 lamps across nodes
 * 1, 8 and 9 and every level on 8 and 9 is one of this ladder's rungs, so the
 * same half-read was dimming or hiding most of its picture too. The rule is
 * the COMMAND, never the model: any title that speaks `cmd 70` was affected.
 *
 * A ZERO IS STILL A ZERO, so godzilla and turtles decode exactly as they did. */
static unsigned char led_level70(unsigned lo, unsigned hi)
{
    enum { FULL = 0x800 };               /* 8/8, measured - see above */
    unsigned v = lo | (hi << 8);
    if (v > FULL) v = FULL;
    return (unsigned char)(v * 255u / FULL);
}

/* THE SHOW GATE: 30 lamp commands inside 3 seconds AND a picture MOVING at
 * show rate inside the same 3 seconds. Returns 1 on the one frame that proves
 * a show is running, 2 on the one frame that proves the rate is there and the
 * picture is not moving, and 0 otherwise. `window` takes the age of the
 * 30th-oldest command, for the message.
 *
 * ★ "MOVING" IS A RATE (led_moving, 200 changed lamp writes in 3 s) AND NOT
 * "anything moved", and that is PAD-129's second pass rather than its first.
 * While the insert boards went undecoded a Home Edition's picture never moved
 * at all on the alerts screen, so one change was proof enough; with the show
 * itself decoded both states move and the amount is the whole difference.
 * Measured per lamp write: parked on the alerts screen for six minutes,
 * jurassic_park_the_pin produced 54 changes and star_wars_elg 114, all of
 * them in one burst as the boards came up, then nothing; in attract the same
 * card runs about 1900 per 10 s, and the busiest 3 s window across godzilla,
 * turtles, batman and DnD is 508 to 1278. 200 is between 114 and 508 with a
 * margin on both sides.
 *
 * ITS OWN FUNCTION SO IT CAN BE TESTED. Everything it needs is an argument -
 * the clock and whether the picture moved recently - so tests/test_spike2_
 * led_show_gate.py compiles this exact text out of this file and drives it
 * with a scripted timeline. The rate half went wrong twice before this
 * detector settled (see the caller) and had no test either time.
 *
 * THE SECOND CONDITION IS PAD-129's. The rate alone says only that a board is
 * being TALKED TO, and a Home Edition talks to its one board at 11 writes a
 * second for ever, from boot, holding twenty unchanging levels - so the rate
 * was met at 12.3 s on jurassic_park_the_pin and 15.2 s on star_wars_elg with
 * the machine still on its Tech Alerts screen, autoattract.sh stood down, and
 * neither title ever reached attract at all. Replayed over every capture on
 * this disk that contains a boot:
 *
 *   title                    rate alone   this gate   press that cleared it
 *   jurassic_park_the_pin    12.3 s       NEVER       none: it never left
 *   star_wars_elg            15.2 s       NEVER       none: it never left
 *   godzilla_pro (x1_gz)     75.1 s       120.0 s     116.6 s
 *   turtles_pro (i50 run1)  129.0 s       168.7 s     167 s
 *   batman (item82 run2)     35.7 s        36.2 s      27.8 s
 *   batman (item82 run3)     71.9 s        72.4 s      27.8 s
 *   dungeons_and_dragons_le  16.2 s        17.8 s     none in that log
 *
 * Every one of those lands AFTER the press that cleared the screen and within
 * seconds of it, and the two titles that never got a press never announce.
 *
 * x1_gz is the one run with an independent answer, and it is the reason to
 * believe this ordering rather than the old one: autoattract pressed Service
 * Back three times (21.6 s, 69.0 s, 116.6 s), the third took, and that run's
 * OWN announcement - made by the pre-item-79 detector, which did not count
 * cmd 70 - landed at 118.2 s. This gate says 120.0 s. The rate alone says
 * 75.1 s, 41 s before the press that actually cleared the screen, so it would
 * have cancelled the press that worked. */
static int led_show_gate(unsigned long now, int moving, unsigned long *window)
{
    static unsigned long t30[30];            /* time of the (n-30)th command */
    static unsigned nlamps;
    static int announced;
    static int said_still;
    unsigned slot;

    if (announced) return 0;
    slot = nlamps % 30;
    if (nlamps >= 30 && now - t30[slot] <= 3000) {
        *window = now - t30[slot];
        if (moving) {
            announced = 1;
            return 1;
        }
        /* The window keeps sliding while the picture stays still, so the
         * announcement lands on the first moving frame after it, not 30
         * frames later. */
        t30[slot] = now;
        nlamps++;
        if (!said_still) {
            said_still = 1;
            return 2;
        }
        return 0;
    }
    t30[slot] = now;
    nlamps++;
    return 0;
}

/* One lamp frame's say in the show announcer (see the caller in led_publish
 * for the whole history). `weight` is how many lamp WRITES it carried: 1 for
 * each command of the fixed set, and the lamps a swelf-family frame actually
 * published for the wide decoders (PAD-255). led_show_gate is fed once per
 * write, so the rate half reads "30 lamp writes in 3 s". */
static void led_show_note(unsigned node, unsigned cmd, unsigned weight)
{
    if (weight > 30) weight = 30;
    unsigned long now = pad_ms(), window = 0;
    int verdict = 0;
    while (weight-- && !verdict)
        verdict = led_show_gate(now, led_moving(now), &window);
    if (verdict == 1) {
        char m[144];
        snprintf(m, sizeof m,
                 "[led] light show running: 30 lamp commands in %lu ms "
                 "and the picture is moving (last node=%u cmd=%02x, "
                 "%lu ms)\n", window, node, cmd, now);
        logmsg(m);
    } else if (verdict == 2) {
        /* SAYS SO ONCE, because "the rate is there and the picture is
         * not moving" is the exact shape of a machine parked on Tech
         * Alerts, and a run that ends that way should not be silent
         * about it. It also separates the two ways of not announcing:
         * nothing has changed at all, or things are changing but far
         * below show rate. */
        char m[224];
        snprintf(m, sizeof m,
                 "[led] lamp traffic with a STILL picture: 30 commands "
                 "in %lu ms and %s - a board refresh, not a show "
                 "(node=%u cmd=%02x, %lu ms)\n", window,
                 led_moved_recently(now)
                     ? "the picture is changing below show rate"
                     : "no lamp has changed value",
                 node, cmd, now);
        logmsg(m);
    }
}

static void led_publish(const unsigned char *p, int n)
{
    unsigned node, cmd, blen, i;
    const unsigned char *body;
    static const struct { int extra, gap; } shape[3] = { {1,1}, {2,1}, {3,2} };
    int s;

    if (n < 5 || !(p[0] & 0x80)) return;
    node = p[0] & 0x3f;
    cmd  = p[2];
    led_pub_seq++;                       /* PAD-1093: one count per frame (led_pend_drop) */

    /* THE ATTRACT LIGHT SHOW, announced once, because it is the "past Tech
     * Alerts" signal gamestate.sh reads (item 27). The old test - "a clip
     * opened" (filesrc) - was broken by star_wars_le, which serves clips WHILE
     * sitting on the Tech Alerts screen; its attract clip set is a superset of
     * its alerts clip set, so nothing on the video side can see the state.
     * What CAN see it is the game's own output to the boards: on the full
     * godzilla_pro boot trace (led_trace_1d.log), the whole Tech Alerts period
     * carried exactly 2 lamp-class frames (strip-board boot config, one a4
     * each to nodes 12 and 14) against ~3800 in the first 80 s of attract,
     * and the first attract lamp frame landed 300 ms after the Service Back
     * press that took. The threshold of 10 absorbs boot config with a wide
     * margin; attract crosses it in well under a second.
     *
     * Counted on ANY node, BEFORE the insert-node gate, on purpose: the gate
     * is Godzilla's node numbering, and a title whose insert boards sit
     * elsewhere (the group->node mapping shifts per title - see nodecensus.py)
     * must still trip this line. One line per run; gamestate.sh greps it. */
    /* 0x70 joined the set for the OLDER (swelf) generation - item 79.
     * batman sat visibly in attract while this announcer stayed silent,
     * because that generation's show never speaks the a2-family. The
     * command census (PAD_CMD_CENSUS=1, batman 2026-08-24) measured cmd 70
     * - the base-layer lamp write this file already decodes - at ~109/s
     * sustained through attract against ZERO occurrences in the whole
     * boot-plus-Tech-Alerts window, a wider margin than godzilla's own
     * signal has. The show families this file does NOT decode (72/52/8a,
     * ~35-40/s each) are deliberately not counted: nothing is known about
     * their semantics, and guessed lamp commands are how this detector
     * went wrong twice before. The 30-in-3s rate gate below still guards
     * the star_wars service-menu-entry trap. */
    /* ★ AND THAT cmd 70 WAS THE RE-INIT, NOT THE SHOW (PAD-255). It is sent
     * only inside a board init, and the rig re-initialised every board at
     * every service visit because it answered the `ff` frame count with 0
     * (nb_rx_count). With the count answered batman sends no cmd 70 after
     * bring-up at all - and its lamps move exactly as much as before (128
     * cells changing in 20 s of attract, either way), because its show is
     * the swelf family the wide decoders read (8a/96/9a/86...: 0x80..0xbf).
     * So those frames now count too - from led_wide_publish and
     * led_node_wide_publish, once PUBLISHED, weighted by the lamps they
     * wrote. By lamps and not by frames because a Home Edition's show is few
     * and wide: jurassic_park_the_pin sends one cmd 86 every ~135 ms, Tech
     * Alerts and attract alike, so 30 frames in 3 s is never met without the
     * re-init's cmd 70 padding the rate. The rate half only ever says "a
     * board is being talked to"; the moving half is what decides (see
     * led_show_gate), and it is unchanged. cmd 70 stays in the set for the
     * bring-up inits and the encoder-only comparison run. */
    if (led_show_cmd(cmd)) {
        /* RATE-QUALIFIED, not a bare count. The first version announced at
         * the 10th lamp command ever, and star_wars_le promptly showed why
         * that is wrong: a press that walks into the SERVICE MENU emits a
         * small lamp burst on entry, the 10-count tripped on it, autoattract
         * declared "past Tech Alerts" over a parked menu, and the run was
         * lost (2026-08-10, the surface-fix verification run). The attract
         * show is not a count, it is a RATE - ~40 commands/s sustained on
         * both titles measured - so the declaration now needs 30 lamp
         * commands inside 3 seconds: attract crosses that inside the first
         * second, Godzilla's whole alerts wait had 2 commands total, and a
         * menu-entry blip would need to sustain 10/s for 3 s to fake it. */
        /* ★ AND A RATE IS NOT ENOUGH EITHER - PAD-129. The rate says a board
         * is being TALKED TO; it does not say the game is drawing anything.
         * See led_show_gate() above for the measurement and for what it cost
         * the two Home Editions. The second half of the test is that the
         * published picture is MOVING AT SHOW RATE inside the same three
         * seconds, which is `led_val` above keeping the last 200 change
         * times. */
        led_show_note(node, cmd, 1);
    }

    /* The boot enumeration: remember which indices this board really has.
     *
     * ORDER IS RECORDED, not just membership. The a6 fade frames carry a
     * BITMAP rather than indices, so bit k has to mean "the k-th LED of this
     * board" - and which LED that is depends on the order the board announced
     * them in. led_known is a bitmap and cannot answer that; led_order can.
     * Measured: node 9 announces 71 LEDs and a 9-byte bitmap is exactly
     * ceil(71/8), which is the observation that made the bitmap reading
     * credible in the first place.
     *
     * ★ MOVED ABOVE THE INSERT-NODE GATE. It used to sit below it, so a board
     * outside 1/8/9 could announce its whole lamp list and this recorded none
     * of it - batman sends 0x84 to node 10 and the very first one was dropped.
     * The enumeration is the ONLY per-board fact that can contradict a parse,
     * and led_wide_publish below leans on it for exactly that, so it has to be
     * collected for every board that offers it. Recording it changes nothing
     * on its own: led_known is only ever read as a gate. */
    /* ★ AND IT IS NOT CERTAIN THESE ARE ENUMERATION ON EVERY GENERATION. The
     * swelf grammar below parses this exact frame - blen 3, one body byte -
     * as a single-lamp write (0x84 sets it to 0x00, 0x85 to 0xff), and it
     * consumes the body exactly, so one frame cannot tell the two readings
     * apart. Enumeration WINS here because it is the reading godzilla's boards
     * were verified against and the one led_known exists for; the cost if
     * batman means the other thing is one lamp's level.
     *
     * It does NOT mark the addressed roster, and that was tried and backed out
     * the same afternoon: `seen` means "the game wrote to this lamp", and a
     * boot-time inventory is a different claim. Marking it gave godzilla's
     * nodes 12 and 14 ninety-six dark cells each - boards nothing in the run
     * ever drove - which is clutter dressed up as coverage. */
    if (n == 6 && (cmd == 0x84 || cmd == 0x85)) {
        if (p[3] < 96) {
            if (!led_known[node][p[3]] && led_count[node] < 96)
                led_order[node][led_count[node]++] = p[3];
            led_known[node][p[3]] = 1;
        }
        /* ★ ON A BOARD THAT SPEAKS THE SWELF GRAMMAR THIS FRAME IS A LAMP WRITE
         * (item 165): 0x84 = one lamp to 0x00, 0x85 = one lamp to 0xff, sent
         * all game long (Stranger Things node 8: 60 and 46 of them in six
         * seconds of attract, SHOOT AGAIN blinking through 84/85 alone). Once
         * the board's own vote, or the title's, has said yes, it is read as
         * one - the enumeration above is still recorded, since it costs
         * nothing and led_order is the godzilla bitmap's only key. Before a
         * verdict, and on every other board, exactly as before. */
        if (!(led_node_verdict[node] > 0 || led_wide_settled())) return;
    }

    /* THE SWELF-GENERATION DIALECT, tried on every board and BEFORE the
     * insert-node gate below - see led_wide_publish's header for why it needs
     * no such gate. It is tried second on nodes 1/8/9, though: the godzilla
     * shapes below own those boards and keeping their order untouched is what
     * makes this change a no-op for every title that already worked.
     *
     * PAD_LED_WIDE=0 turns it off and =2 forces it past the dialect gate,
     * which is the one-flag A/B in either direction.
     *
     * ★ AND THE INSERT BOARDS GET IT TOO, ONCE THE VERDICT IS IN, FOR THE
     * COMMANDS THE GODZILLA SHAPES DO NOT OWN (PAD-129). "Tried second on
     * nodes 1/8/9" was not what the code did: the godzilla-command filter
     * below returns for anything outside 97/a2..a6/b4/b5, so on an insert
     * board this decoder never saw `cmd 86` at all - and on a Home Edition
     * `cmd 86` on node 8 IS the insert light show. Measured in real attract
     * on jurassic_park_the_pin: 329 node-8 cmd-86 frames, 329 parsed EXACTLY,
     * addressing 54 distinct lamps, which is exactly the 54 that board
     * enumerated at boot, carrying 11169 level changes - while its `cmd 70`
     * wrote 2320 times and changed nothing.
     *
     * ★ AND IT IS THE SAME LAMP STATE, CHECKED AGAINST THE RIG'S OWN ORACLE
     * RATHER THAN ASSUMED. turtles_pro's LED Tests name the lit fixture on
     * the wire (the 94/95 pair item 50 walked against the glass). Replaying
     * both of those runs and asking this grammar about the same board at the
     * same moment: the stepped lamp agrees 657 of 657 and 1522 of 1522. So
     * this family is the lamp picture seen another way, on a title of the
     * OTHER generation - which is why it is decoded rather than guessed at.
     *
     * `led_wide_settled()` and not `led_wide_dialect()`: these frames must
     * not vote on the verdict, only obey it, or widening what is decoded
     * would quietly change which titles are believed. */
    {
        static int wide = -1;
        if (wide < 0) {
            const char *e = getenv("PAD_LED_WIDE");
            wide = (e && *e == '0') ? 0 : 1;
        }
        /* item mode-leds: a board that proved the grammar for itself is read by it
         * first, whatever the title verdict (led_node_wide_publish's header) */
        if (wide && n >= 6 && led_node_wide_publish(node, cmd, p + 3, (unsigned)n - 5))
            return;
        /* ★ AND ON A TITLE THAT PROVED THE DIALECT, THE GODZILLA COMMANDS TOO
         * (PAD-311). "For the commands the godzilla shapes do not own" kept
         * 97/a2..a6/b4/b5 on an insert board with the shapes below even after
         * the title's own 200-of-200 vote had said every board speaks the
         * swelf grammar - and those shapes read a swelf body as theirs whenever
         * the lengths happen to fit. Metallica Remastered 1.04 (PAD-306, a
         * mode holding five inserts): `b5 17 a4 03` is lamps 23 and 36 to
         * 0xff (M list, A=1, one channel-B byte) and the range-fade shape
         * below read it as lamps 23..36 fading DOWN - GRAVE LANE TARGET-L and
         * LEFT OUTLANE dark in the view while lit on the wire; `a2 2d ae ff
         * 00 03 02` is lamp 45 to 0xff and 46 to 0x00 and the blen-6 pulse
         * shape read it as an overlay that never moved val[] - RIGHT RAMP
         * TARGET-LEFT dark until a later frame. Over that run every one of the
         * insert boards' 3460 frames closed exactly under the walk, 412 of
         * them godzilla commands the shapes had been given first. On a
         * title whose verdict is in, one builder made every frame, so the
         * walk is asked first about all of them and the shapes see only what
         * it refuses. A title the vote refused (godzilla_pro) or has not
         * decided is read exactly as before. */
        if (wide && n >= 6
            && (!led_insert_node(node) || led_wide_settled())
            && led_wide_publish(node, cmd, p + 3, (unsigned)n - 5))
            return;
    }

    if (!led_insert_node(node)) return;
    /* ---- THE SERVICE MENU'S OWN SHAPES (cmd 94/95 set, cmd 70 clear) ------
     *
     * Measured on turtles_pro's Diagnostics -> LED Tests -> Single LED Test,
     * driven one named fixture at a time (run 2 of item 50, 85.7 s window,
     * 126k frames): the test never speaks 97/a2/b4/b5 at all. Its whole cycle
     * is a per-LED off sweep and one set:
     *
     *   [node][05][70][idx][v16 lo][v16 hi]  x3948   every idx, value 0000
     *   [node][04][94][idx][val]             x220    the lit fixture
     *   [node][04][95][idx][val]             x212    ditto (alternates with 94)
     *
     * and the walk of (node, idx) across 17 stepped fixtures tracked the
     * glass exactly: fixture 2 START BUTTON = node 1 idx 2, TEAM UP-R =
     * node 8, and so on. godzilla's GAME mode also emits the len-7/len-8
     * forms (178 x95, 6579 x70 in the item 27 capture), all dropped until
     * now. The longer 94s (blen 7..14, godzilla) are some run/compressed
     * form this does not claim to read; the length test keeps them out.
     *
     * NO led_known GATE HERE, and that is measured too: node 1 announces 6
     * LEDs yet the test names and lights node 1 idx 7 (fixture 7). The
     * membership gate exists to keep the LOOSE pair-shape heuristics from
     * eating misparses; an exact cmd+length match has no such ambiguity, and
     * gating would go dark on exactly the fixtures the oracle lights. The
     * bound stays: val[] is 96 wide.
     *
     * 94/95 HOLD ONLY WHILE REFRESHED, and the hammering is the evidence: the
     * test re-asserts the ONE lit fixture at ~7.5 Hz (94/95 alternating,
     * ~133 ms apart, 432 frames for 17 fixtures) and never sends an OFF for
     * indices past the 70-sweep's 0x00..0x26 window - stepping 8:55 -> 8:56
     * emits only an a2 flash tail (37 b8 00 ff 00 08, an overlay by the 651-
     * frame rule) and starts hammering 56. A latch would leave a growing
     * trail of lit fixtures behind the SINGLE LED TEST; a watchdog output
     * that decays when the refresh stops goes dark by itself, which is what
     * the real glass shows and what the refresh rate is FOR. So a 94/95
     * lands in the fade ring as a flat hold - from = to = value, fall = 33
     * units (~400 ms at the reader's 12 ms/unit) - re-armed by every
     * refresh, expiring onto the base val[] (0) when the game moves on.
     * cmd 70 is the base layer's own clear (value observed 0000, 6579 of
     * 6579 on godzilla, 7755 of 7755 on turtles) and writes val[] direct. */
    if (n == 7 && (cmd == 0x94 || cmd == 0x95)) {
        if (p[3] < 96) {
            unsigned slot;
            led_map();
            if (!led_shm) return;
            slot = led_shm->fade_head % 96u;
            led_shm->fade[slot].ms    = (unsigned)pad_ms();
            led_shm->fade[slot].node  = (unsigned char)node;
            led_shm->fade[slot].start = p[3];
            led_shm->fade[slot].end   = p[3];
            led_shm->fade[slot].from  = p[4];
            led_shm->fade[slot].to    = p[4];
            led_shm->fade[slot].rise  = 0;
            led_shm->fade[slot].fall  = 33;
            led_shm->fade[slot].pad   = 0;
            led_shm->fade_head++;
            led_seen(node, p[3]);
            led_shm->decoded++;
            led_shm->gen++;
        }
        return;
    }
    if (n == 8 && cmd == 0x70) {
        if (p[3] < 96) {
            led_map();
            if (!led_shm) return;
            /* ★ NOT OVER A LAMP THE SWELF LAYER IS DRIVING (PAD-129). Both
             * write val[], and on a Home Edition both address the same lamps:
             * the show sets one to 0x00/0xff and this refresh puts its own
             * held level back about every 1.8 s. That is two decoders
             * arguing, and it is measurable - on the six-minute parked
             * capture it manufactured 1908 "changes" out of 4260 writes where
             * the wire carried none at all, which is noise in the window and
             * a false show in the announcer.
             *
             * The show wins because it is the layer that MOVES, and because
             * what this one carries looks like a per-lamp intensity trim
             * (The Pin holds nine lamps at 4/8, 5/8, 7/8, 3/8 and full) that
             * the wire gives no rule for combining. Dropping the trim is a
             * known cost and the honest one: a lamp at the wrong brightness
             * is a smaller lie than a lamp that flickers between two
             * decoders' opinions. A board the swelf layer never touches -
             * every godzilla-generation title - is unaffected. */
            if (led_wide_owns[node][p[3]]) return;
            led_val(node, p[3], led_level70(p[4], p[5]));
            led_shm->decoded++;
            led_shm->gen++;
        }
        return;
    }
    if (cmd != 0x97 && cmd != 0xa2 && cmd != 0xa3 && cmd != 0xa4 &&
        cmd != 0xa5 && cmd != 0xa6 && cmd != 0xb4 && cmd != 0xb5) {
        led_pend_offer(node, cmd, p + 3, (unsigned)n - 5);   /* PAD-1093 */
        return;
    }

    led_map();
    if (!led_shm) return;

    body = p + 3;
    blen = (unsigned)n - 5;                  /* drop checksum + reply-length */

    /* ---- RANGE FADES (cmd b4 up / b5 down) - TESTED BEFORE THE INDEXED
     * SHAPES, WHICH IS THE WHOLE FIX. A 3-byte body parses beautifully as the
     * single-write shape, so `0e b6 0f` - lamps 14..54 fading at rate 0x0f -
     * spent weeks decoded as "lamp 14 := 0x0f": one dim dot per bank sweep,
     * and a RATE byte written into a BRIGHTNESS. The census that caught it:
     * 44 of 44 b4 blen=3 and 22 of 22 b5 fit [start][0x80|end][rate] and 0 of
     * 66 carry the 0x0f gap byte a genuine single write has (97: 71 of 80).
     *
     *   [start][0x80|end][rate]           blen 3
     *   [start][mid][0x80|end][rate]      blen 4 (refs strictly ascend; the
     *                                     mid point is not yet rendered)
     *
     * b4 fades the range UP to full, b5 DOWN to off - direction from what
     * follows on the wire (the next write into a b4'd range asserts HIGH) and
     * from the rate alphabet matching a2's. Unlike an a2 pulse this MOVES THE
     * BASE: val[] takes the target, and the ring entry's envelope expires
     * onto it, so the window ramps and lands with no code of its own. */
    if ((cmd == 0xb4 || cmd == 0xb5) && (blen == 3 || blen == 4)) {
        unsigned s0 = body[0], e7 = body[blen - 2], rate = body[blen - 1];
        unsigned mid_ok = blen == 3 ||
            (body[1] < 96 && led_known[node][body[1]] && body[1] >= body[0]);
        if ((e7 & 0x80) && s0 < 96 && led_known[node][s0]
            && (e7 & 0x7f) < 96 && led_known[node][e7 & 0x7f]
            && s0 <= (e7 & 0x7f) && mid_ok) {
            unsigned e0 = e7 & 0x7f, k;
            unsigned char frm = led_shm->val[node][s0];
            unsigned char to = (cmd == 0xb4) ? 0xff : 0x00;
            unsigned slot = led_shm->fade_head % 96u;
            for (k = s0; k <= e0; k++)
                if (led_known[node][k])
                    led_val(node, k, (unsigned char)to);
            led_shm->decoded += (e0 - s0 + 1);
            led_shm->gen++;
            led_shm->fade[slot].ms    = (unsigned)pad_ms();
            led_shm->fade[slot].node  = (unsigned char)node;
            led_shm->fade[slot].start = (unsigned char)s0;
            led_shm->fade[slot].end   = (unsigned char)e0;
            led_shm->fade[slot].from  = frm;
            led_shm->fade[slot].to    = to;
            led_shm->fade[slot].rise  = (unsigned char)(cmd == 0xb4 ? rate : 0);
            led_shm->fade[slot].fall  = (unsigned char)(cmd == 0xb4 ? 0 : rate);
            led_shm->fade[slot].pad   = 0;
            led_shm->fade_head++;
            return;
        }
    }

    for (s = 0; s < 3; s++) {
        unsigned extra = (unsigned)shape[s].extra, gap = (unsigned)shape[s].gap;
        unsigned cnt;
        if (blen < extra + 2 || ((blen - extra) & 1)) continue;
        cnt = (blen - extra) / 2;
        if (!cnt) continue;
        /* A single-lamp 2N+1 frame must actually CARRY its 0x0f gap byte.
         * With one index the structural test is nearly no test at all, and
         * this shape was eating the a4/a5 pair frames ([lamp][lamp][rate] -
         * `36 37 bb` became "lamp 0x36 := 0xbb", a rate as a brightness).
         * 71 of 80 genuine single writes have the 0x0f; the census says the
         * pair/range families never do. The 9 nonconforming frames now land
         * in the skip log, which is where an undecoded shape belongs. */
        if (cnt == 1 && extra == 1 && body[1] != 0x0f) continue;
        for (i = 0; i < cnt; i++)
            if (body[i] >= 96 || !led_known[node][body[i]]) break;
        if (i != cnt) continue;              /* not all valid indices */
        for (i = 0; i < cnt; i++)
            led_val(node, body[i], body[cnt + gap + i]);
        led_shm->decoded += cnt;
        led_shm->gen++;
        /* The lamps the WORKING path addresses, under the same env var. The
         * bitmap reading of the a6 frames has to be checked against something,
         * and "do the two paths drive the same lamps" is a check that does not
         * need the operator menu: a mapping that is off by an offset would
         * light a set of lamps the indexed path never touches. */
        if (led_dec_log()) {
            char l[256];
            int q = 0;
            /* The WHOLE body, and rlen, for the ones that decode: the 2-byte
             * frames have to be read against the 3-byte form of the same
             * command, and only the 3-byte form decodes. Logging just the
             * index list answered a question nobody had. */
            q += snprintf(l + q, sizeof l - q,
                          "[leddec] node=%u cmd=%02x rlen=%u blen=%u body=",
                          node, cmd, p[n - 1], blen);
            for (i = 0; i < blen && q < (int)sizeof l - 6; i++)
                q += snprintf(l + q, sizeof l - q, "%02x", body[i]);
            snprintf(l + q, sizeof l - q, "\n");
            logmsg(l);
        }
        return;
    }
    /* ---- THE BITMAP SHAPE (cmd a6): the other half of the light show ------
     *
     * The indexed shapes above carry (index, value) pairs. This one carries a
     * BITMAP over the board's own LED list and then one level per set bit:
     *
     *   [3 payload bytes] [mask bytes] [one level per set bit]
     *   bit k (LSB first within each byte) = the k-th LED THIS BOARD
     *   ANNOUNCED at boot, not raw index k
     *   levels are 0x00, 0x7f or 0xff
     *
     * Everything about that sentence was measured on 396 dropped frames from
     * attract mode, and it is worth writing down HOW, because "a decode that
     * looks plausible" is the failure mode this file has already had once:
     *
     *  - THE SPLIT. 44 of 45 frames have exactly one split whose level region
     *    is drawn purely from {00,7f,ff}; a wrong split spills mask bytes into
     *    it. Scanning the mask length upward and taking the first length that
     *    satisfies blen = 3 + mlen + popcount() lands on that same split, so
     *    the parse below needs no heuristic.
     *  - THE MAPPING, versus the obvious alternative. Node 9 announced 71 LEDs
     *    at indices 0,1,8,9..87 - it has NO lamp at index 2..7. Read as raw
     *    indices, these frames address hardware that is not on the board 21%
     *    of the time (160 of 769 bits). Read as positions in the announced
     *    list: 2 of 769, and both are one bit past the end of a truncated
     *    mask. A 9-byte mask is also exactly ceil(71/8), and 9 is the longest
     *    mask ever seen.
     *  - AGAINST A CONTROL, because the first test I ran had no power and a
     *    shuffled control scored the same as the hypothesis. Shuffling the
     *    announced list keeps every lamp valid and destroys the structure:
     *    complete RGB triples addressed in one frame go from 23 (this
     *    mapping) to 1 (shuffled) to 4 (raw).
     *
     * WHAT IS STILL NOT PROVEN: that the k-th announced LED is the lamp the
     * TABLE calls index k - i.e. this is verified against the board, not
     * against the physical playfield. The oracle for that is the game's own
     * Diagnostics -> LED Tests, one fixture at a time by name. Until someone
     * runs it, a systematic permutation within the board would be invisible
     * here. It renders a coherent light show either way, which is exactly why
     * that caveat needs to stay in writing. */
    if (cmd == 0xa6 && blen >= 4) {
        unsigned mlen;
        for (mlen = 1; 3 + mlen <= blen; mlen++) {
            unsigned bits = 0, j, k, ok = 1, wrote = 0;
            for (j = 0; j < mlen; j++)
                for (k = 0; k < 8; k++)
                    bits += (body[3 + j] >> k) & 1;
            if (3 + mlen + bits != blen) continue;
            /* Every bit must land on a lamp the board announced. A frame that
             * fails this is left to the skip counter rather than guessed at -
             * writing val[] for a lamp that does not exist is how a decode
             * starts lighting the wrong inserts convincingly. */
            for (j = 0; j < mlen && ok; j++)
                for (k = 0; k < 8; k++)
                    if ((body[3 + j] >> k) & 1)
                        if (j * 8 + k >= led_count[node]) { ok = 0; break; }
            if (!ok) break;
            for (j = 0; j < mlen; j++)
                for (k = 0; k < 8; k++)
                    if ((body[3 + j] >> k) & 1) {
                        unsigned e = led_order[node][j * 8 + k];
                        led_val(node, e, body[3 + mlen + wrote++]);
                    }
            led_shm->decoded += wrote;
            led_shm->gen++;
            return;
        }
    }

    /* ---- FRAMES THAT ARE NOT LAMP DATA AT ALL -----------------------------
     *
     * A 2-byte body whose first byte is a lamp this board announced and whose
     * second byte is 0x80 | another announced lamp is a RANGE - two lamp
     * REFERENCES and no level anywhere in it. Measured over 318 of them:
     *
     *   body[0] is an announced lamp                318/318 = 100%
     *   body[1] & 0x7f is an announced lamp         318/318 = 100%
     *   body[1] has bit 7 set                       318/318 = 100%
     *   body[1] & 0x7f == body[0] + 1               285/318 =  90%
     *                       (the rest are wider spans: 23->47, 30->38)
     *
     * ★ DO NOT "FIX" THIS BY ADDING A {0,0} SHAPE TO THE TABLE ABOVE. That is
     * the obvious one-line change - a 2-byte body reads beautifully as
     * (index, value) - and it is WRONG: it would write a LAMP NUMBER into a
     * brightness. The thing that gives it away is that the second byte never
     * once dips below 0x85 in 399 samples, because it is not a level, it is
     * 0x80 | a lamp number. My own first test asked whether the RAW byte was
     * an announced index, got 0 of 399, and concluded it was a value - a
     * rigged question, since bit 7 is set in every single sample.
     *
     * They are NOT counted as skipped, because `skipped` is what the
     * playfield window shows as "N frames NOT decoded" and these are not
     * frames we are failing to read - they are frames with no lamp data in
     * them. They were 88% of everything still being dropped, so counting them
     * turned that indicator into a permanent false alarm. They still appear
     * in PAD_LED_SKIP_LOG.
     *
     * `cmd a2` with a 6-byte body opens with the SAME range prefix (45 of 45:
     * body[0] an announced lamp, body[1] = 0x80 | an announced lamp) followed
     * by four payload bytes. */

    /* ---- THE FADE LAYER (cmd a2, blen 6): the animation half of the show --
     *
     *     [start][0x80|end][FROM][TO][RISE][FALL]
     *
     * A ONE-SHOT PULSE ENVELOPE over the lamp range: go FROM -> TO using the
     * rate slot for the direction of travel, then return to FROM using the
     * other slot, 0 = instantly. Established 2026-08-07 over 93 captured
     * frames (every c:/tmp capture at once):
     *
     *  - 93/93 fit the envelope once "0 = instant" is read into the slots;
     *    86 fit the naive one-directional split and the 7 exceptions are all
     *    one frame, `00 ff 00 02` - instant-on then slow decay, a flash tail.
     *  - the SAME command repeats on the SAME range (x8 for `00 ff 0a 00` on
     *    47..50) - a re-triggered blink, not a state machine. Successive
     *    fades on one range do NOT chain end-to-start (0 of 23), which is
     *    what killed the "it moves the base level" reading.
     *  - the mid-level payloads land on the fixtures that FLICKER on the
     *    real machine: node 9's 72..86 -R BUILDING FIRE lamps get 11->0f
     *    fall 6d (ember) and 0f->ee rise 92 (flare); the -G bank 73..87
     *    fades out. The semantics named themselves.
     *
     * The pulses are an OVERLAY: later base writes into a pulsed range agree
     * with TO only 57 of 651 times, so val[] is deliberately NOT touched -
     * the base layer owns it and a pulse ends where the base says. What is
     * NOT established: the rate unit (the reader scales it; the oracle is
     * Diagnostics -> LED Tests) and together-vs-sweep across a wide range.
     * The longer a2/b4/b5 bodies remain undecoded and still count skipped. */
    /* ---- FORM A (long a2): a multi-lamp fade PROGRAM STEP ---------------
     *
     *     [lamp refs..., last | 0x80] [FROM x N] [TO x N]     blen == 3N
     *
     * The lamp list ends at the first bit7-flagged byte. Established from
     * 16 unique long bodies across every capture, and the structure signs
     * itself: wherever the list carries three CONSECUTIVE lamps, the TO
     * region carries an identical value TRIPLE (a2a2a2, 757575, c7c7c7...)
     * - an RGB fixture's three channels fading to one colour. No rate byte
     * anywhere in the frame, so the reader's nominal rate applies (0x0a,
     * the wire's own most common). These MOVE THE BASE like b4/b5: val[]
     * takes TO and the envelope expires onto it. The header-prefixed long
     * forms (8x 1a/2a Fx ...) remain undecoded and still count skipped.
     *
     * Tried HERE - after the indexed shapes - because every one of these
     * frames landed in the skip log until today: the shapes loop is proven
     * by that data never to claim them, and this order cannot steal a
     * genuine indexed frame the loop would have taken first. */
    if (cmd == 0xa2 && blen > 6 && (blen % 3) == 0) {
        unsigned nref = 0, k, okA = 0;
        for (k = 0; k < blen; k++) {
            unsigned v = body[k] & 0x7f;
            if (v >= 96 || !led_known[node][v]) break;
            nref++;
            if (body[k] & 0x80) { okA = 1; break; }
        }
        if (okA && blen == 3 * nref && nref >= 3) {
            const unsigned char *frm = body + nref, *to = body + 2 * nref;
            for (k = 0; k < nref; k++) {
                unsigned lamp = body[k] & 0x7f;
                unsigned slot = led_shm->fade_head % 96u;
                led_val(node, lamp, to[k]);
                led_shm->fade[slot].ms    = (unsigned)pad_ms();
                led_shm->fade[slot].node  = (unsigned char)node;
                led_shm->fade[slot].start = (unsigned char)lamp;
                led_shm->fade[slot].end   = (unsigned char)lamp;
                led_shm->fade[slot].from  = frm[k];
                led_shm->fade[slot].to    = to[k];
                led_shm->fade[slot].rise  = to[k] >= frm[k] ? 0x0a : 0;
                led_shm->fade[slot].fall  = to[k] >= frm[k] ? 0 : 0x0a;
                led_shm->fade[slot].pad   = 0;
                led_shm->fade_head++;
            }
            led_shm->decoded += nref;
            led_shm->gen++;
            return;
        }
    }

    if (blen == 6
        && body[0] < 96 && led_known[node][body[0]]
        && (body[1] & 0x80)
        && (body[1] & 0x7f) < 96 && led_known[node][body[1] & 0x7f]
        && body[0] <= (body[1] & 0x7f)) {
        unsigned slot = led_shm->fade_head % 96u;
        led_shm->fade[slot].ms    = (unsigned)pad_ms();
        led_shm->fade[slot].node  = (unsigned char)node;
        led_shm->fade[slot].start = body[0];
        led_shm->fade[slot].end   = body[1] & 0x7f;
        led_shm->fade[slot].from  = body[2];
        led_shm->fade[slot].to    = body[3];
        led_shm->fade[slot].rise  = body[4];
        led_shm->fade[slot].fall  = body[5];
        led_shm->fade[slot].pad   = 0;
        led_shm->fade_head++;     /* AFTER the entry, single writer */
        return;
    }
    /* LAST, on the insert boards only: the swelf dialect. Everything above is
     * godzilla's and gets first refusal, so a title that already decoded keeps
     * decoding exactly as it did - this only ever sees frames that were about
     * to be counted as skipped anyway. batman's nodes 1, 8 and 9 speak the
     * same bit-packed family as its nodes 10 and 13, and without this they
     * would be the one part of its playfield still dark. */
    {
        static int wide = -1;
        if (wide < 0) {
            const char *e = getenv("PAD_LED_WIDE");
            wide = (e && *e == '0') ? 0 : 1;
        }
        if (wide && led_wide_publish(node, cmd, body, blen))
            return;
    }

    {
        int is_range = blen == 2
            && body[0] < 96 && led_known[node][body[0]]
            && (body[1] & 0x80)
            && (body[1] & 0x7f) < 96 && led_known[node][body[1] & 0x7f];
        if (!is_range)
            led_shm->skipped++;
    }

    /* ---- PAD_LED_SKIP_LOG=N: SHOW THE FRAMES WE THROW AWAY ----------------
     *
     * The counter above has existed since version 1 and says HOW MANY. It has
     * never said WHAT, so the frames that carry the missing half of the light
     * show have never been looked at. Measured in attract mode 2026-08-05:
     * decoded +229 against skipped +225 over 60 s, and 3-8x more skipped than
     * decoded during the stretches a human calls frozen. That is the material
     * item 1b needs, and it was being dropped on the floor unseen.
     *
     * BUDGETED, and that is not a detail. PAD_NB_LOG is the obvious instrument
     * and it is the wrong one: it quadruples the boot and buries the frames
     * that matter under a hundred thousand that do not (see the coil probe
     * below, which learned this the same way). This prints only frames that
     * ALREADY failed to decode, and stops after N of them - default 200, which
     * is a few seconds of attract and costs nothing measurable.
     *
     * The format is deliberately greppable and complete: node, command, body
     * length, then every body byte, because the shape is exactly what is not
     * understood yet. Nothing here interprets - interpreting is what produced
     * the wrong decode the first time. */
    {
        static int budget = -1, used;
        char line[256];
        int k = 0, j;
        if (budget < 0) {
            const char *e = getenv("PAD_LED_SKIP_LOG");
            budget = e ? atoi(e) : 0;
            if (e && !*e) budget = 200;      /* set-but-empty means "on" */
        }
        if (budget > 0 && used < budget) {
            used++;
            /* THE BOARD'S OWN ENUMERATION, once per node, before the frames.
             * The a6 frames appear to carry a BITMAP over this board's LEDs
             * rather than raw indices - the longest mask seen on node 9 is 9
             * bytes = 72 slots, which is ceil(69/8) for the 69 LEDs led_io.txt
             * lists. That is a hypothesis about which the TABLE cannot be the
             * judge: the table is what a human wrote down, and led_known is
             * what the BOARD said on the wire at boot. Print the wire's answer
             * so the mapping is tested against the machine. */
            {
                static unsigned char dumped[64];
                if (node < 16 && !dumped[node]) {
                    char e[512];
                    int q = 0, x;
                    dumped[node] = 1;
                    /* IN ARRIVAL ORDER. Printing the bitmap instead would sort
                     * it by index and quietly answer a different question. */
                    q += snprintf(e + q, sizeof e - q, "[ledenum] node=%u order=", node);
                    for (x = 0; x < led_count[node]; x++)
                        if (q < (int)sizeof e - 8)
                            q += snprintf(e + q, sizeof e - q, "%d,", led_order[node][x]);
                    snprintf(e + q, sizeof e - q, " count=%d\n", led_count[node]);
                    logmsg(e);
                }
            }
            /* plen/sum/rlen come from the FRAME, not the payload:
             *   [0x80|node] [payload_len+1] [payload...] [checksum] [reply_len]
             * rlen is the one that matters. A frame the master expects an
             * answer to is a READ, and decoding a read as a lamp write would
             * light lamps nobody drove - which is precisely the failure this
             * file keeps having to avoid. The 2-byte a4/a5 frames look like
             * (index, value) and 360 of 399 of them carry the same second
             * byte to the same lamp, which is what a poll looks like and not
             * what a light show looks like. rlen settles it. */
            k += snprintf(line + k, sizeof line - k,
                          "[ledskip] node=%u cmd=%02x plen=%u rlen=%u sum=%02x "
                          "blen=%u body=", node, cmd, p[1], p[n - 1], p[n - 2],
                          blen);
            for (j = 0; j < (int)blen && k < (int)sizeof line - 4; j++)
                k += snprintf(line + k, sizeof line - k, "%02x", body[j]);
            /* Which indices the board actually enumerated, so a reader can see
             * at a glance whether the lead bytes are indices at all - the
             * validity test above is the thing that rejected this frame. */
            k += snprintf(line + k, sizeof line - k, " known=");
            for (j = 0; j < (int)blen && j < 8 && k < (int)sizeof line - 4; j++)
                k += snprintf(line + k, sizeof line - k, "%d",
                              body[j] < 96 && led_known[node][body[j]] ? 1 : 0);
            snprintf(line + k, sizeof line - k, " (%d/%d)\n", used, budget);
            logmsg(line);
            if (used == budget)
                logmsg("[ledskip] budget spent (raise PAD_LED_SKIP_LOG)\n");
        }
    }
}

/* ---- THE COIL PROBE (PAD_COIL_PROBE=1) ---------------------------------
 *
 * WHY NOT JUST RAISE PAD_NB_LOG. That is the obvious instrument and it is the
 * wrong one twice over. It quadruples the boot, so a deliberate coil experiment
 * - start a game, hit a slingshot, watch the wire - cannot reach a playable
 * state inside a sane run; and it buries the ten frames that matter under a
 * hundred thousand that do not. Worse, it is self-defeating here: at 1.5M lines
 * the boot was still running after four minutes and the run had to be thrown
 * away.
 *
 * WHAT THIS LOGS INSTEAD. Nodes 8 and 9 are the coil boards - the device table
 * puts all ten playfield coils there, and the boot enumeration agrees to the
 * index: nine `40 <idx>` records on node 8 for indices 0..8, exactly one on
 * node 9 for index 6, against ten coils in the table with those same
 * (group, index) pairs. This prints a frame from those two boards ONLY WHEN ITS
 * PAYLOAD DIFFERS from the last frame carrying the same command byte. A status
 * frame that repeats itself 188 times costs one line; the frame that changes
 * the moment a solenoid fires costs one line too, and lands in a log with
 * almost nothing else in it.
 *
 * The switch poll (0x11) and the LED writes are skipped - they change every
 * frame by design and are already decoded. */
static int coil_probe_on(void)
{
    static int v = -1;
    if (v < 0) {
        const char *e = getenv("PAD_COIL_PROBE");
        v = (e && *e && *e != '0') ? 1 : 0;
    }
    return v;
}

static void coil_probe(const unsigned char *p, int n)
{
    static unsigned char last[2][256][64];
    static unsigned char lastlen[2][256];
    static int budget = 20000;
    unsigned node, cmd, slot, len, i;
    char line[HEXBUF + 128], h[HEXBUF];

    if (!coil_probe_on() || n < 3 || !(p[0] & 0x80)) return;
    node = (unsigned)p[0] & 0x3f;
    if (node != 8 && node != 9) return;
    cmd = p[2];
    if (cmd == 0x11) return;                                  /* switch poll  */
    if (cmd == 0x97 || (cmd >= 0xa2 && cmd <= 0xa6) ||
        cmd == 0xb4 || cmd == 0xb5) return;                   /* LED writes   */

    slot = (node == 8) ? 0u : 1u;
    len = (unsigned)n > 64 ? 64u : (unsigned)n;
    if (lastlen[slot][cmd] == (unsigned char)len) {
        for (i = 0; i < len; i++)
            if (last[slot][cmd][i] != p[i]) break;
        if (i == len) return;                                 /* unchanged    */
    }
    for (i = 0; i < len; i++) last[slot][cmd][i] = p[i];
    lastlen[slot][cmd] = (unsigned char)len;
    if (budget-- <= 0) return;
    hex64(h, p, n);
    snprintf(line, sizeof line, "[coil] node %u cmd %02x %s\n", node, cmd, h);
    logmsg(line);
}

/* ---- WHAT A COIL IS DRIVEN TO, AND FOR HOW LONG (PAD-381) ---------------
 *
 * coil_publish() counts a coil being ADDRESSED. This reads what the command
 * asked for, because "is the magnet still on?" is a question about TIME, and
 * nothing may hold a coil from a mode until the rig can answer it.
 *
 * NAMED FROM THE BUILDER (godzilla Pro 1.16, armxref.py), not from a capture -
 * the old reading of byte 7 as "undecoded, maybe on/off" came from captures:
 *
 *   ControlCoil::v[56] (0x4fe3c) fires through 0x402ff4 -> 0x4029cc(coil,
 *   pulse power, pulse ms, hold power, hold ms, x ms); its own v[29]..v[32]
 *   supply the first four and x is 0. 0x4029cc stores them on the coil's
 *   record (+41 +42 +44 +46 +48), the coil service (0x403f88) copies the
 *   record into a 9-byte request, and 0x5a995c serialises it:
 *
 *     8n 0b 40 <coil> <pulse pwr> <pulse t lo> <hi> <hold pwr> <hold t lo> <hi>
 *        <x lo> <hi> <cksum> 00
 *
 *   every time in BOARD TICKS, ms * tps / 1000, where tps is the u16 the board
 *   claimed at [8..9] of its 0xfe identity reply (0x5a9164 reads it back; this
 *   rig answers NB_HWID_DEFAULT or PAD_NB_HWID). x goes out as pulse power *
 *   256 / x ticks, a per-tick power step whose use is not established.
 *
 *   So BYTE 7 IS THE HOLD POWER: 0xff on the slingshots and pop bumper (both
 *   phases full), 0 on the plunger and scoop (no hold), 0x32 on the magnet.
 *   The old captures read every time as 0 because the rig then claimed a tick
 *   rate of 1, and ms * 1 / 1000 is 0 for anything under a second.
 *
 *   The game counts the coil busy for pulse + hold and no longer (0x403fa0), so
 *   a hold is BOUNDED by the command: holding longer means sending again.
 *   ControlCoil::v[57], a hold with no pulse, sends at least 5500 ms (0x4ff70).
 *
 *   OFF IS NOT THIS FRAME. 0x4029cc flags an all-zero request (ControlCoil::
 *   v[58]) and the service sends cmd 4d instead (0x5a5be8):
 *     8n 03 4d <coil> <cksum> 00
 *   The SHORT 40, `8n 03 40 <coil> <cksum> 00` (0x5a5b90), fires a coil by its
 *   cmd 41 rule; that rule's times are not decoded here.
 *
 * MPF's Spike platform (missionpinball/mpf, CoilFireRelease) lays the 14-byte
 * frame out the same way, [index, power1, duration1, power2, duration2] -
 * agreement, not the evidence; the evidence is the serialiser above.
 *
 * What a BOARD does once pulse + hold have run out is the GAME's reading, not a
 * measurement: nothing in this rig has ever watched a real board. */
#define COIL_DRIVE_FIRE 1
#define COIL_DRIVE_OFF  2
#define COIL_DRIVE_RULE 3

struct coil_drive {
    unsigned node, idx;
    unsigned pulse_pwr, pulse_t, hold_pwr, hold_t, x;  /* times in ticks */
};

/* COIL_DRIVE_* for a coil command, 0 for anything else. The shape AND the
 * checksum must hold (two's complement of every byte before it, header and
 * length included): a stray frame must never turn a coil on in the published
 * state. */
static int coil_drive_decode(const unsigned char *p, int n, struct coil_drive *d)
{
    unsigned s = 0;
    int i;
    if (n < 6 || !(p[0] & 0x80) || n != (int)p[1] + 3) return 0;
    for (i = 0; i < n - 1; i++) s += p[i];
    if (s & 0xff) return 0;
    d->node = (unsigned)p[0] & 0x3f;
    d->idx = p[3];
    d->pulse_pwr = d->pulse_t = d->hold_pwr = d->hold_t = d->x = 0;
    if (p[2] == 0x40 && p[1] == 0x0b) {
        d->pulse_pwr = p[4];
        d->pulse_t = (unsigned)p[5] | (unsigned)p[6] << 8;
        d->hold_pwr = p[7];
        d->hold_t = (unsigned)p[8] | (unsigned)p[9] << 8;
        d->x = (unsigned)p[10] | (unsigned)p[11] << 8;
        return COIL_DRIVE_FIRE;
    }
    if (p[2] == 0x40 && p[1] == 0x03) return COIL_DRIVE_RULE;
    if (p[2] == 0x4d && p[1] == 0x03) return COIL_DRIVE_OFF;
    return 0;
}

static unsigned coil_drive_tps(void)
{
    static unsigned v;
    if (!v) v = nb_env_hex("PAD_NB_HWID", NB_HWID_DEFAULT);
    return v;
}

static unsigned coil_ticks_ms(unsigned t, unsigned tps)
{
    return tps ? t * 1000u / tps : 0;          /* t <= 0xffff: no overflow */
}

/* Publish one coil command into padled v5 and, under PAD_COIL_PROBE, say what
 * it asked for in milliseconds. An OFF that lands while the last command still
 * had time left says how much - that is a release, as against a timeout. */
static void coil_drive_note(const unsigned char *p, int n)
{
    static int budget = 20000;
    struct coil_drive d;
    unsigned tps, now, until = 0, was = 0, pms = 0, hms = 0;
    char line[192];
    int k = coil_drive_decode(p, n, &d);

    if (!k || d.node >= 16 || d.idx >= 16) return;
    tps = coil_drive_tps();
    now = (unsigned)pad_ms();
    if (k == COIL_DRIVE_FIRE) {
        pms = coil_ticks_ms(d.pulse_t, tps);
        hms = coil_ticks_ms(d.hold_t, tps);
        if (d.pulse_pwr || d.hold_pwr) {
            until = now + pms + hms;
            if (!until) until = 1;             /* 0 means off */
        }
    }
    led_map();
    if (led_shm && led_shm_len >= 8192) {
        led_shm->drive_t0 = (unsigned)pad_ms_base;
        led_shm->drive_tps = tps;
        was = led_shm->drive_until[d.node][d.idx];
        if (k == COIL_DRIVE_RULE) {
            led_shm->drive_rule_fires++;
        } else {
            led_shm->drive_until[d.node][d.idx] = until;
            led_shm->drive_pulse_t[d.node][d.idx] = (unsigned short)d.pulse_t;
            led_shm->drive_hold_t[d.node][d.idx] = (unsigned short)d.hold_t;
            led_shm->drive_pulse_pwr[d.node][d.idx] = (unsigned char)d.pulse_pwr;
            led_shm->drive_hold_pwr[d.node][d.idx] = (unsigned char)d.hold_pwr;
            if (k == COIL_DRIVE_FIRE) led_shm->drive_fires++;
            else led_shm->drive_offs++;
        }
    }
    if (!coil_probe_on() || budget-- <= 0) return;
    if (k == COIL_DRIVE_FIRE)
        snprintf(line, sizeof line, "[coildrive] %u ms node %u coil %u: pulse "
                 "%u/255 for %u ms, hold %u/255 for %u ms (%u+%u ticks at %u/s)"
                 "%s\n", now, d.node, d.idx, d.pulse_pwr, pms, d.hold_pwr, hms,
                 d.pulse_t, d.hold_t, tps, until ? "" : " - OFF");
    else if (k == COIL_DRIVE_OFF)
        snprintf(line, sizeof line, "[coildrive] %u ms node %u coil %u: OFF "
                 "(cmd 4d), %u ms of its last command left\n", now, d.node,
                 d.idx, was > now ? was - now : 0u);
    else
        snprintf(line, sizeof line, "[coildrive] %u ms node %u coil %u: fired "
                 "by its rule (short cmd 40)\n", now, d.node, d.idx);
    logmsg(line);
}

/* ---- PAD-775: A COIL'S RULE, PUBLISHED (padled v7) ----
 *
 * cmd 41 hands a board the rule a coil fires by - byte 4 its power, byte 26
 * the INPUT whose closing fires it (0x40 | input; coil_motor_note() reads
 * byte 30, the input that STOPS a motor, from the same frame). Flippers,
 * slingshots and pop bumpers are fired by the BOARD from their own switch
 * under such a rule, and the game sends nothing per flip - so a reader that
 * plays a board for a playfield the rig does not draw (vpx/padcontroller.py)
 * learns here that the coil is live and which switch drives it. A cleared
 * rule carries power 0. Same frame check as coil_drive_decode(): shape and
 * checksum, so a stray frame never arms a coil. */
static void coil_rule_note(const unsigned char *p, int n)
{
    unsigned s = 0, node, idx;
    int i;
    /* PAD-1406: some titles clear a rule with the SHORT form `41 <coil>` (D&D
     * LE/Pro 1.10, Metallica 1.04: `88 03 41 05 2f 00` as their flippers go
     * off), where X-Men sends the whole rule with power 0. Same frame check;
     * the rule is cleared. */
    if (n == 6 && (p[0] & 0x80) && p[1] == 3 && p[2] == 0x41) {
        for (i = 0; i < n - 1; i++) s += p[i];
        if (s & 0xff) return;
        node = (unsigned)p[0] & 0x3f;
        idx = p[3];
        if (node >= 16 || idx >= 16) return;
        led_map();
        if (!led_shm || led_shm_len < 16384) return;
        led_shm->rule_pwr[node][idx] = 0;
        led_shm->rule_in[node][idx] = 0;
        led_shm->rule_sets++;
        return;
    }
    if (n < 31 || !(p[0] & 0x80) || p[2] != 0x41 || n != (int)p[1] + 3) return;
    for (i = 0; i < n - 1; i++) s += p[i];
    if (s & 0xff) return;
    node = (unsigned)p[0] & 0x3f;
    idx = p[3];
    if (node >= 16 || idx >= 16) return;
    led_map();
    if (!led_shm || led_shm_len < 16384) return;
    led_shm->rule_pwr[node][idx] = p[4];
    led_shm->rule_in[node][idx] = p[26];
    led_shm->rule_sets++;
}

static void nb_log(const char *dir, const unsigned char *p, int n, unsigned long want)
{
    char line[HEXBUF + 128], h[HEXBUF];
    static int inited;
    if (!inited) { inited = 1; nb_log_budget = nb_budget_init(); }
    if (nb_log_budget-- <= 0) return;
    hex64(h, p, n);
    if (want)
        snprintf(line, sizeof line, "[nb] %s want=%lu  last-tx=%s\n", dir, want, h);
    else
        snprintf(line, sizeof line, "[nb] %s len=%d %s\n", dir, n, h);
    logmsg(line);
}

/* ---- PAD-1768: A NODE BOARD'S OWN FLASH, AND THE CONFIG BLOCK IN IT ------
 *
 * King Kong keeps the Kong mech's calibration ON THE KONG SPI BOARD (node 10,
 * and node 13 for the topper Kong), not in the game's NVRAM: a 64-byte config
 * block in the board's runtime flash. The machine only ever kept it there, so
 * a rig whose boards forget it showed all six Kong limits as NOT SET after
 * every restart while the limit adjustments themselves survived in NVRAM.
 * Reverse-engineered on king_kong_le 1.01:
 *
 *   READ   f2 <off>       off = 0, 8 .. 56, eight bytes each (0x698b64).
 *                         Only a board whose identity is class 5 (LPC1313)
 *                         with firmware past 1.21 is asked (0x312a58), which
 *                         is why nbdir.py gives the Kong SPI boards class 5.
 *   WRITE  a REFLASH of the runtime with the block patched in (0x699194,
 *          "got config block, patched file"): the 64 bytes and a check word
 *          (0xffdf minus the sum of the 32 halfwords, 0x69d74c) land
 *          right after a 16-byte marker in the image (flash 0x6e90 in the
 *          pinnode LPC1313 1.42 runtime). The game reads the current block
 *          and writes it back as is unless it has a new one: seeded with a
 *          test pattern, the topper board got that pattern back, byte for
 *          byte, in the reflash the game makes ~30 s after every boot.
 *
 * The bootloader conversation that write is made of, as the game sends it:
 *   f1            enter boot mode (no reply)
 *   f8            status + bootloader version: [0] status, [1..3] version
 *                 big-endian; the game wants version > 31 (0x69948c)
 *   f6 a b        erase sectors a..b (4 KB each), [0] status
 *   f4 i <128>    load chunk i (0..7) of the 1 KB RAM buffer (no reply)
 *   f5 pg n       16-bit byte sum of n*256 bytes: the RAM buffer when pg is
 *                 0, else flash from pg*256 - compared with the game's own
 *                 sum of the block (0x69d69c) before and after the write
 *   f7 pg n       write the buffer to flash at pg*256, [0] status
 * Every reply here used to be zeros, so the sum never matched and the game
 * gave up after the first block (node 13 did exactly that at every boot).
 *
 * The block is kept in /data/nodecfg-<title>-<node>.bin, beside the per-title
 * EEPROM, so it survives a restart the way the board's flash does. Only plain
 * images are modelled; a frame to node|0x40 (an encrypted transfer) is left
 * alone. PAD_NB_BOOT=0 restores the old all-zero replies. */
#define NBB_SLOTS  2
#define NBB_FLASH  0x8000u
static struct {                 /* a board in the middle of an update */
    unsigned char used, nid;
    unsigned long when;
    unsigned char ram[1024];
    unsigned char flash[NBB_FLASH];
} nbb[NBB_SLOTS];
static struct {                 /* each node's config block            */
    unsigned char loaded, have;
    unsigned char cfg[66];
} nbc[64];

static int nbb_on(void)
{
    static int v = -1;
    if (v < 0) {
        const char *e = getenv("PAD_NB_BOOT");
        v = (e && e[0] == '0') ? 0 : 1;
    }
    return v;
}

/* The flash slot of a board being updated. Only a board's own f1 opens one
 * (the oldest is reused), so the config reads every other board gets, and
 * the broadcast f1 to node 0, never use one up. */
static int nbb_slot(unsigned nid, int make)
{
    int i, old = 0;
    for (i = 0; i < NBB_SLOTS; i++)
        if (nbb[i].used && nbb[i].nid == nid) break;
    if (i < NBB_SLOTS && !make) return i;
    if (!make) return -1;
    if (i == NBB_SLOTS) {
        for (i = 0; i < NBB_SLOTS; i++) {
            if (!nbb[i].used) break;
            if (nbb[i].when < nbb[old].when) old = i;
        }
        if (i == NBB_SLOTS) i = old;
    }
    {
        unsigned k;
        nbb[i].used = 1;
        nbb[i].nid = (unsigned char)nid;
        nbb[i].when = pad_ms();
        for (k = 0; k < NBB_FLASH; k++) nbb[i].flash[k] = 0xff;
    }
    return i;
}

static const char *nbb_path(unsigned nid)
{
    static char p[200];
    const char *g = getenv("PAD_GAME"), *c;
    for (c = g; c && *c; c++)
        if (*c == '/') { g = 0; break; }
    snprintf(p, sizeof p, "/data/nodecfg-%s-%u.bin",
             (g && *g) ? g : "game", nid);
    return p;
}

/* The block's check word, as 0x69d74c computes it over the 64 bytes. */
static unsigned nbb_check(const unsigned char *b)
{
    unsigned s = 0xffdfu, k;
    for (k = 0; k < 64; k += 2)
        s = (s - (b[k] | ((unsigned)b[k + 1] << 8))) & 0xffffu;
    return s;
}

static int nbb_is_block(const unsigned char *b)
{
    return nbb_check(b) == (b[64] | ((unsigned)b[65] << 8));
}

/* PAD-1776: A KONG BOARD LEAVES THE FACTORY CALIBRATED.
 *
 * A real King Kong's Kong SPI boards are calibrated at the factory, so the
 * service menu's Factory Calibration screens read "Calibrated ...". The rig's
 * boards start blank, and nothing on the rig can ever fill them: the game's
 * own menu Write is thrown away before it reaches the board (PAD-1771, see
 * nbb_take_cfg). So every boot read NOT SET. A board with no valid
 * calibration now starts with the one a factory board would have, built from
 * the game's own default limits.
 *
 * The calibration is the first 12 bytes of the 64-byte block, as the game
 * checks it (0xa84ec on king_kong_le 1.01) and builds it (0x6da40, topper):
 *   [0]     mech id: 1 the playfield Kong (node 10), 2 the topper (node 13)
 *   [1..3]  'S' 'K' 'K'
 *   [4..9]  six limit bytes, in the order of the adjustments below
 *   [10,11] check, little-endian: the byte sum of [4..9] XOR 0x93d3
 * The rest of the block is zero. The limits are the adjustments' defaults
 * in the game's table (0x8212a4 on LE 1.01, 0x8112e4 on Pro 1.01; the same
 * values on both):
 *   node 10: 422 body CW 124, 423 body CCW 225, 418 R arm lower 155,
 *            419 R arm upper 181, 420 L arm lower 180, 421 L arm upper 111
 *   node 13: 432 body center 96, 426 R arm lower 75, 427 R arm upper 134,
 *            428 L arm lower 95, 429 L arm upper 58, then a zero byte
 * A saved block that holds a valid calibration always wins; a blank one (the
 * all-zero block the game writes back from a blank board) does not count.
 * PAD_NB_FACTORY=0 starts the boards blank again. */
static const struct {
    unsigned char nid, mech, lim[6];
} nbb_factory_tab[] = {
    { 10, 1, { 124, 225, 155, 181, 180, 111 } },
    { 13, 2, {  96,  75, 134,  95,  58,   0 } },
};
#define NBB_FACTORY_N (sizeof nbb_factory_tab / sizeof nbb_factory_tab[0])

/* Does this block hold a calibration the game would take (0xa84ec)? */
static int nbb_calibrated(const unsigned char *b, unsigned mech)
{
    unsigned s = 0, k;
    for (k = 4; k < 10; k++) s += b[k];
    return b[0] == mech && b[1] == 'S' && b[2] == 'K' && b[3] == 'K' &&
           (b[10] | ((unsigned)b[11] << 8)) == ((s & 0xffffu) ^ 0x93d3u);
}

/* Fill node nid's block with the factory calibration, if it is a Kong board
 * on King Kong and holds no valid calibration yet. */
static void nbb_factory(unsigned nid)
{
    const char *g = getenv("PAD_GAME"), *e = getenv("PAD_NB_FACTORY");
    unsigned i, k, s = 0, c;
    unsigned char *b = nbc[nid].cfg;
    char m[200];
    if (e && e[0] == '0') return;
    if (!g || strncmp(g, "king_kong", 9)) return;
    for (i = 0; i < NBB_FACTORY_N; i++)
        if (nbb_factory_tab[i].nid == nid) break;
    if (i == NBB_FACTORY_N) return;
    if (nbc[nid].have && nbb_calibrated(b, nbb_factory_tab[i].mech)) return;
    for (k = 0; k < 66; k++) b[k] = 0;
    b[0] = nbb_factory_tab[i].mech;
    b[1] = 'S'; b[2] = 'K'; b[3] = 'K';
    for (k = 0; k < 6; k++) {
        b[4 + k] = nbb_factory_tab[i].lim[k];
        s += b[4 + k];
    }
    c = (s & 0xffffu) ^ 0x93d3u;
    b[10] = (unsigned char)c;
    b[11] = (unsigned char)(c >> 8);
    c = nbb_check(b);
    b[64] = (unsigned char)c;
    b[65] = (unsigned char)(c >> 8);
    nbc[nid].have = 1;
    snprintf(m, sizeof m, "[nbcfg] node %u: no calibration on the board,"
             " starting with the factory one (%u %u %u %u %u %u)\n", nid,
             b[4], b[5], b[6], b[7], b[8], b[9]);
    logmsg(m);
}

static void nbb_load_file(unsigned nid);

/* The saved block, once per node per run, then the factory calibration for a
 * Kong board left without one (nbb_factory). */
static void nbb_load(unsigned nid)
{
    if (nid >= 64 || nbc[nid].loaded) return;
    nbc[nid].loaded = 1;
    nbb_load_file(nid);
    nbb_factory(nid);
}

/* A file of the wrong size, or one whose check word does not match, is not a
 * block and is ignored. */
static void nbb_load_file(unsigned nid)
{
    int fd;
    long r;
    unsigned long got = 0;
    unsigned char b[66];
    char m[260];
    io_init();
    fd = real_open(nbb_path(nid), 0, 0);
    if (fd < 0) return;
    while (got < 66 && (r = real_read(fd, b + got, 66 - got)) > 0)
        got += (unsigned long)r;
    real_close(fd);
    if (got != 66 || !nbb_is_block(b)) {
        snprintf(m, sizeof m, "[nbcfg] node %u: %s is not a config block,"
                 " ignored\n", nid, nbb_path(nid));
        logmsg(m);
        return;
    }
    for (got = 0; got < 66; got++) nbc[nid].cfg[got] = b[got];
    nbc[nid].have = 1;
    snprintf(m, sizeof m, "[nbcfg] node %u: config block loaded from %s\n",
             nid, nbb_path(nid));
    logmsg(m);
}

/* Where the image keeps the block: right after a 16-byte marker, the same
 * one the game looks for when it patches the block in (it sits among its
 * Intel-hex loader strings, 0x7a4630 on king_kong_le 1.01). */
static const unsigned char nbb_mark[16] = {
    0x91, 0x3e, 0xc1, 0x01, 0x66, 0xcb, 0x4e, 0xa4,
    0xb1, 0x91, 0x36, 0xfd, 0xd0, 0x48, 0x9c, 0x26
};

/* After a flash write: once the block after the marker is all written,
 * take it and keep it.
 *
 * What the game flashes here is the block the board ALREADY had, not a new
 * one (PAD-1771, king_kong_le 1.01, caught live in node 10's struct). The
 * service menu's "Write Factory Calibration Data" builds the new block (mech
 * id, 'SKK', the six limits, check word) into the node, and that starts a
 * reflash. But the reflash routine (0x699194) first reads the board's block
 * back with f2 and copies it OVER the new one before patching the image
 * (0x699324). No bus command ever carries the new block. So a menu Write
 * leaves this file as it was and the limits still read NOT SET. That is the
 * game's own logic, not a fault here. */
static void nbb_take_cfg(int s, unsigned lo, unsigned hi)
{
    unsigned nid = nbb[s].nid, a, k;
    const unsigned char *b;
    char m[260];
    int fd;
    if (nid >= 64) return;
    for (a = lo >= 16 ? lo - 16 : 0; a + 16 + 66 <= NBB_FLASH && a < hi; a++) {
        for (k = 0; k < 16 && nbb[s].flash[a + k] == nbb_mark[k]; k++) ;
        if (k == 16) break;
    }
    if (a >= hi || a + 16 + 66 > NBB_FLASH) return;
    a += 16;
    if (a + 66 > hi) return;                /* the next write ends it      */
    b = nbb[s].flash + a;
    if (!nbb_is_block(b)) {
        snprintf(m, sizeof m, "[nbcfg] node %u: flash 0x%04x holds no config"
                 " block (check word does not match)\n", nid, a);
        logmsg(m);
        return;
    }
    nbb_load(nid);
    for (k = 0; k < 66 && nbc[nid].have && nbc[nid].cfg[k] == b[k]; k++) ;
    if (nbc[nid].have && k == 66) {
        snprintf(m, sizeof m, "[nbcfg] node %u: config block at flash 0x%04x"
                 " rewritten unchanged\n", nid, a);
        logmsg(m);
        return;
    }
    for (k = 0; k < 66; k++) nbc[nid].cfg[k] = b[k];
    nbc[nid].have = 1;
    io_init();
    fd = real_open(nbb_path(nid), 0x241 /* O_WRONLY|O_CREAT|O_TRUNC */, 0644);
    if (fd >= 0) {
        real_write(fd, b, 66);
        real_close(fd);
    }
    snprintf(m, sizeof m, "[nbcfg] node %u: config block written at flash"
             " 0x%04x (%02x %02x %02x %02x ...), saved to %s%s\n", nid, a,
             b[0], b[1], b[2], b[3], nbb_path(nid),
             fd >= 0 ? "" : " - SAVE FAILED");
    logmsg(m);
}

/* The write side: every frame the game sends, before nb_trace(). */
static void nbb_note(const unsigned char *p, int n)
{
    unsigned nid, ilen, k;
    int s;
    if (n < 4 || !(p[0] & 0x80) || (p[0] & 0x40) || !nbb_on()) return;
    nid = p[0] & 0x3f;
    ilen = p[1];
    if (!nid || (unsigned)n < ilen + 2) return;
    switch (p[2]) {
    case 0xf1:                              /* boot mode: the update starts */
        if (nbb_slot(nid, 0) >= 0) return;  /* the game sends it 3 times    */
        nbb_slot(nid, 1);
        {
            char m[120];
            snprintf(m, sizeof m, "[nbcfg] node %u: boot mode, its flash is"
                     " being rewritten\n", nid);
            logmsg(m);
        }
        return;
    case 0xf6:                              /* erase sectors a..b           */
        if (ilen < 4 || (s = nbb_slot(nid, 0)) < 0) return;
        for (k = (unsigned)p[3] * 4096u;
             k < ((unsigned)p[4] + 1u) * 4096u && k < NBB_FLASH; k++)
            nbb[s].flash[k] = 0xff;
        return;
    case 0xf4:                              /* one 128-byte buffer chunk    */
        if (ilen != 131 || (s = nbb_slot(nid, 0)) < 0) return;
        for (k = 0; k < 128; k++)
            nbb[s].ram[(p[3] & 7u) * 128u + k] = p[4 + k];
        return;
    case 0xf7:                              /* buffer -> flash              */
        if (ilen != 4 || (s = nbb_slot(nid, 0)) < 0) return;
        {
            unsigned at = (unsigned)p[3] * 256u, len = (unsigned)p[4] * 256u;
            if (len > 1024u) len = 1024u;
            if (at + len > NBB_FLASH) return;
            for (k = 0; k < len; k++) nbb[s].flash[at + k] = nbb[s].ram[k];
            nbb_take_cfg(s, at, at + len);
        }
        return;
    }
}

/* The read side: fill this request's reply payload `r` (plen bytes). */
static void nbb_reply(const unsigned char *q, int qlen, unsigned char *r,
                      int plen)
{
    unsigned nid, k;
    int s;
    if (qlen < 3 || !(q[0] & 0x80) || (q[0] & 0x40) || !nbb_on()) return;
    nid = q[0] & 0x3f;
    switch (q[2]) {
    case 0xf8:                              /* status 0, bootloader 1.4.0   */
        if (plen >= 4 && nbb_slot(nid, 0) >= 0) {
            r[0] = 0; r[1] = 1; r[2] = 4; r[3] = 0;
        }
        return;
    case 0xf5:                              /* byte sum, buffer or flash    */
        if (qlen < 5 || plen < 2 || (s = nbb_slot(nid, 0)) < 0) return;
        {
            unsigned pg = q[3], len = (unsigned)q[4] * 256u, sum = 0;
            const unsigned char *b;
            if (pg == 0) {
                if (len > 1024u) len = 1024u;
                b = nbb[s].ram;
            } else {
                if (pg * 256u + len > NBB_FLASH) return;
                b = nbb[s].flash + pg * 256u;
            }
            for (k = 0; k < len; k++) sum = (sum + b[k]) & 0xffffu;
            r[0] = (unsigned char)sum;
            r[1] = (unsigned char)(sum >> 8);
        }
        return;
    case 0xf2:                              /* config block, 8 bytes        */
        if (qlen < 4 || plen < 8 || q[3] > 56 || (q[3] & 7) || nid >= 64)
            return;
        if (lcd_node() && nid == lcd_node()) return;
        nbb_load(nid);
        if (!nbc[nid].have) return;
        for (k = 0; k < 8; k++) r[k] = nbc[nid].cfg[q[3] + k];
        return;
    }
}

/* PAD_NB_TRACE=1 - a TIMESTAMPED trace of every node bus frame except the three
 * that make up the steady-state poll: 0x11 (the 37.5 Hz switch scan), the bare
 * 0x00 "which node wants servicing", and 0xff (the fault read). Those three are
 * ~17000 + ~5000 per 115 s and bury everything else; what is left is everything
 * the game does on PURPOSE - fire a coil, drive a lamp, configure a board.
 *
 * The timestamp is the whole point: it is what lets a frame be tied to
 * something OUTSIDE the log - a key press, a menu step, a screenshot. Bus write
 * counts look like a clock and are not one (the rate swings 50/s..212/s).
 *
 * PAD_NB_TRACE=2 keeps 0x11 too.
 *
 * The budget SATURATES. `if (n++ < X)` is not a budget - the counter keeps
 * incrementing, wraps at INT_MAX and the tracer comes back to life; that is how
 * an earlier one wrote 7.1 GB in ten minutes. */
static void nb_trace(void)
{
    static int on = -1;
    static int budget = 400000;
    unsigned char cmd;
    char line[HEXBUF + 128], h[HEXBUF];
    if (on == -1) {
        char *p = getenv("PAD_NB_TRACE");
        on = p && p[0] >= '1' && p[0] <= '9' ? p[0] - '0' : 0;
    }
    if (on <= 0 || budget <= 0 || nb_req_len <= 0) return;
    cmd = nb_req_len > 2 && (nb_req[0] & 0x80) ? nb_req[2] : nb_req[0];
    if (on < 2 && (cmd == 0x11 || cmd == 0xff ||
                   (nb_req_len == 1 && nb_req[0] == 0x00)))
        return;
    budget--;
    hex64(h, nb_req, nb_req_len);
    snprintf(line, sizeof line, "[nbts] t=%lu node=%d cmd=%02x len=%d %s\n",
             pad_ms(), (nb_req[0] & 0x80) ? (nb_req[0] & 0x3f) : -1,
             cmd, nb_req_len, h);
    logmsg(line);
}

/* ★ PAD-249: A BOARD COUNTS THE FRAMES IT RECEIVED, and the `ff` status poll
 * reports that count as WORD A (reply bytes 0..3). Answering 0 made the game
 * re-initialise EVERY node on EVERY service visit - one board every ~101 ms,
 * the whole bus every ~0.7 s, on every title - and on james_bond_le each
 * re-init of node 9 re-homed the jetpack (event 135), which is the pair of
 * cmd 53 every ~0.7 s PAD-237 left behind.
 *
 * Read out of james_bond_le 1.06, not guessed:
 *   0x5a8068  the bus send path adds 1 to a per-node counter,
 *             [0x8b8c88 + 900 + (node & 31) * 4], for every ADDRESSED frame
 *             (byte 0 has 0x80; the `00` poll and broadcasts are not counted)
 *   0x5ae930  the `ff` poll: after its own frame is sent (and counted), word
 *             A != that counter sets bit 31 of word B, and the counter is
 *             zeroed for the next poll
 *   0x34ea48  word B & 0x8010211f -> the fault branch 0x34edb8: re-init the
 *             board (0x34c170) and raise event 135 - "this board lost frames"
 *   0x5ab278  cmd f1 to a node zeroes the counter after sending (reset stats)
 * Measured with PAD_REG_HOOK=5ae9f0: the counter read 2..167 at every poll
 * while the rig said 0, and PAD_PASS_HOOK=34c170 fired every 101 ms from the
 * fault branch. The item-52 note on the `ff` reply read the stored ZERO as
 * "the previous value is always 0"; it is the game's own count, restarted.
 *
 * So the rig counts what the game counts, per node, and ANSWERS it on every
 * board (PAD-255). PAD-249 first answered it only on a board with an ENCODER
 * MOTOR, because the whole-library sweep with the count on everywhere failed
 * batman-1.13 as "stuck on Tech Alerts": that generation sends cmd 70 ONLY
 * inside a board init, and cmd 70 was what the light-show announcer counted
 * for it. Measured under PAD-255 (batman, 150 s in, 20 s of the lamp plane):
 * with the count answered cmd 70 and the rest of the init set (14/51/60) stop
 * after bring-up, and the lamps move EXACTLY as much - 128 cells changing,
 * the same per node - because batman's show is the swelf family the wide
 * decoders read. So the lamps never leaned on the re-init; only the attract
 * signal did, and led_show_note now counts the wide family by the lamps it
 * publishes. The Home Editions leaned on it the same way: their `cmd 70`
 * "refresh every ~100 ms" (PAD-129) was this re-init of their one board.
 *
 * PAD_NB_SWA and the switch walk still set word A when asked (their sweeps
 * want the flag raised); PAD_NB_RXCOUNT=enc answers only on an encoder-motor
 * board (PAD-249's rule), PAD_NB_RXCOUNT=0 answers 0 everywhere again. */
static unsigned nb_rx_count[32];

/* 0 = say 0 everywhere, 1 = every board, 2 = only a board with an encoder
 * motor (PAD-249's gate, kept for the comparison run: PAD_NB_RXCOUNT=enc). */
static int nb_rx_count_on(void)
{
    static int v = -1;
    if (v < 0) {
        const char *e = getenv("PAD_NB_RXCOUNT");
        v = (e && e[0] == '0') ? 0 : (e && e[0] == 'e') ? 2 : 1;
    }
    return v;
}

/* Every frame the game writes, as the send path counts it. */
static void nb_rx_count_tx(void)
{
    unsigned nid;
    if (nb_req_len < 1 || !(nb_req[0] & 0x80)) return;
    nid = (unsigned)nb_req[0] & 31;
    nb_rx_count[nid]++;
    if (nb_req_len > 2 && nb_req[2] == 0xf1 && nid != 0)
        nb_rx_count[nid] = 0;            /* reset stats: both sides restart */
}

/* The count since the last `ff` poll, restarted - taken at EVERY poll, said
 * or not, so the first poll that is answered is already in step. */
static unsigned nb_rx_count_poll(unsigned nid)
{
    unsigned c;
    nid &= 31;
    c = nb_rx_count[nid];
    nb_rx_count[nid] = 0;
    return c;
}

/* Does this board report its count? Every board (see nb_rx_count); under
 * PAD_NB_RXCOUNT=enc only one with an encoder motor on it, which must not look
 * reset every visit, or event 135 re-homes the motor every ~0.7 s. */
static int nb_rx_count_says(unsigned nid)
{
    unsigned k;
    if (nb_rx_count_on() == 1) return 1;
    if (!nb_rx_count_on() || !nb_motor_on() || nid >= 64) return 0;
    for (k = 0; k < NB_MOTORS; k++)
        if (nb_motors[nid][k].cfg && nb_motors[nid][k].enc) return 1;
    return 0;
}

/* PAD_NB_FLAGWATCH=<node> (PAD-249) - log that board's flag word, board[+4],
 * every time it changes, with the frame just sent. Bit 1 clear or bit 18
 * (0x40000) set is what makes the game's node service re-initialise a board
 * and raise event 135, which re-homes every encoder motor on it (james_bond
 * 1.06: 0x34ea9c). A zero-cost compare per frame once the object is found. */
static void nb_flagwatch(void)
{
    static int node = -2;
    static unsigned last;
    static int budget = 300;
    unsigned base, flags;
    if (node == -2) {
        char *p = getenv("PAD_NB_FLAGWATCH");
        node = p && *p ? atoi(p) : -1;
    }
    if (node < 0 || node > 31 || budget <= 0) return;
    base = a_nb_objs();
    if (!base) return;
    flags = *(const unsigned *)(unsigned long)(base + (unsigned)node * NB_OBJ_SZ + 4);
    if (flags != last) {
        char line[HEXBUF + 128], h[HEXBUF];
        hex64(h, nb_req, nb_req_len);
        snprintf(line, sizeof line, "[nbflagw] t=%lu node=%d flags %08x -> "
                 "%08x after %s\n", pad_ms(), node, last, flags, h);
        logmsg(line);
        last = flags;
        budget--;
    }
}

/* ...and every reply this rig sends that board, each time it differs from
 * the last reply to the same command. */
static void nb_flagwatch_reply(const unsigned char *p, int n)
{
    static unsigned char last[256][24], seen[256];
    static int budget = 300;
    char *e = getenv("PAD_NB_FLAGWATCH");
    unsigned cmd;
    int k, i, same = 1;
    if (!e || !*e || budget <= 0 || nb_req_len < 3 || !(nb_req[0] & 0x80)) return;
    if ((int)(nb_req[0] & 0x3f) != atoi(e)) return;
    cmd = nb_req[2];
    if (cmd == 0x52 || cmd == 0x11) return;       /* the motor logs its own */
    k = n < 24 ? n : 24;
    for (i = 0; i < k; i++)         /* no memcmp: string.h is not included */
        if (last[cmd][i] != p[i]) { same = 0; last[cmd][i] = p[i]; }
    if (!seen[cmd]) { seen[cmd] = 1; same = 0; }      /* the first one, too */
    if (same) return;
    {
        char line[2 * HEXBUF + 64], h[HEXBUF], q[HEXBUF];
        hex64(h, p, n);
        hex64(q, nb_req, nb_req_len);
        snprintf(line, sizeof line, "[nbflagw] t=%lu reply to %s: %s\n",
                 pad_ms(), q, h);
        logmsg(line);
        budget--;
    }
}

/* File descriptors are recycled, and the faked[] class table was only ever
 * written on open()/open64(). Scene files are opened with fopen64, which does
 * not go through note(), so a scene that landed on a descriptor number
 * previously used by /dev/ttymxc1 inherited class 'T': shim_read then zero
 * filled the caller's buffer and returned the full count without touching the
 * file. That is invisible - the read "succeeds", cereal gets its bytes, no
 * error is raised - and it is what made every scene deserialize to nothing.
 * Clearing the class on close is the fix. */
int shim_close(int fd) __asm__("close");
int shim_close(int fd)
{
    static int (*real_close)(int);
    if (!real_close) real_close = dlsym(RTLD_NEXT, "close");
    /* ITEM 17: under PAD_OPEN_LOG, say when the node bus tty itself is
     * closed. If the 924 ms maintenance cycle is a port close/reopen, this
     * line plus the [open] line bracket the 681 ms hole exactly. */
    if (fd >= 0 && fd < MAXFD && faked[fd] == 'T') {
        static int mode = -1;
        if (mode < 0) {
            char *p = getenv("PAD_OPEN_LOG");
            mode = (p && p[0] >= '0' && p[0] <= '9') ? p[0] - '0' : 0;
        }
        if (mode) {
            char b[96];
            snprintf(b, sizeof b, "[open] t=%lu CLOSE tty fd=%d\n",
                     pad_ms(), fd);
            logmsg(b);
        }
    }
    if (fd >= 0 && fd < MAXFD) faked[fd] = 0;
    return real_close(fd);
}

/* dup() family: a duplicated descriptor must carry the class of the descriptor
 * it was copied from, and dup2/dup3 must overwrite whatever the destination
 * used to be. Without this, the same stale-class bug returns by another route. */
int shim_dup(int fd) __asm__("dup");
int shim_dup(int fd)
{
    static int (*real_dup)(int);
    int n;
    if (!real_dup) real_dup = dlsym(RTLD_NEXT, "dup");
    n = real_dup(fd);
    if (n >= 0 && n < MAXFD && fd >= 0 && fd < MAXFD) faked[n] = faked[fd];
    return n;
}

int shim_dup2(int fd, int fd2) __asm__("dup2");
int shim_dup2(int fd, int fd2)
{
    static int (*real_dup2)(int, int);
    int n;
    if (!real_dup2) real_dup2 = dlsym(RTLD_NEXT, "dup2");
    n = real_dup2(fd, fd2);
    if (n >= 0 && n < MAXFD && fd >= 0 && fd < MAXFD) faked[n] = faked[fd];
    return n;
}

/* Plain read()/write() on the i2c fd act on the selected slave. */
long shim_read(int fd, void *b, unsigned long n) __asm__("read");
long shim_read(int fd, void *b, unsigned long n)
{
    io_init();
    if (fd >= 0 && fd < MAXFD && faked[fd] == 'I') {
        struct i2c_msg m;
        m.addr = (unsigned short)slot_addr[cur_slot[fd]];
        m.flags = I2C_M_RD; m.len = (unsigned short)n; m.buf = b;
        do_msg(cur_slot[fd], &m);
        return (long)n;
    }
    if (fd >= 0 && fd < MAXFD && faked[fd] == 'T') {
        unsigned char *p = b;
        unsigned long i;
        unsigned sum = 0;
        /* The caller of read() IS the node bus RX handler, which is the entry
         * point to the reply parser - far more direct than fuzzing reply bytes
         * and watching the screen. */
        {
            static int rabudget = 12;
            unsigned long ra = (unsigned long)__builtin_return_address(0);
            if (rabudget-- > 0) {
                char m[120];
                snprintf(m, sizeof m, "[nb] read() called from 0x%lx want=%lu\n", ra, n);
                logmsg(m);
            }
        }
        nb_count(nb_req_len > 2 && (nb_req[0] & 0x80) ? nb_req[2] : nb_req[0], n);
        nb_log("RX", nb_req, nb_req_len, n);
        if (!nb_reply) return 0;

        /* PAD_NB_SILENT=<id,id,...> - do NOT answer for these node addresses.
         *
         * This is a FIDELITY fix, not a workaround. The shim answers for all 64
         * addresses, so every address the game polls looks populated. That is
         * how node 2 ends up registered and graded at all: on the real machine
         * it does not answer, but here it does.
         *
         * The evidence that node 2 is genuinely absent is data-side, not
         * protocol-side. board[+144] is computed at registration by 0x39d3e0 as
         *     max(entry[+30]) + 1
         * over the static config table at *(0x700b2c), counting only kind-3
         * entries (entry[+32]==3) with bit 3 of entry[+34] clear whose node
         * resolves to that slot; the accumulator starts at -1, so "no matching
         * entries" yields 0. Measured: node 7 = 69, node 12 = 460,
         * node 14 = 276, node 2 = 0, and node 2's kind-1 count is 0 too. The
         * game's own configuration assigns node 2 no devices whatsoever.
         *
         * And 0x39d554 makes slot 2 the ONE board whose "registered" bit is
         * board[+144] != 0, so an unpopulated node 2 can never satisfy
         * (flags & 3) == 3 and can never be suppressed. No bus reply can change
         * that. Answering for an address the machine does not have is what
         * manufactures the problem, so the fix is to stop.
         *
         * Returning 0 from read() is a short read, which is exactly what a real
         * absent board looks like to 0x59d824 (and is the one thing that DOES
         * move the ExchangeData counter). */
        if (nb_req_len > 0 && (nb_req[0] & 0x80)) {
            unsigned want = (unsigned)(nb_req[0] & 0x3f);
            /* ★ ITEM 52: SILENT FOR IDENTITY, PRESENT FOR STATUS. The `ff`
             * status poll is carved OUT of the silence and answered below
             * with the ordinary zero-filled word (no faults, no input news).
             *
             * WHY, measured 2026-08-18 on stranger_things: the game's service
             * loop polls `ff` on EVERY node its directory declares, silenced
             * or not, once per pass. On a silenced node the read returns
             * short, the game retries once, times out (10 ms), and then - on
             * ST's node 4, a device-class board on the coil/switch service
             * path - the whole service pass took a ~3.3 s penalty before the
             * next one ran. That was the "one pass every 3.3 s" that made
             * every switch closure wait 0.5-2.9 s for a scan and a 113 ms tap
             * read as seconds of hold; the pass itself was 1 ms. Item 17 saw
             * the same mechanism on godzilla as a ~690 ms cabinet stall from
             * node 2's silence and named this exact suspect in the comment
             * below; node 2 is a light board and its penalty was smaller.
             *
             * WHY THIS IS STILL TRUTHFUL. Silence exists so the board is
             * never IDENTIFIED - never registered, never graded, never
             * wedging the readiness gate (fe/f9/fc/fa/04 stay refused). A
             * status poll on an unregistered address answering "nothing to
             * report" registers nothing: 0x5a43d0 hands the caller two zero
             * words, no fault bits, no input-changed flag. It is what a bus
             * with no board on that address and a master that does not wait
             * on it would look like - which is the machine we are modelling.
             *
             * ★ PER NODE as of 2026-08-22, and nb_silent_ff() has the
             * measurement: answering `ff` for godzilla_le's silenced node 2
             * kept bring-up re-probing its identity until t=100 s, so the
             * carve-out now applies only to the nodes watch.sh names in
             * PAD_NB_SILENT_FF (the optional node4 class it was built for).
             * PAD_NB_SILENT_FF=0 is total silence, =1 the old everywhere. */
            if (nb_is_silent(want) && nb_req_len > 2 && nb_req[2] == 0xff
                    && nb_silent_ff(want))
                goto silent_status_ok;
            /* AN ADDRESS THE TITLE'S OWN DIRECTORY DOES NOT DECLARE IS AN
             * EMPTY ADDRESS, and an empty address answers nothing - the
             * same fidelity rule as the census silence above, applied to
             * the 54 addresses no census ever thinks about because no
             * evidence names them at all.
             *
             * MEASURED 2026-08-27 on dungeons_and_dragons_le 1.00 (nodebus
             * 1.31.0, the first title of its generation here): its game
             * ADDRESS-SCANS the bus - the service menu's Run Communication
             * Test painted "Unknown Node 3/5/6/11 : UNEXPECTED NODE
             * ADDRESS" in red, every one of them an address only this
             * shim's answer-everything default made look populated ([nbid]
             * "node 3 claims ... (default)" and friends). Older titles
             * never probed an address they had no board for, which is why
             * answering all 64 was harmless for two years. Gated on a
             * PARSED directory (nb_fident_state == 1): a title with no
             * derived node_ident.txt keeps the old behaviour, because for
             * it the directory cannot say which addresses are real. Node 0
             * is the CPU/bridge - the directory skips it by design, and it
             * must keep answering. No ff carve-out here on purpose: the
             * service loop only ff-polls declared nodes, so the only
             * traffic this silences is the scan that must find silence. */
            if (want != 0 && want < 64
                    && (nb_fident_load(), nb_fident_state == 1)
                    && !nb_fident_have[want]) {
                static int ubudget = 40;
                if (ubudget > 0) {
                    char sm[96];
                    ubudget--;
                    snprintf(sm, sizeof sm,
                             "[nbsilent] t=%lu node=%lu undeclared - refusing"
                             " (directory)\n", pad_ms(), (unsigned long)want);
                    logmsg(sm);
                }
                return 0;
            }
            /* PAD_NB_UNPLUG=<node>@<seconds>[,...]: that board answers as
             * normal, then stops answering for good <seconds> after the
             * shim started - a cable pulled mid-game (PAD-1793's planted
             * fault; the flight recorder only counts a board that answered
             * once). PAD_NB_SILENT is the other case: never fitted. */
            {
                static const char *up = (const char *)-1;
                const char *s;
                if (up == (const char *)-1) up = getenv("PAD_NB_UNPLUG");
                for (s = up; s && *s; ) {
                    unsigned long v = 0, at = 0;
                    while (*s >= '0' && *s <= '9') v = v * 10 + (unsigned long)(*s++ - '0');
                    if (*s == '@') {
                        s++;
                        while (*s >= '0' && *s <= '9') at = at * 10 + (unsigned long)(*s++ - '0');
                    }
                    if (v == want && pad_ms() >= at * 1000ul) {
                        static int ubud = 40;
                        if (ubud-- > 0) {
                            char sm[96];
                            snprintf(sm, sizeof sm, "[nbunplug] t=%lu node=%lu"
                                     " unplugged\n", pad_ms(), (unsigned long)want);
                            logmsg(sm);
                        }
                        return 0;
                    }
                    while (*s && *s != ',') s++;
                    if (*s) s++;
                }
            }
            if (nb_is_silent(want)) {
                /* ITEM 17: timestamp every refusal. Run 11 showed the cabinet
                 * poll stops for ~690 ms at a time (~138 x the game's 5 ms
                 * retry sleep), and the prime suspect is the game timing out on
                 * THIS deliberate silence. If that is right, these lines arrive
                 * in ~5 ms trains whose cab_ctr values land INSIDE a gap's
                 * counter jump - the counter is the shared timebase, so the
                 * join needs no clock alignment. If the gaps show NO [nbsilent]
                 * train inside them, the theory is dead. */
                static int sbudget = 8000;
                if (sbudget-- > 0) {
                    char sm[96];
                    snprintf(sm, sizeof sm,
                             "[nbsilent] t=%lu node=%u want=%lu ctr=%u\n",
                             pad_ms(), want, n, cab_ctr);
                    logmsg(sm);
                }
                return 0;
            }
        }
    silent_status_ok:
        for (i = 0; i < n; i++) p[i] = 0;

        /* UNADDRESSED reply (request byte 0 has no 0x80). 0x59dbf8 branches on
         * the sign of the request's first byte and hands the caller all n bytes
         * verbatim - no checksum, no status. The only unaddressed reply that is
         * graded is the bus version at 0x59ec8c, which builds
         * major<<16|minor<<8|patch and sets [0x70a478] only when it is >= 0.3.0
         * ("Nodebus: %d.%02d.%d"). The card ships netbridge-0_5_0.hex, so 0.5.0
         * is the version this bus master really has. */
        if (!(nb_req_len > 0 && (nb_req[0] & 0x80))) {
            if (nb_req_len > 0 && nb_req[0] == 0x03 && n >= 3) {
                p[0] = 0; p[1] = 5; p[2] = 0;
            }
            /* ITEM 17, the recurrence gate. `0a 00` is the bus master's aux
             * status query: 0x59ed10 sends it, reads 2 bytes, and fans
             * reply[0] out as single bits. The runtime sweep 0x1d7d88 asks
             * every 30 passes (~270 ms of service) and re-runs the WHOLE
             * aux-device init - 750 ms settle and all, on the bus thread,
             * with the cabinet blind throughout - whenever reply[0] BIT 1
             * is clear (1d7e24: the out written from ubfx ip,#1,#1). A
             * zero-filled reply therefore meant "aux never initialized",
             * once a second, forever: that retry loop was the 74%-blind
             * cabinet and the 39% press loss this item is about. And BIT 0
             * is graded too: when the mode flag at [0x7a919c] is set the
             * sweep takes 1d7e8c first, which re-inits on bit 0 CLEAR
             * before it ever looks at bit 1 - run 20 kept cycling on
             * exactly that with only bit 1 crafted. Bits 0+1 together say
             * what a real bus master says: present and initialized, leave
             * it be. Same kill switch as the MCU model: PAD_I2C_READY=0. */
            if (nb_req_len == 2 && nb_req[0] == 0x0a && n >= 1) {
                static int on = -1;
                if (on == -1) {
                    char *q = getenv("PAD_I2C_READY");
                    on = !(q && *q == '0');
                }
                if (on) p[0] = 0x03;
            }
            /* The one-byte `00` poll: which node wants servicing. See
             * nb_next_node() - answering this is what makes the playfield a
             * live scan instead of a single snapshot. */
            if (nb_req_len == 1 && nb_req[0] == 0x00 && n >= 1 &&
                sw_scan_enabled()) {
                unsigned want = nb_next_node();
                p[0] = (unsigned char)want;
                {
                    static int budget = 40;
                    static unsigned polls, nonzero;
                    polls++;
                    if (want) nonzero++;
                    /* The two addresses below are Godzilla Pro 1.15.0's and
                     * this is only a diagnostic, so it is skipped entirely on
                     * any other title - Jaws faulted here, in a printf, for the
                     * third time in this file. The test was a_sw_struct(),
                     * which only means "mapped" and therefore did NOT skip it
                     * on another title; gz_addrs_ok() (2026-09-01) is the
                     * identity test it always meant to be. */
                    if (budget > 0 && want && gz_addrs_ok()) {
                        /* Print the two things 0x1d7d88 is about to test for
                         * this node, so a poll that leads nowhere says why:
                         *   board[+4] bit 0  (0x7bad88 + node*0xe0 + 4)
                         *   the scan gate    (0x7a908c + 276 + node) */
                        char m[190];
                        unsigned flags = *(const unsigned *)(unsigned long)
                                         (0x7bad88u + want * 0xe0u + 4u);
                        unsigned gate = *(const unsigned char *)(unsigned long)
                                        (0x7a908cu + 276u + want);
                        budget--;
                        snprintf(m, sizeof m,
                                 "[nbsched] poll #%u -> node %u flags=0x%08x"
                                 " bit0=%u gate=%u (nonzero=%u)\n",
                                 polls, want, flags, flags & 1u, gate, nonzero);
                        logmsg(m);
                    }
                    if ((polls & 0x3ffu) == 0) {
                        char m[120];
                        snprintf(m, sizeof m,
                                 "[nbsched] %u polls, %u non-zero answers\n",
                                 polls, nonzero);
                        logmsg(m);
                    }
                }
            }
            nb_log("TX-reply", p, (int)n, 0);
            return (long)n;
        }

        /* ADDRESSED reply. Layout taken from the validator at 0x59dc40, and it
         * is NOT the shape this shim used to send:
         *
         *   [n-1]      STATUS. (status & 0x0c) != 0 makes the exchange FAIL
         *              (error 1 if bit 2 is set, else 2) and 0x59d824 return 0.
         *   [0..n-2]   must sum to 0 mod 256, so [n-2] is the checksum.
         *   [0..n-3]   the payload the caller actually receives.
         *
         * The old code put the checksum in the LAST byte, so every single
         * exchange was graded as status 0x7f -> bits 2 and 3 both set -> error.
         * That is why no board ever left "Not Initialized", and why raising
         * PAD_NB_FILL only moved it to "Invalid": both replies failed, they
         * just failed with different garbage. Note this failure is invisible in
         * the ExchangeData counter - that one only counts short reads, and the
         * shim always returns the full count. */
        if (n < 2) { nb_log("TX-reply", p, (int)n, 0); return (long)n; }
        {
            int plen = (int)n - 2;
            int fill = nb_fill();
            if (fill >= 0)
                for (i = 0; i < (unsigned long)plen; i++) p[i] = (unsigned char)fill;
            /* PAD_NB_CFILL=<cmd>:<hh>[,<cmd>:<hh>...] - fill ONE command's
             * reply payload. PAD_NB_FILL is whole-bus and corrupts the identity
             * exchange, which un-registers every board and buries the thing you
             * were trying to measure. Per-command is how you ask "does anything
             * downstream care about THIS reply?" without disturbing the rest. */
            {
                static char *spec = (char *)-1;
                if (spec == (char *)-1) spec = getenv("PAD_NB_CFILL");
                if (spec && *spec && nb_req_len > 2) {
                    unsigned char cmd = nb_req[2];
                    char *q = spec;
                    while (*q) {
                        unsigned c = 0, v = 0;
                        while (ishex(*q)) c = c * 16 + hexval(*q++);
                        if (*q == ':') q++;
                        while (ishex(*q)) v = v * 16 + hexval(*q++);
                        if (c == cmd)
                            for (i = 0; i < (unsigned long)plen; i++)
                                p[i] = (unsigned char)v;
                        while (*q && *q != ',') q++;
                        while (*q == ',') q++;
                    }
                }
            }
            /* PAD_NB_RT=1 - fill the RUNTIME INFO block (f9 00, f9 01, fc) with
             * a recognisable pattern instead of zeros. This is the direct test
             * of "is the zero-filled runtime info what keeps the boards on
             * Runtime Info?", because 0x5a2b88 parses these 32 bytes into
             * board[+40..87]: a serial LE32 at buf[8..11] that it sprintf()s as
             * "%09d" and splits into "ddd-dddd-dd", an LE32 at buf[0..3], four
             * version bytes at buf[4..7], and more. Non-zero here must show up
             * in the record, so the record is the proof the fill landed. */
            if (nb_req_len > 2 && (nb_req[2] == 0xf9 || nb_req[2] == 0xfc) &&
                getenv("PAD_NB_RT") && plen > 0) {
                for (i = 0; i < (unsigned long)plen; i++)
                    p[i] = (unsigned char)(0x41 + i);
            }
            /* PAD-1780: fc answers the board's chip ID (nb_chip_uid). */
            if (nb_req_len > 2 && nb_req[2] == 0xfc && plen >= 16 &&
                !getenv("PAD_NB_RT")) {
                const char *e = getenv("PAD_NB_UID");
                if (!(e && e[0] == '0'))
                    nb_chip_uid((unsigned)(nb_req[0] & 0x3f), p);
            }
            /* ★ ITEM 67: THE BOARD PART NUMBER IS f9 00 BYTES 8..11, AND ZERO
             * THERE IS WHAT KEPT mando_le's HOLOGRAPHIC TOPPER BLACK.
             *
             * Measured on mando_le 1.44.0, 2026-09-05, after node 12 graded
             * clean and the second display was told its real 1280x800 and
             * the topper window STILL stayed black through every clip:
             *
             *   0x5239a0  the runtime-info parser: sends f9 00 and f9 01 (16
             *             bytes each) and, of the f9 00 reply, takes bytes
             *             8..11 as an LE32, sprintf()s it "%09d", splits the
             *             digits into "ddd-dddd-dd" at record +8 and keeps
             *             the integer at record +20. The record is the
             *             48-byte block at node object +40; the game's
             *             per-node table at 0x765c38 (152 bytes a node)
             *             holds the same string at +0x30 and integer at
             *             +0x3c. Live, every node read "000-0000-00" / 0:
             *             this shim answered f9 with zeros.
             *   0x4172dc  the reader: table[node].+0x3c / 100 == 5208530,
             *             i.e. "does node N report part 520-8530". Called
             *             with N = 12 from four sites in the game's `topper`
             *             class (RTTI, vtable 0x5a9e68), each of which hands
             *             the answer to
             *   0x3dd0f0  renderer->+0x104 = answer. The constructor sets
             *             that byte to 1; the render thread (0x451910) reads
             *             it at 0x451ed0 to choose the DISPLAY-2 PASS: set =
             *             clear to the first element's colour, then per
             *             element the full Render virtual (vtable +0x24)
             *             followed by RenderForDisplay(1) (+0x14); clear =
             *             a constant clear at 0x452740 then RenderForDisplay
             *             ONLY, which is the no-op 0x31a960 for every class
             *             the topper scene posts. A register hook on the
             *             display-2 loop's call site (0x45278c) fired ZERO
             *             times in a run while the clear came from 0x452744
             *             every frame: the +0x104 == 0 path, an empty scene.
             *   catalog   the game's own board catalog gives node 12's type,
             *             hdmi_ws2812node, part "520-8530-XX" / 520853000
             *             (records start at the part word; nbdir.py's first
             *             framing had them name-first and off by one row).
             *
             * So the machine renders the topper only when the topper board
             * reports the part number the directory expects of it, and the
             * rig had never reported one for any node. nbdir.py now writes
             * `partno=` per node from the catalog and this answers it, for
             * every node with a value, in the one place the game reads it.
             * The other f9 bytes stay zero: nothing has needed them, and a
             * fabricated serial is the kind of claim item 65 forbids.
             * PAD_NB_RT (the pattern fill above) still wins for a sweep. */
            if (nb_req_len > 3 && nb_req[2] == 0xf9 && nb_req[3] == 0x00 &&
                plen >= 12 && !getenv("PAD_NB_RT")) {
                unsigned nid = (unsigned)(nb_req[0] & 0x3f);
                const struct nb_ident *idn = nb_ident_for(nid);
                if (idn && idn->partno) {
                    static unsigned char said[64];
                    unsigned v = idn->partno;
                    p[8]  = (unsigned char)v;
                    p[9]  = (unsigned char)(v >> 8);
                    p[10] = (unsigned char)(v >> 16);
                    p[11] = (unsigned char)(v >> 24);
                    if (nid < 64 && !said[nid]) {
                        char m[120];
                        said[nid] = 1;
                        snprintf(m, sizeof m,
                                 "[nbid] node %u reports part %03u-%04u-%02u"
                                 " (%u) in its f9 00 runtime info\n",
                                 nid, v / 1000000u, (v / 100u) % 10000u,
                                 v % 100u, v);
                        logmsg(m);
                    }
                }
            }
            /* PAD_NB_SW=<node>:<hex32>[,...] - the SWITCH INPUT WORD of the
             * `ff` probe. node 0 means every node.
             *
             * 0x5a43d0 reads an 8-byte reply and hands the caller two LE32s:
             *     word A = bytes 0..3, the board's FAULT/STATUS word. The
             *              service loop at 0x1d82a0 tests 0x8010211f, 0x200,
             *              0x400, 0x68000, 0x00010080 in it - filling it is
             *              what fabricated "Check Node Board N : Overcurrent
             *              Protection" on screen.
             *     word B = bytes 4..7, the INPUT bits. 0x5a43d0 also sets bit
             *              31 of B itself when A differs from the previous
             *              poll, so bit 31 is not ours to use.
             * Filling only word B gives switch input with no fabricated faults,
             * which is the difference between a usable playfield and a screen
             * full of node board alerts. */
            if (nb_req_len > 2 && nb_req[2] == 0xff && plen >= 8) {
                static char *spec = (char *)-1;
                unsigned nid = (unsigned)(nb_req[0] & 0x3f);
                if (spec == (char *)-1) spec = getenv("PAD_NB_SW");
                /* PAD-249: word A = the frames this board received since the
                 * last poll, this one included - on every board since
                 * PAD-255 (see nb_rx_count). The PAD_NB_SWA note below predates
                 * it: the "previous value" it read as a stored zero is the
                 * game's frame counter, zeroed per poll. */
                {
                    unsigned c = nb_rx_count_poll(nid);
                    if (nb_rx_count_says(nid)) {
                        p[0] = (unsigned char)c;
                        p[1] = (unsigned char)(c >> 8);
                        p[2] = (unsigned char)(c >> 16);
                        p[3] = (unsigned char)(c >> 24);
                    }
                }
                /* PAD_NB_SWA=<hex32> - word A, bytes 0..3.
                 *
                 * 0x5a43d0 compares A against a per-node previous value at
                 * 0x841a08+900+(node&31)*4 and sets bit 31 of B on a
                 * difference - but it then stores ZERO back, not A. So the
                 * previous value is always 0, and with A also 0 the difference
                 * is never seen and the "input changed" flag never fires. A
                 * non-zero A is therefore a precondition for the game looking
                 * at the input word at all. Bits 5 and 6 are outside the fault
                 * mask 0x8078279f, so 0x40 raises the flag without inventing
                 * an overcurrent. */
                {
                    static char *aspec = (char *)-1;
                    unsigned a = 0;
                    if (aspec == (char *)-1) aspec = getenv("PAD_NB_SWA");
                    if (swwalk_on()) a = 0x40;
                    else if (aspec) { char *q = aspec;
                                      while (ishex(*q)) a = a * 16 + hexval(*q++); }
                    if (a) {
                        p[0] = (unsigned char)a;
                        p[1] = (unsigned char)(a >> 8);
                        p[2] = (unsigned char)(a >> 16);
                        p[3] = (unsigned char)(a >> 24);
                    }
                }
                if (swwalk_on()) {
                    unsigned v = swwalk_word(nid);
                    p[4] = (unsigned char)v;
                    p[5] = (unsigned char)(v >> 8);
                    p[6] = (unsigned char)(v >> 16);
                    p[7] = (unsigned char)(v >> 24);
                } else if (spec && *spec) {
                    char *q = spec;
                    while (*q) {
                        unsigned node = 0, v = 0;
                        while (*q >= '0' && *q <= '9') node = node * 10 + (*q++ - '0');
                        if (*q == ':') q++;
                        while (ishex(*q)) v = v * 16 + hexval(*q++);
                        if (node == 0 || node == nid) {
                            p[4] = (unsigned char)v;
                            p[5] = (unsigned char)(v >> 8);
                            p[6] = (unsigned char)(v >> 16);
                            p[7] = (unsigned char)(v >> 24);
                        }
                        while (*q && *q != ',') q++;
                        while (*q == ',') q++;
                    }
                }
            }
            /* ---- VILLAIN VISION 0x90 STATUS (item 83) -----------------
             * The lcdnode's cmd f2 selector 0x90 wants a 12-byte payload.
             * The game's poll loop (0x37e5ec, 60 Hz) stores it verbatim as
             * three u32s in the display object (+4/+8/+12).
             *
             * ★ THE CONTENT IS INERT, and this comment is the correction
             * of two claims I shipped before the RE (10-agent pass,
             * 2026-08-25, verified). (1) get_status (0x37e6d4) is the ONLY
             * reader of +4/+8/+12 and it is DEAD CODE - its address occurs
             * zero times in the 7.4 MB image (no bl, no fn-ptr table, no
             * literal). Nothing runtime consumes these words. (2) The 250
             * ms "re-send" is NOT caused by a missing reply and this echo
             * does NOT stop it: measured live WITH the echo active, every
             * attract clip is still commanded twice 250 ms apart. It is the
             * game's own double-issue, and the play command's pending bit
             * is cleared by the SEND succeeding (0x37e484/0x37e504), not by
             * any reply. So answering 0x90 changes nothing the game does.
             *
             * WHY ANSWER IT AT ALL, then: a real board replies, and a
             * correct-LENGTH 12-byte reply is never worse than a short read
             * (which an addressed node uses to mean "absent"). node 24
             * stays present with no fault (nbsched flags 0x0 all run). The
             * word0=asset content below is HUMAN-FACING telemetry only - it
             * makes a raw bus dump readable - not something the game reads.
             *
             * ★ PAD-1184 CORRECTS (1): the display object's get_status is
             * dead, but a SECOND poller is not. The channel layer (0x498fe8,
             * channel table at 0x8716ac) sends the same f2 90 and stores
             * word0 as the channel's playback POSITION, and 0x4988e4 - "play
             * from A to D and wait" - spins until that position leaves
             * [A, D). batman's Bat Phone show 0x1c is one such wait (A 0x1e4,
             * D 0x1f0), and while it runs the game will not turn the
             * turntable to the Bat Phone (0x2f97c). Echoing the commanded A
             * kept the position inside [A, D) for good: the show only ended
             * if another show re-commanded the display, so in about half of
             * long rig games every hurry-up after the first was played with
             * the phone facing away. word0 is now the modelled position
             * (lcd_play_pos); the asset echo stays for a display never sent
             * a play or a seek.
             *   PAD_LCD_R=<24 hex chars>  force an exact 12-byte payload
             *   PAD_LCD_R=0               all-zero reply (same game effect)
             * Nothing here can revive the villain-TV renderer: those pixels
             * are a SECOND EGL display the binary hard-disables (padlcd.h). */
            nbb_reply(nb_req, (int)nb_req_len, p, plen);  /* PAD-1768 */
            if (nb_req_len > 3 && nb_req[2] == 0xf2 && nb_req[3] == 0x90 &&
                lcd_node() && (unsigned)(nb_req[0] & 0x3f) == lcd_node() &&
                plen >= 12) {
                static char *spec = (char *)-1;
                if (spec == (char *)-1) spec = getenv("PAD_LCD_R");
                if (spec && *spec) {
                    char *q = spec;
                    for (i = 0; i < 12 && ishex(q[0]) && ishex(q[1]); i++) {
                        p[i] = (unsigned char)(hexval(q[0]) * 16 + hexval(q[1]));
                        q += 2;
                    }                       /* "0" = fewer than 2 digits: zeros */
                } else if (nb_req_len > 4 && lcd_play_known(nb_req[4])) {
                    /* PAD-1184: where its playback IS, not what it was told */
                    unsigned pos = lcd_play_pos(nb_req[4]);
                    p[0] = (unsigned char)pos;
                    p[1] = (unsigned char)(pos >> 8);
                    p[2] = (unsigned char)(pos >> 16);
                    p[3] = (unsigned char)(pos >> 24);
                } else if (lcd_shm && lcd_shm->asset) {
                    p[0] = (unsigned char)lcd_shm->asset;
                    p[1] = (unsigned char)(lcd_shm->asset >> 8);
                    p[2] = (unsigned char)(lcd_shm->asset >> 16);
                    p[3] = (unsigned char)(lcd_shm->asset >> 24);
                }
            }
            /* ---- COMMAND 0x11: THE SWITCH SCAN ------------------------
             * 0x59ef60 builds { 0x80|node, 01, 11, 0a } and reads 10 payload
             * bytes: [0..7] switch bits, [8..9] a u16 the caller may want.
             * When request[1] is 2 the payload is XORed with a rotating key
             * and THE KEY IS REQUEST[3] - read it off the wire rather than
             * hunting [0x841a08 + node*12 + 15] and [0x841e24] in memory.
             *
             *     out[c] = reply[c] ^ rol8(key, c)
             *
             * so we encode with the same rotation. key 0 is the identity, so
             * the plain case needs no special path. */
            if (nb_req_len > 2 && nb_req[2] == 0x11 && plen >= 8 &&
                sw_scan_enabled()) {
                unsigned nid = (unsigned)(nb_req[0] & 0x3f);
                unsigned char bits[8];
                if (nid < 64) nb_news[nid] = 0;    /* item 52: news delivered */
                motor_tick(nid);                   /* PAD-237: a car arriving */
                coil_motor_tick(nid);              /* PAD-256: the shark */
                stepper_tick(nid);                 /* PAD-393: the building */
                if (sw_scan_bytes(nid, bits)) {
                    if (nid < 64) {            /* PAD-237: the motor status */
                        unsigned q;
                        for (q = 0; q < 8; q++) nb_motor_in[nid][q] = bits[q];
                        nb_motor_in_ok[nid] = 1;
                        disc_scan(nid, bits);  /* PAD-259: the Oddjob disc */
                    }
                    /* Same trace as [cabchg], for the node bus half. A burst of
                     * 27 playfield switches was seen flipping together at 35 s
                     * with nothing injected, and the only way to tell "the shim
                     * sent a different word" from "the game mangled a good one"
                     * is to log what was sent. */
                    {
                        static unsigned char last[64][8];
                        static unsigned char seen[64];
                        static int nbudget = 120;
                        unsigned q, diff = 0;
                        if (nid < 64) {
                            if (!seen[nid]) diff = 1;
                            for (q = 0; q < 8; q++)
                                if (last[nid][q] != bits[q]) diff = 1;
                            if (diff && nbudget > 0) {
                                char m4[220];
                                nbudget--;
                                snprintf(m4, sizeof m4,
                                         "[nbchg] %lu ms node=%u %02x%02x%02x%02x"
                                         "%02x%02x%02x%02x (was %02x%02x%02x%02x"
                                         "%02x%02x%02x%02x)\n", pad_ms(), nid,
                                         bits[0], bits[1], bits[2], bits[3],
                                         bits[4], bits[5], bits[6], bits[7],
                                         last[nid][0], last[nid][1], last[nid][2],
                                         last[nid][3], last[nid][4], last[nid][5],
                                         last[nid][6], last[nid][7]);
                                logmsg(m4);
                            }
                            for (q = 0; q < 8; q++) last[nid][q] = bits[q];
                            seen[nid] = 1;
                        }
                    }
                    /* THE KEY, AND THE BUG THAT COST THE SWITCH LATCH.
                     *
                     * The earlier rule - "nb_req[1]==2 means keyed with
                     * nb_req[3]" - reads the frame wrong. nb_req[1] is not a
                     * mode flag, it is a LENGTH: one plus the number of payload
                     * bytes, so the trailing checksum is included in the count.
                     * Every frame on this bus obeys it, and bytes 0..1+n always
                     * sum to zero mod 256:
                     *
                     *   81 02 11 6c 0c   n=2  payload {11} + ck 6c, reply 12
                     *   81 03 f9 00 83 12  n=3 payload {f9,00} + ck 83, reply 18
                     *
                     * So the PLAIN 0x11 request is n=2 and its nb_req[3] is the
                     * CHECKSUM. Treating it as a key made the shim scramble
                     * every reply with rol8(checksum, c) while 0x59ef60 decoded
                     * with a key of zero (its r4 is the per-node obfuscation
                     * flag at [0x841a08 + node*12 + 15], which is 0 here, and it
                     * falls straight through to the XOR loop still holding 0).
                     * The game therefore received sent ^ rol8(ck, c): a fixed
                     * set of bits permanently INVERTED, different per node
                     * because the checksum is. That is the whole latch - node 8
                     * byte 3 mask 0x2b inverts bit 1, which is the Left Flipper
                     * Button, while node 9 byte 3 mask 0x23 leaves bit 4, the
                     * Right Spinner, alone. Measured both ways.
                     *
                     * The obfuscated form is n=3, and there the key really is
                     * nb_req[3] - the game writes it into the request itself at
                     * 0x59efcc, so it still never has to be hunted in memory. */
                    unsigned key = (nb_req_len > 4 && nb_req[1] == 3)
                                   ? nb_req[3] : 0u;
                    sw_prime(nid, bits);
                    for (i = 0; i < 8; i++) {
                        unsigned r = ((key << i) | (key >> ((8 - i) & 7))) & 0xff;
                        p[i] = (unsigned char)(bits[i] ^ r);
                    }
                    {
                        static int budget = 24;
                        if (budget > 0) {
                            char m[160];
                            budget--;
                            snprintf(m, sizeof m,
                                     "[swscan] node=%u key=0x%02x bits="
                                     "%02x%02x%02x%02x%02x%02x%02x%02x\n",
                                     nid, key, bits[0], bits[1], bits[2],
                                     bits[3], bits[4], bits[5], bits[6],
                                     bits[7]);
                            logmsg(m);
                        }
                    }
                }
            }
            /* PAD-603: OLDER BUILDS ASK FOR 10 BYTES, NOT 11. deadpool_le 0.99
             * (2019) sends `8n 02 fe xx 0c` - a 12-byte reply, 10 of payload,
             * from before the VARIANT byte at [10] was added - and this block
             * used to require 11, so every identity it got was zeros and the
             * game stopped at "LOCATING NODE BOARDS - 1 8 9 NODES NOT FOUND".
             * The first ten bytes are the same layout either way; [10] is
             * only written when the caller asked for it. */
            if (nb_req_len > 2 && nb_req[2] == 0xfe && plen >= 10) {
                unsigned nid = (unsigned)(nb_req[0] & 0x3f);
                const struct nb_ident *ident = nb_ident_for(nid);
                unsigned part = nb_env_hex("PAD_NB_PART",
                                           ident ? ident->part : NB_PART_DEFAULT);
                unsigned hwid = nb_env_hex("PAD_NB_HWID", NB_HWID_DEFAULT);
                unsigned fwd  = nb_ident_fw(ident);
                unsigned vard = ident ? ident->variant : 0;
                unsigned fw, var;
                /* THE GAME'S OWN DECRYPTED IMAGE OUTRANKS the derived table:
                 * a variant nbdir could only guess (the hex bodies are
                 * encrypted) is exactly what put godzilla_le through ~80 s
                 * of failed RUNTIME UPDATEs on node 10 every boot - see
                 * nb_hexreg_answer(). Env overrides still win below, so a
                 * sweep can bypass both layers at once. */
                nb_hexreg_answer(nid, ident ? ident->tcrc : 0, part,
                                 &vard, &fwd);
                fw  = nb_env_hex("PAD_NB_FW", fwd);
                var = nb_env_hex("PAD_NB_VARIANT", vard);
                /* ★ ITEM 51's INSTRUMENT: say what each node claims, once.
                 * A re-ask-count "refusal detector" lived here for one run
                 * and is deliberately GONE: ~200 fe per node in five
                 * minutes is the game's NORMAL periodic identity poll - it
                 * fired for boards the update walk plainly accepted, so the
                 * count cannot distinguish refusal at all. The screen (the
                 * update overlay naming a board) and the [nbid] claim lines
                 * are the honest oracle pair. */
                {
                    static unsigned long long fe_said;
                    if (!(fe_said & (1ull << nid))) {
                        char m[160];
                        fe_said |= 1ull << nid;
                        snprintf(m, sizeof m, "[nbid] node %u claims "
                                 "part=0x%08x variant=0x%02x fw=%u.%u.%u (%s)\n",
                                 nid, part, var, (fw >> 16) & 0xff,
                                 (fw >> 8) & 0xff, fw & 0xff,
                                 (nid < 64 && nb_fident_have[nid]) ? "derived"
                                 : ident ? "built-in" : "default");
                        logmsg(m);
                    }
                }
                p[0]  = 0;
                p[1]  = (unsigned char)(fw >> 16);
                p[2]  = (unsigned char)(fw >> 8);
                p[3]  = (unsigned char)fw;
                p[4]  = (unsigned char)part;
                p[5]  = (unsigned char)(part >> 8);
                p[6]  = (unsigned char)(part >> 16);
                p[7]  = (unsigned char)(part >> 24);
                p[8]  = (unsigned char)hwid;
                p[9]  = (unsigned char)(hwid >> 8);
                /* payload[10] is the board VARIANT byte, and 0x1d57f8 compares
                 * it against the variant the node's .hex image carries at flash
                 * address 0x1008 (decrypted). The test is
                 *     if (hex_variant != identity[10] && hex_variant != 0) fail
                 * so a non-zero variant in the image forces this to match.
                 * pinnode-*-1_35_0.hex carries 01, ws2812node 05. */
                if (plen >= 11) p[10] = (unsigned char)var;
            }
            /* ★ PAD-237: A NODE BOARD'S MOTOR STATUS CARRIES ITS OWN SWITCH
             * INPUTS, and answering it with zeros is what kept john_wick_le's
             * car screeching from ball start.
             *
             * The car is not a coil. It is a motor the NODE BOARD runs: cmd
             * 51 configures motor 0 on node 9 once a second -
             *     51 | 00 44 43 0f 00 00 00 d0 51 52 00 ...
             * motor 0, stop switches 0x40|4 (CAR MOTOR HOME) and 0x40|3 (CAR
             * MOTOR AWAY), outputs 0x50|0x80, 0x51, 0x52 - the LED-class
             * device records CAR MOTOR ENABLE / CONTROL 1A / CONTROL 2A,
             * which have no playfield position and so are in no table here.
             * cmd 53 and 54 move it (`00 fa 14 c8 00`: motor, speed, accel,
             * decel - the CAR MOTOR AWAY/HOME SPEED/ACCEL/DECEL adjustments),
             * and cmd 52 `00` is polled every 50 ms for the result.
             *
             * MEASURED with PAD_NB_CREPLY on the 4-byte 52 reply (8 builds,
             * 40 s from Start each): only BYTE 2 matters, and it reads as the
             * board's inputs 0..7 - 0x08 (bit 3, AWAY) ends the 53 retries,
             * 0x10 (bit 4, HOME) ends the 54 retries, 0x01 (bit 0, CAR FRONT
             * OPTO: a ball at the car) stops the game moving it at all. With
             * zeros the game re-sent the move every ~0.9 s for ever, and the
             * tyre screech is the move's own sound.
             *
             * So byte 2 is the node's first switch byte as the last 0x11 poll
             * of that node was answered - the same state the game reads as
             * switches, so the two can never disagree - and only on a node the
             * game has configured a motor on. What MOVES those switches is
             * the motor model (motor_note / motor_tick); this is only the
             * board telling the truth about them. PAD_NB_MOTOR=0 restores the
             * zero reply and stops the model.
             *
             * PAD-249 read the game's side and found this is really a STATUS
             * word for the motor the request names (nb_req[3]): 0x08 "done",
             * 0x01 "moving", 0x40/0x80 faults, in both the EncoderMotor and
             * john_wick's BidirectionalMotor. The switch byte answers the car
             * because its stops sit on those bits; it is kept for end-stop
             * motors because it is measured to work there. An ENCODER motor
             * gets its own status (motor_status). */
            if (nb_req_len > 3) {
                unsigned nid = (unsigned)(nb_req[0] & 0x3f);
                if (nb_req[2] == 0x52 && nid < 64 && plen >= 3 &&
                    nb_motor_cfg[nid]) {
                    motor_tick(nid);
                    if (!(plen >= 4 && motor_status(nid, nb_req[3], p)) &&
                        nb_motor_in_ok[nid] && nb_motor_on())
                        p[2] = nb_motor_in[nid][0];
                }
                /* PAD-393: a board-run stepper's status, cmd 38+motor */
                if (nb_req[2] >= 0x38 && nb_req[2] <= 0x3d && nid < 64 &&
                    plen >= 5 && nb_stepper_cfg[nid])
                    stepper_status(nid, (unsigned)nb_req[2] - 0x38, p);
                /* PAD-259: a spinning disc's angle sensor */
                if (nb_req[2] == 0x61 && nid < 64 && plen >= 4)
                    disc_reply(nid, nb_req, p);
            }
            /* PAD_NB_CREPLY=<cmd>:<hex bytes>[,...] - ONE command's reply
             * payload, byte for byte from payload[0] (PAD-237). PAD_NB_CFILL
             * writes one value into every byte, which can say THAT a reply
             * matters and never WHICH byte; this says which. Bytes past the
             * given ones are left as they were. */
            {
                static char *spec = (char *)-1;
                if (spec == (char *)-1) spec = getenv("PAD_NB_CREPLY");
                if (spec && *spec && nb_req_len > 2) {
                    char *q = spec;
                    while (*q) {
                        unsigned c = 0, k = 0;
                        while (ishex(*q)) c = c * 16 + hexval(*q++);
                        if (*q == ':') q++;
                        while (ishex(q[0]) && ishex(q[1])) {
                            if (c == nb_req[2] && k < (unsigned)plen)
                                p[k] = (unsigned char)(hexval(q[0]) * 16 + hexval(q[1]));
                            k++;
                            q += 2;
                        }
                        while (*q && *q != ',') q++;
                        while (*q == ',') q++;
                    }
                }
            }
            for (i = 0; i + 2 < n; i++) sum += p[i];
            p[n - 2] = (unsigned char)((0u - sum) & 0xff);
            p[n - 1] = 0;
            nb_flagwatch_reply(p, (int)n);           /* PAD-249 */
        }
        nb_log("TX-reply", p, (int)n, 0);
        return (long)n;
    }
    {
        long r = real_read(fd, b, n);
        struct scenef *s = scene_find_fd(fd);
        static int budget = 60;
        if (s && r > 0) { s->bytes += (unsigned long)r; s->reads++; }
        if (budget-- > 0) {
            char m[160];
            snprintf(m, sizeof m, "[read] fd=%d n=%lu -> %ld%s\n",
                     fd, n, r, s ? "   <-- SCENE" : "");
            logmsg(m);
        }
        return r;
    }
}

long shim_write(int fd, const void *b, unsigned long n) __asm__("write");
long shim_write(int fd, const void *b, unsigned long n)
{
    io_init();
    if (fd >= 0 && fd < MAXFD && faked[fd] == 'I') {
        struct i2c_msg m;
        m.addr = (unsigned short)slot_addr[cur_slot[fd]];
        m.flags = 0; m.len = (unsigned short)n; m.buf = (unsigned char *)b;
        do_msg(cur_slot[fd], &m);
        return (long)n;
    }
    if (fd >= 0 && fd < MAXFD && faked[fd] == 'T') {
        const unsigned char *p = b;
        unsigned long i, keep = n < sizeof nb_req ? n : sizeof nb_req;
        for (i = 0; i < keep; i++) nb_req[i] = p[i];
        nb_req_len = (int)keep;
        /* ITEM 17: the `08 01 01` broadcast rides the reset that puts the
         * two i2c MCUs (slaves 0x0a/0x2a) back into their power-on state,
         * where register 0x24 presents 0x0111 - the value the init waiter
         * at 0x1fa9c8 polls for. Re-arm the model here so a mid-run re-init
         * completes the same way the boot one does. See i2c_ready_arm(). */
        if (nb_req_len == 3 && nb_req[0] == 0x08 && !(nb_req[0] & 0x80))
            i2c_ready_arm();
        /* PAD-603: `0d 05 <op> <4 bytes>` asks the CPU board's bus master
         * to compute a 4-byte answer. venom_le 0.95 - the only build of the
         * 94 in the library that sends it - unscrambles each answer with a
         * TinyMT32 it mirrors (transport 0x45da8c) and decodes its own data
         * with the results. What the board computes lives in its firmware,
         * which no card ships (the one netbridge hex on any card, deadpool
         * 0.99's 0.29, has neither the command nor the TinyMT), and the
         * answer is not the value echoed back (tried under gdb: same crash).
         * So this rig cannot answer it; its zeros decode to a
         * 200-million-entry copy that faults at 0x348128, 15 s in. This line
         * is here so the run can say why it ended instead of leaving a bare
         * segv. One line per run; watch.sh turns it into the explanation. */
        if (nb_req_len >= 2 && nb_req[0] == 0x0d && nb_req[1] == 0x05) {
            static int said;
            if (!said) {
                said = 1;
                logmsg("[busmaster] the game asked the CPU board's bus"
                       " master for bus command 0x0d, which this emulator"
                       " cannot answer\n");
            }
        }
        {
            static int rabudget = 12;
            unsigned long ra = (unsigned long)__builtin_return_address(0);
            if (rabudget-- > 0) {
                char m[120];
                snprintf(m, sizeof m, "[nb] write() called from 0x%lx len=%lu\n", ra, n);
                logmsg(m);
            }
        }
        /* One unbudgeted line the first time each command byte is seen, so the
         * command set survives however low the [nb] budget is set.
         *
         * Do NOT try to name the caller from here. __builtin_return_address(0)
         * is always inside 0x59d824 (every command funnels through the same
         * exchange), and levels 1..3 all return 0 - the game and the shim are
         * both built without frame pointers, so there is no chain to walk.
         * Tried and useless; use a static search for the command byte instead,
         * remembering it is built with mvn (0xf9 is `mvn rX, #6`). */
        {
            static unsigned char cmdseen[256];
            unsigned char cmd = nb_req_len > 2 && (nb_req[0] & 0x80) ? nb_req[2] : nb_req[0];
            if (!cmdseen[cmd]) {
                char m[HEXBUF + 128], h[HEXBUF];
                cmdseen[cmd] = 1;
                hex64(h, nb_req, nb_req_len);
                snprintf(m, sizeof m, "[nbcmd] %02x first frame %s\n", cmd, h);
                logmsg(m);
            }
        }
        /* ---- THE COMMAND CENSUS (PAD_CMD_CENSUS=1) --------------------
         * Item 79: batman's attract never trips the light-show announcer,
         * because its show speaks an older command dialect the lamp-class
         * set does not count - and nothing had measured WHICH commands the
         * show is made of, at what rate. PAD_NB_LOG is the wrong instrument
         * (quadruples the boot and buries the answer - see the coil probe's
         * header below); this prints ONE line per 10 s window carrying that
         * window's per-command TX counts, phase-attributable from the
         * surrounding log, and costs nothing while the env is unset. */
        {
            static int census = -1;
            static unsigned long win_start;
            static unsigned cmix[256];
            if (census < 0)
                census = getenv("PAD_CMD_CENSUS") ? 1 : 0;
            if (census) {
                unsigned char c2 = nb_req_len > 2 && (nb_req[0] & 0x80)
                                   ? nb_req[2] : nb_req[0];
                unsigned long now = pad_ms();
                int c, k;
                cmix[c2]++;
                if (!win_start) win_start = now;
                if (now - win_start >= 10000) {
                    char m[640];
                    k = snprintf(m, sizeof m, "[cmdmix] %lu ms window %lu ms:",
                                 now, now - win_start);
                    for (c = 0; c < 256; c++)
                        if (cmix[c] && k < (int)sizeof m - 16)
                            k += snprintf(m + k, sizeof m - k, " %02x=%u",
                                          c, cmix[c]);
                    snprintf(m + k, sizeof m - k, "\n");
                    logmsg(m);
                    for (c = 0; c < 256; c++)   /* no memset: string.h is */
                        cmix[c] = 0;            /* not included here      */
                    win_start = now;
                }
            }
        }
        nb_log("TX", nb_req, nb_req_len, 0);
        sw_find_maybe();
        led_publish(nb_req, nb_req_len);
        led_motor_publish(nb_req, nb_req_len);  /* PAD-965 */
        coil_publish(nb_req, nb_req_len);
        coil_drive_note(nb_req, nb_req_len);    /* PAD-381 */
        coil_rule_note(nb_req, nb_req_len);     /* PAD-775 */
        motor_note(nb_req, nb_req_len);
        coil_motor_note(nb_req, nb_req_len);    /* PAD-256 */
        stepper_note(nb_req, nb_req_len);       /* PAD-393 */
        lcd_publish(nb_req, nb_req_len);        /* item 83: VILLAIN VISION */
        nbb_note(nb_req, nb_req_len);           /* PAD-1768: board flash */
        coil_probe(nb_req, nb_req_len);
        nb_trace();
        nb_rx_count_tx();        /* PAD-249: the board counts it */
        nb_flagwatch();          /* PAD-249 */
        nb_maybe_poke();
        nb_watch_flags();
        nb_force_status();      /* item 52: readiness-gate test (per TX) */
        /* item 52: what is actually on the glass. Both install once and then
         * cost a load and a branch; the hook does the reporting from then on.
         * Here rather than in a constructor because the node bus is the first
         * thing this file is certain the game has reached. */
        screen_install();
        country_trace();
        pass_hook_arm();
        reg_hook_arm();
        country_gate_bypass();
        nb_maybe_dump();
        alert_maybe_dump();
        val_maybe_dump();
        val_watch();            /* PAD-178: name any validation error up */
        sw_maybe_dump();
        return (long)n;
    }
    return real_write(fd, b, n);
}
