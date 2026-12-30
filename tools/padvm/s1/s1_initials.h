/* s1_initials.h - the score feed asks the players for their initials (PAD-2645), on a Stern Spike 1 game's display.
 *
 * After a game, once the game's own high scores are done and before its match: SEND SCORES? NO / YES, then each player's
 * three initials. No, or 20 seconds with no press, sends nothing. Each player's score goes out with their initials as
 * they finish, and the whole game's report last with everyone's (s1_scorefeed.h). A player who typed initials for a high
 * score is not asked again.
 *
 * The asking runs in the game's own end-of-game process, at its call to sys_hstd_do_hstd_processing: the game waits
 * there as it does for its own high scores, asleep between looks at the buttons. The display thread only draws. While it
 * is up the game does not see the flipper buttons and Start, and after it each stays hidden until it is let go: the
 * press that ends it would start a game. The buttons are found by name in the switch list the game keeps, so a game
 * whose switches PAD has no map of works too.
 *
 * The page sounds like the game's own high score page (PAD-2695): its tune from the question on, a spoken line as each
 * player's turn comes, and its clicks. Any of them can be a sound of the owner's, or none. Those are in the card's
 * image.bin where no sound script points at them: while the page is up, a recording that starts is swapped for the
 * owner's (ini_swap), so the game's own sounds are as they were everywhere else. plugins/stern/spike1_initials_sounds.py
 * works out the numbers.
 *
 * The playfield's lamps play an effect while it is up (PAD-2700), fire unless the owner picks another or none, on a layer
 * of our own, so the game's lights come back by themselves. plugins/stern/spike1_initials_lights.py picks the lamps.
 *
 * SCORE FEED INITIALS is a row at the end of the operator menu's feature adjustments. The menu takes a second range of
 * adjustments, and gets one number past the game's last; what it asks about that number is answered here. The game's own
 * table and count stay as they are: the machine's saved settings are laid out by them. The row's value is a file in
 * /data.
 *
 * Included by padvm_s1.c before padrules_s1.h, after closed() and presses[]. */

#include "vm_words.h"

struct ini_table;                                        /* the game's table_s */
extern int g_hstd(void) __asm__("_Z27sys_hstd_do_hstd_processingv");
extern int g_hstd_insert(const void *tab, unsigned idx, const void *entry, unsigned char player, const char *initials)
    __asm__("_Z26sys_hstd_insert_high_scorePK10hs_table_sjPK11hse_table_shPKc");
extern int g_sleep(unsigned ticks) __asm__("_Z14sys_proc_sleepj");
extern int g_ini_sound(unsigned short n) __asm__("_Z24sys_sound_effect_requestt");
extern unsigned short g_snd_left __asm__("hook_hstd_enter_initials_cursor_left_sound");
extern unsigned short g_snd_right __asm__("hook_hstd_enter_initials_cursor_right_sound");
extern unsigned short g_snd_enter __asm__("hook_hstd_enter_initials_enter_sound");
extern int g_ini_sound_at(unsigned short n, unsigned entry) __asm__("_Z24sys_sound_effect_requesttj");
extern int g_ini_sound_there(unsigned short n) __asm__("_Z23sys_sound_effect_existst");
extern void g_ini_sound_kill(unsigned short n) __asm__("_Z21sys_sound_effect_killt");
extern int g_ini_rename(const char *a, const char *b) __asm__("rename");
extern void g_adj_menu(const unsigned short *list, unsigned short first, unsigned short last, unsigned short first2,
                       unsigned short last2, unsigned short title)
    __asm__("_Z39sys_test_adj_menu_de_child_proc_genericPtttttt");
extern const void *g_table_entry(const struct ini_table *t, unsigned n) __asm__("_Z29sys_table_get_table_entry_ptrPK7table_sj");
extern int g_adj_get(unsigned short n) __asm__("_Z24sys_adjustment_get_valuet");
extern int g_adj_default(unsigned short n) __asm__("_Z32sys_adjustment_get_default_valuet");
extern int g_adj_set(unsigned short n, int v) __asm__("_Z24sys_adjustment_set_valueti");
extern const struct ini_table g_adj_table __asm__("adjustment_table");
extern const unsigned g_adj_count __asm__("ADJUSTMENT_TABLE_DATA_ENTRY_COUNT");

