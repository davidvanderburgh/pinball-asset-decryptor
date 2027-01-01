/* eglshim.c - becomes libEGL.so.1, and ONLY that.
 *
 * The GL state and the framebuffer live in glraster.c / libGLESv2.so.2. This
 * file must not be built from the same source: compiling one .c into both
 * shared objects gives each library its own copy of every static, so the
 * framebuffer eglSwapBuffers presents would not be the one the draw calls
 * wrote to. libEGL therefore links against libGLESv2 and calls into it.
 */

extern long write(int, const void *, unsigned long);
extern unsigned long strlen(const char *);
extern int gettimeofday(void *, void *);
extern int nanosleep(const void *, void *);
/* PAD-484: the wall clock, from hwshim.so (LD_PRELOAD), past the game's clock
 * - see the swap pacing below. Weak: a guest without the shim has neither,
 * and the game's clock IS the wall's there. */
extern long long pad_real_us(void) __attribute__((weak));
extern void pad_real_sleep_us(long long) __attribute__((weak));
/* PAD-2709: hwshim's look at the switch block - is a video being recorded */
extern int pad_filming(void) __attribute__((weak));
extern void pad_film_swap(int late) __attribute__((weak));
extern int snprintf(char *, unsigned long, const char *, ...);
extern char *getenv(const char *);

/* provided by libGLESv2.so.2 (glraster.c) */
extern void pad_present(void);
extern void pad_target(int disp);      /* item 44: bridge emits PADGL_TARGET;
                                        * the rasteriser's is a no-op */
extern int  pad_fb_width(void);
extern int  pad_fb_height(void);
extern long pad_readback_counts(long *, long *, long *, long *, long *, long *);
extern long pad_getintegerv_hist(unsigned int *, long *);
/* Extension entry points the backend implements, resolved by name. Both
 * backends define it; the rasteriser's returns 0 for everything. */
extern void *pad_gl_proc(const char *);

static void say(const char *s) { write(2, s, strlen(s)); }

#define EGL_SUCCESS 0x3000

int eglGetError(void) { return EGL_SUCCESS; }
void *eglGetDisplay(void *native) { (void)native; return (void *)0x1001; }

int eglInitialize(void *dpy, int *major, int *minor)
{
    (void)dpy;
    if (major) *major = 1;
    if (minor) *minor = 4;
    say("[eglshim] eglInitialize -> software raster\n");
    return 1;
}

int eglBindAPI(unsigned int api) { (void)api; return 1; }

int eglChooseConfig(void *dpy, const int *attr, void *cfgs, int n, int *num)
{
    (void)dpy; (void)attr;
    if (cfgs && n > 0) ((void **)cfgs)[0] = (void *)0x2001;
    if (num) *num = 1;
    return 1;
}

void *eglCreateContext(void *dpy, void *cfg, void *share, const int *attr)
{ (void)dpy; (void)cfg; (void)share; (void)attr; return (void *)0x3001; }

/* ★ ITEM 27, THE STAR WARS FLICKER: THE GAME HAS MORE THAN ONE SURFACE, AND
 * THIS FILE USED TO COLLAPSE THEM INTO ONE SWAP CHAIN.
 *
 * Every eglCreateWindowSurface returned the same 0x4001 and every
 * eglSwapBuffers presented, so a title that renders TWO scene compositions -
 * star_wars_le draws one scene with ch1's clip and another with ch2's, on
 * alternating swaps, measured by padglhost's swap-content mask as a perfect
 * `2x60 4x60 no-draw 0/120` - had both presented to the one window at 60 Hz.
 * On the screen that is two different pictures interleaving: the "flickering
 * a lot" David reported on Star Wars, and during Tech Alerts (second scene
 * dark) it read as the alerts screen alternating with black, 32.8% black
 * frames in a 75 s capture. Godzilla and Jaws create one surface and never
 * flickered - `0x60 1x60`, the benign 30-on-60 alternation.
 *
 * So surfaces carry IDENTITY now, chained from the display the game asked
 * for: fbGetDisplayByIndex(index) -> display handle 0x6000|index ->
 * fbCreateWindow -> window handle 0x7000|index -> eglCreateWindowSurface ->
 * surface handle 0x4000|slot, with the slot's display recorded. Only the
 * PRIMARY surface presents: the first one created on display 0 (the backbox
 * LCD on every Spike 2 cabinet), or the first created if none says display
 * 0. PAD_EGL_PRIMARY=<slot> overrides for A/B - if the wrong scene survives
 * on some title, flip it without a rebuild.
 *
 * The suppressed surface's DRAWS still stream to the renderer - only its
 * present is swallowed. That is safe because every scene render begins with
 * its own full-screen background (today's per-swap captures are complete
 * single-scene pictures, never blends), so the primary's draw pass fully
 * overwrites the secondary's leftovers in the framebuffer before the
 * primary swap presents. */
