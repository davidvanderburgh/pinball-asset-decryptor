/* PAD-2645: tools/jjp_emu/jjp_initials.c with the real mode runtime (jjpmodes.c), around a fake game played by a script on
 * stdin, a line a step:
 *
 *   start            a new game                  left | right   a flipper's press
 *   players <n>      how many play               press | action Start, the Action button (said when the game gets it)
 *   score <p> <v>    a player's score            typed <p> <X>  the game's own high score entry took X
 *   attract          the game is over            entering <0|1> the game's own high score entry is up
 *   diag             the service menu            wait <ms>
 *   gameend <a,b..>  (H_STOCK) the game's HighScoreToDate::game_end, a player's name each for its own name page;
 *                    a player with + before the name also has a high score of the game's
 *
 *   ours <name>      whether that is the name of a playfield lamp of ours       lamps   (H_STOCK) what each lamp shows
 *
 * PAD-2816, H_STOCK: the game has music rules and lamps too. SONG is said when the song that plays changes.
 *
 * The posts go to the listener in <folder>/scorefeed.cfg. The two waits are short, to test what no answer does. */
#define INI_ASK_MS  1500L
#define INI_TYPE_MS 1500L
#include "../tools/jjp_emu/jjpmodes.c"
#include <stddef.h>

static volatile int h_l, h_r, h_state = 2, h_entering, h_players = 1;
static long long h_score[5];
int left_down(void) __asm__("_Z28jjpe_is_left_flipper_pressedv");
int left_down(void) { return h_l; }
int right_down(void) __asm__("_Z29jjpe_is_right_flipper_pressedv");
int right_down(void) { return h_r; }
int state_now(void) __asm__("_Z14jjpe_state_getv");
int state_now(void) { return h_state; }
int entering(void) __asm__("_Z26jjpe_enter_initials_activev");
int entering(void) { return h_entering || h_state == 10; }     /* 10: the game's own name page */
static long long f_score(int p) { return p >= 1 && p <= 4 ? h_score[p] : 0; }
static int f_players(void) { return h_players; }
static int f_up(void) { return 1; }
static void b_start(unsigned a) { (void)a; lg("the game got Start"); }
static void b_action(unsigned a) { (void)a; lg("the game got Action"); }
struct sw { void *a, *b; void (*fire)(unsigned); } dswitch_start = { 0, 0, b_start }, dswitch_action_button = { 0, 0, b_action };

#ifdef H_STOCK                          /* a title with the game's own high score list */
hs_node *h_list __asm__("_ZN15HighScoreToDate9hstd_listE");
void h_sleep(unsigned t) __asm__("_Z10proc_sleepj");
void h_sleep(unsigned t) { usleep(t * 8000); }
/* its music: a list of rules, the first with an answer says what plays. A name page's song differs by the band song, as on
 * Elton John (H_SONG) */
static void song_names(void) {}
static void song_names_b(void) {}
static void song_end(void) {}
static int rule_shy(void (**out)(void)) { (void)out; return entering() && getenv("H_SHY") ? -1 : 0; }
static int rule_names(void (**out)(void)) { if (!entering()) return 0; *out = getenv("H_SONG") ? song_names_b : song_names; return 1; }
static int rule_end(void (**out)(void)) { *out = song_end; return 1; }
static upd_desc_t h_rd[3] = { { rule_shy, "shy" }, { rule_names, "names" }, { rule_end, "end" } };
static upd_node_t h_rn[3] = { { 1, 0, &h_rd[0], 0, &h_rn[1] }, { 2, 0, &h_rd[1], 0, &h_rn[2] }, { 3, 0, &h_rd[2], 0, 0 } };
struct { void *first; int magic; } h_rules __asm__("_ZN6UpdateI14UpdateBGMusic_PPFvvEE4listE") = { h_rn, 0x45 };
void h_update_music(void) __asm__("_Z12update_musicv");
void h_update_music(void)
{
    static void (*now)(void);
    void (*want)(void) = NULL;
    int a = 0;
    for (upd_node_t *u = h_rules.first; u && !a; u = u->next) a = ((int (*)(void (**)(void)))u->desc->fn)(&want);
    if (a < 0 || want == now) return;
    now = want;
    lg("SONG %s", now == song_names ? "names" : now == song_names_b ? "names of the other band song" : now == song_end ? "end" : "?");
}
static void h_goto(int s) { h_state = s; h_update_music(); }

