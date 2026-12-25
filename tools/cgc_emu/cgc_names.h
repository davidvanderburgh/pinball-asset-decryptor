/* cgc_names.h - PAD-2467: the players' names on a Chicago Gaming remake.  cgc_feed.c includes it after jjp_feed.c.
 *
 * jjp_emu/pad_names.h (in the score feed) says when a name is due; here is how these programs show and speak it, all
 * five the same way, with nothing in the program itself touched: two of the library calls every one of them makes go
 * through this preloaded library first.
 *
 *   drmModeSetCrtc   the frame about to be shown.  The banner goes on it, in dots like the display's, over the art
 *                    under the display.  What it covers is kept and put back: the programs do not draw that art again.
 *   SDL_OpenAudio    the program's (or its SDL_mixer's) sound.  The voice is mixed into what it plays, about as loud as
 *                    the game has been lately: the volume set on the machine is in that sound, nowhere else we can see. */

#define CN_BUFS   8
#define CN_W      640                     /* the box, on the 1280 x 768 screen */
#define CN_H      168
#define CN_HOLD_S 45                      /* the game's loudness: half forgotten after this long */

/* ---- the voices ------------------------------------------------------------------------------------------------- */
typedef struct {                          /* SDL 1.2's SDL_AudioSpec, 32-bit */
    int freq;
    uint16_t format;
    uint8_t channels, silence;
    uint16_t samples, padding;
    uint32_t size;
    void (*callback)(void *, uint8_t *, int);
    void *userdata;
} cn_spec;

static struct {
    pthread_mutex_t mu;
    int16_t v[4][NM_SAMPLES];
    unsigned n[4], rev[4];
    int play;                             /* the voice playing, from 1; 0 none */
    unsigned long long at;                /* where in it, 32.32 */
    int peak;                             /* the game's own, held */
    int freq, channels, ok;
    void (*game)(void *, uint8_t *, int);
} cn = {.mu = PTHREAD_MUTEX_INITIALIZER};

/* the feed's thread: a voice came */
static int cn_voice(int player, unsigned rev, const unsigned char *wav, unsigned len)
{
    unsigned at, n = nm_wave(wav, len, &at);
    if (!n) return 0;
    if (n > NM_SAMPLES) n = NM_SAMPLES;
    pthread_mutex_lock(&cn.mu);
    if (cn.play == player) cn.play = 0;
    memcpy(cn.v[player - 1], wav + at, n * 2);
    cn.n[player - 1] = n;
    cn.rev[player - 1] = rev;
    pthread_mutex_unlock(&cn.mu);
    return 1;
}

/* the program's sound thread: its own sound first, the voice over it (the game a little lower meanwhile) */
static void cn_sound(void *user, uint8_t *buf, int len)
{
    int16_t *s = (int16_t *)buf;
    int frames = len / 2 / cn.channels, peak = 0;
    cn.game(user, buf, len);
    for (int i = 0; i < len / 2; i++) {
        int a = s[i] < 0 ? -s[i] : s[i];
        if (a > peak) peak = a;
    }
    pthread_mutex_lock(&cn.mu);
    cn.peak -= (int)((long long)cn.peak * frames * 7 / 10 / ((long long)cn.freq * CN_HOLD_S));
    if (peak > cn.peak) cn.peak = peak;
    if (cn.play) {
        const int16_t *v = cn.v[cn.play - 1];
        unsigned n = cn.n[cn.play - 1];
        unsigned long long step = ((unsigned long long)NM_RATE << 32) / (unsigned)cn.freq;
        int gain = cn.peak * 5 / 4;
        if (gain > 32767) gain = 32767;
        for (int f = 0; f < frames; f++, cn.at += step) {
            unsigned i = (unsigned)(cn.at >> 32), w = (unsigned)(cn.at >> 17) & 32767;
            if (i + 1 >= n) { cn.play = 0; break; }
            int x = (int)((v[i] * (long long)(32768 - w) + v[i + 1] * (long long)w) >> 15);
            x = (int)((long long)x * gain >> 15);
            for (int c = 0; c < cn.channels; c++) {
                int m = s[f * cn.channels + c] * 5 / 8 + x;
                s[f * cn.channels + c] = (int16_t)(m > 32767 ? 32767 : m < -32768 ? -32768 : m);
            }
        }
    }
    pthread_mutex_unlock(&cn.mu);
}

