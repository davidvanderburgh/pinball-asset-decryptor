/* art.c - see art.h.
 *
 * stb_image v2.30 (third_party/) compiled here, PNG + GIF only, memory input
 * only (the files are read whole first; a GIF is decoded ONE FRAME PER CALL
 * through stb's own per-frame entry stbi__gif_load_next, the loop that
 * stbi__load_gif_main runs in one go).  Frames are decoded ON DEMAND as the
 * menu ticks through them - the frame shown and frame 0 are the only ones
 * in memory, box-downscaled into the art panel, with the two previous
 * full-size composites kept for GIF disposal mode 3 - so a 150-frame loop
 * (5 s at 30 fps) costs what a 4-frame one does, and the menu is up after
 * one frame's decode.  The frame count and the delays come from a walk of
 * the block stream at open, which reads no pixels.
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <time.h>
#include <unistd.h>
#include <pthread.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include "art.h"

#define STB_IMAGE_IMPLEMENTATION
#define STBI_ONLY_PNG
#define STBI_ONLY_GIF
#define STBI_ONLY_JPEG                 /* the test card's videos (video.h, PAD-1279) */
#define STBI_NO_STDIO
#define STBI_NO_LINEAR
#define STBI_NO_HDR
/* some of stb's helpers go unused with only these formats in */
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-function"
#include "third_party/stb_image.h"
#pragma GCC diagnostic pop

#define FILE_CAP (32 * 1024 * 1024)
#define DELAY_DEFAULT 100
#define DELAY_MIN 20
#define DELAY_MAX 10000

static unsigned char *read_file(const char *path, int *len, char *err, int errlen)
{
    FILE *f = fopen(path, "rb");
    unsigned char *buf;
    long n;
    if (!f) { snprintf(err, errlen, "%s: %s", path, strerror(errno)); return NULL; }
    fseek(f, 0, SEEK_END);
    n = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (n <= 0 || n > FILE_CAP) {
        snprintf(err, errlen, "%s: %ld bytes (cap %d)", path, n, FILE_CAP);
        fclose(f);
        return NULL;
    }
    buf = malloc((size_t)n);
    if (!buf || fread(buf, 1, (size_t)n, f) != (size_t)n) {
        snprintf(err, errlen, "%s: short read", path);
        fclose(f);
        free(buf);
        return NULL;
    }
    fclose(f);
    *len = (int)n;
    return buf;
}

/* the size a sw x sh picture takes inside max_w x max_h: aspect kept, never
 * upscaled (the tools pre-scale to the panel) */
static void fit_size(int sw, int sh, int max_w, int max_h, int *dw, int *dh)
{
    float sx, sy, s;
    if (max_w < 1) max_w = 1;
    if (max_h < 1) max_h = 1;
    if (sw <= max_w && sh <= max_h) { *dw = sw; *dh = sh; return; }
    sx = (float)max_w / (float)sw;
    sy = (float)max_h / (float)sh;
    s = sx < sy ? sx : sy;
    *dw = (int)((float)sw * s + 0.5f);
    *dh = (int)((float)sh * s + 0.5f);
    if (*dw < 1) *dw = 1;
    if (*dh < 1) *dh = 1;
    if (*dw > max_w) *dw = max_w;
    if (*dh > max_h) *dh = max_h;
}

/* the size a sw x sh picture is kept at to COVER w x h: the smallest that still does, and
 * its own when it is smaller than that (it is enlarged as it is drawn, so an animation's
 * cached frames stay as small as its file) */
static void cover_size(int sw, int sh, int w, int h, int *dw, int *dh)
{
    *dw = sw;
    *dh = sh;
    if (w < 1 || h < 1 || sw <= w || sh <= h) return;
    if ((long long)sw * h >= (long long)w * sh) { *dh = h; *dw = (int)(((long long)sw * h + sh / 2) / sh); }
    else { *dw = w; *dh = (int)(((long long)sh * w + sw / 2) / sw); }
}

