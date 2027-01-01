/* pbmodes.h - custom rule modes inside a Pinball Brothers game (PAD-2032, PAD-2034): the JJP / Spooky `.mode` files,
 * run by padvm_pbio.c's preload in both of the machine's programs. docs/plans/pb_custom_modes.md has the whole design.
 *
 *   THE MODES. $PADVM_DIR/padmodes.cfg, written by the app (tools/pb_modes/mkpbmodes.py) from a mode folder and the
 *   title's port report: plain numbers - switch, lamp, coil and sound numbers, and where the game keeps the calls and
 *   values the modes use. Those places are good for one program only: the file names its size and FNV-1a 64 hash,
 *   and a game program that is not that one runs no modes at all (it says so in padvm.log).
 *   IN PINPROG: THE RULES. Every switch change the board reports (the I/O boards' 0x54 0x31 <sw> <0|1> frame, or a
 *   FAST Neuron's -L:/L: line) goes into a small queue; every FreeWPC task sleeps through pth_nap, and there, between
 *   two of the game's own tasks, the queue is played through the modes. A mode is started by its start switches,
 *   events, score, combo or the end of one of the game's own modes (start_after: its timed modes and multiballs, read
 *   from their own objects), scores its shots through the game's own score_long_unmultiplied (BCD, no multipliers),
 *   plays the game's own sounds with sound_send, fires coils with sol_request_async (the call that does not sleep)
 *   and flashes lamps with lamp_set_mode, in a colour of its own (lamp_color_data), giving each lamp its own mode and
 *   colour back at the end. PAD-2034: its balls come from the game's own set_ball_count (a multiball, add_ball) and
 *   ballsave_add_time (ball_save, the multiball's save); a coil is held with pinio_sol_start_general's hold and let
 *   go with pinio_sol_stop; its own sound files play on a mixer channel added past the game's (SDL2_mixer), its music
 *   in the game's music's place (music_disable while it plays, music_enable after). A mode `inside` another runs
 *   beside it and ends with it. A mode ends on time, on completion, with one ball left after its multiball, at the
 *   end of the ball (the bonus, a tilt, the next player or ball) and at game over.
 *   IN VIDPROG: THE SCREEN. The newest running mode's title, points and seconds left are in a second shared file
 *   ($PADVM_DIR/padmodes.shared); each SDL_RenderPresent of the main screen draws every running mode's video (the
 *   game's own GStreamer) and picture (SDL2_image), then the panel in a box with the game's own SDL2_ttf and one of
 *   its own fonts (fonts/<file>.ttf, beside vidprog), or the mode's font_title / font_value / font_timer.
 *   PAD-2136: ATTRACT ITEMS. The owner's pictures, clips and text cards (title.cfg attract_item), a round of them
 *   every attract_every seconds while the game is in attract, full screen on black. pinprog says in the shared file
 *   when the game is in attract (no game, none of our menus, no coin-door button for 10 minutes) and counts the
 *   presses of its buttons; vidprog plays the round and takes an item down on a press or as attract ends.
 */
#define PM_MAX 24
#define PM_SW 16
#define PM_LAMPS 24
#define PM_AFTER 16
#define PM_GM 48
#define PM_CALLS 64                      /* PAD-2038: the game's calls to its two mode starts */
#define PM_PATH 160
#define PM_BY 16                       /* PAD-2492: sounds of a music mode's */
#define PM_VEND_MAX 30.0               /* PAD-2492: the longest the clip after a mode stays up, seconds */
#include "../jjp_emu/padlayout.h"          /* PAD-2372: the practice menu's order, folders and names */
#include "lamp_map.h"                    /* PAD-2635: the project's own lamp colours */
#include "pbrules.h"                     /* PAD-2366: Spike 2's newer rules, what each means */
#define PM_MAGIC 0x504d4438u             /* "PMD8": PAD-2372's longer menu lines (PMD7: PAD-2134's music mode rows (PMD6: PAD-2137's co-op box;
                                            PMD5: PAD-2130's menu hint; PMD4: PAD-2036's gauge and menu) */

#define WK_CARDS 4                                                /* PAD-2629: jjp_week.h, a card a mode board */
typedef struct {
    char title[48];
    char slug[48];                                                /* PAD-2240: its .mode file's name, for startn/endn */
    int inside;                                                   /* the mode it runs inside, -1 none */
    int start[PM_SW], nstart, start_count, reset_ball, once;      /* once: 0 no, 1 a ball, 2 a game */
    int start_on;                                                 /* PM_EV_* bits */
    long start_score;
    int combo[PM_SW], ncombo, combo_ms;
    uint32_t holds, minds;                                        /* PAD-2487: PH.name bits (pb_hold.h) */
    int yields;
    int after[PM_AFTER], nafter;                                  /* PM.gm indexes: the game's modes it starts after */
    int place[PM_AFTER], nplace;                                  /* PAD-2038: ... it starts in the place of */
    int pass_g;                                                   /* PAD-2038: the game's mode (g + 1) to start at its end */
    int shots[PM_SW], nshots;
    long points, complete_points;
    int seconds, complete;
    int snd[4];                                                   /* start, shot, complete, end: -1 none */
    char snd_file[4][PM_PATH];                                    /* or a sound file of its own */
    int snd_ch;                                                   /* 0 fanfare, 1 fx, 2 speech, 3 music */
    char music[PM_PATH], picture[PM_PATH], video[PM_PATH];
    int pic_at[4], vid_at[4], video_loop;                         /* x y w h, percent of the screen */
    char vend[PM_PATH];                                           /* PAD-2492: the clip after the mode has ended */
    int vend_at[4];                                               /* w 0: at vid_at */
    struct { int mode, which, snd; char file[PM_PATH]; void *chunk; } by[PM_BY];   /* PAD-2492: a sound of a music mode's */
    int music_blk;                                                /* PAD-2492: a block has set the music */
    int nby, by_now[5];                                           /* the ones of the music mode it started in, -1 none */
    int panel_at[4], txt_at[3][4];                                /* PAD-2367: the panel (% of the screen), its texts (% of the panel); w 0 unset */
    char font[3][PM_PATH];                                        /* title, value, timer: "" the panel's */
    int lamps[PM_LAMPS * 2], nlamps, lamp_mode, has_rgb;          /* the mode's own, then (PAD-2493) its lit shots from nl0 */
    uint32_t rgb;                                                 /* the game's 0x00RRGGBB, 0-15 each */
    /* PAD-2493: ends_on; light_shots: the lit shots' lamps, mode, colour and pattern; starts_on = select */
    int one_ball;                                                 /* carried over once: its multiball is behind it */
    int ends_kind, ends_ev, carried;                              /* PM_ENDS_*, PM_EV_* bits; carried: between two balls */
    int shl[PM_LAMPS], nshl, nl0, shot_mode, shot_has_rgb, shot_pat, shot_rate;
    uint32_t shot_rgb;
    int select, select_hold[PM_SW], nselect_hold;                 /* the switches a ball rests on while the list is up */
    char select_title[40];
    int coil[3];                                                  /* start, shot, complete: -1 none */
    int mb_balls, mb_save, mb_on[PM_SW], nmb_on;
    int mb_last, start_at[PM_SW], nstart_at;                      /* PAD-2367: multiball_until = last_ball; start_at */
    int hud;                                                      /* PAD-2367: the game's score stays in sight */
    int by_hand, hold0, heard0, duck0, heard, duck;               /* PAD-2367: auto_launch = no; hold_ball; game_sounds (PX_* bits, -1 as the game) and music_duck (percent, -1 the game's, -2 no say): the file's, this run's */
    int ab_times, ab[PM_SW], nab;
    int ball_save;
    int hc_off;                                                   /* PAD-2130: use_handicap = no */
    char name[64];                                                /* PAD-2293: the mode's own name (a board's), not its title */
    int run_up; double run_t0;                                    /* PAD-2293: who is playing this run, since when */
    int nonl;                                                     /* PAD-2137: online = <when> <count> <n> [switch] */
    struct { int when, n, sw; char count[24]; } onl[8];           /* when: 0 start, 1 shot, 2 won, 3 end; sw -1 any */
    int b_seconds, b_complete, b_ball_save, b_mb_save, b_start_count;   /* as the file gives them */
    int vid_out; long vid_score, vid_paid;                        /* PAD-2369: its video mode: 1 won, 0 lost, -1 neither */
    int hold_coil, hold_ms, hold_power, hold_on, hold_sw[PM_SW], nhold_sw;  /* hold_on: 0 shots, 1 start, 2 switches */
    int panel;                                                    /* 0 middle, 1 bottom, 2 top, 3 none */
    uint32_t col[4];                                              /* title, value, timer, box: RRGGBBAA, 0 default */
    char vmode[100];                                              /* PAD-2037: the video mode it plays, "" none */
    /* PAD-2367: start_all: the game's modes (PM.gm indexes), how many, who played which (a bit each, by side), its
       progress board and the setting rows it reads */
    int all[32], nall, all_need, all_due, all_lit;                /* all_due: earned, one of ours runs; all_lit: k + 1 */
    uint32_t all_got[4];
    struct pw_pic { int k, at[4]; char lit[PM_PATH], unlit[PM_PATH]; } *board;   /* k -1: progress_picture */
    int nboard, board_ms;
    double board_until;
    struct { int row; char key[24]; } set[32];
    int nset;
    int vkick_sw[4], vkick_coil[4], nvkick;                       /* a hole's switch -> the coil that kicks it out */
    int vhold;                                                    /* the switch its play held the ball on, -1 none */
    /* the state, per player up (1-4 -> 0-3) */
    int count[4], done_ball[4], done_game[4], score_seen[4], combo_pos[4];
    double combo_at[4];
    /* while it runs */
    int on, hits, clock, mb_phase, ab_used;                       /* mb_phase: 0 none, 1 waiting for multiball_on, 2 served */
    int mb_seen, mb_told;                                         /* PAD-2367: a second ball was in play; said how it goes on */
    int pend;                                                     /* PAD-2367: the side whose start waits for start_at, 0 none */
    char pend_why[80];
    long total;
    unsigned order;
    double t_end, mb_at, one_since, save_end, hold_end, save_t0;
    int save_pre, save_ours;                                      /* the game's ball save before ours, and what we added */
    int saved[PM_LAMPS * 2];
    uint32_t saved_rgb[PM_LAMPS * 2], saved_leff[PM_LAMPS * 2], saved_leff_rgb[PM_LAMPS * 2];
    void *chunk[4];
    struct pb_prog *b;                                            /* a Blocks mode's program (pbblocks.h), else 0 */
    pmr_t r;                                                      /* PAD-2366: the newer rules, and their counts */
    int has_prog;                                                 /* PAD-2036: its blocks set the panel's number */
    long long prog;
} pm_mode_t;

enum { PM_EV_BALL = 1, PM_EV_FIRST = 2, PM_EV_PLAYFIELD = 4 };       /* 8 and up: pbrules.h's PMR_EV_* */
enum { PM_ENDS_DRAIN, PM_ENDS_CLOCK, PM_ENDS_EVENT };               /* PAD-2493 */
enum { PM_SND_START, PM_SND_SHOT, PM_SND_COMPLETE, PM_SND_END, PM_BY_MUSIC };

typedef struct {
    uint32_t magic;
    volatile uint32_t seq;                 /* moves on every change */
    volatile int32_t on;                   /* 0 nothing, 1 running, 2 just ended (the result shown a moment) */
    volatile int32_t secs, panel, result;  /* result: 1 complete, 2 time up, 3 the ball ended */
    volatile int64_t value;
    char title[48];
    uint32_t col[4];
    volatile int32_t mode;                 /* the mode the panel shows */
    volatile uint32_t running;             /* a bit a running mode */
    volatile uint32_t runs[PM_MAX];        /* each mode's starts: a new one starts its video again */
    volatile int32_t vend_mode;            /* PAD-2492: the mode (+ 1) whose end clip plays, 0 none */
    volatile uint32_t vend_runs;
    volatile double vend_until;
    /* PAD-2035, a Blocks mode's: words (0), screen text (1), counters (2-4), an award and its line under (5, 6) */
    struct { char s[64]; uint32_t rgb; volatile int32_t mode; } line[8];     /* mode: the mode's index + 1, 0 none */
    char clip[PM_PATH];                    /* a clip over the whole screen */
    volatile int32_t clip_on, clip_loop;
    volatile uint32_t clip_seq;            /* moves on each start of one: it plays again from its start */
    /* PAD-2036: a Blocks mode's gauge of pips (gauge_mode: the mode's index + 1, 0 none) and its menu */
    volatile int32_t gauge_mode, gauge_count;
    volatile int64_t gauge_level;
    uint32_t gauge_rgb;
    struct { volatile int32_t on, sel, n, secs; uint32_t rgb; char title[48], item[12][40]; } menu;
    char menu_hint[64];                    /* PAD-2130: under the choices in place of the seconds, "" none */
    /* PAD-2137: the co-op box at the top: the team score at a ball's start, the result after the game */
    volatile int32_t co_on;
    char co_line[3][48];
    /* PAD-2136, after the rest (the same magic: both programs run the one preload, and pinprog zeroes the file) */
    volatile int32_t att_ok;               /* the game is in attract and attract items may show */
    volatile uint32_t att_press;           /* moves on each press of one of the game's buttons */
    /* PAD-2367, after the rest too: the help line of the settings page's row, "" none; the progress board up */
    char menu_help[64];
    volatile int32_t board;                /* the mode's index + 1, 0 none */
    volatile uint32_t board_got;           /* its start_all modes played, a bit each */
    /* PAD-2367, after the rest too: game types and their score tables (pbtypes.h). att_up is the screen program's */
    volatile int32_t att_up;               /* an attract item is up */
    volatile int32_t gt_menu;              /* the menu is the game types', in its own look */
    volatile int32_t gt_table, gt_lit, gt_nrow;   /* the table up + 1, the place just made (-1 none), its rows */
    struct { volatile int64_t v; char who[4]; } gt_row[10];
    volatile int32_t gt_ask;               /* a player types initials for this table + 1 */
    char gt_whose[48], gt_who[32];
    /* PAD-2467, after the rest too: whose turn it is, by name (pb_names.h): the player, 0 none; how much of it is there */
    volatile int32_t nm_player, nm_a;
    char nm_name[100];
    /* PAD-2466, after the rest too: a photo beside a high score (pb_photos.h): its number (0 none), its file, how much of
     * it is up (0 to 255); the screen program's: the screen's size, the number it has read and whether it could */
    volatile uint32_t ch_serial;
    volatile int32_t ch_a;
    char ch_file[64];
    volatile int32_t ch_w, ch_h, ch_ok;
    volatile uint32_t ch_got;
    /* PAD-2489, after the rest too: a callout's words (pbcaptions.h): what plays, since when (now_s) and how long */
    volatile int32_t cc_on, cc_ms, cc_look[4];                    /* the look: size, place, color, background */
    volatile uint32_t cc_serial;                                  /* moves on each callout */
    volatile double cc_t0;
    char cc_words[1000];
    /* PAD-2578, after the rest: when each of those words is said, ms after cc_t0 (cc_timed of them, 0: not known) */
    volatile int32_t cc_by_word, cc_timed;
    volatile uint32_t cc_due[200];                                /* cap_words.h CW_MAX */
    /* PAD-2580, after the rest too: the chat's vote (pb_chat.h): two of its panel, the one to show, whether it is up */
    char vote[2][512] __attribute__((aligned(8)));
    volatile int32_t vote_at, vote_up;
    /* PAD-2629, after the rest too: the challenge of the week's attract cards, their lines (none: 0) */
    volatile int32_t wk_n, wk_lines[WK_CARDS];
    char wk_line[WK_CARDS][4][64];
} pm_shared_t;

typedef struct { int kind; uintptr_t ops; int was, claimed; } pm_gm_t;  /* kind 't' timed mode, 'm' multiball;
                                                                          claimed: a mode starts in its place */

static struct {
    int on, fast, bps, files;
    pm_mode_t m[PM_MAX];
    int n;
    char font[200], dir[512];
    pm_gm_t gm[PM_GM];
    int ngm;
    /* the game's own, at this program's places */
    void (*score)(const uint8_t *);
    void (*sound)(unsigned);
    void (*sol)(unsigned);
    void (*lamp_set)(unsigned, unsigned);
    volatile uint8_t *in_game, *in_tilt, *in_bonus, *player_up, *players, *ball_up, *valid_playfield, *scores;
    volatile uint32_t *lamp_modes;
    /* PAD-2034, each 0 when the cfg has no place for it (that key then does nothing, and says so) */
    void (*ball_set)(unsigned);
    void (*save_add)(unsigned);
    unsigned char (*tm_running)(void *);
    uint8_t *ball_save_mode;
    volatile uint8_t *live_balls;
    int (*sol_general)(unsigned, unsigned, unsigned, unsigned, unsigned);
    int (*sol_stop)(unsigned);
    void (*music_off)(void), (*music_on)(void);
    volatile uint32_t *lamp_colors;
    volatile uint32_t *leff_modes, *leff_colors;                  /* a lamp a show owns lights from these */
    void (*leff_start)(unsigned), (*leff_stop)(unsigned);
    /* PAD-2038: the game's own starts of a timed mode and a multiball, and its calls to them */
    void (*tm_begin)(void *), (*mb_start)(void *);
    uintptr_t calls[PM_CALLS];
    int ncalls, hooked;
    /* the game as last seen */
    int last_in_game, last_tilt, last_bonus, last_up, last_ball, last_pf;
    pmr_ev_t ev;                                                  /* PAD-2366 */
    uintptr_t saved_call;                                         /* ... the game's call as it saves a ball */
    void (*saved_fn)(void);
    int want_saved;                                               /* PAD-2743: a block of the modes' needs it watched */
    volatile unsigned saved_n;                                    /* ... how often it did */
    int ball_pf;                                                  /* PAD-2133: this ball reached play (a valid playfield) */
    unsigned order;
    int music_of, our_ch;                  /* the mode whose music plays (-1 the game's); our mixer channel */
    double shown_until;
    pm_shared_t *sh;
} PM = {.music_of = -1, .our_ch = -1};
/* PAD-2138: accessibility, its state (the code is with the lamps below) */
#define AC_LAMPS 256
#define AC_WORDS 34
#define AC_SAY_MAX 64
#define AC_GAP 0.040                 /* between two words */
#define AC_HOLD 2.0                  /* the left flipper button held alone this long in attract says the scores */
static const char *const ac_word[AC_WORDS] = {"zero","one","two","three","four","five","six","seven","eight","nine","ten","eleven","twelve","thirteen","fourteen","fifteen","sixteen","seventeen","eighteen","nineteen","twenty","thirty","forty","fifty","sixty","seventy","eighty","ninety","hundred","thousand","million","billion","player","points"};
static const char *const ac_cvd_name[3] = {"Off", "Red-Green", "Blue-Yellow"};
static const char *const ac_cvd_key[3] = {"off", "red_green", "blue_yellow"};
static const char *const ac_spk_name[2] = {"Off", "On"};
static struct {
    int cvd_on, cvd, spk_on, spk, nl;                    /* the rows (title.cfg asked for them), their values; lamps */
    uint32_t shadow[2][AC_LAMPS], shown[2][AC_LAMPS];    /* lamp_colors, leff_colors: the game's colour, the one shown */
    unsigned char seen[2][AC_LAMPS], own[2][AC_LAMPS];   /* own: a mode, a block or a light show of ours holds it */
    int kept_logged;
    int remapped, logged, put_logged, said_cvd; time_t count_at;
    void *chunk[AC_WORDS];
    int words;                                           /* 1 every word's file loads, -1 not, 0 not tried */
    unsigned char q[AC_SAY_MAX];
    int n, i;
    double next_at, left_at;
    int left_said, said_up, said_ball, last_p;
    long last_score;
    double last_at;
    int (*playing)(int);
} AC = {.said_up = -1};
static void ac_set(int t, int l, uint32_t rgb, int own);          /* a lamp's colour, ours or (own 0) the game's */
static uint32_t ac_orig(int t, int l);
#define ac_put(t, l, rgb) ac_set(t, l, rgb, 0)
static int pl_rows(void);
static int pm_busy;                                               /* pm_tick is running */

/* the game's mode kind (t, m) at x: its PM.gm index, added when new; -1 none */
static int pm_gm_add(char kind, unsigned long x)
{
    if (kind != 't' && kind != 'm') return -1;
    int g = 0;
    while (g < PM.ngm && !(PM.gm[g].kind == kind && PM.gm[g].ops == x)) g++;
    if (g == PM.ngm) { if (PM.ngm >= PM_GM) return -1; PM.gm[PM.ngm].kind = kind; PM.gm[PM.ngm++].ops = x; }
    return g;
}
static void pm_place_hook(void);

/* PAD-2367: a picture of m's progress board: board <all index> <x y w h> <lit> <unlit|->, board_pic <x y w h> <file> */
static void pw_cfg(pm_mode_t *m, const char *v, int whole)
{
    struct pw_pic p, *nb;
    memset(&p, 0, sizeof p);
    p.k = -1;
    int n = whole ? sscanf(v, "%d %d %d %d %159s", &p.at[0], &p.at[1], &p.at[2], &p.at[3], p.lit) + 2
                  : sscanf(v, "%d %d %d %d %d %159s %159s", &p.k, &p.at[0], &p.at[1], &p.at[2], &p.at[3], p.lit, p.unlit);
    if (n != 7 || m->nboard >= 33 || !(nb = realloc(m->board, (m->nboard + 1) * sizeof p))) return;
    if (!strcmp(p.unlit, "-")) p.unlit[0] = 0;
    m->board = nb;
    m->board[m->nboard++] = p;
    if (!m->board_ms) m->board_ms = 5000;
}
static void pm_saved_hook(void);                                  /* PAD-2366 */

static int pb_cfg(pm_mode_t *m, const char *k, const char *v);
static void pl_load(void);                                       /* PAD-2130 */
static void pb_loaded(pm_mode_t *m);
static uintptr_t pb_bias;                                         /* PAD-2746: the game's, once it is loaded */

static volatile uint16_t pm_q[512];
static int pm_firing_sw = -1;          /* the switch a start rule fired on, as it fires (-1 none) */
static volatile unsigned pm_qh, pm_qt;

/* PAD-2130: the levels (title.cfg's, then the operator's page's) and the page, driven by the flipper buttons */
static struct {
    int hc_on, hc[4], df_on, df;                                  /* hc: -3..3 a player; df: 0 Very Easy .. 4 */
    int co_style, co;                                             /* PAD-2137: co_style 0 no row, 1 Co-op, 2 Teams
                                                                     (the default); co: 0 Off, 1 Co-op, 2 Teams */
    int sv_on, sv;                                                /* PAD-2133: the SAVED PROGRESS row (a mode keeps a
                                                                     saved variable); sv: 0 Keep, 1 Clear (the default) */
    int cp_on, cp, cp_game, cp_held;                              /* PAD-2131: the PROLONGED COMPETITION row; cp: 0 Off
                                                                     (the default), 1 On; cp_game: this game is one */
    volatile uint8_t *cp_flag;                                    /* the game's own tournament_mode_enabled */
    int ip_on, ip, ip_held;                                       /* PAD-2164: the INACTIVITY PAUSES TIMERS row; ip: 0
                                                                     Off, 1 On (the default); ip_held: our count is in */
    volatile uint8_t *ip_lock;                                    /* the game's own timer_lock_count */
    uint8_t ip_skip[256];                                         /* switches that are not play (trough, buttons ...) */
    double ip_last;                                               /* the last playfield switch */
    int btn[2];                                                   /* the left and right buttons' switches */
    volatile uint8_t down[256];                                   /* each switch made now (the board's read) */
    volatile uint8_t told[256];                                   /* PAD-2691: the board has said how it stands */
    int open, opening, chord, row, was[2], secs;
    double held_at, last;
    char path[720];
} PL = {.df = 2, .sv = 1, .ip = 1, .btn = {-1, -1}};
static void pl_cp_find(const uint8_t *b, uint32_t n, uintptr_t bias);   /* PAD-2131 */

/* PAD-2137: co-op and teams. The operator's Co-op Play (PL.co), latched at a game's start: 1 every player plays for one
 * side, 2 players 1 and 3 against 2 and 4. The modes' progress is the side's (co_side), start_score its total. */
static struct {
    int game, players;                                            /* game: PL.co at this game's start */
    long long sc[5];                                              /* each player's score, as last seen in the game */
    long long rec[5];                                             /* the co-op records, by team size (2-4) */
    int rec_read;
    double until;                                                 /* the co-op box goes at */
} CO;
#define PADCARDS_SAY say
#define PADCARDS_GAME CO.game
#include "../jjp_emu/padcards.h"                                  /* PAD-2496: awards and characters */

/* PAD-2132: practice mode (title.cfg practice = on; core/practice.py has the numbers). In attract both flipper
 * buttons held 1.5 s open the practice menu: NORMAL GAME, each of our modes, then each of the game's own (prgame).
 * Start with a practice line picked plays a practice game: each player's ball is their last, the pick starts when the
 * ball reaches play, it ends, the flippers go off and the ball drains; the score is held at 0 (no high scores) and the
 * score feed does not post it. */
#define PR_SAVE_STEP 5
#define PR_SAVE_TOP 60
#define PR_SAVE_MOST 120                                          /* core/practice.py SAVE_MOST */
#define PR_QUIT_STEP 5
#define PR_QUIT_TOP 120
#define PR_QUIT_DEFAULT 15
#define PR_END_QUIET 1.5                                          /* END_QUIET_MS: the mode over, then the flippers go off */
#define PR_HOLD 1.5                                               /* both flippers this long in attract: the menu */
#define PR_GAMES 96
#define PR_LINES (9 + PM_MAX + PR_GAMES)                          /* 9: the most game types (PAD-2367) */
static struct {
    int on;                                                       /* title.cfg: the practice rows and the menu */
    int en, save, quit;                                           /* the operator's rows: Practice Mode, its ball save
                                                                     and auto quit (s, 0 Off) */
    struct { int kind; uintptr_t ops; char name[32]; } g[PR_GAMES];   /* the game's own modes (prgame) */
    int ng;
    struct { int pm, g, type; char name[32]; } line[PR_LINES];   /* the menu after NORMAL GAME: the game types (type:
                                                                     its number + 1), our modes, then the game's */
    int nl;
    int open, opening, sel, was[2], secs, chord;                  /* the menu: sel a line of the page up (padlayout.h) */
    double held_at, last, again_at;
    int gb_was;                                                   /* balls per game before a practice game, -1 none */
    int game, again;                                              /* this game's line + 1 (0: not a practice game) */
    int whole;                                                    /* PAD-2367: ... which is a game type with game_over:
                                                                     played by practice's rules, but a real game */
    int player, started, seen, finished;                          /* the practice ball now: whose, its mode */
    double ball_at, flip_at, end_at;
    unsigned zero;                                                /* players whose practice is over: score held at 0 */
} PR = {.en = 1, .quit = PR_QUIT_DEFAULT};
static void (*pr_flip_off)(void);
static volatile uint8_t *pr_game_balls, *pr_extra_balls;
static int pb_vote_lamps;                                         /* PAD-2580 */

/* PAD-2367: the modes' own rows of the settings page (their setting lines, JJP's PAD-2019): cfg lines
   setrow <id>|<default>|<numeric>|<value,value...>|<label>|<help>, saved as "set.<id> = <place>" */
static int pw_count(const pm_mode_t *m, int up);
typedef struct { char id[80], label[36], help[64], *val[64]; int n, i, num; } ms_row_t;
static struct { ms_row_t *r; int n; } MS;

static void ms_cfg(const char *v)
{
    char *s = strdup(v), *f[6], *p = s, *t;
    ms_row_t *nr;
    int k = 0;
    if (!s) return;
    for (; k < 5 && (f[k] = p) && (p = strchr(p, '|')); k++) *p++ = 0;
    if (k < 5 || !(nr = realloc(MS.r, (MS.n + 1) * sizeof *MS.r))) { free(s); return; }
    f[5] = p;
    MS.r = nr;
    ms_row_t *r = &MS.r[MS.n];
    memset(r, 0, sizeof *r);
    snprintf(r->id, sizeof r->id, "%s", f[0]);
    snprintf(r->label, sizeof r->label, "%s", f[4]);
    snprintf(r->help, sizeof r->help, "%s", f[5]);
    for (t = f[3]; t && r->n < 64;) { r->val[r->n++] = t; if ((t = strchr(t, ','))) *t++ = 0; }   /* s stays: the values */
    r->i = atoi(f[1]) >= 0 && atoi(f[1]) < r->n ? atoi(f[1]) : 0;
    r->num = atoi(f[2]) == 1;
    MS.n++;
}

/* a line of pad_settings.cfg -> 1 it was one of these rows' */
static int ms_load(const char *ln)
{
    const char *eq = strrchr(ln, '=');
    if (strncmp(ln, "set.", 4) || !eq) return 0;
    int len = (int)(eq - ln) - 4, v = atoi(eq + 1);
    while (len > 0 && ln[4 + len - 1] == ' ') len--;
    for (int i = 0; i < MS.n; i++)
        if ((int)strlen(MS.r[i].id) == len && !strncmp(MS.r[i].id, ln + 4, len) && v >= 0 && v < MS.r[i].n) MS.r[i].i = v;
    return 1;
}

/* what mode m reads for its row key: a number row's number, else the choice's place (0 the first) */
static int ms_value(const pm_mode_t *m, const char *key)
{
    for (int k = 0; k < m->nset; k++)
        if (!strcmp(m->set[k].key, key) && m->set[k].row >= 0 && m->set[k].row < MS.n) {
            ms_row_t *r = &MS.r[m->set[k].row];
            return r->num ? atoi(r->val[r->i]) : r->i;
        }
    return 0;
}

static int co_side(int up)
{
    if (!CO.game || up < 1 || up > 4) return up;
    return CO.game == 1 ? 1 : ((up - 1) & 1) + 1;
}

/* PAD-2136: the owner's attract items (title.cfg attract_item, attract_every), as mkpbmodes.py writes them:
   attract_item pic|clip|text <seconds, 0 = its own> <file | line|line> */
#define PA_MAX 16
#define PA_LINES 6
#define PA_AWAY 600                                               /* s with none after a coin-door button */
struct pa_item { int kind; char file[PM_PATH]; char text[PA_LINES][64]; int nlines, ms; };  /* 0 pic, 1 clip, 2 text */
static struct {
    struct pa_item it[PA_MAX + WK_CARDS];                          /* PAD-2629: the week's cards after the owner's items */
    int week;                                                     /* pinprog: a weekly mode board is on */
    int n, every, btn[24], nbtn, svc[8], nsvc;
    char font[PM_PATH];
    uint32_t rgb;
    volatile unsigned press, svc_press;                           /* pinprog: from pm_edge */
    unsigned svc_seen;
    double away_until;
    int why;                                                      /* pinprog: why none may show, 0 in attract */
    int cur, was_ok, bad, clip_over;                              /* vidprog: the item up, -1 none */
    unsigned press_seen;
    uint32_t seq;
    double next_at, until;
} PA = {.every = 60, .cur = -1, .why = -1};

