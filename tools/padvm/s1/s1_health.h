/* s1_health.h - the machine's health counts and crash record on a Spike 1 game (PAD-1796), inside padvm_s1.c.
 *
 * The same two files as padvm_health.h writes on the other makers, beside padvm/padvm.log (on a real card, /dump/padvm/: s1_rec.h):
 *
 *   padvm/pad_health.log   every 60 s, whole: a [health] line, then a [sw] line per switch that changed and a
 *                          [coil] line per coil the game fired. A switch is node * 64 + index (the switch map's
 *                          "node,index"); a coil is (node << 8) | index in hex, so 902 is node 9's coil 2.
 *   padvm/pad_crash.log    a [crash] record per fault or fatal signal, kept across runs.
 *
 * Freestanding like padvm_s1.c: every outside call is the game program's own (s1grow.py links them by name), and the
 * counts ride calls the game already makes:
 *
 *   switches   the switch bytes sys_node_board_device_switch_update_inputs hands on (s1h_inputs, before the play's
 *              buttons are hidden from the game: what the switches really did)
 *   coils      NODEBUS_TransferMessage, every request to the node boards (s1h_tx): command 0x40 with its whole
 *              setting is a pulse, or a hold when it has a hold power and no end; 0x40 with the coil alone fires it
 *              on the setting it was given. The same reading as the rig's own wire (tools/spike1_emu/nodebus.py).
 *   time       the display thread's every frame (s1h_tick): the crash handler kept in front of the game's every
 *              2 s, the file every 60 s.
 *
 * The node boards' own flipper and sling fires never cross the wire, so they are not counted here.
 * Needs DIR, say / SAY, now_ms, g_open / g_read / g_write / g_close / g_snprintf, memset and the O_ flags first.
 */

extern int g_sigaction(int sig, const void *sa, void *old) __asm__("sigaction");
extern int g_getpid(void) __asm__("getpid");
extern int g_raise(int sig) __asm__("raise");
extern int g_rename(const char *a, const char *b) __asm__("rename");
extern long g_time(long *t) __asm__("time");
extern void *g_localtime_r(const long *t, void *tm) __asm__("localtime_r");
extern int g_mutex_lock(void *m) __asm__("pthread_mutex_lock");
extern int g_mutex_unlock(void *m) __asm__("pthread_mutex_unlock");

#ifndef S1P
#define S1P(name) (DIR name)             /* where the files are; s1_rec.h has the real card's place */
#endif
#define S1H_EVERY_MS 60000
#define S1H_NSW (16 * 64)
#define S1H_NDRV (16 * 64)
#define S1H_SA_SIGINFO 4

/* glibc's struct sigaction: the handler, a 1024-bit mask, the flags, the restorer */
struct s1h_sa { void *h; uint32_t mask[32]; int flags; void *restorer; };

static long s1h_mx[16];                         /* the game's pthread mutex, zeroed: PTHREAD_MUTEX_INITIALIZER */
static uint32_t s1h_on[S1H_NSW], s1h_off[S1H_NSW], s1h_pulses[S1H_NDRV], s1h_holds[S1H_NDRV];
static long s1h_sw_t[S1H_NSW], s1h_drv_t[S1H_NDRV];
static struct { long t; int sw, on; } s1h_last[16];
static unsigned long s1h_sw_total, s1h_fire_total;
static int s1h_starts, s1h_crashes, s1h_old_crashes;
static int64_t s1h_t0 = -1, s1h_last_write, s1h_last_hook;
static struct s1h_sa s1h_game_sa[32];
static const int s1h_sigs[] = { 11, 7, 4, 8, 6 };   /* SIGSEGV, SIGBUS, SIGILL, SIGFPE, SIGABRT */
static char s1h_b[256];

static long s1h_up_ms(void) { return s1h_t0 < 0 ? 0 : (long)(now_ms() - s1h_t0); }

/* a node's switch bytes (active low) against what it had: an edge for every bit that changed */
static void s1h_inputs(int node, const unsigned char *was, const unsigned char *b, int seen)
{
    if (s1h_t0 < 0 || !seen || node < 0 || node >= 16) return;
    long t = s1h_up_ms();
    g_mutex_lock(s1h_mx);
    for (int i = 0; i < 8; i++) {
        unsigned d = (unsigned)(was[i] ^ b[i]);
        for (int k = 0; d && k < 8; k++)
            if (d >> k & 1) {
                int sw = node * 64 + i * 8 + k, on = !(b[i] >> k & 1);
                if (on) s1h_on[sw]++; else s1h_off[sw]++;
                s1h_sw_t[sw] = t;
                s1h_last[s1h_sw_total % 16].t = t; s1h_last[s1h_sw_total % 16].sw = sw; s1h_last[s1h_sw_total % 16].on = on;
                s1h_sw_total++;
            }
    }
    g_mutex_unlock(s1h_mx);
}

/* a request to the node boards as the game hands it over: [0x80 | node][length][command, data...]; the length
 * counts the command and its data (TransferMessage adds the checksum the wire carries) */
