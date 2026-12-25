/* padrules_s1.h - custom-mode rules (tools/padvm/padrules.h, PAD-2162) inside a Stern Spike 1 game program.
 *
 * Included by padvm_s1.c. With S1_RULES 0 every hook below is an empty stub and the program is the video mode alone.
 * With S1_RULES 1 the modes (padrules_data.h, written by core/padrules.py) run on the game's own calls:
 *
 *   switches   each closing edge in sys_node_board_device_switch_update_inputs, id node * 64 + index
 *   events     sys_game_do_ball_start / endball / tilt processing (s1grow turns those calls into ours), and the
 *              game's start and end, which padvm_s1.c already hooks
 *   lamps      a LED layer of our own (sys_led_layer_alloc, priority 250: under the tilt warning's 251); a lamp a mode
 *              owns gets alpha 255 there, handed back with alpha 0. Lamp id = the light table's index: its entry
 *              (sys_light_table_get_entry) names one LED (types 1, 3, 4) or an RGB three (type 2).
 *   coils      sys_coil_fire_immediate(coil, ms, 0, 0, 0, 1); holds sys_coil_on / sys_coil_off
 *   sounds     sys_sound_effect_request(index)
 *   ball save  sys_ball_save_start_ball_save(1, 1, seconds * 62, 218), as the game's own; S1_BALL_SAVE 0 where the
 *              title has no such call (WWE LE)
 *   the panel  the mode's title, points and seconds drawn as dots over the game's own frame on the DMD
 *   the page   the operator's handicaps, difficulty and co-op play, in attract (s1_page.h)
 *
 * Switch edges and events arrive on the game's threads; they are queued (one ring a producer) and run on the display
 * thread with the clock, so the rules never run on two threads at once.
 */
#ifndef PADRULES_S1_H
#define PADRULES_S1_H

#if S1_RULES

#define PR_SNPRINTF g_snprintf

struct led_layer_s;
struct light_entry { const uint16_t *leds; uint8_t type; };
#if S1_LED4              /* Ghostbusters LE: the layer's render callback takes 3 arguments and there is no 5th */
extern struct led_layer_s *g_layer_alloc4(unsigned short s, unsigned char prio, unsigned x, void *cb)
    __asm__("_Z19sys_led_layer_allocthjPFvP17led_render_data_sPK11led_layer_sxE");
#define LAYER_ALLOC(prio) g_layer_alloc4(0, (prio), 0, 0)
#else
extern struct led_layer_s *g_layer_alloc(unsigned short s, unsigned char prio, unsigned x, void *cb, unsigned y)
    __asm__("_Z19sys_led_layer_allocthjPFvjEj");
#define LAYER_ALLOC(prio) g_layer_alloc(0, (prio), 0, 0, 0)
#endif
extern void g_leda(unsigned short led, struct led_layer_s *l, unsigned char level, unsigned char alpha, unsigned char x)
    __asm__("_Z24sys_led_set_leda_requesttP11led_layer_shhh");
extern void g_alpha(unsigned short led, struct led_layer_s *l, unsigned char alpha)
    __asm__("_Z25sys_led_set_alpha_requesttP11led_layer_sh");
extern const struct light_entry *g_light(unsigned char n) __asm__("_Z25sys_light_table_get_entryh");
extern unsigned g_fire(unsigned char coil, unsigned short ms, void *a, void *b, void *c, int d)
    __asm__("_Z23sys_coil_fire_immediatehtPFvPvEPFbP15coil_irq_data_sS_ES_b");