static void pa_cfg(const char *v)
{
    if (PA.n >= PA_MAX) { say("modes: more than %d attract items; %s left out", PA_MAX, v); return; }
    char kind[8] = "";
    int secs = 0, off = 0;
    if (sscanf(v, "%7s %d %n", kind, &secs, &off) < 2 || !v[off]) return;
    struct pa_item *it = &PA.it[PA.n];
    memset(it, 0, sizeof *it);
    it->kind = !strcmp(kind, "clip") ? 1 : !strcmp(kind, "text") ? 2 : 0;
    it->ms = (secs > 0 ? secs : it->kind == 1 ? 0 : 6) * 1000;
    if (it->kind != 2) { snprintf(it->file, sizeof it->file, "%s", v + off); PA.n++; return; }
    for (const char *q = v + off; *q && it->nlines < PA_LINES; ) {
        const char *e = strchr(q, '|');
        size_t L = e ? (size_t)(e - q) : strlen(q);
        if (L >= sizeof it->text[0]) L = sizeof it->text[0] - 1;
        memcpy(it->text[it->nlines], q, L);
        it->text[it->nlines++][L] = 0;
        if (!e) break;
        q = e + 1;
    }
    if (it->nlines) PA.n++;
}

static void pbs_edge(int sw, int on);                            /* PAD-2134: pbsounds.h */
static volatile unsigned pbp_press;                               /* PAD-2466: switches made, ever */

/* a switch went made (on 1) or open: from the board's own read, any thread */
static int pm_hud_at[4];                                          /* PAD-2367: where the game keeps its score, % */
static void pm_edge(int sw, int on)
{
    pg_edge(sw, on);                                              /* PAD-2367 */
    if (sw >= 0 && sw < 256) PL.down[sw] = (uint8_t)(on ? 1 : 0), PL.told[sw] = 1;   /* PAD-2130: the page's held buttons */
    pbs_edge(sw, on);                                             /* PAD-2134: sounds on shots, attract flippers */
    if (on) pbp_press++;                                          /* PAD-2466: any switch takes a photo down */
    if (on && (PA.n || PA.week)) {                                /* PAD-2136: a press takes an attract item down */
        for (int i = 0; i < PA.nbtn; i++) if (PA.btn[i] == sw) { PA.press++; break; }
        for (int i = 0; i < PA.nsvc; i++) if (PA.svc[i] == sw) { PA.svc_press++; break; }
    }
    if (!PM.on || !on || sw < 0 || sw > 255) return;
    unsigned h = pm_qh;
    if (h - pm_qt >= 512) return;                                 /* a full queue drops the newest */
    pm_q[h & 511] = (uint16_t)sw;
    __sync_synchronize();
    pm_qh = h + 1;
}

/* a FAST Neuron's lines "-L:<hex>" (made) or "/L:<hex>" (open, PAD-2130): one read can hold several, as when a bank's
 * targets stand up together (PAD-2748) */
static void pm_fast_line(const char *s)
{
    if (!PM.on || !s) return;
    for (; *s; s += strcspn(s, "\r\n"), s += strspn(s, "\r\n")) {
        if ((s[0] != '-' && s[0] != '/') || s[1] != 'L' || s[2] != ':') continue;
        char *e;
        long v = strtol(s + 3, &e, 16);
        if (e != s + 3) pm_edge((int)v, s[0] == '-');
    }
}

static int pm_list(const char *s, int *out, int cap)
{
    return ints(s, out, cap);
}

static uint32_t pm_hex(const char *s)
{
    while (*s == ' ' || *s == '#') s++;
    return (uint32_t)strtoul(s, NULL, 16);
}

