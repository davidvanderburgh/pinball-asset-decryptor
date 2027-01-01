/* jjp_initials.c - PAD-2645: the score feed asks the players for their initials, on a Jersey Jack game.  jjpmodes.c
 * includes it after jjp_photos.c; the rules are Spike 1's (tools/padvm/s1/s1_initials.h).
 *
 * scorefeed.cfg `initials`: at the end of a game, before the game's own high score entry, the screen asks SEND SCORES?
 * The flippers pick, Start (or Action) takes it.  No, or 20 s with no press, sends nothing.  On Yes every player enters a
 * name on the game's OWN name page, once: the feed is one more table in the game's high score list (hs_vt's way,
 * PAD-1992), the last, and every player makes it (ini_t_*).  A player who made a high score of the game's gets the one
 * page for both.  The reports go once the game is back in attract: each player's own, then the whole game's.
 *
 * A game whose end never came to the list (a slam tilt, a title without one) is asked in attract instead, and the three
 * initials are typed on a screen of ours.  30 s with no press takes them as they are.
 *
 * jjp_feed.c hands the finished report over (ini_wait, its feed_mu held); the render thread asks (ini_frame, mu held)
 * and queues the posts.  ini_mu is a leaf: nothing else is taken with it held but the queue's own lock.
 *
 * PAD-2816: from the question until the last name is in, the game's own name page music plays and the playfield's lamps
 * play an effect (ini_song_*, ini_lights).
 *
 * Start and Action are taken off the game while it asks: their dispatch is wrapped here, last, so a card of only the
 * score feed (no switch of a mode's wrapped) has it too.  The flippers are read, as the game type menu reads them. */
#ifndef INI_ASK_MS                    /* shorter in the test */
#define INI_ASK_MS    20000L
#endif
#ifndef INI_TYPE_MS                    /* shorter in the test */
#define INI_TYPE_MS   30000L
#endif
#define INI_COUNT_MS  9999L             /* the seconds left are shown from here */
#define INI_REPEAT_MS 400L
#define INI_AFTER_MS  700L              /* a press this soon after the last is the same finger: not the game's */
#define INI_WAIT_MS   20000L            /* attract never came: nothing to ask on */
#define INI_NAME      16                /* these games take up to 11 letters for a high score */
#define INI_SPACE     36
#define INI_BACK      37
#define INI_HELP      "Asks before sending scores, then for initials."

enum { INI_SHUT, INI_ASK, INI_TYPE, INI_SENT };
static pthread_mutex_t ini_mu = PTHREAD_MUTEX_INITIALIZER;
static struct {                         /* the game that waits to be asked about (ini_mu) */
    int on, players;
    unsigned number;
    long at;
    long long scores[FEED_PLAYERS + 1];
    char body[FEED_BODY];
} ini_game;
static const char *volatile ini_gone;   /* a new game, or the service menu: why the asking ends */
static struct {                         /* what is on the screen (the render thread) */
    int up, yes, player, at, sel, state;
    long last;
    int was[2]; long down[2], next[2];
    char typed[4], name[FEED_PLAYERS + 1][INI_NAME];
} ini;
static char ini_hs[FEED_PLAYERS + 1][INI_NAME];         /* the names typed for the game's own high scores */
static unsigned ini_hs_game[FEED_PLAYERS + 1];
static int ini_ready;
static struct {                         /* the asking at the game's end, and its answer (ini_mu) */
    int on, yes, no, players;           /* on: the game's own proc waits for it */
    int state, done;                    /* PAD-2816: the game's state at the question; the last player's name is in */
    unsigned number;                    /* the game (feed.games) all this is about */
    long long scores[FEED_PLAYERS + 1];
} ini_t;
static volatile int ini_picks;
static volatile long ini_opened, ini_btn_until;
static struct { void *obj; swd_t orig; } ini_btn[2];    /* Start, Action */

static void ini_rows(void)
{
    if (feed.initials && feed.post && !*feed.campaign) cc_stock_row("scoreini", "Score Feed Initials", "Off, On", "On", INI_HELP);
}

/* 1: this game's report waits for the players' answer */
static int ini_wanted(void)
{
    if (!ini_ready || !feed.initials || *feed.campaign) return 0;
    int found; long long v = cc_value("", "scoreini", &found);
    return !found || v == 1;            /* no menu of ours: the tick asked for it, so On */
}

static void ini_send(int p);
/* the game's thread, feed_mu held: the game is over, its report ready */
static void ini_wait(const char *body, unsigned number, int players, const long long *sc)
{
    pthread_mutex_lock(&ini_mu);
    ini_game.on = 1; ini_game.number = number; ini_game.players = players; ini_game.at = now_ms();
    memcpy(ini_game.scores, sc, sizeof ini_game.scores);
    snprintf(ini_game.body, sizeof ini_game.body, "%s", body);
    ini_gone = NULL;
    if (ini_t.number == number && (ini_t.yes || ini_t.no)) {     /* answered at the game's end, the names on its own page */
        if (ini_t.yes) {
            for (int p = 1; p <= players; p++) {
                snprintf(ini.name[p], INI_NAME, "%s", ini_hs_game[p] == number ? ini_hs[p] : "");
                lg("score feed: player %d is \"%s\", from the game's own name page", p, ini.name[p]);
                ini_send(p);
            }
            ini_send(0);
        }
        ini_game.on = 0;
        pthread_mutex_unlock(&ini_mu);
        return;
    }
    pthread_mutex_unlock(&ini_mu);
    ini_opened = now_ms();
    __atomic_store_n(&ini_open, 1, __ATOMIC_SEQ_CST);        /* Start is ours from here: the question is on its way */
}

/* any thread: a new game started, or the service menu opened */
static void ini_cancel(const char *why)
{
    pthread_mutex_lock(&ini_mu);
    if (ini_game.on || ini_t.on) ini_gone = why;
    pthread_mutex_unlock(&ini_mu);
}