#ifndef INI_FILE
#define INI_FILE "/data/pad_scorefeed.cfg"
#endif
#ifndef S1_INI_TUNE
#define S1_INI_TUNE 0                                    /* the sound effect that is the tune, 0 = none */
#define S1_INI_TUNE_AT 0                                 /* which of its scripts: one that repeats */
#define S1_INI_SAY 0                                     /* the spoken line's, 0 = none */
#define S1_INI_SAY_AT 0
#define S1_INI_MOVE 1                                    /* 0: no click as the flippers move */
#define S1_INI_ENTER 1                                   /* 0: none for Start */
#define S1_INI_SWAPS 0                                   /* the recordings that are swapped, and for what */
#endif
#ifndef S1_INI_SHOW
#define S1_INI_SHOW 0                                    /* the lights: 0 none, else INI_FIRE and on */
#endif
#define INI_ASK_MS 20000                                 /* no press at the question: No */
#define INI_NO_MS 400                                    /* the page stays this long after a No */
#define INI_TYPE_MS 30000                                /* no press at a player's initials: taken as they are */
#define INI_COUNT_MS 9999                                /* the seconds left are shown from here */
#define INI_REPEAT_MS 400
#define INI_BOUNCE_MS 40                                 /* shut again sooner than this: the same press, bouncing */
#define INI_LOST_MS 3000                                 /* the asking has not run for this long: the game ended it */

/* ---- the row in the operator menu ---- */
static int ini_on = -1;                                  /* the row: 1 On, 0 Off, -1 not read yet */

static int ini_row(void)
{
    char b[32];
    int fd, n;
    if (ini_on >= 0) return ini_on;
    ini_on = 1;
    fd = g_open(INI_FILE, 0 /* O_RDONLY */);
    if (fd < 0) return 1;
    n = g_read(fd, b, sizeof b);
    g_close(fd);
    if (n >= 10 && !memcmp(b, "initials 0", 10)) ini_on = 0;
    return ini_on;
}
static void ini_row_set(int v)
{
    static const char *const SAID[2] = {"initials 0\n", "initials 1\n"};
    int fd, ok;
    v = v != 0;
    if (v == ini_row()) return;
    fd = g_open(INI_FILE ".new", 01 | 0100 | 01000 /* O_WRONLY | O_CREAT | O_TRUNC */, 0666);
    ok = fd >= 0 && g_write(fd, SAID[v], 11) == 11;
    if (fd >= 0) g_close(fd);
    if (ok) ok = g_ini_rename(INI_FILE ".new", INI_FILE) == 0;
    ini_on = v;
    SAY("%s: score feed: SCORE FEED INITIALS %s%s", S1_SLUG, v ? "ON" : "OFF", ok ? "" : ", could NOT save it");
}

static const char INI_ROW_TEXT[] = "SCORE FEED INITIALS";
static const char *const INI_ROW_TEXTS[8] = {INI_ROW_TEXT, INI_ROW_TEXT, INI_ROW_TEXT, INI_ROW_TEXT,
                                             INI_ROW_TEXT, INI_ROW_TEXT, INI_ROW_TEXT, INI_ROW_TEXT};
static unsigned ini_row_block[8];
/* an entry of the game's adjustment table: its type is the game's own ON / OFF one, S1_FEED_ROW_TYPE */
static const struct { void *block; int def, min, max, step; unsigned one; const char *const *text; unsigned short type, flags; }
    INI_ROW = {ini_row_block, 1, 0, 1, 1, 1, INI_ROW_TEXTS, S1_FEED_ROW_TYPE, 0};

void pad_adj_menu(const unsigned short *list, unsigned short first, unsigned short last, unsigned short first2,
                  unsigned short last2, unsigned short title)
{
    if (!first2 && !last2) first2 = last2 = (unsigned short)g_adj_count;
    g_adj_menu(list, first, last, first2, last2, title);
}
const void *pad_adj_entry(const struct ini_table *t, unsigned n)
{
    return t == &g_adj_table && n == g_adj_count ? (const void *)&INI_ROW : g_table_entry(t, n);
}
int pad_adj_get(unsigned short n) { return n == g_adj_count ? ini_row() : g_adj_get(n); }
int pad_adj_default(unsigned short n) { return n == g_adj_count ? 1 : g_adj_default(n); }
int pad_adj_set(unsigned short n, int v)
{
    if (n != g_adj_count) return g_adj_set(n, v);
    ini_row_set(v);
    return ini_on;
}

/* ---- the three buttons, by name, from the switches the game registered ---- */
static sw_t ini_sw[3];                                   /* left, right, start; node -1 = not found */

