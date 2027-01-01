/* input_s3bus.c - the flippers, START and ACTION on a Stern Spike 3 machine (PAD-2796).
 *
 * They hang off the node boards. The CPU board reaches those through its RP2040 "netbridge" on a
 * serial port, which sets itself up at power-on and needs nothing from the game. What does need a
 * program is the boards' POWER, and that takes two things: bit 0x40 of the last byte on the cabinet
 * chain (PAD-2793: s3amp.h; off until a program sends it), and, on a Spike 3 power board, which starts
 * with the playfield forced off, the command `11 02`. Everything here is what the game sends, in its
 * order (read off pokemon_le 0.87.0 and its run on the rig; the chain's bit off four games):
 *
 *   chain 0x40   node power on (stubs_s3.c raises it before this port is opened)
 *   11 02        playfield no longer forced off; then `16` until its state says so (1 s at most).
 *                An older power board answers neither, and its playfield is on already.
 *   f1           node bus reset, then 3 s for the boards to start
 *   f0 22, f0 11, `25` with f0 10 + f0 20 to each board it names, f0 22      the enumeration
 *   fe           identity of node 8 and node 1 (for the log)
 *   11           the switch scan of both, every 25 ms
 *
 * NOBODY ANSWERS, with the coin door shut: the game switches the node power off for 2 s and on again,
 * and looks once more 0.5 s later. So does this, three times at most; then the power stays on and it
 * goes on asking. (The game also sends `1d 02 30 30`, which only says how long the power board waits
 * before it believes one of its own inputs: left out.)
 *
 * No coil, motor or lamp command is ever sent, and the coin-door power override is left alone: with
 * the coin door OPEN the boards have no power, so the flippers are dead and the coin door's own
 * buttons (stubs_s3.c) work the menu; with it SHUT it is the other way round. A board that goes quiet
 * takes its keys out of `present`, so the menu's footer names the buttons that work.
 *
 * FRAMES on the wire: 02 <cmd> <id> <payload> <sum> 03, cmd..sum adding up to 0; a 02, 03 or 1b in
 * between is sent as 1b <byte|80>. A reply repeats cmd and id. The bridge also sends messages nobody
 * asked for, so whatever does not match is skipped.
 *
 * `41` carries one node exchange: [address] [n] [n bytes] [reply length], the reply being that many
 * bytes with the bridge's own status last (00 fine, 04 the board did not answer). The scan is sent
 * masked (address bit 40), as the game sends it; the bus control frames and fe go plain.
 *
 * SWITCH BITS ARE 0 WHEN CLOSED (s3nodes.active_low_masks). The first steady reading only sets the
 * level (input_sample), so a button held at power-up boots nothing.
 *
 * PADSELECT_BUS overrides the port ("none" = do not open one).
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <poll.h>
#include <termios.h>
#include <pthread.h>
#include <sys/ioctl.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/utsname.h>
#include <linux/serial.h>
#include "input_s3bus.h"
#include "s3amp.h"
#include "log.h"

#define STX 0x02
#define ETX 0x03
#define ESC 0x1b

#define NODE_FLIPPERS 8        /* RIGHT bit 24, LEFT bit 25 */
#define NODE_START    1        /* START bit 11, ACTION bit 2 */
#define SCAN_MS       25
#define REPLY_MS      1000     /* the game's own reply timeout */
#ifndef S3BUS_RESET_MS
#define S3BUS_RESET_MS 3000    /* from the bus reset to the first enumeration frame */
#endif
#ifndef S3BUS_OFF_MS
#define S3BUS_OFF_MS  2000     /* node power off this long when nobody answers... */
#define S3BUS_ON_MS   500      /* ...and on this long before the next look */
#endif
#define MAX_CYCLES    3
#define LOST_AFTER    3        /* this many scans in a row unanswered: the board is gone */
#define LOG_EXCHANGES 40

struct s3bus {
    struct input *in;
    int fd;
    pthread_t th;
    volatile int stop, kick, door;     /* door: 1 open, 0 shut, -1 not read yet */
    unsigned char id, key;
    unsigned char rx[512];             /* bytes read and not yet taken apart */
    int rxn;
    int start_node, start_bit, action;
    int up[2], fail[2];                /* [0] node 8, [1] node 1 */
    long long retry[2];
    unsigned char sw[2][8];
    int logged, quiet, cycles;
    long long scans, wakes;
};

static const int NODES[2] = { NODE_FLIPPERS, NODE_START };

/* ------------------------------------------------------------------ frames */

