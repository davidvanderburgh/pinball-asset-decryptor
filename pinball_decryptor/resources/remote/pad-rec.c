/* pad-rec.c - the machine's flight recorder for a real Spike 2 machine (PAD-1787).
 *
 * Preloaded into the game, FIRST in its preload list, on every card PAD sets up with remote access or modes. The
 * game drives every switch, coil, lamp and motor over one serial line, /dev/ttymxc1 (the node bus). This wraps
 * open/read/write/close, lets the real call happen, and only THEN copies the bytes that went out or came back into
 * a RAM ring. A copy is a try-lock and a memcpy: when anything else holds the ring the bytes are counted as lost,
 * never waited for. Nothing the game sends is held back, changed or delayed (the Godzilla magnet stayed on once
 * when a display frame was held back; this only copies).
 *
 * A thread of its own, at the lowest priority the kernel has (SCHED_IDLE), reads the ring every 20 ms, decodes the
 * frames and keeps events in RAM: switch edges (from the boards' 0x11 scan replies), every coil command, every
 * board fault (no answer, short answer, bad checksum, error status, a retry), and every other frame the game sends
 * or reads back (lamps, motors, board status), the last of these as state changes only and at a capped rate. The
 * events go to FILE at each ball's and game's end (when PAD's mode runtime says so), when the RAM buffer is three
 * quarters full, and at least once a minute; past CAP the file moves to FILE.1. /run/pad-rec.now says what it has
 * done so far (text, rewritten at each write). A file FLUSH_PATH asks for a write now: the recorder removes it and
 * writes within a second (Grab logs does this, so it brings back the game up to that moment).
 *
 * THE FORMAT, version 1. A file is a run of 16-byte records, little endian:
 *     u32 ms   (since the game opened the bus: on the emulator the game's own clock)
 *     u8  kind, u8 node, u16 id, u32 a, u32 b
 * Every file starts with a SESSION record (or SESSION_CONT, when a game's records went on into a fresh file).
 * pinball_decryptor/core/flight_record.py reads it, names the switches and coils from the game's image, and is the
 * reference for what each kind means; the kinds are listed below.
 *
 * PAD's mode runtime, when it finds pad_rec_version() in the game, sends the game's own marks through
 * pad_rec_event() / pad_rec_text(): a game's start and end, each ball's end with the scores, the game's switch ids,
 * the modes. Without the runtime the record holds the bus alone, which is the point on a card with remote access
 * but none of our modes.
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef unsigned long ulong;

#ifndef FILE_PATH
#define FILE_PATH "/dump/pad_flight"
#endif
#ifndef STATUS_PATH
#define STATUS_PATH "/run/pad-rec.now"
#endif
#ifndef FLUSH_PATH
#define FLUSH_PATH "/run/pad-rec.flush"           /* there = write everything now (Grab logs makes it); then gone */
#endif
#ifndef CAP
#define CAP (4u << 20)                        /* bytes a file may reach before it moves to .1 */
#endif

#define FORMAT 1u
#define MAGIC 0x52444150u                     /* "PADR" */

/* ---- record kinds ---- */
#define K_SESSION 0x01      /* node=format, id=16, a=MAGIC, b=unix time at the start */
#define K_TEXT 0x02         /* node=tag, id=part, a,b=8 characters (NUL padded); parts of one tag join up */
#define K_SESSION_CONT 0x03 /* as SESSION: the same game, carried on in a fresh file */
#define K_SWITCH 0x10       /* node, id=bit 0..63, a=the bit's new level (0/1) */
#define K_SWSTATE 0x11      /* node, a=bits 0..31, b=bits 32..63: a board's switches as first seen */
#define K_COIL 0x20         /* node, id=coil index, a=what | pulse power<<8 | hold power<<16, b=pulse | hold<<16 */
#define K_OUT 0x30          /* node, id=cmd | len<<8, a=crc32 of the frame, b=its first 4 bytes; DATA follows */
#define K_DATA 0x31         /* 15 bytes of the frame before it: bytes 0..3 and 5..15 of the record */
#define K_REPLY 0x32        /* as OUT, for what a board answered (not the switch scan); DATA follows */
#define K_FAULT 0x40        /* node, id=cmd, a=fault, b=detail (got | wanted<<16, or the status byte) */
#define K_FAULTS 0x41       /* node, id=fault, a=how many more were not written one by one, in the last minute */
#define K_MARK 0x60         /* from the mode runtime: node=mark, id, a, b (flight_record.py MARKS) */
#define K_SCORE 0x61        /* node=player, a=low 32 bits, b=high 32 bits */
#define K_SWMAP 0x62        /* node=board, id=the game's switch id, a=bit | flags<<8 */
#define K_SWID 0x63         /* id=the game's switch id, a=1 closed / 0 open (the runtime's own edge) */
#define K_STATS 0x70        /* id=what (STAT_*), a, b */
#define K_CENSUS 0x71       /* node, id=cmd, a=frames, b=bytes since the last census */

