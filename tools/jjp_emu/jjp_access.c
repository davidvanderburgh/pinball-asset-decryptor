/* ---- accessibility (PAD-2138) ------------------------------------------------
 * Colour-blind insert colours and spoken scores, from title.cfg's colour_blind and spoken_scores (MODES.md
 * "Accessibility"); the presets, the remap and the words are pinball_decryptor/core/accessibility.py's and the Stern
 * runtime's (pad_mode_runtime.c acc_remap; tests/test_pad2138_accessibility.py pins this copy to it).
 *
 * The colours: LampBuffer::render_all blends every active layer, in priority order, into one array of 24-byte entries
 * (one a lamp, colour in bytes 0..2), then dims each lamp and writes it to the boards.  It calls each layer's render
 * callback just before blending that layer.  Our second layer sits at the top priority and blends nothing (every
 * entry stays transparent): its callback remaps the array in place, so the game's own colours, our modes' and its
 * award shows' are all recoloured, before the brightness, on the game's own thread.
 *
 * Lamp colours (PAD-2635, title.cfg's lamp_colours) are the same pass with the project's own map while no preset is on.
 * It leaves a lamp showing our modes' colour (the entry our own layer holds) and one with a single colour. */

#define AC_WORDS 34
#define AC_SAY_MAX 128
#define AC_GAP_MS 40
static const char *const ac_word[AC_WORDS] = {
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty", "thirty", "forty",
    "fifty", "sixty", "seventy", "eighty", "ninety", "hundred", "thousand", "million", "billion", "player", "points" };
static const char *const ac_cvd_name[3] = { "Off", "Red-Green", "Blue-Yellow" };

static int ac_cvd, ac_spoken;                  /* title.cfg: the preset (0 off), spoken_scores = on */
/* ---- lamp colours (PAD-2635): the project's own map, title.cfg's lamp_colours = red ff8800, blue 00ff40 ----
 * The maths is core/lamp_colours.py's remap_to and pad_mode_runtime.c's own_remap, bit for bit
 * (tests/test_pad2635_lamp_colours_parity.py). */
static const char *const lc_name[9] = { "red", "orange", "yellow", "green", "cyan", "blue", "purple", "magenta", "white" };
static const unsigned lc_game[9] = { 0xff0000u, 0xff6000u, 0xffd000u, 0x00ff00u, 0x00ffffu, 0x0000ffu, 0x8000ffu,
                                     0xff00ffu, 0xffffffu };
static const int lc_hue[9] = { 0, 225, 489, 1200, 1800, 2400, 2701, 3000, 3600 };
static unsigned lc_to[9] = { 0xff0000u, 0xff6000u, 0xffd000u, 0x00ff00u, 0x00ffffu, 0x0000ffu, 0x8000ffu,
                             0xff00ffu, 0xffffffu };
static int lc_on;                              /* the map is ticked and changes a colour */

/* mkjjpmodes.py parse_lamp_colours: 1 read, 0 not a map (none then); "off, red ff8800" is a map that is off */
static int lc_parse(const char *v)
{
    int k, n, i, on = 1, first = 1, some = 0;
    lc_on = 0;
    for (k = 0; k < 9; k++) lc_to[k] = lc_game[k];
    for (;;) {
        char w[12];
        unsigned c = 0;
        while (*v == ' ' || *v == '\t' || *v == '\r' || *v == '\n') v++;
        for (n = 0; (*v | 32) >= 'a' && (*v | 32) <= 'z'; v++) if (n < 11) w[n++] = (char)(*v | 32);
        w[n] = 0;
        while (*v == ' ' || *v == '\t' || *v == '\r' || *v == '\n') v++;
        if (first && (!*v || *v == ',') && (!n || (w[0] == 'o' && w[1] == 'n' && n == 2) || (w[0] == 'y' && w[1] == 'e' && w[2] == 's' && n == 3)
            || (w[0] == 'o' && w[1] == 'f' && w[2] == 'f' && n == 3) || (w[0] == 'n' && w[1] == 'o' && n == 2)))
            on = n && w[1] != 'f' && w[0] != 'n';
        else {
            for (k = 0; k < 9; k++) {
                for (i = 0; w[i] && w[i] == lc_name[k][i]; i++) ;
                if (n && !w[i] && !lc_name[k][i]) break;
            }
            for (i = 0; i < 6; i++, v++) {
                int d = *v >= '0' && *v <= '9' ? *v - '0' : (*v | 32) >= 'a' && (*v | 32) <= 'f' ? (*v | 32) - 'a' + 10 : -1;
                if (d < 0) break;
                c = c << 4 | (unsigned)d;
            }
            while (*v == ' ' || *v == '\t' || *v == '\r' || *v == '\n') v++;
            if (k > 8 || i < 6 || (*v && *v != ',')) {
                for (k = 0; k < 9; k++) lc_to[k] = lc_game[k];
                return 0;
            }
            lc_to[k] = c;
        }
        first = 0;
        if (!*v) break;
        v++;
    }
    for (k = 0; k < 9; k++) some |= lc_to[k] != lc_game[k];
    lc_on = on && some;
    return 1;
}

