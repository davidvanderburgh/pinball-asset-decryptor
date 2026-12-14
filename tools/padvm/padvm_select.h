/* padvm_select.h - MODE SELECT for a video mode runtime that draws its own screen (PAD-2107; Barrels of Fun's
 * padvm_fast.c). With two or more of the card's own video modes, the start (both flipper buttons held, the ball in
 * the shooter lane) opens this list instead of always starting the first by name: the flipper buttons move the bar,
 * Action picks, and when the time runs out the highlighted one starts.
 *
 * Here only the picture: a panel painted into a premultiplied RGBA frame the size of the play's screen, with a 5x7
 * pixel font of its own (capitals, digits, a little punctuation; small letters are drawn as capitals). Header only,
 * static functions, no stdio and no malloc: the runtime owns the frame, and tests/test_pad2107_mode_select.py
 * compiles it alone to read the pixels back. */
#ifndef PADVM_SELECT_H
#define PADVM_SELECT_H

#include <stdint.h>
#include <string.h>

#define SELP_HEAD "CHOOSE A MODE"
#define SELP_ROWS 5                     /* rows shown at once; the list scrolls to keep the bar in them */
#define SELP_GH 7                       /* the font's rows */
#define SELP_RGB_EDGE 0xffd228u         /* the edges, the heading and the bar: the TOTAL band's yellow (vm_total.h) */
#define SELP_RGB_TEXT 0xffffffu
#define SELP_RGB_BAR_TEXT 0x101010u
#define SELP_RGB_FOOT 0xb4b4b4u

