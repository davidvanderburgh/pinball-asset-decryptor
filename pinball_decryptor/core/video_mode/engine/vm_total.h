/* vm_total.h - the points a video mode play paid, on its last frame at its end (PAD-1849; Stern's own is PAD-1835).
 *
 * When a play is won or lost the runtime keeps its last frame on the glass for VMT_MS with a band across the middle:
 * "TOTAL" over the points it paid (with a comma every three digits), faded in over VMT_FADE_MS, and only then does the
 * game have its screen back. Stern's runtime (vm_runtime.h) draws it in the card's prompt font; a runtime with no font
 * of its own draws it with the small pixel font here: vm_host.c (pvm_total, every runtime that draws through
 * libpadvm) and the CGC runtime's dots (vm_cgc_runtime.h).
 *
 * Header only, static inline functions: nothing changes for a file that does not call them. No floats, no malloc, no stdio
 * (the engine's rules). */
#ifndef VM_TOTAL_H
#define VM_TOTAL_H

#include <stdint.h>

#define VMT_MS 3000u                 /* the last frame and its total stay this long */
#define VMT_FADE_MS 250u             /* the band fades in over this */
#define VMT_WORDS "TOTAL"
#define VMT_GH 7                     /* the font's rows */
#define VMT_RGB_BAND 0x000001u       /* the band (0xRRGGBB), at 78% */
#define VMT_RGB_EDGE 0xffd228u       /* its edges and the points: the SHOOT THE SCOOP banner's yellow */
#define VMT_RGB_WORDS 0xffffffu

/* a glyph: its width in font px and VMT_GH rows, each row's bits from 0x10 (its left column) */
typedef struct { char c; uint8_t w; uint8_t row[VMT_GH]; } vmt_glyph;
static const vmt_glyph VMT_FONT[] = {
    { 'T', 5, { 0x1f, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04 } },
    { 'O', 5, { 0x0e, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0e } },
    { 'A', 5, { 0x0e, 0x11, 0x11, 0x1f, 0x11, 0x11, 0x11 } },
    { 'L', 5, { 0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1f } },
    { '0', 5, { 0x0e, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0e } },
    { '1', 5, { 0x04, 0x0c, 0x04, 0x04, 0x04, 0x04, 0x0e } },
    { '2', 5, { 0x0e, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1f } },
    { '3', 5, { 0x1f, 0x02, 0x04, 0x02, 0x01, 0x11, 0x0e } },
    { '4', 5, { 0x02, 0x06, 0x0a, 0x12, 0x1f, 0x02, 0x02 } },
    { '5', 5, { 0x1f, 0x10, 0x1e, 0x01, 0x01, 0x11, 0x0e } },
    { '6', 5, { 0x06, 0x08, 0x10, 0x1e, 0x11, 0x11, 0x0e } },
    { '7', 5, { 0x1f, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08 } },
    { '8', 5, { 0x0e, 0x11, 0x11, 0x0e, 0x11, 0x11, 0x0e } },
    { '9', 5, { 0x0e, 0x11, 0x11, 0x0f, 0x01, 0x02, 0x0c } },
    { ',', 2, { 0x00, 0x00, 0x00, 0x00, 0x18, 0x08, 0x10 } },
    { '-', 5, { 0x00, 0x00, 0x00, 0x0e, 0x00, 0x00, 0x00 } },
    { ' ', 3, { 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00 } },
};

static inline const vmt_glyph *vmt_glyph_of(char c)
{
    unsigned i;
    for (i = 0; i < sizeof VMT_FONT / sizeof VMT_FONT[0]; i++)
        if (VMT_FONT[i].c == c) return &VMT_FONT[i];
    return &VMT_FONT[sizeof VMT_FONT / sizeof VMT_FONT[0] - 1];
}

/* n with a comma every three digits (as the Stern runtime's total) */
static inline void vmt_points(long long n, char *out, unsigned room)
{
    char d[32];
    unsigned i = 0, o = 0, k;
    unsigned long long u = n < 0 ? (unsigned long long)0 - (unsigned long long)n : (unsigned long long)n;
    if (!room) return;
    do { d[i++] = (char)('0' + u % 10u); u /= 10u; } while (u && i < sizeof d);
    if (n < 0 && o + 1 < room) out[o++] = '-';
    for (k = i; k > 0 && o + 1 < room; k--) {
        out[o++] = d[k - 1];
        if (k > 1 && (k - 1) % 3 == 0 && o + 1 < room) out[o++] = ',';
    }
    out[o] = 0;
}