/* the game's own high score entry: player p typed this (jjp_photos.c's table hook) */
static void ini_typed(int p, const char *name)
{
    if (!feed.initials || p < 1 || p > FEED_PLAYERS || !name || !feed.in_game) return;
    char b[INI_NAME]; size_t n = 0;
    while (*name == ' ') name++;
    for (; *name && n + 1 < sizeof b; name++) if ((unsigned char)*name >= 32 && (unsigned char)*name < 127) b[n++] = *name;
    while (n && b[n - 1] == ' ') n--;
    b[n] = 0;
    if (!n) return;
    pthread_mutex_lock(&ini_mu);
    memcpy(ini_hs[p], b, sizeof b);
    ini_hs_game[p] = feed.games;
    pthread_mutex_unlock(&ini_mu);
}

/* ---- Start and Action (the switch thread) ---- */
static void ini_press(int k, unsigned a)
{
    long t = now_ms();
    if (__atomic_load_n(&ini_open, __ATOMIC_SEQ_CST)) {
        if (t - ini_opened > 150) __atomic_add_fetch(&ini_picks, 1, __ATOMIC_SEQ_CST);
        ini_btn_until = t + INI_AFTER_MS;
        return;
    }
    if (t < ini_btn_until) return;
    if (ini_btn[k].orig) ini_btn[k].orig(a);
}
static void ini_w_start(unsigned a) { ini_press(0, a); }
static void ini_w_action(unsigned a) { ini_press(1, a); }

/* ---- the picture behind the question: the name page's own, where the title has one (a movie on Guns N' Roses and
 * Godfather, a still on Wonka), played as that page plays it: reset on the game's proc, a frame a flip ---- */
static struct { void *movie, *still; void (*reset)(void *, int), (*advance)(void *, int), (*render)(void *), (*end)(void *); } ini_bg;
static void ini_bg_find(void)
{
    ini_bg.reset = (void (*)(void *, int))sym("_ZN9JJPEMovie11reset_movieEb");
    ini_bg.advance = (void (*)(void *, int))sym("_ZN9JJPEMovie13advance_frameEb");
    ini_bg.render = (void (*)(void *))sym("_ZN9JJPEMovie6renderEv");
    ini_bg.end = (void (*)(void *))sym("_ZN9JJPEMovie9end_movieEv");
    if (ini_bg.reset && ini_bg.advance && ini_bg.render && ini_bg.end) ini_bg.movie = sym("jm_hstd_bg");
    if (ini_bg.movie) return;
    ini_bg.reset = (void (*)(void *, int))sym("_ZN10JJPESprite12setup_bitmapEv");       /* takes the sprite alone */
    ini_bg.render = (void (*)(void *))sym("_ZN10JJPESprite6renderEv");
    ini_bg.end = (void (*)(void *))sym("_ZN10JJPESprite14cleanup_bitmapEv");
    if (ini_bg.reset && ini_bg.render && ini_bg.end) ini_bg.still = sym("sp_hstd_bg");
}
static void ini_bg_up(int up)           /* the game's proc */
{
    void *o = ini_bg.movie ? ini_bg.movie : ini_bg.still;
    if (!o) return;
    if (up) ini_bg.reset(o, 0); else ini_bg.end(o);
}
static int ini_bg_draw(void)            /* the render thread, while the proc waits */
{
    if (ini_bg.movie) { ini_bg.advance(ini_bg.movie, 1); ini_bg.render(ini_bg.movie); return 1; }
    if (ini_bg.still) { ini_bg.render(ini_bg.still); return 1; }
    return 0;
}

/* ---- PAD-2816: the question and the name page as one: the page's music and the lamps ---- */
/* 1 from the question until the last name is in, on the game's own page or on ours */
static int ini_show(void)
{
    if (__atomic_load_n(&ini.up, __ATOMIC_SEQ_CST) != INI_SHUT || __atomic_load_n(&ini_t.on, __ATOMIC_SEQ_CST)) return 1;
    if (!ini_t.yes || ini_t.number != feed.games || !feed.in_game || !state_get) return 0;
    return (ini_active && (ini_active() & 0xff)) || (!ini_t.done && state_get() == ini_t.state);     /* the page, or on the way to it */
}

/* The name page's song goes by another name on each title, and Elton John has one for each band song, so the game is asked:
 * its own music rules (the list update_music() walks) are called with its state word set to the name page's for that
 * moment.  Only the word: jjpe_state_set() would tell the whole game.  On the game's proc, where nothing else of the game's
 * runs until it sleeps; mu keeps our own frame out. */
