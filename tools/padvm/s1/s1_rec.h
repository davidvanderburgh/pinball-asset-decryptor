/* s1_rec.h - the recorder a real Spike 1 machine keeps on its card (PAD-2689), inside padvm_s1.c.
 *
 * The rig has a padvm/ folder beside the game program and its log goes there. A real card has none, and the games
 * partition is mounted read-only, so there the log, the health counts and the crash records go to /dump/padvm/ (Stern's
 * own place for logs and core dumps, partition 7), or to /data/padvm/ when /dump takes nothing (a core dump fills it).
 * The app reads them back off the SD card (core/card_logs.py).
 *
 * Written for a machine that freezes and is then switched off at the mains, so what is on the card is all there is:
 *
 *   say    on a card: a line into a ring in memory, on the card within a tenth of a second. The thread that says it never
 *          waits for the card: the display and the game's own threads run in real time.
 *   NOW    the same, and back only when the line is on the card: before and after the few steps that go into a kernel
 *          driver, and at a game's start and end.
 *   the watcher  a thread of its own above the game's (the display's is priority 97), ten times a second:
 *            - the kernel's messages, as they come (a USB adapter's plug and unplug, a driver's fault);
 *            - the game's "the mains just dropped" flag, when it changes;
 *            - the picture standing still for STUCK_MS: every thread's /proc stat line and where in
 *              the kernel it waits, so a frozen game names the thread that froze;
 *            - a [beat] line a second for a while after a game's end and the other marked steps, and one a minute.
 *          It takes no lock that it could wait on: the thread that holds it may be the one that froze. Beats that stop
 *          with no STUCK line after them mean the whole kernel stopped, not the game.
 *
 * Needs DIR, the O_ flags, struct ts, g_open / g_write / g_close / g_snprintf first. S1_REC is 0 for a game program
 * without the C library calls (REC_NAMES in spike1_video_modes.py): the log then stays as it was. */

static int64_t now_ms(void);

#if S1_REC
extern int g_mkdir(const char *p, unsigned mode) __asm__("mkdir");
extern long g_lseek(int fd, long at, int from) __asm__("lseek");
extern int g_rec_rename(const char *a, const char *b) __asm__("rename");
extern int g_nanosleep(const struct ts *t, struct ts *left) __asm__("nanosleep");
extern int g_rec_read(int fd, void *b, unsigned n) __asm__("read");
extern int g_rec_getpid(void) __asm__("getpid");
extern int g_rec_lock(void *m) __asm__("pthread_mutex_lock");
extern int g_rec_trylock(void *m) __asm__("pthread_mutex_trylock");
extern int g_rec_unlock(void *m) __asm__("pthread_mutex_unlock");
extern int g_attr_init(void *a) __asm__("pthread_attr_init");
extern int g_attr_inherit(void *a, int v) __asm__("pthread_attr_setinheritsched");
extern int g_attr_policy(void *a, int v) __asm__("pthread_attr_setschedpolicy");
extern int g_attr_param(void *a, const int *prio) __asm__("pthread_attr_setschedparam");
extern int g_thread(void *id, const void *attr, void *(*fn)(void *), void *arg) __asm__("pthread_create");
#ifndef S1_POWER_LOSS
extern unsigned char g_power_loss(void) __asm__("_Z46sys_line_status_get_power_loss_in_progress_pdiv");
#define S1_POWER_LOSS() (g_power_loss() != 0)
#endif

#define O_SYNC_ 010000
#ifndef REC_DUMP
#define REC_DUMP "/dump/padvm/"
#define REC_DATA "/data/padvm/"
#endif
#define REC_PRIO 98
#define REC_RING 8192u                           /* a power of two */
#define REC_KLOG 16384
#define REC_FILE_MAX (1024 * 1024)               /* past this at a start the log becomes padvm.log.1 */
#define REC_RUN_MAX (2048 * 1024)                /* and one run writes no more than this */
#ifndef STUCK_MS
#define STUCK_MS 3000
#endif

static int rec_where = -1;                       /* 0 padvm/, 1 /dump/padvm/, 2 /data/padvm/ */
static int rec_watching;
static long rec_mx[16], rec_fmx[16];             /* zeroed: PTHREAD_MUTEX_INITIALIZER */
static char rec_ring[REC_RING];
static unsigned rec_w, rec_r, rec_lost;
static long rec_bytes;
static volatile unsigned rec_frames, rec_reads;  /* pictures sent (60 a second), switch bytes that changed */
static volatile int rec_lit = -1;                /* the picture last sent: 1 has a lit dot, 0 all dark */
static volatile uint32_t rec_hot;                /* beats every second until then (ms, 0 none) */
static char rec_klog[REC_KLOG], rec_ktail[64];
static int rec_kn;                               /* the bytes of rec_ktail in use */

#ifndef REC_KLOGCTL
static int rec_klogctl(char *b, int n)           /* syslog(SYSLOG_ACTION_READ_ALL): the last n bytes, left in place */
{
    register long r0 __asm__("r0") = 3;
    register long r1 __asm__("r1") = (long)b;
    register long r2 __asm__("r2") = n;
    register long r7 __asm__("r7") = 103;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory");
    return (int)r0;
}
#define REC_KLOGCTL rec_klogctl
#endif

