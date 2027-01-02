/* jjp_photos.c - PAD-2466: a photo beside a high score, on a Jersey Jack game.  jjpmodes.c includes it after the score
 * feed; pad_photos.h asks the app and says when, here is how these games show one and whose high score is new.
 *
 * The screen: the picture is loaded and let go of on the render thread (Allegro's bitmaps are GL textures) and drawn over
 * the whole main screen, black behind it.  The game's attract is its own hook, and the state it is in half a second later
 * (as co_frame takes it).  Any switch that closes takes a photo off; the flipper buttons are asked too.
 *
 * The high scores: every table of the game's (HighScoreToDate::hstd_list, PAD-1992) is told the initials a player has just
 * entered, by store_winner(player, initials).  Each gets a copy of its vtable with that one call ours: the game's own runs
 * first, then a place whose score is the player's own final score is told to the app.  The mode champions' tables hold
 * other numbers and are left out. */
#include "pad_photos.h"

typedef void (*phj_store_t)(void *, int, const char *);
static struct { void *obj; phj_store_t store; int (*winner)(void *, int); unsigned long long (*score)(void *, int); } phj_t[64];
static int phj_nt;
static unsigned phj_told[FEED_PLAYERS + 1];     /* the game (its number) player p's high score was told for */
static volatile unsigned phj_switches;
static volatile long phj_hook_at;
static volatile int phj_st = -1;                /* the state that is attract; -1 not known yet, -2 the service menu */
static struct { void *bmp; int bw, bh; unsigned serial; float a; int l, r; } phj;

static void phj_store(void *o, int p, const char *ini)
{
    for (int i = 0; i < phj_nt; i++) {
        if (phj_t[i].obj != o) continue;
        char name[24];
        int at = p >= 1 && p <= FEED_PLAYERS ? phj_t[i].winner(o, p) : -1;
        snprintf(name, sizeof name, "%s", ini ? ini : "");
        phj_t[i].store(o, p, ini);
        ini_typed(p, name);                              /* PAD-2645: not asked for initials again */
        if (at < 0 || at > 63) return;
        long long sc = (long long)phj_t[i].score(o, at);
        if (sc <= 0 || phj_told[p] == feed.games || !feed.games) return;
        if (sc != feed.scores[p] && !(feed_score_get && sc == feed_score_get(p))) return;
        phj_told[p] = feed.games;
        ph_high(p, name, sc, feed.games);
        return;
    }
}

static int phj_named(const void *fn, const char *part)
{
    Dl_info di;
    return fn && dladdr(fn, &di) && di.dli_sname && strstr(di.dli_sname, part) != NULL;
}

/* how many of the game's own high score tables tell us */
static int phj_tables(void)
{
    hs_node **list = sym("_ZN15HighScoreToDate9hstd_listE");
    if (!list) return 0;
    for (hs_node *n = *list; n && phj_nt < (int)(sizeof phj_t / sizeof *phj_t); n = n->next) {
        uintptr_t *vt = n->obj ? *(uintptr_t **)n->obj : NULL, *c;
        if (!vt || vt == (uintptr_t *)(hs_vt + 2)) continue;                          /* a challenge's own table */
        if (!phj_named((void *)vt[6], "store_winner") || !phj_named((void *)vt[5], "get_winner_entry")
            || !phj_named((void *)vt[11], "get_score")) continue;
        if (!(c = vt_copy(vt))) { lg("photos: the size of high score table %s is not known; it is not read", n->name ? n->name : "?"); continue; }
        phj_t[phj_nt].obj = n->obj;
        phj_t[phj_nt].store = (phj_store_t)vt[6];
        phj_t[phj_nt].winner = (int (*)(void *, int))vt[5];
        phj_t[phj_nt].score = (unsigned long long (*)(void *, int))vt[11];
        c[2 + 6] = (uintptr_t)phj_store;
        __atomic_thread_fence(__ATOMIC_SEQ_CST);
        phj_nt++;
        __atomic_store_n((uintptr_t **)n->obj, c + 2, __ATOMIC_SEQ_CST);
    }
    return phj_nt;
}

static int phj_hk_attract(void *a) { (void)a; phj_st = -1; phj_hook_at = now_ms(); return 0; }
static int phj_hk_diag(void *a) { (void)a; phj_hook_at = 0; phj_st = -2; return 0; }

/* Any switch of the game's that has closed since the last frame.  Its table is read (a Switch says at +62 whether it is
 * closed): in attract the game's own dispatch hook does not reach us. */
static void **phj_sw;
static int phj_nsw;
static void phj_switches_look(void)
{
    static unsigned char was[512];
    static int seen;
    for (int i = 0; i < phj_nsw; i++) {
        unsigned char *o = phj_sw[i], on = o && o[62] == 1;
        if (on && !was[i] && seen) phj_switches++;
        was[i] = on;
    }
    seen = 1;
}

