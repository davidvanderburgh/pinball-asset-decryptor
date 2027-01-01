/* duel_far.h - PAD-2717: duel.h's packets to a machine on another network, through a relay on the internet.
 *
 * Two machines with the same code meet in one room of a relay (pinball_decryptor/duel_relay.py, tools/duel_worker). The
 * relay hands each packet to the others in the room and knows nothing of the duel: pairing, scores and the winner are
 * duel.h's, as on a home network. A packet that came this way has an all-zero sender (DU_IS_FAR).
 *
 * THE LINE is one TCP connection carrying a WebSocket over plain HTTP: GET /v1/duel/<CODE>?m=<machine id>, then one
 * binary message of DU_LEN bytes a packet. The reader takes only whole frames under 126 bytes, a byte at a time, and
 * hangs up on anything else.
 * NEVER HOLDS THE GAME: every socket is non-blocking, no threads; the name lookup is one DNS question over UDP, asked and
 * answered here. A packet that does not fit the socket now is dropped, never kept: the next one has the newer score.
 * A LINE THAT DIED IN SILENCE is found by a ping: 2 s without a word in a game, then 4 s for the answer. Outside one it is a
 * ping each 50 s, since an idle machine must cost the relay next to nothing (pings are free there, messages are not).
 * TRIED AGAIN after 1, 2, 4 s in a game, and up to a minute apart outside one. A refusal (a full room) waits 30 s.
 *
 * The host defines DF_ERRNO() and DF_RESOLV(buf, cap) (the text of /etc/resolv.conf into buf, its length), and has duel.h
 * before this, and socket, connect, send and close. No libc of its own. */
#ifndef PAD_DUEL_FAR_H
#define PAD_DUEL_FAR_H

#define DF_HOST      64
#define DF_CODE      8
#define DF_NS        4
#define DF_DNS_MS    1500ul                     /* one name server's time to answer */
#define DF_JOIN_MS   4000ul                     /* to connect, and again for the relay's answer */
#define DF_QUIET_MS  2000ul                     /* in a game: this long without a word, and it is pinged */
#define DF_PONG_MS   4000ul
#define DF_IDLE_MS   50000ul
#define DF_IDLE_PONG 10000ul
#define DF_REFUSED   30000ul
#define DF_ANSWER    4096                       /* the longest HTTP answer read */
#define DF_READS     8

enum { DF_OFF, DF_WAIT, DF_ASK, DF_JOIN, DF_HELLO, DF_UP };

struct du_far {
    char host[DF_HOST], code[DF_CODE + 1];
    unsigned port;
    uint64_t me, dice;
    int state, fd;
    unsigned char ns[DF_NS][4], ip[4];
    unsigned n_ns, ns_at, dns_id;
    int known;                                  /* ip is the relay's: 2 it was written as numbers */
    unsigned tries;
    unsigned long at, wait, heard, pinged;      /* this state began; the next try; the last word; a ping not answered yet */
    unsigned char out[384];                     /* the request, or the rest of a frame the socket took half of */
    unsigned out_n, out_at;
    unsigned char in[128];                      /* a frame: its two first bytes and what it carries */
    unsigned in_n, answer, ends;                /* of the HTTP answer: bytes read, and how much of its empty line */
    unsigned ups, lost;                         /* for the log and the tests */
    const char *said;
};

static unsigned df_roll(struct du_far *f)
{
    f->dice ^= f->dice << 13;
    f->dice ^= f->dice >> 7;
    f->dice ^= f->dice << 17;
    return (unsigned)(f->dice >> 16);
}

/* "1.2.3.4" and nothing after it but `end` or the end of the text: 1, and the four numbers */
static int df_numbers(const char *s, unsigned char ip[4])
{
    unsigned k, v;
    for (k = 0; k < 4; k++) {
        if (*s < '0' || *s > '9') return 0;
        for (v = 0; *s >= '0' && *s <= '9'; s++) if ((v = v * 10 + (unsigned)(*s - '0')) > 255) return 0;
        ip[k] = (unsigned char)v;
        if (k < 3 && *s++ != '.') return 0;
    }
    return !*s || *s == ' ' || *s == '\t' || *s == '\r' || *s == '\n';
}

