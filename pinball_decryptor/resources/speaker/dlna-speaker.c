/* dlna-speaker - the machine as a DLNA speaker (PAD-2802), for the phones that have no AirPlay.
 *
 * A UPnP AV "MediaRenderer": an app on the phone finds it, hands it the http address of a song (or of what the phone is
 * playing right now, an endless stream) and says play, pause, seek, louder. It fetches and decodes the sound with FFmpeg's
 * libraries and writes 44100 Hz, 16 bit, stereo into the same pipe the AirPlay receiver beside it uses; the mode runtime
 * mixes that into the game's sound cards. Part of Pinball Asset Decryptor and under its licence; FFmpeg is LGPL 2.1 or
 * later, and build-binaries.sh makes both from source.
 *
 *   dlna-speaker -a <name> [-p <port>] [-v] -- <fifo>
 *
 * Threads: the network search (ssdp), the web server (http, one short-lived thread a request, CONNS at most), the events,
 * the decoder, the writer. One lock, M, over everything they share; nobody holds it across the network or a decode.
 *
 * It listens to a whole home network, so: root is given up first; every header, body, list and wait has a bound; it only
 * fetches http, never a file; an event goes only to the address that asked for it (the CallStranger fault); a search is
 * answered only to a neighbour; and a web page cannot drive it (SOAPACTION and an address for Host are required). */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <ifaddrs.h>
#include <net/if.h>
#include <netinet/in.h>
#include <netpacket/packet.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/file.h>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/channel_layout.h>
#include <libavutil/opt.h>
#include <libswresample/swresample.h>

#define RATE     44100
#define RING     (RATE * 4)             /* frames decoded ahead: 4 s */
#define START    (RATE * 7 / 10)        /* so much is there before a song starts, or goes on after a gap */
#define LEAD     (RATE * 3 / 10)        /* so far ahead of the clock the pipe is written; the runtime keeps about as much */
#define CONNS    16
#define SUBS     16
#define HEAD_MAX 8192
#define BODY_MAX 65536
#define URI_MAX  4096
#define META_MAX 32768
#define OPEN_S   20                     /* a song that has not begun to arrive by then is given up */
#define STALL_S  60                     /* and one that stops arriving: a live stream is silent while the phone is */
#define IDLE_S   5                      /* silent for so long, the other receiver may have the pipe */

static const char *name_, *fifo;
static int port = 49494, verbose;
static char uuid[48], volfile[512];
static pthread_mutex_t M = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t C = PTHREAD_COND_INITIALIZER;
#define LOCK()   pthread_mutex_lock(&M)
#define UNLOCK() pthread_mutex_unlock(&M)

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

static void nap(int ms)
{
    struct timespec t = { ms / 1000, ms % 1000 * 1000000L };
    nanosleep(&t, 0);
}

/* ---- text that grows ------------------------------------------------------------------------------------------------ */
struct buf { char *p; size_t n, room; };

static void put(struct buf *b, const char *s, size_t n)
{
    if (b->n + n + 1 > b->room) {
        size_t room = (b->n + n + 1) * 2;
        char *p = realloc(b->p, room);
        if (!p) abort();                /* the script starts it again */
        b->p = p;
        b->room = room;
    }
    memcpy(b->p + b->n, s, n);
    b->n += n;
    b->p[b->n] = 0;
}

static void puts_(struct buf *b, const char *s) { put(b, s, strlen(s)); }

static void putf(struct buf *b, const char *f, ...)
{
    char t[1024];
    va_list a;
    int n;
    va_start(a, f);
    n = vsnprintf(t, sizeof t, f, a);
    va_end(a);
    if (n > 0) put(b, t, (size_t)n < sizeof t ? (size_t)n : sizeof t - 1);
}

static void esc(struct buf *b, const char *s)
{
    for (; *s; s++) {
        unsigned char c = (unsigned char)*s;
        if (c == '&') puts_(b, "&amp;");
        else if (c == '<') puts_(b, "&lt;");
        else if (c == '>') puts_(b, "&gt;");
        else if (c == '"') puts_(b, "&quot;");
        else if (c >= 0x20 || c == '\n' || c == '\t') put(b, s, 1);
    }
}

/* ---- the player ----------------------------------------------------------------------------------------------------- */
enum state { NO_MEDIA, STOPPED, TRANSITIONING, PLAYING, PAUSED };
static const char *const state_name[] = { "NO_MEDIA_PRESENT", "STOPPED", "TRANSITIONING", "PLAYING", "PAUSED_PLAYBACK" };
enum job { J_STOP, J_PLAY, J_NEXT };

struct song { char *uri, *meta; double secs; };   /* secs: how long it is, 0 not known */

static struct {
    enum state state;
    int failed;                         /* the last song could not be fetched or played */
    struct song cur, nxt;
    int volume, mute;
    /* what the decoder is to do: a new gen is a new job, and ends the one it is at */
    volatile unsigned gen;
    enum job job;
    double from;                        /* seconds into the song */
    int eof;                            /* nothing more is coming */
    int ahead;                          /* the decoder is in nxt already: it begins at ring count `mark` */
    uint64_t mark;
    double ahead_secs;
    int ahead_failed;
    /* the ring: frames written and read since the start */
    uint64_t wr, rd, began;             /* began: rd at the song's second `base` */
    double base;
    int starting;                       /* waiting for START frames */
} P;
static int16_t ring[RING * 2];

#define D_AVT 1
#define D_RC  2
static int dirty;                       /* what the subscribers are still to be told */
static void changed(int what) { dirty |= what; pthread_cond_broadcast(&C); }

static int pipe_fd = -1, pipe_mine;

/* the pipe has one writer at a time: who holds its lock. The AirPlay receiver does the same (pad.patch, audio_pipe.c). */
static int pipe_take(void)
{
    if (pipe_mine) return 1;
    if (pipe_fd < 0) pipe_fd = open(fifo, O_WRONLY | O_NONBLOCK | O_CLOEXEC);
    if (pipe_fd < 0) return 0;
    pipe_mine = flock(pipe_fd, LOCK_EX | LOCK_NB) == 0;
    return pipe_mine;
}

static void pipe_leave(void)
{
    if (pipe_mine) flock(pipe_fd, LOCK_UN);
    pipe_mine = 0;
}

static void song_free(struct song *s)
{
    free(s->uri);
    free(s->meta);
    memset(s, 0, sizeof *s);
}

static void job(enum job j, double from)
{
    P.job = j;
    P.from = from;
    P.gen++;
    P.eof = 0;
    if (j == J_NEXT) P.wr = P.mark;     /* what it had of the other next song goes */
    else {
        P.rd = P.wr = P.began = 0;
        P.base = from;
        P.starting = 1;
    }
    P.ahead = 0;
    pthread_cond_broadcast(&C);
}

static void set_state(enum state s)
{
    if (P.state != s) say("state %s", state_name[s]);
    P.state = s;
    if (s != PLAYING && s != TRANSITIONING) pipe_leave();
    changed(D_AVT);
}

static void halt(void)
{
    job(J_STOP, 0);
    set_state(P.cur.uri ? STOPPED : NO_MEDIA);
}

static double position(void)
{
    uint64_t done = P.rd - P.began;
    double at;
    if (P.state == PLAYING) done = done > LEAD ? done - LEAD : 0;
    at = P.base + done / (double)RATE;
    return P.cur.secs > 0 && at > P.cur.secs ? P.cur.secs : at;
}

/* the decoder --------------------------------------------------------------------------------------------------------- */
struct dec { unsigned gen; double until; };

static int dec_stop(void *u)
{
    struct dec *d = u;
    return P.gen != d->gen || now() > d->until;
}

/* n frames into the ring as they fit; 0 when the job is over */
static int push(struct dec *d, const int16_t *s, int n)
{
    int ok;
    LOCK();
    while (n > 0 && P.gen == d->gen) {
        int room = RING - (int)(P.wr - P.rd), at = (int)(P.wr % RING), k = n;
        if (!room) { pthread_cond_wait(&C, &M); continue; }
        if (k > room) k = room;
        if (k > RING - at) k = RING - at;
        memcpy(ring + 2 * at, s, (size_t)k * 4);
        P.wr += (unsigned)k;
        s += 2 * k;
        n -= k;
    }
    ok = P.gen == d->gen;
    UNLOCK();
    return ok;
}

