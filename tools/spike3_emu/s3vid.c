/* s3vid.c - the Spike 3 game's video decoder, decoded on the host
 * (PAD-1090, stage 5).
 *
 * LD_PRELOAD (aarch64) into the card's own game, beside s3kms.so. See s3vid.h
 * for the why. The game (Stern's Radium, FFmpeg 5.1.6-rpi: libavcodec
 * 59.37.100 - this builds against those exact headers) decodes each clip with
 *     avcodec_open2 -> { avcodec_send_packet ; avcodec_receive_frame }*
 *                   -> avcodec_flush_buffers (a seek) -> avcodec_free_context
 * expecting DRM-PRIME frames from the Pi 4's V4L2 HEVC block, which it wraps
 * as EGL images (EGL_LINUX_DMA_BUF_EXT) and samples. For HEVC and H.264
 * contexts those five calls are answered here:
 *
 *   open2         the real open (the context stays valid for the game) and a
 *                 channel in the packet feed: codec, size, extradata
 *   send_packet   the compressed packet into the channel's ring (EAGAIN when
 *                 the ring is full - the API's own back-pressure)
 *   receive_frame the next frame the host has put in the padvid ring, as an
 *                 AV_PIX_FMT_DRM_PRIME frame: one object, three I420 planes,
 *                 and an fd that stands for (channel, slot) - s3egl.c maps it
 *                 back (pad_s3_vid_fd) and s3gl.c turns the bind into a
 *                 PADGL_TEXDIRECT of that slot, uploaded on the host GPU
 *   flush_buffers the host restarts that decoder; frames not taken are dropped
 *   free_context  the channel is closed
 *
 * A frame's slot is only reused once the game has released the frame (its
 * AVBufferRef's free callback advances padvid read_idx, in order).
 *
 * Frame times: packets arrive in decode order and frames leave in display
 * order, so each frame takes the smallest pts not yet handed out.
 *
 * Without the host decoder (no /run/s3vid) every call goes to the real
 * libavcodec, as before. [s3vid] lines go to stderr.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/eventfd.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#include <dirent.h>

#include "libavcodec/avcodec.h"
#include "libavformat/avformat.h"
#include "libavutil/hwcontext_drm.h"
#include "padvid.h"
#include "s3vid.h"

#define DRM_FORMAT_YUV420 0x32315559u   /* 'YU12' */
/* PAD-1230: THE PENDING TIMES MUST HOLD EVERY PACKET IN FLIGHT. A frame
 * takes the smallest time of the packets sent and not yet out as frames;
 * the table was 128 while the packet ring alone holds S3VID_PKTS (256) and
 * the host's ffmpeg pipe more. Fallout reads its backbox clip far ahead, so
 * the times of ~185 packets fell off the end, the next frames came out
 * labelled ~7.7 s in the future and the game held its picture until its
 * clock got there: "the background holds ~7 s once a minute". Now ample,
 * and a full table says so once. */
#define MAXPTS 4096

static struct s3vid_feed *feed;
static struct padvid_shm *vshm;
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static int tried;

static struct stream {
    AVCodecContext *ctx;
    unsigned handed;                    /* frames given to the game */
    unsigned released[64];              /* by frame number % 64: freed */
    unsigned eof_sent;
    int64_t pts[MAXPTS];                /* pending pts, unsorted */
    int npts;
    int64_t last_pts, step;             /* for a frame with no packet time */
    unsigned long frames, packets;
    unsigned session;                   /* the host run this stream was opened on */
    unsigned epoch;                     /* bumped at each (re)open: releases of */
                                        /* older frames are not this ring's */
    unsigned jam_said;                  /* PAD-1213: read_idx+1 last reported jammed */
    int npts_peak;                      /* PAD-1230: most packet times pending at once */
    unsigned long pts_lost;             /* and times dropped on a full table */
    long drain_since;                   /* PAD-1234: ms (monotonic) a drain began waiting, 0 = not */
    unsigned eof_flush;                 /* the drain is a teardown (send_packet(NULL)) */
    unsigned eof_said;                  /* an early EOF reported */
    unsigned long busy_frame;           /* PAD-1882: sends answered EAGAIN, a frame ready */
    unsigned long busy_held;            /* and EAGAIN, the game holding every slot */
    unsigned long_wait_said;            /* a send's long wait for room reported */
    unsigned held, held_peak;           /* PAD-1884: frames handed and not yet freed */
    unsigned queued_peak;               /* most packets waiting in the ring at once */
    struct spill *sp_head, *sp_tail;    /* PAD-1885: packets the ring had no room for */
    unsigned sp_n, sp_peak;             /* how many, and most at once */
    unsigned long sp_bytes;
} st[S3VID_CHANNELS];

/* PAD-1885: THE SPILL. AC/DC's song select sends 400-1100 packets of a
 * song's clip before it takes its first frame - it sends until it is told
 * EAGAIN - and the shared ring holds 1024 (8 MB). Every EAGAIN is one
 * "Unexpected busy error when SENDING PACKET" in its log, 1-2.6 a clip
 * scrolled past. The ring cannot grow (a save state loads only into files
 * of the size it was saved with) and a send that waits for room is the
 * PAD-1882 freeze. So a packet the ring has no room for is copied into the
 * game's own memory and taken at once; spilled packets go into the ring in
 * order as the host frees room (each send and each receive moves them).
 * Only a full spill falls back to the old wait-or-EAGAIN. */
#define SPILL_PKTS  4096
#define SPILL_BYTES (64ul << 20)
struct spill {
    struct spill *next;
    unsigned size, flags;
    int64_t t;
    unsigned char data[];
};
/* ring and spill writes: send_packet and receive_frame may be on two threads */
static pthread_mutex_t spill_mu = PTHREAD_MUTEX_INITIALIZER;
static void spill_free(int c);
static void spill_drop(int c);

