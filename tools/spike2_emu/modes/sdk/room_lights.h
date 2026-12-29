/* room_lights.h - PAD-2465: smart lights in the room that follow the game.
 *
 * The owner picks lights on the app's Network tab and what each moment of a game does to them. The machine tells the
 * lights itself, over its own network (no computer has to be on). scorefeed.cfg carries, per light (up to RL_LIGHTS):
 *
 *   light <n> <wled|post> http://<a.b.c.d>[:port]/<path>
 *   look <n> <moment> <ms> <JSON>        moment: over playing multiball jackpot tilt save normal
 *
 * over, playing and multiball are how the light stays; two lines for one of them take turns, <ms> each (a pulse for a
 * light with no effects of its own). jackpot and tilt are shown for <ms>, then the light goes back to how it was
 * staying. save is posted once before a game's first look, for a server that remembers the lights itself (Home
 * Assistant). A wled light is read instead (GET its path) and put back from that; normal is what it gets at the game's
 * end when it could not be read. In a wled light's JSON:
 *   @on @bri @seg       the light's own state from before the game
 *   @each(<fields>)     those fields for every segment it has: [{"id":0,<fields>},{"id":1,<fields>}]
 *
 * WHAT IS WANTED, NOT WHAT HAPPENED: nothing is queued. Every tick asks what each light should show now and sends it
 * when that is not what the light last took, again after a wait when it was not taken. So a lost post never leaves a
 * room dark, and a light that was off joins at the look of the moment.
 * NEVER HOLDS THE GAME: one non-blocking socket per light, one step a tick, no name lookups, no threads.
 * A jackpot during a jackpot's flash is part of it, so a light never flashes more than twice a second.
 *
 * room, a line by itself (PAD-2616; the app adds it for a game in the emulator, never on a card): say each moment in the
 * log as "room: <moment>", with lights or none, so the app's drawn room follows the very decisions the lights do.
 *
 * The host defines RL_FMT (an snprintf), RL_SAY (a log line) and RL_ERRNO(), and has socket, connect, send, read, close
 * and feed_parse_url, feed_ipv4, feed_status, str_starts, number before it. No libc of its own. */
#ifndef PAD_ROOM_LIGHTS_H
#define PAD_ROOM_LIGHTS_H

#define RL_LIGHTS     4                         /* core/room_lights.LIGHTS_MAX */
#define RL_REQ_MAX    12288
#define RL_RESP_MAX   16384                     /* WLED's whole state: about 350 bytes a segment */
#define RL_SEG_MAX    8192                      /* what is kept of it */
#define RL_IDS        32                        /* segments followed */
#define RL_TIMEOUT_MS 1500ul                    /* each part of a post */
#define RL_LATE_MS    1500ul                    /* a flash a light has not taken by then is not shown any more */
#define RL_FLASH_MIN  500ul                     /* the shortest flash */
#define RL_GIVE_UP_MS 600000ul                  /* how long the end of a game is retried */

enum { RL_OVER, RL_PLAY, RL_MB, RL_JP, RL_TILT, RL_SAVE, RL_NORMAL, RL_LOOKS, RL_PRESET };
enum { RL_READY, RL_WAIT, RL_CONN, RL_SEND, RL_READ };
static const char *const rl_names[RL_LOOKS] = { "over", "playing", "multiball", "jackpot", "tilt", "save", "normal" };

struct rl_look { const char *body[2]; unsigned n; unsigned long ms; };

struct rl_light {
    int used, wled;
    char host[96], path[160];
    unsigned port;
    unsigned char ip[4];
    struct rl_look look[RL_LOOKS];
    /* what the light showed before the game */
    int saved, need_save, save_bad, on, bri, preset;
    unsigned n_ids, seg_len;
    unsigned char ids[RL_IDS];
    char seg[RL_SEG_MAX];
    /* what it shows now */
    int touched, shows, was, phase, preset_due;   /* shows: a moment, or -1 while that is not sure (a post at hand) */
    unsigned shot_seq;
    unsigned long shot_until, phase_ms, since;
    /* the post at hand */
    int state, fd, doing, doing_phase, status, down;
    unsigned doing_shot, fails, req_len, sent, resp_len;
    unsigned long state_ms, wait, over_ms, slowest;
    unsigned taken, lost;
    char req[RL_REQ_MAX], resp[RL_RESP_MAX + 1];
};

