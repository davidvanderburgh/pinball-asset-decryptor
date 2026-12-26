/* pad_photos.h - PAD-2466: a photo beside a high score, on Jersey Jack's and Pinball Brothers' games.
 *
 * jjpmodes.c and padvm/pb_feed.h include it after jjp_feed.c, whose address and transport it uses.  The app's phone page
 * offers a photo after a high score and draws one finished picture of it: the photo, the initials and the score.  Between
 * games the runtime asks the app which photos there are ("GET /champions" beside the feed's own address, every
 * PH_LIST_MS), fetches one at a time, and shows it over the game's attract for PH_SHOW_MS now and then, the newest first.
 * Any button, a game or a photo removed in the app takes it off.  Nothing is kept on the machine.  An app without the
 * page answers 404: nothing is shown and nothing sent.
 *   GET /champions?game=<title>&scores=table|ask -> "PADPHOTOS1 <rev> <count>\n", then an id a line, newest first
 *   GET /champions/<id>/<W>x<H>.jpg             -> the picture, as large as the game's main screen
 *   POST to the feed's address, once the app has answered:
 *     {"source":"PAD score feed","v":1,"event":"high_score","game":..,"game_number":..,"player":..,"initials":..,"score":..}
 * "table": the runtime reads the game's own high scores and says whose is new; "ask": it cannot on this game, and the
 * phone asks for the initials after a good game.
 *
 * Whose thread does what.  A thread of its own asks and fetches (ph_work), one thing at a time: neither the game nor its
 * screen ever waits for the app.  The host calls ph_tick often (a frame, a tick) and draws the picture at the alpha it
 * says; it takes the bytes with ph_take, loads them the way its screen wants them, and says so with ph_loaded.  ph_held
 * is the picture to keep: a loaded one with another serial is the host's to let go.
 *
 * parity: Chicago Gaming's runtime includes jjp_feed.c without this file: its games have no Attract tab, so no place
 * where the app shows anything between games. */
#include <stdlib.h>

#define PH_LIST_MS      15000L      /* the list is asked for this often */
#define PH_SHOW_MS      7000L
#define PH_EVERY_MS     45000L      /* from the start of one to the start of the next */
#define PH_QUIET_MS     15000L      /* no button for this long before one is shown */
#define PH_FADE_MS      450L
#define PH_WAIT_MS      6000L       /* a list or a high score: given up after this */
#define PH_PICTURE_MS   15000L      /* a picture: the app may have to draw it first */
#define PH_HOLD_MS      600000L     /* a high score waits this long for the app */
#define PH_KEEP_MS      60000L      /* away from attract this long: the picture is let go */
#define PH_IDS          64
#define PH_ID           12
#define PH_BODY_MAX     (8u << 20)
enum { PH_NONE, PH_LIST, PH_PICTURE, PH_SAY };
struct ph_new { char name[24]; int p; unsigned game; long long score; long ms; };
static struct {
    int on, table, app;                     /* app: it answered the list last time */
    int attract;                            /* the host's word at its last tick */
    unsigned w, h;                          /* the game's main screen; 0: not known yet, no picture is asked for */
    char ids[PH_IDS][PH_ID + 1], rev[24];
    unsigned n, next;                       /* ids[next] is shown next */
    int heard, none_said;                   /* a list came before: an id not on it is a new photo */
    long list_ms, show_ms, due_ms, press_ms, attract_ms, left_ms, retry_ms;
    unsigned presses, shows;
    char id[PH_ID + 1], bad[PH_ID + 1];     /* the picture held; one that could not be fetched or loaded */
    unsigned held, serial;                  /* 0: none held; its number, one up each picture */
    int ready, png;                         /* the host has loaded it; it could not read a jpg: png from then on */
    unsigned char *bytes; unsigned len;     /* till the host takes them */
    struct ph_new hs[8]; unsigned hs_in, hs_out;
    unsigned tries;
} ph;
static pthread_mutex_t ph_mu = PTHREAD_MUTEX_INITIALIZER;     /* held for a copy, never while the app is asked */

