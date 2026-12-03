/* vm_host.c - the engine as a native library for a runtime that cannot draw quads itself (PAD-1675, epic PAD-1654).
 *
 * Spooky's mode runtimes are C# on Unity, Python 2.7 on P-ROC and GDScript on Godot: each can load a native library
 * (DllImport, ctypes, a GDExtension) but none has a GPU path the plan's backend rules can be met through without
 * shaders of our own (a built Unity player compiles none at run time, and its always-included ones have no premultiplied
 * or additive textured blend). So this library is the engine AND its drawing backend: it steps vm_engine.c and draws
 * each draw list in software into one frame of RGBA pixels, which the runtime uploads to a texture and shows over its
 * game. The same file builds for every x86-64 Linux Spooky machine (`build.py host`) and for the desk's tests.
 *
 * The backend (docs/plans/video_mode_maker.md section 4, "What each backend must do"):
 *   1 order        entries in list order, painter's algorithm
 *   2 clear        the whole frame (the bars too) takes `clear` when cover_game is 1, else it is clear (0 alpha)
 *   3 premultiplied atlases are premultiplied at pack time (the build writes them raw); a quad writes texel x T,
 *                  T = (tint.rgb x a, a), a = tint.a x alpha / 255
 *   4 blending     normal: out = src + dst (1 - src.a); add: out = src + dst; boxes the same, premultiplied here
 *   5 sampling     bilinear, clamped to the atlas (2 texels of extruded edge), nearest for an atlas that asks
 *   6 shake, flash every entry offset by the shake; the flash last over the stage, normal blending
 *   7 state        nothing of the runtime's is touched: the frame is ours, the runtime only uploads it
 *   8 cadence      the runtime steps (pvm_step) as wall time passes, at most 4 a frame, and draws the newest list
 * The stage is fitted to the frame at one scale, centred (section 4, "The stage on other screens"); what lies
 * outside the stage is never drawn on (the bars keep the clear).
 *
 * Coverage is the pixel centre inside the quad, as GL rasterizes, and sampling is at the texel centres, as GL samples,
 * so a frame is the app's WebGL frame to within rounding (the match check, PAD-1669).
 *
 * The API is flat C, one engine per process (a runtime plays one video mode at a time):
 *   pvm_load(pack, len)          0, or the engine's VM_ERR_* (a broken pack never plays)
 *   pvm_start(seed, level)
 *   pvm_step(input)              1 while the mode runs; input is VM_IN_* (bit 0 left, 1 right, 2 Action, 3 clip done)
 *   pvm_events(out, cap)         this step's events, 4 words each (type, a, b, c); returns how many
 *   pvm_cues(out, cap)           this step's sound cues, 4 words each (sound, op, duck, fade)
 *   pvm_hash() pvm_step_no() pvm_list_step()
 *   pvm_atlas_file(n, path, w, h, nearest)   atlas n (the engine's number) from a raw file of w x h premultiplied RGBA (0, or -1)
 *   pvm_submit(W, H, flags)      hand the newest list to the drawing thread (0: it is still drawing the last)
 *   pvm_take(&step)              the finished frame (W x H RGBA), once, or NULL; the game never waits on drawing
 *   pvm_frame(W, H, flags)       draw the newest list now, on the caller's thread; returns its pixels
 *                                (PVM_FLIP_Y: rows bottom up, as a Unity texture takes them; PVM_STRAIGHT: straight
 *                                alpha out, for a runtime that blends straight)
 *   pvm_total(on, points, a256)  PAD-1849: every frame drawn from now carries the play's total over its last list
 *                                ("TOTAL" and the points, vm_total.h), the band at a256 of 256 (its fade in); 0 = off
 *   pvm_draw_ms()                the last frame's drawing time
 *   pvm_free()                   atlases and frame given back (the play is over)
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>
#include <stddef.h>

#include "vm_engine.h"
#include "vm_total.h"

#if defined(_WIN32)
#define PVM_API __declspec(dllexport)
#else
#define PVM_API __attribute__((visibility("default")))
#endif

#define PVM_FLIP_Y    1u
#define PVM_STRAIGHT  2u
#define PVM_ATLASES   128

typedef struct { int id, w, h, nearest; uint8_t *px; } pvm_atlas;   /* id: the engine's atlas number (fonts from 1000) */