/* one frame, ready for the wire; returns its length (out: 2 * n + 10 bytes at most) */
static int s3f_build(unsigned char *out, int cmd, int id, const unsigned char *p, int n)
{
    unsigned char sum = 0;
    int i, k = 0;
    out[k++] = STX;
    for (i = 0; i < n + 3; i++) {
        unsigned char c = i == 0 ? (unsigned char)cmd : i == 1 ? (unsigned char)id
                          : i < n + 2 ? p[i - 2] : (unsigned char)-sum;
        sum = (unsigned char)(sum + c);
        if (c == STX || c == ETX || c == ESC) { out[k++] = ESC; out[k++] = c | 0x80; }
        else out[k++] = c;
    }
    out[k++] = ETX;
    return k;
}

/* take the first whole frame off the front of buf[*n]: its cmd, id and payload in body, unescaped.
 * Returns the payload's length, -1 when there is no whole frame yet, -2 for one that was no good
 * (dropped: ask again) */
static int s3f_take(unsigned char *buf, int *n, unsigned char *body, int max)
{
    int s = 0, e, i, k = 0;
    unsigned char sum = 0;
    while (s < *n && buf[s] != STX) s++;
    for (e = s + 1; e < *n && buf[e] != ETX && buf[e] != STX; e++) ;
    if (e >= *n) {
        memmove(buf, buf + s, (size_t)(*n - s));
        *n -= s;
        return -1;
    }
    for (i = s + 1; i < e && k < max; i++) {
        unsigned char c = buf[i];
        if (c == ESC && i + 1 < e) c = buf[++i] & 0x7f;
        body[k++] = c;
        sum = (unsigned char)(sum + c);
    }
    if (buf[e] == ETX) e++;                    /* a new start before the end: keep it */
    else k = 0;
    memmove(buf, buf + e, (size_t)(*n - e));
    *n -= e;
    return k >= 3 && !sum ? k - 3 : -2;
}

/* a node frame's bytes as the masked form carries them (its own inverse) */
static void s3f_mask(int node, unsigned char *d, int n)
{
    unsigned char m = (unsigned char)((node & 0x0f) << 4 | (n & 0x0f));
    int i;
    for (i = 0; i < n; i++) d[i] ^= (i & 1) ? (unsigned char)~m : m;
}

/* a `41` payload; returns its length */
static int s3f_node(unsigned char *out, int node, int masked, const unsigned char *d, int n, int reply_len)
{
    unsigned char ck;
    int i;
    out[0] = (unsigned char)(0x80 | (masked ? 0x40 : 0) | node);
    out[1] = (unsigned char)(n + 1);
    ck = (unsigned char)(out[0] + out[1]);
    for (i = 0; i < n; i++) { out[2 + i] = d[i]; ck = (unsigned char)(ck + d[i]); }
    out[2 + n] = (unsigned char)-ck;
    if (masked) s3f_mask(node, out + 2, n + 1);
    out[3 + n] = (unsigned char)reply_len;
    return n + 4;
}

/* the eight switch bytes of a scan's 12-byte reply, or -1 */
static int s3f_switches(const unsigned char *r, int n, unsigned char key, unsigned char sw[8])
{
    unsigned char sum = 0;
    int i;
    if (n != 12 || (r[11] & 0x0c)) return -1;
    for (i = 0; i < 11; i++) sum = (unsigned char)(sum + r[i]);
    if (sum) return -1;
    for (i = 0; i < 8; i++) sw[i] = r[i] ^ (unsigned char)(key << i | key >> ((8 - i) & 7));
    return 0;
}

/* -------------------------------------------------------------------- wire */

static void hexlog(struct s3bus *b, const char *what, const unsigned char *d, int n)
{
    char t[120];
    int i, k = 0;
    t[0] = 0;
    for (i = 0; i < n && k + 4 < (int)sizeof t; i++) k += snprintf(t + k, sizeof t - (size_t)k, "%02x ", d[i]);
    sel_log("s3bus: %s %s", what, t);
    b->logged++;
}

/* sleep, but no longer than until s3bus_close (or, when asked, the coin door moving) */
static void nap(struct s3bus *b, int ms, int until_kick)
{
    long long end = sel_now_ms() + ms;
    for (;;) {
        long long left = end - sel_now_ms();
        if (left <= 0 || b->stop || (until_kick && b->kick)) return;
        sel_sleep_ms(left > 20 ? 20 : (int)left);
    }
}

