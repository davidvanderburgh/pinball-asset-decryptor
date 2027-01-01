/* PAD-2802: the music screen's picture - a dot-matrix display that plays along with what is being heard. Pure: sound in,
 * 128 x 72 dots of brightness out (tests/test_pad2802_music_screen.py builds it for this computer). The runtime's "the
 * music screen" reads the speaker's ring into it and puts the dots on the glass. No libm: the runtime has none. */
#define MVZ_W      128
#define MVZ_H      72
#define MVZ_BARS   29                           /* 3 dots wide, 1 between: 6..121 */
#define MVZ_TOP    44                           /* the highest bar */
#define MVZ_FLOOR  66                           /* the row under the bars */
#define MVZ_N      2048                         /* frames looked at: 46 ms */
#define MVZ_BASS   5                            /* the lowest bars: the kick and the bass */
#define MVZ_GAP_MS 230.f                        /* no two beats closer */

static struct {
    int ready, beats;
    float cs[MVZ_N / 2], sn[MVZ_N / 2], win[MVZ_N], re[MVZ_N], im[MVZ_N];
    unsigned short edge[MVZ_BARS + 1], rev[MVZ_N];
    float top, level[MVZ_BARS], was[MVZ_BARS], bar[MVZ_BARS], cap[MVZ_BARS], fall[MVZ_BARS];
    float flux, flash, ring, ringx, ringy, since, quiet_ms, x, y, vx, vy;
    unsigned char px[MVZ_W * MVZ_H];
} mvz;

static float mvz_log2(float v)                  /* within 0.01, for v > 0 */
{
    union { float f; unsigned u; } a;
    float m;
    int e;
    a.f = v;
    e = (int)(a.u >> 23) - 127;
    a.u = (a.u & 0x7fffffu) | 0x3f800000u;
    m = a.f;
    return (float)e + (-0.33333333f * m + 2.f) * m - 1.66666667f;
}

static void mvz_init(void)
{
    double c = 1, s = 0, f = 2.0233;            /* the first bar begins at 43 Hz */
    const double dc = 0.99999529380957617, ds = 0.0030679567629659761;     /* cos, sin of 2 pi / 2048 */
    int i, k;
    for (i = 0; i < MVZ_N / 2; i++) {
        double n = c * dc - s * ds;
        mvz.cs[i] = (float)c;
        mvz.sn[i] = (float)s;
        mvz.win[i] = (float)(.5 - .5 * c);
        mvz.win[i + MVZ_N / 2] = (float)(.5 + .5 * c);
        s = s * dc + c * ds;
        c = n;
    }
    for (i = 0; i < MVZ_N; i++) {
        unsigned r = 0;
        for (k = 0; k < 11; k++) if (i >> k & 1) r |= 1024u >> k;
        mvz.rev[i] = (unsigned short)r;
    }
    for (i = 0; i <= MVZ_BARS; i++, f *= 1.2202) {                         /* to 13.9 kHz */
        mvz.edge[i] = (unsigned short)(f + .5);
        if (i && mvz.edge[i] <= mvz.edge[i - 1]) mvz.edge[i] = (unsigned short)(mvz.edge[i - 1] + 1);
    }
    mvz.x = 20; mvz.y = 20; mvz.vx = 34;
    mvz.ring = -1;
    mvz.ready = 1;
}

