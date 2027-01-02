/* jjp_attract.c - the owner's own photos, clips and text cards in attract (PAD-2136), included by jjpmodes.c.
 *
 * Stern's Attract tab (PAD-782) puts items of the owner's between the game's attract pages.  A JJP game draws its
 * attract in code, page after page, with no table of pages to add to, so here the items play as a round of their
 * own: once the game has been in attract `attract_every` seconds, each item in turn, full screen over the game's
 * attract, then the game's attract again for `attract_every` seconds, and so on.  title.cfg:
 *
 *   attract_item = <picture or clip of the mode folder> [seconds]     a line each, up to AT_MAX, in order
 *   attract_item = text <seconds> <line>[|<line>...]                  a text card: the lines, centred on black
 *   ... sound=<file>                                                  after the seconds (before a card's words):
 *                                                                     the sound heard with it (PAD-2836)
 *   attract_every = <seconds>                                         the game's own attract between rounds (60)
 *   attract_champions = off                                           the challenge tables (score_table) stay
 *                                                                     out of attract
 *
 * A clip's own track is not decoded here: PAD's app cuts it out beside the clip and names it in sound=.  It starts
 * with the clip's first picture.  The game's music, speech and fanfares are quiet until the item is down; its effects
 * are not, as they are how a coin and Start are heard.
 *
 * A picture shows `seconds` (6 when absent); a clip plays to its end, or for `seconds` when given.  A flipper
 * button, Start, the service menu or a game takes the item down at once.  The text card is in title.cfg's
 * font_title and title_color.  Render thread, mu held (al_flip_display), as the score table.
 */
#define AT_MAX 16
#define AT_TEXT_LINES 6
#define WK_CARDS 4                 /* PAD-2629: jjp_week.h, a card a mode board */
static int wk_cards(void), wk_card(int k, char (*line)[64]);
static struct at_item {
    int kind;                      /* 0 picture, 1 clip, 2 text card */
    char file[160];
    char text[AT_TEXT_LINES][64]; int nlines;
    int ms;                        /* 0 on a clip: to its end */
    int week;                      /* PAD-2629: challenge of the week card, 1 up: its words are made as it goes up */
    void *bmp; int bw, bh, bad;
    char snd[160]; void *volatile se;      /* PAD-2836: its sound; made by media_loader */
} at_items[AT_MAX + WK_CARDS];
static int nat_items, at_every_s = 60, at_champions = 1, at_loaded, at_hook;
static int at_cur = -1, at_in, at_l, at_r;
static long at_next_at, at_until, at_started;
static video_t *at_vid;
static int at_snd_on;                      /* PAD-2836: 0 not asked for yet, 1 asked, 2 playing */
static void *at_font; static unsigned at_rgba = 0xffffffff;

/* PAD-2836: `sound=<file>` at p -> into out; where it ends, or p when there is none */
static const char *at_snd_word(const char *p, char *out, size_t n)
{
    if (strncmp(p, "sound=", 6)) return p;
    size_t w = 0;
    for (p += 6; *p && *p != ' ' && *p != '\t'; p++) if (w + 1 < n) out[w++] = *p;
    out[w] = 0;
    while (*p == ' ' || *p == '\t') p++;
    return p;
}