static vm_engine pvm_e;
static pvm_atlas pvm_at[PVM_ATLASES];
static uint8_t *pvm_fb;
static size_t pvm_fb_cap;
static double pvm_ms;

/* the slot atlas `id` is in, or (make) a free one; -1 when every slot is taken */
static int slot_of(int id, int make)
{
    int fr = -1;
    for (int i = 0; i < PVM_ATLASES; i++) {
        if (pvm_at[i].px && pvm_at[i].id == id) return i;
        if (!pvm_at[i].px && fr < 0) fr = i;
    }
    return make ? fr : -1;
}

static const pvm_atlas *atlas_of(int id)
{
    int i = slot_of(id, 0);
    return i < 0 ? NULL : &pvm_at[i];
}

PVM_API int pvm_version(void) { return 1; }

PVM_API int pvm_load(const uint8_t *pack, uint32_t len)
{
    memset(&pvm_e, 0, sizeof pvm_e);
    return vm_load(&pvm_e, pack, len);
}

/* PAD-1849: the play's total over its last frame (pvm_total), read by draw_list on whichever thread draws */
static volatile int pvm_tot_on, pvm_tot_a256;
static volatile long long pvm_tot_pts;
PVM_API void pvm_start(uint32_t seed, int32_t level) { pvm_tot_on = 0; vm_start(&pvm_e, seed, level); }
PVM_API void pvm_set_audio_offset(int32_t ms) { vm_set_audio_offset(&pvm_e, ms); }
PVM_API int32_t pvm_outcome(void) { return pvm_e.outcome; }
PVM_API int pvm_step(uint32_t input) { return vm_step(&pvm_e, input); }
PVM_API uint32_t pvm_step_no(void) { return pvm_e.step_no; }
PVM_API uint32_t pvm_list_step(void) { return pvm_e.list.step; }
PVM_API uint64_t pvm_hash(void) { return pvm_e.hash; }
PVM_API int32_t pvm_score(void) { return pvm_e.score; }
PVM_API int32_t pvm_err_at(void) { return pvm_e.err_at; }
PVM_API int32_t pvm_stage_w(void) { return pvm_e.doc.stage_w > 0 ? pvm_e.doc.stage_w : 1360; }
PVM_API int32_t pvm_stage_h(void) { return pvm_e.doc.stage_h > 0 ? pvm_e.doc.stage_h : 768; }
PVM_API int pvm_cover(void) { return pvm_e.list.frame.cover_game; }
PVM_API uint32_t pvm_entries(void) { return pvm_e.list.n; }

PVM_API int pvm_events(int32_t *out, int cap)
{
    int n = pvm_e.nevents < cap ? pvm_e.nevents : cap;
    for (int i = 0; i < n; i++) {
        out[4 * i] = pvm_e.events[i].type; out[4 * i + 1] = pvm_e.events[i].a;
        out[4 * i + 2] = pvm_e.events[i].b; out[4 * i + 3] = pvm_e.events[i].c;
    }
    return n;
}

PVM_API int pvm_cues(int32_t *out, int cap)
{
    int n = pvm_e.ncues < cap ? pvm_e.ncues : cap;
    for (int i = 0; i < n; i++) {
        out[4 * i] = pvm_e.cues[i].sound; out[4 * i + 1] = pvm_e.cues[i].op;
        out[4 * i + 2] = pvm_e.cues[i].duck; out[4 * i + 3] = pvm_e.cues[i].fade;
    }
    return n;
}

/* the canonical words of this step's list (the match check's; vm_list_words) */
PVM_API uint32_t pvm_list_words(int32_t *out, uint32_t cap) { return vm_list_words(&pvm_e, out, cap); }

PVM_API int pvm_atlas_file(int n, const char *path, int w, int h, int nearest)
{
    if (n < 0 || n > 65535 || w <= 0 || h <= 0 || w > 16384 || h > 16384) return -1;
    int at = slot_of(n, 1);
    if (at < 0) return -1;
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    size_t want = (size_t)w * (size_t)h * 4u;
    uint8_t *px = (uint8_t *)malloc(want);
    size_t got = px ? fread(px, 1, want, f) : 0;
    fclose(f);
    if (got != want) { free(px); return -1; }
    free(pvm_at[at].px);
    pvm_at[at].px = px; pvm_at[at].id = n; pvm_at[at].w = w; pvm_at[at].h = h; pvm_at[at].nearest = nearest ? 1 : 0;
    return 0;
}