#define C_FIRE 1u           /* K_COIL a & 0xff */
#define C_RULE 2u
#define C_OFF 3u

#define F_NOANSWER 1u
#define F_SHORT 2u
#define F_CHECKSUM 3u
#define F_STATUS 4u
#define F_RETRY 5u
#define F_BACK 6u           /* a board that had faulted answered again */
#define F_LOST 7u           /* the board's status poll says it lost frames (b: its status word B) */
#define LOST_BITS 0x8010211fu  /* word B's fault bits, as the game's own check (hwshim, PAD-249) */

#define STAT_LOST 1u        /* a=bytes lost from the ring (it was full or busy), b=records dropped (RAM full) */
#define STAT_COST 2u        /* a=us spent copying in the game's calls, b=us of the recorder thread's CPU */
#define STAT_WRITTEN 3u     /* a=bytes written to the card this session, b=writes */
#define STAT_THROTTLED 4u   /* a=frame changes not written one by one (the rate cap), b=bus bytes seen */

/* ---- the C library, reached without any header (the game's own libraries serve every call) ---- */
extern void *dlsym(void *, const char *);
extern int clock_gettime(int, void *);
extern int nanosleep(const void *, void *);
extern int rename(const char *, const char *);
extern long readlink(const char *, char *, ulong);
extern int getrusage(int, void *);
extern int pthread_create(ulong *, const void *, void *(*)(void *), void *);
extern long syscall(long, ...);
extern int *__errno_location(void);

#define RTLD_NEXT ((void *)-1l)
#define O_WRONLY 01
#define O_CREAT 0100
#define O_TRUNC 01000
#define O_APPEND 02000
#define O_CLOEXEC 02000000

typedef int (*open_fn)(const char *, int, ...);
typedef long (*rw_fn)(int, void *, ulong);
typedef long (*wr_fn)(int, const void *, ulong);
typedef int (*close_fn)(int);
typedef long (*lseek_fn)(int, long, int);
static open_fn real_open, real_open64;
static rw_fn real_read;
static wr_fn real_write;
static close_fn real_close;
static lseek_fn real_lseek;

static void resolve(void)
{
    if (real_write) return;
    real_open = (open_fn)dlsym(RTLD_NEXT, "open");
    real_open64 = (open_fn)dlsym(RTLD_NEXT, "open64");
    real_read = (rw_fn)dlsym(RTLD_NEXT, "read");
    real_close = (close_fn)dlsym(RTLD_NEXT, "close");
    real_lseek = (lseek_fn)dlsym(RTLD_NEXT, "lseek");
    __sync_synchronize();
    real_write = (wr_fn)dlsym(RTLD_NEXT, "write");
}

struct ts { long sec; long nsec; };
static u32 t0_set;
static struct ts t0;

static u32 clock_us(int clk)
{
    struct ts t;
    clock_gettime(clk, &t);
    return (u32)((u64)t.sec * 1000000u + (u64)(t.nsec / 1000));
}

static u32 now_ms(void)                       /* since the bus opened (the game's clock on the emulator) */
{
    struct ts t;
    long s, ns;
    clock_gettime(1 /* CLOCK_MONOTONIC */, &t);
    if (!t0_set) return 0;
    s = t.sec - t0.sec;
    ns = t.nsec - t0.nsec;
    return (u32)(s * 1000 + ns / 1000000);
}

static void mem_copy(void *d, const void *s, ulong n)
{
    u8 *a = d;
    const u8 *b = s;
    while (n--) *a++ = *b++;
}

static void mem_zero(void *d, ulong n)
{
    u8 *a = d;
    while (n--) *a++ = 0;
}

/* ---- the raw ring: what went over the bus, filled in the game's calls ---- */
#define RING (1u << 18)                       /* a power of two */
#define D_TX 1
#define D_RX 2
static u8 ring[RING];
static volatile u32 ring_head, ring_tail, ring_lock, lost_bytes, copy_us, gap;
static volatile int bus_fd = -1;
static volatile int started;