extern void g_coil_on(unsigned char coil) __asm__("_Z11sys_coil_onh");
extern void g_coil_off(unsigned char coil) __asm__("_Z12sys_coil_offh");
extern void g_sound(unsigned short n) __asm__("_Z24sys_sound_effect_requestt");
extern unsigned char g_player_up(void) __asm__("_Z24sys_player_get_player_upv");
extern unsigned char g_players(void) __asm__("_Z28sys_player_get_total_playersv");
extern unsigned char g_balls_per_game(void) __asm__("_Z29sys_player_get_balls_per_gamev");
extern unsigned char g_balls_in_play(void) __asm__("_Z39sys_mbdev_get_last_stable_balls_in_playv");
#if S1_SCORE32
extern unsigned long g_score_get(void) __asm__("_Z29sys_score_get_player_up_scorev");
#else
extern unsigned long long g_score_get(void) __asm__("_Z29sys_score_get_player_up_scorev");
#endif
#if S1_BALL_SAVE
extern int g_ball_save(unsigned short a, unsigned short b, unsigned c, unsigned d)
    __asm__("_Z29sys_ball_save_start_ball_savettjj");
#endif
extern void g_ball_start(void) __asm__("_Z33sys_game_do_ball_start_processingv");
extern void g_endball(void) __asm__("_Z30sys_game_do_endball_processingv");
extern void g_tilt(void) __asm__("_Z27sys_tilt_do_tilt_processingv");

static struct led_layer_s *r_layer;
static int r_ready;

static uint32_t prh_ms(void) { return (uint32_t)now_ms(); }
static int prh_player(void) { int p = g_player_up(); return p >= 1 && p <= 4 ? p - 1 : 0; }
static int prh_players(void) { int n = g_players(); return n >= 1 && n <= 4 ? n : 1; }
static int prh_ball(void) { return in_game ? (int)g_ball() : 0; }
static int prh_balls(void) { return (int)g_balls_per_game(); }
static uint64_t prh_score(void) { return (uint64_t)g_score_get(); }
static void prh_award(uint32_t p) { g_score((unsigned long long)p); }
static void prh_lamp(int id, int on, uint32_t rgb)
{
    const struct light_entry *e;
    if (id <= 0 || id > 255) return;
    if (!r_layer) r_layer = LAYER_ALLOC(250);
    if (!r_layer) return;
    e = g_light((unsigned char)id);
    if (!e || !e->leds) return;
    if (e->type == 2) {
        for (int k = 0; k < 3; k++) {
            unsigned c = on > 0 ? (rgb >> (16 - 8 * k)) & 0xffu : 0;
            if (on < 0) g_alpha(e->leds[k], r_layer, 0);
            else g_leda(e->leds[k], r_layer, (unsigned char)c, 255, 0);
        }
    } else if (e->type == 1 || e->type == 3 || e->type == 4) {
        if (on < 0) g_alpha(e->leds[0], r_layer, 0);
        else g_leda(e->leds[0], r_layer, on > 0 ? 255 : 0, 255, 0);
    }
}
static void prh_coil(int id, int ms) { if (id > 0 && id <= 40) g_fire((unsigned char)id, (unsigned short)ms, 0, 0, 0, 1); }
static void prh_hold(int id, int on) { if (id > 0 && id <= 40) { if (on) g_coil_on((unsigned char)id); else g_coil_off((unsigned char)id); } }
static void prh_sound(int id) { if (id > 0) g_sound((unsigned short)id); }
static int prh_ball_save(int s)
{
#if S1_BALL_SAVE
    if (s <= 0) return 0;
    return g_ball_save(1, 1, (unsigned)s * 62u, 218u) != 0;
#else
    (void)s;
    return 0;
#endif
}
static int prh_busy(void) { return g_balls_in_play() > 1; }
static void prh_say(const char *l) { SAY("%s: %s", S1_SLUG, l); }

#define PR_HOST_LEVELS                          /* the settings page's values (s1_page.h) */
struct pr_lrow;
static const struct pr_lrow *prh_levels(int i);
static int prh_coop(void);
#include "padrules.h"
struct s1_page {
    uint8_t rows;                               /* S1P_HANDICAP | S1P_DIFFICULTY | S1P_COOP */
    int8_t start[6];                            /* what each row starts at: four handicaps, difficulty 0-4, co-op 0-2 */
    int16_t left, right;                        /* the flipper buttons' switches */
    uint32_t takes;                             /* bit i: mode i takes the levels (no use_handicap = no) */
};
#include "padrules_data.h"

