/* s1_page.h - the settings page of our own on a Stern Spike 1 game's display (PAD-2450).
 *
 * Included by padrules_s1.h when the program carries custom modes. With no game on, both flipper buttons held 5 seconds
 * open it; it shows one row at a time on the 128 x 32 dots:
 *
 *   PLAYER 1 HANDICAP     1/6        the row and its number
 *             +1                     the value, big
 *   L:NEXT R:CHANGE L+R:SAVE         how to work it
 *
 * The left flipper goes to the next row, the right one changes the value, both together save and close, and so do 20
 * seconds with no press. While it is open the game does not see the two buttons. The rows are the ones title.cfg asks
 * for (PR_PAGE, written into padrules_data.h by mks1modes.py); core/machine_page.py draws the same page in the app.
 *
 * The values are kept in /data, where the game keeps its own settings: /games, with the program in it, is mounted read
 * only on the machine. They count from the next game: a game plays with the ones it started with.
 */
#ifndef S1_PAGE_H
#define S1_PAGE_H

#ifndef S1P_FILE
#define S1P_FILE "/data/pad_settings.cfg"
#endif
#define S1P_HOLD 5000               /* ms both buttons are held to open it */
#define S1P_IDLE 20000              /* ms with no press before it closes */
#define S1P_HANDICAP 1              /* PR_PAGE.rows */
#define S1P_DIFFICULTY 2
#define S1P_COOP 4
#define S1P_IDLE_ROW 8
#define S1P_CVD 16
#define S1P_KEYS 8                  /* hcap1-4, difficulty, coop, idle_pause, colour_blind */

extern int g_rename(const char *a, const char *b) __asm__("rename");

static const char *const S1P_KEY[S1P_KEYS] = {"hcap1", "hcap2", "hcap3", "hcap4", "difficulty", "coop",
                                              "idle_pause", "colour_blind"};
static const signed char S1P_LOW[S1P_KEYS] = {-3, -3, -3, -3, 0, 0, 0, 0},
                         S1P_HIGH[S1P_KEYS] = {3, 3, 3, 3, 4, 2, 1, 2};
static const char *const S1P_DIFF[5] = {"VERY EASY", "EASY", "MEDIUM", "HARD", "EXTRA HARD"};
static const char *const S1P_COOPS[3] = {"OFF", "CO-OP", "TEAMS"};
static const char *const S1P_CVDS[3] = {"OFF", "RED-GREEN", "BLUE-YELLOW"};
static const char S1P_HINT[] = "L:NEXT R:CHANGE L+R:SAVE";

static struct {
    signed char v[S1P_KEYS], kept[S1P_KEYS];   /* the page's values; the ones in the file (or the starting ones) */
    unsigned char row, chord, opening, down[2];
    volatile unsigned char open;
    int64_t held_at, last;                     /* held_at 0: the two buttons are not both held */
    struct pr_lrow lv[PR_MAX_MODES][4];        /* the game's: worked out as it starts */
    int coop, idle;
    volatile int cvd;                          /* read on the node bus's thread too */
} P1;

static int s1p_on(int k)
{
    static const unsigned char bit[S1P_KEYS] = {S1P_HANDICAP, S1P_HANDICAP, S1P_HANDICAP, S1P_HANDICAP, S1P_DIFFICULTY,
                                                S1P_COOP, S1P_IDLE_ROW, S1P_CVD};
    return PR_PAGE.rows & bit[k];
}
static int s1p_rows(void) { int n = 0; for (int k = 0; k < S1P_KEYS; k++) n += s1p_on(k) != 0; return n; }
static int s1p_key(int row) { for (int k = 0; k < S1P_KEYS; k++) if (s1p_on(k) && !row--) return k; return 0; }

/* mkjjpmodes.level_scale: seconds, or a count of shots, at a handicap level and a difficulty */
static unsigned s1p_scale(unsigned n, int hcap, int diff, int count, unsigned cap)
{
    static const unsigned char H[7] = {70, 80, 90, 100, 110, 120, 130}, D[5] = {125, 110, 100, 90, 75};
    unsigned h = H[hcap + 3], d = D[diff], r;
    if (!n) return 0;
    if (count) { h = 200 - h; d = 200 - d; }
    r = (unsigned)(((unsigned long long)n * h * d + 5000u) / 10000u);
    return r < 1 ? 1 : r > cap ? cap : r;
}

