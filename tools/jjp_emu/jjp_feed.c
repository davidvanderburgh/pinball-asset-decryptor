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
 *            most twice a second while scores change), ball_end, game_end
 *
 * scorefeed.cfg, beside the modes (plugins/jjp/score_feed.py writes it in the title's mode folder):
 *
 *   feed http://192.168.1.50:8080/scores   where to post (an IPv4 address: a name lookup could hang)
 *   title The Godfather 02.03              the report's game
 *   port Godfather 02.03                   the report's port
 *   live                                   the events while a game is played too
 *   initials                               PAD-2645: the players are asked first, and send their initials (jjp_initials.c)
 *   lights <effect> <#rrggbb> <speed>      PAD-2816: the playfield's lamps meanwhile (no line: a fire; `lights none`: none)
 *   off                                    the owner unticked it (the address is kept for the tick's return)
 *   board <what the app wrote>             a mode board this machine is on (PAD-2293, mode_board.h), up to 4: they
 *                                          are posted to with the feed off or without an address too
 *   weekly, weekmode <what the app wrote>  after its board: a challenge of the week (PAD-2629, jjp_week.h)
 *
 * When a game ends.  The game's own hook lists say it: HookGameStart_ starts one, HookAttractModeStart_ after it
 * is its end (after the initials are entered: the scores stay on the game's score panel till the next start).  A new
 * game started with no attract between ends it too when its last ball was over (PAD-2412: Start pressed on the end
 * screens; the last player's ball ended with no balls left and no ball started since).  Started mid-game (Start held:
 * a reset), or left for the service menu (HookDiagStart_), it is never reported.  A title with no attract list falls back to the game's state: back to the attract state with no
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
#define FEED_SCORE_MS   500         /* a score event at most this often */
#define FEED_QUEUE      32
#define FEED_BODY       1536        /* PAD-2137: room for online co-op's fields */
#define FEED_PLAYERS    4
#define FEED_COUNTS     8           /* PAD-2137: the online counts one game's report carries (Stern's FEED_COUNTS) */
#define FEED_WORD_MAX   32          /* a campaign, team or machine name, NUL included (Stern's) */
#define FEED_KEY_MAX    48
#define FEED_NAME_MAX   24          /* a count's name */
#define FEED_MODES      16          /* PAD-2633: modes running at once that the live events follow */
#define FEED_MODE_MAX   64          /* a mode's name in one */

/* board: PAD-2293, 1 up: the mode board it is for (always a report), 0 the score feed's own */
typedef struct { char body[FEED_BODY]; int report, board; unsigned number; } feed_item;

static struct {
    int armed, live, off;
#ifdef FEED_ASKS
    int initials;                           /* PAD-2645 */
    char lights[64];                        /* PAD-2816 */
#endif
    int post;                       /* PAD-2293: there is a feed to post to (armed without it: mode boards only) */
    char url[256], host[96], path[160], title[64], port_name[64];
    unsigned port;
    struct in_addr ip;
    /* the game, on the game's thread (feed_mu) */
    int in_game, players, player;
    unsigned ball[FEED_PLAYERS + 1];
    long long scores[FEED_PLAYERS + 1];
    long long sent_scores[FEED_PLAYERS + 1];
    int sent_players;
    char mode[FEED_MODES][FEED_MODE_MAX];   /* PAD-2633: the modes said to run */
    int n_modes;
    long score_ms;
    unsigned games, seq;
    int attract_hooked;
    int last_over;                  /* PAD-2412: the last player's last ball ended, and no ball has started since */
    int attract_state;
    /* PAD-2137: online co-op (PAD-1479's scorefeed.cfg lines) and this game's online counts (feed_mu) */
    char campaign[FEED_WORD_MAX], team[FEED_WORD_MAX], machine[FEED_WORD_MAX], key[FEED_KEY_MAX];
    char count_name[FEED_COUNTS][FEED_NAME_MAX];
    long long count_val[FEED_COUNTS];
    int n_counts, counts_full_said;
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
static int (*feed_balls_left)(void);    /* the player up's balls after this one: 0 on the last */
/* what the start menu made the game: jjpmodes.c's game types (PAD-1512); the harness leaves it out */
static void feed_game_type(char *type, size_t tcap, char *chal, size_t ccap);
/* PAD-2645: jjp_initials.c, which holds a finished report till the players have answered.  The other makers' runtimes that
 * build this file have no such screen */
#ifdef FEED_ASKS
static int ini_wanted(void);
static void ini_wait(const char *body, unsigned number, int players, const long long *sc), ini_cancel(const char *why);
#else
#define ini_wanted() 0
#define ini_wait(body, number, players, sc) ((void)0)
#define ini_cancel(why) ((void)0)
#endif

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

#define MB_FMT snprintf
#include "mode_board.h"                 /* PAD-2293: the mode boards (feed_mu; the thread only reads the lines) */
_Static_assert(MB_JSON_MAX <= FEED_BODY, "a board's post fits the queue");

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

/* 1 when the cfg asks for the feed and its address is one the thread can post to, or names a mode board (PAD-2293) */
#include "jjp_room_lights.h"            /* PAD-2529: room lights, beside the feed or alone */
static int feed_load_address(void);
static int feed_load(const char *dir)
{
    char path[700], line[MB_LINE_MAX + 8];
    snprintf(path, sizeof path, "%s/" FEED_CFG, dir);
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    for (int whole = 1, start; fgets(line, sizeof line, f); ) {
        start = whole;
        whole = strchr(line, '\n') != NULL;
        if (!start) continue;                         /* PAD-2529: the rest of a line longer than any of the feed's */
        if (!strncmp(line, "feed ", 5)) feed_word(line + 5, feed.url, sizeof feed.url);
        else if (!strncmp(line, "title ", 6)) feed_word(line + 6, feed.title, sizeof feed.title);
        else if (!strncmp(line, "port ", 5)) feed_word(line + 5, feed.port_name, sizeof feed.port_name);
        else if (!strncmp(line, "live", 4) && (line[4] == '\n' || line[4] == '\r' || !line[4])) feed.live = 1;
#ifdef FEED_ASKS
        else if (!strncmp(line, "initials", 8) && (line[8] == '\n' || line[8] == '\r' || !line[8])) feed.initials = 1;   /* PAD-2645 */
        else if (!strncmp(line, "lights ", 7)) feed_word(line + 7, feed.lights, sizeof feed.lights);       /* PAD-2816 */
#endif
        else if (!strncmp(line, "off", 3) && (line[3] == '\n' || line[3] == '\r' || !line[3])) feed.off = 1;
        else if (!strncmp(line, "online ", 7)) feed_word(line + 7, feed.campaign, sizeof feed.campaign);   /* PAD-2137 */
        else if (!strncmp(line, "team ", 5)) feed_word(line + 5, feed.team, sizeof feed.team);
        else if (!strncmp(line, "machine ", 8)) feed_word(line + 8, feed.machine, sizeof feed.machine);
        else if (!strncmp(line, "key ", 4)) feed_word(line + 4, feed.key, sizeof feed.key);
        else if (!strncmp(line, "board ", 6)) {                                        /* PAD-2293 */
            const char *bad = mb_line(line + 6);
            if (bad) lg("mode boards: a board line was left out - %s", bad);
        } else if (!strncmp(line, "weekly ", 7)) {                                     /* PAD-2629 */
            const char *bad = mb_weekly_line(line + 7);
            if (bad) lg("mode boards: a weekly line was left out - %s", bad);
        } else if (!strncmp(line, "weekmode ", 9)) {
            const char *bad = mb_weekmode_line(line + 9);
            if (bad) lg("mode boards: a weekmode line was left out - %s", bad);
        }
    }
    fclose(f);
    for (unsigned b = 0; b < mb.n; b++)
        if (!mb.w[b].n) lg("mode boards: runs of \"%s\" are posted to http://%s:%u as \"%s\"", mb.b[b].mode, mb.b[b].host, mb.b[b].port,
           mb.b[b].machine);
    jl_load(dir);                                     /* PAD-2529: before the feed says it has no address */
    feed.post = feed_load_address();
    if (!feed.post) { feed.live = 0; *feed.campaign = 0; }
    return RL_ANY || feed.post || mb.n;
}

/* 1 when the feed itself is on and can be posted to */
static int feed_load_address(void)
{
    if (feed.off) { lg("score feed: off (%s says so)", FEED_CFG); return 0; }
    if (!*feed.url && RL_ANY) return 0;                 /* PAD-2529: the lights alone */
    if (!*feed.url) { lg("score feed: off - %s names no address", FEED_CFG); return 0; }
    if (!feed_parse_url(feed.url, feed.host, sizeof feed.host, &feed.port, feed.path, sizeof feed.path)
        || inet_pton(AF_INET, feed.host, &feed.ip) != 1) {
        lg("score feed: off - %s is not an http:// address with an IPv4 server", feed.url);
        return 0;
    }
    if (*feed.campaign)
        lg("score feed: online co-op - campaign \"%s\", team \"%s\", machine \"%s\"%s", feed.campaign, feed.team,
           feed.machine, *feed.key ? ", with a join key" : "");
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

/* PAD-2137: online co-op's fields, as Stern's report carries them after "insider": the campaign, team, machine and
 * join key (with a campaign), then the game's counts (with a campaign, or any count).  Appended to a report `o` of
 * `n` bytes ending '}'; the new length, or 0 when it does not fit.  (tests lift it) */
static size_t feed_online_json(char *o, size_t n, size_t cap, const char *campaign, const char *team,
                               const char *machine, const char *key, int ncounts,
                               const char (*names)[FEED_NAME_MAX], const long long *vals)
{
    if (!*campaign && !ncounts) return n;
    if (!n || o[n - 1] != '}') return 0;
    n--;
    char a[2 * FEED_KEY_MAX + 8], b[2 * FEED_WORD_MAX + 8], c[2 * FEED_WORD_MAX + 8], d[2 * FEED_KEY_MAX + 8];
    int m;
    if (*campaign) {
        feed_str(a, sizeof a, campaign); feed_str(b, sizeof b, team); feed_str(c, sizeof c, machine);
        feed_str(d, sizeof d, key);
        m = snprintf(o + n, cap - n, ",\"campaign\":%s,\"team\":%s,\"machine\":%s,\"key\":%s", a, b, c, d);
        if (m <= 0 || (size_t)m >= cap - n) return 0;
        n += (size_t)m;
    }
    m = snprintf(o + n, cap - n, ",\"counts\":{");
    if (m <= 0 || (size_t)m >= cap - n) return 0;
    n += (size_t)m;
    for (int i = 0; i < ncounts && i < FEED_COUNTS; i++) {
        feed_str(a, sizeof a, names[i]);
        m = snprintf(o + n, cap - n, "%s%s:%lld", i ? "," : "", a, vals[i]);
        if (m <= 0 || (size_t)m >= cap - n) return 0;
        n += (size_t)m;
    }
    if (n + 3 > cap) return 0;
    o[n++] = '}'; o[n++] = '}'; o[n] = 0;
    return n;
}

/* PAD-2137: a count's name is letters, digits and _ - . (up to 23), as on Stern */
static int feed_count_name_ok(const char *s)
{
    size_t n = 0;
    if (!s) return 0;
    for (; s[n]; n++) {
        char c = s[n];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-' || c == '.'))
            return 0;
    }
    return n >= 1 && n < FEED_NAME_MAX;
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

/* PAD-2633: a mode event's own fields, after the body's others: Stern's ("card" is a mode of the card's own) */
static size_t feed_mode_json(char *o, size_t n, size_t cap, const char *mode)
{
    char m[2 * FEED_MODE_MAX + 200];
    feed_str(m, sizeof m, mode);
    int k = snprintf(o + n - 1, cap - n + 1, ",\"mode\":%s,\"kind\":\"card\"}", m);
    return k > 0 && (size_t)k < cap - n + 1 ? n - 1 + (size_t)k : 0;
}

#include "pad_names.h"                  /* PAD-2467: the players' names */
static int chat_wanted(void);            /* PAD-2580: pad_chat.h, below */
static void chat_answer(const char *resp, unsigned len);

/* PAD-2629: a run of a board's was put in the queue (1), or was sent or given up (-1): feed_qmu */
static void wk_sending(int n);
static void wk_posted(unsigned b);

/* ---- the queue ---------------------------------------------------------------------------------------------- */
static void feed_push_to(int board, const char *body, int report, unsigned number)
{
    pthread_mutex_lock(&feed_qmu);
    if (feed.head - feed.tail >= FEED_QUEUE) {
        /* full: a live event makes room by dropping the oldest live one; a report always gets in */
        unsigned i;
        for (i = feed.tail; i != feed.head && feed.q[i % FEED_QUEUE].report; i++) ;
        if (i == feed.head || !report) {
            pthread_mutex_unlock(&feed_qmu);
            if (report) lg("%s: game %u DROPPED - %d reports wait already", board ? "mode boards" : "score feed", number,
                           FEED_QUEUE);
            return;
        }
        for (; i != feed.tail; i--) feed.q[i % FEED_QUEUE] = feed.q[(i - 1) % FEED_QUEUE];
        feed.tail++;
    }
    feed_item *it = &feed.q[feed.head % FEED_QUEUE];
    snprintf(it->body, sizeof it->body, "%s", body);
    it->report = report; it->number = number; it->board = board;
    if (board) wk_sending(1);
    feed.head++;
    pthread_cond_signal(&feed_qcv);
    pthread_mutex_unlock(&feed_qmu);
}

static void feed_push(const char *body, int report, unsigned number) { feed_push_to(0, body, report, number); }

/* ---- the send (the feed's own thread) ------------------------------------------------------------------------ */
static long feed_left(long until) { long l = until - now_ms(); return l > 0 ? l : 0; }

/* One request sent to an address and its answer read into resp (NUL-terminated, *rl bytes): until its first line, or with
 * `whole` until all of it that nm_whole waits for.  The HTTP status, 0 with *why when it went wrong. */
static int feed_talk(const struct sockaddr_in *sa, const char *req, size_t m, long until, char *resp, size_t cap, size_t *rl,
                     int whole, const char **why)
{
    int fd = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0) { *why = "no socket"; return 0; }
    struct pollfd pf = { fd, POLLOUT, 0 };
    *rl = 0;
    if (connect(fd, (const struct sockaddr *)sa, sizeof *sa) != 0) {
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
    while (sent < m) {
        ssize_t got = send(fd, req + sent, m - sent, MSG_NOSIGNAL | MSG_DONTWAIT);
        if (got > 0) { sent += (size_t)got; continue; }
        if (got < 0 && (errno == EAGAIN || errno == EINTR) && feed_left(until)) {
            pf.events = POLLOUT; poll(&pf, 1, (int)feed_left(until)); continue;
        }
        *why = "the server hung up while it was sent"; close(fd); return 0;
    }
    while (whole ? !nm_whole(resp, (unsigned)*rl, (unsigned)cap) : *rl < 12) {
        if (*rl + 1 >= cap) break;
        pf.events = POLLIN;
        if (poll(&pf, 1, (int)feed_left(until)) <= 0) break;
        ssize_t got = read(fd, resp + *rl, cap - 1 - *rl);
        if (got <= 0) break;
        *rl += (size_t)got;
    }
    close(fd);
    resp[*rl] = 0;
    if (*rl < 12 || strncmp(resp, "HTTP/1.", 7) || resp[8] != ' ') {
        *why = *rl ? "the server's answer is not HTTP" : "the server sent no answer";
        return 0;
    }
    int st = (resp[9] - '0') * 100 + (resp[10] - '0') * 10 + (resp[11] - '0');
    if (st < 200 || st > 299) *why = "the server refused it";
    return st;
}

/* One POST of body to the feed's address (board 0) or, signed, to a mode board's (1 up, PAD-2293); the HTTP status
 * (2xx: taken), 0 with *why when it went wrong.  answer (NM_ANSWER bytes): ask for the players' names, and the answer
 * whole (PAD-2467); NULL: the status is enough. */
static int feed_post(int board, const char *body, long timeout_ms, char *answer, size_t *alen, const char **why)
{
    char req[FEED_BODY + 768], resp[64], sign[128] = "";
    const struct mb_board *b = board ? &mb.b[board - 1] : NULL;
    const char *host = b ? b->host : feed.host, *path = b ? b->path : feed.path;
    unsigned port = b ? b->port : feed.port;
    long until = now_ms() + timeout_ms;
    size_t blen = strlen(body), rl;
    int m = port == 80 ? snprintf(req, sizeof req, "POST %s HTTP/1.0\r\nHost: %s\r\n", path, host)
                       : snprintf(req, sizeof req, "POST %s HTTP/1.0\r\nHost: %s:%u\r\n", path, host, port);
    if (b) {
        char hex[65];
        mb_sign((unsigned)board - 1, body, blen, hex);
        snprintf(sign, sizeof sign, "X-PAD-Sign: %s\r\n", hex);
    } else if (answer) {
        snprintf(sign, sizeof sign, "%s%s%s%s%s", names.ask ? "X-PAD-Names: " : "", names.ask ? names.ask : "",
                 names.ask ? "\r\n" : "", names.ask && names.levels ? "X-PAD-Levels: 1\r\n" : "",       /* PAD-2690 */
                 chat_wanted() ? "X-PAD-Chat: 1\r\n" : "");       /* PAD-2580 */
    }
    m += snprintf(req + m, sizeof req - (size_t)m, "User-Agent: PAD-score-feed\r\n%sContent-Type: application/json\r\n"
                  "Content-Length: %zu\r\nConnection: close\r\n\r\n%s", sign, blen, body);
    if (m <= 0 || (size_t)m >= sizeof req) { *why = "the report did not fit"; return 0; }
    struct sockaddr_in sa;
    memset(&sa, 0, sizeof sa);
    sa.sin_family = AF_INET; sa.sin_port = htons((unsigned short)port); sa.sin_addr = feed.ip;
    if (b) memcpy(&sa.sin_addr, b->ip, 4);
    if (answer) return feed_talk(&sa, req, (size_t)m, until, answer, NM_ANSWER, alen, 1, why);
    return feed_talk(&sa, req, (size_t)m, until, resp, sizeof resp, &rl, 0, why);
}

/* PAD-2467: one player's voice fetched, when there is one to fetch (the feed's thread, with nothing to send).  How long
 * till there may be one to try again, 0 when there is not. */
static long feed_voice(void)
{
    static char resp[NM_WAV_MAX];
    char path[NM_VOICE_MAX + 4], req[256];
    const char *why = NULL;
    unsigned rev = 0;
    long wait;
    size_t rl = 0;
    int p = names_want(path, sizeof path, &rev, &wait);
    if (!p) return wait;
    int m = snprintf(req, sizeof req, "GET %s HTTP/1.0\r\nHost: %s:%u\r\nUser-Agent: PAD-score-feed\r\n"
                     "Connection: close\r\n\r\n", path, feed.host, feed.port);
    struct sockaddr_in sa;
    memset(&sa, 0, sizeof sa);
    sa.sin_family = AF_INET; sa.sin_port = htons((unsigned short)feed.port); sa.sin_addr = feed.ip;
    int st = m > 0 && (size_t)m < sizeof req
           ? feed_talk(&sa, req, (size_t)m, now_ms() + FEED_LIVE_MS, resp, sizeof resp, &rl, 1, &why) : 0;
    names_voice(p, rev, resp, (unsigned)rl, st, why);
    return 1;
}

/* PAD-2293: a mode board's post, up to 3 tries: a server that said no is not asked again, one that is not there is */
static void feed_board_send(const feed_item *it)
{
    const struct mb_board *b = &mb.b[it->board - 1];
    for (int t = 1; t <= FEED_TRIES; t++) {
        const char *why = NULL;
        int st = feed_post(it->board, it->body, FEED_TIMEOUT_MS, NULL, NULL, &why);
        if (st >= 200 && st <= 299) {
            lg("mode boards: game %u posted to the board of %s at http://%s:%u (HTTP %d): %s", it->number, b->mode, b->host,
               b->port, st, it->body);
            wk_posted((unsigned)it->board - 1);                   /* PAD-2629 */
            return;
        }
        int again = mb_again(st) && t < FEED_TRIES;
        lg("mode boards: game %u not taken by the board of %s on try %d of %d - %s (HTTP %d)%s", it->number, b->mode, t,
           FEED_TRIES, st ? mb_why(st) : why, st, again ? "" : " - DROPPED");
        if (!again) return;
        usleep(FEED_RETRY_MS * 1000);
    }
}

static void *feed_thread(void *arg)
{
    (void)arg;
    for (;;) {
        feed_item it;
        pthread_mutex_lock(&feed_qmu);
        while (feed.tail == feed.head) {
            pthread_mutex_unlock(&feed_qmu);
            long wait = feed_voice();                                 /* PAD-2467: nothing to send: a voice to fetch? */
            pthread_mutex_lock(&feed_qmu);
            if (feed.tail != feed.head) break;
            if (wait > 0) {
                struct timespec ts;
                clock_gettime(CLOCK_REALTIME, &ts);
                ts.tv_nsec += (wait % 1000) * 1000000L;
                ts.tv_sec += wait / 1000 + ts.tv_nsec / 1000000000L;
                ts.tv_nsec %= 1000000000L;
                pthread_cond_timedwait(&feed_qcv, &feed_qmu, &ts);
            } else pthread_cond_wait(&feed_qcv, &feed_qmu);
        }
        it = feed.q[feed.tail % FEED_QUEUE];
        feed.tail++;
        pthread_mutex_unlock(&feed_qmu);
        const char *why = NULL;
        if (it.board) {                                               /* PAD-2293 */
            feed_board_send(&it);
            pthread_mutex_lock(&feed_qmu);
            wk_sending(-1);
            pthread_mutex_unlock(&feed_qmu);
            continue;
        }
        if (!it.report) {
            static char answer[NM_ANSWER];
            size_t alen = 0;
            unsigned start = strstr(it.body, "\"event\":\"game_start\"") ? it.number : 0;     /* PAD-2467 */
            if (now_ms() < feed.live_hold_until) {                    /* the server missed one: give it room */
                names_no_answer(start);
                continue;
            }
            int st = feed_post(0, it.body, FEED_LIVE_MS, names.ask || chat_wanted() ? answer : NULL, &alen, &why);
            if (st >= 200 && st <= 299) {
                names_answer(answer, (unsigned)alen, st, start);
                if (st == 200) chat_answer(answer, (unsigned)alen);     /* PAD-2580 */
            }
            else names_no_answer(start);
            if (st < 200 || st > 299) {
                feed.live_hold_until = now_ms() + FEED_LIVE_HOLD;
                lg("score feed: a live event not taken - %s%s", why ? why : "?", " (the next ones wait 5 s)");
            }
            continue;
        }
        for (int t = 1; t <= FEED_TRIES; t++) {
            why = NULL;
            int st = feed_post(0, it.body, FEED_TIMEOUT_MS, NULL, NULL, &why);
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

#include "jjp_week.h"                   /* PAD-2629: a board whose modes take turns, a week each */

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

/* *player*: whose event it is, 0 for the player up.  *run*: how a mode's run went, as JSON fields, or NULL */
static void feed_live_as(const char *event, const char *mode, int player, const char *run)
{
    char body[FEED_BODY];
    if (!feed.live) return;
    int pl = feed.players < 1 ? 1 : feed.players;
    size_t n = feed_live_json(body, sizeof body, event, ++feed.seq, feed.title, feed.games, now_ms(), feed_unix(), pl,
                              player ? player : feed.in_game ? feed.player : 0,
                              feed.player >= 1 ? feed.ball[player ? player : feed.player] : 0, feed.scores);
    if (n) {
        n = names_json(body, n, sizeof body, pl);             /* PAD-2467 */
        if (mode) n = feed_mode_json(body, n, sizeof body, mode);
        if (n && run) {
            int k = snprintf(body + n - 1, sizeof body - n + 1, "%s}", run);
            n = k > 0 && (size_t)k < sizeof body - n + 1 ? n - 1 + (size_t)k : 0;
        }
        if (n) feed_push(body, 0, feed.games);
    }
    memcpy(feed.sent_scores, feed.scores, sizeof feed.scores);
    feed.sent_players = feed.players;
    if (!strcmp(event, "score")) feed.score_ms = now_ms();   /* the limit (FEED_SCORE_MS) is the score events' own */
}

static void feed_live_mode(const char *event, const char *mode) { feed_live_as(event, mode, 0, NULL); }
static void feed_live(const char *event) { feed_live_mode(event, NULL); }

/* a mode's name as the live events say it: FEED_MODE_MAX - 1 bytes of it, not cut in mid-character */
static void feed_mode_cut(char out[FEED_MODE_MAX], const char *name)
{
    size_t k = strnlen(name, FEED_MODE_MAX - 1);
    if (name[k]) while (k && ((unsigned char)name[k] & 0xc0) == 0x80) k--;
    memcpy(out, name, k); out[k] = 0;
}

/* PAD-2750: a run of a mode of ours ended (feed_mu): whose it was, whether it was won, and its points.  Goes out before
 * the run's mode_end, board or no board, handicap or not.  A practice game's runs are nobody's. */
static void feed_live_result(const char *name, int player, long long points, int won)
{
    char cut[FEED_MODE_MAX], run[64], type[32] = "", chal[64] = "";
    if (!feed.live || !feed.in_game || !name || !*name || player > FEED_PLAYERS) return;
    feed_game_type(type, sizeof type, chal, sizeof chal);
    if (!strcmp(type, "practice")) return;
    feed_mode_cut(cut, name);
    snprintf(run, sizeof run, ",\"won\":%s,\"points\":%lld", won ? "true" : "false", points > 0 ? points : 0);
    feed_live_as("mode_result", cut, player < 1 ? 1 : player, run);
}

/* a score to send: one changed or a player joined, and the last was FEED_SCORE_MS ago */
static int feed_score_due(void)
{
    return feed.live && feed.in_game && now_ms() - feed.score_ms >= FEED_SCORE_MS
           && (feed.players != feed.sent_players || memcmp(feed.scores, feed.sent_scores, sizeof feed.scores));
}

/* PAD-2633: the *n* names of our modes running now (feed_mu): a live event for each that started or ended since */
static void feed_modes_are(const char *const *names, int n)
{
    char cut[FEED_MODES][FEED_MODE_MAX];
    int i, j;
    if (!feed.live || !feed.in_game) return;
    if (n > FEED_MODES) n = FEED_MODES;
    for (j = 0; j < n; j++) feed_mode_cut(cut[j], names[j]);
    for (i = 0; i < feed.n_modes; i++) {
        for (j = 0; j < n && strcmp(cut[j], feed.mode[i]); j++) ;
        if (j < n) continue;
        feed_live_mode("mode_end", feed.mode[i]);
        feed.n_modes--;
        memmove(feed.mode[i], feed.mode[i + 1], (size_t)(feed.n_modes - i) * sizeof feed.mode[0]);
        i--;
    }
    for (j = 0; j < n; j++) {
        for (i = 0; i < feed.n_modes && strcmp(cut[j], feed.mode[i]); i++) ;
        if (i < feed.n_modes || feed.n_modes >= FEED_MODES) continue;
        memcpy(feed.mode[feed.n_modes++], cut[j], FEED_MODE_MAX);
        feed_live_mode("mode_start", cut[j]);
    }
}

/* the host's, each tick, with the names of its modes that run */
static void feed_modes(const char *const *names, int n)
{
    if (!feed.armed || !feed.live) return;
    pthread_mutex_lock(&feed_mu);
    if (feed.in_game && feed_num_players) {                   /* a player who joined: the next score event says so */
        int joined = feed_num_players();
        if (joined > feed.players && joined <= FEED_PLAYERS) feed.players = joined;
    }
    feed_modes_are(names, n);
    pthread_mutex_unlock(&feed_mu);
}

/* PAD-2293: the game is over (feed_mu): a post for each mode board whose mode was played in it, made whole now, so a
 * second try is the same post */
static void feed_boards(const char *type, int players)
{
    struct { unsigned char rnd[16]; struct timespec now; long ms; unsigned number; } seed;
    char body[FEED_BODY], id[33];
    unsigned any = 0;
    for (unsigned b = 0; b < mb.n; b++) any |= (unsigned)mb_played(b);
    if (!any) return;
    if (!strcmp(type, "cooperation") || !strcmp(type, "team")) {
        lg("mode boards: game %u was a %s game - its runs are not for a board", feed.games, type);
        return;
    }
    memset(&seed, 0, sizeof seed);
    FILE *f = fopen("/dev/urandom", "rb");
    if (f) { if (fread(seed.rnd, 1, sizeof seed.rnd, f) != sizeof seed.rnd) seed.rnd[0] ^= 1; fclose(f); }
    clock_gettime(CLOCK_REALTIME, &seed.now);
    seed.ms = now_ms(); seed.number = feed.games;
    mb_game_id(id, &seed, sizeof seed);
    for (unsigned b = 0; b < mb.n; b++) {
        if (!mb_played(b)) continue;
        if (mb_json(body, sizeof body, b, feed.title, feed.port_name, feed.games, type, feed_unix(), id, (unsigned)players,
                    feed.scores + 1))
            feed_push_to((int)b + 1, body, 1, feed.games);
        else lg("mode boards: a run of %s dropped - its post does not fit", mb.b[b].mode);
    }
}

/* PAD-2293: a run of a mode ended (the host calls it where the mode does).  *no*: why it does not count on a board (a
 * handicap, a difficulty other than Medium, co-op), or NULL.  *cap*: the room the host keeps a name in: one that filled
 * it was cut, and is the board's mode that starts so. */
static int feed_board_result(const char *name, size_t cap, int player, long long points, int won, long ms, const char *no)
{
    static unsigned said;                                     /* the game whose refusal was logged */
    int ok = 0;
    if (!feed.armed || !name) return 0;
    pthread_mutex_lock(&feed_mu);
    feed_live_result(name, player, points, won);              /* PAD-2750: for the app, on a board or not */
    pthread_mutex_unlock(&feed_mu);
    if (!mb.n) return 0;
    if (strlen(name) + 1 >= cap)
        for (unsigned b = 0; b < mb.n; b++)
            if (!strncmp(mb.b[b].mode, name, cap - 1)) { name = mb.b[b].mode; break; }
    if (mb_of(name) < 0) return 0;
    if (player < 1) player = 1;                               /* a game that does not say who is up */
    pthread_mutex_lock(&feed_mu);
    if (feed.in_game && player <= FEED_PLAYERS) {
        unsigned secs = ms > 0 ? (unsigned)(ms / 1000) : 0;
        if (no) {
            if (said != feed.games) lg("mode boards: player %d's run of %s does not count - %s", player, name, no);
            said = feed.games;
        } else {
            ok = 1;
            if (mb_note(name, (unsigned)player, points, won, secs))
                lg("mode boards: player %d's best run of %s this game: %lld, %u s%s", player, name, points > 0 ? points : 0,
                   secs, won ? ", won" : "");
        }
    }
    pthread_mutex_unlock(&feed_mu);
    return ok;
}

static void feed_game_end(const char *how)
{
    char body[FEED_BODY], type[32] = "", chal[64] = "";
    feed_read();
    feed_modes_are(NULL, 0);                                  /* PAD-2633: a mode's end goes out before the game's */
    feed_game_type(type, sizeof type, chal, sizeof chal);
    if (!strcmp(type, "practice")) {                          /* PAD-2132: a practice game is no game to report */
        lg("score feed: game %u: a practice game - not posted", feed.games);
        feed_live("game_end");
        feed.in_game = 0;
        feed.player = 0;
        return;
    }
    int pl = feed.players < 1 ? 1 : feed.players;
    feed.players = pl;
    lg("score feed: game %u over (%s) - %d player(s): %lld %lld %lld %lld", feed.games, how, pl, feed.scores[1],
       feed.scores[2], feed.scores[3], feed.scores[4]);
    feed_live("game_end");                                    /* the live game_end goes out first, as on Stern */
    feed_boards(type, pl);                                    /* PAD-2293 */
    if (!feed.post) { feed.in_game = 0; feed.player = 0; return; }
    size_t n = feed_report_json(body, sizeof body, feed.title, feed.port_name, feed.games, type, chal, feed_unix(), pl,
                                feed.scores);
    if (n) n = feed_online_json(body, n, sizeof body, feed.campaign, feed.team, feed.machine, feed.key, feed.n_counts,
                                (const char (*)[FEED_NAME_MAX])feed.count_name, feed.count_val);   /* PAD-2137 */
    int ask = n && ini_wanted();                              /* PAD-2645: the initials go in place of the names */
    if (n && !ask) n = names_json(body, n, sizeof body, pl);  /* PAD-2467 */
    if (n) {
        if (feed.n_counts) lg("score feed: game %u online counts: %d", feed.games, feed.n_counts);
        if (ask) ini_wait(body, feed.games, pl, feed.scores);
        else feed_push(body, 1, feed.games);
    }
    else lg("score feed: game %u DROPPED - the report did not fit", feed.games);
    feed.in_game = 0;
    feed.player = 0;
}

static int feed_hk_game_start(void *a)
{
    (void)a;
    pthread_mutex_lock(&feed_mu);
    if (feed.in_game && feed.last_over) feed_game_end("a new game started after its last ball");
    ini_cancel("a new game started");                            /* PAD-2645 */
    if (feed.in_game)
        lg("score feed: game %u started over before its end (Start held, or a new game with no attract between) - "
           "not reported", feed.games);
    feed.in_game = 1;
    feed.last_over = 0;
    feed.games++;
    feed.players = 1; feed.player = 1; feed.n_modes = 0;
    memset(feed.ball, 0, sizeof feed.ball);
    memset(feed.scores, 0, sizeof feed.scores);
    feed.n_counts = 0; feed.counts_full_said = 0;               /* PAD-2137: each game counts from nothing */
    mb_new_game();                                              /* PAD-2293: and so do its runs */
    lg("score feed: game %u started", feed.games);
    names_game_start(feed.games, feed.live);                    /* PAD-2467: whose names hold is in the answer to this */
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
        feed.last_over = 0;
        feed_read();
        int p = feed_player_up ? feed_player_up() : 1;
        if (p < 1 || p > FEED_PLAYERS) p = 1;
        feed.player = p;
        feed.ball[p]++;
        if (was && p != was) feed_live("player_change");
        feed_live("ball_start");
        names_ball_start(p);                                    /* PAD-2467 */
    }
    pthread_mutex_unlock(&feed_mu);
    return 0;
}

static int feed_hk_ball_end(void *a)
{
    (void)a;
    pthread_mutex_lock(&feed_mu);
    if (feed.in_game) {
        feed_read();
        /* the list runs before the game moves on to the next player, so the player up is the one whose ball ended */
        feed.last_over = feed_balls_left && feed.player >= 1 && feed.player >= feed.players && feed_balls_left() == 0;
        feed_live("ball_end");
    }
    pthread_mutex_unlock(&feed_mu);
    return 0;
}

static int feed_hk_score(void *a)
{
    (void)a;
    pthread_mutex_lock(&feed_mu);
    if (feed.in_game) {
        feed_read();
        if (feed_score_due()) feed_live("score");
    }
    pthread_mutex_unlock(&feed_mu);
    return 0;
}

/* PAD-2608: HookScore_ calls only as a score is made, so the last of a quick few, held back by FEED_SCORE_MS, would
 * wait for the next one.  This sends it when its time is up, as the hook read it (no call into the game). */
static void *feed_late(void *arg)
{
    (void)arg;
    for (;;) {
        usleep(50000);
        pthread_mutex_lock(&feed_mu);
        if (feed_score_due()) feed_live("score");
        pthread_mutex_unlock(&feed_mu);
    }
    return NULL;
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
    ini_cancel("the service menu opened");                       /* PAD-2645 */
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
static int jl_hk_tilt(void *a) { (void)a; jl_tilt(); return 0; }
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
    feed_balls_left = (int (*)(void))sym("_Z34game_flow_get_balls_left_player_upv");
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
    if (feed.live && pthread_create(&t, NULL, feed_late, NULL) == 0) pthread_detach(t);
    wk_arm();                                                    /* PAD-2629 */
    if (!attract) {
        feed.attract_state = feed_state_get ? feed_state_get() : -1;
        if (pthread_create(&t, NULL, feed_watch, NULL) == 0) pthread_detach(t);
    }
    feed.armed = 1;
    {                                                            /* PAD-2529 */
        int (*balls)(void) = (int (*)(void))sym("_Z28mb_get_logical_balls_in_playv");
        if (!balls) balls = (int (*)(void))sym("_Z20mb_get_balls_in_playv");
        jl_arm(balls, RL_ANY && hook_add("HookTilt_", (void *)jl_hk_tilt, "pad room lights tilt"));
    }
    if (!feed.post) { if (mb.n) lg("mode boards: armed (no score feed)"); return; }
    lg("score feed: armed - each game's final scores are posted to %s%s (game end: %s; players %s)", feed.url,
       feed.live ? ", and each thing that happens while a game is played" : "",
       attract ? "the game's attract hook" : "back to the attract state", feed_num_players ? "counted by the game" : "seen up");
}

/* ---- PAD-2137: online co-op counts (a mode's `online` lines, jm_online_add) ---------------------------------
 * Added to this game's report; only while the feed is on and a game is being played, as on Stern. */
static int feed_online_add(const char *name, long long n)
{
    int ok = 0;
    pthread_mutex_lock(&feed_mu);
    if (feed.armed && feed.post && feed.in_game && feed_count_name_ok(name)) {
        int i;
        for (i = 0; i < feed.n_counts && strcmp(feed.count_name[i], name); i++) ;
        if (i < feed.n_counts) { feed.count_val[i] += n; ok = 1; }
        else if (feed.n_counts < FEED_COUNTS) {
            snprintf(feed.count_name[i], FEED_NAME_MAX, "%s", name);
            feed.count_val[i] = n; feed.n_counts++; ok = 1;
        }
    }
    if (!ok && feed.armed && feed.post && feed.in_game && !feed.counts_full_said) {
        feed.counts_full_said = 1;
        lg("online co-op: count \"%.30s\" not kept - %s", name ? name : "",
           feed_count_name_ok(name) ? "this game has 8 counts already" : "a count's name is letters, digits, _ - .");
    }
    pthread_mutex_unlock(&feed_mu);
    return ok;
}
static long long feed_online_count(const char *name)
{
    long long v = 0;
    pthread_mutex_lock(&feed_mu);
    for (int i = 0; name && i < feed.n_counts; i++) if (!strcmp(feed.count_name[i], name)) { v = feed.count_val[i]; break; }
    pthread_mutex_unlock(&feed_mu);
    return v;
}
static int feed_online(void) { return feed.armed && *feed.campaign; }

#include "pad_chat.h"                   /* PAD-2580: the vote in the streamer's Twitch chat */