/* ---- the queues: switch edges (the node bus's thread) and the game's events (its processes) ---- */
#define RQ 64
static volatile short rq_sw[RQ], rq_ev[RQ], rq_fl[RQ];
static volatile unsigned rq_sw_in, rq_sw_out, rq_ev_in, rq_ev_out, rq_fl_in, rq_fl_out;
enum { EV_GAME_START = 1, EV_BALL_START, EV_BALL_END, EV_TILT, EV_GAME_END };
static void rq_put(volatile short *q, volatile unsigned *in, volatile unsigned *out, int v)
{
    if (*in - *out >= RQ) return;              /* full: dropped (64 edges between two frames does not happen) */
    q[*in % RQ] = (short)v;
    *in = *in + 1;
}

static void s1r_event(int ev) { rq_put(rq_ev, &rq_ev_in, &rq_ev_out, ev); }

/* a node board's 8 switch bytes, before they replace the last ones: each switch just closed (active low) */
static void s1r_inputs(int node, const unsigned char *was, const unsigned char *now, int seen)
{
    if (!seen || node < 0 || node > 15) return;
    for (int i = 0; i < 64; i++) {
        unsigned bit = 1u << (i & 7);
        int id = node * 64 + i;
        if ((was[i >> 3] & bit) && !(now[i >> 3] & bit)) rq_put(rq_sw, &rq_sw_in, &rq_sw_out, id);
        if (((was[i >> 3] ^ now[i >> 3]) & bit) && (id == PR_PAGE.left || id == PR_PAGE.right))
            rq_put(rq_fl, &rq_fl_in, &rq_fl_out, (id == PR_PAGE.right ? 2 : 0) | (now[i >> 3] & bit ? 0 : 1));
    }
}

