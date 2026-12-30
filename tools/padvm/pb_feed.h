/* pb_feed.h - PAD-2120: the score feed on a Pinball Brothers game, included by pbmodes.h (pinprog only).
 *
 * The same contract as Stern's and Jersey Jack's (tools/jjp_emu/jjp_feed.c, PAD-2101): each game's final scores, and
 * with `live` each thing that happens while it is played, posted to the owner's own server, so one server, the
 * Network tab's API contract and the sample overlay read every maker's games.  The JSON, the send queue and the
 * thread that posts are jjp_feed.c's own, included here; what differs is how the game is seen.  A JJP game has hook
 * lists; a FreeWPC game is read where the modes read it (pm_tick, between two of the game's tasks):
 *
 *   in_game 0 -> 1                 the game's start
 *   player_up / ball_up changes    a ball's start (and a change of player)
 *   in_bonus or in_tilt 0 -> 1     the ball's end (valid_playfield 0 -> 1 after it: a shoot-again ball in play)
 *   in_game 1 -> 0                 the game's end, reported when its last ball had ended (its bonus or a tilt).
 *                                  A game stopped mid-ball (Start held to start over, the service menu) is not.
 *   players                        the highest player up seen: every player plays a first ball before the end
 *   scores                         the game's own BCD scores (pm_player_score), kept as they grow
 *
 * scorefeed.cfg sits beside padmodes.cfg in $PADVM_DIR (the app writes it in the title's mode folder,
 * plugins/pb/score_feed.py, and mkpbmodes.py copies it into the update). */

/* what jjp_feed.c needs from its host: its log, its clock, and the JJP-only calls feed_install makes (never called
   here: pb_feed_arm is this runtime's install) */
static long now_ms(void) { return (long)(now_s() * 1000.0); }
static int hook_add(const char *hook, void *fn, const char *name) { (void)hook; (void)fn; (void)name; return 0; }
static int feed_hook_ready(const char *hook) { (void)hook; return 1; }
static void feed_game_type(char *type, size_t tcap, char *chal, size_t ccap)
{
    if (gt_playing()) {                                                /* PAD-2367: a game type, reported as on JJP */
        snprintf(type, tcap, "challenge");
        if (ccap) snprintf(chal, ccap, "%s", gt_playing());
        return;
    }
    snprintf(type, tcap, "%s", PR.game ? "practice"               /* PAD-2132: never posted */
                               : PL.cp_game ? "competition"                                      /* PAD-2131 */
                               : CO.game && CO.players >= 2 ? (CO.game == 1 ? "cooperation" : "team")   /* PAD-2137 */
                               : "standard");
    if (ccap) *chal = 0;
}
#define lg say
#define sym(n) ((void *)0)
#include "../jjp_emu/jjp_feed.c"
#include "../jjp_emu/pad_photos.h"                                /* PAD-2466: a photo beside a high score */
#undef sym
#undef lg

static int pbf_balls(void) { return *PM.live_balls; }
static int pbf_menu(void) { return PR.open || PL.open; }
static int pbf_player_up(void) { return *PM.player_up; }
static long long pbf_score(int p) { return p >= 1 && p <= 4 ? (long long)pm_player_score(p) : 0; }

#define PBF_HOLD_MS 500
static struct { int g, t, bo, up, bu, pf, ball_over, pend; long pend_ms; } pbf;

/* 1 when *dir* has a scorefeed.cfg (a mode folder of only the feed still runs the runtime) */
static int pbf_wanted(const char *dir)
{
    char p[700];
    snprintf(p, sizeof p, "%s/" FEED_CFG, dir);
    return access(p, F_OK) == 0;
}

/* After pm_load found this game program the modes' own: arm the feed when scorefeed.cfg asks. */
static void pb_feed_arm(const char *dir)
{
    if (!feed_load(dir)) return;
    feed_score_get = pbf_score;
    feed_player_up = pbf_player_up;
    pthread_t th;
    if (pthread_create(&th, NULL, feed_thread, NULL) != 0) { say("score feed: FAIL - no thread to post from"); return; }
    pthread_detach(th);
    feed.armed = 1;
    snprintf(wk_file, sizeof wk_file, "%s/pad_weekly.txt", PM.dir);   /* PAD-2629: beside the score tables (pbtypes.h) */
    wk_menu_open = pbf_menu;
    wk_arm();
    PA.week = wk.on;
    jl_arm(PM.live_balls ? pbf_balls : NULL, 1);                  /* PAD-2529: room lights */
    if (!feed.post) { if (mb.n) say("mode boards: armed (no score feed)"); return; }   /* PAD-2293 */
    say("score feed: armed - each game's final scores are posted to %s%s (game end: in_game back to 0 after the last "
        "ball; players seen up)", feed.url, feed.live ? ", and each thing that happens while a game is played" : "");
}