static struct {
    unsigned n;
    int room;                                   /* PAD-2616: the moments are said in the log */
    int playing, mb, shot;
    unsigned shot_seq;
    unsigned long shot_ms, base_ms;
    struct rl_light l[RL_LIGHTS];
} rl;
#define RL_ANY (rl.n || rl.room)                /* somebody wants the moments */
#define RL_ROOM(what) do { if (rl.room) RL_SAY("room: " what); } while (0)

/* ---- reading a light's JSON ---- */
/* past one JSON value, or 0 when it is cut short */
static const char *rl_skip(const char *p, const char *end)
{
    int depth = 0;
    for (; p < end; p++) {
        if (*p == '"') {
            for (p++; p < end && *p != '"'; p++) if (*p == '\\') p++;
            if (p >= end) return 0;
            if (!depth) return p + 1;
        } else if (*p == '{' || *p == '[') depth++;
        else if (*p == '}' || *p == ']') {
            if (!depth) return p;                       /* the end of a bare number, true or null */
            if (!--depth) return p + 1;
        } else if (*p == ',' && !depth) return p;
    }
    return 0;
}

static const char *rl_blank(const char *p, const char *end)
{
    while (p < end && (*p == ' ' || *p == '\n' || *p == '\r' || *p == '\t')) p++;
    return p;
}

/* the value of a key of the object at p (its own keys only): where it starts, and *stop past it; 0 when it has none */
static const char *rl_key(const char *p, const char *end, const char *key, const char **stop)
{
    const char *k, *v, *q;
    unsigned i;
    p = rl_blank(p, end);
    if (p >= end || *p++ != '{') return 0;
    for (;;) {
        p = rl_blank(p, end);
        if (p >= end || *p != '"') return 0;
        k = p + 1;
        if (!(q = rl_skip(p, end))) return 0;
        v = rl_blank(q, end);
        if (v >= end || *v != ':') return 0;
        v = rl_blank(v + 1, end);
        if (!(p = rl_skip(v, end))) return 0;
        for (i = 0; key[i] && k + i < q - 1 && k[i] == key[i]; i++) ;
        if (!key[i] && k + i == q - 1) {
            *stop = p;
            return v;
        }
        p = rl_blank(p, end);
        if (p >= end || *p++ != ',') return 0;
    }
}

static int rl_int(const char *p, const char *end, const char *key, int none)
{
    const char *stop, *v = rl_key(p, end, key, &stop);
    int n = 0, neg = 0;
    if (!v) return none;
    if (*v == 't') return 1;
    if (*v == 'f') return 0;
    if (*v == '-') neg = 1, v++;
    if (v >= stop || *v < '0' || *v > '9') return none;
    for (; v < stop && *v >= '0' && *v <= '9' && n < 1000000; v++) n = n * 10 + (*v - '0');
    return neg ? -n : n;
}

/* keep what of a WLED light's state puts it back: 1, or 0 when this is not one */
static int rl_keep(struct rl_light *l, const char *p, const char *end)
{
    static const char *const keep[] = { "id", "on", "frz", "bri", "col", "fx", "sx", "ix", "pal" };
    const char *stop, *seg, *v, *vs, *q;
    unsigned n = 0, ids = 0, k, i;
    int on = rl_int(p, end, "on", -1), bri = rl_int(p, end, "bri", -1), id, any;
    if (on < 0 || bri < 0 || bri > 255 || !(seg = rl_key(p, end, "seg", &stop)) || *seg != '[') return 0;
    l->seg[n++] = '[';
    for (seg = rl_blank(seg + 1, stop); seg < stop && *seg == '{'; seg = rl_blank(q, stop)) {
        if (!(q = rl_skip(seg, stop))) return 0;
        id = rl_int(seg, q, "id", -1);
        if (id >= 0 && id < 256 && ids < RL_IDS) {
            if (ids) l->seg[n++] = ',';
            l->seg[n++] = '{';
            for (k = 0, any = 0; k < sizeof keep / sizeof keep[0]; k++) {
                if (!(v = rl_key(seg, q, keep[k], &vs))) continue;
                while (vs > v && (vs[-1] == ' ' || vs[-1] == '\n' || vs[-1] == '\r' || vs[-1] == '\t')) vs--;
                if (n + (unsigned)(vs - v) + 12 >= RL_SEG_MAX) return 0;
                if (any++) l->seg[n++] = ',';
                l->seg[n++] = '"';
                for (i = 0; keep[k][i]; i++) l->seg[n++] = keep[k][i];
                l->seg[n++] = '"';
                l->seg[n++] = ':';
                while (v < vs) l->seg[n++] = *v++;
            }
            l->seg[n++] = '}';
            l->ids[ids++] = (unsigned char)id;
        }
        q = rl_blank(q, stop);
        if (q < stop && *q == ',') q++;
    }
    if (!ids) return 0;
    l->seg[n++] = ']';
    l->seg[n] = 0;
    l->seg_len = n;
    l->n_ids = ids;
    l->on = on != 0;
    l->bri = bri;
    l->preset = rl_int(p, end, "pl", -1);               /* a playlist was running: its preset starts it again */
    return 1;
}

