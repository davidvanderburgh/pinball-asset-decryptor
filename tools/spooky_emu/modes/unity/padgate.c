/* padgate.c - the ball held while a video mode plays (PAD-1675), included by padunity.c.
 *
 * A Spooky Unity game drives its coils by messages to its I/O board over a serial port (Mono's SerialPort, which
 * writes through MonoPosixHelper's write_serial and so libc's write). While a video mode plays, the ball rests in
 * the holder that started it (a VUK or a scoop) and nothing on the playfield may fire: the gate drops every message
 * that fires a coil (the game's eject of that holder, its ball search, its rumble) and keeps the last one per coil.
 * The board's own flipper rules are not messages: the runtime turns the flippers off through the game's own call.
 * When the play ends the gate opens and the runtime kicks the ball out: pad_gate_kick() sends the kept message of the
 * coil the game asked most for in the hold's first seconds (the holder's eject retries), unless the game ejected it itself.
 *
 *   Warden  (Scooby-Doo, Beetlejuice, Texas Chainsaw, Evil Dead): 0x3E <op> <args>, the arg count per op (WARDEN_ARGS,
 *           the rig's spkwarden.py ARGS). Fires: pulses 132 133 148 149 166, holds 129 186 187, 191 (pulse then hold
 *           for a time), 131 set_pwm with a power; the coil is the first arg.
 *   Pinotaur (Halloween, Ultraman): 0x3C <op> <len> <args>, len = 0x81 + 2 x args. Fires: 23 pulse, 18 patter on (its
 *           second arg not 0); the coil is the first arg.
 *
 * It also counts what goes to and comes from the board for the machine's health files (PAD-1796, padvm_health.h).
 *
 * A mode's hold_ball (PAD-2367, PadMix.cs) is pad_gate(2): the coils named with pad_gate_pass() fire as ever (flippers,
 * slingshots, the knocker), an "off" goes through and drops the hold it ends, and all the kept messages go at its end, in
 * the order they were asked.  pad_gate_block() keeps one coil quiet, gate or no gate, and keeps nothing: the launch coil.
 *
 * Exported for PadModes.cs: pad_gate(on), pad_gate_dropped(), pad_gate_coils(coils, counts, cap), pad_gate_holder(),
 * pad_gate_kick(coil), pad_gate_pass(coil, on), pad_gate_block(coil, on), pad_gate_kept(coils, cap).
 */
#include <errno.h>
#include <sys/types.h>

#define GATE_COILS 256
#define GATE_MSG   16

static ssize_t (*real_write)(int, const void *, size_t);
static int (*real_write_serial)(int, unsigned char *, int, int, int);
static volatile int gate_on;
static int gate_fd = -1;                       /* the board's fd, the last one a coil message went to */
static int gate_board;                          /* 1 Warden, 2 Pinotaur: the first message the gate read says */
static long gate_dropped;
static int gate_count[GATE_COILS];
static int gate_early[GATE_COILS];              /* asked in the first GATE_EARLY_MS of the hold: the holder's eject */
static struct timespec gate_t0;
#define GATE_EARLY_MS 5000
static unsigned char gate_last[GATE_COILS][GATE_MSG];
static int gate_last_n[GATE_COILS];
static long gate_seq[GATE_COILS], gate_seq_no;       /* when each was asked last */
static unsigned char gate_pass[GATE_COILS], gate_block[GATE_COILS];
static volatile int gate_blocks;                      /* how many coils are blocked */
static pthread_mutex_t gate_mu = PTHREAD_MUTEX_INITIALIZER;

/* PAD-1796: what goes to and comes from the board counted (padvm_health.h, ph_spk_out/ph_spk_in).  The board's fd is
 * the tty the game's first board message goes to; inside our write_serial/read_serial the libc call under it is not
 * counted again. */
static ssize_t (*real_read)(int, void *, size_t);
static int (*real_close)(int);
static int (*real_read_serial)(int, unsigned char *, int, int);
static __thread int pad_in_serial;
static volatile int pad_board_fd = -1;