int art_is_full(const char *name)
{
    const char *dot = name ? strrchr(name, '.') : NULL;
    size_t n = dot ? (size_t)(dot - name) : name ? strlen(name) : 0;
    return n > 5 && !memcmp(name + n - 5, "-full", 5);
}

/* box filter (area average, alpha-weighted colour) from sw x sh into dw x dh;
 * a 1:1 size is a memcpy */
static unsigned char *resample(const unsigned char *src, int sw, int sh, int dw, int dh)
{
    unsigned char *dst = malloc((size_t)dw * dh * 4);
    int x, y;
    if (!dst) return NULL;
    if (dw == sw && dh == sh) {
        memcpy(dst, src, (size_t)dw * dh * 4);
        return dst;
    }
    for (y = 0; y < dh; y++) {
        int y0 = (int)((long long)y * sh / dh), y1 = (int)((long long)(y + 1) * sh / dh);
        if (y1 <= y0) y1 = y0 + 1;
        if (y1 > sh) y1 = sh;
        for (x = 0; x < dw; x++) {
            int x0 = (int)((long long)x * sw / dw), x1 = (int)((long long)(x + 1) * sw / dw);
            unsigned long r = 0, g = 0, b = 0, a = 0, n = 0;
            int xx, yy;
            unsigned char *d = dst + ((size_t)y * dw + x) * 4;
            if (x1 <= x0) x1 = x0 + 1;
            if (x1 > sw) x1 = sw;
            for (yy = y0; yy < y1; yy++) {
                const unsigned char *s = src + ((size_t)yy * sw + x0) * 4;
                for (xx = x0; xx < x1; xx++, s += 4) {
                    r += (unsigned long)s[0] * s[3];
                    g += (unsigned long)s[1] * s[3];
                    b += (unsigned long)s[2] * s[3];
                    a += s[3];
                    n++;
                }
            }
            if (a) {
                d[0] = (unsigned char)(r / a);
                d[1] = (unsigned char)(g / a);
                d[2] = (unsigned char)(b / a);
            } else {
                d[0] = d[1] = d[2] = 0;
            }
            d[3] = (unsigned char)(n ? a / n : 0);
        }
    }
    return dst;
}

/* the same average with every pixel counted for exactly the part of it that is covered: what a
 * whole tile's still, made for a 1080-line screen, is shrunk with (1.4 to 1 on a 768-line one,
 * where whole pixels only would leave steps in every slanted edge) */
static unsigned char *resample_exact(const unsigned char *src, int sw, int sh, int dw, int dh)
{
    unsigned char *dst;
    int x, y;
    if (dw >= sw || dh >= sh) return resample(src, sw, sh, dw, dh);
    dst = malloc((size_t)dw * dh * 4);
    if (!dst) return NULL;
    for (y = 0; y < dh; y++) {
        float t = (float)y * sh / dh, b = (float)(y + 1) * sh / dh;
        for (x = 0; x < dw; x++) {
            float l = (float)x * sw / dw, r = (float)(x + 1) * sw / dw, c[3] = { 0, 0, 0 }, a = 0, n = 0;
            unsigned char *d = dst + ((size_t)y * dw + x) * 4;
            int xx, yy, k;
            for (yy = (int)t; yy < sh && yy < b; yy++) {
                float wy = (yy + 1 < b ? yy + 1 : b) - (yy > t ? yy : t);
                const unsigned char *s = src + ((size_t)yy * sw + (int)l) * 4;
                for (xx = (int)l; xx < sw && xx < r; xx++, s += 4) {
                    float w = wy * ((xx + 1 < r ? xx + 1 : r) - (xx > l ? xx : l)), wa = w * s[3];
                    for (k = 0; k < 3; k++) c[k] += wa * s[k];
                    a += wa;
                    n += w;
                }
            }
            for (k = 0; k < 3; k++) d[k] = a > 0 ? (unsigned char)(c[k] / a + 0.5f) : 0;
            d[3] = n > 0 ? (unsigned char)(a / n + 0.5f) : 0;
        }
    }
    return dst;
}