/* the end of the install, with modes or without: photos go with the score feed */
static void phj_install(void)
{
    if (!feed.armed || !feed.post || strcmp(feed.path, "/scores")) return;
    if (!state_get) state_get = (int_fn_t)sym("_Z14jjpe_state_getv");
    if (!state_get) { lg("photos: off - this game does not say when it is in attract"); return; }
    if (!ball_flag) ball_flag = (int (*)(void))sym("_Z26game_flow_get_ball_in_playv");
    if (!ini_active) ini_active = (int (*)(void))sym("_Z26jjpe_enter_initials_activev");
    if (!btn_l) btn_l = (int (*)(void))sym("_Z28jjpe_is_left_flipper_pressedv");
    if (!btn_r) btn_r = (int (*)(void))sym("_Z29jjpe_is_right_flipper_pressedv");
    int n = phj_nt ? phj_nt : phj_tables();              /* PAD-2645: read already when the players are asked */
    if (phj_st == -1) phj_st = feed.in_game ? -2 : state_get();
    hook_add("HookAttractModeStart_", (void *)phj_hk_attract, "pad photos attract");
    hook_add("HookDiagStart_", (void *)phj_hk_diag, "pad photos diag");
    const ElfW(Sym) *es = NULL; Dl_info di;
    phj_sw = sym("switch_table");
    if (phj_sw && dladdr1(phj_sw, &di, (void **)&es, RTLD_DL_SYMENT) && es) phj_nsw = (int)(es->st_size / sizeof(void *));
    if (phj_nsw > 512) phj_nsw = 512;
    lg("photos: %d switches take a photo off", phj_nsw);
    if (n) lg("photos: %d high score table(s) of the game's are read", n);
    ph_arm(n > 0);
}

static int phj_attract(long t)
{
    int st = state_get();
    if (phj_hook_at && phj_st == -1 && t - phj_hook_at >= 500) phj_st = st;
    return !feed.in_game && !gt_open && !ini_open && phj_st >= 0 && st == phj_st && (phj_hook_at || !(ball_flag && ball_flag()))
           && !(ini_active && (ini_active() & 0xff));
}

static void phj_free(void)
{
    if (phj.bmp && al_destroy_bitmap_) al_destroy_bitmap_(phj.bmp);
    phj.bmp = NULL; phj.serial = 0;
}

/* the bytes the app sent become a bitmap: Allegro loads a file, so for that moment they are one, in memory */
static void phj_load(void)
{
    static const char *const dirs[] = { "/dev/shm", "/run", "/tmp" };
    unsigned char *b; unsigned len, s;
    int png, ok = 0;
    char path[64];
    if (!(s = ph_take(&b, &len, &png))) return;
    phj_free();
    if (!al.ok) al_media_resolve();
    long t0 = now_ms();
    for (size_t i = 0; al.ok && i < sizeof dirs / sizeof *dirs && !ok; i++) {
        snprintf(path, sizeof path, "%s/pad_photo_%u.%s", dirs[i], s, png ? "png" : "jpg");
        FILE *f = fopen(path, "wb");
        if (!f) continue;
        ok = fwrite(b, 1, len, f) == len;
        if (fclose(f)) ok = 0;
        if (ok) {
            int fl = al.get_flags(); al.set_flags(AL_VIDEO_BITMAP);
            phj.bmp = al.load(path);
            al.set_flags(fl);
        }
        unlink(path);
    }
    free(b);
    if (phj.bmp) {
        static int said;
        phj.bw = al.bw(phj.bmp); phj.bh = al.bh(phj.bmp); phj.serial = s;
        if (said++ < 4) lg("photos: a picture %dx%d is loaded in %ld ms", phj.bw, phj.bh, now_ms() - t0);
    }
    ph_loaded(s, phj.bmp != NULL);
}

/* every frame (render thread, mu held), before the attract items and tables have theirs: 1 while a photo is up */
static int phj_frame(void)
{
    if (!ph.on) return phj_up = 0;
    if (!ph.w && gx_begin()) { int w = (int)gx.W, h = (int)gx.H; gx_end(); ph_size(w, h); }
    int l = btn_l ? btn_l() & 0xff : 0, r = btn_r ? btn_r() & 0xff : 0;
    if ((l && !phj.l) || (r && !phj.r)) phj_switches++;
    phj.l = l; phj.r = r;
    phj_switches_look();
    phj.a = ph_tick(phj_attract(now_ms()), at_cur >= 0 || ts_show != NULL || co_show, phj_switches);
    if (phj.bmp && ph_held() != phj.serial) phj_free();
    phj_load();
    return phj_up = phj.a >= 0 && phj.bmp != NULL;
}

static void phj_draw(void)
{
    if (!phj_up || !phj.bmp || !gx_begin()) return;
    float a = phj.a > 1 ? 1 : phj.a, W = gx.W, H = gx.H, k = W / phj.bw < H / phj.bh ? W / phj.bw : H / phj.bh;
    float w = phj.bw * k, h = phj.bh * k;
    ALLEGRO_COLOR black = { 0, 0, 0, a }, c = { a, a, a, a };
    gx.fill_rect(0, 0, W, H, black);
    if (al.draw_tinted) al.draw_tinted(phj.bmp, c, 0, 0, phj.bw, phj.bh, (W - w) / 2, (H - h) / 2, w, h, 0);
    else if (a > 0.5f) al.draw_scaled(phj.bmp, 0, 0, phj.bw, phj.bh, (W - w) / 2, (H - h) / 2, w, h, 0);
    gx_end();
}