/* send one command; with want_reply, wait for its answer. Returns the reply's payload length, or -1 */
static int xchg(struct s3bus *b, int cmd, const unsigned char *p, int n, int want_reply,
                unsigned char *reply, int max)
{
    unsigned char f[96], body[256];
    int k, done = 0, log = b->logged < LOG_EXCHANGES && !b->quiet;
    long long end;
    if (n > 40) return -1;
    b->id++;
    k = s3f_build(f, cmd, b->id, p, n);
    if (log) hexlog(b, "tx", f, k);
    end = sel_now_ms() + REPLY_MS;
    while (done < k) {
        int r = (int)write(b->fd, f + done, (size_t)(k - done));
        if (r > 0) { done += r; continue; }
        if (r < 0 && errno != EINTR && errno != EAGAIN) return -1;
        if (b->stop || sel_now_ms() > end) return -1;
        sel_sleep_ms(1);
    }
    if (!want_reply) return 0;
    while (!b->stop) {
        struct pollfd pf = { .fd = b->fd, .events = POLLIN };
        int r;
        while ((r = s3f_take(b->rx, &b->rxn, body, sizeof body)) != -1) {
            if (r < 0 || body[0] != cmd || body[1] != b->id) continue;     /* not ours */
            if (log) hexlog(b, "rx", body, r + 2);
            if (r > max) return -1;
            memcpy(reply, body + 2, (size_t)r);
            return r;
        }
        if (sel_now_ms() >= end) break;
        if (b->rxn >= (int)sizeof b->rx) b->rxn = 0;                /* no frame is that long: noise */
        r = poll(&pf, 1, 20);
        if (r < 0 && errno != EINTR) break;
        if (r <= 0) continue;
        r = (int)read(b->fd, b->rx + b->rxn, sizeof b->rx - (size_t)b->rxn);
        if (r > 0) b->rxn += r;
        else sel_sleep_ms(5);
    }
    if (log && !b->stop) sel_log("s3bus: no answer to %02x", cmd);
    return -1;
}

/* a plain node frame; reply_len 0 = no answer asked */
static int node_plain(struct s3bus *b, int node, int c0, int c1, int reply_len, unsigned char *r, int max)
{
    unsigned char d[2] = { (unsigned char)c0, (unsigned char)c1 }, p[8];
    int n = s3f_node(p, node, 0, d, c1 < 0 ? 1 : 2, reply_len);
    return xchg(b, 0x41, p, n, reply_len > 0, r, max);
}

static int scan(struct s3bus *b, int node, unsigned char sw[8])
{
    unsigned char d[2] = { 0x11, 0 }, p[8], r[32];
    int n;
    d[1] = b->key = (unsigned char)(b->key * 5 + 0x37);
    n = xchg(b, 0x41, p, s3f_node(p, node, 1, d, 2, 12), 1, r, sizeof r);
    return n < 0 ? -1 : s3f_switches(r, n, d[1], sw);
}

static int port_open(const char *dev)
{
    struct serial_struct ss;
    struct termios t;
    int fd = open(dev, O_RDWR | O_NOCTTY | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) {
        sel_log("s3bus: cannot open %s (%s): the coin door's buttons only", dev, strerror(errno));
        return -1;
    }
    memset(&ss, 0, sizeof ss);
    if (ioctl(fd, TIOCGSERIAL, &ss) == 0) {
        ss.flags |= ASYNC_LOW_LATENCY;
        ioctl(fd, TIOCSSERIAL, &ss);
    }
    memset(&t, 0, sizeof t);
    tcgetattr(fd, &t);
    cfmakeraw(&t);
    t.c_cflag = CS8 | CREAD | CLOCAL;
    cfsetspeed(&t, B2000000);
    t.c_cc[VMIN] = 0;
    t.c_cc[VTIME] = 3;
    if (tcsetattr(fd, TCSANOW, &t) < 0) sel_log("s3bus: %s: tcsetattr: %s, going on", dev, strerror(errno));
    tcflow(fd, TCOON);
    tcflush(fd, TCIOFLUSH);
    sel_log("s3bus: %s open (2000000 8N1)", dev);
    return fd;
}

/* -------------------------------------------------------------------- keys */

static void sample(struct s3bus *b, int slot, const unsigned char sw[8])
{
#define DOWN(bit) (!((sw[(bit) >> 3] >> ((bit) & 7)) & 1))
    int node = NODES[slot];
    if (node == NODE_FLIPPERS) {
        input_sample(b->in, KEY_OF(EV_RIGHT), DOWN(24));
        input_sample(b->in, KEY_OF(EV_LEFT), DOWN(25));
    }
    if (node == b->start_node) input_sample(b->in, KEY_OF(EV_START), DOWN(b->start_bit));
    if (node == NODE_START && b->action) input_sample(b->in, KEY_OF(EV_ACTION), DOWN(2));
#undef DOWN
}

