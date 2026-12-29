/* jjp_week.h - PAD-2629: the challenge of the week on a JJP or Pinball Brothers game, included by jjp_feed.c.
 *
 * A mode board whose modes take turns, a week each (mode_board.h: the lines and the sums).  Stern's (PAD-2604,
 * pad_mode_runtime.c "the challenge of the week") is the model, down to its log lines.  Here: which week it is, what the
 * board's server says of it, and the words of the attract card with the leader and last week's winner:
 *
 *   GET <the board's address up to its last '/'>board/<id>/week.txt
 *     PADWEEK1 <week>|<the time at the server, seconds since 1970>
 *     top <week>|<points>|<machine>|<mode>             the best of a week near now, for each that has one
 *
 * The week turns on Monday 00:00 by the machine's own clock and time zone, never during a game.  A clock that was never
 * set, or is more than a day and a half off, is put right by the server's time (for this alone).  With neither the set's
 * modes are all offered and none counts.  The last answer is kept in wk_file, so a machine without its network still
 * shows it.
 *
 * A thread of its own asks and looks: feed_thread may wait a long time on the feed's own server.  Locks: the week turns
 * under feed_mu and then wk_mu; wk_mu alone is enough to read it, and nothing else is locked under it. */
#include <fcntl.h>
#include <sys/stat.h>
#include <time.h>

#define WK_TOPS      4
#ifndef WK_LOOK_MS                      /* (the tests' are shorter) */
#define WK_LOOK_MS   2000               /* the clock is looked at this often */
#endif
#define WK_EVERY_MS  600000             /* the server is asked this often, and */
#ifndef WK_RETRY_MS
#define WK_RETRY_MS  60000              /* this long after it did not answer */
#endif
#define WK_WAIT_MS   6000
#define WK_UNSENT_MS 300000             /* a run on its way holds the week this long at most */
#define WK_SKEW      129600L            /* a day and a half: a clock further off is not believed */
#define WK_LINES     4                  /* a card's */
#define WK_LINE      64
#ifdef WK_CARDS
_Static_assert(WK_CARDS == MB_BOARDS, "the host has room for a card a board");
#endif

struct wk_top { int week; long long points; char who[21], mode[40]; };
static pthread_mutex_t wk_mu = PTHREAD_MUTEX_INITIALIZER;
static struct {
    int on;
    struct wk_top top[MB_BOARDS][WK_TOPS];
    int week, was_set, skewed;          /* the week on now; 0 not known */
    long skew, wall;                    /* the server's clock less ours; ours when last looked at */
    int skew_ok, trouble;
    long wall_ms, look_ms, due_ms[MB_BOARDS];
    int unsent;                         /* board posts not yet sent off or given up (feed_qmu) */
    long unsent_ms;
} wk;
/* the host's: where the scores are kept, and whether a start menu is open (NULL: it has none) */
static char wk_file[600];
static int (*wk_menu_open)(void);

/* what the card can letter: capitals, digits and the plain signs */
static void wk_words(char *out, unsigned cap, const char *in, const char *end)
{
    unsigned n = 0;
    for (; in < end && *in && n + 1 < cap; in++) {
        char c = *in;
        if (c >= 'a' && c <= 'z') c = (char)(c - 32);
        if (c < ' ' || c > '~' || (c == ' ' && !n)) continue;
        out[n++] = c;
    }
    while (n && out[n - 1] == ' ') n--;
    out[n] = 0;
}

/* a number at *p up to '|' or the line's end, and past the '|': 0 when there is none */
static int wk_number(const char **p, const char *end, long long *out)
{
    const char *s = *p;
    long long v = 0;
    int d = 0;
    for (; s < end && *s >= '0' && *s <= '9' && d < 18; s++, d++) v = v * 10 + (*s - '0');
    if (!d || (s < end && *s != '|')) return 0;
    *p = s < end ? s + 1 : s;
    *out = v;
    return 1;
}

/* "<week>|<points>|<machine>|<mode>" [p, end) into t: 1 when it is one */
static int wk_top_read(const char *p, const char *end, struct wk_top *t)
{
    long long week, points;
    const char *bar;
    if (!wk_number(&p, end, &week) || !wk_number(&p, end, &points) || week < 1 || week > 999999) return 0;
    for (bar = p; bar < end && *bar != '|'; bar++) ;
    if (bar == end) return 0;
    wk_words(t->who, sizeof t->who, p, bar);
    wk_words(t->mode, sizeof t->mode, bar + 1, end);
    t->week = (int)week;
    t->points = points;
    return t->who[0] != 0;
}