static void at_cfg(const char *k, const char *v)
{
    if (!strcmp(k, "attract_every")) {
        long s = 0;
        for (const char *d = v; *d >= '0' && *d <= '9'; d++) if (s < 100000) s = s * 10 + (*d - '0');
        at_every_s = s < 5 ? 5 : s > 3600 ? 3600 : (int)s;
        return;
    }
    if (!strcmp(k, "attract_champions")) { at_champions = !(!strcmp(v, "off") || !strcmp(v, "no")); return; }
    if (nat_items >= AT_MAX) { lg("title.cfg: more than %d attract_item lines; %s left out", AT_MAX, v); return; }
    struct at_item *it = &at_items[nat_items];
    memset(it, 0, sizeof *it);
    /* hand parsing: sscanf/strtol bind to glibc 2.38 symbols the game image lacks */
    char w[160] = ""; int n = 0, wl = 0;
    while (v[n] == ' ' || v[n] == '\t') n++;
    while (v[n] && v[n] != ' ' && v[n] != '\t') { if (wl < 159) w[wl++] = v[n]; n++; }
    w[wl] = 0;
    while (v[n] == ' ' || v[n] == '\t') n++;
    if (!*w) return;
    if (!strcmp(w, "text")) {
        const char *p = v + n; long s = 0;
        while (*p >= '0' && *p <= '9') { if (s < 100000) s = s * 10 + (*p - '0'); p++; }
        while (*p == ' ' || *p == '\t') p++;
        p = at_snd_word(p, it->snd, sizeof it->snd);
        it->kind = 2; it->ms = (int)((s > 0 ? s : 6) * 1000);
        for (const char *q = p; *q && it->nlines < AT_TEXT_LINES; ) {
            const char *e = strchr(q, '|'); size_t L = e ? (size_t)(e - q) : strlen(q);
            if (L >= sizeof it->text[0]) L = sizeof it->text[0] - 1;
            memcpy(it->text[it->nlines], q, L); it->text[it->nlines][L] = 0;
            it->nlines++;
            if (!e) break;
            q = e + 1;
        }
        if (!it->nlines) { lg("title.cfg: attract_item text with no words: left out"); return; }
    } else {
        snprintf(it->file, sizeof it->file, "%s", w);
        it->kind = st_is_video(w) ? 1 : 0;
        double s = v[n] ? atof(v + n) : 0;
        it->ms = (int)(s * 1000);
        if (!it->kind && it->ms <= 0) it->ms = 6000;
        const char *p = v + n;
        while ((*p >= '0' && *p <= '9') || *p == '.' || *p == ' ' || *p == '\t') p++;
        at_snd_word(p, it->snd, sizeof it->snd);
    }
    nat_items++;
}

static void at_style(const pm_t *base) { at_font = base->font_title; at_rgba = base->title_rgba; }

/* the game's attract, as the game type menu and the score table read it; not its initials entry */
static int at_attract(void)
{
    if (!state_get || attract_st < 0 || ini_open) return 0;     /* PAD-2645: the players are asked for their initials */
    return state_get() == attract_st && (attract_hooked || !(ball_flag && ball_flag()))
           && !(ini_active && (ini_active() & 0xff));
}

static int spk_wanted;                         /* PAD-2799: jjp_speaker.c plays in the game's attract */

/* the install: the game's attract and service-menu hooks (shared with the game type menu) and its flipper buttons */
static void at_install(void)
{
    int own = nat_items;
    for (int k = 0; k < wk_cards(); k++) {                       /* PAD-2629: a card a weekly board, after the owner's items */
        struct at_item *it = &at_items[nat_items++];
        memset(it, 0, sizeof *it);
        it->kind = 2; it->ms = 8000; it->week = k + 1;
    }
    if (!nat_items && at_champions && !spk_wanted) return;
    if (!state_get) state_get = (int_fn_t)sym("_Z14jjpe_state_getv");
    if (!ball_flag) ball_flag = (int (*)(void))sym("_Z26game_flow_get_ball_in_playv");
    if (!ini_active) ini_active = (int (*)(void))sym("_Z26jjpe_enter_initials_activev");
    if (!btn_l) btn_l = (int (*)(void))sym("_Z28jjpe_is_left_flipper_pressedv");
    if (!btn_r) btn_r = (int (*)(void))sym("_Z29jjpe_is_right_flipper_pressedv");
    if (!at_hook && (nat_items || spk_wanted) && !ngt) {     /* the game type menu added them already */
        at_hook = 1;
        if (!hook_add("HookAttractModeStart_", (void *)hk_attract, "pad attract"))
            lg("attract items: no HookAttractModeStart_ list; attract is the state the game was in at install");
        hook_add("HookDiagStart_", (void *)hk_diag, "pad diag");
    }
    if (attract_st == -1 && state_get) attract_st = state_get();
    if (nat_items)
        lg("attract items: %d%s, a round every %d s of the game's attract%s", nat_items, nat_items > own ? " with the challenge of the week" : "", at_every_s,
           btn_l && btn_r ? "; a flipper button takes one down" : "");
    if (!at_champions) lg("attract items: the challenge tables stay out of attract (attract_champions = off)");
}

