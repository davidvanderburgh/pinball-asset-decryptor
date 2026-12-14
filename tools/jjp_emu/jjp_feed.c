/* jjp_feed.c - PAD-2101: the score feed on a JJP game, included by jjpmodes.c.
 *
 * sandro (Pinside): "Will the Score Feed features be coming to other platforms? ... I'm most interested in JJP
 * machines!"  Stern's (PAD-1204, PAD-1575: pad_mode_runtime.c "the score feed") posts each game's final scores, and
 * with `live` each thing that happens while a game is played, to the owner's own server.  This is the same contract
 * on a JJP game, so the same server, the Network tab's API contract and the sample overlay all work unchanged:
 *
 *   report  {"source":"PAD score feed","game":...,"port":...,"game_number":n,"game_type":...,"challenge":...,
 *            "time":...,"players":n,"scores":[...],"insider":null}  once a game, at its end
 *   live    {"source":"PAD score feed","event":...,"seq":n,"game":...,"game_number":n,"ms":...,"time":...,
 *            "players":n,"player":p,"ball":b,"scores":[...]}: game_start, ball_start, player_change, score (at
 *            most once a second while scores change), ball_end, game_end
 *
 * scorefeed.cfg, beside the modes (plugins/jjp/score_feed.py writes it in the title's mode folder):
 *
 *   feed http://192.168.1.50:8080/scores   where to post (an IPv4 address: a name lookup could hang)
 *   title The Godfather 02.03              the report's game
 *   port Godfather 02.03                   the report's port
 *   live                                   the events while a game is played too
 *   off                                    the owner unticked it (the address is kept for the tick's return)
 *
 * When a game ends.  The game's own hook lists say it: HookGameStart_ starts one, HookAttractModeStart_ after it
 * is its end (after the initials are entered: the scores stay on the game's score panel till the next start).  The
 * service menu (HookDiagStart_) mid-game, or a new game started with no attract between (Start held: a reset), is
 * never reported.  A title with no attract list falls back to the game's state: back to the attract state with no
 * ball in play.  The scores are read on the game's thread at each of its hooks and kept, so a game that zeroes
 * them at attract still reports what was played.
 *
 * How it is sent: never waiting.  A thread of its own posts the reports and events, one at a time (HTTP/1.0, one
 * line of JSON); the game's hooks only copy into its queue.  A report gets 5 s to connect, send and be answered,
 * then up to 3 tries 10 s apart, then is dropped; a live event gets one try of 1.5 s, and one not taken holds the
 * next ones back 5 s (dropped, seq shows the gap). */

#include <arpa/inet.h>
#include <netinet/in.h>
#include <poll.h>
#include <sys/socket.h>

#define FEED_CFG        "scorefeed.cfg"
#define FEED_TRIES      3
#define FEED_TIMEOUT_MS 5000
#define FEED_RETRY_MS   10000
#define FEED_LIVE_MS    1500        /* a live event's one try */
#define FEED_LIVE_HOLD  5000        /* after a live event not taken */
#define FEED_SCORE_MS   1000        /* a score event at most this often */
#define FEED_QUEUE      32
#define FEED_BODY       1024
#define FEED_PLAYERS    4

typedef struct { char body[FEED_BODY]; int report; unsigned number; } feed_item;

static struct {
    int armed, live, off;
    char url[256], host[96], path[160], title[64], port_name[64];
    unsigned port;
    struct in_addr ip;
    /* the game, on the game's thread (feed_mu) */
    int in_game, players, player;
    unsigned ball[FEED_PLAYERS + 1];
    long long scores[FEED_PLAYERS + 1];
    long long sent_scores[FEED_PLAYERS + 1];
    long score_ms;
    unsigned games, seq;
    int attract_hooked;
    int attract_state;
    /* the send queue */
    feed_item q[FEED_QUEUE];
    unsigned head, tail;
    long live_hold_until;
} feed;
static pthread_mutex_t feed_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t feed_qmu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t feed_qcv = PTHREAD_COND_INITIALIZER;

/* the game's getters (sym() on the machine; the harness sets them) */
static long long (*feed_score_get)(int);
static int (*feed_player_up)(void);
static int (*feed_num_players)(void);
static int (*feed_state_get)(void);
static int (*feed_ball_flag)(void);
/* what the start menu made the game: jjpmodes.c's game types (PAD-1512); the harness leaves it out */
static void feed_game_type(char *type, size_t tcap, char *chal, size_t ccap);