/* a server's answer into top[]: its time, or 0 when it is no such answer */
static long wk_read(const char *b, unsigned len, struct wk_top *top)
{
    static const char magic[] = "PADWEEK1 ";
    const char *p = b, *end = b + len, *e;
    long long week, at;
    unsigned k, n = 0;
    for (k = 0; magic[k]; k++, p++) if (p >= end || *p != magic[k]) return 0;
    for (e = p; e < end && *e != '\n' && *e != '\r'; e++) ;
    if (!wk_number(&p, e, &week) || !wk_number(&p, e, &at) || at < 1 || at > 0x7fffffffLL) return 0;
    for (k = 0; k < WK_TOPS; k++) top[k].week = 0;
    for (p = e; p < end; p = e) {
        while (p < end && (*p == '\n' || *p == '\r')) p++;
        for (e = p; e < end && *e != '\n' && *e != '\r'; e++) ;
        if (e - p > 4 && !strncmp(p, "top ", 4) && n < WK_TOPS && wk_top_read(p + 4, e, &top[n])) n++;
    }
    for (; n < WK_TOPS; n++) top[n].week = 0;
    return (long)at;
}

static const struct wk_top *wk_top_of(unsigned b, int week)
{
    for (unsigned k = 0; week > 0 && k < WK_TOPS; k++) if (wk.top[b][k].week == week) return &wk.top[b][k];
    return NULL;
}

/* the tops, a line each: <board id> <week>|<points>|<machine>|<mode>.  Beside it first, then renamed over it. */
static void wk_keep(void)
{
    char out[MB_BOARDS * WK_TOPS * 128], tmp[620], dir[600];
    size_t n = 0;
    if (!*wk_file) return;
    for (unsigned b = 0; b < mb.n; b++)
        for (unsigned k = 0; mb.w[b].n && k < WK_TOPS; k++) {
            const struct wk_top *t = &wk.top[b][k];
            if (t->week) n += (size_t)snprintf(out + n, sizeof out - n, "%s %d|%lld|%s|%s\n", mb.b[b].id, t->week, t->points,
                                               t->who, t->mode);
        }
    snprintf(dir, sizeof dir, "%s", wk_file);
    if (strrchr(dir, '/')) { *strrchr(dir, '/') = 0; if (*dir) mkdir(dir, 0755); }
    snprintf(tmp, sizeof tmp, "%s.new", wk_file);
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    int ok = fd >= 0 && write(fd, out, n) == (ssize_t)n && fsync(fd) == 0;
    if (fd >= 0) close(fd);
    if (!ok || rename(tmp, wk_file)) lg("weekly challenge: %s could not be written", wk_file);
}

static void wk_kept(void)
{
    char raw[MB_BOARDS * WK_TOPS * 128 + 1];
    unsigned at[MB_BOARDS] = { 0 };
    int fd = *wk_file ? open(wk_file, O_RDONLY) : -1;
    if (fd < 0) return;
    ssize_t n = read(fd, raw, sizeof raw - 1);
    close(fd);
    for (ssize_t i = 0, e; i < n; i = e + 1) {
        for (e = i; e < n && raw[e] != '\n'; e++) ;
        if (e - i < 18 || raw[i + 16] != ' ') continue;
        for (unsigned b = 0; b < mb.n; b++) {
            if (strncmp(raw + i, mb.b[b].id, 16) || !mb.w[b].n || at[b] >= WK_TOPS) continue;
            if (wk_top_read(raw + i + 17, raw + e, &wk.top[b][at[b]])) at[b]++;
            else wk.top[b][at[b]].week = 0;
        }
    }
}

/* the week it is, 0 when nobody knows */
static int wk_week_now(long ms)
{
    time_t now = time(NULL), used;
    struct tm tm;
    if (wk.wall_ms) {                                   /* the clock was put forward or back: the server's say is old */
        long moved = (long)now - wk.wall - (ms - wk.wall_ms) / 1000;
        if (moved > 3600 || moved < -3600) {
            lg("weekly challenge: the machine's clock moved by %ld seconds", moved);
            wk.skew_ok = 0;
            for (unsigned b = 0; b < mb.n; b++) wk.due_ms[b] = ms;
        }
    }
    wk.wall = (long)now;
    wk.wall_ms = ms ? ms : 1;
    int set = localtime_r(&now, &tm) && tm.tm_year + 1900 >= 2024;
    int skewed = wk.skew_ok && (!set || wk.skew > WK_SKEW || wk.skew < -WK_SKEW);
    if (skewed != wk.skewed) {
        wk.skewed = skewed;
        if (skewed) lg("weekly challenge: the machine's clock is %ld seconds off the server's - the week goes by the server's",
                       wk.skew);
        else lg("weekly challenge: the week goes by the machine's clock (%ld seconds off the server's)", wk.skew);
    }
    if (!skewed && !set) return 0;
    used = skewed ? now + wk.skew : now;
    if (!localtime_r(&used, &tm) || tm.tm_year + 1900 < 2024) return 0;
    return mb_week_of(mb_days(tm.tm_year + 1900, tm.tm_mon + 1, tm.tm_mday));
}