/* the same from memory the caller keeps (the desk's tests) */
PVM_API int pvm_atlas_mem(int n, const uint8_t *src, int w, int h, int nearest)
{
    if (n < 0 || n > 65535 || w <= 0 || h <= 0 || w > 16384 || h > 16384 || !src) return -1;
    int at = slot_of(n, 1);
    if (at < 0) return -1;
    size_t want = (size_t)w * (size_t)h * 4u;
    uint8_t *px = (uint8_t *)malloc(want);
    if (!px) return -1;
    memcpy(px, src, want);
    free(pvm_at[at].px);
    pvm_at[at].px = px; pvm_at[at].id = n; pvm_at[at].w = w; pvm_at[at].h = h; pvm_at[at].nearest = nearest ? 1 : 0;
    return 0;
}

static void stop_thread(void);
PVM_API void pvm_free(void)
{
    stop_thread();
    pvm_tot_on = 0;
    for (int i = 0; i < PVM_ATLASES; i++) { free(pvm_at[i].px); pvm_at[i].px = NULL; pvm_at[i].w = pvm_at[i].h = 0; }
    free(pvm_fb); pvm_fb = NULL; pvm_fb_cap = 0;
}

/* ---- the drawing ------------------------------------------------------------------------------------------------ */
static float fx(int32_t v) { return (float)v / 65536.0f; }

typedef struct { float r, g, b, a; } px4;

/* straight 0xRRGGBBAA x alpha, premultiplied */
static px4 col(uint32_t c, float alpha)
{
    float a = (float)(c & 0xffu) / 255.0f * alpha;
    px4 k = { (float)((c >> 24) & 0xffu) / 255.0f * a, (float)((c >> 16) & 0xffu) / 255.0f * a,
              (float)((c >> 8) & 0xffu) / 255.0f * a, a };
    return k;
}

static uint8_t q8(float v)
{
    if (v <= 0.0f) return 0;
    if (v >= 1.0f) return 255;
    return (uint8_t)(v * 255.0f + 0.5f);
}

static void blend_px(uint8_t *d, px4 s, int add)
{
    float k = add ? 1.0f : 1.0f - s.a;
    d[0] = q8(s.r + d[0] / 255.0f * k);
    d[1] = q8(s.g + d[1] / 255.0f * k);
    d[2] = q8(s.b + d[2] / 255.0f * k);
    d[3] = q8(s.a + d[3] / 255.0f * k);
}

/* the texel at (u, v) in atlas texels (continuous: texel centres at +0.5), clamped to the atlas */
static px4 sample(const pvm_atlas *a, float u, float v)
{
    px4 o;
    if (a->nearest) {
        int x = (int)floorf(u), y = (int)floorf(v);
        if (x < 0) x = 0; if (x >= a->w) x = a->w - 1;
        if (y < 0) y = 0; if (y >= a->h) y = a->h - 1;
        const uint8_t *p = a->px + ((size_t)y * (size_t)a->w + (size_t)x) * 4u;
        o.r = p[0] / 255.0f; o.g = p[1] / 255.0f; o.b = p[2] / 255.0f; o.a = p[3] / 255.0f;
        return o;
    }
    u -= 0.5f; v -= 0.5f;
    float fu = floorf(u), fv = floorf(v);
    int x0 = (int)fu, y0 = (int)fv, x1 = x0 + 1, y1 = y0 + 1;
    float tx = u - fu, ty = v - fv;
    if (x0 < 0) x0 = 0; if (x0 >= a->w) x0 = a->w - 1;
    if (x1 < 0) x1 = 0; if (x1 >= a->w) x1 = a->w - 1;
    if (y0 < 0) y0 = 0; if (y0 >= a->h) y0 = a->h - 1;
    if (y1 < 0) y1 = 0; if (y1 >= a->h) y1 = a->h - 1;
    const uint8_t *p00 = a->px + ((size_t)y0 * a->w + x0) * 4u, *p10 = a->px + ((size_t)y0 * a->w + x1) * 4u;
    const uint8_t *p01 = a->px + ((size_t)y1 * a->w + x0) * 4u, *p11 = a->px + ((size_t)y1 * a->w + x1) * 4u;
    float w00 = (1 - tx) * (1 - ty), w10 = tx * (1 - ty), w01 = (1 - tx) * ty, w11 = tx * ty;
    o.r = (p00[0] * w00 + p10[0] * w10 + p01[0] * w01 + p11[0] * w11) / 255.0f;
    o.g = (p00[1] * w00 + p10[1] * w10 + p01[1] * w01 + p11[1] * w11) / 255.0f;
    o.b = (p00[2] * w00 + p10[2] * w10 + p01[2] * w01 + p11[2] * w11) / 255.0f;
    o.a = (p00[3] * w00 + p10[3] * w10 + p01[3] * w01 + p11[3] * w11) / 255.0f;
    return o;
}

