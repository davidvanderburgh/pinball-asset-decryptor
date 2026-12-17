/* PAD-1787: the flight recorder's decoder under qemu. pad-rec.c is compiled into this program with its hooks
 * renamed, so the frames below go straight into the decoder (test_tx / test_rx) and its records are read back. */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <signal.h>
#include <sys/wait.h>
#include <dirent.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <errno.h>

typedef unsigned char u8;
typedef unsigned int u32;
struct rec { u32 ms; u8 kind, node; unsigned short id; u32 a, b; };
void test_tx(u32 ms, const u8 *b, u32 n);
void test_rx(const u8 *b, u32 n);
void test_done(void);
void test_due(u32 ms, int all);
u32 test_recs(const void **p);
void test_clear(void);
void test_crash_arm(void);
void test_beat(void);
void test_s3(u32 ms, const u8 *b, u32 n, int tx);
void test_s3_age(void);
void test_spi(u32 ms, const u8 *b, u32 n);
void test_hist_start(void);
void test_cycle(void);
void test_end(const char *ending);
u32 test_hist_state(void);
u32 test_hist_skipped(void);
void test_swbits(unsigned node, const u8 *bits);
void pad_rec_event(unsigned kind, unsigned node, unsigned id, unsigned a, unsigned b);
void test_status(char *b);
struct pad_rec_counts {                       /* pad-rec.c's, PAD-1802 */
    u32 size;
    u32 fires, rules, offs, edges, faults;
    u32 retries;
    u32 lost_bytes, dropped, throttled;
    u32 written_bytes, bus_bytes;
    u32 ntop, top_id[8], top_n[8];
};
u32 pad_rec_counts(struct pad_rec_counts *c);
void test_live(u32 ms, int look);
int test_live_open(void);
void test_live_block_pipe(void);
void test_mark(unsigned node, u32 ms);

/* PAD-1791: what the live stream's reader got (records in lv[], nlv of them) */
static struct rec lv[8192];
static int nlv;
static void live_read(int fd)
{
    long got;
    nlv = 0;
    while (nlv < 8192 && (got = read(fd, &lv[nlv], (8192 - nlv) * 16)) > 0) nlv += (int)(got / 16);
}
static int lv_count(unsigned kind, int node, int id)
{
    int i, c = 0;
    for (i = 0; i < nlv; i++)
        if (lv[i].kind == kind && (node < 0 || lv[i].node == node) && (id < 0 || lv[i].id == id)) c++;
    return c;
}
static const struct rec *lv_find(unsigned kind, int node, int id)
{
    int i;
    for (i = 0; i < nlv; i++)
        if (lv[i].kind == kind && (node < 0 || lv[i].node == node) && (id < 0 || lv[i].id == id)) return &lv[i];
    return 0;
}

static int fails;
#define CHECK(what, cond) do { if (!(cond)) { fails++; printf("FAIL %s\n", what); } else printf("ok   %s\n", what); } while (0)

/* a request: 0x80|node, len, cmd, payload..., checksum, the reply length wanted */
static u32 frame(u8 *f, unsigned node, unsigned cmd, const u8 *pl, unsigned n, unsigned want)
{
    unsigned i, s = 0;
    f[0] = (u8)(0x80 | node);
    f[1] = (u8)(n + 2);
    f[2] = (u8)cmd;
    for (i = 0; i < n; i++) f[3 + i] = pl[i];
    for (i = 0; i < n + 3; i++) s += f[i];
    f[n + 3] = (u8)(0u - s);
    f[n + 4] = (u8)want;
    return n + 5;
}

/* a board's answer: payload, checksum (so [0..n-2] sums to 0), status */
static u32 reply(u8 *r, const u8 *pl, unsigned n, unsigned status)
{
    unsigned i, s = 0;
    for (i = 0; i < n; i++) { r[i] = pl[i]; s += pl[i]; }
    r[n] = (u8)(0u - s);
    r[n + 1] = (u8)status;
    return n + 2;
}

/* Spike 3: a bridge frame, 02 cmd id payload sum 03, with 02/03/1b inside escaped */
static u32 bframe(u8 *o, unsigned cmd, unsigned id, const u8 *pl, unsigned n)
{
    u8 body[300];
    unsigned i, k = 0, s = 0, m = 0;
    body[k++] = (u8)cmd;
    body[k++] = (u8)id;
    for (i = 0; i < n; i++) body[k++] = pl[i];
    for (i = 0; i < k; i++) s += body[i];
    body[k++] = (u8)(0u - s);
    o[m++] = 2;
    for (i = 0; i < k; i++) {
        if (body[i] == 2 || body[i] == 3 || body[i] == 0x1b) { o[m++] = 0x1b; o[m++] = (u8)(body[i] | 0x80); }
        else o[m++] = body[i];
    }
    o[m++] = 3;
    return m;
}