static void pm_shared_map(void)
{
    char p[700];
    snprintf(p, sizeof p, "%s/padmodes.shared", C.dir);
    int fd = open(p, O_RDWR | O_CREAT, 0666);
    if (fd < 0) { say("modes: no shared file %s (%s): no panel", p, strerror(errno)); return; }
    fchmod(fd, 0666);
    void *m = MAP_FAILED;
    if (ftruncate(fd, sizeof(pm_shared_t)) == 0)
        m = mmap(NULL, sizeof(pm_shared_t), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (m == MAP_FAILED) return;
    PM.sh = (pm_shared_t *)m;
    if (PM.sh->magic != PM_MAGIC || role == 1) { memset(PM.sh, 0, sizeof *PM.sh); PM.sh->magic = PM_MAGIC; }
}

/* a file of the mode's own: beside padmodes.cfg */
static void pm_file(char *out, const char *v)
{
    snprintf(out, PM_PATH, "%s", v);
}

static void pm_path(char *out, size_t n, const char *name)
{
    snprintf(out, n, "%s/%s", PM.dir, name);
}

static void pm_box(int *at, const char *v)
{
    int b[4];
    if (sscanf(v, "%d %d %d %d", &b[0], &b[1], &b[2], &b[3]) == 4) memcpy(at, b, sizeof b);
}

static int pbh_cfg(const char *k, const char *v);                 /* PAD-2487: the game's own modes held (pb_hold.h) */
static void pbh_arm(uintptr_t bias);
static void pbh_update(void);
static const char *pbh_busy(const pm_mode_t *m);
static void pbh_tick(void);
static int gt_cfg(const char *k, const char *v, int mode);        /* PAD-2367: game types (pbtypes.h) */
static const char *gt_playing(void);
static void gt_load(void);
static void cap_wav(void *chunk, const char *path), cap_play(void *chunk, int ch), cap_tick(void);   /* PAD-2489 */
static void pbf_wav(void *chunk, const char *path), pbf_play(void *chunk);   /* PAD-2529: room lights (pb_feed.h) */
static int pbf_wanted(const char *dir);                           /* PAD-2120: the score feed (pb_feed.h) */
static int pbl_wanted(const char *dir);                           /* PAD-2139: the light shows (pb_lights.h) */
static void pbl_id(const char *v);
static int pl_hc_time[7] = {70, 80, 90, 100, 110, 120, 130};     /* PAD-2496: the config's "shares" line */
static int pl_hc_save[7];                                         /* "saves": seconds more at each ball, or fewer */
static void pbl_load(void);
static void pbl_tick(void);
static void pb_feed_arm(const char *dir);
static void pb_feed_modes(const char *const *names, int n);
static int pbn_wanted(const char *dir);                           /* PAD-2467: the players' names (pb_names.h) */
static void pbn_arm(const char *dir);
static void pbc_arm(void);
static int cap_row(const char *id);                                /* PAD-2489: pbcaptions.h */
static int pbp_wanted(const char *dir), pbp_on;                   /* PAD-2466: a photo beside a high score (pb_photos.h) */
static void pbp_find(const uint8_t *b, uint32_t n, uintptr_t bias), pbp_arm(void);
static int feed_board_result(const char *name, size_t cap, int player, long long points, int won, long ms, const char *no);
static const char *wk_hold(const char *name);                     /* PAD-2629: jjp_week.h */
static int wk_card(int k, char (*line)[64]);
static int feed_count_name_ok(const char *s);                     /* PAD-2137: jjp_feed.c's, via pb_feed.h */
static int pbs_wanted(const char *dir);                           /* PAD-2134: music modes and sounds (pbsounds.h) */
static void pbs_cfg(const char *v);
static void pbs_tick(int in_game);
static void pbs_mus_loaded(void *m, const char *file);
static void *pbs_mus_play(void *m);
static const char *pbs_mus_file(int *m);
static void ps_load(void);

static uint8_t *pm_near_page(uintptr_t lo, uintptr_t hi, long pg);
static void pb_buttons(const char *v);
static int pm_in(const int *l, int n, int v)
{
    for (int i = 0; i < n; i++) if (l[i] == v) return 1;
    return 0;
}
#include "pb_stock.h"                    /* PAD-2368: the game's own modes, .stock files */

/* $PADVM_DIR/padmodes.cfg -> PM; role 1 checks the program and finds the game's places */
#include "pbtrace.h"                                              /* PAD-2376: the input trace */

static void pm_init(void)
{
    const char *d = getenv("PADVM_DIR");
    if (!d || !*d) return;
    char p[700];
    snprintf(p, sizeof p, "%s/padmodes.cfg", d);
    FILE *f = fopen(p, "r");
    if (!f) return;
    if (!C.dir[0]) snprintf(C.dir, sizeof C.dir, "%s", d);
    snprintf(PM.dir, sizeof PM.dir, "%s", d);
    unsigned long size = 0;
    unsigned long long hash = 0, thash = 0;
    unsigned long tsize = 0;
    unsigned long a[40] = {0};
    /* the first 12 every mode needs; the rest (PAD-2034) only the keys that use them */
    static const char *names[] = {"score", "sound", "sol", "lamp_set", "in_game", "in_tilt", "in_bonus", "player_up",
                                  "ball_up", "valid_playfield", "scores", "lamp_modes",
                                  "ball_set", "save_add", "tm_running", "ball_save_mode", "live_balls", "sol_general",
                                  "sol_stop", "music_off", "music_on", "lamp_colors", "leff_modes", "leff_colors",
                                  "leff_start", "leff_stop", "tm_begin", "mb_start",   /* PAD-2038: these two */
                                  "game_balls", "extra_balls", "flip_off",   /* PAD-2132: practice's */
                                  "timer_lock",                           /* PAD-2164: timer_lock_count */
                                  "players", NULL};                       /* PAD-2496: num_players, who joined */
    enum { PM_NEEDED = 12 };
    char *ln = NULL;                                              /* a Blocks mode's lines are long */
    size_t lcap = 0;
    pm_mode_t *m = NULL;
    while (getline(&ln, &lcap, f) > 0) {
        char *nl = strpbrk(ln, "\r\n");
        if (nl) *nl = 0;
        char k[40] = "";
        int off = 0;
        if (sscanf(ln, "%39s %n", k, &off) < 1 || k[0] == '#') continue;
        const char *v = ln + off;
        if (!strcmp(k, "prog")) sscanf(v, "%lu %llx", &size, &hash);
        else if (!strcmp(k, "text")) sscanf(v, "%lu %llx", &tsize, &thash);
        else if (!strcmp(k, "proto")) PM.fast = !strcmp(v, "fast");
        else if (!strcmp(k, "bps")) PM.bps = atoi(v);
        else if (!strcmp(k, "tracegame")) snprintf(PT.game, sizeof PT.game, "%s", v);   /* PAD-2376 */
        else if (!strcmp(k, "font")) snprintf(PM.font, sizeof PM.font, "%s", v);
        else if (!strcmp(k, "levels"))                            /* PAD-2130: hc_on h1 h2 h3 h4 df_on df */
            sscanf(v, "%d %d %d %d %d %d %d", &PL.hc_on, &PL.hc[0], &PL.hc[1], &PL.hc[2], &PL.hc[3], &PL.df_on, &PL.df);
        else if (!strcmp(k, "shares") || !strcmp(k, "saves")) {  /* PAD-2496: seven numbers, -3 .. +3 */
            int n[7];
            if (sscanf(v, "%d %d %d %d %d %d %d", &n[0], &n[1], &n[2], &n[3], &n[4], &n[5], &n[6]) == 7)
                memcpy(k[1] == 'h' ? pl_hc_time : pl_hc_save, n, sizeof n);
        }
        else if (!strcmp(k, "pbuttons")) sscanf(v, "%d %d", &PL.btn[0], &PL.btn[1]);
        else if (!strcmp(k, "select_buttons")) pb_buttons(v);     /* PAD-2493: left, right, pick */
        else if (!strcmp(k, "sndshot")) pbs_cfg(v);               /* PAD-2134 */
        else if (!strcmp(k, "saved")) PL.sv_on = atoi(v) == 1;   /* PAD-2133: the SAVED PROGRESS row */
        else if (!strcmp(k, "competition")) PL.cp_on = atoi(v) == 1;   /* PAD-2131 */
        else if (!strcmp(k, "practice")) PR.on = atoi(v) == 1;   /* PAD-2132 */
        else if (!strcmp(k, "quiet_hours")) pq_cfg(v);            /* PAD-2488 */
        else if (!strcmp(k, "idle_pause")) {                      /* PAD-2164: idle_pause 1 <switches not play> */
            char *p = (char *)v, *e;
            PL.ip_on = strtol(p, &e, 10) == 1;
            for (p = e;; p = e) {
                long s = strtol(p, &e, 10);
                if (e == p) break;
                if (s >= 0 && s < 256) PL.ip_skip[s] = 1;
            }
        }
        else if (!strcmp(k, "access")) {                          /* PAD-2138: access <cvd 0-2, 0 no row> <spoken> <lamps> */
            int c = 0, sp = 0, nl = 0;
            sscanf(v, "%d %d %d", &c, &sp, &nl);
            AC.cvd_on = c >= 1 && c <= 2; AC.cvd = AC.cvd_on ? c : 0;
            AC.spk_on = sp == 1; AC.spk = 0;                      /* Spoken Scores: Off by default */
            AC.nl = nl < 0 ? 0 : nl > AC_LAMPS ? AC_LAMPS : nl;
            if (AC.spk_on) PM.files = 1;                          /* our mixer channel, for the words */
        }
        else if (!strcmp(k, "lampcolors")) {                      /* PAD-2635: title.cfg's lamp_colours as written */
            if (!lc_parse(v)) say("lamp colours: %s could not be read", v);
        }
        else if (!strcmp(k, "votelamps")) pb_vote_lamps = atoi(v);     /* PAD-2580 */
        else if (!strcmp(k, "prgame") && PR.ng < PR_GAMES) {      /* PAD-2132: prgame t|m <hex> <NAME> */
            char kd[4] = ""; unsigned long x = 0; int o2 = 0;
            if (sscanf(v, "%3s %lx %n", kd, &x, &o2) >= 2 && (kd[0] == 't' || kd[0] == 'm') && x && o2) {
                PR.g[PR.ng].kind = kd[0]; PR.g[PR.ng].ops = x;
                snprintf(PR.g[PR.ng].name, sizeof PR.g[PR.ng].name, "%s", v + o2);
                PR.ng++;
            }
        }
        else if (!strcmp(k, "prow")) { if (!ml_add_row(v)) say("modes: practice: a menu line not used: %s", v); }   /* PAD-2372 */
        else if (!strcmp(k, "pcount")) ml_set_secs(v);
        else if (!strcmp(k, "ptitle")) ml_copy(ml_title, sizeof ml_title, v, strlen(v));
        else if (!strcmp(k, "pnormal")) ml_copy(ml_normal, sizeof ml_normal, v, strlen(v));
        else if (!strcmp(k, "awards") || !strcmp(k, "characters") || !strcmp(k, "character")) cd_cfg(k, v);   /* PAD-2496 */
        else if (!strcmp(k, "coop")) { PL.co_style = atoi(v) == 2 ? 2 : atoi(v) == 1 ? 1 : 0; PL.co = PL.co_style; }
        else if (!strcmp(k, "setrow")) ms_cfg(v);                 /* PAD-2367 */
        else if (!strcmp(k, "hud_at")) sscanf(v, "%d %d %d %d", &pm_hud_at[0], &pm_hud_at[1], &pm_hud_at[2], &pm_hud_at[3]);
        else if (!strcmp(k, "gate")) {                            /* PAD-2367: the coils hold_ball holds */
            int l[128], n = pm_list(v, l, 128);
            for (int j = 0; j < n; j++) if (l[j] >= 0 && l[j] < 256) PG.can[l[j]] = 1;
        } else if (!strcmp(k, "launch")) sscanf(v, "%d %d %d %d %d", &PG.launch, &PG.lane, &PG.button, &PG.flip[0], &PG.flip[1]);
        else if (!strcmp(k, "attract_item")) pa_cfg(v);           /* PAD-2136 */
        else if (!strcmp(k, "attract_every")) { int e = atoi(v); PA.every = e < 5 ? 5 : e > 3600 ? 3600 : e; }
        else if (!strcmp(k, "attract_font")) snprintf(PA.font, sizeof PA.font, "%s", v);
        else if (!strcmp(k, "attract_rgb")) PA.rgb = pm_hex(v);
        else if (!strcmp(k, "abuttons")) PA.nbtn = pm_list(v, PA.btn, 24);
        else if (!strcmp(k, "aservice")) PA.nsvc = pm_list(v, PA.svc, 8);
        else if (!strcmp(k, "lampid")) pbl_id(v);                 /* PAD-2139: a show light's lamp number */
        else if (!strcmp(k, "addr")) {
            char nm[40];
            unsigned long x;
            if (sscanf(v, "%39s %lx", nm, &x) == 2)
                for (int i = 0; names[i]; i++) if (!strcmp(nm, names[i])) a[i] = x;
        } else if (!strcmp(k, "calls")) {                         /* PAD-2038: calls <hex>... */
            int off2 = 0;
            unsigned long x;
            while (PM.ncalls < PM_CALLS && sscanf(v, "%lx%n", &x, &off2) == 1) { PM.calls[PM.ncalls++] = x; v += off2; }
        } else if (own_cfg(k, v)) continue;                       /* PAD-2368 */
        else if (pbh_cfg(k, v)) continue;                          /* PAD-2487 */
        else if (gt_cfg(k, v, m ? PM.n - 1 : -1)) continue;     /* PAD-2367 */
        else if (!strcmp(k, "mode")) {
            if (PM.n >= PM_MAX) { m = NULL; continue; }
            m = &PM.m[PM.n++];
            memset(m, 0, sizeof *m);
            m->inside = -1;
            m->start_count = 1; m->combo_ms = 5000; m->points = 0; m->seconds = 20;
            m->lamp_mode = 4; m->video_loop = 1; m->hold_coil = -1; m->hold_power = 8;
            m->heard0 = -1; m->duck0 = -2;                        /* PAD-2367: no say */
            for (int i = 0; i < 4; i++) { m->snd[i] = -1; m->pic_at[i] = m->vid_at[i] = i < 2 ? 0 : 100; }
            for (int i = 0; i < 3; i++) m->coil[i] = -1;
            for (int i = 0; i < 5; i++) m->by_now[i] = -1;        /* PAD-2492 */
            m->vhold = -1; m->shot_mode = 4;
        } else if (!m) continue;
        else if (!strcmp(k, "title")) snprintf(m->title, sizeof m->title, "%s", v);
        else if (!strcmp(k, "name")) snprintf(m->name, sizeof m->name, "%s", v);        /* PAD-2293 */
        else if (!strcmp(k, "file")) snprintf(m->slug, sizeof m->slug, "%s", v);        /* PAD-2240 */
        else if (!strcmp(k, "inside")) m->inside = atoi(v);
        else if (!strcmp(k, "hc_off")) m->hc_off = atoi(v);
        else if (!strcmp(k, "online") && m->nonl < 8) {           /* PAD-2137: online <when 0-3> <count> <n> <sw|-1> */
            int w = -1, n = 0, sw = -1;
            char c[24] = "";
            if (sscanf(v, "%d %23s %d %d", &w, c, &n, &sw) >= 3 && w >= 0 && w <= 3 && n && feed_count_name_ok(c)) {
                m->onl[m->nonl].when = w; m->onl[m->nonl].n = n; m->onl[m->nonl].sw = sw;
                snprintf(m->onl[m->nonl].count, sizeof m->onl[m->nonl].count, "%s", c);
                m->nonl++;
            }
        }
        else if (!strcmp(k, "start")) m->nstart = pm_list(v, m->start, PM_SW);
        else if (!strcmp(k, "start_count")) m->start_count = atoi(v) > 0 ? atoi(v) : 1;
        else if (!strcmp(k, "start_reset")) m->reset_ball = !strcmp(v, "ball");
        else if (!strcmp(k, "start_once")) m->once = !strcmp(v, "ball") ? 1 : !strcmp(v, "game") ? 2 : 0;
        else if (!strcmp(k, "start_on")) m->start_on = atoi(v);
        else if (!strcmp(k, "start_score")) m->start_score = atol(v);
        else if (!strcmp(k, "all")) {                             /* PAD-2367: all t|m <hex> <name> */
            char kind = 0;
            unsigned long x = 0;
            int g;
            if (m->nall < 32 && sscanf(v, "%c %lx", &kind, &x) == 2 && (g = pm_gm_add(kind, x)) >= 0) m->all[m->nall++] = g;
        }
        else if (!strcmp(k, "all_need")) m->all_need = atoi(v);
        else if (!strcmp(k, "board") || !strcmp(k, "board_pic")) pw_cfg(m, v, k[5] == '_');
        else if (!strcmp(k, "board_ms")) m->board_ms = atoi(v);
        else if (!strcmp(k, "myset")) {
            if (m->nset < 32 && sscanf(v, "%d %23s", &m->set[m->nset].row, m->set[m->nset].key) == 2) m->nset++;
        }
        else if (!strcmp(k, "combo")) m->ncombo = pm_list(v, m->combo, PM_SW);
        else if (!strcmp(k, "combo_ms")) m->combo_ms = atoi(v);
        else if (!strcmp(k, "holds")) m->holds = (uint32_t)strtoul(v, NULL, 16);   /* PAD-2487 */
        else if (!strcmp(k, "minds")) m->minds = (uint32_t)strtoul(v, NULL, 16);
        else if (!strcmp(k, "yields")) m->yields = atoi(v);
        else if (!strcmp(k, "after") || !strcmp(k, "place")) {   /* after|place t|m <hex> */
            char kind = 0;
            unsigned long x = 0;
            int pl = k[0] == 'p', g;
            if (sscanf(v, "%c %lx", &kind, &x) != 2 || (pl ? m->nplace : m->nafter) >= PM_AFTER
                || (g = pm_gm_add(kind, x)) < 0) continue;
            if (pl) { m->place[m->nplace++] = g; PM.gm[g].claimed = 1; }
            else m->after[m->nafter++] = g;
        }
        else if (!strcmp(k, "shots")) m->nshots = pm_list(v, m->shots, PM_SW);
        else if (!strcmp(k, "points")) m->points = atol(v);
        else if (!strcmp(k, "seconds")) m->seconds = atoi(v);
        else if (!strcmp(k, "complete")) m->complete = atoi(v);
        else if (!strcmp(k, "complete_points")) m->complete_points = atol(v);
        else if (!strcmp(k, "snd_start")) m->snd[PM_SND_START] = atoi(v);
        else if (!strcmp(k, "snd_shot")) m->snd[PM_SND_SHOT] = atoi(v);
        else if (!strcmp(k, "snd_complete")) m->snd[PM_SND_COMPLETE] = atoi(v);
        else if (!strcmp(k, "snd_end")) m->snd[PM_SND_END] = atoi(v);
        else if (!strcmp(k, "snd_start_file")) { pm_file(m->snd_file[PM_SND_START], v); PM.files = 1; }
        else if (!strcmp(k, "snd_shot_file")) { pm_file(m->snd_file[PM_SND_SHOT], v); PM.files = 1; }
        else if (!strcmp(k, "snd_complete_file")) { pm_file(m->snd_file[PM_SND_COMPLETE], v); PM.files = 1; }
        else if (!strcmp(k, "snd_end_file")) { pm_file(m->snd_file[PM_SND_END], v); PM.files = 1; }
        else if (!strcmp(k, "sound_channel")) m->snd_ch = atoi(v);
        else if (!strcmp(k, "music")) pm_file(m->music, v);
        else if (!strcmp(k, "picture")) pm_file(m->picture, v);
        else if (!strcmp(k, "video")) pm_file(m->video, v);
        else if (!strcmp(k, "video_end")) pm_file(m->vend, v);       /* PAD-2492 */
        else if (!strcmp(k, "video_end_at")) pm_box(m->vend_at, v);
        else if (!strcmp(k, "by_mode")) {                             /* PAD-2492: <music mode> <0-4> <sound, -1> [file] */
            int bm = 0, bw = -1, bs = -1, off = 0;
            if (m->nby < PM_BY && sscanf(v, "%d %d %d %n", &bm, &bw, &bs, &off) >= 3 && bm >= 2 && bw >= 0 && bw <= PM_BY_MUSIC
                && (bs >= 0 || (off && v[off]))) {
                m->by[m->nby].mode = bm; m->by[m->nby].which = bw; m->by[m->nby].snd = bs;
                if (bs < 0) { pm_file(m->by[m->nby].file, v + off); if (bw != PM_BY_MUSIC) PM.files = 1; }
                m->nby++;
            }
        }
        else if (!strcmp(k, "picture_at")) pm_box(m->pic_at, v);
        else if (!strcmp(k, "panel_at")) pm_box(m->panel_at, v);     /* PAD-2367 */
        else if (!strcmp(k, "title_at")) pm_box(m->txt_at[0], v);
        else if (!strcmp(k, "value_at")) pm_box(m->txt_at[1], v);
        else if (!strcmp(k, "timer_at")) pm_box(m->txt_at[2], v);
        else if (!strcmp(k, "multiball_last")) m->mb_last = atoi(v);
        else if (!strcmp(k, "by_hand")) m->by_hand = atoi(v);
        else if (!strcmp(k, "hold_ball")) m->hold0 = atoi(v);
        else if (!strcmp(k, "hud")) m->hud = atoi(v);
        else if (!strcmp(k, "heard")) m->heard0 = atoi(v);
        else if (!strcmp(k, "duck")) m->duck0 = atoi(v);
        else if (!strcmp(k, "start_at")) m->nstart_at = pm_list(v, m->start_at, PM_SW);
        else if (!strcmp(k, "video_at")) pm_box(m->vid_at, v);
        else if (!strcmp(k, "video_loop")) m->video_loop = atoi(v);
        else if (!strcmp(k, "font_title")) pm_file(m->font[0], v);
        else if (!strcmp(k, "font_value")) pm_file(m->font[1], v);
        else if (!strcmp(k, "font_timer")) pm_file(m->font[2], v);
        else if (!strcmp(k, "lamps")) m->nlamps = pm_list(v, m->lamps, PM_LAMPS);
        else if (!strcmp(k, "lamp_mode")) m->lamp_mode = atoi(v);
        else if (!strcmp(k, "lamp_rgb")) { m->rgb = pm_hex(v); m->has_rgb = 1; }
        else if (!strcmp(k, "ends_on")) sscanf(v, "%d %d", &m->ends_kind, &m->ends_ev);     /* PAD-2493 */
        else if (!strcmp(k, "shot_lamps")) m->nshl = pm_list(v, m->shl, PM_LAMPS);
        else if (!strcmp(k, "shot_lamp_mode")) m->shot_mode = atoi(v);
        else if (!strcmp(k, "shot_lamp_rgb")) { m->shot_rgb = pm_hex(v); m->shot_has_rgb = 1; }
        else if (!strcmp(k, "shot_lamp_pattern")) {
            char p[8] = "";
            sscanf(v, "%7s %d", p, &m->shot_rate);
            m->shot_pat = !strcmp(p, "pulse") ? PMR_PULSE : !strcmp(p, "chase") ? PMR_CHASE : PMR_NONE;
        }
        else if (!strcmp(k, "select")) m->select = atoi(v) == 1;
        else if (!strcmp(k, "select_title")) snprintf(m->select_title, sizeof m->select_title, "%s", v);
        else if (!strcmp(k, "select_hold")) m->nselect_hold = pm_list(v, m->select_hold, PM_SW);
        else if (!strcmp(k, "multiball")) sscanf(v, "%d %d", &m->mb_balls, &m->mb_save);
        else if (!strcmp(k, "multiball_on")) m->nmb_on = pm_list(v, m->mb_on, PM_SW);
        else if (!strcmp(k, "add_ball")) {
            int w[PM_SW + 1];
            int n = pm_list(v, w, PM_SW + 1);
            if (n >= 2) { m->ab_times = w[0]; m->nab = n - 1; memcpy(m->ab, w + 1, sizeof(int) * (n - 1)); }
        }
        else if (!strcmp(k, "ball_save")) m->ball_save = atoi(v);
        else if (!strcmp(k, "hold")) sscanf(v, "%d %d %d", &m->hold_coil, &m->hold_ms, &m->hold_power);
        else if (!strcmp(k, "hold_on")) {
            int w[PM_SW + 1];
            int n = pm_list(v, w, PM_SW + 1);
            if (n >= 1) { m->hold_on = w[0]; m->nhold_sw = n - 1; memcpy(m->hold_sw, w + 1, sizeof(int) * (n - 1)); }
        }
        else if (!strcmp(k, "coil_start")) m->coil[0] = atoi(v);
        else if (!strcmp(k, "coil_shot")) m->coil[1] = atoi(v);
        else if (!strcmp(k, "coil_complete")) m->coil[2] = atoi(v);
        else if (!strcmp(k, "panel")) m->panel = atoi(v);
        else if (!strcmp(k, "vmode")) snprintf(m->vmode, sizeof m->vmode, "%s", v);
        else if (!strcmp(k, "vkick") && m->nvkick < 4) {
            int a = -1, b = -1;
            if (sscanf(v, "%d %d", &a, &b) == 2) { m->vkick_sw[m->nvkick] = a; m->vkick_coil[m->nvkick++] = b; }
        }
        else if (!strcmp(k, "color_title")) m->col[0] = pm_hex(v);
        else if (!strcmp(k, "color_value")) m->col[1] = pm_hex(v);
        else if (!strcmp(k, "color_timer")) m->col[2] = pm_hex(v);
        else if (!strcmp(k, "color_panel")) m->col[3] = pm_hex(v);
        else if (pmr_cfg(&m->r, k, v)) { if (!strcmp(k, "sound_at_file")) PM.files = 1; }   /* PAD-2366 */
        else if (m) pb_cfg(m, k, v);
    }
    free(ln);
    fclose(f);
    /* PAD-2120: the feed alone; PAD-2134: vidprog draws the settings page's Music Mode rows, so sounds keep it on */
    char thp[PM_PATH + 16];
    snprintf(thp, sizeof thp, "%s/themes.cfg", d);
    if (access(thp, R_OK) != 0)                                  /* PAD-2497: themes alone: the page in one program, the change in the other */
    if (role != 2 || !pbp_wanted(d))                              /* PAD-2466: the photos alone keep vidprog on too */
    if (!pl_rows() && !(lc_on && role != 2))                     /* PAD-2635: settings rows, or lamp colours, alone */
    if (cap_row("captions") < 0)                                 /* PAD-2489: a callout's words need no mode of ours */
    if (!PM.n && (role == 2 ? !pbs_wanted(d) && !pbn_wanted(d) : !pbf_wanted(d) && !pbl_wanted(d) && !pbs_wanted(d) && !own_wanted()
                              && !PT.game[0])) {              /* PAD-2376: a game to record */
        say("modes: %s has no modes", p);
        return;
    }
    if (role == 1 && pbn_wanted(d)) PM.files = 1;                 /* PAD-2467: our mixer channel, for the names */
    if (cd_ready(PL.co_style)) say("co-op: %d award(s), %d character(s)", aw_n, cr_on ? cr_n : 0);     /* PAD-2496 */
    for (int i = 0; i < PM.n; i++) {                              /* PAD-2130: each start scales from these */
        pm_mode_t *b = &PM.m[i];
        b->b_seconds = b->seconds; b->b_complete = b->complete; b->b_ball_save = b->ball_save;
        b->b_mb_save = b->mb_save; b->b_start_count = b->start_count;
        int n = 0;                                                /* PAD-2493: a lamp of both groups is the lit shots' */
        for (int k = 0; k < b->nlamps; k++) if (!pm_in(b->shl, b->nshl, b->lamps[k])) b->lamps[n++] = b->lamps[k];
        b->nl0 = n;
        for (int k = 0; k < b->nshl; k++) b->lamps[n++] = b->shl[k];
        b->nlamps = n;
    }
    pl_load();
    gt_load();                                                    /* PAD-2367 */
    for (int i = 0; i < PM.n; i++) {                              /* a mode inside itself, or one not there: none */
        int in = PM.m[i].inside;
        if (in < 0 || in >= PM.n || in == i) PM.m[i].inside = -1;
        for (int k = 0, j = PM.m[i].inside; j >= 0; j = PM.m[j].inside)
            if (++k > PM.n) { PM.m[i].inside = -1; break; }        /* a ring of modes inside each other */
    }
    if (PA.n)
        say("modes: attract items: %d, a round every %d s in attract; %d buttons take one down", PA.n, PA.every, PA.nbtn);
    if (role == 2) { pm_shared_map(); PM.on = PM.sh != NULL; pbp_on = PM.on && pbp_wanted(d); return; }
    /* pinprog: this program, and no other, is the one the places were read from */
    uint8_t *b = NULL;
    uint32_t n = 0;
    if (read_file("/proc/self/exe", &b, &n) || n < sizeof(Elf64_Ehdr)) { free(b); say("modes: cannot read the game program"); return; }
    unsigned long long h = 14695981039346656037ULL;
    for (uint32_t i = 0; i < n; i++) { h ^= b[i]; h *= 1099511628211ULL; }
    uintptr_t bias = 0;
    Elf64_Ehdr *eh = (Elf64_Ehdr *)b;
    if (eh->e_type == ET_DYN) {
        Elf64_Phdr *ph = (Elf64_Phdr *)(b + eh->e_phoff);
        for (int i = 0; i < eh->e_phnum; i++)
            if (ph[i].p_type == PT_PHDR) bias = getauxval(AT_PHDR) - ph[i].p_vaddr;
    }
    /* the emulator gives the program another loader path (patchelf): the file changes, its code, strings and tables
       (.text, .rodata, .data, as mkpbmodes.text_id) don't */
    int same = n == size && h == hash;
    if (!same && tsize) {
        static const char *const secs[] = {".text", ".rodata", ".data"};
        unsigned long long t = 14695981039346656037ULL;
        unsigned long got = 0;
        int found = 0;
        if (eh->e_shoff && eh->e_shentsize == sizeof(Elf64_Shdr) && eh->e_shoff + (uint64_t)eh->e_shnum * sizeof(Elf64_Shdr) <= n
            && eh->e_shstrndx < eh->e_shnum) {
            Elf64_Shdr *sh = (Elf64_Shdr *)(b + eh->e_shoff);
            Elf64_Shdr *ss = &sh[eh->e_shstrndx];
            for (int k = 0; k < 3; k++)
                for (int i = 0; i < eh->e_shnum; i++) {
                    if (ss->sh_offset + sh[i].sh_name >= n || strcmp((char *)b + ss->sh_offset + sh[i].sh_name, secs[k])) continue;
                    if (sh[i].sh_offset + sh[i].sh_size > n) break;
                    for (uint64_t j = 0; j < sh[i].sh_size; j++) { t ^= b[sh[i].sh_offset + j]; t *= 1099511628211ULL; }
                    got += sh[i].sh_size;
                    found++;
                    break;
                }
        }
        same = found == 3 && got == tsize && t == thash;
        if (same) say("modes: this game program is the modes' own with another loader path (the emulator's)");
    }
    if (same && PL.cp_on) pl_cp_find(b, n, bias);                 /* PAD-2131 */
    if (same) pbp_find(b, n, bias);                               /* PAD-2466: the game's own high scores */
    if (same && a[16]) {                                          /* PAD-2366: start_on ball_saved */
        int want = PM.want_saved, hits;                           /* PAD-2743: a block of the modes' too */
        uint64_t at = 0;
        for (int i = 0; i < PM.n; i++) want |= (PM.m[i].start_on | PM.m[i].ends_ev) & PMR_EV_SAVED;
        if (want && (hits = pmr_saved_find(b, n, a[16], &at)) == 1) PM.saved_call = at + bias;
        else if (want) say("modes: %d places in this game look like its ball save (one is needed): ball_saved will not happen", hits);
    }
    free(b);
    if (!same) {
        say("modes: this game program (%u bytes, %016llx) is not the one the modes were built for (%lu bytes, %016llx): "
            "no modes", n, h, size, hash);
        return;
    }
    for (int i = 0; i < PM_NEEDED; i++)
        if (!a[i]) { say("modes: the file has no place for %s: no modes", names[i]); return; }
    if (PM.bps < 4 || PM.bps > 8) { say("modes: bps %d: no modes", PM.bps); return; }
#define AT(i) (a[i] ? a[i] + bias : 0)
    PM.score = (void (*)(const uint8_t *))AT(0);
    PM.sound = (void (*)(unsigned))AT(1);
    PM.sol = (void (*)(unsigned))AT(2);
    PM.lamp_set = (void (*)(unsigned, unsigned))AT(3);
    PM.in_game = (volatile uint8_t *)AT(4);
    PM.in_tilt = (volatile uint8_t *)AT(5);
    PM.in_bonus = (volatile uint8_t *)AT(6);
    PM.player_up = (volatile uint8_t *)AT(7);
    PM.players = (volatile uint8_t *)AT(32);
    PM.ball_up = (volatile uint8_t *)AT(8);
    PM.valid_playfield = (volatile uint8_t *)AT(9);
    PM.scores = (volatile uint8_t *)AT(10);
    PM.lamp_modes = (volatile uint32_t *)AT(11);
    PM.ball_set = (void (*)(unsigned))AT(12);
    PM.save_add = (void (*)(unsigned))AT(13);
    PM.tm_running = (unsigned char (*)(void *))AT(14);
    PM.ball_save_mode = (uint8_t *)AT(15);
    PM.live_balls = (volatile uint8_t *)AT(16);
    PM.sol_general = (int (*)(unsigned, unsigned, unsigned, unsigned, unsigned))AT(17);
    PM.sol_stop = (int (*)(unsigned))AT(18);
    PM.music_off = (void (*)(void))AT(19);
    PM.music_on = (void (*)(void))AT(20);
    PM.lamp_colors = (volatile uint32_t *)AT(21);
    PM.leff_modes = (volatile uint32_t *)AT(22);
    PM.leff_colors = (volatile uint32_t *)AT(23);
    PM.leff_start = (void (*)(unsigned))AT(24);                   /* PAD-2036: the game's own light shows */
    PM.leff_stop = (void (*)(unsigned))AT(25);
    PM.tm_begin = (void (*)(void *))AT(26);                       /* PAD-2038: the game's own mode starts */
    PM.mb_start = (void (*)(void *))AT(27);
    pr_game_balls = (volatile uint8_t *)AT(28);                   /* PAD-2132: balls per game, extra balls, and */
    pr_extra_balls = (volatile uint8_t *)AT(29);                  /* callset_disable_flippers */
    pr_flip_off = (void (*)(void))AT(30);
    PL.ip_lock = (volatile uint8_t *)AT(31);                      /* PAD-2164 */
    pq_arm(bias);                                                 /* PAD-2488: pl_load has read its row */
    for (int g = 0; g < PR.ng; g++) PR.g[g].ops += bias;
#undef AT
    for (int g = 0; g < PM.ngm; g++) PM.gm[g].ops += bias;
    for (int c = 0; c < PM.ncalls; c++) PM.calls[c] += bias;
    pm_shared_map();
    pb_bias = bias;                                                /* PAD-2746 */
    for (int i = 0; i < PM.n; i++) pb_loaded(&PM.m[i]);
    PM.on = 1;
    if (role == 1) pbt_init(PM.dir, PM.fast ? "fast" : "io");      /* PAD-2376: the input trace */
    pm_place_hook();
    pm_saved_hook();                                              /* PAD-2366 */
    pbh_arm(bias);                                                 /* PAD-2487 */
    own_arm(bias);                                                /* PAD-2368 */
    pbn_arm(d);
    pb_feed_arm(d);                                               /* PAD-2120: the score feed, when scorefeed.cfg asks */
    pbc_arm();                                                    /* PAD-2580 */
    pbp_arm();                                                    /* PAD-2466 */
    pbl_load();                                                   /* PAD-2139: the light shows, when lights.show is here */
    say("modes: %d mode%s for this game (%s board)%s", PM.n, PM.n == 1 ? "" : "s", PM.fast ? "a FAST" : "PB's I/O",
        PM.ball_set ? "" : "; an older cfg: no balls, ball save, holds, music or lamp colours");
}

/* ------------------------------------------------------------------------------------------ pinprog: the rules */
static long pm_player_score(int up)
{
    long v = 0;
    for (int i = 0; i < PM.bps; i++) {
        uint8_t b = PM.scores[(up - 1) * PM.bps + i];
        v = v * 100 + (b >> 4) * 10 + (b & 15);
    }
    return v;
}

#include "pb_feed.h"                                              /* PAD-2120: the score feed */
static void pbn_tick(void), pbn_draw(SDL_Renderer *r, int W, int H);   /* PAD-2467 */
static void pbp_tick(int g);                                      /* PAD-2466 */
static void pbc_tick(int g, int up, int bu), pbc_draw(SDL_Renderer *r, int W, int H);     /* PAD-2580 */
#include "pb_lights.h"                                            /* PAD-2139: the light shows */

static void pm_pay(long pts)
{
    if (pts <= 0 || !*PM.in_game) return;
    pts = pb_tens(pts);
    uint8_t bcd[8] = {0};
    long v = pts;
    for (int i = PM.bps - 1; i >= 0 && v; i--) { bcd[i] = (uint8_t)((v % 10) | ((v / 10 % 10) << 4)); v /= 100; }
    int up = *PM.player_up;
    long before = up >= 1 && up <= 4 ? pm_player_score(up) : -1;
    PM.score(bcd);
    say("modes: scored %ld: player %d %ld -> %ld", pts, up, before, up >= 1 && up <= 4 ? pm_player_score(up) : -1);
}

/* ---------------------------------------------------------------------------- PAD-2137: co-op and teams */
/* the side of the player up's total: the team's in co-op, players 1+3 or 2+4 in teams, else the player's own */
static long co_score(int up)
{
    if (!CO.game) return pm_player_score(up);
    long t = 0;
    for (int p = 1; p <= 4; p++)
        if ((p == up || p <= CO.players) && co_side(p) == co_side(up)) t += pm_player_score(p);
    return t;
}

static void co_path(char *out, size_t n) { snprintf(out, n, "%s/coop.scores", PM.dir); }

static void co_read(void)
{
    char path[720], ln[80];
    CO.rec_read = 1;
    co_path(path, sizeof path);
    FILE *f = fopen(path, "r");
    if (!f) return;
    int n;
    long long v;
    while (fgets(ln, sizeof ln, f))
        if (sscanf(ln, "%d %lld", &n, &v) == 2 && n >= 2 && n <= 4 && v > 0) CO.rec[n] = v;
    fclose(f);
}

static void co_write(void)
{
    char path[720], tmp[740];
    co_path(path, sizeof path);
    snprintf(tmp, sizeof tmp, "%s.new", path);
    FILE *f = fopen(tmp, "w");
    if (!f) { say("co-op: records NOT saved (%s: %s)", tmp, strerror(errno)); return; }
    for (int n = 2; n <= 4; n++) if (CO.rec[n] > 0) fprintf(f, "%d %lld\n", n, CO.rec[n]);
    fclose(f);
    if (rename(tmp, path)) say("co-op: records NOT saved (%s: %s)", path, strerror(errno));
}

/* the co-op box: up to three lines at the top of the screen for *secs* */
static void co_box(double secs, const char *a, const char *b, const char *c)
{
    if (!PM.sh) return;
    snprintf(PM.sh->co_line[0], sizeof PM.sh->co_line[0], "%s", a);
    snprintf(PM.sh->co_line[1], sizeof PM.sh->co_line[1], "%s", b);
    snprintf(PM.sh->co_line[2], sizeof PM.sh->co_line[2], "%s", c);
    PM.sh->co_on = 1;
    PM.sh->seq++;
    CO.until = now_s() + secs;
}

static void co_game_start(void)
{
    cd_new_game();
    PL.cp_game = PL.cp_on && PL.cp;                               /* PAD-2131: latched, as Co-op Play is */
    if (PL.cp_on)
        say("competition: game start - %s", PL.cp_game ? (PL.cp_flag && *PL.cp_flag ? "a competition game (the game's "
            "own tournament rules on), no handicap, no co-op" : "a competition game, no handicap, no co-op")
            : "the row is Off, a normal game");
    CO.game = PL.co_style && !PL.cp_game ? PL.co : 0;
    CO.players = 0;
    memset(CO.sc, 0, sizeof CO.sc);
    if (PM.sh && PM.sh->co_on) { PM.sh->co_on = 0; PM.sh->seq++; }
    if (CO.game) say("co-op: this game is played as %s", CO.game == 1 ? "one team (co-op)" : "two teams (1 and 3 "
                                                                                             "against 2 and 4)");
}

static void co_sides(long long *t1, long long *t2)
{
    *t1 = *t2 = 0;
    for (int p = 1; p <= CO.players && p <= 4; p++) { if (co_side(p) == 1) *t1 += CO.sc[p]; else *t2 += CO.sc[p]; }
}

static void co_ball_start(int up)
{
    if (!CO.game) return;
    if (up > CO.players) CO.players = up;
    if (CO.players < 2) return;
    long long t1, t2;
    char a[48];
    co_sides(&t1, &t2);
    if (CO.game == 1) {
        snprintf(a, sizeof a, "TEAM SCORE %lld", t1);
        co_box(4, "CO-OP", a, "");
    } else {
        snprintf(a, sizeof a, "TEAM 1 %lld   TEAM 2 %lld", t1, t2);
        co_box(4, "TEAMS", a, up & 1 ? "TEAM 1 UP" : "TEAM 2 UP");
    }
    say("co-op: ball start, player %d (side %d): %s", up, co_side(up), a);
}

static void co_game_end(void)
{
    if (!CO.game || CO.players < 2) return;
    long long t1, t2;
    char a[48], b[48], c[48] = "";
    co_sides(&t1, &t2);
    if (CO.game == 1) {
        int n = CO.players > 4 ? 4 : CO.players;
        if (!CO.rec_read) co_read();
        int best = t1 > CO.rec[n];
        if (best) { CO.rec[n] = t1; co_write(); }
        snprintf(a, sizeof a, "CO-OP %d PLAYERS", n);
        snprintf(b, sizeof b, "%lld", t1);
        if (best) snprintf(c, sizeof c, "NEW CO-OP RECORD");
        else snprintf(c, sizeof c, "RECORD %lld", CO.rec[n]);
        say("co-op: game over, %d players, team score %lld%s", n, t1, best ? " - a new co-op record" : "");
    } else {
        snprintf(a, sizeof a, "%s", t1 > t2 ? "TEAM 1 WINS" : t2 > t1 ? "TEAM 2 WINS" : "A TIE");
        snprintf(b, sizeof b, "TEAM 1 %lld   TEAM 2 %lld", t1, t2);
        say("co-op: game over, teams: %s (%s)", a, b);
    }
    co_box(10, a, b, c);
    cd_game_end(CO.players > 4 ? 4 : CO.players, CO.sc);          /* PAD-2496: the awards wait for it to go */
}

/* each pm_tick, after the score feed's (it reads CO.players for the report's game_type) */
static void co_tick(int g, int up)
{
    if (g && CO.game && up >= 1 && up <= 4) {
        int in = PM.players ? *PM.players : 0;                    /* who joined, before their first ball */
        if (in >= up && in <= 4 && in > CO.players) CO.players = in;
        if (up > CO.players) CO.players = up;
        for (int p = 1; p <= CO.players; p++) CO.sc[p] = pm_player_score(p);
    }
    if (!g && PM.last_in_game) co_game_end();
    if (PM.sh && PM.sh->co_on && now_s() >= CO.until) {
        if (!g && cd_next()) {                                    /* PAD-2496 */
            char c[48];
            snprintf(c, sizeof c, "%s%s%s", aw_q[aw_qi - 1].count, aw_q[aw_qi - 1].name[0] ? "  " : "", aw_q[aw_qi - 1].name);
            co_box(AW_MS / 1000.0, aw_q[aw_qi - 1].title, aw_q[aw_qi - 1].who, c);
        } else { PM.sh->co_on = 0; PM.sh->seq++; }
    }
}

/* PAD-2137: mode i's online lines for *when* (0 start, 1 shot on switch sw, 2 won, 3 end) */
static void pm_online(int i, int when, int sw)
{
    pm_mode_t *m = &PM.m[i];
    static const char *const w[4] = {"start", "shot", "won", "end"};
    for (int k = 0; k < m->nonl; k++)
        if (m->onl[k].when == when && (when != 1 || m->onl[k].sw < 0 || m->onl[k].sw == sw)
            && feed_online_add(m->onl[k].count, m->onl[k].n))
            say("online co-op: %s %s adds %d to %s (%lld this game)", m->title, w[when], m->onl[k].n,
                m->onl[k].count, feed_online_count(m->onl[k].count));
}

/* the game's own SDL2_mixer, for a mode's own sound files and music */
static struct {
    int ok;
    void *(*LoadMUS)(const char *);
    int (*PlayMusic)(void *, int);
    int (*HaltMusic)(void);
    void (*FreeMusic)(void *);
    int (*VolumeMusic)(int);
    void *(*RWFromFile)(const char *, const char *);
    void *(*LoadWAV_RW)(void *, int);
    int (*PlayChannelTimed)(int, void *, int, int);
    int (*Volume)(int, int);
    const char *(*GetError)(void);
} mx;
static int (*pm_real_alloc)(int);
static void *pm_mus;

static int pm_mix(void)
{
    if (mx.ok) return mx.ok > 0;
#define X(f, n) if (!(*(void **)&mx.f = dlsym(RTLD_DEFAULT, n))) { say("modes: no sound files or music (no %s)", n); mx.ok = -1; return 0; }
    X(LoadMUS, "Mix_LoadMUS") X(PlayMusic, "Mix_PlayMusic") X(HaltMusic, "Mix_HaltMusic") X(FreeMusic, "Mix_FreeMusic")
    X(VolumeMusic, "Mix_VolumeMusic") X(RWFromFile, "SDL_RWFromFile") X(LoadWAV_RW, "Mix_LoadWAV_RW")
    X(PlayChannelTimed, "Mix_PlayChannelTimed") X(Volume, "Mix_Volume") X(GetError, "SDL_GetError")
#undef X
    if (!pm_real_alloc) *(void **)&pm_real_alloc = dlsym(RTLD_NEXT, "Mix_AllocateChannels");
    mx.ok = pm_real_alloc ? 1 : -1;
    return mx.ok > 0;
}

/* our channel: one past the game's (Mix_AllocateChannels below keeps it there when the game sets its own count) */
static int pm_channel(void)
{
    if (PM.our_ch < 0 && pm_real_alloc) {
        int n = pm_real_alloc(-1);
        if (pm_real_alloc(n + 1) > n) PM.our_ch = n;
        say("modes: the modes' sound files play on mixer channel %d, past the game's %d", PM.our_ch, n);
    }
    return PM.our_ch;
}

HOOK int Mix_AllocateChannels(int n)
{
    if (!pm_real_alloc) *(void **)&pm_real_alloc = dlsym(RTLD_NEXT, "Mix_AllocateChannels");
    if (!pm_real_alloc) return 0;
    if (role != 1 || !PM.files) return pm_real_alloc(n);
    if (n < 0) {                                                  /* the game asks how many: its own */
        int k = pm_real_alloc(-1);
        return PM.our_ch >= 0 && k > PM.our_ch ? PM.our_ch : k;
    }
    int k = pm_real_alloc(n + 1);
    PM.our_ch = k > n ? n : -1;
    return k > n ? n : k;
}

static void (*pm_game_finished)(int);
static void pm_finished(int ch)
{
    if (PM.our_ch >= 0 && ch == PM.our_ch) return;               /* ours: never the game's business */
    if (pm_game_finished) pm_game_finished(ch);
}

HOOK void Mix_ChannelFinished(void (*cb)(int))
{
    static void (*next)(void (*)(int));
    if (!next) *(void **)&next = dlsym(RTLD_NEXT, "Mix_ChannelFinished");
    if (!next) return;
    if (role != 1 || !PM.files) { next(cb); return; }
    pm_game_finished = cb;
    next(cb ? pm_finished : NULL);
}

static void pm_sound_file(const pm_mode_t *m, const char *file, void **chunk)
{
    if (!pm_mix()) return;
    int ch = pm_channel();
    if (ch < 0) { say("modes: no mixer channel for %s", file); return; }
    if (!*chunk) {
        char p[700];
        pm_path(p, sizeof p, file);
        void *rw = mx.RWFromFile(p, "rb");
        *chunk = rw ? mx.LoadWAV_RW(rw, 1) : NULL;
        if (!*chunk) { say("modes: cannot load %s (%s)", p, mx.GetError()); return; }
    }
    /* at the volume of the game's channel it is like: speech 1, effects and fanfares 2, or the music */
    int vol = m->snd_ch == 3 ? mx.VolumeMusic(-1) : mx.Volume(m->snd_ch == 2 ? 1 : 2, -1);
    mx.Volume(ch, vol);
    int got = mx.PlayChannelTimed(ch, *chunk, 0, -1);
    say("modes: sound file %s playing on channel %d (asked %d), volume %d", file, got, ch, vol);
}

static void pm_game_sound(int id);                                /* PAD-2367: pbmix.h */
static void px_ours(int sol);
static void px_hold(int i, int on);
static void px_apply(void);

/* PAD-2492: the sounds of the operator's music mode, as the mode starts */
static int pm_music_mode(void);
static void pm_by_pick(pm_mode_t *m)
{
    int now = pm_music_mode();
    for (int w = 0; w <= PM_BY_MUSIC; w++) m->by_now[w] = -1;
    for (int k = 0; k < m->nby; k++)
        if (now >= 2 && m->by[k].mode == now) {
            m->by_now[m->by[k].which] = k;
            if (m->by[k].snd >= 0) say("modes: %s: music mode %d: its sound %d is %d", m->title, now, m->by[k].which, m->by[k].snd);
            else say("modes: %s: music mode %d: its sound %d is %s", m->title, now, m->by[k].which, m->by[k].file);
        }
}

/* the mode's own music: a block's, else its music mode's, else the mode's */
static const char *pm_music_file(const pm_mode_t *m)
{
    int k = m->by_now[PM_BY_MUSIC];
    return k >= 0 && !m->music_blk ? m->by[k].file : m->music;
}

static void pm_snd(pm_mode_t *m, int which)
{
    int b = m->by_now[which];                                     /* PAD-2492 */
    if (b >= 0) {
        if (m->by[b].snd >= 0) {
            pm_game_sound(m->by[b].snd);
            say("modes: sound %d", m->by[b].snd);
        } else pm_sound_file(m, m->by[b].file, &m->by[b].chunk);
        return;
    }
    if (m->snd[which] >= 0) {
        pm_game_sound(m->snd[which]);
        say("modes: sound %d", m->snd[which]);
    } else if (m->snd_file[which][0]) pm_sound_file(m, m->snd_file[which], &m->chunk[which]);
}

/* PAD-2366: the sound_at marks the time left has reached */
static void pm_sounds_at(pm_mode_t *m, double left)
{
    for (int k; (k = pmr_sound_due(&m->r, m->seconds, left)) >= 0;) {
        say("modes: %s: %d s left - sound_at", m->title, m->r.at[k].secs);
        if (m->r.at[k].snd >= 0) {
            pm_game_sound(m->r.at[k].snd);
            say("modes: sound %d", m->r.at[k].snd);
        } else if (m->r.at[k].file[0]) pm_sound_file(m, m->r.at[k].file, &m->r.at[k].chunk);
    }
}

static void pm_coil(int sol)
{
    if (sol < 0) return;
    px_ours(sol);
    PM.sol((unsigned)sol);
    say("modes: coil %d", sol);
}

/* music of the mode's own, looped, in the game's music's place */
static void pm_music_play(int i)
{
    pm_mode_t *m = &PM.m[i];
    if (!PM.music_off || !PM.music_on) { say("modes: no music (the cfg has no place for the game's music switch)"); return; }
    if (!pm_mix()) return;
    char p[700];
    pm_path(p, sizeof p, pm_music_file(m));
    void *mus = mx.LoadMUS(p);
    if (!mus) { say("modes: cannot load the music %s (%s)", p, mx.GetError()); return; }
    if (PM.music_of < 0) PM.music_off();                          /* the game's own music stops, and stays stopped */
    mx.HaltMusic();                                               /* a fade the game began would hold ours back */
    if (pm_mus) mx.FreeMusic(pm_mus);
    pm_mus = mus;
    int rc = mx.PlayMusic(mus, -1);
    PM.music_of = i;
    say("modes: music %s %s", pm_music_file(m), rc == 0 ? "playing, looped" : mx.GetError());
}

/* the newest running mode with music of its own plays it, else the game's own music comes back */
static void pm_music_next(void)
{
    int best = -1;
    for (int j = 0; j < PM.n; j++)
        if (PM.m[j].on && !PM.m[j].carried && pm_music_file(&PM.m[j])[0] && (best < 0 || PM.m[j].order > PM.m[best].order)) best = j;
    if (best >= 0) { pm_music_play(best); return; }
    if (PM.music_of < 0) return;
    mx.HaltMusic();
    if (pm_mus) { mx.FreeMusic(pm_mus); pm_mus = NULL; }
    PM.music_of = -1;
    PM.music_on();
    say("modes: the game's own music back");
}

static void pm_hold(int i)
{
    pm_mode_t *m = &PM.m[i];
    if (m->hold_coil < 0) return;
    if (!PM.sol_general) { say("modes: no coil hold (the cfg has no place for it)"); return; }
    int ms = m->hold_ms < 100 ? 100 : m->hold_ms > 5000 ? 5000 : m->hold_ms;
    px_ours(m->hold_coil);
    int duty = m->hold_power * 100 / 32;                           /* power of 32 -> the game's per cent */
    if (duty < 3) duty = 3;
    if (duty > 50) duty = 50;
    /* a short pull as the game's own magnets and posts start (60 % for 40 ms), then the hold; the game lowers a long
       hold's duty itself */
    PM.sol_general((unsigned)m->hold_coil, duty > 60 ? (unsigned)duty : 60, 40, (unsigned)duty, (unsigned)(ms - 40));
    m->hold_end = now_s() + ms / 1000.0;
    say("modes: coil %d held %d ms at %d %%", m->hold_coil, ms, duty);
}

static int pm_newest(void)
{
    int best = -1;
    for (int j = 0; j < PM.n; j++)
        if (PM.m[j].on && !PM.m[j].carried && (best < 0 || PM.m[j].order > PM.m[best].order)) best = j;
    return best;
}

static uint32_t pm_running(void)
{
    uint32_t r = 0;
    for (int j = 0; j < PM.n; j++) if (PM.m[j].on && !PM.m[j].carried) r |= 1u << j;
    return r;
}

static void pm_panel(int i)
{
    if (!PM.sh || i < 0) return;
    pm_mode_t *m = &PM.m[i];
    snprintf(PM.sh->title, sizeof PM.sh->title, "%s", m->title);
    memcpy(PM.sh->col, m->col, sizeof m->col);
    PM.sh->panel = m->panel;
    PM.sh->value = m->has_prog ? m->prog : m->total;
    PM.sh->secs = m->clock ? (int)(m->t_end - now_s() + 0.999) : -1;
    if (PM.sh->secs < 0 && m->clock) PM.sh->secs = 0;
    PM.sh->mode = i;
    PM.sh->running = pm_running();
    PM.sh->on = 1;
    PM.sh->seq++;
}

/* A lamp one of the game's shows (leffs) holds lights from the show's mode and colour, not the lamp's own: the
 * mode's lamp goes there too while it runs, so it shows whoever holds it (the show's are put back at its end). */
/* ------------------------------------------------------- PAD-2138: accessibility, the colour-blind inserts' remap
 * Stern's (pad_mode_runtime.c, PAD-1589) byte for byte: its hue moved along one of two maps, the brightest and dimmest
 * channels kept. The game's lamp tables hold 0-15 a channel: each is spread to 0-255 for it and packed back. */

static const short acc_map[2][9][2] = {
    { {0, -50}, {250, 1050}, {500, 1550}, {1200, 1900}, {1800, 2100}, {2400, 2600}, {2750, 3350}, {3000, 3400}, {3600, 3550} },
    { {0, 0}, {250, 250}, {500, 400}, {1200, 1350}, {1800, 2000}, {2400, 2300}, {2750, 2900}, {3000, 3050}, {3600, 3600} } };

static unsigned acc_remap(unsigned rgb, int preset)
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
        const short *a = acc_map[preset - 1][i], *z = acc_map[preset - 1][i + 1];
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

static int ac_paints(void) { return AC.cvd_on || lc_on; }        /* the tables are ours to rewrite */

static uint32_t ac_pb(uint32_t rgb)
{
    int preset = AC.cvd_on ? AC.cvd : 0;
    if (!preset && !lc_on) return rgb;                            /* the map waits while a preset is on */
    unsigned r = rgb >> 16 & 255u, g = rgb >> 8 & 255u, b = rgb & 255u, top = 15u;
    /* 15 is full, but a game's own colours go over it (Predator's white is 121212, Queen has 1e1a0e): the board clamps
       each channel after the lamp's brightness, so the brightest one is the scale and the lamp stays as bright */
    if (r > top) top = r;
    if (g > top) top = g;
    if (b > top) top = b;
    r = r * 255u / top; g = g * 255u / top; b = b * 255u / top;
    unsigned o = preset ? acc_remap(r << 16 | g << 8 | b, preset) : lc_remap(r << 16 | g << 8 | b);
    r = ((o >> 16 & 255u) * top + 127u) / 255u; g = ((o >> 8 & 255u) * top + 127u) / 255u; b = ((o & 255u) * top + 127u) / 255u;
    return (rgb & 0xff000000u) | r << 16 | g << 8 | b;
}

static volatile uint32_t *ac_table(int t) { return t ? PM.leff_colors : PM.lamp_colors; }

/* lamp l's colour as the game (or a mode) set it: the one we show is the game's remapped */
static uint32_t ac_orig(int t, int l)
{
    volatile uint32_t *T = ac_table(t);
    if (!T) return 0;
    if (l >= 0 && l < AC.nl && AC.seen[t][l] && T[l] == AC.shown[t][l]) return AC.shadow[t][l];
    return T[l];
}

/* what is shown for rgb: a colour of ours (own) keeps out of the project's map, not out of the preset */
static uint32_t ac_show(uint32_t rgb, int own) { return own && !(AC.cvd_on && AC.cvd) ? rgb : ac_pb(rgb); }

/* lamp l to the colour rgb (the game's kind), shown remapped */
static void ac_set(int t, int l, uint32_t rgb, int own)
{
    volatile uint32_t *T = ac_table(t);
    if (!T) return;
    if (l < 0 || l >= AC.nl || !ac_paints()) { T[l] = rgb; return; }
    uint32_t w = ac_show(rgb, own);
    AC.shadow[t][l] = rgb; AC.shown[t][l] = w; AC.seen[t][l] = 1; AC.own[t][l] = (unsigned char)own;
    T[l] = w;
    if (own && lc_on && !AC.cvd && t == 0 && (rgb & 0xffffffu) && AC.kept_logged < 4) {
        AC.kept_logged++;
        say("lamp colours: lamp %d keeps our own %06x", l, (unsigned)rgb);
    }
    if (AC.cvd && AC.put_logged < 8 && w != rgb) {
        AC.put_logged++;
        say("colour-blind inserts: a mode's lamp %d shown %06x for its %06x", l, (unsigned)w, (unsigned)rgb);
    }
}

/* each tick: a colour the game wrote since is its own, shown remapped; Off gives each lamp back its own */
static void ac_colour_tick(void)
{
    if (!ac_paints()) return;
    const char *what = AC.cvd_on && AC.cvd ? "colour-blind inserts" : "lamp colours";
    int n = 0;
    for (int t = 0; t < 2; t++) {
        volatile uint32_t *T = ac_table(t);
        if (!T) continue;
        for (int l = 0; l < AC.nl; l++) {
            uint32_t v = T[l];
            if (!AC.seen[t][l] || v != AC.shown[t][l]) { AC.shadow[t][l] = v; AC.seen[t][l] = 1; AC.own[t][l] = 0; }
            uint32_t w = ac_show(AC.shadow[t][l], AC.own[t][l]);
            if (w != AC.shadow[t][l]) n++;
            if (w != v) {
                if ((AC.cvd || lc_on) && AC.logged < 12 && t == 0) {
                    AC.logged++;
                    say("%s: lamp %d shown %06x for the game's %06x", what, l, (unsigned)w, (unsigned)AC.shadow[t][l]);
                }
                T[l] = w;
            }
            AC.shown[t][l] = w;
        }
    }
    time_t now = time(NULL);                                      /* the count, once in 10 s at most */
    if (n != AC.remapped && (AC.cvd != AC.said_cvd || now - AC.count_at >= 10)) {
        AC.said_cvd = AC.cvd; AC.count_at = now; AC.remapped = n; say("%s: %s, %d lamp colours shown remapped", what, AC.cvd ? ac_cvd_name[AC.cvd] : lc_on ? "on" : "Off", n);
    }
}

/* ------------------------------------------------------- PAD-2138: spoken scores, from the speak/ words */
static void ac_q(int w) { if (AC.n < AC_SAY_MAX) AC.q[AC.n++] = (unsigned char)w; }

static void ac_below_thousand(unsigned n)
{
    if (n >= 100) { ac_q((int)(n / 100)); ac_q(28); n %= 100; }
    if (n >= 20) { ac_q(20 + (int)(n / 10) - 2); n %= 10; }
    if (n) ac_q((int)n);
}

/* accessibility.number_words */
static void ac_number(unsigned long long n)
{
    static const unsigned long long scale[3] = {1000000000ull, 1000000ull, 1000ull};
    static const int word[3] = {31, 30, 29};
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

static int ac_words(void)
{
    if (AC.words) return AC.words > 0;
    AC.words = -1;
    if (!pm_mix()) return 0;
    *(void **)&AC.playing = dlsym(RTLD_DEFAULT, "Mix_Playing");
    if (!AC.playing) { say("spoken scores: no Mix_Playing - nothing said"); return 0; }
    for (int i = 0; i < AC_WORDS; i++) {
        char f[64], p[700];
        snprintf(f, sizeof f, "speak/speak_%02d_%s.wav", i, ac_word[i]);
        pm_path(p, sizeof p, f);
        void *rw = mx.RWFromFile(p, "rb");
        AC.chunk[i] = rw ? mx.LoadWAV_RW(rw, 1) : NULL;
        if (!AC.chunk[i]) { say("spoken scores: cannot load %s (%s) - nothing said", p, mx.GetError()); return 0; }
    }
    AC.words = 1;
    say("spoken scores: the %d words loaded from speak/", AC_WORDS);
    return 1;
}

/* "player p <score>" for each player p0..p1 (one with no points left out when several are asked); 0 nothing queued */
static int ac_say_scores(int p0, int p1, const char *why)
{
    if (AC.i < AC.n) return 0;                                    /* still saying the last */
    AC.n = AC.i = 0;
    for (int p = p0; p <= p1; p++) {
        long s = pm_player_score(p);
        if (s < 0 || (p0 != p1 && !s)) continue;
        ac_q(32); ac_q(p); ac_number((unsigned long long)s);
    }
    if (!AC.n) return 0;
    char text[600];
    int m = 0;
    for (int i = 0; i < AC.n && m < (int)sizeof text - 16; i++) m += snprintf(text + m, sizeof text - m, "%s%s", i ? " " : "", ac_word[AC.q[i]]);
    say("spoken scores: %s - says \"%s\"", why, text);
    AC.next_at = 0;
    return 1;
}

static void ac_speak_tick(double now)
{
    if (AC.i >= AC.n) return;
    if (!ac_words()) { AC.n = AC.i = 0; return; }
    int ch = pm_channel();
    if (ch < 0) { say("spoken scores: no mixer channel - nothing said"); AC.n = AC.i = 0; return; }
    if (AC.playing(ch)) { AC.next_at = now + AC_GAP; return; }
    if (now < AC.next_at) return;
    mx.Volume(ch, mx.Volume(1, -1));                              /* as loud as the game's speech */
    if (mx.PlayChannelTimed(ch, AC.chunk[AC.q[AC.i++]], 0, -1) < 0) {
        say("spoken scores: the mixer refused a word (%s) - the rest not said", mx.GetError()); AC.n = AC.i = 0; return;
    }
    AC.next_at = now + AC_GAP;
    if (AC.i >= AC.n) say("spoken scores: %d words played on channel %d", AC.n, ch);
}

/* the ball of player p (ball bu) ended: its score said, once a ball (a tilted ball ends at the tilt and again at its
 * bonus; the same player at the same score within 30 s is that ball again) */
static void ac_ball_end(int p, int bu, double now)
{
    if (!AC.spk_on || !AC.spk || p < 1 || p > 4) return;
    if (p == AC.said_up && bu == AC.said_ball) return;
    long s = pm_player_score(p);
    AC.said_up = p; AC.said_ball = bu;
    if (AC.last_at > 0 && p == AC.last_p && s == AC.last_score && now - AC.last_at < 30) {
        say("spoken scores: player %d's ball ended again at the same score - said once", p);
        return;
    }
    AC.last_p = p; AC.last_score = s; AC.last_at = now;
    ac_say_scores(p, p, "the ball ended");
}

/* lamp k of mode m as it should be now: its mode and colour (first: as the mode starts, set whatever it was). A pulse
 * or chase without a lamp_color shows the game's own colour, white when that is dark.  A chase's dark lamps are painted
 * black, not switched off: the game also keeps an on/off bit for each lamp, and lights a lamp in mode 0 whose bit is
 * set. */
static void pm_lamp_paint(const pm_mode_t *m, int k, double now, int first)
{
    int lit = k >= m->nl0, pat = lit ? m->shot_pat : m->r.pat, has = lit ? m->shot_has_rgb : m->has_rgb;     /* PAD-2493 */
    int l = m->lamps[k], mode = lit ? m->shot_mode : m->lamp_mode;
    static pmr_t shots;
    shots.pat = m->shot_pat; shots.rate = m->shot_rate;
    uint32_t rgb = has ? lit ? m->shot_rgb : m->rgb : PM.lamp_colors ? m->saved_rgb[k] : 0;
    int paints = pat == PMR_PULSE || pat == PMR_CHASE;
    if (paints && !rgb) rgb = 0x0f0f0f;
    if (pat == PMR_PULSE && !PM.lamp_colors) mode = 2;       /* no colours to move on this game: a slow blink */
    int moves = !(pat == PMR_PULSE && !PM.lamp_colors) && pmr_lamp(lit ? &shots : &m->r, lit ? k - m->nl0 : k, lit ? m->nlamps - m->nl0 : m->nl0, now - m->run_t0, rgb, &mode, &rgb);    /* PAD-2366: pulse, chase */
    if (pat == PMR_CHASE && !mode && PM.lamp_colors) { mode = 1; rgb = 0; }
    int ours = has || (moves && paints);
    if (ours && PM.lamp_colors) ac_set(0, l, rgb, 1);              /* PAD-2138: shown remapped */
    if (first || PM.lamp_modes[l] != (uint32_t)mode) PM.lamp_set((unsigned)l, (unsigned)mode);
    if (!PM.leff_modes || !PM.leff_colors) return;
    PM.leff_modes[l] = (uint32_t)mode;                            /* a lamp one of the game's shows owns */
    ac_set(1, l, ours ? rgb : PM.lamp_colors ? ac_orig(0, l) : ac_orig(1, l), ours);
}

/* The game's ball save timer (its timed mode's seconds), or NULL when it is not running. */
static uint8_t *pm_save_timer(void)
{
    if (!PM.tm_running || !PM.ball_save_mode || !PM.tm_running(PM.ball_save_mode)) return NULL;
    return *(uint8_t **)(PM.ball_save_mode + 0x88);
}

static void pm_save_add(pm_mode_t *m, int secs)
{
    if (!PM.save_add) return;
    if (!m->save_ours) {
        uint8_t *t = pm_save_timer();
        m->save_pre = t ? *t : 0;
        m->save_t0 = now_s();
    }
    m->save_ours += secs;
    PM.save_add((unsigned)secs);
    if (now_s() + secs > m->save_end) m->save_end = now_s() + secs;
}

static void pm_serve(int i)
{
    pm_mode_t *m = &PM.m[i];
    if (!PM.ball_set || !PM.live_balls) { say("modes: no multiball (the cfg has no place for the game's balls)"); m->mb_phase = 0; return; }
    int live = *PM.live_balls;
    if (live < m->mb_balls) PM.ball_set((unsigned)m->mb_balls);
    if (m->mb_save > 0) pm_save_add(m, m->mb_save);
    m->mb_phase = 2;
    m->mb_at = now_s();
    m->one_since = 0;
    if (m->nmb_on) m->clock = 0;                                   /* the time was to hit it: the balls are out */
    say("modes: %s multiball: %d balls in play, %d asked for, ball save %d s", m->title, live, m->mb_balls, m->mb_save);
}

#define PS_LOG(...) say("modes: " __VA_ARGS__)
#include "../jjp_emu/padsaved.h"             /* PAD-2133: saved progress, the store */
#include "pbblocks.h"
#include "pbcode.h"                          /* PAD-2495: a mode's own code */
#include "pbmix.h"                           /* PAD-2367: the ball and the game's sounds */
#include "pbsounds.h"
/* PAD-2497: themes.cfg's Theme row, last on the page. Its number goes to PADVM_DIR/pad_theme, which the screen program
 * reads at each picture and clip it opens (padthemes.h); a theme's music mode goes on as it is picked. */
#include "../jjp_emu/padcalendar.h"          /* PAD-2577: themes by date */
static struct { int row, music[9]; char over[128], mover[128]; struct cal cal; } TH = { .row = -1 };

static void th_load(void)
{
    char p[720], ln[4096];
    pm_path(p, sizeof p, "themes.cfg");
    FILE *f = role == 1 && TH.row < 0 ? fopen(p, "r") : NULL;
    if (!f) return;
    while (fgets(ln, sizeof ln, f)) {
        int t, m;
        ln[strcspn(ln, "\r\n")] = 0;
        if (cal_line(&TH.cal, ln)) continue;
        if (sscanf(ln, "music\t%d\t%d", &t, &m) == 2 && t >= 1 && t <= 8) TH.music[t] = m;
        if (strncmp(ln, "names\t", 6) || TH.row >= 0) continue;
        char *s = strchr(ln + 6, '\t'), v[1024];
        if (!s || !strchr(++s, '|')) continue;                    /* one theme: nothing to pick */
        for (char *c = s; *c; c++) *c = *c == ',' ? ' ' : *c == '|' ? ',' : *c;
        snprintf(v, sizeof v, "theme|0|0|%.900s|Theme|Changes the game's pictures, clips and music.", s);
        ms_cfg(v);
        TH.row = MS.n - 1;
    }
    fclose(f);
}

/* PAD-2577: pad_settings.cfg read: the theme whose dates hold today goes on, over the operator's saved one */
static void th_calendar(void)
{
    struct cal *c = &TH.cal;
    if (TH.row < 0) return;
    int was = MS.r[TH.row].i + 1;
    if (c->n) cal_clock(c);
    cal_skips(c, TH.over, c->skip);
    cal_skips(c, TH.mover, c->mskip);
    int t = cal_start(c, was, &PS.mode, TH.music, PS.n);
    if (t <= MS.r[TH.row].n) MS.r[TH.row].i = t - 1;
    if (!c->n) return;
    if (!c->today) say("themes by date: the machine's clock says %d, so it was never set: no theme is put on by date", c->year);
    else if (c->on) say("themes by date: today is %u: theme %d is worn (the operator's pick, theme %d, is kept)", c->today, t, was);
    else say("themes by date: today is %u: no theme is put on by date%s%s", c->today, *TH.over ? ", the operator picked over " : "", TH.over);
}

static void th_put(int picked)
{
    if (TH.row < 0) return;
    char p[720], tmp[740], over[128];
    int t = MS.r[TH.row].i + 1;
    unsigned skip[CAL_THEMES + 1];
    pm_path(p, sizeof p, "pad_theme");
    snprintf(tmp, sizeof tmp, "%s.tmp", p);
    FILE *f = fopen(tmp, "w");
    int keep = cal_keep(&TH.cal, t, skip);                        /* PAD-2577: the other program works the dates out too */
    if (f) { fprintf(f, "%d %s\n", keep, cal_text(skip, over, sizeof over)); fclose(f); }
    if (!f || rename(tmp, p)) say("themes: NOT saved (%s: %s)", p, strerror(errno));
    if (picked && PS.n >= 2) PS.mode = cal_music(&TH.cal, t, PS.mode, TH.music, PS.n);
    say("themes: theme %d \"%s\" of %d on", t, MS.r[TH.row].val[t - 1], MS.r[TH.row].n);
}
static int pm_music_mode(void) { return PS.n >= 2 ? PS.mode : 1; }   /* PAD-2492 */

/* ------------------------------------------------------- PAD-2130: handicap, difficulty and the operator's page */
#define PL_HOLD 5.0
#define PL_IDLE 20
static const int pl_df_time[5] = {125, 110, 100, 90, 75};
static const char *const pl_df_name[5] = {"Very Easy", "Easy", "Medium", "Hard", "Extra Hard"};
static const char *const pl_df_key[5] = {"very_easy", "easy", "medium", "hard", "extra_hard"};

static int pl_clamp(int v, int lo, int hi) { return v < lo ? lo : v > hi ? hi : v; }

/* mkjjpmodes.level_scale: n by the two shares (percent), at least 1; 0 stays 0 */
static int pl_scale(int n, int a, int b)
{
    if (n <= 0) return n;
    long x = ((long)n * a * b + 5000) / 10000;
    return x < 1 ? 1 : (int)x;
}

/* the handicap of the player up: the one that came with their name (PAD-2690), else the operator's */
static int pl_hc(int up)
{
    if (!PL.hc_on || PL.cp_game || up < 1 || up > 4) return 0;
    int named = names_level(up);
    return named ? named : PL.hc[up - 1];
}
static int pl_th(int up) { return pl_hc_time[pl_hc(up) + 3]; }
static int pl_td(void) { return PL.df_on && !PL.cp_game ? pl_df_time[PL.df] : 100; }   /* PAD-2131: Medium */

/* the hits mode m needs to start for the player up */
static int pl_need(pm_mode_t *m, int up)
{
    if (m->hc_off || m->b_start_count <= 1) return m->start_count;
    int n = PL.hc_on || PL.df_on ? pl_scale(m->b_start_count, 200 - pl_th(up), 200 - pl_td()) : m->b_start_count;
    return cd_scale(n, up, 1);                                    /* PAD-2496: the player's character */
}

/* mode m starting for the player up: its time, shots and saves by the levels */
static void pl_levels(pm_mode_t *m, int up)
{
    if (m->hc_off || !(PL.hc_on || PL.df_on)) return;
    int th = pl_th(up), td = pl_td(), ch = 200 - th, cd = 200 - td;
    m->seconds = pl_scale(m->b_seconds, th, td);
    m->complete = pl_scale(m->b_complete, ch, cd);
    m->start_count = pl_need(m, up);
    m->ball_save = pl_clamp(pl_scale(m->b_ball_save, th, td), 0, 120);
    m->mb_save = pl_clamp(pl_scale(m->b_mb_save, th, td), 0, 120);
    say("modes: \"%s\": player %d handicap %+d, difficulty %s: %d s (%d), shots to finish %d (%d), starts %d (%d), "
        "ball save %d s (%d), multiball save %d s (%d)", m->title, up, pl_hc(up), pl_df_name[PL.cp_game ? 2 : PL.df], m->seconds,
        m->b_seconds, m->complete, m->b_complete, m->start_count, m->b_start_count, m->ball_save, m->b_ball_save,
        m->mb_save, m->b_mb_save);
}

static const char *const pl_co_name[3] = {"Off", "Co-op", "Teams"};
static const char *const pl_co_key[3] = {"off", "coop", "teams"};

static const char *const pl_sv_name[2] = {"Keep", "Clear"};      /* PAD-2133 */
static const char *const pl_sv_key[2] = {"keep", "clear"};

static const char *const pl_cp_name[2] = {"Off", "On"};          /* PAD-2131 */
static const char *const pl_cp_key[2] = {"off", "on"};

static int pl_rows(void)
{
    return (PL.hc_on ? 4 : 0) + (PL.df_on ? 1 : 0) + (PL.co_style ? 1 : 0) + (PL.sv_on ? 1 : 0) + (PL.cp_on ? 1 : 0)
         + (PL.ip_on ? 1 : 0) + (QH.have ? 1 : 0) + ps_rows()                        /* PAD-2164 */ + (PR.on ? 3 : 0)                           /* PAD-2132: practice's three */
         + (AC.cvd_on ? 1 : 0) + (AC.spk_on ? 1 : 0)             /* PAD-2138: Color Blind, Spoken Scores */
         + MS.n;                                                  /* PAD-2367: the modes' own, last */
}

/* PAD-2137: what the page's row is: 0 a player's handicap, 1 the difficulty, 2 Co-op Play, 3 Saved Progress (PAD-2133);
   PAD-2134: 4 Music Mode, 5 a music mode's loudness (pl_loud: which); PAD-2131: 9 Prolonged Competition, after
   Saved Progress */
static int pl_kind(int row)
{
    int nh = PL.hc_on ? 4 : 0, nd = PL.df_on ? 1 : 0, nc = PL.co_style ? 1 : 0, ns = PL.sv_on ? 1 : 0;
    int b = nh + nd + nc + ns, np = PL.cp_on ? 1 : 0, ni = PL.ip_on ? 1 : 0, nq = QH.have ? 1 : 0;
    int tail = pl_rows() - (AC.cvd_on ? 1 : 0) - (AC.spk_on ? 1 : 0) - MS.n;
    if (row >= pl_rows() - MS.n) return 13;                      /* PAD-2367 */
    if (row >= tail) return row == tail && AC.cvd_on ? 10 : 11;   /* PAD-2138: 10 Color Blind, 11 Spoken Scores */
    if (PR.on && row >= tail - 3) return 6 + row - (tail - 3);   /* PAD-2132: 6 Practice Mode, 7 its ball
                                                                    save, 8 its auto quit */
    return row < nh ? 0 : row < nh + nd ? 1 : row < nh + nd + nc ? 2 : row < b ? 3 : row < b + np ? 9   /* PAD-2131: 9 Prolonged */
         : row < b + np + ni ? 12                                  /* Competition; PAD-2164: 12 Inactivity Pauses Timers */
         : row < b + np + ni + nq ? 14                             /* PAD-2488: Quiet Hours */
         : row == b + np + ni + nq ? 4 : 5;
}

static void pl_save(void);

/* PAD-2133: SAVED PROGRESS reads Clear (its default, so a new machine starts empty, or the operator's pick on the
 * page): every saved value goes, and the row reads Keep again. Checked at boot and when the page closes. */
static void pl_saved_check(const char *when)
{
    if (!PL.sv_on || PL.sv != 1) return;
    ps_clear("SAVED PROGRESS read Clear");
    PL.sv = 0;
    pl_save();
    say("modes: saved progress: cleared (SAVED PROGRESS read Clear, %s); the row is Keep again", when);
}

/* PAD-2132: a practice row's seconds, to its steps (0 Off) */
static int pr_step(int s, int step, int top)
{
    if (s <= 0) return 0;
    s = (s + step / 2) / step * step;
    return s < step ? step : s > top ? top : s;
}

static int pl_loud(int row)
{
    return row - (PL.hc_on ? 4 : 0) - (PL.df_on ? 1 : 0) - (PL.co_style ? 1 : 0) - (PL.sv_on ? 1 : 0) - (PL.cp_on ? 1 : 0)
         - (PL.ip_on ? 1 : 0) - (QH.have ? 1 : 0);                 /* PAD-2164, PAD-2488 */
}

/* PAD-2131: the game's own competition flag, tournament_mode_enabled, found by the one function that sets it from the
 * game's adjustment: tournament_start_game, "movzbl adjust(%rip),%eax; or %al,flag(%rip); ret" (0f b6 05 d32 08 05
 * d32 c3). It counts only when the shape is there once and both places are in a writable part of the program. */
static void pl_cp_find(const uint8_t *b, uint32_t n, uintptr_t bias)
{
    const Elf64_Ehdr *eh = (const Elf64_Ehdr *)b;
    if (eh->e_phoff + (uint64_t)eh->e_phnum * sizeof(Elf64_Phdr) > n) return;
    const Elf64_Phdr *ph = (const Elf64_Phdr *)(b + eh->e_phoff);
    uint64_t got = 0;
    int hits = 0;
    for (int s = 0; s < eh->e_phnum; s++) {
        if (ph[s].p_type != PT_LOAD || !(ph[s].p_flags & PF_X) || ph[s].p_offset + ph[s].p_filesz > n) continue;
        for (uint64_t o = ph[s].p_offset; o + 14 <= ph[s].p_offset + ph[s].p_filesz; o++) {
            if (b[o] != 0x0f || b[o + 1] != 0xb6 || b[o + 2] != 0x05 || b[o + 7] != 0x08 || b[o + 8] != 0x05
                || b[o + 13] != 0xc3) continue;
            uint64_t va = ph[s].p_vaddr + (o - ph[s].p_offset);
            int32_t d1, d2;
            memcpy(&d1, b + o + 3, 4);
            memcpy(&d2, b + o + 9, 4);
            uint64_t src = va + 7 + (int64_t)d1, dst = va + 13 + (int64_t)d2;
            int ok = 0;
            for (int w = 0; w < eh->e_phnum; w++)
                if (ph[w].p_type == PT_LOAD && (ph[w].p_flags & PF_W)) {
                    if (src >= ph[w].p_vaddr && src < ph[w].p_vaddr + ph[w].p_memsz) ok |= 1;
                    if (dst >= ph[w].p_vaddr && dst < ph[w].p_vaddr + ph[w].p_memsz) ok |= 2;
                }
            if (ok == 3) { got = dst; hits++; }
        }
    }
    if (hits == 1) {
        PL.cp_flag = (volatile uint8_t *)(uintptr_t)(got + bias);
        say("competition: the game's own competition flag found at %lx", (unsigned long)got);
    } else say("competition: the game's own competition flag not found (%d places): competition games still get no "
               "handicap and no co-op", hits);
}

/* PAD-2131: each tick, game process: while the row reads On the game's own competition rules stay on (its fair, set
 * shots), as an operator turning on the game's tournament play; Off gives the flag back to the game once */
static void pl_cp_tick(void)
{
    if (!PL.cp_on || !PL.cp_flag) return;
    if (PL.cp) {
        if (!*PL.cp_flag) *PL.cp_flag = 1;
        if (!PL.cp_held) { PL.cp_held = 1; say("competition: the game's own competition rules on"); }
    } else if (PL.cp_held) {
        PL.cp_held = 0;
        *PL.cp_flag = 0;
        say("competition: the game's own competition rules back to the game's setting");
    }
}

/* PAD-2164: INACTIVITY PAUSES TIMERS. In one-ball play, IP_SECONDS with no playfield switch (the trough, shooter,
 * flippers, Start and the cabinet buttons are not play: mkpbmodes lists them) holds the game's own timers and our mode
 * clocks; the next playfield switch lets them go. The game's lever is its timer_lock_count, the count its own
 * timer_lock() adds to: we add one and take back only ours, so the game's own holds stand. No timer_lock in the cfg
 * (an old build without pause_timer.c): only our clocks wait. */
#define IP_HELP "Timers wait after 6 seconds with no play. On by default."
#define IP_SECONDS 6.0

static void ip_hold(int on, const char *why)
{
    if (on == PL.ip_held) return;
    PL.ip_held = on;
    if (PL.ip_lock) {
        if (on && *PL.ip_lock < 255) (*PL.ip_lock)++;
        else if (!on && *PL.ip_lock > 0) (*PL.ip_lock)--;
    }
    if (on) say("modes: idle_pause: no switch for %.0f s - timers paused%s", IP_SECONDS,
                PL.ip_lock ? "" : " (our clocks only: no timer_lock in the cfg)");
    else say("modes: idle_pause: timers resume (%s)", why);
}

static void ip_saw(int sw)
{
    if (!PL.ip_on || sw < 0 || sw > 255 || PL.ip_skip[sw]) return;
    PL.ip_last = now_s();
    if (PL.ip_held) ip_hold(0, "a playfield switch");
}

static void ip_tick(int live)
{
    static double was;
    double now = now_s(), dt = was > 0 && now > was ? now - was : 0;
    was = now;
    if (!PL.ip_on) return;
    if (!live || !PL.ip || PG.on || (PM.live_balls && *PM.live_balls > 1)) {      /* PG.on: a mode holds the ball, so no switch can come */
        if (PL.ip_held) ip_hold(0, !live ? "the ball is over" : !PL.ip ? "the row is Off" : PG.on ? "a mode holds the ball" : "multiball");
        PL.ip_last = now;                                         /* the count starts again from here */
        return;
    }
    if (PL.ip_last <= 0) PL.ip_last = now;
    if (PL.ip_held) {                                             /* our mode clocks wait too */
        for (int i = 0; i < PM.n; i++)
            if (PM.m[i].on && PM.m[i].clock) PM.m[i].t_end += dt;
        return;
    }
    if (now - PL.ip_last >= IP_SECONDS) ip_hold(1, "");
}

/* $PADVM_DIR/pad_settings.cfg: the operator's choices, over title.cfg's */
static void pl_load(void)
{
    ps_load();                                                    /* PAD-2134: its rows, from sounds.cfg */
    th_load();                                                    /* PAD-2497: its row, from themes.cfg */
    snprintf(PL.path, sizeof PL.path, "%s/pad_settings.cfg", PM.dir);
    FILE *f = fopen(PL.path, "r");
    int got = 0;
    if (f) {
        char ln[160], k[40], v[40];
        while (fgets(ln, sizeof ln, f)) {
            if (sscanf(ln, "theme_skip = %127s", TH.over) == 1 || sscanf(ln, "music_skip = %127s", TH.mover) == 1) continue;   /* PAD-2577 */
            if (ms_load(ln)) { got = 1; continue; }               /* PAD-2367 */
            if (sscanf(ln, " %39[a-z0-9_] = %39s", k, v) != 2) continue;
            int n;
            if (sscanf(k, "hcap%d", &n) == 1 && n >= 1 && n <= 4) { PL.hc[n - 1] = pl_clamp(atoi(v), -3, 3); got = 1; }
            else if (!strcmp(k, "difficulty")) {
                for (int i = 0; i < 5; i++) if (!strcmp(v, pl_df_key[i])) { PL.df = i; got = 1; }
            } else if (!strcmp(k, "coop") && PL.co_style) {             /* PAD-2137 */
                for (int i = 0; i < 3; i++) if (!strcmp(v, pl_co_key[i])) { PL.co = i; got = 1; }
            } else if (!strcmp(k, "music_mode") && PS.n >= 2) { PS.mode = pl_clamp(atoi(v), 1, PS.n); got = 1; }   /* PAD-2134 */
            else if (sscanf(k, "mloud%d", &n) == 1 && n >= 1 && n <= PS.n) { PS.loud[n] = pl_clamp(atoi(v), -12, 12); got = 1; }
            else if (!strcmp(k, "saved_progress")) {                  /* PAD-2133 */
                for (int i = 0; i < 2; i++) if (!strcmp(v, pl_sv_key[i])) { PL.sv = i; got = 1; }
            } else if (!strcmp(k, "competition") && PL.cp_on) {        /* PAD-2131 */
                for (int i = 0; i < 2; i++) if (!strcmp(v, pl_cp_key[i])) { PL.cp = i; got = 1; }
            } else if (!strcmp(k, "idle_pause") && PL.ip_on) {         /* PAD-2164 */
                for (int i = 0; i < 2; i++) if (!strcmp(v, pl_cp_key[i])) { PL.ip = i; got = 1; }
            } else if (!strcmp(k, "quiet_hours") && QH.have) { QH.row = !strcmp(v, "on"); got = 1;   /* PAD-2488 */
            } else if (!strcmp(k, "practice") && PR.on) { PR.en = strcmp(v, "off") != 0; got = 1; }   /* PAD-2132 */
            else if (!strcmp(k, "prsave") && PR.on) { PR.save = pr_step(atoi(v), PR_SAVE_STEP, PR_SAVE_TOP); got = 1; }
            else if (!strcmp(k, "prquit") && PR.on) { PR.quit = pr_step(atoi(v), PR_QUIT_STEP, PR_QUIT_TOP); got = 1; }
            else if (!strcmp(k, "colour_blind") && AC.cvd_on) {       /* PAD-2138 */
                for (int i = 0; i < 3; i++) if (!strcmp(v, ac_cvd_key[i])) { AC.cvd = i; got = 1; }
            } else if (!strcmp(k, "spoken_scores") && AC.spk_on) { AC.spk = !strcmp(v, "on"); got = 1; }
        }
        fclose(f);
    }
    th_calendar();                                                /* PAD-2577 */
    int saved = 0;                                                /* PAD-2133: a mode keeping values on the machine */
    for (int i = 0; i < PM.n; i++) if (PM.m[i].b && PM.m[i].b->nsaved) saved = 1;
    if (role == 1 && (saved || PL.sv_on)) {
        char sp[700];
        pm_path(sp, sizeof sp, "pad_saved.progress");
        PB.keeps = 1;                                              /* PAD-2746 */
        ps_init(sp);
        pl_saved_check("boot");
    }
    if (role == 1 && PL.cp_on) {                                  /* PAD-2131: until it is switched off */
        if (PL.cp) { PL.cp = 0; pl_save(); say("competition: power on - row was On, now Off"); }
        else say("competition: power on - the row is Off");
    }
    th_put(0);
    for (int i = 0; i < 4; i++) PL.hc[i] = pl_clamp(PL.hc[i], -3, 3);
    PL.df = pl_clamp(PL.df, 0, 4);
    if (!pl_rows()) return;
    if (PS.n >= 2)
        say("sounds: music mode %d \"%s\" of %d, its loudness %+d dB (%s)", PS.mode, PS.name[PS.mode], PS.n,
            PS.loud[PS.mode], got ? PL.path : "nothing saved");
    say("modes: handicap %s%+d %+d %+d %+d, difficulty %s, co-op play %s (title.cfg, then %s)", PL.hc_on ? "" : "off ",
        PL.hc[0], PL.hc[1], PL.hc[2], PL.hc[3], PL.df_on ? pl_df_name[PL.df] : "off",
        PL.co_style ? pl_co_name[PL.co] : "no row", got ? PL.path : "nothing saved");
    if (PL.btn[0] >= 0 && PL.btn[1] >= 0)
        say("modes: settings page ready: hold switches %d and %d (the flipper buttons) for 5 s in attract",
            PL.btn[0], PL.btn[1]);
}

static void pl_save(void)
{
    char tmp[740];
    snprintf(tmp, sizeof tmp, "%s.tmp", PL.path);
    FILE *f = fopen(tmp, "w");
    if (!f) { say("modes: settings page: NOT saved (%s: %s)", tmp, strerror(errno)); return; }
    fprintf(f, "# PAD custom mode settings, changed on the machine (PAD-2130)\n");
    for (int i = 0; i < 4; i++) fprintf(f, "hcap%d = %d\n", i + 1, PL.hc[i]);
    fprintf(f, "difficulty = %s\n", pl_df_key[PL.df]);
    if (PL.co_style) fprintf(f, "coop = %s\n", pl_co_key[PL.co]);    /* PAD-2137 */
    char over[128];                                               /* PAD-2577: the operator's picks, never what is worn for its dates */
    unsigned skip[CAL_THEMES + 1];
    int at = TH.row < 0 ? 1 : MS.r[TH.row].i + 1;
    if (PS.n >= 2) {                                              /* PAD-2134 */
        fprintf(f, "music_mode = %d\n", cal_keep_music(&TH.cal, at, PS.mode, skip));
        if (*cal_text(skip, over, sizeof over)) fprintf(f, "music_skip = %s\n", over);
        for (int m = 1; m <= PS.n; m++) fprintf(f, "mloud%d = %d\n", m, PS.loud[m]);
    }
    if (PL.sv_on) fprintf(f, "saved_progress = %s\n", pl_sv_key[PL.sv]);   /* PAD-2133 */
    if (PL.cp_on) fprintf(f, "competition = %s\n", pl_cp_key[PL.cp]);      /* PAD-2131 */
    if (PL.ip_on) fprintf(f, "idle_pause = %s\n", pl_cp_key[PL.ip]);       /* PAD-2164 */
    if (QH.have) fprintf(f, "quiet_hours = %s\n", pl_cp_key[QH.row]);      /* PAD-2488 */
    if (PR.on) fprintf(f, "practice = %s\nprsave = %d\nprquit = %d\n", PR.en ? "on" : "off", PR.save, PR.quit);
    if (AC.cvd_on) fprintf(f, "colour_blind = %s\n", ac_cvd_key[AC.cvd]);      /* PAD-2138 */
    if (AC.spk_on) fprintf(f, "spoken_scores = %s\n", AC.spk ? "on" : "off");
    int keep = cal_keep(&TH.cal, at, skip);
    if (*cal_text(skip, over, sizeof over)) fprintf(f, "theme_skip = %s\n", over);
    for (int i = 0; i < MS.n; i++) fprintf(f, "set.%s = %d\n", MS.r[i].id, i == TH.row ? keep - 1 : MS.r[i].i);   /* PAD-2367 */
    fclose(f);
    if (rename(tmp, PL.path)) say("modes: settings page: NOT saved (%s: %s)", PL.path, strerror(errno));
}

static void pm_start(int i, const char *why);
#include "pbtypes.h"                                              /* PAD-2367: game types and score tables */

/* the page on the screen: the shared menu, its choices this row's values */
static void pl_show(void)
{
    int kind = pl_kind(PL.row), hcrow = kind == 0;
    PM.sh->menu_help[0] = 0;
    if (kind == 13) {                                             /* PAD-2367: 7 of its values about the one it has */
        ms_row_t *r = &MS.r[PL.row - (pl_rows() - MS.n)];
        int n = r->n < 7 ? r->n : 7, lo = pl_clamp(r->i - 3, 0, r->n - n);
        snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "%s", r->label);
        for (int j = 0; j < n; j++) snprintf(PM.sh->menu.item[j], sizeof PM.sh->menu.item[j], "%s", r->val[lo + j]);
        snprintf(PM.sh->menu_help, sizeof PM.sh->menu_help, "%s", r->help);
        PM.sh->menu.n = n;
        PM.sh->menu.sel = r->i - lo;
        PM.sh->menu.rgb = 0x40c0ff;
        PM.sh->menu.secs = PL.secs;
        snprintf(PM.sh->menu_hint, sizeof PM.sh->menu_hint, "%d of %d   LEFT: NEXT   RIGHT: CHANGE   BOTH: SAVE",
                 PL.row + 1, pl_rows());
        PM.sh->menu.on = 1;
        PM.sh->seq++;
        return;
    }
    if (hcrow) snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "PLAYER %d HANDICAP  (%d of %d)", PL.row + 1,
                        PL.row + 1, pl_rows());
    else if (kind == 1) snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "CUSTOM MODE DIFFICULTY  (%d of %d)",
                                 PL.row + 1, pl_rows());
    else if (kind == 2) snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "CO-OP PLAY  (%d of %d)", PL.row + 1,
                                 pl_rows());
    else if (kind == 3) snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "SAVED PROGRESS  (%d of %d)", PL.row + 1, pl_rows());
    else if (kind == 9) snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "PROLONGED COMPETITION  (%d of %d)",
                                 PL.row + 1, pl_rows());
    else if (kind == 12) snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "INACTIVITY PAUSES TIMERS  (%d of %d)",
                                  PL.row + 1, pl_rows());       /* PAD-2164 */
    else if (kind == 14) snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "QUIET HOURS  (%d of %d)", PL.row + 1,
                                  pl_rows());                     /* PAD-2488 */
    else if (kind == 4) snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "MUSIC MODE  (%d of %d)", PL.row + 1,
                                 pl_rows());
    else if (kind >= 6 && kind <= 8) snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "%s  (%d of %d)",   /* PAD-2132 */
                                 kind == 6 ? "PRACTICE MODE" : kind == 7 ? "PRACTICE BALL SAVE" : "PRACTICE AUTO QUIT",
                                 PL.row + 1, pl_rows());
    else snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "MODE %d LOUDNESS  (%d of %d)", pl_loud(PL.row),
                  PL.row + 1, pl_rows());
    if (kind == 10 || kind == 11) {                                         /* PAD-2138 */
        snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "%s  (%d of %d)", kind == 10 ? "COLOR BLIND" : "SPOKEN SCORES",
                 PL.row + 1, pl_rows());
        int n = kind == 10 ? 3 : 2;
        for (int j = 0; j < n; j++)
            snprintf(PM.sh->menu.item[j], sizeof PM.sh->menu.item[j], "%s", kind == 10 ? ac_cvd_name[j] : ac_spk_name[j]);
        PM.sh->menu.n = n;
        PM.sh->menu.sel = kind == 10 ? AC.cvd : AC.spk;
        PM.sh->menu.rgb = 0x40c0ff;
        PM.sh->menu.secs = PL.secs;
        snprintf(PM.sh->menu_hint, sizeof PM.sh->menu_hint, "LEFT: NEXT   RIGHT: CHANGE   BOTH: SAVE");
        PM.sh->menu.on = 1;
        PM.sh->seq++;
        return;
    }
    if (kind >= 6 && kind <= 8) {                                           /* PAD-2132: Off / On; seconds: 7 about the value */
        int step = kind == 7 ? PR_SAVE_STEP : PR_QUIT_STEP, nv = (kind == 7 ? PR_SAVE_TOP : PR_QUIT_TOP) / step + 1;
        int cur = kind == 6 ? PR.en : (kind == 7 ? PR.save : PR.quit) / step;
        int lo = kind == 6 ? 0 : pl_clamp(cur - 3, 0, nv - 7), n = kind == 6 ? 2 : 7;
        for (int j = 0; j < n; j++) {
            int v = (lo + j) * step;
            if (kind == 6) snprintf(PM.sh->menu.item[j], sizeof PM.sh->menu.item[j], "%s", j ? "ON" : "OFF");
            else if (!v) snprintf(PM.sh->menu.item[j], sizeof PM.sh->menu.item[j], "OFF");
            else snprintf(PM.sh->menu.item[j], sizeof PM.sh->menu.item[j], "%d S", v);
        }
        PM.sh->menu.n = n;
        PM.sh->menu.sel = cur - lo;
        PM.sh->menu.rgb = 0x40c0ff;
        PM.sh->menu.secs = PL.secs;
        snprintf(PM.sh->menu_hint, sizeof PM.sh->menu_hint, "LEFT: NEXT   RIGHT: CHANGE   BOTH: SAVE");
        PM.sh->menu.on = 1;
        PM.sh->seq++;
        return;
    }
    /* PAD-2134: Music Mode's choices are the modes' names; a loudness shows 7 of its -12..+12 dB about its value */
    int lm = kind == 5 ? pl_loud(PL.row) : 0, lo = kind == 5 ? pl_clamp(PS.loud[lm] - 3, -12, 6) : 0;
    int n = hcrow ? 7 : kind == 1 ? 5 : kind == 2 ? 3 : kind == 3 || kind == 9 || kind == 12 || kind == 14 ? 2 : kind == 4 ? PS.n : 7;
    for (int j = 0; j < n; j++) {
        if (hcrow) snprintf(PM.sh->menu.item[j], sizeof PM.sh->menu.item[j], "%+d", j - 3);
        else if (kind == 4) snprintf(PM.sh->menu.item[j], sizeof PM.sh->menu.item[j], "%s", PS.name[j + 1]);
        else if (kind == 5) snprintf(PM.sh->menu.item[j], sizeof PM.sh->menu.item[j], "%+d dB", lo + j);
        else snprintf(PM.sh->menu.item[j], sizeof PM.sh->menu.item[j], "%s",
                      kind == 1 ? pl_df_name[j] : kind == 2 ? pl_co_name[j] : kind == 9 || kind == 12 || kind == 14 ? pl_cp_name[j] : pl_sv_name[j]);
    }
    PM.sh->menu.n = n;
    PM.sh->menu.sel = hcrow ? PL.hc[PL.row] + 3 : kind == 1 ? PL.df : kind == 2 ? PL.co : kind == 3 ? PL.sv
                    : kind == 9 ? PL.cp : kind == 12 ? PL.ip : kind == 14 ? QH.row
                    : kind == 4 ? PS.mode - 1 : PS.loud[lm] - lo;
    PM.sh->menu.rgb = 0x40c0ff;
    PM.sh->menu.secs = PL.secs;
    snprintf(PM.sh->menu_hint, sizeof PM.sh->menu_hint, "LEFT: NEXT   RIGHT: CHANGE   BOTH: SAVE");
    PM.sh->menu.on = 1;
    PM.sh->seq++;
}

