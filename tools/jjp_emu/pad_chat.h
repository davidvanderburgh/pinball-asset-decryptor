/* pad_chat.h - PAD-2580: the vote in a streamer's Twitch chat, the part the C runtimes that share jjp_feed.c have in
 * common (Jersey Jack, Pinball Brothers, Chicago Gaming).  jjp_feed.c includes it last.  Stern's is
 * pad_mode_runtime.c's "PAD-2555"; this says and does the same.
 *
 * The app reads the chat and counts; the machine asks it once a second during a game (POST /chat beside the feed's own
 * address), draws the vote, and does what won.  The app says it has votes on in its answer to a live event ("chat":1);
 * without that this never asks.  What is asked and answered: core/twitch_votes.py `Rounds.machine`.
 *
 * Three threads at most, and none waits for another: the asking has one of its own, so an app that hangs holds up
 * neither a score nor the game; the game's calls are made only in chat_step(), which the host calls from the thread its
 * modes run on; the picture is drawn from a copy (chat_look, then chat_panel), in another process if need be.
 *
 * What a host does: sets chat_host and calls chat_on() once the feed is armed; chat_step() some 20 times a second or
 * more; chat_panel() each frame with what chat_look() gave. */
#define ct_eq(a, b)  (!strcmp(a, b))
#define CT_POLL_MS   1000
#define CT_WAIT_MS   30000                      /* how long a win waits for its turn */
#define CT_TRY_MS    500
#define CT_LAST_MS   15000                      /* how long a handicap lasts */
#define CT_FADE_MS   250
#define CT_NAME      40
#define CT_CAN_MAX   96
#define CT_CAN_BYTES 8192
#define CT_ALL_MAX   (CT_CAN_BYTES + 1024)

struct ct_set {
    unsigned id, left, votes, win, n, v[4];
    int want;
    char state[8], act[40], opt[4][CT_NAME];
};

/* what the glass needs, plain data: PB's rules process hands it to its screen process */
struct chat_view {
    int up, bad;                                /* bad: what won could not be done */
    long left_ms;                               /* when s.left was said (now_ms) */
    struct ct_set s;
};

static struct {
    /* the game's side, on chat_step's thread. can(): chat_can() for each thing THIS game can do now.  act(): 1 done, 0
     * not now (*why says why, and it is tried again), -1 it never will be.  dark(1): our lights out, 0 the game's
     * again; NULL where a game has no lights of ours to hold. */
    void (*can)(void);
    int (*act)(const char *act, const char **why);
    void (*drop)(void);                         /* the win at hand is given up: nothing of it may still happen; or NULL */
    int (*dark)(int out);
} chat_host;

static pthread_mutex_t ct_mu = PTHREAD_MUTEX_INITIALIZER;
static struct {                                 /* ct_mu */
    int armed, on;                              /* on: the app has votes on */
    struct chat_view w;
    /* the asking */
    int want, over;                             /* over: the game's end is still to be told */
    unsigned tries;
    long next_ms;
    /* the game, as chat_step last saw it */
    int in_game, busy, zero;
    unsigned player, ball;
    /* the win at hand */
    unsigned did, done;                         /* the id taken on; the id `ok` and `why` are about */
    int ok, trying;
    char act[40], why[96];
    long try_ms, until_ms;
    long dark_ms;                               /* what lasts */
    /* what can be voted for, said by the host */
    int can_ready, can_full;
    unsigned can_n, can_len;
    char can[CT_CAN_BYTES];
} ct;

static int chat_wanted(void) { return ct.armed; }

/* ---- the answer (tests lift these) */
static const char *ct_num(const char *p, const char *end, unsigned *v)
{
    unsigned n = 0;
    const char *was = p;
    while (p < end && *p >= '0' && *p <= '9') {
        if (n > 400000000u) return 0;
        n = n * 10 + (unsigned)(*p++ - '0');
    }
    *v = n;
    return p == was ? 0 : p;
}