#define PAD_MAX_SURF 8
static int surf_disp[PAD_MAX_SURF + 1];   /* slot -> display index        */
static int surf_n;                        /* surfaces created so far      */
static int primary_slot;                  /* the one that presents; 0 = TBD */

void *eglCreateWindowSurface(void *dpy, void *cfg, void *win, const int *attr)
{
    unsigned long w = (unsigned long)win;
    int disp = 0, slot;
    char b[96];
    (void)dpy; (void)cfg; (void)attr;
    if ((w & ~0xfful) == 0x7000ul) disp = (int)(w & 0xff);
    if (surf_n < PAD_MAX_SURF) surf_n++;
    slot = surf_n;
    surf_disp[slot] = disp;
    if (!primary_slot && disp == 0) primary_slot = slot;
    snprintf(b, sizeof b, "[eglshim] surface %d on display %d%s\n",
             slot, disp, primary_slot == slot ? " (primary)" : "");
    say(b);
    return (void *)(0x4000ul | (unsigned)slot);
}

/* ★ ITEM 44: THE DRAW SURFACE IS NO LONGER THROWN AWAY. Switching draw
 * surfaces is the ONLY way a one-threaded game switches scenes in EGL, so
 * this call is where "which display do the next draws belong to" is known -
 * and item 44 measured what discarding it cost: PAD_EGL_PRIMARY=2 presented
 * the second surface's swaps and got STILL BLACK over 279 video frames,
 * because both scenes rendered into the one framebuffer and the routing
 * information lived only here. Emit the display index into the ring (ordered
 * with the draws by construction) and let the host route.
 *
 * solo mode (PAD_EGL_PRIMARY set) keeps the old single-window suppression
 * and emits NO targets, so the A/B knob still A/Bs exactly what it used to. */
static int solo_slot(void)
{
    static int solo = -1;              /* -1 = env not read yet; 0 = routing */
    if (solo < 0) {
        const char *e = getenv("PAD_EGL_PRIMARY");
        solo = (e && *e >= '1' && *e <= '8') ? *e - '0' : 0;
    }
    return solo;
}

int eglMakeCurrent(void *dpy, void *draw, void *read, void *ctx)
{
    unsigned long d = (unsigned long)draw;
    int slot = ((d & ~0xfful) == 0x4000ul) ? (int)(d & 0xff) : 0;
    (void)dpy; (void)read; (void)ctx;
    if (slot && surf_n >= 2 && !solo_slot()) {
        static int cur_disp;           /* the host boots targeting 0 */
        int disp = surf_disp[slot];
        if (disp != cur_disp) {
            static int said;
            cur_disp = disp;
            pad_target(disp);
            if (said < 4) {
                char b[80];
                said++;
                snprintf(b, sizeof b, "[eglshim] target -> display %d "
                         "(surface %d)\n", disp, slot);
                say(b);
            }
        }
    }
    return 1;
}

/* The game runs its boot at unbounded frame rate otherwise, and moves on
 * before the asynchronous asset loader has read anything. */
struct tv_ { long sec, usec; };
struct ts_ { long sec, nsec; };

