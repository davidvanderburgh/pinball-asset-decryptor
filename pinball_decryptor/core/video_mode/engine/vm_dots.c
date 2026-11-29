/* vm_dots.c - the dots renderer (PAD-1676); see vm_dots.h. */
#include "vm_dots.h"
#include "vm_dots_tables.h"

#define VMD_FXONE 65536
#define VMD_SAMPLE_FX 348160              /* 5.3125 stage px a sample (1360 / 256 = 340 / 64), 16.16 */
#define VMD_HALF_FX 174080                /* a sample's middle */

static uint8_t VMD_S[VMD_SH][VMD_SW][3];  /* the samples: premultiplied over an opaque stage, so plain RGB */

static uint32_t vmd_m255(uint32_t a, uint32_t b)   /* a * b / 255, rounded, exact for 0..255 */
{
    uint32_t t = a * b + 128;
    return (t + (t >> 8)) >> 8;
}

static int64_t vmd_fdiv(int64_t a, int64_t b)      /* floor division, b > 0 */
{
    int64_t q = a / b;
    if ((a % b) && ((a < 0) != (b < 0))) q--;
    return q;
}

/* the first sample whose middle is at or past v, and the last at or before it (stage px 16.16, from the band's
 * left or top) */
static int32_t vmd_first_at(int64_t v) { return (int32_t)vmd_fdiv(v - VMD_HALF_FX + VMD_SAMPLE_FX - 1, VMD_SAMPLE_FX); }
static int32_t vmd_last_at(int64_t v) { return (int32_t)vmd_fdiv(v - VMD_HALF_FX, VMD_SAMPLE_FX); }

static void vmd_put(uint8_t *d, uint32_t r, uint32_t g, uint32_t b, uint32_t a, int add)
{
    if (add) {
        r += d[0]; g += d[1]; b += d[2];
        d[0] = (uint8_t)(r > 255 ? 255 : r); d[1] = (uint8_t)(g > 255 ? 255 : g); d[2] = (uint8_t)(b > 255 ? 255 : b);
    } else {
        uint32_t k = 255 - a;
        r += vmd_m255(d[0], k); g += vmd_m255(d[1], k); b += vmd_m255(d[2], k);
        d[0] = (uint8_t)(r > 255 ? 255 : r); d[1] = (uint8_t)(g > 255 ? 255 : g); d[2] = (uint8_t)(b > 255 ? 255 : b);
    }
}

static void vmd_fill_rect(int64_t x0, int64_t y0, int64_t x1, int64_t y1, uint32_t colour, int32_t alpha, int add)
{
    uint32_t a = vmd_m255(colour & 0xff, (uint32_t)alpha), r, g, b;
    int32_t i0, i1, j0, j1, i, j;
    if (!a && !add) return;
    r = vmd_m255(colour >> 24, a); g = vmd_m255((colour >> 16) & 0xff, a); b = vmd_m255((colour >> 8) & 0xff, a);
    i0 = vmd_first_at(x0); i1 = vmd_last_at(x1 - 1); j0 = vmd_first_at(y0); j1 = vmd_last_at(y1 - 1);
    if (i0 < 0) i0 = 0;
    if (j0 < 0) j0 = 0;
    if (i1 >= VMD_SW) i1 = VMD_SW - 1;
    if (j1 >= VMD_SH) j1 = VMD_SH - 1;
    for (j = j0; j <= j1; j++)
        for (i = i0; i <= i1; i++) vmd_put(VMD_S[j][i], r, g, b, a, add);
}