static void ring_put(const u8 *b, u32 n, unsigned dir, u32 us0)
{
    u32 h, need, i, ms;
    u8 hdr[8];
    if (!n) return;
    if (n > 0xffffu) n = 0xffffu;
    need = 8 + n;
    if (__sync_lock_test_and_set(&ring_lock, 1)) {   /* someone else is copying: count it, never wait */
        lost_bytes += n;
        gap = 1;
        return;
    }
    h = ring_head;
    if (RING - (h - ring_tail) < need) {
        lost_bytes += n;
        gap = 1;
    } else {
        ms = now_ms();
        hdr[0] = (u8)ms; hdr[1] = (u8)(ms >> 8); hdr[2] = (u8)(ms >> 16); hdr[3] = (u8)(ms >> 24);
        hdr[4] = (u8)n; hdr[5] = (u8)(n >> 8); hdr[6] = (u8)dir; hdr[7] = (u8)gap;
        gap = 0;
        for (i = 0; i < 8; i++) ring[(h + i) & (RING - 1)] = hdr[i];
        for (i = 0; i < n; i++) ring[(h + 8 + i) & (RING - 1)] = b[i];
        __sync_synchronize();
        ring_head = h + need;
    }
    copy_us += clock_us(1) - us0;
    __sync_lock_release(&ring_lock);
}

/* ---- events in RAM ---- */
#define RECS 16384u                           /* 256 KB */
struct rec { u32 ms; u8 kind, node; u16 id; u32 a, b; };
static struct rec recs[RECS];
static u32 nrecs, dropped_recs;
static volatile int flush_wanted;

static void emit(u32 ms, unsigned kind, unsigned node, unsigned id, u32 a, u32 b)
{
    struct rec *r;
    if (nrecs >= RECS) { dropped_recs++; return; }
    r = &recs[nrecs++];
    r->ms = ms; r->kind = (u8)kind; r->node = (u8)node; r->id = (u16)id; r->a = a; r->b = b;
    if (nrecs >= RECS * 3u / 4u) flush_wanted = 1;
}

static u32 le32(const u8 *p) { return (u32)p[0] | (u32)p[1] << 8 | (u32)p[2] << 16 | (u32)p[3] << 24; }

static void emit_data(u32 ms, const u8 *p, u32 n)
{
    while (n) {
        u8 b[16];
        u32 k = n > 15 ? 15 : n, i;
        mem_zero(b, sizeof b);
        for (i = 0; i < k; i++) b[i < 4 ? i : i + 1] = p[i];
        (void)ms;
        if (nrecs >= RECS) { dropped_recs++; return; }
        mem_copy(&recs[nrecs], b, 16);
        recs[nrecs].kind = K_DATA;
        nrecs++;
        p += k;
        n -= k;
    }
}

static void emit_text(u32 ms, unsigned tag, const char *s)
{
    unsigned part = 0;
    for (;;) {
        u8 b[8];
        unsigned i, end = 0;
        for (i = 0; i < 8; i++) {
            b[i] = end ? 0 : (u8)*s;
            if (!end && !*s) end = 1;
            if (!end) s++;
        }
        emit(ms, K_TEXT, tag, part++, le32(b), le32(b + 4));
        if (end || !*s || part > 32) break;
    }
}

static u32 crc32(const u8 *p, u32 n)
{
    u32 c = 0xffffffffu, k;
    while (n--) {
        c ^= *p++;
        for (k = 0; k < 8; k++) c = (c >> 1) ^ (0xedb88320u & (0u - (c & 1u)));
    }
    return ~c;
}

/* ---- frames that change: the latest of each kept, written at a capped rate ---- */
#define KEYS 512u
#define KEEP 128u
#define FAST_MS 100u                          /* a frame of 12 bytes or less: one change per 100 ms */
#define SLOW_MS 1000u                         /* a longer one (a whole board's lamps): one per second */
struct key {
    u32 key, seen_crc, sent_crc, sent_ms, seen_ms;
    u16 len;
    u8 kind, node, used, pending;
    u8 data[KEEP];
};
static struct key keys[KEYS];
static u32 throttled;

