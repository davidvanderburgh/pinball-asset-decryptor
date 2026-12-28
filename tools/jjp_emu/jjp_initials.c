/* jjp_initials.c - PAD-2645: the score feed asks the players for their initials, on a Jersey Jack game.  jjpmodes.c
 * includes it after jjp_photos.c; the rules are Spike 1's (tools/padvm/s1/s1_initials.h).
 *
 * scorefeed.cfg `initials`: after a game, once it is back in attract (the game's own high scores are done), the screen
 * asks SEND SCORES?  The flippers pick, Start (or Action) takes it.  No, or 20 s with no press, sends nothing.  On Yes
 * each player types three initials; each player's score goes out with theirs as they finish, the whole game's report
 * last with everyone's.  A player who typed a name for one of the game's high scores is not asked again: that name is
 * sent.  30 s with no press takes the initials as they are.
 *
 * jjp_feed.c hands the finished report over (ini_wait, its feed_mu held); the render thread asks (ini_frame, mu held)
 * and queues the posts.  ini_mu is a leaf: nothing else is taken with it held but the queue's own lock.
 *
 * Start and Action are taken off the game while it asks: their dispatch is wrapped here, last, so a card of only the
 * score feed (no switch of a mode's wrapped) has it too.  The flippers are read, as the game type menu reads them. */
#ifndef INI_ASK_MS                    /* shorter in the test */
#define INI_ASK_MS    20000L
#endif
#ifndef INI_TYPE_MS                    /* shorter in the test */
#define INI_TYPE_MS   30000L
#endif
#define INI_COUNT_MS  9999L             /* the seconds left are shown from here */
#define INI_REPEAT_MS 400L
#define INI_AFTER_MS  700L              /* a press this soon after the last is the same finger: not the game's */
#define INI_WAIT_MS   20000L            /* attract never came: nothing to ask on */
#define INI_NAME      16                /* these games take up to 11 letters for a high score */
#define INI_SPACE     36
#define INI_BACK      37
#define INI_HELP      "Asks before sending scores, then for initials."

enum { INI_SHUT, INI_ASK, INI_TYPE, INI_SENT };
static pthread_mutex_t ini_mu = PTHREAD_MUTEX_INITIALIZER;
static struct {                         /* the game that waits to be asked about (ini_mu) */
    int on, players;
    unsigned number;
    long at;
    long long scores[FEED_PLAYERS + 1];
    char body[FEED_BODY];
} ini_game;
static const char *volatile ini_gone;   /* a new game, or the service menu: why the asking ends */
static struct {                         /* what is on the screen (the render thread) */
    int up, yes, player, at, sel, state;
    long last;
    int was[2]; long down[2], next[2];
    char typed[4], name[FEED_PLAYERS + 1][INI_NAME];
} ini;
static char ini_hs[FEED_PLAYERS + 1][INI_NAME];         /* the names typed for the game's own high scores */
static unsigned ini_hs_game[FEED_PLAYERS + 1];
static int ini_ready;
static volatile int ini_picks;
static volatile long ini_opened, ini_btn_until;
static struct { void *obj; swd_t orig; } ini_btn[2];    /* Start, Action */

static void ini_rows(void)
{
    if (feed.initials && feed.post && !*feed.campaign) cc_stock_row("scoreini", "Score Feed Initials", "Off, On", "On", INI_HELP);
}

/* 1: this game's report waits for the players' answer */
static int ini_wanted(void)
{
    if (!ini_ready || !feed.initials || *feed.campaign) return 0;
    int found; long long v = cc_value("", "scoreini", &found);
    return !found || v == 1;            /* no menu of ours: the tick asked for it, so On */
}

/* the game's thread, feed_mu held: the game is over, its report ready */
static void ini_wait(const char *body, unsigned number, int players, const long long *sc)
{
    pthread_mutex_lock(&ini_mu);
    ini_game.on = 1; ini_game.number = number; ini_game.players = players; ini_game.at = now_ms();
    memcpy(ini_game.scores, sc, sizeof ini_game.scores);
    snprintf(ini_game.body, sizeof ini_game.body, "%s", body);
    ini_gone = NULL;
    pthread_mutex_unlock(&ini_mu);
    ini_opened = now_ms();
    __atomic_store_n(&ini_open, 1, __ATOMIC_SEQ_CST);        /* Start is ours from here: the question is on its way */
}