static struct art_image *make_image(const unsigned char *rgba, int sw, int sh, int max_w, int max_h, int cover)
{
    struct art_image *im = calloc(1, sizeof *im);
    if (!im) return NULL;
    if (cover) cover_size(sw, sh, max_w, max_h, &im->w, &im->h);
    else fit_size(sw, sh, max_w, max_h, &im->w, &im->h);
    im->rgba = (cover ? resample_exact : resample)(rgba, sw, sh, im->w, im->h);
    if (!im->rgba) { free(im); return NULL; }
    return im;
}

/* ------------------------------------------------------------------- PNG */

struct art_image *art_load_png(const char *path, int max_w, int max_h, int cover, char *err, int errlen)
{
    int len = 0, w = 0, h = 0, comp = 0;
    unsigned char *buf = read_file(path, &len, err, errlen);
    unsigned char *px;
    struct art_image *im;
    if (!buf) return NULL;
    px = stbi_load_from_memory(buf, len, &w, &h, &comp, 4);
    free(buf);
    if (!px) {
        snprintf(err, errlen, "%s: %s", path, stbi_failure_reason());
        return NULL;
    }
    im = make_image(px, w, h, max_w, max_h, cover);
    stbi_image_free(px);
    if (!im) snprintf(err, errlen, "%s: out of memory", path);
    return im;
}

void art_image_free(struct art_image *im)
{
    if (!im) return;
    free(im->rgba);
    free(im);
}

/* ------------------------------------------------------------------- GIF */

struct gifdec {
    stbi__context s;
    stbi__gif g;
    unsigned char *buf;
    int len;
    unsigned char *prev, *prevprev;   /* the last two composited frames, full size */
    int max_w, max_h, cover;
};

static void gifdec_drop_state(struct gifdec *d)
{
    STBI_FREE(d->g.out);
    STBI_FREE(d->g.history);
    STBI_FREE(d->g.background);
    memset(&d->g, 0, sizeof d->g);
    free(d->prev);
    free(d->prevprev);
    d->prev = d->prevprev = NULL;
}

/* back to the first frame: stb's per-file state and the two composites it
 * disposes against are as they were before the first decode */
static void gifdec_rewind(struct gifdec *d)
{
    gifdec_drop_state(d);
    stbi__start_mem(&d->s, d->buf, d->len);
}

static void gifdec_free(struct gifdec *d)
{
    if (!d) return;
    gifdec_drop_state(d);
    free(d->buf);
    free(d);
}

static int clamp_delay(int ms)
{
    if (ms <= 0) ms = DELAY_DEFAULT;
    if (ms < DELAY_MIN) ms = DELAY_MIN;
    if (ms > DELAY_MAX) ms = DELAY_MAX;
    return ms;
}

/* past the data sub-blocks that start at pos: the position after their 0
 * terminator (or the end of the file) */
static int gif_skip_subblocks(const unsigned char *d, int len, int pos)
{
    while (pos < len) {
        int n = d[pos++];
        if (n == 0) return pos;
        pos += n;
    }
    return len;
}

/* Count the frames and read their delays by walking the block stream - no
 * LZW, so it is one pass over the bytes, not a decode (the same walk
 * selectmedia.py's gif_info and mkmulticard.py's gif_info make).  Stops at
 * the trailer, at max_frames, or at a block it does not know (what was
 * counted is what plays).  Returns the count; *delays gets a malloc'd array
 * of that many (NULL for none). */