/* PAD-484: ON THE WALL CLOCK. With the game's clock running k times the wall's
 * (hwshim's game speed), pacing swaps on the game's clock would build k times
 * as many pictures a real second, and the renderer would pay for every one.
 * On the wall clock the game builds 30 a real second at any speed and skips
 * the rest, as it does on a machine whose GPU is slow (PAD-301); at 1x the
 * two clocks are the same clock and nothing changes.
 *
 * PAD-2709: UNLESS A VIDEO IS BEING RECORDED. That wants every picture the game
 * would have drawn at 1x, so `film` puts the pacing on the game's clock, and the
 * sleep with it (nanosleep, which hwshim shortens by the speed). */
static unsigned long long now_us(int film)
{
    struct tv_ t;
    if (pad_real_us && !film) return (unsigned long long)pad_real_us();
    gettimeofday(&t, 0);
    return (unsigned long long)t.sec * 1000000ULL + (unsigned long long)t.usec;
}

/* PAD-301: HOW LONG A SWAP TAKES, IN 60 Hz REFRESHES. The machine's GPU does not finish every frame
 * inside one refresh: a Godzilla Premium 1.16 traced on David's machine (2026-10-01) built its layered
 * display ~29 times a second while its 60 Hz tick ran, where this rig built all 60. The game skips a
 * frame build while the renderer is still busy (display +0xb0/b1/b2/b5), so a swap that takes two
 * refreshes is what makes the game here draw at the machine's cadence - and what showed a mode's
 * full-screen clip losing whole frames to the HUD, which a 60 Hz swap hides. PAD_SWAP_VBLANKS=N
 * (1..4); 1 is the old 60 Hz.
 * PAD_REFRESH_HZ=<hz, one decimal> is the panel's own refresh. The game's tick runs on its own 60 Hz
 * timer and a real panel's refresh is not locked to it, so the two drift and the moment the renderer
 * finishes walks across the game's loop - which is why the HUD burst through a clip a few times a
 * second on the machine, not on every frame. Locked at exactly 60.0 the race never comes round. */
static unsigned long long swap_frame_us(void)
{
    static unsigned long long us;
    if (!us) {
        const char *e = getenv("PAD_SWAP_VBLANKS"), *h = getenv("PAD_REFRESH_HZ");
        int n = (e && *e >= '1' && *e <= '4') ? *e - '0' : 1;
        unsigned long dhz = 0;                       /* tenths of a Hz */
        int frac = -1;
        char b[120];
        for (; h && ((*h >= '0' && *h <= '9') || *h == '.'); h++) {
            if (*h == '.') { if (frac >= 0) break; frac = 0; continue; }
            if (frac >= 1) continue;                 /* one decimal is plenty */
            dhz = dhz * 10 + (unsigned long)(*h - '0');
            if (frac == 0) frac = 1;
        }
        if (frac < 1) dhz *= 10;
        if (dhz < 300 || dhz > 1200) dhz = 600;      /* 30..120 Hz, else the old 60 */
        us = 10000000ULL * (unsigned long long)n / dhz;
        snprintf(b, sizeof b, "[eglshim] a swap takes %d refresh(es) of a %lu.%lu Hz panel: %lu.%lu fps at most\n",
                 n, dhz / 10, dhz % 10, dhz / (unsigned long)n / 10, dhz / (unsigned long)n % 10);
        say(b);
    }
    return us;
}