static void frame_change(u32 ms, unsigned kind, unsigned node, unsigned cmd, const u8 *p, u32 n)
{
    /* one key per board, command and length; a short frame (one lamp, one motor) also by its first byte */
    u32 k = (u32)(kind == K_REPLY) << 31 | (u32)(node & 0x7f) << 24 | (cmd & 0xff) << 16 | (n > 255 ? 255 : n) << 8
            | (n > 4 && n <= 9 ? p[3] : 0u), crc, h, i;
    struct key *e = 0;
    h = (k * 2654435761u) >> 23;
    for (i = 0; i < KEYS; i++) {
        struct key *c = &keys[(h + i) & (KEYS - 1)];
        if (!c->used) { c->used = 1; c->key = k; c->sent_crc = 0; c->sent_ms = ms - SLOW_MS; e = c; break; }
        if (c->key == k) { e = c; break; }
    }
    if (!e) { throttled++; return; }
    crc = crc32(p, n);
    if (crc == e->seen_crc && e->len == (u16)n) return;   /* the same frame again: not a change */
    if (e->pending) throttled++;
    e->seen_crc = crc;
    e->seen_ms = ms;
    e->len = (u16)n;
    e->kind = (u8)kind;
    e->node = (u8)node;
    mem_copy(e->data, p, n > KEEP ? KEEP : n);
    e->pending = e->seen_crc != e->sent_crc;
}

static void frames_due(u32 now, int all)
{
    u32 i;
    for (i = 0; i < KEYS; i++) {
        struct key *e = &keys[i];
        u32 gap;
        if (!e->used || !e->pending) continue;
        gap = e->len > 12 ? SLOW_MS : FAST_MS;
        if (!all && now - e->sent_ms < gap) continue;
        emit(e->seen_ms, e->kind, e->node, (e->key >> 16 & 0xff) | (u32)(e->len > 255 ? 255 : e->len) << 8,
             e->seen_crc, e->len >= 4 ? le32(e->data) : 0);
        emit_data(e->seen_ms, e->data, e->len > KEEP ? KEEP : e->len);
        e->sent_crc = e->seen_crc;
        e->sent_ms = now;
        e->pending = 0;
    }
}

/* ---- the boards ---- */
struct board {
    u8 answered, faulted, have_bits, nfault[8];
    u8 bits[8];
    u32 faults_ms, more[8];
};
static struct board boards[64];
static u32 census_n[65][256], census_b[65][256];
static u32 bus_bytes;

static void fault(u32 ms, unsigned node, unsigned cmd, unsigned what, u32 detail)
{
    struct board *b = &boards[node & 63];
    b->faulted = 1;
    if (ms - b->faults_ms > 60000u) {         /* a minute's worth one by one, then counted */
        unsigned i;
        for (i = 0; i < 8; i++) {
            if (b->more[i]) emit(ms, K_FAULTS, node, i, b->more[i], 0);
            b->more[i] = 0;
            b->nfault[i] = 0;
        }
        b->faults_ms = ms;
    }
    if (b->nfault[what & 7] < 8) {
        b->nfault[what & 7]++;
        emit(ms, K_FAULT, node, cmd, what, detail);
    } else {
        b->more[what & 7]++;
    }
}

static void switch_scan(u32 ms, unsigned node, const u8 *req, const u8 *rep)
{
    struct board *b = &boards[node & 63];
    unsigned key = req[1] == 3 ? req[3] : 0, c, bit;
    u8 bits[8];
    for (c = 0; c < 8; c++) {
        unsigned r = ((key << c) | (key >> ((8 - c) & 7))) & 0xff;
        bits[c] = (u8)(rep[c] ^ r);
    }
    if (!b->have_bits) {
        b->have_bits = 1;
        mem_copy(b->bits, bits, 8);
        emit(ms, K_SWSTATE, node, 0, le32(bits), le32(bits + 4));
        return;
    }
    for (c = 0; c < 8; c++) {
        u8 d = (u8)(bits[c] ^ b->bits[c]);
        if (!d) continue;
        for (bit = 0; bit < 8; bit++)
            if (d >> bit & 1u) emit(ms, K_SWITCH, node, c * 8 + bit, bits[c] >> bit & 1u, 0);
        b->bits[c] = bits[c];
    }
}