/* one song, from `from` seconds in; `ahead`: it is the next one. 1 when any of it could be played */
static int decode(const char *uri, double from, unsigned gen, int ahead)
{
    struct dec d = { gen, now() + OPEN_S };
    AVFormatContext *f = avformat_alloc_context();
    AVCodecContext *c = 0;
    SwrContext *swr = 0;
    AVPacket *pkt = av_packet_alloc();
    AVFrame *fr = av_frame_alloc();
    AVDictionary *o = 0;
    const AVCodec *codec = 0;
    AVStream *st;
    int i, got = 0, swr_rate = 0, swr_fmt = -1, drained = 0;
    AVChannelLayout swr_ch = { 0 }, stereo = AV_CHANNEL_LAYOUT_STEREO;
    double secs, at = 0;
    int16_t *out = 0;
    int out_room = 0;

    if (!f || !pkt || !fr) goto end;
    f->interrupt_callback.callback = dec_stop;
    f->interrupt_callback.opaque = &d;
    f->probesize = 512 * 1024;
    f->max_analyze_duration = AV_TIME_BASE;
    f->max_probe_packets = 4;                   /* of a WAV, looking for other sound inside it */
    av_dict_set(&o, "protocol_whitelist", "http,tcp", 0);
    av_dict_set(&o, "user_agent", "PAD-Speaker/1.0 DLNADOC/1.50 UPnP/1.0", 0);
    av_dict_set(&o, "headers", "transferMode.dlna.org: Streaming\r\n", 0);
    av_dict_set(&o, "icy", "0", 0);
    av_dict_set(&o, "reconnect", "1", 0);
    av_dict_set(&o, "reconnect_delay_max", "2", 0);
    i = avformat_open_input(&f, uri, 0, &o);
    av_dict_free(&o);
    if (i < 0) { say("open: %s", av_err2str(i)); f = 0; goto end; }
    /* plain samples need no look ahead, and in a live stream that look is seconds of waiting */
    if (strcmp(f->iformat->name, "s16be") && !(f->nb_streams == 1 && av_get_exact_bits_per_sample(f->streams[0]->codecpar->codec_id)) &&
        avformat_find_stream_info(f, 0) < 0) { say("no sound found in it"); goto end; }
    i = av_find_best_stream(f, AVMEDIA_TYPE_AUDIO, -1, -1, &codec, 0);
    if (i < 0 || !codec) { say("no sound in it that can be played"); goto end; }
    st = f->streams[i];
    for (unsigned k = 0; k < f->nb_streams; k++) if (f->streams[k] != st) f->streams[k]->discard = AVDISCARD_ALL;
    c = avcodec_alloc_context3(codec);
    if (!c || avcodec_parameters_to_context(c, st->codecpar) < 0) goto end;
    c->pkt_timebase = st->time_base;
    c->thread_count = 1;
    if (avcodec_open2(c, codec, 0) < 0) goto end;
    secs = f->duration != AV_NOPTS_VALUE && f->duration > 0 ? f->duration / (double)AV_TIME_BASE : 0;
    if (!secs && st->duration != AV_NOPTS_VALUE && st->duration > 0) secs = st->duration * av_q2d(st->time_base);
    if (secs > 86400 || !f->pb || avio_size(f->pb) <= 0) secs = 0;      /* a live stream's header says any length */
    say("%s, %d Hz, %.1f s, from %.1f", codec->name, c->sample_rate, secs, from);
    LOCK();
    if (P.gen == gen) {
        if (ahead) P.ahead_secs = secs;
        else if (secs > 0) { P.cur.secs = secs; changed(D_AVT); }
    }
    UNLOCK();
    if (from > 0) {
        int64_t t = (int64_t)(from * AV_TIME_BASE) + (f->start_time != AV_NOPTS_VALUE ? f->start_time : 0);
        /* a server that cannot start in the middle: everything before is decoded and dropped below */
        if (f->pb && (f->pb->seekable & AVIO_SEEKABLE_NORMAL) && av_seek_frame(f, -1, t, AVSEEK_FLAG_BACKWARD) >= 0) { avcodec_flush_buffers(c); at = from; }
    }
    while (!drained) {
        d.until = now() + STALL_S;
        i = av_read_frame(f, pkt);
        if (P.gen != gen) goto end;
        if (i < 0) { drained = 1; avcodec_send_packet(c, 0); }
        else {
            if (pkt->stream_index == st->index) avcodec_send_packet(c, pkt);    /* a broken one is a skip */
            av_packet_unref(pkt);
        }
        while (avcodec_receive_frame(c, fr) >= 0) {
            int n, skip = 0;
            if (fr->sample_rate < 4000 || fr->sample_rate > 384000 || fr->ch_layout.nb_channels < 1 ||
                fr->ch_layout.nb_channels > 8 || fr->nb_samples < 1) continue;
            if (!swr || swr_rate != fr->sample_rate || swr_fmt != fr->format || av_channel_layout_compare(&swr_ch, &fr->ch_layout)) {
                AVChannelLayout in = { 0 };
                swr_free(&swr);
                if (fr->ch_layout.order == AV_CHANNEL_ORDER_UNSPEC) av_channel_layout_default(&in, fr->ch_layout.nb_channels);
                else if (av_channel_layout_copy(&in, &fr->ch_layout) < 0) goto end;
                i = swr_alloc_set_opts2(&swr, &stereo, AV_SAMPLE_FMT_S16, RATE, &in, fr->format, fr->sample_rate, 0, 0);
                av_channel_layout_uninit(&in);
                if (i < 0 || swr_init(swr) < 0) goto end;
                av_channel_layout_uninit(&swr_ch);
                if (av_channel_layout_copy(&swr_ch, &fr->ch_layout) < 0) goto end;
                swr_rate = fr->sample_rate;
                swr_fmt = fr->format;
            }
            n = swr_get_out_samples(swr, fr->nb_samples);
            if (n < 0) goto end;
            if (n > out_room) {
                int16_t *p = realloc(out, (size_t)n * 4);
                if (!p) goto end;
                out = p;
                out_room = n;
            }
            n = swr_convert(swr, (uint8_t **)&out, out_room, (const uint8_t **)fr->extended_data, fr->nb_samples);
            if (n < 0) goto end;
            if (from > 0) {             /* what comes before the place asked for */
                if (fr->best_effort_timestamp != AV_NOPTS_VALUE)
                    at = (fr->best_effort_timestamp - (st->start_time != AV_NOPTS_VALUE ? st->start_time : 0)) * av_q2d(st->time_base);
                if (at < from) {
                    double k = (from - at) * RATE;
                    skip = k > n ? n : (int)k;
                }
                at += fr->nb_samples / (double)fr->sample_rate;
            }
            if (n > skip) {
                got = 1;
                if (!push(&d, out + 2 * skip, n - skip)) goto end;
            }
        }
    }
    if (swr && out_room) {              /* the last few in the resampler */
        int n = swr_convert(swr, (uint8_t **)&out, out_room, 0, 0);
        if (n > 0) push(&d, out, n);
    }
end:
    free(out);
    swr_free(&swr);
    av_channel_layout_uninit(&swr_ch);
    avcodec_free_context(&c);
    avformat_close_input(&f);
    av_packet_free(&pkt);
    av_frame_free(&fr);
    return got;
}

static void *decoder(void *u)
{
    unsigned gen = 0;
    (void)u;
    setpriority(PRIO_PROCESS, 0, 5);    /* this thread's: the game comes first */
    LOCK();
    for (;;) {
        char *uri;
        double from;
        int ok;
        while (P.gen == gen) pthread_cond_wait(&C, &M);
        gen = P.gen;
        if (P.job == J_STOP) continue;
        if (P.job == J_PLAY) {
            uri = strdup(P.cur.uri);
            from = P.from;
            UNLOCK();
            ok = uri && decode(uri, from, gen, 0);
            free(uri);
            LOCK();
            if (P.gen != gen) continue;
            if (!ok) P.failed = 1;
        }
        /* this one is all in the ring: the next goes right behind it, so there is no gap */
        while (P.gen == gen) {
            P.eof = 1;
            pthread_cond_broadcast(&C);
            while (P.gen == gen && (P.ahead || !P.nxt.uri)) pthread_cond_wait(&C, &M);
            if (P.gen != gen) break;
            P.mark = P.wr;
            P.ahead = 1;
            P.ahead_secs = 0;
            P.ahead_failed = 0;
            P.eof = 0;
            uri = strdup(P.nxt.uri);
            UNLOCK();
            ok = uri && decode(uri, 0, gen, 1);
            free(uri);
            LOCK();
            if (P.gen == gen && !ok) {
                if (P.ahead) P.ahead_failed = 1;
                else P.failed = 1;
            }
        }
    }
    return 0;
}

