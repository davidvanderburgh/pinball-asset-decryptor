/* s3alsa.c - the Spike 3 game's sound cards, faked (PAD-1090, stage 4).
 *
 * LD_PRELOAD (aarch64) into the card's own game, beside s3kms.so. Under
 * qemu-user in the chroot there is no ALSA card, so snd_pcm_open fails, the
 * game keeps the NULL handle and asserts in snd_pcm_prepare (pcm.c:1239) a
 * few seconds into the boot. The game imports 18 PCM calls and no mixer
 * (pokemon_le 0.82.0); those are answered here, for every card name it asks
 * for, with a card that accepts whatever format it sets.
 *
 * snd_pcm_writei is PACED to the wall clock, as a real card's DMA would pace
 * it: a blocking write waits until no more than one buffer is queued ahead,
 * a non-blocking one answers -EAGAIN instead. Without that the audio thread
 * would spin as fast as qemu can run it and starve the game.
 *
 * The samples are dropped: rig runs are muted. PAD_S3_AUDIO_OUT=<path> writes
 * each card's raw PCM to <path>.<card> for a listen afterwards.
 *
 * LIVE: PAD_S3_AUDIO_PLAY=<fifo> sends the first card's PCM to a player
 * (Spike 2's playaudio.sh, started by s3run.sh when PAD_S3_AUDIO=1), and
 * PAD_S3_AUDIO_FMT=<file> gets "rate channels" when the card is configured -
 * long before the first frame, because the player must know the rate before
 * it opens the fifo. As on Spike 2 (alsastub.c) the fifo is opened and
 * written NON-BLOCKING and a full or reader-less fifo DROPS: nothing the
 * player does can stall the game. The open is retried about once a second
 * of audio, as the player may start after the game's first frames.
 * [s3alsa] lines go to stderr.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

struct params { unsigned rate, channels; int format, access;
                unsigned long period, buffer; };

struct pcm {
    char name[64];
    struct params p;
    int nonblock, fd;
    double t0;                    /* wall time of the first frame since prepare */
    unsigned long long frames;    /* frames written since then */
};

/* the live player: one card plays (the first configured), others are only
 * paced; several cards interleaved into one stream would be noise */
static struct pcm *play_card;
static int play_fd = -1;
static unsigned long long play_next_try, play_written, play_dropped;

/* PAD-1560: the game's volume, set on the speaker amp (s3dev.so's
 * pad_s3_amp_gain_q16, Q16, 65536 = full level). Weak: without s3dev.so (the
 * old kernel-device path) the speakers play at full level as before. Only
 * the speakers get it; PAD_S3_AUDIO_OUT stays the game's own full-level PCM. */
extern int pad_s3_amp_gain_q16 __attribute__((weak));

static const void *at_game_volume(const struct pcm *c, const void *buf, unsigned long bytes)
{
    static short *tmp;
    static unsigned long cap;
    const short *in = buf;
    unsigned long i, n = bytes / 2;
    int q = &pad_s3_amp_gain_q16 ? pad_s3_amp_gain_q16 : 65536;
    if (q >= 65536 || c->p.format != 2)            /* S16_LE only: what the player reads */
        return buf;
    if (cap < n) {
        short *t = realloc(tmp, n * sizeof *tmp);
        if (!t)
            return buf;
        tmp = t;
        cap = n;
    }
    for (i = 0; i < n; i++)
        tmp[i] = (short)(((long long)in[i] * q + 32768) >> 16);   /* nearest */
    return tmp;
}