static void coil(u32 ms, const u8 *p, u32 n)
{
    unsigned node = p[0] & 0x3f;
    if (p[2] == 0x40 && p[1] == 0x0b && n >= 13)
        emit(ms, K_COIL, node, p[3], C_FIRE | (u32)p[4] << 8 | (u32)p[7] << 16,
             ((u32)p[5] | (u32)p[6] << 8) | ((u32)p[8] | (u32)p[9] << 8) << 16);
    else if (p[2] == 0x40 && p[1] == 0x03)
        emit(ms, K_COIL, node, p[3], C_RULE, 0);
    else if (p[2] == 0x4d && p[1] == 0x03)
        emit(ms, K_COIL, node, p[3], C_OFF, 0);
}

/* ---- the exchange: a request, then what came back before the next one ---- */
static u8 req[256], last_req[256], rep[256];
static u32 req_len, last_req_len, rep_len, rep_want, req_ms;
static int req_open;

static void exchange_done(void)
{
    unsigned node, cmd, i;
    u32 s = 0;
    if (!req_open) return;
    req_open = 0;
    if (!(req[0] & 0x80)) {                   /* not addressed to a board: kept as it is */
        frame_change(req_ms, K_OUT, 0xff, req[0], req, req_len);
        if (rep_len > 1) frame_change(req_ms, K_REPLY, 0xff, req[0], rep, rep_len);  /* 1-byte acks: noise */
        return;
    }
    node = req[0] & 0x3f;
    cmd = req_len > 2 ? req[2] : 0;
    if (!rep_want) return;
    if (rep_len < rep_want) {
        if (boards[node].answered)
            fault(req_ms, node, cmd, rep_len ? F_SHORT : F_NOANSWER, rep_len | rep_want << 16);
        return;
    }
    for (i = 0; i + 1 < rep_want; i++) s += rep[i];  /* [0..n-2] sum to 0: [n-2] is the checksum */
    if (rep_want >= 2 && (s & 0xff)) {
        if (boards[node].answered) fault(req_ms, node, cmd, F_CHECKSUM, rep_want << 16);
        return;
    }
    if (rep[rep_want - 1] & 0x0c) {
        if (boards[node].answered) fault(req_ms, node, cmd, F_STATUS, rep[rep_want - 1]);
        return;
    }
    if (boards[node].faulted) {
        boards[node].faulted = 0;
        emit(req_ms, K_FAULT, node, cmd, F_BACK, 0);
    }
    boards[node].answered = 1;
    if (cmd == 0xff && rep_want >= 10) {     /* status poll: word A counts frames (changes every poll) */
        u32 wb = rep[4] | (u32)rep[5] << 8 | (u32)rep[6] << 16 | (u32)rep[7] << 24;
        if (wb & LOST_BITS) fault(req_ms, node, cmd, F_LOST, wb);
        return;
    }
    if (cmd == 0x11 && rep_want >= 10) switch_scan(req_ms, node, req, rep);
    else frame_change(req_ms, K_REPLY, node, cmd, rep, rep_want);
}

static void request(u32 ms, const u8 *p, u32 n)
{
    unsigned node = p[0] & 0x80 ? p[0] & 0x3f : 64;
    exchange_done();
    census_n[node][n > 2 ? p[2] : p[0]]++;
    census_b[node][n > 2 ? p[2] : p[0]] += n;
    if ((p[0] & 0x80) && last_req_len == n && boards[node].faulted) {
        u32 i = 0;
        while (i < n && p[i] == last_req[i]) i++;
        if (i == n) emit(ms, K_FAULT, node, n > 2 ? p[2] : 0, F_RETRY, 0);
    }
    mem_copy(req, p, n);
    req_len = n;
    mem_copy(last_req, p, n);
    last_req_len = n;
    req_ms = ms;
    req_open = 1;
    rep_len = 0;
    rep_want = (p[0] & 0x80) && n == (u32)p[1] + 3u ? p[n - 1] : 0;
    if (p[0] & 0x80) {
        if (n > 2 && (p[2] == 0x40 || p[2] == 0x4d)) coil(ms, p, n);
        else if (n > 2 && p[2] != 0x11 && !rep_want) frame_change(ms, K_OUT, node, p[2], p, n);
    }
}

/* the bytes the game wrote: whole frames, a frame that came in two writes put back together */
static u8 acc[264];
static u32 tx_part;

static void tx_bytes(u32 ms, const u8 *b, u32 n)
{
    while (n) {
        if (!tx_part && !(b[0] & 0x80)) {     /* a write not addressed to a board is one frame */
            request(ms, b, n > sizeof req ? (u32)sizeof req : n);
            return;
        }
        acc[tx_part++] = *b++;
        n--;
        if (tx_part >= 2 && tx_part >= (u32)acc[1] + 3u) {
            u32 len = tx_part;
            tx_part = 0;
            request(ms, acc, len > sizeof req ? (u32)sizeof req : len);
        }
        if (tx_part >= sizeof acc) tx_part = 0;
    }
}

