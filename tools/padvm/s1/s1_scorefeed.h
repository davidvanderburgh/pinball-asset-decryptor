/* s1_scorefeed.h - the score feed on Stern Spike 1 (PAD-2575): each game's final scores, one JSON line down a USB
 * serial adapter, for a small board or computer beside the machine (resources/score_relay) to post to the owner's server.
 *
 * Serial because the machine has no networking to use: Stern's 2.6.30 kernel was built with it left out, so no network
 * adapter of any kind can work. Its ftdi_sio is built in and knows the FT232R (0403:6001) and FT2232 (0403:6010), and
 * the machine's /etc/init.d/game makes /dev/ttyUSB0.
 *
 * The line is what Stern Spike 2's runtime posts (pad_mode_runtime.c feed_json), field for field in its order, so one
 * server takes both. The scores are read as the game's own end-of-game step starts (pad_game_end), before the match and
 * the high scores; a game ended by holding Start never gets there and is not reported, as on Spike 2.
 *
 * Nothing here waits: the report is queued by the game's thread and sent from the display thread, a non-blocking step a
 * frame. The port is opened for a report and shut FEED_LINGER_MS after the last byte: shutting it with bytes still in
 * it could hold the thread up while they drain, so a port that takes nothing is flushed first. No adapter, or one pulled
 * out halfway: FEED_TRIES tries, the whole line again each time, then the report is dropped and the log says so.
 *
 * With S1_FEED_INITIALS (PAD-2645) the scores are kept at the game's end and wait for the players' answer
 * (s1_initials.h): then one line for each player, `event` player_score with their score and initials, and the whole
 * game's line last, with `names`.
 *
 * With S1_FEED_LIVE (PAD-2669, the "Also during the game" tick, off by default) a game's start and end, its custom modes
 * and its scores go out too, as Spike 2's live events. Such a line is made by the sending thread when no report waits and
 * is tried once: it never takes a report's place in the queue. The port then stays open from the game's start to its end,
 * and is read too: with one more wire the relay sends the players' names and handicaps back (PAD-2736, s1_names.h).
 *
 * Included by padvm_s1.c after now_ms and SAY. s1_data.h gives S1_FEED_GAME and S1_FEED_PORT, JSON-safe strings. */

extern unsigned char g_feed_players(void) __asm__("_Z28sys_player_get_total_playersv");
#if S1_SCORE32           /* players count from 1 in both */
extern unsigned long g_feed_score(unsigned char player) __asm__("_Z26sys_score_get_player_scoreh");
#else
extern unsigned long long g_feed_score(unsigned char player) __asm__("_Z26sys_score_get_player_scoreh");
#endif
extern long g_feed_time(long *t) __asm__("time");
extern int *g_feed_errno(void) __asm__("__errno_location");
struct feed_termios { unsigned iflag, oflag, cflag, lflag; unsigned char line, cc[32]; unsigned ispeed, ospeed; };
extern int g_feed_tcsetattr(int fd, int when, const struct feed_termios *t) __asm__("tcsetattr");
extern int g_feed_ioctl(int fd, unsigned long req, ...) __asm__("ioctl");

#ifndef NOW                              /* padvm_s1.c's: SAY, and on the card before it returns (s1_rec.h) */
#define NOW(...) SAY(__VA_ARGS__)
#endif
#ifndef S1_FEED_TTY
#define S1_FEED_TTY "/dev/ttyUSB0"
#endif
#if S1_FEED_INITIALS
#define FEED_QUEUE 12                    /* a four-player game is five lines */
#else
#define FEED_QUEUE 8
#endif
#define FEED_LINE 640
#define FEED_TRIES 3
#define FEED_RETRY_MS 5000
#define FEED_STALL_MS 10000              /* the port takes nothing for this long: given up */
#define FEED_LINGER_MS 1000              /* a whole line is 55 ms at 115200 */
#ifndef S1_NAMES
#define S1_NAMES 0
#endif
#if S1_NAMES                             /* PAD-2736: read too */
#define FEED_O_FLAGS (02 | 0400 | 04000) /* O_RDWR | O_NOCTTY | O_NONBLOCK */
#else
#define FEED_O_FLAGS (01 | 0400 | 04000) /* O_WRONLY | O_NOCTTY | O_NONBLOCK */
#endif
#define FEED_B115200 0010002u
#define FEED_CFLAG (FEED_B115200 | 0060u | 0200u | 04000u)      /* 8N1, CREAD, CLOCAL: no flow control */
#define FEED_TCFLSH 0x540Bu
#define FEED_EINTR 4
#define FEED_EAGAIN 11

