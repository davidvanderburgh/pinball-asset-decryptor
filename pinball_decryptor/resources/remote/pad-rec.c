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
 * quarters full, and at least once a minute, into the game's own file in HIST_DIR (PAD-1790, below: one file a
 * game, kept under a budget). /run/pad-rec.now says what it has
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
 * PAD-1788's crash records, game starts and hangs are kept here too, for every card (the section below says how).
 *
 * PAD's mode runtime, when it finds pad_rec_version() in the game, sends the game's own marks through
 * pad_rec_event() / pad_rec_text(): a game's start and end, each ball's end with the scores, the game's switch ids,
 * the modes. Without the runtime the record holds the bus alone, which is the point on a card with remote access
 * but none of our modes.
 *
 * SPIKE 3 (PAD-1796), the same source built for aarch64 as pad-rec64.so (shipped to the card as pad-rec.so). The
 * boards are the same Spike 2 node boards, reached through the RP2040 bridge on /dev/ttyAMA5: the game writes
 * bridge frames, 02 <cmd> <id> <payload> <sum> 03 (02, 03 and 1b inside sent as 1b <byte|0x80>), and a node
 * exchange (cmd 0x41) carries exactly Spike 2's request, [node] [n] [n bytes] [reply_len], its bytes masked when
 * node bit 0x40 is set (s3unmask). The bridge answers with the same cmd and id, the board's reply_len bytes plain
 * (its last the status: 0x04 = the board did not answer). So the bridge layer below takes the frames apart, puts
 * each answer with its request by id (the game may have several out at once), and hands the Spike 2 frames to the
 * very same decoder. The bridge's own commands (power, LCD, strip lamps) are kept as state changes of "node 0xff".
 * The cabinet buttons (coin door, service buttons, start) are not on the node bus but on the CPU board's SPI chain,
 * /dev/spidev4.0: 8 bytes, active low, read about 3000 times a second with ioctl(SPI_IOC_MESSAGE); a change in them
 * is a switch edge of node SPI_NODE, bit = the SPI bit, a = 1 pressed.
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef unsigned long ulong;

#if defined(__aarch64__)
#define PR_S3 1                               /* Spike 3: aarch64, the bridge, the SPI chain */
#define PR_SYS_SCHED 119                      /* sched_setscheduler */
#define PR_SYS_SIGMASK 135                    /* rt_sigprocmask */
#define PR_SYS_FSTAT 80                       /* fstat: struct stat, st_mode the fifth word as on ARM */
#else
#define PR_S3 0                               /* Spike 2: 32-bit ARM, the node bus straight on a UART */
#define PR_SYS_SCHED 156
#define PR_SYS_SIGMASK 175
#define PR_SYS_FSTAT 197                      /* fstat64 */
#endif
#define SPI_NODE 0x40u                        /* the record's node for the CPU board's SPI inputs (Spike 3) */

/* PAD-1790: the history. One file a game in HIST_DIR (on /dump, the card's 558 MB log partition, which nothing
 * clears at boot; /data is 75 MB and holds the settings). A file is named for the second it began and its number
 * in this run of the game, "1764000000-003", and its ending says how it stands:
 *     .part   being written now
 *     .rec    finished: the next game began, or the game program ended normally
 *     .crash  the game crashed in it (written up to the crash)
 *     .cut    found still ".part" when the game started again: the power went off, or the game was stopped
 * A file begins when the game program starts (the attract before its first game) and at each game start the mode
 * runtime marks, so a file is one game and the attract after it. Without the runtime a file is one power-on. Every
 * file starts with a session header, the session's texts and each board's switch levels, so it reads alone.
 * The folder is kept under the budget (HIST_BUDGET, or the KB number in HIST_DIR/budget, and never more than an
 * eighth of the partition): oldest first, crash games last. Below HIST_FLOOR free on the partition nothing is
 * written. HIST_DIR/off there: nothing is written (the app's switch and the service menu row make and remove it). */
#ifndef HIST_DIR
#define HIST_DIR "/dump/pad_history"
#endif
#ifndef OLD_FILE
#define OLD_FILE "/dump/pad_flight"               /* before PAD-1790: moved into the history at the first start */
#endif
#ifndef HIST_BUDGET
#define HIST_BUDGET (64u << 10)                   /* KB */
#endif
#ifndef HIST_FLOOR
#define HIST_FLOOR (32u << 10)                    /* KB always left free on the partition */
#endif
#define HIST_MAX 1024u                            /* files kept at most */
#ifndef STATUS_PATH
#define STATUS_PATH "/run/pad-rec.now"
#endif
#ifndef FLUSH_PATH
#define FLUSH_PATH "/run/pad-rec.flush"           /* there = write everything now (Grab logs makes it); then gone */
#endif
#ifndef LIVE_PATH
#define LIVE_PATH "/run/pad-rec.live"             /* a FIFO the app makes and reads while its Machine health page is
                                                     open (PAD-1791); the recorder writes there only while it is read */
#endif
#ifndef CAP
#define CAP (4u << 20)                        /* bytes a file may reach before the game goes on in a fresh one */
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
#define K_MARK 0x60         /* from the mode runtime: node=mark, id, a, b=mode.log's ms (flight_record.py MARKS) */
#define K_SCORE 0x61        /* node=player, a=low 32 bits, b=high 32 bits */
#define MARK_CRASH 12        /* K_MARK node: id=signal, a=crash number, b=whose (CR_*): flight_record.py MARKS */
#define MARK_HANG 13         /* a=seconds stuck, b=hang number */
#define MARK_HANG_OVER 14    /* a=seconds stuck, b=ms stuck */
#define K_SWMAP 0x62        /* at a game's start: node=board, id=the game's switch id, a=bit | polarity<<8 */
#define K_SWID 0x63         /* id=the game's switch id, a=1 closed: at a game's start, every switch then closed */
#define K_STATS 0x70        /* id=what (STAT_*), a, b */
/* PAD-1791: the live stream only (never in the file): what a page opened mid-game needs to start from */
#define K_LIVE 0x72         /* id=1 hello: a=ms the counts run from, b=1 when a game-start mark began them;
                             * id=2 records not sent (the reader was slow): a=how many since the last of these;
                             * id=3 still here, twice a second (ms = the recorder's clock) */
#define K_BOARD 0x42        /* node, a=answered | faulted<<1 | switches seen<<2, b=faults since the game program began */
#define K_SWCOUNT 0x12      /* node, id=bit, a=edges to 0 | edges to 1<<16, b=ms of the last edge (counts: see K_LIVE) */
#define K_COILCOUNT 0x21    /* node, id=coil index, a=fires, b=ms of the last fire */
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
#define STAT_HISTORY 5u     /* a=records not written (recording off, or the card nearly full), b=HS_* now */
#define HS_WRITING 0u
#define HS_OFF 1u
#define HS_FULL 2u
#define HS_NODIR 3u

/* ---- the C library, reached without any header (the game's own libraries serve every call) ---- */
extern void *dlsym(void *, const char *);
extern int clock_gettime(int, void *);
extern int nanosleep(const void *, void *);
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
#define O_NONBLOCK 04000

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

#ifdef PADREC_TEST
/* the test program is static: dlsym finds no libc there, so its calls go straight to the kernel (ARM EABI) */
static int t_open(const char *p, int f, ...)
{
    __builtin_va_list ap;
    int m;
    __builtin_va_start(ap, f);
    m = __builtin_va_arg(ap, int);
    __builtin_va_end(ap);
#if PR_S3
    return (int)syscall(56 /* openat */, -100 /* AT_FDCWD */, p, f, m);
#else
    return (int)syscall(5, p, f, m);
#endif
}
#if PR_S3
#define T_SYS_READ 63
#define T_SYS_WRITE 64
#define T_SYS_CLOSE 57
#define T_SYS_LSEEK 62
#else
#define T_SYS_READ 3
#define T_SYS_WRITE 4
#define T_SYS_CLOSE 6
#define T_SYS_LSEEK 19
#endif
static long t_read(int fd, void *b, ulong n) { return syscall(T_SYS_READ, fd, b, n); }
static long t_write(int fd, const void *b, ulong n) { return syscall(T_SYS_WRITE, fd, b, n); }
static int t_close(int fd) { return (int)syscall(T_SYS_CLOSE, fd); }
static long t_lseek(int fd, long o, int w) { return syscall(T_SYS_LSEEK, fd, o, w); }
#endif

static void resolve(void)
{
    if (real_write) return;
#ifdef PADREC_TEST
    real_open = real_open64 = t_open;
    real_read = t_read;
    real_close = t_close;
    real_lseek = t_lseek;
    __sync_synchronize();
    real_write = t_write;
    return;
#endif
    real_open = (open_fn)dlsym(RTLD_NEXT, "open");
    real_open64 = (open_fn)dlsym(RTLD_NEXT, "open64");
    real_read = (rw_fn)dlsym(RTLD_NEXT, "read");
    real_close = (close_fn)dlsym(RTLD_NEXT, "close");
    real_lseek = (lseek_fn)dlsym(RTLD_NEXT, "lseek");
    __sync_synchronize();
    real_write = (wr_fn)dlsym(RTLD_NEXT, "write");
}

/* the recorder's own file calls (the history, the status) go straight to the kernel, as the crash records' do */
#if PR_S3
static int h_open(const char *p, int flags, int mode) { return (int)syscall(56 /* openat */, -100l, p, flags, mode); }
static long h_read(int fd, void *b, ulong n) { return syscall(63, fd, b, n); }
static long h_write(int fd, const void *b, ulong n) { return syscall(64, fd, b, n); }
static void h_close(int fd) { syscall(57, fd); }
static long h_lseek(int fd, long off, int how) { return syscall(62, fd, off, how); }
static long h_access(const char *p, int mode) { return syscall(48 /* faccessat */, -100l, p, mode, 0); }
static long h_mkdir(const char *p) { return syscall(34 /* mkdirat */, -100l, p, 0755); }
static long h_rename(const char *a, const char *b) { return syscall(38 /* renameat */, -100l, a, -100l, b); }
static long h_unlink(const char *p) { return syscall(35 /* unlinkat */, -100l, p, 0); }
#define H_SYS_GETDENTS64 61
#else
static int h_open(const char *p, int flags, int mode) { return (int)syscall(5, p, flags, mode); }
static long h_read(int fd, void *b, ulong n) { return syscall(3, fd, b, n); }
static long h_write(int fd, const void *b, ulong n) { return syscall(4, fd, b, n); }
static void h_close(int fd) { syscall(6, fd); }
static long h_lseek(int fd, long off, int how) { return syscall(19, fd, off, how); }
static long h_access(const char *p, int mode) { return syscall(33, p, mode); }
static long h_mkdir(const char *p) { return syscall(39, p, 0755); }
static long h_rename(const char *a, const char *b) { return syscall(38, a, b); }
static long h_unlink(const char *p) { return syscall(10, p); }
#define H_SYS_GETDENTS64 217
#endif

struct ts { long sec; long nsec; };
static int cr_unlink(const char *p);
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
#define D_SPI 3                               /* Spike 3: the CPU board's SPI inputs, as they changed */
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
    u32 faults_ms, more[8], faults_all;
};
/* PAD-1791: this game's counts for the live page: switch edges and coil fires per board, and when each was last.
 * A game-start mark from the mode runtime starts them again; without the runtime they run from the bus opening. */
#define CNT_NODES 16u
static u16 sw_n[CNT_NODES][64][2];
static u32 sw_ms[CNT_NODES][64];
static u16 co_n[CNT_NODES][64];
static u32 co_ms[CNT_NODES][64];
static u32 counts_from, counts_game;
static struct board boards[64];
static u32 census_n[65][256], census_b[65][256];
static u32 bus_bytes;

/* PAD-1802: running totals since the game opened the bus, for the health numbers (pad_rec_counts) and the status
 * file. Written by the recorder's thread only; a reader takes each u32 whole. Coils past index COIL_IDS are in the
 * totals but not counted one by one. */
#define COIL_IDS 32u
static u32 coil_n[64][COIL_IDS];
static volatile u32 n_fire, n_rule, n_off, n_edges, n_faults, n_retries;

static void fault(u32 ms, unsigned node, unsigned cmd, unsigned what, u32 detail)
{
    struct board *b = &boards[node & 63];
    b->faulted = 1;
    n_faults++;
    b->faults_all++;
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

static void switch_bits(u32 ms, struct board *b, unsigned node, const u8 *bits)
{
    unsigned c, bit;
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
            if (d >> bit & 1u) {
                unsigned lv = bits[c] >> bit & 1u;
                n_edges++;
                emit(ms, K_SWITCH, node, c * 8 + bit, lv, 0);
                if (node < CNT_NODES) {
                    if (sw_n[node][c * 8 + bit][lv] < 0xffffu) sw_n[node][c * 8 + bit][lv]++;
                    sw_ms[node][c * 8 + bit] = ms;
                }
            }
        b->bits[c] = bits[c];
    }
}

static void switch_scan(u32 ms, unsigned node, const u8 *req, const u8 *rep)
{
    unsigned key = req[1] == 3 ? req[3] : 0, c;
    u8 bits[8];
    for (c = 0; c < 8; c++) {
        unsigned r = ((key << c) | (key >> ((8 - c) & 7))) & 0xff;
        bits[c] = (u8)(rep[c] ^ r);
    }
    switch_bits(ms, &boards[node & 63], node, bits);
}

static void coil_count(u32 ms, unsigned node, unsigned idx)
{
    if (node >= CNT_NODES || idx >= 64) return;
    if (co_n[node][idx] < 0xffffu) co_n[node][idx]++;
    co_ms[node][idx] = ms;
}