static void at_load(void)                            /* render thread: bitmaps are GL textures */
{
    if (at_loaded || !nat_items) return;
    at_loaded = 1;
    if (!al.ok) al_media_resolve();
    if (!al.ok) { lg("attract items: Allegro bitmap calls missing; pictures and clips off"); return; }
    if (!av.ok) av_resolve();
    int fl = al.get_flags(); al.set_flags(AL_VIDEO_BITMAP);
    for (int i = 0; i < nat_items; i++) {
        struct at_item *it = &at_items[i];
        if (it->kind) continue;
        char path[700];
        snprintf(path, sizeof path, "%s%s%s", *it->file == '/' ? "" : moddir, *it->file == '/' ? "" : "/", it->file);
        it->bmp = al.load(path);
        if (it->bmp) { it->bw = al.bw(it->bmp); it->bh = al.bh(it->bmp); lg("attract item %d: picture %s %dx%d", i + 1, it->file, it->bw, it->bh); }
        else { it->bad = 1; lg("attract item %d: Allegro could not read picture %s (png or jpg); left out", i + 1, path); }
    }
    al.set_flags(fl);
}

/* PAD-2836: media_loader's: a file used by several items is read once */
static int at_wants_sounds(void)
{
    for (int i = 0; i < nat_items; i++) if (*at_items[i].snd) return 1;
    return 0;
}
static void at_make_sounds(void)
{
    static pm_t at_pm = { .file = "title.cfg" };
    for (int i = 0; i < nat_items; i++) {
        struct at_item *it = &at_items[i];
        for (int k = 0; k < i && *it->snd && !it->se; k++) if (!strcmp(at_items[k].snd, it->snd)) it->se = at_items[k].se;
        if (*it->snd && !it->se) it->se = make_own_sound(&at_pm, it->snd, 5, "");
    }
}
/* the game's own sounds under an item's: 1 quiet, 0 back.  The music's gain is asked for again at each change, in case
 * the game sets it only when it changes */
static void at_hush(int on)
{
    at_mute = on ? SG_FANFARE | SG_SPEECH : 0;
    sg_apply(on ? "an attract item with a sound" : "the attract item is down");
    if (music_mx) al_set_mixer_gain(music_mx, music_gain);
}
/* the item's sound, as its picture goes up (a clip's: with its first picture) */
static void at_sound(struct at_item *it)
{
    if (at_snd_on || !*it->snd || (it->kind == 1 && !(at_vid && at_vid->seq))) return;
    at_snd_on = 1;
    if (!it->se) {
        lg("attract item %d sound: %s %s", at_cur + 1, it->snd, media_done ? "cannot be played on this game" : "is not read yet: silent this time");
        return;
    }
    at_snd_on = 2;
    at_hush(1);
    play(it->se);
    lg("attract item %d sound: %s plays", at_cur + 1, it->snd);
}

static void at_stop(const char *why)
{
    if (at_cur < 0) return;
    if (at_snd_on == 2) {
        stop_ours(at_items[at_cur].se);
        lg("attract item %d sound: %s stopped", at_cur + 1, at_items[at_cur].snd);
        at_hush(0);
    }
    at_snd_on = 0;
    lg("attract item %d down: %s", at_cur + 1, why);
    if (at_vid) { video_stop(at_vid); at_vid = NULL; }
    at_cur = -1;
}