/* the writer: the ring into the pipe, by the clock ------------------------------------------------------------------- */
static void *writer(void *u)
{
    static int16_t out[2048 * 2];
    double t0 = 0, dry = 0;
    uint64_t sent = 0;                  /* since t0 */
    float gain = 1;
    unsigned char rest[4];
    int nrest = 0;                      /* of a frame the pipe took only part of */
    (void)u;
    setpriority(PRIO_PROCESS, 0, -5);   /* not root: no matter when refused */
    for (;; nap(10)) {
        double t = now();
        LOCK();
        for (;;) {
            unsigned have = (unsigned)(P.wr - P.rd), n, i, at;
            float want;
            int64_t due;
            ssize_t w;
            if (P.state != PLAYING && P.state != TRANSITIONING) { nrest = 0; dry = 0; P.starting = 1; break; }
            if (P.ahead && P.rd == P.mark) {            /* the next song is the song now */
                song_free(&P.cur);
                P.cur = P.nxt;
                memset(&P.nxt, 0, sizeof P.nxt);
                if (P.ahead_secs > 0) P.cur.secs = P.ahead_secs;
                P.failed = P.ahead_failed;
                P.ahead = 0;
                P.began = P.rd;
                P.base = 0;
                say("next song");
                changed(D_AVT);
            }
            if (!have && P.eof) {                       /* over, once the last of it has been heard */
                if (!P.starting && t - t0 < sent / (double)RATE) break;
                say("the end%s", P.failed ? ": it could not be played" : "");
                job(J_STOP, 0);
                set_state(STOPPED);
                break;
            }
            if (!dry) dry = t;
            if (have) dry = t;
            else if (t - dry > IDLE_S) pipe_leave();    /* a live stream with nothing in it */
            if (P.starting) {
                if (have < START && !P.eof) break;
                P.starting = 0;
                t0 = t;
                sent = 0;
            }
            if (!have) { if (t - t0 > sent / (double)RATE) { P.starting = 1; say("waiting for more"); } break; }
            if (!pipe_take()) {
                if (pipe_fd < 0) break;                 /* no pipe yet */
                say("the other receiver has the pipe");
                halt();
                break;
            }
            if (P.state == TRANSITIONING) set_state(PLAYING);
            if ((t - t0) * RATE > sent + RATE) { t0 = t; sent = 0; }    /* held up for long: no rush to catch up */
            due = (int64_t)((t - t0) * RATE) + LEAD - (int64_t)sent;
            if (due < 256) break;
            n = due > 2048 ? 2048 : (unsigned)due;
            if (n > have) n = have;
            if (P.ahead && P.rd + n > P.mark) n = (unsigned)(P.mark - P.rd);
            at = (unsigned)(P.rd % RING);
            if (n > RING - at) n = RING - at;
            if (nrest) {
                w = write(pipe_fd, rest, (size_t)nrest);
                if (w <= 0) break;
                nrest -= (int)w;
                memmove(rest, rest + w, (size_t)nrest);
                if (nrest) break;
            }
            want = P.mute ? 0 : P.volume / 100.f * (P.volume / 100.f);
            for (i = 0; i < n; i++) {                   /* a step of the slider takes some 20 ms: no click */
                gain += gain < want ? (want - gain < .001f ? want - gain : .001f) : -(gain - want < .001f ? gain - want : .001f);
                out[2 * i] = (int16_t)(ring[2 * (at + i)] * gain);
                out[2 * i + 1] = (int16_t)(ring[2 * (at + i) + 1] * gain);
            }
            w = write(pipe_fd, out, (size_t)n * 4);
            if (w <= 0) {
                if (w < 0 && errno != EAGAIN && errno != EINTR) { pipe_leave(); close(pipe_fd); pipe_fd = -1; }
                break;                                  /* full: the runtime takes no more just now */
            }
            i = (unsigned)((w + 3) / 4);
            nrest = (int)(4 * i - (size_t)w);
            memcpy(rest, (char *)out + w, (size_t)nrest);
            P.rd += i;
            sent += i;
            pthread_cond_broadcast(&C);
        }
        UNLOCK();
    }
    return 0;
}

/* ---- what it says of itself ----------------------------------------------------------------------------------------- */
#define T_DEV "urn:schemas-upnp-org:device:MediaRenderer:1"
static const struct service {
    const char *type, *id, *actions, *vars;
} SV[] = {
    /* an action: name(arguments), < in, > out, each with the variable it is of; a variable: name type, ! for evented, then
     * what it may be */
    { "urn:schemas-upnp-org:service:AVTransport:1", "AVTransport",
      "SetAVTransportURI(<InstanceID A_ARG_TYPE_InstanceID <CurrentURI AVTransportURI <CurrentURIMetaData AVTransportURIMetaData);"
      "SetNextAVTransportURI(<InstanceID A_ARG_TYPE_InstanceID <NextURI NextAVTransportURI <NextURIMetaData NextAVTransportURIMetaData);"
      "GetMediaInfo(<InstanceID A_ARG_TYPE_InstanceID >NrTracks NumberOfTracks >MediaDuration CurrentMediaDuration "
      ">CurrentURI AVTransportURI >CurrentURIMetaData AVTransportURIMetaData >NextURI NextAVTransportURI "
      ">NextURIMetaData NextAVTransportURIMetaData >PlayMedium PlaybackStorageMedium >RecordMedium RecordStorageMedium "
      ">WriteStatus RecordMediumWriteStatus);"
      "GetTransportInfo(<InstanceID A_ARG_TYPE_InstanceID >CurrentTransportState TransportState "
      ">CurrentTransportStatus TransportStatus >CurrentSpeed TransportPlaySpeed);"
      "GetPositionInfo(<InstanceID A_ARG_TYPE_InstanceID >Track CurrentTrack >TrackDuration CurrentTrackDuration "
      ">TrackMetaData CurrentTrackMetaData >TrackURI CurrentTrackURI >RelTime RelativeTimePosition "
      ">AbsTime AbsoluteTimePosition >RelCount RelativeCounterPosition >AbsCount AbsoluteCounterPosition);"
      "GetDeviceCapabilities(<InstanceID A_ARG_TYPE_InstanceID >PlayMedia PossiblePlaybackStorageMedia "
      ">RecMedia PossibleRecordStorageMedia >RecQualityModes PossibleRecordQualityModes);"
      "GetTransportSettings(<InstanceID A_ARG_TYPE_InstanceID >PlayMode CurrentPlayMode >RecQualityMode CurrentRecordQualityMode);"
      "GetCurrentTransportActions(<InstanceID A_ARG_TYPE_InstanceID >Actions CurrentTransportActions);"
      "Stop(<InstanceID A_ARG_TYPE_InstanceID);Play(<InstanceID A_ARG_TYPE_InstanceID <Speed TransportPlaySpeed);"
      "Pause(<InstanceID A_ARG_TYPE_InstanceID);"
      "Seek(<InstanceID A_ARG_TYPE_InstanceID <Unit A_ARG_TYPE_SeekMode <Target A_ARG_TYPE_SeekTarget);"
      "Next(<InstanceID A_ARG_TYPE_InstanceID);Previous(<InstanceID A_ARG_TYPE_InstanceID);",
      "TransportState string STOPPED PLAYING TRANSITIONING PAUSED_PLAYBACK NO_MEDIA_PRESENT;"
      "TransportStatus string OK ERROR_OCCURRED;PlaybackStorageMedium string NETWORK NONE;"
      "RecordStorageMedium string NOT_IMPLEMENTED;PossiblePlaybackStorageMedia string;PossibleRecordStorageMedia string;"
      "CurrentPlayMode string NORMAL;TransportPlaySpeed string 1;RecordMediumWriteStatus string NOT_IMPLEMENTED;"
      "CurrentRecordQualityMode string NOT_IMPLEMENTED;PossibleRecordQualityModes string;NumberOfTracks ui4;CurrentTrack ui4;"
      "CurrentTrackDuration string;CurrentMediaDuration string;CurrentTrackMetaData string;CurrentTrackURI string;"
      "AVTransportURI string;AVTransportURIMetaData string;NextAVTransportURI string;NextAVTransportURIMetaData string;"
      "RelativeTimePosition string;AbsoluteTimePosition string;RelativeCounterPosition i4;AbsoluteCounterPosition i4;"
      "CurrentTransportActions string;LastChange! string;A_ARG_TYPE_SeekMode string TRACK_NR REL_TIME ABS_TIME;"
      "A_ARG_TYPE_SeekTarget string;A_ARG_TYPE_InstanceID ui4;" },
    { "urn:schemas-upnp-org:service:RenderingControl:1", "RenderingControl",
      "ListPresets(<InstanceID A_ARG_TYPE_InstanceID >CurrentPresetNameList PresetNameList);"
      "SelectPreset(<InstanceID A_ARG_TYPE_InstanceID <PresetName A_ARG_TYPE_PresetName);"
      "GetMute(<InstanceID A_ARG_TYPE_InstanceID <Channel A_ARG_TYPE_Channel >CurrentMute Mute);"
      "SetMute(<InstanceID A_ARG_TYPE_InstanceID <Channel A_ARG_TYPE_Channel <DesiredMute Mute);"
      "GetVolume(<InstanceID A_ARG_TYPE_InstanceID <Channel A_ARG_TYPE_Channel >CurrentVolume Volume);"
      "SetVolume(<InstanceID A_ARG_TYPE_InstanceID <Channel A_ARG_TYPE_Channel <DesiredVolume Volume);",
      "PresetNameList string;LastChange! string;Mute boolean;Volume ui2 0..100;A_ARG_TYPE_Channel string Master;"
      "A_ARG_TYPE_InstanceID ui4;A_ARG_TYPE_PresetName string FactoryDefaults;" },
    { "urn:schemas-upnp-org:service:ConnectionManager:1", "ConnectionManager",
      "GetProtocolInfo(>Source SourceProtocolInfo >Sink SinkProtocolInfo);GetCurrentConnectionIDs(>ConnectionIDs CurrentConnectionIDs);"
      "GetCurrentConnectionInfo(<ConnectionID A_ARG_TYPE_ConnectionID >RcsID A_ARG_TYPE_RcsID >AVTransportID A_ARG_TYPE_AVTransportID "
      ">ProtocolInfo A_ARG_TYPE_ProtocolInfo >PeerConnectionManager A_ARG_TYPE_ConnectionManager "
      ">PeerConnectionID A_ARG_TYPE_ConnectionID >Direction A_ARG_TYPE_Direction >Status A_ARG_TYPE_ConnectionStatus);",
      "SourceProtocolInfo! string;SinkProtocolInfo! string;CurrentConnectionIDs! string;"
      "A_ARG_TYPE_ConnectionStatus string OK Unknown;A_ARG_TYPE_ConnectionManager string;A_ARG_TYPE_Direction string Input Output;"
      "A_ARG_TYPE_ProtocolInfo string;A_ARG_TYPE_ConnectionID i4;A_ARG_TYPE_AVTransportID i4;A_ARG_TYPE_RcsID i4;" },
};
#define NSV 3