#ifndef INI_FIND
#define INI_FIND ini_find
extern const unsigned char g_sw_table[] __asm__("switch_table_data"), g_sw_dedicated[] __asm__("switch_dedicated_table_data");
static uint32_t ini_u32(uint32_t at) { uint32_t v; memcpy(&v, (const void *)(uintptr_t)at, 4); return v; }
static int ini_ptr(uint32_t p) { return p >= 0x8000u && p < 0x4000000u; }
static int ini_same(uint32_t at, const char *name)
{
    const char *s = (const char *)(uintptr_t)at;
    while (*name && *s == *name) { s++; name++; }
    return !*name && !*s;
}
static int ini_named(uint32_t sid, const char *name)
{
    uint32_t p;
    if (sid >= 256) return 0;
    p = ini_u32((uint32_t)(uintptr_t)(sid >= 129 ? g_sw_dedicated + (sid - 129) * 32 : g_sw_table + sid * 32) + 8);
    if (!ini_ptr(p)) return 0;
    if (ini_same(p, name)) return 1;
    p = ini_u32(p);                                      /* the names in each language: the first is English */
    return ini_ptr(p) && ini_same(p, name);
}
/* the switch list: the first literal sys_node_board_device_switch_update_inputs loads is it, or lies just before it
 * (tools/spike1_emu/s1swmap.py); up to 32 nodes of (record, first switch), and how many at +0x100 */
static uint32_t ini_registry(void)
{
    uint32_t code = (uint32_t)(uintptr_t)g_inputs, lit = 0, base, i, n;
    for (i = 0; i < 60 && !lit; i += 4) {
        uint32_t w = ini_u32(code + i);
        if ((w & 0x0FFF0000u) == 0x059F0000u) lit = ini_u32(code + i + 8 + (w & 0xFFFu));
    }
    if (!ini_ptr(lit)) return 0;
    for (base = lit; base < lit + 0x40; base += 4) {
        n = ini_u32(base + 0x100);
        if (n < 1 || n > 32) continue;
        for (i = 0; i < n && ini_ptr(ini_u32(base + i * 8)); i++) {}
        if (i == n) return base;
    }
    return 0;
}
static void ini_find(void)
{
    static const char *const NAMES[3][2] = {{"L. FLIPPER BUTTON", "LEFT FLIPPER BUTTON"},
                                            {"R. FLIPPER BUTTON", "RIGHT FLIPPER BUTTON"}, {"START BUTTON", 0}};
    uint32_t base = ini_registry(), i, n = base ? ini_u32(base + 0x100) : 0;
    for (i = 0; i < n; i++) {
        uint32_t rec = ini_u32(base + i * 8), at = ini_u32(base + i * 8 + 4);
        int node = *(const unsigned char *)(uintptr_t)rec, hops;
        if (node < 1 || node > 15) continue;
        for (hops = 0; ini_ptr(at) && hops < 512; hops++, at = ini_u32(at + 24)) {
            uint32_t dev = ini_u32(at + 20);
            if (!ini_ptr(dev)) continue;
            for (int k = 0; k < 3; k++)
                if (ini_sw[k].node < 0 && (ini_named(ini_u32(dev + 8), NAMES[k][0])
                                           || (NAMES[k][1] && ini_named(ini_u32(dev + 8), NAMES[k][1])))) {
                    ini_sw[k].node = node;
                    ini_sw[k].idx = *(const unsigned char *)(uintptr_t)(dev + 22) & 63;
                }
        }
    }
}
#endif

static int ini_buttons(void)
{
    static int found;
    if (found) return found > 0;
    for (int k = 0; k < 3; k++) ini_sw[k].node = -1;
    INI_FIND();
    found = ini_sw[0].node >= 0 && ini_sw[1].node >= 0 && ini_sw[2].node >= 0 ? 1 : -1;
    SAY("%s: score feed: left flipper %d:%d, right flipper %d:%d, start %d:%d", S1_SLUG, ini_sw[0].node, ini_sw[0].idx,
        ini_sw[1].node, ini_sw[1].idx, ini_sw[2].node, ini_sw[2].idx);
    return found > 0;
}

/* on the node boards' thread, each update: presses counted, and the buttons handed on open while the game is not to see
 * them: 1 when copy takes b's place */
static volatile unsigned ini_hits[3];
static volatile unsigned char ini_hide[3];               /* 1 hidden, 2 hidden until it is let go */

static int ini_keeps(int node, const unsigned char *was, const unsigned char *b, int seen, unsigned char *copy)
{
    static uint32_t opened[3];
    int any = 0;
    for (int k = 0; k < 3; k++) {
        int at = ini_sw[k].idx >> 3, bit = 1 << (ini_sw[k].idx & 7), down;
        if (!ini_hide[k] || ini_sw[k].node != node) continue;
        down = !(b[at] & bit);
        if (!down && seen && !(was[at] & bit)) opened[k] = (uint32_t)now_ms();
        if (down && seen && (was[at] & bit) && (uint32_t)now_ms() - opened[k] >= INI_BOUNCE_MS) ini_hits[k] = ini_hits[k] + 1;
        if (!down) { if (ini_hide[k] == 2) ini_hide[k] = 0; continue; }
        if (!any) { memcpy(copy, b, 8); any = 1; }
        copy[at] |= (unsigned char)bit;
    }
    return any;
}

