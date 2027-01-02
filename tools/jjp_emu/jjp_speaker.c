/* ---- the machine as a speaker (PAD-2799; Stern's is PAD-2714 and PAD-2802) ---------------------------------------
 * A phone plays its music through the cabinet while no game is on. speaker.cfg beside the modes turns it on:
 *   fifo <path>   where the receivers (speaker.sh beside it starts them) put 44100 Hz 16 bit stereo
 *   state <path>  what this writes twice a second: "1 <seconds>" the speaker may be offered, "0 <seconds>" a game is on
 *   screen        the music screen while it plays
 *   name, bluetooth: the script's
 *
 * The music goes into the game's own master mixer (jjp_quiet.c's qh_mixer) in Allegro's post-processing callback: what
 * the game mixed is in the buffer by then, and the mixer's gain comes after. So Master Volume, Quiet Hours and the choice of
 * headphones hold for the music as they do for the game, and the game's own sound goes by untouched: in a game the
 * callback returns at once. No JJP game sets a callback of its own there; one that does is called first.
 *
 * It stops within a frame or two of the press of Start and comes back after 5 s of attract. */
#include "../spike2_emu/modes/sdk/music_screen.h"
#define SPK_RATE    44100
#define SPK_RING    32768u                     /* frames, a power of two: 743 ms */
#define SPK_START   8820u                      /* 200 ms are in before a note is played */
#define SPK_FILL    13230u                     /* 300 ms: what the ring is steered to */
#define SPK_DUCK    .5f                        /* the music under a sound of the game's */
#define SPK_LOUD    .001f                      /* -60 dB: what the game mixes is a sound from here on */
#define SPK_LOUD_MS 400                        /* and the music stays under it for so long after its end */
#define SPK_BACK_MS 5000                       /* attract for so long: the game is over */
#define SPK_HOLD_MS 30000                      /* a press of Start and still attract: a start menu is up, or no credit */
#define SPK_IN_MS   1500                       /* music for so long: the screen comes */
#define SPK_QUIET   5000.f                     /* silence for so long: it goes */
#define SPK_NEXT_MS 30                         /* a new picture at most so often */

static struct {
    int on, screen;
    char fifo[108], state[108], name[64], script[540];
} spk;
static short spk_ring[SPK_RING * 2];
static volatile unsigned spk_wr;               /* frames ever put in the ring: the reader's */
static volatile unsigned spk_rd;               /* the next one to play: the callback's while it plays */
static volatile int spk_play, spk_held = 1;    /* music goes out; a game is on (or was, just now) */
static volatile int spk_over;                  /* the callback has played it out, or faded it */
static volatile long spk_mixed_ms;             /* when the callback last ran */
static void *spk_mx;                           /* the mixer it is on */
static float spk_step;                         /* frames of music for one of the mixer's */
static int spk_rate, spk_float, spk_chans;
static void (*spk_theirs)(void *, unsigned, void *);
static void *spk_theirs_data;

static long spk_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000L + t.tv_nsec / 1000000L; }

/* between four frames, where the mixer runs at another rate than a phone's music (Catmull-Rom) */
static float spk_at(unsigned i, int ch, float f)
{
    float a = spk_ring[2u * ((i - 1u) & (SPK_RING - 1u)) + (unsigned)ch], b = spk_ring[2u * (i & (SPK_RING - 1u)) + (unsigned)ch],
          c = spk_ring[2u * ((i + 1u) & (SPK_RING - 1u)) + (unsigned)ch], d = spk_ring[2u * ((i + 2u) & (SPK_RING - 1u)) + (unsigned)ch];
    return (b + .5f * f * (c - a + f * (2.f * a - 5.f * b + 4.f * c - d + f * (3.f * (b - c) + d - a)))) / 32768.f;
}