typedef struct { char c; uint8_t w; uint8_t row[SELP_GH]; } selp_glyph;
static const selp_glyph SELP_FONT[] = {
    { 'A', 5, { 0x0e, 0x11, 0x11, 0x1f, 0x11, 0x11, 0x11 } }, { 'B', 5, { 0x1e, 0x11, 0x11, 0x1e, 0x11, 0x11, 0x1e } },
    { 'C', 5, { 0x0e, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0e } }, { 'D', 5, { 0x1e, 0x11, 0x11, 0x11, 0x11, 0x11, 0x1e } },
    { 'E', 5, { 0x1f, 0x10, 0x10, 0x1e, 0x10, 0x10, 0x1f } }, { 'F', 5, { 0x1f, 0x10, 0x10, 0x1e, 0x10, 0x10, 0x10 } },
    { 'G', 5, { 0x0e, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0f } }, { 'H', 5, { 0x11, 0x11, 0x11, 0x1f, 0x11, 0x11, 0x11 } },
    { 'I', 3, { 0x1c, 0x08, 0x08, 0x08, 0x08, 0x08, 0x1c } }, { 'J', 5, { 0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0c } },
    { 'K', 5, { 0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11 } }, { 'L', 5, { 0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1f } },
    { 'M', 5, { 0x11, 0x1b, 0x15, 0x15, 0x11, 0x11, 0x11 } }, { 'N', 5, { 0x11, 0x11, 0x19, 0x15, 0x13, 0x11, 0x11 } },
    { 'O', 5, { 0x0e, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0e } }, { 'P', 5, { 0x1e, 0x11, 0x11, 0x1e, 0x10, 0x10, 0x10 } },
    { 'Q', 5, { 0x0e, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0d } }, { 'R', 5, { 0x1e, 0x11, 0x11, 0x1e, 0x14, 0x12, 0x11 } },
    { 'S', 5, { 0x0f, 0x10, 0x10, 0x0e, 0x01, 0x01, 0x1e } }, { 'T', 5, { 0x1f, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04 } },
    { 'U', 5, { 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0e } }, { 'V', 5, { 0x11, 0x11, 0x11, 0x11, 0x11, 0x0a, 0x04 } },
    { 'W', 5, { 0x11, 0x11, 0x11, 0x15, 0x15, 0x15, 0x0a } }, { 'X', 5, { 0x11, 0x11, 0x0a, 0x04, 0x0a, 0x11, 0x11 } },
    { 'Y', 5, { 0x11, 0x11, 0x0a, 0x04, 0x04, 0x04, 0x04 } }, { 'Z', 5, { 0x1f, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1f } },
    { '0', 5, { 0x0e, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0e } }, { '1', 5, { 0x04, 0x0c, 0x04, 0x04, 0x04, 0x04, 0x0e } },
    { '2', 5, { 0x0e, 0x11, 0x01, 0x02, 0x04, 0x08, 0x1f } }, { '3', 5, { 0x1f, 0x02, 0x04, 0x02, 0x01, 0x11, 0x0e } },
    { '4', 5, { 0x02, 0x06, 0x0a, 0x12, 0x1f, 0x02, 0x02 } }, { '5', 5, { 0x1f, 0x10, 0x1e, 0x01, 0x01, 0x11, 0x0e } },
    { '6', 5, { 0x06, 0x08, 0x10, 0x1e, 0x11, 0x11, 0x0e } }, { '7', 5, { 0x1f, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08 } },
    { '8', 5, { 0x0e, 0x11, 0x11, 0x0e, 0x11, 0x11, 0x0e } }, { '9', 5, { 0x0e, 0x11, 0x11, 0x0f, 0x01, 0x02, 0x0c } },
    { ' ', 3, { 0, 0, 0, 0, 0, 0, 0 } },
    { '-', 5, { 0x00, 0x00, 0x00, 0x1f, 0x00, 0x00, 0x00 } }, { '!', 1, { 0x10, 0x10, 0x10, 0x10, 0x10, 0x00, 0x10 } },
    { '?', 5, { 0x0e, 0x11, 0x01, 0x02, 0x04, 0x00, 0x04 } }, { '.', 2, { 0x00, 0x00, 0x00, 0x00, 0x00, 0x18, 0x18 } },
    { ',', 2, { 0x00, 0x00, 0x00, 0x00, 0x18, 0x08, 0x10 } }, { ':', 2, { 0x00, 0x18, 0x18, 0x00, 0x18, 0x18, 0x00 } },
    { '\'', 2, { 0x18, 0x08, 0x10, 0x00, 0x00, 0x00, 0x00 } }, { '&', 5, { 0x0c, 0x12, 0x14, 0x08, 0x15, 0x12, 0x0d } },
    { '/', 5, { 0x01, 0x01, 0x02, 0x04, 0x08, 0x10, 0x10 } }, { '(', 3, { 0x04, 0x08, 0x10, 0x10, 0x10, 0x08, 0x04 } },
    { ')', 3, { 0x10, 0x08, 0x04, 0x04, 0x04, 0x08, 0x10 } }, { '+', 5, { 0x00, 0x04, 0x04, 0x1f, 0x04, 0x04, 0x00 } },
    { '#', 5, { 0x0a, 0x0a, 0x1f, 0x0a, 0x1f, 0x0a, 0x0a } },
};

static const selp_glyph *selp_glyph_of(char c)
{
    if (c >= 'a' && c <= 'z') c = (char)(c - 32);
    for (unsigned i = 0; i < sizeof SELP_FONT / sizeof SELP_FONT[0]; i++)
        if (SELP_FONT[i].c == c) return &SELP_FONT[i];
    return &SELP_FONT[36];                                   /* anything else: a space */
}

/* the width of s in font px (a px between letters) */
static int selp_width(const char *s)
{
    int w = 0;
    for (; *s; s++) w += selp_glyph_of(*s)->w + (s[1] ? 1 : 0);
    return w;
}

/* a box laid over what the frame holds: premultiplied, out = src + dst (1 - a) */
static void selp_rect(uint8_t *fb, int W, int H, int x0, int y0, int x1, int y1, uint32_t rgb, int a256)
{
    if (x0 < 0) x0 = 0; if (y0 < 0) y0 = 0; if (x1 > W) x1 = W; if (y1 > H) y1 = H;
    if (a256 > 256) a256 = 256;
    unsigned r = (rgb >> 16 & 255) * (unsigned)a256 / 256, g = (rgb >> 8 & 255) * (unsigned)a256 / 256,
             b = (rgb & 255) * (unsigned)a256 / 256, al = 255u * (unsigned)a256 / 256, keep = 256u - (unsigned)a256;
    for (int y = y0; y < y1; y++) {
        uint8_t *p = fb + ((size_t)y * (size_t)W + (size_t)x0) * 4u;
        for (int x = x0; x < x1; x++, p += 4) {
            p[0] = (uint8_t)(r + p[0] * keep / 256); p[1] = (uint8_t)(g + p[1] * keep / 256);
            p[2] = (uint8_t)(b + p[2] * keep / 256); p[3] = (uint8_t)(al + p[3] * keep / 256);
        }
    }
}