static int32_t vmd_draw_quad(const pm_vm_quad *q, int64_t shx, int64_t shy, const vm_dots_pic *p)
{
    int64_t kx = q->scale_x, ky = q->scale_y, sw = q->sw, sh = q->sh;
    int64_t cs = vm_cos(q->turn), sn = vm_sin(q->turn);
    int64_t axw = ((int64_t)q->ax * sw), ayh = ((int64_t)q->ay * sh);   /* the anchor in the box, source px 16.16 */
    int64_t lx[2], ly[2], minx = 0, maxx = 0, miny = 0, maxy = 0, A_x, A_y, dUi, dVi;
    uint32_t ta, tr, tg, tb;
    int32_t i0, i1, j0, j1, i, j, c;
    int add = q->blend == PM_BLEND_ADD;
    if (!kx || !ky || !sw || !sh || !p || !p->px) return 0;
    ta = vmd_m255(q->tint & 0xff, q->alpha);
    if (!ta && !add) return 0;
    if (q->tint == 0xFFFFFFFFu) tr = tg = tb = ta;
    else { tr = vmd_m255(q->tint >> 24, ta); tg = vmd_m255((q->tint >> 16) & 0xff, ta); tb = vmd_m255((q->tint >> 8) & 0xff, ta); }
    A_x = (int64_t)q->x + shx; A_y = (int64_t)q->y + shy;
    /* the box's corners about the anchor, scaled (stage px 16.16), as the WebGL backend places them */
    lx[0] = -(axw * kx) / VMD_FXONE; lx[1] = ((sw * VMD_FXONE - axw) * kx) / VMD_FXONE;
    ly[0] = -(ayh * ky) / VMD_FXONE; ly[1] = ((sh * VMD_FXONE - ayh) * ky) / VMD_FXONE;
    for (c = 0; c < 4; c++) {
        int64_t X = A_x + (lx[c & 1] * cs - ly[c >> 1] * sn) / VMD_FXONE;
        int64_t Y = A_y + (lx[c & 1] * sn + ly[c >> 1] * cs) / VMD_FXONE;
        if (!c || X < minx) minx = X;
        if (!c || X > maxx) maxx = X;
        if (!c || Y < miny) miny = Y;
        if (!c || Y > maxy) maxy = Y;
    }
    i0 = vmd_first_at(minx); i1 = vmd_last_at(maxx); j0 = vmd_first_at(miny); j1 = vmd_last_at(maxy);
    if (i0 < 0) i0 = 0;
    if (j0 < 0) j0 = 0;
    if (i1 >= VMD_SW) i1 = VMD_SW - 1;
    if (j1 >= VMD_SH) j1 = VMD_SH - 1;
    if (i0 > i1 || j0 > j1) return 0;
    /* a sample's place in the box (source px 16.16): u = (dx cs + dy sn) / kx + ax sw, v = (dy cs - dx sn) / ky + ay sh,
     * exact at each row's first sample, then stepped */
    dUi = (VMD_SAMPLE_FX * cs) / kx; dVi = -(VMD_SAMPLE_FX * sn) / ky;
    for (j = j0; j <= j1; j++) {
        int64_t dy = (int64_t)j * VMD_SAMPLE_FX + VMD_HALF_FX - A_y, dx = (int64_t)i0 * VMD_SAMPLE_FX + VMD_HALF_FX - A_x;
        int64_t u = (dx * cs + dy * sn) / kx + axw, v = (dy * cs - dx * sn) / ky + ayh;
        for (i = i0; i <= i1; i++, u += dUi, v += dVi) {
            int32_t tx, ty;
            const uint8_t *t;
            if (u < 0 || v < 0 || u >= sw * VMD_FXONE || v >= sh * VMD_FXONE) continue;
            tx = (int32_t)((q->sx + (u >> 16)) >> VMD_TEXEL_SHIFT);
            ty = (int32_t)((q->sy + (v >> 16)) >> VMD_TEXEL_SHIFT);
            if (tx >= p->w) tx = p->w - 1;
            if (ty >= p->h) ty = p->h - 1;
            t = p->px + ((size_t)ty * (size_t)p->w + (size_t)tx) * 4;
            if (!t[3] && !add) continue;
            vmd_put(VMD_S[j][i], vmd_m255(t[0], tr), vmd_m255(t[1], tg), vmd_m255(t[2], tb), vmd_m255(t[3], ta), add);
        }
    }
    return 1;
}

/* where a run of words goes: s samples a font pixel, its box left/top/w/h in samples. Words on the stage but
 * outside the band (the HUD along the stage's top and foot) are pinned to the panel's nearest edge, as a dot-matrix
 * game keeps its score in view, and a pinned run that would cover one pinned earlier at that edge moves a line in;
 * words off the stage stay off. */