static int rec_same(const char *a, const char *b, int n) { for (int i = 0; i < n; i++) if (a[i] != b[i]) return 0; return 1; }

static const char *rec_log(int w) { return w == 1 ? REC_DUMP "padvm.log" : w == 2 ? REC_DATA "padvm.log" : DIR "padvm.log"; }

/* bytes onto the end of the log, on the card when it returns; the bytes written */
static int rec_append(int w, const char *b, int n)
{
    int fd, r;
    if (n <= 0 || rec_bytes > REC_RUN_MAX) return 0;
    fd = g_open(rec_log(w), O_WRONLY | O_CREAT | O_APPEND | O_SYNC_, 0666);
    if (fd < 0) return -1;
    r = g_write(fd, b, (unsigned)n);
    g_close(fd);
    if (r > 0) rec_bytes += r;
    return r;
}

/* the kernel's messages since the last look, into the log */
static void rec_kernel(int w)
{
    int n = REC_KLOGCTL(rec_klog, REC_KLOG - 1), at = 0;
    if (n <= 0) return;
    if (rec_kn)
        for (int i = n - rec_kn; i >= 0; i--)
            if (rec_same(rec_klog + i, rec_ktail, rec_kn)) { at = i + rec_kn; break; }
    if (at < n) {
        rec_append(w, "[kernel]\n", 9);
        rec_append(w, rec_klog + at, n - at);
        if (rec_klog[n - 1] != '\n') rec_append(w, "\n", 1);
    }
    rec_kn = n < (int)sizeof rec_ktail ? n : (int)sizeof rec_ktail;
    memcpy(rec_ktail, rec_klog + n - rec_kn, (unsigned)rec_kn);
}

/* a folder on the card that takes 4 KB more, or 0 */
static int rec_try(int w)
{
    static char pad[4097];
    int fd, r;
    long size;
    g_mkdir(w == 1 ? REC_DUMP : REC_DATA, 0755);
    fd = g_open(rec_log(w), O_WRONLY | O_CREAT | O_APPEND, 0666);
    if (fd < 0) return 0;
    size = g_lseek(fd, 0, 2);
    g_close(fd);
    if (size > REC_FILE_MAX)
        g_rec_rename(rec_log(w), w == 1 ? REC_DUMP "padvm.log.1" : REC_DATA "padvm.log.1");
    fd = g_open(w == 1 ? REC_DUMP "room" : REC_DATA "room", O_WRONLY | O_CREAT | O_TRUNC, 0666);
    if (fd < 0) return 0;
    memset(pad, '.', 4096);
    r = g_write(fd, pad, 4096);
    g_close(fd);
    fd = g_open(w == 1 ? REC_DUMP "room" : REC_DATA "room", O_WRONLY | O_TRUNC);        /* given back */
    if (fd >= 0) g_close(fd);
    return r == 4096;
}

static int s1_where(void)
{
    int fd;
    if (rec_where >= 0) return rec_where;
    fd = g_open(DIR "padvm.log", O_WRONLY | O_CREAT | O_APPEND, 0666);
    if (fd >= 0) { g_close(fd); return rec_where = 0; }
    return rec_where = rec_try(1) ? 1 : rec_try(2) ? 2 : 0;
}
#define S1P(name) (s1_where() == 1 ? REC_DUMP name : s1_where() == 2 ? REC_DATA name : DIR name)

/* a time in front, "[  123.456] " */
static int rec_stamp(char *b, unsigned n)
{
    int64_t t = now_ms();
    return g_snprintf(b, n, "[%5ld.%03ld] ", (long)(t / 1000), (long)(t % 1000));
}

static void rec_put(const char *s, unsigned n)   /* under rec_mx */
{
    if (REC_RING - (rec_w - rec_r) < n) { rec_lost++; return; }
    for (unsigned i = 0; i < n; i++) rec_ring[(rec_w + i) % REC_RING] = s[i];
    rec_w += n;
}

static void rec_say(const char *s)
{
    char b[24];
    unsigned n = 0;
    int m = rec_stamp(b, sizeof b);
    while (s[n]) n++;
    g_rec_lock(rec_mx);
    if (REC_RING - (rec_w - rec_r) > (unsigned)m + n + 1) { rec_put(b, (unsigned)m); rec_put(s, n); rec_put("\n", 1); }
    else rec_lost++;
    g_rec_unlock(rec_mx);
}

/* the ring onto the card. wait 0: the watcher, which gives up rather than wait for a lock */
static void rec_flush(int wait)
{
    if (rec_where <= 0 || rec_r == rec_w) return;
    if (wait) g_rec_lock(rec_fmx);
    else if (g_rec_trylock(rec_fmx)) return;
    while (rec_r != rec_w) {                     /* only the holder of rec_fmx moves rec_r */
        unsigned at = rec_r % REC_RING, n = rec_w - rec_r;
        if (n > REC_RING - at) n = REC_RING - at;
        rec_append(rec_where, rec_ring + at, (int)n);
        __asm__ volatile("" ::: "memory");
        rec_r += n;
    }
    g_rec_unlock(rec_fmx);
}