/* its lamps */
typedef struct { void **vt; char a[0x30]; unsigned kind; char b[12]; unsigned channel; int shows; } h_lamp;
void *h_lamp_vt[4] __asm__("_ZTV4Lamp");
#define L(n, kind, ch) h_lamp n = { h_lamp_vt + 2, "", kind, "", ch, -1 };
#define LAMPS L(lp_arrow, 7, 1) L(lp_arrow_w, 8, 2) L(lp_gi_left, 8, 3) L(lp_gobstopper, 7, 4) L(lp_shot_1, 7, 5) L(lp_shot_2, 7, 6) \
    L(lp_start_song, 1, 7) L(lp_other_model, 7, 0) L(lp_fl_pops, 8, 8) L(lp_start_button, 1, 9) L(lp_cab_left, 7, 10) L(lp_topper_star, 7, 11)
LAMPS
#undef L
#define L(n, kind, ch) { #n, &n },
static struct { const char *name; h_lamp *l; } h_lamps[] = { LAMPS };
_Static_assert(offsetof(h_lamp, kind) == INI_KIND_OFF && offsetof(h_lamp, channel) == LAMP_CHANNEL_OFF, "a Lamp's fields");
static char *h_lb;
void h_lb_new(void *lb, int prio, void *render, const char *name, int flag) __asm__("_ZN10LampBufferC1EiPFvPS_EPKc9lb_flag_t");
void h_lb_new(void *lb, int prio, void *render, const char *name, int flag) { (void)prio; (void)render; (void)name; (void)flag; h_lb = lb; }
void h_set(h_lamp *l, void *lb, unsigned char red, unsigned char g, unsigned char bl, unsigned char a) __asm__("_ZN4Lamp3setER10LampBufferhhhh");
void h_set(h_lamp *l, void *lb, unsigned char red, unsigned char g, unsigned char bl, unsigned char a) { (void)lb; (void)a; l->shows = red << 16 | g << 8 | bl; }
void h_clear(h_lamp *l, void *lb) __asm__("_ZN4Lamp11transparentER10LampBuffer");
void h_clear(h_lamp *l, void *lb) { (void)lb; l->shows = -1; }

static char h_names[100];
static volatile int h_ending, h_asking;
static int h_high;                      /* the players with a high score of the game's: a bit each */
typedef struct { void **vt; } h_tab;
#define VT(n, i, type) ((type)((*(void ***)(n)->obj)[i]))
static void *h_end(void *x)             /* what the game does, read from Guns N' Roses 03.03 */
{
    char *name[5] = { 0 }, *at = h_names;
    for (int p = 1; p <= 4 && at; p++) name[p] = strsep(&at, ",");
    h_goto(13);
    h_asking = 1;                       /* the game's procs take turns: its hooks wait while this one works */
    for (hs_node *n = h_list; n; n = n->next)
        if (VT(n, 3, unsigned char (*)(void *))(n->obj)) VT(n, 4, void (*)(void *, const char *))(n->obj, "JJP");
    h_asking = 0;
    for (int p = 1; p <= h_players; p++) {
        int wins = h_high >> p & 1;
        if (wins) lg("PAGE %d GRAND CHAMPION", p);
        for (hs_node *n = h_list; n; n = n->next) {
            int i = VT(n, 3, unsigned char (*)(void *))(n->obj) ? VT(n, 5, int (*)(void *, int))(n->obj, p) : -1;
            if (i < 0) continue;
            wins++;
            lg("PAGE %d %s %llu", p, VT(n, 10, const char *(*)(void *, int))(n->obj, i), VT(n, 11, unsigned long long (*)(void *, int))(n->obj, i));
        }
        if (!wins) continue;
        h_goto(10);
        lg("NAME %d", p);
        usleep(100000);
        for (hs_node *n = h_list; n; n = n->next)
            if (VT(n, 5, int (*)(void *, int))(n->obj, p) >= 0) VT(n, 6, void (*)(void *, int, const char *))(n->obj, p, name[p] ? name[p] : "");
        h_goto(13);
        usleep(60000);
    }
    lg("the game's end is over");
    h_ending = 0;
    return x;
}
int h_game_end(void) __asm__("_ZN15HighScoreToDate8game_endEv");
int h_game_end(void) { return 0; }
#endif