static int lc_delta(int k, int sh) { return (int)(lc_to[k] >> sh & 255u) - (int)(lc_game[k] >> sh & 255u); }

static unsigned lc_remap(unsigned rgb)
{
    int r = (int)(rgb >> 16 & 255u), g = (int)(rgb >> 8 & 255u), b = (int)(rgb & 255u), mx, mn, d, h = 0, i = 0, j, sh;
    unsigned out = 0;
    mx = r > g ? (r > b ? r : b) : (g > b ? g : b);
    mn = r < g ? (r < b ? r : b) : (g < b ? g : b);
    d = mx - mn;
    if (d) {
        if (mx == r) h = 600 * (g - b) / d;
        else if (mx == g) h = 600 * (b - r) / d + 1200;
        else h = 600 * (r - g) / d + 2400;
        h = (h % 3600 + 3600) % 3600;
    }
    while (i < 7 && h >= lc_hue[i + 1]) i++;
    j = (i + 1) % 8;
    for (sh = 16; sh >= 0; sh -= 8) {
        int a = lc_delta(i, sh), v = (int)(rgb >> sh & 255u);
        int dh = a + (lc_delta(j, sh) - a) * (h - lc_hue[i]) / (lc_hue[i + 1] - lc_hue[i]);
        v += (d * dh + mn * lc_delta(8, sh)) / 255;
        out |= (unsigned)(v < 0 ? 0 : v > 255 ? 255 : v) << sh;
    }
    return out;
}
/* ---- end of lamp colours ---- */
static int ac_wanted(void) { return ac_cvd || ac_spoken || lc_on; }

static void ac_cfg(const char *k, const char *v)
{
    char w[40]; int n = 0;
    if (!strcmp(k, "lamp_colours")) {
        if (!lc_parse(v)) lg("title.cfg: lamp_colours %s: want off, or colours like red ff8800, blue 00ff40 (ignored)", v);
        return;
    }
    for (; *v && n < (int)sizeof w - 1; v++) if (*v != ' ' && *v != '\t') w[n++] = *v == '-' ? '_' : (char)tolower((unsigned char)*v);
    w[n] = 0;
    int off = !*w || !strcmp(w, "off") || !strcmp(w, "no");
    if (!strcmp(k, "colour_blind")) {
        if (off) ac_cvd = 0;
        else if (!strcmp(w, "red_green")) ac_cvd = 1;
        else if (!strcmp(w, "blue_yellow")) ac_cvd = 2;
        else lg("title.cfg: colour_blind %s: want off, red_green or blue_yellow (ignored)", w);
    } else {
        if (off) ac_spoken = 0;
        else if (!strcmp(w, "on") || !strcmp(w, "yes")) ac_spoken = 1;
        else lg("title.cfg: spoken_scores %s: want on or off (ignored)", w);
    }
}

/* the operator's rows: mkjjpmodes.py access_rows, word for word */
static void ac_rows(void)
{
    char line[300];
    if (ac_cvd) {
        snprintf(line, sizeof line, "colorblind | Color Blind | Off, Red-Green, Blue-Yellow | %s | "
                 "Recolors inserts for color blindness. %s by default.", ac_cvd_name[ac_cvd], ac_cvd_name[ac_cvd]);
        cc_declare("", line);
    }
    if (ac_spoken) cc_declare("", "spoken | Spoken Scores | Off, On | Off | Says each player's score at ball end. Off by default.");
}