/* [["NAME", votes], ...]: the first four */
static const char *ct_opts(const char *p, const char *end, struct ct_set *o)
{
    if (p >= end || *p++ != '[') return 0;
    p = nm_ws(p, end);
    if (p < end && *p == ']') return p + 1;
    for (;;) {
        if (o->n < 4) {
            if (p >= end || *p++ != '[') return 0;
            if (!(p = nm_str(nm_ws(p, end), end, o->opt[o->n], CT_NAME))) return 0;
            p = nm_ws(p, end);
            if (p >= end || *p++ != ',') return 0;
            if (!(p = ct_num(nm_ws(p, end), end, &o->v[o->n]))) return 0;
            p = nm_ws(p, end);
            if (p >= end || *p++ != ']') return 0;
            o->n++;
        } else if (!(p = nm_skip(p, end))) return 0;
        p = nm_ws(p, end);
        if (p >= end) return 0;
        if (*p == ']') return p + 1;
        if (*p++ != ',') return 0;
        p = nm_ws(p, end);
    }
}

static int ct_read(const char *body, unsigned len, struct ct_set *o, unsigned *chat)
{
    static const struct ct_set none;
    const char *p = body, *end = body + len, *q;
    char key[16];
    unsigned want = 0;
    *o = none;
    *chat = 0;
    p = nm_ws(p, end);
    if (p >= end || *p++ != 0x7b) return 0;
    for (;;) {
        p = nm_ws(p, end);
        if (!(q = nm_str(p, end, key, sizeof key))) {
            key[0] = 0;
            if (!(q = nm_str(p, end, 0, 0))) return 0;
        }
        p = nm_ws(q, end);
        if (p >= end || *p++ != ':') return 0;
        p = nm_ws(p, end);
        if (ct_eq(key, "id")) p = ct_num(p, end, &o->id);
        else if (ct_eq(key, "left")) p = ct_num(p, end, &o->left);
        else if (ct_eq(key, "votes")) p = ct_num(p, end, &o->votes);
        else if (ct_eq(key, "win")) p = ct_num(p, end, &o->win);
        else if (ct_eq(key, "want")) p = ct_num(p, end, &want);
        else if (ct_eq(key, "chat")) p = ct_num(p, end, chat);
        else if (ct_eq(key, "state")) p = nm_str(p, end, o->state, sizeof o->state);
        else if (ct_eq(key, "do")) p = nm_str(p, end, o->act, sizeof o->act);
        else if (ct_eq(key, "opts")) p = ct_opts(p, end, o);
        else p = nm_skip(p, end);
        if (!p) return 0;
        p = nm_ws(p, end);
        if (p >= end) return 0;
        if (*p == 0x7d) break;
        if (*p++ != ',') return 0;
    }
    o->want = want != 0;
    if (o->win > o->n) o->win = 0;
    return 1;
}

static void ct_want(int want)
{
    if (want && !ct.want) ct.can_ready = 0;
    ct.want = want;
}

/* A live event's answer (the feed's thread): are votes on?  Only turned ON here: the app's "off" to /chat turns them off */
static void chat_answer(const char *resp, unsigned len)
{
    struct ct_set o;
    unsigned want, chat, at = ct.armed ? nm_body(resp, len, &want) : 0;
    if (!at || !ct_read(resp + at, len - at, &o, &chat) || !chat) return;
    pthread_mutex_lock(&ct_mu);
    int now_on = !ct.on;
    if (now_on) {
        ct.on = 1;
        ct_want(1);
        ct.tries = 0;
        ct.next_ms = 0;
    }
    pthread_mutex_unlock(&ct_mu);
    if (now_on) lg("chat: the app has votes on");
}

/* ---- what can be voted for (the host's can(), under ct_mu) */
static void chat_can(const char *act, const char *name)
{
    char t[2 * CT_NAME + 8], one[2 * CT_NAME + 64], cut[CT_NAME];
    if (ct.can_full || ct.can_n >= CT_CAN_MAX) return;
    size_t k = strlen(name);
    if (k >= sizeof cut) {                                        /* cut between letters, never inside one */
        for (k = sizeof cut - 1; k && ((unsigned char)name[k] & 0xc0) == 0x80; k--) ;
    }
    memcpy(cut, name, k);
    cut[k] = 0;
    feed_str(t, sizeof t, cut);
    int m = snprintf(one, sizeof one, "%s[\"%s\",%s]", ct.can_n ? "," : "", act, t);
    if (m <= 0 || (size_t)m >= sizeof one) return;
    if (ct.can_len + (unsigned)m >= sizeof ct.can) { ct.can_full = 1; return; }
    memcpy(ct.can + ct.can_len, one, (size_t)m + 1);
    ct.can_len += (unsigned)m;
    ct.can_n++;
}