/* ---- the address (tests lift these) --------------------------------------------------------------------------- */
static int feed_parse_url(const char *u, char *host, unsigned hcap, unsigned *port, char *path, unsigned pcap)
{
    unsigned n = 0, p = 0;
    const char *s;
    if (!u || strncmp(u, "http://", 7)) return 0;
    u += 7;
    for (s = u; *s && *s != ':' && *s != '/' && *s != '?'; s++) {
        if (n + 1 >= hcap || *s == ' ' || *s == '@') return 0;
        host[n++] = *s;
    }
    host[n] = 0;
    if (!n) return 0;
    *port = 80;
    if (*s == ':') {
        for (s++, n = 0; *s >= '0' && *s <= '9'; s++, n++) {
            p = p * 10u + (unsigned)(*s - '0');
            if (p > 65535u) return 0;
        }
        if (!n || !p) return 0;
        *port = p;
    }
    if (*s && *s != '/' && *s != '?') return 0;
    n = 0;
    if (*s != '/') path[n++] = '/';
    for (; *s; s++) {
        if (n + 1 >= pcap || *s == ' ' || *s == '\r' || *s == '\n') return 0;
        path[n++] = *s;
    }
    path[n] = 0;
    return 1;
}

/* ---- scorefeed.cfg -------------------------------------------------------------------------------------------- */
static void feed_word(const char *v, char *out, size_t cap)
{
    size_t n = 0;
    while (*v == ' ' || *v == '\t') v++;
    for (; *v && *v != '\r' && *v != '\n' && n + 1 < cap; v++)
        if ((unsigned char)*v >= 0x20) out[n++] = *v;
    while (n && out[n - 1] == ' ') n--;
    out[n] = 0;
}

/* 1 when the cfg asks for the feed and its address is one the thread can post to */
static int feed_load(const char *dir)
{
    char path[700], line[400];
    snprintf(path, sizeof path, "%s/" FEED_CFG, dir);
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    while (fgets(line, sizeof line, f)) {
        if (!strncmp(line, "feed ", 5)) feed_word(line + 5, feed.url, sizeof feed.url);
        else if (!strncmp(line, "title ", 6)) feed_word(line + 6, feed.title, sizeof feed.title);
        else if (!strncmp(line, "port ", 5)) feed_word(line + 5, feed.port_name, sizeof feed.port_name);
        else if (!strncmp(line, "live", 4) && (line[4] == '\n' || line[4] == '\r' || !line[4])) feed.live = 1;
        else if (!strncmp(line, "off", 3) && (line[3] == '\n' || line[3] == '\r' || !line[3])) feed.off = 1;
    }
    fclose(f);
    if (feed.off) { lg("score feed: off (%s says so)", FEED_CFG); return 0; }
    if (!*feed.url) { lg("score feed: off - %s names no address", FEED_CFG); return 0; }
    if (!feed_parse_url(feed.url, feed.host, sizeof feed.host, &feed.port, feed.path, sizeof feed.path)
        || inet_pton(AF_INET, feed.host, &feed.ip) != 1) {
        lg("score feed: off - %s is not an http:// address with an IPv4 server", feed.url);
        return 0;
    }
    return 1;
}

/* ---- the JSON ----------------------------------------------------------------------------------------------- */
static size_t feed_str(char *o, size_t cap, const char *s)
{
    size_t n = 0;
    if (cap < 3) return 0;
    o[n++] = '"';
    for (; *s && n + 8 < cap; s++) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') { o[n++] = '\\'; o[n++] = (char)c; }
        else if (c < 0x20) n += (size_t)snprintf(o + n, cap - n, "\\u%04x", c);
        else o[n++] = (char)c;
    }
    o[n++] = '"';
    o[n] = 0;
    return n;
}

static long feed_unix(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return ts.tv_sec > 1500000000L ? (long)ts.tv_sec : 0;      /* a clock never set reads 1970 */
}