static void pl_close(const char *why)
{
    PL.open = PL.opening = PL.chord = 0;
    pl_save();
    PM.sh->menu.on = 0;
    PM.sh->menu_help[0] = 0;                                      /* PAD-2367 */
    PM.sh->menu_hint[0] = 0;
    PM.sh->seq++;
    say("modes: settings page: CLOSED (%s), saved to %s: handicap %+d %+d %+d %+d, difficulty %s, co-op play %s", why,
        PL.path, PL.hc[0], PL.hc[1], PL.hc[2], PL.hc[3], pl_df_name[PL.df], PL.co_style ? pl_co_name[PL.co] : "no row");
    if (PS.n >= 2) say("sounds: music mode %d \"%s\", its loudness %+d dB", PS.mode, PS.name[PS.mode], PS.loud[PS.mode]);
    if (PL.sv_on) say("modes: settings page: saved progress %s", pl_sv_name[PL.sv]);
    if (PL.cp_on) say("modes: settings page: prolonged competition %s", pl_cp_name[PL.cp]);   /* PAD-2131 */
    if (PL.ip_on) say("modes: settings page: inactivity pauses timers %s", pl_cp_name[PL.ip]);   /* PAD-2164 */
    if (QH.have) say("modes: settings page: quiet hours %s", pl_cp_name[QH.row]);   /* PAD-2488 */
    if (PR.on) say("modes: settings page: practice mode %s, its ball save %d s, auto quit %d s (0 Off)",
                   PR.en ? "On" : "Off", PR.save, PR.quit);
    if (AC.cvd_on) say("modes: settings page: color blind %s", ac_cvd_name[AC.cvd]);   /* PAD-2138 */
    if (AC.spk_on) say("modes: settings page: spoken scores %s", ac_spk_name[AC.spk]);
    pl_saved_check("the settings page");                         /* PAD-2133 */
}