typedef struct { uint8_t *fb; int W, H; float s, ox, oy; int x0, y0, x1, y1; } target;   /* x1, y1 exclusive */

static void draw_rect(const target *t, float x0, float y0, float x1, float y1, px4 c, int add)
{
    /* stage px -> frame px; a pixel is covered when its centre is inside */
    float X0 = x0 * t->s + t->ox, Y0 = y0 * t->s + t->oy, X1 = x1 * t->s + t->ox, Y1 = y1 * t->s + t->oy;
    int ix0 = (int)ceilf(X0 - 0.5f), iy0 = (int)ceilf(Y0 - 0.5f), ix1 = (int)ceilf(X1 - 0.5f), iy1 = (int)ceilf(Y1 - 0.5f);
    if (ix0 < t->x0) ix0 = t->x0; if (iy0 < t->y0) iy0 = t->y0;
    if (ix1 > t->x1) ix1 = t->x1; if (iy1 > t->y1) iy1 = t->y1;
    for (int y = iy0; y < iy1; y++) {
        uint8_t *d = t->fb + ((size_t)y * t->W + ix0) * 4u;
        for (int x = ix0; x < ix1; x++, d += 4) blend_px(d, c, add);
    }
}

static void draw_quad(const target *t, const pm_vm_quad *q, float shx, float shy)
{
    const pvm_atlas *a = atlas_of(q->atlas);
    if (!a || !a->px || !q->sw || !q->sh) return;
    float kx = fx(q->scale_x), ky = fx(q->scale_y);
    if (kx == 0.0f) kx = 0.0001f;
    if (ky == 0.0f) ky = 0.0001f;
    float sw = q->sw, sh = q->sh, cx = fx(q->ax) * sw, cy = fx(q->ay) * sh;
    float th = fx(q->turn) * 3.14159265358979f / 180.0f, cs = cosf(th), sn = sinf(th);
    float dx = fx(q->x) + shx, dy = fx(q->y) + shy;
    px4 T = col(q->tint, (float)q->alpha / 255.0f);
    if (T.a <= 0.0f && q->blend != PM_BLEND_ADD) return;
    /* the four corners on the frame, for the box to scan */
    float minx = 1e30f, miny = 1e30f, maxx = -1e30f, maxy = -1e30f;
    for (int k = 0; k < 4; k++) {
        float lx = ((k & 1) ? sw : 0.0f) - cx, ly = ((k & 2) ? sh : 0.0f) - cy;
        lx *= kx; ly *= ky;
        float px = dx + lx * cs - ly * sn, py = dy + lx * sn + ly * cs;
        float X = px * t->s + t->ox, Y = py * t->s + t->oy;
        if (X < minx) minx = X; if (X > maxx) maxx = X;
        if (Y < miny) miny = Y; if (Y > maxy) maxy = Y;
    }
    int ix0 = (int)floorf(minx), iy0 = (int)floorf(miny), ix1 = (int)ceilf(maxx) + 1, iy1 = (int)ceilf(maxy) + 1;
    if (ix0 < t->x0) ix0 = t->x0; if (iy0 < t->y0) iy0 = t->y0;
    if (ix1 > t->x1) ix1 = t->x1; if (iy1 > t->y1) iy1 = t->y1;
    if (ix0 >= ix1 || iy0 >= iy1) return;
    /* frame px -> the source box: u = (R(-th) (P - d)).x / kx + cx, affine in X, so stepped along a row */
    float inv = 1.0f / t->s, ikx = 1.0f / kx, iky = 1.0f / ky;
    float du_dx = cs * inv * ikx, dv_dx = -sn * inv * iky;
    float sx0 = (float)q->sx, sy0 = (float)q->sy;
    int add = q->blend == PM_BLEND_ADD;
    /* unturned, unscaled, on the texel grid (most backgrounds and HUD parts at 1:1): sampling at a texel's centre is
     * that texel, so the row is read straight (the same pixels the bilinear path gives) */
    if (sn == 0.0f && cs == 1.0f && kx == 1.0f && ky == 1.0f && t->s == 1.0f) {
        float u0 = ((float)ix0 + 0.5f - t->ox) - dx + cx, v0 = ((float)iy0 + 0.5f - t->oy) - dy + cy;
        float fu = u0 - floorf(u0), fv = v0 - floorf(v0);
        if (fabsf(fu - 0.5f) < 1e-3f && fabsf(fv - 0.5f) < 1e-3f) {
            int bu = (int)floorf(u0), bv = (int)floorf(v0);
            int opaque = !add && T.a >= 1.0f && T.r >= 1.0f && T.g >= 1.0f && T.b >= 1.0f;
            for (int y = iy0; y < iy1; y++) {
                int v = bv + (y - iy0);
                if (v < 0 || v >= (int)sh) continue;
                int ty = q->sy + v;
                if (ty < 0) ty = 0; if (ty >= a->h) ty = a->h - 1;
                uint8_t *d = t->fb + ((size_t)y * t->W + ix0) * 4u;
                for (int x = ix0; x < ix1; x++, d += 4) {
                    int u = bu + (x - ix0);
                    if (u < 0 || u >= (int)sw) continue;
                    int tx = q->sx + u;
                    if (tx < 0) tx = 0; if (tx >= a->w) tx = a->w - 1;
                    const uint8_t *p = a->px + ((size_t)ty * a->w + tx) * 4u;
                    if (opaque) {
                        if (p[3] == 255) { d[0] = p[0]; d[1] = p[1]; d[2] = p[2]; d[3] = 255; continue; }
                        if (p[3] == 0 && !p[0] && !p[1] && !p[2]) continue;
                    }
                    px4 sx_ = { p[0] / 255.0f * T.r, p[1] / 255.0f * T.g, p[2] / 255.0f * T.b, p[3] / 255.0f * T.a };
                    if (sx_.a <= 0.0f && sx_.r <= 0.0f && sx_.g <= 0.0f && sx_.b <= 0.0f) continue;
                    blend_px(d, sx_, add);
                }
            }
            return;
        }
    }
    for (int y = iy0; y < iy1; y++) {
        float Py = ((float)y + 0.5f - t->oy) * inv - dy;
        float Px = ((float)ix0 + 0.5f - t->ox) * inv - dx;
        float u = (cs * Px + sn * Py) * ikx + cx, v = (-sn * Px + cs * Py) * iky + cy;
        uint8_t *d = t->fb + ((size_t)y * t->W + ix0) * 4u;
        for (int x = ix0; x < ix1; x++, d += 4, u += du_dx, v += dv_dx) {
            if (u < 0.0f || v < 0.0f || u >= sw || v >= sh) continue;
            px4 tx = sample(a, sx0 + u, sy0 + v);
            px4 s = { tx.r * T.r, tx.g * T.g, tx.b * T.b, tx.a * T.a };
            /* T premultiplied: T.r = tint.r x a; the texel premultiplied: s = texel x T */
            if (s.a <= 0.0f && s.r <= 0.0f && s.g <= 0.0f && s.b <= 0.0f) continue;
            blend_px(d, s, add);
        }
    }
}