static void play_write(struct pcm *c, const void *buf, unsigned long bytes)
{
    const char *path = getenv("PAD_S3_AUDIO_PLAY");
    long n;
    if (!path || !*path || c != play_card)
        return;
    if (play_fd < 0) {
        if (c->frames < play_next_try)
            return;
        play_next_try = c->frames + c->p.rate;      /* about once a second */
        play_fd = open(path, O_WRONLY | O_NONBLOCK);
        if (play_fd < 0) {
            static int said;
            if (!said++)
                fprintf(stderr, "[s3alsa] no player on %s yet (%s), retrying\n",
                        path, strerror(errno));
            return;
        }
        fcntl(play_fd, F_SETPIPE_SZ, 256 << 10);
        fprintf(stderr, "[s3alsa] playing '%s' to %s (%u Hz x %u ch)\n",
                c->name, path, c->p.rate, c->p.channels);
    }
    {   /* a player that dies leaves a fifo with no reader: the write raises
         * SIGPIPE, whose default action would kill THE GAME. Blocked in this
         * thread for the write and swallowed if raised: EPIPE closes ours. */
        sigset_t pipe_set, old;
        struct timespec zero = { 0, 0 };
        sigemptyset(&pipe_set);
        sigaddset(&pipe_set, SIGPIPE);
        sigprocmask(SIG_BLOCK, &pipe_set, &old);
        n = write(play_fd, at_game_volume(c, buf, bytes), bytes);
        if (n < 0 && errno == EPIPE)
            sigtimedwait(&pipe_set, NULL, &zero);
        sigprocmask(SIG_SETMASK, &old, NULL);
    }
    if (n < 0 && errno == EPIPE) {                  /* the player went away */
        close(play_fd);
        play_fd = -1;
        return;
    }
    if (n > 0)
        play_written += (unsigned long long)n;
    if (n < (long)bytes)
        play_dropped += bytes - (n > 0 ? (unsigned long)n : 0);
}

static void note_format(struct pcm *c)
{
    const char *fmt = getenv("PAD_S3_AUDIO_FMT");
    char line[64];
    int fd, n;
    if (play_card && play_card != c)
        return;
    play_card = c;
    if (!fmt || !*fmt)
        return;
    fd = open(fmt, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0)
        return;
    n = snprintf(line, sizeof(line), "%u %u\n", c->p.rate, c->p.channels);
    (void)!write(fd, line, n);
    close(fd);
}