static size_t feed_scores_json(char *o, size_t cap, const long long *sc, int players)
{
    size_t n = (size_t)snprintf(o, cap, "[");
    for (int p = 1; p <= players && n < cap; p++)
        n += (size_t)snprintf(o + n, cap - n, "%s%lld", p > 1 ? "," : "", sc[p] > 0 ? sc[p] : 0);
    if (n < cap) n += (size_t)snprintf(o + n, cap - n, "]");
    return n;
}

/* The game's report: the Stern report's fields, in its order (insider: JJP has no player logins). (tests lift it) */
static size_t feed_report_json(char *o, size_t cap, const char *title, const char *port_name, unsigned number,
                               const char *type, const char *chal, long t, int players, const long long *sc)
{
    char g[160], pn[160], ty[64], ch[128], s[200];
    feed_str(g, sizeof g, title); feed_str(pn, sizeof pn, port_name);
    if (*type) feed_str(ty, sizeof ty, type); else strcpy(ty, "null");
    if (*chal) feed_str(ch, sizeof ch, chal); else strcpy(ch, "null");
    feed_scores_json(s, sizeof s, sc, players);
    char tm[24];
    if (t) snprintf(tm, sizeof tm, "%ld", t); else strcpy(tm, "null");
    int n = snprintf(o, cap, "{\"source\":\"PAD score feed\",\"game\":%s,\"port\":%s,\"game_number\":%u,"
                     "\"game_type\":%s,\"challenge\":%s,\"time\":%s,\"players\":%d,\"scores\":%s,\"insider\":null}",
                     g, pn, number, ty, ch, tm, players, s);
    return n > 0 && (size_t)n < cap ? (size_t)n : 0;
}

/* A live event: the Stern live event's fields, in its order. (tests lift it) */
static size_t feed_live_json(char *o, size_t cap, const char *event, unsigned seq, const char *title, unsigned number,
                             long ms, long t, int players, int player, unsigned ball, const long long *sc)
{
    char g[160], s[200], tm[24];
    feed_str(g, sizeof g, title);
    feed_scores_json(s, sizeof s, sc, players);
    if (t) snprintf(tm, sizeof tm, "%ld", t); else strcpy(tm, "null");
    int n = snprintf(o, cap, "{\"source\":\"PAD score feed\",\"event\":\"%s\",\"seq\":%u,\"game\":%s,"
                     "\"game_number\":%u,\"ms\":%ld,\"time\":%s,\"players\":%d,\"player\":%d,\"ball\":%u,"
                     "\"scores\":%s}", event, seq, g, number, ms, tm, players, player, ball, s);
    return n > 0 && (size_t)n < cap ? (size_t)n : 0;
}

/* ---- the queue ---------------------------------------------------------------------------------------------- */
static void feed_push(const char *body, int report, unsigned number)
{
    pthread_mutex_lock(&feed_qmu);
    if (feed.head - feed.tail >= FEED_QUEUE) {
        /* full: a live event makes room by dropping the oldest live one; a report always gets in */
        unsigned i;
        for (i = feed.tail; i != feed.head && feed.q[i % FEED_QUEUE].report; i++) ;
        if (i == feed.head || !report) {
            pthread_mutex_unlock(&feed_qmu);
            if (report) lg("score feed: game %u DROPPED - %d reports wait already", number, FEED_QUEUE);
            return;
        }
        for (; i != feed.tail; i--) feed.q[i % FEED_QUEUE] = feed.q[(i - 1) % FEED_QUEUE];
        feed.tail++;
    }
    feed_item *it = &feed.q[feed.head % FEED_QUEUE];
    snprintf(it->body, sizeof it->body, "%s", body);
    it->report = report; it->number = number;
    feed.head++;
    pthread_cond_signal(&feed_qcv);
    pthread_mutex_unlock(&feed_qmu);
}

/* ---- the send (the feed's own thread) ------------------------------------------------------------------------ */
static long feed_left(long until) { long l = until - now_ms(); return l > 0 ? l : 0; }

