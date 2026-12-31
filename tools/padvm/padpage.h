/* padpage.h - the settings page of our own on a pinball machine's 128 x 32 dot display (PAD-2450, PAD-2519).
 *
 * The page's rules and its picture, for every machine whose program carries our rules: Stern Spike 1 (s1/s1_page.h),
 * the Chicago Gaming remakes and Pedretti's TOTAN (plugins/cgc/padrules_page.h). With no game on, both flipper buttons
 * held 5 seconds open it; it shows one row at a time:
 *
 *   PLAYER 1 HANDICAP     1/6        the row and its number
 *             +1                     the value, big
 *   L:NEXT R:CHANGE L+R:SAVE         how to work it
 *
 * The left flipper goes to the next row, the right one changes the value, both together save and close, and so do 20
 * seconds with no press. The rows are the ones title.cfg asks for (struct pr_page, made by core/padrules.py page_of);
 * core/machine_page.py draws the same page in the app. A game plays with the values it started with, so a
 * change counts from the next one; the inactivity pause, the insert colors, quiet hours and the captions change as the
 * page closes.
 *
 * The machine's side is a few hooks, all to be there before the include:
 *   PG_PAGE, PG_DATA                     the struct pr_page and the struct pr_data
 *   PG_NOW()                             int64_t, ms on a clock that never goes back and is never 0
 *   PG_SLUG, PG_LOG(fmt, ...)            the name in the log, and a line for it
 *   PG_SNPRINTF                          snprintf
 *   int pgh_read(char *b, int cap)       the settings file: bytes read, -1 = there is none
 *   int pgh_write(const char *b, int n)  the settings file, whole or not at all: 1 = it is written
 *   PG_NAMED                             only where a player's name can bring a handicap (PAD-2690): prh_named(i) gives
 *                                        mode i's values by it, 0 = the player up has none
 *   PG_RECOLOURS                         only where the host recolors every lamp by PG.cvd itself, the modes' too
 * and vm_words.h (r_box, r_words, r_width) with padrules.h.
 */
#ifndef PADPAGE_H
#define PADPAGE_H

#define PG_HOLD 5000                /* ms both buttons are held to open it */
#define PG_IDLE 20000               /* ms with no press before it closes */
#define PG_HANDICAP 1               /* struct pr_page.rows */
#define PG_DIFFICULTY 2
#define PG_COOP 4
#define PG_IDLE_ROW 8
#define PG_CVD 16
#define PG_QUIET 32
#define PG_CAPTIONS 64              /* PR_PAGE_KEYS 11 only, a host that shows a callout's words (PAD-2489) */
#define PG_CAPPLACE 128
#define PG_PRAC 256                 /* PR_PAGE_KEYS 14 only: practice (PAD-2745), the top row, and its auto quit */
#define PG_PRAC_SAVE 512            /* and its ball save, on a game whose ball save can be started */
#define PG_KEYS PR_PAGE_KEYS        /* hcap1-4, difficulty, coop, idle_pause, colour_blind, quiet_hours; captions, capplace */
#if PR_PAGE_KEYS > 9
#define PG_MORE(...) , __VA_ARGS__
#else
#define PG_MORE(...)
#endif
#if PR_PAGE_KEYS > 11
#define PG_PRACTICE 11              /* PG.v's index of each; a host has pgh_modes() and pgh_mode_name() for the row */
#define PG_PRSAVE 12
#define PG_PRQUIT 13
static int pgh_modes(void);
static const char *pgh_mode_name(int v);
#define PG_LAST(...) , __VA_ARGS__
#else
#define PG_LAST(...)
#endif

static const char *const PG_KEY[PG_KEYS] = {"hcap1", "hcap2", "hcap3", "hcap4", "difficulty", "coop",
                                            "idle_pause", "colour_blind", "quiet_hours" PG_MORE("captions", "capplace")
                                            PG_LAST("practice", "prsave", "prquit")};
static const signed char PG_LOW[PG_KEYS] = {-3, -3, -3, -3, 0, 0, 0, 0, 0 PG_MORE(0, 0) PG_LAST(0, 0, 0)},
                         PG_HIGH[PG_KEYS] = {3, 3, 3, 3, 4, 2, 1, 2, 1 PG_MORE(1, 1) PG_LAST(0, 12, 24)};
static const char *const PG_DIFF[5] = {"VERY EASY", "EASY", "MEDIUM", "HARD", "EXTRA HARD"};
static const char *const PG_COOPS[3] = {"OFF", "CO-OP", "TEAMS"};
static const char *const PG_CVDS[3] = {"OFF", "RED-GREEN", "BLUE-YELLOW"};
static const char PG_HINT[] = "L:NEXT R:CHANGE L+R:SAVE";
#if PR_PAGE_KEYS > 11
static const char PG_HINT_PICK[] = "R:PICK A MODE", PG_HINT_PLAY[] = "R:NEXT MODE START:PLAY";
#endif