static void rx_bytes(const u8 *b, u32 n)
{
    while (n-- && rep_len < sizeof rep) rep[rep_len++] = *b++;
    if (rep_want && rep_len >= rep_want) exchange_done();
}

/* ---- the recorder thread ---- */
static u32 written_bytes, writes, thread_us, game_start_unix;
static int sessions_written, file_fd = -1;

static void pump(void)
{
    u32 t = ring_tail, h = ring_head;
    __sync_synchronize();
    while (t != h) {
        u8 hdr[8], buf[4096];
        u32 ms, n, i, k;
        for (i = 0; i < 8; i++) hdr[i] = ring[(t + i) & (RING - 1)];
        ms = le32(hdr);
        n = (u32)hdr[4] | (u32)hdr[5] << 8;
        bus_bytes += n;
        if (hdr[7]) {                         /* bytes were lost before these: start clean, judge nothing */
            req_open = 0;
            tx_part = 0;
        }
        for (i = 0; i < n; i += k) {
            u32 j;
            k = n - i > sizeof buf ? sizeof buf : n - i;
            for (j = 0; j < k; j++) buf[j] = ring[(t + 8 + i + j) & (RING - 1)];
            if (hdr[6] == D_TX) tx_bytes(ms, buf, k);
            else rx_bytes(buf, k);
        }
        t += 8 + n;
    }
    __sync_synchronize();
    ring_tail = t;
}

/* ---- marks from the mode runtime (any thread) ---- */
#define MARKS 1024u
static struct rec marks[MARKS];
static volatile u32 mark_head, mark_tail, mark_lock, marks_lost;

static void mark_put(unsigned kind, unsigned node, unsigned id, u32 a, u32 b)
{
    u32 h;
    if (__sync_lock_test_and_set(&mark_lock, 1)) { marks_lost++; return; }
    h = mark_head;
    if (h - mark_tail >= MARKS) {
        marks_lost++;
    } else {
        struct rec *r = &marks[h & (MARKS - 1)];
        r->ms = now_ms(); r->kind = (u8)kind; r->node = (u8)node; r->id = (u16)id; r->a = a; r->b = b;
        __sync_synchronize();
        mark_head = h + 1;
    }
    __sync_lock_release(&mark_lock);
}

static void marks_take(void)
{
    u32 t = mark_tail, h = mark_head;
    __sync_synchronize();
    for (; t != h; t++) {
        struct rec *r = &marks[t & (MARKS - 1)];
        if (nrecs >= RECS) { dropped_recs++; continue; }
        recs[nrecs++] = *r;
        if (r->kind == K_MARK && (r->node == 2 || r->node == 4)) flush_wanted = 1;  /* game over, ball end */
    }
    __sync_synchronize();
    mark_tail = t;
}

/* the API: pad_rec_version() says it is loaded; pad_rec_event() takes a MARK, SCORE, SWMAP or SWID record;
 * pad_rec_text() a TEXT; pad_rec_flush() asks for the RAM to go to the card now. */
__attribute__((visibility("default"))) unsigned pad_rec_version(void) { return FORMAT; }

__attribute__((visibility("default"))) void pad_rec_event(unsigned kind, unsigned node, unsigned id, unsigned a,
                                                          unsigned b)
{
    if (kind < K_MARK || kind > 0x6f) return;
    mark_put(kind, node, id, a, b);
}

__attribute__((visibility("default"))) void pad_rec_text(unsigned tag, const char *s)
{
    unsigned part = 0;
    if (!s) return;
    for (;;) {
        u8 b[8];
        unsigned i, end = 0;
        for (i = 0; i < 8; i++) {
            b[i] = end ? 0 : (u8)*s;
            if (!end && !*s) end = 1;
            if (!end) s++;
        }
        mark_put(K_TEXT, tag & 0xff, part++, le32(b), le32(b + 4));
        if (end || !*s || part > 32) break;
    }
}

__attribute__((visibility("default"))) void pad_rec_flush(void) { flush_wanted = 1; }

/* ---- to the card ---- */
static void put_u(char *b, u32 *k, const char *label, u32 v)
{
    char d[12];
    int n = 0;
    while (*label) b[(*k)++] = *label++;
    do { d[n++] = (char)('0' + v % 10); v /= 10; } while (v);
    while (n) b[(*k)++] = d[--n];
    b[(*k)++] = '\n';
}