/* the sound being heard now: MVZ_N frames of the ring `s` (mask + 1 frames, a power of two) from frame `at` */
static void mvz_hear(const short *s, unsigned mask, unsigned at)
{
    int i, j, k, n, step;
    float most = -99.f;
    if (!mvz.ready) mvz_init();
    for (i = 0; i < MVZ_N; i++) {
        unsigned a = 2u * ((at + (unsigned)i) & mask);
        mvz.re[mvz.rev[i]] = (float)(s[a] + s[a + 1]) * mvz.win[i];
        mvz.im[i] = 0;
    }
    for (n = 1, step = MVZ_N / 2; n < MVZ_N; n *= 2, step /= 2)
        for (k = 0; k < n; k++) {
            float c = mvz.cs[k * step], w = -mvz.sn[k * step];
            for (i = k; i < MVZ_N; i += 2 * n) {
                float r, m;
                j = i + n;
                r = mvz.re[j] * c - mvz.im[j] * w;
                m = mvz.re[j] * w + mvz.im[j] * c;
                mvz.re[j] = mvz.re[i] - r; mvz.im[j] = mvz.im[i] - m;
                mvz.re[i] += r; mvz.im[i] += m;
            }
        }
    for (i = 0; i < MVZ_BARS; i++) {
        float p = 1.f;
        for (k = mvz.edge[i]; k < mvz.edge[i + 1]; k++) p += mvz.re[k] * mvz.re[k] + mvz.im[k] * mvz.im[k];
        mvz.was[i] = mvz.level[i];
        mvz.level[i] = mvz_log2(p) + .30f * (float)i;                      /* music has less up high: 1 = 3 dB */
        if (mvz.level[i] > most) most = mvz.level[i];
    }
    /* the loudest of late is a full bar; quiet recordings fill the screen too, near silence does not */
    if (most < 34.f) most = 34.f;
    mvz.top = most > mvz.top ? most : mvz.top - (mvz.top - most) * .004f;
    for (i = 0; i < MVZ_BARS; i++) {
        float v = 1.f - (mvz.top - mvz.level[i]) / 13.f;                   /* 39 dB from the floor to the top */
        mvz.level[i] = v < 0 ? 0 : v;
    }
}

static int mvz_silent(void)
{
    int i;
    for (i = 0; i < MVZ_BARS; i++) if (mvz.level[i] > 0) return 0;
    return 1;
}

static void mvz_dot(int x, int y, int v)
{
    if (x >= 0 && y >= 0 && x < MVZ_W && y < MVZ_H && mvz.px[y * MVZ_W + x] < v) mvz.px[y * MVZ_W + x] = (unsigned char)v;
}