static struct {
    signed char v[PG_KEYS], kept[PG_KEYS];   /* the page's values; the ones in the file (or the starting ones) */
    unsigned char row, chord, opening, down[2];
    volatile unsigned char open;
    int64_t held_at, last;                     /* held_at 0: the two buttons are not both held */
    struct pr_lrow lv[PR_MAX_MODES][4];        /* the game's: worked out as it starts */
    int coop, idle;
    volatile int cvd, quiet;                   /* a host may read them on another thread */
#if PR_PAGE_KEYS > 9
    int captions, cap_top;
#endif
#if PR_PAGE_KEYS > 11
    volatile signed char again;                /* a practice game is over: the page opens again on this mode */
#endif
} PG;

static int pg_on(int k)
{
    static const unsigned short bit[PG_KEYS] = {PG_HANDICAP, PG_HANDICAP, PG_HANDICAP, PG_HANDICAP, PG_DIFFICULTY,
                                               PG_COOP, PG_IDLE_ROW, PG_CVD, PG_QUIET PG_MORE(PG_CAPTIONS, PG_CAPPLACE)
                                               PG_LAST(PG_PRAC, PG_PRAC_SAVE, PG_PRAC)};
    return PG_PAGE.rows & bit[k];
}
static int pg_rows(void) { int n = 0; for (int k = 0; k < PG_KEYS; k++) n += pg_on(k) != 0; return n; }
static int pg_key(int row)
{
#if PR_PAGE_KEYS > 11
    for (int k = PG_PRACTICE; k < PG_KEYS; k++) if (pg_on(k) && !row--) return k;      /* practice's come first */
#endif
    for (int k = 0; k < PG_KEYS; k++) if (pg_on(k) && !row--) return k;
    return 0;
}
static int pg_high(int k)
{
#if PR_PAGE_KEYS > 11
    if (k == PG_PRACTICE) return pgh_modes();
#endif
    return PG_HIGH[k];
}

/* mkjjpmodes.level_scale: seconds, or a count of shots, at a handicap level and a difficulty */
static unsigned pg_scale(unsigned n, int hcap, int diff, int count, unsigned cap)
{
    static const unsigned char D[5] = {125, 110, 100, 90, 75};
    unsigned h = PG_PAGE.share[hcap + 3], d = D[diff], r;
    if (!n) return 0;
    if (count) { h = 200 - h; d = 200 - d; }
    r = (unsigned)(((unsigned long long)n * h * d + 5000u) / 10000u);
    return r < 1 ? 1 : r > cap ? cap : r;
}

/* the rows that change as the page closes, with no new game */
static void pg_at_once(void)
{
    if (PG_PAGE.rows & PG_IDLE_ROW) PG.idle = PG.v[6];
    if (PG_PAGE.rows & PG_CVD) PG.cvd = PG.v[7];
    PG.quiet = PG_PAGE.rows & PG_QUIET ? PG.v[8] : 0;
#if PR_PAGE_KEYS > 9
    PG.captions = PG_PAGE.rows & PG_CAPTIONS && PG.v[9];
    PG.cap_top = PG.v[10];
#endif
}

/* the values the coming game plays with (pinheck.py level_rows) */
static void pg_take(void)
{
    int levels = PG_PAGE.rows & (PG_HANDICAP | PG_DIFFICULTY);
    PG.coop = PG_PAGE.rows & PG_COOP ? PG.v[5] : PG_DATA.coop;
    PG.idle = PG_DATA.idle_pause;
    PG.cvd = PG_DATA.colour_blind;
    pg_at_once();
    for (int i = 0; levels && i < PG_DATA.count && i < PR_MAX_MODES; i++) {
        const struct pr_mode *m = &PG_DATA.mode[i];
        for (int p = 0; p < 4; p++) {
            int takes = PG_PAGE.takes >> i & 1, h = takes && pg_on(p) ? PG.v[p] : 0, d = takes && pg_on(4) ? PG.v[4] : 2;
            struct pr_lrow *r = &PG.lv[i][p];
            r->seconds = (uint16_t)pg_scale(m->seconds, h, d, 0, 0xFFFF);
            r->complete = (uint16_t)pg_scale(m->complete, h, d, 1, 0xFFFF);
            r->start_count = m->start_count <= 1 ? m->start_count : (uint16_t)pg_scale(m->start_count, h, d, 1, 0xFFFF);
            r->ball_save = (uint8_t)pg_scale(m->ball_save, h, d, 0, 120);
        }
    }
}