/* a look's JSON with the light's own state filled in: its length, or 0 when it does not fit */
static unsigned rl_body(const struct rl_light *l, const char *b, char *out, unsigned cap)
{
    unsigned n = 0, k, ids = l->saved ? l->n_ids : 1;
    int m;
    while (*b) {
        if (n + 1 >= cap) return 0;
        if (*b != '@' || !l->wled) {
            out[n++] = *b++;
            continue;
        }
        if (str_starts(b, "@on")) {
            m = RL_FMT(out + n, cap - n, "%s", !l->saved || l->on ? "true" : "false");
            b += 3;
        } else if (str_starts(b, "@bri")) {
            m = RL_FMT(out + n, cap - n, "%d", l->saved ? l->bri : 128);
            b += 4;
        } else if (str_starts(b, "@seg")) {
            m = RL_FMT(out + n, cap - n, "%s", l->saved ? l->seg : "[{\"id\":0}]");
            b += 4;
        } else if (str_starts(b, "@each(")) {
            const char *f = b + 6, *e = f;
            int depth = 1;
            for (; *e; e++) {
                if (*e == '(') depth++;
                else if (*e == ')' && !--depth) break;
            }
            if (!*e) return 0;
            for (k = 0; k < ids; k++) {
                m = RL_FMT(out + n, cap - n, "%s{\"id\":%u,%.*s}", k ? "," : "[", l->saved ? l->ids[k] : 0u,
                           (int)(e - f), f);
                if (m <= 0 || (unsigned)m >= cap - n) return 0;
                n += (unsigned)m;
            }
            m = RL_FMT(out + n, cap - n, "]");
            b = e + 1;
        } else
            return 0;
        if (m <= 0 || (unsigned)m >= cap - n) return 0;
        n += (unsigned)m;
    }
    out[n] = 0;
    return n;
}

/* ---- scorefeed.cfg ---- */
/* the room line: 1 when this is it */
static int rl_room_line(const char *p)
{
    if (!str_starts(p, "room") || (p[4] && p[4] != '\n' && p[4] != '\r')) return 0;
    return rl.room = 1;
}

