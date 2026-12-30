/* PAD-2367: a mode's say over the ball and the game's sounds on Pinball Brothers: auto_launch, hold_ball, game_sounds
 * and music_duck, as JJP's (tools/jjp_emu/MODES.md).  Included by pbmodes.h; the coils' gate is pbgate.h.
 *
 * The game's sounds are two SDL2_mixer channels: 1 speech, 2 effects and fanfares together.  Refused ones play on at
 * volume 0, so the game's own waits for a line to end stay right.  The game dips its music with Mix_VolumeMusic while
 * channel 1 talks: pbsounds.h's hooks keep the level it had before and put ours in the dip's place. */
#define PX_FADE 0.3
#define PX_TAIL 1.5                        /* the game brings its music up again this long after a line */
#define PX_HOLD 60.0                       /* a held ball is let go by itself after this */
enum { PX_FX = 1, PX_SPEECH = 2, PX_FANFARE = 4, PX_ALL = 7 };
static struct {
    double cut[64];                        /* how much of a channel is taken away: 0 none .. 1 silent */
    int heard, share;                      /* PX_* bits; percent of the music kept at the dip, -1 the game's own */
    double ours_t;                         /* a sound of the game's a mode asked for is on its way until then */
    uint8_t ours[64];                      /* the channel plays one of those: heard */
    int base, was, vmus;                   /* the music's level out of a dip, the one before it, the game's last */
    double was_t, talk_t;                  /* when `was` was left; the last moment a heard line was playing */
    double tick;
    int hold_by; double hold_t;            /* the mode that holds the ball, -1 none */
    double lane_t, launch_t, wait_t; int tries;
} PX = {.heard = PX_ALL, .share = -1, .base = 128, .was = 128, .vmus = 128, .hold_by = -1};

static int (*ps_real_vol)(int, int);
static int (*ps_real_vmus)(int);
static int ps_clamp_vol(double v);
static void ps_level(int ch);
static void ps_put_music(void);
static int ps_owned(int ch);

static int px_playing(int ch)
{
    static int (*f)(int);
    if (!f) *(void **)&f = dlsym(RTLD_DEFAULT, "Mix_Playing");
    return f && ch >= 0 && f(ch);
}

static int px_bits(int ch) { return ch == 1 ? PX_SPEECH : ch == 2 ? PX_FX : 0; }
static int px_refused(int ch) { return ch < 64 && px_bits(ch) && !(PX.heard & px_bits(ch)) && !PX.ours[ch]; }

/* a line the player hears is playing: the game's on channel 1, or the mode's own on ours */
static int px_talking(void)
{
    if (px_playing(1) && !px_refused(1)) return 1;
    int n = pm_newest();
    return n >= 0 && PM.m[n].snd_ch == 2 && PM.our_ch >= 0 && px_playing(PM.our_ch);
}

/* the music's level now: the game's own, or ours in its dip's place */
static int px_music(double now)
{
    int silent = !(PX.heard & PX_SPEECH);
    if (PX.share < 0 && !silent) return PX.vmus;
    if (px_talking()) PX.talk_t = now;
    else if (silent || PX.share == 100) return PX.vmus > PX.base ? PX.vmus : px_playing(1) || now - PX.talk_t < PX_TAIL ? PX.base : PX.vmus;
    int dip = PX.share < 0 ? PX.vmus : ps_clamp_vol(PX.base * PX.share / 100.0);
    if (PX.talk_t == now) return dip;
    if (now - PX.talk_t < PX_TAIL) return PX.vmus > dip ? PX.vmus : dip;
    return PX.vmus;
}

/* the game set its music's level: is it the dip or the level out of it? */
static void px_music_set(int vol)
{
    double now = now_s();
    if (!px_playing(1) && (vol >= PX.base || now - PX.talk_t > PX_TAIL)) {
        if (vol < PX.base) { PX.was = PX.base; PX.was_t = now; }
        PX.base = vol;
    }
    PX.vmus = vol;
}

/* a sound of the game's starts on its channel (Mix_PlayChannelTimed, before it) */
static void px_started(int ch)
{
    if (ch < 0 || ch >= 64) return;
    double now = now_s();
    if (ch == 1 && now - PX.was_t < 1.0 && PX.was > PX.base) PX.base = PX.was;     /* the dip came first */
    PX.ours[ch] = px_bits(ch) && now < PX.ours_t;
    int own = ps_owned(ch);
    PX.cut[ch] = px_refused(ch) ? 1 : 0;
    if (own || PX.cut[ch] > 0) ps_level(ch);
}

/* a mode plays one of the game's sounds: heard whatever game_sounds says */
static void pm_game_sound(int id)
{
    if (PX.heard != PX_ALL) PX.ours_t = now_s() + 1.0;
    PM.sound((unsigned)id);
}