static void pad_count_out(int fd, const void *b, ssize_t n)
{
    if (pad_in_serial || fd <= 2 || n <= 0 || ph_t0 < 0) return;
    if (fd != pad_board_fd) {
        unsigned char c = *(const unsigned char *)b;
        if ((c != 0x3E && c != 0x3C) || !isatty(fd)) return;
        pad_board_fd = fd;
    }
    ph_spk_out(fd, b, (size_t)n);
}

static void pad_count_in(int fd, const void *b, ssize_t n)
{
    if (!pad_in_serial && n > 0 && fd == pad_board_fd) ph_spk_in(fd, b, (long)n);
}

static int pad_real_serial(int fd, unsigned char *b, int off, int n, int timeout)
{
    pad_in_serial++;
    int r = real_write_serial(fd, b, off, n, timeout);
    pad_in_serial--;
    return r;
}

#define WARDEN_ARGS ph_warden_args                /* padvm_health.h */
#define warden_known ph_warden_known
static int warden_fires(const unsigned char *m)
{
    unsigned op = m[1];
    return op == 132 || op == 133 || op == 148 || op == 149 || op == 166 || op == 129 || op == 186 || op == 187 ||
           op == 191 || (op == 131 && m[3] != 0);
}

/* a message that ends a hold: the coil goes off */
static int gate_ends(const unsigned char *m, int board)
{
    return board == 2 ? m[1] == 18 && m[4] == 0 : m[1] == 130 || (m[1] == 131 && m[3] == 0);
}

/* the kept message is a hold, not a pulse */
static int gate_holds(const unsigned char *m, int board)
{
    return board == 2 ? m[1] == 18 : m[1] == 129 || m[1] == 131 || m[1] == 186 || m[1] == 187;
}

/* the gate over one write: what goes on to the board is written to out (at most n bytes); returns its length */
static size_t gate_filter(const unsigned char *b, size_t n, unsigned char *out)
{
    size_t i = 0, k = 0;
    while (i < n) {
        size_t len = 0;
        int fires = 0;
        if (b[i] == 0x3E && i + 1 < n && warden_known(b[i + 1])) {
            len = 2 + (size_t)WARDEN_ARGS[b[i + 1]];
            if (i + len <= n) { fires = warden_fires(b + i); if (!gate_board) gate_board = 1; }
            else len = 0;
        } else if (b[i] == 0x3C && i + 2 < n && b[i + 2] >= 0x81 && (b[i + 2] & 1)) {
            len = 3 + (size_t)((b[i + 2] - 0x81) / 2);
            if (i + len <= n) {
                if (!gate_board) gate_board = 2;
                fires = b[i + 1] == 23 || (b[i + 1] == 18 && len > 4 && b[i + 4] != 0);
            } else len = 0;
        }
        unsigned coil = !len || len < (gate_board == 2 ? 4u : 3u) ? GATE_COILS : gate_board == 2 ? b[i + 3] : b[i + 2];
        if (len && fires && coil < GATE_COILS) {
            if (gate_on != 1 && gate_block[coil]) { i += len; continue; }
            if (!gate_on || (gate_on == 2 && gate_pass[coil])) fires = 0;
        }
        if (gate_on == 2 && coil < GATE_COILS && !fires && len > (gate_board == 2 ? 4u : 2u) && gate_ends(b + i, gate_board)) {
            pthread_mutex_lock(&gate_mu);
            if (gate_last_n[coil] && gate_holds(gate_last[coil], gate_board)) gate_last_n[coil] = 0;
            pthread_mutex_unlock(&gate_mu);
        }
        if (len && fires) {
            pthread_mutex_lock(&gate_mu);
            gate_dropped++;
            if (coil < GATE_COILS) {
                struct timespec now; clock_gettime(CLOCK_MONOTONIC, &now);
                long ms = (now.tv_sec - gate_t0.tv_sec) * 1000L + (now.tv_nsec - gate_t0.tv_nsec) / 1000000L;
                if (ms < GATE_EARLY_MS) gate_early[coil]++;
                gate_count[coil]++;
                size_t c = len < GATE_MSG ? len : GATE_MSG;
                memcpy(gate_last[coil], b + i, c); gate_last_n[coil] = (int)c;
                gate_seq[coil] = ++gate_seq_no;
            }
            pthread_mutex_unlock(&gate_mu);
            i += len;
            continue;
        }
        if (!len) len = 1;
        memcpy(out + k, b + i, len); k += len; i += len;
    }
    return k;
}