/* Spike 2's request f as Spike 3's game sends it: a 0x41 node exchange, its bytes masked (node bit 0x40) */
static u32 bnode(u8 *o, unsigned id, const u8 *f)
{
    u8 pl[300];
    unsigned nn = f[1], i;
    u8 node = (u8)((f[0] & 0x3f) | 0x40), m = (u8)((node & 0x0f) << 4 | (nn & 0x0f));
    pl[0] = node;
    pl[1] = (u8)nn;
    for (i = 0; i < nn; i++) pl[2 + i] = (u8)(f[2 + i] ^ (i & 1 ? (u8)~m : m));
    pl[2 + nn] = f[2 + nn];
    return bframe(o, 0x41, id, pl, nn + 3);
}

static int count(unsigned kind, int node, int id)
{
    const struct rec *r;
    u32 n = test_recs((const void **)&r), i;
    int c = 0;
    for (i = 0; i < n; i++)
        if (r[i].kind == kind && (node < 0 || r[i].node == node) && (id < 0 || r[i].id == id)) c++;
    return c;
}

/* a file of the crash records (CR_DIR, a scratch folder here), whole */
static char *slurp(const char *name)
{
    static char b[65536];
    char path[256];
    FILE *f;
    size_t n = 0;
    snprintf(path, sizeof path, "%s/%s", CR_DIR, name);
    b[0] = 0;
    if ((f = fopen(path, "r"))) { n = fread(b, 1, sizeof b - 1, f); fclose(f); }
    b[n] = 0;
    return b;
}

static void nap_ms(int ms) { usleep((useconds_t)ms * 1000); }

static const struct rec *find(unsigned kind, int node, int id)
{
    const struct rec *r;
    u32 n = test_recs((const void **)&r), i;
    for (i = 0; i < n; i++)
        if (r[i].kind == kind && (node < 0 || r[i].node == node) && (id < 0 || r[i].id == id)) return &r[i];
    return 0;
}

static void scan(u32 ms, unsigned node, const u8 *bits, int keyed, unsigned key)
{
    u8 f[16], r[16], pl[10];
    unsigned c, k = keyed ? key : 0;
    u8 kb[1] = { (u8)key };
    u32 n = keyed ? frame(f, node, 0x11, kb, 1, 12) : frame(f, node, 0x11, 0, 0, 12);
    for (c = 0; c < 8; c++) pl[c] = (u8)(bits[c] ^ (((k << c) | (k >> ((8 - c) & 7))) & 0xff));
    pl[8] = pl[9] = 0;
    test_tx(ms, f, n);
    test_rx(r, reply(r, pl, 10, 0));
}

/* PAD-1790: the history folder, HIST_DIR (the build gives a /tmp one) */
static char hnames[64][64];
static int hlist(const char *ending)           /* the files with that ending, sorted; how many */
{
    DIR *d = opendir(HIST_DIR);
    struct dirent *e;
    int n = 0, i, j;
    if (!d) return 0;
    while ((e = readdir(d)) && n < 64) {
        size_t a = strlen(e->d_name), b = strlen(ending);
        if (a > b && strcmp(e->d_name + a - b, ending) == 0) strcpy(hnames[n++], e->d_name);
    }
    closedir(d);
    for (i = 1; i < n; i++)
        for (j = i; j > 0 && strcmp(hnames[j - 1], hnames[j]) > 0; j--) {
            char t[64];
            strcpy(t, hnames[j]); strcpy(hnames[j], hnames[j - 1]); strcpy(hnames[j - 1], t);
        }
    return n;
}

static long hsize(const char *name)
{
    char p[256];
    struct stat st;
    snprintf(p, sizeof p, "%s/%s", HIST_DIR, name);
    return stat(p, &st) == 0 ? (long)st.st_size : -1;
}

static void hread(const char *name, struct rec *r, int n)   /* the first n records */
{
    char p[256];
    FILE *f;
    snprintf(p, sizeof p, "%s/%s", HIST_DIR, name);
    memset(r, 0, sizeof *r * n);
    f = fopen(p, "rb");                         /* stdio: read and open are the recorder's own in this program */
    if (f) { if (fread(r, sizeof *r, n, f)) {} fclose(f); }
}

static int hcount(const char *name, int kind, int node)   /* records of that kind (and node, or -1) */
{
    char p[256];
    struct rec r;
    FILE *f;
    int n = 0;
    snprintf(p, sizeof p, "%s/%s", HIST_DIR, name);
    f = fopen(p, "rb");
    if (!f) return -1;
    while (fread(&r, sizeof r, 1, f) == 1)
        if (r.kind == kind && (node < 0 || r.node == node)) n++;
    fclose(f);
    return n;
}

static void hput(const char *path, const char *text)
{
    FILE *f = fopen(path, "w");
    if (f) { fputs(text, f); fclose(f); }
}

static void marks(int n)                        /* n ball-start marks: 16 bytes each in the file */
{
    int i;
    for (i = 0; i < n; i++) pad_rec_event(0x60, 3, (unsigned)i, 0, 0);
}