/* any thread: a new game started, or the service menu opened */
static void ini_cancel(const char *why)
{
    pthread_mutex_lock(&ini_mu);
    if (ini_game.on) ini_gone = why;
    pthread_mutex_unlock(&ini_mu);
}

/* the game's own high score entry: player p typed this (jjp_photos.c's table hook) */
static void ini_typed(int p, const char *name)
{
    if (!feed.initials || p < 1 || p > FEED_PLAYERS || !name || !feed.in_game) return;
    char b[INI_NAME]; size_t n = 0;
    while (*name == ' ') name++;
    for (; *name && n + 1 < sizeof b; name++) if ((unsigned char)*name >= 32 && (unsigned char)*name < 127) b[n++] = *name;
    while (n && b[n - 1] == ' ') n--;
    b[n] = 0;
    if (!n) return;
    pthread_mutex_lock(&ini_mu);
    memcpy(ini_hs[p], b, sizeof b);
    ini_hs_game[p] = feed.games;
    pthread_mutex_unlock(&ini_mu);
}

/* ---- Start and Action (the switch thread) ---- */
static void ini_press(int k, unsigned a)
{
    long t = now_ms();
    if (__atomic_load_n(&ini_open, __ATOMIC_SEQ_CST)) {
        if (t - ini_opened > 150) __atomic_add_fetch(&ini_picks, 1, __ATOMIC_SEQ_CST);
        ini_btn_until = t + INI_AFTER_MS;
        return;
    }
    if (t < ini_btn_until) return;
    if (ini_btn[k].orig) ini_btn[k].orig(a);
}
static void ini_w_start(unsigned a) { ini_press(0, a); }
static void ini_w_action(unsigned a) { ini_press(1, a); }

/* after the switches are wrapped, with modes or without */
static void ini_install(void)
{
    static const char *const names[2] = { "dswitch_start", "dswitch_action_button" };
    if (!feed.initials || !feed.armed || !feed.post || ini_btn[0].orig) return;      /* never wrapped twice */
    if (*feed.campaign) { lg("score feed: online co-op is on, so nobody is asked for initials"); return; }
    if (!state_get) state_get = (int_fn_t)sym("_Z14jjpe_state_getv");
    if (!ini_active) ini_active = (int (*)(void))sym("_Z26jjpe_enter_initials_activev");
    if (!btn_l) btn_l = (int (*)(void))sym("_Z28jjpe_is_left_flipper_pressedv");
    if (!btn_r) btn_r = (int (*)(void))sym("_Z29jjpe_is_right_flipper_pressedv");
    int got = 0;
    for (int k = 0; k < 2; k++) {
        ini_btn[k].obj = sym(names[k]);
        if (!ini_btn[k].obj) continue;
        void **slot = (void **)((char *)ini_btn[k].obj + 0x10);
        ini_btn[k].orig = (swd_t)*slot;
        if (!ini_btn[k].orig) continue;
        __atomic_store_n(slot, (void *)(k ? ini_w_action : ini_w_start), __ATOMIC_SEQ_CST);
        got |= 1 << k;
    }
    if (!phj_nt) phj_tables();
    ini_ready = state_get && btn_l && btn_r && (got & 1);
    if (ini_ready) lg("score feed: the players are asked for their initials after each game (the flippers and Start%s; %d high "
                      "score table(s) read)", got & 2 ? " or Action" : "", phj_nt);
    else lg("score feed: this game's buttons were not found, so nobody is asked and the scores go as they are");
}

