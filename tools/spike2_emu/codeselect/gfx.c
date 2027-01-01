/* gfx.c - see gfx.h */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "gfx.h"

/* glibc 2.38 gave fmod a new symbol version, so a JJP build linked on a
 * newer host would ask a 2.34 card for fmod@GLIBC_2.38 and die before
 * main() (test/check_elf_jjp.sh caught it).  stb_truetype's one use of it is
 * C's own definition in one line; neither platform needs the library call. */
static double gfx_fmod(double x, double y) { return x - (double)(long long)(x / y) * y; }
#define STBTT_fmod(x, y) gfx_fmod(x, y)
#define STB_TRUETYPE_IMPLEMENTATION
#include "third_party/stb_truetype.h"

/* ---------------------------------------------------------------- canvas */

int gfx_init(struct gfx *g, int w, int h)
{
    memset(g, 0, sizeof *g);
    if (w <= 0 || h <= 0) return -1;
    g->w = w;
    g->h = h;
    g->px = calloc((size_t)w * h, 4);
    g->scratch = calloc((size_t)w * h, 4);
    if (!g->px || !g->scratch) { gfx_free(g); return -1; }
    gfx_clean(g);
    return 0;
}

/* grow the dirty union by a rectangle (clipped to the canvas) */
static void mark(struct gfx *g, int x0, int y0, int x1, int y1)
{
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 > g->w) x1 = g->w;
    if (y1 > g->h) y1 = g->h;
    if (x1 <= x0 || y1 <= y0) return;
    if (g->dx1 <= g->dx0) {                  /* empty so far */
        g->dx0 = x0; g->dy0 = y0; g->dx1 = x1; g->dy1 = y1;
        return;
    }
    if (x0 < g->dx0) g->dx0 = x0;
    if (y0 < g->dy0) g->dy0 = y0;
    if (x1 > g->dx1) g->dx1 = x1;
    if (y1 > g->dy1) g->dy1 = y1;
}

int gfx_dirty(const struct gfx *g, int *x, int *y, int *w, int *h)
{
    if (g->dx1 <= g->dx0 || g->dy1 <= g->dy0) {
        *x = *y = *w = *h = 0;
        return 0;
    }
    *x = g->dx0;
    *y = g->dy0;
    *w = g->dx1 - g->dx0;
    *h = g->dy1 - g->dy0;
    return 1;
}

void gfx_clean(struct gfx *g)
{
    g->dx0 = g->dy0 = 0;
    g->dx1 = g->dy1 = 0;
}

void gfx_free(struct gfx *g)
{
    free(g->px);
    free(g->scratch);
    g->px = g->scratch = NULL;
}

static inline void put(unsigned char *p, unsigned rgb)
{
    p[0] = (unsigned char)(rgb >> 16);
    p[1] = (unsigned char)(rgb >> 8);
    p[2] = (unsigned char)rgb;
    p[3] = 0xff;
}

static inline void blend(unsigned char *p, unsigned rgb, unsigned a)
{
    unsigned ia = 255 - a;
    if (p[3] != 0xff) {
        /* over a SEE-THROUGH pixel (gfx_clear: the test card's clip shows through,
         * drawn by the graphics chip under the canvas): straight-alpha "over" */
        unsigned da = p[3], oa = a + da * ia / 255, k;
        if (!oa) { p[0] = p[1] = p[2] = p[3] = 0; return; }
        for (k = 0; k < 3; k++) {
            unsigned sc = (rgb >> (16 - 8 * k)) & 0xff;
            p[k] = (unsigned char)((sc * a * 255 + p[k] * da * ia) / (oa * 255));
        }
        p[3] = (unsigned char)oa;
        return;
    }
    p[0] = (unsigned char)((p[0] * ia + ((rgb >> 16) & 0xff) * a) / 255);
    p[1] = (unsigned char)((p[1] * ia + ((rgb >> 8) & 0xff) * a) / 255);
    p[2] = (unsigned char)((p[2] * ia + (rgb & 0xff) * a) / 255);
    p[3] = 0xff;
}

void gfx_fill(struct gfx *g, unsigned rgb)
{
    gfx_rect(g, 0, 0, g->w, g->h, rgb);
}

void gfx_copy(struct gfx *g, const struct gfx *from)
{
    if (g->w != from->w || g->h != from->h) return;
    memcpy(g->px, from->px, (size_t)g->w * g->h * 4);
    mark(g, 0, 0, g->w, g->h);
}

static void span(struct gfx *g, int y, int x0, int x1, unsigned rgb)
{
    unsigned char *p;
    int x;
    if (y < 0 || y >= g->h) return;
    if (x0 < 0) x0 = 0;
    if (x1 > g->w) x1 = g->w;
    if (x1 <= x0) return;
    mark(g, x0, y, x1, y + 1);
    p = g->px + ((size_t)y * g->w + x0) * 4;
    for (x = x0; x < x1; x++, p += 4) put(p, rgb);
}