#define INI_STATE_NAMES 10              /* what jjpe_enter_initials_active() compares with, on every title */
static struct { int taken; void (*fn)(void); } ini_song;
static volatile int *ini_state_word(void)
{
    const unsigned char *c = (const unsigned char *)state_get;
    int32_t rel;
    if (c[0] == 0xf3 && c[1] == 0x0f && c[2] == 0x1e && c[3] == 0xfa) c += 4;      /* endbr64 */
    if (c[0] != 0x8b || c[1] != 0x05 || c[6] != 0xc3) return NULL;                 /* mov word(%rip),%eax; ret */
    memcpy(&rel, c + 2, sizeof rel);
    return (volatile int *)(c + 6 + rel);
}
static void (*ini_song_ask(const char **why))(void)
{
    upd_node_t **list = (upd_node_t **)sym("_ZN6UpdateI14UpdateBGMusic_PPFvvEE4listE");
    volatile int *word = state_get && ini_active ? ini_state_word() : NULL;
    void (*song)(void) = NULL;
    int was, r = 0, n = 0;
    *why = "its music list was not found";
    if (!list || !update_music_fn) return NULL;
    *why = "its state was not found";
    if (!word || (was = *word) != state_get()) return NULL;
    pthread_mutex_lock(&mu);
    *word = INI_STATE_NAMES;
    if (ini_active() & 0xff) {
        *why = "it names no song for that page";
        for (upd_node_t *u = __atomic_load_n(list, __ATOMIC_SEQ_CST); u && !r && n < 1000; u = u->next, n++)
            if (u != &music_node && u->desc && u->desc->fn) { song = NULL; r = ((int (*)(void (**)(void)))u->desc->fn)(&song); }
    }
    *word = was;
    pthread_mutex_unlock(&mu);
    return r == 0 || r == -1 || r == -2 ? NULL : song;      /* -1 leave the music be, -2 add to it */
}
static void (*ini_music(void))(void)    /* pad_music_update: the song that is ours to ask for, or NULL */
{
    if (ini_song.taken && !ini_show()) ini_song.taken = 0;
    return ini_song.taken ? ini_song.fn : NULL;
}
static void ini_song_tick(void)         /* the game's proc */
{
    static int busy;                    /* a call of the game's can come back in here */
    int show = ini_show();
    if (busy || show == ini_song.taken) return;
    busy = 1;
    if (show) {
        const char *why, *name = "?";
        Dl_info di;
        ini_song.fn = ini_song_ask(&why);
        ini_song.taken = 1;
        if (!ini_song.fn) lg("score feed: the game's music stays as it is: %s", why);
        else {
            if (dladdr((void *)ini_song.fn, &di) && di.dli_sname) name = di.dli_sname;
            lg("score feed: the name page's music from here on (%s)", name);
            music_reconsider("the score feed asks");
        }
    } else {
        ini_song.taken = 0;
        if (ini_song.fn) music_reconsider("the score feed has asked");
    }
    busy = 0;
}
static int hk_ini_song(void *a) { (void)a; if (!am_proc || am_proc()) ini_song_tick(); return 0; }

/* ---- the lamps (the render thread, mu held): Spike 1's effects (tools/padvm/s1/s1_initials.h ini_effect, PAD-2700) ---- */
enum { INI_DARK, INI_FIRE, INI_SPARKLE, INI_PULSE, INI_CHASE, INI_RAINBOW };
#define INI_TICK_MS  66
#define INI_KIND_OFF 0x38               /* a Lamp's kind: the low 5 bits say which colors it has */
static struct ini_lamp { void *o; const char *name; unsigned want, show; unsigned char one, twin, heat; } *ini_lamps;
static int ini_nlamps, ini_fx, ini_speed, ini_lit;
static unsigned ini_rgb;

/* the lamp's name says it is a playfield lamp for minutes: no flasher or spotlight (made for short bursts), no button (it
 * shows what the game wants), no lamp of the cabinet, the back panel or the topper */
static int ini_lamp_ours(const char *name)
{
    static const char *const out[] = { "acc_", "action_button", "back_panel", "backer", "backpanel", "beacon", "bottomer", "bt_button",
        "button_", "cab_", "cabinet", "fl_", "flash", "headlight", "hot_rail", "hotrail", "marquee_row", "panel_back", "prox_",
        "rail_0", "rail_1", "rail_2", "rail_3", "rail_4", "rail_5", "rail_6", "rail_7", "rail_8", "rail_9", "spot_", "spotlight",
        "start_button", "tilt_warning", "topper", "unused" };
    if (strncmp(name, "lp_", 3)) return 0;
    for (const char *p = name + 3; p; p = strchr(p, '_') ? strchr(p, '_') + 1 : NULL)       /* at the start of a word: a gobstopper is no topper */
        for (unsigned i = 0; i < sizeof out / sizeof *out; i++)
            if (!strncmp(p, out[i], strlen(out[i]))) return 0;
    return 1;
}
static void cb_ini_lamps(const char *name, uintptr_t a, size_t sz)
{
    static uintptr_t vt;
    if (!vt) { void *v = sym("_ZTV4Lamp"); vt = v ? (uintptr_t)v + 16 : 1; }
    if (sz < LAMP_CHANNEL_OFF + 4 || (a & 7) || *(uintptr_t *)a != vt || !lamp_fitted((void *)a) || !ini_lamp_ours(name)) return;
    if (!(ini_nlamps & 255)) {
        struct ini_lamp *more = realloc(ini_lamps, (size_t)(ini_nlamps + 256) * sizeof *more);
        if (!more) return;
        ini_lamps = more;
    }
    unsigned kind = *(unsigned *)(a + INI_KIND_OFF) & 31;
    ini_lamps[ini_nlamps++] = (struct ini_lamp){ .o = (void *)a, .name = name, .one = kind == 1 || kind == 2 || kind == 4 || kind == 8 };
}
static int ini_lamp_order(const void *a, const void *b) { return strcmp(((const struct ini_lamp *)a)->name, ((const struct ini_lamp *)b)->name); }

static int ini_lights_set(void)         /* scorefeed.cfg `lights`: 1 when an effect is to play */
{
    static const char *const fx[] = { "none", "fire", "sparkle", "pulse", "chase", "rainbow" };
    static const struct { const char *name; int eighths; } speeds[] = { { "slowest", 1 }, { "slower", 2 }, { "slow", 4 }, { "normal", 8 }, { "fast", 16 } };
    char word[3][16] = { "fire", "", "" }, *e = word[0], *c = word[1], *s = word[2];
    const char *at = feed.lights;       /* no sscanf or strtoul: the image's glibc lacks their C23 names */
    for (int i = 0; i < 3 && *(at += strspn(at, " \t")); i++) {
        size_t n = strcspn(at, " \t");
        snprintf(word[i], sizeof word[i], "%.*s", (int)n, at);
        at += n;
    }
    ini_fx = INI_FIRE; ini_speed = 8; ini_rgb = 0xff8000;
    for (int i = 0; i < 6; i++) if (!strcmp(e, fx[i])) ini_fx = i;
    for (int i = 0; i < 5; i++) if (!strcmp(s, speeds[i].name)) ini_speed = speeds[i].eighths;
    if (*c == '#' && strspn(c + 1, "0123456789abcdefABCDEF") == 6 && !c[7]) {
        ini_rgb = 0;
        for (int i = 1; i < 7; i++) ini_rgb = ini_rgb << 4 | (unsigned)(c[i] <= '9' ? c[i] - '0' : (c[i] | 32) - 'a' + 10);
    }
    return ini_fx != INI_DARK;
}
static int ini_wants_lamps(void) { return ini_ready && ini_fx != INI_DARK; }