static double now_ms(void)
{
    struct timespec ts;
    timespec_get(&ts, TIME_UTC);
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1e6;
}

/* PAD-1849: the total's band over the stage (vm_total.h): "TOTAL" over the points, each font px a box */
typedef struct { const target *t; float x, y, k; px4 c; } tot_pen;
static void tot_put(void *ctx, int x, int y)
{
    const tot_pen *p = (const tot_pen *)ctx;
    draw_rect(p->t, p->x + (float)x * p->k, p->y + (float)y * p->k, p->x + (float)(x + 1) * p->k,
              p->y + (float)(y + 1) * p->k, p->c, 0);
}
static void tot_words(const target *t, const char *s, float W, float y, float h, uint32_t rgb, float a)
{
    float wide = (float)vmt_width(s), k = h / (float)VMT_GH;
    tot_pen p;
    if (wide * k > W * 0.92f) k = W * 0.92f / wide;
    p.t = t; p.k = k; p.x = (W - wide * k) / 2.0f; p.y = y + (h - (float)VMT_GH * k) / 2.0f;
    p.c = col(rgb << 8 | 0xffu, a);
    vmt_text(s, tot_put, &p);
}
static void draw_total(const target *t, float W, float H)
{
    float a = (float)pvm_tot_a256 / 256.0f, y0 = H * 0.32f, bh = H * 0.36f, e = H * 0.006f;
    char num[40];
    vmt_points(pvm_tot_pts, num, sizeof num);
    draw_rect(t, 0, y0, W, y0 + bh, col(VMT_RGB_BAND << 8 | 0xffu, 0.78f * a), 0);
    draw_rect(t, 0, y0, W, y0 + e, col(VMT_RGB_EDGE << 8 | 0xffu, a), 0);
    draw_rect(t, 0, y0 + bh - e, W, y0 + bh, col(VMT_RGB_EDGE << 8 | 0xffu, a), 0);
    tot_words(t, VMT_WORDS, W, y0 + bh * 0.10f, bh * 0.26f, VMT_RGB_WORDS, a);
    tot_words(t, num, W, y0 + bh * 0.44f, bh * 0.42f, VMT_RGB_EDGE, a);
}

