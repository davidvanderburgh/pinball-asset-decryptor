/* jjp_chat.c - PAD-2580: the vote in a streamer's Twitch chat on a Jersey Jack game, included by jjpmodes.c after the
 * players' names.  pad_chat.h asks the app and says what to do; here is what a Jersey Jack game can do, by the game's own
 * calls, and the picture.  It ticks on hooks of its own, so a card with only the score feed on it takes votes too. */
static struct {
    int in, pick;                               /* pick: the mode of ours that is to start, 1 up */
    struct chat_view look;
    void **lamp; int nlamp, dark;               /* every lamp the game exports, for LIGHTS OUT */
    void (*add)(int, unsigned long long), (*take)(int, unsigned long long);     /* a player's score, as given: no multiplier */
    int_fn_t extra;                             /* the game's own extra ball: 0 = it gives no more */
} jct;

/* one of ours that may start in any game: not a game type's own (it can end the game) */
static int jct_offers(const pm_t *m) { return !*m->gtype && !m->game_over; }

static void jct_can(void)
{
    char act[40], nm[40];
    if (jct.add) chat_can("award points", "");
    if (ball_api()) { chat_can("award save", ""); chat_can("award ball", ""); }
    if (jct.extra) chat_can("award extra", "");
    if (jct.take && score_get) chat_can("handicap points", "");
    if (jct.nlamp && our_lb) chat_can("handicap lights", "");
    for (int k = 0; installed && k < npm; k++) {
        if (!jct_offers(&pms[k])) continue;
        snprintf(act, sizeof act, "mode %d", k);
        chat_can(act, *pms[k].title ? pms[k].title : pms[k].name);
    }
    if (VT_START < 0) return;                   /* the proc engine: its modes are bodies of procs, with no start to call */
    for (int i = 0; i < ngm; i++) {             /* the ones practice starts (pr_list) */
        if (gmode_isproc[i] || gmode_bg[i] || !gmodes[i] || !*(uintptr_t *)gmodes[i] || is_ours(gmodes[i])) continue;
        pr_pretty(gmode_sym[i], nm, sizeof nm);
        if (!*nm) continue;
        snprintf(act, sizeof act, "stock gmode %d", i);
        chat_can(act, nm);
    }
}

static void jct_drop(void)
{
    if (jct.pick && jct.pick <= npm && !running(&pms[jct.pick - 1])) pms[jct.pick - 1].pending = NULL;
    jct.pick = 0;
}

static int jct_mode(int k, const char **why)
{
    if (!installed || k < 0 || k >= npm || !jct_offers(&pms[k])) { *why = "the machine did not know it"; return -1; }
    pm_t *m = &pms[k];
    if (jct.pick == k + 1) {
        if (running(m)) { jct.pick = 0; return 1; }
        if (m->pending) { *why = game_busy_for(m) ? "one of the game's modes was still running" : "the mode found no free moment"; return 0; }
        jct.pick = 0;                           /* a new ball or another start took it off: raised again */
    }
    *why = "another mode was still running";
    if (any_ours_running() || m->pending) return 0;
    const char *no = start_blocked(m);
    if (no) { *why = no; return -1; }
    if (!raise_now(m, "the chat's vote")) return 0;
    m->at_hit = 1;                              /* chat earned it: no wait for its start_at switch */
    jct.pick = k + 1;
    *why = "the mode found no free moment";
    return 0;                                   /* the tick starts it: looked at again in a moment */
}

/* (mu, the game's proc thread) */
static int jct_act(const char *act, const char **why)
{
    int p = player_up ? player_up() : 0, n;
    *why = "the game was between balls";        /* a tilt too: the game leaves its in-play state */
    if (!in_game() || p < 1 || ch_draining || (balls_in_play && balls_in_play() < 1)) return 0;
    if ((n = chat_arg(act, "mode ")) >= 0) return jct_mode(n, why);
    if ((n = chat_arg(act, "stock gmode ")) >= 0) {
        *why = "the machine did not know it";
        if (VT_START < 0 || n < 0 || n >= ngm || gmode_isproc[n] || !gmodes[n] || !*(uintptr_t *)gmodes[n]) return -1;
        *why = "another mode was still running";
        if (any_ours_running() || game_busy()) return 0;
        ((vbool_t)vslot(gmodes[n], VT_START))(gmodes[n]);
        *why = "the game did not start it";
        return gm_running(n) ? 1 : -1;
    }
    if (ct_eq(act, "award points")) {
        *why = "the game did not take the points";
        long long was = score_get ? score_get(p) : 0;
        jct.add(p, (unsigned long long)chat_points(was, 1));
        return !score_get || score_get(p) > was ? 1 : -1;
    }
    if (ct_eq(act, "handicap points")) {
        long long was = score_get(p), take = chat_points(was, 0);
        *why = "there was no score to take from";
        if (take <= 0) return -1;
        jct.take(p, (unsigned long long)take);
        *why = "the game did not give the points up";
        if (score_get(p) >= was) return -1;
        chat_took(p);
        return 1;
    }
    if (ct_eq(act, "award save")) {
        mb_request(balls_in_play(), CT_LAST_MS / 10);
        *why = "the game refused the ball save";
        return !saver_running || saver_running() ? 1 : 0;
    }
    if (ct_eq(act, "award extra")) {
        *why = "the game gives no more extra balls";
        return jct.extra() & 255 ? 1 : -1;
    }
    if (ct_eq(act, "award ball")) { mb_add(1, 1000); return 1; }        /* saved for 10 s, as on Stern */
    *why = "the machine did not know it";
    return -1;
}

