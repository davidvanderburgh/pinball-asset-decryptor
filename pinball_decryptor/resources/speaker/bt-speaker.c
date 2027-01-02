/* bt-speaker - the machine as a Bluetooth speaker (PAD-2802).
 *
 * The card's own Bluetooth service (BlueZ 4.101, bluetoothd) does the radio, the pairing and the links. This tells it, over
 * D-Bus, that the machine can play a phone's music (an A2DP sink taking SBC, the one format every phone has), takes the
 * stream it then hands over, decodes that with FFmpeg's library and writes 44100 Hz, 16 bit, stereo into the same pipe the
 * AirPlay and DLNA receivers beside it use. Part of Pinball Asset Decryptor and under its licence; FFmpeg is LGPL 2.1 or
 * later, and build-binaries.sh makes both from source.
 *
 *   bt-speaker -a <name> [-b <bus socket>] [-v] -- <fifo>
 *
 * speaker.sh starts it when no game is on and there is an adapter, and ends it (TERM) when a game starts: it then lets go of
 * the phone, which goes on by itself on its own speaker, and remembers it in <fifo>.phone to call it back afterwards.
 *
 * With BLUEZ5 (PAD-2799: Stern Spike 3 and Jersey Jack, whose systems have BlueZ 5) it speaks that one's D-Bus language. The
 * adapter and the service are the game's there, which uses them for a player's headphones: this asks for what it needs, and at
 * the end lets go of the phones it took and of nothing else. On a Jersey Jack, PulseAudio offers phones a speaker as well,
 * and a phone may pick that one: its sound is then recorded from PulseAudio (parec), which speaker.sh keeps from playing it.
 *
 * One thread, one loop: the bus and the sound. Root is given up first. A phone may pair without a code, as with any
 * Bluetooth speaker, but it is let in to the sound services only: no keyboard, no network, no files. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#ifdef BLUEZ5
#include <sys/wait.h>
#endif

#include <libavcodec/avcodec.h>
#include <libavutil/channel_layout.h>
#include <libavutil/log.h>
#include <libswresample/swresample.h>

#define RATE 44100
#define AGENT "/pad/agent"
#define ENDPOINT "/pad/sink"
#define UUID_SINK "0000110b-0000-1000-8000-00805f9b34fb"
#ifdef BLUEZ5
#define UUID_SOURCE "0000110a-0000-1000-8000-00805f9b34fb"
#define MSG_MAX (1u << 20)              /* every device the adapter has seen comes in one message */
#else
#define MSG_MAX 65536
#endif
#define QUIET_S 5                       /* this long of pure silence, and another phone may have the speaker */

static const char *name_, *fifo;
static char memo[256];                  /* the phone to call back after a game */
static int verbose;
static volatile sig_atomic_t ending;

static void say(const char *f, ...)
{
    va_list a;
    if (!verbose) return;
    va_start(a, f);
    vfprintf(stderr, f, a);
    va_end(a);
    fputc('\n', stderr);
}

static double now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

/* ---- D-Bus: as much of it as this needs ------------------------------------------------------------------------------- */

struct wr { uint8_t b[2048]; unsigned n; };
static void w_pad(struct wr *w, unsigned to) { while (w->n % to && w->n < sizeof w->b) w->b[w->n++] = 0; }
static void w_raw(struct wr *w, const void *p, unsigned n)
{
    if (n > sizeof w->b - w->n) { fprintf(stderr, "message too long\n"); exit(1); }
    memcpy(w->b + w->n, p, n);
    w->n += n;
}
static void w_y(struct wr *w, uint8_t v) { w_raw(w, &v, 1); }
static void w_u(struct wr *w, uint32_t v) { w_pad(w, 4); w_raw(w, &v, 4); }    /* both ends are little endian */
static void w_s(struct wr *w, const char *s) { w_u(w, (uint32_t)strlen(s)); w_raw(w, s, (unsigned)strlen(s) + 1); }
static void w_g(struct wr *w, const char *s) { w_y(w, (uint8_t)strlen(s)); w_raw(w, s, (unsigned)strlen(s) + 1); }

struct rd { const uint8_t *b; unsigned at, n; int bad; };
static const uint8_t *r_raw(struct rd *r, unsigned n)
{
    const uint8_t *p = r->b + r->at;
    if (r->bad || n > r->n - r->at) { r->bad = 1; return (const uint8_t *)"\0\0\0\0\0\0\0"; }
    r->at += n;
    return p;
}
static void r_pad(struct rd *r, unsigned to) { r_raw(r, (to - r->at % to) % to); }
static uint8_t r_y(struct rd *r) { return *r_raw(r, 1); }
static uint16_t r_q(struct rd *r) { uint16_t v; r_pad(r, 2); memcpy(&v, r_raw(r, 2), 2); return v; }
static uint32_t r_u(struct rd *r) { uint32_t v; r_pad(r, 4); memcpy(&v, r_raw(r, 4), 4); return v; }
static const char *r_str(struct rd *r, unsigned n)
{
    const char *p;
    if (n >= MSG_MAX) r->bad = 1;
    p = (const char *)r_raw(r, n + 1);
    return r->bad || p[n] || strlen(p) != n ? (r->bad = 1, "") : p;
}
static const char *r_s(struct rd *r) { return r_str(r, r_u(r)); }
static const char *r_g(struct rd *r) { return r_str(r, r_y(r)); }