static int gif_walk(const unsigned char *d, int len, int max_frames, int **delays)
{
    int pos = 13, n = 0, cap = 0, pending = 0, *dl = NULL;
    *delays = NULL;
    if (len < 13) return 0;
    if (d[10] & 0x80) pos += 3 * (2 << (d[10] & 7));          /* global colour table */
    while (pos < len) {
        unsigned char b = d[pos];
        if (b == 0x3B) break;                                    /* trailer */
        if (b == 0x21) {                                         /* extension */
            if (pos + 1 >= len) break;
            if (d[pos + 1] == 0xF9 && pos + 7 < len)              /* graphic control: delay in cs */
                pending = (d[pos + 4] | (d[pos + 5] << 8)) * 10;
            pos = gif_skip_subblocks(d, len, pos + 2);
        } else if (b == 0x2C) {                                  /* image descriptor */
            int lp;
            if (pos + 10 > len) break;
            lp = d[pos + 9];
            pos += 10;
            if (lp & 0x80) pos += 3 * (2 << (lp & 7));            /* local colour table */
            pos += 1;                                            /* LZW minimum code size */
            pos = gif_skip_subblocks(d, len, pos);
            if (n == max_frames) break;
            if (n == cap) {
                int want = cap ? cap * 2 : 16;
                int *t = realloc(dl, (size_t)want * sizeof *dl);
                if (!t) break;
                dl = t;
                cap = want;
            }
            dl[n++] = clamp_delay(pending);
            pending = 0;
        } else {
            break;
        }
    }
    *delays = dl;
    return n;
}

static long long now_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000000LL + ts.tv_nsec / 1000;
}

/* Decode the file's next frame into a->frame: 1 = done (a->cur advanced),
 * 0 = no more (a clean end of the file, or an error - a->err says which). */
static int anim_decode_next(struct art_anim *a)
{
    struct gifdec *d = (struct gifdec *)a->dec;
    stbi_uc *u;
    int comp = 0, stride;
    struct art_image *im;
    long long t0 = now_us();

    u = stbi__gif_load_next(&d->s, &d->g, &comp, 4, d->prevprev);
    if (u == (stbi_uc *)&d->s) {                          /* end-of-animation marker */
        snprintf(a->err, sizeof a->err, "the file ends after %d frame(s)", a->cur + 1);
        return 0;
    }
    if (!u) {
        snprintf(a->err, sizeof a->err, "%s", stbi_failure_reason());
        return 0;
    }
    stride = d->g.w * d->g.h * 4;
    if (d->g.w <= 0 || d->g.h <= 0 || d->g.w > 4096 || d->g.h > 4096) {
        snprintf(a->err, sizeof a->err, "frame size out of range");
        return 0;
    }
    /* keep this frame and the one before it full-size for disposal mode 3 */
    {
        unsigned char *t = d->prevprev;
        d->prevprev = d->prev;
        d->prev = t ? t : malloc((size_t)stride);
        if (d->prev) memcpy(d->prev, u, (size_t)stride);
    }
    im = make_image(u, d->g.w, d->g.h, d->max_w, d->max_h, d->cover);
    if (!im) { snprintf(a->err, sizeof a->err, "out of memory"); return 0; }
    if (!a->first.rgba) { a->w = im->w; a->h = im->h; }  /* the very first decode sets the size */
    else if (im->w != a->w || im->h != a->h) {   /* cannot happen: one GIF, one size */
        art_image_free(im);
        snprintf(a->err, sizeof a->err, "frame size changed");
        return 0;
    }
    free(a->frame.rgba);
    a->frame = *im;
    free(im);                                           /* the struct only; rgba moved */
    a->cur++;
    a->decodes++;
    a->decode_us += now_us() - t0;
    return 1;
}