static struct { char s[FEED_LINE]; unsigned n, number; } feed_q[FEED_QUEUE];
static volatile unsigned feed_w, feed_r;         /* the game's thread adds at w, the display thread takes at r */
static unsigned feed_games;
static int feed_fd = -1, feed_tries;
static unsigned feed_sent;
static int64_t feed_next, feed_stall, feed_shut;

#if S1_FEED_LIVE
#ifndef FEED_SCORE_MS
#define FEED_SCORE_MS 2000               /* the scores, when they changed */
#endif
#define FEED_L_AGAIN_MS 30000            /* a line that did not go: no other for this long */
extern unsigned char g_feed_up(void) __asm__("_Z24sys_player_get_player_upv");
static volatile unsigned feed_l_games, feed_l_number;    /* the game's thread: games started, the number of this one */
static volatile int feed_l_on;                           /* a game is on */
static const char *volatile feed_l_mode;                 /* the custom mode that runs, 0 none */
static char feed_l[FEED_LINE];                           /* the line being sent, feed_l_n long, 0 none */
static unsigned feed_l_n;
static int64_t feed_l_wait;
#define FEED_ENDS 8                                      /* PAD-2750: the custom modes' runs that ended, not told yet */
static struct { const char *mode; unsigned player, won; unsigned long long points; } feed_e[FEED_ENDS];
static volatile unsigned feed_e_w, feed_e_r;             /* the modes' thread adds at w, the sending thread takes at r */

#if S1_NAMES
#include "s1_names.h"
#endif

/* a run of a custom mode ended (padrules.h pr_stop): whose it was, 1 to 4. Not after the game's end was said. */
static void feed_live_ended(const char *mode, unsigned player, int won, unsigned long long points)
{
    unsigned at = feed_e_w % FEED_ENDS;
    if (!feed_l_on || feed_e_w - feed_e_r >= FEED_ENDS) return;
    feed_e[at].mode = mode;
    feed_e[at].player = player;
    feed_e[at].won = won != 0;
    feed_e[at].points = points;
    __asm__ volatile("" ::: "memory");                   /* one core, as in feed_game_end */
    feed_e_w++;
}

/* the game's thread, after the game's own start: the players are counted by then */
static void feed_live_start(void) { feed_l_mode = 0; feed_l_number = feed_games + 1; feed_l_on = 1; feed_l_games++; }
/* ... and as its end-of-game step starts, before the report */
static void feed_live_end(void) { feed_l_on = 0; feed_l_mode = 0; }

/* up: whose event it is, 1 to 4 */
static unsigned feed_live_line_of(const char *event, const char *mode, unsigned up, const unsigned long long *score, unsigned n)
{
    unsigned i, m;
    m = (unsigned)g_snprintf(feed_l, FEED_LINE, "\n{\"source\":\"PAD score feed\",\"event\":\"%s\",\"game\":\"%s\",\"port\":\"%s\","
                             "\"game_number\":%u,\"players\":%u,\"player\":%u,\"scores\":[", event, S1_FEED_GAME, S1_FEED_PORT,
                             feed_l_number, n, up >= 1 && up <= n ? up : 1);
    for (i = 0; i < n; i++) m += (unsigned)g_snprintf(feed_l + m, FEED_LINE - m, "%s%llu", i ? "," : "", score[i]);
    m += (unsigned)g_snprintf(feed_l + m, FEED_LINE - m, "]");
    if (mode) {
        char name[132];                                  /* 63 bytes of it, as every other maker's feed sends */
        unsigned at = 0, k = 0;
        while (k < 63 && mode[k]) k++;
        while (mode[k] && k && ((unsigned char)mode[k] & 0xC0) == 0x80) k--;     /* not half a letter */
        for (i = 0; i < k; i++) {
            unsigned char c = (unsigned char)mode[i];
            if (c < 0x20) continue;
            if (c == '"' || c == '\\') name[at++] = '\\';
            name[at++] = (char)c;
        }
        name[at] = 0;
        m += (unsigned)g_snprintf(feed_l + m, FEED_LINE - m, ",\"mode\":\"%s\",\"kind\":\"mode\"", name);
    }
#if S1_NAMES
    m += (unsigned)hear_says(feed_l + m, FEED_LINE - m, 0);
#endif
    return m + (unsigned)g_snprintf(feed_l + m, FEED_LINE - m, "}\n");
}