/* every kind of sound the FFmpeg build beside this decodes */
static const char SINK[] =
    "http-get:*:audio/mpeg:*,http-get:*:audio/mp3:*,http-get:*:audio/mp4:*,http-get:*:audio/x-m4a:*,http-get:*:audio/m4a:*,"
    "http-get:*:audio/aac:*,http-get:*:audio/x-aac:*,http-get:*:audio/aacp:*,http-get:*:audio/vnd.dlna.adts:*,"
    "http-get:*:audio/flac:*,http-get:*:audio/x-flac:*,http-get:*:audio/ogg:*,http-get:*:application/ogg:*,"
    "http-get:*:audio/x-ogg:*,http-get:*:audio/opus:*,http-get:*:audio/wav:*,http-get:*:audio/x-wav:*,http-get:*:audio/wave:*,"
    "http-get:*:audio/vnd.wave:*,http-get:*:audio/aiff:*,http-get:*:audio/x-aiff:*,"
    "http-get:*:audio/L16;rate=44100;channels=2:*,http-get:*:audio/L16;rate=48000;channels=2:*,"
    "http-get:*:audio/L16;rate=44100;channels=1:*,http-get:*:audio/L16;rate=48000;channels=1:*,http-get:*:audio/L16:*";

static void scpd(struct buf *b, const struct service *s)
{
    const char *p;
    char w[64], v[64];
    int n;
    puts_(b, "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<scpd xmlns=\"urn:schemas-upnp-org:service-1-0\">"
             "<specVersion><major>1</major><minor>0</minor></specVersion><actionList>");
    for (p = s->actions; *p;) {
        sscanf(p, "%63[^(]%n", w, &n);
        p += n + 1;
        putf(b, "<action><name>%s</name><argumentList>", w);
        while (*p != ')') {
            int in = *p == '<';
            sscanf(p + 1, "%63[^ ] %63[^ )]%n", w, v, &n);
            p += 1 + n;
            if (*p == ' ') p++;
            putf(b, "<argument><name>%s</name><direction>%s</direction><relatedStateVariable>%s</relatedStateVariable></argument>",
                 w, in ? "in" : "out", v);
        }
        p += 2;
        puts_(b, "</argumentList></action>");
    }
    puts_(b, "</actionList><serviceStateTable>");
    for (p = s->vars; *p; p++) {
        int ev, lo, hi;
        sscanf(p, "%63[^ ] %63[^ ;]%n", w, v, &n);
        p += n;
        n = (int)strlen(w);
        ev = w[n - 1] == '!';
        if (ev) w[n - 1] = 0;
        putf(b, "<stateVariable sendEvents=\"%s\"><name>%s</name><dataType>%s</dataType>", ev ? "yes" : "no", w, v);
        if (*p == ' ' && sscanf(p, " %d..%d%n", &lo, &hi, &n) == 2) {
            putf(b, "<allowedValueRange><minimum>%d</minimum><maximum>%d</maximum><step>1</step></allowedValueRange>", lo, hi);
            p += n;
        } else if (*p == ' ') {
            puts_(b, "<allowedValueList>");
            while (*p == ' ') {
                sscanf(p, " %63[^ ;]%n", v, &n);
                p += n;
                putf(b, "<allowedValue>%s</allowedValue>", v);
            }
            puts_(b, "</allowedValueList>");
        }
        puts_(b, "</stateVariable>");
    }
    puts_(b, "</serviceStateTable></scpd>\n");
}

static void device(struct buf *b)
{
    int i;
    puts_(b, "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<root xmlns=\"urn:schemas-upnp-org:device-1-0\">"
             "<specVersion><major>1</major><minor>0</minor></specVersion><device><deviceType>" T_DEV "</deviceType><friendlyName>");
    esc(b, name_);
    putf(b, "</friendlyName><manufacturer>Pinball Asset Decryptor</manufacturer><modelDescription>A pinball machine as a speaker"
            "</modelDescription><modelName>PAD Speaker</modelName><modelNumber>1</modelNumber><UDN>uuid:%s</UDN>"
            "<dlna:X_DLNADOC xmlns:dlna=\"urn:schemas-dlna-org:device-1-0\">DMR-1.50</dlna:X_DLNADOC><serviceList>", uuid);
    for (i = 0; i < NSV; i++)
        putf(b, "<service><serviceType>%s</serviceType><serviceId>urn:upnp-org:serviceId:%s</serviceId><SCPDURL>/%s.xml</SCPDURL>"
                "<controlURL>/%s/control</controlURL><eventSubURL>/%s/event</eventSubURL></service>",
             SV[i].type, SV[i].id, SV[i].id, SV[i].id, SV[i].id);
    puts_(b, "</serviceList></device></root>\n");
}

/* ---- what it is told ------------------------------------------------------------------------------------------------- */
/* the text of <tag> in a SOAP body, unescaped; NULL when it is not there */
static char *arg(const char *xml, const char *tag)
{
    size_t n = strlen(tag);
    const char *p = xml, *e;
    char *out, *q;
    for (;; p++) {
        p = strchr(p, '<');
        if (!p) return 0;
        if (!strncmp(p + 1, tag, n) && (p[1 + n] == '>' || p[1 + n] == '/' || isspace((unsigned char)p[1 + n]))) break;
    }
    e = strchr(p, '>');
    if (!e) return 0;
    if (e[-1] == '/') return strdup("");
    p = e + 1;
    if (!strncmp(p, "<![CDATA[", 9)) {
        p += 9;
        e = strstr(p, "]]>");
        return e ? strndup(p, (size_t)(e - p)) : 0;
    }
    e = strchr(p, '<');
    if (!e || !(out = q = malloc((size_t)(e - p) + 1))) return 0;
    while (p < e) {
        static const struct { const char *s; char c; } ent[] =
            { { "&amp;", '&' }, { "&lt;", '<' }, { "&gt;", '>' }, { "&quot;", '"' }, { "&apos;", '\'' } };
        unsigned i;
        if (*p != '&') { *q++ = *p++; continue; }
        for (i = 0; i < 5; i++) if (!strncmp(p, ent[i].s, strlen(ent[i].s))) break;
        if (i < 5) { *q++ = ent[i].c; p += strlen(ent[i].s); continue; }
        if (p[1] == '#') {
            char *end;
            unsigned long c = p[2] == 'x' ? strtoul(p + 3, &end, 16) : strtoul(p + 2, &end, 10);
            if (*end == ';' && end < e && end - p >= 4 && c >= 9 && c < 0x110000) {     /* never longer than what it came from */
                if (c < 0x80) *q++ = (char)c;
                else if (c < 0x800) { *q++ = (char)(0xc0 | c >> 6); *q++ = (char)(0x80 | (c & 63)); }
                else if (c < 0x10000) { *q++ = (char)(0xe0 | c >> 12); *q++ = (char)(0x80 | (c >> 6 & 63)); *q++ = (char)(0x80 | (c & 63)); }
                else { *q++ = (char)(0xf0 | c >> 18); *q++ = (char)(0x80 | (c >> 12 & 63)); *q++ = (char)(0x80 | (c >> 6 & 63));
                       *q++ = (char)(0x80 | (c & 63)); }
                p = end + 1;
                continue;
            }
        }
        *q++ = *p++;
    }
    *q = 0;
    return out;
}

static double clock_secs(const char *s)
{
    unsigned h, m;
    double sec;
    if (sscanf(s, "%u:%u:%lf", &h, &m, &sec) != 3 || h > 99 || m > 59 || !(sec >= 0 && sec < 60)) return -1;
    return h * 3600. + m * 60. + sec;
}

static const char *clock_text(double s, char *t)
{
    unsigned n = s > 0 && s < 360000 ? (unsigned)s : 0;
    sprintf(t, "%u:%02u:%02u", n / 3600, n / 60 % 60, n % 60);
    return t;
}

/* the length the phone says it has: res duration="0:03:20.000" */
static double meta_secs(const char *meta)
{
    const char *p = meta ? strstr(meta, "duration=\"") : 0;
    double s = p ? clock_secs(p + 10) : 0;
    return s > 0 ? s : 0;
}

static const char *actions_now(void)
{
    switch (P.state) {
        case PLAYING: case TRANSITIONING: return P.cur.secs > 0 ? "Play,Pause,Stop,Seek,Next,Previous" : "Play,Pause,Stop,Next";
        case PAUSED: return P.cur.secs > 0 ? "Play,Stop,Seek,Next,Previous" : "Play,Stop,Next";
        case STOPPED: return "Play,Stop";
        default: return "";
    }
}

static void out(struct buf *b, const char *tag, const char *val)
{
    putf(b, "<%s>", tag);
    esc(b, val ? val : "");
    putf(b, "</%s>", tag);
}

static int uri_ok(const char *u)
{
    const char *p = u;
    if (strncasecmp(u, "http://", 7) || strlen(u) >= URI_MAX) return 0;
    for (; *p; p++) if ((unsigned char)*p <= ' ') return 0;
    return 1;
}