/* the sound thread: n frames of the game's are in buf */
static void spk_mix(void *buf, unsigned n, void *u)
{
    static float gain, frac;
    static long loud;
    float *fl = buf, goal, slew, step;
    short *sh = buf;
    unsigned i, at, have, k = (unsigned)spk_chans * n;
    long ms = spk_ms();
    (void)u;
    if (spk_theirs) spk_theirs(buf, n, spk_theirs_data);
    spk_mixed_ms = ms;
    if (!spk_play || spk_over) { gain = frac = 0; return; }
    for (i = 0; i < k && (spk_float ? __builtin_fabsf(fl[i]) <= SPK_LOUD : abs(sh[i]) <= 32); i++) ;
    if (i < k) loud = ms;
    goal = spk_held ? 0 : loud && ms - loud < SPK_LOUD_MS ? SPK_DUCK : 1.f;
    slew = 1.f / (.05f * (float)spk_rate);                           /* 50 ms, all the way */
    at = spk_rd;
    have = spk_wr - at;
    /* the phone's clock and the sound card's are two: up to 0.2 % faster or slower keeps the ring where it should be */
    step = ((float)have - (float)SPK_FILL) / (float)SPK_FILL * .002f;
    step = spk_step * (1.f + (step > .002f ? .002f : step < -.002f ? -.002f : step));
    for (i = 0; i < n; i++) {
        unsigned left = spk_wr - at;
        float l, r, g;
        if (left < 4u || (spk_held && gain <= 0)) { spk_over = 1; break; }
        gain += gain < goal ? slew : gain > goal ? -slew : 0;
        if (__builtin_fabsf(gain - goal) < slew) gain = goal;
        g = left < 256u ? gain * (float)(left - 4u) / 252.f : gain;  /* the phone has stopped: no click */
        l = spk_at(at, 0, frac) * g;
        r = spk_at(at, 1, frac) * g;
        if (spk_chans == 1) l = (l + r) * .5f;
        if (spk_float) {
            float *o = fl + (unsigned)spk_chans * i, v = o[0] + l;
            o[0] = v > 1.f ? 1.f : v < -1.f ? -1.f : v;
            if (spk_chans > 1) { v = o[1] + r; o[1] = v > 1.f ? 1.f : v < -1.f ? -1.f : v; }
        } else {
            short *o = sh + (unsigned)spk_chans * i;
            float v = o[0] + l * 32767.f;
            o[0] = (short)(v > 32767.f ? 32767.f : v < -32768.f ? -32768.f : v);
            if (spk_chans > 1) { v = o[1] + r * 32767.f; o[1] = (short)(v > 32767.f ? 32767.f : v < -32768.f ? -32768.f : v); }
        }
        frac += step;
        at += (unsigned)frac;
        frac -= (float)(unsigned)frac;
    }
    spk_rd = at;
}

/* the game's own callback, should one set it: kept, and called before ours */
bool al_set_mixer_postprocess_callback(void *mx, void (*cb)(void *, unsigned, void *), void *data)
{
    static bool (*r)(void *, void (*)(void *, unsigned, void *), void *);
    if (!r) r = gs_real("al_set_mixer_postprocess_callback");
    if (!r) return 0;
    if (!spk_mx || mx != spk_mx || cb == spk_mix) return r(mx, cb, data);
    spk_theirs = NULL;
    spk_theirs_data = data;
    spk_theirs = cb;
    return 1;
}

static int spk_hook(void)                      /* 1 once our callback is on the game's mixer */
{
    static int bad;
    unsigned (*freq)(void *) = gs_real("al_get_mixer_frequency");
    int (*depth)(void *) = gs_real("al_get_mixer_depth"), (*chans)(void *) = gs_real("al_get_mixer_channels");
    void *mx = qh_mixer;
    if (spk_mx) return 1;
    if (!mx || bad) return 0;
    if (!freq || !depth || !chans || !gs_real("al_set_mixer_postprocess_callback")) {
        bad = 1; lg("speaker: off - Allegro's mixer calls are missing"); return 0;
    }
    int d = depth(mx), c = chans(mx);
    spk_rate = (int)freq(mx); spk_float = d == 3 /* FLOAT32 */; spk_chans = (c >> 4) + (c & 15);
    if ((d != 1 /* INT16 */ && d != 3) || spk_chans < 1 || spk_rate < 8000) {
        bad = 1; lg("speaker: off - the game's mixer is of a kind this does not know (depth %d, channels 0x%x, %d Hz)", d, (unsigned)c, spk_rate);
        return 0;
    }
    spk_step = (float)SPK_RATE / (float)spk_rate;
    if (!al_set_mixer_postprocess_callback(mx, spk_mix, NULL)) { bad = 1; lg("speaker: off - the game's mixer takes no callback"); return 0; }
    spk_mx = mx;
    lg("speaker: the music goes into the game's main mixer, %d Hz, %d channels, %s", spk_rate, spk_chans, spk_float ? "float" : "16 bit");
    return 1;
}