static void *h_frames(void *x)
{
    int was = 0;
    for (;; usleep(8000)) {
#ifdef H_STOCK
        if (!h_asking) hk_ini_song(NULL);
#endif
        pthread_mutex_lock(&mu);
        int up = ini_frame() ? ini.up * 10 + ini.player : 0;
        ini_lights();
        pthread_mutex_unlock(&mu);
        if (up != was) lg("SCREEN %s %d", (const char *[]){ "off", "ask", "type", "sent" }[up / 10], up % 10);
        was = up;
    }
    return x;
}

int main(int argc, char **argv)
{
    if (argc < 2) return 2;
    pthread_t t;
    char line[200], w[32];
    snprintf(moddir, sizeof moddir, "%s", argv[1]);
    load_modes();
    if (!feed_load(moddir)) return 3;
    feed_score_get = f_score; feed_player_up = f_up; feed_num_players = f_players; feed_state_get = state_now;
    pthread_create(&t, NULL, feed_thread, NULL);
    feed.armed = 1;
    ini_rows();
    for (int i = 0; i < ncc; i++) lg("ROW %s | %s | %s", cc_rows[i].key, cc_rows[i].label, cc_rows[i].help);
    ini_install();
#ifdef H_STOCK
    if (ini_wants_lamps()) build_lamp_buffer();
    h_update_music();
#endif
    pthread_create(&t, NULL, h_frames, NULL);
    while (fgets(line, sizeof line, stdin)) {
        int a = 0; long long b = 0; char s[64] = "";
        *w = 0;
        sscanf(line, "%31s %d %lld", w, &a, &b);
        sscanf(line, "%*s %*d %63[^\n]", s);
        if (!strcmp(w, "wait")) { usleep((unsigned)a * 1000); continue; }
        lg("> %.*s", (int)strcspn(line, "\n"), line);
        if (!strcmp(w, "left")) { h_l = 1; usleep(40000); h_l = 0; usleep(40000); }
        else if (!strcmp(w, "right")) { h_r = 1; usleep(40000); h_r = 0; usleep(40000); }
        else if (!strcmp(w, "press")) { dswitch_start.fire(1); usleep(40000); }
        else if (!strcmp(w, "action")) { dswitch_action_button.fire(1); usleep(40000); }
        else if (!strcmp(w, "start")) { memset(h_score, 0, sizeof h_score); h_players = 1; h_state = 5; feed_hk_game_start(NULL); feed_hk_ball_start(NULL); }
        else if (!strcmp(w, "players")) h_players = a;
        else if (!strcmp(w, "score")) h_score[a] = b;
        else if (!strcmp(w, "typed")) ini_typed(a, s);
        else if (!strcmp(w, "entering")) h_entering = a;
        else if (!strcmp(w, "state")) h_state = a;
        else if (!strcmp(w, "diag")) feed_hk_diag(NULL);
        else if (!strcmp(w, "ours")) { sscanf(line, "%*s %63s", s); lg("OURS %s %d", s, ini_lamp_ours(s)); }
#ifdef H_STOCK
        else if (!strcmp(w, "lamps")) {
            pthread_mutex_lock(&mu);
            for (unsigned i = 0; i < sizeof h_lamps / sizeof *h_lamps; i++) lg(h_lamps[i].l->shows < 0 ? "LAMP %s game" : "LAMP %s %06x", h_lamps[i].name, h_lamps[i].l->shows);
            lg("LAYER %d STATE %d", h_lb ? h_lb[0x2c] : 0, h_state);
            pthread_mutex_unlock(&mu);
        }
        else if (!strcmp(w, "gameend")) {
            char *q = line + 8, *o = h_names; int p = 1;
            h_high = 0;
            for (; *q && *q != '\n'; q++) { if (*q == '+') h_high |= 1 << p; else { if (*q == ',') p++; *o++ = *q; } }
            *o = 0; h_ending = 1;
            pthread_create(&t, NULL, h_end, NULL);
        }
        else if (!strcmp(w, "ended")) { for (int i = 0; h_ending && i < 1000; i++) usleep(8000); }
#endif
        else if (!strcmp(w, "attract")) { h_state = 2; feed_hk_attract(NULL); }
    }
    usleep(300000);                     /* the last posts */
    return 0;
}