int eglSwapBuffers(void *dpy, void *surf)
{
    static unsigned long long next_us;
    static int policy_said, suppressed;
    static int was_film;
    const int film = pad_filming && pad_filming();
    unsigned long long now = now_us(film);
    const unsigned long long frame_us = swap_frame_us();
    unsigned long s = (unsigned long)surf;
    int slot = ((s & ~0xfful) == 0x4000ul) ? (int)(s & 0xff) : 0;
    int present = 1;
    (void)dpy;

    /* item 27 suppressed every non-primary present because both scenes
     * shared one framebuffer and one window - two pictures interleaving at
     * 60 Hz was the star_wars flicker. Item 44 replaces suppression with
     * ROUTING: eglMakeCurrent has already told the host which display the
     * scene that just finished belongs to, the host renders each display
     * into its own texture and window, so every swap presents. A slot of 0
     * is a handle this file did not make; present it, the old behaviour and
     * the safe direction. The pacing below runs for EVERY swap either way:
     * the game's own render loop is what is being throttled, whichever
     * scene it just drew.
     *
     * PAD_EGL_PRIMARY=<slot> is SOLO MODE now, kept as the A/B diagnostic:
     * one window, only that slot presents, no routing - and item 44
     * measured what that shows for a non-primary slot: black, because the
     * suppressed-scene draws share the primary's framebuffer. */
    if (surf_n >= 2 && slot) {
        int solo = solo_slot();
        present = solo ? (slot == solo) : 1;
        if (!policy_said) {
            char b[112];
            policy_said = 1;
            if (solo)
                snprintf(b, sizeof b, "[eglshim] %d surfaces: SOLO mode, "
                         "presenting only surface %d\n", surf_n, solo);
            else
                snprintf(b, sizeof b, "[eglshim] %d surfaces: routing each "
                         "display to its own window\n", surf_n);
            say(b);
        }
        if (!present && ++suppressed == 1)
            say("[eglshim] first suppressed swap (counted, not presented)\n");
    }
    if (present)
        pad_present();

    /* Achieved frame rate, so the cost of rasterising in emulated ARM is a
     * measured number rather than an impression. Compare a run against one
     * with PAD_GL_NORASTER=1 to separate raster cost from everything else. */
    {
        static unsigned long long t0;
        static int n;
        if (!t0) t0 = now;
        if (++n % 20 == 0) {
            char t[240];
            long e, iv, u, a, sh, pr, fr;
            fr = pad_readback_counts(&e, &iv, &u, &a, &sh, &pr);
            snprintf(t, sizeof t,
                     "[readback] after %ld frames: glGetError=%ld glGetIntegerv=%ld "
                     "GetUniformLocation=%ld GetAttribLocation=%ld GetShaderiv=%ld "
                     "GetProgramiv=%ld\n", fr, e, iv, u, a, sh, pr);
            say(t);
            {
                unsigned int names[8]; long counts[8]; int k;
                pad_getintegerv_hist(names, counts);
                for (k = 0; k < 8; k++) if (counts[k]) {
                    snprintf(t, sizeof t, "[readback]   glGetIntegerv(0x%x) x%ld\n",
                             names[k], counts[k]);
                    say(t);
                }
            }
            unsigned long long el = now - t0;
            int mfps = el ? (int)((unsigned long long)n * 1000000ULL * 10ULL / el) : 0;
            snprintf(t, sizeof t, "[eglshim] %d frames in %d ms = %d.%d fps\n",
                     n, (int)(el / 1000), mfps / 10, mfps % 10);
            say(t);
        }
    }

    if (film != was_film) { next_us = 0; was_film = film; }     /* the other clock */
    if (!next_us) next_us = now;
    /* late = a whole picture was lost and the pacing starts over; a steady lag within one loses none */
    if (film && pad_film_swap) pad_film_swap(now > next_us + frame_us);
    if (now < next_us) {
        struct ts_ req;
        unsigned long long d = next_us - now;
        req.sec = (long)(d / 1000000ULL);
        req.nsec = (long)((d % 1000000ULL) * 1000ULL);
        if (pad_real_sleep_us && !film) pad_real_sleep_us((long long)d);
        else nanosleep(&req, 0);
    }
    next_us += frame_us;
    if (next_us < now) next_us = now + frame_us;
    return 1;
}

int eglTerminate(void *dpy) { (void)dpy; return 1; }
int eglReleaseThread(void) { return 1; }