/* a see-through hole: what is under the canvas shows there (the test card's clip,
 * drawn by the graphics chip - Simon, 2026-11-25: "only at 1.4FPS") */
void gfx_clear(struct gfx *g, int x, int y, int w, int h)
{
    int yy;
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > g->w) w = g->w - x;
    if (y + h > g->h) h = g->h - y;
    if (w <= 0 || h <= 0) return;
    mark(g, x, y, x + w, y + h);
    for (yy = y; yy < y + h; yy++) memset(g->px + ((size_t)yy * g->w + x) * 4, 0, (size_t)w * 4);
}

static int round_inset(int yy, int w, int h, int r);

void gfx_round_clear(struct gfx *g, int x, int y, int w, int h, int r)
{
    int yy;
    for (yy = 0; yy < h; yy++) {
        int in = round_inset(yy, w, h, r);
        gfx_clear(g, x + in, y + yy, w - 2 * in, 1);
    }
}

void gfx_rect(struct gfx *g, int x, int y, int w, int h, unsigned rgb)
{
    int yy;
    for (yy = y; yy < y + h; yy++) span(g, yy, x, x + w, rgb);
}

/* how far row yy of a w x h rounded rectangle starts in from its left edge */
static int round_inset(int yy, int w, int h, int r)
{
    float dy = 0;
    if (r > w / 2) r = w / 2;
    if (r > h / 2) r = h / 2;
    if (yy < r) dy = (float)(r - yy) - 0.5f;
    else if (yy >= h - r) dy = (float)(yy - (h - r)) + 0.5f;
    if (dy <= 0) return 0;
    return (int)((float)r - sqrtf((float)r * r - dy * dy) + 0.5f);
}

void gfx_round_rect(struct gfx *g, int x, int y, int w, int h, int r, unsigned rgb)
{
    int yy;
    for (yy = 0; yy < h; yy++) {
        int inset = round_inset(yy, w, h, r);
        span(g, y + yy, x + inset, x + w - inset, rgb);
    }
}

void gfx_round_frame(struct gfx *g, int x, int y, int w, int h, int r, int t,
                     unsigned frame_rgb, unsigned fill_rgb)
{
    gfx_round_rect(g, x, y, w, h, r, frame_rgb);
    if (w > 2 * t && h > 2 * t)
        gfx_round_rect(g, x + t, y + t, w - 2 * t, h - 2 * t, r > t ? r - t : 0, fill_rgb);
}

void gfx_blit(struct gfx *g, int x, int y, const unsigned char *rgba, int w, int h)
{
    gfx_blit_part(g, x, y, rgba, w, h, 0, 0, w, h);
}

void gfx_blit_part(struct gfx *g, int x, int y, const unsigned char *rgba, int w, int h,
                   int rx, int ry, int rw, int rh)
{
    int sx0 = rx > 0 ? rx : 0, sy0 = ry > 0 ? ry : 0, sx1 = rx + rw, sy1 = ry + rh, yy, xx;
    if (!rgba || w <= 0 || h <= 0) return;
    if (sx1 > w) sx1 = w;
    if (sy1 > h) sy1 = h;
    if (x + sx0 < 0) sx0 = -x;
    if (y + sy0 < 0) sy0 = -y;
    if (x + sx1 > g->w) sx1 = g->w - x;
    if (y + sy1 > g->h) sy1 = g->h - y;
    if (sx1 <= sx0 || sy1 <= sy0) return;
    mark(g, x + sx0, y + sy0, x + sx1, y + sy1);
    for (yy = sy0; yy < sy1; yy++) {
        const unsigned char *s = rgba + ((size_t)yy * w + sx0) * 4;
        unsigned char *d = g->px + ((size_t)(y + yy) * g->w + x + sx0) * 4;
        for (xx = sx0; xx < sx1; xx++, s += 4, d += 4) {
            unsigned a = s[3];
            if (a == 255) { d[0] = s[0]; d[1] = s[1]; d[2] = s[2]; d[3] = 0xff; }
            else if (a) blend(d, ((unsigned)s[0] << 16) | ((unsigned)s[1] << 8) | s[2], a);
        }
    }
}

/* the image mapped onto x, y, w, h and drawn only inside the rounded rectangle: at its own
 * size it is copied, at any other each pixel is blended from the four round it (16.16 steps) */
