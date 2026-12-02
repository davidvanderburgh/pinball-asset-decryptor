/* PAD-1796: health numbers and the crash record on a JJP machine.
 *
 * The JJP twin of Spike's pad-rec (pad-rec.c).  A Spike recorder taps the board
 * bus; on JJP no hook can (the Sentinel envelope resolves libc itself, see
 * jjp_trace.c), so the same 2 ms thread that keeps the input trace reads what
 * the game read and wrote:
 *   switches  every Switch object's live state (+62), as the trace does;
 *   coils     every Coil object in the exported coil_table: +0x28 is what it is
 *             doing (0 off, 3 a pulse, 2 or 4 a duty-cycled hold), +36/+37 the
 *             OUT frame byte and bit the I/O board drives (swdump.py).  Off to
 *             anything else is one fire, a pulse or a hold.
 * Counts, and the ms in the files, run from the game's start (the recorder's).  Files, beside the trace in /jjpe/temp:
 *   pad_health.log  the numbers now: rewritten every 60 s, at each game over and
 *                   at a crash.  One [health] line, then a [sw] line for every
 *                   switch that moved and a [coil] line for every coil that fired.
 *   pad_crash.log   one [start] line each time the game starts, and one [crash]
 *                   block for each crash signal: which, from where, who sent it,
 *                   the game's state, the last switch edges.  Rotated at 256 KB.
 * Machine care's log copy takes both (/jjpe/temp/*.log*).
 * Included by jjp_trace.c; tests/test_jjp_input_trace.py runs it in the harness. */

#define HL_MAX_CO      256
#define HL_EVERY_MS    60000
#define HL_CRASH_ROT   (256L * 1024)

static void **hl_coils;                          /* coil_table */
static int hl_nco;
static uint8_t hl_co_now[HL_MAX_CO];
static uint32_t hl_co_pulses[HL_MAX_CO], hl_co_holds[HL_MAX_CO];
static long hl_co_ms[HL_MAX_CO];
static uint32_t hl_sw_on[TR_MAX_SW], hl_sw_off[TR_MAX_SW];
static long hl_sw_ms[TR_MAX_SW];
static char hl_path[600], hl_crash_path[600];
static long hl_start_ms = -1, hl_last_write;
static int hl_games, hl_balls, hl_was_in_ball, hl_starts, hl_old_crashes, hl_crashes;
static unsigned long hl_sw_total, hl_co_total;
static uint8_t hl_co_skip[HL_MAX_CO];           /* stepper motor drives: phases, not coils */
static void crashes_guard(void);                 /* jjpmodes.c: our crash handler back, if the game took it */
static tr_edge_t hl_last[16];                    /* the last edges, for a crash record */

/* the files sit beside the input trace (JJP_INPUT_TRACE_FILE moves all three) */
static void hl_paths(void)
{
    char d[512]; snprintf(d, sizeof d, "%s", tr_path);
    char *s = strrchr(d, '/');
    if (s) *s = 0; else snprintf(d, sizeof d, ".");
    snprintf(hl_path, sizeof hl_path, "%s/pad_health.log", d);
    snprintf(hl_crash_path, sizeof hl_crash_path, "%s/pad_crash.log", d);
}

static void hl_sw_edge(long ms, int i, int on)
{
    if (i < 0 || i >= TR_MAX_SW) return;
    if (on) hl_sw_on[i]++; else hl_sw_off[i]++;
    hl_sw_ms[i] = ms;
    tr_edge_t *e = &hl_last[hl_sw_total % 16];
    e->ms = ms; e->idx = (uint16_t)i; e->on = (uint8_t)on;
    hl_sw_total++;
}

static const char *hl_label(void *o)
{
    const char *n = o ? *(const char *const *)((const uint8_t *)o + 8) : NULL;
    return n && *n ? n : "?";
}

static void hl_stamp(char *b, size_t n)
{
    time_t t = time(NULL); struct tm tm;
    if (localtime_r(&t, &tm)) strftime(b, n, "%Y-%m-%d %H:%M:%S", &tm); else snprintf(b, n, "?");
}