/* what is asked: the body's length, 0 when it does not fit (ct_mu; tests lift it) */
static size_t ct_ask(char *o, size_t cap)
{
    char t[200], done[320] = "";
    int over = !ct.in_game;
    feed_str(t, sizeof t, feed.title);
    if (ct.done) {
        char w[200];
        feed_str(w, sizeof w, ct.why);
        snprintf(done, sizeof done, ",\"done\":{\"id\":%u,\"ok\":%d,\"why\":%s}", ct.done, ct.ok ? 1 : 0, w);
    }
    int can = ct.want && ct.can_ready && !over;
    int n = snprintf(o, cap, "{\"game\":%s,\"player\":%u,\"ball\":%u,\"in_play\":%d,\"busy\":%d%s%s%s%s%s}", t, ct.player, ct.ball,
                     !over, ct.busy || ct.trying ? 1 : 0, over ? ",\"over\":1" : ct.zero ? ",\"zero\":1" : "", done,
                     can ? ",\"can\":[" : "", can ? ct.can : "", can ? "]" : "");
    return n > 0 && (size_t)n < cap ? (size_t)n : 0;
}

/* what the app said (ct_mu) */
static void ct_take(const struct ct_set *o)
{
    long now = now_ms();
    int shown = ct_eq(o->state, "open") || ct_eq(o->state, "won") || ct_eq(o->state, "none");
    ct.tries = 0;
    if (ct_eq(o->state, "off")) {
        lg("chat: votes are off");
        ct.on = ct.w.up = ct.over = 0;
        return;
    }
    if (o->id != ct.w.s.id || !ct_eq(o->state, ct.w.s.state)) {
        if (ct_eq(o->state, "open")) lg("chat: vote %u is open, %u choices, %u s", o->id, o->n, o->left);
        else if (ct_eq(o->state, "won") && o->win)
            lg("chat: vote %u - \"%s\" won with %u of %u", o->id, o->opt[o->win - 1], o->v[o->win - 1], o->votes);
        else if (ct_eq(o->state, "none")) lg("chat: vote %u - nobody voted", o->id);
    }
    ct_want(o->want);
    if (ct.done && (!o->act[0] || o->id != ct.done)) ct.done = 0;         /* heard */
    if (o->act[0] && o->id && o->id != ct.did && ct.in_game) {
        ct.did = o->id;
        ct.done = 0;
        snprintf(ct.act, sizeof ct.act, "%s", o->act);
        ct.why[0] = 0;
        ct.ok = 0;
        ct.trying = 1;
        ct.try_ms = now;
        ct.until_ms = now + CT_WAIT_MS;
    }
    ct.w.up = o->n && shown && ct.in_game;
    if (ct.w.up) {                                                       /* what is on the glass is kept while it fades */
        ct.w.s = *o;
        ct.w.left_ms = now;
    } else {
        ct.w.s.id = o->id;
        snprintf(ct.w.s.state, sizeof ct.w.s.state, "%s", o->state);
    }
}