/* each tick, game process: the hold that opens the page, then its presses (each acts on its release) */
static void pl_tick(int in_game)
{
    if (!pl_rows() || PL.btn[0] < 0 || PL.btn[1] < 0 || PL.btn[0] > 255 || PL.btn[1] > 255 || !PM.sh) return;
    double now = now_s();
    int d[2] = {PL.down[PL.btn[0]], PL.down[PL.btn[1]]};
    if (!PL.open) {
        if (d[0] && d[1] && !in_game && PB.menu_i < 0 && !gt_entering()) {   /* PAD-2367: both flippers take a letter */
            if (PL.held_at <= 0) PL.held_at = now;
            else if (now - PL.held_at >= PL_HOLD) {
                PL.open = PL.opening = 1; PL.row = 0; PL.last = now; PL.held_at = 0; PL.secs = PL_IDLE;
                say("modes: settings page: OPEN");
                pl_show();
            }
        } else PL.held_at = 0;
        PL.was[0] = d[0]; PL.was[1] = d[1];
        return;
    }
    if (in_game) { pl_close("a game started"); return; }
    if (d[0] && d[1]) PL.chord = 1;
    for (int k = 0; k < 2 && PL.open; k++) {
        if (d[k] == PL.was[k]) continue;
        PL.last = now;
        if (d[k]) continue;                                       /* made: it acts when it opens again */
        if (PL.chord || PL.opening) {
            if (!d[0] && !d[1]) {
                if (PL.opening) PL.opening = 0;
                else pl_close("both flippers");
                PL.chord = 0;
                break;                                            /* both let go in one tick: the second is no press */
            }
            continue;
        }
        int kind = pl_kind(PL.row);
        if (k == 0) PL.row = (PL.row + 1) % pl_rows();
        else if (kind == 13) {                                    /* PAD-2367 */
            ms_row_t *r = &MS.r[PL.row - (pl_rows() - MS.n)];
            r->i = (r->i + 1) % r->n;
            say("modes: settings page: %s = %s", r->label, r->val[r->i]);
            if (r == &MS.r[TH.row < 0 ? MS.n : TH.row]) th_put(1);  /* PAD-2497 */
        }
        else if (kind == 10) {                                    /* PAD-2138 */
            AC.cvd = (AC.cvd + 1) % 3; AC.logged = 0;
            say("modes: settings page: Color Blind = %s", ac_cvd_name[AC.cvd]);
        } else if (kind == 11) {
            AC.spk = !AC.spk;
            say("modes: settings page: Spoken Scores = %s", ac_spk_name[AC.spk]);
        }
        else if (kind == 14) {                                    /* PAD-2488: at once, to hear it */
            QH.row = !QH.row; QH.next = 0;
            say("modes: settings page: Quiet Hours = %s", pl_cp_name[QH.row]);
        }
        else if (kind == 6) { PR.en = !PR.en; say("modes: settings page: Practice Mode = %s", PR.en ? "On" : "Off"); }
        else if (kind == 7) {                                     /* PAD-2132 */
            PR.save = PR.save >= PR_SAVE_TOP ? 0 : PR.save + PR_SAVE_STEP;
            say("modes: settings page: Practice Ball Save = %d s", PR.save);
        } else if (kind == 8) {
            PR.quit = PR.quit >= PR_QUIT_TOP ? 0 : PR.quit + PR_QUIT_STEP;
            say("modes: settings page: Practice Auto Quit = %d s", PR.quit);
        } else if (kind == 4) {                                     /* PAD-2134 */
            PS.mode = PS.mode % PS.n + 1;
            say("modes: settings page: Music Mode = %d \"%s\"", PS.mode, PS.name[PS.mode]);
        } else if (kind == 5) {
            int m = pl_loud(PL.row);
            PS.loud[m] = PS.loud[m] >= 12 ? -12 : PS.loud[m] + 1;
            say("modes: settings page: Mode %d Loudness = %+d dB", m, PS.loud[m]);
        } else if (kind == 2) {                                     /* PAD-2137 */
            PL.co = (PL.co + 1) % 3;
            say("modes: settings page: Co-op Play = %s", pl_co_name[PL.co]);
        } else if (kind == 9) {                                   /* PAD-2131 */
            PL.cp = !PL.cp;
            say("modes: settings page: Prolonged Competition = %s", pl_cp_name[PL.cp]);
        } else if (kind == 12) {                                  /* PAD-2164 */
            PL.ip = !PL.ip;
            say("modes: settings page: Inactivity Pauses Timers = %s", pl_cp_name[PL.ip]);
        } else if (kind == 3) {                                   /* PAD-2133 */
            PL.sv = !PL.sv;
            say("modes: settings page: Saved Progress = %s", pl_sv_name[PL.sv]);
        } else if (kind == 0) {
            PL.hc[PL.row] = PL.hc[PL.row] >= 3 ? -3 : PL.hc[PL.row] + 1;
            say("modes: settings page: Player %d Handicap = %+d", PL.row + 1, PL.hc[PL.row]);
        } else {
            PL.df = (PL.df + 1) % 5;
            say("modes: settings page: Custom Mode Difficulty = %s", pl_df_name[PL.df]);
        }
        pl_show();
        if (k == 0) say("modes: settings page: row %s", PM.sh->menu.title);   /* PAD-2132: which row is up */
    }
    PL.was[0] = d[0]; PL.was[1] = d[1];
    if (!PL.open) return;
    int left = PL_IDLE - (int)(now - PL.last);
    if (left <= 0 && !d[0] && !d[1]) { pl_close("20 s with no press"); return; }
    if (left != PL.secs && left >= 0) { PL.secs = left; pl_show(); }
}

/* PAD-2629: the challenge of the week's cards for the screen program, once a second */
static void pa_week(void)
{
    static double at;
    char line[4][64];
    int n = 0, l;
    if (now_s() < at) return;
    at = now_s() + 1;
    for (int k = 0; k < WK_CARDS && (l = wk_card(k, line)) > 0; k++, n++) {
        if (PM.sh->wk_lines[k] == l && !memcmp(PM.sh->wk_line[k], line, sizeof line[0] * (size_t)l)) continue;
        PM.sh->wk_lines[k] = 0;
        __sync_synchronize();
        memcpy(PM.sh->wk_line[k], line, sizeof line);
        __sync_synchronize();
        PM.sh->wk_lines[k] = l;
    }
    PM.sh->wk_n = n;
}

/* PAD-2136, each tick, game process: is the game in attract for the owner's items, and the presses that take one down */
static void pa_tick(int in_game)
{
    if ((!PA.n && !PA.week) || !PM.sh) return;
    double now = now_s();
    if (PA.week) pa_week();                                       /* PAD-2629 */
    if (PA.svc_press != PA.svc_seen) {                            /* the operator at the coin door: the service menu */
        PA.svc_seen = PA.svc_press;
        if (PA.away_until <= now) say("modes: attract items: a coin-door button: none for %d s", PA_AWAY);
        PA.away_until = now + PA_AWAY;
    }
    if (in_game) PA.away_until = 0;
    int why = in_game ? 1 : PL.open || PR.open || PB.menu_i >= 0 ? 2 : now < PA.away_until ? 3
            : gt_up() ? 4 : 0;   /* 0: in attract */
    static const char *const say_why[5] = {"the game is in attract", "a game is on", "a menu of ours is open",
                                           "away (the coin door)", "a score table is up"};
    PM.sh->att_ok = !why;
    if (why != PA.why) { PA.why = why; say("modes: attract items: %s", say_why[why]); }
    PM.sh->att_press = PA.press;
}

/* ------------------------------------------------------------------------------------------ PAD-2132: practice */
static void pm_start(int i, const char *why);

/* practice line k on the layout: a game type, a mode of ours or one of the game's own */
static int pr_kind(int k) { return PR.line[k].type ? ML_TYPE : PR.line[k].pm >= 0 ? ML_MODE : ML_GAME; }

/* PAD-2372: the lines, laid out as title.cfg says */
static void pr_lay_out(void)
{
    ml_begin();
    for (int k = 0; k < PR.nl; k++) {
        int kind = pr_kind(k);
        ml_cand(kind, k, kind == ML_TYPE ? PR.line[k].name : kind == ML_MODE ? PM.m[PR.line[k].pm].slug
                         : PR.g[PR.line[k].g].name, PR.line[k].name);
    }
    ml_build();
}

/* the open page's heading: the folder's name, practice_title, or the game types' own */
static const char *pr_heading(void) { return ml_heading(GT.n ? GT.title : "PRACTICE"); }

/* PAD-2367: the game types come first, then practice's lines while Practice Mode is On */
static void pr_build(void)
{
    const char *pre = GT.n ? "PRACTICE: " : "";
    int types;
    PR.nl = 0;
    for (int k = 0; k < GT.n; k++) {
        if (wk_hold(PM.m[GT.t[k].pm].name)) continue;             /* PAD-2629: it waits for its week */
        PR.line[PR.nl].pm = GT.t[k].pm; PR.line[PR.nl].g = -1; PR.line[PR.nl].type = k + 1;
        snprintf(PR.line[PR.nl++].name, sizeof PR.line[0].name, "%s", GT.t[k].name);
    }
    types = PR.nl;
    if (!PR.on || !PR.en) { pr_lay_out(); return; }
    for (int i = 0; i < PM.n && PR.nl < PR_LINES; i++) {
        PR.line[PR.nl].pm = i; PR.line[PR.nl].g = -1; PR.line[PR.nl].type = 0;
        snprintf(PR.line[PR.nl].name, sizeof PR.line[PR.nl].name, "%s%s", pre, PM.m[i].title);
        for (char *c = PR.line[PR.nl].name; *c; c++) *c = (char)toupper((unsigned char)*c);
        PR.nl++;
    }
    for (int g = 0; g < PR.ng && PR.nl < PR_LINES; g++) {
        int dup = 0;                                              /* a mode of ours in its place has its line */
        for (int x = 0; x < PM.ngm; x++) if (PM.gm[x].ops == PR.g[g].ops && PM.gm[x].claimed) dup = 1;
        for (int k = types; k < PR.nl; k++) if (!strcmp(PR.line[k].name + strlen(pre), PR.g[g].name)) dup = 1;
        if (dup) continue;
        PR.line[PR.nl].pm = -1; PR.line[PR.nl].g = g; PR.line[PR.nl].type = 0;
        snprintf(PR.line[PR.nl].name, sizeof PR.line[PR.nl].name, "%s%s", pre, PR.g[g].name);
        PR.nl++;
    }
    pr_lay_out();
}

/* the menu's pick: a practice line + 1, 0 a normal game (a folder and BACK too) */
static int pr_picked(void)
{
    int i = ml_at(PR.sel);
    return i >= 0 && ml_it[i].kind != ML_FOLDER ? ml_it[i].ref + 1 : 0;
}

static void pr_balls(int one);
/* a pick (pr_picked) that is a game of one ball: practice, or a game type whose mode is the whole game */
static int pr_one(int pick)
{
    int k = pick > 0 && pick <= PR.nl ? PR.line[pick - 1].type : 0;
    return pick > 0 && (!k || GT.t[k - 1].over);
}

static void pr_show(void)
{
    int pick = pr_picked();
    pr_balls(pr_one(pick));                                       /* such a pick showing: one ball a game */
    int n = ml_count() + 1, top = PR.sel < 12 ? 0 : PR.sel - 11;      /* the menu shows 12 lines: the pick's 12 */
    char at[24];
    const char *head = pr_heading();
    snprintf(at, sizeof at, "  (%d of %d)", PR.sel + 1, n);
    snprintf(PM.sh->menu.title, sizeof PM.sh->menu.title, "%s%s", head,
             (!GT.n || n > 12) && strlen(head) + strlen(at) < sizeof PM.sh->menu.title ? at : "");
    int k = 0;
    for (; k < 12 && top + k < n; k++)
        snprintf(PM.sh->menu.item[k], sizeof PM.sh->menu.item[k], "%s",
                 ml_label(top + k, GT.normal));
    PM.sh->menu.n = k;
    PM.sh->menu.sel = PR.sel - top;
    PM.sh->menu.rgb = 0x60e060;
    PM.sh->menu.secs = PR.secs;
    snprintf(PM.sh->menu_hint, sizeof PM.sh->menu_hint, "%s",
             GT.n && GT.hint_set ? GT.hint : ml_folders() ? ML_HINT : GT.n ? GT.hint : "FLIPPERS: CHOOSE   START: PLAY");
    PM.sh->gt_menu = GT.n > 0;
    PM.sh->menu.on = 1;
    PM.sh->seq++;
}

/* the game copies its balls per game as Start is pressed: 1 while a practice pick shows, the operator's again
   when the pick is NORMAL GAME, the menu closes with no practice game, or the practice game is over */
static void pr_balls(int one)
{
    if (!pr_game_balls) return;
    if (one && PR.gb_was <= 0 && *pr_game_balls > 1) {
        PR.gb_was = *pr_game_balls; *pr_game_balls = 1;
        say("modes: practice: balls per game %d -> 1 for the practice game", PR.gb_was);
    } else if (!one && PR.gb_was > 0) {
        *pr_game_balls = (uint8_t)PR.gb_was;
        say("modes: practice: balls per game back to %d", PR.gb_was);
        PR.gb_was = -1;
    }
}

static void pr_close(const char *why)
{
    if (!PR.open) return;
    if (!PR.game) pr_balls(0);
    PR.open = PR.opening = PR.chord = 0;
    PM.sh->gt_menu = 0;
    if (!PL.open) { PM.sh->menu.on = 0; PM.sh->menu_hint[0] = 0; PM.sh->seq++; }
    say("modes: practice: the menu CLOSED (%s)", why);
}

/* again: the practice line + 1 to open on, 0 the first page */
static void pr_open(int again, const char *why)
{
    pr_build();
    PR.sel = again > 0 && again <= PR.nl ? ml_goto(pr_kind(again - 1), again - 1) : 0;
    PR.open = 1; PR.last = now_s(); PR.secs = ml_secs;
    int own = 0, types = 0;
    for (int k = 0; k < PR.nl; k++) { own += PR.line[k].g >= 0; types += PR.line[k].type > 0; }
    say("modes: practice: the menu OPEN (%s), %d lines: %d game types, %d of ours, %d of the game's", why, PR.nl + 1,
        types, PR.nl - types - own, own);
    pr_show();
}

/* each tick, game process: in attract the hold that opens the menu, then its presses (each on its release) */
static void pr_menu_tick(int in_game)
{
    if ((!GT.n && (!PR.on || !PR.en)) || PL.btn[0] < 0 || PL.btn[1] < 0 || PL.btn[0] > 255 || PL.btn[1] > 255 || !PM.sh) {
        if (PR.open) pr_close("Practice Mode is Off");
        return;
    }
    double now = now_s();
    int d[2] = {PL.down[PL.btn[0]], PL.down[PL.btn[1]]};
    if (PL.open || in_game || PB.menu_i >= 0) {                   /* the settings page (a 5 s hold), or a game */
        if (PR.open && !in_game) pr_close(PL.open ? "the settings page opened" : "another menu");
        /* a game starting: left open for pr_game_start, which reads the pick and closes it */
        PR.held_at = 0; PR.was[0] = d[0]; PR.was[1] = d[1];
        return;
    }
    if (PR.again_at > 0 && now >= PR.again_at) {                  /* a practice game over: its pick again */
        PR.again_at = 0; PR.game = 0; PR.zero = 0;
        pr_open(PR.again, "the practice game is over - Start plays it again");
        PR.was[0] = d[0]; PR.was[1] = d[1];
        return;
    }
    if (!PR.open) {
        if (d[0] && d[1] && !gt_entering()) {                     /* PAD-2367: there both flippers take a letter */
            if (PR.held_at <= 0) PR.held_at = now;
            else if (now - PR.held_at >= PR_HOLD) { PR.held_at = 0; PR.opening = 1; pr_open(0, "both flippers held"); }
        } else PR.held_at = 0;
        PR.was[0] = d[0]; PR.was[1] = d[1];
        return;
    }
    if (d[0] && d[1]) PR.chord = 1;
    for (int k = 0; k < 2 && PR.open; k++) {
        if (d[k] == PR.was[k]) continue;
        PR.last = now;
        if (d[k]) continue;
        if (PR.chord || PR.opening) {                             /* the hold that opened it, or both again */
            if (!d[0] && !d[1]) {
                int folder = !PR.opening && ml_folders();         /* PAD-2372: both let go: into a folder, or out */
                PR.opening = PR.chord = 0;
                if (folder) {
                    PR.sel = ml_both(PR.sel);
                    say("modes: practice: both flippers: %s, on %s", pr_heading(), ml_label(PR.sel, GT.normal));
                    pr_show();
                }
                break;                                            /* both let go in one tick: the second is no press */
            }
            continue;
        }
        int n = ml_count() + 1;
        PR.sel = k == 1 ? (PR.sel + 1) % n : (PR.sel + n - 1) % n;
        say("modes: practice: %s", ml_label(PR.sel, GT.normal));
        pr_show();
    }
    PR.was[0] = d[0]; PR.was[1] = d[1];
    if (!PR.open) return;
    int left = ml_secs - (int)(now - PR.last);
    if (left <= 0 && !d[0] && !d[1]) { PR.sel = 0; pr_close("no press till its countdown ended"); return; }
    if (left != PR.secs && left >= 0) { PR.secs = left; pr_show(); }
}

/* the game's mode at practice line g: running */
static int pr_g_running(int g)
{
    if (PR.g[g].kind == 't') return PM.tm_running ? PM.tm_running((void *)PR.g[g].ops) != 0 : 0;
    int *st = *(int **)(PR.g[g].ops + 0x30);
    return st && (*st & 0xff) != 0;
}

static int pr_target_running(void)
{
    int l = PR.game - 1;
    return PR.line[l].pm >= 0 ? PM.m[PR.line[l].pm].on : pr_g_running(PR.line[l].g);
}

/* the practice over for this ball: the flippers off, the ball drains, the game's ball end ends this player's */
static void pr_finish(const char *why)
{
    if (PR.finished) return;
    PR.finished = 1;
    if (pr_extra_balls) *pr_extra_balls = 0;
    uint8_t *t = pm_save_timer();                                 /* a ball save still running would serve the ball */
    if (t && *t) { *t = 0; say("modes: practice: the ball save ends with the practice ball"); }   /* again */
    if (pr_flip_off) { pr_flip_off(); say("modes: practice: %s - the flippers are off, player %d's ball drains", why, PR.player); }
    else say("modes: practice: %s - FLIPPERS LIVE (no place for callset_disable_flippers): the ball plays till it drains",
             why);
}

/* a new game: the menu's pick, latched */
static void pr_game_start(void)
{
    PR.game = 0; PR.zero = 0; PR.player = 0; PR.again_at = 0; PR.whole = 0; PR.finished = 0;
    int pick = PR.open ? pr_picked() : 0;
    int type = pick ? PR.line[pick - 1].type : 0;
    if (gt_game_start(type)) {                                    /* PAD-2367: a game type that is the whole game */
        PR.game = pick; PR.whole = 1;
        pr_balls(1);
    } else if (!type && PR.on && PR.en && pick) {
        PR.game = pick;
        say("modes: practice: \"%s\" picked - a practice game (ball save %d s, auto quit %d s)",
            PR.line[PR.game - 1].name, PR.save, PR.quit);
        pr_balls(1);                                              /* set as the pick showed: here for a late pick */
    }
    if (PR.open) pr_close("a game started");
}

