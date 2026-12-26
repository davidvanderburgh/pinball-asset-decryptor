/* blkshow.h - a light show drawn over the playfield, as the Blocks editor's "Play a light show" makes one (PAD-2369)
 *
 * Spike 2's patterns (plugins/stern/block_modes.py _SHOW_C) for the makers whose runtime is C: Pinball Brothers
 * (tools/padvm/pbblocks.h) and Jersey Jack (tools/jjp_emu/jjpmodes.c). A show is a few steps, each a pattern over the
 * lamps' places; places are x 0-300 (left to right) and y 0-600 (the backbox end to the flippers), colours 0xRRGGBB. This
 * file has the colour of a place at a moment and which step it is; taking, painting and giving back the lamps is the
 * runtime's own.
 */
#ifndef BLKSHOW_H
#define BLKSHOW_H
#include <stdint.h>
#include <stddef.h>

/* a step: its pattern, ms, two colours, the place it centres on, its pace, the general lighting, its blend in */
typedef struct { int fx, ms, x, y, rate, gi, blend; uint32_t a, b; } bs_step_t;
/* in the order of FX_ORDER, tools/pb_modes/pbblocks.py */
enum { BS_BURST, BS_IMPLODE, BS_SWEEP_UP, BS_SWEEP_DOWN, BS_SWEEP_LR, BS_SWEEP_RL, BS_SPIN,
       BS_RAINBOW, BS_STROBE, BS_SPARKLE, BS_FIRE, BS_PULSE, BS_CHASE_RING, BS_FADE_OUT, BS_BOLTS,
       BS_SPIRAL_OUT, BS_SPIRAL_IN, BS_RIPPLE, BS_BOUNCE, BS_FADE_IN, BS_SOLID, BS_COUNT };
enum { BS_GI_KEEP, BS_GI_DARK, BS_GI_FLASH };                     /* the game's, off, flashing at the step's rate */
/* a show running: seconds, the step before (to blend from) */
typedef struct { int on, step, left, forever; double t0, step_t0; const bs_step_t *prev; unsigned seed; } bs_run_t;

#define BS_RGB(r, g, b) ((uint32_t)(((r) << 16) | ((g) << 8) | (b)))

static uint32_t bs_mix(uint32_t a, uint32_t b, int f256)
{
    int k, out = 0;
    if (f256 < 0) f256 = 0;
    if (f256 > 256) f256 = 256;
    for (k = 0; k < 3; k++) {
        int ca = (int)((a >> (16 - 8 * k)) & 255u), cb = (int)((b >> (16 - 8 * k)) & 255u);
        out |= ((ca + (cb - ca) * f256 / 256) & 255) << (16 - 8 * k);
    }
    return (uint32_t)out;
}

static uint32_t bs_scale(uint32_t c, int f256) { return bs_mix(0, c, f256); }

static uint32_t bs_hue(int h)
{
    int s = ((h % 1536) + 1536) % 1536, i = s / 256, f = s % 256;
    switch (i) {
    case 0: return BS_RGB(255, f, 0);
    case 1: return BS_RGB(255 - f, 255, 0);
    case 2: return BS_RGB(0, 255, f);
    case 3: return BS_RGB(0, 255 - f, 255);
    case 4: return BS_RGB(f, 0, 255);
    default: return BS_RGB(255, 0, 255 - f);
    }
}

static unsigned bs_rand(unsigned *seed)
{
    *seed = *seed * 1103515245u + 12345u;
    return (*seed >> 16) & 0x7fffu;
}

static int bs_isqrt(int v)
{
    int r = 0, bit = 1 << 14;
    if (v <= 0) return 0;
    while (bit > v) bit >>= 2;
    while (bit) {
        if (v >= r + bit) { v -= r + bit; r = (r >> 1) + bit; } else r >>= 1;
        bit >>= 2;
    }
    return r;
}

static int bs_angle(int dx, int dy)
{
    int ax = dx < 0 ? -dx : dx, ay = dy < 0 ? -dy : dy, a;
    if (!ax && !ay) return 0;
    a = ax >= ay ? (ay * 192) / (ax ? ax : 1) : 384 - (ax * 192) / (ay ? ay : 1);
    if (dx < 0) a = 768 - a;
    if (dy < 0) a = 1536 - a;
    return a % 1536;
}