struct art_anim *art_anim_open(const char *path, int max_w, int max_h, int cover, int max_frames,
                               char *err, int errlen)
{
    struct art_anim *a;
    size_t bytes;
    struct gifdec *d = calloc(1, sizeof *d);
    if (!d) { snprintf(err, errlen, "%s: out of memory", path); return NULL; }
    d->buf = read_file(path, &d->len, err, errlen);
    if (!d->buf) { free(d); return NULL; }
    stbi__start_mem(&d->s, d->buf, d->len);
    if (!stbi__gif_test(&d->s)) {
        snprintf(err, errlen, "%s: not a GIF", path);
        gifdec_free(d);
        return NULL;
    }
    d->max_w = max_w;
    d->max_h = max_h;
    d->cover = cover;
    a = calloc(1, sizeof *a);
    if (!a) { gifdec_free(d); snprintf(err, errlen, "%s: out of memory", path); return NULL; }
    a->dec = d;
    a->cur = -1;
    a->n = gif_walk(d->buf, d->len, max_frames > 0 ? max_frames : 150, &a->delay_ms);
    if (a->n <= 0) {
        snprintf(err, errlen, "%s: no frames", path);
        art_anim_free(a);
        return NULL;
    }
    /* a constant-rate clip (ffmpeg's GIFs: every delay within 2x of every
     * other, the centisecond rounding alternating 30/40 for a 30 fps
     * source) is ticked at its mean period, so the rate is the source's
     * exactly; anything else keeps its per-frame delays */
    if (a->n >= 2) {
        int k, lo = a->delay_ms[0], hi = a->delay_ms[0];
        long sum = 0;
        for (k = 0; k < a->n; k++) {
            if (a->delay_ms[k] < lo) lo = a->delay_ms[k];
            if (a->delay_ms[k] > hi) hi = a->delay_ms[k];
            sum += a->delay_ms[k];
        }
        if (hi <= 2 * lo) a->period_ms = (float)sum / (float)a->n;
    }
    if (!anim_decode_next(a)) {
        snprintf(err, errlen, "%s: frame 0: %s", path, a->err[0] ? a->err : "cannot decode");
        art_anim_free(a);
        return NULL;
    }
    /* frame 0 is kept whole: the still of a card that is not highlighted */
    bytes = (size_t)a->frame.w * (size_t)a->frame.h * 4;
    a->first.w = a->frame.w;
    a->first.h = a->frame.h;
    a->first.rgba = malloc(bytes);
    if (!a->first.rgba) {
        snprintf(err, errlen, "%s: out of memory", path);
        art_anim_free(a);
        return NULL;
    }
    memcpy(a->first.rgba, a->frame.rgba, bytes);
    return a;
}

const struct art_image *art_anim_still(const struct art_anim *a)
{
    return a && a->first.rgba ? &a->first : NULL;
}

const struct art_image *art_anim_frame(struct art_anim *a, int k)
{
    if (!a || a->n <= 0) return NULL;
    k %= a->n;
    if (k < 0) k += a->n;
    if (a->caching) {
        /* the decoder belongs to the cache thread now: a lookup, never a decode */
        int ready = __atomic_load_n(&a->ready, __ATOMIC_ACQUIRE);
        if (k == 0) return &a->first;
        if (k < ready) return &a->cache[k];
        return ready > 1 ? &a->cache[ready - 1] : &a->first;
    }
    if (k == a->cur) return &a->frame;
    /* an earlier frame (the loop wrapping, usually) means starting the file
     * over: one decode per tick either way, since frame 0 is the first thing
     * the fresh decoder produces */
    if (k < a->cur) {
        gifdec_rewind((struct gifdec *)a->dec);
        a->cur = -1;
    }
    while (a->cur < k) {
        if (!anim_decode_next(a)) {
            /* fewer frames than the walk counted (or a bad one): the loop
             * is what did decode, and the caller's next `% n` wraps there */
            if (a->cur < 0) {
                a->n = 1;
                return &a->first;
            }
            a->n = a->cur + 1;
            return &a->frame;
        }
    }
    return &a->frame;
}

void art_anim_free(struct art_anim *a)
{
    if (!a) return;
    if (a->cache) {
        int k;
        for (k = 1; k < a->n; k++) free(a->cache[k].rgba);
        free(a->cache);
    }
    free(a->frame.rgba);
    free(a->first.rgba);
    free(a->delay_ms);
    gifdec_free((struct gifdec *)a->dec);
    free(a);
}

/* ---------------------------------------------------------- the cache */

/* Give back one clip's cached frames and put it back on the on-demand path.
 * The DECODER is deliberately left where it is: art_anim_frame seeks from
 * wherever a->cur happens to be, so there is nothing to reset and nothing
 * that can fail.  The caller must have stopped the decoder thread. */