/* ---- the asking, in the game's process ---- */
enum { INI_SHUT, INI_ASK, INI_TYPE, INI_SENDING };
#define INI_SPACE 36
#define INI_BACK 37
static volatile int ini_up;                              /* what is on the panel */
static volatile int ini_want;                            /* a game is over and its scores wait here */
static volatile int ini_yes, ini_player, ini_at, ini_sel, ini_left;       /* ini_left: seconds shown, 0 none */
static char ini_typed[4];
static volatile uint32_t ini_beat;                       /* when the asking last ran, ms */
static unsigned ini_taken[2];
static int64_t ini_down[2], ini_next[2], ini_last;       /* a flipper held since, when it repeats; the last press */

/* ---- its sounds ---- */
#define INI_LATE_MS 250                                  /* a sound asked for as the page goes starts this much later */
static volatile uint32_t ini_gone;                       /* when the page went, ms; 0: long ago */

#if S1_INI_SWAPS
#ifdef S1_INI_HEADS
/* The newer programs take a recording's 8-byte header (its length and kind) from a list they make at power-up out of
 * what their own scripts play. A recording that is not on it has no length, and is silent. Ghostbusters and Game of
 * Thrones look up where the recording starts, WWE where the script said: so both get the header of the one that plays.
 * The game reads the list next, on this thread. */
extern uint32_t *g_ini_head(void *heads, const uint64_t *at) __asm__(S1_INI_HEADS);
extern char g_ini_heads[] __asm__("_ZL16sound_header_map");
extern const unsigned char *g_ini_flash __asm__("g_flashmem");
static void ini_head(uint64_t key, uint64_t plays) { memcpy(g_ini_head(g_ini_heads, &key), g_ini_flash + (uint32_t)plays, 8); }
#else
#define ini_head(key, plays) ((void)0)
#endif

/* on the game's sound thread: the recording at `off` in image.bin starts; where the one to play is */
static uint64_t ini_swap(uint64_t off)
{
    int ours = ini_up || (ini_gone && (int32_t)((uint32_t)now_ms() - ini_gone) <= INI_LATE_MS);
    for (int i = 0; i < S1_INI_SWAPS; i++) {
        uint64_t to = ours ? S1_INI_SWAP[i][1] : off;
        if (S1_INI_SWAP[i][0] != off) continue;
        ini_head(off, to);                               /* its own again once the page is gone */
        if (to != off) ini_head(to, to);
        return to;
    }
    return off;
}
#endif

static void ini_click(unsigned short n, int wanted) { if (wanted) g_ini_sound(n); }
static void ini_tune(void)
{
    if (!S1_INI_TUNE) return;
    g_ini_sound_kill(S1_INI_TUNE);                       /* a high score's may still be there */
    g_ini_sound_at(S1_INI_TUNE, S1_INI_TUNE_AT);
}
static void ini_say(void)
{
    if (!S1_INI_SAY) return;
    g_ini_sound_kill(S1_INI_SAY);                        /* the last player's, when they were quick */
    g_ini_sound_at(S1_INI_SAY, S1_INI_SAY_AT);
}
static void ini_quiet(void)
{
    if (S1_INI_TUNE && g_ini_sound_there(S1_INI_TUNE)) g_ini_sound_kill(S1_INI_TUNE);
    if (S1_INI_SAY && g_ini_sound_there(S1_INI_SAY)) g_ini_sound_kill(S1_INI_SAY);
}

static char ini_letter(int sel) { return sel < 26 ? (char)('A' + sel) : sel < 36 ? (char)('0' + sel - 26) : ' '; }

