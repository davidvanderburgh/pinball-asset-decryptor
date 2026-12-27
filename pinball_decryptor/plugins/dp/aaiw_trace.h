/* aaiw_trace.h - PAD-2543: the input trace on Alice's Adventures in Wonderland, and its copy on a USB stick.
 *
 * Every switch edge of every game goes to /opt/pad_logs/pad_input_trace, so a game played on the machine can be played
 * again in the emulator (Emulate tab, "Replay a machine's game").  The lines are the ones every maker's mode runtime
 * writes (padmodes_proc.py's Trace, padvm/pbtrace.h); core/machine_replay.py reads them:
 *
 *   [trace] <ms> ms game N start at <unix> - aaiw 1.05, switches 0..255, dp rules
 *   [swstate] <ms> ms closed a,b,...        the switches closed as the game starts
 *   [rand] <ms> ms seed N                   the number this game's luck comes from
 *   [sw] <ms> ms +<n>h | -<n>h              a switch closes / opens, the P-ROC's own number
 *   [mode] <ms> ms <line>                   what the custom modes logged; "game event ..." as the game does things
 *   [score] <ms> ms player P <score>        with PAD_TRACE_SCORES=1: a video of a replay asks for them
 *   [trace] <ms> ms ball_end N player P scores a b c d
 *   [trace] <ms> ms game N over scores a b c d
 *
 * LUCK.  The rules draw from std::random_device, which nothing can play again.  In a recorded game the draws come from
 * one number instead, itself drawn from random_device as the game starts: as random as before for the player, and the
 * same again when a replay is given that number (PAD_REPLAY_SEED).  The game's rules run as threads, so each place in the
 * program that draws has its own row of numbers: two rules that change places in time still draw what they drew.
 *
 * THE STICK.  After a game, or when a stick goes in between games, the files go to its pad_logs folder.  The stick is
 * where the game's own update.sh looks for one (/dev/sdb1), mounted out of its way and only for the copy.
 *
 * Off with a file named no_input_trace in /opt/pad_logs.  Included by padrules_aaiw.c, which says what the game does;
 * tests/test_pad2543_aaiw_trace.py builds it alone. */
#include <dirent.h>
#include <spawn.h>
#include <stdarg.h>
#include <sys/sysmacros.h>
#include <sys/wait.h>

#define AT_LEAD_MS 15000                 /* edges before the start kept as its lead */
#define AT_LEAD    2048
#define AT_FLUSH   2000
#define AT_ROTATE  (2L * 1024 * 1024)
#define AT_SITES   64
#define AT_NSW     256

#ifndef AT_STICK
#define AT_STICK "/dev/sdb1"
#endif

/* what the game is doing, for at_tick */
struct at_now {
    int in_game;                         /* 0 attract, match, game over */
    int plunge, in_play, closing;        /* the ball waits in the lane; is played; is being counted up (bonus, tilt) */
    int up, ball;                        /* the player (1..), the ball */
    uint64_t score[4];
};

static struct {
    int on, in_game, games, balls, say_scores;
    char dir[200], path[260], title[60];
    const char *settings, *log;          /* the game's settings folder, the rules' log */
    FILE *f;
    struct { long ms; short sw; char on; } lead[AT_LEAD];
    unsigned h, n;                       /* the lead: oldest at h */
    signed char level[AT_NSW];           /* -1 not seen yet */
    long flushed;
    uint64_t sc[4];
    int plunge, played, closing, up, ball;
    int beat; long beat_at, beat_sum; double beat_sq;         /* PAD_SPEED: the replay clock's block */
} AT = { .beat = -1 };
static pthread_mutex_t at_mx = PTHREAD_MUTEX_INITIALIZER;

static long at_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000L + t.tv_nsec / 1000000L;
}

static void at_flush(void) { if (AT.f) fflush(AT.f); AT.flushed = at_ms(); }

/* ------------------------------------------------------------------ luck -- */

static struct {
    int live, given;                     /* a game's own row of numbers is in use; a replay gave the number */
    uint64_t seed, seed_given;
    struct { uint64_t site, n; } at[AT_SITES];
} AL;
static pthread_mutex_t al_mx = PTHREAD_MUTEX_INITIALIZER;