/* a `light ` or `look ` line (raw: the line's start, cut at its end here; it stays where it is): 0, or what is wrong */
static const char *rl_line(char *raw)
{
    const char *p = raw + (raw[1] == 'i' ? 6 : 5);
    char *e, url[280];
    struct rl_light *l;
    unsigned k, i, ms;
    int ok, n;
    for (e = raw; *e && *e != '\n' && *e != '\r'; e++) ;
    *e = 0;
    n = (int)number(&p, &ok);
    if (!ok || n < 1 || n > RL_LIGHTS) return "its number is not 1 to 4";
    l = &rl.l[n - 1];
    while (*p == ' ') p++;
    if (raw[1] == 'i') {
        l->wled = str_starts(p, "wled ");
        if (!l->wled && !str_starts(p, "post ")) return "not a kind of light";
        for (p += 5; *p == ' '; p++) ;
        for (i = 0; p[i] && p[i] != ' ' && i + 1 < sizeof url; i++) url[i] = p[i];
        url[i] = 0;
        if (!feed_parse_url(url, l->host, sizeof l->host, &l->port, l->path, sizeof l->path))
            return "its address is not an http:// one";
        if (!feed_ipv4(l->host, l->ip)) return "its address is not an IPv4 one";
        l->fd = -1;
        l->shows = RL_OVER;
        if (!l->used) rl.n++;
        l->used = 1;
        return 0;
    }
    for (k = 0; k < RL_LOOKS; k++) {
        for (i = 0; rl_names[k][i] && rl_names[k][i] == p[i]; i++) ;
        if (!rl_names[k][i] && p[i] == ' ') break;
    }
    if (k == RL_LOOKS) return "not a moment of a game";
    p += i;
    ms = (unsigned)number(&p, &ok);
    if (!ok) return "its time is not a number";
    while (*p == ' ') p++;
    if (*p != '{') return "it says nothing to send";
    if (l->look[k].n < 2) l->look[k].body[l->look[k].n++] = p;
    l->look[k].ms = ms;
    if ((k == RL_JP || k == RL_TILT) && l->look[k].ms < RL_FLASH_MIN) l->look[k].ms = RL_FLASH_MIN;
    if (k <= RL_MB && l->look[k].n == 2 && l->look[k].ms < RL_FLASH_MIN) l->look[k].ms = RL_FLASH_MIN;
    return 0;
}

/* ---- the game ---- */
static void rl_game(unsigned long now)                  /* a game starts (or one going on is started over) */
{
    unsigned i;
    rl.playing = 1;
    rl.mb = rl.shot = 0;
    rl.base_ms = now;
    RL_ROOM("playing");
    for (i = 0; i < RL_LIGHTS; i++) {
        struct rl_light *l = &rl.l[i];
        if (!l->used || l->touched) continue;           /* still as the last game left it: what was kept holds */
        l->need_save = 1;
        l->saved = l->save_bad = l->preset_due = 0;
        if (l->state == RL_WAIT) l->state = RL_READY;
    }
}

static void rl_over(unsigned long now)
{
    unsigned i;
    if (!rl.playing) return;
    rl.playing = rl.mb = rl.shot = 0;
    rl.base_ms = now;
    RL_ROOM("over");
    for (i = 0; i < RL_LIGHTS; i++) {
        struct rl_light *l = &rl.l[i];
        l->over_ms = now;
        if (!l->used) continue;
        if (!l->touched) l->need_save = 0;
        RL_SAY("room lights: light %u - game over: %u look(s) taken so far, %u not taken, the slowest answer %lu ms",
               i + 1, l->taken, l->lost, l->slowest);
        l->slowest = 0;
    }
}

static void rl_multiball(int on, unsigned long now)
{
    if (!rl.playing || rl.mb == on) return;
    rl.mb = on;
    rl.base_ms = now;
    if (on) RL_ROOM("multiball on");
    else RL_ROOM("multiball off");
}

static void rl_shot(int look, unsigned long now)        /* RL_JP or RL_TILT */
{
    if (!rl.playing) return;
    rl.shot = look;
    rl.shot_seq++;
    rl.shot_ms = now;
    if (look == RL_JP) RL_ROOM("jackpot");
    else RL_ROOM("tilt");
}

/* what the light should show now */
static int rl_wanted(struct rl_light *l, unsigned long now)
{
    if (rl.playing && rl.shot && l->look[rl.shot].n) {
        if (l->shot_seq != rl.shot_seq) {
            if (l->shows == rl.shot && (long)(l->shot_until - now) > 0) l->shot_seq = rl.shot_seq;   /* one flash */
            else if (l->shows != rl.shot && now - rl.shot_ms < RL_LATE_MS) return rl.shot;
        }
        if (l->shot_seq == rl.shot_seq && l->shows == rl.shot && (long)(l->shot_until - now) > 0) return rl.shot;
    }
    if (rl.playing && rl.mb && l->look[RL_MB].n) return RL_MB;
    if (rl.playing && l->look[RL_PLAY].n) return RL_PLAY;
    return RL_OVER;
}