__attribute__((visibility("default"))) int SDL_OpenAudio(cn_spec *want, cn_spec *got)
{
    static int (*real)(cn_spec *, cn_spec *);
    void (*game)(void *, uint8_t *, int);
    cn_spec ours, *is;
    int rc;
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "SDL_OpenAudio");
    if (!real) return -1;
    if (!names.ask || !want || !want->callback) return real(want, got);
    ours = *want;
    game = cn.game = want->callback;
    ours.callback = cn_sound;
    /* the callback runs once the program unpauses; the numbers are set before SDL can call it with others */
    cn.freq = ours.freq; cn.channels = ours.channels;
    rc = real(&ours, got);
    is = got ? got : &ours;
    want->silence = ours.silence; want->size = ours.size;
    if (rc < 0) return rc;
    if (is->format != 0x8010 || is->freq < 8000 || is->channels < 1 || is->channels > 8) {
        /* not samples the voice can be mixed into: the game's sound as it was, and no voice */
        void (*shut)(void);
        *(void **)&shut = dlsym(RTLD_NEXT, "SDL_CloseAudio");
        lg("names: the game's sound is format 0x%x at %d Hz: names are not spoken here", is->format, is->freq);
        if (!shut) return rc;
        shut();
        return real(want, got);
    }
    cn.freq = is->freq; cn.channels = is->channels; cn.ok = 1;
    if (got) got->callback = game;
    lg("names: spoken over the game's sound (%d Hz, %d channel(s))", cn.freq, cn.channels);
    return rc;
}

/* ---- the banner -------------------------------------------------------------------------------------------------- */
/* 5 x 7 dots, a column a byte (bit 0 the top): ' ' to '~' */
static const uint8_t CN_FONT[95][5] = {
    {0x00,0x00,0x00,0x00,0x00}, {0x00,0x00,0x5f,0x00,0x00}, {0x00,0x07,0x00,0x07,0x00}, {0x14,0x7f,0x14,0x7f,0x14},
    {0x24,0x2a,0x7f,0x2a,0x12}, {0x23,0x13,0x08,0x64,0x62}, {0x36,0x49,0x55,0x22,0x50}, {0x00,0x05,0x03,0x00,0x00},
    {0x00,0x1c,0x22,0x41,0x00}, {0x00,0x41,0x22,0x1c,0x00}, {0x14,0x08,0x3e,0x08,0x14}, {0x08,0x08,0x3e,0x08,0x08},
    {0x00,0x50,0x30,0x00,0x00}, {0x08,0x08,0x08,0x08,0x08}, {0x00,0x60,0x60,0x00,0x00}, {0x20,0x10,0x08,0x04,0x02},
    {0x3e,0x51,0x49,0x45,0x3e}, {0x00,0x42,0x7f,0x40,0x00}, {0x42,0x61,0x51,0x49,0x46}, {0x21,0x41,0x45,0x4b,0x31},
    {0x18,0x14,0x12,0x7f,0x10}, {0x27,0x45,0x45,0x45,0x39}, {0x3c,0x4a,0x49,0x49,0x30}, {0x01,0x71,0x09,0x05,0x03},
    {0x36,0x49,0x49,0x49,0x36}, {0x06,0x49,0x49,0x29,0x1e}, {0x00,0x36,0x36,0x00,0x00}, {0x00,0x56,0x36,0x00,0x00},
    {0x08,0x14,0x22,0x41,0x00}, {0x14,0x14,0x14,0x14,0x14}, {0x00,0x41,0x22,0x14,0x08}, {0x02,0x01,0x51,0x09,0x06},
    {0x32,0x49,0x79,0x41,0x3e}, {0x7e,0x11,0x11,0x11,0x7e}, {0x7f,0x49,0x49,0x49,0x36}, {0x3e,0x41,0x41,0x41,0x22},
    {0x7f,0x41,0x41,0x22,0x1c}, {0x7f,0x49,0x49,0x49,0x41}, {0x7f,0x09,0x09,0x09,0x01}, {0x3e,0x41,0x49,0x49,0x7a},
    {0x7f,0x08,0x08,0x08,0x7f}, {0x00,0x41,0x7f,0x41,0x00}, {0x20,0x40,0x41,0x3f,0x01}, {0x7f,0x08,0x14,0x22,0x41},
    {0x7f,0x40,0x40,0x40,0x40}, {0x7f,0x02,0x0c,0x02,0x7f}, {0x7f,0x04,0x08,0x10,0x7f}, {0x3e,0x41,0x41,0x41,0x3e},
    {0x7f,0x09,0x09,0x09,0x06}, {0x3e,0x41,0x51,0x21,0x5e}, {0x7f,0x09,0x19,0x29,0x46}, {0x46,0x49,0x49,0x49,0x31},
    {0x01,0x01,0x7f,0x01,0x01}, {0x3f,0x40,0x40,0x40,0x3f}, {0x1f,0x20,0x40,0x20,0x1f}, {0x3f,0x40,0x38,0x40,0x3f},
    {0x63,0x14,0x08,0x14,0x63}, {0x07,0x08,0x70,0x08,0x07}, {0x61,0x51,0x49,0x45,0x43}, {0x00,0x7f,0x41,0x41,0x00},
    {0x02,0x04,0x08,0x10,0x20}, {0x00,0x41,0x41,0x7f,0x00}, {0x04,0x02,0x01,0x02,0x04}, {0x40,0x40,0x40,0x40,0x40},
    {0x00,0x01,0x02,0x04,0x00}, {0x20,0x54,0x54,0x54,0x78}, {0x7f,0x48,0x44,0x44,0x38}, {0x38,0x44,0x44,0x44,0x20},
    {0x38,0x44,0x44,0x48,0x7f}, {0x38,0x54,0x54,0x54,0x18}, {0x08,0x7e,0x09,0x01,0x02}, {0x0c,0x52,0x52,0x52,0x3e},
    {0x7f,0x08,0x04,0x04,0x78}, {0x00,0x44,0x7d,0x40,0x00}, {0x20,0x40,0x44,0x3d,0x00}, {0x7f,0x10,0x28,0x44,0x00},
    {0x00,0x41,0x7f,0x40,0x00}, {0x7c,0x04,0x18,0x04,0x78}, {0x7c,0x08,0x04,0x04,0x78}, {0x38,0x44,0x44,0x44,0x38},
    {0x7c,0x14,0x14,0x14,0x08}, {0x08,0x14,0x14,0x18,0x7c}, {0x7c,0x08,0x04,0x04,0x08}, {0x48,0x54,0x54,0x54,0x20},
    {0x04,0x3f,0x44,0x40,0x20}, {0x3c,0x40,0x40,0x20,0x7c}, {0x1c,0x20,0x40,0x20,0x1c}, {0x3c,0x40,0x30,0x40,0x3c},
    {0x44,0x28,0x10,0x28,0x44}, {0x0c,0x50,0x50,0x50,0x3c}, {0x44,0x64,0x54,0x4c,0x44}, {0x00,0x08,0x36,0x41,0x00},
    {0x00,0x00,0x7f,0x00,0x00}, {0x00,0x41,0x36,0x08,0x00}, {0x08,0x04,0x08,0x10,0x08},
};