/* player p's new high score is on the game's own list as `name` (any thread) */
static void ph_high(int p, const char *name, long long score, unsigned game)
{
    if (!ph.on || !ph.table) return;
    pthread_mutex_lock(&ph_mu);
    if (ph.hs_in - ph.hs_out < 8) {
        struct ph_new *h = &ph.hs[ph.hs_in & 7u];
        size_t n = 0;
        while (*name == ' ') name++;
        for (; name[n] && n + 1 < sizeof h->name; n++) h->name[n] = name[n];
        while (n && h->name[n - 1] == ' ') n--;
        h->name[n] = 0;
        h->p = p; h->score = score; h->game = game; h->ms = now_ms();
        if (n) ph.hs_in++;                  /* no initials: nobody to put on a photo */
    }
    pthread_mutex_unlock(&ph_mu);
}

/* s as it stands in an address: letters, digits and -._~ alone, the rest as %XX. (tests lift it verbatim) */
static unsigned ph_escape(char *out, unsigned cap, const char *s)
{
    static const char hex[] = "0123456789ABCDEF";
    unsigned n = 0;
    unsigned char c;
    for (; (c = (unsigned char)*s) != 0; s++) {
        if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' || c == '.' || c == '_'
            || c == '~') {
            if (n + 2 > cap) break;
            out[n++] = (char)c;
        } else {
            if (n + 4 > cap) break;
            out[n++] = '%';
            out[n++] = hex[c >> 4];
            out[n++] = hex[c & 15u];
        }
    }
    if (cap) out[n] = 0;
    return n;
}

/* The app's list into rev and ids (at most most of them); how many, or -1 when it is no list of ours. (tests lift it
 * verbatim) */
static int ph_read(const char *b, unsigned len, char *rev, unsigned rev_cap, char ids[][13], unsigned most)
{
    static const char magic[] = "PADPHOTOS1 ";
    unsigned i, k, n = 0;
    for (i = 0; magic[i]; i++) if (i >= len || b[i] != magic[i]) return -1;
    for (k = 0; i < len && b[i] != ' ' && b[i] != '\n'; i++) if (k + 1 < rev_cap) rev[k++] = b[i];
    rev[k] = 0;
    while (i < len && b[i] != '\n') i++;
    for (i++; i + 12 <= len && n < most; i++) {
        for (k = 0; k < 12 && ((b[i + k] >= '0' && b[i + k] <= '9') || (b[i + k] >= 'a' && b[i + k] <= 'f')); k++)
            ids[n][k] = b[i + k];
        if (k == 12 && (i + 12 == len || b[i + 12] == '\n' || b[i + 12] == '\r')) ids[n++][12] = 0;
        for (i += k; i < len && b[i] != '\n'; i++) ;
    }
    return (int)n;
}

/* ---- what follows down to ph_work runs under ph_mu ---- */
static int ph_has(const char *id)
{
    for (unsigned k = 0; k < ph.n; k++) if (!strcmp(ph.ids[k], id)) return (int)k;
    return -1;
}

static void ph_drop(void)
{
    free(ph.bytes);
    ph.bytes = NULL; ph.len = 0;
    ph.held = 0; ph.ready = 0; ph.id[0] = 0;
}

/* off the screen now; the next photo's turn after this one's */
static void ph_down(void)
{
    if (!ph.show_ms) return;
    ph.show_ms = 0;
    int k = ph_has(ph.id);
    if (k >= 0 && (unsigned)k == ph.next) ph.next = (ph.next + 1) % ph.n;
}

/* no app, or its page is off: nothing of it stays up */
static void ph_gone(const char *why)
{
    if (ph.app || ph.n || !ph.none_said) lg("photos: none now - %s", why);     /* once, not at every asking */
    ph.none_said = 1;
    ph.app = 0;
    ph.n = ph.next = 0;
    ph.heard = 0;
    ph_down();
}

static void ph_failed(int what, const char *id, const char *why)
{
    long now = now_ms();
    ph.retry_ms = now + (what == PH_LIST ? PH_LIST_MS : 3000L);
    if (what == PH_LIST) {
        ph.list_ms = now;
        ph_gone(why);
    } else if (what == PH_PICTURE) {
        if (++ph.tries >= 3) {
            lg("photos: %s could not be fetched - %s", id, why);
            snprintf(ph.bad, sizeof ph.bad, "%s", id);
            ph.tries = 0;
        }
    } else if (++ph.tries >= 3) {
        lg("photos: a high score could not be sent - %s", why);
        ph.hs_out++;
        ph.tries = 0;
    }
}