/* the values the coming game plays with (pinheck.py level_rows) */
static void s1p_take(void)
{
    int levels = PR_PAGE.rows & (S1P_HANDICAP | S1P_DIFFICULTY);
    P1.coop = PR_PAGE.rows & S1P_COOP ? P1.v[5] : PR_DATA.coop;
    P1.idle = PR_PAGE.rows & S1P_IDLE_ROW ? P1.v[6] : PR_DATA.idle_pause;
    P1.cvd = PR_PAGE.rows & S1P_CVD ? P1.v[7] : PR_DATA.colour_blind;
    for (int i = 0; levels && i < PR_DATA.count && i < PR_MAX_MODES; i++) {
        const struct pr_mode *m = &PR_DATA.mode[i];
        for (int p = 0; p < 4; p++) {
            int takes = PR_PAGE.takes >> i & 1, h = takes && s1p_on(p) ? P1.v[p] : 0, d = takes && s1p_on(4) ? P1.v[4] : 2;
            struct pr_lrow *r = &P1.lv[i][p];
            r->seconds = (uint16_t)s1p_scale(m->seconds, h, d, 0, 0xFFFF);
            r->complete = (uint16_t)s1p_scale(m->complete, h, d, 1, 0xFFFF);
            r->start_count = m->start_count <= 1 ? m->start_count : (uint16_t)s1p_scale(m->start_count, h, d, 1, 0xFFFF);
            r->ball_save = (uint8_t)s1p_scale(m->ball_save, h, d, 0, 120);
        }
    }
}

/* padrules.h asks these four (PR_HOST_LEVELS) */
static const struct pr_lrow *prh_levels(int i)
{
    if (PR_PAGE.rows & (S1P_HANDICAP | S1P_DIFFICULTY)) return &P1.lv[i][prh_player() & 3];
    return PR_DATA.mode[i].levels ? &PR_DATA.mode[i].lv[prh_player() & 3] : 0;
}
static int prh_coop(void) { return P1.coop; }
static int prh_idle(void) { return P1.idle; }
#if S1_COLOUR
static int prh_cvd(void) { return 0; }         /* pad_led_data recolors our lamps along with the game's */
#else
static int prh_cvd(void) { return P1.cvd; }
#endif

static void s1p_say(const char *what)
{
    SAY("%s: settings page: %s (handicap %d %d %d %d, difficulty %d, co-op %d, idle pause %d, colors %d)", S1_SLUG,
        what, P1.v[0], P1.v[1], P1.v[2], P1.v[3], P1.v[4], P1.v[5], P1.v[6], P1.v[7]);
}

/* the file: "key = number" lines. A line that is not one of ours, or a value out of range, is left at its start. */
static void s1p_load(void)
{
    char b[512];
    int fd = g_open(S1P_FILE, O_RDONLY), n = 0, r;
    if (fd < 0) return;
    while (n < (int)sizeof b - 1 && (r = g_read(fd, b + n, (unsigned)(sizeof b - 1 - (unsigned)n))) > 0) n += r;
    g_close(fd);
    b[n] = 0;
    for (const char *s = b; *s; ) {
        for (int k = 0; k < S1P_KEYS; k++) {
            int i = 0, neg, v = 0, digits = 0;
            while (S1P_KEY[k][i] && s[i] == S1P_KEY[k][i]) i++;
            if (S1P_KEY[k][i]) continue;
            while (s[i] == ' ') i++;
            if (s[i++] != '=') continue;
            while (s[i] == ' ') i++;
            neg = s[i] == '-';
            i += neg;
            while (s[i] >= '0' && s[i] <= '9' && digits < 4) { v = v * 10 + (s[i++] - '0'); digits++; }
            if (neg) v = -v;
            if (digits && (s[i] == '\n' || s[i] == '\r' || !s[i]) && s1p_on(k) && v >= S1P_LOW[k] && v <= S1P_HIGH[k])
                P1.v[k] = P1.kept[k] = (signed char)v;
        }
        while (*s && *s != '\n') s++;
        if (*s) s++;
    }
    s1p_say("the saved values");
}

static void s1p_save(void)
{
    char b[256];
    int n = 0, fd, changed = 0;
    for (int k = 0; k < S1P_KEYS; k++) changed |= P1.v[k] != P1.kept[k];
    if (!changed) return;
    for (int k = 0; k < S1P_KEYS; k++)
        if (s1p_on(k)) n += g_snprintf(b + n, sizeof b - (unsigned)n, "%s = %d\n", S1P_KEY[k], P1.v[k]);
    fd = g_open(S1P_FILE ".new", O_WRONLY | O_CREAT | O_TRUNC, 0666);
    int ok = fd >= 0 && g_write(fd, b, (unsigned)n) == n;
    if (fd >= 0) g_close(fd);
    if (!ok || g_rename(S1P_FILE ".new", S1P_FILE) != 0) { s1p_say("could NOT save"); return; }
    for (int k = 0; k < S1P_KEYS; k++) P1.kept[k] = P1.v[k];
    s1p_say("saved");
}