#define VMD_PINS 16
typedef struct { int32_t left, top, w, h, s; } vmd_place;
static vmd_place vmd_pins[VMD_PINS];
static int32_t vmd_npins;
static int vmd_overlaps(const vmd_place *a, const vmd_place *b)
{
    return a->left < b->left + b->w && b->left < a->left + a->w && a->top < b->top + b->h && b->top < a->top + a->h;
}
static void vmd_place_words(const vm_wordrun *r, int64_t shx, int64_t shy, int64_t band_fx, vmd_place *p)
{
    int32_t lh = (int32_t)(r->line_h / VMD_SAMPLE_FX), s = (lh / 12) * 2, pinned = 0, k, tries;
    if (s < 2) s = 2;
    if (s > 8) s = 8;
    p->s = s; p->w = r->n * 4 * s - s; p->h = 5 * s;
    p->left = (int32_t)vmd_fdiv((int64_t)r->cx + shx - VMD_HALF_FX, VMD_SAMPLE_FX) - p->w / 2;
    p->top = (int32_t)vmd_fdiv((int64_t)r->cy + shy - band_fx - VMD_HALF_FX, VMD_SAMPLE_FX) - p->h / 2;
    if (r->cy >= 0 && r->cy < VM_FX(768)) {
        if (p->top < 0) { p->top = 0; pinned = 1; }
        if (p->top + p->h > VMD_SH) { p->top = VMD_SH - p->h; pinned = -1; }
    }
    if (r->cx >= 0 && r->cx < VM_FX(1360) && p->w <= VMD_SW) {
        if (p->left < 0) p->left = 0;
        if (p->left + p->w > VMD_SW) p->left = VMD_SW - p->w;
    }
    if (!pinned) return;
    for (tries = 0; tries < 3; tries++) {
        for (k = 0; k < vmd_npins && !vmd_overlaps(p, &vmd_pins[k]); k++);
        if (k == vmd_npins) break;
        p->top += pinned * (p->h + s);
    }
    if (vmd_npins < VMD_PINS) vmd_pins[vmd_npins++] = *p;
}

/* one run of words in the dot font at its place; grow > 0 draws the font grown by that many samples */
static void vmd_draw_words(const vm_wordrun *r, const vmd_place *p, uint32_t colour, int32_t grow)
{
    int32_t s = p->s, k, a;
    uint32_t r8, g8, b8;
    a = (int32_t)vmd_m255(colour & 0xff, (uint32_t)r->alpha);
    if (!a) return;
    r8 = vmd_m255(colour >> 24, (uint32_t)a); g8 = vmd_m255((colour >> 16) & 0xff, (uint32_t)a); b8 = vmd_m255((colour >> 8) & 0xff, (uint32_t)a);
    for (k = 0; k < r->n; k++) {
        int32_t ch = (unsigned char)r->s[k], row, col;
        if (ch >= 'a' && ch <= 'z') ch -= 32;
        if (ch < 32 || ch > 126) continue;
        for (row = 0; row < 5; row++)
            for (col = 0; col < 3; col++) {
                int32_t x0, y0, y, x;
                if (!(VMD_FONT[ch - 32][row] & (4 >> col))) continue;
                x0 = p->left + k * 4 * s + col * s; y0 = p->top + row * s;
                for (y = y0 - grow; y < y0 + s + grow; y++) {
                    if (y < 0 || y >= VMD_SH) continue;
                    for (x = x0 - grow; x < x0 + s + grow; x++)
                        if (x >= 0 && x < VMD_SW) vmd_put(VMD_S[y][x], r8, g8, b8, (uint32_t)a, 0);
                }
            }
    }
}

void vm_dots_cfg_init(vm_dots_cfg *c, int32_t band_top, int32_t panel, uint32_t mono_rgb)
{
    int32_t i;
    c->band_top = band_top; c->panel = panel; c->mono_rgb = mono_rgb;
    for (i = 0; i < VM_MAX_PHASES; i++) c->band_phase[i] = -1;
}

