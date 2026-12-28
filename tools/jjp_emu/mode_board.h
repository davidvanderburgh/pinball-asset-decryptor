/* mode_board.h - PAD-2293: the online boards for challenge modes, the part every C runtime shares.
 *
 * A mode a group shares can have a BOARD: a page on a server of the group's own (pinball_decryptor/mode_board_server.py)
 * that ranks each machine by its best run of that mode. A machine that joined one has a line in its scorefeed.cfg
 * (plugins/mode_boards.py cfg_lines), up to MB_BOARDS of them:
 *
 *   board <http://a.b.c.d[:port][/path]>|<board id>|<the machine's key>|<the mode's rules>|<machine>|<mode>
 *
 * Whenever one of those modes ends the runtime notes the run (mb_note: the player's best of the game is kept), and at the
 * game's end it posts one line of JSON per board whose mode was played, apart from the score feed's report:
 *
 *   {"source":"PAD mode board","v":1,"board":"..","machine":"..","rules":"..","mode":"..","game":"..","port":"..",
 *    "game_number":n,"game_type":"..","time":unix or 0,"run":"<this game's own id>","scores":[..],
 *    "results":[{"player":1,"points":n,"won":true,"seconds":s}]}
 *
 * PAD-2604: a board can be a CHALLENGE OF THE WEEK, a set of modes that take turns, a week each. Two kinds of line after
 * the board's own say so, and its post says the "week" it was played in:
 *
 *   weekly <board id>|<the week it began: whole weeks since Monday 1969-12-29>|<how many modes take turns>
 *   weekmode <board id>|<which turn, from 0>|<rules>|<mode>             (none for a mode this machine does not have)
 *
 * The host works out the week and hands it to mb_week_set, which puts that week's mode on the board (core/weekly.py has the
 * same sums). A host that never calls it posts nothing for such a board.
 *
 * signed with the machine's key: the header X-PAD-Sign is the hex HMAC-SHA256 of the body. The key is never sent, never
 * logged. Included by pad_mode_runtime.c (Spike 2 and Spike 3) and jjp_feed.c (Jersey Jack, and through it Pinball
 * Brothers); tools/jjp_emu/mode_board.h is the same file, byte for byte (tests/test_pad2293_mode_boards.py).
 * The host defines MB_FMT (an snprintf) and feed_parse_url before it. No libc of its own: the Stern runtime is -nostdlib. */
#ifndef PAD_MODE_BOARD_H
#define PAD_MODE_BOARD_H
#include <stdint.h>

#define MB_BOARDS     4                         /* boards a machine may be on (mode_boards.BOARDS_MAX) */
#define MB_PLAYERS    4
#define MB_LINE_MAX   600                       /* a board line, with its newline */
#define MB_JSON_MAX   1536
#define MB_NAME_MAX   64                        /* a mode's name, NUL included */
#define MB_WEEK_MODES 12                        /* modes that take turns (mode_board_server.WEEK_MODES_MAX) */
#define MB_SECONDS    86400u                    /* the longest run a post may say */
#define MB_POINTS     10000000000000ll         /* ... and its most points (the server's POINTS_MAX) */

struct mb_board {
    char host[96], path[160];
    unsigned port;
    unsigned char ip[4], key[32];
    char id[17], rules[17], machine[128], mode[MB_NAME_MAX];
};
struct mb_weekly {
    unsigned n;                                 /* modes that take turns, 0: an ordinary board */
    int first, week;                            /* the week it began; the week on now, 0 not known */
    struct { char rules[17], mode[MB_NAME_MAX]; } m[MB_WEEK_MODES];
};
struct mb_run { unsigned char seen, won; long long points; unsigned seconds; };

static struct {
    unsigned n;                                 /* boards joined */
    struct mb_board b[MB_BOARDS];
    struct mb_weekly w[MB_BOARDS];
    struct mb_run best[MB_BOARDS][MB_PLAYERS];  /* this game's best run of each player */
} mb;

/* ---- SHA-256 (FIPS 180-4) and HMAC (RFC 2104) ---- */
struct mb_sha { uint32_t h[8]; unsigned char buf[64]; uint64_t len; };

static uint32_t mb_ror(uint32_t v, unsigned n) { return (v >> n) | (v << (32 - n)); }