static unsigned ini_wave(unsigned at) { at &= 511; return at < 256 ? at : 511 - at; }      /* 0-255, there and back over 512 steps */
static unsigned ini_hue(unsigned h)     /* 0-1535 round the wheel */
{
    unsigned up = h & 255, down = 255 - up;
    switch (h >> 8 & 7) {
    case 0: return 0xff0000u | up << 8;
    case 1: return down << 16 | 0xff00u;
    case 2: return 0xff00u | up;
    case 3: return down << 8 | 0xffu;
    case 4: return up << 16 | 0xffu;
    default: return 0xff0000u | down;
    }
}
/* lamp i at step n of the effect (15 a second at the normal speed): its color, and in *one what a lamp of one color shows */
static unsigned ini_effect(unsigned i, unsigned n, unsigned *one)
{
    unsigned count = (unsigned)ini_nlamps, v = 0;
    int h = ini_lamps[i].heat;
    if (ini_fx == INI_FIRE) {           /* it wanders, with a sudden dip now and then */
        if (!h) h = 60 + (int)(fx_rand() >> 8 & 127);
        h += (int)((fx_rand() >> 8) % 91u) - 45 + (165 - h) / 8;
        if (!(fx_rand() >> 8 & 15)) h -= 80 + (int)(fx_rand() >> 8 & 63);
        ini_lamps[i].heat = (unsigned char)(h = h < 25 ? 25 : h > 255 ? 255 : h);
        *one = (unsigned)(h * h) / 255u;
        return (unsigned)(h < 125 ? 55 + h * 8 / 5 : 255) << 16 | (unsigned)(h < 85 ? 0 : (h - 85) * 7 / 8) << 8;
    }
    if (ini_fx == INI_SPARKLE) {
        h -= h / 5 + 6;
        if (h < 0) h = 0;
        if (!((fx_rand() >> 8) % 28u)) h = 255;
        ini_lamps[i].heat = (unsigned char)h;
        v = (unsigned)h;
    } else if (ini_fx == INI_PULSE) {   /* 2.6 seconds a breath */
        v = ini_wave(n * 13);
        v = 12 + v * v * 243 / 65025;
    } else if (ini_fx == INI_CHASE) {   /* every sixth lamp, with a tail */
        unsigned d = (n / 2 + 6 - i % 6) % 6;
        v = d == 0 ? 255 : d == 1 ? 60 : 0;
    } else {
        v = ini_wave(n * 13 + i * 512 / count);
        *one = 12 + v * v * 243 / 65025;
        return ini_hue((n * 21 + i * 1536 / count) % 1536u);
    }
    *one = v;
    return ((ini_rgb >> 16 & 255) * v / 255) << 16 | ((ini_rgb >> 8 & 255) * v / 255) << 8 | (ini_rgb & 255) * v / 255;
}
static unsigned ini_fade(unsigned from, unsigned to, int left)      /* left: the ticks to go, this one included */
{
    unsigned out = 0;
    for (int sh = 0; sh < 24; sh += 8) {
        int a = from >> sh & 255, b = to >> sh & 255;
        out |= (unsigned)(a + (b - a) / left) << sh;
    }
    return out;
}

static void ini_lights(void)
{
    static int looked;
    static long next;
    static unsigned part, step;
    if (!ini_wants_lamps()) return;
    /* a mode's lamps, and a light show made for the song that plays, go first */
    int on = our_lb && ini_show() && !any_ours_running() && !(lsh && lsh_cur >= 0);
    if (!on) {
        if (!ini_lit) return;
        ini_lit = 0;                    /* every one is the game's again */
        for (int i = 0; i < ini_nlamps; i++) lamp_give_back(ini_lamps[i].o);
        if (!any_ours_running() && !(lsh && lsh_cur >= 0) && !jct_has_dark()) lb_activate(0);
        lg("score feed: the lamps are the game's again");
        return;
    }
    if (!looked) {
        looked = 1;
        walk_dynsym(cb_ini_lamps);
        qsort(ini_lamps, (size_t)ini_nlamps, sizeof *ini_lamps, ini_lamp_order);       /* the effects go round by name: a row's lamps in turn */
        for (int i = 0; i < ini_nlamps; i++) {          /* the white half of an RGB lamp would wash the color out */
            size_t n = strlen(ini_lamps[i].name), cut = 0;
            if (n > 2 && !strcmp(ini_lamps[i].name + n - 2, "_w")) cut = n - 2;
            if (n > 6 && !strcmp(ini_lamps[i].name + n - 6, "_white")) cut = n - 6;
            for (int k = 0; cut && ini_lamps[i].one && k < ini_nlamps; k++)
                if (!strncmp(ini_lamps[k].name, ini_lamps[i].name, cut) && !ini_lamps[k].name[cut]) ini_lamps[i].twin = 1;
        }
        if (!ini_nlamps) lg("score feed: no playfield lamps were found, so they stay as they are");
    }
    if (!ini_nlamps) return;
    long t = now_ms();
    if (!ini_lit) {
        ini_lit = 1; next = 0; part = step = 0;
        for (int i = 0; i < ini_nlamps; i++) ini_lamps[i].heat = 0;
        lg("score feed: %d playfield lamps play while the players are asked", ini_nlamps);
    }
    if (t < next) return;
    next = t + INI_TICK_MS;
    part += step ? (unsigned)ini_speed : 8;             /* in eighths of a step */
    for (; part >= 8; part -= 8) {
        step++;
        for (unsigned i = 0; i < (unsigned)ini_nlamps; i++) {
            unsigned one, v;
            if (ini_fx == INI_FIRE && ((i ^ step) & 1) && step > 1) continue;      /* half of them a step: flames are not in time */
            v = ini_effect(i, step, &one);
            ini_lamps[i].want = ini_lamps[i].twin ? 0 : ini_lamps[i].one ? one * 0x10101u : v;
        }
    }
    for (unsigned i = 0; i < (unsigned)ini_nlamps; i++) {          /* slower than normal, a lamp fades to where it is going: no jumps */
        struct ini_lamp *l = &ini_lamps[i];
        int left = (int)(8 - part + (unsigned)ini_speed - 1) / ini_speed;
        if (ini_fx == INI_FIRE && !((i ^ step) & 1)) left += 8 / ini_speed;        /* a flame has two steps for it */
        l->show = ini_speed >= 8 || step == 1 ? l->want : ini_fade(l->show, l->want, left);
        lamp_put(l->o, l->show >> 16 & 255, l->show >> 8 & 255, l->show & 255);
    }
    lb_activate(1);
}