int main(void)
{
    u8 f[64], r[64], bits[8] = { 0 };
    u32 n;
    const struct rec *x;

    setvbuf(stdout, 0, _IONBF, 0);                /* every line out before anything can crash */

    /* a board identifies itself: it is now known */
    {
        u8 id[11] = { 1, 2, 3, 4, 5, 6, 7, 8, 100, 0, 0 }, key = 0x7f;
        n = frame(f, 8, 0xfe, &key, 1, 13);
        test_tx(10, f, n);
        test_rx(r, reply(r, id, 11, 0));
        test_due(10, 0);
        CHECK("an identity answer is kept as a REPLY", count(0x32, 8, 0xfe | 13 << 8) == 1);
    }

    /* the switch scan: first a snapshot, then one record per bit that moved */
    test_clear();
    bits[3] = 0x02;
    scan(20, 8, bits, 0, 0);
    CHECK("a board's first scan is a SWSTATE", count(0x11, 8, -1) == 1 && find(0x11, 8, -1)->a == 0x02000000u);
    bits[3] = 0x00;
    bits[0] = 0x81;
    scan(30, 8, bits, 0, 0);
    CHECK("three bits moved: three SWITCH records", count(0x10, 8, -1) == 3);
    x = find(0x10, 8, 25);
    CHECK("bit 25 (byte 3 bit 1) opened", x && x->a == 0 && x->ms == 30);
    x = find(0x10, 8, 7);
    CHECK("bit 7 closed", x && x->a == 1);
    test_clear();
    scan(40, 8, bits, 0, 0);
    CHECK("the same scan again: nothing", count(0x10, -1, -1) == 0);

    /* the keyed scan (the request's 4th byte the key, each reply byte XORed with it rotated) */
    {
        u8 b9[8] = { 0x10, 0, 0, 0, 0, 0, 0, 0x40 };
        u8 idn[11] = { 0 }, key = 0x7e;
        n = frame(f, 9, 0xfe, &key, 1, 13);
        test_tx(41, f, n);
        test_rx(r, reply(r, idn, 11, 0));
        scan(42, 9, b9, 1, 0xa5);
        test_clear();
        b9[7] = 0;
        scan(50, 9, b9, 1, 0x3c);
        x = find(0x10, 9, -1);
        CHECK("a keyed scan decodes: bit 62 opened, nothing else", count(0x10, 9, -1) == 1 && x && x->id == 62 && x->a == 0);
    }

    /* coils: every command, none held back */
    test_clear();
    {
        u8 coil[14] = { 0x88, 0x0b, 0x40, 0x03, 0xff, 0x00, 0x00, 0xff, 0x00, 0x00, 0x00, 0x00, 0x2c, 0x00 };
        u8 idx = 3;
        test_tx(60, coil, 14);
        x = find(0x20, 8, 3);
        CHECK("the left slingshot fires (ball search frame)", x && (x->a & 0xff) == 1 && (x->a >> 8 & 0xff) == 0xff
                                                               && (x->a >> 16 & 0xff) == 0xff);
        n = frame(f, 8, 0x4d, &idx, 1, 0);
        test_tx(61, f, n);
        x = find(0x20, 8, 3);
        CHECK("and is turned off", count(0x20, 8, 3) == 2);
        test_tx(62, coil, 7);                  /* one frame in two writes */
        test_tx(62, coil + 7, 7);
        CHECK("a frame in two writes is one fire", count(0x20, 8, 3) == 3);
    }

    /* PAD-1802: the totals for the health numbers - board 9's coil 5 fires three times, board 8's coil 3 twice */
    {
        u8 pl[9] = { 0x05, 0xff, 0x00, 0x00, 0xff, 0x00, 0x00, 0x00, 0x00 };
        struct pad_rec_counts c, small;
        int i;
        for (i = 0; i < 3; i++) {
            n = frame(f, 9, 0x40, pl, 9, 0);
            test_tx(70 + i, f, n);
        }
        memset(&c, 0, sizeof c);
        c.size = sizeof c;
        CHECK("the counts fill the whole struct", pad_rec_counts(&c) == sizeof c);
        CHECK("five fires and one off counted", c.fires == 5 && c.rules == 0 && c.offs == 1);
        CHECK("four switch edges counted (3 on board 8, 1 on board 9)", c.edges == 4);
        CHECK("no faults yet", c.faults == 0);
        CHECK("the busiest coils, busiest first", c.ntop == 2 && c.top_id[0] == (9u << 8 | 5) && c.top_n[0] == 3
                                                   && c.top_id[1] == (8u << 8 | 3) && c.top_n[1] == 2);
        memset(&small, 0xee, sizeof small);
        small.size = 12;                       /* an older caller that knows only the first fields */
        CHECK("an older caller gets only what it asked for", pad_rec_counts(&small) == 12 && small.fires == 5
                                                               && small.rules == 0 && small.offs == 0xeeeeeeeeu);
    }
    {
        char st[1024] = { 0 };
        test_status(st);
        CHECK("the status file has the coil totals", strstr(st, "\ncoil_fires 5\ncoil_rules 0\ncoil_offs 1\n") != 0);
        CHECK("and the switch edges and faults", strstr(st, "\nswitch_edges 4\nfaults 0\nretries 0\n") != 0);
        CHECK("and the busiest coils, as the health line has them", strstr(st, "\ncoil_top 9.5:3,8.3:2\n") != 0);
    }

    /* faults: a known board that does not answer, the retry, the answer again */
    test_clear();
    scan(100, 8, bits, 0, 0);
    n = frame(f, 8, 0x11, 0, 0, 12);
    test_tx(110, f, n);                        /* no answer */
    test_tx(120, f, n);                        /* the game asks again */
    x = find(0x40, 8, 0x11);
    CHECK("no answer from board 8", x && x->a == 1 && x->b == (12u << 16));
    CHECK("the same request again is a retry", count(0x40, 8, -1) == 2);
    {
        u8 pl[10] = { 0 };
        test_rx(r, reply(r, pl, 10, 0));
        CHECK("board 8 answers again", count(0x40, 8, -1) == 3);
    }
    test_clear();
    test_tx(130, f, n);
    {
        u8 pl[10] = { 0 };
        n = reply(r, pl, 10, 0);
        r[10] ^= 1;
        test_rx(r, n);
        x = find(0x40, 8, 0x11);
        CHECK("a bad checksum is a fault", x && x->a == 3);
        test_tx(140, f, frame(f, 8, 0x11, 0, 0, 12));
        n = reply(r, pl, 10, 0x04);
        test_rx(r, n);
        CHECK("an error status is a fault", count(0x40, 8, -1) >= 2);
    }
    test_clear();
    n = frame(f, 33, 0xfe, 0, 0, 13);
    test_tx(150, f, n);
    test_tx(160, f, n);
    test_done();
    CHECK("a board that was never there is not a fault", count(0x40, -1, -1) == 0);
    {
        struct pad_rec_counts c;
        memset(&c, 0, sizeof c);
        c.size = sizeof c;
        pad_rec_counts(&c);
        CHECK("the board faults are counted: no answer, bad checksum, error status (PAD-1802)", c.faults == 3);
        CHECK("and the game's two retries on their own", c.retries == 2);
    }

    /* lamps: changes only, at most one per 100 ms per lamp, the latest always written */
    test_clear();
    {
        unsigned i;
        u8 pl[3];
        test_due(199, 1);
        test_clear();
        for (i = 0; i < 5; i++) {
            pl[0] = 44; pl[1] = 0x0f; pl[2] = (u8)(i * 10);
            test_tx(200 + i * 10, f, frame(f, 9, 0x97, pl, 3, 0));
            test_due(200 + i * 10, 0);
        }
        CHECK("five changes in 50 ms: one written now", count(0x30, 9, 0x97 | 8 << 8) == 1);
        test_tx(260, f, frame(f, 9, 0x97, pl, 3, 0));
        test_due(260, 0);
        CHECK("the same frame again is no change", count(0x30, 9, -1) == 1);
        test_due(305, 0);
        CHECK("100 ms on: the latest is written", count(0x30, 9, -1) == 2);
        x = find(0x30, 9, -1);
        {
            const struct rec *all;
            u32 k = test_recs((const void **)&all), j;
            const struct rec *last = 0;
            for (j = 0; j < k; j++) if (all[j].kind == 0x30) last = &all[j];
            CHECK("the written frame is the last one (value 40 at its 6th byte)",
                  last && last + 1 < all + k && last[1].kind == 0x31 && ((const u8 *)&last[1])[6] == 40);
        }
        pl[0] = 45;
        test_tx(306, f, frame(f, 9, 0x97, pl, 3, 0));
        test_due(306, 0);
        CHECK("another lamp has its own rate", count(0x30, 9, -1) == 3);
    }

    /* the status poll: a counter that moves every poll is not kept; lost frames are a fault */
    test_clear();
    {
        u8 st[8] = { 1, 0, 0, 0, 0, 0, 0, 0 };
        test_tx(400, f, frame(f, 8, 0xff, 0, 0, 10));
        test_rx(r, reply(r, st, 8, 0));
        test_done();
        test_due(400, 1);
        test_clear();                          /* board 8 faulted above: its "answered again" is not this check's */
        st[0] = 2;
        test_tx(1400, f, frame(f, 8, 0xff, 0, 0, 10));
        test_rx(r, reply(r, st, 8, 0));
        test_done();
        test_due(2000, 1);
        CHECK("a healthy status poll writes nothing", count(0x32, 8, -1) == 0 && count(0x40, 8, -1) == 0);
        st[7] = 0x80;
        test_tx(2400, f, frame(f, 8, 0xff, 0, 0, 10));
        test_rx(r, reply(r, st, 8, 0));
        test_done();
        x = find(0x40, 8, 0xff);
        CHECK("a status saying frames were lost is a fault", x && x->a == 7 && x->b == 0x80000000u);
    }

    {   /* PAD-1796: Spike 3, the same boards through the bridge, and the cabinet inputs on the SPI chain */
        u8 o[600], o2[600], rp[16], key = 0, sw[8] = { 0 };
        u32 n, n2;
        const struct rec *x3;
        test_clear();
        /* two switch scans out at once (ids 5 and 6), answered in the other order */
        n = frame(f, 12, 0x11, &key, 1, 10);
        n = bnode(o, 5, f);
        test_s3(3000, o, n, 1);
        n = frame(f, 13, 0x11, &key, 1, 10);
        n2 = bnode(o2, 6, f);
        test_s3(3001, o2, n2, 1);
        n = bframe(o, 0x41, 6, rp, reply(rp, sw, 8, 0));
        test_s3(3002, o, n, 0);
        sw[1] = 0x04;
        n = bframe(o, 0x41, 5, rp, reply(rp, sw, 8, 0));
        test_s3(3003, o, n, 0);
        CHECK("s3: each scan's answer goes with its own request (by id)",
              count(0x11, 12, -1) == 1 && count(0x11, 13, -1) == 1 && find(0x11, 12, -1)->a == 0x0400u
              && find(0x11, 13, -1)->a == 0);
        n = frame(f, 12, 0x11, &key, 1, 10);
        n = bnode(o, 7, f);
        test_s3(3020, o, n, 1);
        sw[1] = 0x00; sw[2] = 0x02;            /* bit 10 opens, bit 17 closes */
        n = bframe(o, 0x41, 7, rp, reply(rp, sw, 8, 0));
        test_s3(3021, o, n, 0);
        CHECK("s3: a switch edge through the bridge", count(0x10, 12, 10) == 1 && count(0x10, 12, 17) == 1
              && find(0x10, 12, 17)->a == 1 && find(0x10, 12, 10)->a == 0);
        {   /* a coil fire wants no answer: it is the coil at once; index 0x36 masks to 0x02, sent escaped (1b 82) */
            u8 pl[9] = { 0x36, 0xff, 0x14, 0x00, 0x30, 0x00, 0x00, 0x00, 0x00 };
            n = frame(f, 12, 0x40, pl, 9, 0);
            n = bnode(o, 8, f);
            test_s3(3030, o, n, 1);
            x3 = find(0x20, 12, 0x36);
            CHECK("s3: the coil's frame went out with an escape in it", memchr(o + 1, 0x1b, n - 2) != 0);
            CHECK("s3: a coil fire, escaped bytes and all", x3 && (x3->a & 0xff) == 1 && (x3->a >> 8 & 0xff) == 0xff);
        }
        {   /* bytes split anywhere, a frame across two reads */
            u8 pl[1] = { 0x05 };
            n = frame(f, 12, 0x4d, pl, 1, 0);
            n = bnode(o, 9, f);
            test_s3(3040, o, 3, 1);
            test_s3(3041, o + 3, n - 3, 1);
            CHECK("s3: a frame that came in two pieces", count(0x20, 12, 5) == 1);
        }
        /* the board stops answering: the bridge says so (status 0x04, the rest 0x55) */
        n = frame(f, 12, 0x11, &key, 1, 10);
        n = bnode(o, 10, f);
        test_s3(3050, o, n, 1);
        memset(rp, 0x55, 9); rp[9] = 0x04;
        n = bframe(o, 0x41, 10, rp, 10);
        test_s3(3051, o, n, 0);
        x3 = find(0x40, 12, 0x11);
        CHECK("s3: the bridge's timeout is the board not answering", x3 && x3->a == 1);
        /* or nothing comes back at all: after a second it is no answer too */
        test_clear();
        n = frame(f, 13, 0x11, &key, 1, 10);
        n = bnode(o, 11, f);
        test_s3(3100, o, n, 1);
        rp[0] = 1;
        n = bframe(o, 0x20, 12, rp, 1);       /* any later bridge traffic moves its clock on */
        test_s3(4200, o, n, 1);
        test_s3_age();
        x3 = find(0x40, 13, 0x11);
        CHECK("s3: an exchange with no answer within a second is no answer", x3 && x3->a == 1);
        {   /* a frame whose sum is wrong is the bridge's fault, node 0xff */
            n = bframe(o, 0x29, 1, rp, 1);
            o[n - 2] ^= 0x10;
            test_s3(4300, o, n, 0);
            CHECK("s3: a bridge frame with a bad sum is a fault", count(0x40, 0xff, 0x29) == 1);
        }
        {   /* the bridge's own commands (strip lamps): state changes of node 0xff */
            u8 led[6] = { 1, 2, 9, 9, 9, 9 };
            test_due(4400, 1);
            test_clear();
            n = bframe(o, 0x29, 2, led, 6);
            test_s3(4400, o, n, 1);
            test_due(4401, 1);
            CHECK("s3: the bridge's own commands are kept as frames", count(0x30, 0xff, 0x29 | 6 << 8) == 1);
        }
        {   /* the SPI inputs, active low: the first read is the state, then a change is an edge, 1 = pressed */
            u8 spi[8] = { 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff };
            test_clear();
            test_spi(5000, spi, 8);
            spi[1] = 0x7f;                     /* bit 15, the coin door interlock, pressed */
            test_spi(5010, spi, 8);
            spi[1] = 0xff;
            test_spi(5020, spi, 8);
            CHECK("s3: the SPI inputs, first as a state", count(0x11, 0x40, -1) == 1 && find(0x11, 0x40, -1)->a == 0);
            CHECK("s3: an SPI button down and up", count(0x10, 0x40, 15) == 2 && find(0x10, 0x40, 15)->a == 1);
        }
    }

    {   /* PAD-1791: the live stream for the Machine health page */
        int rd, i;
        const struct rec *y;
        test_live_block_pipe();
        unlink(LIVE_PATH);
        test_live(1000, 1);
        CHECK("live: with no FIFO nothing opens", !test_live_open());
        if (mkfifo(LIVE_PATH, 0600) != 0) printf("(mkfifo %s failed)\n", LIVE_PATH);
        test_live(1000, 1);
        CHECK("live: a FIFO nobody reads is not opened", !test_live_open());
        memset(bits, 0, sizeof bits);
        bits[0] = 0x81;                           /* board 8 answers again, with bits 0 and 7 closed */
        scan(990, 8, bits, 0, 0);
        rd = open(LIVE_PATH, O_RDONLY | O_NONBLOCK);
        test_live(1010, 0);
        CHECK("live: it is looked for only when asked to look", !test_live_open());
        test_live(1020, 1);
        CHECK("live: a FIFO with a reader is opened", test_live_open());
        live_read(rd);
        CHECK("live: the hello starts with a session header", nlv > 0 && lv[0].kind == 0x01 && lv[0].a == 0x52444150u);
        y = lv_find(0x72, 0, 1);
        CHECK("live: the hello says where the counts run from", y && y->b == 0);
        y = lv_find(0x42, 8, -1);
        CHECK("live: board 8 is said to answer", y && (y->a & 1) && (y->a & 4));
        y = lv_find(0x11, 8, -1);
        CHECK("live: board 8's switches as they are now (bits 0 and 7 closed)", y && y->a == 0x81u && y->b == 0);
        y = lv_find(0x12, 8, 7);
        CHECK("live: switch 8/7's count and its last edge", y && (y->a >> 16) >= 1 && y->b == 990);
        y = lv_find(0x21, 8, 3);
        CHECK("live: coil 8/3's fires so far", y && y->a >= 2);
        bits[2] = 0x10;
        scan(1030, 8, bits, 0, 0);
        test_live(1030, 0);
        live_read(rd);
        y = lv_find(0x10, 8, 20);
        CHECK("live: a new switch edge comes through by itself", nlv == 1 && y && y->a == 1 && y->ms == 1030);
        test_live(1040, 0);
        live_read(rd);
        CHECK("live: nothing new, nothing sent", nlv == 0);
        test_live(1050, 1);
        live_read(rd);
        y = lv_find(0x72, 0, 3);
        CHECK("live: twice a second it says it is still there", nlv == 1 && y && y->ms == 1050);
        /* the reader falls behind: nothing waits, what did not fit is counted */
        for (i = 0; i < 6000; i++) { bits[2] ^= 0x01; scan(1100 + (u32)i, 8, bits, 0, 0); }
        test_live(8000, 0);
        CHECK("live: a full pipe keeps the stream open", test_live_open());
        live_read(rd);
        test_live(8010, 0);
        live_read(rd);
        y = lv_find(0x72, 0, 2);
        CHECK("live: and says how many records were left out", y && y->a > 0);
        close(rd);
        bits[2] = 0;
        scan(8020, 8, bits, 0, 0);
        test_live(8020, 0);
        CHECK("live: the reader gone, the stream closes (no signal)", !test_live_open());
        /* a game start counts anew */
        test_mark(1, 9000);
        rd = open(LIVE_PATH, O_RDONLY | O_NONBLOCK);
        test_live(9010, 1);
        live_read(rd);
        y = lv_find(0x72, 0, 1);
        CHECK("live: after a game start the counts run from it", y && y->a == 9000 && y->b == 1);
        CHECK("live: and start from nothing", lv_count(0x12, -1, -1) == 0 && lv_count(0x21, -1, -1) == 0);
        close(rd);
        unlink(LIVE_PATH);
        test_live(9020, 1);
        CHECK("live: a quiet stream finds its reader gone too", !test_live_open());
        { struct stat sb; CHECK("live: nothing is left in place of the FIFO", stat(LIVE_PATH, &sb) != 0 && errno == ENOENT); }
    }

    {   /* PAD-1788's crash records, now the recorder's: a crash, then a start after it with a hang and an exit */
        int st;
        pid_t pid;
        if (system("rm -rf " CR_DIR) != 0) printf("(could not clear %s)\n", CR_DIR);
        if ((pid = fork()) == 0) {
            int i;
            test_crash_arm();
            for (i = 0; i < 5; i++) { test_beat(); nap_ms(20); }
            *(volatile int *)0 = 1;               /* the crash */
            _exit(0);
        }
        waitpid(pid, &st, 0);
        CHECK("the crash goes on to the default action (the game dies of it)", WIFSIGNALED(st) && WTERMSIG(st) == SIGSEGV);
        CHECK("a crash record is written", strstr(slurp("crash-00.txt"), "summary: SIGSEGV (a bad memory address)") != 0);
        CHECK("it says whose code and the calls", strstr(slurp("crash-00.txt"), "\nwhose: ") && strstr(slurp("crash-00.txt"), "\ncalls (return"));
        {
            char want[40];
            snprintf(want, sizeof want, ", address 0x%0*x", (int)sizeof(long) * 2, 0);
            CHECK("the fault address is read from this arch's registers", strstr(slurp("crash-00.txt"), want) != 0);
            {
                const char *pc = strstr(slurp("crash-00.txt"), "\npc: 0x");
                const char *nl = pc ? strchr(pc + 1, '\n') : 0, *tr = pc ? strstr(pc, "t_rec") : 0;
                CHECK("pc is in the program that crashed", pc && tr && nl && tr < nl);
            }
            CHECK("and the calls found on its stack",
                  strstr(slurp("crash-00.txt"), "calls (return addresses found on the stack, newest first):\n  0x") != 0);
        }
        CHECK("without the mode library it says so", strstr(slurp("crash-00.txt"), "runtime: none of PAD's modes in this game") != 0);
        CHECK("the run is marked crashed", strstr(slurp("run"), "state crashed 1") != 0);
        CHECK("the counts say one start and one crash", strstr(slurp("counts"), "starts 1\ncrashes 1\n") != 0);
        if ((pid = fork()) == 0) {
            int i;
            test_crash_arm();
            for (i = 0; i < 10; i++) { test_beat(); nap_ms(30); }
            nap_ms(CR_HANG_MS + 900);              /* the heartbeat stops: a hang */
            for (i = 0; i < 20; i++) { test_beat(); nap_ms(30); }
            exit(3);
        }
        waitpid(pid, &st, 0);
        CHECK("the next start says it followed a crash", strstr(slurp("starts.log"), "start 2: restarted after a crash (crash 1)") != 0);
        CHECK("the hang is marked, from the boards' heartbeat", strstr(slurp("hangs.log"), "== hang 1") && strstr(slurp("hangs.log"), "has not talked to its boards for"));
        CHECK("and when the game went on", strstr(slurp("hangs.log"), "== the game went on after") != 0);
        CHECK("the game's exit code is kept", WIFEXITED(st) && WEXITSTATUS(st) == 3 && strstr(slurp("run"), "state exited 3") != 0);
        if (!(WIFEXITED(st) && WEXITSTATUS(st) == 3)) printf("     (status %#x; run: %s)\n", st, slurp("run"));
        CHECK("the counts say two starts and one hang", strstr(slurp("counts"), "starts 2\ncrashes 1\nhangs 1\n") != 0);
    }

    {   /* PAD-2178: a game the kernel stopped for want of memory (SIGKILL, no crash record) is named so */
        int st, fd[2];
        pid_t a = 0, b = 0, c;
        char kl[1400], ch;
        #define T_ARMED_KILLED(pid) do { if (pipe(fd) != 0) break; if ((pid = fork()) == 0) { test_crash_arm(); \
            if (write(fd[1], "x", 1) != 1) {} for (;;) nap_ms(50); } \
            if (read(fd[0], &ch, 1) != 1) {} kill(pid, SIGKILL); waitpid(pid, &st, 0); close(fd[0]); close(fd[1]); } while (0)
        T_ARMED_KILLED(a);
        snprintf(kl, sizeof kl, "<4>[  100.000000] game invoked oom-killer: gfp_mask=0x201da, order=0, oom_score_adj=0\n"
                 "<3>[  100.100000] Killed process %d (game) total-vm:700000kB, anon-rss:300000kB, file-rss:150000kB\n",
                 (int)a + 50000);
        hput(CR_KLOG_FILE, kl);
        T_ARMED_KILLED(b);
        CHECK("oom: a kill of another process is not the game's",
              strstr(slurp("starts.log"), "stopped from outside (no crash record)") != 0 && !strstr(slurp("starts.log"), "out of memory"));
        snprintf(kl, sizeof kl, "<4>[  200.000000] old invoked oom-killer: gfp_mask=0x201da, order=0, oom_score_adj=0\n"
                 "<3>[  200.100000] Killed process %d (old) total-vm:1kB, anon-rss:1kB, file-rss:1kB\n"
                 "<6>[  250.000000] something else\n"
                 "<4>[  300.000000] game invoked oom-killer: gfp_mask=0x201da, order=0, oom_score_adj=0\n"
                 "<4>[  300.000100] active_anon:80000 inactive_anon:100 isolated_anon:0 mlocked:30000\n"
                 "<3>[  300.000200] Out of memory: Kill process %d (game) score 600 or sacrifice child\n"
                 "<3>[  300.100000] Killed process %d (game) total-vm:900000kB, anon-rss:409600kB, file-rss:153600kB\n"
                 "<6>[  301.000000] later line\n", (int)b + 50000, (int)b, (int)b);
        hput(CR_KLOG_FILE, kl);
        if ((c = fork()) == 0) { test_crash_arm(); exit(0); }
        waitpid(c, &st, 0);
        CHECK("oom: the start after the kill says the machine ran out of memory, and what the game held",
              strstr(slurp("starts.log"), "restarted after the machine ran out of memory and the system stopped the game "
                     "(it held 550 MB: 400 MB of its own and 150 MB of its files)") != 0);
        CHECK("oom: the kernel's report is kept, from its newest start to the kill",
              strstr(slurp("oom.txt"), "was stopped by the kernel because the machine ran out of memory")
              && strstr(slurp("oom.txt"), "game invoked oom-killer") && strstr(slurp("oom.txt"), "mlocked:30000")
              && strstr(slurp("oom.txt"), "anon-rss:409600kB") && !strstr(slurp("oom.txt"), "old invoked")
              && !strstr(slurp("oom.txt"), "later line"));
        unlink(CR_KLOG_FILE);
        #undef T_ARMED_KILLED
    }

    /* ---- PAD-1790: the history, one file a game ---- */
    {
        struct rec r[8];
        int k, at;
        u8 sw[8] = { 0x55, 0, 0, 0, 0, 0, 0, 0x80 };
        char crashname[64];
        int n;
        if (system("rm -rf " HIST_DIR " " OLD_FILE " " OLD_FILE ".1; mkdir -p " HIST_DIR) != 0) {}
        hput(OLD_FILE ".1", "old one");
        hput(OLD_FILE, "old two");
        hput(HIST_DIR "/1700000000-000.part", "a game the power cut off");
        test_swbits(9, sw);
        test_hist_start();
        CHECK("the old two files move into the history, oldest first",
              hlist(".rec") == 2 && strcmp(hnames[0], "0000000001-000.rec") == 0 && hsize("0000000002-000.rec") == 7);
        CHECK("a file left unfinished is marked cut", hlist(".cut") == 1 && strcmp(hnames[0], "1700000000-000.cut") == 0);
        CHECK("nothing is written before there are records", hlist(".part") == 0);
        test_clear();
        marks(4);
        test_cycle();
        n = hlist(".part");
        hread(hnames[0], r, 8);
        CHECK("the first records start the run's file", n == 1 && r[0].kind == 0x01 && r[0].a == 0x52444150u);
        for (k = 1, at = 0; k < 8 && r[k].kind == 0x11; k++) if (r[k].node == 9) at = k;
        CHECK("its top holds each board's switches", r[1].kind == 0x11 && at && r[at].a == 0x55u && r[at].b == 0x80000000u);
        CHECK("then the records", hcount(hnames[0], 0x60, 3) == 4);
        pad_rec_event(0x60, 1, 0, 0, 0);       /* a game starts */
        marks(2);
        test_cycle();
        CHECK("a game start ends the file before it", hlist(".rec") == 3 && hcount(hnames[2], 0x60, -1) == 4);
        n = hlist(".part");
        hread(hnames[0], r, 8);
        for (k = 1; k < 8 && r[k].kind == 0x11; k++) {}
        CHECK("and the game has a file of its own", n == 1 && r[0].kind == 0x03 && r[1].kind == 0x11 && k < 8 && r[k].kind == 0x60 && r[k].node == 1);
        hput(HIST_DIR "/off", "");
        marks(5);
        test_cycle();
        CHECK("recording off: nothing is written, and it says so",
              hcount(hnames[0], 0x60, 3) == 2 && test_hist_state() == 1 && test_hist_skipped() >= 5);
        unlink(HIST_DIR "/off");
        unlink(HIST_DIR "/0000000001-000.rec");   /* the app wipes the history while the game runs */
        unlink(HIST_DIR "/0000000002-000.rec");
        unlink(HIST_DIR "/1700000000-000.cut");
        { char p[256]; snprintf(p, sizeof p, "%s/%s", HIST_DIR, hnames[0]); unlink(p); }
        marks(1);
        test_cycle();
        n = hlist(".part");
        hread(hnames[0], r, 1);
        CHECK("after a wipe the next write starts a whole file again",
              test_hist_state() == 0 && n == 1 && r[0].kind == 0x03 && hcount(hnames[0], 0x60, -1) == 1);
        test_end("crash");
        CHECK("a crash ends the file as a crash", hlist(".crash") == 1 && hlist(".part") == 0);
        strcpy(crashname, hnames[0]);
        /* the budget: 3 KB in the folder's budget file; each game below is just under 1 KB */
        hput(HIST_DIR "/budget", "3");
        for (n = 0; n < 6; n++) {
            pad_rec_event(0x60, 1, 0, 0, 0);
            marks(50);
            test_cycle();
            nap_ms(1100);                      /* a new second: a new name */
        }
        n = hlist(".rec");
        CHECK("over the budget the oldest games go", n == 2);
        CHECK("the crash game is kept longest", hlist(".crash") == 1 && strcmp(hnames[0], crashname) == 0);
        unlink(HIST_DIR "/budget");
        /* a very long game goes on in a fresh file past CAP (the test build's CAP is small) */
        pad_rec_event(0x60, 1, 0, 0, 0);
        test_cycle();
        n = hlist(".rec");
        marks(CAP / 16 + 4);
        test_cycle();
        marks(2);
        test_cycle();
        CHECK("past the cap the game goes on in a fresh file", hlist(".rec") == n + 1 && hlist(".part") == 1);
        hread(hnames[0], r, 1);
        CHECK("which starts with the session again", r[0].kind == 0x03);
        /* the service menu's Clear: the runtime leaves a wipe file, the recorder empties the folder */
        hput(HIST_DIR "/wipe", "");
        marks(3);
        test_cycle();
        n = hlist(".part");
        hread(hnames[0], r, 1);
        CHECK("a wipe file takes every game and is gone itself",
              hlist(".rec") == 0 && hlist(".crash") == 0 && access(HIST_DIR "/wipe", 0) != 0);
        CHECK("and the game being played starts its file again, whole",
              n == 1 && r[0].kind == 0x03 && hcount(hnames[0], 0x60, 3) == 3);
    }

    printf(fails ? "%d FAILED\n" : "all passed\n", fails);
    return fails != 0;
}