/* ---- the asking, on its own thread */
static void ct_ask_once(void)
{
    static char body[CT_ALL_MAX], req[CT_ALL_MAX + 512], resp[2048];
    const char *why = "its answer is not a vote";
    struct ct_set o;
    unsigned want, chat, at;
    size_t rl = 0, blen;
    int st = 0, ok = 0, over;
    pthread_mutex_lock(&ct_mu);
    over = !ct.in_game;
    blen = ct_ask(body, sizeof body);
    pthread_mutex_unlock(&ct_mu);
    int m = blen ? snprintf(req, sizeof req, "POST /chat HTTP/1.0\r\nHost: %s:%u\r\nUser-Agent: PAD-score-feed\r\nContent-Type: "
                            "application/json\r\nContent-Length: %zu\r\nConnection: close\r\n\r\n%s", feed.host, feed.port, blen, body) : 0;
    if (m > 0 && (size_t)m < sizeof req) {
        struct sockaddr_in sa;
        memset(&sa, 0, sizeof sa);
        sa.sin_family = AF_INET; sa.sin_port = htons((unsigned short)feed.port); sa.sin_addr = feed.ip;
        st = feed_talk(&sa, req, (size_t)m, now_ms() + FEED_LIVE_MS, resp, sizeof resp, &rl, 1, &why);
        at = st == 200 ? nm_body(resp, (unsigned)rl, &want) : 0;
        ok = at && ct_read(resp + at, (unsigned)rl - at, &o, &chat);
        if (st == 200 && !ok) why = "its answer is not a vote";
    } else why = "the question did not fit";
    pthread_mutex_lock(&ct_mu);
    ct.next_ms = now_ms() + CT_POLL_MS;
    if (ok) {
        if (over) ct.over = 0;
        ct_take(&o);
    } else if (++ct.tries >= 5) {
        lg("chat: the app is not there (%s) - no votes until it answers a live event again", why);
        ct.on = ct.over = ct.w.up = 0;
    }
    pthread_mutex_unlock(&ct_mu);
}

static void *ct_thread(void *arg)
{
    (void)arg;
    for (;;) {
        pthread_mutex_lock(&ct_mu);
        int ask = ct.on && (ct.in_game || ct.over) && now_ms() >= ct.next_ms;
        pthread_mutex_unlock(&ct_mu);
        if (ask) ct_ask_once();
        else usleep(50000);
    }
    return NULL;
}

/* once, after the feed is armed: whether this card can take votes at all */
static int chat_on(void)
{
    pthread_t t;
    if (!feed.armed || !feed.post || !feed.live || !chat_host.can || !chat_host.act) return 0;
    if (pthread_create(&t, NULL, ct_thread, NULL) != 0) { lg("chat: off - no thread to ask from"); return 0; }
    pthread_detach(t);
    ct.armed = 1;
    return 1;
}

/* ---- the game's thread: the win done, what lasts taken back, and how the game stands */
static void ct_dark_over(long now, int all)
{
    if (!ct.dark_ms || !(all || now - ct.dark_ms >= CT_LAST_MS)) return;
    ct.dark_ms = 0;
    chat_host.dark(0);
    lg("chat: the lights are the game's again");
}

static void ct_try(long now)
{
    char act[40];
    const char *why = "";
    unsigned id = ct.did;
    int r;
    if (!ct.trying || now < ct.try_ms) return;
    ct.try_ms = now + CT_TRY_MS;
    snprintf(act, sizeof act, "%s", ct.act);
    pthread_mutex_unlock(&ct_mu);                                         /* the game's calls may take their time, and other locks */
    if (ct_eq(act, "handicap lights")) {
        why = "the lights were not free";
        r = chat_host.dark ? chat_host.dark(1) : -1;
    } else r = chat_host.act(act, &why);
    pthread_mutex_lock(&ct_mu);
    if (r > 0 && ct_eq(act, "handicap lights")) ct.dark_ms = now ? now : 1;
    if (id != ct.did || (!r && now < ct.until_ms)) return;
    if (!r && chat_host.drop) chat_host.drop();
    ct.trying = 0;
    ct.done = id;
    ct.ok = r > 0;
    snprintf(ct.why, sizeof ct.why, "%s", r > 0 ? "" : why);
    lg("chat: %s %s%s%s", act, r > 0 ? "done" : "not done", r > 0 ? "" : " - ", ct.why);
}

