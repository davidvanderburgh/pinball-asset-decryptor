/* padvm_select.h - MODE SELECT for a video mode runtime that draws its own screen (PAD-2107; Barrels of Fun's
 * padvm_fast.c). With two or more of the card's own video modes, the start (both flipper buttons held, the ball in
 * the shooter lane) opens this list instead of always starting the first by name: the flipper buttons move the bar,
 * Action picks, and when the time runs out the highlighted one starts.
 *
 * Here only the picture, painted into a premultiplied RGBA frame the size of the play's screen: the frame picture
 * made with the image generator (make_select_look.py; a plain panel without it) and the words in IBM Plex Sans
 * Condensed (padvm_select_font.h; small letters are drawn as capitals). Header only, static functions, no stdio and
 * no malloc: the runtime owns the frame, and tests/test_pad2107_mode_select.py
 * compiles it alone to read the pixels back. */
#ifndef PADVM_SELECT_H
#define PADVM_SELECT_H

#include <stdint.h>
#include <string.h>

#define SELP_HEAD "CHOOSE A MODE"
#define SELP_ROWS 5                     /* rows shown at once; the list scrolls to keep the bar in them */
#define SELP_RGB_EDGE 0xffb04au         /* the heading, the bar and the plain panel's edge: the frame's amber glow */
#define SELP_RGB_BAR_HI 0xffd27au       /* the bar's top; it shades down to SELP_RGB_EDGE */
#define SELP_RGB_TEXT 0xf4f4f4u
#define SELP_RGB_BAR_TEXT 0x1a1208u
#define SELP_RGB_FOOT 0xa8b0c0u

#include "padvm_select_font.h"

/* the frame picture (select_panel.png, made with the image generator; $PADVM_DIR/_select_panel.rgba on the
 * machine): premultiplied RGBA w x h, the words go inside (ix0, iy0)-(ix1, iy1). px NULL: a plain panel instead */
typedef struct { const uint8_t *px; int w, h, ix0, iy0, ix1, iy1; } selp_panel;

static const self_glyph *selp_glyph_of(char c)
{
    if (c >= 'a' && c <= 'z') c = (char)(c - 32);
    for (unsigned i = 0; i < sizeof SELF_GLYPHS / sizeof SELF_GLYPHS[0]; i++)
        if (SELF_GLYPHS[i].c == c) return &SELF_GLYPHS[i];
    return &SELF_GLYPHS[36];                                 /* anything else: a space */
}

/* the width of s in the font's own px (SELF_PX tall) */
static int selp_width(const char *s)
{
    int w = 0;
    for (; *s; s++) w += selp_glyph_of(*s)->adv;
    return w;
}

/* one premultiplied pixel laid over what the frame holds: out = src + dst (1 - a) */
static void selp_over(uint8_t *p, unsigned r, unsigned g, unsigned b, unsigned a)
{
    unsigned keep = 255u - a;
    p[0] = (uint8_t)(r + p[0] * keep / 255u); p[1] = (uint8_t)(g + p[1] * keep / 255u);
    p[2] = (uint8_t)(b + p[2] * keep / 255u); p[3] = (uint8_t)(a + p[3] * keep / 255u);
}

/* a box of one colour (a256 of 256) over the frame */
static void selp_rect(uint8_t *fb, int W, int H, int x0, int y0, int x1, int y1, uint32_t rgb, int a256)
{
    if (x0 < 0) x0 = 0; if (y0 < 0) y0 = 0; if (x1 > W) x1 = W; if (y1 > H) y1 = H;
    if (a256 > 256) a256 = 256;
    unsigned a = 255u * (unsigned)a256 / 256u;
    for (int y = y0; y < y1; y++) {
        uint8_t *p = fb + ((size_t)y * (size_t)W + (size_t)x0) * 4u;
        for (int x = x0; x < x1; x++, p += 4)
            selp_over(p, (rgb >> 16 & 255) * a / 255u, (rgb >> 8 & 255) * a / 255u, (rgb & 255) * a / 255u, a);
    }
}

/* the highlight bar: rounded ends, shaded from SELP_RGB_BAR_HI at the top to SELP_RGB_EDGE */
static void selp_bar(uint8_t *fb, int W, int H, int x0, int y0, int x1, int y1)
{
    int h = y1 - y0, rad = h / 2;
    for (int y = y0; y < y1; y++) {
        if (y < 0 || y >= H) continue;
        int t = (y - y0) * 256 / (h > 1 ? h - 1 : 1);
        unsigned r = (unsigned)(((SELP_RGB_BAR_HI >> 16 & 255) * (256 - t) + (SELP_RGB_EDGE >> 16 & 255) * t) / 256);
        unsigned g = (unsigned)(((SELP_RGB_BAR_HI >> 8 & 255) * (256 - t) + (SELP_RGB_EDGE >> 8 & 255) * t) / 256);
        unsigned b = (unsigned)(((SELP_RGB_BAR_HI & 255) * (256 - t) + (SELP_RGB_EDGE & 255) * t) / 256);
        int dy = y - y0 - rad, in = rad * rad - dy * dy, cut = 0;
        while (cut < rad && (rad - cut) * (rad - cut) > in) cut++;   /* the round ends: a circle of radius rad */
        for (int x = x0 + rad - (rad - cut); x < x1 - rad + (rad - cut); x++) {
            if (x < 0 || x >= W) continue;
            selp_over(fb + ((size_t)y * (size_t)W + (size_t)x) * 4u, r, g, b, 255u);
        }
    }
}