static void blit_scaled(struct gfx *g, int x, int y, int w, int h, const unsigned char *rgba, int sw, int sh,
                        int cx, int cy, int cw, int ch, int r)
{
    int yy, xx, one = w == sw && h == sh;
    long long stepx = ((long long)sw << 16) / w, stepy = ((long long)sh << 16) / h;
    mark(g, cx, cy, cx + cw, cy + ch);
    for (yy = 0; yy < ch; yy++) {
        int in = round_inset(yy, cw, ch, r), x0 = cx + in, x1 = cx + cw - in, dy = cy + yy, iy, iy1, fy;
        long long sy, sx;
        const unsigned char *r0, *r1;
        unsigned char *d;
        if (dy < 0 || dy >= g->h || dy < y || dy >= y + h) continue;
        if (x0 < x) x0 = x;
        if (x1 > x + w) x1 = x + w;
        if (x0 < 0) x0 = 0;
        if (x1 > g->w) x1 = g->w;
        if (x1 <= x0) continue;
        d = g->px + ((size_t)dy * g->w + x0) * 4;
        if (one) {
            const unsigned char *s = rgba + ((size_t)(dy - y) * sw + (x0 - x)) * 4;
            for (xx = x0; xx < x1; xx++, s += 4, d += 4) {
                if (s[3] == 255) memcpy(d, s, 4);
                else if (s[3]) blend(d, ((unsigned)s[0] << 16) | ((unsigned)s[1] << 8) | s[2], s[3]);
            }
            continue;
        }
        sy = (dy - y) * stepy + stepy / 2 - 32768;
        if (sy < 0) sy = 0;
        iy = (int)(sy >> 16);
        if (iy > sh - 1) iy = sh - 1;
        iy1 = iy + 1 < sh ? iy + 1 : iy;
        fy = (int)(sy >> 8) & 255;
        r0 = rgba + (size_t)iy * sw * 4;
        r1 = rgba + (size_t)iy1 * sw * 4;
        sx = (x0 - x) * stepx + stepx / 2 - 32768;
        for (xx = x0; xx < x1; xx++, sx += stepx, d += 4) {
            long long at = sx < 0 ? 0 : sx;
            int ix = (int)(at >> 16), ix1, fx = (int)(at >> 8) & 255;
            const unsigned char *a, *b, *c, *e;
            unsigned wa, wb, wc, we, al;
            if (ix > sw - 1) ix = sw - 1;
            ix1 = ix + 1 < sw ? ix + 1 : ix;
            a = r0 + ix * 4; b = r0 + ix1 * 4; c = r1 + ix * 4; e = r1 + ix1 * 4;
            wa = (unsigned)((256 - fx) * (256 - fy)); wb = (unsigned)(fx * (256 - fy));
            wc = (unsigned)((256 - fx) * fy); we = (unsigned)(fx * fy);
            if ((a[3] & b[3] & c[3] & e[3]) == 255) {
                d[0] = (unsigned char)((a[0] * wa + b[0] * wb + c[0] * wc + e[0] * we) >> 16);
                d[1] = (unsigned char)((a[1] * wa + b[1] * wb + c[1] * wc + e[1] * we) >> 16);
                d[2] = (unsigned char)((a[2] * wa + b[2] * wb + c[2] * wc + e[2] * we) >> 16);
                d[3] = 0xff;
                continue;
            }
            /* a see-through corner's colour does not count */
            wa = (wa >> 8) * a[3]; wb = (wb >> 8) * b[3]; wc = (wc >> 8) * c[3]; we = (we >> 8) * e[3];
            al = wa + wb + wc + we;
            if (al < 256) continue;
            blend(d, ((a[0] * wa + b[0] * wb + c[0] * wc + e[0] * we) / al) << 16
                     | ((a[1] * wa + b[1] * wb + c[1] * wc + e[1] * we) / al) << 8
                     | ((a[2] * wa + b[2] * wb + c[2] * wc + e[2] * we) / al),
                  (al >> 8) > 255 ? 255 : al >> 8);
        }
    }
}

/* one channel of the four pixels round a point, by their weights */
static inline unsigned mix4(const unsigned char *a, const unsigned char *b, const unsigned char *c,
                            const unsigned char *e, int k, unsigned wa, unsigned wb, unsigned wc, unsigned we)
{
    return (a[k] * wa + b[k] * wb + c[k] * wc + e[k] * we) >> 16;
}