static ssize_t gate_write(int fd, const void *buf, size_t n, int via_serial)
{
    unsigned char tmp[4096];
    if (n > sizeof tmp || fd <= 2) return -2;           /* not ours to look at */
    size_t k = gate_filter((const unsigned char *)buf, n, tmp);
    if (k == n) return -2;                              /* nothing dropped: the bytes go as they came */
    gate_fd = fd;
    if (k) {
        ssize_t w = via_serial ? pad_real_serial(fd, tmp, 0, (int)k, 1000) : real_write(fd, tmp, k);
        if (w < 0) return w;
        pad_count_out(fd, tmp, w);
    }
    return (ssize_t)n;                                  /* the game is told all of it went */
}

__attribute__((visibility("default"))) ssize_t write(int fd, const void *buf, size_t n)
{
    if (!real_write) real_write = (ssize_t (*)(int, const void *, size_t))dlsym(RTLD_NEXT, "write");
    if (gate_on || gate_blocks) {
        ssize_t r = gate_write(fd, buf, n, 0);
        if (r != -2) return r;
    }
    ssize_t w = real_write(fd, buf, n);
    pad_count_out(fd, buf, w);
    return w;
}

__attribute__((visibility("default"))) ssize_t read(int fd, void *buf, size_t n)
{
    if (!real_read) real_read = (ssize_t (*)(int, void *, size_t))dlsym(RTLD_NEXT, "read");
    ssize_t r = real_read(fd, buf, n);
    if (fd == pad_board_fd) pad_count_in(fd, buf, r);
    return r;
}

__attribute__((visibility("default"))) int close(int fd)
{
    if (!real_close) real_close = (int (*)(int))dlsym(RTLD_NEXT, "close");
    if (fd == pad_board_fd) pad_board_fd = -1;
    return real_close(fd);
}

/* Mono's SerialPort reads through this on a dllmap title */
__attribute__((visibility("default"))) int read_serial(int fd, unsigned char *buf, int off, int count)
{
    if (!real_read_serial) real_read_serial = (int (*)(int, unsigned char *, int, int))dlsym(RTLD_NEXT, "read_serial");
    if (!real_read_serial) { errno = ENOSYS; return -1; }
    pad_in_serial++;
    int r = real_read_serial(fd, buf, off, count);
    pad_in_serial--;
    if (r > 0 && fd == pad_board_fd) pad_count_in(fd, buf + off, r);
    return r;
}

/* Mono's SerialPort on a dllmap title calls this through our library (the real one beside the game is NEEDED) */
__attribute__((visibility("default"))) int write_serial(int fd, unsigned char *buf, int off, int count, int timeout)
{
    if (!real_write_serial) real_write_serial = (int (*)(int, unsigned char *, int, int, int))dlsym(RTLD_NEXT, "write_serial");
    if (!real_write_serial) { errno = ENOSYS; return -1; }
    if ((gate_on || gate_blocks) && count > 0) {
        if (!real_write) real_write = (ssize_t (*)(int, const void *, size_t))dlsym(RTLD_NEXT, "write");
        ssize_t r = gate_write(fd, buf + off, (size_t)count, 1);
        if (r != -2) return (int)r;
    }
    int w = pad_real_serial(fd, buf, off, count, timeout);
    if (w > 0) pad_count_out(fd, buf + off, w);
    return w;
}

__attribute__((visibility("default"))) void pad_gate(int on)
{
    if (!real_write) real_write = (ssize_t (*)(int, const void *, size_t))dlsym(RTLD_NEXT, "write");
    pthread_mutex_lock(&gate_mu);
    if (on && !gate_on) {
        gate_dropped = 0; memset(gate_count, 0, sizeof gate_count); memset(gate_early, 0, sizeof gate_early);
        memset(gate_last_n, 0, sizeof gate_last_n); clock_gettime(CLOCK_MONOTONIC, &gate_t0);
    }
    gate_on = on == 2 ? 2 : on ? 1 : 0;
    pthread_mutex_unlock(&gate_mu);
    plog("coil gate %s%s", on ? "ON: the game's coil messages are held back" : "off",
         on ? "" : gate_dropped ? "" : " (it held back none)");
}