/* One POST of body; the HTTP status (2xx: taken), 0 with *why when it went wrong. */
static int feed_post(const char *body, long timeout_ms, const char **why)
{
    char req[FEED_BODY + 512], resp[64];
    long until = now_ms() + timeout_ms;
    size_t blen = strlen(body);
    int m = feed.port == 80
        ? snprintf(req, sizeof req, "POST %s HTTP/1.0\r\nHost: %s\r\n", feed.path, feed.host)
        : snprintf(req, sizeof req, "POST %s HTTP/1.0\r\nHost: %s:%u\r\n", feed.path, feed.host, feed.port);
    m += snprintf(req + m, sizeof req - (size_t)m, "User-Agent: PAD-score-feed\r\nContent-Type: application/json\r\n"
                  "Content-Length: %zu\r\nConnection: close\r\n\r\n%s", blen, body);
    if (m <= 0 || (size_t)m >= sizeof req) { *why = "the report did not fit"; return 0; }
    int fd = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0) { *why = "no socket"; return 0; }
    struct sockaddr_in sa;
    memset(&sa, 0, sizeof sa);
    sa.sin_family = AF_INET; sa.sin_port = htons((unsigned short)feed.port); sa.sin_addr = feed.ip;
    struct pollfd pf = { fd, POLLOUT, 0 };
    if (connect(fd, (struct sockaddr *)&sa, sizeof sa) != 0) {
        if (errno != EINPROGRESS) {
            *why = errno == ECONNREFUSED ? "the server refused the connection (nothing listens on that port)"
                 : errno == EHOSTUNREACH || errno == ENETUNREACH ? "no way to the server's address"
                 : "the connection failed";
            close(fd); return 0;
        }
        if (poll(&pf, 1, (int)feed_left(until)) <= 0) { *why = "the server did not answer"; close(fd); return 0; }
        int e = 0; socklen_t el = sizeof e;
        getsockopt(fd, SOL_SOCKET, SO_ERROR, &e, &el);
        if (e) {
            *why = e == ECONNREFUSED ? "the server refused the connection (nothing listens on that port)"
                 : e == EHOSTUNREACH || e == ENETUNREACH ? "no way to the server's address" : "the connection failed";
            close(fd); return 0;
        }
    }
    size_t sent = 0;
    while (sent < (size_t)m) {
        ssize_t got = send(fd, req + sent, (size_t)m - sent, MSG_NOSIGNAL | MSG_DONTWAIT);
        if (got > 0) { sent += (size_t)got; continue; }
        if (got < 0 && (errno == EAGAIN || errno == EINTR) && feed_left(until)) {
            pf.events = POLLOUT; poll(&pf, 1, (int)feed_left(until)); continue;
        }
        *why = "the server hung up while it was sent"; close(fd); return 0;
    }
    size_t rl = 0;
    while (rl < 12) {
        pf.events = POLLIN;
        if (poll(&pf, 1, (int)feed_left(until)) <= 0) break;
        ssize_t got = read(fd, resp + rl, sizeof resp - 1 - rl);
        if (got <= 0) break;
        rl += (size_t)got;
    }
    close(fd);
    resp[rl] = 0;
    if (rl < 12 || strncmp(resp, "HTTP/1.", 7) || resp[8] != ' ') {
        *why = rl ? "the server's answer is not HTTP" : "the server sent no answer";
        return 0;
    }
    int st = (resp[9] - '0') * 100 + (resp[10] - '0') * 10 + (resp[11] - '0');
    if (st < 200 || st > 299) *why = "the server refused it";
    return st;
}

static void *feed_thread(void *arg)
{
    (void)arg;
    for (;;) {
        feed_item it;
        pthread_mutex_lock(&feed_qmu);
        while (feed.tail == feed.head) pthread_cond_wait(&feed_qcv, &feed_qmu);
        it = feed.q[feed.tail % FEED_QUEUE];
        feed.tail++;
        pthread_mutex_unlock(&feed_qmu);
        const char *why = NULL;
        if (!it.report) {
            if (now_ms() < feed.live_hold_until) continue;            /* the server missed one: give it room */
            int st = feed_post(it.body, FEED_LIVE_MS, &why);
            if (st < 200 || st > 299) {
                feed.live_hold_until = now_ms() + FEED_LIVE_HOLD;
                lg("score feed: a live event not taken - %s%s", why ? why : "?", " (the next ones wait 5 s)");
            }
            continue;
        }
        for (int t = 1; t <= FEED_TRIES; t++) {
            why = NULL;
            int st = feed_post(it.body, FEED_TIMEOUT_MS, &why);
            if (st >= 200 && st <= 299) {
                lg("score feed: game %u posted to %s (HTTP %d): %s", it.number, feed.url, st, it.body);
                break;
            }
            if (st) lg("score feed: game %u not taken on try %d of %d - %s (HTTP %d)", it.number, t, FEED_TRIES, why, st);
            else lg("score feed: game %u not taken on try %d of %d - %s", it.number, t, FEED_TRIES, why);
            if (t == FEED_TRIES) { lg("score feed: game %u DROPPED after %d tries", it.number, FEED_TRIES); break; }
            usleep(FEED_RETRY_MS * 1000);
        }
    }
    return NULL;
}