/* in_game: a game is played.  busy: a vote should not open now (a mode of ours runs).  score: the player up's. */
static void chat_step(int in_game, unsigned player, unsigned ball, long long score, int busy)
{
    long now = now_ms();
    if (!ct.armed) return;
    pthread_mutex_lock(&ct_mu);
    if (ct.on || ct.dark_ms || ct.in_game != in_game) {
        if (!in_game && ct.in_game) {                                     /* the game is over: tell it, and give everything back */
            ct.over = ct.on;
            ct.next_ms = 0;
            if (ct.trying && chat_host.drop) chat_host.drop();
            ct.trying = 0;
            ct.done = 0;
            ct.w.up = 0;
        }
        if (in_game && !ct.in_game) ct.over = 0;
        ct_dark_over(now, !in_game || (player && player != ct.player) || (ball && ball != ct.ball));
        ct.in_game = in_game;
        if (player) ct.player = player;
        if (ball) ct.ball = ball;
        ct.busy = busy;
        ct.zero = score < 100;                                            /* 10% of it is nothing */
        if (!ct.on && ct.trying) {
            if (chat_host.drop) chat_host.drop();
            ct.trying = 0;
        }
        if (in_game && ct.on && ct.want && !ct.can_ready) {
            ct.can[0] = 0;
            ct.can_n = ct.can_len = 0;
            ct.can_full = 0;
            chat_host.can();
            ct.can_ready = 1;
            lg("chat: %u things to vote for", ct.can_n);
        }
        if (in_game) ct_try(now);
        ct.w.bad = ct.w.s.id && ct.did == ct.w.s.id && !ct.trying && !ct.ok;
    }
    pthread_mutex_unlock(&ct_mu);
}

/* ---- the glass: Stern's panel (ct_panel), in its 1360 x 768; the host's box and text scale it to the screen */
static void chat_look(struct chat_view *w)
{
    pthread_mutex_lock(&ct_mu);
    *w = ct.w;
    pthread_mutex_unlock(&ct_mu);
}

enum { CT_LEFT, CT_CENTER, CT_RIGHT };
struct chat_pen {
    void (*box)(float x, float y, float w, float h, unsigned rgb, float a);
    /* s with its top at y, `size` high, no wider than `most` (made smaller); x is its left, middle or right */
    void (*text)(const char *s, float x, float y, float size, float most, int align, unsigned rgb, float a);
};
static struct {
    float a, bar[4];
    long ms;
    unsigned id;
    struct chat_view w;
} cg;

#define CT_X   884.0f
#define CT_Y   36.0f
#define CT_W   440.0f
#define CT_ROW 56.0f

/* is there a panel to draw?  One step of its fade and its bars. */
static int chat_moves(const struct chat_view *w)
{
    long now = now_ms();
    float step = cg.ms ? (float)(now - cg.ms) / (float)CT_FADE_MS : 0.1f;
    if (!w->up && cg.a <= 0) { cg.ms = 0; return 0; }
    if (step > 1.0f) step = 1.0f;
    cg.ms = now ? now : 1;
    if (w->up) {
        if (w->s.id != cg.id) memset(cg.bar, 0, sizeof cg.bar);
        cg.id = w->s.id;
        cg.w = *w;
        cg.a = cg.a + step > 1.0f ? 1.0f : cg.a + step;
    } else cg.a = cg.a - step < 0 ? 0 : cg.a - step;
    for (unsigned k = 0; k < cg.w.s.n && k < 4; k++)
        cg.bar[k] += ((cg.w.s.votes ? (float)cg.w.s.v[k] / (float)cg.w.s.votes : 0) - cg.bar[k]) * step;
    return cg.a > 0;
}