/* a game is on, from the press of Start: 1. A boot, before its attract, counts as one */
static int spk_busy(long ms)
{
    static long play_ms, press_ms;
    static int played = 1, pressed;
    static int (*start)(void);
    static int looked;
    if (!looked) { looked = 1; start = (int (*)(void))sym("_Z28jjpe_is_start_button_pressedv"); play_ms = ms; }
    if (!at_attract()) { play_ms = ms; played = 1; pressed = 0; }
    if (installed || watching) if (start && (start() & 0xff)) { press_ms = ms; pressed = 1; }
    if (played && ms - play_ms > SPK_BACK_MS) played = 0;
    if (pressed && ms - press_ms > SPK_HOLD_MS) pressed = 0;
    return played || pressed;
}

static long spk_got;                           /* when the receiver last sent something */
static void spk_read(int fd, long ms)          /* into the ring; in a game, and past a full ring, thrown away */
{
    static union { unsigned char b[4096 + 4]; short s[2050]; } in;
    static unsigned part;
    for (int turns = 0; turns < 32; turns++) {
        long r = read(fd, in.b + part, 4096);
        if (r <= 0) { if (part && ms - spk_got > 500) part = 0; return; }
        spk_got = ms;
        unsigned n = (part + (unsigned)r) / 4u, used = spk_play ? spk_wr - spk_rd : 0, room, k;
        room = used < SPK_RING - 1024u ? SPK_RING - 1024u - used : 0;
        if (!spk_held) {
            for (k = 0; k < n && k < room; k++) {
                unsigned at = (spk_wr + k) & (SPK_RING - 1u);
                spk_ring[2u * at] = in.s[2u * k];
                spk_ring[2u * at + 1u] = in.s[2u * k + 1u];
            }
            __sync_synchronize();
            spk_wr += k;
        }
        part = (part + (unsigned)r) & 3u;
        for (k = 0; k < part; k++) in.b[k] = in.b[4u * n + k];
    }
}

static void spk_tell(int offered)
{
    char line[32];
    int fd = open(spk.state, O_WRONLY | O_CREAT | O_TRUNC, 0644), n;
    if (fd < 0) return;
    n = snprintf(line, sizeof line, "%d %ld\n", offered ? 1 : 0, spk_ms() / 1000);
    if (write(fd, line, (size_t)n) < 0) { }
    close(fd);
}

static int spk_launch(const char *script);
static void *spk_loop(void *u)
{
    unsigned base = 0;                         /* the ring's count where the next music begins */
    int fd = -1, was = -1, up = 0;
    long tried = 0, told = 0, held_ms = 0;
    (void)u;
    for (;; usleep(10000)) {
        long ms = spk_ms();
        int k = spk_busy(ms), offered;
        if (!spk_hook()) { spk_held = 1; continue; }                 /* this library loads into the game's starter too: not that one */
        if (!up) {
            up = 1;
            spk_tell(0);
            if (!spk_launch(spk.script)) { lg("speaker: off - %s did not start", spk.script); return NULL; }
        }
        if (k != spk_held) {
            spk_held = k; held_ms = ms;
            lg("speaker: %s", k ? "a game is on - the music stops" : "waiting for a game - the machine is a speaker again");
        }
        if (fd < 0 && (!tried || ms - tried >= 1000)) {
            tried = ms;
            fd = open(spk.fifo, O_RDWR | O_NONBLOCK | O_CLOEXEC);
            if (fd >= 0) lg("speaker: the receivers' music is read from %s", spk.fifo);
        }
        if (fd >= 0) spk_read(fd, ms);
        offered = !spk_held && fd >= 0;
        if (offered != was || ms - told >= 500) { spk_tell(offered); was = offered; told = ms; }
        if (spk_play) {
            if (spk_over || (spk_held && ms - held_ms > 500)) {      /* the phone paused or left, or a game began */
                spk_over = 1; spk_play = 0;
                base = spk_wr;
                lg("speaker: the music has stopped");
            }
            continue;
        }
        if (spk_held || ms - spk_got > 500) base = spk_wr;
        if (offered && spk_wr - base >= SPK_START && spk_mixed_ms && ms - spk_mixed_ms < 500) {
            spk_rd = spk_wr - base > SPK_FILL ? spk_wr - SPK_FILL : base + 1u;
            spk_over = 0;
            __sync_synchronize();
            spk_play = 1;
            lg("speaker: music");
        }
    }
    return NULL;
}