/* s centred on cx with its top at y, each font px k frame px; k shrinks until it fits in `room` */
static void selp_text(uint8_t *fb, int W, int H, const char *s, int cx, int y, int k, int room, uint32_t rgb)
{
    int wide = selp_width(s);
    while (k > 1 && wide * k > room) k--;
    int x = cx - wide * k / 2;
    for (; *s; s++) {
        const selp_glyph *g = selp_glyph_of(*s);
        for (int r = 0; r < SELP_GH; r++)
            for (int c = 0; c < g->w; c++)
                if (g->row[r] >> (4 - c) & 1)
                    selp_rect(fb, W, H, x + c * k, y + r * k, x + (c + 1) * k, y + (r + 1) * k, rgb, 256);
        x += (g->w + 1) * k;
    }
}

/* the top row shown, so the bar (hi) is always in the SELP_ROWS shown */
static int selp_first(int n, int hi)
{
    int first = hi - SELP_ROWS / 2;
    if (first > n - SELP_ROWS) first = n - SELP_ROWS;
    return first < 0 ? 0 : first;
}

/* the whole picture into fb (W x H, cleared first): the heading, the names (the bar on hi) and a foot with the
 * buttons and the seconds left. Returns the bar's top row in the frame (the tests read it), -1 for nothing drawn */
static int selp_paint(uint8_t *fb, int W, int H, const char *head, const char (*names)[64], int n, int hi,
                      int secs, const char *pick_button)
{
    memset(fb, 0, (size_t)W * (size_t)H * 4u);
    if (n <= 0 || W < 40 || H < 40) return -1;
    int rows = n < SELP_ROWS ? n : SELP_ROWS, first = selp_first(n, hi);
    int k = H / 70 < 1 ? 1 : H / 70;                     /* a font px: a 7-row letter about a tenth of the screen */
    int line = (SELP_GH + 5) * k, pw = W * 3 / 4, px = (W - pw) / 2, edge = k < 2 ? 1 : k / 2;
    int ph = line * (rows + 3) + 2 * k, py = (H - ph) / 2, cx = W / 2;
    selp_rect(fb, W, H, px, py, px + pw, py + ph, 0x000000u, 220);
    selp_rect(fb, W, H, px, py, px + pw, py + edge, SELP_RGB_EDGE, 256);
    selp_rect(fb, W, H, px, py + ph - edge, px + pw, py + ph, SELP_RGB_EDGE, 256);
    selp_rect(fb, W, H, px, py, px + edge, py + ph, SELP_RGB_EDGE, 256);
    selp_rect(fb, W, H, px + pw - edge, py, px + pw, py + ph, SELP_RGB_EDGE, 256);
    int y = py + k * 3;
    selp_text(fb, W, H, head && *head ? head : SELP_HEAD, cx, y, k, pw - 4 * k, SELP_RGB_EDGE);
    y += line + k;
    int bar = -1;
    for (int i = first; i < first + rows; i++) {
        uint32_t ink = SELP_RGB_TEXT;
        if (i == hi) {
            bar = y - 2 * k;
            selp_rect(fb, W, H, px + 4 * k, bar, px + pw - 4 * k, bar + (SELP_GH + 4) * k, SELP_RGB_EDGE, 256);
            ink = SELP_RGB_BAR_TEXT;
        }
        selp_text(fb, W, H, names[i], cx, y, k, pw - 10 * k, ink);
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
    int fk = k * 2 / 3 < 1 ? 1 : k * 2 / 3;
    selp_text(fb, W, H, foot, cx, py + ph - line + k, fk, pw - 4 * k, SELP_RGB_FOOT);
    return bar;
}

#endif