/* padrules.h asks these four (PR_HOST_LEVELS) */
#ifdef PG_NAMED
static const struct pr_lrow *prh_named(int i);
static int prh_difficulty(void) { return PG_PAGE.rows & PG_DIFFICULTY ? PG.v[4] : 2; }
#endif
static const struct pr_lrow *prh_levels(int i)
{
#ifdef PG_NAMED
    const struct pr_lrow *r = prh_named(i);
    if (r) return r;
#endif
    if (PG_PAGE.rows & (PG_HANDICAP | PG_DIFFICULTY)) return &PG.lv[i][prh_player() & 3];
    return PG_DATA.mode[i].levels ? &PG_DATA.mode[i].lv[prh_player() & 3] : 0;
}
static int prh_coop(void) { return PG.coop; }
static int prh_idle(void) { return PG.idle; }
static int prh_quiet(void) { return PG.quiet; }
#ifdef PG_RECOLOURS
static int prh_cvd(void) { return 0; }
#else
static int prh_cvd(void) { return PG.cvd; }
#endif

static void pg_say(const char *what)
{
    PG_LOG("%s: settings page: %s (handicap %d %d %d %d, difficulty %d, co-op %d, idle pause %d, colors %d, quiet %d)",
        PG_SLUG, what, PG.v[0], PG.v[1], PG.v[2], PG.v[3], PG.v[4], PG.v[5], PG.v[6], PG.v[7], PG.v[8]);
#if PR_PAGE_KEYS > 9
    if (PG_PAGE.rows & PG_CAPTIONS) PG_LOG("%s: settings page: captions %d, place %d", PG_SLUG, PG.v[9], PG.v[10]);
#endif
}

/* the file: "key = number" lines. A line that is not one of ours, or a value out of range, is left at its start. */
static void pg_load(void)
{
    char b[512];
    int n = pgh_read(b, (int)sizeof b - 1);
    if (n <= 0) return;
    b[n] = 0;
    for (const char *s = b; *s; ) {
        for (int k = 0; k < PG_KEYS; k++) {
            int i = 0, neg, v = 0, digits = 0;
            while (PG_KEY[k][i] && s[i] == PG_KEY[k][i]) i++;
            if (PG_KEY[k][i]) continue;
            while (s[i] == ' ') i++;
            if (s[i++] != '=') continue;
            while (s[i] == ' ') i++;
            neg = s[i] == '-';
            i += neg;
            while (s[i] >= '0' && s[i] <= '9' && digits < 4) { v = v * 10 + (s[i++] - '0'); digits++; }
            if (neg) v = -v;
            if (digits && (s[i] == '\n' || s[i] == '\r' || !s[i]) && pg_on(k) && v >= PG_LOW[k] && v <= PG_HIGH[k])
                PG.v[k] = PG.kept[k] = (signed char)v;
        }
        while (*s && *s != '\n') s++;
        if (*s) s++;
    }
    pg_say("the saved values");
}

static void pg_save(void)
{
    char b[384];
    int n = 0, changed = 0;
    for (int k = 0; k < PG_KEYS; k++) changed |= PG.v[k] != PG.kept[k];
    if (!changed) return;
    for (int k = 0; k < PG_KEYS; k++)
        if (pg_on(k)) n += PG_SNPRINTF(b + n, sizeof b - (unsigned)n, "%s = %d\n", PG_KEY[k], PG.v[k]);
    if (!pgh_write(b, n)) { pg_say("could NOT save"); return; }
    for (int k = 0; k < PG_KEYS; k++) PG.kept[k] = PG.v[k];
    pg_say("saved");
}

static void pg_init(void)
{
    for (int k = 0; k < PG_KEYS; k++) PG.v[k] = PG.kept[k] = PG_PAGE.start[k];
    if (PG_PAGE.rows) pg_load();
    pg_take();
}

static void pg_close(const char *why)
{
    PG.open = PG.chord = PG.opening = 0;
    PG.held_at = 0;
    pg_at_once();
#if PR_PAGE_KEYS > 11
    PG.v[PG_PRACTICE] = 0;                                  /* a mode is picked for the open page alone, never kept */
#endif
    pg_say(why);
    pg_save();
}

/* a game starts and takes the page's values (pg_tick closes an open page) */
static void pg_game_start(void)
{
    pg_take();
    if (PG_PAGE.rows) pg_say("this game plays with");
}