static void jct_paint(void)
{
    for (int i = 0; i < jct.nlamp; i++) lamp_put(jct.lamp[i], 0, 0, 0);
    lb_activate(1);
}

static int jct_dark(int out)
{
    if (out) {
        if (!our_lb || !jct.nlamp || any_ours_running()) return 0;
        jct.dark = 1;
        jct_paint();
        return 1;
    }
    jct.dark = 0;
    for (int i = 0; i < jct.nlamp; i++) lamp_give_back(jct.lamp[i]);
    if (!any_ours_running()) lb_activate(0);
    return 1;
}

static int jct_has_dark(void) { return jct.dark; }          /* PAD-2816 */

static void jct_tick(void)
{
    static long last;
    static int busy;                            /* a call of the game's can come back in here */
    if (!jct.in || busy || (am_proc && !am_proc())) return;
    long t = now_ms();
    if (t - last < 50) return;
    last = t;
    pthread_mutex_lock(&mu);
    busy = 1;
    pthread_mutex_lock(&feed_mu);
    int ig = feed.in_game, p = feed.player, ball = p >= 1 && p <= FEED_PLAYERS ? (int)feed.ball[p] : 0;
    pthread_mutex_unlock(&feed_mu);
    chat_step(ig, (unsigned)p, (unsigned)ball, ig && p && score_get ? score_get(p) : 0, any_ours_running() || pr_pick >= 0 || ch_draining);
    busy = 0;
    pthread_mutex_unlock(&mu);
}
static int hk_jct(void *a) { (void)a; jct_tick(); return 0; }

static void cb_jct_lamps(const char *name, uintptr_t a, size_t sz)
{
    if (sz < 16 || !strncmp(name, "_ZT", 3) || !lamp_like((void *)a)) return;
    if (!(jct.nlamp & 255)) {
        void **more = realloc(jct.lamp, (size_t)(jct.nlamp + 256) * sizeof *more);
        if (!more) return;
        jct.lamp = more;
    }
    jct.lamp[jct.nlamp++] = (void *)a;
}

/* once the runtime is in (or watches): the game's calls it did not look up for a mode */
static void jct_install(void)
{
    if (!nmj_on) return;
    if (!am_proc) am_proc = (int (*)(void))sym("_Z16proc_am_i_a_procv");
    jct.add = (void (*)(int, unsigned long long))sym("_Z36score_add_to_specific_player_no_multiy");
    jct.take = (void (*)(int, unsigned long long))sym("_Z41score_remove_from_specific_player_no_multiy");
    jct.extra = (int_fn_t)sym("_ZN9ExtraBall5awardEv");
    if (!score_get) score_get = (long long (*)(int))sym("_Z22score_get_player_scorei");
    if (!player_up) player_up = (int (*)(void))sym("_Z23game_flow_get_player_upv");
    if (!mb_request) mb_request = (void (*)(int, int))sym("_Z26mb_request_balls_into_playii");
    if (!mb_add) mb_add = (void (*)(int, int))sym("_Z22mb_add_balls_into_playii");
    if (!saver_running) saver_running = (int_fn_t)sym("_Z23mb_ballsaver_is_runningv");
    chat_host.can = jct_can; chat_host.act = jct_act; chat_host.drop = jct_drop; chat_host.dark = jct_dark;
    if (!hook_add("HookLampRender_", (void *)hk_jct, "pad chat tick") + !hook_add("HookUpdate_", (void *)hk_jct, "pad chat tick") > 1) {
        lg("chat: off - this game has no moment to do what won");
        return;
    }
    jct.in = chat_on();
    if (jct.in) lg("chat: ready, once the app has votes on");
}

static int jct_wants_lamps(void);

/* the glass (the render thread, under mu) */
static float jct_sx, jct_sy;
static void jct_box(float x, float y, float w, float h, unsigned rgb, float a)
{
    gx.fill_rect(x * jct_sx, y * jct_sy, (x + w) * jct_sx, (y + h) * jct_sy, col(rgb << 8 | (unsigned)(a * 255)));
}
static void jct_text(const char *s, float x, float y, float size, float most, int align, unsigned rgb, float a)
{
    void *f = nmj_font && jfont ? jfont(nmj_font) : co_font(0);
    gx_text_in(f, rgb << 8 | (unsigned)(a * 255), x * jct_sx, y * jct_sy, most * jct_sx, size * jct_sy, align, s);
}
static const struct chat_pen jct_pen = { jct_box, jct_text };

static void jct_frame(void)
{
    if (!jct_wants_lamps()) return;
    if (jct.dark && !any_ours_running()) jct_paint();        /* the game lights lamps of its own in between */
    chat_look(&jct.look);
    if ((!jct.look.up && cg.a <= 0) || gt_open || ini_open || !gx_begin()) return;
    jct_sx = gx.W / 1360.0f; jct_sy = gx.H / 768.0f;
    chat_panel(&jct.look, &jct_pen);
    gx_end();
}
static int jct_wants_lamps(void)
{
    if (!jct.in) return 0;
    static int looked;
    if (!looked && our_lb) {
        looked = 1;
        walk_dynsym(cb_jct_lamps);
        lg("chat: %d lamps for LIGHTS OUT", jct.nlamp);
    }
    return 1;
}