static int at_begin(int i, long t)                   /* item i up, or 0 when it can't be shown */
{
    struct at_item *it = &at_items[i];
    if (it->bad) return 0;
    if (it->week && !(it->nlines = wk_card(it->week - 1, it->text))) return 0;
    if (it->kind == 0 && !it->bmp) return 0;
    if (it->kind == 1) {
        if (!av.ok) return 0;
        at_vid = video_open(it->file, 0);
        if (!at_vid) return 0;
    }
    at_cur = i; at_started = t;
    at_until = it->ms > 0 ? t + it->ms : t + 600000L;      /* a clip with no seconds: its end, at most 10 min */
    lg("attract item %d up: %s%s for %s", i + 1, it->kind == 2 ? "text card " : it->file,
       it->kind == 2 ? it->text[0] : "", it->ms > 0 ? "its seconds" : "its length");
    return 1;
}

/* every frame: the round's turn in attract.  1 while an item is on the screen */
static int at_frame(void)
{
    if (!nat_items) return 0;
    at_load();
    long t = now_ms();
    int l = btn_l ? btn_l() & 0xff : 0, r = btn_r ? btn_r() & 0xff : 0;
    int press = (l && !at_l) || (r && !at_r);
    at_l = l; at_r = r;
    if (!at_attract() || gt_open) {
        if (at_cur >= 0) at_stop(gt_open ? "the game type menu opened" : "the game left attract");
        at_in = 0;
        return 0;
    }
    if (!at_in) { at_in = 1; at_next_at = t + at_every_s * 1000L; }
    if (at_cur >= 0 && press) { at_stop("a flipper button"); at_next_at = t + at_every_s * 1000L; return 0; }
    if (at_cur >= 0) {
        struct at_item *it = &at_items[at_cur];
        int over = t >= at_until || (it->kind == 1 && at_vid && (at_vid->ended || (at_vid->failed && !at_vid->seq)));
        if (it->kind == 1 && at_vid && at_vid->failed && !at_vid->seq) it->bad = 1;
        if (!over) { at_sound(it); return 1; }
        int next = at_cur + 1;
        at_stop(t < at_until && it->bad ? "the clip would not play" : t < at_until ? "the clip ended" : "its time");
        for (; next < nat_items; next++) if (at_begin(next, t)) return 1;
        at_next_at = t + at_every_s * 1000L;
        return 0;
    }
    if (ts_show || co_show || phj_up || t < at_next_at) return 0;   /* PAD-2137: co-op result and records first; PAD-2466: a photo */
    for (int i = 0; i < nat_items; i++) if (at_begin(i, t)) return 1;
    at_next_at = t + at_every_s * 1000L;
    return 0;
}

static void at_draw(void)
{
    if (at_cur < 0 || !gx_begin()) return;
    struct at_item *it = &at_items[at_cur];
    float W = gx.W, H = gx.H;
    static const float full[4] = { 0, 0, 100, 100 };
    gx.fill_rect(0, 0, W, H, col(0x000000ff));              /* the game's attract never shows through */
    if (it->kind == 0 && it->bmp && al.ok) draw_fit(it->bmp, it->bw, it->bh, full, W, H);
    else if (it->kind == 1 && at_vid && at_vid->seq && al.ok) {
        video_upload(at_vid);
        if (at_vid->bmp) draw_fit(at_vid->bmp, at_vid->w, at_vid->h, full, W, H);
    } else if (it->kind == 2) {
        void *f = at_font && jfont ? jfont(at_font) : NULL;
        float lh = H * 0.8f / (it->nlines > 3 ? it->nlines : 3), y = (H - lh * it->nlines) / 2;
        for (int k = 0; k < it->nlines; k++)
            gx_text_box(f, at_rgba, W * 0.06f, y + k * lh + lh * 0.12f, W * 0.88f, lh * 0.76f, it->text[k]);
    }
    gx_end();
}