/* the list as the app has it now */
static void ph_listed(const char *b, unsigned len, long now)
{
    static char ids[PH_IDS][PH_ID + 1];
    char rev[24];
    int n = ph_read(b, len, rev, sizeof rev, ids, PH_IDS), k, fresh = -1;
    if (n < 0) { ph_failed(PH_LIST, "", "the answer is no list of photos"); return; }
    ph.list_ms = now;
    if (!ph.app) lg("photos: the app has %d for this game%s", n, ph.table ? "; new high scores are told to it"
                                                                          : "; the phone asks for the initials");
    ph.app = 1;
    if (ph.heard && !strcmp(rev, ph.rev)) return;
    if (ph.heard)
        for (k = n; k-- > 0; ) if (ph_has(ids[k]) < 0) fresh = k;
    memcpy(ph.ids, ids, sizeof ids);
    ph.n = (unsigned)n;
    snprintf(ph.rev, sizeof ph.rev, "%s", rev);
    ph.heard = 1;
    if (fresh >= 0) {                       /* just taken: it is shown next, and soon */
        ph.next = (unsigned)fresh;
        ph.due_ms = now;
        lg("photos: a new one, %s", ph.ids[fresh]);
    } else if (ph.next >= ph.n) ph.next = 0;
    if (ph.id[0] && ph_has(ph.id) < 0) {
        lg("photos: %s was removed", ph.id);
        ph_down();
        ph_drop();
    }
}

/* What is asked for next, its request in req; PH_NONE: nothing now. */
static int ph_ask(char *req, size_t cap, char *id, long now)
{
    char t[320], who[64], host[128], body[640];
    int m, what;
    snprintf(host, sizeof host, feed.port == 80 ? "%s" : "%s:%u", feed.host, feed.port);
    while (ph.hs_in != ph.hs_out && now - ph.hs[ph.hs_out & 7u].ms > PH_HOLD_MS) { ph.hs_out++; ph.tries = 0; }
    if (ph.app && ph.hs_in != ph.hs_out) {
        const struct ph_new *h = &ph.hs[ph.hs_out & 7u];
        what = PH_SAY;
        feed_str(t, sizeof t, feed.title);
        feed_str(who, sizeof who, h->name);
        m = snprintf(body, sizeof body, "{\"source\":\"PAD score feed\",\"v\":1,\"event\":\"high_score\",\"game\":%s,"
                     "\"game_number\":%u,\"player\":%d,\"initials\":%s,\"score\":%lld}", t, h->game, h->p, who, h->score);
        if (m <= 0 || (size_t)m >= sizeof body) { ph.hs_out++; return PH_NONE; }
        m = snprintf(req, cap, "POST %s HTTP/1.0\r\nHost: %s\r\nUser-Agent: PAD-score-feed\r\n"
                     "Content-Type: application/json\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s", feed.path, host,
                     m, body);
    } else if (ph.attract && (!ph.list_ms || now - ph.list_ms >= PH_LIST_MS)) {
        what = PH_LIST;
        ph_escape(t, sizeof t, feed.title);
        m = snprintf(req, cap, "GET /champions?game=%s&scores=%s HTTP/1.0\r\nHost: %s\r\nUser-Agent: PAD-score-feed\r\n"
                     "Connection: close\r\n\r\n", t, ph.table ? "table" : "ask", host);
    } else if (ph.attract && ph.app && ph.n && !ph.held && !ph.show_ms && ph.w && ph.h && ph.due_ms - now < 6000) {
        if (!strcmp(ph.ids[ph.next], ph.bad)) {
            if (ph.n < 2) return PH_NONE;
            ph.next = (ph.next + 1) % ph.n;
            ph.bad[0] = 0;
        }
        what = PH_PICTURE;
        snprintf(id, PH_ID + 1, "%s", ph.ids[ph.next]);
        m = snprintf(req, cap, "GET /champions/%s/%ux%u.%s HTTP/1.0\r\nHost: %s\r\nUser-Agent: PAD-score-feed\r\n"
                     "Connection: close\r\n\r\n", id, ph.w, ph.h, ph.png ? "png" : "jpg", host);
    } else return PH_NONE;
    if (m <= 0 || (size_t)m >= cap) { ph.on = 0; return PH_NONE; }
    return what;
}

