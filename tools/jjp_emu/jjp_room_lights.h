/* jjp_room_lights.h - PAD-2529: room lights (tools/spike2_emu/modes/sdk/room_lights.h) on the C runtimes that share
 * jjp_feed.c: Jersey Jack, Pinball Brothers, Chicago Gaming.  jjp_feed.c includes it.
 *
 * The settings travel in scorefeed.cfg beside the score feed's: the light and look lines are room_lights.h's own, and
 *   jackpot sound <name>       a sound of the game's that says a jackpot was scored (up to JL_SOUNDS)
 * is this file's.  They work with the feed or without it.
 *
 * On a thread of its own: a light that is slow or gone never holds the game.  The thread reads whether a game is
 * played from the feed's own state (every host already sees a game start and end for it) and the balls in play from
 * jl.balls; the host says a tilt (jl_tilt) and each sound of the game's that starts (jl_sound). Those two only count. */
#define JL_SOUNDS     256
#define JL_NAME       96
#define JL_TICK_US    10000
#define JL_MB_MS      500           /* two balls this long are a multiball, not a ball on its way to the trough */
#define JL_ONE_MS     300           /* and one ball this long is its end */
#define JL_JP_MS      400           /* the sounds of one jackpot */

static unsigned long jl_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (unsigned long)t.tv_sec * 1000ul + (unsigned long)t.tv_nsec / 1000000ul;
}
static unsigned long long jl_number(const char **p, int *ok)
{
    char *e;
    while (**p == ' ' || **p == '\t') (*p)++;
    unsigned long long v = 0;
    const char *s = *p;
    for (e = (char *)s; *e >= '0' && *e <= '9'; e++) v = v * 10 + (unsigned)(*e - '0');
    *ok = e != s;
    *p = e;
    return v;
}
static int jl_starts(const char *s, const char *w) { return !strncmp(s, w, strlen(w)); }
static int jl_ipv4(const char *s, unsigned char out[4]) { return inet_pton(AF_INET, s, out) == 1; }
static int jl_status(const char *r, unsigned len)
{
    if (len < 12 || !jl_starts(r, "HTTP/1.") || r[8] != ' ' || r[9] < '1' || r[9] > '5') return 0;
    for (int i = 10; i < 12; i++) if (r[i] < '0' || r[i] > '9') return 0;
    return (r[9] - '0') * 100 + (r[10] - '0') * 10 + (r[11] - '0');
}

#define pm_ms       jl_ms
#define number      jl_number
#define str_starts  jl_starts
#define feed_ipv4   jl_ipv4
#define feed_status jl_status
#define RL_FMT      snprintf
#define RL_SAY(...) lg(__VA_ARGS__)
#define RL_ERRNO()  errno
#include "../spike2_emu/modes/sdk/room_lights.h"
#undef pm_ms
#undef number
#undef str_starts
#undef feed_ipv4
#undef feed_status

static struct {
    int loaded, n_names, armed;
    char names[JL_SOUNDS][JL_NAME];
    int (*balls)(void);                 /* balls in play, or NULL */
    const char *counts;                 /* how a host that says jl_jackpot itself knows one, or NULL */
    unsigned jackpots, tilts;           /* counted by the game's threads, taken by ours */
} jl;
static pthread_mutex_t jl_mu = PTHREAD_MUTEX_INITIALIZER;

/* the cfg's lines, once; the lights there are.  The text stays: a look is posted from where it was read. */
static unsigned jl_load(const char *dir)
{
    char path[700], *text = NULL;
    pthread_mutex_lock(&jl_mu);
    if (jl.loaded) { pthread_mutex_unlock(&jl_mu); return RL_ANY; }
    jl.loaded = 1;
    snprintf(path, sizeof path, "%s/" FEED_CFG, dir);
    FILE *f = fopen(path, "r");
    if (f) {
        size_t got = 0;
        if ((text = malloc(256 * 1024))) { got = fread(text, 1, 256 * 1024 - 1, f); text[got] = 0; }
        fclose(f);
    }
    for (char *p = text, *next; p && *p; p = next) {
        next = strchr(p, '\n');
        next = next ? next + 1 : p + strlen(p);
        if (jl_starts(p, "light ") || jl_starts(p, "look ")) {
            const char *bad = rl_line(p);
            if (bad) lg("room lights: a line was left out - %s", bad);
        } else if (rl_room_line(p)) {                 /* PAD-2616 */
            continue;
        } else if (jl_starts(p, "jackpot sound ") && jl.n_names < JL_SOUNDS) {
            char *s = p + 14;
            size_t n = strcspn(s, "\r\n");
            if (n && n < JL_NAME) { memcpy(jl.names[jl.n_names], s, n); jl.names[jl.n_names++][n] = 0; }
        }
    }
    if (!RL_ANY) { free(text); jl.n_names = 0; }
    pthread_mutex_unlock(&jl_mu);
    return RL_ANY;
}

static void jl_jackpot(void) { __atomic_add_fetch(&jl.jackpots, 1, __ATOMIC_RELAXED); }
static void jl_tilt(void) { __atomic_add_fetch(&jl.tilts, 1, __ATOMIC_RELAXED); }
/* 1 when a sound of this name says a jackpot */
static int jl_is_jackpot(const char *name)
{
    for (int i = 0; name && i < jl.n_names; i++) if (!strcmp(jl.names[i], name)) return 1;
    return 0;
}

/* one look at the game, and one step of each light's post */
static void jl_step(void)
{
    static unsigned game, tilts, jackpots;
    static unsigned long two_at, one_at, jp_at;
    unsigned long now = jl_ms();
    int in = feed.in_game;
    unsigned g = feed.games, t = __atomic_load_n(&jl.tilts, __ATOMIC_RELAXED), j = __atomic_load_n(&jl.jackpots, __ATOMIC_RELAXED);
    if (in && (!rl.playing || g != game)) { game = g; two_at = one_at = jp_at = 0; rl_game(now); }
    else if (!in && rl.playing) rl_over(now);
    if (rl.playing && jl.balls) {
        if (jl.balls() >= 2) { one_at = 0; if (!two_at) two_at = now; if (now - two_at >= JL_MB_MS) rl_multiball(1, now); }
        else { two_at = 0; if (!one_at) one_at = now; if (now - one_at >= JL_ONE_MS) rl_multiball(0, now); }
    }
    if (j != jackpots) {
        jackpots = j;
        if (rl.playing && (!jp_at || now - jp_at >= JL_JP_MS)) { jp_at = now; rl_shot(RL_JP, now); }
    }
    if (t != tilts) { tilts = t; rl_shot(RL_TILT, now); }
    rl_tick();
}

static void *jl_thread(void *arg)
{
    (void)arg;
    for (;;) { jl_step(); usleep(JL_TICK_US); }
    return NULL;
}

/* the host is ready: what counts the balls (or NULL), and whether it sees a tilt */
static void jl_arm(int (*balls)(void), int sees_tilt)
{
    pthread_t th;
    if (!RL_ANY || jl.armed) return;
    jl.balls = balls;
    if (pthread_create(&th, NULL, jl_thread, NULL) != 0) { lg("room lights: FAIL - no thread to post from"); return; }
    pthread_detach(th);
    jl.armed = 1;
    RL_ROOM("ready");
    lg("room lights: armed - %u light(s); multiball %s, tilt %s, jackpot %s", rl.n, balls ? "known" : "not known",
       sees_tilt ? "known" : "not known", jl.counts ? jl.counts : jl.n_names ? "by the game's own sounds" : "not known");
}