PVM_API void pvm_total(int32_t on, long long points, int32_t a256)
{
    pvm_tot_pts = points;
    pvm_tot_a256 = a256 < 0 ? 0 : a256 > 256 ? 256 : a256;
    pvm_tot_on = on != 0;
}

/* list l into fb (W x H RGBA), the backend's rules; returns the milliseconds it took */
static double draw_list(const pm_vm_list *l, uint8_t *pvm_fb, int W, int H, uint32_t flags)
{
    size_t need = (size_t)W * (size_t)H * 4u;
    double t0 = now_ms();
    float sw = (float)pvm_stage_w(), sh = (float)pvm_stage_h();
    target t;
    t.fb = pvm_fb; t.W = W; t.H = H;
    t.s = (float)W / sw < (float)H / sh ? (float)W / sw : (float)H / sh;
    t.ox = ((float)W - sw * t.s) / 2.0f; t.oy = ((float)H - sh * t.s) / 2.0f;
    t.x0 = (int)ceilf(t.ox - 0.5f); t.y0 = (int)ceilf(t.oy - 0.5f);
    t.x1 = (int)ceilf(t.ox + sw * t.s - 0.5f); t.y1 = (int)ceilf(t.oy + sh * t.s - 0.5f);
    if (t.x0 < 0) t.x0 = 0; if (t.y0 < 0) t.y0 = 0; if (t.x1 > W) t.x1 = W; if (t.y1 > H) t.y1 = H;
    if (l->frame.cover_game) {
        uint32_t c = l->frame.clear | 0xffu;
        uint8_t k[4] = { (uint8_t)(c >> 24), (uint8_t)(c >> 16), (uint8_t)(c >> 8), 255 };
        for (size_t i = 0; i < need; i += 4) memcpy(pvm_fb + i, k, 4);
    } else {
        memset(pvm_fb, 0, need);
    }
    float shx = fx(l->frame.shake_x), shy = fx(l->frame.shake_y);
    uint32_t n = l->n < VM_MAX_ENTRIES ? l->n : VM_MAX_ENTRIES;
    for (uint32_t i = 0; i < n; i++) {
        const pm_vm_entry *en = &l->e[i];
        if (en->tag == PM_VM_QUAD) {
            draw_quad(&t, &en->u.q, shx, shy);
        } else if (en->tag == PM_VM_BOX) {
            const pm_vm_box *b = &en->u.b;
            float x = fx(b->x) + shx, y = fx(b->y) + shy;
            draw_rect(&t, x, y, x + fx(b->w), y + fx(b->h), col(b->colour, 1.0f), b->blend == PM_BLEND_ADD);
        }
    }
    if (l->frame.flash & 0xffu) draw_rect(&t, 0, 0, sw, sh, col(l->frame.flash, 1.0f), 0);
    if (pvm_tot_on) draw_total(&t, sw, sh);     /* PAD-1849 */
    if (flags & PVM_STRAIGHT) {
        /* straight alpha for a runtime whose blend is SRC_ALPHA, ONE_MINUS_SRC_ALPHA: light an additive quad left on
         * a clear part keeps by taking its brightest channel as its alpha */
        for (size_t i = 0; i < need; i += 4) {
            uint8_t *p = pvm_fb + i;
            int m = p[0] > p[1] ? p[0] : p[1]; m = m > p[2] ? m : p[2];
            int a = p[3] > m ? p[3] : m;
            if (a == 0 || a == 255) { p[3] = (uint8_t)a; continue; }
            p[0] = (uint8_t)((p[0] * 255 + a / 2) / a); p[1] = (uint8_t)((p[1] * 255 + a / 2) / a);
            p[2] = (uint8_t)((p[2] * 255 + a / 2) / a); p[3] = (uint8_t)a;
        }
    }
    if (flags & PVM_FLIP_Y) {
        size_t row = (size_t)W * 4u;
        uint8_t tmp[4 * 2048];
        for (int y = 0; y < H / 2; y++) {
            uint8_t *a = pvm_fb + (size_t)y * row, *b = pvm_fb + (size_t)(H - 1 - y) * row;
            for (size_t o = 0; o < row; o += sizeof tmp) {
                size_t k = row - o < sizeof tmp ? row - o : sizeof tmp;
                memcpy(tmp, a + o, k); memcpy(a + o, b + o, k); memcpy(b + o, tmp, k);
            }
        }
    }
    return now_ms() - t0;
}