/* ---- the posts ---- */
/* the report as player p's own: the same fields, then event, player, score and initials (Spike 1's) */
static size_t ini_player_json(char *o, size_t cap, const char *body, int p, long long score, const char *name)
{
    char q[2 * INI_NAME + 4];
    size_t n = strlen(body);
    if (!n || body[n - 1] != '}') return 0;
    feed_str(q, sizeof q, name);
    int m = snprintf(o, cap, "%.*s,\"event\":\"player_score\",\"player\":%d,\"score\":%lld,\"initials\":%s}", (int)(n - 1), body, p,
                     score > 0 ? score : 0, q);
    return m > 0 && (size_t)m < cap ? (size_t)m : 0;
}
static size_t ini_names_json(char *o, size_t cap, const char *body, int players, const char (*name)[INI_NAME])
{
    size_t n = strlen(body);
    if (!n || body[n - 1] != '}') return 0;
    int m = snprintf(o, cap, "%.*s,\"names\":[", (int)(n - 1), body);
    for (int p = 1; p <= players && m > 0 && (size_t)m < cap; p++) {
        char q[2 * INI_NAME + 4];
        feed_str(q, sizeof q, name[p]);
        m += snprintf(o + m, cap - (size_t)m, "%s%s", p > 1 ? "," : "", q);
    }
    if (m > 0 && (size_t)m < cap) m += snprintf(o + m, cap - (size_t)m, "]}");
    return m > 0 && (size_t)m < cap ? (size_t)m : 0;
}

static void ini_send(int p)             /* player p's, or 0: the whole game's */
{
    char b[FEED_BODY];
    size_t n = p ? ini_player_json(b, sizeof b, ini_game.body, p, ini_game.scores[p], ini.name[p])
                 : ini_names_json(b, sizeof b, ini_game.body, ini_game.players, (const char (*)[INI_NAME])ini.name);
    if (!n) {                           /* never lost for want of room: as it would have gone with nobody asked */
        lg("score feed: game %u: the initials did not fit", ini_game.number);
        if (!p) feed_push(ini_game.body, 1, ini_game.number);
        return;
    }
    feed_push(b, 1, ini_game.number);
}

static void ini_shut(void)
{
    long t = now_ms();
    ini.up = INI_SHUT;
    ini_game.on = 0; ini_gone = NULL;
    if (ini_btn_until < t + 150) ini_btn_until = t + 150;
    __atomic_store_n(&ini_open, 0, __ATOMIC_SEQ_CST);
}

/* the next player to type: one who typed a name for a high score has it already */
static void ini_next(void)
{
    while (++ini.player <= ini_game.players) {
        int p = ini.player;
        if (ini_hs_game[p] == ini_game.number && *ini_hs[p]) {
            memcpy(ini.name[p], ini_hs[p], INI_NAME);
            lg("score feed: player %d is \"%s\", from the game's own high scores", p, ini.name[p]);
            ini_send(p);
            continue;
        }
        ini.up = INI_TYPE; ini.at = ini.sel = 0; memset(ini.typed, 0, sizeof ini.typed); ini.last = now_ms();
        return;
    }
    ini_send(0);
    ini.up = INI_SENT; ini.last = now_ms();
}

static char ini_letter(int s) { return s < 26 ? (char)('A' + s) : s < 36 ? (char)('0' + s - 26) : ' '; }

static void ini_done_typing(void)
{
    char *t = ini.typed; int n = 3, p = ini.player;
    while (n && (!t[n - 1] || t[n - 1] == ' ')) t[--n] = 0;
    for (int i = 0; i < n; i++) if (!t[i]) t[i] = ' ';
    snprintf(ini.name[p], sizeof ini.name[p], "%s", t);
    lg("score feed: player %d is \"%s\"", p, ini.name[p]);
    ini_send(p);
    ini_next();
}

/* the asking ends under the players: nobody had said Yes, nothing is sent; else what is left goes as it is */
static void ini_abandon(const char *why)
{
    if (ini.up == INI_TYPE) {
        lg("score feed: game %u: %s while the players typed - sent with the initials there are", ini_game.number, why);
        for (; ini.player <= ini_game.players; ini.player++) ini_send(ini.player);
        ini_send(0);
    } else if (ini.up != INI_SENT) lg("score feed: game %u: %s before anyone answered - not sent", ini_game.number, why);
    ini_shut();
}

/* a flipper's press, or its repeat while it is held: -1 left, 1 right, 0 none.  One held since before is no press. */
static int ini_flip(long t)
{
    int now[2] = { btn_l() & 0xff, btn_r() & 0xff }, got = 0;
    for (int k = 0; k < 2; k++) {
        if (!now[k]) ini.down[k] = 0;
        else if (!ini.was[k]) { ini.down[k] = t; ini.next[k] = t + INI_REPEAT_MS; if (!got) got = k ? 1 : -1; }
        else if (ini.down[k] && t >= ini.next[k]) { ini.next[k] = t + (t - ini.down[k] > 1500 ? 60 : 120); if (!got) got = k ? 1 : -1; }
        ini.was[k] = now[k];
    }
    return got;
}