/* the coverage of a glyph at dest px (dx, dy) of a box sc times the font's size: the mean of what it covers */
static unsigned selp_cov(const self_glyph *g, int dx, int dy, int sc256)
{
    int sx0 = dx * 256 / sc256, sx1 = (dx + 1) * 256 / sc256, sy0 = dy * 256 / sc256, sy1 = (dy + 1) * 256 / sc256;
    if (sx1 <= sx0) sx1 = sx0 + 1;
    if (sy1 <= sy0) sy1 = sy0 + 1;
    unsigned sum = 0, n = 0;
    for (int y = sy0; y < sy1; y++)
        for (int x = sx0; x < sx1; x++, n++)
            if (x < g->w && y < g->h) sum += SELF_DATA[g->at + y * g->w + x];
    return n ? sum / n : 0;
}

/* s centred on cx, its letters px tall from the top at y (shrunk to fit in `room`), with a soft shadow if shadow */
static void selp_text(uint8_t *fb, int W, int H, const char *s, int cx, int y, int px, int room, uint32_t rgb,
                      int shadow)
{
    int wide = selp_width(s);
    if (wide <= 0 || px <= 0) return;
    if (wide * px / SELF_PX > room) px = room * SELF_PX / wide;
    int sc256 = px * 256 / SELF_PX;
    if (sc256 < 16) return;
    int x = cx - wide * px / SELF_PX / 2, top = y;
    for (int pass = shadow ? 0 : 1; pass < 2; pass++) {
        int off = pass ? 0 : (px / 16 > 1 ? px / 16 : 1), xx = x;
        uint32_t ink = pass ? rgb : 0x000000u;
        for (const char *q = s; *q; q++) {
            const self_glyph *g = selp_glyph_of(*q);
            int gx = xx + g->x * sc256 / 256 + off, gy = top + g->y * sc256 / 256 + off;
            int gw = (g->w * sc256 + 255) / 256, gh = (g->h * sc256 + 255) / 256;
            for (int dy = 0; dy < gh; dy++) {
                int fy = gy + dy;
                if (fy < 0 || fy >= H) continue;
                for (int dx = 0; dx < gw; dx++) {
                    int fx = gx + dx;
                    if (fx < 0 || fx >= W) continue;
                    unsigned a = selp_cov(g, dx, dy, sc256);
                    if (!pass) a = a * 150u / 255u;
                    if (!a) continue;
                    selp_over(fb + ((size_t)fy * (size_t)W + (size_t)fx) * 4u, (ink >> 16 & 255) * a / 255u,
                              (ink >> 8 & 255) * a / 255u, (ink & 255) * a / 255u, a);
                }
            }
            xx += g->adv * sc256 / 256;
        }
    }
}

/* the frame picture drawn into (x0, y0) w x h of the frame, sampled between its pixels */
static void selp_picture(uint8_t *fb, int W, int H, const selp_panel *pn, int x0, int y0, int w, int h)
{
    for (int y = 0; y < h; y++) {
        int fy = y0 + y;
        if (fy < 0 || fy >= H) continue;
        int sy = (int)(((long long)y * 256 + 128) * pn->h / h) - 128;
        if (sy < 0) sy = 0;
        int y1 = sy >> 8, ty = sy & 255, y2 = y1 + 1 < pn->h ? y1 + 1 : y1;
        for (int x = 0; x < w; x++) {
            int fx = x0 + x;
            if (fx < 0 || fx >= W) continue;
            int sx = (int)(((long long)x * 256 + 128) * pn->w / w) - 128;
            if (sx < 0) sx = 0;
            int x1 = sx >> 8, tx = sx & 255, x2 = x1 + 1 < pn->w ? x1 + 1 : x1;
            const uint8_t *a = pn->px + ((size_t)y1 * pn->w + x1) * 4, *b = pn->px + ((size_t)y1 * pn->w + x2) * 4,
                          *c = pn->px + ((size_t)y2 * pn->w + x1) * 4, *d = pn->px + ((size_t)y2 * pn->w + x2) * 4;
            unsigned v[4];
            for (int k = 0; k < 4; k++) {
                unsigned top = a[k] * (256u - tx) + b[k] * (unsigned)tx, bot = c[k] * (256u - tx) + d[k] * (unsigned)tx;
                v[k] = (top * (256u - ty) + bot * (unsigned)ty) >> 16;
            }
            if (v[3]) selp_over(fb + ((size_t)fy * (size_t)W + (size_t)fx) * 4u, v[0], v[1], v[2], v[3]);
        }
    }
}