static void coil(u32 ms, const u8 *p, u32 n)
{
    unsigned node = p[0] & 0x3f;
    if (p[2] == 0x40 && (p[1] == 0x03 || (p[1] == 0x0b && n >= 13))) coil_count(ms, node, p[3]);
    if (p[2] == 0x40 && p[1] == 0x0b && n >= 13) {
        n_fire++;
        if (p[3] < COIL_IDS) coil_n[node][p[3]]++;
        emit(ms, K_COIL, node, p[3], C_FIRE | (u32)p[4] << 8 | (u32)p[7] << 16,
             ((u32)p[5] | (u32)p[6] << 8) | ((u32)p[8] | (u32)p[9] << 8) << 16);
    } else if (p[2] == 0x40 && p[1] == 0x03) {
        n_rule++;
        if (p[3] < COIL_IDS) coil_n[node][p[3]]++;
        emit(ms, K_COIL, node, p[3], C_RULE, 0);
    } else if (p[2] == 0x4d && p[1] == 0x03) {
        n_off++;
        emit(ms, K_COIL, node, p[3], C_OFF, 0);
    }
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
        if (i == n) {
            n_retries++;
            emit(ms, K_FAULT, node, n > 2 ? p[2] : 0, F_RETRY, 0);
        }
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

/* ---- Spike 3: the bridge's frames around the node exchanges (built on every arch, so the tests reach it) ---- */
#define PEND_MS 1000u                         /* a node exchange with no answer by then: the board did not answer */
struct bf { u8 b[300]; u32 n; u8 in, esc; };
struct pend { u8 used; u16 len; u32 ms; u8 f[264]; };
static struct bf br_tx, br_rx;
static struct pend pend[256];                 /* the node exchanges out, by the bridge frame's id */
static u32 br_bad, br_last_ms;

/* Spike 3's node frame mask (s3bridge.unmask): its own inverse */
static void s3_unmask(unsigned node, u8 *d, u32 n)
{
    u8 m = (u8)((node & 0x0f) << 4 | (n & 0x0f));
    u32 j;
    for (j = 0; j < n; j++) d[j] ^= j & 1 ? (u8)~m : m;
}

/* an exchange whose answer came (r, rn) or never will (r = 0): decoded as Spike 2's request and reply */
static void s3_settle(struct pend *q, const u8 *r, u32 rn)
{
    q->used = 0;
    request(q->ms, q->f, q->len);
    if (r && rn && r[rn - 1] != 0x04) rx_bytes(r, rn);   /* status 0x04: the board did not answer (rest 0x55) */
    exchange_done();
}

static void s3_frame(u32 ms, const u8 *f, u32 n, int tx)
{
    unsigned cmd, id, s = 0, i;
    const u8 *p;
    u32 pl;
    for (i = 0; i < n; i++) s += f[i];
    if (n < 3 || (s & 0xff)) {                 /* cmd..sum must add to 0 */
        br_bad++;
        fault(ms, 0xff, n ? f[0] : 0, F_CHECKSUM, n | (u32)tx << 16);
        return;
    }
    cmd = f[0]; id = f[1]; p = f + 2; pl = n - 3;
    if (cmd != 0x41) {
        if (tx) { census_n[64][cmd]++; census_b[64][cmd] += n; }
        frame_change(ms, tx ? K_OUT : K_REPLY, 0xff, cmd, p, pl);
        return;
    }
    if (!tx) {                                 /* an answer: to the request with its id */
        if (pend[id].used) s3_settle(&pend[id], p, pl);
        return;
    }
    if (pl < 3 || pl < (u32)p[1] + 3u) return;
    {
        struct pend *q = &pend[id];
        u32 nn = p[1];
        if (q->used) s3_settle(q, 0, 0);       /* the id came round again with no answer to the last one */
        q->f[0] = (u8)(0x80 | (p[0] & 0x3f));
        q->f[1] = (u8)nn;
        mem_copy(q->f + 2, p + 2, nn);
        if (p[0] & 0x40) s3_unmask(p[0], q->f + 2, nn);
        q->f[2 + nn] = p[2 + nn];
        q->len = (u16)(nn + 3);
        q->ms = ms;
        if (p[2 + nn]) q->used = 1;
        else s3_settle(q, 0, 0);               /* no answer wanted (a coil, a lamp) */
    }
}

/* bridge bytes, either way: a frame from 02 to 03, unescaped */
static void s3_bytes(struct bf *f, u32 ms, const u8 *p, u32 n, int tx)
{
    while (n--) {
        u8 c = *p++;
        if (c == 0x02) { f->in = 1; f->n = 0; f->esc = 0; continue; }
        if (!f->in) continue;
        if (c == 0x03) { f->in = 0; s3_frame(ms, f->b, f->n, tx); continue; }
        if (c == 0x1b) { f->esc = 1; continue; }
        if (f->esc) { c &= 0x7f; f->esc = 0; }
        if (f->n < sizeof f->b) f->b[f->n++] = c;
        else f->in = 0;                        /* too long to be a frame: wait for the next 02 */
    }
    br_last_ms = ms;
}

/* exchanges out longer than PEND_MS (or all, at a gap in the bytes): no answer came */
static void s3_age(int all)
{
    unsigned i;
    for (i = 0; i < 256; i++)
        if (pend[i].used && (all || br_last_ms - pend[i].ms > PEND_MS)) {
            if (all) pend[i].used = 0;
            else s3_settle(&pend[i], 0, 0);
        }
}

/* the CPU board's SPI inputs (active low): a change is switch edges of SPI_NODE, 1 = pressed */
static struct board spi_board;
static void spi_in(u32 ms, const u8 *b, u32 n)
{
    u8 bits[8];
    u32 i;
    for (i = 0; i < 8; i++) bits[i] = i < n ? (u8)~b[i] : 0;
    switch_bits(ms, &spi_board, SPI_NODE, bits);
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
            br_tx.in = br_rx.in = 0;
            s3_age(1);
        }
        for (i = 0; i < n; i += k) {
            u32 j;
            k = n - i > sizeof buf ? sizeof buf : n - i;
            for (j = 0; j < k; j++) buf[j] = ring[(t + 8 + i + j) & (RING - 1)];
            if (hdr[6] == D_SPI) spi_in(ms, buf, k);
            else if (PR_S3) s3_bytes(hdr[6] == D_TX ? &br_tx : &br_rx, ms, buf, k, hdr[6] == D_TX);
            else if (hdr[6] == D_TX) tx_bytes(ms, buf, k);
            else rx_bytes(buf, k);
        }
        t += 8 + n;
    }
    if (PR_S3) s3_age(0);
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

static void flush(void);
static void file_end(const char *ending);
static void file_begin(void);
static char cur_base[sizeof HIST_DIR + 24];   /* HIST_DIR "/1764000000-003", the file being written (".part") */
static u32 hist_skipped, hist_state, hist_pruned;   /* records not written, HS_*, files the budget took */