static void chat_panel(const struct chat_view *now_is, const struct chat_pen *pen)
{
    char t[64];
    if (!chat_moves(now_is)) return;
    const struct ct_set *s = &cg.w.s;
    float a = cg.a, y = CT_Y, x = CT_X + (1.0f - a) * 30.0f;              /* slides 30, so its edge stays on the glass */
    unsigned accent = 0x9a5cffu;
    if (ct_eq(s->state, "open")) {
        long gone = (now_ms() - cg.w.left_ms) / 1000;
        pen->box(x, y, CT_W, 54.0f + CT_ROW * (float)s->n + 44.0f, 0x0b0714u, 0.86f * a);
        pen->box(x, y, CT_W, 5.0f, accent, a);
        pen->text("CHAT VOTE", x + 16.0f, y + 14.0f, 34.0f, 300.0f, CT_LEFT, 0xffffffu, a);
        snprintf(t, sizeof t, "%ld", (long)s->left > gone ? (long)s->left - gone : 0);
        pen->text(t, x + CT_W - 16.0f, y + 14.0f, 34.0f, 90.0f, CT_RIGHT, 0xffd040u, a);
        y += 54.0f;
        for (unsigned k = 0; k < s->n && k < 4; k++, y += CT_ROW) {
            pen->box(x + 12.0f, y, CT_W - 24.0f, CT_ROW - 8.0f, 0x2a2140u, 0.9f * a);
            if (cg.bar[k] > 0.005f) pen->box(x + 12.0f, y, (CT_W - 24.0f) * cg.bar[k], CT_ROW - 8.0f, accent, 0.85f * a);
            snprintf(t, sizeof t, "%u", k + 1);
            pen->text(t, x + 26.0f, y + 9.0f, 30.0f, 30.0f, CT_LEFT, 0xffd040u, a);
            pen->text(s->opt[k], x + 58.0f, y + 10.0f, 28.0f, 290.0f, CT_LEFT, 0xffffffu, a);
            snprintf(t, sizeof t, "%u", s->v[k]);
            pen->text(t, x + CT_W - 26.0f, y + 9.0f, 30.0f, 60.0f, CT_RIGHT, 0xffffffu, a);
        }
        pen->text("TYPE THE NUMBER IN CHAT", x + CT_W * 0.5f, y + 6.0f, 24.0f, CT_W - 32.0f, CT_CENTER, 0xc9b8f0u, a);
        return;
    }
    int won = ct_eq(s->state, "won") && s->win && s->win <= 4, bad = won && cg.w.bad;
    const char *foot = !won ? "NOBODY VOTED" : bad ? "NOT THIS TIME" : t;
    if (won) snprintf(t, sizeof t, s->votes == 1 ? "%u OF %u VOTE" : "%u OF %u VOTES", s->v[s->win - 1], s->votes);
    pen->box(x, y, CT_W, 150.0f, 0x0b0714u, 0.86f * a);
    pen->box(x, y, CT_W, 5.0f, bad ? 0x808080u : won ? 0xffd040u : accent, a);
    pen->text(won ? "CHAT CHOSE" : "CHAT VOTE", x + CT_W * 0.5f, y + 14.0f, 30.0f, CT_W - 32.0f, CT_CENTER, 0xc9b8f0u, a);
    if (won) pen->text(s->opt[s->win - 1], x + CT_W * 0.5f, y + 52.0f, 48.0f, CT_W - 32.0f, CT_CENTER, 0xffffffu, a);
    pen->text(foot, x + CT_W * 0.5f, won ? y + 112.0f : y + 66.0f, won ? 26.0f : 40.0f, CT_W - 32.0f, CT_CENTER,
              bad ? 0xffb000u : won ? 0xc9b8f0u : 0xffffffu, a);
}

/* Points were taken from player p (1 up): the feed keeps the highest score it saw, so it has to be told.  (Not under ct_mu.) */
static void chat_took(int p)
{
    if (p < 1 || p > FEED_PLAYERS || !feed_score_get) return;
    pthread_mutex_lock(&feed_mu);
    feed.scores[p] = feed_score_get(p);
    pthread_mutex_unlock(&feed_mu);
}

/* "<what><number>": the number, or -1 when `act` is something else (no sscanf: the image's glibc lacks its C23 name) */
static int chat_arg(const char *act, const char *what)
{
    size_t k = strlen(what);
    int n = 0;
    if (strncmp(act, what, k) || !act[k]) return -1;
    for (act += k; *act >= '0' && *act <= '9' && n < 100000; act++) n = n * 10 + (*act - '0');
    return *act ? -1 : n;
}

/* what an effect's points are: 10% of the score; a gift is at least 100,000 (both end in 0) */
static long long chat_points(long long score, int gift)
{
    long long p = score / 10;
    if (gift && p < 100000) p = 100000;
    return p - p % 10;
}