static unsigned align_of(char c)
{
    return c == 'y' || c == 'g' || c == 'v' ? 1 : c == 'n' || c == 'q' ? 2 : strchr("xtd({", c) ? 8 : 4;
}
/* steps over one value of the type at *t, and *t over that type */
static void r_skip(struct rd *r, const char **t, int deep)
{
    char c = **t;
    if (!c || deep > 16) { r->bad = 1; return; }
    ++*t;
    r_pad(r, align_of(c));
    switch (c) {
    case 'y': r_raw(r, 1); break;
    case 'n': case 'q': r_raw(r, 2); break;
    case 'b': case 'i': case 'u': case 'h': r_raw(r, 4); break;
    case 'x': case 't': case 'd': r_raw(r, 8); break;
    case 's': case 'o': r_s(r); break;
    case 'g': r_g(r); break;
    case 'v': { const char *s = r_g(r); r_skip(r, &s, deep + 1); break; }
    case '(': case '{':
        while (!r->bad && **t && **t != ')' && **t != '}') r_skip(r, t, deep + 1);
        if (**t) ++*t; else r->bad = 1;
        break;
    case 'a': {
        uint32_t n = r_u(r);
        struct rd none = { (const uint8_t *)"", 0, 0, 0 };
        int depth = 0;
        r_pad(r, align_of(**t ? **t : 'y'));
        r_raw(r, n);
        (void)none;
        while (**t == 'a') ++*t;
        do {                            /* over the type of its items */
            char k = **t;
            if (!k) { r->bad = 1; break; }
            if (k == '(' || k == '{') depth++;
            if (k == ')' || k == '}') depth--;
            ++*t;
        } while (depth > 0);
        break;
    }
    default: r->bad = 1;
    }
}

struct msg {
    uint8_t type;                       /* 1 call, 2 answer, 3 error, 4 signal */
    uint32_t serial, answers;
    const char *path, *iface, *member, *error, *sender, *sig;
    struct rd body;
    uint8_t *raw;
};

static int bus = -1, got_fd = -1;
static uint32_t serial;

static int send_all(const uint8_t *p, size_t n)
{
    while (n) {
        ssize_t k = send(bus, p, n, MSG_NOSIGNAL);
        if (k <= 0) { if (k < 0 && errno == EINTR) continue; return 0; }
        p += k;
        n -= (size_t)k;
    }
    return 1;
}

static void field(struct wr *h, uint8_t code, const char *type, const char *v)
{
    if (!v || !*v) return;
    w_pad(h, 8);
    w_y(h, code);
    w_g(h, type);
    if (*type == 'g') w_g(h, v); else w_s(h, v);
}

static uint32_t bus_send(uint8_t type, const char *dest, const char *path, const char *iface, const char *member,
                         const char *error, uint32_t answers, const char *sig, const struct wr *body)
{
    struct wr h = { .n = 0 };
    uint32_t n, len = body ? body->n : 0;
    uint8_t start[4] = { 'l', type, type == 1 ? 0 : 1, 1 };
    w_raw(&h, start, 4);
    w_u(&h, len);
    w_u(&h, ++serial);
    w_u(&h, 0);
    field(&h, 1, "o", path);
    field(&h, 2, "s", iface);
    field(&h, 3, "s", member);
    field(&h, 4, "s", error);
    if (answers) { w_pad(&h, 8); w_y(&h, 5); w_g(&h, "u"); w_u(&h, answers); }
    field(&h, 6, "s", dest);
    field(&h, 8, "g", sig);
    n = h.n - 16;
    memcpy(h.b + 12, &n, 4);
    w_pad(&h, 8);
    if (!send_all(h.b, h.n) || (len && !send_all(body->b, len))) { fprintf(stderr, "the bus is gone\n"); exit(1); }
    return serial;
}

static int recv_all(uint8_t *p, size_t n)
{
    while (n) {
        union { char b[CMSG_SPACE(4 * sizeof(int))]; struct cmsghdr h; } c;
        struct iovec v = { p, n };
        struct msghdr m = { .msg_iov = &v, .msg_iovlen = 1, .msg_control = c.b, .msg_controllen = sizeof c.b };
        struct cmsghdr *h;
        ssize_t k = recvmsg(bus, &m, MSG_CMSG_CLOEXEC);
        if (k <= 0) { if (k < 0 && errno == EINTR) { if (ending > 1) return 0; continue; } return 0; }
        for (h = CMSG_FIRSTHDR(&m); h; h = CMSG_NXTHDR(&m, h))
            if (h->cmsg_level == SOL_SOCKET && h->cmsg_type == SCM_RIGHTS) {
                unsigned i, fds = (unsigned)((h->cmsg_len - CMSG_LEN(0)) / sizeof(int));
                for (i = 0; i < fds; i++) {
                    int fd;
                    memcpy(&fd, CMSG_DATA(h) + i * sizeof fd, sizeof fd);
                    if (got_fd >= 0) close(got_fd);
                    got_fd = fd;
                }
            }
        p += k;
        n -= (size_t)k;
    }
    return 1;
}

/* the next message; the bus gone, or talking nonsense, ends this process and speaker.sh starts it again */
static struct msg bus_recv(void)
{
    struct msg m = { .path = "", .iface = "", .member = "", .error = "", .sender = "", .sig = "" };
    uint8_t h[16];
    uint32_t len, fields, all, end;
    struct rd r;
    if (!recv_all(h, 16)) { if (!ending) fprintf(stderr, "the bus is gone\n"); exit(1); }
    memcpy(&len, h + 4, 4);
    memcpy(&m.serial, h + 8, 4);
    memcpy(&fields, h + 12, 4);
    if (h[0] != 'l' || h[3] != 1 || len > MSG_MAX || fields > MSG_MAX) { fprintf(stderr, "not a D-Bus message\n"); exit(1); }
    m.type = h[1];
    all = 16 + ((fields + 7) & ~7u) + len;
    if (!(m.raw = malloc(all + 1))) exit(1);
    memcpy(m.raw, h, 16);
    if (!recv_all(m.raw + 16, all - 16)) exit(1);
    r = (struct rd){ m.raw, 16, 16 + fields, 0 };
    end = 16 + fields;
    while (!r.bad && r.at < end) {
        uint8_t code;
        const char *t;
        r_pad(&r, 8);
        code = r_y(&r);
        t = r_g(&r);
        if (code == 5 && !strcmp(t, "u")) m.answers = r_u(&r);
        else if (code == 8 && !strcmp(t, "g")) m.sig = r_g(&r);
        else if (code && code < 8 && (!strcmp(t, "s") || !strcmp(t, "o"))) {
            const char *s = r_s(&r);
            if (code == 1) m.path = s;
            if (code == 2) m.iface = s;
            if (code == 3) m.member = s;
            if (code == 4) m.error = s;
            if (code == 7) m.sender = s;
        } else r_skip(&r, &t, 0);
    }
    if (r.bad) { fprintf(stderr, "not a D-Bus message\n"); exit(1); }
    m.body = (struct rd){ m.raw + 16 + ((fields + 7) & ~7u), 0, len, 0 };
    return m;
}