static void s1h_tx(const unsigned char *tx)
{
    if (s1h_t0 < 0 || !tx || !(tx[0] & 0x80)) return;
    int node = tx[0] & 0x7F, n = tx[1] - 1;                  /* the data's length */
    const unsigned char *d = tx + 3;
    if (node >= 16 || n < 1 || tx[2] != 0x40 || d[0] >= 64) return;
    int hold;
    if (n >= 9) hold = d[4] && !(d[5] | d[6] << 8);          /* a hold power and no end: held until let go */
    else if (n == 1) hold = 0;                               /* fired on the setting it was given */
    else return;
    int c = node * 64 + d[0];
    g_mutex_lock(s1h_mx);
    if (hold) s1h_holds[c]++; else s1h_pulses[c]++;
    s1h_drv_t[c] = s1h_up_ms();
    s1h_fire_total++;
    g_mutex_unlock(s1h_mx);
}

/* struct tm: sec, min, hour, mday, mon, year, ... (the game has no strftime) */
static void s1h_stamp(char *b, unsigned n)
{
    long t = g_time(0);
    int tm[16];
    if (g_localtime_r(&t, tm)) g_snprintf(b, n, "%04d-%02d-%02d %02d:%02d:%02d", tm[5] + 1900, tm[4] + 1, tm[3], tm[2], tm[1], tm[0]);
    else g_snprintf(b, n, "?");
}

/* the process's peak memory in kB (VmHWM in /proc/self/status; the game has no getrusage) */
static long s1h_rss_kb(void)
{
    char b[1536];
    int fd = g_open("/proc/self/status", O_RDONLY), n = 0, r;
    if (fd < 0) return 0;
    while (n < (int)sizeof b - 1 && (r = g_read(fd, b + n, (unsigned)(sizeof b - 1 - n))) > 0) n += r;
    g_close(fd);
    b[n] = 0;
    for (int i = 0; i + 6 < n; i++)
        if ((i == 0 || b[i - 1] == '\n') && b[i] == 'V' && b[i + 1] == 'm' && b[i + 2] == 'H' && b[i + 3] == 'W' && b[i + 4] == 'M') {
            long v = 0;
            for (i += 6; i < n && b[i] != '\n'; i++) if (b[i] >= '0' && b[i] <= '9') v = v * 10 + (b[i] - '0');
            return v;
        }
    return 0;
}

static void s1h_put(int fd, int len) { if (len > 0) g_write(fd, s1h_b, (unsigned)(len < (int)sizeof s1h_b ? len : (int)sizeof s1h_b - 1)); }
#define S1H_PUT(fd, ...) s1h_put(fd, g_snprintf(s1h_b, sizeof s1h_b, __VA_ARGS__))

static void s1h_write(void)
{
    s1h_last_write = now_ms();           /* also when it cannot be written: the next try is a minute on, not a frame */
    int fd = g_open(S1P("pad_health.log.new"), O_WRONLY | O_CREAT | O_TRUNC, 0666);
    if (fd < 0) return;
    struct ts c = { 0, 0 };
    g_clock(2 /* CLOCK_PROCESS_CPUTIME_ID */, &c);
    long cpu10 = c.s * 10 + c.ns / 100000000, rss = s1h_rss_kb();
    char st[32]; s1h_stamp(st, sizeof st);
    S1H_PUT(fd, "[health] %s game pid %d, up %ld s, switch edges %lu, coil fires %lu, starts %d, crashes %d (this run %d), "
                "cpu %ld.%ld s, max rss %ld kB\n", st, g_getpid(), s1h_up_ms() / 1000, s1h_sw_total, s1h_fire_total,
            s1h_starts, s1h_old_crashes + s1h_crashes, s1h_crashes, cpu10 / 10, cpu10 % 10, rss);
    for (int i = 0; i < S1H_NSW; i++)
        if (s1h_on[i] || s1h_off[i])
            S1H_PUT(fd, "[sw] %d on %u off %u last %ld ms\n", i, (unsigned)s1h_on[i], (unsigned)s1h_off[i], s1h_sw_t[i]);
    for (int c = 0; c < S1H_NDRV; c++)
        if (s1h_pulses[c] || s1h_holds[c])
            S1H_PUT(fd, "[coil] %X pulses %u holds %u rule fires 0 (switch -1) last %ld ms\n", (c / 64) << 8 | (c % 64),
                    (unsigned)s1h_pulses[c], (unsigned)s1h_holds[c], s1h_drv_t[c]);
    g_close(fd);
    g_rename(S1P("pad_health.log.new"), S1P("pad_health.log"));
}

static const char *s1h_signame(int sig)
{
    switch (sig) { case 11: return "SIGSEGV"; case 7: return "SIGBUS"; case 4: return "SIGILL"; case 8: return "SIGFPE";
                   case 6: return "SIGABRT"; }
    return "a signal";
}

/* siginfo_t: signo, errno, code, then the sender's pid or the fault's address (8-aligned on a 64-bit build) */
static int s1h_si_code(const void *si) { return si ? ((const int *)si)[2] : 1; }
static unsigned long s1h_si_word(const void *si)
{
    if (!si) return 0;
    const char *u = (const char *)si + (sizeof(void *) == 8 ? 16 : 12);
    return sizeof(void *) == 8 ? (unsigned long)*(const unsigned long *)u : (unsigned long)*(const unsigned *)u;
}

