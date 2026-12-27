/* testpics.c - see testpics.h */
#include <string.h>
#include <strings.h>
#include <math.h>
#include "testpics.h"
#include "colour.h"

static const char *const NAME[TP_NBUILTIN] = {
    "Test card", "Gray ramp", "Color ramps", "Sharpness", "Full white", "Full black",
};
static const char *const HINT[TP_NBUILTIN] = {
    "Grey steps, full and half colors, dark tones and skin tones",
    "Every step should show, down to the darkest and up to the lightest",
    "Smooth ramps: no bands, and no tint as they darken",
    "One- and two-pixel lines and checks: sharp and even; the white border is the picture's edge",
    "Even brightness edge to edge, and no tint",
    "How much the backlight glows through",
};

const char *testpics_name(int k)
{
    return k >= 0 && k < TP_NBUILTIN ? NAME[k] : "";
}

const char *testpics_hint(int k)
{
    return k >= 0 && k < TP_NBUILTIN ? HINT[k] : "";
}

static void put(unsigned char *px, int stride, int x, int y, unsigned rgb)
{
    unsigned char *p = px + (size_t)y * (size_t)stride + (size_t)x * 4;
    p[0] = (unsigned char)(rgb >> 16);
    p[1] = (unsigned char)(rgb >> 8);
    p[2] = (unsigned char)rgb;
    p[3] = 255;
}

static void fill(unsigned char *px, int stride, int x0, int y0, int w, int h, unsigned rgb)
{
    int x, y;
    for (y = y0; y < y0 + h; y++)
        for (x = x0; x < x0 + w; x++) put(px, stride, x, y, rgb);
}

static unsigned grey(int v)
{
    v = v < 0 ? 0 : v > 255 ? 255 : v;
    return (unsigned)v * 0x010101u;
}

/* a band of `steps` equal patches from a to b (steps <= 0: a smooth ramp) */
static void ramp(unsigned char *px, int stride, int y0, int h, int w, int a, int b, int steps,
                 unsigned mask)
{
    int x, y;
    for (x = 0; x < w; x++) {
        int v;
        if (steps > 1) {
            int k = x * steps / w;
            v = a + (b - a) * k / (steps - 1);
        } else {
            v = a + (int)lround((double)(b - a) * x / (w > 1 ? w - 1 : 1));
        }
        for (y = y0; y < y0 + h; y++) put(px, stride, x, y, grey(v) & mask);
    }
}

static void draw_grey(unsigned char *px, int stride, int w, int h)
{
    int b = h / 4;
    ramp(px, stride, 0, b, w, 0, 255, 0, 0xFFFFFF);            /* smooth */
    ramp(px, stride, b, b, w, 0, 255, 32, 0xFFFFFF);           /* 32 steps */
    ramp(px, stride, 2 * b, b, w, 0, 15, 16, 0xFFFFFF);        /* the darkest 16 */
    ramp(px, stride, 3 * b, h - 3 * b, w, 240, 255, 16, 0xFFFFFF);   /* the lightest 16 */
}

static void hue(double t, unsigned *rgb)
{
    /* full-strength hue round the wheel, t in 0..1 */
    double h6 = t * 6.0, f = h6 - floor(h6);
    int k = (int)floor(h6) % 6, up = (int)lround(255 * f), dn = 255 - up;
    static const int R[6] = { 2, 1, 0, 0, 3, 2 }, G[6] = { 3, 2, 2, 1, 0, 0 },
                     B[6] = { 0, 0, 3, 2, 2, 1 };
    /* 0 = none, 1 = falling, 2 = full, 3 = rising */
    int lv[4] = { 0, dn, 255, up };
    *rgb = ((unsigned)lv[R[k]] << 16) | ((unsigned)lv[G[k]] << 8) | (unsigned)lv[B[k]];
}

static void draw_colours(unsigned char *px, int stride, int w, int h)
{
    static const unsigned MASK[6] = { 0xFF0000, 0x00FF00, 0x0000FF, 0x00FFFF, 0xFF00FF, 0xFFFF00 };
    int b = h / 7, k, x, y;
    for (k = 0; k < 6; k++) ramp(px, stride, k * b, b, w, 0, 255, 0, MASK[k]);
    for (x = 0; x < w; x++) {
        unsigned rgb;
        hue((double)x / (w > 1 ? w : 1), &rgb);
        for (y = 6 * b; y < h; y++) put(px, stride, x, y, rgb);
    }
}