static void mb_sha_block(struct mb_sha *s, const unsigned char *p)
{
    static const uint32_t k[64] = {
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2 };
    uint32_t w[64], v[8], a, b;
    unsigned i;
    for (i = 0; i < 16; i++)
        w[i] = (uint32_t)p[4 * i] << 24 | (uint32_t)p[4 * i + 1] << 16 | (uint32_t)p[4 * i + 2] << 8 | p[4 * i + 3];
    for (; i < 64; i++)
        w[i] = w[i - 16] + w[i - 7] + (mb_ror(w[i - 15], 7) ^ mb_ror(w[i - 15], 18) ^ (w[i - 15] >> 3))
               + (mb_ror(w[i - 2], 17) ^ mb_ror(w[i - 2], 19) ^ (w[i - 2] >> 10));
    for (i = 0; i < 8; i++) v[i] = s->h[i];
    for (i = 0; i < 64; i++) {
        a = v[7] + (mb_ror(v[4], 6) ^ mb_ror(v[4], 11) ^ mb_ror(v[4], 25)) + ((v[4] & v[5]) ^ (~v[4] & v[6])) + k[i] + w[i];
        b = (mb_ror(v[0], 2) ^ mb_ror(v[0], 13) ^ mb_ror(v[0], 22)) + ((v[0] & v[1]) ^ (v[0] & v[2]) ^ (v[1] & v[2]));
        v[7] = v[6]; v[6] = v[5]; v[5] = v[4]; v[4] = v[3] + a;
        v[3] = v[2]; v[2] = v[1]; v[1] = v[0]; v[0] = a + b;
    }
    for (i = 0; i < 8; i++) s->h[i] += v[i];
}

static void mb_sha_start(struct mb_sha *s)
{
    static const uint32_t h[8] = { 0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                                   0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19 };
    unsigned i;
    for (i = 0; i < 8; i++) s->h[i] = h[i];
    s->len = 0;
}

static void mb_sha_add(struct mb_sha *s, const void *data, unsigned long n)
{
    const unsigned char *p = (const unsigned char *)data;
    for (; n; n--) {
        s->buf[s->len++ & 63] = *p++;
        if (!(s->len & 63)) mb_sha_block(s, s->buf);
    }
}

static void mb_sha_end(struct mb_sha *s, unsigned char out[32])
{
    uint64_t bits = s->len * 8;
    unsigned char c = 0x80;
    unsigned i;
    mb_sha_add(s, &c, 1);
    for (c = 0; (s->len & 63) != 56;) mb_sha_add(s, &c, 1);
    for (i = 0; i < 8; i++) {
        c = (unsigned char)(bits >> (56 - 8 * i));
        mb_sha_add(s, &c, 1);
    }
    for (i = 0; i < 32; i++) out[i] = (unsigned char)(s->h[i / 4] >> (24 - 8 * (i & 3)));
}

static void mb_hmac(const unsigned char key[32], const void *data, unsigned long n, unsigned char out[32])
{
    struct mb_sha s;
    unsigned char pad[64];
    unsigned i;
    for (i = 0; i < 64; i++) pad[i] = (unsigned char)((i < 32 ? key[i] : 0) ^ 0x36);
    mb_sha_start(&s);
    mb_sha_add(&s, pad, 64);
    mb_sha_add(&s, data, n);
    mb_sha_end(&s, out);
    for (i = 0; i < 64; i++) pad[i] ^= 0x36 ^ 0x5c;
    mb_sha_start(&s);
    mb_sha_add(&s, pad, 64);
    mb_sha_add(&s, out, 32);
    mb_sha_end(&s, out);
}

/* n bytes as hex, NUL-terminated */
static void mb_hex(char *out, const unsigned char *b, unsigned n)
{
    static const char hex[] = "0123456789abcdef";
    for (; n; n--, b++) {
        *out++ = hex[*b >> 4];
        *out++ = hex[*b & 15];
    }
    *out = 0;
}

/* the X-PAD-Sign value of a body posted to board b */
static void mb_sign(unsigned b, const char *body, unsigned long n, char out[65])
{
    unsigned char mac[32];
    mb_hmac(mb.b[b].key, body, n, mac);
    mb_hex(out, mac, 32);
}

/* ---- scorefeed.cfg's board lines ---- */
static int mb_nibble(char c)
{
    return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1;
}

/* the text up to the next | (or, last, the line's end) into out; 0 when there is none or it does not fit */
static int mb_field(const char **s, char *out, unsigned cap, int last)
{
    const char *p = *s;
    unsigned n = 0;
    for (; *p && *p != '\n' && *p != '\r' && (last || *p != '|'); p++) {
        if (n + 1 >= cap) return 0;
        out[n++] = *p;
    }
    out[n] = 0;
    if (!last && *p++ != '|') return 0;
    *s = p;
    return n > 0;
}