static unsigned feed_live_line(const char *event, const char *mode, const unsigned long long *score, unsigned n)
{
    return feed_live_line_of(event, mode, g_feed_up(), score, n);
}

/* the sending thread: the next thing to tell into feed_l, or nothing */
static void feed_live_make(int64_t now)
{
    static unsigned games;
    static int on;
    static const char *told;
    static unsigned long long sent[4];
    static int64_t next;
    unsigned long long score[4] = {0, 0, 0, 0};
    const char *mode = feed_l_mode;
    unsigned n = g_feed_players(), i, moved = 0;
    if (now < feed_l_wait || n < 1 || n > 4) return;
    if (!on && games == feed_l_games) return;            /* nothing is played: nothing is read either */
    for (i = 0; i < n; i++) moved |= (score[i] = (unsigned long long)g_feed_score((unsigned char)(i + 1))) != sent[i];
    if (games != feed_l_games) {
        games = feed_l_games;
        on = 1;
        told = 0;
        feed_e_r = feed_e_w;                             /* a run of the game before, never told */
        feed_l_n = feed_live_line("game_start", 0, score, n);
    } else if (feed_e_r != feed_e_w) {                   /* before the run's mode_end, and the game's */
        unsigned at = feed_e_r % FEED_ENDS;
        feed_l_n = feed_live_line_of("mode_result", feed_e[at].mode, feed_e[at].player, score, n);
        if (feed_l_n >= 2 && feed_l_n < FEED_LINE)       /* ahead of its closing brace */
            feed_l_n = feed_l_n - 2 + (unsigned)g_snprintf(feed_l + feed_l_n - 2, FEED_LINE - feed_l_n + 2,
                           ",\"won\":%s,\"points\":%llu}\n", feed_e[at].won ? "true" : "false", feed_e[at].points);
        feed_e_r++;
    } else if (!feed_l_on) {
        on = 0;
        feed_l_n = feed_live_line("game_end", 0, score, n);
    } else if (told && told != mode) {
        feed_l_n = feed_live_line("mode_end", told, score, n);
        told = 0;
    } else if (mode && !told) {
        told = mode;
        feed_l_n = feed_live_line("mode_start", mode, score, n);
    } else if (moved && now >= next) feed_l_n = feed_live_line("score", 0, score, n);
#if S1_NAMES
    else if (hear_tell) feed_l_n = feed_live_line("score", 0, score, n);     /* the answer to it has the names */
#endif
    else return;
    memcpy(sent, score, sizeof sent);
    next = now + FEED_SCORE_MS;
}
#endif

#if S1_FEED_INITIALS
static struct { unsigned n; long when; unsigned long long score[5]; char ini[5][4]; } feed_g;      /* players from 1 */