static void draw_sharp(unsigned char *px, int stride, int w, int h)
{
    /* two rows of three: vertical lines, horizontal lines, a check - one
     * pixel wide on top, two below - inside a one-pixel white border */
    int cw = w / 3, ch = h / 2, r, c, x, y;
    fill(px, stride, 0, 0, w, h, 0x000000);
    for (r = 0; r < 2; r++) {
        int p = r + 1;
        for (c = 0; c < 3; c++) {
            int x0 = c * cw + 8, y0 = r * ch + 8, x1 = (c + 1) * cw - 8, y1 = (r + 1) * ch - 8;
            for (y = y0; y < y1; y++)
                for (x = x0; x < x1; x++) {
                    int on = c == 0 ? ((x - x0) / p) & 1
                           : c == 1 ? ((y - y0) / p) & 1
                                    : (((x - x0) / p) + ((y - y0) / p)) & 1;
                    put(px, stride, x, y, on ? 0xFFFFFF : 0x000000);
                }
        }
    }
    fill(px, stride, 0, 0, w, 1, 0xFFFFFF);
    fill(px, stride, 0, h - 1, w, 1, 0xFFFFFF);
    fill(px, stride, 0, 0, 1, h, 0xFFFFFF);
    fill(px, stride, w - 1, 0, 1, h, 0xFFFFFF);
}

void testpics_draw(int k, unsigned char *px, int stride, int w, int h)
{
    switch (k) {
    case TP_CARD: {
        /* the card keeps its own 640 x 400 shape, as big as the screen allows */
        int cw = w, ch = w * 400 / 640;
        if (ch > h) { ch = h; cw = h * 640 / 400; }
        fill(px, stride, 0, 0, w, h, 0x000000);
        colour_test_card(px, stride, (w - cw) / 2, (h - ch) / 2, cw, ch);
        break;
    }
    case TP_GREY: draw_grey(px, stride, w, h); break;
    case TP_COLOURS: draw_colours(px, stride, w, h); break;
    case TP_SHARP: draw_sharp(px, stride, w, h); break;
    case TP_WHITE: fill(px, stride, 0, 0, w, h, 0xFFFFFF); break;
    default: fill(px, stride, 0, 0, w, h, 0x000000); break;
    }
}

int testpics_kind(const char *file)
{
    const char *dot = file ? strrchr(file, '.') : NULL;
    if (!dot) return TF_UNKNOWN;
    if (!strcasecmp(dot, ".png")) return TF_PICTURE;
    if (!strcasecmp(dot, ".gif")) return TF_ANIM;
    if (!strcasecmp(dot, ".wav")) return TF_SOUND;
    if (!strcasecmp(dot, ".padv")) return TF_VIDEO;
    /* a clip for the machine's own decoder (gstclip.h): the same player API */
    if (!strcasecmp(dot, ".mp4") || !strcasecmp(dot, ".mov") || !strcasecmp(dot, ".m4v")) return TF_VIDEO;
    return TF_UNKNOWN;
}

/* ------------------------------------------- the TEST CARD entry's picture */

#define TILE_SS 3           /* samples a side of each pixel: smooth edges */

static int in_ellipse(float x, float y, float cx, float cy, float rx, float ry)
{
    x = (x - cx) / rx; y = (y - cy) / ry;
    return x * x + y * y <= 1.0f;
}

/* within r of the line from a to b (a limb) */
static int in_limb(float x, float y, float ax, float ay, float bx, float by, float r)
{
    float dx = bx - ax, dy = by - ay, t = ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy);
    t = t < 0 ? 0 : t > 1 ? 1 : t;
    dx = x - ax - t * dx; dy = y - ay - t * dy;
    return dx * dx + dy * dy <= r * r;
}