/* one look at the buttons, 16 ms after the last: -1 left, 1 right, 2 start, 0 none, -2 nobody pressed for `wait` ms */
static int ini_look(int64_t wait)
{
    static unsigned start_taken;
    int64_t now;
    int got = 0;
    g_sleep(1);
    now = now_ms();
    ini_beat = (uint32_t)now;
    if (!ini_last) {                                     /* the first look: what came before is not for us */
        ini_last = now;
        start_taken = ini_hits[2];
        for (int k = 0; k < 2; k++) { ini_taken[k] = ini_hits[k]; ini_down[k] = 0; }
        return 0;
    }
    for (int k = 0; k < 2 && !got; k++) {
        if (ini_taken[k] != ini_hits[k]) {
            ini_taken[k]++;
            ini_down[k] = now;
            ini_next[k] = now + INI_REPEAT_MS;
            got = k ? 1 : -1;
        } else if (!closed(ini_sw[k])) ini_down[k] = 0;
        else if (ini_down[k] && now >= ini_next[k]) {    /* held: it runs on, faster after a second and a half */
            ini_next[k] = now + (now - ini_down[k] > 1500 ? 60 : 120);
            got = k ? 1 : -1;
        }
    }
    if (!got && start_taken != ini_hits[2]) { start_taken = ini_hits[2]; got = 2; }
    if (got) ini_last = now;
    else if (now - ini_last >= wait) { ini_left = 0; return -2; }
    ini_left = wait - (now - ini_last) <= INI_COUNT_MS ? (int)((wait - (now - ini_last)) / 1000 + 1) : 0;
    return got;
}

static int ini_ask(void)
{
    int b;
    ini_yes = 1;
    ini_last = 0;
    ini_up = INI_ASK;
    ini_tune();
    for (;;) {
        b = ini_look(INI_ASK_MS);
        if (b == 2) {
            ini_click(g_snd_enter, S1_INI_ENTER);
            if (!ini_yes) {                              /* the game goes on at once and stops every sound: the click first */
                int64_t t = now_ms();
                ini_quiet();
                for (; now_ms() - t < INI_NO_MS; ini_beat = (uint32_t)now_ms()) g_sleep(1);
            }
            return ini_yes;
        }
        if (b == -2) { SAY("%s: score feed: nobody answered", S1_SLUG); return 0; }
        if ((b == 1 && !ini_yes) || (b == -1 && ini_yes)) {      /* No on the left, Yes on the right */
            ini_yes = b == 1;
            ini_click(b < 0 ? g_snd_left : g_snd_right, S1_INI_MOVE);
        }
    }
}

/* player p's initials into out, their trailing spaces dropped */
static void ini_type(unsigned p, char *out)
{
    int b, n;
    memset(ini_typed, 0, sizeof ini_typed);
    ini_player = (int)p;
    ini_at = ini_sel = 0;
    ini_last = 0;
    ini_up = INI_TYPE;
    ini_say();
    while (ini_at < 3 && (b = ini_look(INI_TYPE_MS)) != -2) {
        if (b == -1 || b == 1) {
            n = ini_at ? INI_BACK + 1 : INI_BACK;        /* nothing to take back at the first letter */
            ini_sel = (ini_sel + b + n) % n;
            ini_click(b < 0 ? g_snd_left : g_snd_right, S1_INI_MOVE);
        } else if (b == 2) {
            ini_click(g_snd_enter, S1_INI_ENTER);
            if (ini_sel == INI_BACK) {
                ini_at--;
                n = ini_typed[ini_at];
                ini_sel = n >= 'A' ? n - 'A' : n >= '0' ? n - '0' + 26 : INI_SPACE;
                ini_typed[ini_at] = 0;
            } else {
                ini_typed[ini_at] = ini_letter(ini_sel);
                ini_at++;
            }
        }
    }
    memcpy(out, ini_typed, 4);
    for (n = 3; n > 0 && (!out[n - 1] || out[n - 1] == ' '); n--) out[n - 1] = 0;
}

static void ini_shut(void)
{
    ini_quiet();
    ini_gone = (uint32_t)now_ms() | 1u;
    ini_up = INI_SHUT;
    ini_left = 0;
    for (int k = 0; k < 3; k++) if (ini_hide[k]) ini_hide[k] = closed(ini_sw[k]) ? 2 : 0;
}

static void ini_run(void)
{
    unsigned p;
    int64_t t;
    if (!ini_buttons()) {
        SAY("%s: score feed: the buttons were not found, so nobody is asked", S1_SLUG);
        feed_line(0);
        return;
    }
    NOW("%s: score feed: asking whether to send game %u", S1_SLUG, feed_games);
    ini_beat = (uint32_t)now_ms();
    for (int k = 0; k < 3; k++) ini_hide[k] = 1;
    if (!ini_ask()) { ini_shut(); NOW("%s: score feed: game %u is not to be sent", S1_SLUG, feed_games); return; }
    for (p = 1; p <= feed_g.n; p++) {
        if (!feed_g.ini[p][0]) ini_type(p, feed_g.ini[p]);
        NOW("%s: score feed: player %u is \"%s\"", S1_SLUG, p, feed_g.ini[p]);
        feed_line(p);
    }
    feed_line(0);
    ini_up = INI_SENDING;
    for (t = now_ms(); now_ms() - t < 1500; ini_beat = (uint32_t)now_ms()) g_sleep(1);
    ini_shut();
}