/* the receivers' script, on its own: no child of the game's, in a session of its own, with none of the game's files open
 * and none of its environment (LD_PRELOAD would load this library into the shell) */
static int spk_launch(const char *script)
{
    char *argv[] = { "/bin/sh", (char *)script, NULL }, *env[] = { "PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin", NULL };
    int st, pid = fork();
    if (pid < 0) return 0;
    if (!pid) {
        setsid();
        if (fork() == 0) {
            sigset_t none; sigemptyset(&none); sigprocmask(SIG_SETMASK, &none, NULL);
            for (int i = 0; i < 1024; i++) close(i);
            for (int i = 0; i < 3; i++) if (open("/dev/null", O_RDWR) < 0) break;
            execve(argv[0], argv, env);
        }
        _exit(0);
    }
    waitpid(pid, &st, 0);
    return 1;
}

/* speaker.cfg, before at_install: that hooks the game's attract for us */
static void spk_load(const char *dir)
{
    static const char *const run[] = { "speaker.sh", "shairport-sync", "dlna-speaker", "bt-speaker" };
    char path[600], line[200];
    pthread_t t;
    snprintf(path, sizeof path, "%.500s/speaker.cfg", dir);
    FILE *f = fopen(path, "r");
    if (!f) return;
    while (fgets(line, sizeof line, f)) {
        line[strcspn(line, "\r\n")] = 0;
        if (!strcmp(line, "off")) { fclose(f); return; }      /* it was on in an earlier build */
        char *v = strchr(line, ' ');
        if (v) *v++ = 0; else v = line + strlen(line);
        if (!strcmp(line, "fifo")) snprintf(spk.fifo, sizeof spk.fifo, "%s", v);
        else if (!strcmp(line, "state")) snprintf(spk.state, sizeof spk.state, "%s", v);
        else if (!strcmp(line, "name")) snprintf(spk.name, sizeof spk.name, "%s", v);
        else if (!strcmp(line, "screen")) spk.screen = 1;
    }
    fclose(f);
    if (*spk.fifo != '/' || *spk.state != '/') { lg("speaker: off - speaker.cfg does not say where its files go"); return; }
    if (!sym("_Z14jjpe_state_getv")) { lg("speaker: off - this game does not say when a game is on"); return; }
    for (unsigned i = 0; i < sizeof run / sizeof *run; i++) {        /* a stick and a Send make every mode file 0644 */
        snprintf(path, sizeof path, "%.500s/%s", dir, run[i]);
        chmod(path, 0755);
    }
    snprintf(spk.script, sizeof spk.script, "%.500s/speaker.sh", dir);
    if (access(spk.script, R_OK)) { lg("speaker: off - no %s", spk.script); return; }
    spk.on = spk_wanted = 1;
    if (pthread_create(&t, NULL, spk_loop, NULL)) { spk.on = spk_wanted = 0; lg("speaker: off - no thread"); return; }
    pthread_detach(t);
    lg("speaker: on, \"%s\"%s; Start stops the music", spk.name, spk.screen ? ", with the music screen" : "");
}

/* ---- the music screen: music_screen.h's 128 x 72 dots over the attract screen while the music plays ---------------- */
static struct {
    void *dots, *mask;                         /* the picture, a pixel a dot; what rounds each pixel off */
    int mw, mh, bad, said, beats;
    unsigned drawn;
    float a;                                   /* how far it has come in, 0..1 */
} spk_scr;

static int spk_frame(void)                     /* the drawing thread, each frame: 1 to draw it */
{
    static long came, last;
    long ms;
    int want;
    if (!spk.on || !spk.screen || spk_scr.bad) return 0;
    if (!spk_play && spk_scr.a <= 0) { came = 0; if (!spk_scr.said) return 0; }
    ms = spk_ms();
    if (!spk_play) came = 0;
    else if (!came) came = last = ms, mvz.quiet_ms = 0;
    if (came && ms - last >= SPK_NEXT_MS) {
        unsigned at = spk_rd - MVZ_N;          /* what is heard now: the card has a few ms in hand, as the screen has */
        if (spk_wr - at >= MVZ_N && spk_wr - at < SPK_RING) mvz_hear(spk_ring, SPK_RING - 1u, at);
        mvz_step((float)(ms - last));
        last = ms;
    }
    want = came && ms - came >= SPK_IN_MS && mvz.quiet_ms < SPK_QUIET && !spk_held;
    spk_scr.a = spk_held ? 0 : spk_scr.a + (want ? .05f : -.1f);
    spk_scr.a = spk_scr.a < 0 ? 0 : spk_scr.a > 1 ? 1 : spk_scr.a;
    if ((spk_scr.a > 0) != spk_scr.said) {
        spk_scr.said = spk_scr.a > 0;
        if (spk_scr.said) spk_scr.drawn = 0, lg("speaker: the music screen is up");
        else lg("speaker: the music screen is gone, %u frames, %d beats so far", spk_scr.drawn, mvz.beats);
    }
    return spk_scr.a > 0;
}