/* (feed_mu and wk_mu held) */
static void wk_look(long now)
{
    int week = wk_week_now(now);
    if (wk.was_set && week == wk.week) return;
    wk.was_set = 1;
    wk.week = week;
    mb_week_set(week);
    if (!week) lg("weekly challenge: the machine's clock was never set - every mode is offered and none counts until the "
                  "board's server answers");
    for (unsigned b = 0; b < mb.n; b++) {
        const struct wk_top *won = wk_top_of(b, week - 1);
        if (!mb.w[b].n) continue;
        wk.due_ms[b] = now;
        if (!week) continue;
        lg("weekly challenge: week %d has %s (turn %u of %u), its best run goes to http://%s:%u as %s", week,
           mb.b[b].mode[0] ? mb.b[b].mode : "a mode this machine does not have", mb_turn(week, mb.w[b].first, mb.w[b].n) + 1,
           mb.w[b].n, mb.b[b].host, mb.b[b].port, mb.b[b].machine);
        if (won) lg("weekly challenge: last week's winner is %s with %lld", won->who, won->points);
    }
}

/* board b's server asked (the thread, no lock held while it waits) */
static void wk_ask(unsigned b)
{
    const struct mb_board *bd = &mb.b[b];
    char req[420], resp[2048];
    struct wk_top top[WK_TOPS];
    const char *slash = strrchr(bd->path, '/'), *why = NULL;
    size_t rl = 0;
    unsigned at = 0, want = 0;
    long when = 0;
    struct sockaddr_in sa;
    memset(&sa, 0, sizeof sa);
    memset(top, 0, sizeof top);
    sa.sin_family = AF_INET; sa.sin_port = htons((unsigned short)bd->port);
    memcpy(&sa.sin_addr, bd->ip, 4);
    int m = snprintf(req, sizeof req, "GET %.*sboard/%s/week.txt HTTP/1.0\r\nHost: %s:%u\r\n"
                     "User-Agent: PAD-mode-board\r\nConnection: close\r\n\r\n", slash ? (int)(slash - bd->path) + 1 : 0,
                     bd->path, bd->id, bd->host, bd->port);
    if (m <= 0 || (size_t)m >= sizeof req) why = "its address is too long";
    else {
        int st = feed_talk(&sa, req, (size_t)m, now_ms() + WK_WAIT_MS, resp, sizeof resp, &rl, 1, &why);
        if (st == 404) why = "it does not keep this board";
        else if (st && st != 200) why = "it refused";
        else if (st == 200) {
            why = NULL;
            at = nm_body(resp, (unsigned)rl, &want);
            if (!at || (want != ~0u && rl - at < want)) why = "half an answer";
            else if (!(when = wk_read(resp + at, (unsigned)rl - at, top))) why = "the answer is no week's scores";
        } else if (!why) why = "it did not answer";
    }
    pthread_mutex_lock(&wk_mu);
    if (why) {
        wk.due_ms[b] = now_ms() + WK_RETRY_MS;
        if (!wk.trouble) lg("weekly challenge: http://%s:%u gave no scores - %s", bd->host, bd->port, why);
        wk.trouble = 1;
    } else {
        wk.trouble = 0;
        wk.due_ms[b] = now_ms() + WK_EVERY_MS;
        wk.skew = when - (long)time(NULL);
        wk.skew_ok = 1;
        struct wk_top *was = wk.top[b];
        int changed = 0;
        for (unsigned k = 0; k < WK_TOPS; k++)
            changed |= top[k].week != was[k].week || (top[k].week && (top[k].points != was[k].points
                       || strcmp(top[k].who, was[k].who) || strcmp(top[k].mode, was[k].mode)));
        if (changed) {
            memcpy(was, top, sizeof top);
            for (unsigned k = 0; k < WK_TOPS; k++)
                if (top[k].week) lg("weekly challenge: week %d's best is %s with %lld, %s", top[k].week, top[k].who,
                                    top[k].points, top[k].mode);
            wk_keep();
        }
    }
    pthread_mutex_unlock(&wk_mu);
}

static void wk_sending(int n)
{
    wk.unsent += n;
    wk.unsent_ms = now_ms();
}

/* a run of ours is on the board: its leader may be another now */
static void wk_posted(unsigned b)
{
    pthread_mutex_lock(&wk_mu);
    if (wk.on && b < mb.n && mb.w[b].n) wk.due_ms[b] = now_ms();
    pthread_mutex_unlock(&wk_mu);
}

