/* pad_names.h - PAD-2467: the players' names, the part the C runtimes that share jjp_feed.c have in common (Jersey Jack,
 * Pinball Brothers, Chicago Gaming).  jjp_feed.c includes it.
 *
 * Names are typed on the app's phone page (or are a league match's players).  A live event asks for them with the
 * header X-PAD-Names (and X-PAD-Levels: 1 on a card with the Handicap option), and the app's answer carries them:
 *
 *   {"rev":N,"names":["Ann","Bob"],"show":["Ann","Bob"],"voice":"/names/voice/N/"}
 *
 * "levels" (PAD-2690), each player's handicap, -3 to 3, is there when one is not 0.
 * "show" is each name in letters a game's font has; "voice" is there once the computer has spoken them: a WAV (16-bit
 * mono, 22050 Hz, 3 s at most) at that path + the player's number.  An answer of 204 is an app with no names.
 *
 * What a host does: names_on() once; names_step() each frame (or look), which says what to draw and whose voice to play
 * now; and names_voice_here, called on the feed's own thread with each voice as it comes.  A turn is announced when the
 * player up changes: an extra ball is the same turn, and one player alone is announced once.
 *
 * nm_ws to nm_whole and nm_wave are pad_mode_runtime.c's, letter for letter (tests/test_pad2467_names_feed.py). */
#define NM_NAME_MAX  100
#define NM_VOICE_MAX 48
#define NM_RATE      22050u
#define NM_SAMPLES   (NM_RATE * 3u)
#define NM_TURN_MS   4000            /* how long after a turn starts it may still be announced */
#define NM_BAN_MS    3500
#define NM_IN_MS     200
#define NM_OUT_MS    300
#define NM_ANSWER    2048            /* the longest answer with names in it */
#define NM_WAV_MAX   (NM_SAMPLES * 2u + 2048u)

struct nm_set {
    unsigned rev;                               /* 0: no names */
    char name[4][NM_NAME_MAX], show[4][NM_NAME_MAX];
    char voice[NM_VOICE_MAX];                   /* "" until they are spoken */
    signed char level[4];                       /* PAD-2690: the handicap that comes with each, 0 none */
};

#define str_eq(a, b) (!strcmp(a, b))
#define str_starts(s, with) (!strncmp(s, with, strlen(with)))