/* the next picture, `ms` after the last: 1 when it is on a beat */
static int mvz_step(float ms)
{
    float rise = 0, t = ms / 1000.f;
    int i, x, y, beat;
    if (!mvz.ready) mvz_init();
    if (t > .1f) t = .1f;
    for (i = 0; i < MVZ_BARS; i++) {
        float d = mvz.level[i] - mvz.was[i];
        if (d > 0) rise += i < MVZ_BASS ? 3.f * d : .35f * d;
    }
    mvz.since += ms;
    beat = rise > .55f + 1.6f * mvz.flux && mvz.since > MVZ_GAP_MS;
    mvz.flux += (rise - mvz.flux) * (rise > mvz.flux ? .12f : .06f);
    if (beat) {
        mvz.since = 0;
        mvz.beats++;
        mvz.flash = 1;
        mvz.vy = -80.f;                                                    /* the ball is kicked */
        mvz.ring = 0; mvz.ringx = mvz.x; mvz.ringy = mvz.y;
    }
    mvz.flash -= mvz.flash * (t * 7.f > 1.f ? 1.f : t * 7.f);
    mvz.quiet_ms = mvz_silent() ? mvz.quiet_ms + ms : 0;
    for (i = 0; i < MVZ_W * MVZ_H; i++) mvz.px[i] = 0;

    /* the bulbs round the edge: every third is lit, and they step on each beat */
    for (i = 0; i < 2 * (MVZ_W / 4 + MVZ_H / 4) - 2; i++) {
        int lit = (i + mvz.beats) % 3 == 0, n = MVZ_W / 4, m = MVZ_H / 4 - 1;
        if (i < n) x = 4 * i + 1, y = 0;
        else if (i < n + m) x = MVZ_W - 3, y = 4 * (i - n) + 4;
        else if (i < 2 * n + m) x = MVZ_W - 3 - 4 * (i - n - m), y = MVZ_H - 2;
        else x = 1, y = MVZ_H - 2 - 4 * (i - 2 * n - m) - 2;
        int v = lit ? 120 + (int)(135.f * mvz.flash) : 26;
        mvz_dot(x, y, v); mvz_dot(x + 1, y, v); mvz_dot(x, y + 1, v); mvz_dot(x + 1, y + 1, v);
    }

    /* the ring a kick sends out */
    if (mvz.ring >= 0) {
        float r = mvz.ring * 90.f + 4.f, a = r - 1.3f, b = r + 1.3f;
        int v = (int)(150.f * (1.f - mvz.ring * 2.2f));
        if (v <= 0) mvz.ring = -1;
        else {
            for (y = 4; y < MVZ_FLOOR; y++)
                for (x = 5; x < MVZ_W - 5; x++) {
                    float dx = (float)x - mvz.ringx, dy = (float)y - mvz.ringy, d = dx * dx + dy * dy;
                    if (d > a * a && d < b * b) mvz_dot(x, y, v);
                }
            mvz.ring += t;
        }
    }

    for (i = 0; i < MVZ_BARS; i++) {
        float v = mvz.level[i] > 1.f ? 1.f : mvz.level[i];
        int h, c;
        mvz.bar[i] = v > mvz.bar[i] ? v : mvz.bar[i] - (mvz.bar[i] - v) * (t * 11.f > 1.f ? 1.f : t * 11.f);
        if (mvz.bar[i] >= mvz.cap[i]) mvz.cap[i] = mvz.bar[i], mvz.fall[i] = -.35f;     /* hangs, then falls */
        else {
            mvz.fall[i] += t * 1.6f;
            if (mvz.fall[i] > 0) mvz.cap[i] -= mvz.fall[i] * t;
            if (mvz.cap[i] < mvz.bar[i]) mvz.cap[i] = mvz.bar[i];
        }
        h = (int)(mvz.bar[i] * MVZ_TOP + .5f);
        c = MVZ_FLOOR - 2 - (int)(mvz.cap[i] * MVZ_TOP + .5f);
        for (x = 6 + 4 * i; x < 9 + 4 * i; x++) {
            mvz_dot(x, MVZ_FLOOR, 60);
            for (y = 0; y < h; y++)
                if (y % 3 != 2) mvz_dot(x, MVZ_FLOOR - 1 - y, 105 + 90 * y / MVZ_TOP + (int)(60.f * mvz.flash));
            if (mvz.cap[i] > .03f) mvz_dot(x, c, 230);
        }
    }

    /* a pinball kicked about by the beat: it rolls along, falls, and bounces off the bars' caps */
    {
        float ground = MVZ_FLOOR - 5.f;
        int bx, by, k = (int)((mvz.x - 6.f) / 4.f);
        mvz.vy += 210.f * t;
        mvz.x += mvz.vx * t;
        mvz.y += mvz.vy * t;
        if (mvz.x > MVZ_W - 11.f) mvz.x = MVZ_W - 11.f, mvz.vx = -mvz.vx;
        if (mvz.x < 10.f) mvz.x = 10.f, mvz.vx = -mvz.vx;
        for (i = k - 1; i <= k + 1; i++)
            if (i >= 0 && i < MVZ_BARS && MVZ_FLOOR - 7.f - mvz.cap[i] * MVZ_TOP < ground)
                ground = MVZ_FLOOR - 7.f - mvz.cap[i] * MVZ_TOP;
        if (mvz.y > ground) mvz.y = ground, mvz.vy = mvz.vy > 24.f ? -.45f * mvz.vy : 0;
        if (mvz.y < 7.f) mvz.y = 7.f, mvz.vy = mvz.vy < 0 ? 0 : mvz.vy;
        bx = (int)mvz.x; by = (int)mvz.y;
        for (y = -5; y <= 5; y++)
            for (x = -5; x <= 5; x++) {
                int d = x * x + y * y, lx = x + 2, ly = y + 2, at = (by + y) * MVZ_W + bx + x;
                if (d > 27 || by + y < 0 || by + y >= MVZ_H || bx + x < 0 || bx + x >= MVZ_W) continue;
                if (d > 18) mvz.px[at] = 0;                                /* a dark rim: it stands off the bars */
                else mvz.px[at] = (unsigned char)(lx * lx + ly * ly <= 2 ? 255 : 205 - 7 * d);
            }
    }
    return beat;
}