void gfx_sprite(struct gfx *g, const struct gfx *from, float sx, float sy, float sw, float sh,
                int x, int y, int w, int h, float alpha, int y0, int y1)
{
    int al = (int)(alpha * 256 + 0.5f), x0 = x < 0 ? 0 : x, x1 = x + w > g->w ? g->w : x + w, yy, xx;
    int one = (int)sw == w && (int)sh == h && sx == (float)(int)sx && sy == (float)(int)sy;
    long long stepx, stepy;
    if (w <= 0 || h <= 0 || sw <= 0 || sh <= 0 || al <= 0) return;
    if (al > 256) al = 256;
    if (y0 < 0) y0 = 0;
    if (y0 < y) y0 = y;
    if (y1 > g->h) y1 = g->h;
    if (y1 > y + h) y1 = y + h;
    if (x1 <= x0 || y1 <= y0) return;
    mark(g, x0, y0, x1, y1);
    stepx = (long long)(sw * 65536.f / (float)w);
    stepy = (long long)(sh * 65536.f / (float)h);
    for (yy = y0; yy < y1; yy++) {
        unsigned char *d = g->px + ((size_t)yy * g->w + x0) * 4;
        long long fy = (long long)(sy * 65536.f) + (yy - y) * stepy + (one ? 0 : stepy / 2 - 32768);
        long long fx = (long long)(sx * 65536.f) + (x0 - x) * stepx + (one ? 0 : stepx / 2 - 32768);
        int iy, iy1, ty;
        const unsigned char *r0, *r1;
        if (fy < 0) fy = 0;
        iy = (int)(fy >> 16);
        if (iy > from->h - 1) iy = from->h - 1;
        iy1 = iy + 1 < from->h ? iy + 1 : iy;
        ty = (int)(fy >> 8) & 255;
        r0 = from->px + (size_t)iy * from->w * 4;
        r1 = from->px + (size_t)iy1 * from->w * 4;
        for (xx = x0; xx < x1; xx++, d += 4, fx += stepx) {
            long long at = fx < 0 ? 0 : fx;
            int ix = (int)(at >> 16), ix1, tx;
            unsigned rgb, a;
            if (ix > from->w - 1) ix = from->w - 1;
            if (one) {
                const unsigned char *s = r0 + ix * 4;
                a = s[3];
                if (a == 255 && al == 256) { memcpy(d, s, 4); continue; }
                rgb = ((unsigned)s[0] << 16) | ((unsigned)s[1] << 8) | s[2];
            } else {
                const unsigned char *p, *q, *r, *t;
                unsigned wa, wb, wc, we, sum;
                ix1 = ix + 1 < from->w ? ix + 1 : ix;
                tx = (int)(at >> 8) & 255;
                p = r0 + ix * 4; q = r0 + ix1 * 4; r = r1 + ix * 4; t = r1 + ix1 * 4;
                wa = (unsigned)((256 - tx) * (256 - ty)); wb = (unsigned)(tx * (256 - ty));
                wc = (unsigned)((256 - tx) * ty); we = (unsigned)(tx * ty);
                if ((p[3] & q[3] & r[3] & t[3]) == 255) {
                    a = 255;
                    rgb = mix4(p, q, r, t, 0, wa, wb, wc, we) << 16 | mix4(p, q, r, t, 1, wa, wb, wc, we) << 8
                          | mix4(p, q, r, t, 2, wa, wb, wc, we);
                } else {                /* a see-through corner's colour does not count */
                    wa = (wa >> 8) * p[3]; wb = (wb >> 8) * q[3]; wc = (wc >> 8) * r[3]; we = (we >> 8) * t[3];
                    sum = wa + wb + wc + we;
                    a = (sum >> 8) > 255 ? 255 : sum >> 8;
                    if (!a) continue;
                    rgb = ((p[0] * wa + q[0] * wb + r[0] * wc + t[0] * we) / sum) << 16
                          | ((p[1] * wa + q[1] * wb + r[1] * wc + t[1] * we) / sum) << 8
                          | ((p[2] * wa + q[2] * wb + r[2] * wc + t[2] * we) / sum);
                }
            }
            a = (a * (unsigned)al) >> 8;
            if (a) blend(d, rgb, a);
        }
    }
}

void gfx_blit_cover(struct gfx *g, int x, int y, int w, int h, const unsigned char *rgba, int sw, int sh,
                    int cx, int cy, int cw, int ch, int r)
{
    int fw = w, fh = h;
    if (!rgba || w <= 0 || h <= 0 || sw <= 0 || sh <= 0 || cw <= 0 || ch <= 0) return;
    /* the longer side hangs over; a rounding pixel is not worth a resample */
    if ((long long)sw * h >= (long long)w * sh) fw = (int)(((long long)sw * h + sh / 2) / sh);
    else fh = (int)(((long long)sh * w + sw / 2) / sw);
    if (abs(fw - sw) <= 1 && abs(fh - sh) <= 1 && sw >= w && sh >= h) { fw = sw; fh = sh; }
    blit_scaled(g, x - (fw - w) / 2, y - (fh - h) / 2, fw, fh, rgba, sw, sh, cx, cy, cw, ch, r);
}