static int df_letter(char c) { return (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'); }

/* 1 there is a relay and a code to use. `seed`: 8 random bytes nobody is told */
static int df_init(struct du_far *f, uint64_t me, uint64_t seed, const char *code, const char *host, unsigned port)
{
    unsigned i;
    du_zero(f, sizeof *f);
    f->fd = -1;
    f->me = me;
    f->dice = seed ? seed : 0x9e3779b97f4a7c15ull;
    f->port = port;
    for (i = 0; code[i]; i++) {
        if (i >= DF_CODE || !((code[i] >= 'A' && code[i] <= 'Z') || (code[i] >= '0' && code[i] <= '9'))) return 0;
        f->code[i] = code[i];
    }
    if (i != DF_CODE || !port || port > 65535) return 0;
    for (i = 0; host[i]; i++) {
        if (i + 1 >= DF_HOST || !(df_letter(host[i]) || host[i] == '.' || host[i] == '-')) return 0;
        f->host[i] = host[i];
    }
    if (!i) return 0;
    if (df_numbers(f->host, f->ip)) f->known = 2;
    f->state = DF_WAIT;
    return 1;
}

static void df_hang(struct du_far *f)
{
    if (f->fd >= 0) close(f->fd);
    f->fd = -1;
    f->out_n = f->out_at = f->in_n = f->answer = f->ends = 0;
    f->pinged = 0;
}

static void df_go(struct du_far *f, int state, unsigned long now) { f->state = state; f->at = now; }

/* this try, or the line, is over. `least`: not again before this */
static void df_lost(struct du_far *f, const char *why, unsigned long least, unsigned long now)
{
    unsigned k = f->tries < 6 ? f->tries : 6;
    if (f->state == DF_UP) {
        f->lost++;
        DU_SAY("duel: the line to the relay is gone (%s) - tried again", why);
    } else if (f->said != why) {
        DU_SAY("duel: the relay %s is not reached (%s) - tried again", f->host, why);
    }
    f->said = why;
    /* what this line still has to send is old: thrown away, or the system sends it when the line is back, beside the new one */
    if (f->fd >= 0) { int drop[2] = { 1, 0 }; setsockopt(f->fd, 1 /* SOL_SOCKET */, 13 /* SO_LINGER */, drop, sizeof drop); }
    df_hang(f);
    if (f->tries < 100) f->tries++;
    if (f->known == 1 && f->tries > 1) f->known = 0;            /* it may have moved */
    f->wait = 1000ul << k;
    if (f->wait > 60000ul) f->wait = 60000ul;
    if (f->wait < least) f->wait = least;
    df_go(f, DF_WAIT, now);
}

static void df_stop(struct du_far *f)
{
    df_hang(f);
    if (f->state != DF_OFF) f->state = DF_WAIT;
    f->tries = 0;
    f->wait = 0;
    f->said = 0;
}

/* ---- the relay's address ---- */

static void df_servers(struct du_far *f)
{
    static char text[1024];
    static const char word[] = "nameserver";
    long n = DF_RESOLV(text, sizeof text - 1), i, k;
    f->n_ns = f->ns_at = 0;
    text[n > 0 ? n : 0] = 0;
    for (i = 0; i < n && f->n_ns + 1 < DF_NS; i++) {
        if (i && text[i - 1] != '\n') continue;
        for (k = 0; word[k] && text[i + k] == word[k]; k++) { }
        if (word[k] || (text[i + k] != ' ' && text[i + k] != '\t')) continue;
        for (k += i; text[k] == ' ' || text[k] == '\t'; k++) { }
        if (df_numbers(text + k, f->ns[f->n_ns])) f->n_ns++;
    }
    for (k = 0; k < 4; k++) f->ns[f->n_ns][k] = 1;              /* 1.1.1.1 when the network's own do not answer */
    f->n_ns++;
}

/* the question for the next name server: 0 there is none left */
static int df_ask(struct du_far *f, unsigned long now)
{
    unsigned char q[DF_HOST + 24], sa[16];
    unsigned n = 12, i, from;
    while (f->ns_at < f->n_ns) {
        const unsigned char *s = f->ns[f->ns_at++];
        df_hang(f);
        f->fd = socket(2, 2 | 0x800 | 0x80000, 0);
        if (f->fd < 0) return 0;
        du_addr(sa, s[0], s[1], s[2], s[3], 53);
        if (connect(f->fd, sa, 16) != 0) continue;
        du_zero(q, sizeof q);
        f->dns_id = df_roll(f) & 0xffffu;
        q[0] = (unsigned char)(f->dns_id >> 8);
        q[1] = (unsigned char)f->dns_id;
        q[2] = 1;                                               /* please look it up */
        q[5] = 1;                                               /* one question */
        for (i = 0, from = n++; ; i++) {
            if (f->host[i] && f->host[i] != '.') { q[n++] = (unsigned char)f->host[i]; continue; }
            q[from] = (unsigned char)(n - from - 1);
            if (q[from] > 63 || (!q[from] && f->host[i])) return 0;
            from = n;
            if (!f->host[i]) break;
            n++;
        }
        if (q[n - 1]) n++;                                      /* the empty label at the end */
        q[n + 1] = 1;                                           /* A */
        q[n + 3] = 1;                                           /* IN */
        n += 4;
        if (send(f->fd, q, n, 0x4040) != (long)n) { n = 12; continue; }
        df_go(f, DF_ASK, now);
        return 1;
    }
    return 0;
}

static unsigned df_name_end(const unsigned char *b, unsigned n, unsigned i)     /* past a name in an answer; n: none */
{
    while (i < n) {
        if (!b[i]) return i + 1;
        if (b[i] >= 192) return i + 2 <= n ? i + 2 : n;
        i += b[i] + 1u;
    }
    return n;
}

/* 1 the relay's address is in this answer, 0 not mine, -1 there is none */
static int df_answer(struct du_far *f, const unsigned char *b, unsigned n)
{
    unsigned i = 12, k, left, len;
    if (n < 12 || (unsigned)(b[0] << 8 | b[1]) != f->dns_id || !(b[2] & 128)) return 0;
    if (b[3] & 15) return -1;
    for (k = (unsigned)(b[4] << 8 | b[5]); k && i < n; k--) i = df_name_end(b, n, i) + 4;
    for (left = (unsigned)(b[6] << 8 | b[7]); left; left--) {
        if (i >= n) return -1;
        i = df_name_end(b, n, i);
        if (i + 10 > n) return -1;
        len = (unsigned)(b[i + 8] << 8 | b[i + 9]);
        if (i + 10 + len > n) return -1;
        if (!b[i] && b[i + 1] == 1 && !b[i + 2] && b[i + 3] == 1 && len == 4) {
            du_copy(f->ip, b + i + 10, 4);
            return 1;
        }
        i += 10 + len;
    }
    return -1;
}

/* ---- the line ---- */

static void df_join(struct du_far *f, unsigned long now)
{
    int one = 1, room = 4096;
    df_hang(f);
    f->fd = socket(2, 1 | 0x800 | 0x80000 /* SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC */, 0);
    if (f->fd < 0) { df_lost(f, "no socket", 0, now); return; }
    setsockopt(f->fd, 6 /* IPPROTO_TCP */, 1 /* TCP_NODELAY */, &one, sizeof one);
    setsockopt(f->fd, 1 /* SOL_SOCKET */, 7 /* SO_SNDBUF */, &room, sizeof room);      /* old scores do not pile up in it */
    df_go(f, DF_JOIN, now);
}

static void df_word(struct du_far *f, const char *s) { while (*s && f->out_n < sizeof f->out) f->out[f->out_n++] = (unsigned char)*s++; }

static void df_request(struct du_far *f)
{
    static const char hex[] = "0123456789abcdef";
    static const char b64[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    char t[28];
    unsigned i, k;
    f->out_n = f->out_at = 0;
    df_word(f, "GET /v1/duel/");
    df_word(f, f->code);
    df_word(f, "?m=");
    for (i = 0; i < 16; i++) t[i] = hex[f->me >> (60 - 4 * i) & 15u];
    t[16] = 0;
    df_word(f, t);
    df_word(f, " HTTP/1.1\r\nHost: ");
    df_word(f, f->host);
    if (f->port != 80) {
        for (i = 0, k = 10000; k; k /= 10) if (f->port >= k) t[i++] = (char)('0' + f->port / k % 10);
        t[i] = 0;
        df_word(f, ":");
        df_word(f, t);
    }
    df_word(f, "\r\nUser-Agent: PAD-Duel/1\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
               "Sec-WebSocket-Key: ");
    for (i = 0; i < 21; i++) t[i] = b64[df_roll(f) & 63u];      /* 16 bytes: 21 letters, one of 2 bits, == */
    t[21] = b64[(df_roll(f) & 3u) << 4];
    t[22] = t[23] = '=';
    t[24] = 0;
    df_word(f, t);
    df_word(f, "\r\n\r\n");
}

/* what is waiting goes out as far as the socket takes it: -1 the line is broken */
static int df_flush(struct du_far *f)
{
    while (f->out_at < f->out_n) {
        long n = send(f->fd, f->out + f->out_at, f->out_n - f->out_at, 0x4040);
        if (n > 0) { f->out_at += (unsigned)n; continue; }
        return n < 0 && (DF_ERRNO() == 11 /* EAGAIN */ || DF_ERRNO() == 4 /* EINTR */) ? 0 : -1;
    }
    f->out_n = f->out_at = 0;
    return 0;
}

/* one frame, masked as a client's must be. Dropped while the last one is not out yet */
static void df_frame(struct du_far *f, unsigned op, const unsigned char *b, unsigned n)
{
    unsigned m = df_roll(f), i;
    if (f->state != DF_UP || f->out_n || n > 125) return;
    f->out[0] = (unsigned char)(128u | op);
    f->out[1] = (unsigned char)(128u | n);
    for (i = 0; i < 4; i++) f->out[2 + i] = (unsigned char)(m >> 8 * i);
    for (i = 0; i < n; i++) f->out[6 + i] = (unsigned char)(b[i] ^ f->out[2 + (i & 3u)]);
    f->out_n = 6 + n;
    df_flush(f);                                                /* a broken line is found by the next read */
}

static void df_send(struct du_far *f, const unsigned char *b) { df_frame(f, 2, b, DU_LEN); }

/* one byte of the relay's: 0, or why the line ends */
static const char *df_byte(struct du_far *f, struct duel_net *d, unsigned char c, unsigned long now)
{
    static const unsigned char none[16];
    unsigned op, n;
    if (f->state == DF_HELLO) {
        if (f->answer < 12) f->in[f->answer] = c;
        if (++f->answer > DF_ANSWER) return "its answer is not a duel relay's";
        f->ends = c == (f->ends & 1u ? '\n' : '\r') ? f->ends + 1 : c == '\r';
        if (f->ends < 4) return 0;
        if (f->answer < 16 || f->in[0] != 'H' || f->in[5] != '1') return "its answer is not a duel relay's";
        if (f->in[9] != '1' || f->in[10] != '0' || f->in[11] != '1')
            return f->in[9] == '4' && f->in[10] == '0' && f->in[11] == '4' ? "there is no duel relay at that address"
                   : f->in[9] == '4' || f->in[9] == '5' ? "it is full or closed for now" : "its answer is not a duel relay's";
        f->in_n = 0;
        f->tries = 0;
        f->said = 0;
        f->ups++;
        df_go(f, DF_UP, now);
        DU_SAY("duel: on the relay %s", f->host);
        return 0;
    }
    f->in[f->in_n++] = c;
    if (f->in_n == 1) return c & 0x70 || !(c & 128) ? "it sent what a relay does not" : 0;
    n = f->in[1];
    if (n > 125) return "it sent what a relay does not";        /* too long, or masked */
    if (f->in_n < 2 + n) return 0;
    op = f->in[0] & 15u;
    f->in_n = 0;
    if (op == 8) return "the relay closed it";
    if (op == 9) df_frame(f, 10, f->in + 2, n);
    if (op == 2 && n == DU_LEN) du_heard(d, f->in + 2, (long)n, none, now);
    return 0;
}

static void df_read(struct du_far *f, struct duel_net *d, unsigned long now)
{
    unsigned char b[512];
    const char *why;
    unsigned k;
    long n, i;
    for (k = 0; k < DF_READS; k++) {
        n = recvfrom(f->fd, b, sizeof b, 0x40, 0, 0);
        if (n < 0 && (DF_ERRNO() == 11 || DF_ERRNO() == 4)) return;
        if (n <= 0) { df_lost(f, "it hung up", 0, now); return; }
        f->heard = now;
        f->pinged = 0;
        for (i = 0; i < n; i++)
            if ((why = df_byte(f, d, b[i], now))) {
                df_lost(f, why, f->state == DF_HELLO ? DF_REFUSED : 0, now);
                return;
            }
    }
}

/* `busy`: a game of mine is open to a rival or in a duel, so a lost line matters now */
static void df_tick(struct du_far *f, struct duel_net *d, unsigned long now, int busy)
{
    unsigned char b[512], sa[16];
    unsigned long wait;
    long n;
    int e;
    switch (f->state) {
    case DF_WAIT:
        wait = busy && f->wait > 4000 && f->wait != DF_REFUSED ? 4000 : f->wait;
        if (wait && now - f->at < wait) return;
        if (f->known) { df_join(f, now); return; }
        df_servers(f);
        if (!df_ask(f, now)) df_lost(f, "this machine has no way to the internet", 0, now);
        return;
    case DF_ASK:
        n = recvfrom(f->fd, b, sizeof b, 0x40, 0, 0);
        e = n > 0 ? df_answer(f, b, (unsigned)n) : 0;
        if (e > 0) { f->known = 1; df_join(f, now); return; }
        if (!e && now - f->at < DF_DNS_MS) return;
        if (!df_ask(f, now)) df_lost(f, "its name is not found", 0, now);
        return;
    case DF_JOIN:
        du_addr(sa, f->ip[0], f->ip[1], f->ip[2], f->ip[3], f->port);
        if (connect(f->fd, sa, 16) != 0) {
            e = DF_ERRNO();
            if (e == 115 /* EINPROGRESS */ || e == 114 /* EALREADY */ || e == 4) {
                if (now - f->at >= DF_JOIN_MS) df_lost(f, "it does not answer", 0, now);
                return;
            }
            if (e != 106 /* EISCONN */) { df_lost(f, e == 111 ? "nothing listens there" : "no way to it", 0, now); return; }
        }
        df_request(f);
        df_go(f, DF_HELLO, now);
        /* fall through */
    case DF_HELLO:
    case DF_UP:
        if (df_flush(f) < 0) { df_lost(f, "it hung up", 0, now); return; }
        df_read(f, d, now);
        if (f->state == DF_HELLO && now - f->at >= DF_JOIN_MS) df_lost(f, "it does not answer", 0, now);
        if (f->state != DF_UP) return;
        if (f->pinged) {
            if (now - f->pinged >= (busy ? DF_PONG_MS : DF_IDLE_PONG)) df_lost(f, "no answer", 0, now);
        } else if (now - f->heard >= (busy ? DF_QUIET_MS : DF_IDLE_MS)) {
            df_frame(f, 9, 0, 0);                               /* not sent when the last frame is stuck: no answer then either */
            f->pinged = now | 1;
        }
        return;
    }
}
#endif