static int take_song(struct song *s, const char *body, const char *uritag, const char *metatag)
{
    char *uri = arg(body, uritag), *meta = arg(body, metatag);
    int err = !uri ? 402 : *uri && !uri_ok(uri) ? 716 : 0;
    if (err) { free(uri); free(meta); return err; }
    if (meta && strlen(meta) >= META_MAX) *meta = 0;
    song_free(s);
    if (*uri) {
        s->uri = uri;
        s->meta = meta;
        s->secs = meta_secs(meta);
    } else { free(uri); free(meta); }
    return 0;
}

static int play(double from)
{
    if (!pipe_take()) return 705;       /* locked: the AirPlay receiver is playing */
    P.failed = 0;
    job(J_PLAY, from);
    set_state(TRANSITIONING);
    return 0;
}

static int avt(const char *a, const char *body, struct buf *r)
{
    char t[32];
    int err = 0;
    if (!strcmp(a, "SetAVTransportURI")) {
        int was = P.state == PLAYING || P.state == TRANSITIONING;
        struct song s = { 0 };
        if ((err = take_song(&s, body, "CurrentURI", "CurrentURIMetaData"))) return err;
        say("song: %s", s.uri ? s.uri : "none");
        song_free(&P.cur);
        song_free(&P.nxt);
        P.cur = s;
        P.failed = 0;
        if (was && s.uri) return play(0);
        halt();
    } else if (!strcmp(a, "SetNextAVTransportURI")) {
        struct song s = { 0 };
        if ((err = take_song(&s, body, "NextURI", "NextURIMetaData"))) return err;
        say("next: %s", s.uri ? s.uri : "none");
        song_free(&P.nxt);
        P.nxt = s;
        if (P.ahead) job(J_NEXT, 0);    /* the one before it was in the ring already */
        changed(D_AVT);
    } else if (!strcmp(a, "Play")) {
        if (!P.cur.uri) return 701;
        if (P.state == PLAYING || P.state == TRANSITIONING) return 0;
        if (P.state == PAUSED) {
            if (!pipe_take()) return 705;
            P.starting = 1;
            set_state(TRANSITIONING);
        } else return play(0);
    } else if (!strcmp(a, "Pause")) {
        if (P.state != PLAYING && P.state != TRANSITIONING && P.state != PAUSED) return 701;
        set_state(PAUSED);
    } else if (!strcmp(a, "Stop")) {
        halt();
    } else if (!strcmp(a, "Seek")) {
        char *unit = arg(body, "Unit"), *to = arg(body, "Target");
        double s = to ? clock_secs(to) : -1;
        enum state was = P.state;
        if (!unit || !to) err = 402;
        else if (!strcmp(unit, "TRACK_NR")) { s = 0; if (strcmp(to, "1")) err = 711; }
        else if (strcmp(unit, "REL_TIME") && strcmp(unit, "ABS_TIME")) err = 710;
        else if (s < 0 || (s > 0 && P.cur.secs <= 0) || (P.cur.secs > 0 && s > P.cur.secs)) err = 711;
        free(unit);
        free(to);
        if (err) return err;
        if (was != PLAYING && was != TRANSITIONING && was != PAUSED) return 701;
        say("seek %.1f", s);
        if (was != PAUSED) return play(s);
        job(J_PLAY, s);
        changed(D_AVT);
    } else if (!strcmp(a, "Next")) {
        if (!P.nxt.uri) return 711;
        song_free(&P.cur);
        P.cur = P.nxt;
        memset(&P.nxt, 0, sizeof P.nxt);
        return play(0);
    } else if (!strcmp(a, "Previous")) {
        return P.cur.uri ? play(0) : 701;
    } else if (!strcmp(a, "GetTransportInfo")) {
        out(r, "CurrentTransportState", state_name[P.state]);
        out(r, "CurrentTransportStatus", P.failed ? "ERROR_OCCURRED" : "OK");
        out(r, "CurrentSpeed", "1");
    } else if (!strcmp(a, "GetPositionInfo")) {
        out(r, "Track", P.cur.uri ? "1" : "0");
        out(r, "TrackDuration", clock_text(P.cur.secs, t));
        out(r, "TrackMetaData", P.cur.meta);
        out(r, "TrackURI", P.cur.uri);
        out(r, "RelTime", clock_text(position(), t));
        out(r, "AbsTime", t);
        out(r, "RelCount", "2147483647");
        out(r, "AbsCount", "2147483647");
    } else if (!strcmp(a, "GetMediaInfo")) {
        out(r, "NrTracks", P.cur.uri ? "1" : "0");
        out(r, "MediaDuration", clock_text(P.cur.secs, t));
        out(r, "CurrentURI", P.cur.uri);
        out(r, "CurrentURIMetaData", P.cur.meta);
        out(r, "NextURI", P.nxt.uri);
        out(r, "NextURIMetaData", P.nxt.meta);
        out(r, "PlayMedium", P.cur.uri ? "NETWORK" : "NONE");
        out(r, "RecordMedium", "NOT_IMPLEMENTED");
        out(r, "WriteStatus", "NOT_IMPLEMENTED");
    } else if (!strcmp(a, "GetDeviceCapabilities")) {
        out(r, "PlayMedia", "NETWORK");
        out(r, "RecMedia", "NOT_IMPLEMENTED");
        out(r, "RecQualityModes", "NOT_IMPLEMENTED");
    } else if (!strcmp(a, "GetTransportSettings")) {
        out(r, "PlayMode", "NORMAL");
        out(r, "RecQualityMode", "NOT_IMPLEMENTED");
    } else if (!strcmp(a, "GetCurrentTransportActions")) {
        out(r, "Actions", actions_now());
    } else return 401;
    return 0;
}

/* the volume outlives this process, which ends at every game: a phone does not send its own again */
static void volume_keep(void)
{
    char t[8];
    int fd = open(volfile, O_WRONLY | O_TRUNC | O_CLOEXEC | O_NOFOLLOW), n = snprintf(t, sizeof t, "%d\n", P.volume);
    if (fd < 0) return;
    if (write(fd, t, (size_t)n) < 0) { }
    close(fd);
}

static void volume_back(void)
{
    FILE *f = fopen(volfile, "r");
    int v;
    P.volume = 100;
    if (!f) return;
    if (fscanf(f, "%d", &v) == 1 && v >= 0 && v <= 100) P.volume = v;
    fclose(f);
}

static int rc(const char *a, const char *body, struct buf *r)
{
    char *v, *e, t[16];
    int err = 0;
    if (!strcmp(a, "GetVolume")) { sprintf(t, "%d", P.volume); out(r, "CurrentVolume", t); }
    else if (!strcmp(a, "GetMute")) out(r, "CurrentMute", P.mute ? "1" : "0");
    else if (!strcmp(a, "ListPresets")) out(r, "CurrentPresetNameList", "FactoryDefaults");
    else if (!strcmp(a, "SelectPreset")) { P.volume = 100; P.mute = 0; changed(D_RC); }
    else if (!strcmp(a, "SetVolume")) {
        long n;
        if (!(v = arg(body, "DesiredVolume"))) return 402;
        n = strtol(v, &e, 10);
        if (e == v || n < 0 || n > 100) err = 601;
        else if (P.volume != n) { P.volume = (int)n; volume_keep(); changed(D_RC); }
        free(v);
    } else if (!strcmp(a, "SetMute")) {
        if (!(v = arg(body, "DesiredMute"))) return 402;
        P.mute = *v == '1' || !strcasecmp(v, "true") || !strcasecmp(v, "yes");
        free(v);
        changed(D_RC);
    } else return 401;
    return err;
}

static int cm(const char *a, struct buf *r)
{
    if (!strcmp(a, "GetProtocolInfo")) { out(r, "Source", ""); out(r, "Sink", SINK); }
    else if (!strcmp(a, "GetCurrentConnectionIDs")) out(r, "ConnectionIDs", "0");
    else if (!strcmp(a, "GetCurrentConnectionInfo")) {
        out(r, "RcsID", "0");
        out(r, "AVTransportID", "0");
        out(r, "ProtocolInfo", "");
        out(r, "PeerConnectionManager", "");
        out(r, "PeerConnectionID", "-1");
        out(r, "Direction", "Input");
        out(r, "Status", "OK");
    } else return 401;
    return 0;
}

/* ---- events ---------------------------------------------------------------------------------------------------------- */
static struct sub {
    int used, service, fresh, fails;
    char sid[64], path[512];
    struct sockaddr_in to;
    double until;
    unsigned seq;
} subs[SUBS];

static int fresh;                       /* somebody subscribed and is to be told how things are */

static void val(struct buf *b, const char *tag, const char *v)
{
    putf(b, "<%s val=\"", tag);
    esc(b, v ? v : "");
    puts_(b, "\"/>");
}