static void s1h_crash_rec(int sig, const void *si, const void *uc)
{
    s1h_crashes++;
    int fd = g_open(S1P("pad_crash.log"), O_WRONLY | O_CREAT | O_APPEND, 0666);
    if (fd < 0) return;
    char st[32]; s1h_stamp(st, sizeof st);
    S1H_PUT(fd, "[crash] %s game pid %d: %s, up %ld s\n", st, g_getpid(), s1h_signame(sig), s1h_up_ms() / 1000);
    int sent = s1h_si_code(si) <= 0, pid = (int)(s1h_si_word(si) & 0xFFFFFFFFu);
    if (sent && pid == g_getpid()) S1H_PUT(fd, "  the game stopped itself on purpose (abort or a failed check)\n");
    else if (sent) S1H_PUT(fd, "  sent by another program, pid %d\n", pid);
    else {
        unsigned long pc = 0, lr = 0;
#if defined(__arm__)
        if (uc) { pc = ((const unsigned *)uc)[5 + 18]; lr = ((const unsigned *)uc)[5 + 17]; }   /* arm_pc, arm_lr */
#endif
        (void)uc;
        S1H_PUT(fd, "  a fault in the game: address %#lx, at %#lx (called from %#lx)\n", s1h_si_word(si), pc, lr);
    }
    S1H_PUT(fd, "  last switch edges:");
    for (unsigned long k = s1h_sw_total > 16 ? s1h_sw_total - 16 : 0; k < s1h_sw_total; k++)
        S1H_PUT(fd, " %ld %c%d", s1h_last[k % 16].t, s1h_last[k % 16].on ? '+' : '-', s1h_last[k % 16].sw);
    S1H_PUT(fd, "\n");
    g_close(fd);
    s1h_write();
}

static void s1h_on_crash(int sig, void *si, void *uc)
{
    s1h_crash_rec(sig, si, uc);
    struct s1h_sa *g = sig > 0 && sig < 32 ? &s1h_game_sa[sig] : 0;
    if (g && g->h && g->h != (void *)1) {                      /* the game's own handler: not SIG_DFL, not SIG_IGN */
        if (g->flags & S1H_SA_SIGINFO) ((void (*)(int, void *, void *))g->h)(sig, si, uc);
        else ((void (*)(int))g->h)(sig);
        int fd = g_open(S1P("pad_crash.log"), O_WRONLY | O_CREAT | O_APPEND, 0666);
        if (fd >= 0) { S1H_PUT(fd, "  afterwards: the game's own handler returned\n"); g_close(fd); }
        return;
    }
    struct s1h_sa d;
    memset(&d, 0, sizeof d);
    g_sigaction(sig, &d, 0);
    g_raise(sig);
}

static void s1h_hook(void)
{
    struct s1h_sa sa, old;
    memset(&sa, 0, sizeof sa);
    sa.h = (void *)s1h_on_crash; sa.flags = S1H_SA_SIGINFO;
    for (unsigned i = 0; i < sizeof s1h_sigs / sizeof *s1h_sigs; i++) {
        memset(&old, 0, sizeof old);
        if (g_sigaction(s1h_sigs[i], &sa, &old) == 0 && old.h != sa.h) s1h_game_sa[s1h_sigs[i]] = old;
    }
}

/* the crash records already in the file from earlier runs: a line that starts with '[' */
static int s1h_count_crashes(void)
{
    int fd = g_open(S1P("pad_crash.log"), O_RDONLY), n = 0, r, at_start = 1;
    char b[512];
    if (fd < 0) return 0;
    while ((r = g_read(fd, b, sizeof b)) > 0)
        for (int i = 0; i < r; i++) { if (at_start && b[i] == '[') n++; at_start = b[i] == '\n'; }
    g_close(fd);
    return n;
}

/* every frame, on the display thread */
static void s1h_tick(void)
{
    int64_t now = now_ms();
    if (s1h_t0 < 0) {
        s1h_old_crashes = s1h_count_crashes();
        s1h_t0 = s1h_last_write = s1h_last_hook = now;
        s1h_hook();
#if S1_REC
        rec_start();
#endif
        SAY("health: counting switches and coils, crash records on (%d from before)", s1h_old_crashes);
        return;
    }
    if (now - s1h_last_hook >= 2000) {
        s1h_last_hook = now;
        struct s1h_sa cur;
        memset(&cur, 0, sizeof cur);
        if (g_sigaction(11, 0, &cur) == 0 && cur.h != (void *)s1h_on_crash) {
            s1h_hook();
            say("health: our crash handler is back in front of the game's");
        }
    }
#if S1_REC
    if (rec_watching) return;                    /* the watcher writes the file: this thread draws the picture */
#endif
    if (now - s1h_last_write >= S1H_EVERY_MS) {
        g_mutex_lock(s1h_mx);
        s1h_write();
        g_mutex_unlock(s1h_mx);
    }
}