#define CN_565(r, g, b) ((uint16_t)(((r) >> 3) << 11 | ((g) >> 2) << 5 | (b) >> 3))
#define CN_ORANGE CN_565(255, 176, 0)

static struct cn_buf {
    uint32_t id, handle, pitch, w, h;
    uint8_t *p;
    int tried, on;                        /* our box is on it */
    uint16_t *under, *ours;               /* what it covers, and what was put there */
} cn_buf[CN_BUFS];
static uint16_t cn_box[CN_W * CN_H];      /* the banner as it is when it is all there */

/* s in dots of `cell` px, its middle at x = CN_W / 2 and its top at y */
static void cn_words(const char *s, int y, int cell, uint16_t col)
{
    int len = (int)strlen(s), x = (CN_W - (len * 6 - 1) * cell) / 2, r2 = cell * cell;
    for (; *s; s++, x += 6 * cell) {
        const uint8_t *g = CN_FONT[*s >= ' ' && *s <= '~' ? *s - ' ' : '?' - ' '];
        for (int c = 0; c < 5; c++)
            for (int r = 0; r < 7; r++) {
                if (!(g[c] >> r & 1)) continue;
                for (int j = 0; j < cell; j++)
                    for (int i = 0; i < cell; i++) {
                        int dx = 2 * i + 1 - cell, dy = 2 * j + 1 - cell, px = x + c * cell + i, py = y + r * cell + j;
                        if (dx * dx + dy * dy <= r2 && px >= 0 && px < CN_W && py < CN_H) cn_box[py * CN_W + px] = col;
                    }
            }
    }
}

static void cn_make(int player, const char *name)
{
    char who[16];
    int len = (int)strlen(name), cell = len ? (CN_W - 40) / (len * 6 - 1) : 0;
    if (cell > 12) cell = 12;
    for (int i = 0; i < CN_W * CN_H; i++) cn_box[i] = i < CN_W * 4 || i >= CN_W * (CN_H - 4) ? CN_ORANGE : 0;
    snprintf(who, sizeof who, "PLAYER %d", player);
    cn_words(who, len ? 18 : 56, len ? 4 : 8, CN_ORANGE);
    if (cell > 0) cn_words(name, 58 + (84 - 7 * cell) / 2, cell, 0xffff);
}