static double wall(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

/* bytes per sample for the formats a game would set (snd_pcm_format_t) */
static int sample_bytes(int f)
{
    switch (f) {
    case 0: case 1: return 1;                    /* S8, U8 */
    case 2: case 3: case 4: case 5: return 2;    /* S16/U16 LE/BE */
    default: return 4;                           /* S24/S32/FLOAT */
    }
}

static void defaults(struct params *p)
{
    p->rate = 48000; p->channels = 2; p->format = 2; p->access = 3;
    p->period = 1024; p->buffer = 4096;
}

int snd_pcm_open(void **pcmp, const char *name, int stream, int mode)
{
    struct pcm *c = calloc(1, sizeof(*c));
    const char *out = getenv("PAD_S3_AUDIO_OUT");
    if (!c)
        return -ENOMEM;
    snprintf(c->name, sizeof(c->name), "%s", name ? name : "default");
    defaults(&c->p);
    c->nonblock = (mode & 1) != 0;    /* SND_PCM_NONBLOCK */
    c->fd = -1;
    if (out && *out) {
        char path[512];
        snprintf(path, sizeof(path), "%s.%s", out, c->name);
        c->fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    }
    fprintf(stderr, "[s3alsa] open '%s' stream %d mode %d\n", c->name, stream, mode);
    *pcmp = c;
    return 0;
}

int snd_pcm_close(void *pcm)
{
    struct pcm *c = pcm;
    if (c) {
        if (c->fd >= 0)
            close(c->fd);
        if (c == play_card) {
            if (play_fd >= 0)
                fprintf(stderr, "[s3alsa] '%s' closed: %llu bytes played, %llu dropped\n",
                        c->name, play_written, play_dropped);
            play_card = NULL;
        }
        free(c);
    }
    return 0;
}

int snd_pcm_prepare(void *pcm)
{
    struct pcm *c = pcm;
    if (!c)
        return -EBADFD;
    c->frames = 0;
    c->t0 = 0;
    return 0;
}

int snd_pcm_drain(void *pcm) { (void)pcm; return 0; }

int snd_pcm_nonblock(void *pcm, int on)
{
    struct pcm *c = pcm;
    if (c)
        c->nonblock = on != 0;
    return 0;
}

/* hw params: a struct of ours, copied into the pcm by snd_pcm_hw_params */
unsigned long snd_pcm_hw_params_sizeof(void) { return sizeof(struct params) + 64; }

int snd_pcm_hw_params_any(void *pcm, void *p)
{
    (void)pcm;
    defaults(p);
    return 0;
}

int snd_pcm_hw_params(void *pcm, void *p)
{
    struct pcm *c = pcm;
    if (!c)
        return -EBADFD;
    c->p = *(struct params *)p;
    fprintf(stderr, "[s3alsa] '%s': %u Hz, %u ch, format %d, period %lu, buffer %lu\n",
            c->name, c->p.rate, c->p.channels, c->p.format, c->p.period, c->p.buffer);
    if (c->p.format == 2)               /* S16_LE: what the player plays */
        note_format(c);
    return 0;
}

int snd_pcm_hw_params_set_access(void *pcm, void *p, int a)
{ (void)pcm; ((struct params *)p)->access = a; return 0; }
int snd_pcm_hw_params_set_format(void *pcm, void *p, int f)
{ (void)pcm; ((struct params *)p)->format = f; return 0; }
int snd_pcm_hw_params_set_channels(void *pcm, void *p, unsigned ch)
{ (void)pcm; ((struct params *)p)->channels = ch ? ch : 2; return 0; }
int snd_pcm_hw_params_set_rate(void *pcm, void *p, unsigned r, int dir)
{ (void)pcm; (void)dir; ((struct params *)p)->rate = r ? r : 48000; return 0; }

int snd_pcm_hw_params_set_rate_near(void *pcm, void *p, unsigned *r, int *dir)
{
    (void)pcm;
    if (r && *r)
        ((struct params *)p)->rate = *r;
    if (dir)
        *dir = 0;
    return 0;
}

int snd_pcm_hw_params_set_period_size(void *pcm, void *p, unsigned long s, int dir)
{ (void)pcm; (void)dir; if (s) ((struct params *)p)->period = s; return 0; }
int snd_pcm_hw_params_set_buffer_size(void *pcm, void *p, unsigned long s)
{ (void)pcm; if (s) ((struct params *)p)->buffer = s; return 0; }

/* PAD-2467: what a card is set to now, and its name: the mode runtime asks before it mixes a voice in */
int snd_pcm_hw_params_current(void *pcm, void *p)
{
    struct pcm *c = pcm;
    if (!c)
        return -EBADFD;
    *(struct params *)p = c->p;
    return 0;
}

const char *snd_pcm_name(void *pcm) { return pcm ? ((struct pcm *)pcm)->name : ""; }

int snd_pcm_hw_params_get_format(const void *p, int *v)
{ *v = ((const struct params *)p)->format; return 0; }

int snd_pcm_hw_params_get_channels(const void *p, unsigned *v)
{ *v = ((const struct params *)p)->channels; return 0; }

int snd_pcm_hw_params_get_rate(const void *p, unsigned *v, int *dir)
{
    *v = ((const struct params *)p)->rate;
    if (dir)
        *dir = 0;
    return 0;
}

/* PAD-2793: what the boot menu calls besides (codeselect/audio_alsa.c). It opens the card with
 * snd_pcm_set_params, writes without blocking and asks how much fits first. The numbers follow
 * alsa-lib: a buffer of the latency asked for, four periods in it. */
const char *snd_strerror(int e) { return strerror(e < 0 ? -e : e); }
int snd_lib_error_set_handler(void *h) { (void)h; return 0; }

int snd_pcm_set_params(void *pcm, int format, int access, unsigned channels, unsigned rate,
                       int soft_resample, unsigned latency_us)
{
    struct params p;
    (void)soft_resample;
    defaults(&p);
    p.format = format; p.access = access; p.channels = channels; p.rate = rate;
    p.buffer = (unsigned long)((unsigned long long)rate * latency_us / 1000000u);
    p.period = p.buffer / 4;
    return snd_pcm_hw_params(pcm, &p);
}

int snd_pcm_get_params(void *pcm, unsigned long *buffer, unsigned long *period)
{
    struct pcm *c = pcm;
    if (!c)
        return -EBADFD;
    *buffer = c->p.buffer;
    *period = c->p.period;
    return 0;
}

unsigned long snd_pcm_sw_params_sizeof(void) { return 64; }
int snd_pcm_sw_params_current(void *pcm, void *sw) { (void)pcm; memset(sw, 0, 64); return 0; }
int snd_pcm_sw_params_set_start_threshold(void *pcm, void *sw, unsigned long n)
{ (void)pcm; (void)sw; (void)n; return 0; }
int snd_pcm_sw_params_set_avail_min(void *pcm, void *sw, unsigned long n)
{ (void)pcm; (void)sw; (void)n; return 0; }
int snd_pcm_sw_params(void *pcm, void *sw) { (void)pcm; (void)sw; return 0; }
int snd_pcm_state(void *pcm) { return pcm && ((struct pcm *)pcm)->t0 ? 3 : 2; }    /* RUNNING, PREPARED */
int snd_pcm_recover(void *pcm, int err, int silent) { (void)err; (void)silent; return snd_pcm_prepare(pcm); }

long snd_pcm_avail_update(void *pcm)       /* the room left in the buffer, by the same clock */
{
    struct pcm *c = pcm;
    double queued;
    if (!c)
        return -EBADFD;
    if (c->t0 == 0)
        return (long)c->p.buffer;
    queued = (double)c->frames - (wall() - c->t0) * c->p.rate;
    if (queued < 0)
        queued = 0;
    return queued >= c->p.buffer ? 0 : (long)(c->p.buffer - queued);
}

/* PAD-2799: what the mode runtime's speaker asks besides */
long snd_pcm_avail(void *pcm) { return snd_pcm_avail_update(pcm); }
int snd_pcm_hw_params_get_buffer_size(const void *p, unsigned long *v)
{ *v = ((const struct params *)p)->buffer; return 0; }
int snd_pcm_hw_params_get_period_size(const void *p, unsigned long *v, int *dir)
{
    *v = ((const struct params *)p)->period;
    if (dir)
        *dir = 0;
    return 0;
}

long snd_pcm_writei(void *pcm, const void *buf, unsigned long frames)
{
    struct pcm *c = pcm;
    double now, played, ahead, wait;
    if (!c)
        return -EBADFD;
    if (c->frames == 0 && c->t0 == 0)
        fprintf(stderr, "[s3alsa] '%s': first write, %lu frames\n", c->name, frames);
    now = wall();
    if (c->t0 == 0)
        c->t0 = now;
    played = (now - c->t0) * c->p.rate;           /* frames the "DMA" has taken */
    if (played > c->frames)                       /* an underrun: start over now */
        c->t0 = now - (double)c->frames / c->p.rate, played = c->frames;
    ahead = c->frames + frames - played;          /* queued after this write */
    if (ahead > c->p.buffer) {
        wait = (ahead - c->p.buffer) / c->p.rate;
        if (c->nonblock)
            return -EAGAIN;
        struct timespec ts = { (time_t)wait, (long)((wait - (time_t)wait) * 1e9) };
        nanosleep(&ts, NULL);
    }
    if (c->fd >= 0)
        (void)!write(c->fd, buf, frames * c->p.channels * sample_bytes(c->p.format));
    play_write(c, buf, frames * c->p.channels * sample_bytes(c->p.format));
    c->frames += frames;
    return (long)frames;
}