static void heard(struct msg *m);

/* calls and waits for the answer; what comes in meanwhile is heard. The caller frees .raw. type 2: it worked. */
static struct msg call(const char *dest, const char *path, const char *iface, const char *member, const char *sig,
                       const struct wr *body)
{
    uint32_t me = bus_send(1, dest, path, iface, member, 0, 0, sig, body);
    double until = now() + 30;
    for (;;) {
        struct pollfd p = { bus, POLLIN, 0 };
        struct msg m;
        if (now() > until) { fprintf(stderr, "no answer to %s\n", member); exit(1); }
        if (poll(&p, 1, 1000) <= 0) continue;
        m = bus_recv();
        if ((m.type == 2 || m.type == 3) && m.answers == me) {
            if (m.type == 3) say("%s: %s", member, m.error);
            return m;
        }
        heard(&m);
        free(m.raw);
    }
}

static int bluez(const char *path, const char *iface, const char *member, const char *sig, const struct wr *body)
{
    struct msg m = call("org.bluez", path, iface, member, sig, body);
    free(m.raw);
    return m.type == 2;
}

static int bus_open(const char *where)
{
    struct sockaddr_un a = { .sun_family = AF_UNIX };
    char t[128], hex[32] = "", uid[16];
    unsigned i, n = 0;
    struct msg m;
    bus = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    snprintf(a.sun_path, sizeof a.sun_path, "%s", where);
    if (bus < 0 || connect(bus, (struct sockaddr *)&a, sizeof a)) return 0;
    snprintf(uid, sizeof uid, "%u", (unsigned)geteuid());
    for (i = 0; uid[i]; i++) sprintf(hex + 2 * i, "%02x", (unsigned char)uid[i]);
    snprintf(t, sizeof t, "%cAUTH EXTERNAL %s\r\nNEGOTIATE_UNIX_FD\r\nBEGIN\r\n", 0, hex);
    if (!send_all((uint8_t *)t, 1 + strlen(t + 1))) return 0;
    for (i = 0; i < 2; i++) {           /* "OK <guid>", "AGREE_UNIX_FD": a byte at a time, the first message follows */
        for (n = 0; n < sizeof t - 1; n++) {
            if (read(bus, t + n, 1) != 1) return 0;
            if (t[n] == '\n') break;
        }
        t[n] = 0;
        if (strncmp(t, i ? "AGREE_UNIX_FD" : "OK ", i ? 13 : 3)) return 0;
    }
    m = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "Hello", 0, 0);
    free(m.raw);
    return m.type == 2;
}

static void listen_for(const char *rule)
{
    struct wr w = { .n = 0 };
    struct msg m;
    w_s(&w, rule);
    m = call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch", "s", &w);
    free(m.raw);
}

/* ---- the sound -------------------------------------------------------------------------------------------------------- */

static char adapter[128], transport[160], phone[160];   /* where BlueZ keeps them; "" none */
static int playing, gone;               /* the phone is sending; the adapter or BlueZ went */
static float want = 1, gain = 1;        /* the phone's volume, when it leaves that to the speaker */

static int sound = -1;                  /* the stream from the phone */
static uint8_t packet[8192];
static AVCodecContext *dec;
static AVFrame *frame;
static AVPacket *pkt;
static SwrContext *swr;
static int swr_rate, swr_ch;
#ifdef BLUEZ5
static char pulse[160];                 /* a phone's link that PulseAudio has, not this; "" none */
static pid_t recorder;                  /* parec, while it plays */
#endif

static int pipe_fd = -1, pipe_mine, nrest;
static unsigned char rest[4];           /* of a frame the pipe took only part of */
static double loud;                     /* when something other than silence last came */

/* the pipe has one writer at a time: who holds its lock. The receivers beside this one do the same. */
static int pipe_take(void)
{
    if (pipe_mine) return 1;
    if (pipe_fd < 0) pipe_fd = open(fifo, O_WRONLY | O_NONBLOCK | O_CLOEXEC);
    if (pipe_fd < 0) return 0;
    pipe_mine = flock(pipe_fd, LOCK_EX | LOCK_NB) == 0;
    if (pipe_mine) say("the speaker is this phone's");
    return pipe_mine;
}

static void pipe_leave(void)
{
    if (!pipe_mine) return;
    flock(pipe_fd, LOCK_UN);
    pipe_mine = 0;
    say("the speaker is free");
}