/* the game's high scores: its own, then ours */
int pad_hstd(void)
{
    int r = PRACTISING ? 0 : g_hstd();                    /* PAD-2745: a practice game sets no high score */
    if (ini_want) { ini_want = 0; ini_run(); }
    return r;
}

/* a high score goes into its table: its player's initials are kept */
int pad_hstd_insert(const void *tab, unsigned idx, const void *entry, unsigned char player, const char *initials)
{
    if (ini_want && initials && player >= 1 && player <= 4 && !feed_g.ini[player][0]) {
        char *to = feed_g.ini[player];
        int n;
        for (n = 0; n < 3 && initials[n]; n++)           /* they go out in JSON: only what our own letters are */
            to[n] = (initials[n] >= 'A' && initials[n] <= 'Z') || (initials[n] >= '0' && initials[n] <= '9') ? initials[n] : ' ';
        while (n > 0 && to[n - 1] == ' ') n--;
        to[n] = 0;
    }
    return g_hstd_insert(tab, idx, entry, player, initials);
}

/* the game's end, before its own steps: 1 when its scores wait for the asking */
static int ini_game_end(void)
{
    ini_want = 0;
    if (!ini_row() || !feed_keep()) return 0;
    ini_want = 1;
    return 1;
}

/* ---- the panel, on the display thread ---- */
static void ini_mid(uint8_t *sh, const char *s, int x, int y, int k, int shade)
{
    r_words(sh, s, x - r_width(s, k) / 2, y, k, shade);
}
static void ini_bar(uint8_t *sh, int x0, int x1, int y0, int y1, int shade)
{
    for (int y = y0; y < y1; y++) for (int x = x0; x < x1; x++) sh[y * VMD_W + x] = (uint8_t)shade;
}

/* the page as it is now, in sh; 1 when it is up */
static int ini_draw(uint8_t *sh)
{
    char b[32];
    int up = ini_up, left = ini_left, w;
    uint32_t now;
    if (up == INI_SHUT) return 0;
    now = (uint32_t)now_ms();
    if (now - ini_beat > INI_LOST_MS && now - ini_beat < 0x80000000u) {
        ini_shut();
        SAY("%s: score feed: the game ended the asking", S1_SLUG);
        return 0;
    }
    r_box(sh, 0, VMD_H, 0);
    if (up == INI_SENDING) { ini_mid(sh, "SENDING SCORES", VMD_W / 2, 12, 1, 15); return 1; }
    if (up == INI_ASK) {
        ini_mid(sh, "SEND SCORES?", VMD_W / 2, 0, 1, 12);
        int yes = ini_yes, x = yes ? 94 : 34;
        ini_mid(sh, "NO", 34, 12, 1, yes ? 4 : 15);
        ini_mid(sh, "YES", 94, 12, 1, yes ? 15 : 4);
        ini_bar(sh, x - 12, x + 12, 20, 21, 15);
        ini_mid(sh, "PRESS START", VMD_W / 2, 25, 1, 5);
    } else {
        vmt_points((long long)feed_g.score[ini_player], b, sizeof b);
        w = r_width(b, 1);
        r_words(sh, b, VMD_W - 1 - w, 0, 1, 9);
        g_snprintf(b, sizeof b, w > 74 ? "P%d" : "PLAYER %d", ini_player);
        r_words(sh, b, 1, 0, 1, 12);
        for (int i = 0; i < 3; i++) {
            int x = 64 + (i - 1) * 18, here = i == ini_at;
            b[0] = here ? ini_letter(ini_sel) : ini_typed[i];
            b[1] = 0;
            if (here && ini_sel == INI_BACK) {           /* an arrow: the letter before is taken back */
                for (int j = 0; j < 5; j++) ini_bar(sh, x - 6 + j, x - 5 + j, 15 - j, 16 + j, 15);
                ini_bar(sh, x - 1, x + 6, 14, 17, 15);
            } else if (b[0] && b[0] != ' ') ini_mid(sh, b, x, 8, 2, here ? 15 : 8);
            if (!here || now / 250 % 2 == 0) ini_bar(sh, x - 6, x + 6, 23, 24, here ? 15 : 4);
        }
        ini_mid(sh, "ENTER INITIALS", VMD_W / 2, 25, 1, 5);
    }
    if (left) {
        g_snprintf(b, sizeof b, "%d", left);
        r_words(sh, b, VMD_W - 1 - r_width(b, 1), 25, 1, 9);
    }
    return 1;
}