static void s1p_init(void)
{
    for (int k = 0; k < S1P_KEYS; k++) P1.v[k] = P1.kept[k] = PR_PAGE.start[k];
    if (PR_PAGE.rows) s1p_load();
    s1p_take();
}

static void s1p_close(const char *why)
{
    P1.open = P1.chord = P1.opening = 0;
    P1.held_at = 0;
    if (PR_PAGE.rows & S1P_IDLE_ROW) P1.idle = P1.v[6];                 /* these two need no new game */
    if (PR_PAGE.rows & S1P_CVD) P1.cvd = P1.v[7];
    s1p_say(why);
    s1p_save();
}

/* a game starts and takes the page's values (s1p_tick closes an open page) */
static void s1p_game_start(void)
{
    s1p_take();
    if (PR_PAGE.rows) s1p_say("this game plays with");
}

/* a flipper button's edge, in the order the board sent them: which 0 left, 1 right */
static void s1p_button(int which, int down)
{
    int64_t now = now_ms();
    P1.down[which] = (unsigned char)down;
    if (P1.down[0] && P1.down[1]) P1.chord = 1; else P1.held_at = 0;
    if (!P1.open) { if (!P1.down[0] && !P1.down[1]) P1.chord = 0; return; }
    P1.last = now;
    if (down) return;                                       /* a press acts when it is let go */
    if (P1.chord || P1.opening) {
        if (P1.down[0] || P1.down[1]) return;
        if (P1.opening) P1.opening = P1.chord = 0;
        else s1p_close("closed, both flippers");
        return;
    }
    if (which == 0) P1.row = (unsigned char)((P1.row + 1) % s1p_rows());
    else {
        int k = s1p_key(P1.row);
        P1.v[k] = P1.v[k] >= S1P_HIGH[k] ? S1P_LOW[k] : (signed char)(P1.v[k] + 1);
    }
}

/* every frame sent to the panel, after the buttons' edges */
static void s1p_tick(int playing_game)
{
    int64_t now;
    if (!PR_PAGE.rows) return;
    now = now_ms();
    if (P1.open) {
        if (playing_game) s1p_close("closed, a game started");
        else if (!P1.down[0] && !P1.down[1] && now - P1.last >= S1P_IDLE) s1p_close("closed, 20 seconds with no press");
        return;
    }
    if (playing_game || !P1.down[0] || !P1.down[1]) { P1.held_at = 0; return; }
    if (!P1.held_at) P1.held_at = now;
    else if (now - P1.held_at >= S1P_HOLD) {
        P1.open = P1.opening = 1;
        P1.row = 0;
        P1.last = now;
        P1.held_at = 0;
        s1p_say("open");
    }
}

static void s1p_heading(int row, char *b, unsigned cap)
{
    int k = s1p_key(row);
    if (k < 4) g_snprintf(b, cap, "PLAYER %d HANDICAP", k + 1);
    else g_snprintf(b, cap, "%s", k == 4 ? "MODE DIFFICULTY" : k == 5 ? "CO-OP PLAY" : k == 6 ? "INACTIVITY PAUSE" : "COLOR BLIND");
}
static void s1p_value(int k, int v, char *b, unsigned cap)
{
    if (k < 4) g_snprintf(b, cap, v > 0 ? "+%d" : "%d", v);
    else g_snprintf(b, cap, "%s", k == 4 ? S1P_DIFF[v] : k == 5 ? S1P_COOPS[v] : k == 6 ? (v ? "ON" : "OFF") : S1P_CVDS[v]);
}

/* the page, the whole panel: 1 when it is open */
static int s1p_draw(uint8_t *sh)
{
    char b[32];
    int k = s1p_key(P1.row);
    if (!P1.open) return 0;
    r_box(sh, 0, VMD_H, 0);
    s1p_heading(P1.row, b, sizeof b);
    r_words(sh, b, 1, 0, 1, 9);
    g_snprintf(b, sizeof b, "%d/%d", P1.row + 1, s1p_rows());
    r_words(sh, b, VMD_W - 1 - r_width(b, 1), 0, 1, 9);
    s1p_value(k, P1.v[k], b, sizeof b);
    int big = r_width(b, 2) <= VMD_W - 2 ? 2 : 1;                        /* a value too wide for big letters */
    r_words(sh, b, (VMD_W - r_width(b, big)) / 2, big == 2 ? 9 : 12, big, 15);
    r_words(sh, S1P_HINT, (VMD_W - r_width(S1P_HINT, 1)) / 2, 25, 1, 7);
    return 1;
}

#endif