static void rec_beats(int ms) { uint32_t t = (uint32_t)now_ms() + (uint32_t)ms; rec_hot = t ? t : 1; }
static void rec_now(void) { rec_beats(30000); rec_flush(1); }

/* the watcher's own line, past the ring and its locks */
#define REC_LINE(...) do { char rl[640]; int rn = rec_stamp(rl, sizeof rl); \
        rn += g_snprintf(rl + rn, sizeof rl - (unsigned)rn - 1, __VA_ARGS__); \
        if (rn > (int)sizeof rl - 2) rn = (int)sizeof rl - 2; rl[rn++] = '\n'; rec_append(rec_where, rl, rn); } while (0)

static int rec_file(const char *p, char *b, int cap)
{
    int fd = g_open(p, O_RDONLY), n;
    if (fd < 0) return -1;
    n = g_rec_read(fd, b, (unsigned)cap - 1);
    g_close(fd);
    if (n < 0) n = 0;
    while (n && b[n - 1] == '\n') n--;
    b[n] = 0;
    return n;
}

/* every thread as the kernel sees it: its state, times, priority and program counter, and the kernel call it waits in */
static void rec_threads(void)
{
    char p[64], st[400], wc[48];
    int pid = g_rec_getpid();
    for (int t = pid; t < pid + 256; t++) {
        g_snprintf(p, sizeof p, "/proc/self/task/%d/stat", t);
        if (rec_file(p, st, sizeof st) <= 0) continue;
        g_snprintf(p, sizeof p, "/proc/self/task/%d/wchan", t);
        if (rec_file(p, wc, sizeof wc) < 0) wc[0] = 0;
        REC_LINE("[thread] %s in %s", st, wc[0] ? wc : "?");
    }
}

static void s1h_write(void);

static struct { unsigned n; int64_t at; int stuck; } rec_p;
static void rec_pulse(unsigned n, int64_t now)
{
    static int told;
    if (n != rec_p.n) {
        if (rec_p.stuck) REC_LINE("the picture: going again after %ld ms", (long)(now - rec_p.at));
        rec_p.n = n; rec_p.at = now; rec_p.stuck = 0;
    } else if (n && !rec_p.stuck && now - rec_p.at >= STUCK_MS) {
        rec_p.stuck = 1;
        rec_beats(60000);
        if (told++ < 20) { REC_LINE("STUCK: the picture stopped %ld ms ago", (long)(now - rec_p.at)); rec_threads(); }
    }
}

static void rec_watch_step(void)
{
    static int64_t beat, look, health;
    static unsigned bf, br;
    static int power;
    int64_t now = now_ms();
    int pl = S1_POWER_LOSS();
    rec_flush(0);
    if (pl != power) { power = pl; REC_LINE("the game's power-loss flag: %s", pl ? "UP, it cuts the lights and coils" : "down"); }
    rec_pulse(rec_frames, now);
    if (now - look >= 1000) { look = now; rec_kernel(rec_where); }
    if (rec_hot && (int32_t)(rec_hot - (uint32_t)now) < 0) rec_hot = 0;
    if (now - beat >= (rec_hot ? 1000 : 60000)) {
        beat = now;
        REC_LINE("[beat] pictures +%u, switch changes +%u, picture %s, power loss %d, lines lost %u", rec_frames - bf, rec_reads - br,
                 rec_lit < 0 ? "?" : rec_lit ? "lit" : "dark", power, rec_lost);
        bf = rec_frames; br = rec_reads;
    }
    if (!health) health = now;
    if (now - health >= 60000) { health = now; s1h_write(); }
}

static void *rec_watch(void *arg)
{
    struct ts t = { 0, 100000000 };
    (void)arg;
    for (;;) { rec_watch_step(); g_nanosleep(&t, 0); }
    return 0;
}

static void rec_start(void)
{
    long attr[32], id = 0;
    int prio[4] = { REC_PRIO, 0, 0, 0 }, r;
    if (s1_where() <= 0 || rec_watching) return;
    rec_watching = 1;
    rec_beats(30000);
    memset(attr, 0, sizeof attr);
    g_attr_init(attr);
    g_attr_inherit(attr, 1 /* PTHREAD_EXPLICIT_SCHED */);
    g_attr_policy(attr, 2 /* SCHED_RR */);
    g_attr_param(attr, prio);
    r = g_thread(&id, attr, rec_watch, 0);
    if (r) r = g_thread(&id, 0, rec_watch, 0);   /* no real-time priority to be had: an ordinary thread */
    if (r) rec_watching = 0;
}

static void rec_panel(const unsigned char *b, unsigned n)        /* a picture on its way to the panel */
{
    int lit = 0;
    for (unsigned i = 0; i < n && !lit; i++) lit = b[i] != 0;
    rec_lit = lit;
    rec_frames++;
}
#define NOW(...) do { SAY(__VA_ARGS__); rec_now(); } while (0)
#else
#define S1P(name) (DIR name)
#define NOW(...) SAY(__VA_ARGS__)
#endif