static uint64_t al_mix(uint64_t z)       /* splitmix64 */
{
    z += 0x9e3779b97f4a7c15ull;
    z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ull;
    z = (z ^ (z >> 27)) * 0x94d049bb133111ebull;
    return z ^ (z >> 31);
}

/* A game starts with its first draw or its first tick, whichever thread is first.  *fresh* is a real random number. */
static void al_game(int in_game, uint32_t fresh)
{
    if (in_game && !AL.live) {
        memset(AL.at, 0, sizeof AL.at);
        AL.seed = AL.given ? AL.seed_given : fresh;
        AL.live = 1;
    } else if (!in_game) AL.live = 0;
}

/* one draw of 32 bits from the place *site* of the program; *real* is what random_device said */
static uint32_t at_luck(int in_game, uint64_t site, uint32_t real)
{
    unsigned k, i;
    uint64_t n;
    if (!AT.on) return real;
    pthread_mutex_lock(&al_mx);
    al_game(in_game, real);
    if (!AL.live) { pthread_mutex_unlock(&al_mx); return real; }
    for (i = 0, k = (unsigned)(site % AT_SITES); i < AT_SITES - 1 && AL.at[k].site && AL.at[k].site != site; i++)
        k = (k + 1) % AT_SITES;
    AL.at[k].site = site;
    n = AL.at[k].n++;
    pthread_mutex_unlock(&al_mx);
    return (uint32_t)(al_mix(al_mix(AL.seed ^ (site << 32)) + n) >> 32);
}

/* ------------------------------------------------------------------ the lines -- */

/* a switch's level, as often as the host reads it: a change is an edge */
static void at_switch(int sw, int on)
{
    long ms;
    if (!AT.on || sw < 0 || sw >= AT_NSW || AT.level[sw] == on) return;
    if (AT.level[sw] < 0) { AT.level[sw] = (signed char)on; return; }
    AT.level[sw] = (signed char)on;
    ms = at_ms();
    pthread_mutex_lock(&at_mx);
    if (AT.in_game) {
        if (AT.f) fprintf(AT.f, "[sw] %ld ms %c%dh\n", ms, on ? '+' : '-', sw);
    } else {
        unsigned k;
        while (AT.n && (AT.n == AT_LEAD || ms - AT.lead[AT.h].ms > AT_LEAD_MS)) { AT.h = (AT.h + 1) % AT_LEAD; AT.n--; }
        k = (AT.h + AT.n++) % AT_LEAD;
        AT.lead[k].ms = ms; AT.lead[k].sw = (short)sw; AT.lead[k].on = (char)on;
    }
    pthread_mutex_unlock(&at_mx);
}

/* a line the custom modes logged */
static void at_line(const char *line)
{
    if (!AT.on || !AT.in_game) return;
    pthread_mutex_lock(&at_mx);
    if (AT.f) fprintf(AT.f, "[mode] %ld ms %s\n", at_ms(), line);
    pthread_mutex_unlock(&at_mx);
}

/* The game does something the ball then answers.  Written at once: a replay waits for its own game to say the same. */
static void at_event(const char *what)
{
    if (AT.f) fprintf(AT.f, "[mode] %ld ms game event %s\n", at_ms(), what);
    at_flush();
}

/* a coil that sends a ball on fires, in any of the game's threads */
static void at_kick(const char *coil)
{
    pthread_mutex_lock(&at_mx);
    if (AT.in_game) at_event(coil);
    pthread_mutex_unlock(&at_mx);
}

/* the same bytes there already: a file is only written when it changed (the machine's disk keeps no journal) */
static int at_same(const char *a, const char *b)
{
    char x[4096], y[4096];
    int same = 0;
    FILE *i = fopen(a, "rbe"), *o = i ? fopen(b, "rbe") : 0;
    while (o) {
        size_t n = fread(x, 1, sizeof x, i), m = fread(y, 1, sizeof y, o);
        if (n != m || memcmp(x, y, n)) break;
        if (n < sizeof x) { same = 1; break; }
    }
    if (o) fclose(o);
    if (i) fclose(i);
    return same;
}