/* ---- the remap: pad_mode_runtime.c acc_remap, line for line ---- */
static const short ac_map[2][9][2] = {
    { {0, -50}, {250, 1050}, {500, 1550}, {1200, 1900}, {1800, 2100}, {2400, 2600}, {2750, 3350}, {3000, 3400}, {3600, 3550} },
    { {0, 0}, {250, 250}, {500, 400}, {1200, 1350}, {1800, 2000}, {2400, 2300}, {2750, 2900}, {3000, 3050}, {3600, 3600} } };

static unsigned ac_remap(unsigned rgb, int preset)
{
    int r = (int)(rgb >> 16 & 255u), g = (int)(rgb >> 8 & 255u), b = (int)(rgb & 255u), mx, mn, d, h, o, i, sec, f, rise, fall;
    if (preset < 1 || preset > 2) return rgb & 0xffffffu;
    mx = r > g ? (r > b ? r : b) : (g > b ? g : b);
    mn = r < g ? (r < b ? r : b) : (g < b ? g : b);
    d = mx - mn;
    if (!d) return rgb & 0xffffffu;
    if (mx == r) h = 600 * (g - b) / d;
    else if (mx == g) h = 600 * (b - r) / d + 1200;
    else h = 600 * (r - g) / d + 2400;
    h = (h % 3600 + 3600) % 3600;
    o = h;
    for (i = 0; i < 8; i++) {
        const short *a = ac_map[preset - 1][i], *z = ac_map[preset - 1][i + 1];
        if (a[0] <= h && h < z[0]) {
            int dd = ((z[1] - a[1]) % 3600 + 3600) % 3600;
            if (dd > 1800) dd -= 3600;
            o = a[1] + dd * (h - a[0]) / (z[0] - a[0]);
            break;
        }
    }
    o = (o % 3600 + 3600) % 3600;
    sec = o / 600;
    f = o % 600;
    rise = mn + d * f / 600;
    fall = mx - d * f / 600;
    switch (sec) {
    case 0: r = mx; g = rise; b = mn; break;
    case 1: r = fall; g = mx; b = mn; break;
    case 2: r = mn; g = mx; b = rise; break;
    case 3: r = mn; g = fall; b = mx; break;
    case 4: r = rise; g = mn; b = mx; break;
    default: r = mx; g = mn; b = fall; break;
    }
    return (unsigned)r << 16 | (unsigned)g << 8 | (unsigned)b;
}

/* ---- the colour layer ---- */
static void *ac_lb;
static int ac_lb_tried;
static unsigned char **ac_acc;                 /* render_all's blended array (the global holding its pointer) */
static unsigned *ac_nlamps;                    /* the lamp count render_all walks */
static void **ac_ltab;                         /* the lamps, by the index the array uses */
static int ac_op = -1;                         /* the byte of a layer's entry saying it holds the lamp (255), -1 not known */
static int ac_ord[3] = { 0, 1, 2 };            /* the array byte holding red, green, blue (proven at build) */
static volatile int ac_ready, ac_now;          /* the layer checked; the preset the operator's row reads now */
static volatile unsigned ac_count;             /* colours recoloured in the last pass */
static volatile int ac_ns;                     /* examples: the game's colour and ours, the first few */
static unsigned ac_sin[8], ac_sout[8], ac_slamp[8];
static volatile unsigned ac_kept, ac_keptlamp; /* a lamp left in our mode's colour, for the log: the first */
static int ac_said_s;                          /* how many of them are in the log */

/* our modes' layer holds lamp i and what it shows is that colour (nothing of the game's drawn over it) */
static int ac_ours(unsigned i, const unsigned char *e)
{
    const unsigned char *o = our_lb ? *(unsigned char **)((char *)our_lb + 0x10) : NULL;
    if (!o || !*((volatile unsigned char *)our_lb + lb_active_off)) return 0;
    o += (size_t)i * 24;
    return (ac_op < 0 || o[ac_op]) && o[0] == e[0] && o[1] == e[1] && o[2] == e[2];
}