/* each tick of a practice game: the ball's start, its mode, its end. bu: the ball, as pm_tick holds it */
static void pr_ball_tick(int g, int t, int bo, int up, int *bu, int pf, int new_ball)
{
    if (!PR.game || (PR.again_at && !g)) {
        if (PR.game) for (int p = 1; p <= 4; p++)
            if (PR.zero >> p & 1) for (int i = 0; i < PM.bps; i++) PM.scores[(p - 1) * PM.bps + i] = 0;
        return;
    }
    double now = now_s();
    if (PR.player && (!g || t || (bo && !PM.last_bonus) || up != PR.player)) {   /* that player's practice is over */
        if (!PR.whole) {
            PR.zero |= 1u << PR.player;
            say("modes: practice: player %d's practice ball is over - the score is held at 0", PR.player);
        }
        PR.player = 0;
    }
    for (int p = 1; p <= 4; p++)                                  /* no high score from a practice: held at 0 till */
        if (PR.zero >> p & 1) for (int i = 0; i < PM.bps; i++) PM.scores[(p - 1) * PM.bps + i] = 0;   /* the menu */
    if (!g) {                                                     /* the game over: the menu again, on this pick (the
                                                                     feed reads PR.game as it ends: kept till then) */
        pr_balls(0);
        if (PR.whole) { PR.game = PR.whole = 0; return; }         /* PAD-2367: a real game, no menu after it */
        if (!PR.again_at) {
            say("modes: practice: the practice game is over (not posted, no high score)");
            PR.again = PR.game; PR.again_at = now + 4;
        }
        return;
    }
    if (new_ball && pr_game_balls && *pr_game_balls && *PM.ball_up > *pr_game_balls)
        new_ball = 0;                                             /* past the last ball: the game is ending (written
                                                                     back, the game would serve another ball) */
    if (new_ball && up >= 1 && up <= 4) {
        PR.player = up; PR.started = PR.seen = PR.finished = 0; PR.ball_at = PR.flip_at = now; PR.end_at = 0;
        if (pr_game_balls && *pr_game_balls) {
            if (*PM.ball_up < *pr_game_balls) {                   /* only ever up: the game set balls per game late */
                say("modes: practice: player %d's ball is the last (ball %d -> %d)", up, *PM.ball_up, *pr_game_balls);
                *PM.ball_up = *pr_game_balls;
            }
            *bu = *PM.ball_up;
        } else say("modes: practice: no place for the balls per game: every ball of the game is a practice ball");
        if (pr_extra_balls) *pr_extra_balls = 0;
    }
    if (!PR.player || PR.finished) return;
    if (PL.down[PL.btn[0]] || PL.down[PL.btn[1]]) PR.flip_at = now;
    if (!PR.started && pf) {                                      /* the ball reached play: the pick starts */
        PR.started = 1;
        int l = PR.game - 1;
        if (PR.line[l].pm >= 0) pm_start(PR.line[l].pm, PR.whole ? "game type" : "practice");
        else {
            int x = PR.line[l].g;
            void (*real)(void *) = PR.g[x].kind == 't' ? PM.tm_begin : PM.mb_start;
            if (real) {
                real((void *)PR.g[x].ops);
                say("modes: practice: the game's \"%s\" %lx started for player %d", PR.g[x].name,
                    (unsigned long)PR.g[x].ops, up);
            } else say("modes: practice: the game's \"%s\" cannot start here (no place for its start)", PR.g[x].name);
        }
        int s = PR.whole ? 0 : PR.save > PR_SAVE_MOST ? PR_SAVE_MOST : PR.save;
        if (s > 0) {
            if (PM.save_add) { PM.save_add((unsigned)s); say("modes: practice: ball save %d s", s); }
            else say("modes: practice: ball save %d s refused: no place for the game's ball saver", s);
        }
    }
    if (PR.started) {
        int run = pr_target_running();
        if (run) PR.seen = 1;
        if (!run && !PR.end_at && (PR.seen || now - PR.ball_at > 5)) PR.end_at = now + PR_END_QUIET;
        if (PR.end_at && now >= PR.end_at) {
            say("modes: practice: \"%s\" %s", PR.line[PR.game - 1].name, PR.seen ? "ended" : "did not start");
            pr_finish(PR.seen ? "the mode is over" : "the mode did not start");
            return;
        }
    }
    if (!PR.whole && PR.quit > 0 && now - PR.flip_at >= PR.quit) {
        char w[48];
        snprintf(w, sizeof w, "%d s with no flipper", PR.quit);
        pr_finish(w);
    }
}

/* PAD-2367: how many of m's start_all modes the player up, or their side, has played */
static int pw_count(const pm_mode_t *m, int up)
{
    int s = co_side(up);
    return s >= 1 && s <= 4 ? __builtin_popcount(m->all_got[s - 1]) : 0;
}

#include "pbselect.h"                       /* PAD-2493: a mode that runs on after its ball, and the list */
#include "pbcards.h"                        /* PAD-2496: characters, and the game's own ball save */

static void pm_start(int i, const char *why)
{
    pm_mode_t *m = &PM.m[i];
    int up = *PM.player_up;
    double now = now_s();
    pl_levels(m, up);                                             /* PAD-2130 */
    cd_levels(m, up);                                             /* PAD-2496 */
    cd_count(AW_STARTED, up, 1);
    m->on = 1; m->hits = 0; m->total = 0; m->ab_used = 0; m->mb_phase = 0;
    m->carried = m->one_ball = 0;                                 /* PAD-2493 */
    m->mb_seen = m->mb_told = m->pend = 0;                        /* PAD-2367 */
    m->order = ++PM.order;
    m->run_up = up; m->run_t0 = now;                              /* PAD-2293 */
    m->t_end = now + m->seconds;
    m->clock = m->seconds > 0;
    m->save_end = m->hold_end = 0;
    m->save_ours = 0;
    pb_reset_run(i);
    if (up >= 1 && up <= 4) {
        m->done_ball[co_side(up) - 1] = 1; m->done_game[co_side(up) - 1] = 1;
        pmr_started(&m->r, co_side(up) - 1);                      /* PAD-2366 */
        if (m->nall && pw_count(m, up) >= m->all_need) m->all_got[co_side(up) - 1] = 0;   /* PAD-2367: from none again */
    }
    say("modes: %s started (%s)%s", m->title, why, m->inside >= 0 ? ", inside another" : "");
    if (m->b && m->b->nwatch) {                                   /* PAD-2579 */
        char w[64];
        snprintf(w, sizeof w, "START (%d s)", (int)m->seconds);
        blk_bot_log((long long)(now * 1000), m->b->wkey, w);
    }
    pbh_update();                                                  /* PAD-2487 */
    px_begin(i);                                                  /* PAD-2367 */
    if (PM.sh) PM.sh->vend_mode = 0;                              /* PAD-2492: the last mode's end clip goes */
    pm_by_pick(m);
    pm_snd(m, PM_SND_START);
    pm_online(i, 0, -1);                                          /* PAD-2137 */
    pm_coil(m->coil[0]);
    pm_lamps_take(m, now);
    if (pm_music_file(m)[0]) pm_music_play(i);
    if (m->ball_save > 0) {
        if (PM.save_add) {
            pm_save_add(m, m->ball_save);
            say("modes: ball save %d s", m->ball_save);
        } else say("modes: no ball save (the cfg has no place for it)");
    }
    if (m->mb_balls >= 2) {
        if (m->nmb_on) m->mb_phase = 1;
        else pm_serve(i);
    }
    if (m->hold_on == 1) pm_hold(i);
    if (PM.sh) PM.sh->runs[i]++;
    pm_panel(i);
    pb_started(i);
    if (m->vmode[0]) {                                             /* PAD-2037: its video mode plays, the ball held */
        int hs = pm_firing_sw >= 0 && S && S->lv[pm_firing_sw] ? pm_firing_sw : -1;
        m->vhold = hs;
        px_let_go("a video mode");
        play_kick = -1;
        for (int k = 0; k < m->nvkick; k++) if (m->vkick_sw[k] == hs) play_kick = m->vkick_coil[k];
        if (playing) say("modes: %s: no video mode (one already plays)", m->title);
        else if (rules_begin_as(why, m->vmode, hs, i)) say("modes: %s: its video mode %s did not start", m->title, m->vmode);
    }
}

/* PAD-2037: the play over, the ball still in its hole: kicked out with the hole's own coil (the game's own kicks were
 * held back through the play, and it may have stopped trying) */
static void pm_vkick(pm_mode_t *m)
{
    int sw = m->vhold;
    m->vhold = -1;
    if (sw < 0 || !S || !S->lv[sw]) return;
    for (int k = 0; k < m->nvkick; k++)
        if (m->vkick_sw[k] == sw) {
            say("modes: %s: the ball kicked out of switch %d", m->title, sw);
            pm_coil(m->vkick_coil[k]);
            return;
        }
}

static void pm_end(int i, int result, const char *why)
{
    pm_mode_t *m = &PM.m[i];
    if (!m->on) return;
    /* PAD-2137: won - complete, or its clock ran out when it has no shots to finish it; PAD-2366: an end shot wins it */
    int won = result == 1 || !strncmp(why, "end shot", 8)
        || (result == 2 && !strcmp(why, "time") && m->complete <= 0 && !m->r.nends);
    if (m->run_up >= 1 && m->run_up <= 4) m->r.ended[co_side(m->run_up) - 1] = now_s();       /* cooldown */
    if (won) pm_online(i, 2, -1);
    pm_online(i, 3, -1);
    if (playing && play_mode == i) {                              /* PAD-2037: its video mode stops with it */
        char w[96];
        snprintf(w, sizeof w, "its custom mode ended: %s", why);
        rules_finish(w, 1);
        vm_done_mode = -1;                                        /* ended here: not again from pm_tick */
        if (vm_done_pts > 0) { long p = cd_pts(vm_done_pts); m->total += p; pm_pay(p); }   /* its total was up: it pays */
        pm_vkick(m);
    }
    for (int j = 0; j < PM.n; j++)                                /* the modes inside it end first */
        if (PM.m[j].on && PM.m[j].inside == i) pm_end(j, 3, "the mode it runs inside ended");
    m->on = 0;
    pbh_update();                                                  /* PAD-2487 */
    double now = now_s();
    int carried = m->carried;                                     /* PAD-2493: between balls it has nothing to give back */
    m->carried = 0;
    if (!carried) pm_lamps_back(m);
    gt_ran(i);                                                    /* PAD-2367 */
    PB.end_why = why;                                             /* PAD-2495 */
    pb_ended(i);
    px_end(i);                                                    /* PAD-2367 */
    if (!carried) pm_hands_back(m, now);
    if (result == 2) pm_snd(m, PM_SND_END);
    if (PM.music_of == i) pm_music_next();
    say("modes: %s over (%s): %d shot%s, %ld points", m->title, why, m->hits, m->hits == 1 ? "" : "s", m->total);
    if (m->b && m->b->nwatch) {                                   /* PAD-2579 */
        char w[200];
        snprintf(w, sizeof w, "END (%s): %d shots, total %ld", why, m->hits, m->total);
        blk_bot_log((long long)(now * 1000), m->b->wkey, w);
    }
    cd_count(AW_MODE_POINTS, m->run_up, m->total);                /* PAD-2496 */
    if (won) cd_count(AW_WON, m->run_up, 1);
    feed_board_result(m->name, sizeof m->name, m->run_up, m->total, won, (long)((now - m->run_t0) * 1000.0),   /* PAD-2293 */
                      pl_hc(m->run_up) ? "the player has a handicap" : PL.df_on && !PL.cp_game && PL.df != 2
                      ? "Custom Mode Difficulty is not Medium" : CO.game && CO.players >= 2 ? "it is a co-op game" : NULL);
    if (PM.sh && m->vend[0]) {                                    /* PAD-2492 */
        PM.sh->vend_until = now + PM_VEND_MAX;
        PM.sh->vend_runs++;
        PM.sh->vend_mode = i + 1;
        say("modes: %s: video %s on the screen after its end", m->title, m->vend);
    }
    if (PM.sh) {
        int next = pm_newest();
        if (next >= 0) pm_panel(next);
        else {
            PM.sh->result = result;
            PM.sh->value = m->total;
            PM.sh->secs = -1;
            PM.sh->running = 0;
            PM.sh->on = result == 3 ? 0 : 2;
            PM.sh->seq++;
            PM.shown_until = now + 2.5;
        }
    }
    if (m->pass_g) {                                              /* PAD-2038: Let the game's mode run, after ours */
        int g = m->pass_g - 1;
        m->pass_g = 0;
        void (*real)(void *) = PM.gm[g].kind == 't' ? PM.tm_begin : PM.mb_start;
        if (result != 3 && real && *PM.in_game && !*PM.in_tilt) {
            say("modes: %s ended: the game's %s %lx starts now", m->title, PM.gm[g].kind == 't' ? "mode" : "multiball",
                (unsigned long)PM.gm[g].ops);
            real((void *)PM.gm[g].ops);
        }
    }
}

static void pm_end_all(int result, const char *why)
{
    for (int i = 0; i < PM.n; i++)
        if (PM.m[i].on && PM.m[i].inside < 0) pm_end(i, result, why);
    for (int i = 0; i < PM.n; i++) if (PM.m[i].on) pm_end(i, result, why);
}

static int pm_has(const int *l, int n, int sw)
{
    for (int i = 0; i < n; i++) if (l[i] == sw) return 1;
    return 0;
}

/* mode i may start now: not running, and its own mode runs (a top mode: no other top mode runs) */
static int pm_eligible(int i)
{
    pm_mode_t *m = &PM.m[i];
    if (m->on) return 0;
    if (m->inside >= 0) return PM.m[m->inside].on;
    for (int j = 0; j < PM.n; j++) if (PM.m[j].on && PM.m[j].inside < 0) return 0;
    return 1;
}

static void pm_shot(int i, int sw)
{
    pm_mode_t *m = &PM.m[i];
    const int *l = m->nshots ? m->shots : m->start;
    int n = m->nshots ? m->nshots : m->nstart;
    long pts = 0;
    if (!pmr_value(&m->r, sw, pm_has(l, n, sw), m->points, m->hits + 1, &pts)) return;     /* PAD-2366 */
    m->hits++;
    pts = cd_pts(pts);                                            /* PAD-2496 */
    m->total += pts;
    pm_pay(pts);
    if (m->r.nsp || m->r.rising) say("modes: %s: shot %d on switch %d pays %ld", m->title, m->hits, sw, pts);
    pm_online(i, 1, sw);                                          /* PAD-2137 */
    pb_anyshot(i);
    if (!m->on) return;                                           /* its blocks ended it */
    if (m->complete > 0 && m->hits >= m->complete) {
        m->total += cd_pts(m->complete_points);
        pm_pay(cd_pts(m->complete_points));
        pm_snd(m, PM_SND_COMPLETE);
        pm_coil(m->coil[2]);
        pm_end(i, 1, "complete");
        return;
    }
    if (pmr_shot_sound(&m->r, m->hits)) pm_snd(m, PM_SND_SHOT);
    pm_coil(m->coil[1]);
    if (m->hold_on == 0) pm_hold(i);
    pm_panel(pm_newest());
}

/* a switch while mode i runs: its multiball's switch, a ball added, a hold, a shot */
static void pm_running_switch(int i, int sw)
{
    pm_mode_t *m = &PM.m[i];
    if (m->mb_phase == 1 && pm_has(m->mb_on, m->nmb_on, sw)) pm_serve(i);
    if (m->nab && m->ab_used < m->ab_times && pm_has(m->ab, m->nab, sw)) {
        if (PM.ball_set && PM.live_balls) {
            int live = *PM.live_balls;
            m->ab_used++;
            PM.ball_set((unsigned)(live + 1));
            pm_save_add(m, 2);
            say("modes: %s adds a ball (%d of %d): %d in play", m->title, m->ab_used, m->ab_times, live);
        } else say("modes: no add_ball (the cfg has no place for the game's balls)");
    }
    if (m->hold_on == 2 && pm_has(m->hold_sw, m->nhold_sw, sw)) pm_hold(i);
    pm_shot(i, sw);
    if (m->on && pmr_in(m->r.ends, m->r.nends, sw)) {              /* PAD-2366: it scores first, then ends the mode */
        char why[32];
        snprintf(why, sizeof why, "end shot, switch %d", sw);
        pm_end(i, 2, why);
    }
}

/* why mode m may not start now for the player up, NULL when it may */
static const char *pm_blocked(pm_mode_t *m, int up)
{
    static char buf[80];
    const char *hold = PR.game ? NULL : wk_hold(m->name);         /* PAD-2629: another mode has the week; practice is no board run */
    if (hold) return hold;
    int s = co_side(up) - 1;                                      /* PAD-2137: the side's */
    if (m->once == 1 && m->done_ball[s]) return "once a ball";
    if (m->once == 2 && m->done_game[s]) return "once a game";
    const char *g = pbh_busy(m);                                   /* PAD-2487 */
    if (g) { snprintf(buf, sizeof buf, "the game's %s is running", g); return buf; }
    int ran = -1;
    if (m->r.has_needs && m->r.needs >= 0 && m->r.needs < PM.n)
        ran = m->r.needs_ball ? PM.m[m->r.needs].done_ball[s] : PM.m[m->r.needs].done_game[s];
    return pmr_blocked(&m->r, s, now_s(), ran, buf, sizeof buf);  /* PAD-2366 */
}

static int pm_may(pm_mode_t *m, int up)
{
    return !pm_blocked(m, up);
}

/* a start rule of mode i fired: counted toward start_count. by_switch: a start shot, which waits for the start_also
 * lines (PAD-2366); count 0: only start_also moved, so it starts when the start shots are already made */
/* PAD-2367: mode i's start is earned: it starts now, or with start_at when a ball next hits one of its switches */
static void pm_earned(int i, int up, const char *why, int picked)
{
    pm_mode_t *m = &PM.m[i];
    if (!picked && sel_lists(m)) { sel_want(i, why); return; }     /* PAD-2493: the list opens when every mode has had its look */
    int s = co_side(up);
    if (!m->nstart_at) { pm_start(i, why); return; }
    if (m->pend) return;
    m->pend = s;
    snprintf(m->pend_why, sizeof m->pend_why, "%s", why);
    if (s >= 1 && s <= 4) {
        m->count[s - 1] = 0;
        for (int k = 0; k < m->r.nalso; k++) m->r.got[k][s - 1] = 0;
    }
    say("modes: %s: start (%s) waits for a ball on its start_at switch", m->title, why);
}

/* PAD-2367: a ball on switch sw: the starts that wait for it there, each only for who earned it */
static void pm_ball_at(int sw, int up)
{
    for (int i = 0; i < PM.n; i++) {
        pm_mode_t *m = &PM.m[i];
        if (!m->pend || m->on || !pm_has(m->start_at, m->nstart_at, sw)) continue;
        int s = co_side(up), side = m->pend;
        if (s != side) {
            const char *who = CO.game ? "team" : "player";
            m->pend = 0;
            say("modes: %s: start (%s) dropped: %s %d earned it, %s %d is up", m->title, m->pend_why, who, side, who, s);
            continue;
        }
        if (!pm_eligible(i) || pbh_busy(m)) continue;               /* something else runs: it goes on waiting */
        say("modes: %s: a ball on switch %d - it starts here", m->title, sw);
        pm_start(i, m->pend_why);
    }
}

static void pm_fire_as(int i, int up, const char *why, int by_switch, int count)
{
    pm_mode_t *m = &PM.m[i];
    if (m->pend) return;                                          /* PAD-2367: earned, it waits for start_at */
    if (!pm_eligible(i)) return;
    const char *no = pm_blocked(m, up);
    if (no) {
        if (count) say("modes: %s: %s not counted - %s", m->title, why, no);
        return;
    }
    int need = pl_need(m, up);                                    /* PAD-2130: by the player's levels */
    int s = co_side(up) - 1;                                      /* PAD-2137: a side's count, in co-op and teams */
    if (count && m->count[s] < need) m->count[s]++;
    if (m->count[s] < need) {
        if (count) say("modes: %s %d of %d (%s)%s", m->title, m->count[s], need, why, CO.game ? (CO.game == 1 ? ", the team's"
            : s ? ", team 2's" : ", team 1's") : "");
        return;
    }
    int wait = by_switch ? pmr_waiting(&m->r, s) : 0;
    if (wait) {
        if (count) say("modes: %s: start shots made - waiting for %d start_also line%s", m->title, wait, wait == 1 ? "" : "s");
        return;
    }
    if (!sel_lists(m)) m->count[s] = 0;                            /* PAD-2493: a listed one's stays met until one is picked */
    pm_earned(i, up, why, 0);
}

static void pm_fire(int i, int up, const char *why)
{
    pm_fire_as(i, up, why, 0, 1);
}

/* PAD-2366: a switch on mode i's start_also lines -> 1 when one of them took it */
static int pm_also(int i, int sw, int up)
{
    pm_mode_t *m = &PM.m[i];
    int s = co_side(up) - 1;
    if (!pmr_also_wants(&m->r, s, sw)) return 0;
    const char *no = pm_blocked(m, up);
    if (no) { say("modes: %s: start_also switch %d not counted - %s", m->title, sw, no); return 0; }
    pmr_also_hit(&m->r, s, sw);
    for (int k = 0; k < m->r.nalso; k++)
        if (pmr_in(m->r.also[k].sw, m->r.also[k].n, sw))
            say("modes: %s: start_also %d, switch %d: %d of %d", m->title, k + 1, sw, m->r.got[k][s], m->r.also[k].hits);
    return 1;
}

static void pm_switch(int sw, int up)
{
    int could[PM_MAX], ran[PM_MAX];
    pm_ball_at(sw, up);                                           /* PAD-2367 */
    PB.sw = sw;                                                   /* PAD-2495 */
    for (int i = 0; i < PM.n; i++) { could[i] = pm_eligible(i); ran[i] = PM.m[i].on && !PM.m[i].carried; }
    for (int i = 0; i < PM.n; i++) if (ran[i] && PM.m[i].on && !pc_shot(i, sw) && PM.m[i].on) pm_running_switch(i, sw);
    char why[48];
    for (int i = 0; i < PM.n; i++) {
        pm_mode_t *m = &PM.m[i];
        if (!could[i] || !pm_eligible(i)) continue;
        int also = m->r.nalso ? pm_also(i, sw, up) : 0;            /* PAD-2366 */
        int start = pm_has(m->start, m->nstart, sw);
        if (start || also) {
            snprintf(why, sizeof why, start ? "switch %d" : "start_also met on switch %d", sw);
            pm_firing_sw = sw;
            pm_fire_as(i, up, why, 1, start);
            pm_firing_sw = -1;
            if (start || m->on) continue;
        }
        if (m->ncombo >= 2) {
            int p = m->combo_pos[co_side(up) - 1];
            double now = now_s();
            if (p > 0 && m->combo_ms > 0 && (now - m->combo_at[co_side(up) - 1]) * 1000.0 > m->combo_ms) p = 0;
            if (m->combo[p] == sw) p++;
            else p = m->combo[0] == sw ? 1 : 0;
            m->combo_at[co_side(up) - 1] = now;
            if (p >= m->ncombo) { p = 0; pm_fire(i, up, "the combo"); }
            m->combo_pos[co_side(up) - 1] = p;
        }
    }
    pb_switch(sw, up, ran);
}

/* ---- PAD-2367: a wizard mode: start_all's modes of the game played, and the progress board (MODES.md) */
static void pw_check(int i, int up)
{
    pm_mode_t *m = &PM.m[i];
    int n = pw_count(m, up);
    m->all_due = 0;
    if (!m->nall || n < m->all_need || m->on || m->pend) return;
    if (!pm_eligible(i)) { m->all_due = 1; return; }              /* one of ours runs: after it */
    const char *no = pm_blocked(m, up);
    if (no) { say("modes: %s: its start_all modes are played - not started (%s)", m->title, no); return; }
    char why[64];
    snprintf(why, sizeof why, "%d of its %d start_all modes played", n, m->nall);
    pm_earned(i, up, why, 0);
}

static void pw_board(int i, int up, const char *why)
{
    pm_mode_t *m = &PM.m[i];
    if (!m->nboard || m->on) return;
    m->board_until = now_s() + m->board_ms / 1000.0;
    say("modes: %s: progress board for %d s (%s): %d of %d", m->title, m->board_ms / 1000, why, pw_count(m, up), m->all_need);
}

/* the game's mode k began (one that runs as a ball starts counts too) */
static void pw_began(int k, int up)
{
    int s = co_side(up) - 1;
    for (int i = 0; i < PM.n; i++) {
        pm_mode_t *m = &PM.m[i];
        for (int a = 0; a < m->nall; a++) {
            if (m->all[a] != k || m->all_got[s] >> a & 1) continue;
            m->all_got[s] |= 1u << a;
            say("modes: %s: player %d played the game's %s %lx - %d of %d (start_all)", m->title, up,
                PM.gm[k].kind == 't' ? "mode" : "multiball", (unsigned long)PM.gm[k].ops, pw_count(m, up), m->all_need);
            for (int b = 0; b < m->nboard; b++) if (m->board[b].k == a) m->all_lit = k + 1;
            pw_check(i, up);
        }
    }
}

static void pw_over(int k, int up)
{
    for (int i = 0; i < PM.n; i++)
        if (PM.m[i].all_lit == k + 1) { PM.m[i].all_lit = 0; pw_board(i, up, "the mode ended"); }
}

static void pw_ball(int up)
{
    for (int i = 0; i < PM.n; i++) {
        pm_mode_t *m = &PM.m[i];
        m->all_lit = m->all_due = 0;
        m->board_until = 0;
        if (m->nall && pw_count(m, up)) { pw_board(i, up, "ball start"); pw_check(i, up); }
    }
}

/* the board vidprog draws now: with no mode of ours up and none of its start_all modes running */
static void pw_tick(int live, int up)
{
    int show = 0;
    double now = now_s();
    for (int i = 0; i < PM.n; i++) {
        pm_mode_t *m = &PM.m[i];
        if (m->all_due && live && pm_eligible(i)) pw_check(i, up);
        int busy = !live || m->board_until <= now;
        for (int a = 0; a < m->nall && !busy; a++) busy = PM.gm[m->all[a]].was;
        if (!busy && !show) show = i + 1;
    }
    if (!PM.sh) return;
    if (pm_running()) show = 0;
    if (show) PM.sh->board_got = PM.m[show - 1].all_got[co_side(up) - 1];
    PM.sh->board = show;
}

static void pm_event(int ev, int up)
{
    const char *why = ev == PM_EV_BALL ? "ball_start" : ev == PM_EV_FIRST ? "first_ball" : ev == PM_EV_PLAYFIELD ? "valid_playfield"
        : ev == PMR_EV_LAST ? "last_ball" : ev == PMR_EV_SAVED ? "ball_saved" : ev == PMR_EV_EXTRA ? "extra_ball" : "multiball_end";
    if (ev >= PMR_EV_LAST) say("modes: game event %s", why);      /* PAD-2366 */
    uint32_t ended = 0;                                           /* PAD-2493: ends_on = event first; it does not start again on it */
    for (int i = 0; i < PM.n; i++)
        if (PM.m[i].on && !PM.m[i].carried && PM.m[i].ends_kind == PM_ENDS_EVENT && PM.m[i].ends_ev & ev) {
            char w[40];
            snprintf(w, sizeof w, "game event %s", why);
            ended |= 1u << i;
            pm_end(i, 2, w);
        }
    for (int i = 0; i < PM.n; i++)
        if (PM.m[i].start_on & ev && !(ended >> i & 1))
            pm_fire(i, up, why);
}

static uint8_t *pm_near_page(uintptr_t lo, uintptr_t hi, long pg);
#include "pb_hold.h"                                              /* PAD-2487: the game's own modes held off */

/* one of the game's own modes runs: a timed mode (timed_mode_running_p) or a multiball (its state, not inactive) */
static int pm_gm_running(int g)
{
    pm_gm_t *x = &PM.gm[g];
    if (x->kind == 't') return PM.tm_running ? PM.tm_running((void *)x->ops) != 0 : 0;
    int *st = *(int **)(x->ops + 0x30);
    return st && (*st & 0xff) != 0;
}

/* every FreeWPC task's sleep: the game between two of its tasks */
/* PAD-2138, each tick after the modes' lamps: the colours remapped, a ball's end said (p its player, 0 none), the
 * attract hold (the left flipper button alone, 2 s) and the words, one after another */
static void ac_tick(int g, int p, int bu)
{
    double now = now_s();
    ac_colour_tick();
    if (p) ac_ball_end(p, bu, now);
    if (AC.spk_on && AC.spk && PL.btn[0] >= 0 && PL.btn[0] <= 255 && PL.btn[1] >= 0 && PL.btn[1] <= 255) {
        int l = PL.down[PL.btn[0]], r = PL.down[PL.btn[1]];
        if (!l || r || g || PL.open || PR.open || PB.menu_i >= 0) { AC.left_at = 0; AC.left_said = 0; }
        else if (AC.left_at <= 0) AC.left_at = now;
        else if (!AC.left_said && now - AC.left_at >= AC_HOLD) {
            AC.left_said = 1;
            if (!ac_say_scores(1, 4, "the left flipper button held in attract"))
                say("spoken scores: the left flipper button held in attract - no scores to say");
        }
    }
    if (!g) AC.said_up = -1;
    ac_speak_tick(now);
}

static void pm_bot(int g, int ball)              /* PAD-2579: the bot's start and stop files, in a Try it only */
{
    static double at;
    double now = now_s();
    long long ms = (long long)(now * 1000);
    if (!blk_bot_dir() || (now >= at && now - at < 0.1)) return;
    at = now;
    blk_bot_game(ms, g);
    for (int i = 0; i < PM.n; i++) {
        pm_mode_t *m = &PM.m[i];
        const char *no = NULL, *busy;
        char w[160];
        if (!m->b || !m->b->nwatch) continue;
        if (blk_bot_asked(m->b->wkey, "stop") && m->on) pm_end(i, 3, "trigger file");
        if (!blk_bot_asked(m->b->wkey, "start")) continue;
        busy = pbh_busy(m);
        if (m->on) no = "it is running";
        else if (!ball) no = "no ball is in play";
        else if (busy) { snprintf(w, sizeof w, "the game's %s is running", busy); no = w; }
        else if (!pm_eligible(i)) {
            no = "it cannot start now";
            for (int j = 0; j < PM.n; j++)
                if (j != i && PM.m[j].on) { snprintf(w, sizeof w, "%s is running", PM.m[j].b && PM.m[j].b->nwatch ? PM.m[j].b->wkey : PM.m[j].title); no = w; break; }
        }
        if (no) {
            char s[200];
            snprintf(s, sizeof s, "not started: %s", no);
            blk_bot_log(ms, m->b->wkey, s);
        } else pm_start(i, "trigger file");
    }
}