static int at_copy(const char *from, const char *to)
{
    char b[4096];
    size_t n;
    int ok = 1;
    FILE *i = fopen(from, "rbe"), *o = i ? fopen(to, "wbe") : 0;
    if (o) while ((n = fread(b, 1, sizeof b, i)) > 0) if (fwrite(b, 1, n, o) != n) { ok = 0; break; }
    if (o && fclose(o)) ok = 0;
    if (i) fclose(i);
    return o && ok;
}

/* the settings as this game found them, on a thread of its own: the game waits for no disk */
static void *at_settings(void *unused)
{
    char to[300], a[600], b[600];
    struct dirent *e;
    struct stat st;
    DIR *d;
    (void)unused;
    snprintf(to, sizeof to, "%s/settings", AT.dir); mkdir(to, 0755);
    snprintf(to, sizeof to, "%s/settings/eeprom", AT.dir); mkdir(to, 0755);
    for (d = opendir(to); d && (e = readdir(d)); ) {          /* one the game no longer has goes */
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        snprintf(a, sizeof a, "%s/%s", AT.settings, e->d_name);
        snprintf(b, sizeof b, "%s/%s", to, e->d_name);
        if (stat(a, &st)) remove(b);
    }
    if (d) closedir(d);
    for (d = opendir(AT.settings); d && (e = readdir(d)); ) {
        snprintf(a, sizeof a, "%s/%s", AT.settings, e->d_name);
        snprintf(b, sizeof b, "%s/%s", to, e->d_name);
        if (!stat(a, &st) && S_ISREG(st.st_mode) && !at_same(a, b)) at_copy(a, b);
    }
    if (d) closedir(d);
    return 0;
}

static void at_thread(void *(*run)(void *))
{
    pthread_t th;
    if (!pthread_create(&th, 0, run, 0)) pthread_detach(th);
}

static void at_scores(const char *what)
{
    if (AT.f)
        fprintf(AT.f, "[trace] %ld ms %s scores %llu %llu %llu %llu\n", at_ms(), what, (unsigned long long)AT.sc[0],
                (unsigned long long)AT.sc[1], (unsigned long long)AT.sc[2], (unsigned long long)AT.sc[3]);
    at_flush();
}

/* ------------------------------------------------------------------ the stick -- */

static int at_stick_busy, at_stick_told;                     /* told: 1 the files are on it, for the host's panel */

/* 0 nothing there, 1 a stick, -1 it is the disk the game runs from */
static int at_stick(void)
{
    struct stat s, root;
    if (stat(AT_STICK, &s) || !S_ISBLK(s.st_mode)) return 0;
    if (!stat("/", &root) && major(root.st_dev) == major(s.st_rdev) && minor(root.st_dev) / 16 == minor(s.st_rdev) / 16) return -1;
    return 1;
}

static void at_say(const char *fmt, ...);

static void *at_to_stick(void *unused)
{
    /* $1 the stick, $2 our folder, $3 the rules' log, $4 title, $5 version */
    static const char sh[] =
        "M=/tmp/pad_stick; grep -q \"^$1 \" /proc/mounts && exit 3; mkdir -p $M || exit 4; "
        "mount -o rw,nosuid,nodev,noexec \"$1\" $M 2>/dev/null || exit 5; D=$M/pad_logs; ok=6; "
        "if mkdir -p $D && cp -f \"$2/pad_input_trace\" $D/; then ok=0; "
        "rm -f $D/pad_input_trace.1; [ -f \"$2/pad_input_trace.1\" ] && { cp -f \"$2/pad_input_trace.1\" $D/ || ok=6; }; "
        "[ -f \"$3\" ] && cp -f \"$3\" $D/pad_modes.log; "
        "rm -rf $D/settings; [ -d \"$2/settings\" ] && { cp -r \"$2/settings\" $D/ || ok=6; }; "
        "printf 'title %s\\nversion %s\\nruntime rules\\nmaker dp\\n' \"$4\" \"$5\" > $D/info.txt || ok=6; fi; "
        "sync; umount $M 2>/dev/null || umount -l $M; rmdir $M 2>/dev/null; exit $ok";
    extern char **environ;
    char title[60], *version;
    posix_spawnattr_t at;
    sigset_t none;
    pid_t pid;
    int st = 0, bad;
    (void)unused;
    snprintf(title, sizeof title, "%s", AT.title);
    version = strchr(title, ' ');
    if (version) *version++ = 0;
    char *argv[] = {"sh", "-c", (char *)sh, "sh", (char *)AT_STICK, AT.dir, (char *)AT.log, title, version ? version : "", 0};
    sigemptyset(&none);
    posix_spawnattr_init(&at);
    posix_spawnattr_setflags(&at, POSIX_SPAWN_SETSIGMASK);
    posix_spawnattr_setsigmask(&at, &none);
    bad = posix_spawn(&pid, "/bin/sh", 0, &at, argv, environ);
    posix_spawnattr_destroy(&at);
    if (!bad && waitpid(pid, &st, 0) == pid) st = WIFEXITED(st) ? WEXITSTATUS(st) : 99;
    else st = 99;
    if (!st) at_say("input trace: copied to the USB stick");
    else at_say("input trace: not copied to the USB stick (%s)", st == 3 ? "the game is using it" : st == 5 ? "it could not be read"
                : st == 6 ? "it is full or write-protected" : "the copy could not run");
    if (!st) __atomic_store_n(&at_stick_told, 1, __ATOMIC_RELEASE);
    __atomic_store_n(&at_stick_busy, 0, __ATOMIC_RELEASE);
    return 0;
}

