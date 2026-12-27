/* pbtrace.h - PAD-2376: the input trace on a Pinball Brothers machine.
 *
 * Every switch edge of every game goes to $PADVM_DIR/pad_input_trace, so a game played on the machine can be played
 * again in the emulator (Emulate tab, "Replay a machine's game"). The lines are the ones every maker's mode runtime
 * writes (padmodes_proc.py's Trace, jjp_emu/jjp_trace.c); core/machine_replay.py reads them:
 *
 *   [trace] <ms> ms game N start at <unix> - <game> <version>, switches 0..255, pb <fast|io>
 *   [swstate] <ms> ms closed a,b,...        the switches made as the game starts
 *   [sw] <ms> ms +<n>h | -<n>h              a switch made / open, the board's own number
 *   [mode] <ms> ms <line>                   what the custom modes logged
 *   [score] <ms> ms player P <score>        with PAD_TRACE_SCORES=1: a video of a replay asks for them
 *   [trace] <ms> ms ball_end N player P scores a b c d
 *   [trace] <ms> ms game N over scores a b c d
 *
 * HOW. The edges are padvm_health.h's, which reads both boards (a FAST Neuron's lines, PB's own frames) and knows a
 * switch's level before its first edge. A game's start, balls and end are the rules' own bytes, read in pm_tick.
 * The game folder's nvram is copied to $PADVM_DIR/pad_game_settings at each start: a replay plays on those settings.
 *
 * Off with a file named no_input_trace in $PADVM_DIR. Included by pbmodes.h; needs `tracegame` in padmodes.cfg.
 * tests/test_pad2376_pb_trace.py builds it alone. */
#include <sys/stat.h>

#define PBT_LEAD_MS 15000                                          /* edges before the start kept as its lead */
#define PBT_LEAD    2048
#define PBT_FLUSH   2000
#define PBT_ROTATE  (2L * 1024 * 1024)

static struct {
    int on, in_game, games, balls, say_scores;
    char dir[600], path[640], game[80];                            /* "predator 1.0.1" */
    const char *board;
    FILE *f;
    struct { long ms; short sw; char on; } lead[PBT_LEAD];
    unsigned h, n;                                                 /* the lead: oldest at h */
    long flushed, sc[4];
    int bo, t, up, bu, pf, played, out;                            /* the ball: as last seen, on the playfield, its end told */
    int beat; long beat_at, beat_sum; double beat_sq;              /* PAD_SPEED: the replay clock's block */
} PT = { .beat = -1 };
static pthread_mutex_t pbt_mx = PTHREAD_MUTEX_INITIALIZER;

static long pbt_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000L + t.tv_nsec / 1000000L;
}

static void pbt_flush(void) { if (PT.f) fflush(PT.f); PT.flushed = pbt_ms(); }

/* padvm_health.h: a switch changed */
static void pbt_edge(int sw, int on)
{
    if (!PT.on) return;
    long ms = pbt_ms();
    pthread_mutex_lock(&pbt_mx);
    if (PT.in_game) {
        if (PT.f) fprintf(PT.f, "[sw] %ld ms %c%dh\n", ms, on ? '+' : '-', sw);
    } else {
        while (PT.n && (PT.n == PBT_LEAD || ms - PT.lead[PT.h].ms > PBT_LEAD_MS)) { PT.h = (PT.h + 1) % PBT_LEAD; PT.n--; }
        unsigned k = (PT.h + PT.n++) % PBT_LEAD;
        PT.lead[k].ms = ms; PT.lead[k].sw = (short)sw; PT.lead[k].on = (char)on;
    }
    pthread_mutex_unlock(&pbt_mx);
}

/* padvm_play.h: a line for the log */
static void pbt_line(const char *line)
{
    if (!PT.on || !PT.in_game) return;
    long ms = pbt_ms();
    pthread_mutex_lock(&pbt_mx);
    if (PT.f) fprintf(PT.f, "[mode] %ld ms %s\n", ms, line);
    pthread_mutex_unlock(&pbt_mx);
}

static int pbt_copy(const char *from, const char *to)
{
    char b[16384];
    size_t n;
    int ok = 1;
    FILE *i = fopen(from, "rb"), *o = i ? fopen(to, "wb") : NULL;
    if (o) while ((n = fread(b, 1, sizeof b, i)) > 0) if (fwrite(b, 1, n, o) != n) { ok = 0; break; }
    if (o && fclose(o)) ok = 0;
    if (i) fclose(i);
    return o && ok;
}

/* the settings as this game found them, on a thread of its own: the game waits for no disk */
static void *pbt_settings(void *u)
{
    char to[700], a[1000], b[1000];
    (void)u;
    snprintf(to, sizeof to, "%s/pad_game_settings", PT.dir); mkdir(to, 0777);
    snprintf(to, sizeof to, "%s/pad_game_settings/nvram", PT.dir); mkdir(to, 0777);
    DIR *d = opendir(to);                                          /* the last game's go first */
    struct dirent *e;
    while (d && (e = readdir(d))) if (e->d_name[0] != '.') { snprintf(a, sizeof a, "%s/%s", to, e->d_name); remove(a); }
    if (d) closedir(d);
    if (!(d = opendir("nvram"))) return NULL;                      /* the game runs in its own folder */
    while ((e = readdir(d))) {
        struct stat st;
        snprintf(a, sizeof a, "nvram/%s", e->d_name);
        snprintf(b, sizeof b, "%s/%s", to, e->d_name);
        if (!stat(a, &st) && S_ISREG(st.st_mode)) pbt_copy(a, b);
    }
    closedir(d);
    return NULL;
}

static void pbt_scores(const char *what)
{
    if (PT.f) fprintf(PT.f, "[trace] %ld ms %s scores %ld %ld %ld %ld\n", pbt_ms(), what, PT.sc[0], PT.sc[1], PT.sc[2], PT.sc[3]);
    pbt_flush();
}