static void cache_release(struct art_anim *a)
{
    int k;
    if (!a || !a->cache) return;
    for (k = 1; k < a->n; k++) {
        free(a->cache[k].rgba);
        a->cache[k].rgba = NULL;
    }
    free(a->cache);
    a->cache = NULL;
    a->caching = 0;
    __atomic_store_n(&a->ready, 0, __ATOMIC_RELEASE);
}

static struct {
    pthread_t th;
    int on, stop;
    struct art_anim *anims[64];
    int n;
} cache;

static void *cache_thread(void *arg)
{
    int k, i;
    (void)arg;
    /* below the menu's own thread and the input thread: the picture may lag
     * for a moment, a flipper press and the audio must not */
    setpriority(PRIO_PROCESS, (int)syscall(SYS_gettid), 10);
    for (k = 1; !cache.stop; k++) {
        int any = 0;
        for (i = 0; i < cache.n && !cache.stop; i++) {
            struct art_anim *a = cache.anims[i];
            long long t0;
            if (!a || !a->caching || k >= a->n) continue;
            any = 1;                              /* this clip has frames past k */
            /* A RE-AIM CAN KEEP A HALF-FILLED CLIP (art_cache_set): the thread
             * restarts at k = 1, and re-decoding into a slot that already holds
             * pixels would leak them.  Skipping walks k up to where this clip's
             * decoder actually is - they meet, because a->cur only advanced on
             * the frames this clip decoded. */
            if (a->cache[k].rgba) continue;
            t0 = now_us();
            if (!anim_decode_next(a)) {
                /* fewer frames than the walk counted: the clip is what did
                 * decode; media_check logs a->err once */
                int have = a->cur + 1 > 0 ? a->cur + 1 : 1;
                __atomic_store_n(&a->n, have, __ATOMIC_RELEASE);
                continue;
            }
            a->cache_us += now_us() - t0;
            a->cache[k] = a->frame;               /* the pixels move into the cache */
            a->frame.rgba = NULL;                 /* (the next decode frees NULL) */
            __atomic_store_n(&a->ready, k + 1, __ATOMIC_RELEASE);
        }
        if (!any) break;
    }
    return NULL;
}