/* ---- the score feed as one of the game's high score tables (the game's end, on a proc of the game's) ----
 * HighScoreToDate::game_end asks each enabled table to check for winners, then has every player with a place enter one
 * name for all of theirs, then stores it in each. */
static unsigned char ini_t_enabled(void *o) { (void)o; return feed.in_game && ini_wanted(); }
static void ini_t_check(void *o, const char *fallback)
{
    char type[32] = "", chal[64] = "";
    (void)o; (void)fallback;
    if (!ini_t_enabled(o)) return;
    pthread_mutex_lock(&feed_mu);
    feed_read();
    feed_game_type(type, sizeof type, chal, sizeof chal);
    unsigned number = feed.games;
    int players = feed.players < 1 ? 1 : feed.players;
    pthread_mutex_lock(&ini_mu);
    int again = ini_t.number == number;
    if (!again) {
        memset(&ini_t, 0, sizeof ini_t);
        ini_t.number = number; ini_t.players = players;
        ini_t.state = state_get();
        memcpy(ini_t.scores, feed.scores, sizeof ini_t.scores);
        ini_t.on = strcmp(type, "practice") != 0;              /* a practice game is not reported: nothing to ask */
        ini_gone = NULL;
    }
    int ask = !again && ini_t.on;
    pthread_mutex_unlock(&ini_mu);
    pthread_mutex_unlock(&feed_mu);
    if (!ask) return;
    ini_bg_up(1);
    ini_opened = now_ms();
    __atomic_store_n(&ini_open, 1, __ATOMIC_SEQ_CST);
    ini_song_tick();
    /* the render thread asks and answers.  No lock is held here: the game may end this proc in its sleep */
    for (long t0 = now_ms(), top = t0; __atomic_load_n(&ini_t.on, __ATOMIC_SEQ_CST); p_sleep(1)) {
        if (__atomic_load_n(&ini.up, __ATOMIC_SEQ_CST) != INI_SHUT) top = now_ms();      /* on the screen: it ends by itself */
        if (now_ms() - top < 5000) continue;
        pthread_mutex_lock(&ini_mu);
        ini_t.on = 0; ini_t.no = 1;
        pthread_mutex_unlock(&ini_mu);
        __atomic_store_n(&ini_open, 0, __ATOMIC_SEQ_CST);
        lg("score feed: game %u: the question never came on the screen - not sent", number);
    }
    pthread_mutex_lock(&mu);            /* its last frame is drawn */
    pthread_mutex_unlock(&mu);
    if (!ini_t.yes) ini_bg_up(0);       /* the name page that comes next resets it itself */
    ini_song_tick();                    /* not Yes: the game's own music again */
}
static int ini_t_winner(void *o, int p)
{
    (void)o;
    return ini_t.yes && ini_t.number == feed.games && p >= 1 && p <= ini_t.players ? p - 1 : -1;
}
static void ini_t_store(void *o, int p, const char *name)
{
    (void)o;
    ini_typed(p, name);
    if (p >= ini_t.players) ini_t.done = 1;
}
static int ini_t_entries(void *o) { (void)o; return FEED_PLAYERS; }
static long ini_t_credits(void *o, int i) { (void)o; (void)i; return 0; }
static const char *ini_t_title(void *o, int i) { (void)o; (void)i; return "YOUR SCORE"; }
static unsigned long long ini_t_score(void *o, int i)
{
    (void)o;
    return i >= 0 && i < FEED_PLAYERS && ini_t.scores[i + 1] > 0 ? (unsigned long long)ini_t.scores[i + 1] : 0;
}
static const char *ini_t_initials(void *o, int i) { (void)o; return i >= 0 && i < FEED_PLAYERS ? ini_hs[i + 1] : ""; }
static void ini_t_reset(void *o, int all) { (void)o; (void)all; }
static const void *const ini_t_vt[2 + 16] = {                  /* hs_vt's order */
    0, 0,
    (void *)hs_nothing, (void *)hs_nothing, (void *)ini_t_reset, (void *)ini_t_enabled, (void *)ini_t_check,
    (void *)ini_t_winner, (void *)ini_t_store, (void *)ini_t_entries, (void *)hs_zero, (void *)ini_t_credits,
    (void *)ini_t_title, (void *)ini_t_score, (void *)ini_t_initials, (void *)hs_zero, (void *)hs_zero, (void *)hs_zero,
};

static int ini_t_install(void)
{
    static struct { const void *vt; char room[256]; } obj;     /* room: a field of the game's class, if any is read */
    static hs_node node;
    hs_node **tail = sym("_ZN15HighScoreToDate9hstd_listE");
    if (!p_sleep) p_sleep = (void (*)(unsigned))sym("_Z10proc_sleepj");
    ini_bg_find();
    if (!tail || !p_sleep || !sym("_ZN15HighScoreToDate8game_endEv")) return 0;
    while (*tail) tail = &(*tail)->next;
    obj.vt = ini_t_vt + 2;
    node.order = 9000; node.obj = &obj; node.name = "score feed";
    __atomic_store_n(tail, &node, __ATOMIC_SEQ_CST);
    return 1;
}