/* PAD-1882: a decoded frame is ready for the game (a real decoder's EAGAIN) */
static int frame_waiting(int c)
{
    return feed->ch[c].flush_ack == feed->ch[c].flush_gen &&
           vshm->ch[c].write_idx != st[c].handed;
}

/* PAD-1884: a stream's packet descriptors - the wide ring's 1024 when the
 * host answered 2, else the 256 in its channel */
static unsigned npkts(int c)
{
    return feed->ch[c].slotmap_host == 2 ? S3VID_PKTS_WIDE : S3VID_PKTS;
}

static struct s3vid_pkt *pkt_desc(int c, unsigned k)
{
    if (feed->ch[c].slotmap_host == 2)
        return &feed->pkt_wide[c][k % S3VID_PKTS_WIDE];
    return &feed->ch[c].pkt[k % S3VID_PKTS];
}

/* PAD-1882: the game holds a decoded frame in every slot, so the host has
 * nowhere to decode the next one into until the game frees one */
static int holds_every_slot(int c)
{
    /* PAD-1884: COUNTED, NOT WALKED. This walked read_idx..handed through
     * released[] (64 entries, by frame number % 64). A game that keeps ONE
     * frame - Fallout's main screen - pins read_idx while handed runs on,
     * and past 64 frames every entry the walk met had been overwritten by a
     * later frame's, so freed frames counted as held: a send waiting for
     * the host's decoder was told "the game holds all 16" after 20 ms, and
     * the walk grew by a step a frame. held is exact. The in-order ring (an
     * older host) is full once SLOTS frames past the oldest held one are
     * out, whatever was freed after it. */
    if (!feed->ch[c].slotmap_host)
        return st[c].handed - vshm->ch[c].read_idx >= PADVID_SLOTS;
    return st[c].held >= PADVID_SLOTS;
}

/* PAD-1234: how long a drained stream with frames still owed waits for the
 * next one before it is called ended - well past the host's first frame
 * (40-60 ms) and the game's own ~275 ms Play() wait */
#define EOF_WAIT_MS 400
extern long long pad_real_us(void) __attribute__((weak));   /* s3speed.so: the wall clock (PAD-2151) */

static int slot_fd[S3VID_CHANNELS][PADVID_SLOTS];

/* ---- WHICH CLIP (PAD-1183): the virtual playfield's CLIPS list ----------
 * A channel's decoder knows nothing of its file. The game demuxes each clip
 * with libavformat through its own I/O (avio_alloc_context), so the url is
 * not the answer either; but the clip IS a file the game holds open while it
 * plays - "/games/<title>/assets/lcd/.../scene.assets/2.asset/247.asset", a
 * QuickTime .asset, the shape Spike 2's padvid.log names too. So at the
 * decoder's open: the open .asset no other channel is playing, read off
 * /proc/self/fd (qemu-user hands it to the host kernel; the paths are the
 * game's own root), and the frame count and rate its demuxer found, kept
 * per thread by avformat_find_stream_info below. */
static __thread unsigned probe_frames, probe_num, probe_den;
static unsigned long probes;
static int (*real_fsi)(AVFormatContext *, AVDictionary **);

int avformat_find_stream_info(AVFormatContext *ic, AVDictionary **opts)
{
    int r;
    unsigned i;
    if (!real_fsi) real_fsi = dlsym(RTLD_NEXT, "avformat_find_stream_info");
    if (!real_fsi) return AVERROR(ENOSYS);
    r = real_fsi(ic, opts);
    if (r >= 0 && ic)
        for (i = 0; i < ic->nb_streams; i++) {
            AVStream *v = ic->streams[i];
            if (v && v->codecpar && v->codecpar->codec_type == AVMEDIA_TYPE_VIDEO) {
                AVRational q = v->avg_frame_rate.num ? v->avg_frame_rate : v->r_frame_rate;
                probe_frames = v->nb_frames > 0 ? (unsigned)v->nb_frames : 0;
                probe_num = q.num > 0 ? (unsigned)q.num : 0;
                probe_den = q.den > 0 ? (unsigned)q.den : 0;
                probes++;
                break;
            }
        }
    return r;
}

static int clip_file(const char *p)
{
    size_t n = strlen(p);
    return (n > 6 && !strcmp(p + n - 6, ".asset")) || strstr(p, "scene.assets/") != 0
        || (n > 4 && (!strcmp(p + n - 4, ".mov") || !strcmp(p + n - 4, ".mp4")
                      || !strcmp(p + n - 4, ".mkv")));
}

/* Channel c's clip into the feed, with mu held: the open clip file with the
 * highest fd that no other open channel names (ties are rare: two clips
 * opened in the same instant), and this thread's probe. */
static void clip_note(int c)
{
    char best[S3VID_PATH] = "", path[64], got[S3VID_PATH];
    int bestfd = -1, k;
    DIR *d = opendir("/proc/self/fd");
    struct dirent *e;
    while (d && (e = readdir(d))) {
        int fd = atoi(e->d_name);
        ssize_t n;
        if (e->d_name[0] < '0' || e->d_name[0] > '9' || fd <= bestfd) continue;
        snprintf(path, sizeof path, "/proc/self/fd/%d", fd);
        n = readlink(path, got, sizeof got - 1);
        if (n <= 0) continue;
        got[n] = 0;
        if (!clip_file(got)) continue;
        for (k = 0; k < S3VID_CHANNELS; k++)
            if (k != c && st[k].ctx && !strcmp(feed->clip[k], got)) break;
        if (k < S3VID_CHANNELS) continue;
        bestfd = fd;
        memcpy(best, got, (size_t)n + 1);
    }
    if (d) closedir(d);
    memcpy(feed->clip[c], best, sizeof best);
    feed->ch[c].clip_frames = probe_frames;
    feed->ch[c].clip_rate_num = probe_num;
    feed->ch[c].clip_rate_den = probe_den;
    if (best[0]) {
        char m[S3VID_PATH + 96];
        int n = snprintf(m, sizeof m, "[s3vid] ch%d: clip %s (%u frames, %u/%u fps, %lu probes)\n",
                         c, best, probe_frames, probe_num, probe_den, probes);
        if (n > 0) (void)!write(2, m, (size_t)(n < (int)sizeof m ? n : (int)sizeof m - 1));
    }
    probe_frames = probe_num = probe_den = 0;
}