int gfx_blit_fit(struct gfx *g, int x, int y, int w, int h, const unsigned char *rgba, int sw, int sh)
{
    int fw = sw, fh = sh;
    if (!rgba || w <= 0 || h <= 0 || sw <= 0 || sh <= 0) return 0;
    if (fw > w) { fh = (int)((long long)sh * w / sw); fw = w; }
    if (fh > h) { fw = (int)((long long)sw * h / sh); fh = h; }
    if (fw < 1) fw = 1;
    if (fh < 1) fh = 1;
    x += (w - fw) / 2;
    y += (h - fh) / 2;
    blit_scaled(g, x, y, fw, fh, rgba, sw, sh, x, y, fw, fh, 0);
    return fh;
}

void gfx_fade_down(struct gfx *g, int x, int y, int w, int h, int r, int y0, int y1, int alpha)
{
    int yy, xx;
    if (y0 < y) y0 = y;
    if (y1 <= y0) y1 = y0 + 1;
    mark(g, x, y0, x + w, y + h);
    for (yy = y0 - y; yy < h; yy++) {
        int in = round_inset(yy, w, h, r), x0 = x + in, x1 = x + w - in, dy = y + yy;
        int a = dy >= y1 ? alpha : alpha * (dy - y0) / (y1 - y0);
        unsigned char *d;
        if (dy < 0 || dy >= g->h || a <= 0) continue;
        if (x0 < 0) x0 = 0;
        if (x1 > g->w) x1 = g->w;
        d = g->px + ((size_t)dy * g->w + x0) * 4;
        for (xx = x0; xx < x1; xx++, d += 4) blend(d, 0, (unsigned)a);
    }
}

/* ------------------------------------------------------------------ gear */

/* THE MENU GEAR (PAD-307): eight teeth narrowing toward the tip, a body and a
 * hole, one tooth pointing straight up - the "settings" mark every phone and
 * PC uses.  Its coverage is worked out once per size (4 x 4 samples a pixel)
 * and kept, so the menu's once-a-second repaint costs a blend, not the
 * geometry. */
#define GEAR_TEETH 8
#define GEAR_SS    4

static float gear_inside(float dx, float dy, float r)
{
    float rr = sqrtf(dx * dx + dy * dy), root = 0.76f * r, hole = 0.30f * r;
    float phase, d, t, w;
    if (rr < hole || rr > r) return 0.0f;
    if (rr <= root) return 1.0f;
    phase = atan2f(dx, -dy) * (float)GEAR_TEETH / 6.2831853f;
    d = fabsf(phase - roundf(phase));
    t = (rr - root) / (r - root);
    w = 0.23f + (0.15f - 0.23f) * t;      /* half a tooth, in periods: wide at the root */
    return d < w ? 1.0f : 0.0f;
}

void gfx_gear(struct gfx *g, int cx, int cy, int r, unsigned rgb)
{
    static unsigned char *mask;
    static int mask_r;
    int n, x, y;
    if (r < 4) return;
    n = 2 * r + 2;
    if (mask_r != r) {
        free(mask);
        mask = malloc((size_t)n * (size_t)n);
        mask_r = mask ? r : 0;
        if (!mask) return;
        for (y = 0; y < n; y++)
            for (x = 0; x < n; x++) {
                float cover = 0.0f;
                int sx, sy;
                for (sy = 0; sy < GEAR_SS; sy++)
                    for (sx = 0; sx < GEAR_SS; sx++)
                        cover += gear_inside(x - (r + 1) + (sx + 0.5f) / GEAR_SS,
                                             y - (r + 1) + (sy + 0.5f) / GEAR_SS, (float)r);
                mask[(size_t)y * n + x] = (unsigned char)(cover * 255.0f / (GEAR_SS * GEAR_SS) + 0.5f);
            }
    }
    mark(g, cx - r - 1, cy - r - 1, cx + r + 1, cy + r + 1);
    for (y = 0; y < n; y++) {
        int py = cy - (r + 1) + y;
        if (py < 0 || py >= g->h) continue;
        for (x = 0; x < n; x++) {
            int px = cx - (r + 1) + x;
            unsigned a = mask[(size_t)y * n + x];
            unsigned char *d;
            if (!a || px < 0 || px >= g->w) continue;
            d = g->px + ((size_t)py * g->w + px) * 4;
            if (a == 255) { d[0] = rgb >> 16; d[1] = (rgb >> 8) & 0xff; d[2] = rgb & 0xff; d[3] = 0xff; }
            else blend(d, rgb, a);
        }
    }
}

/* ------------------------------------------------------------------ font */

struct glyph {
    int cp, px;               /* key; px is the pixel height (integer) */
    int used;
    unsigned char *bmp;       /* w*h coverage */
    int w, h, xoff, yoff;
    float adv;
};