static void pm_tick(void)
{
    if (!PM.on || role != 1 || pm_busy) return;
    pm_busy = 1;
    pbl_tick();                                                   /* PAD-2139 */
    own_tick();                                                   /* PAD-2368 */
    cap_tick();                                                    /* PAD-2489: captions */
    if (vm_done_mode >= 0) {                                       /* PAD-2037: a mode's video mode is over */
        int i = vm_done_mode, won = vm_done_result == 1;
        long pts = vm_done_pts;
        vm_done_mode = -1;
        pm_mode_t *m = i < PM.n ? &PM.m[i] : NULL;
        if (m && m->on) {
            if (won) pts += m->complete_points;
            pts = cd_pts(pts);                                    /* PAD-2496 */
            m->vid_out = vm_done_out; m->vid_score = vm_done_score; m->vid_paid = pts;    /* PAD-2369 */
            if (m->b) m->b->vid_over = 1;
            m->total += pts;
            pm_pay(pts);
            if (won) { pm_snd(m, PM_SND_COMPLETE); pm_coil(m->coil[2]); }
            pm_vkick(m);
            pm_end(i, won ? 1 : 2, won ? "its video mode was won" : "its video mode was lost");
        }
    }
    int g = *PM.in_game, t = *PM.in_tilt, bo = *PM.in_bonus, up = *PM.player_up, bu = *PM.ball_up, pf = *PM.valid_playfield;
    pbt_tick(g, t, bo, up, bu, pf, pm_player_score);              /* PAD-2376 */
    pm_bot(g, g && !t && !bo);                                    /* PAD-2579 */
    pl_tick(g);                                                   /* PAD-2130: the operator's page */
    pq_tick();                                                    /* PAD-2488: quiet hours */
    pl_cp_tick();                                                 /* PAD-2131: before the game start below */
    pr_menu_tick(g);                                              /* PAD-2132: the practice menu */
    pa_tick(g);                                                   /* PAD-2136: the owner's attract items */
    pbs_tick(g);                                                  /* PAD-2134: shots and attract sounds */
    if (g && !PM.last_in_game) co_game_start();                   /* PAD-2137: Co-op Play, latched */
    if (g && !PM.last_in_game)                                     /* a new game: every count starts again */
        for (int i = 0; i < PM.n; i++) {
            pm_mode_t *m = &PM.m[i];
            memset(m->count, 0, sizeof m->count); memset(m->done_game, 0, sizeof m->done_game);
            memset(m->done_ball, 0, sizeof m->done_ball); memset(m->score_seen, 0, sizeof m->score_seen);
            memset(m->combo_pos, 0, sizeof m->combo_pos);
            m->pend = 0;
            memset(m->all_got, 0, sizeof m->all_got);             /* PAD-2367 */
            m->all_lit = m->all_due = 0; m->board_until = 0;
            pmr_new_game(&m->r);                                  /* PAD-2366 */
        }
    if (pm_any()) {
        if (!g) pm_end_all(3, "the game is over");
        else if (t && !PM.last_tilt) pm_ball_over("a tilt");
        else if (bo && !PM.last_bonus) pm_ball_over("the ball ended");
        else if (up != PM.last_up || bu != PM.last_ball) pm_ball_over("the next ball");
    }
    int new_ball = g && up >= 1 && up <= 4 && (up != PM.last_up || bu != PM.last_ball || !PM.last_in_game);
    if (new_ball && pr_game_balls && *pr_game_balls && bu > *pr_game_balls)
        new_ball = 0;                                             /* PAD-2367: past the last ball the game counts one more
                                                                     as it ends: no ball, so nothing starts or counts */
    if (new_ball) say("modes: ball %d of player %d", bu, up);
    if (g && !PM.last_in_game) pr_game_start();                   /* PAD-2132: practice, latched */
    pr_ball_tick(g, t, bo, up, &bu, pf, new_ball);
    gt_ball(up, bu, g && !t && !bo && pf);                        /* PAD-2367: a game type's mode, on the first ball */
    if (!g && PM.last_in_game) gt_game_end(now_s());
    gt_tick(g, PL.open || PR.open || PB.menu_i >= 0 || playing || (PM.sh && PM.sh->co_on),
            PL.btn[0] >= 0 && PL.btn[0] < 256 ? PL.down[PL.btn[0]] : -1,
            PL.btn[1] >= 0 && PL.btn[1] < 256 ? PL.down[PL.btn[1]] : -1, now_s());
    if (new_ball) co_ball_start(up);                              /* PAD-2137 */
    if (new_ball)
        for (int i = 0; i < PM.n; i++) {
            pm_mode_t *m = &PM.m[i];
            m->done_ball[co_side(up) - 1] = 0;                    /* PAD-2137: the side's */
            m->combo_pos[co_side(up) - 1] = 0;
            if (m->reset_ball) { m->count[co_side(up) - 1] = 0; pmr_clear_also(&m->r, co_side(up) - 1); }
        }
    int live = g && !t && !bo && up >= 1 && up <= 4;
    static double live_t;                                         /* PAD-2493: since when a ball is up */
    if (!live || PM.last_bonus || PM.last_tilt || !PM.last_in_game || new_ball) live_t = now_s();
    if (live && !(pr_game_balls && *pr_game_balls && bu > *pr_game_balls)
        && (new_ball || (pf && !PM.last_pf) || now_s() - live_t >= 1)) pm_carry_on(up);
    sel_tick(g, t, live, up);
    if (live && new_ball) { pm_event(PM_EV_BALL, up); if (bu == 1) pm_event(PM_EV_FIRST, up); }
    if (live && pf && !PM.last_pf) pm_event(PM_EV_PLAYFIELD, up);
    static uint8_t seen[PM_GM];                                   /* PAD-2367: those start_all has counted this ball */
    if (new_ball) { memset(seen, 0, sizeof seen); if (live) pw_ball(up); }
    int evs = pmr_events(&PM.ev, live, new_ball, bu, pr_game_balls ? *pr_game_balls : 0, PM.live_balls ? *PM.live_balls : -1,
                         pr_extra_balls ? *pr_extra_balls : -1, PM.saved_n, now_s());   /* PAD-2366 */
    for (int ev = PMR_EV_LAST; evs && ev <= PMR_EV_MBEND; ev <<= 1) if (evs & ev) {
        PH.mbend = ev == PMR_EV_MBEND;                             /* PAD-2487: the multiball that ends is no reason not to */
        pm_event(ev, up);
        PH.mbend = 0;
    }
    for (int k = 0; k < PM.ngm; k++) {                             /* start_after: one of the game's modes ended */
        int r = pm_gm_running(k);
        if (r != PM.gm[k].was)
            say("modes: the game's own %s at %lx %s", PM.gm[k].kind == 't' ? "timed mode" : "multiball",
                (unsigned long)PM.gm[k].ops, r ? "runs" : "ended");
        if (r != PM.gm[k].was && g) pb_gm(k, r, up);
        if (live && PM.gm[k].was && !r)
            for (int i = 0; i < PM.n; i++)
                if (pm_has(PM.m[i].after, PM.m[i].nafter, k)) pm_fire(i, up, "a game mode ended");
        PM.gm[k].was = r;
        if (live && r && !seen[k]) pw_began(k, up);               /* PAD-2367 */
        if (live && !r && seen[k]) pw_over(k, up);
        if (live) seen[k] = r != 0;
    }
    pbh_tick();                                                    /* PAD-2487 */
    while (pm_qt != pm_qh) {
        int sw = pm_q[pm_qt & 511];
        pm_qt++;
        if (pb_menu_key(sw)) continue;                            /* PAD-2036: a menu's buttons are its own */
        if (live) { ip_saw(sw); pm_switch(sw, up); }              /* PAD-2164: a playfield switch is play */
    }
    ip_tick(live);
    int now_end = g && ((t && !PM.last_tilt) || (bo && !PM.last_bonus));   /* PAD-2138: the ball up now ends */
    int ball_end = now_end || (g && PM.last_in_game && PM.last_up >= 1 && PM.last_ball >= 1 && (up != PM.last_up || bu != PM.last_ball))
            || (!g && PM.last_in_game && PM.ball_pf);
    pb_tick(g, live, up, g && !PM.last_in_game, ball_end, new_ball);   /* a ball up before: not the game's first ball coming up */
    if (live)
        for (int i = 0; i < PM.n; i++) {
            pm_mode_t *m = &PM.m[i];
            if (m->start_score > 0 && pm_eligible(i) && !m->score_seen[co_side(up) - 1]
                && co_score(up) >= m->start_score) {                   /* PAD-2137: a side's total */
                m->score_seen[co_side(up) - 1] = 1;
                pm_fire(i, up, "start_score");
            }
        }
    sel_open(live, up);                                           /* PAD-2493 */
    double now = now_s();
    for (int i = 0; i < PM.n; i++) {
        pm_mode_t *m = &PM.m[i];
        if (!m->on) continue;
        if (m->carried) { if (m->clock && now >= m->t_end) pm_end(i, 2, "time"); continue; }     /* PAD-2493 */
        for (int k = 0; k < m->nlamps; k++) {                      /* the game's own lamp code and shows paint over */
            pm_lamp_paint(m, k, now, 0);                           /* our lamps: ours again, mode and colour */
        }
        if (m->mb_phase == 2 && PM.live_balls && *PM.live_balls > 1) m->mb_seen = 1;
        if (m->mb_phase == 2 && PM.live_balls && now >= m->mb_at + m->mb_save + 3) {
            if (*PM.live_balls > 1) m->one_since = 0;
            else if (!m->one_since) m->one_since = now;
            else if (m->mb_last) {                                 /* PAD-2367: only the ball's end or the clock ends it */
                if (now - m->one_since >= 2 && !m->mb_told) {
                    m->mb_told = 1;
                    say(m->mb_seen ? "modes: %s: one ball left: it plays on to the last ball (multiball_until = last_ball)"
                        : "modes: %s: FAULT - no second ball was served; it plays on with one ball (multiball_until = last_ball)", m->title);
                }
            }
            else if (now - m->one_since >= 2) { pm_end(i, 2, "one ball left"); continue; }
        }
        if (m->clock && m->r.nat) pm_sounds_at(m, m->t_end - now);  /* PAD-2366 */
        if (m->clock && now >= m->t_end) pm_end(i, 2, "time");
    }
    static double dbg_at;
    static int dbg = -1;
    if (dbg < 0) {
        char dp[700];
        pm_path(dp, sizeof dp, "padmodes.debug");
        dbg = access(dp, F_OK) == 0;
    }
    if (dbg && now >= dbg_at) {                                    /* padmodes.debug beside the cfg: our lamps, as the game holds them */
        dbg_at = now + 1;
        for (int i = 0; i < PM.n; i++)
            for (int k = 0; PM.m[i].on && k < PM.m[i].nlamps; k++)
                say("modes: debug %s lamp %d mode %u colour %06x", PM.m[i].title, PM.m[i].lamps[k],
                    (unsigned)PM.lamp_modes[PM.m[i].lamps[k]], PM.lamp_colors ? (unsigned)PM.lamp_colors[PM.m[i].lamps[k]] : 0u);
    }
    pw_tick(live, up);                                            /* PAD-2367 */
    int shown = pm_newest();
    if (shown >= 0) {
        pm_mode_t *m = &PM.m[shown];
        if (PM.sh && (PM.sh->mode != shown || PM.sh->secs != (m->clock ? (int)(m->t_end - now + 0.999) : -1))) pm_panel(shown);
    } else if (PM.sh && PM.sh->on == 2 && now >= PM.shown_until) { PM.sh->on = 0; PM.sh->seq++; }
    ac_tick(g, !ball_end ? 0 : now_end ? up : PM.last_up, now_end ? bu : PM.last_ball);   /* PAD-2138 */
    pb_feed_tick(g, t, bo, up, bu, pf);                            /* PAD-2120: the score feed */
    {                                                              /* PAD-2633: the modes running, for its live events */
        const char *live_on[32];
        int n_live = 0;
        for (int i = 0; i < PM.n && n_live < 32; i++) if (PM.m[i].on && !PM.m[i].carried) live_on[n_live++] = PM.m[i].name;
        pb_feed_modes(live_on, n_live);
    }
    pbn_tick();                                                    /* PAD-2467 */
    pbc_tick(g, up, bu);                                           /* PAD-2580 */
    pbp_tick(g);                                                  /* PAD-2466 */
    cd_tick(live && !ball_end, up, pf, new_ball);                 /* PAD-2496 */
    co_tick(g, up);                                                /* PAD-2137 */
    /* PAD-2133: the game over ends a ball only when it reached play: Queen puts up a ball past the last (ball 6 of a
     * 5-ball game) as the game ends, and that one is never played */
    PM.ball_pf = new_ball ? (g && pf) : PM.ball_pf || (g && pf);
    px_tick(now_s(), g && !t && !bo && !ball_end);                /* PAD-2367 */
    PM.last_in_game = g; PM.last_tilt = t; PM.last_bonus = bo; PM.last_up = up; PM.last_ball = bu; PM.last_pf = pf;
    pm_busy = 0;
}

/* ------------------------------------------------------------------------------------------ PAD-2038: in the place of */
/* The game starts each of its timed modes with timed_mode_begin(ops) and each multiball with mb_mode_start(ops); the
   cfg lists every call the game makes to them (5-byte call or tail jump, checked by mkpbmodes.py). When a mode of
   ours claims one of the game's modes, each call is pointed at a small jump to pm_tm_hook / pm_mb_hook below: they
   start ours instead (and skip the game's start), or call the game's own start as it was. */
static int pm_in_place;

/* the game starts its mode g: -> 1 ours took its place (the game's start is skipped), 0 the game's goes ahead */
static int pm_place_take(int g)
{
    if (!*PM.in_game || *PM.in_tilt) return 0;
    int up = *PM.player_up;
    if (up < 1 || up > 4) return 0;
    int take = 0;
    char why[80];
    for (int i = 0; i < PM.n; i++) {
        pm_mode_t *m = &PM.m[i];
        if (m->b || !pm_has(m->place, m->nplace, g)) continue;
        if (m->on) { take = 1; continue; }                         /* ours already runs: the game's waits it out */
        if (pm_eligible(i) && pm_may(m, up)) {
            snprintf(why, sizeof why, "in the place of the game's %s %lx", PM.gm[g].kind == 't' ? "mode" : "multiball",
                     (unsigned long)PM.gm[g].ops);
            pm_earned(i, up, why, 1);
            take = 1;
        }
    }
    int b = pb_place(g);                                           /* Blocks modes' place scripts: -1 none */
    if (b == 1) take = 1;
    return take;
}

static void pm_place_call(char kind, void *ops)
{
    void (*real)(void *) = kind == 't' ? PM.tm_begin : PM.mb_start;
    int g = 0;
    while (g < PM.ngm && !(PM.gm[g].kind == kind && PM.gm[g].ops == (uintptr_t)ops)) g++;
    if (g == PM.ngm || !PM.gm[g].claimed || !PM.on || role != 1 || pm_in_place) { real(ops); return; }
    pm_in_place = 1;
    pm_tick();                                                     /* the ball and player as they are now */
    int take = pm_place_take(g);
    pm_in_place = 0;
    if (take) say("modes: the game's %s %lx: ours runs in its place", kind == 't' ? "mode" : "multiball",
                  (unsigned long)PM.gm[g].ops);
    else real(ops);
}

static void pm_tm_hook(void *ops) { pm_place_call('t', ops); }
static void pm_mb_hook(void *ops) { pm_place_call('m', ops); }