static int mb_hex_ok(const char *s, unsigned n)
{
    unsigned i;
    for (i = 0; s[i]; i++)
        if (mb_nibble(s[i]) < 0) return 0;
    return i == n;
}

static int mb_ipv4(const char *s, unsigned char out[4])
{
    unsigned k, v, digits;
    for (k = 0; k < 4; k++) {
        for (v = 0, digits = 0; *s >= '0' && *s <= '9'; s++, digits++) {
            v = v * 10u + (unsigned)(*s - '0');
            if (v > 255u || digits > 2) return 0;
        }
        if (!digits || (k < 3 && *s++ != '.')) return 0;
        out[k] = (unsigned char)v;
    }
    return *s == 0;
}

/* What follows "board " on a line: 0 kept as the next board, else what is wrong with it (never the key). */
static const char *mb_line(const char *s)
{
    struct mb_board *b;
    char url[272], key[66];
    unsigned i;
    if (mb.n >= MB_BOARDS) return "a machine is on up to 4 boards";
    b = &mb.b[mb.n];
    if (!mb_field(&s, url, sizeof url, 0) || !mb_field(&s, b->id, sizeof b->id, 0) || !mb_field(&s, key, sizeof key, 0)
        || !mb_field(&s, b->rules, sizeof b->rules, 0) || !mb_field(&s, b->machine, sizeof b->machine, 0)
        || !mb_field(&s, b->mode, sizeof b->mode, 1))
        return "the line is not one the app writes";
    if (!mb_hex_ok(b->id, 16) || !mb_hex_ok(b->rules, 16) || !mb_hex_ok(key, 64)) return "its id, rules or key is not one";
    if (!feed_parse_url(url, b->host, sizeof b->host, &b->port, b->path, sizeof b->path)) return "its address is not http://";
    if (!mb_ipv4(b->host, b->ip)) return "its address is not an IPv4 address";
    for (i = 0; i < 32; i++) b->key[i] = (unsigned char)(mb_nibble(key[2 * i]) << 4 | mb_nibble(key[2 * i + 1]));
    mb.n++;
    return 0;
}

/* ---- PAD-2604: the challenge of the week ---- */
static int mb_num(const char **s, int *out)
{
    const char *p = *s;
    int v = 0, d = 0;
    for (; *p >= '0' && *p <= '9' && d < 6; p++, d++) v = v * 10 + (*p - '0');
    *s = p;
    *out = v;
    return d > 0 && !(*p >= '0' && *p <= '9');
}

/* the board a line names, which has to be the last one kept (a board left out takes its lines with it); -1 none */
static int mb_last(const char **s)
{
    char id[17];
    unsigned i;
    if (!mb.n || !mb_field(s, id, sizeof id, 0)) return -1;
    for (i = 0; i < 16; i++)
        if (id[i] != mb.b[mb.n - 1].id[i]) return -1;
    return (int)mb.n - 1;
}

/* What follows "weekly " on a line: 0 kept, else what is wrong with it. */
static const char *mb_weekly_line(const char *s)
{
    int b = mb_last(&s), first, n;
    if (b < 0) return "its board is not on the line before";
    if (!mb_num(&s, &first) || *s++ != '|' || !mb_num(&s, &n) || first < 1 || n < 2 || n > MB_WEEK_MODES)
        return "the line is not one the app writes";
    mb.w[b].n = (unsigned)n;
    mb.w[b].first = first;
    mb.w[b].week = 0;
    mb.b[b].mode[0] = 0;                        /* nothing counts until the week is known */
    return 0;
}

/* What follows "weekmode " on a line: 0 kept, else what is wrong with it. */
static const char *mb_weekmode_line(const char *s)
{
    int b = mb_last(&s), i;
    char rules[17];
    if (b < 0 || !mb.w[b].n) return "its board is not a weekly one";
    if (!mb_num(&s, &i) || *s++ != '|' || i >= (int)mb.w[b].n || !mb_field(&s, rules, sizeof rules, 0)
        || !mb_hex_ok(rules, 16) || !mb_field(&s, mb.w[b].m[i].mode, sizeof mb.w[b].m[i].mode, 1)) {
        if (i >= 0 && i < (int)mb.w[b].n) mb.w[b].m[i].mode[0] = 0;
        return "the line is not one the app writes";
    }
    __builtin_memcpy(mb.w[b].m[i].rules, rules, sizeof rules);
    return 0;
}