int art_cache_set(struct art_anim **anims, int n, size_t budget_bytes, char *why, int whylen)
{
    size_t used = 0;
    int i, j, on = 0, skipped = 0, kept = 0, added = 0, dropped = 0, w;
    struct art_anim *want[sizeof cache.anims / sizeof *cache.anims];
    int nwant = 0;

    /* the decoder owns every caching clip, so it stops before anything here
     * frees or allocates one.  Bounded: it checks cache.stop between frames,
     * so the join waits at most one frame's decode. */
    art_cache_stop();

    /* WHO GETS THE BUDGET.  In the order the caller gave, which is the whole
     * point: the menu ranks the clips by distance from the highlight, so what
     * fits is a window around the card being looked at rather than images
     * 0..k.  A clip too big for what is left is skipped and the smaller ones
     * behind it are still considered. */
    for (i = 0; i < n; i++) {
        struct art_anim *a = anims[i];
        size_t need;
        if (!a || a->n < 2) continue;
        /* the list has its own ceiling, and a clip past it is on demand like
         * any other clip that did not fit - COUNTED, not silently missing */
        if (nwant >= (int)(sizeof want / sizeof *want)) { skipped++; continue; }
        need = (size_t)(a->n - 1) * (size_t)a->w * (size_t)a->h * 4;
        if (used + need > budget_bytes) { skipped++; continue; }
        used += need;
        want[nwant++] = a;
    }

    /* GIVE BACK what is no longer wanted, before allocating what is - so a
     * re-aim never needs the old set and the new set in memory at once. */
    for (i = 0; i < n; i++) {
        struct art_anim *a = anims[i];
        int keep = 0;
        if (!a || !a->cache) continue;
        for (j = 0; j < nwant; j++) if (want[j] == a) { keep = 1; break; }
        if (!keep) { cache_release(a); dropped++; }
    }

    cache.n = 0;
    cache.stop = 0;
    for (i = 0; i < nwant; i++) {
        struct art_anim *a = want[i];
        if (a->cache) {
            kept++;                 /* keeps its frames and carries on filling */
        } else {
            a->cache = calloc((size_t)a->n, sizeof *a->cache);
            if (!a->cache) { skipped++; continue; }   /* on demand, never fatal */
            /* the thread continues the decoder from frame 0 (art_anim_open
             * decoded it); put it back there if anything moved it since */
            if (a->cur != 0) { gifdec_rewind((struct gifdec *)a->dec); a->cur = -1; anim_decode_next(a); }
            __atomic_store_n(&a->ready, 1, __ATOMIC_RELEASE);
            added++;
        }
        a->caching = 1;
        cache.anims[cache.n++] = a;
        on++;
    }

    if (!on) {
        snprintf(why, whylen, "nothing to cache%s", skipped ? " (over the budget)" : "");
        return 0;
    }
    if (pthread_create(&cache.th, NULL, cache_thread, NULL) != 0) {
        /* no thread means no owner for the decoders: hand every clip back to
         * the on-demand path rather than leave it pointing at a cache nobody
         * is filling */
        for (i = 0; i < cache.n; i++) cache_release(cache.anims[i]);
        cache.n = 0;
        snprintf(why, whylen, "pthread_create failed, decoding on demand");
        return 0;
    }
    cache.on = 1;

    /* WHICH clips, not just how many - the whole question this item exists to
     * answer is whether the budget went to the cards being looked at.  APPEND
     * carries its own cursor and never lets it past the buffer: snprintf
     * returns the length it WANTED, so `k += snprintf(...)` can walk k past
     * whylen, and the next call would then be handed a negative length as a
     * size_t.  This runs on the way to a boot. */
#define APPEND(...)                                                       \
    do {                                                                  \
        int _r;                                                           \
        if (w < 0 || w >= whylen - 1) break;                              \
        _r = snprintf(why + w, (size_t)(whylen - w), __VA_ARGS__);        \
        w = (_r < 0 || _r >= whylen - w) ? whylen - 1 : w + _r;           \
    } while (0)

    w = 0;
    APPEND("%d clip(s), %zu MB of frames [", on, (used + 512 * 1024) / (1024 * 1024));
    for (i = 0; i < cache.n; i++)
        APPEND("%s%d", i ? " " : "", cache.anims[i]->idx);
    APPEND("]");
    if (kept || added || dropped)
        APPEND(", %d kept %d new %d dropped", kept, added, dropped);
    if (skipped)
        APPEND("; %d clip(s) on demand, over the %zu MB budget",
               skipped, (budget_bytes + 512 * 1024) / (1024 * 1024));
#undef APPEND
    return on;
}

int art_cache_start(struct art_anim **anims, int n, size_t budget_bytes, char *why, int whylen)
{
    return art_cache_set(anims, n, budget_bytes, why, whylen);
}

void art_cache_stop(void)
{
    if (!cache.on) return;
    cache.stop = 1;
    pthread_join(cache.th, NULL);
    cache.on = 0;
    cache.n = 0;
}

int art_anim_ready(const struct art_anim *a)
{
    if (!a || !a->caching) return 0;
    return __atomic_load_n(&a->ready, __ATOMIC_ACQUIRE);
}

/* ONE JPEG FRAME of a test video (video.h): decoded whole, RGBA, malloc'd.
 * stb's failure reason is thread-local here (C11), so the decoder threads
 * can call this at once. */
unsigned char *art_jpeg_decode(const unsigned char *buf, int len, int *w, int *h,
                               char *err, int errlen)
{
    int n = 0;
    unsigned char *px = stbi_load_from_memory(buf, len, w, h, &n, 4);
    if (!px) snprintf(err, (size_t)errlen, "a frame does not decode: %s", stbi_failure_reason());
    return px;
}