static void status_write(void)
{
    char b[512];
    u32 k = 0;
    int fd;
    put_u(b, &k, "format ", FORMAT);
    put_u(b, &k, "ms ", now_ms());
    put_u(b, &k, "bus_bytes ", bus_bytes);
    put_u(b, &k, "lost_bytes ", lost_bytes);
    put_u(b, &k, "dropped_records ", dropped_recs);
    put_u(b, &k, "throttled ", throttled);
    put_u(b, &k, "copy_us ", copy_us);
    put_u(b, &k, "thread_us ", thread_us);
    put_u(b, &k, "written_bytes ", written_bytes);
    put_u(b, &k, "writes ", writes);
    fd = real_open(STATUS_PATH, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0) return;
    real_write(fd, b, k);
    real_close(fd);
}

/* the session's own TEXT (the recorder, the game), written after every SESSION header so each file reads alone */
static struct rec sess[24];
static u32 nsess;

static int file_open(void)
{
    long len;
    int rotated = 0;
    if (file_fd >= 0) return 1;
    file_fd = real_open(FILE_PATH, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
    if (file_fd < 0) return 0;
    len = real_lseek(file_fd, 0, 2 /* SEEK_END */);
    if (len >= (long)CAP) {                   /* the older games go to .1, over the oldest */
        real_close(file_fd);
        rename(FILE_PATH, FILE_PATH ".1");
        file_fd = real_open(FILE_PATH, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
        if (file_fd < 0) return 0;
        rotated = 1;
    }
    if (!sessions_written || rotated) {
        struct rec h;
        h.ms = 0; h.kind = sessions_written ? K_SESSION_CONT : K_SESSION; h.node = FORMAT;
        h.id = 16; h.a = MAGIC; h.b = game_start_unix;
        if (real_write(file_fd, &h, 16) == 16) written_bytes += 16;
        if (nsess && real_write(file_fd, sess, nsess * 16u) > 0) written_bytes += nsess * 16u;
        sessions_written = 1;
    }
    return 1;
}

static void flush(void)
{
    u32 off = 0;
    if (!nrecs) return;
    if (!file_open()) { nrecs = 0; return; }
    while (off < nrecs) {
        long w = real_write(file_fd, (const u8 *)recs + off * 16u, (nrecs - off) * 16u);
        if (w <= 0) break;
        off += (u32)w / 16u;
        written_bytes += (u32)w;
    }
    writes++;
    nrecs = 0;
    real_close(file_fd);                      /* closed between writes: nothing is left open on the card */
    file_fd = -1;
}

static void census_out(u32 ms)
{
    unsigned n, c;
    for (n = 0; n < 65; n++)
        for (c = 0; c < 256; c++)
            if (census_n[n][c]) {
                emit(ms, K_CENSUS, n == 64 ? 0xff : n, c, census_n[n][c], census_b[n][c]);
                census_n[n][c] = census_b[n][c] = 0;
            }
}

static u32 thread_cpu_us(void)
{
    long r[40];                                /* struct rusage: user and system time first */
    if (getrusage(1 /* RUSAGE_THREAD */, r) != 0) return 0;
    return (u32)(r[0] * 1000000 + r[1] + r[2] * 1000000 + r[3]);
}

static u32 last_flush_ms, last_census_ms;
static volatile u32 cycle_lock;

static void cycle(int final)
{
    u32 ms;
    if (__sync_lock_test_and_set(&cycle_lock, 1)) return;
    pump();
    marks_take();
    ms = now_ms();
    frames_due(ms, final);
    if (final || flush_wanted || ms - last_flush_ms >= 60000u) {
        if (final || ms - last_census_ms >= 60000u) {
            census_out(ms);
            last_census_ms = ms;
        }
        emit(ms, K_STATS, 0, STAT_LOST, lost_bytes, dropped_recs + marks_lost);
        emit(ms, K_STATS, 0, STAT_COST, copy_us, thread_us = thread_cpu_us());
        emit(ms, K_STATS, 0, STAT_WRITTEN, written_bytes, writes);
        emit(ms, K_STATS, 0, STAT_THROTTLED, throttled, bus_bytes);
        flush();
        status_write();
        flush_wanted = 0;
        last_flush_ms = ms;
    }
    __sync_lock_release(&cycle_lock);
}

static void *recorder(void *arg)
{
    struct ts nap = { 0, 20000000 };
    struct { int prio; } sp = { 0 };
    unsigned n = 0;
    (void)arg;
    syscall(156 /* sched_setscheduler (ARM EABI) */, 0, 5 /* SCHED_IDLE */, &sp);
    for (;;) {
        nanosleep(&nap, 0);
        /* once a second: asked to write now? (one unlink: it succeeds only when the file was there) */
        if (++n % 50u == 0 && syscall(10 /* unlink (ARM EABI) */, FLUSH_PATH) == 0) flush_wanted = 1;
        cycle(0);
    }
    return 0;
}

static void session_start(void)
{
    char exe[160];
    long n;
    struct ts wall;
    ulong th;
    clock_gettime(1, &t0);
    t0_set = 1;
    clock_gettime(0 /* CLOCK_REALTIME */, &wall);
    game_start_unix = (u32)wall.sec;
    emit_text(0, 'V', "pad-rec 1");
    n = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (n > 0) { exe[n] = 0; emit_text(0, 'E', exe); }
    nsess = nrecs < 24 ? nrecs : 24;          /* kept for the top of every file; flush() writes them too */
    mem_copy(sess, recs, nsess * 16u);
    nrecs = 0;
    if (pthread_create(&th, 0, recorder, 0) != 0) emit_text(0, 'X', "no thread: nothing is written");
}

__attribute__((destructor)) static void at_exit(void)  /* the game ending normally: what is in RAM goes out */
{
    struct ts nap = { 0, 5000000 };
    int i;
    if (started != 2) return;
    for (i = 0; i < 20 && cycle_lock; i++) nanosleep(&nap, 0);
    cycle(1);
}

/* ---- the game's calls ---- */
static int is_bus(const char *p)
{
    static const char want[] = "/dev/ttymxc1";
    unsigned i;
    if (!p) return 0;
    for (i = 0; want[i]; i++) if (p[i] != want[i]) return 0;
    return p[i] == 0;
}

static void opened(const char *path, int fd)
{
    if (fd < 0 || !is_bus(path)) return;
    bus_fd = fd;
    if (__sync_bool_compare_and_swap(&started, 0, 1)) { session_start(); started = 2; }
}

__attribute__((visibility("default"))) int open(const char *path, int flags, ...)
{
    __builtin_va_list ap;
    int mode, fd;
    resolve();
    __builtin_va_start(ap, flags);
    mode = __builtin_va_arg(ap, int);
    __builtin_va_end(ap);
    fd = real_open(path, flags, mode);
    opened(path, fd);
    return fd;
}

__attribute__((visibility("default"))) int open64(const char *path, int flags, ...)
{
    __builtin_va_list ap;
    int mode, fd;
    resolve();
    __builtin_va_start(ap, flags);
    mode = __builtin_va_arg(ap, int);
    __builtin_va_end(ap);
    fd = (real_open64 ? real_open64 : real_open)(path, flags, mode);
    opened(path, fd);
    return fd;
}

__attribute__((visibility("default"))) int close(int fd)
{
    resolve();
    if (fd == bus_fd && fd >= 0) bus_fd = -1;
    return real_close(fd);
}

__attribute__((visibility("default"))) long write(int fd, const void *b, ulong n)
{
    long r;
    resolve();
    r = real_write(fd, b, n);                 /* the frame goes out first; the copy comes after */
    if (fd == bus_fd && fd >= 0 && r > 0 && started == 2) ring_put(b, (u32)r, D_TX, clock_us(1));
    return r;
}

__attribute__((visibility("default"))) long read(int fd, void *b, ulong n)
{
    long r;
    resolve();
    r = real_read(fd, b, n);
    if (fd == bus_fd && fd >= 0 && r > 0 && started == 2) ring_put(b, (u32)r, D_RX, clock_us(1));
    return r;
}

#ifdef PADREC_TEST
/* tests/test_pad_rec.py: the decoder fed by hand, with its records read back */
void test_tx(u32 ms, const u8 *b, u32 n) { tx_bytes(ms, b, n); }
void test_rx(const u8 *b, u32 n) { rx_bytes(b, n); }
void test_done(void) { exchange_done(); }
void test_due(u32 ms, int all) { frames_due(ms, all); }
u32 test_recs(const void **p) { *p = recs; return nrecs; }
void test_clear(void) { nrecs = 0; }
#endif