/* a board answers now, or stopped: its keys exist, or are forgotten (the next steady reading is a new
 * resting level, never a press) */
static void board(struct s3bus *b, int slot, int up)
{
    static const int EV[4] = { EV_LEFT, EV_RIGHT, EV_START, EV_ACTION };
    int k;
    b->up[slot] = up;
    for (k = 0; k < 4; k++) {
        int key = KEY_OF(EV[k]);
        int node = EV[k] == EV_START ? b->start_node : EV[k] == EV_ACTION ? NODE_START : NODE_FLIPPERS;
        if (node != NODES[slot] || (EV[k] == EV_ACTION && !b->action)) continue;
        if (!up) b->in->last[key] = b->in->stable[key] = -1;
        b->in->present[key] = up;
    }
    sel_log("s3bus: node %d %s", NODES[slot], up ? "answers" : "stopped answering");
}

static void look(struct s3bus *b, int slot)
{
    unsigned char sw[8];
    if (sel_now_ms() < b->retry[slot]) return;
    if (scan(b, NODES[slot], sw) < 0) {
        if (b->fail[slot]++ < 1000 && b->fail[slot] == LOST_AFTER && b->up[slot]) board(b, slot, 0);
        if (!b->up[slot]) b->retry[slot] = sel_now_ms() + (b->fail[slot] < 6 ? 500 : 2000);
        return;
    }
    b->scans++;
    b->fail[slot] = 0;
    if (!b->up[slot]) memset(b->sw[slot], 0, 8);
    if (memcmp(sw, b->sw[slot], 8) && b->logged < 400) hexlog(b, slot ? "node 1 switches" : "node 8 switches", sw, 8);
    memcpy(b->sw[slot], sw, 8);
    sample(b, slot, sw);
    if (!b->up[slot]) board(b, slot, 1);
}

/* ------------------------------------------------------------------ wake-up */

/* Needs the chain's 0x40 up already. */
static void power(struct s3bus *b)
{
    static const unsigned char on = 0x02;
    unsigned char r[16] = { 0 };
    long long t0 = sel_now_ms();
    int n = 0, asked = 0;
    xchg(b, 0x11, &on, 1, 0, NULL, 0);
    while (!b->stop && sel_now_ms() < t0 + 1000) {
        n = xchg(b, 0x16, NULL, 0, 1, r, sizeof r);
        asked++;
        b->quiet = 1;                           /* the log wants the first answer, not a thousand */
        if (n < 0 || (n >= 3 && r[2] == 2)) break;      /* n < 0: an older power board, nothing to wait for */
        sel_sleep_ms(1);
    }
    b->quiet = 0;
    if (b->wakes > 6 || b->stop) return;
    if (n < 0) sel_log("s3bus: chain 0x%02x, no Spike 3 power board answers", s3_chain_now());
    else sel_log("s3bus: chain 0x%02x, power board says %02x %02x %02x %02x after %d asks, %lld ms (playfield power %s)",
                 s3_chain_now(), r[0], r[1], r[2], r[3], asked, sel_now_ms() - t0, n >= 3 && r[2] == 2 ? "on" : "NOT on");
}

/* the node boards' power off and on again, as the game does when none of them answers */
static void power_cycle(struct s3bus *b)
{
    int chain = s3_chain_open();                /* the menu's own polls send it too, when it is not busy */
    b->cycles++;
    sel_log("s3bus: node power off and on again (%d of %d)", b->cycles, MAX_CYCLES);
    s3_chain_clear(S3_PIN_NODES);
    if (chain >= 0) s3_chain_send(chain);
    nap(b, S3BUS_OFF_MS, 0);
    s3_chain_set(S3_PIN_NODES);
    if (chain >= 0) { s3_chain_send(chain); close(chain); }
    nap(b, S3BUS_ON_MS, 0);
}