static void ini_step(long t)
{
    const char *gone = ini_gone;
    if (gone) { ini_abandon(gone); return; }
    int st = state_get(), own = ini_active && (ini_active() & 0xff), flip = ini_flip(t);
    if (ini.up == INI_SHUT) {           /* the game's attract hook ran: its state half a second on is attract (co_frame) */
        __atomic_store_n(&ini_picks, 0, __ATOMIC_SEQ_CST);
        if (t - ini_game.at < 500) return;
        if (own || gt_open) {
            if (t - ini_game.at < INI_WAIT_MS) return;
            lg("score feed: game %u: there was no moment to ask - sent as it is", ini_game.number);
            feed_push(ini_game.body, 1, ini_game.number);
            ini_shut();
            return;
        }
        memset(&ini, 0, sizeof ini);
        ini.was[0] = ini.was[1] = 1;    /* a button already down is no press */
        ini.up = INI_ASK; ini.yes = 1; ini.state = st; ini.last = t;
        ini_opened = t;
        lg("score feed: asking whether to send game %u", ini_game.number);
        return;
    }
    if (ini.up == INI_SENT) { if (t - ini.last > 1500) ini_shut(); return; }
    if (st != ini.state) { ini_abandon("the game left attract"); return; }
    int pick = 0;
    if (__atomic_load_n(&ini_picks, __ATOMIC_SEQ_CST) > 0) { __atomic_sub_fetch(&ini_picks, 1, __ATOMIC_SEQ_CST); pick = 1; }
    if (flip || pick) ini.last = t;
    if (ini.up == INI_ASK) {
        if (flip) ini.yes = flip < 0;
        if (t - ini.last >= INI_ASK_MS) { lg("score feed: game %u: nobody answered - not sent", ini_game.number); ini_shut(); return; }
        if (!pick) return;
        if (!ini.yes) { lg("score feed: game %u: the players said No - not sent", ini_game.number); ini_shut(); return; }
        lg("score feed: game %u: the players said Yes", ini_game.number);
        ini_next();
        return;
    }
    if (flip) {
        int n = ini.at ? INI_BACK + 1 : INI_BACK;       /* nothing to take back at the first letter */
        ini.sel = (ini.sel + flip + n) % n;
    }
    if (pick) {
        if (ini.sel == INI_BACK) {
            char c = ini.typed[--ini.at];
            ini.typed[ini.at] = 0;
            ini.sel = c >= 'A' ? c - 'A' : c >= '0' ? c - '0' + 26 : INI_SPACE;
        } else ini.typed[ini.at++] = ini_letter(ini.sel);
        if (ini.at == 3) { ini_done_typing(); return; }
    }
    if (t - ini.last >= INI_TYPE_MS) ini_done_typing();
}

/* every frame (render thread, mu held), before what else shows in attract: 1 while it is on the screen */
static int ini_frame(void)
{
    if (!ini_ready || !__atomic_load_n(&ini_open, __ATOMIC_SEQ_CST)) return 0;
    pthread_mutex_lock(&ini_mu);
    if (ini_game.on) ini_step(now_ms());
    pthread_mutex_unlock(&ini_mu);
    return ini.up != INI_SHUT;
}

static void ini_score_text(char *o, size_t cap, long long v)      /* 1,234,567 */
{
    char d[24]; int n = snprintf(d, sizeof d, "%lld", v > 0 ? v : 0); size_t k = 0;
    for (int i = 0; i < n && k + 2 < cap; i++) { o[k++] = d[i]; if ((n - i - 1) % 3 == 0 && i < n - 1) o[k++] = ','; }
    o[k] = 0;
}