/* after the switches are wrapped, with modes or without */
static void ini_install(void)
{
    static const char *const names[2] = { "dswitch_start", "dswitch_action_button" };
    if (!feed.initials || !feed.armed || !feed.post || ini_btn[0].orig) return;      /* never wrapped twice */
    if (*feed.campaign) { lg("score feed: online co-op is on, so nobody is asked for initials"); return; }
    if (!state_get) state_get = (int_fn_t)sym("_Z14jjpe_state_getv");
    if (!ini_active) ini_active = (int (*)(void))sym("_Z26jjpe_enter_initials_activev");
    if (!btn_l) btn_l = (int (*)(void))sym("_Z28jjpe_is_left_flipper_pressedv");
    if (!btn_r) btn_r = (int (*)(void))sym("_Z29jjpe_is_right_flipper_pressedv");
    int got = 0;
    for (int k = 0; k < 2; k++) {
        ini_btn[k].obj = sym(names[k]);
        if (!ini_btn[k].obj) continue;
        void **slot = (void **)((char *)ini_btn[k].obj + 0x10);
        ini_btn[k].orig = (swd_t)*slot;
        if (!ini_btn[k].orig) continue;
        __atomic_store_n(slot, (void *)(k ? ini_w_action : ini_w_start), __ATOMIC_SEQ_CST);
        got |= 1 << k;
    }
    if (!phj_nt) phj_tables();
    if (!am_proc) am_proc = (int (*)(void))sym("_Z16proc_am_i_a_procv");
    ini_ready = state_get && btn_l && btn_r && (got & 1);
    if (ini_ready) lg("score feed: the players are asked for their initials after each game (the flippers and Start%s; %d high "
                      "score table(s) read; names on %s)", got & 2 ? " or Action" : "", phj_nt,
                      ini_t_install() ? "the game's own page" : "a screen of ours: this title has no list to join");
    if (ini_ready) {                    /* PAD-2816 */
        music_node_in();
        if (update_music_fn) { hook_add("HookLampRender_", (void *)hk_ini_song, "pad name page music"); hook_add("HookUpdate_", (void *)hk_ini_song, "pad name page music"); }
        ini_lights_set();
    } else lg("score feed: this game's buttons were not found, so nobody is asked and the scores go as they are");
}

/* ---- the posts ---- */
/* the report as player p's own: the same fields, then event, player, score and initials (Spike 1's) */
static size_t ini_player_json(char *o, size_t cap, const char *body, int p, long long score, const char *name)
{
    char q[2 * INI_NAME + 4];
    size_t n = strlen(body);
    if (!n || body[n - 1] != '}') return 0;
    feed_str(q, sizeof q, name);
    int m = snprintf(o, cap, "%.*s,\"event\":\"player_score\",\"player\":%d,\"score\":%lld,\"initials\":%s}", (int)(n - 1), body, p,
                     score > 0 ? score : 0, q);
    return m > 0 && (size_t)m < cap ? (size_t)m : 0;
}
static size_t ini_names_json(char *o, size_t cap, const char *body, int players, const char (*name)[INI_NAME])
{
    size_t n = strlen(body);
    if (!n || body[n - 1] != '}') return 0;
    int m = snprintf(o, cap, "%.*s,\"names\":[", (int)(n - 1), body);
    for (int p = 1; p <= players && m > 0 && (size_t)m < cap; p++) {
        char q[2 * INI_NAME + 4];
        feed_str(q, sizeof q, name[p]);
        m += snprintf(o + m, cap - (size_t)m, "%s%s", p > 1 ? "," : "", q);
    }
    if (m > 0 && (size_t)m < cap) m += snprintf(o + m, cap - (size_t)m, "]}");
    return m > 0 && (size_t)m < cap ? (size_t)m : 0;
}

static void ini_send(int p)             /* player p's, or 0: the whole game's */
{
    char b[FEED_BODY];
    size_t n = p ? ini_player_json(b, sizeof b, ini_game.body, p, ini_game.scores[p], ini.name[p])
                 : ini_names_json(b, sizeof b, ini_game.body, ini_game.players, (const char (*)[INI_NAME])ini.name);
    if (!n) {                           /* never lost for want of room: as it would have gone with nobody asked */
        lg("score feed: game %u: the initials did not fit", ini_game.number);
        if (!p) feed_push(ini_game.body, 1, ini_game.number);
        return;
    }
    feed_push(b, 1, ini_game.number);
}

static void ini_shut(void)
{
    long t = now_ms();
    ini.up = INI_SHUT;
    ini_game.on = 0; ini_gone = NULL;
    if (ini_t.on) { if (!ini_t.yes) ini_t.no = 1; __atomic_store_n(&ini_t.on, 0, __ATOMIC_SEQ_CST); }
    if (ini_btn_until < t + 150) ini_btn_until = t + 150;
    __atomic_store_n(&ini_open, 0, __ATOMIC_SEQ_CST);
}

/* the next player to type: one who typed a name for a high score has it already */
static void ini_next(void)
{
    while (++ini.player <= ini_game.players) {
        int p = ini.player;
        if (ini_hs_game[p] == ini_game.number && *ini_hs[p]) {
            memcpy(ini.name[p], ini_hs[p], INI_NAME);
            lg("score feed: player %d is \"%s\", from the game's own high scores", p, ini.name[p]);
            ini_send(p);
            continue;
        }
        ini.up = INI_TYPE; ini.at = ini.sel = 0; memset(ini.typed, 0, sizeof ini.typed); ini.last = now_ms();
        return;
    }
    ini_send(0);
    ini.up = INI_SENT; ini.last = now_ms();
}

static char ini_letter(int s) { return s < 26 ? (char)('A' + s) : s < 36 ? (char)('0' + s - 26) : ' '; }