/* a lamp render_all sends one brightness for (its kind 1, 2, 4 or 8, PAD-1929): it has no colour to change */
static int ac_one_colour(unsigned i)
{
    const unsigned char *o = ac_ltab ? ac_ltab[i] : NULL;
    unsigned kind = o ? *(const unsigned *)(o + 0x38) & 31u : 0;
    return kind == 1 || kind == 2 || kind == 4 || kind == 8;
}

/* the pass: the callback render_all makes as it reaches our layer, the last */
static void ac_lb_render(void *lb)
{
    (void)lb;
    int p = ac_now;
    if (!ac_ready || (!p && !lc_on) || !*ac_acc) return;
    unsigned n = *ac_nlamps, k = 0;
    unsigned char *a = *ac_acc;
    if (n > 4096) return;
    for (unsigned i = 0; i < n; i++) {
        unsigned char *e = a + (size_t)i * 24;
        unsigned c = (unsigned)e[ac_ord[0]] << 16 | (unsigned)e[ac_ord[1]] << 8 | e[ac_ord[2]];
        if (!c) continue;
        if (!p && ac_one_colour(i)) continue;
        if (!p && ac_ours(i, e)) { if (!ac_kept) { ac_keptlamp = i; ac_kept = c; } continue; }
        unsigned w = p ? ac_remap(c, p) : lc_remap(c);
        if (w == c) continue;
        e[ac_ord[0]] = (unsigned char)(w >> 16); e[ac_ord[1]] = (unsigned char)(w >> 8); e[ac_ord[2]] = (unsigned char)w;
        k++;
        int s = ac_ns;
        if (s < 8) { ac_sin[s] = c; ac_sout[s] = w; ac_slamp[s] = i; ac_ns = s + 1; }
    }
    ac_count = k;
}

/* the address of a rip-relative load at c[i] (REX 8b modrm with mod 00, rm 101), 0: none */
static uintptr_t ac_rip(const unsigned char *c, int i, int wide)
{
    int rex = c[i] >= 0x40 && c[i] <= 0x4f, w = rex && (c[i] & 8);
    if (w != wide) return 0;
    int at = i + rex;
    if (c[at] != 0x8b || (c[at + 1] & 0xc7) != 0x05) return 0;
    int32_t d; memcpy(&d, c + at + 2, 4);
    return (uintptr_t)(c + at + 6) + (intptr_t)d;
}

/* render_all's array, lamp count and lamp table, read off its code: the array is the pointer it loads most often,
 * the count the first 32-bit load, the table the first [index*8 + disp32] load (GnR: 0xdb3c90, 0xa58fc0, 0xb89c80) */
static int ac_find(void)
{
    const unsigned char *c = sym("_ZN10LampBuffer10render_allEv");
    if (!c) return 0;
    uintptr_t cand[16]; int cnt[16], nc = 0;
    for (int i = 0; i < 0x300; i++) {
        uintptr_t x;
        if (!ac_nlamps && !(c[i] >= 0x48 && c[i] <= 0x4f) && (x = ac_rip(c, i, 0))) ac_nlamps = (unsigned *)x;
        if ((x = ac_rip(c, i, 1))) {
            int j = 0;
            while (j < nc && cand[j] != x) j++;
            if (j == nc && nc < 16) { cand[nc] = x; cnt[nc++] = 0; }
            if (j < nc) cnt[j]++;
        }
        if (!ac_ltab && (c[i] & 0xf0) == 0x40 && c[i + 1] == 0x8b && (c[i + 2] & 0xc7) == 0x04 && (c[i + 3] & 0xc7) == 0xc5) {
            int32_t d; memcpy(&d, c + i + 4, 4);
            ac_ltab = (void **)(uintptr_t)(intptr_t)d;
        }
    }
    int best = -1;
    for (int j = 0; j < nc; j++) if (cnt[j] >= 2 && (best < 0 || cnt[j] > cnt[best])) best = j;
    if (best >= 0) ac_acc = (unsigned char **)cand[best];
    return ac_acc && ac_nlamps && *ac_nlamps > 0 && *ac_nlamps <= 4096 && *ac_acc;
}