/* Returning NULL here is fatal: the game calls whatever comes back without
 * checking, which lands on address 0 and spins in its own SIGSEGV handler.
 *
 * The blanket no-op that used to be the whole of this function is ALSO how
 * video stayed invisible for a whole pass. The game uploads its video frames
 * through glTexDirectVIVMap / glTexDirectInvalidateVIV, both of them Vivante
 * extensions and both of them reached only from here - so the frames arrived,
 * were handed to GL, and went into a function that returns 0. Ask the GL
 * backend by name first; the no-op is only the fallback it always was.
 *
 * Every distinct name is logged once. An extension the game wants and does not
 * get is now visible instead of silent. */
static int noop_entry(void) { return 0; }

void *eglGetProcAddress(const char *name)
{
    static char seen[16][48];
    static int nseen;
    void *p = name ? pad_gl_proc(name) : 0;
    int i;
    for (i = 0; i < nseen; i++) {
        const char *a = seen[i], *b = name;
        while (*a && *a == *b) { a++; b++; }
        if (!*a && !*b) return p ? p : (void *)noop_entry;
    }
    if (name && nseen < 16) {
        char buf[120];
        int j = 0;
        while (name[j] && j < 47) { seen[nseen][j] = name[j]; j++; }
        seen[nseen][j] = 0;
        nseen++;
        snprintf(buf, sizeof buf, "[eglshim] proc %s -> %s\n",
                 name, p ? "bridge" : "NO-OP (not implemented)");
        say(buf);
    }
    return p ? p : (void *)noop_entry;
}

/* ---- Vivante fbdev platform helpers the game calls directly ---- */
/* item 27: the display INDEX is the start of the surface-identity chain -
 * see eglCreateWindowSurface. Index 0 is the backbox LCD on every Spike 2
 * cabinet; a title that asks for more is building a second render target,
 * and which one it is survives into the window and surface handles. */
void *fbGetDisplayByIndex(int index)
{
    char b[64];
    snprintf(b, sizeof b, "[eglshim] fbGetDisplayByIndex(%d)\n", index);
    say(b);
    if (index < 0 || index > 0xff) index = 0xff;
    return (void *)(0x6000ul | (unsigned)index);
}

/* ★ ITEM 44: ANSWER PER DISPLAY. This used to hand every display the one
 * framebuffer size, so a projector asking its own geometry was told the
 * backbox's. The default is unchanged (same size for every display - the
 * measured behaviour every verified title has always run with); PAD_GL2_W /
 * PAD_GL2_H override the answer for displays other than 0, and the host
 * sizes its second texture and window from the SAME env vars, so the two
 * sides cannot disagree. */
void fbGetDisplayGeometry(void *dpy, int *width, int *height)
{
    unsigned long d = (unsigned long)dpy;
    int disp = ((d & ~0xfful) == 0x6000ul) ? (int)(d & 0xff) : 0;
    if (disp > 0) {
        static int w2 = -1, h2 = -1;
        if (w2 < 0) {
            const char *p;
            w2 = h2 = 0;
            for (p = getenv("PAD_GL2_W"); p && *p >= '0' && *p <= '9'; p++)
                w2 = w2 * 10 + (*p - '0');
            for (p = getenv("PAD_GL2_H"); p && *p >= '0' && *p <= '9'; p++)
                h2 = h2 * 10 + (*p - '0');
            if (w2 > 0 && h2 > 0) {
                char b[80];
                snprintf(b, sizeof b, "[eglshim] display >0 geometry "
                         "override: %dx%d\n", w2, h2);
                say(b);
            }
        }
        if (w2 > 0 && h2 > 0) {
            if (width)  *width  = w2;
            if (height) *height = h2;
            return;
        }
    }
    if (width)  *width  = pad_fb_width();
    if (height) *height = pad_fb_height();
}

void *fbCreateWindow(void *dpy, int x, int y, int w, int h)
{
    unsigned long d = (unsigned long)dpy;
    int disp = ((d & ~0xfful) == 0x6000ul) ? (int)(d & 0xff) : 0;
    (void)x; (void)y; (void)w; (void)h;
    return (void *)(0x7000ul | (unsigned)disp);
}