static void ini_done_typing(void)
{
    char *t = ini.typed; int n = 3, p = ini.player;
    while (n && (!t[n - 1] || t[n - 1] == ' ')) t[--n] = 0;
    for (int i = 0; i < n; i++) if (!t[i]) t[i] = ' ';
    snprintf(ini.name[p], sizeof ini.name[p], "%s", t);
    lg("score feed: player %d is \"%s\"", p, ini.name[p]);
    ini_send(p);
    ini_next();
}

/* the asking ends under the players: nobody had said Yes, nothing is sent; else what is left goes as it is */
static void ini_abandon(const char *why)
{
    if (ini.up == INI_TYPE) {
        lg("score feed: game %u: %s while the players typed - sent with the initials there are", ini_game.number, why);
        for (; ini.player <= ini_game.players; ini.player++) ini_send(ini.player);
        ini_send(0);
    } else if (ini.up != INI_SENT) lg("score feed: game %u: %s before anyone answered - not sent", ini_t.on ? ini_t.number : ini_game.number, why);
    ini_shut();
}

/* a flipper's press, or its repeat while it is held: -1 left, 1 right, 0 none.  One held since before is no press. */
static int ini_flip(long t)
{
    int now[2] = { btn_l() & 0xff, btn_r() & 0xff }, got = 0;
    for (int k = 0; k < 2; k++) {
        if (!now[k]) ini.down[k] = 0;
        else if (!ini.was[k]) { ini.down[k] = t; ini.next[k] = t + INI_REPEAT_MS; if (!got) got = k ? 1 : -1; }
        else if (ini.down[k] && t >= ini.next[k]) { ini.next[k] = t + (t - ini.down[k] > 1500 ? 60 : 120); if (!got) got = k ? 1 : -1; }
        ini.was[k] = now[k];
    }
    return got;
}

static void ini_step(long t)
{
    const char *gone = ini_gone;
    unsigned number = ini_t.on ? ini_t.number : ini_game.number;
    if (gone) { ini_abandon(gone); return; }
    int st = state_get(), own = ini_active && (ini_active() & 0xff), flip = ini_flip(t);
    if (ini.up == INI_SHUT) {           /* the game's attract hook ran: its state half a second on is attract (co_frame) */
        __atomic_store_n(&ini_picks, 0, __ATOMIC_SEQ_CST);
        if (!ini_t.on && t - ini_game.at < 500) return;
        if (!ini_t.on && (own || gt_open)) {
            if (t - ini_game.at < INI_WAIT_MS) return;
            lg("score feed: game %u: there was no moment to ask - sent as it is", ini_game.number);
            feed_push(ini_game.body, 1, ini_game.number);
            ini_shut();
            return;
        }
        memset(&ini, 0, sizeof ini);
        ini.was[0] = ini.was[1] = 1;    /* a button already down is no press */
        ini.up = INI_ASK; ini.yes = 1; ini.state = st; ini.last = t;
        ini_opened = t;
        lg("score feed: asking whether to send game %u", number);
        return;
    }
    if (ini.up == INI_SENT) { if (t - ini.last > 1500) ini_shut(); return; }
    if (!ini_t.on && st != ini.state) { ini_abandon("the game left attract"); return; }
    int pick = 0;
    if (__atomic_load_n(&ini_picks, __ATOMIC_SEQ_CST) > 0) { __atomic_sub_fetch(&ini_picks, 1, __ATOMIC_SEQ_CST); pick = 1; }
    if (flip || pick) ini.last = t;
    if (ini.up == INI_ASK) {
        if (flip) ini.yes = flip < 0;
        if (t - ini.last >= INI_ASK_MS) { lg("score feed: game %u: nobody answered - not sent", number); ini_shut(); return; }
        if (!pick) return;
        if (!ini.yes) { lg("score feed: game %u: the players said No - not sent", number); ini_shut(); return; }
        lg("score feed: game %u: the players said Yes", number);
        if (ini_t.on) { ini_t.yes = 1; ini_shut(); return; }       /* the game's own name page is next */
        ini_next();
        return;
    }
    if (flip) {
        int n = ini.at ? INI_BACK + 1 : INI_BACK;       /* nothing to take back at the first letter */
        ini.sel = (ini.sel + flip + n) % n;
    }
    if (pick) {
        if (ini.sel == INI_BACK) {
            char c = ini.typed[--ini.at];
            ini.typed[ini.at] = 0;
            ini.sel = c >= 'A' ? c - 'A' : c >= '0' ? c - '0' + 26 : INI_SPACE;
        } else ini.typed[ini.at++] = ini_letter(ini.sel);
        if (ini.at == 3) { ini_done_typing(); return; }
    }
    if (t - ini.last >= INI_TYPE_MS) ini_done_typing();
}

/* every frame (render thread, mu held), before what else shows in attract: 1 while it is on the screen */
static int ini_frame(void)
{
    if (!ini_ready || !__atomic_load_n(&ini_open, __ATOMIC_SEQ_CST)) return 0;
    pthread_mutex_lock(&ini_mu);
    if (ini_game.on || ini_t.on) ini_step(now_ms());
    pthread_mutex_unlock(&ini_mu);
    return ini.up != INI_SHUT;
}

static void ini_score_text(char *o, size_t cap, long long v)      /* 1,234,567 */
{
    char d[24]; int n = snprintf(d, sizeof d, "%lld", v > 0 ? v : 0); size_t k = 0;
    for (int i = 0; i < n && k + 2 < cap; i++) { o[k++] = d[i]; if ((n - i - 1) % 3 == 0 && i < n - 1) o[k++] = ','; }
    o[k] = 0;
}

/* the lettering of the game's own name page where the title has it, else the attract menu's */
static void *ini_font(const char *const *names, void *other)
{
    void *f = NULL;
    for (; *names && !f; names++) f = sym(*names);
    if (!f) f = other;
    return f && jfont ? jfont(f) : NULL;
}