__attribute__((visibility("default"))) long pad_gate_dropped(void) { return gate_dropped; }
__attribute__((visibility("default"))) int pad_gate_board(void) { return gate_board; }

/* the coils the game asked to fire while the gate was on, the most asked first */
__attribute__((visibility("default"))) int pad_gate_coils(int *coils, int *counts, int cap)
{
    int n = 0;
    pthread_mutex_lock(&gate_mu);
    for (int c = 0; c < GATE_COILS; c++) {
        if (!gate_count[c]) continue;
        int at = n < cap ? n : cap - 1;
        if (n >= cap && gate_count[c] <= counts[cap - 1]) continue;
        while (at > 0 && counts[at - 1] < gate_count[c]) { if (at < cap) { coils[at] = coils[at - 1]; counts[at] = counts[at - 1]; } at--; }
        coils[at] = c; counts[at] = gate_count[c];
        if (n < cap) n++;
    }
    pthread_mutex_unlock(&gate_mu);
    return n;
}

/* the coil to kick the ball out with: the one asked most in the hold's first seconds (a holder retries its eject
 * then; a flasher or the ball search comes later), else the one asked most; -1 none */
__attribute__((visibility("default"))) int pad_gate_holder(void)
{
    int best = -1;
    pthread_mutex_lock(&gate_mu);
    for (int c = 0; c < GATE_COILS; c++) if (gate_early[c] && (best < 0 || gate_early[c] > gate_early[best])) best = c;
    if (best < 0) for (int c = 0; c < GATE_COILS; c++) if (gate_count[c] && (best < 0 || gate_count[c] > gate_count[best])) best = c;
    pthread_mutex_unlock(&gate_mu);
    return best;
}

__attribute__((visibility("default"))) void pad_gate_pass(int coil, int on)
{
    if (coil >= 0 && coil < GATE_COILS) gate_pass[coil] = on ? 1 : 0;
}

__attribute__((visibility("default"))) void pad_gate_block(int coil, int on)
{
    if (coil < 0 || coil >= GATE_COILS) return;
    if (!real_write) real_write = (ssize_t (*)(int, const void *, size_t))dlsym(RTLD_NEXT, "write");
    pthread_mutex_lock(&gate_mu);
    if (gate_block[coil] != (on ? 1 : 0)) { gate_block[coil] = on ? 1 : 0; gate_blocks += on ? 1 : -1; }
    pthread_mutex_unlock(&gate_mu);
}

/* the coils with a kept message, in the order the game asked for them */
__attribute__((visibility("default"))) int pad_gate_kept(int *coils, int cap)
{
    int n = 0;
    pthread_mutex_lock(&gate_mu);
    for (int c = 0; c < GATE_COILS; c++) {
        if (!gate_last_n[c] || n >= cap) continue;
        int at = n++;
        while (at > 0 && gate_seq[coils[at - 1]] > gate_seq[c]) { coils[at] = coils[at - 1]; at--; }
        coils[at] = c;
    }
    pthread_mutex_unlock(&gate_mu);
    return n;
}

/* the kept message of `coil` sent to the board now (the gate off): 1 when it went */
__attribute__((visibility("default"))) int pad_gate_kick(int coil)
{
    unsigned char m[GATE_MSG];
    int n;
    if (coil < 0 || coil >= GATE_COILS || gate_fd < 0 || !real_write) return 0;
    pthread_mutex_lock(&gate_mu);
    n = gate_last_n[coil];
    memcpy(m, gate_last[coil], (size_t)n);
    pthread_mutex_unlock(&gate_mu);
    if (n <= 0) return 0;
    ssize_t w = real_write(gate_fd, m, (size_t)n);
    pad_count_out(gate_fd, m, w);
    plog("kick: coil %d's kept message (%d bytes) sent: %s", coil, n, w == n ? "went" : "FAILED");
    return w == n;
}