/* a flipper button's edge, in the order they came: which 0 left, 1 right */
static void pg_button(int which, int down)
{
    int64_t now = PG_NOW();
    PG.down[which] = (unsigned char)down;
    if (PG.down[0] && PG.down[1]) PG.chord = 1; else PG.held_at = 0;
    if (!PG.open) { if (!PG.down[0] && !PG.down[1]) PG.chord = 0; return; }
    PG.last = now;
    if (down) return;                                       /* a press acts when it is let go */
    if (PG.chord || PG.opening) {
        if (PG.down[0] || PG.down[1]) return;
        if (PG.opening) PG.opening = PG.chord = 0;
        else pg_close("closed, both flippers");
        return;
    }
    if (which == 0) PG.row = (unsigned char)((PG.row + 1) % pg_rows());
    else {
        int k = pg_key(PG.row);
        PG.v[k] = PG.v[k] >= pg_high(k) ? PG_LOW[k] : (signed char)(PG.v[k] + 1);
    }
}

/* every frame, after the buttons' edges */
static void pg_tick(int playing_game)
{
    int64_t now;
    if (!PG_PAGE.rows) return;
    now = PG_NOW();
#if PR_PAGE_KEYS > 11
    if (PG.again && !playing_game && !PG.open) {
        PG.open = 1;
        PG.opening = PG.down[0] || PG.down[1];              /* a button still held from the game changes nothing */
        PG.row = 0;
        PG.last = now;
        PG.v[PG_PRACTICE] = PG.again;
        PG.again = 0;
        pg_say("open again, on the mode just played");
    }
#endif
    if (PG.open) {
        if (playing_game) pg_close("closed, a game started");
        else if (!PG.down[0] && !PG.down[1] && now - PG.last >= PG_IDLE) pg_close("closed, 20 seconds with no press");
        return;
    }
    if (playing_game || !PG.down[0] || !PG.down[1]) { PG.held_at = 0; return; }
    if (!PG.held_at) PG.held_at = now;
    else if (now - PG.held_at >= PG_HOLD) {
        PG.open = PG.opening = 1;
        PG.row = 0;
        PG.last = now;
        PG.held_at = 0;
        pg_say("open");
    }
}

static void pg_heading(int row, char *b, unsigned cap)
{
    int k = pg_key(row);
#if PR_PAGE_KEYS > 11
    if (k >= PG_PRACTICE) {
        PG_SNPRINTF(b, cap, "%s", k == PG_PRACTICE ? "PRACTICE" : k == PG_PRSAVE ? "PRACTICE BALL SAVE" : "PRACTICE AUTO QUIT");
        return;
    }
#endif
    if (k < 4) PG_SNPRINTF(b, cap, "PLAYER %d HANDICAP", k + 1);
    else PG_SNPRINTF(b, cap, "%s", k == 4 ? "MODE DIFFICULTY" : k == 5 ? "CO-OP PLAY" : k == 6 ? "INACTIVITY PAUSE"
                             : k == 7 ? "COLOR BLIND" : k == 8 ? "QUIET HOURS" : k == 9 ? "CAPTIONS" : "CAPTION PLACE");
}
static void pg_value(int k, int v, char *b, unsigned cap)
{
#if PR_PAGE_KEYS > 11
    if (k == PG_PRACTICE) { PG_SNPRINTF(b, cap, "%s", pgh_mode_name(v)); return; }
    if (k > PG_PRACTICE && v) { PG_SNPRINTF(b, cap, "%d SECONDS", v * 5); return; }
#endif
    if (k < 4) PG_SNPRINTF(b, cap, v > 0 ? "+%d" : "%d", v);
    else PG_SNPRINTF(b, cap, "%s", k == 4 ? PG_DIFF[v] : k == 5 ? PG_COOPS[v] : k == 7 ? PG_CVDS[v]
                             : k == 10 ? (v ? "TOP" : "BOTTOM") : v ? "ON" : "OFF");
}

/* the page, the whole panel: 1 when it is open */
static int pg_draw(uint8_t *sh)
{
    char b[32];
    const char *hint = PG_HINT;
    int k = pg_key(PG.row), big;
    if (!PG.open) return 0;
    r_box(sh, 0, VMD_H, 0);
    pg_heading(PG.row, b, sizeof b);
    r_words(sh, b, 1, 0, 1, 9);
    PG_SNPRINTF(b, sizeof b, "%d/%d", PG.row + 1, pg_rows());
    r_words(sh, b, VMD_W - 1 - r_width(b, 1), 0, 1, 9);
    pg_value(k, PG.v[k], b, sizeof b);
    big = r_width(b, 2) <= VMD_W - 2 ? 2 : 1;                /* BLUE-YELLOW is too wide for the big letters */
    r_words(sh, b, (VMD_W - r_width(b, big)) / 2, big == 2 ? 9 : 12, big, 15);
#if PR_PAGE_KEYS > 11
    if (k == PG_PRACTICE) hint = PG.v[k] ? PG_HINT_PLAY : PG_HINT_PICK;
#endif
    r_words(sh, hint, (VMD_W - r_width(hint, 1)) / 2, 25, 1, 7);
    return 1;
}

#endif