/* ---- the panel: the mode's words over the game's frame (shades 0-15, a byte a dot) ---- */
static const vmt_glyph R_LETTERS[] = {
    {'A',5,{0x0e,0x11,0x11,0x1f,0x11,0x11,0x11}}, {'B',5,{0x1e,0x11,0x11,0x1e,0x11,0x11,0x1e}},
    {'C',5,{0x0e,0x11,0x10,0x10,0x10,0x11,0x0e}}, {'D',5,{0x1e,0x11,0x11,0x11,0x11,0x11,0x1e}},
    {'E',5,{0x1f,0x10,0x10,0x1e,0x10,0x10,0x1f}}, {'F',5,{0x1f,0x10,0x10,0x1e,0x10,0x10,0x10}},
    {'G',5,{0x0e,0x11,0x10,0x17,0x11,0x11,0x0f}}, {'H',5,{0x11,0x11,0x11,0x1f,0x11,0x11,0x11}},
    {'I',3,{0x1c,0x08,0x08,0x08,0x08,0x08,0x1c}}, {'J',5,{0x07,0x02,0x02,0x02,0x02,0x12,0x0c}},
    {'K',5,{0x11,0x12,0x14,0x18,0x14,0x12,0x11}}, {'M',5,{0x11,0x1b,0x15,0x15,0x11,0x11,0x11}},
    {'N',5,{0x11,0x11,0x19,0x15,0x13,0x11,0x11}}, {'P',5,{0x1e,0x11,0x11,0x1e,0x10,0x10,0x10}},
    {'Q',5,{0x0e,0x11,0x11,0x11,0x15,0x12,0x0d}}, {'R',5,{0x1e,0x11,0x11,0x1e,0x14,0x12,0x11}},
    {'S',5,{0x0f,0x10,0x10,0x0e,0x01,0x01,0x1e}}, {'U',5,{0x11,0x11,0x11,0x11,0x11,0x11,0x0e}},
    {'V',5,{0x11,0x11,0x11,0x11,0x11,0x0a,0x04}}, {'W',5,{0x11,0x11,0x11,0x15,0x15,0x15,0x0a}},
    {'X',5,{0x11,0x11,0x0a,0x04,0x0a,0x11,0x11}}, {'Y',5,{0x11,0x11,0x11,0x0a,0x04,0x04,0x04}},
    {'Z',5,{0x1f,0x01,0x02,0x04,0x08,0x10,0x1f}}, {'!',1,{0x10,0x10,0x10,0x10,0x10,0x00,0x10}},
    {'\'',1,{0x10,0x10,0x00,0x00,0x00,0x00,0x00}}, {'.',1,{0x00,0x00,0x00,0x00,0x00,0x00,0x10}},
    {':',1,{0x00,0x10,0x00,0x00,0x00,0x10,0x00}}, {'+',3,{0x00,0x00,0x08,0x1c,0x08,0x00,0x00}},
    {'/',3,{0x04,0x04,0x08,0x08,0x08,0x10,0x10}}, {'&',5,{0x0c,0x12,0x14,0x08,0x15,0x12,0x0d}},
};
static const vmt_glyph *r_glyph(char c)
{
    if (c >= 'a' && c <= 'z') c = (char)(c - 32);
    for (unsigned i = 0; i < sizeof R_LETTERS / sizeof R_LETTERS[0]; i++) if (R_LETTERS[i].c == c) return &R_LETTERS[i];
    return vmt_glyph_of(c);
}
static int r_width(const char *s, int k)
{
    int w = 0;
    for (; *s; s++) w += (r_glyph(*s)->w + 1) * k;
    return w ? w - k : 0;
}
static void r_words(uint8_t *sh, const char *s, int x, int y, int k, int shade)
{
    for (; *s; s++) {
        const vmt_glyph *g = r_glyph(*s);
        for (int r = 0; r < VMT_GH; r++)
            for (int c = 0; c < g->w; c++)
                if (g->row[r] & (0x10 >> c))
                    for (int j = 0; j < k; j++)
                        for (int i = 0; i < k; i++) {
                            int X = x + c * k + i, Y = y + r * k + j;
                            if (X >= 0 && X < VMD_W && Y >= 0 && Y < VMD_H) sh[Y * VMD_W + X] = (uint8_t)shade;
                        }
        x += (g->w + 1) * k;
    }
}
static void r_box(uint8_t *sh, int y0, int y1, int shade)
{
    for (int y = y0; y < y1; y++) for (int x = 0; x < VMD_W; x++) sh[y * VMD_W + x] = (uint8_t)shade;
}

#include "s1_page.h"

/* while the settings page is open its two buttons read open to the game: 1 when copy takes b's place */
static int s1r_keeps(int node, const unsigned char *b, unsigned char *copy)
{
    int id[2] = {PR_PAGE.left, PR_PAGE.right}, any = 0;
    if (!P1.open) return 0;
    for (int k = 0; k < 2; k++) any |= id[k] >= 0 && id[k] >> 6 == node;
    if (!any) return 0;
    memcpy(copy, b, 8);
    for (int k = 0; k < 2; k++)
        if (id[k] >= 0 && id[k] >> 6 == node) copy[(id[k] & 63) >> 3] |= (unsigned char)(1u << (id[k] & 7));
    return 1;
}

