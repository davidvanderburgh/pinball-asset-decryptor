/* aaiw_feed.h - PAD-2755: the score feed, live events, mode boards, the weekly challenge and room lights on Alice's
 * Adventures in Wonderland, part of padrules_aaiw.c.
 *
 * The sender is the other makers' (tools/jjp_emu/jjp_feed.c).  This file tells it what the game does, from the rules' own
 * thread, which already sees each game, ball, player and run of a mode.  Everything is posted by the sender's own threads,
 * so a server that is slow or gone never holds the game.  The settings are /opt/pad_feed/scorefeed.cfg, which the update
 * brings with the library.  What the machine shows of a player's name is the game's own affair: the names typed in the app
 * go out with the scores, nothing is drawn or spoken here.
 *
 * The includer has padrules.h, padcards.h, aw_scores and aw_most, and calls: af_load as the library starts, af_arm with the
 * rules' first tick, af_tick in each tick of a game, af_over when the game is over. */
#include <arpa/inet.h>
#include <ctype.h>
#include <errno.h>
#include <stdarg.h>

#define AF_DIR "/opt/pad_feed"
#ifndef AF_LOG
#define AF_LOG "/tmp/pad_vm/feed.log"
#endif
#define AF_LOG_CAP 65536                 /* /tmp is memory: the log starts over past this */
#define AF_HOLD 200                      /* ms a new player or ball holds before it is one */
#define AF_CARD_EVERY 20000              /* ms between the weekly challenge's cards while no game is on */