/* which array byte is red, green and blue: Lamp::set on a plain lamp of our (not yet blended) layer, read back */
static void ac_order(void)
{
    unsigned char **ents = (unsigned char **)((char *)ac_lb + 0x10);
    void *v = sym("_ZTV4Lamp");
    if (!ac_ltab || !v || !lamp_set || !lamp_tr || !*ents) { lg("colour-blind inserts: byte order assumed R, G, B"); return; }
    for (unsigned i = 0; i < *ac_nlamps; i++) {
        void *o = ac_ltab[i];
        if (!o || *(uintptr_t *)o != (uintptr_t)v + 16) continue;
        lamp_set(o, ac_lb, 0x11, 0x22, 0x33, 255);
        unsigned char *e = *ents + (size_t)i * 24;
        int got[3] = { -1, -1, -1 };
        for (int b = 0; b < 3; b++) for (int k = 0; k < 3; k++) if (e[b] == 0x11 * (k + 1)) got[k] = b;
        unsigned char on[24]; memcpy(on, e, sizeof on);
        lamp_tr(o, ac_lb);
        for (int b = 3; b < 24 && ac_op < 0; b++) if (on[b] == 255 && e[b] != 255) ac_op = b;
        if (got[0] < 0 || got[1] < 0 || got[2] < 0) {
            lg("colour-blind inserts: lamp %u read back %02x %02x %02x %02x (entries %p); R, G, B assumed", i, on[0], on[1], on[2], on[3], (void *)*ents);
            return;
        }
        for (int k = 0; k < 3; k++) ac_ord[k] = got[k];
        lg("colour-blind inserts: lamp %u set 11 22 33 reads back %02x %02x %02x (red in byte %d, held in byte %d)", i, on[0], on[1], on[2], got[0], ac_op);
        return;
    }
    lg("colour-blind inserts: no plain lamp to read back; R, G, B assumed");
}

static void ac_build(void)                     /* render thread, under mu */
{
    ac_lb_tried = 1;
    lb_ctor_t ctor = (lb_ctor_t)sym("_ZN10LampBufferC1EiPFvPS_EPKc9lb_flag_t");
    if (!lamp_set) lamp_set = (lamp_set_t)sym("_ZN4Lamp3setER10LampBufferhhhh");
    if (!lamp_tr) lamp_tr = (lamp_tr_t)sym("_ZN4Lamp11transparentER10LampBuffer");
    if (!ctor) { lg("colour-blind inserts: FAIL - no LampBuffer on this title; the colours stay the game's"); return; }
    if (!ac_find()) { lg("colour-blind inserts: FAIL - render_all's lamp array not found; the colours stay the game's"); return; }
    if (lb_active_off < 0) find_lb_active();
    ac_lb = calloc(1, 0x200);
    ctor(ac_lb, 0x7fffffff, ac_lb_render, "pad_accessibility", 0);
    *((volatile unsigned char *)ac_lb + lb_active_off) = 1;      /* every entry transparent: only its callback counts */
    ac_order();                                                  /* (one lamp set for an instant, before attract) */
    ac_ready = 1;
    lg("colour-blind inserts: layer %p at the top priority over %u lamps (array %p, starting %s)", ac_lb, *ac_nlamps,
       (void *)ac_acc, ac_cvd_name[ac_cvd]);
}

/* ---- spoken scores ---- */
static pm_t ac_pm = { .file = "speak" };
static void *ac_se[AC_WORDS];
static int ac_loaded;                          /* 1 all words made, -1 not */
static struct { unsigned char q[AC_SAY_MAX]; int n, i; void *cur; long started, next_at; } ac_say;
static volatile int ac_end_p;                  /* a ball ended (the hook, game thread): its player */
static int ac_last_p, ac_hold_said;
static long long ac_last_score;
static long ac_last_at, ac_hold_t0;

static void ac_media(void)                     /* media_loader, once the game's sounds are listed */
{
    if (!ac_spoken || ac_loaded) return;
    ac_loaded = -1;
    if (!media_sound_ok) { lg("spoken scores: the game's sound layout not learned - nothing said"); return; }
    for (int i = 0; i < AC_WORDS; i++) {
        char f[64];
        snprintf(f, sizeof f, "speak/speak_%02d_%s.wav", i, ac_word[i]);
        if (!(ac_se[i] = make_own_sound(&ac_pm, f, 5, ""))) { lg("spoken scores: %s not made - nothing said", f); return; }
    }
    ac_loaded = 1;
    lg("spoken scores: the %d words made from speak/", AC_WORDS);
}