static void hl_write(long ms)
{
    if (!hl_path[0]) return;
    char tmp[620]; snprintf(tmp, sizeof tmp, "%s.new", hl_path);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    struct rusage ru; double cpu = 0; long rss = 0;
    if (getrusage(RUSAGE_SELF, &ru) == 0) {
        cpu = ru.ru_utime.tv_sec + ru.ru_stime.tv_sec + (ru.ru_utime.tv_usec + ru.ru_stime.tv_usec) / 1e6;
        rss = ru.ru_maxrss;
    }
    char st[32]; hl_stamp(st, sizeof st);
    fprintf(f, "[health] %s %s %s pid %d, up %ld s, games %d, balls %d, switch edges %lu, coil fires %lu, "
               "starts %d, crashes %d (this run %d), cpu %.1f s, max rss %ld kB\n",
            st, tr_title, tr_ver, (int)getpid(), hl_start_ms >= 0 ? (ms - hl_start_ms) / 1000 : 0, hl_games, hl_balls,
            hl_sw_total, hl_co_total, hl_starts, hl_old_crashes + hl_crashes, hl_crashes, cpu, rss);
    for (int i = 0; i < tr_n && i < TR_MAX_SW; i++)
        if (hl_sw_on[i] || hl_sw_off[i])
            fprintf(f, "[sw] %d %s on %u off %u last %ld ms\n", i, tr_table && tr_table[i] ? hl_label(tr_table[i]) : "?",
                    hl_sw_on[i], hl_sw_off[i], hl_sw_ms[i] - hl_start_ms);
    for (int i = 0; i < hl_nco; i++)
        if (hl_co_pulses[i] || hl_co_holds[i]) {
            const uint8_t *o = hl_coils[i];
            fprintf(f, "[coil] %d %s byte %u bit 0x%02x pulses %u holds %u last %ld ms\n", i, hl_label(hl_coils[i]),
                    o ? o[36] : 0, o ? o[37] : 0, hl_co_pulses[i], hl_co_holds[i], hl_co_ms[i] - hl_start_ms);
        }
    fclose(f);
    rename(tmp, hl_path);
    hl_last_write = ms;
}

/* A stepper motor's drive lines step faster than a 2 ms look can follow, and they
 * move a motor, not a coil: they are left out of the coil counts. */
static void hl_classify(void)
{
    for (int i = 0; i < hl_nco; i++)
        hl_co_skip[i] = hl_coils[i] && strcasestr(hl_label(hl_coils[i]), "stepper") != NULL;
}

/* one sample, after the trace's: the coils, the ball count, the file now and then;
 * every 2 s our crash handler is checked (the game sets its own as it starts) */
static void hl_tick(long ms)
{
    static unsigned n;
    if (n++ % 1000 == 0) crashes_guard();
    if (hl_start_ms < 0) hl_start_ms = ms;
    for (int i = 0; i < hl_nco; i++) {
        if (hl_co_skip[i]) continue;
        const uint8_t *o = hl_coils[i];
        uint8_t v = o ? o[0x28] : 0;
        if (v != hl_co_now[i]) {
            if (!hl_co_now[i] && v) {
                if (v == 2 || v == 4) hl_co_holds[i]++; else hl_co_pulses[i]++;
                hl_co_ms[i] = ms; hl_co_total++;
            }
            hl_co_now[i] = v;
        }
    }
    int in_ball = tr_phase == 2 && tr_in_ball;
    if (in_ball && !hl_was_in_ball) hl_balls++;
    hl_was_in_ball = in_ball;
    if (ms - hl_last_write >= HL_EVERY_MS) hl_write(ms);
}

static void hl_game_start(void) { hl_games++; }