/* One thing asked of the app and its answer taken in (the photos' own thread); 0: there was nothing to ask. */
static int ph_work(void)
{
    static char req[1536], small[4096];
    char id[PH_ID + 1] = "", *resp = small;
    const char *why = "";
    unsigned at, want;
    size_t rl = 0, cap = sizeof small;
    long now = now_ms();
    int what = PH_NONE, st;
    pthread_mutex_lock(&ph_mu);
    if (ph.on && (!ph.retry_ms || now >= ph.retry_ms)) {
        ph.retry_ms = 0;
        what = ph_ask(req, sizeof req, id, now);
    }
    pthread_mutex_unlock(&ph_mu);
    if (what == PH_NONE) return 0;
    if (what == PH_PICTURE && !(resp = malloc(cap = PH_BODY_MAX + 4096))) {
        pthread_mutex_lock(&ph_mu);
        ph_failed(what, id, "no room for the picture");
        pthread_mutex_unlock(&ph_mu);
        return 1;
    }
    struct sockaddr_in sa;
    memset(&sa, 0, sizeof sa);
    sa.sin_family = AF_INET; sa.sin_port = htons((unsigned short)feed.port); sa.sin_addr = feed.ip;
    st = feed_talk(&sa, req, strlen(req), now + (what == PH_PICTURE ? PH_PICTURE_MS : PH_WAIT_MS), resp, cap, &rl,
                   what != PH_SAY, &why);
    at = nm_body(resp, (unsigned)rl, &want);
    pthread_mutex_lock(&ph_mu);
    now = now_ms();
    if (!st) ph_failed(what, id, "the app could not be reached");
    else if (what == PH_SAY) {
        if (st < 200 || st > 299) ph_failed(what, id, "the app did not take it");
        else {
            const struct ph_new *h = &ph.hs[ph.hs_out & 7u];
            lg("photos: player %d's high score, %s, is told to the app", h->p, h->name);
            ph.hs_out++;
            ph.tries = 0;
        }
    } else if (what == PH_LIST) {
        if (st != 200) ph_failed(what, id, st == 404 ? "the app's phone page is off" : "the app gave no list");
        else if (!at || (want != ~0u && rl < at + (size_t)want && rl + 1 < cap)) ph_failed(what, id, "half an answer");
        else ph_listed(resp + at, (unsigned)rl - at, now);
    } else if (st == 404) {                 /* removed between the list and now */
        ph.list_ms = 0; ph.tries = 0;
        ph_failed(what, id, "it was removed");
    } else if (st != 200 || !at || want == ~0u || want < 24 || want > PH_BODY_MAX) ph_failed(what, id, "it is no picture");
    else if (rl < at + (size_t)want) ph_failed(what, id, "half a picture");
    else if (ph_has(id) >= 0) {
        unsigned char *b = malloc(want);
        if (!b) ph_failed(what, id, "no room for the picture");
        else {
            memcpy(b, resp + at, want);
            ph_drop();
            ph.bytes = b; ph.len = want;
            snprintf(ph.id, sizeof ph.id, "%s", id);
            ph.held = ++ph.serial;
            ph.tries = 0;
        }
    }
    pthread_mutex_unlock(&ph_mu);
    if (resp != small) free(resp);
    return 1;
}

static void *ph_loop(void *arg)
{
    (void)arg;
    for (;;) if (!ph_work()) usleep(100000);
    return NULL;
}

/* ---- the host's calls ---- */

/* The host's screen, once it knows it. */
static void ph_size(int w, int h)
{
    if (w < 128 || h < 32 || w > 1920 || h > 1080) {          /* the app draws no other: the nearest it has */
        w = w < 128 ? 128 : w > 1920 ? 1920 : w;
        h = h < 32 ? 32 : h > 1080 ? 1080 : h;
    }
    ph.w = (unsigned)w; ph.h = (unsigned)h;
}