/* ---- the posts ---- */
static void rl_done(struct rl_light *l, unsigned no, const char *why)
{
    unsigned long now = pm_ms();
    if (l->fd >= 0) close(l->fd);
    l->fd = -1;
    if (why) {
        l->lost++;
        if (!l->down) RL_SAY(l->status ? "room lights: light %u - %s (HTTP %d); it is tried again until it takes one"
                                       : "room lights: light %u - %s; it is tried again until it takes one", no, why,
                             l->status);
        l->down = 1;
        if (l->fails < 1000) l->fails++;
        if (l->doing == RL_SAVE && l->resp_len && ++l->save_bad >= 3) {
            l->need_save = 0;
            RL_SAY("room lights: light %u - what it showed could not be read: it gets its normal look at the game's end",
                   no);
        }
        if (l->doing == RL_PRESET && l->fails >= 3) l->preset_due = 0;
        l->wait = l->fails < 5 ? 100ul << l->fails : rl.playing ? 5000ul : 15000ul;
        l->state = RL_WAIT;
        l->state_ms = now;
        return;
    }
    if (l->down) RL_SAY("room lights: light %u - it answers again", no);
    l->down = 0;
    l->fails = 0;
    l->state = RL_READY;
    if (now - l->since > l->slowest) l->slowest = now - l->since;
    if (l->doing == RL_SAVE) {
        l->need_save = 0;
        return;
    }
    if (l->doing == RL_PRESET) {
        l->preset_due = 0;
        return;
    }
    l->taken++;
    if (l->was != l->doing) {
        unsigned long from = l->doing == RL_JP || l->doing == RL_TILT ? rl.shot_ms
                             : l->was == RL_JP || l->was == RL_TILT ? l->shot_until : rl.base_ms;
        RL_SAY("room lights: light %u shows its %s look, %lu ms after", no, rl_names[l->doing], now - from);
    }
    l->shows = l->doing;
    l->phase = l->doing_phase;
    l->phase_ms = now;
    if (l->doing == RL_JP || l->doing == RL_TILT) {
        l->shot_seq = l->doing_shot;
        l->shot_until = now + l->look[l->doing].ms;
    }
    if (l->doing == RL_OVER) {
        l->touched = 0;
        l->preset_due = l->wled && l->saved && l->preset > 0;
    }
}

/* pick the next thing to send: 1 with doing / doing_phase set, 0 for nothing */
static int rl_pick(struct rl_light *l, unsigned long now)
{
    int want = rl_wanted(l, now);
    if (!rl.playing && !l->touched && !l->preset_due) return 0;
    if (l->need_save && !l->touched) {
        if (l->wled || l->look[RL_SAVE].n) {
            l->doing = RL_SAVE;
            return 1;
        }
        l->need_save = 0;
    }
    l->doing = want;
    l->doing_phase = 0;
    l->doing_shot = rl.shot_seq;
    if (want == RL_OVER && !l->touched) {               /* as it was before the game already */
        if (l->preset_due) {
            l->doing = RL_PRESET;
            return 1;
        }
        return 0;
    }
    if (!rl.playing && now - l->over_ms > RL_GIVE_UP_MS) {
        RL_SAY("room lights: a light has not answered for ten minutes after the game; it is left as it is");
        l->touched = 0;
        l->shows = RL_OVER;
        return 0;
    }
    if (l->shows == want) {
        if (l->look[want].n < 2 || want > RL_MB || now - l->phase_ms < l->look[want].ms) return 0;
        l->doing_phase = !l->phase;                     /* the other half of a pulse */
    }
    return 1;
}

static unsigned rl_request(struct rl_light *l)
{
    static char body[RL_REQ_MAX - 512];
    const char *b;
    unsigned n = 0;
    int m;
    int get = l->doing == RL_SAVE && l->wled;
    body[0] = 0;
    if (l->doing == RL_PRESET) {
        m = RL_FMT(body, sizeof body, "{\"ps\":%d}", l->preset);
        n = m > 0 ? (unsigned)m : 0;
    } else if (!get) {
        b = l->look[l->doing].body[l->doing_phase];
        if (l->doing == RL_OVER && l->wled && !l->saved && l->look[RL_NORMAL].n) b = l->look[RL_NORMAL].body[0];
        n = b ? rl_body(l, b, body, sizeof body) : 0;
    }
    if (!get && !n) return 0;
    m = RL_FMT(l->req, sizeof l->req, "%s %s HTTP/1.0\r\nHost: %s:%u\r\nUser-Agent: PAD-room-lights\r\n"
               "Content-Type: application/json\r\nContent-Length: %u\r\nConnection: close\r\n\r\n%s", get ? "GET" : "POST",
               l->path, l->host, l->port, n, body);
    return m > 0 && (unsigned)m < sizeof l->req ? (unsigned)m : 0;
}