static uint32_t bs_colour(unsigned *seed, const bs_step_t *st, int x, int y, int idx, unsigned t)
{
    int f = st->ms ? (int)((unsigned long)t * 256u / (unsigned)st->ms) : 256;
    int dx = x - st->x, dy = y - st->y, d, r, w, v;
    unsigned rate = st->rate > 0 ? (unsigned)st->rate : 100u;
    switch (st->fx) {
    case BS_BURST:
    case BS_IMPLODE:
        d = bs_isqrt(dx * dx + dy * dy);
        r = st->fx == BS_BURST ? f * 700 / 256 : (256 - f) * 700 / 256;
        w = d - r;
        if (w > 0 && w < 60) return bs_scale(st->a, 256 - w * 4);
        if (w <= 0 && w > -140) return bs_mix(st->a, st->b, -w * 256 / 140);
        return w <= 0 ? st->b : 0;
    case BS_SWEEP_UP:
    case BS_SWEEP_DOWN:
        r = st->fx == BS_SWEEP_UP ? 640 - f * 720 / 256 : f * 720 / 256 - 40;
        w = st->fx == BS_SWEEP_UP ? y - r : r - y;
        if (w >= 0 && w < 50) return st->a;
        if (w >= 50) return bs_mix(st->a, st->b, (w - 50) * 3);
        return 0;
    case BS_SWEEP_LR:
    case BS_SWEEP_RL:
        r = st->fx == BS_SWEEP_LR ? f * 380 / 256 - 40 : 340 - f * 380 / 256;
        w = st->fx == BS_SWEEP_LR ? r - x : x - r;
        if (w >= 0 && w < 30) return st->a;
        if (w >= 30) return bs_mix(st->a, st->b, (w - 30) * 4);
        return 0;
    case BS_SPIN:
        v = (bs_angle(dx, dy) - (int)(t * 1536u / (rate * 8u))) % 1536;
        if (v < 0) v += 1536;
        return v < 160 ? st->a : v < 400 ? bs_mix(st->a, st->b, (v - 160) * 256 / 240) : st->b;
    case BS_RAINBOW:
        return bs_hue(bs_angle(dx, dy) + (int)(t * 1536u / (rate * 10u)) + bs_isqrt(dx * dx + dy * dy) * 2);
    case BS_STROBE:
        return (t / rate) % 2 ? st->b : st->a;
    case BS_SPARKLE:
        return ((bs_rand(seed) + (unsigned)idx * 7u) % 100u) < 18u ? st->a : st->b;
    case BS_FIRE:
        v = (int)(bs_rand(seed) % 90u);
        w = (600 - y) * 256 / 600;
        return bs_scale(bs_mix(st->b, st->a, w + v - 45), 150 + v);
    case BS_PULSE:
        v = (int)((t % (rate * 2u)) * 512u / (rate * 2u));
        v = v < 256 ? v : 512 - v;
        return bs_mix(st->b, st->a, v);
    case BS_CHASE_RING:
        v = (bs_angle(dx, dy) * 12 / 1536 + 12 - (int)((t / rate) % 12u)) % 12;
        return v == 0 ? st->a : v == 1 ? bs_scale(st->a, 110) : st->b;
    case BS_FADE_OUT:
        return bs_scale(st->a, 256 - f);
    case BS_BOLTS:
        v = (int)((t / rate) % 5u);
        r = 40 + v * 55 + (int)((unsigned)(y * 13 + v * 71) % 40u) - 20;
        w = x - r;
        if (w < 0) w = -w;
        return w < 18 && (t % rate) < rate * 2 / 3 ? st->a : st->b;
    case BS_SPIRAL_OUT:
    case BS_SPIRAL_IN:
        d = bs_isqrt(dx * dx + dy * dy) + bs_angle(dx, dy) * 140 / 1536;
        r = st->fx == BS_SPIRAL_OUT ? f * 840 / 256 : (256 - f) * 840 / 256;
        w = d - r;
        if (w > 0 && w < 60) return bs_scale(st->a, 256 - w * 4);
        if (w <= 0 && w > -140) return bs_mix(st->a, st->b, -w * 256 / 140);
        return w <= 0 ? st->b : 0;
    case BS_RIPPLE:
        d = bs_isqrt(dx * dx + dy * dy);
        v = ((d * 256 / 140 - (int)(t * 256u / rate)) % 256 + 256) % 256;
        return bs_mix(st->a, st->b, v < 128 ? v * 2 : (256 - v) * 2);
    case BS_BOUNCE:
        v = f < 128 ? f * 2 : (256 - f) * 2;
        r = v * 380 / 256 - 40;
        w = x - r;
        if (w < 0) w = -w;
        if (w < 30) return st->a;
        return bs_mix(st->a, st->b, (w - 30) * 4);
    case BS_FADE_IN:
        return bs_scale(st->a, f);
    case BS_SOLID:
        return st->a;
    }
    return 0;
}

/* the show's colour at a place now: this step's pattern, blended in from the last one's end */
static uint32_t bs_now(bs_run_t *r, const bs_step_t *steps, int x, int y, int idx, unsigned t)
{
    const bs_step_t *st = &steps[r->step];
    uint32_t c = bs_colour(&r->seed, st, x, y, idx, t);
    if (st->blend > 0 && t < (unsigned)st->blend)
        c = bs_mix(r->prev ? bs_colour(&r->seed, r->prev, x, y, idx, (unsigned)r->prev->ms) : 0u, c,
                   (int)(t * 256u / (unsigned)st->blend));
    return c;
}

/* a show from its start at `now` (seconds): `rep` times, or on and on (rep <= 0 while `may_loop`) */
static void bs_start(bs_run_t *r, int rep, int may_loop, double now)
{
    r->on = 1;
    r->step = 0;
    r->prev = NULL;
    r->left = rep > 0 ? rep : 1;
    r->forever = rep <= 0 && may_loop;
    r->t0 = r->step_t0 = now;
    r->seed = (unsigned)(unsigned long long)(now * 1000.0) | 1u;
}

/* its step now; 0 when the show is over (the caller gives the lamps back), else 1 with *t = ms into the step */
static int bs_tick(bs_run_t *r, const bs_step_t *steps, int n, double now, unsigned *t)
{
    if (n < 1) return 0;
    while (r->step < n && (now - r->step_t0) * 1000.0 >= steps[r->step].ms) {
        r->step_t0 += (steps[r->step].ms > 0 ? steps[r->step].ms : 1) / 1000.0;
        r->prev = &steps[r->step];
        r->step++;
        if (r->step >= n && (r->forever || r->left > 1)) {
            if (!r->forever) r->left--;
            r->step = 0;
        }
    }
    if (r->step >= n) return 0;
    *t = now > r->step_t0 ? (unsigned)((now - r->step_t0) * 1000.0) : 0u;
    return 1;
}

/* is a step's general lighting lit now (its flash; BS_GI_DARK never) */
static int bs_gi_lit(const bs_step_t *st, unsigned t)
{
    return st->gi == BS_GI_FLASH && !((t / (unsigned)(st->rate > 0 ? st->rate : 100)) % 2);
}

#endif