static void heard_sound(int16_t *s, int n)
{
    ssize_t w;
    int i, any = 0;
    for (i = 0; i < 2 * n && !any; i++) any = s[i] > 1 || s[i] < -1;
    if (any) loud = now();
    /* silence neither takes the speaker from another phone nor keeps it for long */
    if (now() - loud > QUIET_S) { pipe_leave(); return; }
    if (!pipe_mine && !any) return;
    if (!pipe_take()) return;           /* another phone has it: this one is heard once that stops */
    for (i = 0; i < n; i++) {           /* a step of the volume takes some 20 ms: no click */
        gain += gain < want ? (want - gain < .001f ? want - gain : .001f) : -(gain - want < .001f ? gain - want : .001f);
        s[2 * i] = (int16_t)(s[2 * i] * gain);
        s[2 * i + 1] = (int16_t)(s[2 * i + 1] * gain);
    }
    if (nrest) {
        w = write(pipe_fd, rest, (size_t)nrest);
        if (w > 0) { nrest -= (int)w; memmove(rest, rest + w, (size_t)nrest); }
        if (nrest) return;
    }
    w = write(pipe_fd, s, (size_t)n * 4);
    if (w < 0 && errno != EAGAIN && errno != EINTR) { pipe_leave(); close(pipe_fd); pipe_fd = -1; nrest = 0; }
    if (w > 0 && w % 4) {               /* full: the rest of the block is dropped, but never half a frame */
        nrest = 4 - (int)(w % 4);
        memcpy(rest, (char *)s + w, (size_t)nrest);
    }
}

/* one packet off the air: an RTP header, a count, and that many SBC frames */
static void sound_packet(unsigned n)
{
    static int16_t out[4096 * 2];
    unsigned at = 12 + 4u * (packet[0] & 15), frames;
    if (n < at + 1 || packet[0] >> 6 != 2) return;
    frames = packet[at] & 15;
    if (packet[at] & 0x80) return;      /* a frame in pieces: only ever one too big for the link, and none is */
    at++;
    while (frames-- && at + 4 <= n) {
        static const uint8_t blocks[] = { 4, 8, 12, 16 };
        static const int rates[] = { 16000, 32000, 44100, 48000 };
        const uint8_t *f = packet + at;
        unsigned mode = f[1] >> 2 & 3, sub = f[1] & 1 ? 8 : 4, blk = blocks[f[1] >> 4 & 3], pool = f[2], len;
        unsigned ch = mode ? 2 : 1;     /* mono, dual, stereo, joint stereo */
        if (f[0] != 0x9c) return;
        len = 4 + sub * ch / 2 + ((mode == 3 ? sub : 0) + blk * (mode < 2 ? ch : 1) * pool + 7) / 8;
        if (len > n - at) return;
        if (av_new_packet(pkt, (int)len)) return;
        memcpy(pkt->data, f, len);
        dec->sample_rate = rates[f[1] >> 6];    /* FFmpeg's decoder leaves that to whoever read the file */
        at += len;
        if (avcodec_send_packet(dec, pkt) == 0)
            while (avcodec_receive_frame(dec, frame) == 0) {
                uint8_t *to = (uint8_t *)out;
                int got;
                if (!swr || swr_rate != frame->sample_rate || swr_ch != frame->ch_layout.nb_channels) {
                    AVChannelLayout two = AV_CHANNEL_LAYOUT_STEREO;
                    swr_free(&swr);
                    if (swr_alloc_set_opts2(&swr, &two, AV_SAMPLE_FMT_S16, RATE, &frame->ch_layout,
                                            (enum AVSampleFormat)frame->format, frame->sample_rate, 0, 0) || swr_init(swr)) {
                        swr_free(&swr);
                        break;
                    }
                    swr_rate = frame->sample_rate;
                    swr_ch = frame->ch_layout.nb_channels;
                    say("the sound is %d Hz, %d channel(s)", swr_rate, swr_ch);
                }
                got = swr_convert(swr, &to, 4096, (const uint8_t **)frame->extended_data, frame->nb_samples);
                if (got > 0) heard_sound(out, got);
            }
        av_packet_unref(pkt);
    }
}

static void sound_end(void)
{
    if (sound >= 0) { close(sound); sound = -1; say("the stream ended"); }
#ifdef BLUEZ5
    if (recorder > 0) { kill(recorder, SIGKILL); waitpid(recorder, 0, 0); recorder = 0; }
#endif
    pipe_leave();
    nrest = 0;
}

#ifdef BLUEZ5
/* the phone plays to PulseAudio: what that hears is recorded from it, at the phone's volume already */
static void record(void)
{
    char from[64] = "--device=bluez_source.", *a = strstr(phone, "dev_");
    char *argv[] = { "parec", from, "--raw", "--format=s16le", "--rate=44100", "--channels=2", "--latency-msec=50", 0 };
    int p[2];
    if (!a || strlen(a) != 21 || pipe2(p, O_CLOEXEC)) return;
    strcat(strcat(from, a + 4), ".a2dp_source");
    recorder = fork();
    if (!recorder) {
        struct rlimit all;
        if (!getrlimit(RLIMIT_AS, &all)) { all.rlim_cur = all.rlim_max; setrlimit(RLIMIT_AS, &all); }
        dup2(p[1], 1);
        execvp(argv[0], argv);
        _exit(1);
    }
    close(p[1]);
    if (recorder < 0) { close(p[0]); return; }
    sound = p[0];
    fcntl(sound, F_SETFL, O_NONBLOCK);
    want = gain = 1;
    loud = now();
    say("the phone plays, by way of PulseAudio");
}

static void recorded(const uint8_t *p, unsigned n)
{
    static int16_t out[sizeof packet / 2 + 2];
    static unsigned part;
    memcpy((uint8_t *)out + part, p, n);
    n += part;
    part = n & 3;
    heard_sound(out, (int)(n / 4));
    memmove(out, (uint8_t *)out + (n & ~3u), part);
}
#endif

/* the phone plays: BlueZ hands over the stream as an open file */
static void sound_begin(void)
{
#ifdef BLUEZ5
    if (!*transport) { record(); return; }
    if (got_fd >= 0) { close(got_fd); got_fd = -1; }
    struct msg m = call("org.bluez", transport, "org.bluez.MediaTransport1", "TryAcquire", 0, 0);
#else
    struct wr w = { .n = 0 };
    struct msg m;
    w_s(&w, "r");
    if (got_fd >= 0) { close(got_fd); got_fd = -1; }
    m = call("org.bluez", transport, "org.bluez.MediaTransport", "Acquire", "s", &w);
#endif
    free(m.raw);
    if (m.type != 2 || got_fd < 0) return;
    sound = got_fd;
    got_fd = -1;
    fcntl(sound, F_SETFL, O_NONBLOCK);
    avcodec_flush_buffers(dec);
    loud = now();
    say("the phone plays");
}