/* a page of ours within reach of a rel32 from every address lo to hi, MAP_FAILED when there is none */
static uint8_t *pm_near_page(uintptr_t lo, uintptr_t hi, long pg)
{
    uint8_t *t = MAP_FAILED;
    for (uintptr_t d = 1u << 20; d < (1u << 30) && t == MAP_FAILED; d += 1u << 20)
        for (int side = 0; side < 2 && t == MAP_FAILED; side++) {
            uintptr_t want = side ? ((hi + d) & ~(uintptr_t)(pg - 1)) : ((lo - d) & ~(uintptr_t)(pg - 1));
            if (!side && lo < d + (1u << 16)) continue;
            void *got = mmap((void *)want, (size_t)pg, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
            if (got == MAP_FAILED) continue;
            intptr_t far1 = (intptr_t)got - (intptr_t)lo, far2 = (intptr_t)got + 32 - (intptr_t)hi;
            if (far1 > INT32_MAX - 64 || far1 < INT32_MIN + 64 || far2 > INT32_MAX - 64 || far2 < INT32_MIN + 64) {
                munmap(got, (size_t)pg);
                continue;
            }
            t = got;
        }
    return t;
}

static void pm_jump_to(uint8_t *j, void (*fn)(void))
{
    uint64_t a = (uint64_t)(uintptr_t)fn;
    j[0] = 0x49; j[1] = 0xbb; memcpy(j + 2, &a, 8);                 /* movabs r11, hook */
    j[10] = 0x41; j[11] = 0xff; j[12] = 0xe3;                       /* jmp r11 */
}

/* PAD-2366: the game saved a ball. On the small stack of the game's own task: its own code, and a count for pm_tick */
static void pm_saved_took(void)
{
    PM.saved_fn();
    PM.saved_n++;
}

static void pm_saved_hook(void)
{
    if (!PM.saved_call) return;
    uint8_t *p = (uint8_t *)PM.saved_call;
    int32_t rel;
    memcpy(&rel, p + 1, 4);
    long pg = sysconf(_SC_PAGESIZE);
    uint8_t *t = p[0] == 0xe8 ? pm_near_page(PM.saved_call, PM.saved_call, pg) : MAP_FAILED;
    if (t == MAP_FAILED) { say("modes: the game's ball save cannot be watched: ball_saved will not happen"); return; }
    PM.saved_fn = (void (*)(void))(PM.saved_call + 5 + (intptr_t)rel);
    pm_jump_to(t, pm_saved_took);
    uintptr_t p0 = PM.saved_call & ~(uintptr_t)(pg - 1), p1 = (PM.saved_call + 5 + pg - 1) & ~(uintptr_t)(pg - 1);
    if (mprotect(t, (size_t)pg, PROT_READ | PROT_EXEC) || mprotect((void *)p0, p1 - p0, PROT_READ | PROT_WRITE | PROT_EXEC)) {
        say("modes: the game's code cannot be changed (%s): ball_saved will not happen", strerror(errno));
        return;
    }
    rel = (int32_t)((intptr_t)t - (intptr_t)(PM.saved_call + 5));
    memcpy(p + 1, &rel, 4);
    mprotect((void *)p0, p1 - p0, PROT_READ | PROT_EXEC);
    __builtin___clear_cache((char *)p0, (char *)p1);
    say("modes: the game's ball save, its call at %lx, is watched", (unsigned long)PM.saved_call);
}

static void pm_place_hook(void)
{
    int any = 0;
    for (int g = 0; g < PM.ngm; g++) any |= PM.gm[g].claimed;
    if (!any || PM.hooked) return;
    if (!PM.ncalls || (!PM.tm_begin && !PM.mb_start)) {
        say("modes: the file has no places for the game's mode starts: no mode can start in the place of one");
        return;
    }
    uintptr_t lo = PM.calls[0], hi = PM.calls[0];
    for (int c = 0; c < PM.ncalls; c++) { if (PM.calls[c] < lo) lo = PM.calls[c]; if (PM.calls[c] > hi) hi = PM.calls[c]; }
    /* each call must be what the cfg says: a call or jump to one of the two starts */
    for (int c = 0; c < PM.ncalls; c++) {
        const uint8_t *p = (const uint8_t *)PM.calls[c];
        int32_t rel;
        memcpy(&rel, p + 1, 4);
        uintptr_t to = PM.calls[c] + 5 + (intptr_t)rel;
        if ((p[0] != 0xe8 && p[0] != 0xe9) || (to != (uintptr_t)PM.tm_begin && to != (uintptr_t)PM.mb_start)) {
            say("modes: the game's call at %lx is not a mode start: no mode can start in the place of one",
                (unsigned long)PM.calls[c]);
            return;
        }
    }
    /* two jumps within reach of a rel32 from every call: mov r11, hook; jmp r11 */
    long pg = sysconf(_SC_PAGESIZE);
    uint8_t *t = pm_near_page(lo, hi, pg);
    if (t == MAP_FAILED) { say("modes: no room near the game's code for its mode starts: no mode in place of one"); return; }
    pm_jump_to(t, (void (*)(void))pm_tm_hook);
    pm_jump_to(t + 16, (void (*)(void))pm_mb_hook);
    if (mprotect(t, (size_t)pg, PROT_READ | PROT_EXEC)) { say("modes: mprotect: %s", strerror(errno)); return; }
    uintptr_t p0 = lo & ~(uintptr_t)(pg - 1), p1 = (hi + 5 + pg - 1) & ~(uintptr_t)(pg - 1);
    if (mprotect((void *)p0, p1 - p0, PROT_READ | PROT_WRITE | PROT_EXEC)) {
        say("modes: the game's code cannot be changed (%s): no mode can start in the place of one", strerror(errno));
        return;
    }
    for (int c = 0; c < PM.ncalls; c++) {
        uint8_t *p = (uint8_t *)PM.calls[c];
        int32_t rel;
        memcpy(&rel, p + 1, 4);
        uintptr_t to = PM.calls[c] + 5 + (intptr_t)rel;
        uint8_t *j = t + (to == (uintptr_t)PM.tm_begin ? 0 : 16);
        rel = (int32_t)((intptr_t)j - (intptr_t)(PM.calls[c] + 5));
        memcpy(p + 1, &rel, 4);
    }
    mprotect((void *)p0, p1 - p0, PROT_READ | PROT_EXEC);
    __builtin___clear_cache((char *)p0, (char *)p1);
    PM.hooked = 1;
    int n = 0;
    for (int g = 0; g < PM.ngm; g++) n += PM.gm[g].claimed;
    say("modes: %d of the game's calls to its mode starts go through PAD: %d of its modes can be "
        "replaced by ours", PM.ncalls, n);
}

/* ------------------------------------------------------------------------------------------ vidprog: the screen */
typedef struct { uint8_t r, g, b, a; } pm_color_t;
typedef struct { uint32_t flags; void *format; int w, h; } pm_surface_t;     /* SDL_Surface's first members */
static struct {
    int (*WasInit)(void);
    int (*Init)(void);
    void *(*OpenFont)(const char *, int);
    pm_surface_t *(*Render)(void *, const char *, pm_color_t);
    SDL_Texture *(*FromSurface)(SDL_Renderer *, pm_surface_t *);
    void (*FreeSurface)(pm_surface_t *);
    int (*SetDrawColor)(SDL_Renderer *, uint8_t, uint8_t, uint8_t, uint8_t);
    int (*SetDrawBlend)(SDL_Renderer *, int);
    int (*FillRect)(SDL_Renderer *, const rect_t *);
    int (*GetDrawColor)(SDL_Renderer *, uint8_t *, uint8_t *, uint8_t *, uint8_t *);
    int (*GetDrawBlend)(SDL_Renderer *, int *);
} pt;
static int pt_ok, pt_h;
static void *pt_font[3];

static int pm_text_bind(void)
{
#define T(f, n) if (!(*(void **)&pt.f = dlsym(RTLD_DEFAULT, n))) { say("modes: no panel (no %s)", n); return -1; }
    T(WasInit, "TTF_WasInit") T(Init, "TTF_Init") T(OpenFont, "TTF_OpenFont") T(Render, "TTF_RenderUTF8_Blended")
    T(FromSurface, "SDL_CreateTextureFromSurface") T(FreeSurface, "SDL_FreeSurface")
    T(SetDrawColor, "SDL_SetRenderDrawColor") T(SetDrawBlend, "SDL_SetRenderDrawBlendMode")
    T(FillRect, "SDL_RenderFillRect") T(GetDrawColor, "SDL_GetRenderDrawColor") T(GetDrawBlend, "SDL_GetRenderDrawBlendMode")
#undef T
    if (!pt.WasInit() && pt.Init() != 0) { say("modes: no panel (TTF_Init failed)"); return -1; }
    return 1;
}

/* the font file, looked for where the games keep theirs (vidprog runs in the game's folder: Queen's are in
   media/fonts, others' in fonts): the cfg's by name, else a bold one the games share, else the first by name */
static const char *const PM_FONT_DIRS[] = {"", "media/fonts/", "fonts/", "media/"};
static const char *const PM_FONT_PICKS[] = {"AvenirBlack.ttf", "Cinzel-Bold.ttf", "cabinsb.ttf"};

static int pm_font_at(char *path, size_t n, const char *name)
{
    for (size_t d = 0; d < sizeof PM_FONT_DIRS / sizeof *PM_FONT_DIRS; d++) {
        snprintf(path, n, "%s%s", PM_FONT_DIRS[d], name);
        if (access(path, R_OK) == 0) return 1;
    }
    path[0] = 0;
    return 0;
}

static char pt_path[300];                                         /* the panel's font: a Blocks mode's lines too */
static void pm_fonts(int H)
{
    char path[300] = "";
    int got = PM.font[0] && pm_font_at(path, sizeof path, PM.font);
    for (size_t i = 0; !got && i < sizeof PM_FONT_PICKS / sizeof *PM_FONT_PICKS; i++)
        got = pm_font_at(path, sizeof path, PM_FONT_PICKS[i]);
    for (size_t d = 1; !got && d < sizeof PM_FONT_DIRS / sizeof *PM_FONT_DIRS; d++) {
        DIR *dd = opendir(PM_FONT_DIRS[d]);
        struct dirent *e;
        char best[256] = "";
        while (dd && (e = readdir(dd))) {
            size_t l = strlen(e->d_name);
            if (l > 4 && l < sizeof best && !strcasecmp(e->d_name + l - 4, ".ttf") && (!best[0] || strcmp(e->d_name, best) < 0))
                snprintf(best, sizeof best, "%s", e->d_name);
        }
        if (dd) closedir(dd);
        if (best[0]) { snprintf(path, sizeof path, "%s%s", PM_FONT_DIRS[d], best); got = 1; }
    }
    snprintf(pt_path, sizeof pt_path, "%s", path);
    int sz[3] = {H / 14, H / 9, H / 18};
    for (int i = 0; i < 3; i++) pt_font[i] = path[0] ? pt.OpenFont(path, sz[i] > 8 ? sz[i] : 8) : NULL;
    pt_h = H;
    say("modes: the panel's font %s (%d px high screen)%s", path[0] ? path : "-", H, pt_font[0] ? "" : ": none opened, no panel");
}

/* a mode's own font (font_title, font_value, font_timer): one of the game's, opened once a size */
static void *pm_mode_font(const char *name, int px, void *dflt)
{
    static struct { char name[PM_PATH]; int px; void *f; } cache[96];
    static int n;
    if (!name[0]) return dflt;
    for (int i = 0; i < n; i++) if (cache[i].px == px && !strcmp(cache[i].name, name)) return cache[i].f ? cache[i].f : dflt;
    char path[300];
    void *f = pm_font_at(path, sizeof path, name) ? pt.OpenFont(path, px > 8 ? px : 8) : NULL;
    say("modes: font %s at %d px: %s", name, px, f ? path : "not found, the panel's own");
    if (n < 96) { snprintf(cache[n].name, sizeof cache[n].name, "%s", name); cache[n].px = px; cache[n++].f = f; }
    return f ? f : dflt;
}

static pm_color_t pm_col(uint32_t c, uint32_t dflt)
{
    if (!c) c = dflt;
    pm_color_t k = {(uint8_t)(c >> 24), (uint8_t)(c >> 16), (uint8_t)(c >> 8), (uint8_t)c};
    return k;
}

static void pm_line(SDL_Renderer *r, void *font, const char *s, pm_color_t c, int cx, int y, int *h_out)
{
    *h_out = 0;
    if (!font || !*s) return;
    pm_surface_t *su = pt.Render(font, s, c);
    if (!su) return;
    SDL_Texture *t = pt.FromSurface(r, su);
    rect_t d = {cx - su->w / 2, y, su->w, su->h};
    *h_out = su->h;
    pt.FreeSurface(su);
    if (!t) return;
    sdl.RenderCopy(r, t, NULL, &d);
    sdl.DestroyTexture(t);
}

static void pm_commas(char *out, size_t cap, long v)
{
    char b[32];
    snprintf(b, sizeof b, "%ld", v);
    int n = (int)strlen(b), k = 0;
    for (int i = 0; i < n && k < (int)cap - 2; i++) {
        out[k++] = b[i];
        if ((n - i - 1) % 3 == 0 && i < n - 1) out[k++] = ',';
    }
    out[k] = 0;
}

/* a picture or video frame of w x h fitted in the box at[] (percent of W x H), keeping its shape, centred */
static rect_t pm_fit(const int *at, int W, int H, int w, int h)
{
    rect_t b = {W * at[0] / 100, H * at[1] / 100, W * at[2] / 100, H * at[3] / 100};
    if (w <= 0 || h <= 0 || b.w <= 0 || b.h <= 0) return b;
    int fw = b.w, fh = (int)((long)b.w * h / w);
    if (fh > b.h) { fh = b.h; fw = (int)((long)b.h * w / h); }
    rect_t d = {b.x + (b.w - fw) / 2, b.y + (b.h - fh) / 2, fw, fh};
    return d;
}

/* pictures: SDL2_image, loaded once */
static struct { SDL_Texture *t; int w, h, tried; } pm_pic[PM_MAX];

/* PAD-2367: hud = yes: what is drawn next leaves the strip of the game's score alone (it is at the top or the bottom) */
static void pm_hud(SDL_Renderer *r, int on, int W, int H)
{
    int y = pm_hud_at[1], y2 = y + pm_hud_at[3];
    if (!on || pm_hud_at[3] <= 0) return;
    rect_t c = y >= 100 - y2 ? (rect_t){0, 0, W, H * y / 100} : (rect_t){0, H * y2 / 100, W, H - H * y2 / 100};
    sdl.RenderSetClipRect(r, &c);
}

static void pm_picture(SDL_Renderer *r, int i, int W, int H)
{
    static pm_surface_t *(*img_load)(const char *);
    pm_mode_t *m = &PM.m[i];
    if (!pm_pic[i].tried) {
        pm_pic[i].tried = 1;
        if (!img_load) *(void **)&img_load = dlsym(RTLD_DEFAULT, "IMG_Load");
        char p[700];
        pm_path(p, sizeof p, m->picture);
        pm_surface_t *s = img_load ? img_load(p) : NULL;
        if (s) {
            pm_pic[i].t = pt.FromSurface(r, s);
            pm_pic[i].w = s->w; pm_pic[i].h = s->h;
            pt.FreeSurface(s);
        }
        say("modes: picture %s: %s (%dx%d)", m->picture, pm_pic[i].t ? "loaded" : img_load ? "cannot load it" : "no IMG_Load",
            pm_pic[i].w, pm_pic[i].h);
    }
    if (!pm_pic[i].t) return;
    rect_t d = pm_fit(m->pic_at, W, H, pm_pic[i].w, pm_pic[i].h);
    pm_hud(r, m->hud, W, H);
    sdl.RenderCopy(r, pm_pic[i].t, NULL, &d);
    sdl.RenderSetClipRect(r, NULL);
}

/* videos: the game's own GStreamer (filesrc ! decodebin ! RGBA appsink), a frame pulled each time the screen is drawn */
static struct {
    int ok;
    void (*init)(int *, char ***);
    void *(*parse)(const char *, void **);
    void *(*by_name)(void *, const char *);
    int (*set_state)(void *, int);
    void (*unref)(void *);
    void *(*pull)(void *, uint64_t);
    int (*is_eos)(void *);
    void *(*sample_buffer)(void *);
    void *(*sample_caps)(void *);
    void *(*caps_structure)(void *, unsigned);
    int (*get_int)(void *, const char *, int *);
    int (*map)(void *, void *, int);
    void (*unmap)(void *, void *);
    void (*mini_unref)(void *);
    int (*seek)(void *, int, int, int64_t);
} gs;
static struct { void *pipe, *sink; SDL_Texture *t; int w, h; uint32_t runs; } pm_vid[PM_MAX + 3];   /* + a Blocks clip,
                                                                                                    an attract clip */
#define PA_SLOT (PM_MAX + 1)
#define PV_SLOT (PM_MAX + 2)                                       /* PAD-2492: the clip after a mode */

static int pm_gst(void)
{
    if (gs.ok) return gs.ok > 0;
#define G(f, n) if (!(*(void **)&gs.f = dlsym(RTLD_DEFAULT, n))) { say("modes: no video (no %s)", n); gs.ok = -1; return 0; }
    G(init, "gst_init") G(parse, "gst_parse_launch") G(by_name, "gst_bin_get_by_name") G(set_state, "gst_element_set_state")
    G(unref, "gst_object_unref") G(pull, "gst_app_sink_try_pull_sample") G(is_eos, "gst_app_sink_is_eos")
    G(sample_buffer, "gst_sample_get_buffer") G(sample_caps, "gst_sample_get_caps") G(caps_structure, "gst_caps_get_structure")
    G(get_int, "gst_structure_get_int") G(map, "gst_buffer_map") G(unmap, "gst_buffer_unmap")
    G(mini_unref, "gst_mini_object_unref") G(seek, "gst_element_seek_simple")
#undef G
    gs.init(NULL, NULL);
    gs.ok = 1;
    return 1;
}

static void pm_video_stop(int i)
{
    if (pm_vid[i].pipe) {
        gs.set_state(pm_vid[i].pipe, 1);                           /* GST_STATE_NULL */
        if (pm_vid[i].sink) gs.unref(pm_vid[i].sink);
        gs.unref(pm_vid[i].pipe);
    }
    if (pm_vid[i].t) sdl.DestroyTexture(pm_vid[i].t);
    memset(&pm_vid[i], 0, sizeof pm_vid[i]);
}

static int pv_hud;                                                /* PAD-2492: the end clip's mode keeps the score in sight */

/* slot i: mode i's video, or (PM_MAX) a Blocks mode's clip over the screen; runs moves: from its start again */
static void pm_video(SDL_Renderer *r, int i, const char *file, const int *at, int loop, uint32_t runs, int W, int H)
{
    if (!pm_gst()) return;
    if (pm_vid[i].pipe && pm_vid[i].runs != runs) pm_video_stop(i);   /* started again: from the start */
    if (!pm_vid[i].pipe) {
        char p[700], desc[1000];
        pm_path(p, sizeof p, file);
        snprintf(desc, sizeof desc, "filesrc location=\"%s\" ! decodebin ! videoconvert ! video/x-raw,format=RGBA ! "
                 "appsink name=padmodesink max-buffers=2 drop=true sync=true", p);
        void *err = NULL;
        pm_vid[i].pipe = gs.parse(desc, &err);
        pm_vid[i].runs = runs;
        if (!pm_vid[i].pipe) { say("modes: video %s: cannot play it", file); pm_vid[i].pipe = NULL; return; }
        pm_vid[i].sink = gs.by_name(pm_vid[i].pipe, "padmodesink");
        gs.set_state(pm_vid[i].pipe, 4);                           /* GST_STATE_PLAYING */
        say("modes: video %s", file);
    }
    if (!pm_vid[i].sink) return;
    void *s = gs.pull(pm_vid[i].sink, 0);
    if (s) {
        void *buf = gs.sample_buffer(s), *caps = gs.sample_caps(s);
        int w = 0, h = 0;
        void *st = caps ? gs.caps_structure(caps, 0) : NULL;
        if (st) { gs.get_int(st, "width", &w); gs.get_int(st, "height", &h); }
        if (w > 0 && h > 0 && (!pm_vid[i].t || w != pm_vid[i].w || h != pm_vid[i].h)) {
            if (pm_vid[i].t) sdl.DestroyTexture(pm_vid[i].t);
            pm_vid[i].t = sdl.CreateTexture(r, 0x16762004u /* ABGR8888: R G B A bytes */, SDL_TEXTUREACCESS_STREAMING, w, h);
            pm_vid[i].w = w; pm_vid[i].h = h;
        }
        uint8_t info[128];                                         /* GstMapInfo: data at 16, size at 24 */
        if (buf && pm_vid[i].t && gs.map(buf, info, 1)) {
            const void *data = *(void **)(info + 16);
            sdl.UpdateTexture(pm_vid[i].t, NULL, data, w * 4);
            gs.unmap(buf, info);
        }
        gs.mini_unref(s);
    } else if (gs.is_eos(pm_vid[i].sink) && loop)
        gs.seek(pm_vid[i].pipe, 3 /* GST_FORMAT_TIME */, 1 | 4 /* FLUSH | KEY_UNIT */, 0);
    if (pm_vid[i].t) {
        rect_t d = pm_fit(at, W, H, pm_vid[i].w, pm_vid[i].h);
        pm_hud(r, i < PM_MAX ? PM.m[i].hud : i == PV_SLOT && pv_hud, W, H);
        sdl.RenderCopy(r, pm_vid[i].t, NULL, &d);
        sdl.RenderSetClipRect(r, NULL);
    }
}

/* a Blocks mode's clip over the whole screen, then its words, screen text, counters and award (pbblocks.h) */
static void *pm_line_font(int px)
{
    static struct { int px; void *f; } cache[96];
    static int n;
    if (px < 8) px = 8;
    for (int i = 0; i < n; i++) if (cache[i].px == px) return cache[i].f;
    void *f = pt_path[0] ? pt.OpenFont(pt_path, px) : NULL;
    if (n < 96) { cache[n].px = px; cache[n++].f = f; }
    return f;
}

/* PAD-2367: a text in a box of its own: as high as the box, narrowed to its width; side -1 left, 0 centred, 1 right */
static void pm_line_at(SDL_Renderer *r, const char *font, const char *s, pm_color_t c, const rect_t *b, int side)
{
    int px = b->h * 5 / 6;                                        /* a line is about 6/5 of its font's size */
    if (!*s || b->w <= 0 || b->h <= 0) return;
    void *f = pm_mode_font(font, px < 8 ? 8 : px, pm_line_font(px));
    pm_surface_t *su = f ? pt.Render(f, s, c) : NULL;
    if (!su) return;
    SDL_Texture *t = pt.FromSurface(r, su);
    int w = su->w, h = su->h;
    pt.FreeSurface(su);
    if (!t) return;
    if (h > b->h) { w = (int)((long)w * b->h / h); h = b->h; }
    if (w > b->w) w = b->w;
    rect_t d = {b->x + (side < 0 ? 0 : side ? b->w - w : (b->w - w) / 2), b->y + (b->h - h) / 2, w, h};
    sdl.RenderCopy(r, t, NULL, &d);
    sdl.DestroyTexture(t);
}

static void pm_line_in(SDL_Renderer *r, const char *font, const char *s, pm_color_t c, const rect_t *b)
{
    pm_line_at(r, font, s, c, b, 0);
}

static SDL_Texture *pw_picture(SDL_Renderer *r, const char *f, int *w, int *h);
#include "pbtypes_draw.h"                                         /* PAD-2367: game types' menu, tables, initials */

static void pm_block_lines(SDL_Renderer *r, int W, int H)
{
    static const int box[8][4] = {{5, 61, 90, 13}, {5, 86, 90, 6}, {62, 4, 34, 6}, {62, 11, 34, 6}, {62, 18, 34, 6},
                                  {10, 30, 80, 18}, {15, 50, 70, 7}, {0, 0, 0, 0}};
    if (PM.sh->clip_on && PM.sh->clip[0]) {
        static const int full[4] = {0, 0, 100, 100};
        char f[PM_PATH];
        snprintf(f, sizeof f, "%s", PM.sh->clip);
        pm_video(r, PM_MAX, f, full, PM.sh->clip_loop, PM.sh->clip_seq, W, H);
    }
    if (PM.sh->gauge_mode) {                                      /* PAD-2036: the gauge's pips, up the right side */
        int n = PM.sh->gauge_count < 1 ? 1 : PM.sh->gauge_count > 12 ? 12 : PM.sh->gauge_count;
        long long lv = PM.sh->gauge_level;
        uint32_t c = PM.sh->gauge_rgb;
        int pip = H / 22, gap = pip / 3, x = W - W / 30 - pip, y0 = H * 80 / 100;
        pt.SetDrawBlend(r, SDL_BLENDMODE_BLEND);
        for (int k = 0; k < n; k++) {
            rect_t p = {x, y0 - k * (pip + gap) - pip, pip, pip};
            if (k < lv) pt.SetDrawColor(r, (c >> 16) & 255, (c >> 8) & 255, c & 255, 255);
            else pt.SetDrawColor(r, 60, 60, 60, 200);
            pt.FillRect(r, &p);
        }
    }
    if (PM.sh->menu.on && PM.sh->menu.n > 0 && PM.sh->gt_menu && GT.n) gt_menu(r, W, H);   /* PAD-2367 */
    else if (PM.sh->menu.on && PM.sh->menu.n > 0) {                   /* PAD-2036: a menu, its choice marked */
        int n = PM.sh->menu.n > 12 ? 12 : PM.sh->menu.n, sel = PM.sh->menu.sel, h = 0;
        uint32_t c = PM.sh->menu.rgb;
        int help = PM.sh->menu_help[0] != 0;                      /* PAD-2367: a mode's own row says what it does */
        int row = H / 16, bw = W * 56 / 100, bh = row * (n + 2 + help) + row / 2, bx = (W - bw) / 2, by = (H - bh) / 2;
        void *ft = pm_line_font(row * 4 / 5), *fi = pm_line_font(row * 7 / 10), *fs = pm_line_font(row / 2);
        rect_t box = {bx, by, bw, bh}, edge = {bx - 3, by - 3, bw + 6, bh + 6};
        char s[48];
        pt.SetDrawBlend(r, SDL_BLENDMODE_BLEND);
        pt.SetDrawColor(r, (c >> 16) & 255, (c >> 8) & 255, c & 255, 255);
        pt.FillRect(r, &edge);
        pt.SetDrawColor(r, 0, 0, 0, 235);
        pt.FillRect(r, &box);
        snprintf(s, sizeof s, "%s", PM.sh->menu.title);
        pm_line(r, ft, s, pm_col((c << 8) | 0xffu, 0xffb000ffu), W / 2, by + row / 6, &h);
        for (int k = 0; k < n; k++) {
            int y = by + row * (k + 1) + row / 4;
            if (k == sel) {
                rect_t bar = {bx + row / 3, y, bw - row * 2 / 3, row};
                pt.SetDrawColor(r, (c >> 16) & 255, (c >> 8) & 255, c & 255, 255);
                pt.FillRect(r, &bar);
            }
            snprintf(s, sizeof s, "%s", PM.sh->menu.item[k]);
            pm_line(r, fi, s, k == sel ? pm_col(0x000000ffu, 0) : pm_col(0xffffffffu, 0), W / 2, y + row / 10, &h);
        }
        if (help) {
            rect_t hb = {bx + row / 3, by + row * (n + 1) + row / 2, bw - row * 2 / 3, row * 3 / 5};
            pm_line_in(r, "", PM.sh->menu_help, pm_col(0xffffffffu, 0), &hb);
        }
        char hs[80];
        if (PM.sh->menu_hint[0]) snprintf(hs, sizeof hs, "%s   %d", PM.sh->menu_hint, (int)PM.sh->menu.secs);
        else snprintf(hs, sizeof hs, "%d", (int)PM.sh->menu.secs);   /* PAD-2130: the page's buttons, then its seconds */
        pm_line(r, fs, hs, pm_col(0xc0c0c0ffu, 0), W / 2, by + bh - row * 3 / 4, &h);
    }
    if (PM.sh->co_on) {                                           /* PAD-2137: the co-op box, at the top */
        int row = H / 14, h = 0, bw = W * 60 / 100, bx = (W - bw) / 2, by = H / 30;
        int n = PM.sh->co_line[2][0] ? 3 : 2;
        rect_t box = {bx, by, bw, row * n + row / 3}, edge = {bx - 3, by - 3, bw + 6, row * n + row / 3 + 6};
        void *fb = pm_line_font(row * 4 / 5), *fl = pm_line_font(row * 3 / 5);
        char cs[48];
        pt.SetDrawBlend(r, SDL_BLENDMODE_BLEND);
        pt.SetDrawColor(r, 255, 176, 0, 255);
        pt.FillRect(r, &edge);
        pt.SetDrawColor(r, 0, 0, 0, 230);
        pt.FillRect(r, &box);
        for (int k = 0; k < n; k++) {
            snprintf(cs, sizeof cs, "%s", PM.sh->co_line[k]);
            pm_line(r, k == 1 ? fb : fl, cs, pm_col(k == 0 ? 0xffb000ffu : 0xffffffffu, 0), W / 2,
                    by + row * k + row / 6, &h);
        }
    }
    for (int k = 0; k < 7; k++) {
        if (!PM.sh->line[k].mode || !PM.sh->line[k].s[0]) continue;
        char s[64];
        snprintf(s, sizeof s, "%s", PM.sh->line[k].s);
        int bh = H * box[k][3] / 100, h = 0;
        void *f = pm_line_font(bh * 4 / 5);
        uint32_t c = PM.sh->line[k].rgb;
        pm_line(r, f, s, pm_col((c << 8) | 0xffu, 0xffffffffu), W * (box[k][0] * 2 + box[k][2]) / 200,
                H * box[k][1] / 100 + bh / 10, &h);
    }
}

/* ------------------------------------------------------------------- PAD-2136: the owner's attract items, vidprog */
static struct { SDL_Texture *t; int w, h, tried; } pa_pic[PA_MAX];

static const char *pa_what(int i)
{
    static char b[200];
    struct pa_item *it = &PA.it[i];
    if (it->kind == 2) snprintf(b, sizeof b, "text \"%s\"%s", it->text[0], it->nlines > 1 ? "..." : "");
    else snprintf(b, sizeof b, "%s %s", it->kind ? "clip" : "picture", it->file);
    return b;
}

static void pa_down(const char *why, double now)
{
    say("modes: attract item %d down: %s", PA.cur + 1, why);
    if (pm_vid[PA_SLOT].pipe) pm_video_stop(PA_SLOT);
    PA.cur = -1;
    PA.next_at = now + PA.every;
}

static void pa_up(int i, double now)
{
    struct pa_item *it = &PA.it[i];
    if (i >= PA.n) {                                              /* PAD-2629: the week's card, as it is now */
        it->kind = 2; it->ms = 8000; it->nlines = PM.sh->wk_lines[i - PA.n];
        memcpy(it->text, PM.sh->wk_line[i - PA.n], sizeof PM.sh->wk_line[0]);
    }
    PA.cur = i; PA.bad = PA.clip_over = 0; PA.seq++;
    PA.until = now + (it->ms > 0 ? it->ms : 600000) / 1000.0;     /* a clip with no seconds: its end, at most 10 min */
    if (it->ms > 0) say("modes: attract item %d up: %s, %d s", i + 1, pa_what(i), it->ms / 1000);
    else say("modes: attract item %d up: %s, to its end", i + 1, pa_what(i));
}

/* each frame: the round's next step -> 1 an item is up */
static int pa_frame(void)
{
    int all = PA.n + PM.sh->wk_n;                                 /* PAD-2629 */
    if (!all && PA.cur < 0) return 0;
    double now = now_s();
    int ok = PM.sh->att_ok, pressed = PM.sh->att_press != PA.press_seen;
    PA.press_seen = PM.sh->att_press;
    if (ok && !PA.was_ok) PA.next_at = now + PA.every;           /* back in attract: the game's own first */
    PA.was_ok = ok;
    if (PA.cur >= 0) {
        struct pa_item *it = &PA.it[PA.cur];
        if (!ok) { pa_down("the game left attract", now); return 0; }
        if (pressed) { pa_down("a button was pressed", now); return 0; }
        const char *why = PA.bad ? "it cannot be shown" : it->kind == 1 && PA.clip_over ? "the clip ended"
                        : now >= PA.until ? "its time is up" : NULL;
        if (!why) return 1;
        int nx = PA.cur + 1;
        pa_down(why, now);
        if (nx < all) { pa_up(nx, now); return 1; }
        say("modes: attract items: the round is over; the next in %d s", PA.every);
        return 0;
    }
    if (pressed) PA.next_at = now + PA.every;
    if (!ok || now < PA.next_at || PM.sh->co_on || PM.sh->ch_a) return 0;   /* PAD-2137: co-op's result and records first; PAD-2466: a photo */
    say("modes: attract items: a round of %d", all);
    pa_up(0, now);
    return 1;
}

static void pa_line(SDL_Renderer *r, void *font, const char *s, pm_color_t c, int W, int y, int lh)
{
    if (!font || !*s) return;
    pm_surface_t *su = pt.Render(font, s, c);
    if (!su) return;
    SDL_Texture *t = pt.FromSurface(r, su);
    int w = su->w, h = su->h, maxw = W * 92 / 100;
    pt.FreeSurface(su);
    if (!t) return;
    if (w > maxw) { h = (int)((long)h * maxw / w); w = maxw; }   /* a long line: smaller, never cut */
    rect_t d = {(W - w) / 2, y + (lh - h) / 2, w, h};
    sdl.RenderCopy(r, t, NULL, &d);
    sdl.DestroyTexture(t);
}

/* the item up, full screen on black */
static void pa_draw(SDL_Renderer *r, int W, int H)
{
    static const int full[4] = {0, 0, 100, 100};
    static pm_surface_t *(*img_load)(const char *);
    int i = PA.cur;
    struct pa_item *it = &PA.it[i];
    rect_t all = {0, 0, W, H};
    pt.SetDrawBlend(r, 0);                                        /* SDL_BLENDMODE_NONE */
    pt.SetDrawColor(r, 0, 0, 0, 255);
    pt.FillRect(r, &all);
    if (it->kind == 0) {
        if (!pa_pic[i].tried) {
            pa_pic[i].tried = 1;
            if (!img_load) *(void **)&img_load = dlsym(RTLD_DEFAULT, "IMG_Load");
            char p[700];
            pm_path(p, sizeof p, it->file);
            pm_surface_t *su = img_load ? img_load(p) : NULL;
            if (su) { pa_pic[i].t = pt.FromSurface(r, su); pa_pic[i].w = su->w; pa_pic[i].h = su->h; pt.FreeSurface(su); }
            say("modes: attract picture %s: %s (%dx%d)", it->file, pa_pic[i].t ? "loaded" : img_load ? "cannot load it"
                : "no IMG_Load", pa_pic[i].w, pa_pic[i].h);
        }
        if (!pa_pic[i].t) { PA.bad = 1; return; }
        rect_t d = pm_fit(full, W, H, pa_pic[i].w, pa_pic[i].h);
        sdl.RenderCopy(r, pa_pic[i].t, NULL, &d);
    } else if (it->kind == 1) {
        pm_video(r, PA_SLOT, it->file, full, 0, PA.seq, W, H);
        if (!pm_vid[PA_SLOT].pipe) { PA.bad = 1; return; }
        if (pm_vid[PA_SLOT].sink && gs.is_eos(pm_vid[PA_SLOT].sink)) PA.clip_over = 1;
    } else {
        int n = it->nlines, px = H / (n <= 2 ? 7 : n <= 4 ? 9 : 11), lh = px * 5 / 4, h = 0;
        void *f = pm_mode_font(PA.font, px, pm_line_font(px));
        pm_color_t c = pm_col(PA.rgb, 0xffd040ffu);
        int y = (H - lh * n) / 2;
        for (int k = 0; k < n; k++, y += lh) pa_line(r, f, it->text[k], c, W, y, lh);
        (void)h;
    }
}

/* PAD-2367: a picture of ours by its file, read once -> NULL it cannot be shown */
static SDL_Texture *pw_picture(SDL_Renderer *r, const char *f, int *w, int *h)
{
    static struct { char f[PM_PATH]; SDL_Texture *t; int w, h; } pic[96];
    static int npic;
    static pm_surface_t *(*img_load)(const char *);
    int x = 0;
    while (x < npic && strcmp(pic[x].f, f)) x++;
    if (x == npic) {
        if (npic >= 96) return NULL;
        char path[700];
        if (!img_load) *(void **)&img_load = dlsym(RTLD_DEFAULT, "IMG_Load");
        pm_path(path, sizeof path, f);
        pm_surface_t *s = img_load ? img_load(path) : NULL;
        snprintf(pic[npic].f, PM_PATH, "%s", f);
        if (s) { pic[npic].t = pt.FromSurface(r, s); pic[npic].w = s->w; pic[npic].h = s->h; pt.FreeSurface(s); }
        say("modes: picture %s: %s (%dx%d)", f, pic[npic].t ? "loaded" : img_load ? "cannot load it"
            : "no IMG_Load", pic[npic].w, pic[npic].h);
        npic++;
    }
    *w = pic[x].w; *h = pic[x].h;
    return pic[x].t;
}

/* PAD-2367: the progress board: progress_picture, then each mode's lit picture, or its unlit one, over it */
static void pw_draw(SDL_Renderer *r, int W, int H)
{
    int i = PM.sh->board - 1;
    uint32_t got = PM.sh->board_got;
    if (i < 0 || i >= PM.n) return;
    for (int b = 0; b < PM.m[i].nboard; b++) {
        struct pw_pic *p = &PM.m[i].board[b];
        const char *f = p->k < 0 || got >> p->k & 1 ? p->lit : p->unlit;
        int w = 0, h = 0;
        SDL_Texture *t = *f ? pw_picture(r, f, &w, &h) : NULL;
        if (!t) continue;
        rect_t d = pm_fit(p->at, W, H, w, h);
        sdl.RenderCopy(r, t, NULL, &d);
    }
}

#include "pb_names.h"                                             /* PAD-2467: the players' names */
#include "pb_chat.h"                                              /* PAD-2580: the chat's vote */
#include "pbcaptions.h"                                           /* PAD-2489: the callouts' words */
#include "pb_photos.h"                                            /* PAD-2466: a photo beside a high score */

static int pm_drew;                                              /* PAD-2367: the last frame had something of ours */

/* PAD-2367: something of ours is on the screen, is due there, or has just left it (pb_repaint.h) */
static int pm_up(void)
{
    return pm_drew || PM.sh->on || PM.sh->clip_on || PM.sh->gauge_mode || PM.sh->menu.on || PM.sh->co_on || PM.sh->board || PM.sh->nm_player
        || PM.sh->gt_table || PM.sh->gt_ask || PM.sh->vend_mode || PM.sh->ch_a || pbc_up();
}

static void pm_draw(SDL_Renderer *r)
{
    pm_drew = 0;
    if (!PM.sh) return;
    int photo = pbp_frame(r);                                     /* PAD-2466 */
    int at_up = pa_frame();                                       /* PAD-2136 */
    int table = PM.sh->gt_table, ask = PM.sh->gt_ask;             /* PAD-2367 */
    if (PM.sh->att_up != at_up) PM.sh->att_up = at_up;
    uint32_t run = PM.sh->running;
    if (PM.sh->on != 1) run = 0;
    for (int i = 0; i < PM.n; i++)                                 /* a video of a mode no longer running: stopped */
        if (pm_vid[i].pipe && !(run & (1u << i))) pm_video_stop(i);
    int media = 0;
    for (int i = 0; i < PM.n; i++) if ((run & (1u << i)) && (PM.m[i].picture[0] || PM.m[i].video[0])) media = 1;
    if (pm_vid[PM_MAX].pipe && !PM.sh->clip_on) pm_video_stop(PM_MAX);
    int lines = PM.sh->clip_on;
    for (int k = 0; k < 8; k++) if (PM.sh->line[k].mode && PM.sh->line[k].s[0]) lines = 1;
    if (PM.sh->gauge_mode || PM.sh->menu.on || PM.sh->co_on || PM.sh->nm_player || pbc_up()) lines = 1;   /* PAD-2137: the co-op box */
    int panel = PM.sh->on && PM.sh->panel != 3;
    if (panel && !PM.sh->panel && PM.sh->line[5].mode && PM.sh->line[5].s[0]) {   /* PAD-2495: an award is in the middle too: it goes first */
        int w = PM.sh->mode;
        if (w < 0 || w >= PM.n || PM.m[w].panel_at[2] <= 0) panel = 0;
    }
    int vend = PM.sh->vend_mode;                                  /* PAD-2492 */
    if (vend < 1 || vend > PM.n || !PM.m[vend - 1].vend[0]) vend = 0;
    if (vend && now_s() >= PM.sh->vend_until) { PM.sh->vend_mode = vend = 0; say("modes: the clip after a mode is off the screen (30 s)"); }
    if (!vend && pm_vid[PV_SLOT].pipe) pm_video_stop(PV_SLOT);
    int board = PM.sh->board;                                     /* PAD-2367 */
    if (!media && !panel && !lines && !at_up && !board && !table && !ask && !vend && !photo && !PM.sh->cc_on) return;
    if (!pt_ok) pt_ok = pm_text_bind();
    if (pt_ok < 0) return;
    int W = 0, H = 0;
    SDL_Texture *tg = sdl.GetRenderTarget(r);
    if (tg) sdl.QueryTexture(tg, NULL, NULL, &W, &H);
    else sdl.GetRendererOutputSize(r, &W, &H);
    if (W <= 0 || H <= 0) return;
    pm_drew = 1;
    if (pt_h != H) pm_fonts(H);
    rect_t vp, clip;
    float sx = 1, sy = 1;
    int clipped = sdl.RenderIsClipEnabled ? sdl.RenderIsClipEnabled(r) : 0, blend = 0;
    uint8_t c0, c1, c2, c3;
    sdl.RenderGetViewport(r, &vp);
    sdl.RenderGetClipRect(r, &clip);
    sdl.RenderGetScale(r, &sx, &sy);
    pt.GetDrawColor(r, &c0, &c1, &c2, &c3);
    pt.GetDrawBlend(r, &blend);
    sdl.RenderSetScale(r, 1.0f, 1.0f);
    sdl.RenderSetViewport(r, NULL);
    sdl.RenderSetClipRect(r, NULL);
    if (at_up) pa_draw(r, W, H);                                   /* PAD-2136: over the game's attract */
    if (board) pw_draw(r, W, H);
    if (table) gt_sheet(r, W, H);
    if (ask) gt_initials(r, W, H);
    if (vend) {                                                   /* PAD-2492: under the modes' own */
        const pm_mode_t *vm = &PM.m[vend - 1];
        pv_hud = vm->hud;
        pm_video(r, PV_SLOT, vm->vend, vm->vend_at[2] > 0 ? vm->vend_at : vm->vid_at, 0, PM.sh->vend_runs, W, H);
        if (pm_vid[PV_SLOT].sink ? gs.is_eos(pm_vid[PV_SLOT].sink) : gs.ok < 0 || !pm_vid[PV_SLOT].pipe) {
            say("modes: the clip after a mode is off the screen (it has played)");
            PM.sh->vend_mode = 0;
        }
    }
    for (int i = 0; i < PM.n; i++)                                 /* video under */
        if ((run & (1u << i)) && PM.m[i].video[0])
            pm_video(r, i, PM.m[i].video, PM.m[i].vid_at, PM.m[i].video_loop, PM.sh->runs[i], W, H);
    for (int i = 0; i < PM.n; i++) if ((run & (1u << i)) && PM.m[i].picture[0]) pm_picture(r, i, W, H);
    int mi = PM.sh->mode >= 0 && PM.sh->mode < PM.n ? PM.sh->mode : -1;
    if (panel && pt_font[0]) {
        char title[64], value[48], timer[24] = "";
        snprintf(title, sizeof title, "%s", PM.sh->title);
        pm_commas(value, sizeof value, (long)PM.sh->value);
        if (PM.sh->on == 2)
            snprintf(timer, sizeof timer, "%s", PM.sh->result == 1 ? "COMPLETE" : "OVER");
        else if (PM.sh->secs >= 0)
            snprintf(timer, sizeof timer, "%d", (int)PM.sh->secs);
        int sz[3] = {H / 14, H / 9, H / 18};
        void *f[3];
        for (int k = 0; k < 3; k++) f[k] = mi >= 0 ? pm_mode_font(PM.m[mi].font[k], sz[k], pt_font[k]) : pt_font[k];
        int bh = H * 30 / 100, bw = W * 60 / 100;
        int by = PM.sh->panel == 2 ? H / 20 : PM.sh->panel == 1 ? H - bh - H / 20 : (H - bh) / 2;
        rect_t box = {(W - bw) / 2, by, bw, bh};
        const pm_mode_t *pl = mi >= 0 ? &PM.m[mi] : NULL;          /* PAD-2367: panel_at, title_at, value_at, timer_at */
        int moved = pl && pl->panel_at[2] > 0 && pl->panel_at[3] > 0;
        if (moved) {
            rect_t at = {W * pl->panel_at[0] / 100, H * pl->panel_at[1] / 100, W * pl->panel_at[2] / 100, H * pl->panel_at[3] / 100};
            box = at;
        }
        pm_color_t bc = pm_col(PM.sh->col[3], 0x000000c0u);
        pt.SetDrawBlend(r, SDL_BLENDMODE_BLEND);
        pt.SetDrawColor(r, bc.r, bc.g, bc.b, bc.a);
        pt.FillRect(r, &box);
        int y = by + bh / 12, h = 0;
        static const int own[3][4] = {{2, 6, 96, 29}, {2, 34, 96, 41}, {2, 75, 96, 21}};    /* in a moved panel */
        static const uint32_t dflt[3] = {0xffd040ffu, 0xffffffffu, 0x80e0ffffu};
        const char *txt[3] = {title, value, timer};
        for (int k = 0; k < 3; k++) {
            const int *a = pl && pl->txt_at[k][2] > 0 && pl->txt_at[k][3] > 0 ? pl->txt_at[k] : moved ? own[k] : NULL;
            pm_color_t c = pm_col(PM.sh->col[k], dflt[k]);
            if (a) {
                rect_t b = {box.x + box.w * a[0] / 100, box.y + box.h * a[1] / 100, box.w * a[2] / 100, box.h * a[3] / 100};
                pm_line_in(r, pl->font[k], txt[k], c, &b);
                y += sz[k] * 6 / 5;                                /* the texts under it stay where they were */
            } else {
                pm_line(r, f[k], txt[k], c, W / 2, y, &h);
                y += h;
            }
        }
    }
    if (lines) pm_block_lines(r, W, H);
    pbn_draw(r, W, H);                                            /* PAD-2467 */
    pbc_draw(r, W, H);                                            /* PAD-2580 */
    if (photo) pbp_draw(r, W, H, photo);                          /* PAD-2466 */
    if (PM.sh->cc_on) cap_draw(r, W, H);                           /* PAD-2489 */
    pt.SetDrawColor(r, c0, c1, c2, c3);
    pt.SetDrawBlend(r, blend);
    sdl.RenderSetScale(r, sx, sy);
    sdl.RenderSetViewport(r, &vp);
    sdl.RenderSetClipRect(r, clipped ? &clip : NULL);
}

static int pm_io(void)
{
    return PM.on && !PM.fast;
}

/* PAD-2367: do the game's coil commands pass our gate (a mode that holds a ball, or its launch), and which board */
static int pm_gated(void)
{
    return PM.on && (PG.on || PG.by_hand || PM.fast || QH.on);       /* PAD-2369: a FAST game's drivers are always learned */
}

static int pm_fast(void)
{
    return PM.fast;
}