static void ac_q(int w) { if (ac_say.n < AC_SAY_MAX) ac_say.q[ac_say.n++] = (unsigned char)w; }
static void ac_below_thousand(unsigned n)
{
    if (n >= 100) { ac_q((int)(n / 100)); ac_q(28); n %= 100; }
    if (n >= 20) { ac_q(20 + (int)(n / 10) - 2); n %= 10; }
    if (n) ac_q((int)n);
}
static void ac_number(unsigned long long n)    /* accessibility.number_words */
{
    static const unsigned long long scale[3] = { 1000000000ull, 1000000ull, 1000ull };
    static const int word[3] = { 31, 30, 29 };
    if (!n) { ac_q(0); return; }
    for (int i = 0; i < 3; i++)
        if (n >= scale[i]) {
            unsigned long long top = n / scale[i];
            if (top >= 1000) ac_number(top);
            else ac_below_thousand((unsigned)top);
            ac_q(word[i]);
            n %= scale[i];
        }
    ac_below_thousand((unsigned)n);
}

/* "player p <score>" for p0..p1 (one with no points left out when several are asked) */
static void ac_say_scores(int p0, int p1, const char *why)
{
    if (ac_say.i < ac_say.n || ac_loaded != 1 || !score_get) return;
    ac_say.n = ac_say.i = 0;
    for (int p = p0; p <= p1; p++) {
        long long s = score_get(p);
        if (s < 0 || (p0 != p1 && !s)) continue;
        ac_q(32); ac_q(p); ac_number((unsigned long long)s);
    }
    if (!ac_say.n && p0 != p1) { ac_q(32); ac_q(1); ac_q(0); }
    char text[700]; int m = 0;
    for (int i = 0; i < ac_say.n && m < (int)sizeof text - 16; i++) m += snprintf(text + m, sizeof text - m, "%s%s", i ? " " : "", ac_word[ac_say.q[i]]);
    lg("spoken scores: %s - says \"%s\"", why, text);
    ac_say.cur = NULL; ac_say.next_at = 0;
}

static void ac_speak_tick(long t)
{
    if (ac_say.cur) {
        if (t - ac_say.started < 80 || (se_is_playing && se_is_playing(ac_say.cur))) return;
        if (!se_is_playing && t - ac_say.started < 450) return;
        ac_say.cur = NULL; ac_say.next_at = t + AC_GAP_MS;
    }
    if (ac_say.i >= ac_say.n || t < ac_say.next_at) return;
    ac_say.cur = ac_se[ac_say.q[ac_say.i++]];
    ac_say.started = t;
    play(ac_say.cur);
    if (ac_say.i >= ac_say.n) lg("spoken scores: %d words played", ac_say.n);
}

static int hk_ac_ball_end(void *a)             /* game thread: the player whose ball it was */
{
    (void)a;
    int p = player_now();
    if (p) ac_end_p = p;
    return 0;
}