int32_t vm_dots_band(const vm_engine *e, const vm_dots_cfg *c)
{
    if (e->phase >= 0 && e->phase < VM_MAX_PHASES && c->band_phase[e->phase] >= 0) return c->band_phase[e->phase];
    return c->band_top;
}

int32_t vm_dots_render(const vm_engine *e, const vm_dots_pic *pics, int32_t npics, const vm_dots_cfg *cfg,
                       uint8_t out[VMD_W * VMD_H * 3])
{
    const pm_vm_list *L = &e->list;
    int64_t band_fx = (int64_t)vm_dots_band(e, cfg) * VMD_FXONE, shx = L->frame.shake_x, shy = L->frame.shake_y - band_fx;
    uint32_t clear = L->frame.clear, k, ri = 0;
    int32_t quads = 0, i, j;
    vmd_npins = 0;
    for (j = 0; j < VMD_SH; j++)
        for (i = 0; i < VMD_SW; i++) {
            VMD_S[j][i][0] = (uint8_t)(clear >> 24); VMD_S[j][i][1] = (uint8_t)(clear >> 16); VMD_S[j][i][2] = (uint8_t)(clear >> 8);
        }
    for (k = 0; k < L->n; k++) {
        const pm_vm_entry *en = &L->e[k];
        while (ri < (uint32_t)e->nwruns && e->wruns[ri].first < k) ri++;
        if (ri < (uint32_t)e->nwruns && e->wruns[ri].first == k) {    /* words: the dot font, not the glyphs */
            const vm_wordrun *r = &e->wruns[ri++];
            vmd_place p;
            vmd_place_words(r, L->frame.shake_x, L->frame.shake_y, band_fx, &p);
            if (r->outline) vmd_draw_words(r, &p, r->outline, 1);
            vmd_draw_words(r, &p, r->fill, 0);
            k += r->count - 1;
            continue;
        }
        if (en->tag == PM_VM_QUAD) {
            const pm_vm_quad *q = &en->u.q;
            if (q->atlas < npics) quads += vmd_draw_quad(q, shx, shy, &pics[q->atlas]);
        } else if (en->tag == PM_VM_BOX) {
            const pm_vm_box *b = &en->u.b;
            int64_t x0 = (int64_t)b->x + shx, y0 = (int64_t)b->y + shy;
            vmd_fill_rect(x0, y0, x0 + b->w, y0 + b->h, b->colour, 255, b->blend == PM_BLEND_ADD);
        }
    }
    if (L->frame.flash & 0xff)
        vmd_fill_rect(0, 0, (int64_t)VMD_SW * VMD_SAMPLE_FX, (int64_t)VMD_SH * VMD_SAMPLE_FX, L->frame.flash, 255, 0);
    /* each dot: its samples averaged in linear light, then the panel's levels */
    for (j = 0; j < VMD_H; j++)
        for (i = 0; i < VMD_W; i++) {
            uint32_t c[3], n;
            uint8_t *o = out + ((size_t)j * VMD_W + (size_t)i) * 3;
            for (n = 0; n < 3; n++) {
                uint32_t s = VMD_TO_LIN[VMD_S[2 * j][2 * i][n]] + VMD_TO_LIN[VMD_S[2 * j][2 * i + 1][n]]
                           + VMD_TO_LIN[VMD_S[2 * j + 1][2 * i][n]] + VMD_TO_LIN[VMD_S[2 * j + 1][2 * i + 1][n]];
                c[n] = VMD_TO_SRGB[(s + 2) / 4];
            }
            if (cfg->panel == VMD_MONO) {
                uint32_t y = (77 * c[0] + 150 * c[1] + 29 * c[2] + 128) >> 8, lv = (y * 15 + 127) / 255;
                o[0] = (uint8_t)(((cfg->mono_rgb >> 16) & 0xff) * lv / 15);
                o[1] = (uint8_t)(((cfg->mono_rgb >> 8) & 0xff) * lv / 15);
                o[2] = (uint8_t)((cfg->mono_rgb & 0xff) * lv / 15);
            } else
                for (n = 0; n < 3; n++) o[n] = (uint8_t)(((c[n] * 15 + 127) / 255) * 17);
        }
    return quads;
}
