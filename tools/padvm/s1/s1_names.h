/* s1_names.h - PAD-2736: the players' names and handicaps on Stern Spike 1, by one more wire from the relay back to the
 * machine's USB serial adapter (the relay's TX to the adapter's RX). Only with S1_FEED_LIVE: the port is open then from a
 * game's start to its end. Without the wire nothing ever arrives and the machine sends and plays as it did.
 *
 * The line, plain ASCII, made by resources/score_relay/score_relay.py names_line():
 *
 *   PAD1|1804289383|2,0,-1,0|Ann|Bob|Cy||5A0C
 *
 * the names' number (0: the app has none), the four handicaps (-3 to 3), the four names (24 letters at most, no bar), and
 * the CRC-16 (CCITT, from FFFF) of all before it, its last bar too. A line that is cut short, too long or wrong anywhere is
 * dropped whole: the relay says it again with its next answer.
 *
 * The machine's own lines say how it hears, in `hears`: "" it has not yet (the relay answers that with the line of no
 * names), "names", or "levels" on a card with the Handicap option. Only then does the relay ask the app for them, so the app
 * never shows a handicap that cannot get here. A wire that went dead is noticed after a whole game with nothing on it.
 *
 * The names of a game are its own: a new game has none until the answer to its first line is here, a moment later.
 *
 * Included by s1_scorefeed.h; the banner (hear_banner) needs vm_words.h, which comes later. */

#define HEAR_NAME 25
#define HEAR_LINE 160
#define HEAR_TURN_MS 4000                /* how long after a turn starts it may still be announced, as in pad_names.h */
#define HEAR_BAN_MS 3500

static struct hear_set { unsigned rev; signed char level[4]; char name[4][HEAR_NAME]; } hear_s;
static volatile unsigned hear_game;      /* the live game hear_s came in, by feed_l_games: 0 none */
static unsigned hear_at;                 /* the live game the last good line came in: 0 never */
static int hear_named;                   /* the card has the Handicap option (padrules_s1.h) */
static int hear_tell;                    /* the relay does not know yet that it is heard */
static char hear_b[HEAR_LINE];
static unsigned hear_n;
static int hear_turn, hear_up, hear_ban; /* whose turn is to be announced, whose it is, whose name is up: 0 none */
static int64_t hear_turn_ms, hear_ban_ms;

static int hear_hears(void) { return hear_at && feed_l_games - hear_at <= 1; }

/* the handicap with the name of player p (0 to 3) in the game that is played, 0 none */
static __attribute__((unused)) int hear_level(int p)
{
    return hear_named && feed_l_on && hear_game == feed_l_games && p >= 0 && p <= 3 && hear_s.name[p][0] ? hear_s.level[p] : 0;
}

static unsigned hear_crc(const char *s, unsigned n)
{
    unsigned c = 0xFFFF;
    while (n--) {
        c ^= (unsigned)(unsigned char)*s++ << 8;
        for (int k = 0; k < 8; k++) c = (c & 0x8000 ? c << 1 ^ 0x1021 : c << 1) & 0xFFFF;
    }
    return c;
}