/* ---- what BlueZ says and asks ----------------------------------------------------------------------------------------- */

static void set_phone(const char *p)
{
    int fd;
    if (strcmp(phone, p)) say("phone: %s", *p ? p : "none");
    snprintf(phone, sizeof phone, "%s", p);
    if (*p && (fd = open(memo, O_WRONLY | O_TRUNC | O_CLOEXEC | O_NOFOLLOW)) >= 0) {
        const char *a = strstr(p, "dev_");      /* its address: the path before it is another one each start */
        if (a && write(fd, a, strlen(a)) < 0) say("the phone is not remembered");
        close(fd);
    }
}

static void volume(unsigned v)
{
    float x = (float)(v > 127 ? 127 : v) / 127;
    want = x * x;
    say("volume %u", v);
}

#ifdef BLUEZ5
static char phones[4][160];             /* every one let in: they are let go when a game starts, and nobody else is */
#define OPTIONS "a:b:tv"
static int trust;                       /* -t, for Spike 3: only root may speak to BlueZ there, and every phone
                                         * not marked as trusted is forgotten as the machine starts */
static void remember(const char *p)
{
    unsigned i;
    struct wr w = { .n = 0 };
    for (i = 0; i < 4 && *phones[i]; i++) if (!strcmp(phones[i], p)) return;
    if (i == 4) { memmove(phones[0], phones[1], sizeof phones - sizeof phones[0]); i = 3; }
    snprintf(phones[i], sizeof phones[i], "%s", p);
    if (!trust) return;
    w_s(&w, "org.bluez.Device1"); w_s(&w, "Trusted"); w_g(&w, "b"); w_u(&w, 1);
    bus_send(1, "org.bluez", p, "org.freedesktop.DBus.Properties", "Set", 0, 0, "ssv", &w);     /* nobody waits for the answer */
}

/* one interface's properties on one of BlueZ's objects: as it is found, appears or changes */
static void properties(const char *path, const char *iface, struct rd *r)
{
    int link = !strcmp(iface, "org.bluez.MediaTransport1"), sink = 0, vol = -1;
    const char *device = "", *state = "";
    uint32_t n = r_u(r), end;
    r_pad(r, 8);
    end = r->at + n;
    while (!r->bad && r->at < end) {
        const char *k, *t;
        r_pad(r, 8);
        k = r_s(r);
        t = r_g(r);
        if (link && !strcmp(k, "Device") && !strcmp(t, "o")) device = r_s(r);
        else if (link && !strcmp(k, "State") && !strcmp(t, "s")) state = r_s(r);
        else if (link && !strcmp(k, "UUID") && !strcmp(t, "s")) sink = !strcasecmp(r_s(r), UUID_SINK);
        else if (link && !strcmp(k, "Volume") && !strcmp(t, "q")) vol = r_q(r);
        else r_skip(r, &t, 0);
    }
    if (r->bad) return;
    if (!strcmp(iface, "org.bluez.Adapter1") && !*adapter) snprintf(adapter, sizeof adapter, "%s", path);
    if (!link) return;
    if (sink && *device && strcmp(path, transport) && !*transport) {   /* ours says so itself (SetConfiguration), before or after this */
        snprintf(pulse, sizeof pulse, "%s", path);
        set_phone(device);
        remember(device);
        say("a link of somebody else's: %s", path);
    }
    if (strcmp(path, *transport ? transport : pulse)) return;
    if (vol >= 0 && *transport) volume((unsigned)vol);
    if (*state) { say("%s is %s", path, state); playing = strcmp(state, "idle") != 0; }
}

static void interfaces(const char *path, struct rd *r)
{
    uint32_t n = r_u(r), end;
    r_pad(r, 8);
    end = r->at + n;
    while (!r->bad && r->at < end) {
        const char *iface;
        r_pad(r, 8);
        iface = r_s(r);
        properties(path, iface, r);
    }
}
#endif

/* the settings in a dictionary: of a transport, or of its configuration */
static void settings(struct rd *r)
{
    uint32_t n = r_u(r), end;
    r_pad(r, 8);
    end = r->at + n;
    while (!r->bad && r->at < end) {
        const char *k, *t;
        r_pad(r, 8);
        k = r_s(r);
        t = r_g(r);
        if (!strcmp(k, "Device") && !strcmp(t, "o")) {
            set_phone(r_s(r));
#ifdef BLUEZ5
            if (*phone) remember(phone);    /* a trusted phone asks nobody before it comes in */
#endif
        }
        else if (!strcmp(k, "Volume") && !strcmp(t, "q")) volume(r_q(r));
        else r_skip(r, &t, 0);
    }
}

/* the format, when this end is the one to choose: 44100 Hz joint stereo, as good as the phone lets it be */
static int choose(const uint8_t *c, unsigned n, uint8_t *to)
{
    if (n < 4) return 0;
    to[0] = c[0] & 0x20 ? 0x20 : c[0] & 0x10 ? 0x10 : 0;
    to[0] |= c[0] & 1 ? 1 : c[0] & 2 ? 2 : c[0] & 4 ? 4 : c[0] & 8;
    to[1] = c[1] & 0x10 ? 0x10 : c[1] & 0x20 ? 0x20 : c[1] & 0x40 ? 0x40 : c[1] & 0x80;
    to[1] |= c[1] & 4 ? 4 : c[1] & 8;
    to[1] |= c[1] & 1 ? 1 : c[1] & 2;
    to[2] = c[2] < 2 ? 2 : c[2];
    to[3] = c[3] > 53 ? 53 : c[3];
    return to[0] >> 4 && to[0] & 15 && to[1] >> 4 && to[1] & 12 && to[1] & 3 && to[2] <= to[3];
}