static int (*real_open2)(AVCodecContext *, const AVCodec *, AVDictionary **);
static int (*real_send)(AVCodecContext *, const AVPacket *);
static int (*real_recv)(AVCodecContext *, AVFrame *);
static void (*real_flush)(AVCodecContext *);
static void (*real_free)(AVCodecContext **);
static void (*p_frame_unref)(AVFrame *);
static AVBufferRef *(*p_buffer_create)(uint8_t *, size_t, void (*)(void *, uint8_t *), void *, int);

static void sayf(const char *fmt, long a, long b, long c)
{
    char m[200];
    int n = snprintf(m, sizeof m, fmt, a, b, c);
    if (n > 0) (void)!write(2, m, (size_t)(n < (int)sizeof m ? n : (int)sizeof m - 1));
}

/* PAD_S3_VID_TRACE=1 (PAD-1230): one stderr line per frame handed to the
 * game (R), released by it (F) and bound for drawing (B), with wall-clock
 * ms, so a held picture can be told apart: frames not handed, handed and
 * not drawn, or drawn and the same. */
static int trace = -1;
static void tracef(const char *k, long a, long b, long c, long d)
{
    struct timespec t;
    char m[120];
    int n;
    if (trace < 0) { const char *e = getenv("PAD_S3_VID_TRACE"); trace = e && *e && *e != '0' ? (*e == '2' ? 2 : 1) : 0; }
    if (!trace) return;
    clock_gettime(CLOCK_REALTIME, &t);
    n = snprintf(m, sizeof m, "[vt] %s %ld.%03ld %ld %ld %ld %ld\n", k, (long)t.tv_sec,
                 t.tv_nsec / 1000000, a, b, c, d);
    if (n > 0) (void)!write(2, m, (size_t)(n < (int)sizeof m ? n : (int)sizeof m - 1));
}

/* PAD_S3_VID_TRACE=2 (PAD-1234): who released a frame - the words on the
 * stack that are return addresses into the game's own code (each follows a
 * BL/BLR there), as offsets into /games/<title>/game, up to six. Names which
 * of the game's routines threw a frame away. */
#include <link.h>
static uintptr_t game_bias, game_lo, game_hi;
static int game_text(struct dl_phdr_info *i, size_t sz, void *u)
{
    int k;
    (void)sz; (void)u;
    for (k = 0; k < i->dlpi_phnum; k++)
        if (i->dlpi_phdr[k].p_type == PT_LOAD && (i->dlpi_phdr[k].p_flags & PF_X)) {
            uintptr_t a = i->dlpi_addr + i->dlpi_phdr[k].p_vaddr;
            if (!game_lo || a < game_lo) game_lo = a;
            if (a + i->dlpi_phdr[k].p_memsz > game_hi) game_hi = a + i->dlpi_phdr[k].p_memsz;
        }
    game_bias = i->dlpi_addr;
    return 1;                                   /* the first object is the program */
}
static void trace_callers(const char *k)
{
    uintptr_t *sp = (uintptr_t *)__builtin_frame_address(0);
    char m[200];
    int n, got = 0, i;
    if (trace != 2) return;
    if (!game_hi) dl_iterate_phdr(game_text, 0);
    n = snprintf(m, sizeof m, "[vt] %s<", k);
    for (i = 0; i < 1024 && got < 6; i++) {
        uintptr_t a = sp[i];
        if (a >= game_lo + 4 && a < game_hi && !(a & 3)) {
            uint32_t ins = *(uint32_t *)(a - 4);
            if ((ins & 0xFC000000u) == 0x94000000u || (ins & 0xFFFFFC1Fu) == 0xD63F0000u) {
                n += snprintf(m + n, sizeof m - (size_t)n, " %lx", (unsigned long)(a - game_bias));
                got++;
            }
        }
    }
    n += snprintf(m + n, sizeof m - (size_t)n, "\n");
    (void)!write(2, m, (size_t)n);
}