static const char *nm_ws(const char *p, const char *end)
{
    while (p < end && (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n')) p++;
    return p;
}

/* The JSON string at p into out (0: passed over): the byte after it, or 0 - not a string, cut short, longer than
 * cap, with an escape other than \" \\ \/ (kept ones only), a control character or broken UTF-8. */
static const char *nm_str(const char *p, const char *end, char *out, unsigned cap)
{
    unsigned n = 0, more = 0;
    if (p >= end || *p != '"') return 0;
    for (p++; p < end; p++) {
        unsigned char c = (unsigned char)*p;
        if (more) {
            if ((c & 0xc0) != 0x80) return 0;
            more--;
        } else if (c == '"') {
            if (out) out[n] = 0;
            return p + 1;
        } else if (c < 0x20 || c == 0x7f) return 0;
        else if (c == '\\') {
            if (++p >= end) return 0;
            c = (unsigned char)*p;
            if (out && c != '"' && c != '\\' && c != '/') return 0;
        } else if (c >= 0x80) {
            if (c >= 0xc2 && c <= 0xdf) more = 1;
            else if (c >= 0xe0 && c <= 0xef) more = 2;
            else if (c >= 0xf0 && c <= 0xf4) more = 3;
            else return 0;
        }
        if (out) {
            if (n + 1 >= cap) return 0;
            out[n++] = (char)c;
        }
    }
    return 0;
}

/* any JSON value passed over: the byte after it, or 0 */
static const char *nm_skip(const char *p, const char *end)
{
    unsigned depth = 0;
    for (;;) {
        p = nm_ws(p, end);
        if (p >= end) return 0;
        if (*p == '"') {
            if (!(p = nm_str(p, end, 0, 0))) return 0;
        } else if (*p == '[' || *p == 0x7b) {
            depth++;
            p++;
            continue;
        } else if (*p == ']' || *p == 0x7d) {
            if (!depth) return 0;
            depth--;
            p++;
        } else if (*p == ',' || *p == ':') {
            if (!depth) return 0;
            p++;
            continue;
        } else {
            const char *was = p;
            while (p < end && *p != ',' && *p != ']' && *p != 0x7d && *p != '"' && *p > ' ') p++;
            if (p == was) return 0;                     /* a byte that starts nothing: never stand still on it */
        }
        if (!depth) return p;
    }
}

/* a list of up to four strings into out */
static const char *nm_list(const char *p, const char *end, char out[4][NM_NAME_MAX])
{
    unsigned n = 0;
    if (p >= end || *p != '[') return 0;
    p = nm_ws(p + 1, end);
    if (p < end && *p == ']') return p + 1;
    for (;;) {
        if (n == 4 || !(p = nm_str(nm_ws(p, end), end, out[n++], NM_NAME_MAX))) return 0;
        p = nm_ws(p, end);
        if (p >= end) return 0;
        if (*p == ']') return p + 1;
        if (*p++ != ',') return 0;
    }
}

/* PAD-2655: a list of whole numbers into out, the first four, held to -3..3; anything else in the list counts as 0 and
 * is passed over */
static const char *nm_levels(const char *p, const char *end, signed char out[4])
{
    unsigned n = 0;
    for (n = 0; n < 4; n++) out[n] = 0;
    if (p >= end || *p != '[') return nm_skip(p, end);
    p = nm_ws(p + 1, end);
    if (p < end && *p == ']') return p + 1;
    for (n = 0;; n++) {
        const char *q = nm_ws(p, end), *d;
        int minus = q < end && *q == '-', v = 0;
        d = q += minus;
        while (q < end && *q >= '0' && *q <= '9') {
            if (v < 100) v = v * 10 + (*q - '0');
            q++;
        }
        q = q == d ? 0 : nm_ws(q, end);
        if (q && q < end && (*q == ',' || *q == ']')) {
            if (n < 4) out[n] = (signed char)(v > 3 ? (minus ? -3 : 3) : minus ? -v : v);
            p = q;
        } else if (!(p = nm_skip(p, end))) return 0;
        p = nm_ws(p, end);
        if (p >= end) return 0;
        if (*p == ']') return p + 1;
        if (*p++ != ',') return 0;
    }
}

/* The app's answer into *o: 1, or 0 when it is not one (*o then holds no names). (tests lift these verbatim) */
static int nm_read(const char *body, unsigned len, struct nm_set *o)
{
    const char *p = body, *end = body + len, *q;
    char key[16];
    unsigned long rev = 0;
    unsigned i, any = 0;
    o->rev = 0;
    o->voice[0] = 0;
    for (i = 0; i < 4; i++) o->name[i][0] = o->show[i][0] = 0, o->level[i] = 0;
    p = nm_ws(p, end);
    if (p >= end || *p++ != 0x7b) return 0;
    for (;;) {
        p = nm_ws(p, end);
        if (!(q = nm_str(p, end, key, sizeof key))) {       /* a key of another kind: too long to be ours */
            key[0] = 0;
            if (!(q = nm_str(p, end, 0, 0))) return 0;
        }
        p = nm_ws(q, end);
        if (p >= end || *p++ != ':') return 0;
        p = nm_ws(p, end);
        if (str_eq(key, "rev")) {
            for (rev = 0; p < end && *p >= '0' && *p <= '9'; p++)
                if ((rev = rev * 10 + (unsigned long)(*p - '0')) > 0x7ffffffful) return 0;
        } else if (str_eq(key, "names")) p = nm_list(p, end, o->name);
        else if (str_eq(key, "show")) p = nm_list(p, end, o->show);
        else if (str_eq(key, "voice")) p = nm_str(p, end, o->voice, sizeof o->voice);
        else if (str_eq(key, "levels")) p = nm_levels(p, end, o->level);
        else p = nm_skip(p, end);
        if (!p) return 0;
        p = nm_ws(p, end);
        if (p >= end) return 0;
        if (*p == 0x7d) break;
        if (*p++ != ',') return 0;
    }
    for (i = 0; i < 4; i++) any |= (unsigned char)o->name[i][0];
    if (!rev || !any) return 0;
    if (o->voice[0]) {                                      /* a path of the app's own, never another address */
        if (!str_starts(o->voice, "/names/voice/")) o->voice[0] = 0;
        for (i = 13; o->voice[0] && o->voice[i]; i++)
            if (o->voice[i] != '/' && (o->voice[i] < '0' || o->voice[i] > '9')) o->voice[0] = 0;
    }
    o->rev = (unsigned)rev;
    return 1;
}

/* An HTTP answer's body: where it starts in resp (0: its headers are not all here), and in *want how long the headers
 * say it is (~0u: they do not say). (tests lift it verbatim) */
static unsigned nm_body(const char *resp, unsigned len, unsigned *want)
{
    static const char h[] = "content-length:";
    unsigned i, k;
    *want = ~0u;
    for (i = 0; i + 3 < len; i++) {
        if (resp[i] != '\r' || resp[i + 1] != '\n') continue;
        if (resp[i + 2] == '\r' && resp[i + 3] == '\n') return i + 4;
        for (k = 0; h[k] && i + 2 + k < len && (resp[i + 2 + k] | (h[k] >= 'a' ? 0x20 : 0)) == h[k]; k++) ;
        if (h[k]) continue;
        for (k += i + 2; k < len && resp[k] == ' '; k++) ;
        if (k >= len || resp[k] < '0' || resp[k] > '9') continue;
        for (*want = 0; k < len && resp[k] >= '0' && resp[k] <= '9' && *want < 100000000u; k++)
            *want = *want * 10 + (unsigned)(resp[k] - '0');
    }
    return 0;
}

/* 1 when what is here of a live event's answer is all there is to wait for: any status but 200 is its first line, and
 * so is a 200 whose body is no names of ours (none, too long, or of no said length). (tests lift it verbatim) */
static int nm_whole(const char *resp, unsigned len, unsigned cap)
{
    unsigned at, want;
    if (len < 12) return 0;
    if (resp[9] != '2' || resp[10] != '0' || resp[11] != '0') return 1;
    at = nm_body(resp, len, &want);
    return at && (want == ~0u || want >= cap || at + want >= cap || len >= at + want);
}

/* a WAV's samples: how many, their first byte in *at; 0 when it is not 16-bit mono at NM_RATE. (tests lift it) */
static unsigned nm_wave(const unsigned char *b, unsigned len, unsigned *at)
{
    unsigned i = 12, n, ok = 0;
    if (len < 12 || b[0] != 'R' || b[1] != 'I' || b[2] != 'F' || b[3] != 'F' || b[8] != 'W' || b[9] != 'A' ||
        b[10] != 'V' || b[11] != 'E')
        return 0;
    while (len - i >= 8) {
        const unsigned char *c = b + i;
        n = (unsigned)c[4] | (unsigned)c[5] << 8 | (unsigned)c[6] << 16 | (unsigned)c[7] << 24;
        i += 8;
        if (c[0] == 'd' && c[1] == 'a' && c[2] == 't' && c[3] == 'a') {
            if (n > len - i) n = len - i;
            *at = i;
            n /= 2;
            return !ok ? 0 : n > NM_SAMPLES ? NM_SAMPLES : n;
        }
        if (n > len - i) return 0;
        if (c[0] == 'f' && c[1] == 'm' && c[2] == 't' && n >= 16)
            ok = c[8] == 1 && !c[9] && c[10] == 1 && !c[11] && c[22] == 16 && !c[23] &&
                 ((unsigned)c[12] | (unsigned)c[13] << 8 | (unsigned)c[14] << 16 | (unsigned)c[15] << 24) == NM_RATE;
        n += n & 1;
        if (n > len - i) return 0;
        i += n;
    }
    return 0;
}
#undef str_eq
#undef str_starts

static struct {
    const char *ask;                 /* the header's value: "1", or "plain" for a font of ASCII only; NULL: not asked for */
    int shows, speaks;               /* what this host can do */
    int levels;                      /* PAD-2690: a name brings its handicap: the card has the Handicap option */
    struct nm_set s;
    unsigned start_game;             /* the game whose game_start event has no answer yet (0: none) */
    long start_ms;
    int last_p, turn, shown, spoken;
    long turn_ms;
    int st[4], tries[4];             /* a player's voice: 0 not here yet, 1 here, 2 there is none */
    long retry_ms;
    int ban;                         /* the banner on the screen: whose, 0 none */
    long ban_ms;
    char ban_name[NM_NAME_MAX];
} names;
static pthread_mutex_t names_mu = PTHREAD_MUTEX_INITIALIZER;     /* the last lock taken: nothing is called with it held */
static int (*names_voice_here)(int player, unsigned rev, const unsigned char *wav, unsigned len);

/* what to do now */
struct names_do {
    int player;                      /* the banner to draw: "PLAYER n" over name ("" = that line alone); 0 none */
    float a;                         /* how much of it is there, 0 to 1 */
    char name[NM_NAME_MAX];
    int speak;                       /* play this player's voice now; 0 none */
    unsigned rev;
};

static void names_on(const char *ask, int shows, int speaks)
{
    names.ask = ask; names.shows = shows; names.speaks = speaks;
}

/* PAD-2690: before the feed starts: whether this card's modes play at a player's handicap */
static __attribute__((unused)) void names_take_levels(int on) { names.levels = on != 0; }

/* The handicap that came with player p's name (1 to 4), -3 to 3: 0 is none, and the operator's own setting holds.  None
 * while the start of this game has no answer: the names here may be the last game's. */
static __attribute__((unused)) int names_level(int p)
{
    int lv = 0;
    pthread_mutex_lock(&names_mu);
    if (names.levels && names.s.rev && !names.start_game && p >= 1 && p <= 4 && names.s.name[p - 1][0])
        lv = names.s.level[p - 1];
    pthread_mutex_unlock(&names_mu);
    return lv;
}

/* 1 while a level may still come for the game that just started: what is settled once a ball waits for it */
static __attribute__((unused)) int names_waiting(void)
{
    pthread_mutex_lock(&names_mu);
    int on = names.levels && names.start_game && now_ms() - names.start_ms <= NM_TURN_MS;
    pthread_mutex_unlock(&names_mu);
    return on;
}

/* (names_mu) 1 when there were some */
static int names_drop(void)
{
    int had = names.s.rev != 0;
    memset(&names.s, 0, sizeof names.s);
    memset(names.st, 0, sizeof names.st);
    memset(names.tries, 0, sizeof names.tries);
    names.retry_ms = 0;
    return had;
}

/* a live event's post came back: resp is its answer, of `len` bytes; game: the game, when it was a game_start */
static void names_answer(const char *resp, unsigned len, int status, unsigned game)
{
    struct nm_set got;
    unsigned at, want;
    int gone = 0, news = 0;
    if (!names.ask) return;
    memset(&got, 0, sizeof got);
    at = nm_body(resp, len, &want);
    if (status == 204 || !at || !nm_read(resp + at, len - at, &got)) got.rev = 0;
    pthread_mutex_lock(&names_mu);
    if (game && game == names.start_game) names.start_game = 0;
    if (!got.rev) gone = names_drop();
    else if (got.rev != names.s.rev) {
        names_drop();
        names.s = got;
        news = 1;
    } else if (got.voice[0] && !names.s.voice[0]) memcpy(names.s.voice, got.voice, sizeof got.voice);
    pthread_mutex_unlock(&names_mu);
    if (gone) lg("names: gone - the app has none now");
    if (news) lg("names: \"%s\" \"%s\" \"%s\" \"%s\" (revision %u%s)", got.name[0], got.name[1], got.name[2], got.name[3],
                 got.rev, got.voice[0] ? ", spoken" : "");
    for (int i = 0; news && names.levels && i < 4; i++)
        if (got.name[i][0] && got.level[i])
            lg("handicap: player %d (%s) at %+d, with the name", i + 1, got.name[i], got.level[i]);
}

/* a game_start event did not reach the app: nobody's names, they may be the last game's */
static void names_no_answer(unsigned game)
{
    int gone = 0;
    pthread_mutex_lock(&names_mu);
    if (game && game == names.start_game) { names.start_game = 0; gone = names_drop(); }
    pthread_mutex_unlock(&names_mu);
    if (gone) lg("names: gone - the app did not answer when the game started");
}

static void names_game_start(unsigned game, int asked)
{
    pthread_mutex_lock(&names_mu);
    names.last_p = names.turn = 0;
    names.start_game = names.ask && asked ? game : 0;
    names.start_ms = now_ms();
    pthread_mutex_unlock(&names_mu);
}

static void names_ball_start(int p)
{
    pthread_mutex_lock(&names_mu);
    if (names.ask && p >= 1 && p <= 4 && p != names.last_p) {
        names.last_p = names.turn = p;
        names.turn_ms = now_ms();
        names.shown = !names.shows;
        names.spoken = !names.speaks;
    }
    pthread_mutex_unlock(&names_mu);
}

/* What to show and play now.  busy: the host's voice is taken (a score being read out): the name waits for it. */
static void names_step(int busy, struct names_do *d)
{
    long now = now_ms(), gone;
    int turn = 0, said = 0, late = 0;
    char who[NM_NAME_MAX];
    memset(d, 0, sizeof *d);
    pthread_mutex_lock(&names_mu);
    if (names.start_game && now - names.start_ms > NM_TURN_MS) { names.start_game = 0; late = names_drop(); }
    if (names.turn && now - names.turn_ms > NM_TURN_MS) names.turn = 0;
    if (names.turn && !names.start_game) {
        int k = names.turn - 1;
        if (!names.s.rev || !names.s.name[k][0]) names.turn = 0;
        else {
            if (!names.shown) {
                names.shown = 1;
                names.ban = names.turn;
                names.ban_ms = now;
                memcpy(names.ban_name, names.s.show[k], sizeof names.ban_name);
                turn = names.turn;
                memcpy(who, names.s.name[k], sizeof who);
            }
            if (!names.spoken && names.st[k] == 2) names.spoken = 1;
            if (!names.spoken && names.st[k] == 1 && !busy) {
                names.spoken = 1;
                d->speak = said = names.turn;
                d->rev = names.s.rev;
            }
            if (names.shown && names.spoken) names.turn = 0;
        }
    }
    if (names.ban && (gone = now - names.ban_ms) >= NM_BAN_MS) names.ban = 0;
    if (names.ban) {
        d->player = names.ban;
        d->a = gone < NM_IN_MS ? (float)(gone + 15) / (float)(NM_IN_MS + 15)
             : gone > NM_BAN_MS - NM_OUT_MS ? (float)(NM_BAN_MS - gone) / (float)NM_OUT_MS : 1.0f;
        memcpy(d->name, names.ban_name, sizeof d->name);
    }
    pthread_mutex_unlock(&names_mu);
    if (late) lg("names: gone - the app did not answer when the game started");
    if (turn) lg("names: player %d's turn, %s", turn, who);
    if (said) lg("names: player %d's name is spoken", said);
}

/* The next voice to fetch (whose turn it is first): the player, its path into out and the revision; 0 none now, with in
 * *wait how long till one may be tried again (0: nothing to wait for). */
static int names_want(char *out, size_t cap, unsigned *rev, long *wait)
{
    int k, i, p = 0;
    *wait = 0;
    pthread_mutex_lock(&names_mu);
    if (names.speaks && names.s.rev && names.s.voice[0]) {
        for (i = 0; i < 4 && !p; i++) {
            k = ((names.last_p ? names.last_p - 1 : 0) + i) & 3;
            if (names.s.name[k][0] && !names.st[k]) p = k + 1;
        }
        if (p && names.retry_ms && (*wait = names.retry_ms - now_ms()) > 0) p = 0;
        else *wait = 0;
        if (p) snprintf(out, cap, "%s%d", names.s.voice, p);
        *rev = names.s.rev;
    }
    pthread_mutex_unlock(&names_mu);
    return p;
}

/* What came of asking for a player's voice: the answer, or why there is none */
static void names_voice(int p, unsigned rev, const char *resp, unsigned len, int status, const char *why)
{
    unsigned at = 0, want = 0, wav = 0, n = 0;
    int ok = 0, last = 0;
    if (status == 200) {
        at = nm_body(resp, len, &want);
        if (!at || (want != ~0u && len - at < want)) why = "half an answer";
        else if (!(n = nm_wave((const unsigned char *)resp + at, len - at, &wav))) why = "it is no voice";
        else {
            ok = names_voice_here && names_voice_here(p, rev, (const unsigned char *)resp + at, wav + n * 2);
            if (!ok) { why = "the game cannot play it"; last = 1; }
        }
    } else if (status == 404) last = 1;                         /* this one has no voice */
    pthread_mutex_lock(&names_mu);
    if (names.s.rev == rev) {
        names.retry_ms = 0;
        if (ok) names.st[p - 1] = 1;
        else if (last || ++names.tries[p - 1] >= 3) { names.st[p - 1] = 2; last = 1; }
        else names.retry_ms = now_ms() + 1000;
    }
    pthread_mutex_unlock(&names_mu);
    if (ok) lg("names: player %d's voice is here, %u ms", p, n * 10u / 221u);
    else if (last && status != 404) lg("names: player %d's voice could not be fetched - %s", p, why ? why : "?");
}

/* `,"names":["Ann","",..]` put after the scores of a report or a live event `o` of n bytes, when any of its players has
 * a name: the new length, n when there is nothing to add or no room for it */
static size_t names_json(char *o, size_t n, size_t cap, int players)
{
    char t[4 * (2 * NM_NAME_MAX + 4) + 16], one[2 * NM_NAME_MAX + 4];
    size_t k = 0;
    int any = 0;
    char *at = n ? strstr(o, "\"scores\":[") : NULL;
    if (!at || !(at = strchr(at, ']'))) return n;
    at++;
    pthread_mutex_lock(&names_mu);
    for (int p = 0; p < players && p < 4 && !names.start_game; p++) any |= names.s.name[p][0];
    if (any) {
        k = (size_t)snprintf(t, sizeof t, ",\"names\":[");
        for (int p = 0; p < players && p < 4; p++) {
            feed_str(one, sizeof one, names.s.name[p]);
            k += (size_t)snprintf(t + k, sizeof t - k, "%s%s", p ? "," : "", one);
        }
        k += (size_t)snprintf(t + k, sizeof t - k, "]");
    }
    pthread_mutex_unlock(&names_mu);
    if (!k || n + k + 1 > cap) return n;
    memmove(at + k, at, n - (size_t)(at - o) + 1);
    memcpy(at, t, k);
    return n + k;
}