/* the picture to send, in sh; 1 when the page is up. Each one goes out at least INI_SENDS times before the next (PAD-2700):
 * an aftermarket color display knows a picture by seeing it again, and the blink, the seconds and the letters change on
 * their own, so that one between two of them could go out once. */
#define INI_SENDS 3
static int ini_page(uint8_t *sh)
{
    static uint8_t shown[VMD_W * VMD_H];
    static int sent;                                     /* how often shown went out, 0 no page */
    int up = ini_draw(sh);
    if (sent && sent < INI_SENDS) {
        if (!up || memcmp(sh, shown, sizeof shown)) memcpy(sh, shown, sizeof shown);
        sent++;
        return 1;
    }
    if (!up) { sent = 0; return 0; }
    if (!sent || memcmp(sh, shown, sizeof shown)) { memcpy(shown, sh, sizeof shown); sent = 1; }
    return 1;
}

/* ---- the playfield's lamps while the page is up (PAD-2700), on the display thread ---- */
#if S1_INI_SHOW
#include "s1_lamps.h"
#define INI_FIRE 1
#define INI_SPARKLE 2
#define INI_PULSE 3
#define INI_CHASE 4
#define INI_RAINBOW 5
#define INI_LAYER 249                                    /* a custom mode's lamps are at 250, the tilt warning at 251 */
#define INI_TICK_MS 66
#define INI_LED_SENDS 45                                 /* LEDs told a tick: 680 a second, what the busiest of the game's own shows send */
static const uint8_t ini_lamps[] = S1_INI_SHOW_LAMPS;    /* light table numbers; flashers and Start are not in it */
#define INI_LAMPS (sizeof ini_lamps / sizeof ini_lamps[0])
static uint8_t ini_lit[32];                              /* a bit a light: it is ours now */
#define INI_LIT(id) (ini_lit[(id) >> 3 & 31] >> ((id) & 7) & 1)

static uint32_t ini_rand(void)
{
    static uint32_t r;
    if (!r) r = (uint32_t)now_ms() | 1u;
    r ^= r << 13; r ^= r >> 17; r ^= r << 5;
    return r >> 8;
}
/* v of 0-255, there and back over 512 steps */
static unsigned ini_wave(unsigned at) { at &= 511; return at < 256 ? at : 511 - at; }
static uint32_t ini_scale(uint32_t rgb, unsigned v)
{
    return ((rgb >> 16 & 255) * v / 255) << 16 | ((rgb >> 8 & 255) * v / 255) << 8 | (rgb & 255) * v / 255;
}
static uint32_t ini_hue(unsigned h)                      /* 0-1535 round the wheel */
{
    unsigned up = h & 255, down = 255 - up;
    switch (h >> 8 & 7) {
    case 0: return 0xFF0000u | up << 8;
    case 1: return down << 16 | 0xFF00u;
    case 2: return 0xFF00u | up;
    case 3: return down << 8 | 0xFFu;
    case 4: return up << 16 | 0xFFu;
    default: return 0xFF0000u | down;
    }
}
/* lamp i at step n of the effect (15 a second at the normal speed): its color, and in *one what a lamp of one color shows */
static uint32_t ini_effect(unsigned i, unsigned n, unsigned *one)
{
    static uint8_t heat[INI_LAMPS];
    int h = heat[i];
    unsigned v = 0;
    if (S1_INI_SHOW == INI_FIRE) {                       /* it wanders, with a sudden dip now and then */
        if (!h) h = 60 + (int)(ini_rand() & 127);
        h += (int)(ini_rand() % 91u) - 45 + (165 - h) / 8;
        if (!(ini_rand() & 15)) h -= 80 + (int)(ini_rand() & 63);
        heat[i] = (uint8_t)(h = h < 25 ? 25 : h > 255 ? 255 : h);
        *one = (unsigned)(h * h) / 255u;
        return (uint32_t)(h < 125 ? 55 + h * 8 / 5 : 255) << 16 | (uint32_t)(h < 85 ? 0 : (h - 85) * 7 / 8) << 8;
    }
    if (S1_INI_SHOW == INI_SPARKLE) {
        h -= h / 5 + 6;
        if (h < 0) h = 0;
        if (!(ini_rand() % 28u)) h = 255;
        heat[i] = (uint8_t)h;
        v = (unsigned)h;
    } else if (S1_INI_SHOW == INI_PULSE) {               /* 2.6 seconds a breath */
        v = ini_wave(n * 13);
        v = 12 + v * v * 243 / 65025;
    } else if (S1_INI_SHOW == INI_CHASE) {               /* every sixth lamp, with a tail */
        unsigned d = (n / 2 + 6 - i % 6) % 6;
        v = d == 0 ? 255 : d == 1 ? 60 : 0;
    } else {
        v = ini_wave(n * 13 + i * 512 / INI_LAMPS);
        *one = 12 + v * v * 243 / 65025;
        return ini_hue((n * 21 + i * 1536 / INI_LAMPS) % 1536u);
    }
    *one = v;
    return ini_scale(S1_INI_SHOW_RGB, v);
}