/* the whole answer to a GET is in: 1 yes, 0 not yet (eof: no more comes) */
static int rl_whole(const struct rl_light *l, const char **body, int eof)
{
    unsigned i, len = 0;
    int have = 0;
    for (i = 0; i + 3 < l->resp_len; i++) {
        const char *p = l->resp + i;
        static const char cl[] = "content-length:";
        unsigned k;
        if (p[0] == '\r' && p[1] == '\n' && p[2] == '\r' && p[3] == '\n') {
            *body = p + 4;
            return eof || (have && l->resp_len - i - 4 >= len);
        }
        if (p[0] != '\n') continue;
        for (k = 0; cl[k] && i + 1 + k < l->resp_len && (p[1 + k] | 32) == (cl[k] | 32); k++) ;
        if (cl[k]) continue;
        for (p += 1 + k; *p == ' '; p++) ;
        for (len = 0; *p >= '0' && *p <= '9' && len < 1000000; p++) len = len * 10u + (unsigned)(*p - '0');
        have = 1;
    }
    return 0;
}

static void rl_step(struct rl_light *l, unsigned no)
{
    unsigned char sa[16];
    unsigned long now = pm_ms();
    const char *body = 0;
    long got = 0;
    int k, e;
    switch (l->state) {
    case RL_WAIT:
        if (now - l->state_ms < l->wait) return;
        l->state = RL_READY;
        /* fall through */
    case RL_READY:
        if (!rl_pick(l, now)) return;
        l->status = 0;
        l->sent = l->resp_len = 0;
        l->since = now;
        l->req_len = rl_request(l);
        if (!l->req_len) {
            rl_done(l, no, "a look did not fit");
            return;
        }
        l->fd = socket(2 /* AF_INET */, 1 | 0x800 | 0x80000 /* SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC */, 0);
        if (l->fd < 0) {
            rl_done(l, no, "no socket");
            return;
        }
        l->state = RL_CONN;
        l->state_ms = now;
        /* fall through */
    case RL_CONN:
        for (k = 0; k < 16; k++) sa[k] = 0;
        sa[0] = 2;
        sa[2] = (unsigned char)(l->port >> 8);
        sa[3] = (unsigned char)(l->port & 255u);
        for (k = 0; k < 4; k++) sa[4 + k] = l->ip[k];
        if (connect(l->fd, (const void *)sa, 16) != 0) {
            e = RL_ERRNO();
            if (e == 115 /* EINPROGRESS */ || e == 114 /* EALREADY */ || e == 4 /* EINTR */) {
                if (now - l->state_ms >= RL_TIMEOUT_MS) rl_done(l, no, "it did not answer");
                return;
            }
            if (e != 106 /* EISCONN */) {
                rl_done(l, no, e == 111 ? "it refused the connection" : e == 113 || e == 101 ? "no way to its address"
                        : "the connection failed");
                return;
            }
        }
        l->state = RL_SEND;
        l->state_ms = now;
        if (l->doing != RL_SAVE && l->doing != RL_PRESET) {     /* from here on it may have changed, answer or not */
            l->touched = 1;
            if (l->shows >= 0) l->was = l->shows;
            l->shows = -1;
        }
        /* fall through */
    case RL_SEND:
        while (l->sent < l->req_len) {
            got = send(l->fd, l->req + l->sent, l->req_len - l->sent, 0x4000 | 0x40 /* MSG_NOSIGNAL | MSG_DONTWAIT */);
            if (got > 0) {
                l->sent += (unsigned)got;
                continue;
            }
            e = RL_ERRNO();
            if (got < 0 && (e == 11 || e == 4) && now - l->state_ms < RL_TIMEOUT_MS) return;
            rl_done(l, no, "it hung up");
            return;
        }
        l->state = RL_READ;
        l->state_ms = now;
        /* fall through */
    case RL_READ:
        for (;;) {
            if (l->resp_len >= RL_RESP_MAX) break;
            got = read(l->fd, l->resp + l->resp_len, RL_RESP_MAX - l->resp_len);
            if (got <= 0) break;
            l->resp_len += (unsigned)got;
        }
        l->resp[l->resp_len] = 0;
        e = got < 0 ? RL_ERRNO() : 0;
        k = l->doing == RL_SAVE && l->wled ? rl_whole(l, &body, got == 0) : l->resp_len >= 12;
        if (!k && got < 0 && (e == 11 || e == 4) && now - l->state_ms < RL_TIMEOUT_MS) return;
        l->status = feed_status(l->resp, l->resp_len);
        if (l->status < 200 || l->status > 299) {
            rl_done(l, no, l->status ? "it refused what was sent" : l->resp_len ? "its answer is not HTTP" : "it sent no answer");
            return;
        }
        if (l->doing == RL_SAVE && l->wled) {
            if (!k || !body || !rl_keep(l, body, l->resp + l->resp_len)) {
                rl_done(l, no, "what it shows could not be read");
                return;
            }
            l->saved = 1;
            RL_SAY("room lights: light %u - before the game: %s, brightness %d, %u segment(s)%s", no, l->on ? "on" : "off",
                   l->bri, l->n_ids, l->preset > 0 ? ", a playlist running" : "");
        }
        rl_done(l, no, 0);
        return;
    }
}