static int sound_service(const char *uuid)
{
    static const char *const ok[] = { "0000110a", "0000110b", "0000110c", "0000110d", "0000110e", "0000110f" };
    unsigned i;
    for (i = 0; i < sizeof ok / sizeof *ok; i++)
        if (!strncasecmp(uuid, ok[i], 8) && !strcasecmp(uuid + 8, UUID_SINK + 8)) return 1;
    return 0;
}

static void refuse(const struct msg *m, const char *why) { bus_send(3, m->sender, 0, 0, 0, why, m->serial, 0, 0); }
static void agree(const struct msg *m) { bus_send(2, m->sender, 0, 0, 0, 0, m->serial, 0, 0); }

/* never calls out from here: it may run inside a call */
static void heard(struct msg *m)
{
    struct rd *r = &m->body;
    if (m->type == 1) {
        int agent = !strcmp(m->path, AGENT), end = !strcmp(m->path, ENDPOINT);
#ifdef BLUEZ5
#define ASKS "AuthorizeService"
#else
#define ASKS "Authorize"
#endif
        if (agent && !strcmp(m->member, ASKS) && !strcmp(m->sig, "os")) {
            const char *uuid;
            r_s(r);
            uuid = r_s(r);
            say("%s asks for %s", m->member, uuid);
            if (!r->bad && sound_service(uuid)) agree(m);
            else refuse(m, "org.bluez.Error.Rejected");
        } else if (agent && (!strcmp(m->member, "RequestConfirmation") || !strcmp(m->member, "Cancel") ||
#ifdef BLUEZ5
                             !strcmp(m->member, "RequestAuthorization") ||
#endif
                             !strcmp(m->member, "Release") || !strcmp(m->member, "DisplayPasskey") ||
                             !strcmp(m->member, "DisplayPinCode"))) {
            say("agent: %s", m->member);
            agree(m);
        } else if (agent && !strcmp(m->member, "RequestPinCode")) {    /* phones older than 2009 type a code */
            struct wr w = { .n = 0 };
            w_s(&w, "0000");
            bus_send(2, m->sender, 0, 0, 0, 0, m->serial, "s", &w);
        } else if (end && !strcmp(m->member, "SetConfiguration") && !strcmp(m->sig, "oa{sv}")) {
            const char *t = r_s(r);
            if (!r->bad) snprintf(transport, sizeof transport, "%s", t);
            want = 1;
            settings(r);
#ifdef BLUEZ5
            pulse[0] = 0;
            playing = 0;
            remember(phone);
#endif
            say("the link is ready: %s", transport);
            agree(m);
        } else if (end && !strcmp(m->member, "SelectConfiguration") && !strcmp(m->sig, "ay")) {
            uint32_t n = r_u(r);
            const uint8_t *c = r_raw(r, n);
            uint8_t to[4];
            struct wr w = { .n = 0 };
            if (r->bad || !choose(c, n, to)) { refuse(m, "org.bluez.Error.Rejected"); return; }
            w_u(&w, 4);
            w_raw(&w, to, 4);
            bus_send(2, m->sender, 0, 0, 0, 0, m->serial, "ay", &w);
        } else if (end && (!strcmp(m->member, "ClearConfiguration") || !strcmp(m->member, "Release"))) {
#ifdef BLUEZ5
            if (*m->sig && strcmp(r_s(r), transport)) { agree(m); return; }      /* another phone's */
#endif
            say("the link is over (%s)", m->member);
            transport[0] = 0;
            playing = 0;
            set_phone("");
            agree(m);
        } else refuse(m, "org.freedesktop.DBus.Error.UnknownMethod");
#ifdef BLUEZ5
    } else if (m->type == 4) {
        if (!strcmp(m->member, "PropertiesChanged") && !strcmp(m->sig, "sa{sv}as")) {
            const char *iface = r_s(r);
            properties(m->path, iface, r);
        } else if (!strcmp(m->member, "InterfacesAdded") && !strcmp(m->sig, "oa{sa{sv}}")) {
            const char *path = r_s(r);
            interfaces(path, r);
        } else if (!strcmp(m->member, "InterfacesRemoved") && !strcmp(m->sig, "oas")) {
            const char *path = r_s(r);
            uint32_t n = r_u(r), end = r->at + n;
            while (!r->bad && r->at < end) {
                const char *iface = r_s(r);
                if (!strcmp(iface, "org.bluez.Adapter1") && *adapter && !strcmp(path, adapter)) gone = 1;
                if (!strcmp(iface, "org.bluez.MediaTransport1") && *pulse && !strcmp(path, pulse)) {
                    pulse[0] = 0;
                    playing = 0;
                    set_phone("");
                }
            }
        } else if (!strcmp(m->member, "NameOwnerChanged") && *adapter) gone = 1;     /* only ever asked for org.bluez */
#else
    } else if (m->type == 4) {
        if (!strcmp(m->member, "PropertyChanged") && !strcmp(m->sig, "sv")) {
            const char *k = r_s(r), *t = r_g(r);
            if (!strcmp(m->iface, "org.bluez.AudioSource") && !strcmp(k, "State") && !strcmp(t, "s")) {
                const char *s = r_s(r);
                say("%s is %s", m->path, s);
                if (!r->bad && (!*phone || !strcmp(phone, m->path))) playing = !strcmp(s, "playing");
            } else if (!strcmp(m->iface, "org.bluez.MediaTransport") && !strcmp(m->path, transport) &&
                       !strcmp(k, "Volume") && !strcmp(t, "q")) volume(r_q(r));
        } else if (!strcmp(m->member, "AdapterRemoved") && !strcmp(m->iface, "org.bluez.Manager")) gone = 1;
        else if (!strcmp(m->member, "NameOwnerChanged") && *adapter) gone = 1;       /* only ever asked for org.bluez */
#endif
    }
}