/* days since 1970-01-01 of a date (month 1 up); from 1970 on */
static long mb_days(int year, int month, int day)
{
    long y = month > 2 ? year : year - 1, m = month > 2 ? month - 3 : month + 9;
    return y * 365 + y / 4 - y / 100 + y / 400 + (m * 153 + 2) / 5 + day - 1 - 719468;
}

static int mb_week_of(long days) { return (int)((days + 3) / 7); }

/* which of n modes week `week` has on a board that began in week `first` */
static unsigned mb_turn(int week, int first, unsigned n)
{
    int t = (week - first) % (int)n;
    return (unsigned)(t < 0 ? t + (int)n : t);
}

/* The week it is (0: not known) on every weekly board: its mode is that week's from here, and the runs kept of the last
 * one's are dropped. Between games only. */
static void mb_week_set(int week)
{
    unsigned b, p, t;
    for (b = 0; b < mb.n; b++) {
        struct mb_weekly *w = &mb.w[b];
        if (!w->n || w->week == week) continue;
        w->week = week;
        for (p = 0; p < MB_PLAYERS; p++) mb.best[b][p].seen = 0;
        mb.b[b].mode[0] = 0;
        if (!week) continue;
        t = mb_turn(week, w->first, w->n);
        __builtin_memcpy(mb.b[b].mode, w->m[t].mode, sizeof mb.b[b].mode);
        if (w->m[t].mode[0]) __builtin_memcpy(mb.b[b].rules, w->m[t].rules, sizeof mb.b[b].rules);
    }
}

/* 1 when two names are the same as far as a start menu keeps them (39 letters), whatever their case */
static int mb_same_name(const char *a, const char *b)
{
    unsigned k;
    for (k = 0; k < 39; k++) {
        char x = a[k], y = b[k];
        if (x >= 'a' && x <= 'z') x = (char)(x - 32);
        if (y >= 'a' && y <= 'z') y = (char)(y - 32);
        if (x != y) return 0;
        if (!x) return 1;
    }
    return 1;
}

/* 1 when mode `name` waits for its week: it takes turns on a weekly board, and no board has it on this week */
static int mb_week_waits(const char *name)
{
    unsigned b, i, waits = 0;
    if (!name || !*name) return 0;
    for (b = 0; b < mb.n; b++) {
        if (!mb.w[b].n || !mb.w[b].week) continue;
        if (mb.b[b].mode[0] && mb_same_name(mb.b[b].mode, name)) return 0;
        for (i = 0; i < mb.w[b].n; i++)
            if (mb.w[b].m[i].mode[0] && mb_same_name(mb.w[b].m[i].mode, name)) waits = 1;
    }
    return (int)waits;
}

/* ---- a game ---- */
static void mb_new_game(void)
{
    unsigned b, p;
    for (b = 0; b < MB_BOARDS; b++)
        for (p = 0; p < MB_PLAYERS; p++) mb.best[b][p].seen = 0;
}

/* the first board from `b` on that mode `name` counts on, or -1 */
static int mb_next(const char *name, unsigned b)
{
    unsigned k;
    for (; name && *name && b < mb.n; b++) {
        for (k = 0; name[k] && name[k] == mb.b[b].mode[k]; k++) {}
        if (!name[k] && !mb.b[b].mode[k]) return (int)b;
    }
    return -1;
}

static int mb_of(const char *name) { return mb_next(name, 0); }

/* A run of `name` by player (1 up) ended: 1 when it is that player's best of the game so far. It counts on every board
 * the mode is on: two groups can share one mode. */
static int mb_note(const char *name, unsigned player, long long points, int won, unsigned seconds)
{
    int b, best = 0;
    struct mb_run *r;
    if (player < 1 || player > MB_PLAYERS) return 0;
    if (points < 0) points = 0;                 /* more taken than given: nothing made */
    if (points > MB_POINTS) points = MB_POINTS;
    if (seconds > MB_SECONDS) seconds = MB_SECONDS;
    for (b = mb_of(name); b >= 0; b = mb_next(name, (unsigned)b + 1)) {
        r = &mb.best[b][player - 1];
        if (r->seen && (r->points > points || (r->points == points && (r->won || !won)))) continue;
        r->seen = 1;
        r->won = won != 0;
        r->points = points;
        r->seconds = seconds;
        best = 1;
    }
    return best;
}