static void px_apply(void)
{
    int best = -1;
    for (int i = 0; i < PM.n; i++)
        if (PM.m[i].on && !PM.m[i].carried && PM.m[i].heard >= 0 && (best < 0 || PM.m[i].order > PM.m[best].order)) best = i;
    int heard = best < 0 ? PX_ALL : PM.m[best].heard;
    best = -1;
    for (int i = 0; i < PM.n; i++)
        if (PM.m[i].on && !PM.m[i].carried && PM.m[i].duck >= -1 && (best < 0 || PM.m[i].order > PM.m[best].order)) best = i;
    int share = best < 0 ? -1 : PM.m[best].duck;
    if (heard != PX.heard) say("modes: the game's sounds heard:%s%s%s", heard & PX_FX ? " fx and fanfares" : "",
                               heard & PX_SPEECH ? " speech" : "", heard ? "" : " none");
    if (share != PX.share) say("modes: the music under a callout: %d %% (-1 the game's own)", share);
    PX.heard = heard;
    PX.share = share;
}

static void px_let_go(const char *why)
{
    if (!PG.on) return;
    int kept[PG_KEEP], n;
    pthread_mutex_lock(&wr_mx);
    n = PG.nkept;
    memcpy(kept, PG.kept, sizeof kept);
    PG.on = 0;
    PG.nkept = 0;
    pthread_mutex_unlock(&wr_mx);
    PX.hold_by = -1;
    say("modes: the ball is let go (%s): %d kick%s asked for meanwhile", why, n, n == 1 ? "" : "s");
    for (int k = 0; k < n; k++) { PM.sol((unsigned)kept[k]); say("modes: coil %d, asked for while the ball was held", kept[k]); }
}

static void px_hold(int i, int on)
{
    if (!on) { if (PG.on && PX.hold_by == i) px_let_go("the mode"); return; }
    if (PM.m[i].vhold >= 0) return;                               /* its video mode holds the ball itself */
    PX.hold_by = i;
    PX.hold_t = now_s();
    if (PG.on) return;
    pthread_mutex_lock(&wr_mx);
    PG.nkept = 0;
    PG.sw_t = PX.hold_t;
    PG.on = 1;
    pthread_mutex_unlock(&wr_mx);
    say("modes: %s holds the ball", PM.m[i].title);
}

static void px_begin(int i)
{
    pm_mode_t *m = &PM.m[i];
    m->heard = m->heard0;
    m->duck = m->duck0;
    px_apply();
    if (m->hold0 && !m->vmode[0]) px_hold(i, 1);
}

static void px_end(int i)
{
    if (PX.hold_by == i) px_let_go("the mode ended");
    px_apply();
}

/* a coil of the mode's own: through the gate */
static void px_ours(int sol) { if (sol >= 0 && sol < 256) PG.pass[sol] = now_s() + 0.5; }

/* each tick, a game on or not */
static void px_tick(double now, int live)
{
    double dt = PX.tick > 0 ? now - PX.tick : 0;
    PX.tick = now;
    if (PG.on) {
        if (!live) px_let_go("the ball is over");
        else if (now - PX.hold_t >= PX_HOLD) px_let_go("its 60 seconds are up");
    }
    for (int ch = 1; ch <= 2; ch++) {
        double to = px_refused(ch) ? 1 : 0, c = PX.cut[ch], step = dt / PX_FADE;
        if (c == to) continue;
        ps_owned(ch);
        PX.cut[ch] = c < to ? (c + step > to ? to : c + step) : (c - step < to ? to : c - step);
        ps_level(ch);
    }
    ps_put_music();
    int want = 0, hand = 0;
    for (int i = 0; i < PM.n; i++)
        if (PM.m[i].on && !PM.m[i].one_ball && PM.m[i].mb_balls >= 2) { if (PM.m[i].by_hand) hand = 1; else want = 1; }
    if (PR.whole && PR.finished) want = 1;                        /* a game type's ball drains: from the lane too */
    if (bv_hand(now)) hand = 1;                                   /* PAD-2743 */
    PG.by_hand = hand && !want;
    int in = live && PG.lane >= 0 && PG.lv[PG.lane];
    if (!PG.by_hand || !in) PX.wait_t = 0;                        /* PAD-2743: their press, and the game did not kick */
    else if (PX.wait_t <= 0) PX.wait_t = now;
    else if (!PG.on && PG.launch >= 0 && PG.press_t > PX.wait_t && now - PG.press_t > 0.5) {
        PX.wait_t = now;
        say("modes: the player's press launches the ball in the shooter lane");
        px_ours(PG.launch);
        PM.sol((unsigned)PG.launch);
    }
    if (!in || !want || PG.on || PG.launch < 0) { PX.lane_t = 0; PX.tries = 0; return; }
    if (PX.lane_t <= 0) { PX.lane_t = now; PX.launch_t = now + 0.5; }
    if (now < PX.launch_t) return;
    PX.tries++;
    PX.launch_t = now + (PX.tries < 4 ? 2.5 : 10);
    say("modes: the ball in the shooter lane is launched (try %d)", PX.tries);
    px_ours(PG.launch);
    PM.sol((unsigned)PG.launch);
}