static void at_stick_copy(void)
{
    struct stat st;
    if (stat(AT.path, &st) || __atomic_exchange_n(&at_stick_busy, 1, __ATOMIC_ACQ_REL)) return;
    at_thread(at_to_stick);
}

/* between games: a stick that goes in gets the files a moment later */
static void at_stick_look(int after_game)
{
    static long looked, since;
    static int done;
    long ms = at_ms();
    if (after_game) { done = 0; since = ms - 3000; looked = 0; }
    if (looked && ms - looked < 1000) return;
    looked = ms;
    if (at_stick() != 1) { done = 0; since = 0; return; }
    if (!since) since = ms;
    if (done || ms - since < 3000) return;
    done = 1;
    at_stick_copy();
}

/* ------------------------------------------------------------------ a game -- */

static void at_start(long ms)
{
    struct stat st;
    char old[270];
    int i, any = 0;
    uint64_t seed;
    pthread_mutex_lock(&al_mx);
    seed = AL.seed;
    pthread_mutex_unlock(&al_mx);
    pthread_mutex_lock(&at_mx);
    if (!AT.f) AT.f = fopen(AT.path, "ae");                  /* the size counts what is there from last time */
    if (AT.f && !fstat(fileno(AT.f), &st) && st.st_size > AT_ROTATE) {       /* the last games, in 4 MB */
        fclose(AT.f); AT.f = 0;
        snprintf(old, sizeof old, "%s.1", AT.path);
        rename(AT.path, old);
    }
    if (!AT.f) AT.f = fopen(AT.path, "ae");
    AT.games++; AT.in_game = 1;
    AT.balls = AT.plunge = AT.played = AT.closing = 0;
    memset(AT.sc, 0, sizeof AT.sc);
    if (AT.f) {
        for (; AT.n; AT.h = (AT.h + 1) % AT_LEAD, AT.n--)
            if (ms - AT.lead[AT.h].ms <= AT_LEAD_MS)
                fprintf(AT.f, "[sw] %ld ms %c%dh\n", AT.lead[AT.h].ms, AT.lead[AT.h].on ? '+' : '-', AT.lead[AT.h].sw);
        fprintf(AT.f, "[trace] %ld ms game %d start at %ld - %s, switches 0..255, dp rules\n[swstate] %ld ms closed ",
                ms, AT.games, (long)time(0), AT.title, ms);
        for (i = 0; i < AT_NSW; i++) if (AT.level[i] > 0) fprintf(AT.f, "%s%d", any++ ? "," : "", i);
        fprintf(AT.f, "\n[rand] %ld ms seed %llu\n", ms, (unsigned long long)seed);
    }
    AT.n = 0;
    at_flush();
    pthread_mutex_unlock(&at_mx);
    at_thread(at_settings);
}

/* how far apart the ticks are, in ms of the game's own time, for a replay's feeder to slow a game that can't keep up:
 * padmodes_proc.py's Beat */