/* the words' width in font px (one blank column between glyphs) */
static inline int vmt_width(const char *s)
{
    int w = 0;
    for (; *s; s++) w += vmt_glyph_of(*s)->w + (s[1] ? 1 : 0);
    return w;
}

/* each lit font px of the words, its left column at x 0 and its top row at y 0: put(ctx, x, y) */
static inline void vmt_text(const char *s, void (*put)(void *ctx, int x, int y), void *ctx)
{
    int x0 = 0, r, c;
    for (; *s; s++) {
        const vmt_glyph *g = vmt_glyph_of(*s);
        for (r = 0; r < VMT_GH; r++)
            for (c = 0; c < g->w; c++)
                if (g->row[r] & (0x10 >> c)) put(ctx, x0 + c, r);
        x0 += g->w + 1;
    }
}

/* the band's fade, 0..256, `ms` into the total */
static inline int vmt_alpha256(unsigned long ms) { return ms >= VMT_FADE_MS ? 256 : (int)(ms * 256u / VMT_FADE_MS); }

/* ---- on a 128 x 32 dot panel (vm_dots_render's dots: RGB, rows top down): the band over rows 2-29, "TOTAL" at
 * one dot a font px, the points at two when they fit (else one). A mono panel's dots stay its dot colour. */
#define VMT_DW 128
#define VMT_DH 32
typedef struct { uint8_t *out; int x, y, k, a; uint32_t rgb; } vmt_dpen;

static inline void vmt_dot_mix(uint8_t *o, uint32_t rgb, int a256)
{
    int n;
    for (n = 0; n < 3; n++) {
        unsigned c = (rgb >> (16 - 8 * n)) & 0xffu;
        o[n] = (uint8_t)((o[n] * (unsigned)(256 - a256) + c * (unsigned)a256) >> 8);
    }
}

static inline void vmt_dot_put(void *ctx, int x, int y)
{
    const vmt_dpen *p = (const vmt_dpen *)ctx;
    int i, j;
    for (j = 0; j < p->k; j++)
        for (i = 0; i < p->k; i++) {
            int X = p->x + x * p->k + i, Y = p->y + y * p->k + j;
            if (X >= 0 && X < VMT_DW && Y >= 0 && Y < VMT_DH) vmt_dot_mix(p->out + (Y * VMT_DW + X) * 3, p->rgb, p->a);
        }
}

static inline void vmt_dot_words(uint8_t *out, const char *s, int y, int k, uint32_t rgb, int a256)
{
    vmt_dpen p;
    p.out = out; p.k = k; p.a = a256; p.rgb = rgb;
    p.x = (VMT_DW - vmt_width(s) * k) / 2; p.y = y;
    vmt_text(s, vmt_dot_put, &p);
}

static inline uint32_t vmt_scale_rgb(uint32_t rgb, unsigned lv15)
{
    return (((rgb >> 16) & 0xffu) * lv15 / 15u) << 16 | (((rgb >> 8) & 0xffu) * lv15 / 15u) << 8 | (rgb & 0xffu) * lv15 / 15u;
}

/* mono 0: a colour panel (16 levels a channel); 1: mono, in mono_rgb (0xRRGGBB) */
static inline void vmt_dots(uint8_t *out, long long points, int a256, int mono, uint32_t mono_rgb)
{
    char num[40];
    int x, y, k, n, band = a256 * 200 / 256;               /* the band at 78% */
    uint32_t words = mono ? mono_rgb : VMT_RGB_WORDS, pts = mono ? mono_rgb : VMT_RGB_EDGE;
    uint32_t edge = mono ? vmt_scale_rgb(mono_rgb, 10) : VMT_RGB_EDGE;
    vmt_points(points, num, sizeof num);
    for (y = 2; y <= 29; y++)
        for (x = 0; x < VMT_DW; x++)
            vmt_dot_mix(out + (y * VMT_DW + x) * 3, y == 2 || y == 29 ? edge : 0, y == 2 || y == 29 ? a256 : band);
    vmt_dot_words(out, VMT_WORDS, 5, 1, words, a256);
    k = vmt_width(num) * 2 <= VMT_DW - 4 ? 2 : 1;
    vmt_dot_words(out, num, k == 2 ? 13 : 17, k, pts, a256);
    if (!mono)                                             /* the panel's 16 levels a channel */
        for (n = 0; n < VMT_DW * VMT_DH * 3; n++) out[n] = (uint8_t)(((out[n] * 15u + 127u) / 255u) * 17u);
}

#endif