/* The week never turns while a game is on, nor before the last one's runs are sent off, nor under an open start menu. */
static void wk_tick(void)
{
    long now = now_ms();
    pthread_mutex_lock(&feed_mu);
    int in_game = feed.in_game;
    pthread_mutex_unlock(&feed_mu);
    if (in_game) return;
    unsigned b;
    pthread_mutex_lock(&wk_mu);
    int look = !wk.was_set || now - wk.look_ms >= WK_LOOK_MS;
    for (b = 0; b < mb.n && !(mb.w[b].n && now - wk.due_ms[b] >= 0); b++) ;
    pthread_mutex_unlock(&wk_mu);
    if (look) {
        pthread_mutex_lock(&feed_qmu);
        int wait = wk.unsent > 0 && now - wk.unsent_ms < WK_UNSENT_MS;
        pthread_mutex_unlock(&feed_qmu);
        if (!wait && !(wk_menu_open && wk_menu_open())) {
            pthread_mutex_lock(&feed_mu);
            if (!feed.in_game) {
                pthread_mutex_lock(&wk_mu);
                wk.look_ms = now;
                wk_look(now);
                pthread_mutex_unlock(&wk_mu);
            }
            pthread_mutex_unlock(&feed_mu);
        }
    }
    if (b < mb.n) wk_ask(b);
}

static void *wk_thread(void *arg)
{
    (void)arg;
    for (;; usleep(500000)) wk_tick();
    return NULL;
}

/* After feed_load, with the host's wk_file and wk_menu_open set. */
static void wk_arm(void)
{
    pthread_t t;
    for (unsigned b = 0; b < mb.n; b++) wk.on |= mb.w[b].n != 0;
    if (!wk.on) return;
    tzset();
    wk_kept();
    if (pthread_create(&t, NULL, wk_thread, NULL) != 0) { wk.on = 0; lg("weekly challenge: FAIL - no thread to ask from"); return; }
    pthread_detach(t);
    lg("weekly challenge: on - the leader and last week's winner are shown between games");
}

/* why mode `name` may not start now: another mode has the week; NULL when it may */
static const char *wk_hold(const char *name)
{
    if (!wk.on || !name) return NULL;
    pthread_mutex_lock(&wk_mu);
    int waits = mb_week_waits(name);
    pthread_mutex_unlock(&wk_mu);
    return waits ? "it waits for its week" : NULL;
}

/* 1,234,500 */
static void wk_points(char *out, size_t cap, long long v)
{
    char d[24];
    int n = snprintf(d, sizeof d, "%lld", v < 0 ? 0 : v);
    size_t o = 0;
    for (int i = 0; i < n && o + 2 < cap; i++) {
        if (i && (n - i) % 3 == 0) out[o++] = ',';
        out[o++] = d[i];
    }
    out[o] = 0;
}

/* how many attract cards there can be: one a weekly board */
static int wk_cards(void)
{
    int n = 0;
    for (unsigned b = 0; wk.on && b < mb.n; b++) n += mb.w[b].n != 0;
    return n;
}

/* The words of attract card k: this week's mode and its leader, then last week's winner.  How many lines, 0 when there
 * is no such card (a card a weekly board, none while the week is not known). */
static int wk_card(int k, char (*line)[WK_LINE])
{
    int n = 0;
    char pts[32];
    if (!wk.on || k < 0) return 0;
    pthread_mutex_lock(&wk_mu);
    for (unsigned b = 0; wk.week && b < mb.n; b++) {
        if (!mb.w[b].n) continue;
        const struct wk_top *t = wk_top_of(b, wk.week), *won = wk_top_of(b, wk.week - 1);
        const char *mode = mb.b[b].mode[0] ? mb.b[b].mode : t ? t->mode : "";
        if ((!*mode && !won) || k--) continue;
        if (*mode) {
            char w[40];
            wk_words(w, sizeof w, mode, mode + strlen(mode));
            snprintf(line[n++], WK_LINE, "THIS WEEK: %s", w);
            if (t) { wk_points(pts, sizeof pts, t->points); snprintf(line[n++], WK_LINE, "%s  %s", t->who, pts); }
            else snprintf(line[n++], WK_LINE, "NO SCORE YET");
        }
        if (won) {
            wk_points(pts, sizeof pts, won->points);
            snprintf(line[n++], WK_LINE, "LAST WEEK'S WINNER");
            snprintf(line[n++], WK_LINE, "%s  %s", won->who, pts);
        }
        break;
    }
    pthread_mutex_unlock(&wk_mu);
    return n;
}