/* the newest list drawn now, on the caller's thread (the desk's tests; a runtime uses pvm_submit / pvm_take) */
PVM_API uint8_t *pvm_frame(int W, int H, uint32_t flags)
{
    if (W <= 0 || H <= 0 || W > 8192 || H > 8192) return NULL;
    size_t need = (size_t)W * (size_t)H * 4u;
    if (need > pvm_fb_cap) {
        uint8_t *nb = (uint8_t *)realloc(pvm_fb, need);
        if (!nb) return NULL;
        pvm_fb = nb; pvm_fb_cap = need;
    }
    pvm_ms = draw_list(&pvm_e.list, pvm_fb, W, H, flags);
    return pvm_fb;
}

/* ---- drawing on a thread of its own ------------------------------------------------------------------------------
 * pvm_submit(W, H, flags) hands the newest list to the drawing thread (a copy: the engine steps on meanwhile) unless it
 * is still drawing the last one (then 0: the runtime shows the frame it has, rule 8's "the newest list" a frame late at
 * worst). pvm_take() gives the finished frame once (NULL when there is no new one) and its step in *step; the pixels
 * stay the caller's to read until its next pvm_take. Without threads (Windows tests) submit draws at once. */
#if defined(_WIN32)
static pm_vm_list pvm_snap;
static uint8_t *pvm_done, *pvm_back;
static size_t pvm_done_cap, pvm_back_cap;
static int pvm_ready, pvm_ready_w, pvm_ready_h;
static uint32_t pvm_ready_step;
PVM_API int pvm_submit(int W, int H, uint32_t flags)
{
    if (W <= 0 || H <= 0 || W > 8192 || H > 8192) return 0;
    size_t need = (size_t)W * (size_t)H * 4u;
    if (need > pvm_back_cap) { uint8_t *nb = (uint8_t *)realloc(pvm_back, need); if (!nb) return 0; pvm_back = nb; pvm_back_cap = need; }
    pvm_ms = draw_list(&pvm_e.list, pvm_back, W, H, flags);
    uint8_t *t = pvm_done; size_t c = pvm_done_cap;
    pvm_done = pvm_back; pvm_done_cap = pvm_back_cap; pvm_back = t; pvm_back_cap = c;
    pvm_ready = 1; pvm_ready_step = pvm_e.list.step; pvm_ready_w = W; pvm_ready_h = H;
    (void)pvm_snap;
    return 1;
}
PVM_API uint8_t *pvm_take(uint32_t *step)
{
    if (!pvm_ready) return NULL;
    pvm_ready = 0;
    if (step) *step = pvm_ready_step;
    return pvm_done;
}
static void stop_thread(void)
{
    free(pvm_done); free(pvm_back); pvm_done = pvm_back = NULL; pvm_done_cap = pvm_back_cap = 0; pvm_ready = 0;
}
#else
#include <pthread.h>
static pm_vm_list pvm_snap;
static uint8_t *pvm_bufs[3];          /* drawing, done (not yet taken), held by the caller */
static size_t pvm_caps[3];
static int pvm_i_draw = 0, pvm_i_done = 1, pvm_i_held = 2;
static int pvm_busy, pvm_ready, pvm_quit, pvm_started, pvm_w, pvm_h;
static uint32_t pvm_flags, pvm_snap_step, pvm_ready_step;
static pthread_t pvm_thr;
static pthread_mutex_t pvm_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t pvm_cv = PTHREAD_COND_INITIALIZER;