/* ---- the game (its own thread, at its hooks) ------------------------------------------------------------------ */
static void feed_read(void)
{
    if (feed_num_players) { int n = feed_num_players(); if (n > feed.players && n <= FEED_PLAYERS) feed.players = n; }
    if (feed_player_up) {
        int p = feed_player_up();
        if (p >= 1 && p <= FEED_PLAYERS && p > feed.players) feed.players = p;
    }
    if (!feed_score_get) return;
    for (int p = 1; p <= FEED_PLAYERS; p++) {
        long long s = feed_score_get(p);
        if (s > feed.scores[p]) feed.scores[p] = s;          /* a game's scores only grow; one zeroed at its end is kept */
    }
}

static void feed_live(const char *event)
{
    char body[FEED_BODY];
    if (!feed.live) return;
    int pl = feed.players < 1 ? 1 : feed.players;
    if (feed_live_json(body, sizeof body, event, ++feed.seq, feed.title, feed.games, now_ms(), feed_unix(), pl,
                       feed.in_game ? feed.player : 0, feed.player >= 1 ? feed.ball[feed.player] : 0, feed.scores))
        feed_push(body, 0, feed.games);
    memcpy(feed.sent_scores, feed.scores, sizeof feed.scores);
    if (!strcmp(event, "score")) feed.score_ms = now_ms();   /* the once-a-second limit is the score events' own */
}

static void feed_game_end(const char *how)
{
    char body[FEED_BODY], type[32] = "", chal[64] = "";
    feed_read();
    feed_game_type(type, sizeof type, chal, sizeof chal);
    int pl = feed.players < 1 ? 1 : feed.players;
    feed.players = pl;
    lg("score feed: game %u over (%s) - %d player(s): %lld %lld %lld %lld", feed.games, how, pl, feed.scores[1],
       feed.scores[2], feed.scores[3], feed.scores[4]);
    feed_live("game_end");                                    /* the live game_end goes out first, as on Stern */
    if (feed_report_json(body, sizeof body, feed.title, feed.port_name, feed.games, type, chal, feed_unix(), pl,
                         feed.scores))
        feed_push(body, 1, feed.games);
    else lg("score feed: game %u DROPPED - the report did not fit", feed.games);
    feed.in_game = 0;
    feed.player = 0;
}

static int feed_hk_game_start(void *a)
{
    (void)a;
    pthread_mutex_lock(&feed_mu);
    if (feed.in_game)
        lg("score feed: game %u started over before its end (Start held, or a new game with no attract between) - "
           "not reported", feed.games);
    feed.in_game = 1;
    feed.games++;
    feed.players = 1; feed.player = 1;
    memset(feed.ball, 0, sizeof feed.ball);
    memset(feed.scores, 0, sizeof feed.scores);
    lg("score feed: game %u started", feed.games);
    feed_live("game_start");
    pthread_mutex_unlock(&feed_mu);
    return 0;
}

static int feed_hk_ball_start(void *a)
{
    (void)a;
    pthread_mutex_lock(&feed_mu);
    if (feed.in_game) {
        int was = feed.player;
        feed_read();
        int p = feed_player_up ? feed_player_up() : 1;
        if (p < 1 || p > FEED_PLAYERS) p = 1;
        feed.player = p;
        feed.ball[p]++;
        if (was && p != was) feed_live("player_change");
        feed_live("ball_start");
    }
    pthread_mutex_unlock(&feed_mu);
    return 0;
}

static int feed_hk_ball_end(void *a)
{
    (void)a;
    pthread_mutex_lock(&feed_mu);
    if (feed.in_game) { feed_read(); feed_live("ball_end"); }
    pthread_mutex_unlock(&feed_mu);
    return 0;
}