#define GLYPH_CACHE 1024

struct gfx_font {
    unsigned char *data;
    stbtt_fontinfo info;
    int ascent, descent, linegap;   /* unscaled */
    struct glyph cache[GLYPH_CACHE];
    int cached;
};

struct gfx_font *gfx_font_load(const char *path)
{
    FILE *f = fopen(path, "rb");
    struct gfx_font *fo;
    long n;
    if (!f) return NULL;
    fo = calloc(1, sizeof *fo);
    if (!fo) { fclose(f); return NULL; }
    fseek(f, 0, SEEK_END);
    n = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (n <= 0 || n > 32 * 1024 * 1024) { fclose(f); free(fo); return NULL; }
    fo->data = malloc((size_t)n);
    if (!fo->data || fread(fo->data, 1, (size_t)n, f) != (size_t)n) {
        fclose(f); free(fo->data); free(fo); return NULL;
    }
    fclose(f);
    if (!stbtt_InitFont(&fo->info, fo->data, stbtt_GetFontOffsetForIndex(fo->data, 0))) {
        free(fo->data); free(fo); return NULL;
    }
    stbtt_GetFontVMetrics(&fo->info, &fo->ascent, &fo->descent, &fo->linegap);
    return fo;
}

void gfx_font_free(struct gfx_font *f)
{
    int i;
    if (!f) return;
    for (i = 0; i < GLYPH_CACHE; i++) free(f->cache[i].bmp);
    free(f->data);
    free(f);
}

int gfx_font_ascent(struct gfx_font *f, float px)
{
    float s = stbtt_ScaleForPixelHeight(&f->info, px);
    return (int)(f->ascent * s + 0.5f);
}

int gfx_font_descent(struct gfx_font *f, float px)
{
    float s = stbtt_ScaleForPixelHeight(&f->info, px);
    return (int)(-f->descent * s + 0.5f);
}

static struct glyph *glyph_get(struct gfx_font *f, int cp, int px)
{
    unsigned h = ((unsigned)cp * 2654435761u + (unsigned)px * 97u) % GLYPH_CACHE;
    unsigned i;
    struct glyph *g;
    float scale;
    int x0, y0, x1, y1, adv, lsb;

    for (i = 0; i < GLYPH_CACHE; i++) {
        g = &f->cache[(h + i) % GLYPH_CACHE];
        if (!g->used) break;
        if (g->cp == cp && g->px == px) return g;
    }
    if (i == GLYPH_CACHE) {          /* full: evict the home slot */
        g = &f->cache[h];
        free(g->bmp);
        memset(g, 0, sizeof *g);
    }
    scale = stbtt_ScaleForPixelHeight(&f->info, (float)px);
    stbtt_GetCodepointBitmapBox(&f->info, cp, scale, scale, &x0, &y0, &x1, &y1);
    stbtt_GetCodepointHMetrics(&f->info, cp, &adv, &lsb);
    g->used = 1;
    g->cp = cp;
    g->px = px;
    g->w = x1 - x0;
    g->h = y1 - y0;
    g->xoff = x0;
    g->yoff = y0;
    g->adv = adv * scale;
    g->bmp = NULL;
    if (g->w > 0 && g->h > 0) {
        g->bmp = malloc((size_t)g->w * g->h);
        if (g->bmp)
            stbtt_MakeCodepointBitmap(&f->info, g->bmp, g->w, g->h, g->w, scale, scale, cp);
    }
    return g;
}

/* one UTF-8 code point; malformed bytes come back as themselves */
static int utf8_next(const char **ps)
{
    const unsigned char *s = (const unsigned char *)*ps;
    int cp, n;
    if (s[0] < 0x80) { cp = s[0]; n = 1; }
    else if ((s[0] & 0xe0) == 0xc0 && (s[1] & 0xc0) == 0x80) { cp = ((s[0] & 0x1f) << 6) | (s[1] & 0x3f); n = 2; }
    else if ((s[0] & 0xf0) == 0xe0 && (s[1] & 0xc0) == 0x80 && (s[2] & 0xc0) == 0x80) {
        cp = ((s[0] & 0x0f) << 12) | ((s[1] & 0x3f) << 6) | (s[2] & 0x3f); n = 3;
    } else if ((s[0] & 0xf8) == 0xf0 && (s[1] & 0xc0) == 0x80 && (s[2] & 0xc0) == 0x80 && (s[3] & 0xc0) == 0x80) {
        cp = ((s[0] & 0x07) << 18) | ((s[1] & 0x3f) << 12) | ((s[2] & 0x3f) << 6) | (s[3] & 0x3f); n = 4;
    } else { cp = s[0]; n = 1; }
    *ps += n;
    return cp;
}