static void rl_tick(void)
{
    unsigned i;
    for (i = 0; i < RL_LIGHTS; i++) if (rl.l[i].used) rl_step(&rl.l[i], i + 1);
}

/* ---- the words on the screen -------------------------------------------------------------------------------------
 * 0, or a number for words that say a jackpot was awarded (its digits left out, so a value counting up is the same
 * words). shout: this game writes its awards "SHARK JACKPOT!", so only those count; a game that never does has them end
 * in the word. "JACKPOT!" closing its line is one whatever the next line says (Avengers: "JACKPOT!" over "MJOLNIR ATTACK
 * IS LIT"). A line that offers one ("SHOOT THE RAMP FOR JACKPOT!"), or says it grew ("JACKPOT + 300,000 =
 * 1,050,000"), is not one. */
static unsigned rl_jackpot_words(const char *s, int shout)
{
    static const char *const no[] = {
        "SHOOT", "LIT", "LIGHT", "LIGHTS", "LITE", "RELIGHT", "FOR", "READY", "TIL", "UNTIL", "MORE", "HIT", "COMPLETE",
        "INCREASED", "INCREASES", "GROWS", "BUILDS", "BUILD", "NOW", "VALUE", "LEFT", "CHAMP", "CHAMPION", "TO",
        "COLLECT", "IS", "ADD", "ADDS", "AWARD", "BASE", "TIMER", "RAISED", "NEXT", "CURRENT", "INVALID", "NEW", "AT",
        "ON", "LAST", 0 };
    static const char jp[] = "JACKPOT";
    char w[24];
    unsigned h = 2166136261u, n = 0, i, k, got = 0, last = 0;
    for (i = 0; i < 96; i++) {
        char c = s[i];
        if (c >= 'a' && c <= 'z') c = (char)(c - 32);
        if (c == '+') return 0;
        if (c >= 'A' && c <= 'Z') {
            if (n < sizeof w - 1) w[n++] = c;
            h = (h ^ (unsigned char)c) * 16777619u;
            continue;
        }
        if (n) {
            w[n] = 0;
            for (k = 0; no[k]; k++) {
                const char *a = no[k], *b = w;
                while (*a && *a == *b) a++, b++;
                if (!*a && !*b) return 0;
            }
            for (k = 0; n >= 7 && k < 7 && w[n - 7 + k] == jp[k]; k++) { }
            last = n >= 7 && k == 7;
            if (last && (!shout || c == '!')) got = 1;
            h = (h ^ ' ') * 16777619u;
        } else if (c && c != ' ' && c != '!' && c != '\n' && !shout) last = 0;      /* a value after it: a label */
        n = 0;
        if (!c || (c == '\n' && got && shout)) break;
    }
    return got && (shout || last) ? h | 1u : 0;
}

#endif