/* the panel over sh, when a mode runs and shows one: 1 when it drew */
static int s1r_panel(uint8_t *sh)
{
    const char *title = 0;
    uint32_t total = 0;
    int left = -1, at;
    char pts[32], secs[12], t[24];
    if (!r_ready) return 0;
    if (!pr_active()) return 0;
    at = pr_panel(&title, &total, &left);
    if (at == PR_PANEL_NONE || !title) return 0;
    vmt_points((long long)total, pts, sizeof pts);
    secs[0] = 0;
    if (left >= 0) g_snprintf(secs, sizeof secs, "%d", left);
    g_snprintf(t, sizeof t, "%s", title);
    for (int n = 0; t[0] && r_width(t, 1) > VMD_W - 2; ) { n = 0; while (t[n]) n++; t[n - 1] = 0; }
    if (at == PR_PANEL_MIDDLE) {                       /* the whole panel: the title, the points big, the seconds */
        r_box(sh, 0, VMD_H, 0);
        r_words(sh, t, (VMD_W - r_width(t, 1)) / 2, 1, 1, 15);
        int k = r_width(pts, 2) <= VMD_W - 20 ? 2 : 1;
        r_words(sh, pts, (VMD_W - r_width(pts, k)) / 2, k == 2 ? 10 : 13, k, 15);
        if (secs[0]) r_words(sh, secs, VMD_W - 1 - r_width(secs, 1), 24, 1, 10);
    } else {                                           /* a band of 9 rows at the top or the bottom */
        int y = at == PR_PANEL_TOP ? 0 : VMD_H - 9;
        r_box(sh, y, y + 9, 0);
        r_words(sh, t, 1, y + 1, 1, 15);
        int w = r_width(pts, 1), sx = secs[0] ? VMD_W - 1 - r_width(secs, 1) : VMD_W;
        r_words(sh, pts, sx - 4 - w, y + 1, 1, 12);
        if (secs[0]) r_words(sh, secs, sx, y + 1, 1, 9);
    }
    return 1;
}

/* the settings page: its buttons, its clock, and its picture in sh; 1 when it is open. Called as the display thread sends
 * a frame to the panel, 60 times a second. s1r_frame below runs only when the game draws a new picture, and a still
 * attract scene goes 10 seconds without one. */
static int s1r_page(uint8_t *sh)
{
    if (!r_ready || !PR_PAGE.rows) return 0;
    while (rq_fl_out != rq_fl_in) {
        int v = rq_fl[rq_fl_out % RQ];
        rq_fl_out = rq_fl_out + 1;
        s1p_button(v >> 1, v & 1);
    }
    s1p_tick(in_game || playing);
    return s1p_draw(sh);
}

/* the game drawing a new picture: the queues, then the clock */
static void s1r_frame(void)
{
    int v;
    if (!r_ready) {
        s1p_init();
        pr_init(&PR_DATA);
        r_ready = 1;
        SAY("%s: %d custom modes ready in the game program (Spike 1)", S1_SLUG, PR_DATA.count);
    }
    while (rq_ev_out != rq_ev_in) {
        v = rq_ev[rq_ev_out % RQ];
        rq_ev_out = rq_ev_out + 1;
        if (v == EV_GAME_START) { s1p_game_start(); pr_game_start(); }
        else if (v == EV_BALL_START) pr_ball_start();
        else if (v == EV_BALL_END) pr_ball_end();
        else if (v == EV_TILT) pr_tilt();
        else if (v == EV_GAME_END) pr_game_end();
    }
    while (rq_sw_out != rq_sw_in) {
        v = rq_sw[rq_sw_out % RQ];
        rq_sw_out = rq_sw_out + 1;
        pr_switch(v);
    }
    pr_tick();
}

/* the game's ball start, end ball and tilt, turned into calls of ours (s1grow) */
void pad_ball_start(void) { g_ball_start(); s1r_event(EV_BALL_START); }
void pad_endball(void) { s1r_event(EV_BALL_END); g_endball(); }
void pad_tilt(void) { s1r_event(EV_TILT); g_tilt(); }

#else  /* the video mode alone */
static void s1r_event(int ev) { (void)ev; }
static void s1r_inputs(int node, const unsigned char *was, const unsigned char *now, int seen)
{ (void)node; (void)was; (void)now; (void)seen; }
static int s1r_keeps(int node, const unsigned char *b, unsigned char *copy) { (void)node; (void)b; (void)copy; return 0; }
static int s1r_panel(uint8_t *sh) { (void)sh; return 0; }
static int s1r_page(uint8_t *sh) { (void)sh; return 0; }
static void s1r_frame(void) {}
#define EV_GAME_START 1
#define EV_GAME_END 5
#endif

#endif