static void *map(const char *path, unsigned long bytes)
{
    int fd = open(path, O_RDWR);
    void *p;
    if (fd < 0) return 0;
    p = mmap(0, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    return p == MAP_FAILED ? 0 : p;
}

static int setup(void)
{
    int c, s;
    if (tried) return feed != 0;
    tried = 1;
    real_open2 = dlsym(RTLD_NEXT, "avcodec_open2");
    real_send = dlsym(RTLD_NEXT, "avcodec_send_packet");
    real_recv = dlsym(RTLD_NEXT, "avcodec_receive_frame");
    real_flush = dlsym(RTLD_NEXT, "avcodec_flush_buffers");
    real_free = dlsym(RTLD_NEXT, "avcodec_free_context");
    p_frame_unref = dlsym(RTLD_DEFAULT, "av_frame_unref");
    p_buffer_create = dlsym(RTLD_DEFAULT, "av_buffer_create");
    feed = map("/run/s3vid", S3VID_BYTES);
    vshm = map("/run/padvid", PADVID_BYTES);
    if (!feed || !vshm || feed->magic != S3VID_MAGIC || vshm->magic != PADVID_MAGIC ||
        !p_frame_unref || !p_buffer_create) {
        sayf("[s3vid] no host decoder (feed %ld, frames %ld): the game decodes itself\n",
             (long)(feed != 0), (long)(vshm != 0), 0);
        feed = 0;
        return 0;
    }
    for (c = 0; c < S3VID_CHANNELS; c++)
        for (s = 0; s < PADVID_SLOTS; s++)
            slot_fd[c][s] = eventfd(0, EFD_CLOEXEC);
    sayf("[s3vid] host decoder attached: %ld channels x %ld slots\n",
         S3VID_CHANNELS, PADVID_SLOTS, 0);
    return 1;
}

static int chan_of(const AVCodecContext *ctx)
{
    int c;
    if (!ctx || !feed) return -1;
    for (c = 0; c < S3VID_CHANNELS; c++)
        if (st[c].ctx == ctx) return c;
    return -1;
}

static int wait_ack(volatile unsigned *ack, unsigned gen)
{
    int i;
    for (i = 0; i < 4000 && *ack != gen; i++) {     /* up to ~2 s */
        struct timespec ts = { 0, 500000 };
        nanosleep(&ts, 0);
    }
    return *ack == gen;
}

/* Hand channel c's stream (st[c].ctx) to the host decoder and wait for its
 * answer. Called with mu held. */
static int host_open(int c)
{
    AVCodecContext *ctx = st[c].ctx;
    struct s3vid_chan *ch = &feed->ch[c];
    unsigned n = ctx->extradata_size > 0 ? (unsigned)ctx->extradata_size : 0;
    if (n > S3VID_EXTRA) n = S3VID_EXTRA;
    ch->codec_id = (unsigned)ctx->codec_id;
    ch->width = (unsigned)ctx->width;
    ch->height = (unsigned)ctx->height;
    ch->extra_size = n;
    if (n) memcpy(ch->extra, ctx->extradata, n);
    ch->closed = 0;
    ch->slotmap_guest = 2;              /* PAD-1213: slots freed as released;
                                         * PAD-1884: into the wide packet ring */
    vshm->ch[c].read_idx = 0;
    st[c].session = feed->session;
    __sync_synchronize();
    ch->open_gen++;
    return wait_ack(&ch->open_ack, ch->open_gen);
}

/* A SAVE STATE BROUGHT BACK (PAD-1147). The game's memory - this file's
 * stream table included - is the save's, but the feed and the frame ring are
 * the new run's, all at zero, served by a host that has never seen these
 * streams: handed (here) against write_idx (there) read as a frame always
 * waiting, and a restored stream ran to five million frames a minute. The
 * feed's session says which run it is; a stream opened on another run is
 * opened again on this one, from frame 0. Its next packets are mid-stream,
 * so the host shows the clip from its next key frame on. */
static void resync(int c)
{
    if (feed->session == st[c].session) return;
    spill_drop(c);              /* PAD-1885: before the memset, outside mu (take() locks mu inside spill_mu) */
    pthread_mutex_lock(&mu);
    if (feed->session != st[c].session && st[c].ctx) {
        AVCodecContext *ctx = st[c].ctx;
        unsigned long frames = st[c].frames, packets = st[c].packets;
        unsigned ep = st[c].epoch;
        memset(&st[c], 0, sizeof st[c]);
        st[c].ctx = ctx;
        st[c].epoch = ep + 1;
        st[c].last_pts = AV_NOPTS_VALUE;
        st[c].frames = frames;
        st[c].packets = packets;
        clip_note(c);
        if (host_open(c))
            sayf("[s3vid] ch%ld: a new run (save state loaded): stream re-opened\n", c, 0, 0);
        else
            sayf("[s3vid] ch%ld: a new run, and its host decoder did not answer\n", c, 0, 0);
    }
    pthread_mutex_unlock(&mu);
}

/* ---- the five calls ---------------------------------------------------- */

int avcodec_open2(AVCodecContext *ctx, const AVCodec *codec, AVDictionary **opts)
{
    int r, c;
    if (!tried) setup();
    if (!real_open2) real_open2 = dlsym(RTLD_NEXT, "avcodec_open2");
    r = real_open2(ctx, codec, opts);
    if (!feed || !ctx ||
        (ctx->codec_id != AV_CODEC_ID_HEVC && ctx->codec_id != AV_CODEC_ID_H264))
        return r;
    /* The real open of the Pi's hardware decoders FAILS here - the game asks
     * for h264_v4l2m2m by name and there is no V4L2 device ("Could not find
     * a valid device") - and passing that on is "InitCodecContext failed" on
     * every H.264 clip. The real decoder is never used on these contexts:
     * the host decodes them, so the open succeeds regardless. */
    if (r < 0) {
        sayf("[s3vid] the real %s open failed (%ld): decoded on the host anyway\n",
             (long)(codec && codec->name ? codec->name : "decoder"), r, 0);
        r = 0;
    }
    pthread_mutex_lock(&mu);
    for (c = 0; c < S3VID_CHANNELS; c++)
        if (!st[c].ctx) break;
    if (c == S3VID_CHANNELS) {
        pthread_mutex_unlock(&mu);
        sayf("[s3vid] all %ld channels busy: this stream decodes in the guest\n", S3VID_CHANNELS, 0, 0);
        return r;
    }
    {
        unsigned ep = st[c].epoch;
        spill_free(c);                          /* PAD-1885: dropped at close; never leaked */
        memset(&st[c], 0, sizeof st[c]);
        st[c].epoch = ep + 1;
    }
    st[c].ctx = ctx;
    st[c].last_pts = AV_NOPTS_VALUE;
    clip_note(c);
    if (!host_open(c)) {
        st[c].ctx = 0;
        pthread_mutex_unlock(&mu);
        sayf("[s3vid] ch%ld: the host decoder did not answer the open\n", c, 0, 0);
        return r;
    }
    pthread_mutex_unlock(&mu);
    sayf("[s3vid] ch%ld: %s %ldx", c, (long)(ctx->codec_id == AV_CODEC_ID_HEVC ? "hevc" : "h264"), ctx->width);
    sayf("%ld, extradata %ld bytes - decoded on the host\n", ctx->height, ctx->extradata_size, 0);
    return r;
}

/* PAD-1885: room in the shared ring for a packet of `need` bytes (0: the
 * drain's end marker) */
static int ring_room(int c, unsigned need)
{
    struct s3vid_chan *ch = &feed->ch[c];
    unsigned off0 = ch->data_w % S3VID_DATA;
    unsigned pad = off0 + need > S3VID_DATA ? S3VID_DATA - off0 : 0;
    return ch->pkt_w - ch->pkt_r < npkts(c) &&
           ch->data_w + pad + need - ch->data_r <= S3VID_DATA;
}

/* one packet into the ring; ring_room() said it fits. spill_mu held. */
static void ring_put(int c, const unsigned char *data, unsigned size, unsigned flags, int64_t t)
{
    struct s3vid_chan *ch = &feed->ch[c];
    struct s3vid_pkt *d = pkt_desc(c, ch->pkt_w);
    unsigned off;
    if (flags & S3VID_PKT_EOF) {
        d->pos = ch->data_w; d->size = 0; d->flags = S3VID_PKT_EOF;
        d->pts_lo = d->pts_hi = 0;
    } else {
        off = ch->data_w % S3VID_DATA;
        if (off + size > S3VID_DATA) {                  /* no wrap inside a packet */
            ch->data_w += S3VID_DATA - off;
            off = 0;
        }
        memcpy((unsigned char *)feed + S3VID_HDR + (unsigned long)c * S3VID_DATA + off, data, size);
        d->pos = ch->data_w; d->size = size;
        d->flags = flags;
        d->pts_lo = (unsigned)t; d->pts_hi = (unsigned)((uint64_t)t >> 32);
        pthread_mutex_lock(&mu);
        if (st[c].npts < MAXPTS) st[c].pts[st[c].npts++] = t;
        else if (!st[c].pts_lost++)
            sayf("[s3vid] ch%ld: %ld packet times pending, the table is full: frames will be mistimed\n",
                 c, (long)MAXPTS, 0);
        if (st[c].npts > st[c].npts_peak) st[c].npts_peak = st[c].npts;
        pthread_mutex_unlock(&mu);
        ch->data_w += size;
    }
    __sync_synchronize();
    ch->pkt_w++;
    if (ch->pkt_w - ch->pkt_r > st[c].queued_peak) st[c].queued_peak = ch->pkt_w - ch->pkt_r;
}

/* spilled packets into the ring, oldest first, while they fit. spill_mu held. */
static void spill_flush(int c)
{
    struct spill *p;
    while ((p = st[c].sp_head) && ring_room(c, p->size)) {
        ring_put(c, p->data, p->size, p->flags, p->t);
        st[c].sp_head = p->next;
        if (!st[c].sp_head) st[c].sp_tail = 0;
        st[c].sp_n--;
        st[c].sp_bytes -= p->size;
        free(p);
    }
}

static void spill_free(int c)
{
    struct spill *p;
    while ((p = st[c].sp_head)) {
        st[c].sp_head = p->next;
        free(p);
    }
    st[c].sp_tail = 0;
    st[c].sp_n = 0;
    st[c].sp_bytes = 0;
}

/* a seek, a close or a new run: spilled packets are not wanted. Never with
 * mu held: take() locks mu inside spill_mu. */
static void spill_drop(int c)
{
    pthread_mutex_lock(&spill_mu);
    spill_free(c);
    pthread_mutex_unlock(&spill_mu);
}

/* the packet into the ring if nothing is spilled and it fits, else onto the
 * spill if that has room: 1 taken, 0 not. spill_mu held. */
static int take(int c, const unsigned char *data, unsigned size, unsigned flags, int64_t t)
{
    struct spill *p;
    spill_flush(c);
    if (!st[c].sp_head && ring_room(c, size)) {
        ring_put(c, data, size, flags, t);
        return 1;
    }
    if (st[c].sp_n >= SPILL_PKTS || st[c].sp_bytes + size > SPILL_BYTES) return 0;
    p = malloc(sizeof *p + size);
    if (!p) return 0;
    p->next = 0; p->size = size; p->flags = flags; p->t = t;
    if (size) memcpy(p->data, data, size);
    if (st[c].sp_tail) st[c].sp_tail->next = p;
    else st[c].sp_head = p;
    st[c].sp_tail = p;
    st[c].sp_n++;
    st[c].sp_bytes += size;
    if (st[c].sp_n > st[c].sp_peak) st[c].sp_peak = st[c].sp_n;
    return 1;
}

int avcodec_send_packet(AVCodecContext *ctx, const AVPacket *pkt)
{
    int c = chan_of(ctx);
    if (c < 0) {
        if (!real_send) real_send = dlsym(RTLD_NEXT, "avcodec_send_packet");
        return real_send(ctx, pkt);
    }
    resync(c);
    /* A real decoder answers EAGAIN only while a decoded frame waits to be
     * read, and the game calls anything else "Unexpected busy error when
     * SENDING PACKET". So a full ring is waited out (the host drains it as
     * fast as ffmpeg takes it), and EAGAIN is the last resort.
     *
     * PAD-1882: BUT A FRAME WAITING IS THE REAL DECODER'S EAGAIN. AC/DC's
     * song select reads ~10 s of each song's clip ahead, 320-380 packets
     * sent before it takes a frame: more than the ring, the host's queue and
     * ffmpeg hold together, so the ring stayed full and every send waited
     * out the full 2 s - on the game's dispatch thread, while its decoded
     * frames sat unread. Scrolling songs froze the game at 0.5-20 fps for
     * ~10 s. Now a full ring with a frame ready answers EAGAIN at once (the
     * game reads its frames, which frees the decoder, and sends again), and
     * the wait is only for a ring with nothing to read.
     *
     * Nor is a game holding EVERY slot waited for: the host has nowhere to
     * decode into, and in AC/DC's song select the game freed none of its 16
     * frames in the whole 2 s, which then ended in EAGAIN all the same. It
     * gets EAGAIN after 20 ms instead. The game logs that busy error and
     * sends the same packet again later (proven on rig 5: 52 of 52 resent),
     * so nothing is lost.
     *
     * PAD-1884: THE GAME LOGS BOTH KINDS. Every EAGAIN here, a frame waiting
     * or not, is one "Unexpected busy error when SENDING PACKET" in its log
     * (pad_game.out). Fallout's attract opens with a 349-packet clip it sends
     * at once: 256 descriptors refused it 2112-5777 times in a 4-minute run,
     * the wide ring's 1024 (s3vid.h pkt_wide) about ten for the whole
     * attract. AC/DC's song scroll did not change with any size tried (1024
     * descriptors, 32 MB, 32 slots: 0.9-2.6 refusals a clip opened either
     * way): it sends a clip's packets as fast as they are taken and holds as
     * many frames as it is given. Each stream says its counts as it closes.
     *
     * PAD-1885: so a packet the ring has no room for goes on the spill (see
     * struct spill) and is taken at once: no EAGAIN and no wait. The wait
     * and both EAGAINs below are for a spill that is full too. */
    {
        int drain = !pkt || !pkt->data || pkt->size <= 0;
        unsigned need = drain ? 0 : (unsigned)pkt->size;
        int i, taken = 0;
        /* PAD-1234: WHO DRAINS. Stern's player drains in two places: its
         * decode loop at the end of the input, with its own (empty) packet,
         * and SpiVideoStreamDecoderBase::FlushDecoder, a teardown that sends
         * NULL and then reads up to 99 frames, freeing each, 0.5 ms apart.
         * The first must get every frame before EOF; the second must get
         * its EOF at once, or a stop or seek waits out the whole clip. */
        if (drain) {
            if (!pkt) st[c].eof_flush = 1;
            if (st[c].eof_sent) return AVERROR_EOF;
        } else if (need > S3VID_DATA / 2) {
            return AVERROR(ENOMEM);
        }
        for (i = 0; i < 2000; i++) {
            pthread_mutex_lock(&spill_mu);
            taken = take(c, drain ? 0 : pkt->data, need, drain ? S3VID_PKT_EOF :
                         (pkt->flags & AV_PKT_FLAG_KEY) ? S3VID_PKT_KEY : 0,
                         drain ? 0 : pkt->pts != AV_NOPTS_VALUE ? pkt->pts : pkt->dts);
            pthread_mutex_unlock(&spill_mu);
            if (taken) break;
            /* PAD-1885: only a full spill (4096 packets or 64 MB behind) gets here */
            if (frame_waiting(c)) {
                st[c].busy_frame++;
                return AVERROR(EAGAIN);
            }
            if (i >= 20 && holds_every_slot(c)) {
                if (!st[c].busy_held++)
                    sayf("[s3vid] ch%ld: the game holds all %ld decoded frames: "
                         "told it to send the packet again later\n", c, (long)PADVID_SLOTS, 0);
                return AVERROR(EAGAIN);
            }
            {
                struct timespec ts = { 0, 1000000 };
                nanosleep(&ts, 0);
            }
        }
        if (i >= 250 && !st[c].long_wait_said++)
            sayf("[s3vid] ch%ld: a packet waited %ld ms for room with no frame to read "
                 "(the host decoder is behind)\n", c, (long)i, 0);
        if (!taken) return AVERROR(EAGAIN);
        if (drain) st[c].eof_sent = 1;
        else st[c].packets++;
    }
    return 0;
}

struct held { int c; unsigned n, epoch, slot; };
typedef char s3vid_slotmap_fits[(int)(S3VID_SLOTMAP - PADVID_SLOTS) + 1];

static void release(void *opaque, uint8_t *data)
{
    struct held *h = opaque;
    struct stream *s = &st[h->c];
    pthread_mutex_lock(&mu);
    if (h->epoch != s->epoch) {         /* a frame from before a re-open */
        pthread_mutex_unlock(&mu);
        free(data);
        free(h);
        return;
    }
    s->released[h->n % 64] = h->n + 1;
    if (s->held) s->held--;
    tracef("F", h->c, h->n, h->slot, 0);
    trace_callers("F");
    if (feed->ch[h->c].slotmap_host) {  /* PAD-1213: this frame's slot is free */
        __sync_synchronize();
        feed->ch[h->c].slot_busy[h->slot] = 0;
    }
    /* read_idx follows the frames released IN ORDER: a slot is reused only
     * once every frame before it is gone too */
    while (vshm->ch[h->c].read_idx < s->handed &&
           s->released[vshm->ch[h->c].read_idx % 64] == vshm->ch[h->c].read_idx + 1)
        vshm->ch[h->c].read_idx++;
    /* PAD-1213: A JAMMED RING SAYS SO. Every slot handed out and the oldest
     * one still held: the host has nowhere to put the next frame, so the
     * decoder stops and the game's packets back up ("Unexpected busy error
     * when SENDING PACKET"). Whether the later frames are already released
     * tells a game holding ONE frame from one queueing them all. */
    if (!feed->ch[h->c].slotmap_host &&
        s->handed - vshm->ch[h->c].read_idx >= PADVID_SLOTS &&
        s->jam_said != vshm->ch[h->c].read_idx + 1) {
        unsigned r = vshm->ch[h->c].read_idx, k;
        long ahead = 0;
        for (k = r + 1; k < s->handed; k++)
            if (s->released[k % 64] == k + 1) ahead++;
        s->jam_said = r + 1;
        sayf("[s3vid] ch%ld: ring full - frame %ld still held, ", h->c, (long)r, 0);
        sayf("%ld of the %ld after it released\n", ahead, (long)(s->handed - r - 1), 0);
    }
    pthread_mutex_unlock(&mu);
    free(data);
    free(h);
}

int avcodec_receive_frame(AVCodecContext *ctx, AVFrame *frame)
{
    int c = chan_of(ctx), i, best;
    volatile struct padvid_chan *v;
    unsigned w, h, slot, n;
    AVDRMFrameDescriptor *desc;
    struct held *hd;
    int64_t pts;
    if (c < 0) {
        if (!real_recv) real_recv = dlsym(RTLD_NEXT, "avcodec_receive_frame");
        return real_recv(ctx, frame);
    }
    resync(c);
    v = &vshm->ch[c];
    /* PAD-1885: spilled packets into the room the host has made (a send on
     * another thread doing it already is as good) */
    if (st[c].sp_head && !pthread_mutex_trylock(&spill_mu)) {
        spill_flush(c);
        pthread_mutex_unlock(&spill_mu);
    }
    if (feed->ch[c].flush_ack != feed->ch[c].flush_gen) return AVERROR(EAGAIN);
    if (v->write_idx == st[c].handed && st[c].eof_sent) {
        /* DRAINING (send_packet(NULL)): the game reads until AVERROR_EOF
         * against a short timeout of its own ("SpiVideoStreamDecoderBase::
         * FlushDecoder while loop timeout" when the end waited for the host
         * ffmpeg to exit), so the end must not wait for that exit.
         *
         * PAD-1234: BUT EOF ONLY WHEN THE FRAMES ARE ALL OUT. A short clip
         * (Transformers' battle and mode clips, 55-100 frames) is sent whole,
         * drain included, a few ms after its open - before the host has
         * decoded anything (its first frame comes 40-60 ms after the open).
         * EOF after a fixed 25 ms told the game's decode thread the clip was
         * over before it began: it tore the stream down and freed every
         * frame as it came, its Play() waited 250 polls for a first frame
         * and gave up ("Play while loop timeout"), and the game opened the
         * next clip, four a second, the screen black and the game at 6 fps.
         * Every packet sent leaves a time in the pending table until its
         * frame comes out, so frames are owed while it is not empty: answer
         * EAGAIN (the game's decode loop sleeps and asks again), and EOF once
         * it is empty, the host's decoder has ended, or nothing has come for
         * EOF_WAIT_MS (a packet that never makes a frame). */
        struct timespec now;
        long ms;
        int owed;
        if (st[c].eof_flush) {                  /* a teardown: the end is the end */
            for (i = 0; i < 25 && v->write_idx == st[c].handed && !v->eos; i++) {
                struct timespec ts = { 0, 1000000 };
                nanosleep(&ts, 0);
            }
            if (v->write_idx == st[c].handed) return AVERROR_EOF;
            goto frame;
        }
        for (i = 0; i < 5 && v->write_idx == st[c].handed && !v->eos; i++) {
            struct timespec ts = { 0, 1000000 };
            nanosleep(&ts, 0);
        }
        if (v->write_idx == st[c].handed) {
            pthread_mutex_lock(&mu);
            owed = st[c].npts + (int)st[c].sp_n;   /* PAD-1885: spilled are owed too */
            pthread_mutex_unlock(&mu);
            /* PAD-2151: a wait on the HOST's decoder, so on the wall clock even when s3speed.so runs the
             * game's faster (pad_real_us; without s3speed.so the plain clock, as before) */
            if (pad_real_us) {
                ms = (long)(pad_real_us() / 1000);
            } else {
                clock_gettime(CLOCK_MONOTONIC, &now);
                ms = now.tv_sec * 1000L + now.tv_nsec / 1000000;
            }
            if (!st[c].drain_since) st[c].drain_since = ms;
            if (!owed || v->eos || ms - st[c].drain_since >= EOF_WAIT_MS) {
                if (owed && !st[c].eof_said++)
                    sayf("[s3vid] ch%ld: drained with %ld frames never decoded (%ld ms)\n",
                         c, (long)owed, ms - st[c].drain_since);
                return AVERROR_EOF;
            }
            return AVERROR(EAGAIN);
        }
    }
    if (v->write_idx == st[c].handed) return AVERROR(EAGAIN);
frame:
    st[c].drain_since = 0;                      /* a frame: the wait starts over */
    __sync_synchronize();
    n = st[c].handed;
    slot = feed->ch[c].slotmap_host ? feed->ch[c].slot_of[n % S3VID_SLOTMAP] % PADVID_SLOTS
                                    : n % PADVID_SLOTS;
    w = v->width; h = v->height;
    desc = calloc(1, sizeof *desc);
    hd = malloc(sizeof *hd);
    if (!desc || !hd) { free(desc); free(hd); return AVERROR(ENOMEM); }
    hd->c = c; hd->n = n; hd->epoch = st[c].epoch; hd->slot = slot;
    desc->nb_objects = 1;
    desc->objects[0].fd = slot_fd[c][slot];
    desc->objects[0].size = v->frame_bytes;
    desc->objects[0].format_modifier = 0;           /* DRM_FORMAT_MOD_LINEAR */
    desc->nb_layers = 1;
    desc->layers[0].format = DRM_FORMAT_YUV420;
    desc->layers[0].nb_planes = 3;
    desc->layers[0].planes[0].offset = 0;
    desc->layers[0].planes[0].pitch = w;
    desc->layers[0].planes[1].offset = (ptrdiff_t)w * h;
    desc->layers[0].planes[1].pitch = w / 2;
    desc->layers[0].planes[2].offset = (ptrdiff_t)w * h + (ptrdiff_t)(w / 2) * (h / 2);
    desc->layers[0].planes[2].pitch = w / 2;
    p_frame_unref(frame);
    frame->buf[0] = p_buffer_create((uint8_t *)desc, sizeof *desc, release, hd, 0);
    if (!frame->buf[0]) { free(desc); free(hd); return AVERROR(ENOMEM); }
    frame->data[0] = (uint8_t *)desc;
    frame->format = AV_PIX_FMT_DRM_PRIME;
    frame->width = (int)w;
    frame->height = (int)h;
    frame->key_frame = 1;
    pthread_mutex_lock(&mu);
    pts = AV_NOPTS_VALUE;
    best = -1;
    for (i = 0; i < st[c].npts; i++)
        if (best < 0 || st[c].pts[i] < st[c].pts[best]) best = i;
    if (best >= 0) { pts = st[c].pts[best]; st[c].pts[best] = st[c].pts[--st[c].npts]; }
    /* A frame with no pending packet time (one whose packet's pts went with
     * a flush): the game asserts pts != AV_NOPTS_VALUE (DecodeFrame, :1643),
     * so it takes the stream's own cadence - the last time plus the last step */
    if (pts == AV_NOPTS_VALUE)
        pts = st[c].last_pts != AV_NOPTS_VALUE ? st[c].last_pts + (st[c].step > 0 ? st[c].step : 1) : 0;
    if (st[c].last_pts != AV_NOPTS_VALUE && pts > st[c].last_pts)
        st[c].step = pts - st[c].last_pts;
    st[c].last_pts = pts;
    st[c].handed++;
    st[c].frames++;
    if (++st[c].held > st[c].held_peak) st[c].held_peak = st[c].held;
    pthread_mutex_unlock(&mu);
    frame->pts = frame->best_effort_timestamp = pts;
    tracef("R", c, n, slot, (long)pts);
    frame->pkt_dts = AV_NOPTS_VALUE;
    if (st[c].frames == 1 || st[c].frames % 600 == 0)
    {
        sayf("[s3vid] ch%ld: frame %ld (%ld packets in, ", c, (long)st[c].frames, (long)st[c].packets);
        sayf("at most %ld packet times pending, %ld lost, ", (long)st[c].npts_peak, (long)st[c].pts_lost, 0);
        sayf("%ld sends told to read a frame first, %ld told the game holds every frame)\n",
             (long)st[c].busy_frame, (long)st[c].busy_held, 0);
    }
    return 0;
}

void avcodec_flush_buffers(AVCodecContext *ctx)
{
    int c = chan_of(ctx);
    struct s3vid_chan *ch;
    if (c < 0) {
        if (!real_flush) real_flush = dlsym(RTLD_NEXT, "avcodec_flush_buffers");
        real_flush(ctx);
        return;
    }
    ch = &feed->ch[c];
    spill_drop(c);                              /* PAD-1885: packets from before the seek */
    pthread_mutex_lock(&mu);
    st[c].npts = 0;
    st[c].eof_sent = 0;
    st[c].eof_flush = 0;
    st[c].drain_since = 0;
    st[c].last_pts = AV_NOPTS_VALUE;           /* a seek: time starts over */
    ch->flush_base = st[c].handed;
    __sync_synchronize();
    ch->flush_gen++;
    pthread_mutex_unlock(&mu);
    if (!wait_ack(&ch->flush_ack, ch->flush_gen))
        sayf("[s3vid] ch%ld: the host decoder did not answer a flush\n", c, 0, 0);
}

void avcodec_free_context(AVCodecContext **pctx)
{
    int c = pctx ? chan_of(*pctx) : -1;
    if (c >= 0) {
        pthread_mutex_lock(&mu);
        feed->ch[c].closed = 1;
        st[c].ctx = 0;
        pthread_mutex_unlock(&mu);
        spill_drop(c);                          /* PAD-1885 */
        /* PAD-1884: each busy answer is one "Unexpected busy error when
         * SENDING PACKET" in the game's own log; a stream that got any says
         * which kind, once, as it closes */
        if (st[c].busy_frame || st[c].busy_held)
            sayf("[s3vid] ch%ld: closed after %ld sends told to read a frame first, "
                 "%ld told the game holds every frame\n",
                 c, (long)st[c].busy_frame, (long)st[c].busy_held);
        sayf("[s3vid] ch%ld: closed: at most %ld frames held, %ld packets queued\n",
             c, (long)st[c].held_peak, (long)st[c].queued_peak);
        if (st[c].sp_peak)                      /* PAD-1885 */
            sayf("[s3vid] ch%ld: the ring was full: at most %ld packets waited in the game's memory\n",
                 c, (long)st[c].sp_peak, 0);
    }
    if (!real_free) real_free = dlsym(RTLD_NEXT, "avcodec_free_context");
    real_free(pctx);
}

/* ---- for s3egl.c / s3gl.c ---------------------------------------------- */

/* A dma-buf fd this file handed out: its image id (channel * SLOTS + slot)
 * plus one, or 0. */
unsigned pad_s3_vid_fd(int fd)
{
    int c, s;
    if (!feed || fd < 0) return 0;
    for (c = 0; c < S3VID_CHANNELS; c++)
        for (s = 0; s < PADVID_SLOTS; s++)
            if (slot_fd[c][s] == fd) return (unsigned)(c * PADVID_SLOTS + s) + 1;
    return 0;
}

/* What a video image (id from pad_s3_vid_fd, minus one) holds now: its byte
 * offset in the padvid ring, size and length. 0 if the channel has no frame. */
int pad_s3_vid_image(unsigned id, unsigned *off, unsigned *w, unsigned *h, unsigned *bytes)
{
    unsigned c = id / PADVID_SLOTS, s = id % PADVID_SLOTS;
    volatile struct padvid_chan *v;
    if (!feed || c >= S3VID_CHANNELS) return 0;
    v = &vshm->ch[c];
    if (!v->width || !v->height || !v->frame_bytes) return 0;
    *off = c * PADVID_SLOTS * PADVID_SLOT_BYTES + s * PADVID_SLOT_BYTES;
    tracef("B", (long)c, (long)s, (long)v->write_idx, 0);
    *w = v->width; *h = v->height; *bytes = v->frame_bytes;
    return 1;
}
