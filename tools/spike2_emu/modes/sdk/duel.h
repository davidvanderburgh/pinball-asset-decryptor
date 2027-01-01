/* duel.h - PAD-2600: two machines of one title race the same game, live, over the home network, or over the internet
 * through a relay (PAD-2717: duel_far.h has the line, and everything here is the same either way).
 *
 * No server and no computer: each machine calls out once a second, and two whose games are both on ball 1 pair up.
 * From then on each tells the other its score twice a second, and both work out the winner from the same two numbers.
 *
 * THE WIRE is one UDP packet of DU_LEN bytes, every number little-endian and written byte by byte:
 *   0 "PADDUEL"  7 version  8 machine id u64  16 game u32  20 title family [24]  44 name [24]  68 state  69 ball
 *   70 flags (DU_HOLD: I hold my rival's final score)  71 0  72 rival's id u64  80 rival's game u32  84 score u64  92 seq u32
 * The id is new at every boot and the game number at every game. A rival's id of 0 is nobody.
 *
 * FOUND by multicast and broadcast, TOLD by unicast to the address and port the rival's packets come from: a sleeping
 * Wi-Fi machine hears about half of the first kind and nearly all of the second (core/machine_announce.py). Everything is
 * said again and again, so a lost packet only makes something later.
 *
 * PAIRING: an open machine that hears a free one (or one already naming it) names the lowest id of them; the duel is on
 * once both name each other. A name not returned in DU_CLAIM_MS is let go for a while.
 * THE END: a machine whose game is over stays DU_FINAL with its last score until each side holds the other's.
 * FAR: a packet through the relay has an all-zero sender, and goes back through `far`. A far rival may be silent for longer,
 * since its line may come back. While a score stands still it is told less often, and nobody is called outside ball 1: the
 * relay counts messages. A machine that is heard both ways is talked to at home.
 * GONE: a rival that is silent for DU_GONE_MS (DU_FAR_GONE_MS), or that names somebody else or nobody, has left. No winner then.
 * NOTHING FROM THE NETWORK IS TRUSTED: a wrong length, magic, version or title is dropped, names keep only the letters
 * the font has, and no field is used as a length or an index.
 * NEVER HOLDS THE GAME: two non-blocking sockets, at most DU_READS packets a tick, no name lookups, no threads.
 *
 * The host defines DU_SAY (a log line), and has
 * socket and close. No libc of its own. */
#ifndef PAD_DUEL_H
#define PAD_DUEL_H

extern int  bind(int, const void *, unsigned) __attribute__((weak));
extern int  setsockopt(int, int, int, const void *, unsigned) __attribute__((weak));
extern long sendto(int, const void *, __SIZE_TYPE__, int, const void *, unsigned) __attribute__((weak));
extern long recvfrom(int, void *, __SIZE_TYPE__, int, void *, unsigned *) __attribute__((weak));

#define DU_LEN       96
#define DU_VERSION   1
#define DU_NAME      24
#define DU_HOLD      1
#ifndef DU_PORT
#define DU_PORT      28526
#endif
#define DU_SEEN      8                          /* machines of the title remembered at once */
#define DU_READS     16
#define DU_CALL_MS   1000ul
#define DU_TELL_MS   500ul
#define DU_JOIN_MS   10000ul
#define DU_CLAIM_MS  2000ul
#define DU_SHUN_MS   3000ul
#define DU_GONE_MS   10000ul
#define DU_FRESH_MS  3500ul                     /* heard this lately: still there to be paired with */
#define DU_BYES      6
#define DU_FAR_GONE_MS  45000ul
#define DU_FAR_CLAIM_MS 6000ul
#define DU_FAR_TELL_MS  2000ul                  /* to a far rival while nothing changed */
#define DU_QUIET_MS     4000ul                  /* a far rival silent for this long: its score is not news any more */

enum { DU_IDLE, DU_OPEN, DU_ON, DU_FINAL };     /* what a packet says; DU_ON is not said before the rival named us */
enum { DU_EV_NONE, DU_EV_ON, DU_EV_THEIRS, DU_EV_RESULT, DU_EV_LEFT, DU_EV_QUIT };     /* LEFT the rival went, QUIT this one did */