/* the run starts: its [start] line, and the starts and crashes before it */
static void hl_setup(void)
{
    hl_paths();
    void *t = sym("coil_table");
    const ElfW(Sym) *es = NULL; Dl_info di;
    if (t && dladdr1(t, &di, (void **)&es, RTLD_DL_SYMENT) && es && es->st_size) {
        hl_coils = (void **)t;
        hl_nco = (int)(es->st_size / sizeof(void *));
        if (hl_nco > HL_MAX_CO) hl_nco = HL_MAX_CO;
    }
    hl_classify();
    for (int i = 0; i < hl_nco; i++) hl_co_now[i] = hl_coils[i] ? ((const uint8_t *)hl_coils[i])[0x28] : 0;
    FILE *f = fopen(hl_crash_path, "r");
    long size = 0;
    if (f) {
        char line[256];
        while (fgets(line, sizeof line, f)) {
            if (!strncmp(line, "[start]", 7)) hl_starts++;
            else if (!strncmp(line, "[crash]", 7)) hl_old_crashes++;
        }
        size = ftell(f);
        fclose(f);
    }
    if (size > HL_CRASH_ROT) {
        char old[620]; snprintf(old, sizeof old, "%s.1", hl_crash_path);
        rename(hl_crash_path, old);
    }
    hl_starts++;
    if ((f = fopen(hl_crash_path, "a"))) {
        char st[32]; hl_stamp(st, sizeof st);
        fprintf(f, "[start] %s %s %s pid %d, start %d\n", st, tr_title, tr_ver, (int)getpid(), hl_starts);
        fclose(f);
    }
    lg("health: counts to %s, crash records to %s (%d switches, %d coils)", hl_path, hl_crash_path, tr_n, hl_nco);
}

static const char *hl_signame(int sig)
{
    switch (sig) {
    case SIGSEGV: return "SIGSEGV"; case SIGBUS: return "SIGBUS"; case SIGILL: return "SIGILL";
    case SIGFPE: return "SIGFPE"; case SIGABRT: return "SIGABRT";
    }
    return "a signal";
}

/* A crash signal: its record, then the numbers as they stood.  From the signal
 * handler (as jjpmodes' log is): the game is going down, or its handler decides. */
static void hl_crash(int sig, const siginfo_t *si, const void *pc, const char *where, unsigned long off)
{
    hl_crashes++;
    if (!hl_crash_path[0]) return;
    FILE *f = fopen(hl_crash_path, "a");
    if (!f) return;
    char st[32]; hl_stamp(st, sizeof st);
    long ms = now_ms();
    int sent = si && si->si_code <= 0, self = sent && si->si_pid == getpid();
    fprintf(f, "[crash] %s %s %s pid %d: %s, up %ld s\n", st, tr_title, tr_ver, (int)getpid(), hl_signame(sig),
            hl_start_ms >= 0 ? (ms - hl_start_ms) / 1000 : 0);
    if (self) fprintf(f, "  the game stopped itself on purpose (abort or a failed check)\n");
    else if (sent) fprintf(f, "  sent by another program, pid %d\n", (int)si->si_pid);
    else fprintf(f, "  a fault in the game: address %p, at %p (%s+%#lx)\n", si ? si->si_addr : NULL, pc, where, off);
    int stv = tr_state ? tr_state() : -1;
    fprintf(f, "  game state %d, %s, game %d of this run, ball %d\n", stv,
            tr_phase == 2 ? (tr_in_ball ? "ball in play" : "in a game, no ball in play") : "no game", hl_games, hl_balls);
    unsigned long k = hl_sw_total > 16 ? hl_sw_total - 16 : 0;
    fprintf(f, "  last switch edges:");
    for (; k < hl_sw_total; k++) {
        tr_edge_t *e = &hl_last[k % 16];
        fprintf(f, " %ld %c%s", e->ms - hl_start_ms, e->on ? '+' : '-', tr_table && e->idx < tr_n ? hl_label(tr_table[e->idx]) : "?");
    }
    fprintf(f, "\n");
    fclose(f);
    hl_write(ms);
}

/* the game's own handler returned: it lives on */
static void hl_went_on(int sig)
{
    FILE *f = hl_crash_path[0] ? fopen(hl_crash_path, "a") : NULL;
    if (f) { fprintf(f, "  afterwards: the game's own handler returned and the game went on\n"); fclose(f); }
    lg("health: the game lived through the %s and went on", hl_signame(sig));
}