static void marks_take(void)
{
    u32 t = mark_tail, h = mark_head;
    __sync_synchronize();
    for (; t != h; t++) {
        struct rec *r = &marks[t & (MARKS - 1)];
        if (r->kind == K_MARK && r->node == 1 && cur_base[0]) {   /* a game starts: it gets a file of its own */
            flush();
            file_end("rec");
            file_begin();
        }
        if (nrecs >= RECS) { dropped_recs++; continue; }
        recs[nrecs++] = *r;
        if (r->kind == K_MARK && (r->node == 2 || r->node == 4)) flush_wanted = 1;  /* game over, ball end */
        if (r->kind == K_MARK && r->node == 1) {                                       /* game start: counts anew */
            mem_zero(sw_n, sizeof sw_n);
            mem_zero(sw_ms, sizeof sw_ms);
            mem_zero(co_n, sizeof co_n);
            mem_zero(co_ms, sizeof co_ms);
            counts_from = r->ms;
            counts_game = 1;
        }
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

/* PAD-1802: the totals since the game opened the bus, for the mode runtime's health numbers. size first (the
 * caller's sizeof), so fields can be added later; fills what both sides know and returns the size it filled.
 * top[] holds the coils fired most (fires and fires by rule), busiest first: node << 8 | index, then the count. */
struct pad_rec_counts {
    u32 size;
    u32 fires, rules, offs, edges, faults;    /* coil fires, fires by rule, offs; switch edges; board faults (no
                                               * answer, short answer, bad checksum, error status, lost frames) */
    u32 retries;                              /* requests the game sent again */
    u32 lost_bytes, dropped, throttled;       /* the recorder's own: ring bytes lost, records dropped, rate-capped */
    u32 written_bytes, bus_bytes;
    u32 ntop, top_id[8], top_n[8];
};
__attribute__((visibility("default"))) u32 pad_rec_counts(struct pad_rec_counts *c)
{
    struct pad_rec_counts o;
    u32 node, i, j, want;
    if (!c || c->size < 4) return 0;
    want = c->size < sizeof o ? c->size : (u32)sizeof o;
    mem_zero(&o, sizeof o);
    o.size = want;
    o.fires = n_fire;
    o.rules = n_rule;
    o.offs = n_off;
    o.edges = n_edges;
    o.faults = n_faults;
    o.retries = n_retries;
    o.lost_bytes = lost_bytes;
    o.dropped = dropped_recs + marks_lost;
    o.throttled = throttled;
    o.written_bytes = written_bytes;
    o.bus_bytes = bus_bytes;
    for (node = 0; node < 64; node++)
        for (i = 0; i < COIL_IDS; i++) {
            u32 n = coil_n[node][i];
            if (!n) continue;
            for (j = o.ntop; j > 0 && o.top_n[j - 1] < n; j--)
                if (j < 8) { o.top_n[j] = o.top_n[j - 1]; o.top_id[j] = o.top_id[j - 1]; }
            if (j < 8) {
                o.top_n[j] = n;
                o.top_id[j] = node << 8 | i;
                if (o.ntop < 8) o.ntop++;
            }
        }
    mem_copy(c, &o, want);
    return want;
}

/* ---- to the card ---- */
static void put_digits(char *b, u32 *k, u32 v)
{
    char d[12];
    int n = 0;
    do { d[n++] = (char)('0' + v % 10); v /= 10; } while (v);
    while (n) b[(*k)++] = d[--n];
}

static void put_u(char *b, u32 *k, const char *label, u32 v)
{
    while (*label) b[(*k)++] = *label++;
    put_digits(b, k, v);
    b[(*k)++] = '\n';
}

/* PAD-1802: "coil_top <board>.<coil>:<fires>,..." - the 5 coils fired most, as the health line has them */
static void put_top(char *b, u32 *k)
{
    struct pad_rec_counts c;
    const char *label = "coil_top ";
    u32 i;
    mem_zero(&c, sizeof c);
    c.size = sizeof c;
    pad_rec_counts(&c);
    while (*label) b[(*k)++] = *label++;
    for (i = 0; i < c.ntop && i < 5; i++) {
        if (i) b[(*k)++] = ',';
        put_digits(b, k, c.top_id[i] >> 8);
        b[(*k)++] = '.';
        put_digits(b, k, c.top_id[i] & 0xff);
        b[(*k)++] = ':';
        put_digits(b, k, c.top_n[i]);
    }
    if (!c.ntop) b[(*k)++] = '-';
    b[(*k)++] = '\n';
}

#define STATUS_ROOM 1024u

static u32 status_text(char *b)                /* b holds STATUS_ROOM; the text's length */
{
    u32 k = 0;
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
    put_u(b, &k, "coil_fires ", n_fire);
    put_u(b, &k, "coil_rules ", n_rule);
    put_u(b, &k, "coil_offs ", n_off);
    put_u(b, &k, "switch_edges ", n_edges);
    put_u(b, &k, "faults ", n_faults);
    put_u(b, &k, "retries ", n_retries);
    put_u(b, &k, "history ", hist_state);          /* HS_*: 0 writing, 1 off, 2 card nearly full, 3 no folder */
    put_u(b, &k, "history_skipped ", hist_skipped);
    put_u(b, &k, "history_pruned ", hist_pruned);
    if (PR_S3) put_u(b, &k, "bridge_bad_frames ", br_bad);
    put_top(b, &k);
    return k;
}

static void status_write(void)
{
    char b[STATUS_ROOM];
    u32 k = status_text(b);
    int fd = h_open(STATUS_PATH, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0) return;
    h_write(fd, b, k);
    h_close(fd);
}

/* the session's own TEXT (the recorder, the game), written after every SESSION header so each file reads alone */
static struct rec sess[24];
static u32 nsess;

/* ---- the history folder (PAD-1790) ---- */
#define NAME_LEN 14u                          /* "1764000000-003" */
#define O_DIRECTORY_ARM 040000

static u32 file_no, file_written;
static struct rec snap[64];                   /* each board's switches when the file began */
static u32 nsnap;

static u32 str_len(const char *s) { u32 n = 0; while (s[n]) n++; return n; }

static int str_eq(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}

static void str_cat(char *d, const char *s)
{
    d += str_len(d);
    while ((*d++ = *s++)) {}
}

/* base (HIST_DIR "/" name) + ending, into out */
static void path_of(char *out, const char *base, const char *ending)
{
    out[0] = 0;
    str_cat(out, base);
    str_cat(out, ".");
    str_cat(out, ending);
}

static void put_dec(char *d, u32 v, int width)
{
    int i;
    for (i = width - 1; i >= 0; i--) { d[i] = (char)('0' + v % 10); v /= 10; }
}

static u32 wall_now(void)
{
    struct ts wall;
    clock_gettime(0 /* CLOCK_REALTIME */, &wall);
    return (u32)wall.sec;
}

/* the partition's size and what is free, in KB (0, 0 when it can't be read) */
static void hist_space(u32 *total_kb, u32 *free_kb)
{
#if PR_S3
    u64 b[15];                                /* struct statfs on aarch64: 64-bit words */
    u64 blocks, avail;
    u32 bs;
    *total_kb = *free_kb = 0;
    if (syscall(43 /* statfs */, HIST_DIR, b) != 0) return;
    bs = (u32)b[1];
    blocks = b[2];
    avail = b[4];
#else
    u32 b[21];                                /* struct statfs64 on 32-bit ARM: 84 bytes, packed to 4 */
    u64 blocks, avail;
    u32 bs;
    *total_kb = *free_kb = 0;
    if (syscall(266 /* statfs64 */, HIST_DIR, sizeof b, b) != 0) return;
    bs = b[1];
    blocks = (u64)b[2] | (u64)b[3] << 32;
    avail = (u64)b[6] | (u64)b[7] << 32;
#endif
    if (bs < 1024u) return;
    *total_kb = (u32)(blocks * (bs / 1024u));
    *free_kb = (u32)(avail * (bs / 1024u));
}

static u32 read_number(const char *path)       /* a decimal number in a small file; 0 when none */
{
    char b[16];
    long n, i;
    u32 v = 0;
    int fd = h_open(path, 0 /* O_RDONLY */ | O_CLOEXEC, 0);
    if (fd < 0) return 0;
    n = h_read(fd, b, sizeof b);
    h_close(fd);
    for (i = 0; i < n && b[i] >= '0' && b[i] <= '9'; i++) v = v * 10u + (u32)(b[i] - '0');
    return v;
}

static u32 hist_budget_kb(void)
{
    u32 kb = read_number(HIST_DIR "/budget"), total, avail;
    if (!kb) kb = HIST_BUDGET;
    hist_space(&total, &avail);
    if (total && kb > total / 8u) kb = total / 8u;   /* a small card: never more than an eighth of it */
    return kb;
}

/* recording off, or the card too full to write: nothing goes to the card (HS_*) */
static void hist_wipe(void);

static u32 hist_check(void)
{
    u32 total, avail;
    if (h_access(HIST_DIR "/wipe", 0) == 0) hist_wipe();
    if (h_access(HIST_DIR "/off", 0) == 0) return HS_OFF;
    hist_space(&total, &avail);
    if (!total) return HS_NODIR;
    if (avail < HIST_FLOOR) return HS_FULL;
    return HS_WRITING;
}

struct hfile { char name[NAME_LEN + 8]; u32 kb; u8 crash, cut; };
static struct hfile hfiles[HIST_MAX + 64];

static int ends_with(const char *s, const char *e)
{
    u32 a = str_len(s), b = str_len(e);
    u32 i;
    if (a < b) return 0;
    for (i = 0; i < b; i++) if (s[a - b + i] != e[i]) return 0;
    return 1;
}

/* the history's files (not the one being written), oldest first; leftover ".part" files become ".cut" when asked */
static u32 hist_list(int cut_parts)
{
    static u8 buf[4096];
    u32 n = 0, i, j;
    long got;
    int fd = h_open(HIST_DIR, 0 /* O_RDONLY */ | O_DIRECTORY_ARM | O_CLOEXEC, 0);
    if (fd < 0) return 0;
    while ((got = syscall(H_SYS_GETDENTS64, fd, buf, sizeof buf)) > 0) {
        long off = 0;
        while (off < got) {
            u8 *d = buf + off;
            u16 reclen = (u16)(d[16] | d[17] << 8);
            const char *name = (const char *)d + 19;
            off += reclen;
            if (str_len(name) < NAME_LEN + 4 || str_len(name) > NAME_LEN + 6 || name[10] != '-') continue;
            if (n >= HIST_MAX + 64) continue;
            {
                char p[sizeof HIST_DIR + 32];
                struct hfile *h = &hfiles[n];
                int f;
                long len;
                p[0] = 0; str_cat(p, HIST_DIR "/"); str_cat(p, name);
                if (ends_with(name, ".part")) {
                    char q[sizeof HIST_DIR + 32];
                    u32 k;
                    if (cur_base[0]) {
                        char c[sizeof HIST_DIR + 32];
                        path_of(c, cur_base, "part");
                        if (str_eq(c, p)) continue;   /* the one being written */
                    }
                    if (!cut_parts) continue;
                    q[0] = 0; str_cat(q, HIST_DIR "/");
                    k = str_len(q);
                    for (j = 0; j < NAME_LEN; j++) q[k + j] = name[j];
                    q[k + NAME_LEN] = 0;
                    str_cat(q, ".cut");
                    if (h_rename(p, q) != 0) continue;
                    mem_copy(p, q, sizeof q);
                    h->cut = 1;
                } else if (ends_with(name, ".rec")) {
                    h->cut = 0;
                } else if (ends_with(name, ".crash")) {
                    h->cut = 0;
                } else if (ends_with(name, ".cut")) {
                    h->cut = 1;
                } else {
                    continue;
                }
                h->crash = ends_with(p, ".crash");
                mem_copy(h->name, p + sizeof HIST_DIR, str_len(p) - sizeof HIST_DIR + 1);
                f = h_open(p, 0 | O_CLOEXEC, 0);
                len = f >= 0 ? h_lseek(f, 0, 2) : 0;
                if (f >= 0) h_close(f);
                h->kb = (u32)((len + 1023) / 1024);
                n++;
            }
        }
    }
    h_close(fd);
    for (i = 1; i < n; i++)                   /* oldest first: the names begin with the second they began */
        for (j = i; j > 0; j--) {
            u32 k;
            int later = 0;
            for (k = 0; k < NAME_LEN; k++)
                if (hfiles[j - 1].name[k] != hfiles[j].name[k]) {
                    later = hfiles[j - 1].name[k] > hfiles[j].name[k];
                    break;
                }
            if (!later) break;
            {
                struct hfile t = hfiles[j];
                hfiles[j] = hfiles[j - 1];
                hfiles[j - 1] = t;
            }
        }
    return n;
}

/* under the budget and the file count: the oldest first, crash games only when nothing else is left */
/* PAD-1790: a "wipe" file in the folder asks for the history to go (the service menu's GAME HISTORY at Clear, through
 * the mode runtime): every file, the one being written too, whose next write starts it again, whole */
static void hist_wipe(void)
{
    char p[sizeof HIST_DIR + 32];
    u32 n = hist_list(0), i;
    for (i = 0; i < n; i++) {
        p[0] = 0;
        str_cat(p, HIST_DIR "/");
        str_cat(p, hfiles[i].name);
        h_unlink(p);
    }
    if (cur_base[0]) {
        path_of(p, cur_base, "part");
        h_unlink(p);
    }
    h_unlink(HIST_DIR "/wipe");
}

static void hist_prune(int cut_parts)
{
    u32 n = hist_list(cut_parts), budget = hist_budget_kb(), total = 0, count = n, i, pass;
    if (cur_base[0]) {                        /* the file being written counts too */
        char c[sizeof HIST_DIR + 32];
        int f;
        path_of(c, cur_base, "part");
        f = h_open(c, 0 | O_CLOEXEC, 0);
        if (f >= 0) { total += (u32)((h_lseek(f, 0, 2) + 1023) / 1024); h_close(f); count++; }
    }
    for (i = 0; i < n; i++) total += hfiles[i].kb;
    for (pass = 0; pass < 2; pass++)
        for (i = 0; i < n && (total > budget || count > HIST_MAX); i++) {
            char p[sizeof HIST_DIR + 32];
            if (!hfiles[i].name[0] || hfiles[i].crash != pass) continue;
            p[0] = 0; str_cat(p, HIST_DIR "/"); str_cat(p, hfiles[i].name);
            if (h_unlink(p) == 0) {
                total -= hfiles[i].kb < total ? hfiles[i].kb : total;
                count--;
                hist_pruned++;
            }
            hfiles[i].name[0] = 0;
        }
}

/* the file being written gets its ending: "rec", "crash" (signal-safe: one rename) */
static void file_end(const char *ending)
{
    char a[sizeof HIST_DIR + 32], b[sizeof HIST_DIR + 32];
    if (!cur_base[0] || !file_written) return;
    path_of(a, cur_base, "part");
    path_of(b, cur_base, ending);
    h_rename(a, b);
    file_written = 0;
}

/* a fresh file from now on: named for this second; each board's switches kept for its top */
static void file_begin(void)
{
    u32 i, k;
    k = str_len(HIST_DIR);
    mem_copy(cur_base, HIST_DIR "/", k + 2);
    put_dec(cur_base + k + 1, wall_now(), 10);
    cur_base[k + 11] = '-';
    put_dec(cur_base + k + 12, file_no++ % 1000u, 3);
    cur_base[k + 15] = 0;
    file_written = 0;
    nsnap = 0;
    for (i = 0; i < 64; i++)
        if (boards[i].have_bits) {
            struct rec *r = &snap[nsnap++];
            r->ms = now_ms(); r->kind = K_SWSTATE; r->node = (u8)i; r->id = 0;
            r->a = le32(boards[i].bits); r->b = le32(boards[i].bits + 4);
        }
    hist_prune(0);
}

/* the recorder thread's first job: the folder, the old two files moved in, a file left unfinished marked ".cut" */
static void hist_start(void)
{
    char a[sizeof HIST_DIR + 32];
    h_mkdir(HIST_DIR);
    a[0] = 0; str_cat(a, HIST_DIR "/0000000001-000.rec");
    h_rename(OLD_FILE ".1", a);    /* their own headers say when they were; the names keep them oldest */
    a[0] = 0; str_cat(a, HIST_DIR "/0000000002-000.rec");
    h_rename(OLD_FILE, a);
    hist_prune(1);
    file_begin();
}

static int file_open(void)
{
    long len;
    char p[sizeof HIST_DIR + 32];
    if (file_fd >= 0) return 1;
    if (!cur_base[0]) return 0;
    path_of(p, cur_base, "part");
    file_fd = h_open(p, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
    if (file_fd < 0) return 0;
    len = h_lseek(file_fd, 0, 2 /* SEEK_END */);
    if (len >= (long)CAP) {                   /* a very long game goes on in a fresh file */
        h_close(file_fd);
        file_fd = -1;
        file_end("rec");
        file_begin();
        path_of(p, cur_base, "part");
        file_fd = h_open(p, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
        if (file_fd < 0) return 0;
        len = 0;
    }
    if (len == 0) {                           /* a new file (or one the app wiped): it starts with the session */
        struct rec h;
        h.ms = 0; h.kind = sessions_written ? K_SESSION_CONT : K_SESSION; h.node = FORMAT;
        h.id = 16; h.a = MAGIC; h.b = game_start_unix;
        if (h_write(file_fd, &h, 16) == 16) written_bytes += 16;
        if (nsess && h_write(file_fd, sess, nsess * 16u) > 0) written_bytes += nsess * 16u;
        if (nsnap && h_write(file_fd, snap, nsnap * 16u) > 0) written_bytes += nsnap * 16u;
        sessions_written = 1;
    }
    file_written = 1;
    return 1;
}

static void flush(void)
{
    u32 off = 0;
    if (!nrecs) return;
    hist_state = hist_check();
    if (hist_state != HS_WRITING) {           /* off, or the card nearly full: counted, not written */
        hist_skipped += nrecs;
        nrecs = 0;
        return;
    }
    if (!file_open()) { hist_skipped += nrecs; nrecs = 0; return; }
    while (off < nrecs) {
        long w = h_write(file_fd, (const u8 *)recs + off * 16u, (nrecs - off) * 16u);
        if (w <= 0) break;
        off += (u32)w / 16u;
        written_bytes += (u32)w;
    }
    writes++;
    nrecs = 0;
    h_close(file_fd);                      /* closed between writes: nothing is left open on the card */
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

/* ---- PAD-1791: the live stream, for the app's Machine health page ----
 * The app makes LIVE_PATH, a FIFO, and reads it for as long as its page is open. Twice a second the recorder tries
 * to open it for writing without waiting: with no FIFO, or nobody reading it, the open fails and nothing else
 * happens. Once open, it writes a hello (a SESSION header, the session's texts, each board's state, the switches as
 * they are now and this game's counts), then every 20 ms the records made since. A write never waits: when the
 * reader is behind and the pipe is full, those records are left out and counted (a K_LIVE id 2 says how many). When
 * the reader goes, the write fails and the FIFO is closed. Writes are whole records, at most PIPE_BUF bytes at a
 * time, so the pipe never holds half a record. Only the recorder's own thread writes here; it blocks SIGPIPE for
 * itself so a reader going away is an error it reads, never a signal. */
static int live_fd = -1;
static u32 live_from, live_lost, live_said;

static int live_put(const struct rec *r, u32 n)
{
    while (n && live_fd >= 0) {
        u32 k = n > 256u ? 256u : n;          /* 4096 bytes: PIPE_BUF, so one write is all or nothing */
        long w = real_write(live_fd, r, k * 16u);
        if (w != (long)(k * 16u)) {
            int e = w < 0 ? *__errno_location() : 0;
            if (w < 0 && e == 11 /* EAGAIN */) {
                live_lost += k;
            } else {                          /* the reader went (EPIPE), or a short write: stop here */
                real_close(live_fd);
                live_fd = -1;
                return 0;
            }
        }
        r += k;
        n -= k;
    }
    return live_fd >= 0;
}

static void live_one(unsigned kind, unsigned node, unsigned id, u32 a, u32 b, u32 ms)
{
    struct rec r;
    r.ms = ms; r.kind = (u8)kind; r.node = (u8)node; r.id = (u16)id; r.a = a; r.b = b;
    live_put(&r, 1);
}

static void live_hello(u32 ms)
{
    unsigned n, c;
    live_one(K_SESSION, FORMAT, 16, MAGIC, game_start_unix, 0);
    if (nsess) live_put(sess, nsess);
    live_one(K_LIVE, 0, 1, counts_from, counts_game, ms);
    for (n = 0; n < 64 && live_fd >= 0; n++) {
        struct board *b = &boards[n];
        if (!b->answered && !b->have_bits && !b->faults_all) continue;
        live_one(K_BOARD, n, 0, b->answered | (u32)b->faulted << 1 | (u32)b->have_bits << 2, b->faults_all, ms);
        if (b->have_bits) live_one(K_SWSTATE, n, 0, le32(b->bits), le32(b->bits + 4), ms);
    }
    for (n = 0; n < CNT_NODES && live_fd >= 0; n++)
        for (c = 0; c < 64; c++) {
            if (sw_n[n][c][0] || sw_n[n][c][1])
                live_one(K_SWCOUNT, n, c, sw_n[n][c][0] | (u32)sw_n[n][c][1] << 16, sw_ms[n][c], ms);
            if (co_n[n][c]) live_one(K_COILCOUNT, n, c, co_n[n][c], co_ms[n][c], ms);
        }
}

static int is_fifo(int fd)
{
    u32 st[32];                               /* struct stat64 (ARM EABI) or stat (aarch64): st_mode the fifth word */
    if (syscall(PR_SYS_FSTAT, fd, st) != 0) return 0;
    return (st[4] & 0170000u) == 0010000u;
}

static void live_cycle(u32 ms, int look)
{
    if (live_fd < 0) {
        int fd;
        if (!look) return;
        fd = real_open(LIVE_PATH, O_WRONLY | O_NONBLOCK | O_CLOEXEC, 0);
        if (fd < 0) return;                   /* no FIFO, or nobody reading it: the usual case, and all it costs */
        if (!is_fifo(fd)) { real_close(fd); return; }
        live_fd = fd;
        live_lost = live_said = 0;
        live_hello(ms);
        return;                               /* what came before the hello is in its counts and states */
    }
    if (live_from < nrecs) live_put(recs + live_from, nrecs - live_from);
    if (live_lost != live_said && live_fd >= 0) {
        u32 more = live_lost - live_said;
        live_said = live_lost;
        live_one(K_LIVE, 0, 2, more, 0, ms);
    }
    if (look && live_fd >= 0) live_one(K_LIVE, 0, 3, 0, 0, ms);   /* still here (and a reader gone is found) */
}

static u32 last_flush_ms, last_census_ms;
static volatile u32 cycle_lock;
static u32 live_look;

static void cycle(int final)
{
    u32 ms;
    if (__sync_lock_test_and_set(&cycle_lock, 1)) return;
    pump();
    marks_take();
    ms = now_ms();
    frames_due(ms, final);
    if (!final) live_cycle(ms, ++live_look % 25u == 0);    /* the recorder's thread only; the FIFO looked for 2x a second */
    if (final || flush_wanted || ms - last_flush_ms >= 60000u) {
        if (final || ms - last_census_ms >= 60000u) {
            census_out(ms);
            last_census_ms = ms;
        }
        emit(ms, K_STATS, 0, STAT_LOST, lost_bytes, dropped_recs + marks_lost);
        emit(ms, K_STATS, 0, STAT_COST, copy_us, thread_us = thread_cpu_us());
        emit(ms, K_STATS, 0, STAT_WRITTEN, written_bytes, writes);
        emit(ms, K_STATS, 0, STAT_THROTTLED, throttled, bus_bytes);
        emit(ms, K_STATS, 0, STAT_HISTORY, hist_skipped, hist_state);
        flush();
        status_write();
        flush_wanted = 0;
        last_flush_ms = ms;
    }
    live_from = nrecs;
    __sync_lock_release(&cycle_lock);
}

static void *recorder(void *arg)
{
    struct ts nap = { 0, 20000000 };
    struct { int prio; } sp = { 0 };
    unsigned n = 0;
    u32 pipe_mask[2] = { 1u << 12 /* SIGPIPE */, 0 };
    (void)arg;
    syscall(PR_SYS_SCHED, 0, 5 /* SCHED_IDLE */, &sp);
    syscall(PR_SYS_SIGMASK, 0 /* SIG_BLOCK */, pipe_mask, 0, 8);   /* this thread only: PAD-1791 */
    while (__sync_lock_test_and_set(&cycle_lock, 1)) nanosleep(&nap, 0);
    hist_start();                             /* here, not in the game's open(): the game never waits for it */
    __sync_lock_release(&cycle_lock);
    for (;;) {
        nanosleep(&nap, 0);
        /* once a second: asked to write now? (one unlink: it succeeds only when the file was there) */
        if (++n % 50u == 0 && cr_unlink(FLUSH_PATH) == 0) flush_wanted = 1;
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
    file_end("rec");
}

/* ==== PAD-1788's crash records, game starts and hangs, moved here by PAD-1787 ===================================
 * They were in PAD's mode runtime (PAD-1788), so a card with remote access and none of our modes had none. Here
 * they come with the recorder, on every card PAD sets up. Written by the game process itself into /dump/pad_crashes:
 *   crash-NN.txt  one record a crash, NN = (crash number - 1) % CR_KEEP, so the last 20 are kept. Its first lines are
 *                 "key: value" (number, time, when, summary, signal, sent by, whose, where, mode, game, program,
 *                 runtime, recorder, uptime, memory, thread); then the registers, the return addresses found on the
 *                 crashing thread's stack (each with the module it falls in), and the mode log's last lines.
 *   run           this run: its boot, its start, its pid and its state (running, crashed N, hung, exited CODE).
 *   counts        game starts, crashes, hangs and machine starts, since `since`.
 *   starts.log    a line a game start and its reason (64 KB, then starts.log.1).
 *   hangs.log     a block a stall of more than CR_HANG_MS, and a line when the game went on.
 *   restart.why   "send <time>" / "app <time>" / "reboot-send <time>" / "reboot-app <time>": left by the app just
 *                 before it restarts the game or the machine, read and removed by the next start.
 *
 * WHOSE CODE IT WAS: PAD's mode library, the game, a PAD add-on (the boot menu, the remote buttons, this) or a
 * system library. A fault inside a system library is put on the first caller that is not one. A signal another
 * program sent (kill -SEGV) is said to be that, with the sender's pid and name.
 *
 * THE HANDLER is async-signal-safe: syscalls only (cr_open and friends, not this preload's own wrappers), no
 * allocation, no stdio. Afterwards the action that was there before is put back and the signal goes on: the
 * kernel's core and game_monitor's restart happen as they always did. A handler the game sets later is noticed by
 * the watchdog (every 2 s) and kept as the one ours hands on to. A crash also puts a CRASH mark in the flight record
 * and writes out what the recorder still held, so the record runs up to the crash.
 *
 * HANGS: the heartbeat is the game's 60 Hz tick when PAD's mode runtime is there (pad_rec_tick); without it, the
 * game writing to its boards. A thread looks four times a second; a heartbeat that has not come for CR_HANG_MS is a
 * hang mark, with the stuck thread's own registers and stack (asked for with SIGPROF, when the game uses no SIGPROF
 * of its own), and a line when it goes on.
 *
 * WHAT ONLY THE RUNTIME KNOWS (the game's name and version, which of PAD's modes ran, mode.log's last lines) it
 * hands over with pad_rec_crash_feed(); the lines for mode.log go back the same way. Only the game itself is armed:
 * the program the preload is loaded into must be called "game". A mode library from v1.694.3, which kept the records
 * itself, is left to it. */
#ifndef CR_DIR
#define CR_DIR         "/dump/pad_crashes"
#endif
#define CR_KEEP        20
#ifndef CR_HANG_MS
#define CR_HANG_MS     5000
#endif
#define CR_SIGPROF     27
#define CR_O_TRUNC     01000
#define CR_SA_SIGINFO  4
#define CR_SA_ONSTACK  0x08000000
#define CR_SA_RESTART  0x10000000
#if PR_S3                                  /* aarch64: the generic numbers, and only the *at calls for paths */
#define CR_AT          -100l                 /* AT_FDCWD */
#define CR_SYS_EXIT_GROUP 94
#define CR_SYS_GETPID  172
#define CR_SYS_MKDIRAT 34
#define CR_SYS_READLINKAT 78
#define CR_SYS_FSYNC   82
#define CR_SYS_NANOSLEEP 101
#define CR_SYS_TGKILL  131
#define CR_SYS_PIPE2   59
#define CR_SYS_READ    63
#define CR_SYS_WRITE   64
#define CR_SYS_OPENAT  56
#define CR_SYS_CLOSE   57
#define CR_SYS_UNLINKAT 35
#define CR_SYS_LSEEK   62
#define CR_SYS_RENAMEAT 38
#define CR_SYS_GETTID  178
#define CR_SYS_SYSLOG  116
#else                                     /* 32-bit ARM EABI */
#define CR_SYS_EXIT_GROUP 248
#define CR_SYS_GETPID  20
#define CR_SYS_MKDIR   39
#define CR_SYS_READLINK 85
#define CR_SYS_FSYNC   118
#define CR_SYS_NANOSLEEP 162
#define CR_SYS_TGKILL  268
#define CR_SYS_PIPE2   359
#define CR_SYS_READ    3
#define CR_SYS_WRITE   4
#define CR_SYS_OPEN    5
#define CR_SYS_CLOSE   6
#define CR_SYS_UNLINK  10
#define CR_SYS_LSEEK   19
#define CR_SYS_RENAME  38
#define CR_SYS_GETTID  224
#define CR_SYS_SYSLOG  103
#endif
#define CR_MAPS_MAX    3000                 /* a game has well over a thousand (each scene file it maps) */

struct cr_sigaction {                      /* glibc's struct sigaction (32-bit ARM and aarch64 alike) */
    void (*h)(int, void *, void *);
    unsigned long mask[128 / sizeof(unsigned long)];
    int flags;
    void (*restorer)(void);
};
extern int sigaction(int, const struct cr_sigaction *, struct cr_sigaction *);
extern int sigaltstack(const void *, void *);

/* the files, by syscall: nothing here goes through this preload's own open/read/write, or through libc's buffers */
#if PR_S3
static int cr_open(const char *p, int flags, int mode) { return (int)syscall(CR_SYS_OPENAT, CR_AT, p, flags, mode); }
static int cr_rename(const char *a, const char *b) { return (int)syscall(CR_SYS_RENAMEAT, CR_AT, a, CR_AT, b); }
static int cr_unlink(const char *p) { return (int)syscall(CR_SYS_UNLINKAT, CR_AT, p, 0); }
static void cr_mkdir(const char *p) { syscall(CR_SYS_MKDIRAT, CR_AT, p, 0755); }
static long cr_readlink(const char *p, char *b, unsigned long n) { return syscall(CR_SYS_READLINKAT, CR_AT, p, b, n); }
#else
static int cr_open(const char *p, int flags, int mode) { return (int)syscall(CR_SYS_OPEN, p, flags, mode); }
static int cr_rename(const char *a, const char *b) { return (int)syscall(CR_SYS_RENAME, a, b); }
static int cr_unlink(const char *p) { return (int)syscall(CR_SYS_UNLINK, p); }
static void cr_mkdir(const char *p) { syscall(CR_SYS_MKDIR, p, 0755); }
static long cr_readlink(const char *p, char *b, unsigned long n) { return syscall(CR_SYS_READLINK, p, b, n); }
#endif
static long cr_read(int fd, void *b, unsigned long n) { return syscall(CR_SYS_READ, fd, b, n); }
static long cr_write(int fd, const void *b, unsigned long n) { return syscall(CR_SYS_WRITE, fd, b, n); }
static int cr_close(int fd) { return (int)syscall(CR_SYS_CLOSE, fd); }
static long cr_lseek(int fd, long off, int how) { return syscall(CR_SYS_LSEEK, fd, off, how); }
static int cr_eq(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}
static unsigned long cr_ms(void)
{
    struct ts t;
    clock_gettime(1 /* CLOCK_MONOTONIC */, &t);
    return (unsigned long)t.sec * 1000ul + (unsigned long)(t.nsec / 1000000);
}

/* PAD's mode runtime, when the game has it, tells the records what only it knows (pad_rec_crash_feed). Without it
 * the records still come: the game, the program, the registers, the calls and whose code it was. */
struct pad_rec_feed {
    unsigned size;                                /* sizeof, so later fields can be added */
    const void *self;                             /* an address in the runtime: its code is "PAD's mode library" */
    const char *game, *version, *build;           /* the port's game and version; the runtime's build id */
    void (*modes)(int fd);                        /* "mode: ...\n", which of PAD's modes ran */
    int (*mode_now)(char *out, int cap);          /* the mode whose callback was running; 0 when none */
    void (*log_tail)(int fd);                     /* "last mode log lines:\n" and the lines */
    void (*log)(const char *line);                /* a line into mode.log; safe in a signal handler */
};
static const struct pad_rec_feed *volatile cr_feed;
static volatile long cr_fed_tid;                   /* the runtime's tick thread, once its tick has come */

static const int cr_sigs[] = { 4, 6, 7, 8, 11 };       /* SIGILL, SIGABRT, SIGBUS, SIGFPE, SIGSEGV */
#define CR_NSIGS ((int)(sizeof cr_sigs / sizeof cr_sigs[0]))

static int cr_on;
static char cr_boot[40], cr_exe[160], cr_started_line[256];
static long cr_start_t, cr_since;
static unsigned cr_starts, cr_crashes, cr_hangs, cr_reboots;
static volatile unsigned cr_ticks;
static volatile long cr_tick_tid;
static struct cr_sigaction cr_prev[32];
static volatile int cr_handing;
static volatile int cr_busy, cr_exited, cr_hang_req, cr_hang_done, cr_handlers_said;
static void cr_on_signal(int sig, void *info, void *ucv);

/* ---- the writer: text into a file, a buffer at a time ---------------------------------------------------- */
struct cr_w { int fd, n; char b[1024]; };
static void cr_flush(struct cr_w *w)
{
    if (w->n && w->fd >= 0) cr_write(w->fd, w->b, (unsigned long)w->n);
    w->n = 0;
}
static void cr_c(struct cr_w *w, char c)
{
    if (w->n == (int)sizeof w->b) cr_flush(w);
    w->b[w->n++] = c;
}
static void cr_s(struct cr_w *w, const char *s)
{
    if (s) while (*s) cr_c(w, *s++);
}
static void cr_sn(struct cr_w *w, const char *s, int n)
{
    if (s) while (n-- > 0 && *s) cr_c(w, *s++);
}
static void cr_u(struct cr_w *w, unsigned long v)
{
    char t[24];
    int i = 0;
    do t[i++] = (char)('0' + v % 10); while ((v /= 10));
    while (i) cr_c(w, t[--i]);
}
static void cr_d(struct cr_w *w, long v)
{
    if (v < 0) { cr_c(w, '-'); v = -v; }
    cr_u(w, (unsigned long)v);
}
static void cr_hex(struct cr_w *w, unsigned long v, int digits)
{
    int i;
    cr_s(w, "0x");
    if (!digits) { unsigned long t = v; digits = 1; while (t >>= 4) digits++; }
    for (i = digits - 1; i >= 0; i--) cr_c(w, "0123456789abcdef"[(v >> (i * 4)) & 15]);
}
static void cr_x(struct cr_w *w, unsigned long v) { cr_hex(w, v, (int)sizeof v * 2); }

/* "2026-12-01 14:03:22 UTC", from seconds since 1970 (the days by Howard Hinnant's civil_from_days) */
static void cr_date(struct cr_w *w, long t)
{
    long z = t / 86400 + 719468, era = z / 146097, y;
    unsigned long doe = (unsigned long)(z - era * 146097), yoe, doy, mp, d, m, s = (unsigned long)(t % 86400);
    yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    y = (long)yoe + era * 400;
    doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    mp = (5 * doy + 2) / 153;
    d = doy - (153 * mp + 2) / 5 + 1;
    m = mp < 10 ? mp + 3 : mp - 9;
    y += m <= 2;
    cr_d(w, y);
    cr_c(w, '-'); cr_c(w, (char)('0' + m / 10)); cr_c(w, (char)('0' + m % 10));
    cr_c(w, '-'); cr_c(w, (char)('0' + d / 10)); cr_c(w, (char)('0' + d % 10));
    cr_c(w, ' '); cr_c(w, (char)('0' + s / 36000)); cr_c(w, (char)('0' + s / 3600 % 10));
    cr_c(w, ':'); cr_c(w, (char)('0' + s % 3600 / 600)); cr_c(w, (char)('0' + s % 600 / 60));
    cr_c(w, ':'); cr_c(w, (char)('0' + s % 60 / 10)); cr_c(w, (char)('0' + s % 10));
    cr_s(w, " UTC");
}

static long cr_now(void)
{
    struct { long s, ns; } t;
    clock_gettime(0, &t);                       /* CLOCK_REALTIME */
    return t.s;
}

/* a small file, whole, NUL-ended; its length (0 when there is none) */
static int cr_slurp(const char *path, char *buf, int cap)
{
    int fd = cr_open(path, 0, 0), n = 0;
    long k;
    if (fd >= 0) {
        while (n < cap - 1 && (k = cr_read(fd, buf + n, (unsigned long)(cap - 1 - n))) > 0) n += (int)k;
        cr_close(fd);
    }
    buf[n] = 0;
    return n;
}

static int cr_open_w(struct cr_w *w, const char *path, int append)
{
    w->n = 0;
    w->fd = cr_open(path, O_WRONLY | O_CREAT | (append ? O_APPEND : CR_O_TRUNC), 0644);
    return w->fd >= 0;
}
static void cr_close_w(struct cr_w *w)
{
    cr_flush(w);
    if (w->fd >= 0) {
        syscall(CR_SYS_FSYNC, w->fd);
        cr_close(w->fd);
    }
    w->fd = -1;
}

/* a "key value" line's number in buf (fallback when there is none) */
static long cr_val(const char *buf, const char *key, long fallback)
{
    const char *p = buf;
    while (*p) {
        const char *k = key, *q = p;
        while (*k && *q == *k) { k++; q++; }
        if (!*k && *q == ' ') {
            long v = 0;
            int neg = 0;
            q++;
            if (*q == '-') { neg = 1; q++; }
            if (*q < '0' || *q > '9') return fallback;
            while (*q >= '0' && *q <= '9') v = v * 10 + (*q++ - '0');
            return neg ? -v : v;
        }
        while (*p && *p != '\n') p++;
        if (*p) p++;
    }
    return fallback;
}
/* a "key value" line's value, to the end of its line */
static int cr_str(const char *buf, const char *key, char *out, int cap)
{
    const char *p = buf;
    int n = 0;
    out[0] = 0;
    while (*p) {
        const char *k = key, *q = p;
        while (*k && *q == *k) { k++; q++; }
        if (!*k && *q == ' ') {
            q++;
            while (*q && *q != '\n' && n < cap - 1) out[n++] = *q++;
            out[n] = 0;
            return 1;
        }
        while (*p && *p != '\n') p++;
        if (*p) p++;
    }
    return 0;
}

static void cr_counts_write(void)
{
    struct cr_w w;
    if (!cr_open_w(&w, CR_DIR "/counts", 0)) return;
    cr_s(&w, "starts "); cr_u(&w, cr_starts);
    cr_s(&w, "\ncrashes "); cr_u(&w, cr_crashes);
    cr_s(&w, "\nhangs "); cr_u(&w, cr_hangs);
    cr_s(&w, "\nreboots "); cr_u(&w, cr_reboots);
    cr_s(&w, "\nsince "); cr_d(&w, cr_since);
    cr_c(&w, '\n');
    cr_close_w(&w);
}

/* the run file: state is "running", "crashed N", "hung" or "exited CODE" */
static void cr_run_write(const char *state, long n, int with_n)
{
    struct cr_w w;
    if (!cr_open_w(&w, CR_DIR "/run.new", 0)) return;
    cr_s(&w, "boot "); cr_s(&w, cr_boot);
    cr_s(&w, "\nstart "); cr_d(&w, cr_start_t);
    cr_s(&w, "\npid "); cr_d(&w, syscall(CR_SYS_GETPID));
    cr_s(&w, "\nstate "); cr_s(&w, state);
    if (with_n) { cr_c(&w, ' '); cr_d(&w, n); }
    cr_c(&w, '\n');
    cr_close_w(&w);
    cr_rename(CR_DIR "/run.new", CR_DIR "/run");
}

/* a line into mode.log, when PAD's mode runtime keeps one (w: a writer with no file, its text is the line) */
static void cr_say_w(struct cr_w *w)
{
    const struct pad_rec_feed *f = cr_feed;
    if (w->n >= (int)sizeof w->b) w->n = (int)sizeof w->b - 1;
    w->b[w->n] = 0;
    if (f && f->log) f->log(w->b);
    w->n = 0;
}
static void cr_say(const char *a, const char *b, const char *c)
{
    struct cr_w w;
    w.fd = -1; w.n = 0;
    cr_s(&w, a); cr_s(&w, b); cr_s(&w, c);
    cr_say_w(&w);
}

/* ---- the process's mappings, as the moment has them --------------------------------------------------------- */
static char cr_maps_buf[262144];
static struct cr_map { unsigned long lo, hi, off; int name, len; char r, x; } cr_m[CR_MAPS_MAX];
static int cr_nm, cr_self = -1;
static int cr_pipe[2] = { -1, -1 };

/* whether n bytes (at most 256) at a can be read, asked of the kernel: a write from an address it cannot read
 * fails with EFAULT rather than faulting here. For a stack /proc/self/maps does not list (the emulator's maps of a
 * game with thousands of mappings). */
static int cr_probe(unsigned long a, unsigned long n)
{
    char d[256];
    long w, r;
    if (cr_pipe[1] < 0 || n > sizeof d) return 0;
    w = cr_write(cr_pipe[1], (const void *)a, n);
    if (w > 0) r = cr_read(cr_pipe[0], d, (unsigned long)w);
    (void)r;
    return w == (long)n;
}

static unsigned long cr_hexnum(const char **q)
{
    unsigned long v = 0;
    for (;; (*q)++) {
        char c = **q;
        if (c >= '0' && c <= '9') v = v * 16 + (unsigned long)(c - '0');
        else if (c >= 'a' && c <= 'f') v = v * 16 + (unsigned long)(c - 'a' + 10);
        else return v;
    }
}

static int cr_find(unsigned long a)
{
    int i;
    for (i = 0; i < cr_nm; i++)
        if (cr_m[i].lo <= a && a < cr_m[i].hi) return i;
    return -1;
}

static void cr_maps_read(void)
{
    int n = cr_slurp("/proc/self/maps", cr_maps_buf, (int)sizeof cr_maps_buf);
    const char *p = cr_maps_buf, *end = cr_maps_buf + n;
    cr_nm = 0;
    while (p < end && cr_nm < CR_MAPS_MAX) {
        const char *e = p, *q = p;
        struct cr_map *m = &cr_m[cr_nm];
        while (e < end && *e != '\n') e++;
        m->lo = cr_hexnum(&q);
        if (*q == '-') {
            q++;
            m->hi = cr_hexnum(&q);
            if (*q == ' ' && q + 5 < e) {
                m->r = q[1] == 'r';
                m->x = q[3] == 'x';
                q += 6;
                m->off = cr_hexnum(&q);
                while (q < e && *q == ' ') q++;
                while (q < e && *q != ' ') q++;           /* the device */
                while (q < e && *q == ' ') q++;
                while (q < e && *q != ' ') q++;           /* the inode */
                while (q < e && *q == ' ') q++;
                m->name = (int)(q - cr_maps_buf);
                m->len = (int)(e - q);
                cr_nm++;
            }
        }
        p = e < end ? e + 1 : e;
    }
    cr_self = cr_feed && cr_feed->self ? cr_find((unsigned long)cr_feed->self) : -1;
}

enum { CR_NOWHERE, CR_OURS, CR_ADDON, CR_GAME, CR_SYSTEM, CR_ANON };

static const char *cr_base(int i, int *len)
{
    const char *s = cr_maps_buf + cr_m[i].name, *b = s;
    int k;
    for (k = 0; k < cr_m[i].len; k++) if (s[k] == '/') b = s + k + 1;
    *len = cr_m[i].len - (int)(b - s);
    return b;
}

static int cr_same_file(int i, int j)
{
    int k;
    if (i < 0 || j < 0 || cr_m[i].len != cr_m[j].len || !cr_m[i].len) return 0;
    for (k = 0; k < cr_m[i].len; k++)
        if (cr_maps_buf[cr_m[i].name + k] != cr_maps_buf[cr_m[j].name + k]) return 0;
    return 1;
}

/* PAD-1841: two addresses in the same library (a copy of this recorder, say) */
static int cr_same_lib(unsigned long a, unsigned long b)
{
    int i = cr_find(a), j = cr_find(b);
    return i >= 0 && j >= 0 && (i == j || cr_same_file(i, j));
}

/* PAD-1841: says "one copy keeps the records" to a later copy of this recorder in the same game (cr_arm). The
 * copy compares the address it finds by name with its own, so its own is taken through a local name. */
static const int cr_one_copy = 1;
extern const int pad_rec_one_copy __attribute__((alias("cr_one_copy"), visibility("default")));

static int cr_kind(int i)
{
    const char *b, *s;
    int len, k;
    if (i < 0) return CR_NOWHERE;
    if (i == cr_self || cr_same_file(i, cr_self)) return CR_OURS;
    if (!cr_m[i].len) return CR_ANON;
    b = cr_base(i, &len);
    if (len >= 4 && b[0] == 'g' && b[1] == 'a' && b[2] == 'm' && b[3] == 'e' && (len == 4 || b[4] == '.' || b[4] == ' '))
        return CR_GAME;
    s = cr_maps_buf + cr_m[i].name;
    for (k = 0; k + 8 <= cr_m[i].len; k++)                                          /* /usr/local/padmode/mode.so */
        if (s[k] == 'p' && s[k + 1] == 'a' && s[k + 2] == 'd' && s[k + 3] == 'm' && s[k + 4] == 'o' && s[k + 5] == 'd'
            && s[k + 6] == 'e' && s[k + 7] == '/') return CR_OURS;
    for (k = 0; k + 3 <= cr_m[i].len; k++)
        if (s[k] == 'p' && s[k + 1] == 'a' && s[k + 2] == 'd') return CR_ADDON;   /* padmenu.so, pad-buttons.so */
    for (k = 0; k + 7 <= cr_m[i].len; k++)
        if (s[k] == 's' && s[k + 1] == 'p' && s[k + 2] == 'i' && s[k + 3] == 'k' && s[k + 4] == 'e' && s[k + 5] == 'b'
            && s[k + 6] == 't') return CR_ADDON;
    return CR_SYSTEM;
}

static const char *const cr_kind_words[] = {
    "no code (a jump to an address nothing is loaded at)", "PAD's mode library", "a PAD add-on", "the game",
    "a system library", "code with no file (a hook's trampoline)" };

/* "0x0045a3c0 game" / "0x76e1f2a8 libc-2.24.so+0x5f2a8" */
static void cr_where(struct cr_w *w, unsigned long a)
{
    int i = cr_find(a), len;
    const char *b;
    cr_x(w, a);
    if (i < 0) { cr_s(w, " (nothing loaded here)"); return; }
    if (cr_kind(i) == CR_GAME) { cr_s(w, " the game"); return; }
    if (!cr_m[i].len) { cr_s(w, " (code with no file)"); return; }
    b = cr_base(i, &len);
    cr_c(w, ' ');
    cr_sn(w, b, len);
    cr_c(w, '+');
    cr_hex(w, a - cr_m[i].lo + cr_m[i].off, 0);
}

/* whether a stack word is a return address: code, and the instruction before it a call (ARM BL/BLX, Thumb BL/BLX) */
static int cr_is_ret(unsigned long a)
{
    int j = cr_find(a);
    if (j < 0 || !cr_m[j].x || !cr_m[j].r) return 0;
#if PR_S3                                       /* aarch64: BL or BLR before it */
    {
        unsigned ins;
        if ((a & 3) || a < cr_m[j].lo + 4) return 0;
        ins = *(const unsigned *)(a - 4);
        return (ins & 0xfc000000u) == 0x94000000u || (ins & 0xfffffc1fu) == 0xd63f0000u;
    }
#endif
    if (a & 1) {
        unsigned long t = a - 1;
        unsigned short h1, h2;
        if (t < cr_m[j].lo + 4) return 0;
        h1 = *(const unsigned short *)(t - 4);
        h2 = *(const unsigned short *)(t - 2);
        return ((h1 & 0xf800u) == 0xf000u && (h2 & 0xc000u) == 0xc000u) || (h2 & 0xff87u) == 0x4780u;
    } else {
        unsigned ins;
        if ((a & 3) || a < cr_m[j].lo + 4) return 0;
        ins = *(const unsigned *)(a - 4);
        return (ins & 0x0f000000u) == 0x0b000000u || (ins & 0xfe000000u) == 0xfa000000u
            || (ins & 0x0ffffff0u) == 0x012fff30u;
    }
}

#define CR_CALLS 24
/* the return addresses on the stack from sp, newest first (at most CR_CALLS, within 32 KB of sp) */
static int cr_calls(unsigned long sp, unsigned long *out)
{
    int i = cr_find(sp), n = 0;
    unsigned long a, end;
    if (i >= 0 && cr_m[i].r) {
        end = cr_m[i].hi;
        if (end - sp > 32768) end = sp + 32768;
    } else {                                    /* not listed: as far up as the kernel says it can be read */
        for (end = sp & ~255ul; end < sp + 32768 && cr_probe(end, 256); end += 256) {}
        if (end <= sp) return 0;
    }
    for (a = sp & ~(sizeof(long) - 1); a + sizeof(long) <= end && n < CR_CALLS; a += sizeof(long)) {
        unsigned long v = *(const unsigned long *)a;
        if (cr_is_ret(v)) out[n++] = v;
    }
    return n;
}

/* whose code: the first of pc, lr and the calls that is not a system library's */
static int cr_whose(unsigned long pc, unsigned long lr, const unsigned long *calls, int n, unsigned long *at)
{
    int k, i;
    *at = pc;
    k = cr_kind(cr_find(pc));
    if (k == CR_OURS || k == CR_GAME || k == CR_ADDON) return k;
    if (cr_is_ret(lr) || (cr_find(lr) >= 0 && cr_m[cr_find(lr)].x)) {
        int kl = cr_kind(cr_find(lr));
        if (kl == CR_OURS || kl == CR_GAME || kl == CR_ADDON) { *at = lr; return kl; }
    }
    for (i = 0; i < n; i++) {
        int kc = cr_kind(cr_find(calls[i]));
        if (kc == CR_OURS || kc == CR_GAME || kc == CR_ADDON) { *at = calls[i]; return kc; }
    }
    return k;
}

/* which of PAD's modes ran: the runtime says */
static void cr_modes(struct cr_w *w)
{
    const struct pad_rec_feed *f = cr_feed;
    if (!f || !f->modes) { cr_s(w, "mode: none (PAD's mode library is not in this game)\n"); return; }
    cr_flush(w);
    f->modes(w->fd);
}

/* the game: the runtime's port names it; without one, the folder the program is in (/games/<this>/game) */
static void cr_game(struct cr_w *w)
{
    const struct pad_rec_feed *f = cr_feed;
    int k, a = 0, b = 0;
    if (f && f->game) { cr_s(w, f->game); cr_c(w, ' '); cr_s(w, f->version); return; }
    for (k = 0; cr_exe[k]; k++) if (cr_exe[k] == '/') { a = b; b = k + 1; }
    if (b > a) cr_sn(w, cr_exe + a, b - a - 1);
    else cr_s(w, "(not known)");
}

static void cr_file_line(struct cr_w *w, const char *label, const char *path, int lines)
{
    char b[512];
    int n = cr_slurp(path, b, (int)sizeof b), i, k = 0;
    cr_s(w, label);
    for (i = 0; i < n && k < lines; i++) {
        if (b[i] == '\n') { k++; if (k < lines) cr_s(w, ", "); continue; }
        if (b[i] == ' ' && i + 1 < n && b[i + 1] == ' ') continue;   /* meminfo's padding */
        cr_c(w, b[i]);
    }
    cr_c(w, '\n');
}

static void cr_thread(struct cr_w *w, long tid)
{
    char path[64], b[64];
    struct cr_w t;
    int n;
    t.fd = -1; t.n = 0;
    cr_s(&t, "/proc/self/task/"); cr_d(&t, tid); cr_s(&t, "/comm");
    for (n = 0; n < t.n && n < (int)sizeof path - 1; n++) path[n] = t.b[n];
    path[n] = 0;
    n = cr_slurp(path, b, (int)sizeof b);
    while (n > 0 && (b[n - 1] == '\n' || b[n - 1] == ' ')) b[--n] = 0;
    cr_s(w, "thread: "); cr_d(w, tid);
    if (n) { cr_s(w, " ("); cr_s(w, b); cr_c(w, ')'); }
    if (tid == cr_tick_tid)
        cr_s(w, cr_fed_tid ? ", the game's tick thread (where PAD's modes run)" : ", the thread that talks to the boards");
    cr_c(w, '\n');
}

/* where a signal's registers are: uc_mcontext's words, and pc, lr, sp and the fault address among them */
#if PR_S3
#define CR_REGS(uc) ((const unsigned long *)((const char *)(uc) + 176))   /* fault_address, x0..x30, sp, pc, pstate */
#define CR_PC 33
#define CR_LR 31
#define CR_SP 32
#define CR_FA 0
#define CR_SI_PID 4                          /* siginfo's si_pid, in ints (after the padding of a 64-bit union) */
#else
#define CR_REGS(uc) ((const unsigned long *)(uc) + 5)   /* trap_no, error_code, oldmask, r0..r10, fp, ip, sp, lr, pc, cpsr, fault_address */
#define CR_PC 18
#define CR_LR 17
#define CR_SP 16
#define CR_FA 20
#define CR_SI_PID 3
#endif

/* the registers and the calls of a signal's context (the crash record's and the hang mark's) */
static void cr_context(struct cr_w *w, const unsigned long *g, const unsigned long *calls, int n)
{
#if PR_S3
    static const char *const rn[] = { "x0", "x1", "x2", "x3", "x4", "x5", "x6", "x7", "x8", "x9", "x10", "x11", "x12",
                                      "x13", "x14", "x15", "x16", "x17", "x18", "x19", "x20", "x21", "x22", "x23",
                                      "x24", "x25", "x26", "x27", "x28", "fp", "lr", "sp", "pc", "pstate" };
    const int first = 1, per = 4;
#else
    static const char *const rn[] = { "r0", "r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r9", "r10", "fp", "ip",
                                      "sp", "lr", "pc", "cpsr" };
    const int first = 3, per = 6;
#endif
    int i;
    cr_s(w, "pc: "); cr_where(w, g[CR_PC]); cr_c(w, '\n');
    cr_s(w, "lr: "); cr_where(w, g[CR_LR]); cr_c(w, '\n');
    cr_s(w, "registers:");
    for (i = 0; i < (int)(sizeof rn / sizeof rn[0]); i++) {
        cr_c(w, i % per ? ' ' : '\n');
        cr_s(w, " "); cr_s(w, rn[i]); cr_c(w, '='); cr_x(w, g[first + i]);
    }
    {   /* where the stack is: a short one above sp is the game's own (its scheduler runs each process on one) */
        int i = cr_find(g[CR_SP]);
        cr_s(w, "\nstack: sp ");
        cr_x(w, g[CR_SP]);
        if (i < 0) {
            unsigned long end;
            for (end = g[CR_SP] & ~255ul; end < g[CR_SP] + 32768 && cr_probe(end, 256); end += 256) {}
            cr_s(w, " (its mapping is not listed), ");
            cr_u(w, end > g[CR_SP] ? end - g[CR_SP] : 0);
            cr_s(w, " bytes readable above sp");
        }
        else {
            cr_s(w, " in "); cr_x(w, cr_m[i].lo); cr_c(w, '-'); cr_x(w, cr_m[i].hi);
            if (cr_m[i].len) { cr_c(w, ' '); cr_sn(w, cr_maps_buf + cr_m[i].name, cr_m[i].len); }
            cr_s(w, ", "); cr_u(w, cr_m[i].hi - g[CR_SP]); cr_s(w, " bytes above sp");
        }
    }
    cr_s(w, "\ncalls (return addresses found on the stack, newest first):\n");
    for (i = 0; i < n; i++) { cr_s(w, "  "); cr_where(w, calls[i]); cr_c(w, '\n'); }
    if (!n) cr_s(w, "  (none found)\n");
}

static void cr_log_tail(struct cr_w *w)
{
    const struct pad_rec_feed *f = cr_feed;
    if (!f || !f->log_tail) return;
    cr_flush(w);
    f->log_tail(w->fd);
}

static const char *cr_signame(int s)
{
    switch (s) {
    case 4: return "SIGILL";
    case 6: return "SIGABRT";
    case 7: return "SIGBUS";
    case 8: return "SIGFPE";
    case 11: return "SIGSEGV";
    }
    return "signal";
}
static const char *cr_sigwords(int s)
{
    switch (s) {
    case 4: return "an instruction the processor cannot run";
    case 6: return "the program stopped itself (abort)";
    case 7: return "a memory access the hardware refused";
    case 8: return "an arithmetic fault";
    case 11: return "a bad memory address";
    }
    return "a fatal signal";
}

static void cr_nap_ms(long ms)
{
    struct { long s, ns; } t;
    t.s = ms / 1000;
    t.ns = (ms % 1000) * 1000000L;
    syscall(CR_SYS_NANOSLEEP, &t, 0);
}

static void cr_on_signal(int sig, void *info, void *ucv)
{
    const int *si = (const int *)info;
    const unsigned long *g = CR_REGS(ucv);
    unsigned long calls[CR_CALLS], at;
    int code = si ? si[2] : 0, sent = code <= 0, n, k, whose, tries, slot;
    /* abort(), raise() or a kill of its own pid: the game stopped itself (an assert, a check that failed) */
    int self = sent && si && si[CR_SI_PID] == (int)syscall(CR_SYS_GETPID), recorded = 0;
    long tid = syscall(CR_SYS_GETTID), t = cr_now();
    struct cr_w w;
    char path[48];
    static const char name[] = CR_DIR "/crash-";

    for (tries = 0; tries < 200 && __sync_lock_test_and_set(&cr_busy, 1); tries++) cr_nap_ms(10);
    if (tries < 200 && cr_on) {
        cr_maps_read();
        n = cr_calls(g[CR_SP], calls);
        whose = cr_whose(g[CR_PC], g[CR_LR], calls, n, &at);
        slot = (int)(cr_crashes % CR_KEEP);
        cr_crashes++;
        for (k = 0; name[k]; k++) path[k] = name[k];
        path[k++] = (char)('0' + slot / 10);
        path[k++] = (char)('0' + slot % 10);
        path[k++] = '.'; path[k++] = 't'; path[k++] = 'x'; path[k++] = 't'; path[k] = 0;
        if (cr_open_w(&w, path, 0)) {
            cr_s(&w, "PAD crash record\nnumber: "); cr_u(&w, cr_crashes);
            cr_s(&w, "\ntime: "); cr_d(&w, t);
            cr_s(&w, "\nwhen: "); cr_date(&w, t);
            cr_s(&w, "\nsummary: "); cr_s(&w, cr_signame(sig));
            if (self) {
                cr_s(&w, ": the game stopped itself on purpose (abort or a failed check), from ");
                cr_s(&w, whose == CR_GAME ? "its own code" : cr_kind_words[whose]);
            } else if (sent) {
                cr_s(&w, " sent by another program, not a fault; the game was in ");
                cr_s(&w, whose == CR_GAME ? "its own code" : cr_kind_words[whose]);
            } else {
                cr_s(&w, " ("); cr_s(&w, cr_sigwords(sig)); cr_s(&w, ") in "); cr_s(&w, cr_kind_words[whose]);
            }
            {
                const struct pad_rec_feed *f = cr_feed;
                char mn[64];
                if (f && f->mode_now && f->mode_now(mn, (int)sizeof mn) > 0) {
                    cr_s(&w, ", while the mode "); cr_s(&w, mn); cr_s(&w, " ran");
                }
            }
            cr_s(&w, "\nsignal: "); cr_d(&w, sig); cr_c(&w, ' '); cr_s(&w, cr_signame(sig));
            cr_s(&w, ", code "); cr_d(&w, code);
            if (!sent && (sig == 11 || sig == 7)) { cr_s(&w, ", address "); cr_x(&w, g[CR_FA]); }
            cr_s(&w, "\nsent by: ");
            if (self) {
                cr_s(&w, "the game itself");
                cr_s(&w, code == -6 ? " (abort or raise)" : code == 0 ? " (kill)" : "");
            } else if (sent) {
                char sp[40], sb[40];
                struct cr_w pw;
                int sn;
                pw.fd = -1; pw.n = 0;
                cr_s(&pw, "/proc/"); cr_d(&pw, si ? si[CR_SI_PID] : 0); cr_s(&pw, "/comm");
                for (sn = 0; sn < pw.n && sn < (int)sizeof sp - 1; sn++) sp[sn] = pw.b[sn];
                sp[sn] = 0;
                sn = cr_slurp(sp, sb, (int)sizeof sb);
                while (sn > 0 && sb[sn - 1] == '\n') sb[--sn] = 0;
                if (si && si[CR_SI_PID] > 0) {
                    cr_s(&w, "another program, pid "); cr_d(&w, si[CR_SI_PID]);
                    if (sn) { cr_s(&w, " ("); cr_s(&w, sb); cr_c(&w, ')'); }
                } else {
                    cr_s(&w, "another program, outside the game's view (no pid)");
                }
                cr_s(&w, code == -6 ? " (tgkill)" : code == 0 ? " (kill)" : "");
            } else {
                cr_s(&w, "the processor (a fault in the code)");
            }
            cr_s(&w, "\nwhose: ");
            if (self) cr_s(&w, "the game chose to stop, from ");
            else if (sent) cr_s(&w, "nobody's code failed: the signal came from outside. The game was in ");
            cr_s(&w, sent && whose == CR_GAME ? "its own code" : cr_kind_words[whose]);
            {
                int i = cr_find(at), len;
                if (i >= 0 && cr_m[i].len && whose != CR_GAME) {
                    cr_s(&w, " ("); cr_sn(&w, cr_maps_buf + cr_m[i].name, cr_m[i].len); cr_c(&w, ')');
                }
                (void)len;
            }
            cr_s(&w, "\nwhere: "); cr_where(&w, g[CR_PC]);
            if (at != g[CR_PC]) { cr_s(&w, ", called from "); cr_where(&w, at); }
            cr_c(&w, '\n');
            cr_modes(&w);
            cr_s(&w, "game: "); cr_game(&w);
            cr_s(&w, "\nprogram: "); cr_s(&w, cr_exe);
            cr_s(&w, "\nruntime: ");
            if (cr_feed && cr_feed->build) { cr_s(&w, "PAD's mode library, build "); cr_s(&w, cr_feed->build); }
            else cr_s(&w, "none of PAD's modes in this game");
            cr_s(&w, "\nrecorder: pad-rec "); cr_u(&w, FORMAT);
            cr_c(&w, '\n');
            cr_file_line(&w, "uptime: ", "/proc/uptime", 1);
            cr_file_line(&w, "memory: ", "/proc/meminfo", 3);
            cr_s(&w, "game start: "); cr_u(&w, cr_starts); cr_s(&w, " (this run began "); cr_date(&w, cr_start_t);
            cr_s(&w, ")\n");
            cr_thread(&w, tid);
            cr_flush(&w);
            cr_context(&w, g, calls, n);
            cr_flush(&w);
            cr_log_tail(&w);
            cr_close_w(&w);
        }
        cr_counts_write();
        cr_run_write("crashed", (long)cr_crashes, 1);
        {
            struct cr_w l;
            l.fd = -1; l.n = 0;
            cr_s(&l, "crash: "); cr_s(&l, cr_signame(sig)); cr_s(&l, " in ");
            cr_s(&l, cr_kind_words[whose]); cr_s(&l, " - "); cr_s(&l, path);
            cr_say_w(&l);
        }
        /* the flight record: a crash mark, and what was still in RAM goes to the card (the bus up to the end) */
        mark_put(K_MARK, MARK_CRASH, (unsigned)sig, cr_crashes, (u32)whose);
        if (started == 2) { flush_wanted = 1; cycle(1); file_end("crash"); }
        cr_on = 0;                                /* one record a run: what follows is the same death */
        recorded = 1;
    }
    if (cr_prev[sig].h == (void (*)(int, void *, void *))1) cr_prev[sig].h = 0;     /* SIG_IGN would loop */
    /* a signal sent from outside, to a game with its own handler: that handler, called from here. A game can live
     * through one (Star Wars logs a sent SIGSEGV and plays on): then it is still running, and still recorded. */
    if (sent && !self && cr_prev[sig].h && !cr_handing) {
        void (*h)(int, void *, void *) = cr_prev[sig].h;
        cr_handing = 1;                           /* a handler that raises it again goes the plain way below */
        if (cr_prev[sig].flags & CR_SA_SIGINFO) h(sig, info, ucv);
        else ((void (*)(int))h)(sig);
        cr_handing = 0;
        if (recorded) {
            struct cr_w l;
            if (cr_open_w(&l, path, 1)) {
                cr_s(&l, "afterwards: the game's own handler returned and the game went on\n");
                cr_close_w(&l);
            }
            cr_run_write("running", 0, 0);
            l.fd = -1; l.n = 0;
            cr_s(&l, "crash records: the game lived through the "); cr_s(&l, cr_signame(sig));
            cr_s(&l, " and went on; still recording");
            cr_say_w(&l);
            cr_on = 1;
            __sync_lock_release(&cr_busy);
        }
        return;
    }
    /* hand on: the action that was there before (the kernel's own: a core, then game_monitor starts the game) */
    sigaction(sig, &cr_prev[sig], 0);
    if (sent) syscall(CR_SYS_TGKILL, syscall(CR_SYS_GETPID), tid, sig);
    /* a fault runs its instruction again on return, and faults again into that action */
}

/* ---- hangs ---------------------------------------------------------------------------------------------------- */
static struct cr_w cr_hw;

/* SIGPROF, sent by the watchdog to the tick thread while it is stuck: its own registers and stack */
static void cr_on_prof(int sig, void *info, void *ucv)
{
    const unsigned long *g = CR_REGS(ucv);
    unsigned long calls[CR_CALLS];
    int n;
    (void)sig; (void)info;
    if (!cr_hang_req || cr_hang_done) return;
    n = cr_calls(g[CR_SP], calls);
    cr_s(&cr_hw, "where it is stuck: ");
    {
        unsigned long at;
        int whose = cr_whose(g[CR_PC], g[CR_LR], calls, n, &at);
        cr_s(&cr_hw, cr_kind_words[whose]);
        cr_s(&cr_hw, ", "); cr_where(&cr_hw, at);
        cr_c(&cr_hw, '\n');
    }
    cr_context(&cr_hw, g, calls, n);
    cr_hang_done = 1;
}

static void cr_hang_mark(unsigned long stuck_ms)
{
    struct cr_sigaction cur, sa;
    long t = cr_now(), tid = cr_tick_tid;
    int k;
    char b[160], path[64];
    struct cr_w pw;
    while (__sync_lock_test_and_set(&cr_busy, 1)) cr_nap_ms(10);
    cr_hangs++;
    {   /* a long hangs.log is moved aside */
        char probe[1];
        int fd = cr_open(CR_DIR "/hangs.log", 0, 0);
        if (fd >= 0) {
            long size = cr_lseek(fd, 0, 2);
            (void)probe;
            cr_close(fd);
            if (size > 262144) cr_rename(CR_DIR "/hangs.log", CR_DIR "/hangs.log.1");
        }
    }
    if (cr_open_w(&cr_hw, CR_DIR "/hangs.log", 1)) {
        cr_maps_read();
        cr_s(&cr_hw, "== hang "); cr_u(&cr_hw, cr_hangs); cr_s(&cr_hw, ", "); cr_date(&cr_hw, t);
        cr_s(&cr_hw, " (time "); cr_d(&cr_hw, t);
        cr_s(&cr_hw, cr_fed_tid ? "): the game's tick has not run for " : "): the game has not talked to its boards for ");
        cr_u(&cr_hw, stuck_ms / 1000); cr_s(&cr_hw, " s, and the game has not died\n");
        cr_s(&cr_hw, "game: "); cr_game(&cr_hw);
        cr_s(&cr_hw, ", start "); cr_u(&cr_hw, cr_starts); cr_c(&cr_hw, '\n');
        cr_modes(&cr_hw);
        cr_file_line(&cr_hw, "uptime: ", "/proc/uptime", 1);
        cr_thread(&cr_hw, tid);
        pw.fd = -1; pw.n = 0;
        cr_s(&pw, "/proc/self/task/"); cr_d(&pw, tid); cr_s(&pw, "/wchan");
        for (k = 0; k < pw.n && k < (int)sizeof path - 1; k++) path[k] = pw.b[k];
        path[k] = 0;
        if (cr_slurp(path, b, (int)sizeof b) && b[0] != '0') { cr_s(&cr_hw, "waiting in the kernel at: "); cr_s(&cr_hw, b); cr_c(&cr_hw, '\n'); }
        cr_flush(&cr_hw);
        /* the thread's own context, when the game leaves SIGPROF alone */
        sigaction(CR_SIGPROF, 0, &cur);
        if (tid && (cur.h == 0 || cur.h == cr_on_prof)) {
            for (k = 0; k < (int)(sizeof sa.mask / sizeof sa.mask[0]); k++) sa.mask[k] = 0;
            sa.h = cr_on_prof;
            sa.flags = CR_SA_SIGINFO | CR_SA_RESTART | CR_SA_ONSTACK;
            sa.restorer = 0;
            sigaction(CR_SIGPROF, &sa, 0);
            cr_hang_done = 0;
            cr_hang_req = 1;
            syscall(CR_SYS_TGKILL, syscall(CR_SYS_GETPID), tid, CR_SIGPROF);
            for (k = 0; k < 50 && !cr_hang_done; k++) cr_nap_ms(10);
            cr_hang_req = 0;
            if (!cr_hang_done) cr_s(&cr_hw, "where it is stuck: the thread did not answer\n");
        } else {
            cr_s(&cr_hw, "where it is stuck: not asked (the game uses SIGPROF)\n");
        }
        cr_log_tail(&cr_hw);
        cr_close_w(&cr_hw);
    }
    cr_counts_write();
    if (!cr_exited) cr_run_write("hung", 0, 0);
    __sync_lock_release(&cr_busy);
    mark_put(K_MARK, MARK_HANG, 0, (u32)(stuck_ms / 1000), cr_hangs);
    flush_wanted = 1;
    {
        struct cr_w l;
        l.fd = -1; l.n = 0;
        cr_s(&l, cr_fed_tid ? "hang: the game's tick has not run for " : "hang: the game has not talked to its boards for ");
        cr_u(&l, stuck_ms / 1000); cr_s(&l, " s - " CR_DIR "/hangs.log");
        cr_say_w(&l);
    }
}

static void cr_hang_over(unsigned long stuck_ms)
{
    struct cr_w w;
    while (__sync_lock_test_and_set(&cr_busy, 1)) cr_nap_ms(10);
    if (cr_open_w(&w, CR_DIR "/hangs.log", 1)) {
        cr_s(&w, "== the game went on after "); cr_u(&w, stuck_ms / 1000); cr_c(&w, '.');
        cr_u(&w, stuck_ms % 1000 / 100); cr_s(&w, " s, "); cr_date(&w, cr_now()); cr_c(&w, '\n');
        cr_close_w(&w);
    }
    if (!cr_exited) cr_run_write("running", 0, 0);   /* not over an exit that came meanwhile */
    __sync_lock_release(&cr_busy);
    mark_put(K_MARK, MARK_HANG_OVER, 0, (u32)(stuck_ms / 1000), (u32)stuck_ms);
    {
        struct cr_w l;
        l.fd = -1; l.n = 0;
        cr_s(&l, "hang: over - the game went on after "); cr_u(&l, stuck_ms / 1000); cr_c(&l, '.');
        cr_u(&l, stuck_ms % 1000 / 100); cr_s(&l, " s");
        cr_say_w(&l);
    }
}

/* ours on the fatal signals; what was there is kept to hand on to (a handler the game set later included) */
static void cr_handlers(void)
{
    struct cr_sigaction cur, sa;
    int i, k;
    for (k = 0; k < (int)(sizeof sa.mask / sizeof sa.mask[0]); k++) sa.mask[k] = 0;
    sa.h = cr_on_signal;
    sa.flags = CR_SA_SIGINFO | CR_SA_ONSTACK | CR_SA_RESTART;
    sa.restorer = 0;
    for (i = 0; i < CR_NSIGS; i++) {
        int s = cr_sigs[i];
        if (sigaction(s, 0, &cur) != 0 || cur.h == cr_on_signal) continue;
        if (cr_handlers_said & (1 << i))
            ;
        else if (cur.h && cur.h != (void (*)(int, void *, void *))1 && cr_ticks) {
            cr_handlers_said |= 1 << i;
            cr_say("crash records: the game set its own ", cr_signame(s), " handler - ours runs first and hands on to it");
        }
        mem_copy(&cr_prev[s], &cur, sizeof cur);     /* not a struct copy: that would be a call to memcpy */
        sigaction(s, &sa, 0);
    }
}

static void *cr_watch(void *arg)
{
    unsigned last = 0;
    unsigned long last_ms = cr_ms(), now, prev = last_ms;
    int hung = 0, beat = 0;
    (void)arg;
    for (;;) {
        cr_nap_ms(250);
        now = cr_ms();
        /* a nap that took over 1.5 s: the whole game was stopped (SIGSTOP: a Pause, Send's update freeze), this
         * thread with it. Not a hang: the tick's clock starts again from now. */
        if (now - prev > 1500 && !hung) last_ms = now;
        prev = now;
        /* the game sets its own crash handlers as it starts: ours are put back first within 250 ms then, every 2 s after */
        if (++beat % 8 == 0 || beat < 120) cr_handlers();
        if (cr_ticks != last) {
            if (hung) cr_hang_over(now - last_ms);
            hung = 0;
            last = cr_ticks;
            last_ms = now;
            continue;
        }
        if (!last || hung || !cr_on) continue;          /* the tick has not begun, or a hang is marked already */
        if (now - last_ms > CR_HANG_MS) {
            hung = 1;
            cr_hang_mark(now - last_ms);
        }
    }
    return 0;
}

static char cr_alt[32768] __attribute__((aligned(16)));
static void cr_altstack(void)
{
    struct { void *sp; int flags; unsigned long size; } st = { cr_alt, 0, sizeof cr_alt };
    sigaltstack(&st, 0);                          /* a mode's runaway recursion still gets its record */
}

/* the game's 60 Hz tick, from PAD's mode runtime: the hang watchdog's heartbeat whenever the runtime is there */
__attribute__((visibility("default"))) void pad_rec_tick(void)
{
    if (!cr_fed_tid) {
        cr_fed_tid = syscall(CR_SYS_GETTID);
        cr_tick_tid = cr_fed_tid;
        cr_altstack();
    }
    cr_ticks++;
}

/* without the runtime, the game writing to its boards is the heartbeat (the game's I/O thread) */
static void cr_bus_beat(void)
{
    if (cr_fed_tid) return;
    if (!cr_tick_tid) {
        cr_tick_tid = syscall(CR_SYS_GETTID);
        cr_altstack();
    }
    cr_ticks++;
}

/* PAD-1788: the game's own exit() is passed through here first, for the code it exits with. Only the game is
 * recorded (cr_on); any other program the preload reaches (a shell the game starts) goes straight on. */
__attribute__((visibility("default"), noreturn)) void exit(int code)
{
    void (*real)(int) = (void (*)(int))dlsym((void *)-1l, "exit");
    if (cr_on && !__sync_lock_test_and_set(&cr_exited, 1)) {
        cr_on = 0;
        cr_run_write("exited", code, 1);
        {
            struct cr_w l;
            l.fd = -1; l.n = 0;
            cr_s(&l, "the game is exiting, code "); cr_d(&l, code);
            cr_say_w(&l);
        }
    }
    if (real) real(code);
    syscall(CR_SYS_EXIT_GROUP, code);
    for (;;) ;
}

/* ---- PAD-2178: the game stopped for want of memory -------------------------------------------------------
 * The kernel's out-of-memory killer ends the game with SIGKILL: no crash record is written, and the start after it
 * looked like any stop from outside. Its report is still in the kernel's log, which a restart in the same boot
 * keeps: "Killed process <pid> (<name>) total-vm:..kB, anon-rss:..kB, file-rss:..kB" (so from 3.14 on, with more
 * after it on newer kernels). When it names the game's last pid, the start says so with what the game held, and
 * the report (from its "invoked oom-killer" on: the kernel's own counts and every process's size) is kept in
 * oom.txt, the newest one only. */
#ifndef CR_KLOG_MAX
#define CR_KLOG_MAX 65536
#endif
static char cr_klog[CR_KLOG_MAX];
/* the kernel's log, its newest bytes, NUL-ended; its length (0 when it cannot be read) */
static int cr_klog_read(void)
{
#ifdef CR_KLOG_FILE
    return cr_slurp(CR_KLOG_FILE, cr_klog, (int)sizeof cr_klog);
#else
    long n = syscall(CR_SYS_SYSLOG, 3, cr_klog, (long)sizeof cr_klog - 1);   /* SYSLOG_ACTION_READ_ALL */
    if (n < 0) n = 0;
    cr_klog[n] = 0;
    return (int)n;
#endif
}
static const char *cr_sub(const char *h, const char *n)
{
    for (; *h; h++) {
        const char *a = h, *b = n;
        while (*b && *a == *b) { a++; b++; }
        if (!*b) return h;
    }
    return 0;
}
static long cr_num(const char *q)
{
    long v = 0;
    if (*q < '0' || *q > '9') return -1;
    while (*q >= '0' && *q <= '9') v = v * 10 + (*q++ - '0');
    return v;
}
/* the reason into *why, and oom.txt written, when the kernel's log says it killed the game *pid*; 1 when it did */
static int cr_oom(long pid, long t, struct cr_w *why)
{
    const char *p = cr_klog, *q, *hit = 0, *from = 0, *end;
    long anon = -1, file = -1;
    struct cr_w w;
    if (pid <= 0 || cr_klog_read() <= 0) return 0;
    while ((q = cr_sub(p, "Killed process "))) {
        const char *d = q + 15;
        long v = cr_num(d);
        while (*d >= '0' && *d <= '9') d++;
        if (v == pid && *d == ' ') hit = q;
        p = q + 15;
    }
    if (!hit) return 0;
    for (end = hit; *end && *end != '\n'; end++) ;
    if ((q = cr_sub(hit, "anon-rss:")) && q < end) anon = cr_num(q + 9);
    if ((q = cr_sub(hit, "file-rss:")) && q < end) file = cr_num(q + 9);
    for (p = cr_klog; (q = cr_sub(p, "invoked oom-killer")) && q < hit; p = q + 1) from = q;
    if (!from) from = hit;
    while (from > cr_klog && from[-1] != '\n') from--;
    cr_s(why, "restarted after the machine ran out of memory and the system stopped the game");
    if (anon >= 0 && file >= 0) {
        cr_s(why, " (it held "); cr_d(why, (anon + file) / 1024); cr_s(why, " MB: ");
        cr_d(why, anon / 1024); cr_s(why, " MB of its own and "); cr_d(why, file / 1024); cr_s(why, " MB of its files)");
    }
    if (cr_open_w(&w, CR_DIR "/oom.txt", 0)) {
        cr_date(&w, t);
        cr_s(&w, ": the game (pid "); cr_d(&w, pid);
        cr_s(&w, ") was stopped by the kernel because the machine ran out of memory. The kernel's report:\n");
        cr_sn(&w, from, (int)(end - from));
        cr_c(&w, '\n');
        cr_close_w(&w);
    }
    return 1;
}

/* at the game's start, from the constructor: why it started, the count, the handlers, the watchdog */
static void cr_arm(void)
{
    static char prev[512], why[96], pstate[48], pboot[40], reason[256];
    char buf[256];
    long t = cr_now(), wt = 0, n;
    int k, have_prev, new_boot;
    struct cr_w w;
    unsigned long tid;
    {   /* a mode library from before PAD-1787 (v1.694.3) keeps crash records itself, and exports exit() for them:
         * it is left to do so, so that nothing is counted twice.
         * PAD-1841: a second copy of this recorder in the preload list exports exit() too, and was taken for such a
         * library: the first copy stood down, though the mode runtime's feed and 60 Hz tick (found by name, so
         * the first copy's) went to it, and the copy that armed watched the board writes alone, which go on while
         * the tick is stuck. No hang was ever marked. Now the first copy keeps the records, a later one's exit()
         * is not a mode library's, and a later copy stands down - unless the earlier one is from before this
         * (no pad_rec_one_copy), which stands down for ours as it always did. */
        void *nx = dlsym(RTLD_NEXT, "exit");
        void *first = dlsym((void *)0, "pad_rec_one_copy");
        void *later = dlsym(RTLD_NEXT, "pad_rec_crash_feed");
        int i;
        cr_maps_read();
        if (first && !cr_same_lib((unsigned long)first, (unsigned long)&cr_one_copy)) return;
        i = cr_find((unsigned long)nx);
        if (nx && i >= 0 && cr_kind(i) != CR_SYSTEM && !(later && cr_same_lib((unsigned long)nx, (unsigned long)later)))
            return;
    }
    cr_mkdir(CR_DIR);
    syscall(CR_SYS_PIPE2, cr_pipe, 04000 | 02000000);       /* O_NONBLOCK | O_CLOEXEC */
    n = cr_slurp("/proc/sys/kernel/random/boot_id", cr_boot, (int)sizeof cr_boot);
    while (n > 0 && (cr_boot[n - 1] == '\n' || cr_boot[n - 1] == ' ')) cr_boot[--n] = 0;
    n = cr_readlink("/proc/self/exe", cr_exe, sizeof cr_exe - 1);
    cr_exe[n > 0 ? n : 0] = 0;
    cr_start_t = t;
    cr_slurp(CR_DIR "/counts", buf, (int)sizeof buf);
    cr_starts = (unsigned)cr_val(buf, "starts", 0);
    cr_crashes = (unsigned)cr_val(buf, "crashes", 0);
    cr_hangs = (unsigned)cr_val(buf, "hangs", 0);
    cr_reboots = (unsigned)cr_val(buf, "reboots", 0);
    cr_since = cr_val(buf, "since", t);
    have_prev = cr_slurp(CR_DIR "/run", prev, (int)sizeof prev) > 0;
    cr_str(prev, "state", pstate, (int)sizeof pstate);
    cr_str(prev, "boot", pboot, (int)sizeof pboot);
    if (cr_slurp(CR_DIR "/restart.why", why, (int)sizeof why) > 0) {
        cr_unlink(CR_DIR "/restart.why");
        for (k = 0; why[k] && why[k] != ' '; k++) ;
        if (why[k] == ' ') {
            const char *q = why + k + 1;
            why[k] = 0;
            while (*q >= '0' && *q <= '9') wt = wt * 10 + (*q++ - '0');
        }
        if (wt < t - 600 || wt > t + 60) why[0] = 0;   /* left by a restart that did not happen */
    }
    new_boot = have_prev && pboot[0] && !cr_eq(pboot, cr_boot);
    cr_starts++;
    if (new_boot) cr_reboots++;
    w.fd = -1;
    w.n = 0;
#define CR_WHY(s) cr_s(&w, s)
    if (!have_prev) {
        CR_WHY("the first start recorded");
    } else if (new_boot) {
        CR_WHY(cr_eq(why, "reboot-app") ? "the machine was restarted from PAD"
               : cr_eq(why, "reboot-send") ? "the machine was restarted by Send to machine"
               : "the machine was switched on");
        if (pstate[0] == 'c') { CR_WHY(" (the game had crashed before it went off: crash "); cr_s(&w, pstate + 8); CR_WHY(")"); }
        else if (pstate[0] == 'h') CR_WHY(" (the game was hung when it went off)");
    } else if (pstate[0] == 'c') {
        CR_WHY("restarted after a crash (crash "); cr_s(&w, pstate + 8); CR_WHY(")");
    } else if (cr_eq(why, "send")) {
        CR_WHY("restarted by Send to machine");
    } else if (cr_eq(why, "app")) {
        CR_WHY("restarted from PAD");
    } else if (pstate[0] == 'h') {
        CR_WHY("restarted after it hung");
    } else if (pstate[0] == 'e') {
        CR_WHY("restarted after the game exited (code "); cr_s(&w, pstate + 7); CR_WHY(")");
    } else if (!cr_oom(cr_val(prev, "pid", 0), t, &w)) {
        CR_WHY("restarted after the game was stopped from outside (no crash record)");
    }
#undef CR_WHY
    for (k = 0; k < w.n && k < (int)sizeof reason - 1; k++) reason[k] = w.b[k];
    reason[k] = 0;
    cr_on = 1;
    cr_counts_write();
    cr_run_write("running", 0, 0);
    {   /* starts.log, a line a start; a long one moved aside */
        int fd = cr_open(CR_DIR "/starts.log", 0, 0);
        if (fd >= 0) {
            long size = cr_lseek(fd, 0, 2);
            cr_close(fd);
            if (size > 65536) cr_rename(CR_DIR "/starts.log", CR_DIR "/starts.log.1");
        }
    }
    if (cr_open_w(&w, CR_DIR "/starts.log", 1)) {
        cr_date(&w, t);
        cr_s(&w, " start "); cr_u(&w, cr_starts); cr_s(&w, ": "); cr_s(&w, reason);
        cr_s(&w, " (time "); cr_d(&w, t); cr_s(&w, ")\n");
        cr_close_w(&w);
    }
    cr_handlers();
    w.fd = -1; w.n = 0;
    cr_s(&w, "crash records: game start "); cr_u(&w, cr_starts); cr_s(&w, ", "); cr_s(&w, reason);
    cr_s(&w, "; crashes are recorded in " CR_DIR);
    if (pthread_create(&tid, 0, cr_watch, 0) != 0) cr_s(&w, " (no hang watchdog: no thread)");
    for (k = 0; k < w.n && k < (int)sizeof cr_started_line - 1; k++) cr_started_line[k] = w.b[k];
    cr_started_line[k] = 0;
}

/* at load: in the game, and only there, the crash records are armed (a shell the game starts gets the preload too).
 * Once, from whichever comes first: this library's constructor, or the mode runtime's feed from its own (on Spike 3
 * the mode library's constructor runs before ours). */
#ifdef PADREC_TEST
static int cr_loaded = 1;   /* no constructor here: as loaded */
#else
static int cr_loaded;       /* set by cr_load_once: from the constructor or the feed, whichever is first */
#endif

static void cr_load_once(void)
{
#ifndef PADREC_TEST
    long n;
    int k, b = 0;
    if (cr_loaded) return;
    cr_loaded = 1;
    resolve();
    n = cr_readlink("/proc/self/exe", cr_exe, sizeof cr_exe - 1);
    if (n <= 0) return;
    cr_exe[n] = 0;
    for (k = 0; k < n; k++) if (cr_exe[k] == '/') b = k + 1;
    if (cr_eq(cr_exe + b, "game")) cr_arm();
#endif
}

/* PAD's mode runtime, from its constructor: what only it knows, and the line above for its log */

/* what the crash records are, in the runtime's log: the start line, or off when they could not be armed */
static void cr_say_state(void)
{
    if (cr_started_line[0]) cr_say(cr_started_line, "", "");
    else if (!cr_on) cr_say("crash records: off in the flight recorder (an older mode library keeps them)", "", "");
}

__attribute__((visibility("default"))) void pad_rec_crash_feed(const struct pad_rec_feed *f)
{
    if (!f || f->size < sizeof *f) return;
    cr_load_once();
    cr_feed = f;
    /* PAD-1813: the runtime's constructor can run before ours (it is later in the preload): cr_load_once has just
     * armed the records, so the line says how they stand */
    if (cr_loaded) cr_say_state();
}

#ifndef PADREC_TEST
__attribute__((constructor)) static void rec_load(void)
{
    cr_load_once();
}
#endif

/* ---- the game's calls ---- */
static int same(const char *p, const char *want)
{
    unsigned i;
    if (!p) return 0;
    for (i = 0; want[i]; i++) if (p[i] != want[i]) return 0;
    return p[i] == 0;
}

#if PR_S3
#define BUS_PATH "/dev/ttyAMA5"               /* the RP2040 bridge to the node boards */
#else
#define BUS_PATH "/dev/ttymxc1"
#endif
static int is_bus(const char *p) { return same(p, BUS_PATH); }

static volatile int spi_fd = -1;              /* Spike 3: the CPU board's SPI chain, the cabinet inputs */

static void opened(const char *path, int fd)
{
    if (PR_S3 && fd >= 0 && same(path, "/dev/spidev4.0")) spi_fd = fd;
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
    if (fd == spi_fd && fd >= 0) spi_fd = -1;
    return real_close(fd);
}

#if PR_S3
static u8 spi_last[32];
static u32 spi_last_n;

/* the SPI inputs: what each SPI_IOC_MESSAGE read back, put in the ring when it changed (3000 reads a second, all
 * but a few the same) */
static void spi_seen(void *arg, ulong req)
{
    struct xfer { u64 tx, rx; u32 len, speed; u16 delay; u8 bits, cs, txn, rxn, wd, pad; } *t = arg;
    u32 n = (u32)(req >> 16 & 0x3fff) / (u32)sizeof *t, i, k = 0, j;
    u8 now[32];
    u32 us0 = clock_us(1);
    if ((req & 0xffff) != 0x6b00u || (req >> 30) != 1u || !t) return;   /* SPI_IOC_MESSAGE(n): _IOW('k', 0, ...) */
    for (i = 0; i < n && k < sizeof now; i++) {
        const u8 *rx = (const u8 *)(ulong)t[i].rx;
        if (!rx) continue;
        for (j = 0; j < t[i].len && k < sizeof now; j++) now[k++] = rx[j];
    }
    if (!k) return;
    if (k == spi_last_n) {
        for (j = 0; j < k && now[j] == spi_last[j]; j++) {}
        if (j == k) return;
    }
    mem_copy(spi_last, now, k);
    spi_last_n = k;
    ring_put(now, k, D_SPI, us0);
}

typedef int (*ioctl_fn)(int, ulong, void *);
__attribute__((visibility("default"))) int ioctl(int fd, ulong req, ...)
{
    static ioctl_fn real_ioctl;
    __builtin_va_list ap;
    void *arg;
    int r;
    __builtin_va_start(ap, req);
    arg = __builtin_va_arg(ap, void *);
    __builtin_va_end(ap);
    if (!real_ioctl) real_ioctl = (ioctl_fn)dlsym(RTLD_NEXT, "ioctl");
    r = real_ioctl(fd, req, arg);
    if (fd == spi_fd && fd >= 0 && r >= 0 && started == 2) spi_seen(arg, req);
    return r;
}
#endif

__attribute__((visibility("default"))) long write(int fd, const void *b, ulong n)
{
    long r;
    resolve();
    r = real_write(fd, b, n);                 /* the frame goes out first; the copy comes after */
    if (fd == bus_fd && fd >= 0 && r > 0 && started == 2) {
        ring_put(b, (u32)r, D_TX, clock_us(1));
        cr_bus_beat();
    }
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

#ifndef PADREC_TEST
/* PAD-1802: the same functions under names of their own. PAD's mode runtime re-points some of the game's own calls
 * (the NVRAM chip copy, PAD-1808) and hands them on to these, so they still pass through the recorder: RTLD_NEXT from
 * the runtime would skip the recorder, which comes before it in LD_PRELOAD. */
__attribute__((visibility("default"), alias("open"))) int pad_rec_open(const char *path, int flags, ...);
__attribute__((visibility("default"), alias("open64"))) int pad_rec_open64(const char *path, int flags, ...);
__attribute__((visibility("default"), alias("close"))) int pad_rec_close(int fd);
__attribute__((visibility("default"), alias("write"))) long pad_rec_write(int fd, const void *b, ulong n);
__attribute__((visibility("default"), alias("read"))) long pad_rec_read(int fd, void *b, ulong n);
#endif

#ifdef PADREC_TEST
/* tests/test_pad_rec.py: the decoder fed by hand, with its records read back */
void test_tx(u32 ms, const u8 *b, u32 n) { tx_bytes(ms, b, n); }
void test_rx(const u8 *b, u32 n) { rx_bytes(b, n); }
void test_done(void) { exchange_done(); }
/* Spike 3: bridge bytes either way, the ageing of exchanges with no answer, the SPI inputs */
void test_s3(u32 ms, const u8 *b, u32 n, int tx) { s3_bytes(tx ? &br_tx : &br_rx, ms, b, n, tx); }
void test_s3_age(void) { s3_age(0); }
void test_spi(u32 ms, const u8 *b, u32 n) { spi_in(ms, b, n); }
void test_due(u32 ms, int all) { frames_due(ms, all); }
u32 test_recs(const void **p) { *p = recs; return nrecs; }
/* PAD-1791: the live stream - one recorder cycle by hand (look = try the FIFO), and a game-start mark */
void test_live(u32 ms, int look) { resolve(); live_cycle(ms, look); live_from = nrecs; }
int test_live_open(void) { return live_fd >= 0; }
void test_live_block_pipe(void) { u32 m[2] = { 1u << 12, 0 }; syscall(PR_SYS_SIGMASK, 0, m, 0, 8); }
void test_mark(unsigned node, u32 ms)
{
    struct rec r;
    r.ms = ms; r.kind = K_MARK; r.node = (u8)node; r.id = 0; r.a = r.b = 0;
    marks[mark_head & (MARKS - 1)] = r;
    mark_head++;
    marks_take();
}
void test_clear(void) { nrecs = 0; }
void test_status(char *b) { b[status_text(b)] = 0; }   /* PAD-1802: b holds STATUS_ROOM + 1 */
/* the crash records, armed by hand (the test program is not called "game"), with the heartbeat from the bus */
void test_crash_arm(void) { resolve(); readlink("/proc/self/exe", cr_exe, sizeof cr_exe - 1); cr_arm(); }
void test_beat(void) { cr_bus_beat(); }
/* the history (PAD-1790): the folder set up, a cycle that writes, a file ended, the state */
void test_hist_start(void) { resolve(); hist_start(); }
void test_cycle(void) { flush_wanted = 1; cycle(0); }
void test_end(const char *ending) { file_end(ending); }
u32 test_hist_state(void) { return hist_state; }
u32 test_hist_skipped(void) { return hist_skipped; }
void test_swbits(unsigned node, const u8 *bits) { boards[node & 63].have_bits = 1; mem_copy(boards[node & 63].bits, bits, 8); }
#endif