/* hear_b's hear_n bytes as a whole line into got: 0 when anything is wrong with it */
static int hear_read_line(struct hear_set *got)
{
    const char *p = hear_b, *end;
    unsigned want = 0;
    memset(got, 0, sizeof *got);
    if (hear_n < 9 || p[0] != 'P' || p[1] != 'A' || p[2] != 'D' || p[3] != '1' || p[4] != '|') return 0;
    end = p + hear_n - 4;
    for (int k = 0; k < 4; k++) {
        char c = end[k];
        if (!((c >= '0' && c <= '9') || (c >= 'A' && c <= 'F'))) return 0;
        want = want << 4 | (unsigned)(c <= '9' ? c - '0' : c - 'A' + 10);
    }
    if (hear_crc(hear_b, hear_n - 4) != want) return 0;
    for (p += 5; p < end && *p >= '0' && *p <= '9'; p++) got->rev = got->rev * 10 + (unsigned)(*p - '0');
    if (p >= end || *p++ != '|') return 0;
    for (int k = 0; k < 4; k++) {
        int minus = p < end && *p == '-';
        p += minus;
        if (p + 1 >= end || *p < '0' || *p > '3') return 0;
        got->level[k] = (signed char)(minus ? '0' - *p : *p - '0');
        p++;
        if (*p++ != (k < 3 ? ',' : '|')) return 0;
    }
    for (int k = 0; k < 4; k++) {
        unsigned n = 0;
        for (; p < end && *p != '|'; p++) {
            if (*p < ' ' || *p > '~' || n >= HEAR_NAME - 1) return 0;
            got->name[k][n++] = *p;
        }
        if (p++ >= end) return 0;
    }
    return p == end;
}

static void hear_line(void)
{
    struct hear_set got;
    if (!hear_read_line(&got)) return;
    if (!hear_hears()) { hear_tell = 1; SAY("%s: score feed: the relay's line comes in, so names can too", S1_SLUG); }
    hear_at = feed_l_games;
    if (hear_game == feed_l_games && hear_s.rev == got.rev) return;
    hear_game = 0;                                       /* one core: nobody reads a half written set */
    __asm__ volatile("" ::: "memory");
    hear_s = got;
    __asm__ volatile("" ::: "memory");
    hear_game = feed_l_games;
    if (!got.rev) return;
    SAY("%s: names: \"%s\" \"%s\" \"%s\" \"%s\" (revision %u)", S1_SLUG, got.name[0], got.name[1], got.name[2], got.name[3], got.rev);
    for (int i = 0; hear_named && i < 4; i++)
        if (got.name[i][0] && got.level[i])
            SAY("%s: handicap: player %d (%s) at %d, with the name", S1_SLUG, i + 1, got.name[i], got.level[i]);
}

/* the sending thread, each frame with the port open: what came in, a few bytes at most at a time */
static void hear_take(int fd)
{
    char b[64];
    int n = g_read(fd, b, sizeof b);
    for (int i = 0; i < n; i++) {
        if (b[i] == '\n') {
            if (hear_n && hear_n < HEAR_LINE) hear_line();
            hear_n = 0;
        } else if (b[i] != '\r') {
            if (hear_n < HEAR_LINE) hear_b[hear_n] = b[i];
            if (hear_n < HEAR_LINE) hear_n++;            /* HEAR_LINE: too long, dropped to its end */
        }
    }
}

/* the same thread, each frame: a turn that starts is announced once, and again only when the player up changes */
static void hear_step(int64_t now)
{
    static unsigned games;
    int up;
    if (!feed_l_on) { hear_turn = hear_ban = 0; return; }
    if (games != feed_l_games) { games = feed_l_games; hear_up = 0; }
    up = g_feed_up();
    if (up >= 1 && up <= 4 && up != hear_up) { hear_up = hear_turn = up; hear_turn_ms = now; }
    if (hear_turn && now - hear_turn_ms > HEAR_TURN_MS) hear_turn = 0;
    if (hear_turn && hear_game == games && hear_s.name[hear_turn - 1][0]) {
        hear_ban = hear_turn;
        hear_ban_ms = now;
        hear_turn = 0;
        SAY("%s: names: player %d, %s", S1_SLUG, hear_ban, hear_s.name[hear_ban - 1]);
    }
    if (hear_ban && (now - hear_ban_ms > HEAR_BAN_MS || hear_game != games)) hear_ban = 0;
}

/* the end of a line of ours: how it hears. The report of a finished game says it only when it does. */
static int hear_says(char *s, unsigned cap, int report)
{
    if (report && !hear_hears()) { *s = 0; return 0; }
    hear_tell = 0;
    return g_snprintf(s, cap, ",\"hears\":\"%s\"", !hear_hears() ? "" : hear_named ? "levels" : "names");
}