/* ---- what jjp_feed.c needs from its host */
static long now_ms(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void lg(const char *fmt, ...)
{
    static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    static FILE *f;
    va_list ap;
    long t = now_ms();
    pthread_mutex_lock(&mu);
    if (!f) { mkdir("/tmp/pad_vm", 0755); f = fopen(AF_LOG, "we"); }
    if (f) {
        if (ftell(f) > AF_LOG_CAP) { rewind(f); if (ftruncate(fileno(f), 0)) { } }
        fprintf(f, "[%ld.%03ld] ", t / 1000, t % 1000);
        va_start(ap, fmt);
        vfprintf(f, fmt, ap);
        va_end(ap);
        fputc('\n', f);
        fflush(f);
    }
    pthread_mutex_unlock(&mu);
}

/* the calls feed_install makes on a JJP game; af_arm is this library's install */
static int hook_add(const char *hook, void *fn, const char *name) { (void)hook; (void)fn; (void)name; return 0; }
static int feed_hook_ready(const char *hook) { (void)hook; return 1; }
static void *sym(const char *name) { (void)name; return NULL; }
static void feed_game_type(char *type, size_t tcap, char *chal, size_t ccap)
{
    snprintf(type, tcap, "standard");
    if (ccap) *chal = 0;
}
#include "../../../tools/jjp_emu/jjp_feed.c"

static struct {
    int on, game;                        /* the sender runs; a game is on */
    int up, ball, live;                  /* whose ball, which one, and whether it is still going */
    int next_up, next_ball;              /* what the game says now, and since when */
    uint32_t since;
    int tilted, balls;                   /* balls: out of the trough, for the lights' thread */
    int8_t needs[PR_MAX_MODES];          /* each mode's own start_needs */
} AF;

static long long af_score(int p) { return p >= 1 && p <= 4 ? aw_scores[p] : 0; }
static int af_up(void) { return AF.up; }
static int af_players(void) { return aw_most; }
static int af_balls(void) { return __atomic_load_n(&AF.balls, __ATOMIC_RELAXED); }

/* ---- jackpots: the game plays a sound of its own for each, and its sounds pass through aaiw_captions.h */
static const void *af_jackpots[JL_SOUNDS];
static int af_njackpots;
static pthread_mutex_t af_mu = PTHREAD_MUTEX_INITIALIZER;

static void af_loaded(const void *chunk, const char *path)
{
    char name[JL_NAME];
    const char *s = strrchr(path, '/');
    size_t n = 0;
    int k, want;
    if (!RL_ANY || !chunk) return;
    for (s = s ? s + 1 : path; *s && *s != '.' && n < sizeof name - 1; s++)      /* as mkaaiwmodes.py key() names it */
        if (isalnum((unsigned char)*s)) name[n++] = (char)tolower((unsigned char)*s);
        else if (n && name[n - 1] != '_') name[n++] = '_';
    while (n && name[n - 1] == '_') n--;
    name[n] = 0;
    want = jl_is_jackpot(name);
    pthread_mutex_lock(&af_mu);
    for (k = 0; k < af_njackpots && af_jackpots[k] != chunk; k++) ;
    if (want && k == af_njackpots && k < JL_SOUNDS) af_jackpots[af_njackpots++] = chunk;
    else if (!want && k < af_njackpots) af_jackpots[k] = af_jackpots[--af_njackpots];      /* the address is another sound's now */
    pthread_mutex_unlock(&af_mu);
}

static void af_played(const void *chunk)
{
    int k, n;
    if (!RL_ANY || !chunk) return;
    pthread_mutex_lock(&af_mu);
    for (k = 0, n = af_njackpots; k < n && af_jackpots[k] != chunk; k++) ;
    pthread_mutex_unlock(&af_mu);
    if (k < n) jl_jackpot();
}

/* ---- the start */
static void af_load(void)
{
    const char *dir = getenv("PAD_FEED_DIR");
    AF.on = feed_load(dir && *dir ? dir : AF_DIR);
}

static void af_arm(void)
{
    sigset_t all, old;
    pthread_t th;
    int i;
    if (!AF.on) return;
    for (i = 0; i < PR.d->count; i++) AF.needs[i] = PRD[i].needs;
    feed_score_get = af_score;
    feed_player_up = af_up;
    feed_num_players = af_players;
    if (feed.live) names_on("full", 0, 0);
    sigfillset(&all);                    /* the game's signals stay the game's threads' */
    pthread_sigmask(SIG_SETMASK, &all, &old);
    if (pthread_create(&th, NULL, feed_thread, NULL) != 0) {
        lg("score feed: FAIL - no thread to post from");
        AF.on = 0;
    } else {
        pthread_detach(th);
        if (feed.live && pthread_create(&th, NULL, feed_late, NULL) == 0) pthread_detach(th);
        snprintf(wk_file, sizeof wk_file, "%s", AF_DIR "/weekly.board");
        wk_arm();
        feed.armed = 1;
        jl_arm(af_balls, 1);
        if (feed.post) lg("score feed: armed - posting to %s%s", feed.url, feed.live ? ", also during the game" : "");
    }
    pthread_sigmask(SIG_SETMASK, &old, NULL);
}

/* ---- a run of a mode ended: the core says so before the mode is gone.  player counts from 0 */
static const char *af_no_board(int player)
{
    if (player >= 0 && player < 4 && aw_page.start[player]) return "the player has a handicap";
    if (aw_page.start[4] != 2) return "Custom Mode Difficulty is not Medium";
    return aw_shared ? "it is a co-op game" : NULL;
}

static void af_ended(int mode, int player, int won, uint32_t points)
{
    if (!AF.on || !AF.game) return;
    feed_board_result(PRD[mode].name, 4096, player + 1, points, won, (long)(aw_now - PR.started), af_no_board(player));
    feed_modes(NULL, 0);
}

/* A mode that takes turns on a weekly board waits for its week: for this game it "needs itself", so the core never starts
 * it.  The week turns between games only.  The modes' data is this library's own copy. */
static void af_week(void)
{
    int i;
    for (i = 0; i < PR.d->count; i++) {
        struct pr_mode *m = (struct pr_mode *)(uintptr_t)&PRD[i];
        const char *why = wk_hold(m->name);
        m->needs = why ? (int8_t)i : AF.needs[i];
        if (why) lg("weekly challenge: %s does not start in this game: %s", m->name, why);
    }
}

/* ---- the game */
static void af_ball_end(void) { if (AF.live) { AF.live = 0; feed_hk_ball_end(NULL); } }

static void af_gone(int done, const char *why)
{
    AF.game = AF.live = AF.up = AF.ball = 0;
    AF.next_up = 0;
    __atomic_store_n(&AF.balls, 0, __ATOMIC_RELAXED);
    pthread_mutex_lock(&feed_mu);
    if (feed.in_game && done) feed_game_end("the game says it is over");
    else if (feed.in_game) {
        lg("score feed: game %u %s - not reported", feed.games, why);
        feed_modes_are(NULL, 0);
        feed.in_game = 0; feed.player = 0;
    }
    pthread_mutex_unlock(&feed_mu);
}

/* each tick of a game, after the scores were read.  st: the game's state; in_play, lane: where the ball is */
static void af_tick(int st, int in_play, int lane)
{
    int up = aw_up() + 1, ball = aw_game->ball;
    const char *name;
    if (!AF.on) return;
    if (st == AW_ST_TILT && !AF.tilted && AF.game) jl_tilt();
    AF.tilted = st == AW_ST_TILT;
    __atomic_store_n(&AF.balls, in_play ? *(volatile int32_t *)AW_AT(AAIW_TROUGH + 0x1c) : 0, __ATOMIC_RELAXED);
    if (up != AF.next_up || ball != AF.next_ball) { AF.next_up = up; AF.next_ball = ball; AF.since = aw_now; }
    if (AF.live && !in_play && !lane) af_ball_end();                     /* the bonus, or a tilt */
    if ((in_play || lane) && (int32_t)(aw_now - AF.since) >= AF_HOLD && ball >= 1) {
        if (AF.game && ball < AF.ball) af_gone(0, "started over before its last ball");
        if (AF.live && (up != AF.up || ball != AF.ball)) af_ball_end();
        if (!AF.live) {
            AF.up = up; AF.ball = ball;
            if (!AF.game) { AF.game = 1; feed_hk_game_start(NULL); af_week(); }
            AF.live = 1;
            feed_hk_ball_start(NULL);
        }
    }
    if (!AF.game) return;
    feed_hk_score(NULL);
    name = PR.active >= 0 ? PRD[PR.active].name : NULL;
    feed_modes(&name, name != NULL);
}

/* The game is over, or was left: the last look at the scores can have a bonus the last tick did not. */
static void af_over(void)
{
    struct shared *at = aw_game->list.at;
    long have = at ? aw_game->list.end - at : 0;
    int n, balls = prh_balls(), done = AF.up == aw_most && (!balls || AF.ball >= balls);
    if (!AF.on || !AF.game) return;
    for (n = 1; n <= aw_most && n < have; n++) {
        long long v = at[n].p && !((uintptr_t)at[n].p & 7) ? (long long)*(volatile uint64_t *)(void *)at[n].p : 0;
        if (v > aw_scores[n]) aw_scores[n] = v;
    }
    feed_hk_score(NULL);
    af_ball_end();
    af_gone(done, "stopped before its last ball");
}

/* ---- the weekly challenge's cards between games: the week's mode and who leads it, then last week's winner.  1 when there
 * is one to show now; its two lines are put in title and line. */
static int af_card(char *title, size_t tcap, char *line, size_t lcap)
{
    static uint32_t next;
    static int k, part;
    char text[6][WK_LINE];
    int n;
    if (!AF.on || !wk.on) return 0;
    if (!next) next = (aw_now + AF_CARD_EVERY) | 1;
    if ((int32_t)(aw_now - next) < 0) return 0;
    n = wk_card(k, text);
    if (part + 1 >= n) {                 /* past this one: the next, or around again */
        part = 0;
        k = k + 1 < wk_cards() ? k + 1 : 0;
        if (!k || !n) next = (aw_now + AF_CARD_EVERY) | 1;
        return 0;
    }
    snprintf(title, tcap, "%s", text[part]);
    snprintf(line, lcap, "%s", text[part + 1]);
    part += 2;
    return 1;
}