static float text_advance(struct gfx_font *f, int px, const char *s, int *out_w)
{
    float x = 0, scale = stbtt_ScaleForPixelHeight(&f->info, (float)px);
    int prev = 0, maxx = 0;
    while (*s) {
        int cp = utf8_next(&s);
        struct glyph *g = glyph_get(f, cp, px);
        if (prev) x += stbtt_GetCodepointKernAdvance(&f->info, prev, cp) * scale;
        if (g->w > 0 && (int)(x + g->xoff + g->w) > maxx) maxx = (int)(x + g->xoff + g->w);
        x += g->adv;
        prev = cp;
    }
    if (out_w) *out_w = (int)(x + 0.5f) > maxx ? (int)(x + 0.5f) : maxx;
    return x;
}

int gfx_text_width(struct gfx_font *f, float px, const char *s)
{
    int w = 0;
    if (!f || !s) return 0;
    text_advance(f, (int)(px + 0.5f), s, &w);
    return w;
}

void gfx_text(struct gfx *g, struct gfx_font *f, float pxf, int x, int baseline,
              const char *s, unsigned rgb)
{
    int px = (int)(pxf + 0.5f);
    float pen = (float)x, scale;
    int prev = 0;
    if (!f || !s) return;
    scale = stbtt_ScaleForPixelHeight(&f->info, (float)px);
    while (*s) {
        int cp = utf8_next(&s);
        struct glyph *gl = glyph_get(f, cp, px);
        int gx, gy, yy, xx;
        if (prev) pen += stbtt_GetCodepointKernAdvance(&f->info, prev, cp) * scale;
        gx = (int)(pen + 0.5f) + gl->xoff;
        gy = baseline + gl->yoff;
        if (gl->bmp) {
            mark(g, gx, gy, gx + gl->w, gy + gl->h);
            for (yy = 0; yy < gl->h; yy++) {
                int y = gy + yy;
                const unsigned char *row = gl->bmp + (size_t)yy * gl->w;
                if (y < 0 || y >= g->h) continue;
                for (xx = 0; xx < gl->w; xx++) {
                    int xp = gx + xx;
                    unsigned a = row[xx];
                    if (!a || xp < 0 || xp >= g->w) continue;
                    blend(g->px + ((size_t)y * g->w + xp) * 4, rgb, a);
                }
            }
        }
        pen += gl->adv;
        prev = cp;
    }
}

void gfx_text_center(struct gfx *g, struct gfx_font *f, float px, int cx, int baseline,
                     const char *s, unsigned rgb)
{
    int w = gfx_text_width(f, px, s);
    gfx_text(g, f, px, cx - w / 2, baseline, s, rgb);
}

void gfx_text_center_outlined(struct gfx *g, struct gfx_font *f, float px, int cx, int baseline,
                              const char *s, unsigned rgb, unsigned line_rgb, int o)
{
    int dx, dy;
    for (dy = -o; dy <= o; dy++)
        for (dx = -o; dx <= o; dx++) {
            int d2 = dx * dx + dy * dy;
            /* the ring alone: the letters themselves cover the middle */
            if (d2 > o * o + 1 || d2 < (o - 1) * (o - 1) || !d2) continue;
            gfx_text_center(g, f, px, cx + dx, baseline + dy, s, line_rgb);
        }
    gfx_text_center(g, f, px, cx, baseline, s, rgb);
}

float gfx_fit_px(struct gfx_font *f, const char *s, int max_w, float px, float min_px)
{
    while (px > min_px && gfx_text_width(f, px, s) > max_w) px -= 2;
    return px < min_px ? min_px : px;
}

/* The other half of gfx_fit_px: shrinking stops at min_px, and a long enough
 * string does not fit even there (a 199-character title - conf.h's limit - is
 * still about twice the glass wide at the smallest size the menu will use).
 * Drawing it anyway ran it off both edges, because gfx_text_center() centres
 * whatever it is given. So the caller fits FIRST and then passes the result
 * through here, which cuts the string on a code-point boundary and ends it
 * "..." so that what is drawn is never wider than max_w. Returns 1 when it
 * had to cut. */