/* ---- the machine's side ------------------------------------------------------------------------------------------------- */

#ifdef BLUEZ5
#define MEDIA "org.bluez.Media1"
#define DEVICE "org.bluez.Device1"

static int set(const char *key, const char *type, const char *s, uint32_t u)
{
    struct wr w = { .n = 0 };
    w_s(&w, "org.bluez.Adapter1");
    w_s(&w, key);
    w_g(&w, type);
    if (*type == 's') w_s(&w, s); else w_u(&w, u);
    return bluez(adapter, "org.freedesktop.DBus.Properties", "Set", "ssv", &w);
}

static int find_adapter(void)
{
    struct msg m = call("org.bluez", "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", 0, 0);
    if (m.type == 2 && !strcmp(m.sig, "a{oa{sa{sv}}}")) {
        struct rd *r = &m.body;
        uint32_t n = r_u(r), end;
        r_pad(r, 8);
        end = r->at + n;
        while (!r->bad && r->at < end) {
            const char *path;
            r_pad(r, 8);
            path = r_s(r);
            interfaces(path, r);
        }
    }
    free(m.raw);
    return *adapter != 0;
}

static int agent(const char *member, const char *how)
{
    struct wr w = { .n = 0 };
    w_s(&w, AGENT);
    if (how) w_s(&w, how);
    return bluez("/org/bluez", "org.bluez.AgentManager1", member, how ? "os" : "o", &w);
}

/* what kind of thing phones are told this is: a loudspeaker, not a computer, which some leave out of their list. Only root may
 * ask the kernel, so the socket is made before root is given up, and closed once this is said. */
static int class_fd = -1;
static void class_open(void)
{
    struct { uint16_t family, dev, channel; } a = { 31 /* AF_BLUETOOTH */, 0xffff, 3 /* HCI_CHANNEL_CONTROL */ };
    class_fd = socket(31, SOCK_RAW | SOCK_CLOEXEC | SOCK_NONBLOCK, 1 /* BTPROTO_HCI */);
    if (class_fd >= 0 && bind(class_fd, (struct sockaddr *)&a, sizeof a)) { close(class_fd); class_fd = -1; }
}
static void class_say(void)
{
    const char *hci = strstr(adapter, "/hci");
    struct { uint16_t op, index, len; uint8_t major, minor; } c = { 0x000e, 0, 2, 4, 0x14 };
    if (class_fd < 0) return;
    if (hci) c.index = (uint16_t)atoi(hci + 4);
    if (send(class_fd, &c, sizeof c, 0) < 0) say("the kind of device is not set");
    close(class_fd);
    class_fd = -1;
}
#else
#define MEDIA "org.bluez.Media"
static int set(const char *key, const char *type, const char *s, uint32_t u)
{
    struct wr w = { .n = 0 };
    w_s(&w, key);
    w_g(&w, type);
    if (*type == 's') w_s(&w, s); else w_u(&w, u);
    return bluez(adapter, "org.bluez.Adapter", "SetProperty", "sv", &w);
}

static int find_adapter(void)
{
    struct msg m = call("org.bluez", "/", "org.bluez.Manager", "DefaultAdapter", 0, 0);
    if (m.type == 2 && !strcmp(m.sig, "o")) {
        const char *p = r_s(&m.body);
        if (!m.body.bad) snprintf(adapter, sizeof adapter, "%s", p);
    }
    free(m.raw);
    return *adapter != 0;
}

#endif

static int offer(void)
{
    static const uint8_t sbc[4] = { 0x3f, 0xff, 2, 53 };    /* 44100 and 48000, every mode and size, the usual best quality */
    struct wr w = { .n = 0 };
    uint32_t at, n;
#ifdef BLUEZ5
    if (!agent("RegisterAgent", "NoInputNoOutput") || !agent("RequestDefaultAgent", 0)) say("somebody else answers the pairing");
#else
    w_s(&w, AGENT);
    w_s(&w, "NoInputNoOutput");
    if (!bluez(adapter, "org.bluez.Adapter", "RegisterAgent", "os", &w)) say("somebody else answers the pairing");
    w.n = 0;
#endif
    w_s(&w, ENDPOINT);
    w_u(&w, 0);
    at = w.n - 4;
    w_pad(&w, 8);
    n = w.n;
    w_s(&w, "UUID"); w_g(&w, "s"); w_s(&w, UUID_SINK);
    w_pad(&w, 8);
    w_s(&w, "Codec"); w_g(&w, "y"); w_y(&w, 0);
    w_pad(&w, 8);
    w_s(&w, "Capabilities"); w_g(&w, "ay"); w_u(&w, 4); w_raw(&w, sbc, 4);
    n = w.n - n;
    memcpy(w.b + at, &n, 4);
    if (!bluez(adapter, MEDIA, "RegisterEndpoint", "oa{sv}", &w)) return 0;
    set("Powered", "b", 0, 1);
#ifdef BLUEZ5
    set("Alias", "s", name_, 0);
    class_say();
#else
    set("Name", "s", name_, 0);
#endif
    set("PairableTimeout", "u", 0, 0);
    set("DiscoverableTimeout", "u", 0, 0);
    set("Pairable", "b", 0, 1);
    return set("Discoverable", "b", 0, 1);
}