static int feed_hk_score(void *a)
{
    (void)a;
    pthread_mutex_lock(&feed_mu);
    if (feed.in_game) {
        feed_read();
        if (feed.live && now_ms() - feed.score_ms >= FEED_SCORE_MS
            && memcmp(feed.scores, feed.sent_scores, sizeof feed.scores))
            feed_live("score");
    }
    pthread_mutex_unlock(&feed_mu);
    return 0;
}

static int feed_hk_attract(void *a)
{
    (void)a;
    pthread_mutex_lock(&feed_mu);
    feed.attract_hooked = 1;
    if (feed.in_game) feed_game_end("the game's attract");
    pthread_mutex_unlock(&feed_mu);
    return 0;
}

static int feed_hk_diag(void *a)
{
    (void)a;
    pthread_mutex_lock(&feed_mu);
    if (feed.in_game) lg("score feed: game %u left for the service menu - not reported", feed.games);
    feed.in_game = 0; feed.player = 0;
    pthread_mutex_unlock(&feed_mu);
    return 0;
}

/* A title with no attract list: the state the game is in at attract, with no ball in play, ends the game. */
static void *feed_watch(void *arg)
{
    (void)arg;
    int seen_play = 0;
    for (;;) {
        usleep(250000);
        if (feed.attract_hooked || !feed_state_get) continue;
        int st = feed_state_get();
        pthread_mutex_lock(&feed_mu);
        if (feed.in_game && st != feed.attract_state) seen_play = 1;
        if (feed.in_game && seen_play && st == feed.attract_state && !(feed_ball_flag && feed_ball_flag())) {
            feed_game_end("the game's attract state");
            seen_play = 0;
        }
        pthread_mutex_unlock(&feed_mu);
    }
    return NULL;
}

/* After load_modes: arm it when scorefeed.cfg asks (a card of only this too).  hook_add is jjpmodes.c's; the
 * hook lists are set up by the game's static constructors, so it waits for HookGameStart_'s. */
static int feed_hook_ready(const char *hook);
static int hook_add(const char *hook, void *fn, const char *name);
static void feed_install(const char *dir)
{
    if (!feed_load(dir)) return;
    for (int t = 0; t < 600 && !feed_hook_ready("HookGameStart_"); t++) usleep(100000);
    feed_score_get = (long long (*)(int))sym("_Z22score_get_player_scorei");
    feed_player_up = (int (*)(void))sym("_Z23game_flow_get_player_upv");
    feed_num_players = (int (*)(void))sym("_Z25game_flow_get_num_playersv");
    feed_state_get = (int (*)(void))sym("_Z14jjpe_state_getv");
    feed_ball_flag = (int (*)(void))sym("_Z26game_flow_get_ball_in_playv");
    if (!feed_score_get) { lg("score feed: off - this game has no score_get_player_score"); return; }
    if (!hook_add("HookGameStart_", (void *)feed_hk_game_start, "pad feed game start")) {
        lg("score feed: off - this game has no HookGameStart_ list to see a game start by");
        return;
    }
    hook_add("HookBallStart_", (void *)feed_hk_ball_start, "pad feed ball start");
    hook_add("HookDiagStart_", (void *)feed_hk_diag, "pad feed diag");
    int attract = hook_add("HookAttractModeStart_", (void *)feed_hk_attract, "pad feed attract");
    /* both read the scores as they grow, so one the game zeroes before its attract is still reported */
    hook_add("HookBallEndFinish_", (void *)feed_hk_ball_end, "pad feed ball end");
    hook_add("HookScore_", (void *)feed_hk_score, "pad feed score");
    pthread_t t;
    if (pthread_create(&t, NULL, feed_thread, NULL) != 0) { lg("score feed: FAIL - no thread to post from"); return; }
    pthread_detach(t);
    if (!attract) {
        feed.attract_state = feed_state_get ? feed_state_get() : -1;
        if (pthread_create(&t, NULL, feed_watch, NULL) == 0) pthread_detach(t);
    }
    feed.armed = 1;
    lg("score feed: armed - each game's final scores are posted to %s%s (game end: %s; players %s)", feed.url,
       feed.live ? ", and each thing that happens while a game is played" : "",
       attract ? "the game's attract hook" : "back to the attract state", feed_num_players ? "counted by the game" : "seen up");
}