/* the color from on its way to to, with left ticks to go, this one included */
static uint32_t ini_fade(uint32_t from, uint32_t to, int left)
{
    uint32_t out = 0;
    for (int sh = 0; sh < 24; sh += 8) {
        int a = from >> sh & 255, b = to >> sh & 255;
        out |= (uint32_t)(a + (b - a) / left) << sh;
    }
    return out;
}

static void ini_lights(void)
{
    static struct led_layer_s *layer;
    static int tried;
    static uint32_t next, part, step, from, want[INI_LAMPS], show[INI_LAMPS], was[INI_LAMPS];    /* show: on its way to want; was: what we asked for last */
    int left = INI_LED_SENDS;
    uint32_t now;
    if (ini_up == INI_SHUT) {
        if (!next) return;
        next = 0;                                        /* every one we took is the game's again */
        for (unsigned i = 0; i < INI_LAMPS; i++) {
            const struct light_entry *e = g_light(ini_lamps[i]);
            if (!INI_LIT(ini_lamps[i])) continue;
            for (int k = 0; k < (e->type == 2 ? 3 : 1); k++) g_alpha(e->leds[k], layer, 0);
        }
        memset(ini_lit, 0, sizeof ini_lit);
        SAY("%s: score feed: the lamps are the game's again", S1_SLUG);
        return;
    }
    if (!layer) {
        if (tried) return;
        tried = 1;
        layer = LAYER_ALLOC(INI_LAYER);
        if (!layer) { SAY("%s: score feed: the game has no light layer to spare, so no lights", S1_SLUG); return; }
        SAY("%s: score feed: %d lamps play while the players are asked", S1_SLUG, (int)INI_LAMPS);
    }
    now = (uint32_t)now_ms();
    if (next && (int32_t)(now - next) < 0) return;
    next = (now + INI_TICK_MS) | 1u;
    part += step ? S1_INI_SHOW_SPEED : 8;                /* in eighths of a step: 1 slowest, 8 normal, 16 fast */
    for (; part >= 8; part -= 8) {
        step++;
        for (unsigned i = 0; i < INI_LAMPS; i++) {
            const struct light_entry *e = g_light(ini_lamps[i]);
            unsigned one;
            uint32_t v;
            if (S1_INI_SHOW == INI_FIRE && ((i ^ step) & 1) && step > 1) continue;      /* half of them a step: flames are not in time */
            v = ini_effect(i, step, &one);
            want[i] = e && e->type == 2 ? v : one;
        }
    }
    for (unsigned i = 0; i < INI_LAMPS; i++) {           /* slower than normal, a lamp fades to where it is going: no jumps */
        int left = (int)(8 - part + S1_INI_SHOW_SPEED - 1) / S1_INI_SHOW_SPEED;
        if (S1_INI_SHOW == INI_FIRE && !((i ^ step) & 1)) left += 8 / S1_INI_SHOW_SPEED;       /* a flame has two steps for it */
        show[i] = S1_INI_SHOW_SPEED >= 8 || step == 1 ? want[i] : ini_fade(show[i], want[i], left);
    }
    for (unsigned n = 0; n < INI_LAMPS && left > 0; n++, from = (from + 1) % INI_LAMPS) {      /* on from the lamp the last tick ended at */
        const struct light_entry *e = g_light(ini_lamps[from]);
        int lit = INI_LIT(ini_lamps[from]);
        uint32_t v = show[from];
        if (!e || !e->leds || e->type < 1 || e->type > 4) continue;
        for (int k = 0; k < (e->type == 2 ? 3 : 1); k++) {
            int sh = e->type == 2 ? 16 - 8 * k : 0;
            if (lit && (v >> sh & 255) == (was[from] >> sh & 255)) continue;
            g_leda(e->leds[k], layer, (unsigned char)(v >> sh), 255, 0);
            left--;
        }
        was[from] = v;
        ini_lit[ini_lamps[from] >> 3] |= (uint8_t)(1u << (ini_lamps[from] & 7));
    }
}
#else
static void ini_lights(void) {}
#endif