static void ac_frame(void)                     /* render thread, under mu */
{
    if (!ac_wanted()) return;
    long t = now_ms();
    if (ac_cvd || lc_on) {
        int f = 0; long long v = ac_cvd ? cc_value("", "colorblind", &f) : 0;
        int p = f ? (int)v : ac_cvd;
        if (p < 0 || p > 2) p = 0;
        const char *what = !p && lc_on ? "lamp colours" : "colour-blind inserts";
        if (p != ac_now) { lg("colour-blind inserts: %s", ac_cvd_name[p]); ac_ns = ac_said_s = 0; }
        ac_now = p;
        if (!ac_lb_tried) ac_build();
        static long said_at; static int said_p = -1; static unsigned said_n;
        for (; ac_said_s < ac_ns && ac_said_s < 8; ac_said_s++)
            lg("%s: lamp %u shown %06x for the game's %06x", what, ac_slamp[ac_said_s], ac_sout[ac_said_s], ac_sin[ac_said_s]);
        static unsigned kept_said;
        if (ac_kept && ac_kept != kept_said) {
            kept_said = ac_kept;
            lg("lamp colours: lamp %u keeps the mode's own %06x", ac_keptlamp, kept_said);
        }
        unsigned n = ac_count;
        if (ac_ready && n != said_n && (p != said_p || t - said_at >= 10000)) {
            said_p = p; said_at = t; said_n = n;
            lg("%s: %s, %u lamp colours shown remapped", what, p ? ac_cvd_name[p] : lc_on ? "the project's own" : ac_cvd_name[0], n);
        }
    }
    if (!ac_spoken) return;
    int f; long long v = cc_value("", "spoken", &f);
    int on = f && v == 1;
    int p = ac_end_p;
    if (p) {
        ac_end_p = 0;
        long long s = score_get ? score_get(p) : -1;
        if (!on) ;
        else if (ac_last_at && p == ac_last_p && s == ac_last_score && t - ac_last_at < 30000)
            lg("spoken scores: player %d's ball ended again at the same score - said once", p);
        else { ac_last_p = p; ac_last_score = s; ac_last_at = t; ac_say_scores(p, p, "the ball ended"); }
    }
    int held = on && at_attract() && !gt_open && btn_l && btn_l() && !(btn_r && btn_r());
    if (!held) ac_hold_t0 = 0, ac_hold_said = 0;
    else if (!ac_hold_t0) ac_hold_t0 = t;
    else if (!ac_hold_said && t - ac_hold_t0 >= 2000) {
        ac_hold_said = 1;
        ac_say_scores(1, MAX_PLAYERS < 4 ? MAX_PLAYERS : 4, "the left flipper button held in attract");
    }
    ac_speak_tick(t);
}

static void ac_install(void)                   /* the install tail, after at_install */
{
    if (!ac_wanted()) return;
    if (!score_get) score_get = (long long (*)(int))sym("_Z22score_get_player_scorei");
    if (!player_up) player_up = (int (*)(void))sym("_Z23game_flow_get_player_upv");
    if (!state_get) state_get = (int_fn_t)sym("_Z14jjpe_state_getv");
    if (!ball_flag) ball_flag = (int (*)(void))sym("_Z26game_flow_get_ball_in_playv");
    if (!ini_active) ini_active = (int (*)(void))sym("_Z26jjpe_enter_initials_activev");
    if (!btn_l) btn_l = (int (*)(void))sym("_Z28jjpe_is_left_flipper_pressedv");
    if (!btn_r) btn_r = (int (*)(void))sym("_Z29jjpe_is_right_flipper_pressedv");
    if (ac_spoken) {
        if (!at_hook && !ngt) {
            at_hook = 1;
            if (!hook_add("HookAttractModeStart_", (void *)hk_attract, "pad attract"))
                lg("spoken scores: no HookAttractModeStart_ list; attract is the state the game was in at install");
            hook_add("HookDiagStart_", (void *)hk_diag, "pad diag");
        }
        if (attract_st == -1 && state_get) attract_st = state_get();
        if (!hook_add("HookBallEndFinish_", (void *)hk_ac_ball_end, "pad spoken scores")
            && !hook_add("HookBallEndPrologue_", (void *)hk_ac_ball_end, "pad spoken scores")
            && !hook_add("HookBallEndBegin_", (void *)hk_ac_ball_end, "pad spoken scores"))
            lg("spoken scores: no ball end hook on this title - said only with the left flipper button in attract");
        lg("spoken scores: offered (the Spoken Scores row, Off by default)%s", score_get ? "" : "; FAIL - no score getter");
    }
    if (ac_cvd) lg("colour-blind inserts: offered, %s by default", ac_cvd_name[ac_cvd]);
    if (lc_on) lg("lamp colours: the project's own, for the game's red %06x, orange %06x, yellow %06x, green %06x, cyan %06x, blue %06x, purple %06x, "
                  "magenta %06x, white %06x", lc_to[0], lc_to[1], lc_to[2], lc_to[3], lc_to[4], lc_to[5], lc_to[6], lc_to[7], lc_to[8]);
}