/* the boards powered, reset and enumerated; 1 when the bridge talks to us */
static int wake(struct s3bus *b)
{
    unsigned char r[32];
    char found[100] = "";
    int i, n = -1, k = 0;
    b->wakes++;
    b->rxn = 0;
    tcflush(b->fd, TCIOFLUSH);
    power(b);
    node_plain(b, 0, 0xf1, -1, 0, NULL, 0);
    nap(b, S3BUS_RESET_MS, 1);
    if (b->stop || b->kick) return 0;           /* the coin door moved: the boards lost or got power */
    node_plain(b, 0, 0xf0, 0x22, 0, NULL, 0);
    node_plain(b, 0, 0xf0, 0x11, 0, NULL, 0);
    for (i = 0; i < 64 && !b->stop; i++) {
        n = xchg(b, 0x25, NULL, 0, 1, r, sizeof r);
        if (n < 1 || r[0] == 0 || r[0] > 63) break;
        if (k < (int)sizeof found - 4) k += snprintf(found + k, sizeof found - (size_t)k, " %d", r[0]);
        node_plain(b, r[0], 0xf0, 0x10, 0, NULL, 0);
        node_plain(b, r[0], 0xf0, 0x20, 0, NULL, 0);
    }
    node_plain(b, 0, 0xf0, 0x22, 0, NULL, 0);
    if (b->wakes <= 6) sel_log("s3bus: node boards found:%s", k ? found : " none");
    for (i = 0; i < 2 && !b->stop && n >= 0; i++)
        if (node_plain(b, NODES[i], 0xfe, -1, 13, r, sizeof r) == 13 && !(r[12] & 0x0c) && b->wakes <= 3)
            sel_log("s3bus: node %d fw %d.%d.%d", NODES[i], r[1], r[2], r[3]);
    return n >= 0;
}

static void *s3bus_thread(void *arg)
{
    struct s3bus *b = arg;
    int tries = 0, i;
    setpriority(PRIO_PROCESS, (id_t)syscall(SYS_gettid), -5);
    while (!b->stop) {
        int talks, wait;
        b->kick = 0;
        talks = wake(b);
        if (b->kick) continue;
        b->fail[0] = b->fail[1] = 0;
        b->retry[0] = b->retry[1] = 0;
        for (i = 0; talks && i < LOST_AFTER && !b->stop && !b->up[0] && !b->up[1]; i++) {
            look(b, 0);
            look(b, 1);
            nap(b, SCAN_MS, 0);
            b->retry[0] = b->retry[1] = 0;
        }
        while (!b->stop && (b->up[0] || b->up[1])) {
            long long next = sel_now_ms() + SCAN_MS;
            tries = 0;
            look(b, 0);
            look(b, 1);
            next -= sel_now_ms();
            if (next > 0) nap(b, (int)next, 0);
        }
        if (b->stop) break;
        wait = tries == 0 ? 500 : tries == 1 ? 1000 : 2000;
        if (tries++ < 3)
            sel_log("s3bus: %s%s, next try in %d ms", talks ? "no board answers" : "the bridge does not answer",
                    b->door == 1 ? " (the coin door is open)" : "", wait);
        if (b->door == 0 && b->cycles < MAX_CYCLES) { power_cycle(b); continue; }
        nap(b, wait, 1);
    }
    return NULL;
}

/* -------------------------------------------------------------------- open */

struct s3bus *s3bus_open(struct input *in, const struct input_cfg *cfg)
{
    const char *dev = getenv("PADSELECT_BUS");
    struct s3bus *b;
    struct utsname u;
    if (!dev || !*dev)
        /* the older kernel numbers the same port differently, and the game asks the same way */
        dev = uname(&u) == 0 && u.release[0] == '5' ? "/dev/ttyAMA2" : "/dev/ttyAMA5";
    if (!strcmp(dev, "none")) return NULL;
    b = calloc(1, sizeof *b);
    if (!b) return NULL;
    b->in = in;
    b->door = -1;
    b->start_node = NODE_START;
    b->start_bit = 11;
    if (cfg && (cfg->start_node == NODE_START || cfg->start_node == NODE_FLIPPERS)
        && cfg->start_bit >= 0 && cfg->start_bit <= 63) {
        b->start_node = cfg->start_node;
        b->start_bit = cfg->start_bit;
    }
    b->action = !(cfg && cfg->no_action);
    b->fd = port_open(dev);
    if (b->fd < 0) { free(b); return NULL; }
    if (pthread_create(&b->th, NULL, s3bus_thread, b) != 0) {
        sel_log("s3bus: no thread (%s): the coin door's buttons only", strerror(errno));
        close(b->fd);
        free(b);
        return NULL;
    }
    return b;
}

void s3bus_door(struct s3bus *b, int open)
{
    if (!b || b->door == open) return;
    if (b->door >= 0) {
        sel_log("s3bus: coin door %s", open ? "opened" : "shut");
        b->kick = 1;
    }
    b->door = open;
}

void s3bus_close(struct s3bus *b)
{
    if (!b) return;
    b->stop = 1;
    pthread_join(b->th, NULL);
    sel_log("s3bus: closed after %lld scans, %lld wake-ups", b->scans, b->wakes);
    close(b->fd);
    free(b);
}