struct du_seen {
    uint64_t id, rival, score;
    unsigned game, rival_game, seq;
    unsigned char state, ball, flags, sa[16];
    char name[DU_NAME];
    unsigned long lan;                          /* last heard at home; 0 never */
    unsigned long at, shun;                     /* last heard; not to be named again before this (0: may be) */
};

struct duel_net {
    uint64_t id;
    char family[DU_NAME], name[DU_NAME];
    int up, hear, talk;                         /* started; the socket the callers reach; the one everything goes out of */
    unsigned seq;
    unsigned long call_ms, tell_ms, join_ms;
    /* my game */
    int state, closing;                         /* closing: ball 1 is over - no new rival */
    unsigned game, ball, next_game;             /* next_game: begun while the last duel was still being settled */
    uint64_t score;
    /* my rival (rival.id 0: nobody) */
    struct du_seen rival;
    unsigned long named_ms;
    int both, told, theirs;                     /* it named me back; it said the duel is on; I hold its final score */
    /* one goodbye, said a few times to the machine I left */
    unsigned char bye_sa[16];
    unsigned byes;
    /* the last thing that happened, for the host: du_event */
    int ev[8];
    unsigned ev_in, ev_out;
    char last_name[DU_NAME];
    uint64_t last_mine, last_theirs;
    struct du_seen seen[DU_SEEN];
    /* PAD-2717: the way to the relay, 0 none (set after du_init); what the room and the far rival were told last */
    void (*far)(const unsigned char *b);
    int far_state;
    unsigned far_ball;
    uint64_t far_score;
};
#define DU_IS_FAR(sa) (!(sa)[0])

static void du_put(unsigned char *p, uint64_t v, unsigned n) { while (n--) { *p++ = (unsigned char)v; v >>= 8; } }
static uint64_t du_get(const unsigned char *p, unsigned n)
{
    uint64_t v = 0;
    while (n--) v = v << 8 | p[n];
    return v;
}