static void last_change(struct buf *b, int service)
{
    struct buf x = { 0 };
    char t[32];
    if (service == 0) {
        puts_(&x, "<Event xmlns=\"urn:schemas-upnp-org:metadata-1-0/AVT/\"><InstanceID val=\"0\">");
        val(&x, "TransportState", state_name[P.state]);
        val(&x, "TransportStatus", P.failed ? "ERROR_OCCURRED" : "OK");
        val(&x, "TransportPlaySpeed", "1");
        val(&x, "CurrentPlayMode", "NORMAL");
        val(&x, "NumberOfTracks", P.cur.uri ? "1" : "0");
        val(&x, "CurrentTrack", P.cur.uri ? "1" : "0");
        val(&x, "CurrentTrackDuration", clock_text(P.cur.secs, t));
        val(&x, "CurrentMediaDuration", t);
        val(&x, "AVTransportURI", P.cur.uri);
        val(&x, "AVTransportURIMetaData", P.cur.meta);
        val(&x, "CurrentTrackURI", P.cur.uri);
        val(&x, "CurrentTrackMetaData", P.cur.meta);
        val(&x, "NextAVTransportURI", P.nxt.uri);
        val(&x, "NextAVTransportURIMetaData", P.nxt.meta);
        val(&x, "CurrentTransportActions", actions_now());
    } else {
        puts_(&x, "<Event xmlns=\"urn:schemas-upnp-org:metadata-1-0/RCS/\"><InstanceID val=\"0\">");
        putf(&x, "<Volume channel=\"Master\" val=\"%d\"/><Mute channel=\"Master\" val=\"%d\"/>", P.volume, P.mute);
        val(&x, "PresetNameList", "FactoryDefaults");
    }
    puts_(&x, "</InstanceID></Event>");
    out(b, "LastChange", x.p);
    free(x.p);
}