typedef struct { void *data; int format, pitch, pixel_size; } spk_lock;
static void *spk_bitmap(int w, int h)
{
    int fl = al.get_flags();
    al.set_flags(AL_VIDEO_BITMAP);             /* and no smoothing: a pixel is a dot */
    void *b = al.create(w, h);
    al.set_flags(fl);
    return b;
}
static unsigned spk_byte(float v) { return v <= 0 ? 0 : v >= 1.f ? 255u : (unsigned)(v * 255.f + .5f); }

static void spk_draw(void)                     /* round dots, amber, white at their hottest: as Stern's */
{
    static unsigned hue[256];
    static long fresh;
    if (!gx_begin()) return;
    if (!al.ok) al_media_resolve();
    int W = (int)gx.W, H = (int)gx.H, x, y;
    spk_lock *lr;
    if (!al.ok || !al.draw_tinted) { spk_scr.bad = 1; lg("speaker: no music screen - Allegro bitmap calls missing"); gx_end(); return; }
    if (spk_scr.mask && (spk_scr.mw != W || spk_scr.mh != H)) { al_destroy_bitmap_(spk_scr.mask); spk_scr.mask = NULL; }
    if (!spk_scr.mask) {
        spk_scr.mask = spk_bitmap(W, H);
        spk_scr.mw = W; spk_scr.mh = H;
        lr = spk_scr.mask ? al.lock(spk_scr.mask, AL_PIXEL_ABGR_8888_LE, AL_LOCK_WRITEONLY) : NULL;
        if (lr) {
            for (y = 0; y < H; y++)
                for (x = 0; x < W; x++) {
                    float u = ((float)x + .5f) * MVZ_W / (float)W, v = ((float)y + .5f) * MVZ_H / (float)H, c;
                    u -= (float)(int)u + .5f; v -= (float)(int)v + .5f;
                    c = (.24f - u * u - v * v) * 8.3f;
                    ((unsigned *)(void *)((char *)lr->data + (long)y * lr->pitch))[x] = spk_byte(1.f - c) << 24;
                }
            al.unlock(spk_scr.mask);
        }
        for (x = 0; x < 256; x++) {
            float v = (float)x / 255.f, hot = v > .8f ? (v - .8f) * 4.f : 0;
            hue[x] = 0xff000000u | spk_byte(.07f * v + .5f * hot) << 16 | spk_byte(.03f + .47f * v + .35f * hot) << 8 | spk_byte(.085f + .915f * v);
        }
        if (!spk_scr.dots) spk_scr.dots = spk_bitmap(MVZ_W, MVZ_H);
        if (!lr || !spk_scr.dots) { spk_scr.bad = 1; lg("speaker: no music screen - no bitmap for it"); gx_end(); return; }
        fresh = 0;
    }
    if (spk_ms() - fresh >= SPK_NEXT_MS / 2 && (lr = al.lock(spk_scr.dots, AL_PIXEL_ABGR_8888_LE, AL_LOCK_WRITEONLY))) {
        for (y = 0; y < MVZ_H; y++)
            for (x = 0; x < MVZ_W; x++) ((unsigned *)(void *)((char *)lr->data + (long)y * lr->pitch))[x] = hue[mvz.px[y * MVZ_W + x]];
        al.unlock(spk_scr.dots);
        fresh = spk_ms();
    }
    ALLEGRO_COLOR c = { spk_scr.a, spk_scr.a, spk_scr.a, spk_scr.a };
    al.draw_tinted(spk_scr.dots, c, 0, 0, MVZ_W, MVZ_H, 0, 0, gx.W, gx.H, 0);
    al.draw_tinted(spk_scr.mask, c, 0, 0, gx.W, gx.H, 0, 0, gx.W, gx.H, 0);
    spk_scr.drawn++;
    gx_end();
}