/* the phone that was here when the last game started is called once. It answers, or it is not here any more. */
static void call_back(void)
{
    char a[32] = "", path[200];
    int fd = open(memo, O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    ssize_t n = fd < 0 ? 0 : read(fd, a, sizeof a - 1);
    if (fd >= 0) { if (ftruncate(fd, 0)) say("the phone is not forgotten"); close(fd); }
    if (n != 21 || strncmp(a, "dev_", 4) || strspn(a + 4, "0123456789ABCDEF_") != 17) return;
    say("calling %s", a);
    snprintf(path, sizeof path, "%s/%s", adapter, a);
#ifdef BLUEZ5
    struct wr w = { .n = 0 };
    w_s(&w, UUID_SOURCE);
    bus_send(1, "org.bluez", path, DEVICE, "ConnectProfile", 0, 0, "s", &w);
#else
    bus_send(1, "org.bluez", path, "org.bluez.AudioSource", "Connect", 0, 0, 0, 0);     /* the answer may take long */
#endif
}

#ifndef OPTIONS
#define OPTIONS "a:b:v"
#endif
static void on_signal(int s) { (void)s; ending++; }

int main(int argc, char **argv)
{
    const char *where = "/var/run/dbus/system_bus_socket";
    struct rlimit mem = { 96u << 20, 96u << 20 };
    struct sigaction sa = { .sa_handler = on_signal };
    double retry = 0;
    int c;
    while ((c = getopt(argc, argv, OPTIONS)) != -1) {
        if (c == 'a') name_ = optarg;
        else if (c == 'b') where = optarg;
        else if (c == 'v') verbose = 1;
#ifdef BLUEZ5
        else if (c == 't') trust = 1;
#endif
        else return 2;
    }
    if (!name_ || strlen(name_) > 200 || optind != argc - 1) {
        fprintf(stderr, "bt-speaker -a <name> [-b <bus socket>] [-v] -- <fifo>\n");
        return 2;
    }
    fifo = argv[optind];
    snprintf(memo, sizeof memo, "%s.phone", fifo);
#ifdef BLUEZ5
    class_open();
    if (trust && !bus_open(where)) { fprintf(stderr, "no system bus\n"); return 1; }      /* root, as the bus sees it, from here on */
    mem.rlim_max = RLIM_INFINITY;       /* parec needs more */
#endif
    if (geteuid() == 0 && (setgroups(0, 0) || setgid(65534) || setuid(65534) || setuid(0) == 0)) {
        fprintf(stderr, "could not give up root\n");
        return 1;
    }
    prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0);
#ifndef __SANITIZE_ADDRESS__
    setrlimit(RLIMIT_AS, &mem);
#endif
    (void)mem;
    sigaction(SIGTERM, &sa, 0);
    sigaction(SIGINT, &sa, 0);
    sigaction(SIGHUP, &sa, 0);
    signal(SIGPIPE, SIG_IGN);
    av_log_set_level(AV_LOG_QUIET);
    dec = avcodec_alloc_context3(avcodec_find_decoder(AV_CODEC_ID_SBC));
    frame = av_frame_alloc();
    pkt = av_packet_alloc();
    if (!dec || !frame || !pkt || avcodec_open2(dec, dec->codec, 0)) { fprintf(stderr, "no decoder\n"); return 1; }

#ifdef BLUEZ5
    if (!trust)
#endif
    if (!bus_open(where)) { fprintf(stderr, "no system bus\n"); return 1; }
    listen_for("type='signal',sender='org.bluez'");
    listen_for("type='signal',sender='org.freedesktop.DBus',member='NameOwnerChanged',arg0='org.bluez'");
    while (!ending && !find_adapter()) sleep(2);
    if (!ending && !offer()) { fprintf(stderr, "the Bluetooth service takes no speaker\n"); return 1; }
    if (!ending) { say("%s: offered on %s", name_, adapter); call_back(); }

    while (!ending && !gone) {
        struct pollfd p[2] = { { bus, POLLIN, 0 }, { sound, POLLIN, 0 } };
        if (playing && (*transport
#ifdef BLUEZ5
            || *pulse
#endif
            ) && sound < 0 && now() > retry) { retry = now() + 1; sound_begin(); continue; }
        if (!playing && sound >= 0) { sound_end(); continue; }
        if (poll(p, sound < 0 ? 1 : 2, 1000) <= 0) { if (sound >= 0 && now() - loud > QUIET_S) pipe_leave(); continue; }
        if (p[0].revents) { struct msg m = bus_recv(); heard(&m); free(m.raw); }
        if (sound >= 0 && p[1].revents) {
            ssize_t n = read(sound, packet, sizeof packet);
#ifdef BLUEZ5
            if (n > 0 && recorder > 0) recorded(packet, (unsigned)n);
            else
#endif
            if (n > 0) sound_packet((unsigned)n);
            else if (n == 0 || (errno != EAGAIN && errno != EINTR)) { retry = now() + 1; sound_end(); }
        }
    }
    sound_end();
    if (!gone && *adapter) {            /* a game starts: out of the phones' lists, and the phone is let go */
#ifdef BLUEZ5
        struct wr w = { .n = 0 };
        unsigned i;
        set("Discoverable", "b", 0, 0);
        for (i = 0; i < 4 && *phones[i]; i++) bluez(phones[i], DEVICE, "Disconnect", 0, 0);
        w_s(&w, ENDPOINT);
        bluez(adapter, MEDIA, "UnregisterEndpoint", "o", &w);
        agent("UnregisterAgent", 0);
#else
        char was[sizeof phone];
        struct wr w = { .n = 0 };
        snprintf(was, sizeof was, "%s", phone);
        set("Discoverable", "b", 0, 0);
        if (*was) bluez(was, "org.bluez.Device", "Disconnect", 0, 0);
        w_s(&w, ENDPOINT);
        w.n = 0;
        w_s(&w, ENDPOINT);
        bluez(adapter, MEDIA, "UnregisterEndpoint", "o", &w);
        w.n = 0;
        w_s(&w, AGENT);
        bluez(adapter, "org.bluez.Adapter", "UnregisterAgent", "o", &w);
#endif
    }
    return gone;
}