/* a socket to `to` within ms, and no wait on it longer than that */
static int reach(const struct sockaddr_in *to, int ms)
{
    struct timeval tv = { ms / 1000, ms % 1000 * 1000 };
    struct pollfd p;
    int err = 0;
    socklen_t n = sizeof err;
    p.fd = socket(AF_INET, SOCK_STREAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    p.events = POLLOUT;
    if (p.fd < 0) return -1;
    if (connect(p.fd, (const struct sockaddr *)to, sizeof *to) &&
        (errno != EINPROGRESS || poll(&p, 1, ms) != 1 || getsockopt(p.fd, SOL_SOCKET, SO_ERROR, &err, &n) || err)) {
        close(p.fd);
        return -1;
    }
    fcntl(p.fd, F_SETFL, 0);
    setsockopt(p.fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
    setsockopt(p.fd, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
    return p.fd;
}

static int send_all(int fd, const char *p, size_t n)
{
    while (n) {
        ssize_t k = send(fd, p, n, MSG_NOSIGNAL);
        if (k <= 0) return 0;
        p += k;
        n -= (size_t)k;
    }
    return 1;
}

static void *events(void *u)
{
    (void)u;
    for (;; nap(200)) {                 /* at once, then the standard's own pace: five a second at most */
        int i, what;
        LOCK();
        while (!dirty && !fresh) pthread_cond_wait(&C, &M);
        fresh = 0;
        what = dirty;
        dirty = 0;
        for (i = 0; i < SUBS; i++) {
            struct sub *s = &subs[i], to;
            struct buf b = { 0 }, h = { 0 };
            char ip[32], ans[64];
            int fd, ok = 0;
            if (!s->used) continue;
            if (now() > s->until) { s->used = 0; continue; }
            if (!s->fresh && !(s->service == 0 && (what & D_AVT)) && !(s->service == 1 && (what & D_RC))) continue;
            puts_(&b, "<?xml version=\"1.0\"?>\n<e:propertyset xmlns:e=\"urn:schemas-upnp-org:event-1-0\">");
            puts_(&b, "<e:property>");
            if (s->service < 2) last_change(&b, s->service);
            else {
                out(&b, "SourceProtocolInfo", "");
                puts_(&b, "</e:property><e:property>");
                out(&b, "SinkProtocolInfo", SINK);
                puts_(&b, "</e:property><e:property>");
                out(&b, "CurrentConnectionIDs", "0");
            }
            puts_(&b, "</e:property></e:propertyset>\n");
            s->fresh = 0;
            to = *s;
            s->seq = s->seq == 0xffffffffu ? 1 : s->seq + 1;
            UNLOCK();
            inet_ntop(AF_INET, &to.to.sin_addr, ip, sizeof ip);
            putf(&h, "NOTIFY %s HTTP/1.1\r\n", to.path);
            putf(&h, "HOST: %s:%d\r\nCONTENT-TYPE: text/xml; charset=\"utf-8\"\r\nNT: upnp:event\r\nNTS: upnp:propchange\r\n"
                     "SID: %s\r\nSEQ: %u\r\nCONTENT-LENGTH: %zu\r\nCONNECTION: close\r\n\r\n",
                 ip, ntohs(to.to.sin_port), to.sid, to.seq, b.n);
            if ((fd = reach(&to.to, 1500)) >= 0) {
                ok = send_all(fd, h.p, h.n) && send_all(fd, b.p, b.n);
                if (ok && recv(fd, ans, sizeof ans, 0) < 0) { }
                close(fd);
            }
            free(b.p);
            free(h.p);
            LOCK();
            if (s->used && !strcmp(s->sid, to.sid)) {
                s->fails = ok ? 0 : s->fails + 1;
                if (s->fails >= 3) { s->used = 0; say("no longer there: %s", s->sid); }
            }
        }
        UNLOCK();
    }
    return 0;
}

/* ---- the web server --------------------------------------------------------------------------------------------------- */
struct req {
    int fd;
    struct sockaddr_in from;
    char head[HEAD_MAX + 1], method[16], path[256];
    char *body;
};

/* a header's value, into v; 0 when it is not there */
static int header(const struct req *q, const char *key, char *v, size_t room)
{
    size_t n = strlen(key);
    const char *p = q->head, *e;
    while ((p = strchr(p, '\n'))) {
        p++;
        if (strncasecmp(p, key, n) || p[n] != ':') continue;
        p += n + 1;
        while (*p == ' ' || *p == '\t') p++;
        e = p + strcspn(p, "\r\n");
        while (e > p && (e[-1] == ' ' || e[-1] == '\t')) e--;
        if ((size_t)(e - p) >= room) return 0;
        memcpy(v, p, (size_t)(e - p));
        v[e - p] = 0;
        return 1;
    }
    return 0;
}

static void answer(struct req *q, int code, const char *why, const char *extra, const char *body, size_t n)
{
    struct buf b = { 0 };
    char date[64];
    time_t t = time(0);
    struct tm tm;
    strftime(date, sizeof date, "%a, %d %b %Y %H:%M:%S GMT", gmtime_r(&t, &tm));
    putf(&b, "HTTP/1.1 %d %s\r\nDATE: %s\r\nSERVER: Linux UPnP/1.0 PAD-Speaker/1.0\r\nEXT:\r\n%sCONTENT-LENGTH: %zu\r\nCONNECTION: close\r\n",
         code, why, date, extra ? extra : "", n);
    if (n) puts_(&b, "CONTENT-TYPE: text/xml; charset=\"utf-8\"\r\n");
    puts_(&b, "\r\n");
    if (n && strcmp(q->method, "HEAD")) put(&b, body, n);
    send_all(q->fd, b.p, b.n);
    free(b.p);
}

static int which(const char *path, const char *tail)
{
    char t[64];
    int i;
    for (i = 0; i < NSV; i++) {
        snprintf(t, sizeof t, "/%s%s", SV[i].id, tail);
        if (!strcmp(path, t)) return i;
    }
    return -1;
}

static void control(struct req *q, int sv)
{
    char act[256], *a, *e;
    struct buf r = { 0 }, b = { 0 };
    int err;
    if (!header(q, "SOAPACTION", act, sizeof act)) { answer(q, 403, "Forbidden", 0, 0, 0); return; }
    a = strrchr(act, '#');
    a = a ? a + 1 : act;
    if ((e = strpbrk(a, "\" "))) *e = 0;
    if (!*a || strspn(a, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz") != strlen(a)) { answer(q, 400, "Bad Request", 0, 0, 0); return; }
    LOCK();
    err = sv == 0 ? avt(a, q->body, &r) : sv == 1 ? rc(a, q->body, &r) : cm(a, &r);
    UNLOCK();
    if (err || strncmp(a, "Get", 3)) say("%s: %d", a, err);
    puts_(&b, "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n<s:Envelope xmlns:s=\"http://schemas.xmlsoap.org/soap/envelope/\" "
              "s:encodingStyle=\"http://schemas.xmlsoap.org/soap/encoding/\"><s:Body>");
    if (err) {
        const char *w = err == 401 ? "Invalid Action" : err == 402 ? "Invalid Args" : err == 601 ? "Argument Value Out of Range" :
                        err == 701 ? "Transition not available" : err == 705 ? "Transport is locked" :
                        err == 710 ? "Seek mode not supported" : err == 711 ? "Illegal seek target" : "Resource not found";
        putf(&b, "<s:Fault><faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring><detail><UPnPError "
                 "xmlns=\"urn:schemas-upnp-org:control-1-0\"><errorCode>%d</errorCode><errorDescription>%s</errorDescription>"
                 "</UPnPError></detail></s:Fault>", err, w);
    } else {
        putf(&b, "<u:%sResponse xmlns:u=\"%s\">", a, SV[sv].type);
        if (r.p) put(&b, r.p, r.n);
        putf(&b, "</u:%sResponse>", a);
    }
    puts_(&b, "</s:Body></s:Envelope>\n");
    answer(q, err ? 500 : 200, err ? "Internal Server Error" : "OK", 0, b.p, b.n);
    free(r.p);
    free(b.p);
}

static void subscribe(struct req *q, int sv)
{
    char sid[64] = "", cb[1024], t[64], extra[160];
    unsigned secs = 1800, a[4], po = 80;
    struct sub *s = 0;
    int i, n = 0;
    if (header(q, "TIMEOUT", t, sizeof t) && !strncasecmp(t, "Second-", 7) && atoi(t + 7) > 0) secs = (unsigned)atoi(t + 7);
    if (secs < 60) secs = 60;
    if (secs > 1800) secs = 1800;
    if (header(q, "SID", sid, sizeof sid)) {
        LOCK();
        for (i = 0; i < SUBS; i++) if (subs[i].used && subs[i].service == sv && !strcmp(subs[i].sid, sid)) s = &subs[i];
        if (s) s->until = now() + secs;
        UNLOCK();
    } else {
        struct sockaddr_in to = { .sin_family = AF_INET };
        const char *p, *path;
        char ip[32];
        uint32_t r[4] = { 0 };
        int fd;
        if (!header(q, "CALLBACK", cb, sizeof cb) || !header(q, "NT", t, sizeof t) || strcmp(t, "upnp:event")) goto no;
        for (p = cb; (p = strchr(p, '<')); p++) {       /* only back to whoever is asking */
            po = 80;
            n = 0;
            if (sscanf(p, "<http://%3u.%3u.%3u.%3u%n", &a[0], &a[1], &a[2], &a[3], &n) != 4 || !n) continue;
            snprintf(ip, sizeof ip, "%u.%u.%u.%u", a[0], a[1], a[2], a[3]);
            path = p + n;
            if (*path == ':') { char *e; po = (unsigned)strtoul(path + 1, &e, 10); path = e; }
            if (inet_pton(AF_INET, ip, &to.sin_addr) == 1 && to.sin_addr.s_addr == q->from.sin_addr.s_addr &&
                po && po < 65536 && (*path == '/' || *path == '>') && strchr(path, '>')) break;
        }
        if (!p) goto no;
        n = (int)strcspn(path, "> \t");
        to.sin_port = htons((uint16_t)po);
        if ((fd = open("/dev/urandom", O_RDONLY | O_CLOEXEC)) >= 0) { if (read(fd, r, sizeof r) < 0) { } close(fd); }
        snprintf(sid, sizeof sid, "uuid:%08x-%04x-4%03x-8%03x-%08x%04x", r[0], r[1] & 0xffff, r[1] >> 20, r[2] & 0xfff, r[3], r[2] >> 16);
        LOCK();
        for (i = 0; i < SUBS && !s; i++) if (!subs[i].used || now() > subs[i].until) s = &subs[i];
        if (s && n < (int)sizeof s->path) {
            memset(s, 0, sizeof *s);
            s->used = s->fresh = fresh = 1;
            pthread_cond_broadcast(&C);
            s->service = sv;
            s->to = to;
            s->until = now() + secs;
            strcpy(s->sid, sid);
            if (n) { memcpy(s->path, path, (size_t)n); s->path[n] = 0; } else strcpy(s->path, "/");
        } else s = 0;
        UNLOCK();
    }
    if (!s) goto no;
    snprintf(extra, sizeof extra, "SID: %s\r\nTIMEOUT: Second-%u\r\n", sid, secs);
    answer(q, 200, "OK", extra, 0, 0);
    return;
no:
    answer(q, 412, "Precondition Failed", 0, 0, 0);
}

static void unsubscribe(struct req *q, int sv)
{
    char sid[64];
    int i, ok = 0;
    if (header(q, "SID", sid, sizeof sid)) {
        LOCK();
        for (i = 0; i < SUBS; i++) if (subs[i].used && subs[i].service == sv && !strcmp(subs[i].sid, sid)) { subs[i].used = 0; ok = 1; }
        UNLOCK();
    }
    answer(q, ok ? 200 : 412, ok ? "OK" : "Precondition Failed", 0, 0, 0);
}

/* within `until`, one more piece; 0 when it is over */
static ssize_t more(int fd, char *p, size_t n, double until)
{
    struct pollfd f = { fd, POLLIN, 0 };
    double left = until - now();
    if (left <= 0 || poll(&f, 1, (int)(left * 1000) + 1) != 1) return 0;
    return recv(fd, p, n, 0);
}

static int conns;
static void *serve(void *u)
{
    struct req *q = u;
    double until = now() + 6;
    size_t n = 0, have, want = 0;
    char v[256], *end = 0;
    int i;
    while (!end) {
        ssize_t k = n < HEAD_MAX ? more(q->fd, q->head + n, HEAD_MAX - n, until) : 0;
        if (k <= 0) goto done;
        n += (size_t)k;
        q->head[n] = 0;
        if (strlen(q->head) != n) goto done;            /* a zero byte: not a request */
        end = strstr(q->head, "\r\n\r\n");
    }
    have = n - (size_t)(end + 4 - q->head);
    if (header(q, "CONTENT-LENGTH", v, sizeof v)) want = strtoul(v, 0, 10);
    if (want > BODY_MAX) { answer(q, 413, "Too Large", 0, 0, 0); goto done; }
    if (!(q->body = calloc(1, want + 1))) goto done;
    memcpy(q->body, end + 4, have < want ? have : want);
    end[2] = 0;
    if (header(q, "TRANSFER-ENCODING", v, sizeof v) && strcasecmp(v, "identity")) { answer(q, 411, "Length Required", 0, 0, 0); goto done; }
    if (have < want && header(q, "EXPECT", v, sizeof v)) send_all(q->fd, "HTTP/1.1 100 Continue\r\n\r\n", 25);
    while (have < want) {
        ssize_t k = more(q->fd, q->body + have, want - have, until);
        if (k <= 0) goto done;
        have += (size_t)k;
    }
    if (sscanf(q->head, "%15[A-Z-] %255[^ \r\n] HTTP/1.%d", q->method, q->path, &i) != 3) { answer(q, 400, "Bad Request", 0, 0, 0); goto done; }
    if (!strncmp(q->path, "http://", 7)) { char *p = strchr(q->path + 7, '/'); memmove(q->path, p ? p : "/", strlen(p ? p : "/") + 1); }
    /* a page in a browser, even one whose own name points here, gets nothing */
    if ((header(q, "HOST", v, sizeof v) && v[strspn(v, "0123456789.:")]) || header(q, "ORIGIN", v, sizeof v)) {
        answer(q, 403, "Forbidden", 0, 0, 0);
        goto done;
    }
    if (!strcmp(q->method, "GET") || !strcmp(q->method, "HEAD")) {
        struct buf b = { 0 };
        if (!strcmp(q->path, "/") || !strcmp(q->path, "/device.xml")) device(&b);
        else if ((i = which(q->path, ".xml")) >= 0) scpd(&b, &SV[i]);
        if (b.p) answer(q, 200, "OK", 0, b.p, b.n);
        else answer(q, 404, "Not Found", 0, 0, 0);
        free(b.p);
    } else if (!strcmp(q->method, "POST") && (i = which(q->path, "/control")) >= 0) control(q, i);
    else if (!strcmp(q->method, "SUBSCRIBE") && (i = which(q->path, "/event")) >= 0) subscribe(q, i);
    else if (!strcmp(q->method, "UNSUBSCRIBE") && (i = which(q->path, "/event")) >= 0) unsubscribe(q, i);
    else answer(q, 405, "Method Not Allowed", 0, 0, 0);
done:
    shutdown(q->fd, SHUT_WR);
    close(q->fd);
    free(q->body);
    free(q);
    LOCK();
    conns--;
    UNLOCK();
    return 0;
}

static int http_fd;
static pthread_attr_t small;
static void *http(void *u)
{
    (void)u;
    for (;;) {
        struct req *q = calloc(1, sizeof *q);
        socklen_t n = sizeof q->from;
        struct timeval tv = { 5, 0 };
        pthread_t t;
        int ok;
        if (!q) abort();
        q->fd = accept4(http_fd, (struct sockaddr *)&q->from, &n, SOCK_CLOEXEC);
        if (q->fd < 0) { free(q); nap(50); continue; }
        setsockopt(q->fd, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof tv);
        LOCK();
        ok = conns < CONNS;
        conns += ok;
        UNLOCK();
        if (ok && !pthread_create(&t, &small, serve, q)) continue;
        if (ok) { LOCK(); conns--; UNLOCK(); }
        close(q->fd);
        free(q);
    }
    return 0;
}

/* ---- being found ------------------------------------------------------------------------------------------------------ */
#define NIF 8
static struct net { int index; struct in_addr ip, mask; } nets[NIF];
static int nnets, ssdp_fd = -1;

static void networks(void)
{
    struct ifaddrs *all, *i;
    unsigned char mac[6] = { 0 };
    int best = 0;
    if (getifaddrs(&all)) return;
    for (i = all; i; i = i->ifa_next) {
        if (!i->ifa_addr || (i->ifa_flags & IFF_LOOPBACK)) continue;
        if (i->ifa_addr->sa_family == AF_INET && i->ifa_netmask && (i->ifa_flags & IFF_UP) && nnets < NIF) {
            nets[nnets].index = (int)if_nametoindex(i->ifa_name);
            nets[nnets].ip = ((struct sockaddr_in *)i->ifa_addr)->sin_addr;
            nets[nnets++].mask = ((struct sockaddr_in *)i->ifa_netmask)->sin_addr;
        } else if (i->ifa_addr->sa_family == AF_PACKET) {
            struct sockaddr_ll *l = (struct sockaddr_ll *)i->ifa_addr;
            static const unsigned char none[6];
            if (l->sll_halen == 6 && memcmp(l->sll_addr, none, 6) && (!best || l->sll_ifindex < best)) {
                best = l->sll_ifindex;
                memcpy(mac, l->sll_addr, 6);
            }
        }
    }
    freeifaddrs(all);
    /* the same one every time, and another machine's another: a phone keeps them apart by it */
    snprintf(uuid, sizeof uuid, "50414453-7065-5b6b-8572-%02x%02x%02x%02x%02x%02x", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

/* the i-th thing it is found as: the root, its id, the kind of device, the services; 0 past the last */
static int target(int i, char *nt, char *usn, size_t room)
{
    const char *t = i == 0 ? "upnp:rootdevice" : i == 2 ? T_DEV : i >= 3 && i < 3 + NSV ? SV[i - 3].type : 0;
    if (i == 1) {
        snprintf(nt, room, "uuid:%s", uuid);
        snprintf(usn, room, "uuid:%s", uuid);
        return 1;
    }
    if (!t) return 0;
    snprintf(nt, room, "%s", t);
    snprintf(usn, room, "uuid:%s::%s", uuid, t);
    return 1;
}

static void tell(int alive)
{
    struct sockaddr_in to = { .sin_family = AF_INET, .sin_port = htons(1900) };
    char nt[128], usn[192], ip[32], m[768];
    int i, k, n;
    inet_pton(AF_INET, "239.255.255.250", &to.sin_addr);
    for (k = 0; k < nnets; k++) {
        struct ip_mreqn via = { .imr_address = nets[k].ip, .imr_ifindex = nets[k].index };
        setsockopt(ssdp_fd, IPPROTO_IP, IP_MULTICAST_IF, &via, sizeof via);
        inet_ntop(AF_INET, &nets[k].ip, ip, sizeof ip);
        for (i = 0; target(i, nt, usn, sizeof nt); i++) {
            n = snprintf(m, sizeof m, "NOTIFY * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n");
            if (alive) n += snprintf(m + n, sizeof m - (size_t)n, "CACHE-CONTROL: max-age=1800\r\nLOCATION: http://%s:%d/device.xml\r\n"
                                     "SERVER: Linux UPnP/1.0 PAD-Speaker/1.0\r\n", ip, port);
            n += snprintf(m + n, sizeof m - (size_t)n, "NT: %s\r\nNTS: ssdp:%s\r\nUSN: %s\r\n\r\n", nt, alive ? "alive" : "byebye", usn);
            sendto(ssdp_fd, m, (size_t)n, MSG_DONTWAIT, (struct sockaddr *)&to, sizeof to);
        }
    }
}

static void *ssdp(void *u)
{
    double next = 0;
    int told = 0;
    (void)u;
    for (;;) {
        static struct req q;                            /* only its head is used */
        struct pollfd p = { ssdp_fd, POLLIN, 0 };
        struct sockaddr_in from;
        struct iovec v = { q.head, 2048 };
        char ctl[256], st[128], t[128], usn[192], ip[32], m[768];
        struct msghdr h = { .msg_name = &from, .msg_namelen = sizeof from, .msg_iov = &v, .msg_iovlen = 1, .msg_control = ctl,
                            .msg_controllen = sizeof ctl };
        struct cmsghdr *c;
        int i, k, n, via = 0;
        ssize_t r;
        if (now() >= next) {                            /* three times soon, for the one that is lost; then every five minutes */
            tell(1);
            next = now() + (++told < 3 ? 1 : 300);
        }
        if (poll(&p, 1, (int)((next - now()) * 1000) + 1) != 1) continue;
        r = recvmsg(ssdp_fd, &h, MSG_DONTWAIT);
        if (r <= 0) { nap(5); continue; }
        q.head[r] = 0;
        if (strncmp(q.head, "M-SEARCH * HTTP/1.", 18) || !header(&q, "MAN", t, sizeof t) || !strstr(t, "ssdp:discover") ||
            !header(&q, "ST", st, sizeof st)) continue;
        for (c = CMSG_FIRSTHDR(&h); c; c = CMSG_NXTHDR(&h, c))
            if (c->cmsg_level == IPPROTO_IP && c->cmsg_type == IP_PKTINFO) via = ((struct in_pktinfo *)CMSG_DATA(c))->ipi_ifindex;
        for (k = 0; k < nnets; k++)                     /* a neighbour, by the network it came in on */
            if (nets[k].index == via && !((from.sin_addr.s_addr ^ nets[k].ip.s_addr) & nets[k].mask.s_addr)) break;
        if (k == nnets) continue;
        inet_ntop(AF_INET, &nets[k].ip, ip, sizeof ip);
        for (i = 0; target(i, t, usn, sizeof t); i++) {
            if (strcmp(st, "ssdp:all") && strcmp(st, t)) continue;
            n = snprintf(m, sizeof m, "HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=1800\r\nEXT:\r\nLOCATION: http://%s:%d/device.xml\r\n"
                         "SERVER: Linux UPnP/1.0 PAD-Speaker/1.0\r\nST: %s\r\nUSN: %s\r\n\r\n", ip, port, t, usn);
            sendto(ssdp_fd, m, (size_t)n, MSG_DONTWAIT, (struct sockaddr *)&from, sizeof from);
        }
    }
    return 0;
}

static int listen_all(void)
{
    struct sockaddr_in a = { .sin_family = AF_INET };
    unsigned char ttl = 4, loop = 1;
    int one = 1, i;
    http_fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    setsockopt(http_fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    for (i = 0; i < 20; i++, port++) {
        a.sin_port = htons((uint16_t)port);
        if (!bind(http_fd, (struct sockaddr *)&a, sizeof a) && !listen(http_fd, 16)) break;
    }
    if (i == 20) return 0;
    ssdp_fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    setsockopt(ssdp_fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    setsockopt(ssdp_fd, IPPROTO_IP, IP_PKTINFO, &one, sizeof one);
    setsockopt(ssdp_fd, IPPROTO_IP, IP_MULTICAST_TTL, &ttl, 1);
    setsockopt(ssdp_fd, IPPROTO_IP, IP_MULTICAST_LOOP, &loop, 1);
    a.sin_port = htons(1900);
    if (bind(ssdp_fd, (struct sockaddr *)&a, sizeof a)) return 0;
    for (i = 0; i < nnets; i++) {
        struct ip_mreqn m = { .imr_address = nets[i].ip, .imr_ifindex = nets[i].index };
        inet_pton(AF_INET, "239.255.255.250", &m.imr_multiaddr);
        setsockopt(ssdp_fd, IPPROTO_IP, IP_ADD_MEMBERSHIP, &m, sizeof m);
    }
    return nnets > 0;
}

int main(int argc, char **argv)
{
    void *(*const jobs[])(void *) = { ssdp, http, events, decoder, writer };
    struct rlimit mem = { 256u << 20, 256u << 20 };
    pthread_attr_t big;
    pthread_t t;
    sigset_t set;
    int c;
    unsigned i;
    while ((c = getopt(argc, argv, "a:p:v")) != -1) {
        if (c == 'a') name_ = optarg;
        else if (c == 'p') port = atoi(optarg);
        else if (c == 'v') verbose = 1;
        else return 2;
    }
    if (!name_ || optind != argc - 1) { fprintf(stderr, "dlna-speaker -a <name> [-p <port>] [-v] -- <fifo>\n"); return 2; }
    fifo = argv[optind];
    snprintf(volfile, sizeof volfile, "%s.volume", fifo);
    /* it listens to the whole network and needs none of root's rights, so it gives them up first */
    if (geteuid() == 0 && (setgroups(0, 0) || setgid(65534) || setuid(65534) || setuid(0) == 0)) {
        fprintf(stderr, "could not give up root\n");
        return 1;
    }
    prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0);
#ifndef __SANITIZE_ADDRESS__
    setrlimit(RLIMIT_AS, &mem);
#endif
    (void)mem;
    av_log_set_level(AV_LOG_QUIET);
    av_max_alloc(32u << 20);
    avformat_network_init();
    volume_back();
    networks();
    if (!listen_all()) { fprintf(stderr, "no network to listen on\n"); return 1; }
    say("%s: http port %d, uuid %s", name_, port, uuid);
    sigemptyset(&set);
    sigaddset(&set, SIGTERM);
    sigaddset(&set, SIGINT);
    sigaddset(&set, SIGHUP);
    pthread_sigmask(SIG_BLOCK, &set, 0);                /* before the threads: they have it too */
    signal(SIGPIPE, SIG_IGN);
    pthread_attr_init(&big);
    pthread_attr_setstacksize(&big, 1 << 20);           /* musl's own 128 KB is too little for a decoder */
    pthread_attr_init(&small);
    pthread_attr_setstacksize(&small, 256 << 10);
    pthread_attr_setdetachstate(&small, PTHREAD_CREATE_DETACHED);
    for (i = 0; i < sizeof jobs / sizeof jobs[0]; i++) if (pthread_create(&t, &big, jobs[i], 0)) return 1;
    sigwait(&set, &c);
    tell(0);
    tell(0);
    _exit(0);
}