static void pbt_start(void)
{
    char s[300];
    struct stat st;
    long ms = pbt_ms();
    pthread_mutex_lock(&pbt_mx);
    if (!PT.f) PT.f = fopen(PT.path, "a");                         /* the size counts what is there from last time */
    if (PT.f && !fstat(fileno(PT.f), &st) && st.st_size > PBT_ROTATE) {     /* the last games, in 4 MB */
        fclose(PT.f); PT.f = NULL;
        snprintf(s, sizeof s, ".1");
        char old[660]; snprintf(old, sizeof old, "%s%s", PT.path, s);
        rename(PT.path, old);
    }
    if (!PT.f) PT.f = fopen(PT.path, "a");
    PT.games++; PT.balls = 0; PT.in_game = 1; PT.played = PT.out = 0;
    memset(PT.sc, 0, sizeof PT.sc);
    if (PT.f) {
        for (; PT.n; PT.h = (PT.h + 1) % PBT_LEAD, PT.n--)
            if (ms - PT.lead[PT.h].ms <= PBT_LEAD_MS)
                fprintf(PT.f, "[sw] %ld ms %c%dh\n", PT.lead[PT.h].ms, PT.lead[PT.h].on ? '+' : '-', PT.lead[PT.h].sw);
        fprintf(PT.f, "[trace] %ld ms game %d start at %ld - %s, switches 0..255, pb %s\n[swstate] %ld ms closed ",
                ms, PT.games, (long)time(NULL), PT.game, PT.board, ms);
        for (int i = 0, any = 0; i < 256; i++) if (ph_level(i)) fprintf(PT.f, "%s%d", any++ ? "," : "", i);
        fputc('\n', PT.f);
    }
    PT.n = 0;
    pbt_flush();
    pthread_mutex_unlock(&pbt_mx);
    pthread_t th;
    if (!pthread_create(&th, NULL, pbt_settings, NULL)) pthread_detach(th);
}

/* how far apart the passes of the game's loop are, in ms of its own time, for a replay's feeder to slow a game that
 * can't keep up: padmodes_proc.py's Beat */
static void pbt_beat(void)
{
    if (PT.beat < 0) return;
    long ms = pbt_ms(), gap = PT.beat_at ? ms - PT.beat_at : 0;
    PT.beat_at = ms;
    if (gap <= 0) return;
    PT.beat_sum += gap; PT.beat_sq += (double)gap * gap;
    if (PT.beat_sum < 500) return;
    uint32_t v = (uint32_t)(PT.beat_sq / PT.beat_sum);
    if (pwrite(PT.beat, &v, 4, 16) != 4) { close(PT.beat); PT.beat = -1; }
    PT.beat_sum = 0; PT.beat_sq = 0;
}

/* each pass of the rules (pm_tick): in a game, tilted, in the bonus, the player and ball up, on the playfield */
static void pbt_tick(int g, int t, int bo, int up, int bu, int pf, long (*score)(int))
{
    pbt_beat();
    if (!PT.on) return;
    if (g && !PT.in_game) { pbt_start(); PT.up = up; PT.bu = bu; PT.bo = PT.t = PT.pf = 0; }
    if (!PT.in_game) return;
    int next = up != PT.up || bu != PT.bu;
    pthread_mutex_lock(&pbt_mx);
    if (g || !PT.out)                                              /* the scores stay up after the last ball */
        for (int p = 0; p < 4; p++) {
            long v = score(p + 1);
            if (v != PT.sc[p] && PT.say_scores && PT.f) fprintf(PT.f, "[score] %ld ms player %d %ld\n", pbt_ms(), p + 1, v);
            PT.sc[p] = v;
        }
    if (((PT.bo && !bo) || (PT.t && !t) || next || !g) && PT.played && !PT.out) {
        char w[64];
        snprintf(w, sizeof w, "ball_end %d player %d", ++PT.balls, PT.up);
        PT.out = 1;
        pbt_scores(w);
    }
    if (next) PT.played = PT.out = 0;
    if (bo || t) PT.played = 1;                                    /* a ball the playfield never saw ends too */
    if (pf && !PT.pf) { PT.played = 1; PT.out = 0; }               /* the same ball again: an extra ball */
    PT.bo = bo; PT.t = t; PT.up = up; PT.bu = bu; PT.pf = pf;
    if (!g) {
        char w[64];
        snprintf(w, sizeof w, "game %d over", PT.games);
        pbt_scores(w);
        PT.in_game = 0;
    } else if (pbt_ms() - PT.flushed >= PBT_FLUSH) pbt_flush();     /* switched off mid-ball: all but the last 2 s */
    pthread_mutex_unlock(&pbt_mx);
}

/* `tracegame <game> <version>` of padmodes.cfg */
static void pbt_init(const char *dir, const char *board)
{
    char p[700];
    const char *b = getenv("PAD_SPEED"), *s = getenv("PAD_TRACE_SCORES");
    if (b && *b) PT.beat = open(b, O_RDWR | O_CLOEXEC);
    PT.say_scores = s && !strcmp(s, "1");
    if (!dir || !*dir || !PT.game[0]) return;
    snprintf(PT.dir, sizeof PT.dir, "%s", dir);
    snprintf(PT.path, sizeof PT.path, "%s/pad_input_trace", dir);
    snprintf(p, sizeof p, "%s/no_input_trace", dir);
    if (!access(p, F_OK)) { say("input trace: off (no_input_trace)"); return; }
    PT.board = board;
    ph_edge_also = pbt_edge;
    say_also = pbt_line;
    PT.on = 1;
    say("input trace: %s records each game (%s)", PT.path, PT.game);
}