static void ini_draw(void)
{
    if (ini.up == INI_SHUT || !gx_begin()) return;
    float W = gx.W, H = gx.H, x0 = W * 0.22f, x1 = W * 0.78f, y0 = H * 0.24f, y1 = H * 0.76f, w = x1 - x0, in = w * 0.05f;
    void *ft = gtl.font_title && jfont ? jfont(gtl.font_title) : NULL;
    void *fi = gtl.font_item && jfont ? jfont(gtl.font_item) : NULL;
    void *fh = gtl.font_hint && jfont ? jfont(gtl.font_hint) : NULL;
    unsigned panel = (gtl.panel & 0xffffff00) | 0xf0, on_bar = gtl.pick_bar & 0xff ? gtl.pick_bar : 0xffffff38;
    char s[80];
    gx.fill_rect(x0, y0, x1, y1, col(panel));            /* nearly solid: attract moves behind it */
    if (gtl.bar & 0xff) {
        gx.fill_rect(x0, y0, x1, y0 + H * 0.006f, col(gtl.bar));
        gx.fill_rect(x0, y1 - H * 0.006f, x1, y1, col(gtl.bar));
    }
#define INI_LINE(f, rgba, at, high, text) gx_text_box(f, rgba, x0 + in, y0 + H * (at), w - 2 * in, H * (high), text)
    long wait = ini.up == INI_ASK ? INI_ASK_MS : INI_TYPE_MS, left = wait - (now_ms() - ini.last);
    if (ini.up == INI_SENT) {
        INI_LINE(ft, gtl.title, 0.20f, 0.09f, "SCORES SENT");
    } else if (ini.up == INI_ASK) {
        INI_LINE(ft, gtl.title, 0.06f, 0.09f, "SEND SCORES?");
        for (int k = 0; k < 2; k++) {
            int on = k == !ini.yes;
            float bw = w * 0.32f, bx = x0 + w * (k ? 0.56f : 0.12f), by = y0 + H * 0.22f, bh = H * 0.13f;
            if (on) gx.fill_rect(bx, by, bx + bw, by + bh, col(on_bar));
            gx_text_box(fi, on ? gtl.pick : gtl.item, bx, by + bh * 0.2f, bw, bh * 0.6f, k ? "NO" : "YES");
        }
    } else {
        if (ini_game.players > 1) snprintf(s, sizeof s, "PLAYER %d - ENTER YOUR INITIALS", ini.player);
        else snprintf(s, sizeof s, "ENTER YOUR INITIALS");
        INI_LINE(ft, gtl.title, 0.035f, 0.055f, s);
        ini_score_text(s, sizeof s, ini_game.scores[ini.player]);
        INI_LINE(fi, gtl.pick, 0.105f, 0.045f, s);
        float cw = w * 0.13f, gap = w * 0.03f, cx = x0 + (w - 3 * cw - 2 * gap) / 2, cy = y0 + H * 0.175f, ch = H * 0.13f;
        for (int i = 0; i < 3; i++, cx += cw + gap) {
            char c[2] = { ini.typed[i], 0 };
            if (i == ini.at) { gx.fill_rect(cx, cy, cx + cw, cy + ch, col(on_bar)); if (ini.sel < INI_SPACE) c[0] = ini_letter(ini.sel); }
            gx.fill_rect(cx, cy + ch, cx + cw, cy + ch + H * 0.006f, col(i == ini.at ? gtl.pick : gtl.item));
            if (*c) gx_text_box(fi, i == ini.at ? gtl.pick : gtl.item, cx, cy + ch * 0.12f, cw, ch * 0.76f, c);
        }
        /* the letters either side of the one the flippers are on */
        int n = ini.at ? INI_BACK + 1 : INI_BACK;
        float lw = w * 0.9f / 9, lx = x0 + w * 0.05f, ly = y0 + H * 0.345f, lh = H * 0.055f;
        for (int d = -4; d <= 4; d++, lx += lw) {
            int k = (ini.sel + d + n) % n;
            char c[2] = { ini_letter(k), 0 };
            if (!d) gx.fill_rect(lx, ly - H * 0.008f, lx + lw, ly + lh + H * 0.008f, col(on_bar));
            gx_text_box(fi, d ? gtl.item : gtl.pick, lx + lw * 0.08f, ly, lw * 0.84f, lh, k == INI_SPACE ? "SPACE" : k == INI_BACK ? "BACK" : c);
        }
    }
    if (ini.up != INI_SENT) {
        size_t n = (size_t)snprintf(s, sizeof s, "FLIPPERS TO CHOOSE - START TO CONFIRM");
        if (left <= INI_COUNT_MS && left > 0) snprintf(s + n, sizeof s - n, "   %ld", left / 1000 + 1);
        INI_LINE(fh, gtl.hint_rgba, 0.455f, 0.035f, s);
    }
#undef INI_LINE
    gx_end();
}