static int in_tri(float x, float y, float ax, float ay, float bx, float by, float cx, float cy)
{
    float d = (bx - ax) * (y - ay) - (by - ay) * (x - ax);
    float e = (cx - bx) * (y - by) - (cy - by) * (x - bx);
    float f = (ax - cx) * (y - cy) - (ay - cy) * (x - cx);
    return (d >= 0 && e >= 0 && f >= 0) || (d <= 0 && e <= 0 && f <= 0);
}

static unsigned mix(unsigned a, unsigned b, float t)
{
    int i;
    unsigned out = 0;
    t = t < 0 ? 0 : t > 1 ? 1 : t;
    for (i = 0; i <= 16; i += 8) {
        float p = (float)((a >> i) & 255), q = (float)((b >> i) & 255);
        out |= (unsigned)(p + (q - p) * t + 0.5f) << i;
    }
    return out;
}

/* the monster, standing behind the city; 0 = not on it (the picture has no pure black there) */
static unsigned tile_monster(float x, float y)
{
    float m = x < 0 ? -x : x;                    /* both halves are the same */
    if (m > 0.27f || y < -0.21f) return 0;
    if (in_ellipse(x, y, 0, -0.055f, 0.043f, 0.036f)) {
        if (in_ellipse(x, y, 0, -0.055f, 0.007f, 0.024f)) return 0x140808;
        if (in_ellipse(x, y, 0, -0.055f, 0.024f, 0.027f)) return 0xe8321e;
        return 0xfff6d8;
    }
    if (m < 0.062f && y > 0.0f && y < 0.032f) {  /* the grin: two rows of teeth */
        float t = m / 0.0205f, f = t - (float)(int)t, k = f < 0.5f ? f * 2 : 2 - f * 2;
        return y < 0.017f * k || y > 0.032f - 0.015f * (1 - k) ? 0xfff6d8 : 0x3a0a18;
    }
    if (in_tri(m, y, 0.045f, -0.095f, 0.092f, -0.055f, 0.118f, -0.13f)
        || in_tri(m, y, 0.092f, -0.10f, 0.118f, -0.13f, 0.098f, -0.195f)) return 0xffd98a;       /* horns */
    if (in_tri(m, y, 0.170f, -0.09f, 0.186f, -0.09f, 0.165f, -0.137f)
        || in_tri(m, y, 0.186f, -0.09f, 0.204f, -0.09f, 0.197f, -0.146f)
        || in_tri(m, y, 0.204f, -0.09f, 0.220f, -0.09f, 0.231f, -0.137f)) return 0xffd98a;       /* claws */
    if (in_ellipse(x, y, 0, 0.17f, 0.068f, 0.115f)) {
        float b = (y + 1) * 34;
        return ((int)b & 1) ? 0xc9e07a : 0xa9c862;                                             /* belly */
    }
    if (in_ellipse(x, y, 0, -0.03f, 0.100f, 0.085f) || in_ellipse(x, y, 0, 0.16f, 0.125f, 0.17f)
        || in_limb(m, y, 0.09f, 0.075f, 0.185f, 0.045f, 0.030f)
        || in_limb(m, y, 0.185f, 0.045f, 0.195f, -0.075f, 0.028f)) {
        if (in_ellipse(m, y, 0.072f, 0.075f, 0.010f, 0.010f) || in_ellipse(m, y, 0.100f, 0.105f, 0.008f, 0.008f)
            || in_ellipse(m, y, 0.186f, -0.01f, 0.009f, 0.009f)) return 0x1d6b4d;
        return mix(0x2fae6e, 0x1c7a58, m / 0.2f);
    }
    return 0;
}

/* the city in front of it; 0 = sky */
static unsigned tile_city(float x, float y)
{
    static const float TOP[14] = { .10f, .04f, .08f, .01f, .09f, .13f, .165f, .15f, .17f, .12f, .05f, .10f, .02f, .07f };
    float p = (x + 0.49f) / 0.07f, f;
    int k = (int)p, wx, wy;
    if (p < 0 || k > 13 || y < TOP[k]) return 0;
    f = p - (float)k;
    if (f < 0.05f) return 0x0a0a1c;
    wx = (int)(f * 5);
    wy = (int)((y - TOP[k]) / 0.0095f);
    if (wx > 0 && wx < 4 && (wy & 1) && ((k * 7 + wx * 5 + wy * 3) % 5) > 1
        && f * 5 - (float)wx > 0.25f) return 0xffd257;
    return k & 1 ? 0x1b1b38 : 0x141430;
}