static void ini_draw(void)
{
    static const char *const big[] = { "FontEnterInitialsTitle", "font_hstd_award_letters_big", NULL };
    static const char *const text[] = { "FontEnterInitialsText", "font_high_scores_scores", NULL };
    if (ini.up == INI_SHUT) return;
    int stock = __atomic_load_n(&ini_t.on, __ATOMIC_SEQ_CST) && ini.up == INI_ASK && ini_bg_draw();
    if (!gx_begin()) return;
    float W = gx.W, H = gx.H, x0 = W * 0.15f, x1 = W * 0.85f, y0 = H * 0.24f, w = x1 - x0, in = w * 0.05f;
    void *ft = ini_font(big, gtl.font_title), *fi = ini_font(text, gtl.font_item), *fh = ini_font(text, gtl.font_hint);
    unsigned on_bar = gtl.pick_bar & 0xff ? gtl.pick_bar : 0xffffff38;
    char s[80];
    if (!stock) gx.fill_rect(0, 0, W, H, col(0x000000ec));   /* the whole screen, as the game's own pages take it */
    if (ini.up == INI_ASK) {            /* laid out as the game's name page: heading, the pick, how to */
        const unsigned lit = 0xffd800ff, dim = 0xb8b0a0ff;
        long left = INI_ASK_MS - (now_ms() - ini.last);
        gx_text_box(ft, lit, W * 0.1f, H * 0.19f, W * 0.8f, H * 0.12f, "SEND SCORES?");
        for (int k = 0; k < 2; k++) {
            int on = k == !ini.yes;
            float bw = W * 0.22f, bh = H * 0.17f, bx = W * (k ? 0.54f : 0.24f), by = H * 0.56f, e = H * 0.006f;
            if (on) {                   /* the yellow frame round the letter being picked */
                gx.fill_rect(bx, by, bx + bw, by + bh, col(0x00000070));
                gx.fill_rect(bx, by, bx + bw, by + e, col(lit)); gx.fill_rect(bx, by + bh - e, bx + bw, by + bh, col(lit));
                gx.fill_rect(bx, by, bx + e, by + bh, col(lit)); gx.fill_rect(bx + bw - e, by, bx + bw, by + bh, col(lit));
            }
            gx_text_box(fi, on ? 0xffffffff : dim, bx, by + bh * 0.2f, bw, bh * 0.6f, k ? "NO" : "YES");
        }
        gx_text_box(fh, 0xffffffff, W * 0.1f, H * 0.80f, W * 0.8f, H * 0.058f, "USE FLIPPER BUTTONS TO SELECT.");
        gx_text_box(fh, 0xffffffff, W * 0.1f, H * 0.875f, W * 0.8f, H * 0.058f, "USE START BUTTON TO CONFIRM.");
        if (left <= INI_COUNT_MS && left > 0) {
            snprintf(s, sizeof s, "%ld", left / 1000 + 1);
            gx_text_box(fi, lit, W * 0.45f, H * 0.36f, W * 0.1f, H * 0.08f, s);
        }
        gx_end();
        return;
    }
#define INI_LINE(f, rgba, at, high, text) gx_text_box(f, rgba, x0 + in, y0 + H * (at), w - 2 * in, H * (high), text)
    long left = INI_TYPE_MS - (now_ms() - ini.last);
    if (ini.up == INI_SENT) {
        INI_LINE(ft, gtl.title, 0.20f, 0.09f, "SCORES SENT");
    } else {
        if (ini_game.players > 1) snprintf(s, sizeof s, "PLAYER %d - ENTER YOUR INITIALS", ini.player);
        else snprintf(s, sizeof s, "ENTER YOUR INITIALS");
        INI_LINE(ft, gtl.title, 0.035f, 0.055f, s);
        ini_score_text(s, sizeof s, ini_game.scores[ini.player]);
        INI_LINE(fi, gtl.pick, 0.105f, 0.045f, s);
        float cw = w * 0.13f, gap = w * 0.03f, cx = x0 + (w - 3 * cw - 2 * gap) / 2, cy = y0 + H * 0.175f, ch = H * 0.13f;
        for (int i = 0; i < 3; i++, cx += cw + gap) {
            char c[2] = { ini.typed[i], 0 };
            if (i == ini.at) { gx.fill_rect(cx, cy, cx + cw, cy + ch, col(on_bar)); if (ini.sel < INI_SPACE) c[0] = ini_letter(ini.sel); }
            gx.fill_rect(cx, cy + ch, cx + cw, cy + ch + H * 0.006f, col(i == ini.at ? gtl.pick : gtl.item));
            if (*c) gx_text_box(fi, i == ini.at ? gtl.pick : gtl.item, cx, cy + ch * 0.12f, cw, ch * 0.76f, c);
        }
        /* the letters either side of the one the flippers are on */
        int n = ini.at ? INI_BACK + 1 : INI_BACK;
        float lw = w * 0.9f / 9, lx = x0 + w * 0.05f, ly = y0 + H * 0.345f, lh = H * 0.055f;
        for (int d = -4; d <= 4; d++, lx += lw) {
            int k = (ini.sel + d + n) % n;
            char c[2] = { ini_letter(k), 0 };
            if (!d) gx.fill_rect(lx, ly - H * 0.008f, lx + lw, ly + lh + H * 0.008f, col(on_bar));
            gx_text_box(fi, d ? gtl.item : gtl.pick, lx + lw * 0.08f, ly, lw * 0.84f, lh, k == INI_SPACE ? "SPACE" : k == INI_BACK ? "BACK" : c);
        }
    }
    if (ini.up != INI_SENT) {
        size_t n = (size_t)snprintf(s, sizeof s, "FLIPPERS TO CHOOSE - START TO CONFIRM");
        if (left <= INI_COUNT_MS && left > 0) snprintf(s + n, sizeof s - n, "   %ld", left / 1000 + 1);
        INI_LINE(fh, gtl.hint_rgba, 0.455f, 0.035f, s);
    }
#undef INI_LINE
    gx_end();
}