/* the top row shown, so the bar (hi) is always in the SELP_ROWS shown */
static int selp_first(int n, int hi)
{
    int first = hi - SELP_ROWS / 2;
    if (first > n - SELP_ROWS) first = n - SELP_ROWS;
    return first < 0 ? 0 : first;
}

/* the whole picture into fb (W x H, cleared first): the frame, the heading, the names (the bar on hi) and a foot
 * with the buttons and the seconds left. pn NULL or without pixels: a plain panel. Returns the bar's top row in the
 * frame (the tests read it), -1 for nothing drawn */
static int selp_paint(uint8_t *fb, int W, int H, const char *head, const char (*names)[64], int n, int hi,
                      int secs, const char *pick_button, const selp_panel *pn)
{
    memset(fb, 0, (size_t)W * (size_t)H * 4u);
    if (n <= 0 || W < 40 || H < 40) return -1;
    int rows = n < SELP_ROWS ? n : SELP_ROWS, first = selp_first(n, hi);
    int pw = W * 3 / 4, ph, ix0, iy0, ix1, iy1;
    if (pn && pn->px && pn->w > 0 && pn->h > 0) {
        ph = pw * pn->h / pn->w;
        if (ph > H * 9 / 10) { ph = H * 9 / 10; pw = ph * pn->w / pn->h; }
    } else
        ph = pw * 9 / 17;
    int px = (W - pw) / 2, py = (H - ph) / 2, cx = W / 2;
    if (pn && pn->px && pn->w > 0 && pn->h > 0) {
        selp_picture(fb, W, H, pn, px, py, pw, ph);
        ix0 = px + pn->ix0 * pw / pn->w; ix1 = px + pn->ix1 * pw / pn->w;
        iy0 = py + pn->iy0 * ph / pn->h; iy1 = py + pn->iy1 * ph / pn->h;
    } else {
        int e = H / 240 > 1 ? H / 240 : 1;
        selp_rect(fb, W, H, px, py, px + pw, py + ph, SELP_RGB_EDGE, 256);
        selp_rect(fb, W, H, px + e, py + e, px + pw - e, py + ph - e, 0x000000u, 256);
        selp_rect(fb, W, H, px + e, py + e, px + pw - e, py + ph - e, 0x0c1424u, 200);
        ix0 = px + 3 * e; iy0 = py + 3 * e; ix1 = px + pw - 3 * e; iy1 = py + ph - 3 * e;
    }
    int ih = iy1 - iy0, iw = ix1 - ix0;
    int line = ih * 10 / ((SELP_ROWS + 2) * 10 + 8);         /* the heading, five rows and the foot, a little air */
    int big = line * 72 / 100, head_px = line * 80 / 100, foot_px = line * 42 / 100;
    int y = iy0 + line * 3 / 10;
    selp_text(fb, W, H, head && *head ? head : SELP_HEAD, cx, y, head_px, iw - line, SELP_RGB_EDGE, 1);
    y += line + line * 2 / 10;
    selp_rect(fb, W, H, ix0 + iw / 6, y - line * 2 / 10, ix1 - iw / 6, y - line * 2 / 10 + (H / 360 > 1 ? H / 360 : 1),
              SELP_RGB_EDGE, 120);
    y += (SELP_ROWS - rows) * line / 2;                       /* fewer rows: the ones there are in the middle */
    int bar = -1, bw = iw * 82 / 100;
    for (int i = first; i < first + rows; i++) {
        uint32_t ink = SELP_RGB_TEXT;
        int ty = y + (line - big) / 2;
        if (i == hi) {
            bar = y + line / 12;
            selp_bar(fb, W, H, cx - bw / 2, bar, cx + bw / 2, y + line - line / 12);
            ink = SELP_RGB_BAR_TEXT;
        }
        selp_text(fb, W, H, names[i], cx, ty, big, bw - line, ink, i != hi);
        y += line;
    }
    char foot[64], num[8];
    int m = 0, s = secs < 0 ? 0 : secs > 99 ? 99 : secs;
    if (s >= 10) num[m++] = (char)('0' + s / 10);
    num[m++] = (char)('0' + s % 10);
    num[m] = 0;
    strcpy(foot, "FLIPPERS MOVE   ");
    strncat(foot, pick_button && *pick_button ? pick_button : "ACTION", 20);
    strcat(foot, " PICKS   ");
    strcat(foot, num);
    selp_text(fb, W, H, foot, cx, iy1 - line * 7 / 10, foot_px, iw - line, SELP_RGB_FOOT, 1);
    return bar;
}

#endif