/* one sample: x, y from the middle, in heights of the picture */
static unsigned tile_at(float x, float y, float half_w)
{
    static const unsigned BAR[7] = { 0xf2f2f2, 0xf0e020, 0x20d8e0, 0x28d040, 0xe030d0, 0xe83028, 0x2848e8 };
    const float R = 0.455f;
    float d = sqrtf(x * x + y * y), gx, gy;
    unsigned c;
    if (d <= R) {
        if (d > R - 0.012f) return 0xf4f4f4;
        if (y < -0.235f) {
            int k = (int)((x + 0.392f) / 0.112f);
            return BAR[k < 0 ? 0 : k > 6 ? 6 : k];
        }
        if (y < -0.223f || (y > 0.215f && y < 0.227f)) return 0xf4f4f4;
        if (y >= 0.227f && y < 0.325f) {
            int k = (int)((x + 0.392f) / 0.098f);
            return grey((k < 0 ? 0 : k > 7 ? 7 : k) * 255 / 7);
        }
        if (y >= 0.325f) {                       /* fine lines, closer and closer */
            static const float STEP[4] = { 0.040f, 0.027f, 0.018f, 0.012f };
            int k = (int)((x + 0.31f) / 0.155f);
            float t = (x + 1) / STEP[k < 0 ? 0 : k > 3 ? 3 : k];
            return t - (float)(int)t < 0.5f ? 0xf4f4f4 : 0x101014;
        }
        if ((c = tile_city(x, y)) != 0) return c;
        if ((c = tile_monster(x, y)) != 0) return c;
        /* the moon is a pinball */
        if (in_ellipse(x, y, 0.315f, -0.125f, 0.052f, 0.052f)) {
            float t = sqrtf((x - 0.297f) * (x - 0.297f) + (y + 0.145f) * (y + 0.145f)) / 0.085f;
            return t < 0.14f ? 0xffffff : mix(0xe9eef5, 0x4b5566, t);
        }
        {   /* sunset, with the rising sun's rays */
            float a = atan2f(y - 0.02f, x) * (14.0f / 3.14159265f) + 28.5f;
            unsigned sky = mix(0x4a1a6e, 0xff7a2a, (y + 0.223f) / 0.36f);
            return ((int)a & 1) ? mix(sky, 0xffd23c, 0.42f) : sky;
        }
    }
    /* the castellated edge */
    if (y < -0.465f || y > 0.465f || x < 0.035f - half_w || x > half_w - 0.035f) {
        float e = (y < -0.465f || y > 0.465f) ? x + 8 : y + 8;
        return ((int)(e / 0.0834f) & 1) ? 0xf4f4f4 : 0x101014;
    }
    gx = (x + 8.04165f) / 0.0833f; gx -= (float)(int)gx;
    gy = (y + 8.04165f) / 0.0833f; gy -= (float)(int)gy;
    return gx < 0.09f || gy < 0.09f ? 0xd8dde2 : 0x4d6470;
}

void testpics_tile(unsigned char *px, int stride, int w, int h)
{
    int x, y, i, j;
    float s = (float)(w < h ? w : h);
    for (y = 0; y < h; y++)
        for (x = 0; x < w; x++) {
            unsigned r = 0, g = 0, b = 0;
            const unsigned n = TILE_SS * TILE_SS;
            for (j = 0; j < TILE_SS; j++)
                for (i = 0; i < TILE_SS; i++) {
                    unsigned c = tile_at((x + (i + 0.5f) / TILE_SS - w * 0.5f) / s,
                                         (y + (j + 0.5f) / TILE_SS - h * 0.5f) / s, w * 0.5f / s);
                    r += c >> 16; g += (c >> 8) & 255; b += c & 255;
                }
            put(px, stride, x, y, ((r + n / 2) / n) << 16 | ((g + n / 2) / n) << 8 | (b + n / 2) / n);
        }
}