/* The picture just fetched, once: its bytes (the host frees them), how long, and 1 in *png for a png.  Its serial, or 0. */
static unsigned ph_take(unsigned char **b, unsigned *len, int *png)
{
    unsigned s = 0;
    pthread_mutex_lock(&ph_mu);
    if (ph.bytes) { *b = ph.bytes; *len = ph.len; *png = ph.png; ph.bytes = NULL; s = ph.held; }
    pthread_mutex_unlock(&ph_mu);
    return s;
}

/* The host could load the picture, or not: then as a png, and when that is no good either not at all. */
static void ph_loaded(unsigned serial, int ok)
{
    pthread_mutex_lock(&ph_mu);
    if (serial && serial == ph.held && !ph.ready) {
        if (ok) ph.ready = 1;
        else {
            if (ph.png) {
                lg("photos: %s could not be loaded", ph.id);
                snprintf(ph.bad, sizeof ph.bad, "%s", ph.id);
            }
            ph.png = 1;
            ph_drop();
        }
    }
    pthread_mutex_unlock(&ph_mu);
}

static unsigned ph_held(void) { return ph.held; }

/* Every frame or tick.  attract: the game shows its attract mode and nothing else (no game, no game over, no initials
 * being entered, no menu).  busy: something of ours is on the screen, so none starts now.  presses: how many buttons were
 * pressed, ever.  How much of the picture is on the screen, 0 to 1, or below 0: none. */
static float ph_tick(int attract, int busy, unsigned presses)
{
    long now = now_ms(), gone;
    float a = -1;
    if (!ph.on) return -1;
    pthread_mutex_lock(&ph_mu);
    if (presses != ph.presses) {
        ph.presses = presses;
        ph.press_ms = now;
        ph_down();
    }
    ph.attract = attract;
    if (!attract) {
        if (ph.attract_ms) ph.left_ms = now;
        ph.attract_ms = 0;
        ph_down();
        if (ph.held && now - ph.left_ms > PH_KEEP_MS) ph_drop();
    } else if (!ph.attract_ms) {
        ph.attract_ms = now;
        ph.due_ms = now;                    /* the first one soon after the game is over */
    }
    if (ph.show_ms && now - ph.show_ms >= PH_SHOW_MS) ph_down();
    if (!ph.show_ms && ph.held && ph.n && strcmp(ph.ids[ph.next], ph.id)) ph_drop();     /* another's turn */
    if (!ph.show_ms && ph.held && !ph.n) ph_drop();
    if (!ph.show_ms && attract && !busy && ph.held && ph.ready && now >= ph.due_ms
        && (!ph.press_ms || now - ph.press_ms >= PH_QUIET_MS)) {
        ph.show_ms = now;
        ph.due_ms = now + PH_EVERY_MS;
        if (ph.shows++ < 20) lg("photos: %s is shown (%u of %u)", ph.id, ph.next + 1, ph.n);
    }
    if (ph.show_ms) {
        gone = now - ph.show_ms;
        a = gone < PH_FADE_MS ? (float)(gone + 15) / (float)(PH_FADE_MS + 15)
          : gone > PH_SHOW_MS - PH_FADE_MS ? (float)(PH_SHOW_MS - gone) / (float)PH_FADE_MS : 1.0f;
    }
    pthread_mutex_unlock(&ph_mu);
    return a;
}

/* After the feed is armed: photos go with a feed to the app's own address, not to somebody's own server.  table: the
 * host reads the game's own high scores (it calls ph_high). */
static int ph_arm(int table)
{
    pthread_t t;
    if (!feed.armed || !feed.post || strcmp(feed.path, "/scores")) return 0;
    ph.table = table;
    ph.on = 1;
    if (pthread_create(&t, NULL, ph_loop, NULL) != 0) { ph.on = 0; lg("photos: FAIL - no thread to ask the app from"); return 0; }
    pthread_detach(t);
    lg("photos: a high score's photo is shown between games when the app has one (%s)", table
       ? "the game's own high scores are read" : "the phone asks for the initials: this game's high scores are not read");
    return 1;
}