static int mb_played(unsigned b)
{
    unsigned p;
    for (p = 0; p < MB_PLAYERS; p++)
        if (mb.best[b][p].seen) return 1;
    return 0;
}

/* This game's own id, from what no two games share (the host's random bytes, clock and counters). */
static void mb_game_id(char out[33], const void *seed, unsigned n)
{
    unsigned char mac[32];
    mb_hmac(mb.b[0].key, seed, n, mac);
    mb_hex(out, mac, 16);
}

static unsigned mb_str(char *out, unsigned cap, const char *s)
{
    unsigned n = 0;
    out[n++] = '"';
    for (; s && *s && n + 4 < cap; s++) {
        if ((unsigned char)*s < 0x20) continue;
        if (*s == '"' || *s == '\\') out[n++] = '\\';
        out[n++] = *s;
    }
    out[n++] = '"';
    out[n] = 0;
    return n;
}

/* Board b's post for this game into out; its length, or 0 when its mode was not played (or it does not fit).
 * scores: the players' final ones (1 up, players of them). The braces are \x7b \x7d: the tests' lifter counts them. */
static unsigned mb_json(char *out, unsigned cap, unsigned b, const char *title, const char *port_name, unsigned number,
                        const char *type, long when, const char *id, unsigned players, const long long *scores)
{
    char g[140], pn[140], m[140], mc[260], t[40], wk[24];
    const struct mb_run *r;
    unsigned n, p, any = 0;
    int w;
    if (b >= mb.n || !mb_played(b)) return 0;
    wk[0] = 0;
    if (mb.w[b].n) MB_FMT(wk, sizeof wk, "\"week\":%d,", mb.w[b].week);      /* PAD-2604 */
    mb_str(g, sizeof g, title);
    mb_str(pn, sizeof pn, port_name);
    mb_str(m, sizeof m, mb.b[b].mode);
    mb_str(mc, sizeof mc, mb.b[b].machine);
    mb_str(t, sizeof t, type);
    if (players > MB_PLAYERS) players = MB_PLAYERS;
    for (p = players; p < MB_PLAYERS; p++)
        if (mb.best[b][p].seen) players = p + 1;        /* a player the host did not count has played it */
    w = MB_FMT(out, cap, "\x7b\"source\":\"PAD mode board\",\"v\":1,\"board\":\"%s\",\"machine\":%s,\"rules\":\"%s\",%s\"mode\":%s,"
               "\"game\":%s,\"port\":%s,\"game_number\":%u,\"game_type\":%s,\"time\":%ld,\"run\":\"%s\",\"scores\":[",
               mb.b[b].id, mc, mb.b[b].rules, wk, m, g, pn, number, t, when > 0 ? when : 0l, id);
    if (w <= 0 || (unsigned)w >= cap) return 0;
    n = (unsigned)w;
    for (p = 0; p < players; p++) {
        w = MB_FMT(out + n, cap - n, "%s%lld", p ? "," : "", scores[p]);
        if (w <= 0 || (unsigned)w >= cap - n) return 0;
        n += (unsigned)w;
    }
    w = MB_FMT(out + n, cap - n, "],\"results\":[");
    if (w <= 0 || (unsigned)w >= cap - n) return 0;
    n += (unsigned)w;
    for (p = 0; p < players; p++) {
        r = &mb.best[b][p];
        if (!r->seen) continue;
        w = MB_FMT(out + n, cap - n, "%s\x7b\"player\":%u,\"points\":%lld,\"won\":%s,\"seconds\":%u\x7d", any ? "," : "", p + 1,
                   r->points, r->won ? "true" : "false", r->seconds);
        if (w <= 0 || (unsigned)w >= cap - n) return 0;
        n += (unsigned)w;
        any = 1;
    }
    if (n + 3 > cap) return 0;
    out[n++] = ']';
    out[n++] = 0x7d;
    out[n] = 0;
    return n;
}

/* 1 when a post answered so is worth another try: no answer, a server in trouble, or too many at once. A post the
 * server read and refused would be refused again. */
static int mb_again(int status)
{
    return !status || status >= 500 || status == 429;
}

static const char *mb_why(int status)
{
    return status == 403 ? "the board does not know this machine or its key" : status == 409
           ? "this copy of the mode has other rules than the board's" : status == 422
           ? "the run does not count on this board" : status == 429 ? "too many posts at once" : "the server refused it";
}
#endif