static void *drawer(void *arg)
{
    (void)arg;
    pthread_mutex_lock(&pvm_mu);
    for (;;) {
        while (!pvm_busy && !pvm_quit) pthread_cond_wait(&pvm_cv, &pvm_mu);
        if (pvm_quit) break;
        int W = pvm_w, H = pvm_h, i = pvm_i_draw;
        uint32_t fl = pvm_flags;
        size_t need = (size_t)W * (size_t)H * 4u;
        if (need > pvm_caps[i]) {
            uint8_t *nb = (uint8_t *)realloc(pvm_bufs[i], need);
            if (!nb) { pvm_busy = 0; continue; }
            pvm_bufs[i] = nb; pvm_caps[i] = need;
        }
        uint8_t *fb = pvm_bufs[i];
        pthread_mutex_unlock(&pvm_mu);
        double ms = draw_list(&pvm_snap, fb, W, H, fl);
        pthread_mutex_lock(&pvm_mu);
        pvm_ms = ms;
        int t = pvm_i_done; pvm_i_done = pvm_i_draw; pvm_i_draw = t;
        pvm_ready = 1; pvm_ready_step = pvm_snap_step; pvm_busy = 0;
    }
    pthread_mutex_unlock(&pvm_mu);
    return NULL;
}

PVM_API int pvm_submit(int W, int H, uint32_t flags)
{
    if (W <= 0 || H <= 0 || W > 8192 || H > 8192) return 0;
    pthread_mutex_lock(&pvm_mu);
    if (!pvm_started) {
        pvm_quit = 0;
        if (pthread_create(&pvm_thr, NULL, drawer, NULL)) { pthread_mutex_unlock(&pvm_mu); return 0; }
        pvm_started = 1;
    }
    if (pvm_busy) { pthread_mutex_unlock(&pvm_mu); return 0; }
    uint32_t n = pvm_e.list.n < VM_MAX_ENTRIES ? pvm_e.list.n : VM_MAX_ENTRIES;
    memcpy(&pvm_snap, &pvm_e.list, offsetof(pm_vm_list, e) + n * sizeof(pm_vm_entry));
    pvm_snap.n = n;
    pvm_snap_step = pvm_e.list.step; pvm_w = W; pvm_h = H; pvm_flags = flags; pvm_busy = 1;
    pthread_cond_signal(&pvm_cv);
    pthread_mutex_unlock(&pvm_mu);
    return 1;
}

PVM_API uint8_t *pvm_take(uint32_t *step)
{
    uint8_t *p = NULL;
    pthread_mutex_lock(&pvm_mu);
    if (pvm_ready) {
        int t = pvm_i_held; pvm_i_held = pvm_i_done; pvm_i_done = t;
        pvm_ready = 0;
        if (step) *step = pvm_ready_step;
        p = pvm_bufs[pvm_i_held];
    }
    pthread_mutex_unlock(&pvm_mu);
    return p;
}

static void stop_thread(void)
{
    pthread_mutex_lock(&pvm_mu);
    int was = pvm_started;
    pvm_quit = 1;
    pthread_cond_signal(&pvm_cv);
    pthread_mutex_unlock(&pvm_mu);
    if (was) pthread_join(pvm_thr, NULL);
    pvm_started = 0; pvm_busy = 0; pvm_ready = 0;
    for (int i = 0; i < 3; i++) { free(pvm_bufs[i]); pvm_bufs[i] = NULL; pvm_caps[i] = 0; }
}
#endif

PVM_API double pvm_draw_ms(void) { return pvm_ms; }