/* the game's thread, as its end-of-game step starts: the scores kept, 0 when there is nothing to keep */
static int feed_keep(void)
{
    unsigned i;
    memset(&feed_g, 0, sizeof feed_g);
    feed_g.n = g_feed_players();
    feed_g.when = g_feed_time(0);
    if (feed_g.n < 1 || feed_g.n > 4) { SAY("%s: score feed: no report, the game says %u players", S1_SLUG, feed_g.n); return 0; }
    for (i = 1; i <= feed_g.n; i++) feed_g.score[i] = (unsigned long long)g_feed_score((unsigned char)i);
    feed_games++;
    return 1;
}
#define FEED_SCORE(i) feed_g.score[i]
/* the kept game's line for one player, or for the whole game (0) */
static void feed_line(unsigned player)
{
    unsigned n = feed_g.n, i, at;
    long when = feed_g.when;
#else
#define FEED_SCORE(i) (unsigned long long)g_feed_score((unsigned char)i)
/* the game's thread, as its end-of-game step starts */
static void feed_game_end(void)
{
    unsigned n = g_feed_players(), i, at;
    long when = g_feed_time(0);
#endif
    char *s;
    int m;
#if !S1_FEED_INITIALS
    if (n < 1 || n > 4) { SAY("%s: score feed: no report, the game says %u players", S1_SLUG, n); return; }
    feed_games++;
#endif
    if (feed_w - feed_r >= FEED_QUEUE) { SAY("%s: score feed: game %u dropped, too many are waiting", S1_SLUG, feed_games); return; }
    at = feed_w % FEED_QUEUE;
    s = feed_q[at].s;
    /* the newline in front ends whatever half line or noise the relay has */
    m = g_snprintf(s, FEED_LINE, "\n{\"source\":\"PAD score feed\",\"game\":\"%s\",\"port\":\"%s\",\"game_number\":%u,"
                   "\"game_type\":null,\"challenge\":null,", S1_FEED_GAME, S1_FEED_PORT, feed_games);
    if (when > 1500000000L) m += g_snprintf(s + m, FEED_LINE - (unsigned)m, "\"time\":%ld,", when);
    else m += g_snprintf(s + m, FEED_LINE - (unsigned)m, "\"time\":null,");      /* the clock was never set */
    m += g_snprintf(s + m, FEED_LINE - (unsigned)m, "\"players\":%u,\"scores\":[", n);
    for (i = 1; i <= n; i++)
        m += g_snprintf(s + m, FEED_LINE - (unsigned)m, "%s%llu", i > 1 ? "," : "", FEED_SCORE(i));
    m += g_snprintf(s + m, FEED_LINE - (unsigned)m, "],\"insider\":[");
    for (i = 1; i <= n; i++) m += g_snprintf(s + m, FEED_LINE - (unsigned)m, "%snull", i > 1 ? "," : "");
#if S1_FEED_INITIALS
    if (player) m += g_snprintf(s + m, FEED_LINE - (unsigned)m, "],\"event\":\"player_score\",\"player\":%u,\"score\":%llu,"
                                "\"initials\":\"%s\"}\n", player, FEED_SCORE(player), feed_g.ini[player]);
    else {
        int any = 0;
        for (i = 1; i <= n; i++) any |= feed_g.ini[i][0];
        for (i = 1; any && i <= n; i++)
            m += g_snprintf(s + m, FEED_LINE - (unsigned)m, "%s\"%s\"", i > 1 ? "," : "],\"names\":[", feed_g.ini[i]);
        m += g_snprintf(s + m, FEED_LINE - (unsigned)m, "]");
#if S1_NAMES
        m += hear_says(s + m, FEED_LINE - (unsigned)m, 1);
#endif
        m += g_snprintf(s + m, FEED_LINE - (unsigned)m, "}\n");
    }
#else
    m += g_snprintf(s + m, FEED_LINE - (unsigned)m, "]");
#if S1_NAMES
    m += hear_says(s + m, FEED_LINE - (unsigned)m, 1);
#endif
    m += g_snprintf(s + m, FEED_LINE - (unsigned)m, "}\n");
#endif
    feed_q[at].n = (unsigned)m;
    feed_q[at].number = feed_games;
    __asm__ volatile("" ::: "memory");           /* one core: the line is whole before the count says so */
    feed_w++;
}

static void feed_done(void)
{
    feed_r++;
    feed_sent = 0;
    feed_tries = 0;
}

/* a try that failed: the port shut, the whole line again later, or no more */
static void feed_failed(int64_t now, const char *what, int err)
{
    unsigned number = feed_q[feed_r % FEED_QUEUE].number;
    if (feed_fd >= 0) { g_feed_ioctl(feed_fd, FEED_TCFLSH, 1 /* TCOFLUSH */); g_close(feed_fd); }
    feed_fd = -1;
    feed_sent = 0;
#if S1_FEED_LIVE
    if (feed_l_n) {                              /* old news by the next try: a report still gets all of its own */
        feed_l_n = 0;
        feed_l_wait = now + FEED_L_AGAIN_MS;
        feed_tries = 0;
        SAY("%s: score feed: the game is not followed live for now, %s (error %d)", S1_SLUG, what, err);
        return;
    }
#endif
    feed_next = now + FEED_RETRY_MS;
    if (++feed_tries < FEED_TRIES) return;
    SAY("%s: score feed: game %u not sent, %s (error %d)", S1_SLUG, number, what, err);
    feed_done();
}

/* the display thread, every frame */
static void feed_tick(void)
{
    static int said;
    int64_t now;
    const char *from;
    unsigned len;
    int r;
    if (!said) { said = 1; SAY("%s: score feed ready, to a USB serial adapter", S1_SLUG); }
#if S1_FEED_LIVE
    now = now_ms();
#if S1_NAMES
    if (feed_fd >= 0) hear_take(feed_fd);
    hear_step(now);
#endif
    if (!feed_l_n && feed_r == feed_w) feed_live_make(now);
    if (feed_fd < 0 && feed_r == feed_w && !feed_l_n) return;
    if (feed_r == feed_w && !feed_l_n) {
        if (now >= feed_shut && !feed_l_on) {
#else
    if (feed_fd < 0 && feed_r == feed_w) return;
    now = now_ms();
    if (feed_r == feed_w) {                      /* all sent: shut once the last bytes have gone */
        if (now >= feed_shut) {
#endif
            NOW("%s: score feed: shutting the port", S1_SLUG);
            g_close(feed_fd);
            feed_fd = -1;
            NOW("%s: score feed: the port is shut", S1_SLUG);
        }
        return;
    }
    if (feed_fd < 0) {
        struct feed_termios t;
        if (now < feed_next) return;
        NOW("%s: score feed: opening the port (try %d)", S1_SLUG, feed_tries + 1);
        feed_fd = g_open(S1_FEED_TTY, FEED_O_FLAGS);
        if (feed_fd < 0) { feed_failed(now, "no USB serial adapter", *g_feed_errno()); return; }
        NOW("%s: score feed: the port is open, setting it", S1_SLUG);
        memset(&t, 0, sizeof t);
        t.cflag = FEED_CFLAG;
        t.ispeed = t.ospeed = FEED_B115200;
        if (g_feed_tcsetattr(feed_fd, 0 /* TCSANOW */, &t) < 0) {
            feed_failed(now, "the adapter took no settings", *g_feed_errno());
            return;
        }
        NOW("%s: score feed: the port is set, sending", S1_SLUG);
    }
    from = feed_q[feed_r % FEED_QUEUE].s;
    len = feed_q[feed_r % FEED_QUEUE].n;
#if S1_FEED_LIVE
    if (feed_l_n) { from = feed_l; len = feed_l_n; }
#endif
    r = g_write(feed_fd, from + feed_sent, len - feed_sent);
    if (r > 0) {
        feed_sent += (unsigned)r;
        feed_stall = 0;
        if (feed_sent < len) return;
#if S1_FEED_LIVE
        if (feed_l_n) { feed_l_n = 0; feed_sent = 0; feed_tries = 0; feed_shut = now + FEED_LINGER_MS; return; }
#endif
        SAY("%s: score feed: game %u sent", S1_SLUG, feed_q[feed_r % FEED_QUEUE].number);
        feed_done();
        feed_shut = now + FEED_LINGER_MS;
        return;
    }
    r = r < 0 ? *g_feed_errno() : FEED_EAGAIN;
    if (r != FEED_EAGAIN && r != FEED_EINTR) { feed_stall = 0; feed_failed(now, "the adapter stopped answering", r); return; }
    if (!feed_stall) feed_stall = now + FEED_STALL_MS;
    if (now < feed_stall) return;
    feed_stall = 0;
    feed_tries = FEED_TRIES;                     /* a port that is there and full: trying again is no better */
    feed_failed(now, "the adapter takes nothing", r);
}