/* Each pm_tick, with what it read of the game. */
static void pb_feed_tick(int g, int t, int bo, int up, int bu, int pf)
{
    if (!feed.armed) return;
    if (g && t && !pbf.t) jl_tilt();                               /* PAD-2529 */
    if (g && !pbf.g) {
        feed_hk_game_start(NULL);
        pbf.up = pbf.bu = 0;
        pbf.ball_over = 0; pbf.pend = 0;
    }
    /* A new player or ball up is a ball start only once it holds with the game still on (or the playfield goes valid):
     * the game also counts the ball up past the last one as it ends the game, and that is no ball at all. */
    if (g && up >= 1 && up <= 4 && bu >= 1 && (up != pbf.up || bu != pbf.bu)) {
        pbf.up = up; pbf.bu = bu;
        pbf.pend = 1; pbf.pend_ms = now_ms();
    }
    if (g && pbf.pend && ((pf && !pbf.pf) || now_ms() - pbf.pend_ms >= PBF_HOLD_MS)) {
        pbf.pend = 0;
        pbf.ball_over = 0;
        feed_hk_ball_start(NULL);
    }
    if (g && pf && !pbf.pf) pbf.ball_over = 0;                     /* a ball in play again (a shoot-again ball too) */
    if (g && !pbf.ball_over && ((bo && !pbf.bo) || (t && !pbf.t))) {
        pbf.ball_over = 1;
        feed_hk_ball_end(NULL);
    }
    if (g) feed_hk_score(NULL);
    if (!g && pbf.g) {
        pbf.pend = 0;
        pthread_mutex_lock(&feed_mu);
        if (feed.in_game && pbf.ball_over) feed_game_end("in_game back to 0 after the last ball");
        else if (feed.in_game) {
            say("score feed: game %u stopped mid-ball (Start held to start over, or the service menu) - not reported",
                feed.games);
            feed.in_game = 0; feed.player = 0;
        }
        pthread_mutex_unlock(&feed_mu);
    }
    pbf.g = g; pbf.t = t; pbf.bo = bo; pbf.pf = pf;
}

/* the modes running, each tick.  PAD-2750: not while a ball start waits to be sure of itself (PBF_HOLD_MS): the feed's
 * player up is still the last one's, and a mode that starts with the ball would be told as theirs */
static void pb_feed_modes(const char *const *names, int n)
{
    if (!pbf.pend) feed_modes(names, n);
}

/* PAD-2529: room lights know a jackpot by the game's own sound (scorefeed.cfg "jackpot sound"). Sounds load before the
 * feed is armed, so the lines are read at the first one; a chunk's memory is used again, so each load says afresh. */
static void *pbf_jp[JL_SOUNDS];
static void pbf_wav(void *chunk, const char *path)
{
    const char *d = getenv("PADVM_DIR");
    int at = -1, jackpot = 0;
    if (!d || !*d || !path || !jl_load(d) || !jl.n_names) return;
    const char *file = strrchr(path, '/'), *dot;
    file = file ? file + 1 : path;
    dot = strrchr(file, '.');
    size_t n = dot ? (size_t)(dot - file) : strlen(file);         /* a sound's name is its file's, without the ending */
    for (int i = 0; i < jl.n_names && !jackpot; i++)
        jackpot = strlen(jl.names[i]) == n && !strncasecmp(file, jl.names[i], n);
    for (int i = 0; i < JL_SOUNDS; i++) {
        if (pbf_jp[i] == chunk) { if (!jackpot) pbf_jp[i] = NULL; return; }
        if (!pbf_jp[i] && at < 0) at = i;
    }
    if (jackpot && at >= 0) pbf_jp[at] = chunk;
}
static void pbf_play(void *chunk)
{
    if (!jl.n_names || !chunk) return;
    for (int i = 0; i < JL_SOUNDS; i++) if (pbf_jp[i] == chunk) { jl_jackpot(); return; }
}