/* a name as the font can draw it: capitals, digits, spaces, dots; never empty spaces at its ends */
static void du_clean(char *out, const char *in, unsigned n)
{
    unsigned i, k = 0;
    for (i = 0; i < n && in[i] && k + 1 < DU_NAME; i++) {
        char c = in[i];
        if (c >= 'a' && c <= 'z') c = (char)(c - 32);
        if (!((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '.')) c = ' ';
        if (c != ' ' || (k && out[k - 1] != ' ')) out[k++] = c;
    }
    while (k && out[k - 1] == ' ') k--;
    while (k < DU_NAME) out[k++] = 0;
}

static int du_same(const char *a, const char *b)
{
    unsigned i;
    for (i = 0; i < DU_NAME; i++) {
        if (a[i] != b[i]) return 0;
        if (!a[i]) return 1;
    }
    return 1;
}

static void du_copy(void *to, const void *from, unsigned n)
{
    unsigned char *t = to;
    const unsigned char *f = from;
    while (n--) *t++ = *f++;
}

static void du_zero(void *to, unsigned n) { unsigned char *t = to; while (n--) *t++ = 0; }

static void du_pack(struct duel_net *d, unsigned char *b)
{
    static const char magic[] = "PADDUEL";
    du_zero(b, DU_LEN);
    du_copy(b, magic, 7);
    b[7] = DU_VERSION;
    du_put(b + 8, d->id, 8);
    du_put(b + 16, d->game, 4);
    du_copy(b + 20, d->family, DU_NAME);
    du_copy(b + 44, d->name, DU_NAME);
    b[68] = (unsigned char)d->state;
    b[69] = (unsigned char)d->ball;
    b[70] = d->theirs ? DU_HOLD : 0;
    du_put(b + 72, d->rival.id, 8);
    du_put(b + 80, d->rival.id ? d->rival.game : 0, 4);
    du_put(b + 84, d->score, 8);
    du_put(b + 92, ++d->seq, 4);
}

/* 1 a packet of another machine of my title */
static int du_unpack(const struct duel_net *d, const unsigned char *b, long n, struct du_seen *s)
{
    static const char magic[] = "PADDUEL";
    char family[DU_NAME];
    unsigned i;
    if (n != DU_LEN) return 0;
    for (i = 0; i < 7; i++) if (b[i] != (unsigned char)magic[i]) return 0;
    if (b[7] != DU_VERSION || b[68] > DU_FINAL) return 0;
    du_copy(family, b + 20, DU_NAME);
    family[DU_NAME - 1] = 0;
    if (!du_same(family, d->family)) return 0;
    s->id = du_get(b + 8, 8);
    if (!s->id || s->id == d->id) return 0;
    s->game = (unsigned)du_get(b + 16, 4);
    du_clean(s->name, (const char *)b + 44, DU_NAME);
    s->state = b[68];
    s->ball = b[69];
    s->flags = b[70];
    s->rival = du_get(b + 72, 8);
    s->rival_game = (unsigned)du_get(b + 80, 4);
    s->score = du_get(b + 84, 8);
    s->seq = (unsigned)du_get(b + 92, 4);
    return 1;
}

static void du_happened(struct duel_net *d, int ev)
{
    if (d->rival.id) du_copy(d->last_name, d->rival.name, DU_NAME);
    d->last_mine = d->score;
    d->last_theirs = d->rival.score;
    if (d->ev_in - d->ev_out < 8) d->ev[d->ev_in++ & 7u] = ev;
}

/* the next thing that happened since the last call, DU_EV_NONE when nothing did. last_* go with it */
static int du_event(struct duel_net *d) { return d->ev_in == d->ev_out ? DU_EV_NONE : d->ev[d->ev_out++ & 7u]; }

static int du_names_me(const struct duel_net *d, const struct du_seen *s) { return s->rival == d->id && s->rival_game == d->game; }

static struct du_seen *du_find(struct duel_net *d, uint64_t id)
{
    unsigned i;
    for (i = 0; i < DU_SEEN; i++) if (d->seen[i].id == id) return &d->seen[i];
    return 0;
}

/* PAD-2717: my far rival has not been heard of for a while: the line, its or mine, is slow or gone */
static int du_quiet(const struct duel_net *d, unsigned long now)
{
    return d->rival.id && DU_IS_FAR(d->rival.sa) && now - d->rival.at > DU_QUIET_MS;
}

/* nobody is my rival any more. `state` is what I am from now on */
static void du_let_go(struct duel_net *d, int state, unsigned long now)
{
    if (d->rival.id) {
        struct du_seen *s = du_find(d, d->rival.id);
        if (s) s->shun = (now + DU_SHUN_MS) | 1;
        du_copy(d->bye_sa, d->rival.sa, 16);
        d->byes = DU_BYES;
    }
    du_zero(&d->rival, sizeof d->rival);
    d->both = d->told = d->theirs = 0;
    d->state = state;
    d->tell_ms = d->call_ms = 0;                                /* say so at once */
    if (d->next_game) {
        d->game = d->next_game;
        d->next_game = 0;
        d->score = 0;
        d->state = d->closing ? DU_IDLE : DU_OPEN;
    } else if (state == DU_OPEN && d->closing) d->state = DU_IDLE;
}

static void du_left(struct duel_net *d, unsigned long now)
{
    int told = d->told;
    if (told && !(d->theirs && d->state == DU_FINAL)) du_happened(d, DU_EV_LEFT);       /* both over: the result is out */
    du_let_go(d, told || d->state == DU_FINAL ? DU_IDLE : DU_OPEN, now);
}

/* ---- the host's side: what my game does ---- */

/* `id`: 8 random bytes. The name may be empty */
static void du_init(struct duel_net *d, uint64_t id, const char *family, const char *name)
{
    unsigned i;
    du_zero(d, sizeof *d);
    d->hear = d->talk = -1;
    d->id = id ? id : 1;
    d->game = (unsigned)(id >> 32) & 0xffffffu;
    for (i = 0; i + 1 < DU_NAME && family[i]; i++) d->family[i] = family[i];
    du_clean(d->name, name, DU_NAME);
}

static void du_open(struct duel_net *d)                         /* a game that may duel began */
{
    unsigned game = (d->next_game ? d->next_game : d->game) + 1u;
    if (!game) game = 1;
    d->closing = 0;
    if (d->state == DU_FINAL) { d->next_game = game; return; }  /* the last duel first */
    d->next_game = 0;
    d->game = game;
    d->score = 0;
    d->ball = 1;
    d->state = DU_OPEN;
    d->call_ms = 0;
}

static void du_close(struct duel_net *d)                        /* ball 1 is over */
{
    d->closing = 1;
    if (d->state == DU_OPEN && !d->rival.id) d->state = DU_IDLE;
}

static void du_score(struct duel_net *d, uint64_t score, unsigned ball)
{
    if (d->state != DU_OPEN && d->state != DU_ON) return;       /* a game over's score is not touched any more */
    d->score = score;
    d->ball = ball;
}

static void du_settle(struct duel_net *d, unsigned long now)
{
    if (d->state == DU_FINAL && d->theirs && (d->rival.flags & DU_HOLD)) du_let_go(d, DU_IDLE, now);
}

static void du_over(struct duel_net *d, uint64_t score)         /* my game is over */
{
    if (d->state == DU_FINAL) { d->next_game = 0; return; }     /* the game after a duel not settled yet */
    if (d->state != DU_ON) {
        d->state = DU_IDLE;
        if (d->rival.id) du_let_go(d, DU_IDLE, 0);
        return;
    }
    d->score = score;
    d->state = DU_FINAL;
    d->tell_ms = 0;
    if (d->theirs) du_happened(d, DU_EV_RESULT);
}

/* the game was left, or is no longer one that may duel. A game already over still gets its answer */
static void du_quit(struct duel_net *d, unsigned long now)
{
    d->next_game = 0;
    if (d->state == DU_FINAL || d->state == DU_IDLE) return;
    if (d->told) du_happened(d, DU_EV_QUIT);
    d->closing = 1;
    du_let_go(d, DU_IDLE, now);
}

/* ---- what the others say ---- */

static void du_heard(struct duel_net *d, const unsigned char *b, long n, const unsigned char *sa, unsigned long now)
{
    struct du_seen in, *s, *spare = 0;
    unsigned i;
    int known = 0;
    du_zero(&in, sizeof in);
    if (!du_unpack(d, b, n, &in)) return;
    du_copy(in.sa, sa, 16);
    in.at = now;
    s = du_find(d, in.id);
    if (s) {
        if ((int)(in.seq - s->seq) <= 0) return;                /* said twice, or late */
        known = 1;
        in.shun = s->shun;
        in.lan = s->lan;
        if (DU_IS_FAR(sa) && s->lan && now - s->lan <= DU_FRESH_MS) du_copy(in.sa, s->sa, 16);     /* it is at home too */
    } else {
        for (i = 0; i < DU_SEEN; i++)
            if (!d->seen[i].id || (now - d->seen[i].at > DU_GONE_MS && d->seen[i].id != d->rival.id)) spare = &d->seen[i];
        s = spare;
    }
    if (!s) return;                                             /* a full house */
    if (!DU_IS_FAR(sa)) in.lan = now | 1;
    *s = in;
    if (!known) DU_SAY("duel: a machine of this title is on the network (%s)", in.name[0] ? in.name : "no name");
    if (in.id != d->rival.id) return;
    if (in.game != d->rival.game || (d->both && !du_names_me(d, &in)) || (in.rival && !du_names_me(d, &in))) {
        du_left(d, now);
        return;
    }
    d->rival = in;
    if (!du_names_me(d, &in)) return;
    if (!d->both) {
        d->both = 1;
        d->state = DU_ON;
        d->tell_ms = 0;
    }
    if (!d->told && in.state >= DU_ON) {
        d->told = 1;
        du_happened(d, DU_EV_ON);
    }
    if (in.state == DU_FINAL && !d->theirs) {
        d->theirs = 1;
        d->tell_ms = 0;
        du_happened(d, d->state == DU_FINAL ? DU_EV_RESULT : DU_EV_THEIRS);
    }
    du_settle(d, now);
}

/* everything that only time decides, and the choice of a rival */
static void du_think(struct duel_net *d, unsigned long now)
{
    unsigned i;
    struct du_seen *best = 0;
    for (i = 0; i < DU_SEEN; i++)
        if (d->seen[i].shun && (long)(now - d->seen[i].shun) >= 0) d->seen[i].shun = 0;
    if (d->rival.id) {
        int far = DU_IS_FAR(d->rival.sa);
        if (d->both ? now - d->rival.at > (far ? DU_FAR_GONE_MS : DU_GONE_MS)
                    : now - d->named_ms > (far ? DU_FAR_CLAIM_MS : DU_CLAIM_MS)) du_left(d, now);
        return;
    }
    if (d->state != DU_OPEN || d->closing) return;
    for (i = 0; i < DU_SEEN; i++) {
        struct du_seen *s = &d->seen[i];
        if (!s->id || s->shun || now - s->at > DU_FRESH_MS || s->state != DU_OPEN) continue;
        if (s->rival && !du_names_me(d, s)) continue;
        if (!best || s->id < best->id) best = s;
    }
    if (!best) return;
    d->rival = *best;
    d->named_ms = now;
    d->tell_ms = 0;
    if (du_names_me(d, best)) {
        d->both = 1;
        d->state = DU_ON;
        d->rival.at = now;
    }
}

/* a machine of my title waiting for a rival now, 0 none */
static const struct du_seen *du_waiting(const struct duel_net *d, unsigned long now)
{
    unsigned i;
    for (i = 0; i < DU_SEEN; i++)
        if (d->seen[i].id && d->seen[i].state == DU_OPEN && !d->seen[i].rival && now - d->seen[i].at <= DU_FRESH_MS)
            return &d->seen[i];
    return 0;
}

/* any other machine of my title, playing or not */
static const struct du_seen *du_around(const struct duel_net *d, unsigned long now)
{
    unsigned i;
    for (i = 0; i < DU_SEEN; i++) if (d->seen[i].id && now - d->seen[i].at <= DU_FRESH_MS) return &d->seen[i];
    return 0;
}

/* what to call a machine: its name, or RIVAL when it has none or the same as mine (two cards of one project) */
static const char *du_name(const struct duel_net *d, const char *name)
{
    return name[0] && !du_same(name, d->name) ? name : "RIVAL";
}

/* ---- the network ---- */

static void du_addr(unsigned char *sa, unsigned a, unsigned b, unsigned c, unsigned e, unsigned port)
{
    du_zero(sa, 16);
    sa[0] = 2;                                                  /* AF_INET */
    sa[2] = (unsigned char)(port >> 8);
    sa[3] = (unsigned char)port;
    sa[4] = (unsigned char)a; sa[5] = (unsigned char)b; sa[6] = (unsigned char)c; sa[7] = (unsigned char)e;
}

/* one packet to one machine, at home or far away */
static void du_out(struct duel_net *d, const unsigned char *b, const unsigned char *sa)
{
    if (!DU_IS_FAR(sa)) sendto(d->talk, b, DU_LEN, 0x4040 /* MSG_NOSIGNAL | MSG_DONTWAIT */, sa, 16);
    else if (d->far) d->far(b);
}

static const unsigned char DU_GROUP[4] = { 239, 255, 80, 68 };

static void du_join(struct duel_net *d)
{
    unsigned char mreq[8];
    du_zero(mreq, 8);
    du_copy(mreq, DU_GROUP, 4);                                 /* on whichever way leads out now */
    setsockopt(d->hear, 0 /* IPPROTO_IP */, 36 /* IP_DROP_MEMBERSHIP */, mreq, 8);
    setsockopt(d->hear, 0, 35 /* IP_ADD_MEMBERSHIP */, mreq, 8);
}

/* both sockets, or none: 1 they are there */
static int du_start(struct duel_net *d)
{
    unsigned char sa[16];
    int one = 1;
    if (d->up) return 1;
    if (!socket || !bind || !setsockopt || !sendto || !recvfrom) return 0;
    d->hear = socket(2 /* AF_INET */, 2 | 0x800 | 0x80000 /* SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC */, 0);
    d->talk = socket(2, 2 | 0x800 | 0x80000, 0);
    if (d->hear >= 0) {
        setsockopt(d->hear, 1 /* SOL_SOCKET */, 2 /* SO_REUSEADDR */, &one, sizeof one);
        du_addr(sa, 0, 0, 0, 0, DU_PORT);
    }
    if (d->hear < 0 || d->talk < 0 || bind(d->hear, sa, 16) != 0) {
        if (d->hear >= 0) close(d->hear);
        if (d->talk >= 0) close(d->talk);
        d->hear = d->talk = -1;
        return 0;
    }
    setsockopt(d->talk, 1, 6 /* SO_BROADCAST */, &one, sizeof one);
    d->up = 1;
    d->call_ms = d->tell_ms = d->join_ms = 0;
    return 1;
}

static void du_stop(struct duel_net *d, unsigned long now)
{
    unsigned char b[DU_LEN];
    if (!d->up) return;
    du_quit(d, now);
    if (d->state == DU_FINAL) du_let_go(d, DU_IDLE, now);
    if (d->byes) {
        du_pack(d, b);
        du_out(d, b, d->bye_sa);
    }
    close(d->hear);
    close(d->talk);
    d->hear = d->talk = -1;
    d->up = 0;
    d->byes = 0;
    du_zero(d->seen, sizeof d->seen);
}

static void du_read(struct duel_net *d, int fd, unsigned long now)
{
    unsigned char b[DU_LEN + 1], sa[16];
    unsigned i, len;
    for (i = 0; i < DU_READS; i++) {
        long n;
        len = 16;
        du_zero(sa, 16);
        n = recvfrom(fd, b, sizeof b, 0x40 /* MSG_DONTWAIT */, sa, &len);
        if (n < 0) return;                                      /* nothing there, or an answer that nobody listens */
        if (len == 16) du_heard(d, b, n, sa, now);
    }
}

static void du_tick(struct duel_net *d, unsigned long now)
{
    unsigned char b[DU_LEN], sa[16];
    unsigned long tell = DU_TELL_MS;
    if (!d->up) return;
    if (!d->join_ms || (!d->both && now - d->join_ms >= DU_JOIN_MS)) {      /* the network may come up after the game */
        d->join_ms = now | 1;
        du_join(d);
    }
    du_read(d, d->hear, now);
    du_read(d, d->talk, now);
    du_think(d, now);
    if (d->both && !d->byes && DU_IS_FAR(d->rival.sa) && d->far_score == d->score && d->far_ball == d->ball)
        tell = DU_FAR_TELL_MS;
    if (!d->tell_ms || now - d->tell_ms >= tell) {
        d->tell_ms = now | 1;
        d->far_score = d->score;
        d->far_ball = d->ball;
        if (d->rival.id) {
            du_pack(d, b);
            du_out(d, b, d->rival.sa);
        }
        if (d->byes) {
            d->byes--;
            du_pack(d, b);
            du_out(d, b, d->bye_sa);
        }
    }
    if (!d->call_ms || now - d->call_ms >= DU_CALL_MS) {        /* no way out is not an error: the next second */
        d->call_ms = now | 1;
        du_pack(d, b);
        du_addr(sa, DU_GROUP[0], DU_GROUP[1], DU_GROUP[2], DU_GROUP[3], DU_PORT);
        sendto(d->talk, b, DU_LEN, 0x4040, sa, 16);
        du_addr(sa, 255, 255, 255, 255, DU_PORT);
        sendto(d->talk, b, DU_LEN, 0x4040, sa, 16);
        if (d->far && (d->state == DU_OPEN || d->state != d->far_state)) {
            d->far_state = d->state;
            d->far(b);
        }
    }
}
#endif