/* the frame buffer's pixels, a mapping of our own; NULL when it is not one a box can go on */
static uint8_t *cn_pixels(int fd, struct cn_buf *b)
{
    struct { uint32_t handle, pad; uint64_t offset; } map = {b->handle, 0, 0};    /* struct drm_mode_map_dumb */
    int (*io)(int, unsigned long, void *);
    void *p;
    if (b->tried) return b->p;
    b->tried = 1;
    *(void **)&io = dlsym(RTLD_DEFAULT, "drmIoctl");
    if (!io || io(fd, 0xc01064b3ul, &map)) { lg("names: no way into frame buffer %u (errno %d)", b->id, errno); return NULL; }
    p = mmap(NULL, (size_t)b->pitch * b->h, PROT_READ | PROT_WRITE, MAP_SHARED, fd, (off_t)map.offset);
    if (p == MAP_FAILED) { lg("names: frame buffer %u does not map (errno %d)", b->id, errno); return NULL; }
    b->under = malloc(CN_W * CN_H * 2);
    b->ours = malloc(CN_W * CN_H * 2);
    if (!b->under || !b->ours) return NULL;
    return b->p = p;
}

/* the box on *b*, a256 / 256 of it there; 0 takes it off.  A pixel still as we left it covers what it covered before; any
 * other is the program's new one. */
static void cn_put(struct cn_buf *b, int a256)
{
    uint16_t row[CN_W];
    int x = (int)(b->w - CN_W) / 2, y = (int)b->h * 64 / 100;
    for (int j = 0; j < CN_H; j++) {
        uint16_t *fb = (uint16_t *)(b->p + (size_t)(y + j) * b->pitch) + x, *u = b->under + j * CN_W, *o = b->ours + j * CN_W;
        const uint16_t *n = cn_box + j * CN_W;
        memcpy(row, fb, sizeof row);                              /* the frame buffer is slow to read pixel by pixel */
        for (int i = 0; i < CN_W; i++) {
            if (!b->on || row[i] != o[i]) u[i] = row[i];
            if (a256 >= 256) row[i] = n[i];
            else {
                int g = u[i], t = n[i], w = 256 - a256;
                row[i] = (uint16_t)((((g >> 11) * w + (t >> 11) * a256) >> 8) << 11
                                    | (((g >> 5 & 63) * w + (t >> 5 & 63) * a256) >> 8) << 5
                                    | ((g & 31) * w + (t & 31) * a256) >> 8);
            }
        }
        memcpy(fb, row, sizeof row);
        memcpy(o, row, sizeof row);
    }
    b->on = a256 > 0;
}

__attribute__((visibility("default")))
int drmModeAddFB(int fd, uint32_t w, uint32_t h, uint8_t depth, uint8_t bpp, uint32_t pitch, uint32_t bo, uint32_t *id)
{
    static int (*real)(int, uint32_t, uint32_t, uint8_t, uint8_t, uint32_t, uint32_t, uint32_t *);
    int rc;
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "drmModeAddFB");
    rc = real ? real(fd, w, h, depth, bpp, pitch, bo, id) : -1;
    if (rc || !id || !names.ask) return rc;
    if (bpp != 16 || w < CN_W || h * 64 / 100 + CN_H > h) {
        lg("names: the screen is %ux%u at %d bits: names are not shown here", w, h, bpp);
        return rc;
    }
    for (int i = 0; i < CN_BUFS; i++)
        if (!cn_buf[i].id) {
            cn_buf[i] = (struct cn_buf){.id = *id, .handle = bo, .pitch = pitch, .w = w, .h = h};
            break;
        }
    return rc;
}

static void cn_frame(int fd, uint32_t fb)
{
    static int player, made;
    static char name[NM_NAME_MAX];
    struct names_do d;
    int a;
    names_step(0, &d);
    if (d.speak) {
        pthread_mutex_lock(&cn.mu);
        if (cn.rev[d.speak - 1] == d.rev && cn.n[d.speak - 1]) { cn.at = 0; cn.play = d.speak; }
        pthread_mutex_unlock(&cn.mu);
    }
    if (d.player && (!made || d.player != player || strcmp(name, d.name))) {
        player = d.player;
        snprintf(name, sizeof name, "%s", d.name);
        cn_make(player, name);
        made = 1;
    }
    a = d.player ? (int)(d.a * 256) : 0;
    for (int i = 0; i < CN_BUFS; i++)
        if (cn_buf[i].id == fb && fb && (a > 0 || cn_buf[i].on) && cn_pixels(fd, &cn_buf[i])) cn_put(&cn_buf[i], a);
}

__attribute__((visibility("default")))
int drmModeSetCrtc(int fd, uint32_t crtc, uint32_t fb, uint32_t x, uint32_t y, uint32_t *conns, int n, void *mode)
{
    static int (*real)(int, uint32_t, uint32_t, uint32_t, uint32_t, uint32_t *, int, void *);
    if (!real) *(void **)&real = dlsym(RTLD_NEXT, "drmModeSetCrtc");
    if (names.ask) cn_frame(fd, fb);
    return real ? real(fd, crtc, fb, x, y, conns, n, mode) : -1;
}