int gfx_ellipsize(struct gfx_font *f, float px, const char *s, int max_w,
                  char *out, int outlen)
{
    static const char ell[] = "...";
    const int elln = 3;
    char buf[512];               /* gfx knows nothing of conf.h's CONF_STR: a
                                  * longer string simply stops growing here,
                                  * and the last verified prefix still fits */
    const char *p;
    int keep = 0;

    if (!out || outlen <= 0) return 0;
    out[0] = 0;
    if (!f || !s) return 0;
    snprintf(out, (size_t)outlen, "%s", s);
    if (gfx_text_width(f, px, out) <= max_w) return 0;
    for (p = s; *p; ) {
        const char *q = p;
        int n;
        utf8_next(&q);
        n = (int)(q - s);
        if (n + elln >= (int)sizeof buf || n + elln >= outlen) break;
        memcpy(buf, s, (size_t)n);
        memcpy(buf + n, ell, (size_t)elln + 1);
        if (gfx_text_width(f, px, buf) > max_w) break;
        keep = n;
        p = q;
    }
    if (!keep && gfx_text_width(f, px, ell) > max_w) {
        out[0] = 0;                  /* nothing at all fits: draw nothing */
        return 1;
    }
    memcpy(out, s, (size_t)keep);
    memcpy(out + keep, ell, (size_t)elln + 1);
    return 1;
}

int gfx_wrap(struct gfx_font *f, float px, const char *s, int max_w,
             char *lines, int line_len, int max_lines)
{
    int n = 0;
    char cur[512] = "";
    const char *p = s;

    if (!s || !*s || max_lines <= 0) return 0;
    while (*p && n < max_lines) {
        const char *ws;
        char word[256], trial[512];
        int wl;
        while (*p == ' ') p++;
        if (!*p) break;
        ws = p;
        while (*p && *p != ' ') p++;
        wl = (int)(p - ws);
        if (wl > (int)sizeof word - 1) wl = (int)sizeof word - 1;
        memcpy(word, ws, (size_t)wl);
        word[wl] = 0;
        if (*cur) snprintf(trial, sizeof trial, "%s %s", cur, word);
        else snprintf(trial, sizeof trial, "%s", word);
        if (*cur && gfx_text_width(f, px, trial) > max_w) {
            snprintf(lines + (size_t)n * line_len, (size_t)line_len, "%s", cur);
            n++;
            snprintf(cur, sizeof cur, "%s", word);
        } else {
            snprintf(cur, sizeof cur, "%s", trial);
        }
    }
    if (*cur && n < max_lines) {
        snprintf(lines + (size_t)n * line_len, (size_t)line_len, "%s", cur);
        n++;
    }
    return n;
}

/* --------------------------------------------------------------- present */

const unsigned char *gfx_pixels(struct gfx *g, int invert)
{
    size_t n = (size_t)g->w * g->h, i;
    const unsigned *src;
    unsigned *dst;
    if (!invert) return g->px;
    src = (const unsigned *)g->px;
    dst = (unsigned *)g->scratch;
    for (i = 0; i < n; i++) dst[n - 1 - i] = src[i];
    return g->scratch;
}

const unsigned char *gfx_pack(struct gfx *g, int invert, int *x, int *y, int *w, int *h)
{
    int rx, ry, rw, rh, yy, xx;
    if (!gfx_dirty(g, &rx, &ry, &rw, &rh)) {
        *x = *y = *w = *h = 0;
        return NULL;
    }
    if (!invert) {
        unsigned char *d = g->scratch;
        for (yy = 0; yy < rh; yy++, d += (size_t)rw * 4)
            memcpy(d, g->px + ((size_t)(ry + yy) * g->w + rx) * 4, (size_t)rw * 4);
        *x = rx;
        *y = ry;
    } else {
        /* the rect's pixels in reverse order = the same rect of the rotated
         * picture, which sits at the mirrored position */
        unsigned *d = (unsigned *)g->scratch;
        for (yy = 0; yy < rh; yy++) {
            const unsigned *s = (const unsigned *)(g->px + ((size_t)(ry + rh - 1 - yy) * g->w + rx) * 4);
            for (xx = 0; xx < rw; xx++) d[(size_t)yy * rw + xx] = s[rw - 1 - xx];
        }
        *x = g->w - rx - rw;
        *y = g->h - ry - rh;
    }
    *w = rw;
    *h = rh;
    return g->scratch;
}

int gfx_write_ppm(struct gfx *g, const char *path, int invert)
{
    const unsigned char *px = gfx_pixels(g, invert);
    FILE *f = fopen(path, "wb");
    unsigned char *row;
    int y, x;
    if (!f) return -1;
    fprintf(f, "P6\n%d %d\n255\n", g->w, g->h);
    row = malloc((size_t)g->w * 3);
    if (!row) { fclose(f); return -1; }
    for (y = 0; y < g->h; y++) {
        const unsigned char *s = px + (size_t)y * g->w * 4;
        for (x = 0; x < g->w; x++) {
            row[x * 3 + 0] = s[x * 4 + 0];
            row[x * 3 + 1] = s[x * 4 + 1];
            row[x * 3 + 2] = s[x * 4 + 2];
        }
        if (fwrite(row, 3, (size_t)g->w, f) != (size_t)g->w) { free(row); fclose(f); return -1; }
    }
    free(row);
    return fclose(f) == 0 ? 0 : -1;
}