static void at_beat(void)
{
    long ms, gap;
    uint32_t v;
    if (AT.beat < 0) return;
    ms = at_ms();
    gap = AT.beat_at ? ms - AT.beat_at : 0;
    AT.beat_at = ms;
    if (gap <= 0) return;
    AT.beat_sum += gap; AT.beat_sq += (double)gap * (double)gap;
    if (AT.beat_sum < 500) return;
    v = (uint32_t)(AT.beat_sq / (double)AT.beat_sum);
    if (pwrite(AT.beat, &v, 4, 16) != 4) { close(AT.beat); AT.beat = -1; }
    AT.beat_sum = 0; AT.beat_sq = 0;
}

static void at_ball_over(void)
{
    char w[64];
    snprintf(w, sizeof w, "ball_end %d player %d", ++AT.balls, AT.up);
    AT.played = AT.closing = 0;
    at_scores(w);
}

/* Each tick of the rules.  *real* draws a real random number, for a game nobody drew in yet. */
static void at_tick(const struct at_now *g, uint32_t (*real)(void))
{
    int p;
    at_beat();
    if (!AT.on) return;
    if (g->in_game != AL.live) {
        uint32_t fresh = g->in_game ? real() : 0;
        pthread_mutex_lock(&al_mx);
        al_game(g->in_game, fresh);
        pthread_mutex_unlock(&al_mx);
    }
    if (g->in_game && !AT.in_game) { at_start(at_ms()); AT.up = g->up; AT.ball = g->ball; }
    if (!AT.in_game) { at_stick_look(0); return; }
    pthread_mutex_lock(&at_mx);
    for (p = 0; p < 4 && g->in_game; p++) {
        if (g->score[p] != AT.sc[p] && AT.say_scores && AT.f)
            fprintf(AT.f, "[score] %ld ms player %d %llu\n", at_ms(), p + 1, (unsigned long long)g->score[p]);
        AT.sc[p] = g->score[p];
    }
    /* A ball is over when its bonus or its tilt is: until then its points still go up. */
    if (AT.played && (!g->in_game || (AT.closing && !g->closing) || g->up != AT.up || g->ball != AT.ball)) at_ball_over();
    if (g->in_play) AT.played = 1;
    AT.closing = g->closing;
    if (g->plunge && !AT.plunge) at_event("ball_start");
    AT.plunge = g->plunge; AT.up = g->up; AT.ball = g->ball;
    if (!g->in_game) {
        char w[64];
        snprintf(w, sizeof w, "game %d over", AT.games);
        at_scores(w);
        AT.in_game = 0;
    } else if (at_ms() - AT.flushed >= AT_FLUSH) at_flush();  /* switched off mid-ball: all but the last 2 s */
    pthread_mutex_unlock(&at_mx);
    if (!g->in_game) at_stick_look(1);
}

static void at_init(const char *dir, const char *title, const char *settings, const char *log)
{
    char p[260];
    const char *b = getenv("PAD_SPEED"), *s = getenv("PAD_TRACE_SCORES"), *seed = getenv("PAD_REPLAY_SEED");
    if (b && *b) AT.beat = open(b, O_RDWR | O_CLOEXEC);
    AT.say_scores = s && !strcmp(s, "1");
    snprintf(AT.dir, sizeof AT.dir, "%s", dir);
    snprintf(AT.path, sizeof AT.path, "%s/pad_input_trace", dir);
    snprintf(AT.title, sizeof AT.title, "%s", title);
    AT.settings = settings;
    AT.log = log;
    memset(AT.level, -1, sizeof AT.level);
    if (seed && *seed >= '0' && *seed <= '9') {
        for (AL.seed_given = 0; *seed >= '0' && *seed <= '9'; seed++) AL.seed_given = AL.seed_given * 10 + (uint64_t)(*seed - '0');
        AL.given = 1;
    }
    snprintf(p, sizeof p, "%s/no_input_trace", dir);
    if (!access(p, F_OK)) { at_say("input trace: off (no_input_trace)"); return; }
    if (mkdir(dir, 0755) && access(dir, W_OK)) { at_say("input trace: off, %s can not be written", dir); return; }
    AT.on = 1;
    at_say("input trace: %s records each game (%s)", AT.path, AT.title);
}
