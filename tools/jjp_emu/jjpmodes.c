/* jjpmodes.c - the JJP mode SDK runtime: custom modes, defined as data, inside
 * any JJP game, from outside its binary.
 *
 * PAD-1335 proved one hard-coded mode on Guns N' Roses; PAD-1337 makes it the
 * SDK.  This library is preloaded into the game (the rig: run_game.sh with
 * JJP_MODS_SO; a machine: the guarded padmodes.sh hook a PAD-written install
 * ISO adds to scripts/rungame.sh).  It patches NO game code.  The retail game
 * is a Sentinel LDK Envelope whose functions are ciphertext until called, but
 * it EXPORTS its whole C++ engine in .dynsym, and everything a mode needs is a
 * callable function or a plain data pointer:
 *
 *   mode     one engine `Mode` per definition, built by the game's own
 *            Mode::Mode and run by Mode::start on the game's proc system and
 *            timer.  Its vtable is a copy of Mode's with four virtuals of ours
 *            (start choreo, tick work, is_timer_paused, total choreo).  Slots
 *            are found by ADDRESS in _ZTV4Mode, never by a fixed offset: the
 *            compiler folded several empty virtuals into one body, so equal
 *            addresses are told apart by declaration order.
 *   shots    every named Switch is a global whose +0x10 is the dispatch the
 *            game runs as a proc; we wrap that pointer (one aligned store) and
 *            call the game's dispatch first.  The game never loses a switch.
 *   points   Mode::score_and_total: the game scores, totals and draws them.
 *   sounds   SoundEffect globals (se_*), played through their own vtable.
 *   lamps    one LampBuffer of our own, above the game's mode layers and
 *            below its award / attract layers, built by the game's own
 *            LampBuffer::LampBuffer; our lamps are lp_* / ls_* globals set
 *            with Lamp::set and handed back with Lamp::transparent.
 *   screen   drawn on the backbuffer before the real al_flip_display, with
 *            the GAME's own fonts (JJPEFont globals, font_*) through the
 *            game's own font_plot_outline_shadow - the look of its own modes.
 *   hold     (PAD-1348, the default) while a custom mode runs, the game's
 *            mode and multiball starts are refused: the start and restart
 *            slots of every Mode / MultiballRule class (found by the game's
 *            typeinfo) point at a gate (see "run alone" below).
 *   yield    a custom mode never starts while a game mode or a multiball
 *            runs, and pauses (timer held, shots ignored, screen hidden) when
 *            one starts under it (a mode the game starts past the gate, or
 *            with game_modes = pause) - unless its file says otherwise.  The game's
 *            modes are found by scanning the game's own symbols for objects
 *            whose vtable carries Mode::is_running; modes already running at
 *            ball start (a title's always-on modes) do not count.
 *
 * Definitions: JJP_MODS_DIR (default: the "modes" folder beside this library)
 * holds title.cfg (title-wide defaults) and one <name>.mode per mode, both
 * `key = value` lines (MODES.md beside this file documents every key).
 * Log: /jjpe/temp/jjpmodes.log.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <execinfo.h>
#include <signal.h>
#include <setjmp.h>
#include <sys/ucontext.h>
#include <dlfcn.h>
#include <elf.h>
#include <link.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <stddef.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/uio.h>
#include <ctype.h>
#include <time.h>
#include <unistd.h>
#include <errno.h>
#include <fcntl.h>                   /* PAD-1992: a score table kept in /jjpe/perm */
#include <sys/stat.h>
#include <sys/wait.h>                  /* PAD-2799 */

#define SDK_VERSION "3"
#include "blk_rt.h"                  /* PAD-2392: a watched mode says which block runs */
#include "blkshow.h"                 /* PAD-2369: a light show drawn over the playfield */
#include "modes/sdk/jjp_mode.h"     /* PAD-1384: a mode's own C++ (code = <name>) */

/* ---- log ------------------------------------------------------------------ */
static FILE *logf_;
static pthread_mutex_t log_mu = PTHREAD_MUTEX_INITIALIZER;
static void lg(const char *fmt, ...)
{
    pthread_mutex_lock(&log_mu);
    if (!logf_) {
        const char *p = getenv("JJP_MODS_LOG");
        logf_ = fopen(p && *p ? p : "/jjpe/temp/jjpmodes.log", "a");
        if (!logf_) logf_ = stderr;
    }
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    fprintf(logf_, "[jjpmodes %ld.%03ld] ", (long)ts.tv_sec, ts.tv_nsec / 1000000);
    va_list ap; va_start(ap, fmt); vfprintf(logf_, fmt, ap); va_end(ap);
    fputc('\n', logf_); fflush(logf_);
    pthread_mutex_unlock(&log_mu);
}

/* PAD-2392: Try it's watched modes: how long the app has held the whole game still in all, which no clock of ours counts */
static volatile uint32_t *blk_said[32];
static volatile int nblk_said;

static long now_ms(void)
{
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    uint32_t still = 0;                          /* read after the clock: a hold is added before the game goes on */
    for (int i = 0; i < nblk_said; i++) if (blk_said[i][14] > still) still = blk_said[i][14];
    return ts.tv_sec * 1000L + ts.tv_nsec / 1000000L - (long)still;
}

static void *sym(const char *name) { return name && *name ? dlsym(RTLD_DEFAULT, name) : NULL; }
#define PCL_LOG lg
#include "padclips.h"                /* PAD-2135: random clips */
static int th_now(void);
#define PTH_LOG lg
#define PTH_NOW th_now
#include "padthemes.h"               /* PAD-2497: themes */
#define PS_LOG(...) lg(__VA_ARGS__)   /* padsounds.h and padsaved.h log the same way */
#include "padsounds.h"               /* PAD-2134: music modes and the other sound options */
#include "padlayout.h"                /* PAD-2372: the practice menu's order, folders and names */
#include "padsaved.h"                 /* PAD-2133: saved progress */
static int sv_on;                     /* PAD-2133: a mode saves progress (its code imports jm_saved_put) or title.cfg saved_progress = on */
static int sv_said;                   /* title.cfg set saved_progress */
static void sv_cfg(const char *v);

/* PAD-1982: music_duck = game | light | none | <0-100>: the share of the music kept under a callout's full dip. */
static int duck_of(const char *file, const char *v)
{
    if (!strcmp(v, "game")) return 0;
    if (!strcmp(v, "light")) return 70;
    if (!strcmp(v, "none")) return 100;
    int n = 0; const char *e = v;                  /* no strtol: it is __isoc23_strtol on a new glibc, missing on the game's */
    while (*e >= '0' && *e <= '9' && n <= 100) n = n * 10 + (*e++ - '0');
    if (e != v && (!*e || (*e == '%' && !e[1])) && n <= 100) return n;
    lg("%s: music_duck = %s is not game, light, none or 0-100; the game's own dip stays", file, v);
    return 0;
}
static void *need(const char *name)
{
    void *p = sym(name);
    if (!p) lg("MISSING engine symbol %s", name);
    return p;
}

/* ---- the game's engine, by exported name ---------------------------------- */
typedef void (*mode_ctor_t)(void *self, const char *name, int id, void *mgr, void *lamp,
                            unsigned run_id, unsigned grace_id, unsigned gg_id,
                            void *audit_a, void *audit_b);
typedef void (*swd_t)(unsigned int);
typedef int (*int_fn_t)(void);
typedef void (*vfn0_t)(void *);
typedef int (*vbool_t)(void *);
typedef void (*vint_t)(void *, int);
typedef void (*vull_t)(void *, unsigned long long);
typedef struct { float r, g, b, a; } ALLEGRO_COLOR;
typedef struct { float m[4][4]; } ALLEGRO_TRANSFORM;
typedef void (*lb_ctor_t)(void *self, int prio, void (*fn)(void *), const char *name, int flags);
typedef void (*lamp_set_t)(void *lamp, void *lb, unsigned char r, unsigned char g,
                           unsigned char b, unsigned char a);
typedef void (*lamp_tr_t)(void *lamp, void *lb);
typedef void *(*jfont_t)(void *jjpefont);
typedef void (*plot_os_t)(const void *font, ALLEGRO_COLOR c, ALLEGRO_COLOR outline, int ow,
                          ALLEGRO_COLOR shadow, int so, float x, float y, int flags, const char *t);

static mode_ctor_t mode_ctor;
static int_fn_t state_get, balls_in_play;
/* PAD-2012: Godfather's weapon (built on the spinners, started with Action): the game pays every award through
 * weapon_calc_score (x times a table entry in half-units while the weapon runs or is in its grace, else x). */
static unsigned long long (*weapon_calc)(unsigned long long);
static int ingame_state = 5;
static int ingame_explicit;            /* title.cfg set ingame_state */
static int ingame_learned;             /* ...or the runtime learned it (learn_ingame) */
static int (*ball_flag)(void);         /* game_flow_get_ball_in_play: 0 in attract, 1 with a ball in play */

/* Mode vtable slot byte offsets (from the vptr), found at install. */
static int VT_START = -1, VT_END = -1, VT_SET_TIME = -1, VT_IS_RUNNING = -1,
           VT_SCORE = -1, VT_TIMER_PAUSED = -1, VT_TICK = -1, VT_START_CHOREO = -1,
           VT_TOTAL_CHOREO = -1;
static int mode_seconds_off = 0x48;   /* int, whole seconds left; checked at first start */
#define MODE_OBJ_BYTES 0x1000         /* GnR's Mode is 0x118; room for any title */
#define MODE_VT_SLOTS  64
static uintptr_t *mode_vt;            /* _ZTV4Mode */
static uintptr_t our_vt[MODE_VT_SLOTS + 2];

static inline void *vslot(void *obj, int off) { return *(void **)(*(char **)obj + off); }

/* PAD-1365: JJP's first engine generation (The Wizard of Oz 08.02) has no
 * Mode class; its modes are plain functions run on procs (twister_mode_start,
 * twister_mode_proc_run ...).  There a custom mode runs as the engine's
 * Mode::start does it, read off Wonka 03.03's decrypted Mode code, but with
 * our own function as the run proc: proc_cret(id, fn, survive 0) (=
 * proc_create flag 2), one proc_sleep(1) a tick at 125 ticks a second, the
 * seconds counted by us, points through score_add_to_player_up(points, false)
 * (Mode::score_and_total's own call).  The ball end kills it as it kills every
 * proc without a survive flag; proc_id_exists says so.  Every name is the
 * same mangled engine function on both generations (same sizes too), so the
 * path is proven on Wonka with JJP_MODS_ENGINE=proc. */
static int engine_proc;                /* 1: modes run on procs of ours (no Mode class, or JJP_MODS_ENGINE=proc) */
static unsigned (*p_cret)(unsigned, void (*)(unsigned), int);
static unsigned (*p_create)(unsigned, void (*)(unsigned), int, int);
static void (*p_sleep)(unsigned);
static int (*p_exists)(unsigned);
static unsigned long long (*score_up)(unsigned long long, int);
#define PROC_TICKS 125                 /* Mode::run_proc: 0x7d ticks of proc_sleep(1) to the second */

/* ---- definitions ----------------------------------------------------------- */
#define MAX_MODES 24
#define MAX_LIST  24
/* PAD-1973 (API 7): a mode's code lights hundreds of lamps (Godfather's hot
 * rails are 62 + 62, its back panel 60), fades them and runs strips. */
#define MAX_CODE_LAMPS 512
#define MAX_STRIPS 16
#define MAX_STRIP_LAMPS 160
#define TICK_MS_DEFAULT 100   /* tick(): ten times a second until jm_tick_rate */
#define HOLD_MAX_S 60     /* PAD-1971: a held ball goes on after this, whatever the code says */
#define MAX_SW    384      /* PAD-2040: every switch of a game, for code that hears them all (GNR has 297) */
#define POLICY_PAUSE 0
#define POLICY_END 1
#define POLICY_IGNORE 2
#define POLICY_HOLD 3     /* PAD-1348, the default: the game's starts are refused while ours runs */
#define MAX_GAME_MODES 256

/* PAD-1354: start rules from the game's own hook lists.  Each start_on word is
 * one Hook<...>::list the game runs at that moment; our node on it raises the
 * start (see "start rules" below). */
static const struct { const char *word, *hook; } EVENTS[] = {
    { "ball_start", "HookBallStart_" }, { "first_ball", "HookFirstBall_" }, { "last_ball", "HookLastBall_" },
    { "valid_playfield", "HookValidPlayfield_" }, { "ball_saved", "HookBallSave_" },
    { "extra_ball", "HookExtraBallAwarded_" }, { "multiball_end", "HookMultiballEnd_" },
};
#define NEVENTS ((int)(sizeof EVENTS / sizeof *EVENTS))
#define MAX_SHOT_LAMPS 64      /* light_shots (PAD-2493): ties.py MAX_SHOT_LAMPS */
#define MAX_SEL_HOLD 16
#define ONCE_NO 0
#define ONCE_BALL 1
#define ONCE_GAME 2
#define MAX_SP 8                /* shot_points lines (PAD-1508) */
#define MAX_ALSO 3              /* start_also lines */
#define MAX_AT 8                /* sound_at lines */
#define MAX_CFG_LINE 4096       /* a .mode / title.cfg line, with its newline */
#define MAX_BY 16               /* sound_by_mode lines of a mode (PAD-2492) */
#define MAX_BEDS 4               /* music_files: more music of its own, jm_music (PAD-2040) */
#define MAX_OWN 48              /* sound_files: sound files of the mode folder its code plays (PAD-1948) */
#define LP_AUTO 0               /* lamp_pattern: blink at lamp_blink, solid when it is 0 (before PAD-1508) */
#define LP_SOLID 1
#define LP_BLINK 2
#define LP_PULSE 3
#define LP_CHASE 4
#define MAX_ALL 32              /* start_all names, progress lines (PAD-1512) */
#define MAX_PLAYERS 8
#define MAX_GAME_TYPES 9       /* lines on the attract menu besides the normal game */

/* A lamp its code lit: fading from `from` to `rgb` over fade_ms from t0
 * (API 7), then held, blinking at `blink` flashes a second. */
struct code_lamp { void *o; unsigned rgb, from; int blink, fade_ms; long t0; };
/* A strip (API 7, PAD-1973): lamps in order and the effect the runtime runs
 * along them every proc tick.  shown[] is what each lamp showed last; a new
 * effect fades in from snap[] (what they showed when it was asked for). */
struct strip {
    int n, fx, ms, size;
    unsigned c1, c2;
    long t0, xf_ms;
    void *o[MAX_STRIP_LAMPS];
    unsigned shown[MAX_STRIP_LAMPS], snap[MAX_STRIP_LAMPS];
    unsigned spark[MAX_STRIP_LAMPS]; long spark_at[MAX_STRIP_LAMPS];
    unsigned updates; long counted_at;     /* trace: frames that changed a lamp, per second */
    char what[48];
};
typedef struct {
    char file[64], name[48], title[64];
    int nstart, start_sw[MAX_LIST], start_count;
    unsigned start_on;                    /* bit i = EVENTS[i] (PAD-1354) */
    char after[512];                      /* start_after: " name name " game mode globals / classes, or any */
    unsigned char after_sel[MAX_GAME_MODES];
    long long start_score;                /* the player up's score reaching it starts the mode */
    int ncombo, combo_sw[MAX_LIST], combo_ms;
    int count_reset_ball, start_once;     /* start_count_reset = ball; start_once = ONCE_* */
    int nshot, shot_sw[MAX_LIST];
    long long points, complete_points;
    int seconds, complete;
    void *snd_start, *snd_shot, *snd_end, *snd_complete;
    char snd_names[4][96];
    int nlamp; void *lamp[MAX_LIST];
    unsigned lamp_rgb; int lamp_blink;
    void *font_title, *font_value, *font_timer;
    unsigned title_rgba, value_rgba, timer_rgba, panel_rgba;
    int game_modes, panel;     /* panel: 0 middle, 1 bottom, 2 top, 3 none */
    /* PAD-1515: the layout editor's places: panel_at (% of the screen; set, it takes the panel word's
     * place) and title_at / value_at / timer_at (% of the panel), each text fitted into its box */
    float panel_at[4]; int has_panel_at; float txt_at[3][4]; int has_txt_at[3];
    int hold_multiballs;       /* with game_modes = hold: refuse the game's multiball starts too (default yes) */
    int auto_launch;           /* PAD-2437: a mode's multiball launches every ball from the shooter lane itself (default yes) */
    char allow[1024];          /* allow_game_modes: " name name " the game may still start while ours holds */
    /* own media (PAD-1352): files in the mode folder */
    unsigned char own_snd[4];  /* sound_* names a file of ours, not a game se_* */
    int sound_kind;            /* the game channel our sound files play on (se_type_t: 2 fanfare...) */
    char sound_like[96], music_like[96];   /* a game se_* to copy instead of the channel's first */
    char music_file[160];
    void *music;               /* our music: a game SoundEffect on the music channel, our sample */
    char pic_file[160]; float pic_at[4]; void *pic_bmp; int pic_w, pic_h; int pic_failed;
    char vid_file[160]; float vid_at[4]; int vid_loop;
    char vend_file[160]; float vend_at[4]; int has_vend_at;   /* PAD-2492: the clip after the mode has ended */
    /* PAD-2492: sound_by_mode: another sound in the operator's music mode 2 to 8 (which: 0 start, 1 shot, 2 end,
     * 3 complete, 4 music); by_base: the plain keys' own, which every other music mode plays */
    int nby; struct { int mode, which, own; char name[96]; void *se; } by[MAX_BY];
    void *by_base[5]; int by_held; const char *by_music;
    int nown; struct { char name[96]; void *se; } own[MAX_OWN];   /* sound_files */
    volatile int vid_swap, pic_swap;      /* jm_video / jm_picture (API 4, PAD-1948): the frame pass changes it */
    struct video *vid;
    struct stage *stage; long linger_until;   /* the stage (API 5, PAD-1948) */
    /* balls (PAD-1353), all through the engine's one ball saver (see "balls") */
    int mb_balls, mb_save;     /* multiball = <balls in play> [ball save s]; 0 = no multiball */
    /* PAD-2130: the values as the file has them; each start sets the live ones from the player up's handicap
     * and the difficulty (use_handicap = no: as written) */
    int hc_off, b_seconds, b_complete, b_mb_save, b_ball_save;
    int nmb_on, mb_on_sw[MAX_LIST];    /* multiball_on: the balls come at the first hit, not at the start */
    int nadd, add_sw[MAX_LIST], add_max;   /* add_ball = <switches> [times] */
    int ball_save;             /* ball_save = <s>, a mode without a multiball */
    int no_clock;              /* seconds = 0: the ball's end ends it, on a multiball one ball left; no timer */
    int mb_code;               /* multiball_on = code (PAD-1971): its code serves the balls (jm_multiball) */
    int mb_last;               /* PAD-2010: multiball_until = last_ball - one ball left plays on; the ball's end (or its code) ends it */
    /* PAD-1971: a clean choreography */
    unsigned gs_key, gs_now;   /* game_sounds: the game's channels (bit = se_type) muted by the form, and now (jm_game_sounds) */
    int duck_key, duck_now;    /* PAD-1982: music_duck - how much of the music a callout's dip keeps (0 = the game's own dip, 100 = none), the form's and now (jm_music_duck) */
    int hold_key;              /* hold_ball = yes: no ball moves from its start until its code lets go (jm_hold_ball) */
    int hud_key, hud_under;    /* PAD-1987: hud = yes - the game's own score bar stays on show over its screen (ST_LAYERS);
                                  this run's (jm_hud): over the stage's layers below hud_under, 0 = the stage covers it */
    int nstart_at, start_at_sw[MAX_LIST];   /* start_at: an earned start waits for a ball on one of these */
    int at_hit, pending_player;
    /* coils (PAD-1353): an index into wcs[], -1 = none */
    int coil_start, coil_shot, coil_complete, coil_start_ms, coil_shot_ms, coil_complete_ms;
    int coil_hold, coil_hold_ms, coil_hold_power;
    int hold_on;               /* coil_hold_on: 0 = the scoring shots, 1 = the start, 2 = its own switches */
    int nhold_sw, hold_sw[MAX_LIST];
    /* runtime */
    void *mode;
    int count, hits, secs, paused, ended_logged;
    const char *volatile want_end;     /* an end asked for outside a proc, done in the mode's own tick */
    long long total;
    int running_seen;
    int mb_served, mb_seen2, adds, saver_ours, mb_checked;
    long mb_served_at, one_ball_since;
    int one_ball_logged;       /* PAD-2010: multiball_until = last_ball said "plays on" (or its fault) this serve */
    int saver_cs;              /* the saver's time left (1/100 s) just after our last request */
    int combo_pos; long combo_t;          /* combo: how far along, and when the last step was */
    const char *pending;                  /* a start raised by a rule, waiting for a free moment in this ball */
    long pending_log;
    unsigned score_done;                  /* start_score: bit p = player p already started it this game */
    int runs_ball, runs_game;
    /* the proc engine (PAD-1365): our own run proc, our own clock */
    unsigned pid;                         /* its proc id */
    volatile int p_on, p_seen;            /* running; the proc has run once */
    long p_at;                            /* ms clock it was created */
    /* its own C++ (PAD-1384): code = <name> -> <name>.so in the mode folder */
    char code[64];
    blk_rt blk; int blk_no;       /* PAD-2392: what a watched build says, and whether it was asked for */
    /* PAD-2746: the last change of it that was answered, the one told to wait; its old watch file and that one's pauses */
    int live_serial, live_told; unsigned live_frozen; volatile uint32_t *blk_was;
    char blk_key[48]; int bot_on; /* PAD-2579: its key there, and whether the bot's log says it runs */
    const struct jm_mode *cm;
    int ncl; struct code_lamp *cl;        /* lamps its code lit (MAX_CODE_LAMPS, made at first use) */
    struct strip *st;                     /* its lamp strips (API 7; MAX_STRIPS, made at first use) */
    /* PAD-2369 (API 19): its drawn light show, the game's own show it asked for, its gauge, its panel's number */
    struct { bs_run_t run; bs_step_t *steps; int n, cap, gi_ours; } dr;
    char gshow[64];                       /* waits for the game's proc thread (starts_tick) */
    int gauge_n; long long gauge_v; unsigned gauge_rgb;
    int has_pnum; long long pnum;
    int tick_ms;                          /* tick() every this many ms (jm_tick_rate) */
    char ctitle[64];                      /* jm_title: the panel's title this run */
    long started_at, code_tick_at;
    int run_player;                       /* PAD-2293: who is playing this run (1 up; 0 not known) */
    const char *end_why;                  /* why it is ending (for the code's end()) */
    unsigned short sw_hits[MAX_SW];       /* each switch's hits this run */
    /* Spike 2's rules, carried over (PAD-1508) */
    int nsp; struct { int n, sw[MAX_LIST]; long long pts; } sp[MAX_SP];      /* shot_points lines */
    int ladder_rising;                    /* points_ladder = rising: the Nth scoring shot pays N x its value */
    int nend, end_sw[MAX_LIST];           /* end_shots */
    int start_max, cooldown_s;            /* start_max: starts a game; cooldown: seconds after its end */
    long ended_at;                        /* ms clock of its last end (0: not this game) */
    int nalso; struct { int n, sw[MAX_LIST], count, got; } also[MAX_ALSO];   /* start_also lines */
    char needs[48]; int needs_ball, needs_idx;                               /* start_needs */
    int nat; struct { int secs; char name[96]; void *se; unsigned char own, done; } at[MAX_AT];   /* sound_at */
    int shot_every;                       /* sound_shot_every: the shot sound on every Nth scoring shot */
    int lamp_pattern;                     /* LP_*: lamp_pattern */
    char inplace[512];                    /* in_place_of: " name name " the game's mode globals / classes */
    const char *volatile inplace_hit;     /* the gate refused one of them: start ours (starts_tick) */
    void *pass_obj, *pass_h; int pass_re, pass_ball; char pass_name[96];   /* PAD-2042: the game's, after ours */
    /* the game's modes played, a progress board, a game type (PAD-1512; "played" below) */
    int nall; char all_name[MAX_ALL][64]; /* start_all: the game's modes / multiballs (globals or classes) */
    int all_need;                         /* start_all_count: how many of them start it (0 = every one) */
    unsigned all_got[MAX_PLAYERS + 1];    /* bit a: player p played all_name[a] toward the next start */
    int nonl;                             /* PAD-2137: its `online` lines (on_cfg) */
    struct { unsigned char when; long long n; char count[24]; char sw[48]; } onl[8];
    int nprog; struct { int a; char mode[64], lit[160], unlit[160]; void *bl, *bu; int wl, hl, wu, hu;
                        float at[4]; int has_at; } prog[MAX_ALL];   /* at: its own box (PAD-1515) */
    float prog_at[4]; int prog_secs;      /* progress_at, progress_seconds */
    char prog_pic[160]; void *prog_bmp; int prog_bw, prog_bh;   /* progress_picture: under every line (PAD-1948) */
    long prog_until;                      /* ms clock the board shows to */
    const void *prog_lit_by;              /* the running game mode that lit a pane: the board shows at its end */
    char gtype[48];                       /* game_type: its line on the attract menu */
    /* PAD-1992: a game picked as its game type ends with it (game_over), and its own high score table
     * (score_table = places), kept in /jjpe/perm, entered and shown in attract */
    int game_over, ts_places, ts_every, ts_secs, ts_n, ts_bw, ts_bh;
    unsigned ts_post, ts_run;            /* PAD-2536: bit p: player p's best run of this game waits for the table; the game this run is of */
    long long ts_best[MAX_PLAYERS + 1];
    int ts_lit, ts_fresh;                /* the best new place (-1: none); the table shows once when attract is back */
    char ts_title[64], ts_pic[160];
    float ts_at[4], ts_pic_at[4];
    void *ts_bmp, *ts_font_title, *ts_font_line;
    unsigned ts_panel, ts_title_rgba, ts_line_rgba;
    struct { char ini[12]; long long score; int player; } ts[10];   /* player: its winner in the game that just ended */
    int vm_idx;                          /* PAD-1674: video_mode = <slug> -> vmodes[vm_idx - 1] (0: none) */
    /* API 14 (PAD-2040) */
    long always_at;                      /* ms clock of its code's last always() */
    int last_balls;                      /* balls in play at the last frame: fewer is a drain */
    int btn_take, btn_l_was, btn_r_was;  /* jm_buttons(1): the flipper buttons and Action are its code's */
    int flip_off;                        /* jm_flippers(0) */
    int nbed; struct { char name[96]; void *se; } bed[MAX_BEDS];   /* music_files, for jm_music */
    void *music0; int music_swapped;     /* its own music, while jm_music has another on */
    int game_due14;                      /* the game's start hook fired: ball("game") at the first frame in play */
    /* PAD-2493 (jjp_rules.c) */
    int ends_clock; unsigned ends_ev;    /* ends_on: clock, or a game event's bit */
    int select; char seltitle[33];       /* starts_on = select, select_title */
    int sel_due;                         /* its start is earned and waits for the list: 1 a switch's, 2 a rule's */
    int sel_hold[MAX_SEL_HOLD], nsel_hold;   /* the start switches a ball rests on */
    int on_run;                 /* PAD-2493: started and not over: a tick without it is a run left from before */
    int carried, carry_out; long carry_at, carry_until, carry_back_at; const char *carry_end;   /* between balls */
    int carry_btn, carry_flip, carry_ncl, carry_show, carry_st[MAX_STRIPS];
    void *sl[MAX_SHOT_LAMPS]; int nsl; unsigned sl_rgb; int sl_pat;   /* light_shots: the lamps of the shots that score */
} pm_t;

static pm_t pms[MAX_MODES];
static int npm;
static pm_t sel_pm;                                   /* PAD-2493: the mode list, as the holder of a held ball */
static int sel_open;                                  /* PAD-2493: the mode list is up */
static void shotlamps_load(void), carry_tick(int ig), sel_tick(int ig), sel_consider(int ig), sel_let_go(void), sel_switch(int si);
static void sel_install(void), sel_draw(void), mode_carry(pm_t *m), carry_finish(pm_t *m, const char *why), carry_frame(pm_t *m, int st, int ig);
static int sel_swallow(int si), selects(const pm_t *m), carry_wanted(pm_t *m);
static void code_started(pm_t *m), code_tick(pm_t *m), code_over(pm_t *m, const char *why);   /* PAD-1384 */
static void code14_frame(int ig), code14_ball_end(void), code14_buttons(pm_t *m), code14_over(pm_t *m);   /* PAD-2040 */
static int code_swallow(int si, unsigned a);
static int gs_ours;                                   /* PAD-1515: below, "the game's own screen" */
static void gs_parse(const char *k, const char *v);
static int gs_nfiles;
static const char *gs_file_of(const void *b);
static int load_code(pm_t *m);
static int cc_declare(const char *mode, const char *line);   /* PAD-2019: a row under CUSTOM CODE */
static void cc_stock_cfg(const char *v);                      /* PAD-2019: title.cfg stock_setting */
static void hc_cfg(const char *k, const char *v);             /* PAD-2130: title.cfg handicap / difficulty */
static void co_cfg(const char *v);                            /* PAD-2137: title.cfg co-op and teams */
static void cp_cfg(const char *v);                            /* PAD-2131: title.cfg competition */
static int cp_row(void);                                      /* PAD-2131: the Prolonged Competition row is On */
static int ip_idle(void);                                     /* PAD-2164: nobody has played the ball for 6 s */
static void ip_played(const char *sw);
static void ip_cfg(const char *v);
static void pr_cfg(const char *v);                            /* PAD-2132: title.cfg practice */
static int pr_on;                                             /* PAD-2132: title.cfg practice = on */
static int ac_cvd, ac_spoken;                                 /* PAD-2138: title.cfg colour_blind, spoken_scores (jjp_access.c) */
static void ac_cfg(const char *k, const char *v);
static void qh_cfg(const char *v);                            /* PAD-2488: title.cfg quiet_hours (jjp_quiet.c) */
static void cap_cfg(const char *v);                           /* PAD-2489: title.cfg captions (jjp_captions.c) */
static void cap_loaded(void *p, const char *path, void *mem), cap_gone(void *p), cap_start(void *v, int stream), cap_forget(void *v);
static int cap_wants_sounds(void);
static void cap_stop(void *v);
static void ac_media(void);
static int co_team(int p), co_side(void);                     /* PAD-2137: the side a player plays for */
static long long co_side_score(int p);
static int feed_board_result(const char *name, size_t cap, int player, long long points, int won, long ms, const char *no);
static void feed_modes(const char *const *names, int n);    /* PAD-2633: the modes running now, for the live events */
static const char *wk_hold(const char *name);     /* PAD-2629: jjp_week.h */
static int pr_pick;
static const char *board_no(int p);      /* PAD-2293: jjp_feed.c's mode boards; why player p's run does not count */
static int feed_online_add(const char *name, long long n);   /* PAD-2137: jjp_feed.c's online counts */
static long long feed_online_count(const char *name);
static int feed_online(void), feed_count_name_ok(const char *s);
static volatile int co_game;                                  /* PAD-2137: (the co-op section, below the menu's) */
static int co_show, co_installed, co_players;
static int cd_valid;                                          /* PAD-2496: the ball in play has been launched */
static long co_banner_until;
static void co_frame(void), co_draw_screen(void), co_draw_banner(void);
/* PAD-2496: awards, characters and the handicap's ball save (jjp_cards.c) */
static void cd_cfg(const char *k, const char *v), cd_new_game(void), cd_count(int kind, int p, long long n), cd_game_end(int n, const long long *sc);
static void aw_drop(void), cr_consider(int ig), cr_head(void), cr_take(void), cd_ball(int on), cd_save_tick(int ig), cd_install(void);
static void cd_draw_award(float W, float H, void *ft, void *fl);
static int cd_next(void), cr_wanted(void), cd_ability(int p), cd_scale(int n, int p, int count);
static int nmj_on;                                            /* PAD-2467: the live score feed asks for the players' names (below) */
static void nmj_frame(void), nmj_media(void);
static void *nmj_font;                                        /* title.cfg's font_value: the names' font (none: the built-in one) */
static void on_cfg(pm_t *m, const char *v), on_fire(pm_t *m, int when, const char *sw);
/* PAD-2136: the owner's photos, clips and text cards in attract (jjp_attract.c) */
static void at_cfg(const char *k, const char *v); static void at_style(const pm_t *base);
static int at_champions, at_cur;
static int ini_open; static int ini_frame(void); static void ini_draw(void), ini_install(void), ini_rows(void), ini_typed(int p, const char *name);   /* PAD-2645: jjp_initials.c */
static void (*ini_music(void))(void); static int ini_wants_lamps(void); static void ini_lights(void);   /* PAD-2816 */
static int phj_up; static int phj_frame(void); static void phj_draw(void), phj_install(void);   /* PAD-2466: jjp_photos.c */
static int hc_player(void);                                    /* PAD-2130: the player up, getter looked up */
static int hc_need(pm_t *m);                                  /* PAD-2130: the starts it needs, player up */
static volatile int cc_modes_loaded;
/* PAD-1674: video modes (jjp_vmode.c, included below) */
static int vm_playing(const pm_t *m);
static void vmj_key(pm_t *m, const char *k, const char *v), vm_begin(pm_t *m), vm_tick(pm_t *m), vm_install(void);
static void vm_ball_came(int si);
static int vm_load_files(pm_t *m), vm_swallow(int si, unsigned a), vm_wants_music(void);
static void vm_make_sounds(void), vm_watch(void);
static int vm_last_sw = -1; static long vm_last_sw_at;
static int vmp_on_any(void);

typedef struct { char name[96]; void *obj; void *orig; char every; } wsw_t;   /* every: added only for code that hears every switch (PAD-2040) */
static wsw_t wsw[MAX_SW];
static int nwsw;

static char moddir[512];
/* PAD-1997: what is installed, in one line (version.txt beside the modes folder, written by the stick or
 * the build: "<modes> <version> / PAD <version>"), drawn small at the foot of the challenge's score table
 * and the game type menu, so the owner can read it out; JJP_MODS_VERSION stands in for the file */
static char pad_version_line[96];
static int background_explicit;                 /* title.cfg named them */
static char game_name[64];                      /* title.cfg `game`: GAMENAME these modes are for */
/* PAD-1987: the game's own score bar (the player, the score, balls to go, credits), kept on show over a
 * mode's screen that asks for it (hud = yes, jm_hud).  hud_bar = <top> <part>: the bar is everything the
 * game draws below <top> percent of the screen, and <part> (a name the census gives) is drawn only while
 * the bar is up.  A frame without that part (Godfather's family chooser, the game's own films) has no bar:
 * the mode's screen covers it all.  Godfather 02.03's is built in: its bar's top edge (the crest's) is 628
 * of 768 pixels, and atlas_playerup is its player number, drawn on no other screen.  Guns N' Roses
 * 03.03's too (and the LE mods on it): its bar starts with the inlane patch's ring at 541 of 768, and
 * atlas_playerup_score is the score's own picture; the bar's dark backing is part of its stage picture. */
static float hud_top;                       /* 0: this title's bar is not known */
static char hud_part[64];
static int hud_bar_set;
static void hud_bar_parse(const char *file, const char *v)
{
    char *e = NULL, part[64] = "";            /* no sscanf: glibc 2.38 headers bind it to a symbol the image lacks */
    float t = strtof(v, &e);
    if (e && e != v) { while (*e == ' ' || *e == '\t') e++; int n = 0; while (e[n] && e[n] != ' ' && e[n] != '\t' && n < 63) { part[n] = e[n]; n++; } part[n] = 0; }
    if (*part && t >= 50 && t < 100) {
        hud_top = t; snprintf(hud_part, sizeof hud_part, "%s", part); hud_bar_set = 1;
    } else lg("%s: hud_bar = %s is not <top, 50-99> <part name>; ignored", file, v);
}
static void hud_bar_default(void)
{
    const char *gn = getenv("GAMENAME");
    if (hud_bar_set) lg("the game's score bar: below %.1f%% of the screen, up while %s is drawn (title.cfg)", hud_top, hud_part);
    else if ((gn && !strcasecmp(gn, "Godfather")) || !strcasecmp(game_name, "Godfather")) {
        hud_top = 81; snprintf(hud_part, sizeof hud_part, "atlas_playerup");
        lg("the game's score bar: below %.0f%% of the screen, up while %s is drawn (Godfather's own)", hud_top, hud_part);
    } else if ((gn && !strcasecmp(gn, "GunsNRoses")) || !strcasecmp(game_name, "GunsNRoses")) {
        hud_top = 70.5f; snprintf(hud_part, sizeof hud_part, "atlas_playerup_score");
        lg("the game's score bar: below %.1f%% of the screen, up while %s is drawn (Guns N' Roses' own)", hud_top, hud_part);
    }
}
static char background_names[1024];
static char gt_normal[48] = "NORMAL GAME", gt_title[48] = "GAME TYPE";   /* title.cfg game_type_normal / game_type_title */
#define GT_HINT_ACTION "FLIPPERS TO CHOOSE - START OR ACTION TO PLAY"   /* the default on a title with Action (PAD-2028) */
/* PAD-1512: the menu's look, all title.cfg (MODES.md "The game type menu's look"): its box (empty =
 * centred, sized to its lines), colors, the game's fonts, a hint line, a picture of ours under it */
static struct {
    char hint[96]; float at[4]; int has_at;
    unsigned panel, bar, title, item, pick, pick_bar, hint_rgba;
    void *font_title, *font_item, *font_hint;
    char pic_file[160]; float pic_at[4]; void *pic_bmp; int pic_w, pic_h;
    /* PAD-1515: its heading, its lines and its hint, each a box in % of the menu's box */
    float t_at[4], l_at[4], h_at[4]; int has_t, has_l, has_h;
    int hint_set;                         /* title.cfg names its hint (PAD-2028) */
} gtl = { "FLIPPERS TO CHOOSE - START TO PLAY", {0, 0, 0, 0}, 0,
          0x000000e0, 0xffdc00ff, 0xffdc00ff, 0x9a9a9aff, 0xffffffff, 0xffffff38, 0xc8c8c8ff,
          NULL, NULL, NULL, "", {0, 0, 100, 100}, NULL, 0, 0, {0}, {0}, {0}, 0, 0, 0, 0 };

/* ---- config parsing -------------------------------------------------------- */
static char *trim(char *s)
{
    while (*s == ' ' || *s == '\t') s++;
    char *e = s + strlen(s);
    while (e > s && (e[-1] == ' ' || e[-1] == '\t' || e[-1] == '\r' || e[-1] == '\n')) *--e = 0;
    return s;
}

/* Own number parsers: glibc 2.38+ headers send atoi/strtol to __isoc23_strtol
 * under _GNU_SOURCE, which the image's glibc (Ubuntu 21.10) does not have. */
static long long num(const char *v)
{
    long long x = 0; int neg = 0;
    while (*v == ' ') v++;
    if (*v == '-') { neg = 1; v++; }
    for (; *v; v++) {
        if (*v >= '0' && *v <= '9') x = x * 10 + (*v - '0');
        else if (*v == ',' || *v == '_') continue;
        else break;
    }
    return neg ? -x : x;
}
static unsigned long hexnum(const char *v)
{
    unsigned long x = 0;
    for (; *v; v++) {
        int c = *v, d = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10
                      : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
        if (d < 0) break;
        x = x * 16 + (unsigned)d;
    }
    return x;
}

static unsigned parse_rgba(const char *v, unsigned dflt)
{
    if (!v || !*v) return dflt;
    if (*v == '#') v++;
    size_t n = strlen(v);
    unsigned long x = hexnum(v);
    if (n == 6) return (unsigned)((x << 8) | 0xff);
    if (n == 8) return (unsigned)x;
    return dflt;
}

/* "12.5" (own parser, as num(): no libc number calls the image's glibc may lack) */
static float fnum(const char **pv)
{
    const char *v = *pv; float x = 0, f = 0.1f; int neg = 0;
    while (*v == ' ' || *v == '\t' || *v == ',') v++;
    if (*v == '-') { neg = 1; v++; }
    for (; *v >= '0' && *v <= '9'; v++) x = x * 10 + (float)(*v - '0');
    if (*v == '.') for (v++; *v >= '0' && *v <= '9'; v++, f /= 10) x += (float)(*v - '0') * f;
    if (*v == '%') v++;
    *pv = v;
    return neg ? -x : x;
}

/* `x y w h`, percent of the screen (or of the panel the box is in); a bad box leaves the default.
 * 1 when the box was taken. */
static int parse_box(const char *v, float *out)
{
    float b[4]; const char *p = v;
    for (int i = 0; i < 4; i++) { const char *q = p; b[i] = fnum(&p); if (p == q) return 0; }
    if (b[2] <= 0 || b[3] <= 0) return 0;
    memcpy(out, b, sizeof b);
    return 1;
}

/* A sound value that names a file of ours (by its extension) rather than a game se_*. */
static int is_media_file(const char *v, const char *const *exts)
{
    const char *dot = strrchr(v, '.');
    if (!dot || strchr(dot, '/')) return 0;
    for (; *exts; exts++) if (!strcasecmp(dot + 1, *exts)) return 1;
    return 0;
}
static const char *const SOUND_EXTS[] = { "wav", "ogg", "flac", "opus", NULL };

/* se_type_t, the game's sound channels (read off Wonka 03.03: music/ (.ogg) are 1,
 * fanfare/ 2, speech/ 3 and 4, fx/ 5, loops 6 - the engine's, shared by every title). */
static int sound_kind_of(const char *v)
{
    return !strcmp(v, "music") ? 1 : !strcmp(v, "fanfare") ? 2 : !strcmp(v, "speech") ? 3
         : !strcmp(v, "fx") || !strcmp(v, "effects") ? 5 : 2;
}

/* PAD-1971: game_sounds = all | none | <channels heard>: the game's own channels a mode mutes, a bit per se_type.
 * Music is never one of them (the music key is the mode's say over it). */
#define SG_FANFARE (1u << 2)
#define SG_SPEECH  ((1u << 3) | (1u << 4))
#define SG_FX      ((1u << 5) | (1u << 6))           /* effects and the loops */
#define SG_ALL     (SG_FANFARE | SG_SPEECH | SG_FX)
static int sw_index(const char *name)
{
    for (int i = 0; i < nwsw; i++) if (!strcmp(wsw[i].name, name)) return i;
    if (nwsw >= MAX_SW) { lg("too many shots (max %d): %s ignored", MAX_SW, name); return -1; }
    void *o = sym(name);
    if (!o) { lg("no switch called %s in this game", name); return -1; }
    snprintf(wsw[nwsw].name, sizeof wsw[nwsw].name, "%s", name);
    wsw[nwsw].obj = o;
    return nwsw++;
}
static unsigned sg_parse(const char *file, const char *v)
{
    if (!v || !*v || !strcmp(v, "all")) return 0;
    if (!strcmp(v, "none")) return SG_ALL;
    unsigned heard = 0;
    char b[160]; snprintf(b, sizeof b, "%s", v);
    for (char *s, *t = strtok_r(b, " ,\t", &s); t; t = strtok_r(NULL, " ,\t", &s)) {
        if (!strcmp(t, "fx") || !strcmp(t, "effects")) heard |= SG_FX;
        else if (!strcmp(t, "speech")) heard |= SG_SPEECH;
        else if (!strcmp(t, "fanfare") || !strcmp(t, "fanfares")) heard |= SG_FANFARE;
        else lg("%s: game_sounds: %s is not fx, speech or fanfare; left out", file, t);
    }
    return SG_ALL & ~heard;
}
static const char *sg_words(unsigned mute)
{
    static char w[64];
    if (!mute) return "all";
    if ((mute & SG_ALL) == SG_ALL) return "none";
    snprintf(w, sizeof w, "%s%s%s", mute & SG_FX ? "" : " fx", mute & SG_SPEECH ? "" : " speech", mute & SG_FANFARE ? "" : " fanfare");
    return *w ? w + 1 : "none";
}


static int parse_switches(char *v, int *out)
{
    int n = 0;
    for (char *t = strtok(v, " ,\t"); t && n < MAX_LIST; t = strtok(NULL, " ,\t")) {
        int i = sw_index(t);
        if (i >= 0) out[n++] = i;
    }
    return n;
}

static int lamp_like(void *o);

/* ---- coils (PAD-1353): which a mode may touch, decided here, never by the file ----
 * A JJP coil is a named `Coil` global (coil_magnet_1, coil_vuk_tv...) in the
 * engine's coil_table: +0x08 its label, +0x10 the pulse ms the game built it
 * with, +0x28 what it is doing (0 off, 3 a pulse, 4 a duty-cycled hold for
 * +0x30 ms, 2 a duty-cycled hold with no end), +0x3c the hold's 32-step on/off
 * pattern.  A hold of ours is always the timed kind (state 4), so the engine
 * ends it by itself; the watchdog below ends it sooner when it should, and at
 * its time at the latest.  The lists are
 * by name, as JJP names its coils on every title, and jjpport.py carries the
 * same lists (tests hold the two together). */
static const char *const COIL_NEVER[] = {      /* the game's own ball handling and flippers */
    "flipper", "trough", "autolaunch", "auto_launch", "autoplunge", "plunger", "sling", "jet", "bumper",
    "stepper", "relay", "power", "ticket", "null", "motor", NULL };
static const char *const COIL_ANYWAY[] = {     /* ...except these, whatever else the name says */
    "shaker", NULL };
static const char *const COIL_HOLDABLE[] = {   /* built to stay on: magnets, diverters, posts, lights */
    "magnet", "divert", "post", "gate", "shaker", "flash", "lamp", "light", "led", NULL };
#define COIL_PULSE_GAP_MS   250     /* between two pulses of one coil */
#define COIL_PULSES_A_MIN   20      /* per coil */
#define COIL_PULSE_MAX_MS   1000    /* and never longer than the game's own pulse for it */
#define COIL_HOLD_MIN_MS    100
#define COIL_HOLD_MAX_MS    5000    /* Spike 2's longest magnet grab (PAD-381) */
#define COIL_HOLD_COOL_MS   3000    /* off at least this long between holds */
#define COIL_HOLDS_A_MIN    6
#define COIL_HOLD_POWER_MAX 16      /* of 32: at most half on */
#define COIL_OBJ_STATE 0x28
#define COIL_OBJ_PATTERN 0x3c
#define MAX_COILS 32

static int name_has(const char *n, const char *const *list)
{
    for (int i = 0; list[i]; i++) if (strstr(n, list[i])) return 1;
    return 0;
}

typedef struct {
    char name[64]; void *obj; int cap_ms; unsigned char pulse_ok, hold_ok, missed;
    long last_pulse, win_at; int win_n;
    volatile int holding; void *owner; long held_at, until, hold_end, hwin_at; int hwin_n; unsigned pattern;
} wc_t;
static wc_t wcs[MAX_COILS];
static int nwc;
static int coil_holds_on;           /* title.cfg coil_holds = on: holds wait for a machine check */
static volatile int coil_watch_up;  /* the watchdog that ends every hold is running */

static int coil_index(const char *name)
{
    for (int i = 0; i < nwc; i++) if (!strcmp(wcs[i].name, name)) return i;
    if (strncmp(name, "coil_", 5)) { lg("%s is not a coil name (coil_...)", name); return -1; }
    if (nwc >= MAX_COILS) { lg("too many coils (max %d): %s ignored", MAX_COILS, name); return -1; }
    if (!sym(name)) { lg("no coil called %s in this game", name); return -1; }
    snprintf(wcs[nwc].name, sizeof wcs[nwc].name, "%s", name);
    wcs[nwc].pulse_ok = !name_has(name, COIL_NEVER) || name_has(name, COIL_ANYWAY);
    wcs[nwc].hold_ok = wcs[nwc].pulse_ok && name_has(name, COIL_HOLDABLE);
    if (!wcs[nwc].pulse_ok) lg("%s is one of the game's own ball, flipper or power coils: a mode may not fire it", name);
    return nwc++;
}

/* "<coil> [ms]" -> index, ms (0 = the coil's own pulse) */
static int parse_coil(char *v, int *ms)
{
    char *t = strtok(v, " ,\t"), *a = strtok(NULL, " ,\t");
    *ms = a ? (int)num(a) : 0;
    return t ? coil_index(t) : -1;
}

static int parse_lamps(char *v, void **out)
{
    int n = 0;
    for (char *t = strtok(v, " ,\t"); t && n < MAX_LIST; t = strtok(NULL, " ,\t")) {
        void *o = sym(t);
        if (!o) { lg("no lamp called %s in this game", t); continue; }
        out[n++] = o;
    }
    return n;
}

/* `key = value` lines (# and ; comment lines, a trailing ' #' comment) -> fn. */
static int read_kv(const char *path, void (*fn)(void *ctx, const char *k, char *v), void *ctx)
{
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    char line[MAX_CFG_LINE];                        /* mkjjpmodes.py refuses a longer line (PAD-1948: a cut-off sound_files) */
    while (fgets(line, sizeof line, f)) {
        char *s = trim(line);
        if (!*s || *s == '#' || *s == ';') continue;
        char *eq = strchr(s, '=');
        if (!eq) continue;
        *eq = 0;
        char *k = trim(s), *v = trim(eq + 1);
        char *hash = strstr(v, " #");               /* trailing comment */
        if (hash) { *hash = 0; v = trim(v); }
        fn(ctx, k, v);
    }
    fclose(f);
    return 1;
}

/* "<words> <last>": cut the last word off v in place and return it; NULL when v is one word (PAD-1508) */
static char *cut_last(char *v)
{
    char *s = trim(v), *w = s + strlen(s);
    while (w > s && w[-1] != ' ' && w[-1] != '\t') w--;
    if (w == s) return NULL;
    w[-1] = 0;
    trim(s);
    return w;
}
/* a whole number as num() and the check read it: digits, with , or _ between them */
static int is_digits(const char *p)
{
    if (!p || *p < '0' || *p > '9') return 0;
    for (; *p; p++) if ((*p < '0' || *p > '9') && *p != ',' && *p != '_') return 0;
    return 1;
}

static void apply_kv(pm_t *m, const char *k, char *v)
{
    char buf[MAX_CFG_LINE]; snprintf(buf, sizeof buf, "%s", v);
    if (!strcmp(k, "name")) snprintf(m->name, sizeof m->name, "%s", v);
    else if (!strcmp(k, "title")) snprintf(m->title, sizeof m->title, "%s", v);
    else if (!strcmp(k, "start")) m->nstart = parse_switches(buf, m->start_sw);
    else if (!strcmp(k, "start_count")) m->start_count = (int)num(v);
    else if (!strcmp(k, "shots")) m->nshot = parse_switches(buf, m->shot_sw);
    else if (!strcmp(k, "points")) m->points = num(v);
    else if (!strcmp(k, "seconds")) m->seconds = (int)num(v);
    else if (!strcmp(k, "complete")) m->complete = (int)num(v);
    else if (!strcmp(k, "complete_points")) m->complete_points = num(v);
    else if (!strcmp(k, "sound_start") || !strcmp(k, "sound_shot") || !strcmp(k, "sound_end")
             || !strcmp(k, "sound_complete")) {
        int i = k[6] == 's' && k[7] == 't' ? 0 : k[6] == 's' ? 1 : k[6] == 'e' ? 2 : 3;
        snprintf(m->snd_names[i], 96, "%s", v);
        m->own_snd[i] = (unsigned char)is_media_file(v, SOUND_EXTS);
    }
    else if (!strcmp(k, "sound_channel")) m->sound_kind = sound_kind_of(v);
    else if (!strcmp(k, "sound_like")) snprintf(m->sound_like, sizeof m->sound_like, "%s", v);
    else if (!strcmp(k, "music_like")) snprintf(m->music_like, sizeof m->music_like, "%s", v);
    else if (!strcmp(k, "music")) snprintf(m->music_file, sizeof m->music_file, "%s", v);
    else if (!strcmp(k, "picture")) snprintf(m->pic_file, sizeof m->pic_file, "%s", v);
    else if (!strcmp(k, "picture_at")) parse_box(v, m->pic_at);
    else if (!strcmp(k, "video")) snprintf(m->vid_file, sizeof m->vid_file, "%s", v);
    else if (!strcmp(k, "video_at")) parse_box(v, m->vid_at);
    else if (!strcmp(k, "video_end")) snprintf(m->vend_file, sizeof m->vend_file, "%s", v);   /* PAD-2492 */
    else if (!strcmp(k, "video_end_at")) { parse_box(v, m->vend_at); m->has_vend_at = 1; }
    else if (!strcmp(k, "sound_by_mode")) {
        static const char *const which[5] = { "sound_start", "sound_shot", "sound_end", "sound_complete", "music" };
        const char *k0 = v + strcspn(v, " \t"); k0 += strspn(k0, " \t");      /* no sscanf: the image's glibc lacks its C23 name */
        size_t kl = strcspn(k0, " \t");
        const char *snd = k0 + kl; snd += strspn(snd, " \t");
        int mm = (int)num(v), w = 0;
        while (w < 5 && (strlen(which[w]) != kl || strncmp(which[w], k0, kl))) w++;
        if (!*snd) w = 5;
        if (w == 5 || mm < 2 || mm > 8 || m->nby >= MAX_BY) lg("%s: sound_by_mode %s: not a music mode (2 to 8), a sound and its file, or more than %d; skipped", m->file, v, MAX_BY);
        else {
            int n = m->nby++;
            m->by[n].mode = mm; m->by[n].which = w; m->by[n].own = is_media_file(snd, SOUND_EXTS);
            snprintf(m->by[n].name, sizeof m->by[n].name, "%s", snd);
        }
    }
    else if (!strcmp(k, "video_loop"))
        m->vid_loop = !(!strcmp(v, "no") || !strcmp(v, "0") || !strcmp(v, "off") || !strcmp(v, "false"));
    else if (!strcmp(k, "lamps")) m->nlamp = parse_lamps(buf, m->lamp);
    else if (!strcmp(k, "lamp_color")) m->lamp_rgb = parse_rgba(v, 0xffffffff) >> 8;
    else if (!strcmp(k, "lamp_blink")) m->lamp_blink = (int)num(v);
    else if (!strcmp(k, "font_title")) m->font_title = sym(v);
    else if (!strcmp(k, "font_value")) m->font_value = sym(v);
    else if (!strcmp(k, "font_timer")) m->font_timer = sym(v);
    else if (!strcmp(k, "title_color")) m->title_rgba = parse_rgba(v, m->title_rgba);
    else if (!strcmp(k, "value_color")) m->value_rgba = parse_rgba(v, m->value_rgba);
    else if (!strcmp(k, "timer_color")) m->timer_rgba = parse_rgba(v, m->timer_rgba);
    else if (!strcmp(k, "panel_color")) m->panel_rgba = parse_rgba(v, m->panel_rgba);
    else if (!strcmp(k, "game_modes"))
        m->game_modes = !strcmp(v, "end") ? POLICY_END : !strcmp(v, "ignore") ? POLICY_IGNORE
                      : !strcmp(v, "pause") ? POLICY_PAUSE : POLICY_HOLD;
    else if (!strcmp(k, "hold_multiballs"))
        m->hold_multiballs = !(!strcmp(v, "no") || !strcmp(v, "0") || !strcmp(v, "off") || !strcmp(v, "false"));
    else if (!strcmp(k, "allow_game_modes")) {
        char *o = m->allow; size_t room = sizeof m->allow; o[0] = ' '; o[1] = 0;
        for (char *t = strtok(buf, " ,\t"); t; t = strtok(NULL, " ,\t")) {
            size_t L = strlen(o);
            if (L + strlen(t) + 2 < room) snprintf(o + L, room - L, "%s ", t);
        }
    }
    else if (!strcmp(k, "multiball")) {            /* <balls in play> [ball save s] */
        char *a = strtok(buf, " ,\t"), *b = strtok(NULL, " ,\t");
        m->mb_balls = a ? (int)num(a) : 0; m->mb_save = b ? (int)num(b) : 10;
        if (m->mb_balls && (m->mb_balls < 2 || m->mb_balls > 6)) {
            lg("%s: multiball %d: 2-6 balls; %d used", m->file, m->mb_balls, m->mb_balls < 2 ? 2 : 6);
            m->mb_balls = m->mb_balls < 2 ? 2 : 6;
        }
        if (m->mb_save < 0) m->mb_save = 0;
        if (m->mb_save > 120) m->mb_save = 120;
    }
    else if (!strcmp(k, "multiball_on")) {         /* <switches>, or code (PAD-1971): jm_multiball serves them */
        if (!strcmp(v, "code")) { m->mb_code = 1; m->nmb_on = 0; }
        else m->nmb_on = parse_switches(buf, m->mb_on_sw);
    }
    else if (!strcmp(k, "auto_launch"))            /* PAD-2437: no ball of the multiball waits for a plunge */
        m->auto_launch = !(!strcmp(v, "no") || !strcmp(v, "0") || !strcmp(v, "off") || !strcmp(v, "false"));
    else if (!strcmp(k, "multiball_until")) {      /* PAD-2010: one_ball (item 167's rule) | last_ball */
        if (!strcmp(v, "last_ball") || !strcmp(v, "last ball") || !strcmp(v, "last")) m->mb_last = 1;
        else if (!strcmp(v, "one_ball") || !strcmp(v, "one ball") || !strcmp(v, "one") || !*v) m->mb_last = 0;
        else lg("%s: multiball_until %s: one_ball or last_ball; one_ball used", m->file, v);
    }
    else if (!strcmp(k, "game_sounds")) m->gs_key = sg_parse(m->file, v);
    else if (!strcmp(k, "music_duck")) m->duck_key = duck_of(m->file, v);
    else if (!strcmp(k, "hold_ball"))
        m->hold_key = !(!strcmp(v, "no") || !strcmp(v, "0") || !strcmp(v, "off") || !strcmp(v, "false"));
    else if (!strcmp(k, "hud"))                    /* PAD-1987: the game's score bar on show over its screen */
        m->hud_key = !(!strcmp(v, "no") || !strcmp(v, "0") || !strcmp(v, "off") || !strcmp(v, "false")) ? 12 /* ST_LAYERS */ : 0;
    else if (!strcmp(k, "hud_bar")) hud_bar_parse(m->file, v);
    else if (!strcmp(k, "start_at")) m->nstart_at = parse_switches(buf, m->start_at_sw);
    else if (!strcmp(k, "add_ball")) {             /* <switches> [times] */
        char *last = strrchr(buf, ' ');
        m->add_max = 1;
        if (last && last[1] >= '0' && last[1] <= '9') { m->add_max = (int)num(last + 1); *last = 0; }
        if (m->add_max < 1) m->add_max = 1;
        if (m->add_max > 6) m->add_max = 6;
        m->nadd = parse_switches(buf, m->add_sw);
    }
    else if (!strcmp(k, "ball_save")) {
        m->ball_save = (int)num(v);
        if (m->ball_save < 0) m->ball_save = 0;
        if (m->ball_save > 120) m->ball_save = 120;
    }
    else if (!strcmp(k, "coil_start")) m->coil_start = parse_coil(buf, &m->coil_start_ms);
    else if (!strcmp(k, "coil_shot")) m->coil_shot = parse_coil(buf, &m->coil_shot_ms);
    else if (!strcmp(k, "coil_complete")) m->coil_complete = parse_coil(buf, &m->coil_complete_ms);
    else if (!strcmp(k, "coil_hold")) {            /* <coil> <ms> [power of 32] */
        char *c = strtok(buf, " ,\t"), *a = strtok(NULL, " ,\t"), *p = strtok(NULL, " ,\t");
        m->coil_hold = c ? coil_index(c) : -1;
        m->coil_hold_ms = a ? (int)num(a) : 1000;
        m->coil_hold_power = p ? (int)num(p) : 8;
        if (m->coil_hold >= 0 && !wcs[m->coil_hold].hold_ok) {
            lg("%s: %s is not a coil built to stay on (a magnet, diverter, post, gate, shaker or light): no hold",
               m->file, wcs[m->coil_hold].name);
            m->coil_hold = -1;
        }
    }
    else if (!strcmp(k, "coil_hold_on")) {
        if (!strcmp(v, "start")) m->hold_on = 1;
        else if (!strcmp(v, "shots")) m->hold_on = 0;
        else { m->hold_on = 2; m->nhold_sw = parse_switches(buf, m->hold_sw); }
    }
    else if (!strcmp(k, "coil_holds")) coil_holds_on = !strcmp(v, "on") || !strcmp(v, "yes");
    else if (!strcmp(k, "start_on")) {
        m->start_on = 0;
        for (char *t = strtok(buf, " ,\t"); t; t = strtok(NULL, " ,\t")) {
            int e = 0;
            while (e < NEVENTS && strcmp(EVENTS[e].word, t)) e++;
            if (e < NEVENTS) m->start_on |= 1u << e;
            else lg("%s: start_on %s is not a start event (ignored)", m->file, t);
        }
    }
    else if (!strcmp(k, "ends_on")) {               /* PAD-2493: drain (as ever), clock, or event <name> */
        m->ends_clock = !strcmp(v, "clock"); m->ends_ev = 0;
        if (!strncmp(v, "event", 5)) {
            const char *t = v + 5;
            while (*t == ' ' || *t == '\t') t++;
            for (int e = 0; e < NEVENTS; e++) if (!strcmp(EVENTS[e].word, t)) m->ends_ev = 1u << e;
            if (!m->ends_ev) lg("%s: ends_on %s is not a game event (ignored)", m->file, v);
        }
    }
    else if (!strcmp(k, "light_shots") || !strcmp(k, "shot_lamp")) { }      /* PAD-2493: the build made shotlamps.cfg of them */
    else if (!strcmp(k, "starts_on")) m->select = !strcmp(v, "select");
    else if (!strcmp(k, "select_title")) snprintf(m->seltitle, sizeof m->seltitle, "%s", v);
    else if (!strcmp(k, "start_after")) {
        char *o = m->after; size_t room = sizeof m->after; o[0] = ' '; o[1] = 0;
        for (char *t = strtok(buf, " ,\t"); t; t = strtok(NULL, " ,\t")) {
            size_t L = strlen(o);
            if (L + strlen(t) + 2 < room) snprintf(o + L, room - L, "%s ", t);
        }
    }
    else if (!strcmp(k, "start_score")) m->start_score = num(v);
    else if (!strcmp(k, "start_combo")) m->ncombo = parse_switches(buf, m->combo_sw);
    else if (!strcmp(k, "combo_seconds")) m->combo_ms = (int)(num(v) * 1000);
    else if (!strcmp(k, "start_count_reset")) m->count_reset_ball = !strcmp(v, "ball");
    else if (!strcmp(k, "start_once"))
        m->start_once = !strcmp(v, "ball") ? ONCE_BALL : !strcmp(v, "game") ? ONCE_GAME : ONCE_NO;
    /* Spike 2's rules, carried over (PAD-1508; tools/jjp_emu/MODES.md "Spike 2's rules") */
    else if (!strcmp(k, "shot_points")) {            /* <switches> <points>, a line each */
        char *p = cut_last(buf);
        if (!is_digits(p) || m->nsp >= MAX_SP) lg("%s: shot_points %s: wants <switches> <points>, up to %d lines; skipped", m->file, v, MAX_SP);
        else {
            m->sp[m->nsp].pts = num(p);
            m->sp[m->nsp].n = parse_switches(buf, m->sp[m->nsp].sw);
            if (m->sp[m->nsp].n) m->nsp++;
        }
    }
    else if (!strcmp(k, "points_ladder")) m->ladder_rising = !strcmp(v, "rising");
    else if (!strcmp(k, "end_shots")) m->nend = parse_switches(buf, m->end_sw);
    else if (!strcmp(k, "start_max")) m->start_max = (int)num(v);
    else if (!strcmp(k, "cooldown")) m->cooldown_s = (int)num(v);
    else if (!strcmp(k, "start_also")) {             /* <switches> [count] */
        if (m->nalso >= MAX_ALSO) lg("%s: more than %d start_also lines: %s skipped", m->file, MAX_ALSO, v);
        else {
            char *p = cut_last(buf); int c = 1;
            if (is_digits(p)) c = (int)num(p);
            else snprintf(buf, sizeof buf, "%s", v);   /* the last word is a switch too */
            m->also[m->nalso].count = c < 1 ? 1 : c; m->also[m->nalso].got = 0;
            m->also[m->nalso].n = parse_switches(buf, m->also[m->nalso].sw);
            if (m->also[m->nalso].n) m->nalso++;
        }
    }
    else if (!strcmp(k, "start_needs")) {            /* <a mode of ours> [ball|game] */
        char *p = cut_last(buf);
        m->needs_ball = 0;
        if (p && (!strcmp(p, "ball") || !strcmp(p, "game"))) m->needs_ball = !strcmp(p, "ball");
        else snprintf(buf, sizeof buf, "%s", v);
        snprintf(m->needs, sizeof m->needs, "%s", trim(buf));
    }
    else if (!strcmp(k, "sound_at")) {               /* <seconds left> <sound> */
        char *s2 = trim(buf), *w = s2;
        while (*w && *w != ' ' && *w != '\t') w++;
        if (!*w || m->nat >= MAX_AT) lg("%s: sound_at %s: wants <seconds left> <sound>, up to %d lines; skipped", m->file, v, MAX_AT);
        else {
            *w = 0;
            m->at[m->nat].secs = (int)num(s2);
            snprintf(m->at[m->nat].name, sizeof m->at[m->nat].name, "%s", trim(w + 1));
            m->at[m->nat].own = (unsigned char)is_media_file(m->at[m->nat].name, SOUND_EXTS);
            m->nat++;
        }
    }
    else if (!strcmp(k, "sound_files")) {            /* files of the mode folder for its code's jm_sound */
        for (char *sv = NULL, *w = strtok_r(buf, " 	,", &sv); w; w = strtok_r(NULL, " 	,", &sv)) {
            if (m->nown >= MAX_OWN || !is_media_file(w, SOUND_EXTS)) { lg("%s: sound_files %s: not a sound file, or more than %d; skipped", m->file, w, MAX_OWN); continue; }
            snprintf(m->own[m->nown++].name, sizeof m->own[0].name, "%s", w);
        }
    }
    else if (!strcmp(k, "music_files")) {            /* PAD-2040: more music of the mode folder, for its code's jm_music */
        for (char *sv = NULL, *w = strtok_r(buf, " \t,", &sv); w; w = strtok_r(NULL, " \t,", &sv)) {
            if (m->nbed >= MAX_BEDS || !is_media_file(w, SOUND_EXTS)) { lg("%s: music_files %s: not a sound file, or more than %d; skipped", m->file, w, MAX_BEDS); continue; }
            snprintf(m->bed[m->nbed++].name, sizeof m->bed[0].name, "%s", w);
        }
    }
    else if (!strcmp(k, "sound_shot_every")) m->shot_every = (int)num(v);
    else if (!strcmp(k, "lamp_pattern"))
        m->lamp_pattern = !strcmp(v, "solid") ? LP_SOLID : !strcmp(v, "blink") ? LP_BLINK : !strcmp(v, "pulse") ? LP_PULSE
                        : !strcmp(v, "chase") ? LP_CHASE : LP_AUTO;
    else if (!strcmp(k, "in_place_of")) {          /* the game's modes ours starts in place of (PAD-1508) */
        snprintf(m->inplace, sizeof m->inplace, " ");
        for (char *t = strtok(buf, " ,\t"); t; t = strtok(NULL, " ,\t")) {
            size_t L = strlen(m->inplace);
            if (L + strlen(t) + 2 < sizeof m->inplace) snprintf(m->inplace + L, sizeof m->inplace - L, "%s ", t);
        }
    }
    else if (!strcmp(k, "inside"))
        lg("%s: inside: our modes run one at a time on JJP (game_modes), so one cannot run inside another; ignored", m->file);
    else if (!strcmp(k, "penalty"))
        lg("%s: penalty: this game's engine has no call that takes points away (only score_add_to_player_up); ignored", m->file);
    /* PAD-1512: the game's modes played (start_all), a progress board, a game type */
    else if (!strcmp(k, "start_all")) {
        m->nall = 0;
        for (char *t = strtok(buf, " ,\t"); t; t = strtok(NULL, " ,\t")) {
            if (m->nall >= MAX_ALL) { lg("%s: start_all: more than %d game modes; %s and after ignored", m->file, MAX_ALL, t); break; }
            snprintf(m->all_name[m->nall++], sizeof m->all_name[0], "%s", t);
        }
    }
    else if (!strcmp(k, "start_all_count")) m->all_need = (int)num(v);
    else if (!strcmp(k, "progress")) {   /* <game mode> <lit picture> [<unlit picture>] [x y w h], a line each */
        char *w[8]; int nw = 0;
        for (char *t = strtok(buf, " \t"); t && nw < 8; t = strtok(NULL, " \t")) w[nw++] = t;
        /* PAD-1515: a box of its own after the pictures (4 numbers, % of the screen) */
        float at[4]; int has_at = 0;
        if (nw >= 6) {
            char box[96]; snprintf(box, sizeof box, "%s %s %s %s", w[nw - 4], w[nw - 3], w[nw - 2], w[nw - 1]);
            const char *q = w[nw - 4];
            if ((*q >= '0' && *q <= '9') || *q == '-' || *q == '.') has_at = parse_box(box, at);
            if (has_at) nw -= 4;
        }
        if (nw < 2 || nw > 3 || m->nprog >= MAX_ALL)
            lg("%s: progress %s: wants <game mode> <picture> [<unlit picture>] [x y w h], up to %d lines; skipped", m->file, v, MAX_ALL);
        else {
            snprintf(m->prog[m->nprog].mode, sizeof m->prog[0].mode, "%s", w[0]);
            snprintf(m->prog[m->nprog].lit, sizeof m->prog[0].lit, "%s", w[1]);
            snprintf(m->prog[m->nprog].unlit, sizeof m->prog[0].unlit, "%s", nw > 2 ? w[2] : "");
            m->prog[m->nprog].has_at = has_at;
            if (has_at) memcpy(m->prog[m->nprog].at, at, sizeof at);
            m->nprog++;
        }
    }
    else if (!strcmp(k, "progress_at")) parse_box(v, m->prog_at);
    else if (!strcmp(k, "progress_picture")) snprintf(m->prog_pic, sizeof m->prog_pic, "%s", v);
    else if (!strcmp(k, "progress_seconds")) m->prog_secs = (int)num(v);
    else if (!strcmp(k, "game_type")) snprintf(m->gtype, sizeof m->gtype, "%s", v);
    /* PAD-1992: a challenge game and its score table */
    else if (!strcmp(k, "game_over")) m->game_over = !strcmp(v, "yes") || !strcmp(v, "on") || !strcmp(v, "1") || !strcmp(v, "true");
    else if (!strcmp(k, "score_table")) {
        long long n = num(v);
        m->ts_places = n < 0 ? 0 : n > 10 ? 10 : (int)n;
        if (n > 10) lg("%s: score_table = %s: 10 places at most", m->file, v);
    }
    else if (!strcmp(k, "score_table_title")) snprintf(m->ts_title, sizeof m->ts_title, "%s", v);
    else if (!strcmp(k, "score_table_at")) parse_box(v, m->ts_at);
    else if (!strcmp(k, "score_table_picture")) snprintf(m->ts_pic, sizeof m->ts_pic, "%s", v);
    else if (!strcmp(k, "score_table_picture_at")) parse_box(v, m->ts_pic_at);
    else if (!strcmp(k, "score_table_panel_color")) m->ts_panel = parse_rgba(v, m->ts_panel);
    else if (!strcmp(k, "score_table_title_color")) m->ts_title_rgba = parse_rgba(v, m->ts_title_rgba);
    else if (!strcmp(k, "score_table_line_color")) m->ts_line_rgba = parse_rgba(v, m->ts_line_rgba);
    else if (!strcmp(k, "score_table_font_title")) m->ts_font_title = sym(v);
    else if (!strcmp(k, "score_table_font_line")) m->ts_font_line = sym(v);
    else if (!strcmp(k, "score_table_every")) { long long s = num(v); if (s >= 5) m->ts_every = (int)s; }
    else if (!strcmp(k, "score_table_seconds")) { long long s = num(v); if (s >= 2) m->ts_secs = (int)s; }
    else if (!strcmp(k, "game_type_normal")) snprintf(gt_normal, sizeof gt_normal, "%s", v);
    else if (!strcmp(k, "game_type_title")) snprintf(gt_title, sizeof gt_title, "%s", v);
    else if (!strcmp(k, "game_type_hint")) { snprintf(gtl.hint, sizeof gtl.hint, "%s", strcmp(v, "none") ? v : ""); gtl.hint_set = 1; }
    else if (!strcmp(k, "game_type_at")) { parse_box(v, gtl.at); gtl.has_at = gtl.at[2] > 0; }
    else if (!strcmp(k, "game_type_panel_color")) gtl.panel = parse_rgba(v, gtl.panel);
    else if (!strcmp(k, "game_type_bar_color")) gtl.bar = parse_rgba(v, gtl.bar);
    else if (!strcmp(k, "game_type_title_color")) gtl.title = parse_rgba(v, gtl.title);
    else if (!strcmp(k, "game_type_item_color")) gtl.item = parse_rgba(v, gtl.item);
    else if (!strcmp(k, "game_type_pick_color")) gtl.pick = parse_rgba(v, gtl.pick);
    else if (!strcmp(k, "game_type_pick_bar_color")) gtl.pick_bar = parse_rgba(v, gtl.pick_bar);
    else if (!strcmp(k, "game_type_hint_color")) gtl.hint_rgba = parse_rgba(v, gtl.hint_rgba);
    else if (!strcmp(k, "game_type_font_title")) gtl.font_title = sym(v);
    else if (!strcmp(k, "game_type_font_item")) gtl.font_item = sym(v);
    else if (!strcmp(k, "game_type_font_hint")) gtl.font_hint = sym(v);
    else if (!strcmp(k, "game_type_picture")) snprintf(gtl.pic_file, sizeof gtl.pic_file, "%s", v);
    else if (!strcmp(k, "game_type_picture_at")) parse_box(v, gtl.pic_at);
    else if (!strcmp(k, "panel")) m->panel = !strcmp(v, "bottom") ? 1 : !strcmp(v, "top") ? 2 : !strcmp(v, "none") ? 3 : 0;
    /* PAD-1515: the layout editor's places (an empty value puts the default place back) */
    else if (!strcmp(k, "panel_at")) m->has_panel_at = parse_box(v, m->panel_at);
    else if (!strcmp(k, "title_at")) m->has_txt_at[0] = parse_box(v, m->txt_at[0]);
    else if (!strcmp(k, "value_at")) m->has_txt_at[1] = parse_box(v, m->txt_at[1]);
    else if (!strcmp(k, "timer_at")) m->has_txt_at[2] = parse_box(v, m->txt_at[2]);
    else if (!strcmp(k, "game_type_title_at")) gtl.has_t = parse_box(v, gtl.t_at);
    else if (!strcmp(k, "game_type_lines_at")) gtl.has_l = parse_box(v, gtl.l_at);
    else if (!strcmp(k, "game_type_hint_at")) gtl.has_h = parse_box(v, gtl.h_at);
    else if (!strcmp(k, "screen_move")) gs_parse(k, v);       /* PAD-1515: the game's own screen */
    else if (!strcmp(k, "screen_hide")) gs_parse(k, v);
    else if (!strcmp(k, "code")) snprintf(m->code, sizeof m->code, "%s", v);
    else if (!strcmp(k, "video_mode") || !strcmp(k, "video_hold")) vmj_key(m, k, v);   /* PAD-1674 */
    else if (!strcmp(k, "ingame_state")) { ingame_state = (int)num(v); ingame_explicit = 1; }
    else if (!strcmp(k, "game")) snprintf(game_name, sizeof game_name, "%s", v);
    else if (!strcmp(k, "input_trace")) { }                   /* PAD-1805: read by jjp_trace.c's own thread */
    else if (!strcmp(k, "version")) { }                       /* PAD-1997: the stick's own (version.txt) */
    else if (!strcmp(k, "stock_setting")) {                   /* PAD-2019: a stock row's default, or left off */
        if (strcmp(m->file, "title.cfg")) lg("%s: stock_setting belongs in title.cfg (ignored)", m->file);
        else cc_stock_cfg(v);
    }
    else if (!strcmp(k, "handicap") || !strcmp(k, "difficulty") || !strcmp(k, "handicap_levels") || !strcmp(k, "handicap_ball_save")) {   /* PAD-2130: rows of CUSTOM CODE */
        if (strcmp(m->file, "title.cfg")) lg("%s: %s belongs in title.cfg (ignored)", m->file, k);
        else hc_cfg(k, v);
    }
    else if (!strcmp(k, "awards") || !strncmp(k, "character", 9)) {      /* PAD-2496 */
        if (strcmp(m->file, "title.cfg")) lg("%s: %s belongs in title.cfg (ignored)", m->file, k);
        else cd_cfg(k, v);
    }
    else if (!strcmp(k, "coop")) {                             /* PAD-2137: a row of CUSTOM CODE */
        if (strcmp(m->file, "title.cfg")) lg("%s: coop belongs in title.cfg (ignored)", m->file);
        else co_cfg(v);
    }
    else if (!strcmp(k, "competition")) {                      /* PAD-2131: a row of CUSTOM CODE */
        if (strcmp(m->file, "title.cfg")) lg("%s: competition belongs in title.cfg (ignored)", m->file);
        else cp_cfg(v);
    }
    else if (!strcmp(k, "idle_pause")) {                       /* PAD-2164: a row of CUSTOM CODE */
        if (strcmp(m->file, "title.cfg")) lg("%s: idle_pause belongs in title.cfg (ignored)", m->file);
        else ip_cfg(v);
    }
    else if (!strcmp(k, "quiet_hours")) {                      /* PAD-2488: a row of CUSTOM CODE */
        if (strcmp(m->file, "title.cfg")) lg("%s: quiet_hours belongs in title.cfg (ignored)", m->file);
        else qh_cfg(v);
    }
    else if (!strcmp(k, "captions")) {                         /* PAD-2489: a row of CUSTOM CODE */
        if (strcmp(m->file, "title.cfg")) lg("%s: captions belongs in title.cfg (ignored)", m->file);
        else cap_cfg(v);
    }
    else if (!strcmp(k, "practice")) {                         /* PAD-2132: a row of CUSTOM CODE */
        if (strcmp(m->file, "title.cfg")) lg("%s: practice belongs in title.cfg (ignored)", m->file);
        else pr_cfg(v);
    }
    else if (!strcmp(k, "practice_row") || !strcmp(k, "practice_count") || !strcmp(k, "practice_title") ||
             !strcmp(k, "practice_normal")) {                  /* PAD-2372: that menu's lines, countdown and words */
        if (strcmp(m->file, "title.cfg")) lg("%s: %s belongs in title.cfg (ignored)", m->file, k);
        else if (k[9] == 'r') { if (!ml_add_row(v)) lg("title.cfg: practice_row = %s: not used", v); }
        else if (k[9] == 'c') ml_set_secs(v);
        else if (k[9] == 't') ml_copy(ml_title, sizeof ml_title, v, strlen(v));
        else ml_copy(ml_normal, sizeof ml_normal, v, strlen(v));
    }
    else if (!strcmp(k, "colour_blind") || !strcmp(k, "spoken_scores") || !strcmp(k, "lamp_colours")) {   /* PAD-2138, PAD-2635 */
        if (strcmp(m->file, "title.cfg")) lg("%s: %s belongs in title.cfg (ignored)", m->file, k);
        else ac_cfg(k, v);
    }
    else if (!strcmp(k, "saved_progress")) {                   /* PAD-2133: a row of CUSTOM CODE */
        if (strcmp(m->file, "title.cfg")) lg("%s: saved_progress belongs in title.cfg (ignored)", m->file);
        else sv_cfg(v);
    }
    else if (!strcmp(k, "online")) on_cfg(m, v);              /* PAD-2137: online co-op counts */
    else if (!strcmp(k, "attract_item") || !strcmp(k, "attract_every") || !strcmp(k, "attract_champions")) {
        if (strcmp(m->file, "title.cfg")) lg("%s: %s belongs in title.cfg (ignored)", m->file, k);   /* PAD-2136 */
        else at_cfg(k, v);
    }
    else if (!strcmp(k, "use_handicap")) m->hc_off = !strcmp(v, "no") || !strcmp(v, "off");   /* PAD-2130 */
    else if (!strcmp(k, "setting")) {                         /* PAD-2019: a row of its own under CUSTOM CODE */
        if (!strcmp(m->file, "title.cfg")) lg("title.cfg: setting belongs in a .mode file (ignored)");
        else cc_declare(m->file, v);
    }
    else if (!strcmp(k, "background_modes")) {
        background_explicit = 1;
        snprintf(background_names, sizeof background_names, " %s ", v);
    } else lg("%s: unknown key %s (ignored)", m->file, k);
}

static void mode_kv(void *m, const char *k, char *v) { apply_kv((pm_t *)m, k, v); }
static int load_file(pm_t *m, const char *path) { return read_kv(path, mode_kv, m); }

static void defaults(pm_t *m)
{
    memset(m, 0, sizeof *m);
    m->start_count = 1; m->points = 1000000; m->seconds = 20;
    m->lamp_rgb = 0xffffff; m->lamp_blink = 4;
    m->title_rgba = 0xffffffff; m->value_rgba = 0xffdc00ff; m->timer_rgba = 0xffffffff;
    m->panel_rgba = 0x000000b0;
    m->game_modes = POLICY_HOLD; m->hold_multiballs = 1; m->auto_launch = 1;
    m->sound_kind = 2;                                   /* fanfare: what the game's own mode sounds are */
    m->pic_at[2] = m->pic_at[3] = 100; m->vid_at[2] = m->vid_at[3] = 100;   /* the whole screen */
    m->vid_loop = 1;
    m->coil_start = m->coil_shot = m->coil_complete = m->coil_hold = -1;
    m->coil_hold_ms = 1000; m->coil_hold_power = 8; m->add_max = 1;
    m->combo_ms = 5000;
    m->prog_at[2] = m->prog_at[3] = 100; m->prog_secs = 5;
    m->ts_at[0] = 20; m->ts_at[1] = 8; m->ts_at[2] = 60; m->ts_at[3] = 84;   /* PAD-1992 */
    m->ts_pic_at[2] = m->ts_pic_at[3] = 100; m->ts_panel = 0x000000c8; m->ts_every = 45; m->ts_secs = 8; m->ts_lit = -1;
}

/* ---- .stock files: the game's own modes, changed (PAD-1351; see below) ----- */
#define MAX_STOCK 32
#define MAX_SHOT_IDS 256
#define MAX_OFF (4 * MAX_LIST)
#define MAX_SHOT_FNS 192
#define NEED_TIMER 1
#define NEED_POINTS 2
#define NEED_SHOTS 4

typedef struct {
    uintptr_t vt;
    uintptr_t orig_run, orig_score, orig_isr[3];
    uintptr_t sd_lo, sd_hi;            /* the class's own shot_dispatch */
    int wired;                          /* NEED_* slots wrapped */
} sc_t;

typedef struct {
    char file[64], mode[96];
    int seconds;                        /* 0 = the game's own */
    long long points;                   /* 0 = the game's own */
    long points_x;                      /* thousandths; 1000 = the game's own */
    char off_names[1024];
    int noff, off[MAX_OFF];             /* shot ids: a name can be several shots */
    int nadd, add_sw[MAX_LIST], add_shot[MAX_LIST];
    char add_name[MAX_LIST][48];
    /* runtime */
    void *obj; sc_t *c; int ok;
    int was_running, nscores, blocked, added;
    long started_ms; long long asked, scored;
} st_t;

static st_t sts[MAX_STOCK]; static int nst;
static sc_t scs[MAX_STOCK]; static int nsc;
static volatile int stock_ready;
static int VT_RUN = -1, VT_ISR[3] = { -1, -1, -1 };
static int (*get_shot)(void);
static void (*set_shot_fn)(int);
static unsigned (*proc_handle)(void);
static void (*proc_setarg)(unsigned, int, long);
static int shot_arg = -1;
typedef struct { int id; char name[48], fn[48]; } shot_t;     /* fn: its handler's name, which several shots can share */
static shot_t shots[MAX_SHOT_IDS]; static int nshots;

/* "2" -> 2000, "1.5" -> 1500, "0.25" -> 250 (thousandths; own parser, see num) */
static long milli(const char *v)
{
    long whole = 0, frac = 0, scale = 1000;
    while (*v == ' ') v++;
    for (; *v >= '0' && *v <= '9'; v++) whole = whole * 10 + (*v - '0');
    if (*v == '.')
        for (v++; *v >= '0' && *v <= '9' && scale > 1; v++) { scale /= 10; frac += (*v - '0') * scale; }
    return whole * 1000 + frac;
}

static void apply_stock_kv(st_t *s, const char *k, char *v)
{
    if (!strcmp(k, "mode")) snprintf(s->mode, sizeof s->mode, "%s", v);
    else if (!strcmp(k, "seconds")) s->seconds = (int)num(v);
    else if (!strcmp(k, "points")) s->points = num(v);
    else if (!strcmp(k, "points_x")) s->points_x = milli(v);
    else if (!strcmp(k, "shots_off")) snprintf(s->off_names, sizeof s->off_names, "%s", v);
    else if (!strcmp(k, "shots_add")) {
        /* switch:shot pairs.  The switch is wrapped at install with the rest,
         * so it is registered now; the shot is named once the table is read. */
        char buf[MAX_CFG_LINE]; snprintf(buf, sizeof buf, "%s", v);
        for (char *t = strtok(buf, " ,\t"); t && s->nadd < MAX_LIST; t = strtok(NULL, " ,\t")) {
            char *colon = strchr(t, ':');
            if (!colon || colon == t || !colon[1]) { lg("%s: shots_add wants switch:shot, not %s", s->file, t); continue; }
            *colon = 0;
            int si = sw_index(t);
            if (si < 0) continue;
            s->add_sw[s->nadd] = si;
            snprintf(s->add_name[s->nadd], sizeof s->add_name[0], "%s", colon + 1);
            s->add_shot[s->nadd++] = -1;
        }
    } else lg("%s: unknown key %s (ignored)", s->file, k);
}

static void stock_kv(void *s, const char *k, char *v) { apply_stock_kv((st_t *)s, k, v); }

static int cmp_names(const void *a, const void *b) { return strcmp(*(char *const *)a, *(char *const *)b); }

static void load_modes(void)
{
    pm_t base; defaults(&base);
    char path[700];
    snprintf(base.file, sizeof base.file, "title.cfg");
    snprintf(path, sizeof path, "%s/title.cfg", moddir);
    if (load_file(&base, path)) lg("title defaults from %s", path);
    at_style(&base);                     /* PAD-2136: a text card's font and colour */
    nmj_font = base.font_value;
    /* A mode ISO made from a multi-boot ISO hooks root A's rungame.sh, which
     * also starts image 1's game: modes written for one title stay out of
     * another. */
    const char *gn = getenv("GAMENAME");
    if (*game_name && gn && *gn && strcmp(gn, game_name)) {
        lg("these modes are for %s; this game is %s - not loading them", game_name, gn);
        return;
    }
    hud_bar_default();                   /* PAD-1987 */
    DIR *d = opendir(moddir);
    if (!d) { lg("no mode folder %s", moddir); return; }
    char *names[MAX_MODES * 2]; int nn = 0;
    char *snames[MAX_STOCK]; int nsn = 0;
    struct dirent *de;
    while ((de = readdir(d)) && nn < MAX_MODES * 2) {
        size_t L = strlen(de->d_name);
        if (L > 5 && !strcmp(de->d_name + L - 5, ".mode")) names[nn++] = strdup(de->d_name);
        else if (L > 6 && !strcmp(de->d_name + L - 6, ".stock") && nsn < MAX_STOCK) snames[nsn++] = strdup(de->d_name);
    }
    closedir(d);
    /* the game's own modes, changed (PAD-1351): one .stock file each */
    qsort(snames, nsn, sizeof *snames, cmp_names);
    for (int i = 0; i < nsn; i++) {
        st_t *s = &sts[nst];
        memset(s, 0, sizeof *s); s->points_x = 1000;
        snprintf(s->file, sizeof s->file, "%s", snames[i]);
        snprintf(path, sizeof path, "%s/%s", moddir, snames[i]);
        read_kv(path, stock_kv, s);
        free(snames[i]);
        if (!*s->mode) { lg("%s: no mode = <the game's mode>; file skipped", s->file); continue; }
        lg("stock %d %s: %s, seconds %d, points %lld, points_x %ld/1000, shots_off [%s], %d added",
           nst, s->file, s->mode, s->seconds, s->points, s->points_x, s->off_names, s->nadd);
        nst++;
    }
    qsort(names, nn, sizeof *names, cmp_names);
    for (int i = 0; i < nn; i++) {
        if (npm >= MAX_MODES) { lg("more than %d modes; %s and after ignored", MAX_MODES, names[i]); break; }
        pm_t *m = &pms[npm];
        *m = base;
        snprintf(m->file, sizeof m->file, "%s", names[i]);
        snprintf(path, sizeof path, "%s/%s", moddir, names[i]);
        load_file(m, path);
        if (!*m->name) { snprintf(m->name, sizeof m->name, "%.*s", (int)strlen(names[i]) - 5, names[i]); }
        if (!*m->title) memcpy(m->title, m->name, sizeof m->name);   /* name[48] fits title[64] */
        if (!m->nshot) { m->nshot = m->nstart; memcpy(m->shot_sw, m->start_sw, sizeof m->shot_sw); }
        for (int s = 0; s < 4; s++) {
            void **slot = s == 0 ? &m->snd_start : s == 1 ? &m->snd_shot : s == 2 ? &m->snd_end : &m->snd_complete;
            if (m->own_snd[s]) { *slot = NULL; continue; }     /* a file of ours: made once the game's sounds are in (media_loader) */
            *slot = sym(m->snd_names[s]);
            if (*m->snd_names[s] && !*slot) lg("%s: no sound called %s in this game", m->file, m->snd_names[s]);
        }
        for (int k = 0; k < m->nby; k++) {       /* PAD-2492: the same, for the other music modes */
            m->by[k].se = m->by[k].own ? NULL : sym(m->by[k].name);
            if (!m->by[k].own && !m->by[k].se) lg("%s: sound_by_mode %d: no sound called %s in this game", m->file, m->by[k].mode, m->by[k].name);
        }
        if (!m->has_vend_at) memcpy(m->vend_at, m->vid_at, sizeof m->vend_at);
        for (int k = 0; k < m->nat; k++) {       /* sound_at: a game se_* now, a file of ours in media_loader */
            m->at[k].se = m->at[k].own ? NULL : sym(m->at[k].name);
            if (!m->at[k].own && !m->at[k].se) lg("%s: sound_at %d: no sound called %s in this game", m->file, m->at[k].secs, m->at[k].name);
        }
        if (m->nalso && !m->nstart) { lg("%s: start_also adds to start, and there is no start line: ignored", m->file); m->nalso = 0; }
        if (*m->code && !load_code(m)) { lg("%s: mode skipped (its code)", m->file); continue; }
        if (m->cm && m->cm->api >= 12 && m->cm->settings)      /* PAD-2019: rows its code declares */
            for (int k = 0; k < 48 && m->cm->settings[k]; k++) cc_declare(m->file, m->cm->settings[k]);
        if (m->vm_idx && !vm_load_files(m)) { lg("%s: mode skipped (its video mode)", m->file); m->vm_idx = 0; continue; }
        if (!m->nstart && !m->start_on && !m->after[1] && m->start_score <= 0 && m->ncombo < 2 && !(m->cm && m->cm->idle)
            && !m->inplace[1] && !m->nall && !*m->gtype && !(m->cm && m->cm->api >= 2 && m->cm->game_mode)
            && !(m->cm && m->cm->api >= 15 && m->cm->place)) {
            lg("%s: no start rule (start, start_on, start_after, start_score, start_combo, start_all, game_type or its code); mode skipped", m->file);
            continue;
        }
        /* PAD-1512: start_all_count of the start_all modes (every one when absent); a progress
         * line names one of them (the board lights what counts toward the next start) */
        if (m->nall && (m->all_need <= 0 || m->all_need > m->nall)) m->all_need = m->nall;
        for (int p = 0; p < m->nprog; p++) {
            int a = 0;
            while (a < m->nall && strcmp(m->all_name[a], m->prog[p].mode)) a++;
            if (a == m->nall) {
                lg("%s: progress %s: not one of its start_all modes; line skipped", m->file, m->prog[p].mode);
                memmove(&m->prog[p], &m->prog[p + 1], (size_t)(m->nprog - p - 1) * sizeof m->prog[0]);   /* keep the drawing order */
                m->nprog--; p--;
                continue;
            }
            m->prog[p].a = a;
        }
        if (m->prog_secs < 1) m->prog_secs = 1;
        if (m->nall) lg("mode %d \"%s\": starts once %d of %d game mode(s) are played by the player up (start_all), %d progress picture(s)",
                        npm, m->name, m->all_need, m->nall, m->nprog);
        if (*m->gtype) lg("mode %d \"%s\": game type \"%s\" on the attract menu", npm, m->name, m->gtype);
        /* seconds = 0: no clock. The ball's end ends it, on a multiball one ball left (Spike 2's item 167) */
        if (m->seconds < 1) { m->no_clock = 1; m->seconds = 600; }
        if (m->nmb_on && !m->mb_balls) { lg("%s: multiball_on without a multiball line: ignored", m->file); m->nmb_on = 0; }
        if (m->nmb_on && m->no_clock) { lg("%s: multiball_on needs seconds (the time to hit it); 30 used", m->file); m->no_clock = 0; m->seconds = 30; }
        if (m->mb_last && !m->mb_balls) { lg("%s: multiball_until without a multiball line: ignored", m->file); m->mb_last = 0; }
        if (m->mb_code && !m->mb_balls) { lg("%s: multiball_on = code without a multiball line: ignored", m->file); m->mb_code = 0; }
        if (m->mb_code && !*m->code) lg("%s: multiball_on = code, but it has no code: its multiball never comes", m->file);
        if (m->hold_key && !*m->code) lg("%s: hold_ball, but it has no code to let go: the ball is held %d s at most", m->file, HOLD_MAX_S);
        if (m->mb_balls || m->ball_save || m->nadd)
            lg("%s: balls: multiball %d%s (ball save %d s), add a ball on %d switch(es) up to %d, ball save %d s",
               m->file, m->mb_balls, m->nmb_on ? " on its switch" : m->mb_code ? " when its code asks" : m->mb_balls ? " at the start" : "",
               m->mb_save, m->nadd, m->add_max, m->ball_save);
        m->b_seconds = m->seconds; m->b_complete = m->complete; m->b_mb_save = m->mb_save; m->b_ball_save = m->ball_save;
        if (m->gs_key || m->hold_key || m->nstart_at)
            lg("%s: the game's sounds while it runs: %s; ball %s; %s", m->file, sg_words(m->gs_key),
               m->hold_key ? "held from its start until its code lets go" : "not held",
               m->nstart_at ? "an earned start waits for a ball on its start_at switch" : "an earned start starts at once");
        if (m->coil_start >= 0 || m->coil_shot >= 0 || m->coil_complete >= 0 || m->coil_hold >= 0)
            lg("%s: coils: start %s, shot %s, complete %s, hold %s %d ms at %d/32 on %s", m->file,
               m->coil_start >= 0 ? wcs[m->coil_start].name : "-", m->coil_shot >= 0 ? wcs[m->coil_shot].name : "-",
               m->coil_complete >= 0 ? wcs[m->coil_complete].name : "-", m->coil_hold >= 0 ? wcs[m->coil_hold].name : "-",
               m->coil_hold_ms, m->coil_hold_power, m->hold_on == 1 ? "the start" : m->hold_on == 2 ? "its switches" : "every shot");
        lg("mode %d \"%s\" (%s): %d start shot(s) x%d, %d scoring, %lld a shot, %d s, complete %d (+%lld), "
           "%d lamp(s), game modes=%s%s%s%s%s%s%s%s",
           npm, m->name, m->file, m->nstart, m->start_count, m->nshot, m->points, m->seconds, m->complete,
           m->complete_points, m->nlamp,
           m->game_modes == POLICY_END ? "end" : m->game_modes == POLICY_IGNORE ? "ignore"
           : m->game_modes == POLICY_PAUSE ? "pause" : "hold",
           m->game_modes == POLICY_HOLD ? (m->hold_multiballs ? " (multiballs too)" : " (not multiballs)") : "",
           m->game_modes == POLICY_HOLD && m->allow[1] ? ", allowed:" : "",
           m->game_modes == POLICY_HOLD && m->allow[1] ? m->allow : "",
           *m->music_file ? ", music " : "", m->music_file, *m->pic_file ? ", picture " : "", m->pic_file);
        if (*m->vid_file) lg("mode %d \"%s\": video %s (%s)", npm, m->name, m->vid_file, m->vid_loop ? "loops" : "plays once");
        if (*m->vend_file) lg("mode %d \"%s\": video %s when it has ended", npm, m->name, m->vend_file);
        if (m->start_on || m->after[1] || m->start_score > 0 || m->ncombo >= 2) {
            char ev[256]; size_t o = 0; ev[0] = 0;
            for (int e = 0; e < NEVENTS; e++)
                if (m->start_on & (1u << e)) o += snprintf(ev + o, sizeof ev - o, " %s", EVENTS[e].word);
            lg("  \"%s\" starts also on:%s%s%s%s%s%s", m->name, ev, m->after[1] ? " after" : "",
               m->after[1] ? m->after : "", m->start_score > 0 ? " score" : "",
               m->ncombo >= 2 ? " combo" : "", m->start_once ? (m->start_once == ONCE_BALL ? " (once a ball)" : " (once a game)") : "");
        }
        npm++;
    }
    for (int i = 0; i < nn; i++) free(names[i]);
    shotlamps_load();                            /* PAD-2493 */
    for (int i = 0; i < npm; i++) {              /* start_needs: a mode of ours, by its name (PAD-1508) */
        pm_t *m = &pms[i];
        m->needs_idx = -1;
        if (!*m->needs) continue;
        for (int j = 0; j < npm; j++) if (j != i && !strcasecmp(pms[j].name, m->needs)) m->needs_idx = j;
        if (m->needs_idx < 0) lg("\"%s\": start_needs %s: no mode of ours has that name; it can never start", m->name, m->needs);
    }
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (!(m->nsp || m->ladder_rising || m->nend || m->start_max || m->cooldown_s || m->nalso || *m->needs
              || m->nat || m->shot_every || m->lamp_pattern)) continue;
        lg("  \"%s\" Spike 2 rules: %d shot_points line(s), ladder %s, %d end shot(s), start_max %d, cooldown %d s, "
           "%d start_also line(s), start_needs %s%s, %d sound_at line(s), shot sound every %d, lamp pattern %d",
           m->name, m->nsp, m->ladder_rising ? "rising" : "fixed", m->nend, m->start_max, m->cooldown_s, m->nalso,
           *m->needs ? m->needs : "-", *m->needs ? (m->needs_ball ? " (this ball)" : " (this game)") : "",
           m->nat, m->shot_every, m->lamp_pattern);
    }
}

/* ---- the game's own modes (for yielding) ----------------------------------- */
static void *gmodes[MAX_GAME_MODES];
static const char *gmode_sym[MAX_GAME_MODES];
static unsigned char gmode_bg[MAX_GAME_MODES];
static int ngm;
/* PAD-1365, the proc engine: a game mode is a proc whose entry is one of the
 * game's exported mode functions (gmode_isproc: gmodes[i] is that function).
 * It runs while more procs run it than ran it two seconds into the ball (one
 * function can run several modes: Wonka's Mode::start_run_func runs all). */
static unsigned char gmode_isproc[MAX_GAME_MODES];
static int gmode_bgn[MAX_GAME_MODES];

/* Walk the main program's dynamic symbol table in memory (DT_HASH nchain is
 * the count, as jjpelf.py reads it).  cb gets every defined object symbol. */
static void walk_dynsym_type(int type, void (*cb)(const char *name, uintptr_t addr, size_t size));
static void walk_dynsym(void (*cb)(const char *name, uintptr_t addr, size_t size))
{
    walk_dynsym_type(STT_OBJECT, cb);
}
static void walk_dynsym_type(int type, void (*cb)(const char *name, uintptr_t addr, size_t size))
{
    struct link_map *lm = dlopen(NULL, RTLD_NOW | RTLD_NOLOAD);
    if (!lm) return;
    ElfW(Sym) *symtab = NULL; const char *strtab = NULL; uint32_t *hash = NULL;
    for (ElfW(Dyn) *d = lm->l_ld; d->d_tag != DT_NULL; d++) {
        if (d->d_tag == DT_SYMTAB) symtab = (ElfW(Sym) *)(d->d_un.d_ptr);
        else if (d->d_tag == DT_STRTAB) strtab = (const char *)(d->d_un.d_ptr);
        else if (d->d_tag == DT_HASH) hash = (uint32_t *)(d->d_un.d_ptr);
    }
    if (!symtab || !strtab || !hash) { lg("dynsym walk: no DT_SYMTAB/STRTAB/HASH"); return; }
    uint32_t n = hash[1];
    for (uint32_t i = 1; i < n; i++) {
        ElfW(Sym) *s = &symtab[i];
        if (ELF64_ST_TYPE(s->st_info) != type || !s->st_value || s->st_shndx == SHN_UNDEF) continue;
        cb(strtab + s->st_name, (uintptr_t)s->st_value + lm->l_addr, s->st_size);
    }
}

#define MAX_MODE_VTS 512
static uintptr_t mode_vts[MAX_MODE_VTS]; static int nmvt;
static uintptr_t is_running_fn;
static void cb_vtables(const char *name, uintptr_t a, size_t sz)
{
    if (strncmp(name, "_ZTV", 4) || nmvt >= MAX_MODE_VTS || sz < 32) return;
    uintptr_t *v = (uintptr_t *)a;
    size_t n = sz / 8; if (n > 40) n = 40;
    for (size_t i = 2; i < n; i++) if (v[i] == is_running_fn) { mode_vts[nmvt++] = a + 16; return; }
}
static void cb_modes(const char *name, uintptr_t a, size_t sz)
{
    if (sz < 0x60 || ngm >= MAX_GAME_MODES || !strncmp(name, "_ZT", 3)) return;
    uintptr_t w = *(uintptr_t *)a;
    for (int i = 0; i < nmvt; i++)
        if (w == mode_vts[i]) { gmode_sym[ngm] = name; gmodes[ngm++] = (void *)a; return; }
}

static void find_game_modes(void)
{
    is_running_fn = (uintptr_t)sym("_ZN4Mode10is_runningEv");
    if (!is_running_fn) return;
    walk_dynsym(cb_vtables);
    walk_dynsym(cb_modes);
    for (int i = 0; i < ngm; i++)
        if (background_explicit) {
            char k[160]; snprintf(k, sizeof k, " %s ", gmode_sym[i]);
            gmode_bg[i] = strstr(background_names, k) != NULL;
        }
    lg("game modes: %d Mode classes, %d live modes%s", nmvt, ngm,
       background_explicit ? " (always-on ones named by title.cfg)" : "");
}

static int is_ours(void *o) { for (int i = 0; i < npm; i++) if (pms[i].mode == o) return 1; return 0; }

/* ---- the game's procs (PAD-1365) -------------------------------------------
 * The engine keeps its procs in a list whose head is not exported.  Read off
 * Wonka 03.03's decrypted proc_id_exists (the same function, same size, on
 * The Wizard of Oz 08.02):
 *     mov  MUTEX(%rip),%rdi ; call al_lock_mutex ; mov HEAD(%rip),%rax
 *     ... node {proc *, next}: mov (%rax),%rdx ; cmp ID(%rdx),%ebx
 *     testb $0x10,FLAGS(%rdx)          (a proc on its way out)
 * and proc_create's `mov %rsi,%r13` ... `mov %r13,FN(%rbx)` (the entry
 * function, stored twice: 0x1b8 and 0x1e8 on Wonka).  Everything is read off
 * the code at install; a title whose code differs gets no proc yields (logged). */
static void *call_import(const unsigned char *c);
static void **plist_head, **plist_mutex;
static int poff_id = -1, poff_flags = -1, poff_fn[2] = { -1, -1 };
static void (*al_lock_)(void *), (*al_unlock_)(void *);
static int plist_ok;
static int learn_proc_list(void)
{
    const unsigned char *c = sym("_Z14proc_id_existsj"), *pc = sym("_Z11proc_createjPFvjE18proc_create_flag_t14proc_survive_t");
    al_lock_ = (void (*)(void *))sym("al_lock_mutex"); al_unlock_ = (void (*)(void *))sym("al_unlock_mutex");
    if (!c || !pc || !p_exists || !al_lock_ || !al_unlock_) { lg("procs: proc_id_exists/proc_create/al_lock_mutex missing"); return 0; }
    p_exists(0);                         /* decrypt it (it returns at once for id 0) */
    for (int i = 0; i < 0x40 && !plist_head; i++)
        if (c[i] == 0x48 && c[i + 1] == 0x8b && c[i + 2] == 0x3d && c[i + 7] == 0xe8
            && c[i + 12] == 0x48 && c[i + 13] == 0x8b && c[i + 14] == 0x05) {
            void *lock = call_import(c + i + 7);
            if (lock != (void *)al_lock_) { lg("procs: proc_id_exists locks through %p, not al_lock_mutex", lock); return 0; }
            int32_t d1, d2; memcpy(&d1, c + i + 3, 4); memcpy(&d2, c + i + 15, 4);
            plist_mutex = (void **)(c + i + 7 + d1);
            plist_head = (void **)(c + i + 19 + d2);
        }
    for (int i = 0; i < 0x80 && plist_head; i++) {
        if (poff_id < 0 && c[i] == 0x3b && c[i + 1] == 0x9a) memcpy(&poff_id, c + i + 2, 4);
        if (poff_flags < 0 && c[i] == 0xf6 && c[i + 1] == 0x82 && c[i + 6] == 0x10) memcpy(&poff_flags, c + i + 2, 4);
    }
    int nf = 0, r13 = 0;
    for (int i = 0; i < 0x500 && nf < 2; i++) {
        if (pc[i] == 0x49 && pc[i + 1] == 0x89 && pc[i + 2] == 0xf5) r13 = 1;
        if (r13 && pc[i] == 0x4c && pc[i + 1] == 0x89 && pc[i + 2] == 0xab) memcpy(&poff_fn[nf++], pc + i + 3, 4);
    }
    plist_ok = plist_head && poff_id > 0 && poff_flags > 0 && poff_fn[0] > 0 && poff_id < 0x1000 && poff_flags < 0x1000
               && poff_fn[0] < 0x1000 && poff_fn[1] < 0x1000;
    lg("procs: list %s (head %p, lock %p; id +%#x, flags +%#x, entry +%#x/+%#x)", plist_ok ? "read" : "NOT READ",
       (void *)plist_head, (void *)plist_mutex, poff_id, poff_flags, poff_fn[0], poff_fn[1]);
    return plist_ok;
}

/* How many live procs run each game-mode function, cached for 20 ms. */
static int pcount[MAX_GAME_MODES];
static long pcount_at = -1000;
static pthread_mutex_t pcount_mu = PTHREAD_MUTEX_INITIALIZER;
static void proc_counts(void)
{
    long t = now_ms();
    if (!plist_ok || t - pcount_at < 20) return;
    pthread_mutex_lock(&pcount_mu);
    if (t - pcount_at >= 20) {
        int n[MAX_GAME_MODES]; memset(n, 0, sizeof n);
        void *mx = *plist_mutex;
        if (mx) al_lock_(mx);
        int k = 0;
        for (void **node = (void **)*plist_head; node && k < 4096; node = (void **)node[1], k++) {
            char *p = (char *)node[0];
            if (!p || (*(unsigned *)(p + poff_flags) & 0x30)) continue;    /* 0x10 dying, 0x20 being made */
            uintptr_t f0 = *(uintptr_t *)(p + poff_fn[0]), f1 = poff_fn[1] > 0 ? *(uintptr_t *)(p + poff_fn[1]) : f0;
            for (int i = 0; i < ngm; i++)
                if (gmode_isproc[i] && ((uintptr_t)gmodes[i] == f1 || (uintptr_t)gmodes[i] == f0)) { n[i]++; break; }
        }
        if (mx) al_unlock_(mx);
        memcpy(pcount, n, sizeof pcount);
        pcount_at = t;
    }
    pthread_mutex_unlock(&pcount_mu);
}

static int gm_running(int i)
{
    if (gmode_isproc[i]) { proc_counts(); return pcount[i] > gmode_bgn[i]; }
    void *o = gmodes[i];
    if (*(uintptr_t *)o == 0) return 0;
    return ((vbool_t)vslot(o, VT_IS_RUNNING))(o) & 0xff;
}

/* `_Z<n>NAMEj` -> NAME, `_ZN<n>A<n>BEj` -> A::B (a function of one unsigned), else NULL. */
static const char *demangle_proc_fn(const char *n, char *out, size_t cap)
{
    size_t L = strlen(n);
    if (L < 5 || strncmp(n, "_Z", 2) || n[L - 1] != 'j') return NULL;
    const char *p = n + 2; size_t o = 0; int nested = 0;
    if (*p == 'N') { nested = 1; p++; }
    for (;;) {
        if (*p < '1' || *p > '9') break;
        long k = 0; const char *e = p;
        while (*e >= '0' && *e <= '9' && k < 100000) k = k * 10 + (*e++ - '0');
        if (k <= 0 || (size_t)k > strlen(e) || o + (size_t)k + 3 >= cap) return NULL;
        if (o) { out[o++] = ':'; out[o++] = ':'; }
        memcpy(out + o, e, (size_t)k); o += (size_t)k; out[o] = 0;
        p = e + k;
        if (!nested) break;
    }
    if (!o) return NULL;
    if (nested) { if (strcmp(p, "Ej")) return NULL; }
    else if (strcmp(p, "j")) return NULL;
    return out;
}
/* The game's mode functions, by exported name: a function of the proc's
 * unsigned argument (`_Z<n>NAMEj`, or a member `_ZN...Ej`) that is
 *   - named for a mode ("mode" in it: twister_mode_proc_run, Mode::start_run_func),
 *   - or named like Mode's own procs: <x>_run_proc, <x>_grace_proc,
 *     <x>_grace_grace_proc (The Wizard of Oz 08.02: ecmb_, haunted_, sotr_,
 *     rescue_mb_, witch_melt_, fireball_frenzy_, hurry_build_ ...),
 *   - or a proc <x>_proc with a kill function of its own, <x>_proc_kill_func
 *     (mmf_proc, mml_proc, mmm_proc, mmw_proc, tnplh_proc, cbm_proc ...).
 * Not: attract, kill, test, diagnostic, menu, timer, lamp effect (leff),
 * lamp, tilt, music, match, choreography and hook functions (Wonka's
 * WonkaBarAwardModes::timer_run_proc runs on to the ball's end after its mode
 * ended).  jjpport.py proc_modes is the twin. */
static const char *const PROC_MODE_NOT[] = { "amode", "attract", "kill", "jukebox", "timer", "test", "diag", "menu",
                                              "leff", "_lef", "lamp", "tilt", "music", "match", "hook_", "multiled",
                                              "choreo", NULL };
static int ends_with(const char *s, const char *t) { size_t a = strlen(s), b = strlen(t); return a >= b && !strcmp(s + a - b, t); }
static void cb_proc_modes(const char *name, uintptr_t a, size_t sz)
{
    (void)sz;
    char d[160];
    if (ngm >= MAX_GAME_MODES || !demangle_proc_fn(name, d, sizeof d)) return;
    char low[160]; size_t i = 0;
    for (; d[i] && i < sizeof low - 1; i++) low[i] = (char)((d[i] >= 'A' && d[i] <= 'Z') ? d[i] + 32 : d[i]);
    low[i] = 0;
    for (int k = 0; PROC_MODE_NOT[k]; k++) if (strstr(low, PROC_MODE_NOT[k])) return;
    int is = strstr(low, "mode") || ends_with(low, "run_proc") || ends_with(low, "grace_proc")
             || ends_with(low, "proc_run") || ends_with(low, "proc_grace") || ends_with(low, "proc_grace_grace");
    if (!is && ends_with(low, "_proc") && !strchr(d, ':')) {
        char kf[200]; snprintf(kf, sizeof kf, "_Z%zu%s_kill_funcj", strlen(d) + 10, d);
        is = sym(kf) != NULL;
    }
    if (!is) return;
    gmode_sym[ngm] = strdup(d); gmodes[ngm] = (void *)a; gmode_isproc[ngm] = 1; ngm++;
}
static void find_proc_modes(void)
{
    walk_dynsym_type(STT_FUNC, cb_proc_modes);
    for (int i = 0; i < ngm; i++)
        if (background_explicit) {
            char k[160]; snprintf(k, sizeof k, " %s ", gmode_sym[i]);
            gmode_bg[i] = strstr(background_names, k) != NULL;
        }
    int ok = learn_proc_list();
    char names[1024]; size_t o = 0; names[0] = 0;
    for (int i = 0; i < ngm && o < sizeof names - 80; i++) o += snprintf(names + o, sizeof names - o, " %s", gmode_sym[i]);
    lg("game modes: %d mode function(s) run as procs%s:%s", ngm, ok ? "" : " (NOT watched: the proc list was not read)", names);
}

/* What a custom mode would be yielding to right now, or NULL. */
static long multiball_since;     /* ms clock when more than one ball came into play, 0 = not */
static const char *mb_busy(void);     /* PAD-1512: a game multiball (MultiballRule) running, by its own word */
static const char *game_busy_except(const pm_t *m)
{
    /* A multiball is more than one ball for half a second: the count blips
     * (GnR read 6 for one frame while a ball sat in the shooter lane).  The
     * balls a mode of ours asked for (PAD-1353) are its own, not the game's. */
    if (multiball_since && now_ms() - multiball_since >= 500 && !(m && (m->mb_served || m->adds))) return "multiball";
    for (int i = 0; i < ngm; i++)
        if (!gmode_bg[i] && !is_ours(gmodes[i]) && gm_running(i)) return gmode_sym[i];
    return mb_busy();
}
static const char *game_busy(void) { return game_busy_except(NULL); }

/* Log every change in which game modes run: the evidence for a title's
 * always-on modes, and for every yield. */
static void log_running_set(void)
{
    static char last[2048];
    char now[2048]; size_t o = 0; now[0] = 0;
    for (int i = 0; i < ngm && o < sizeof now - 64; i++)
        if (!is_ours(gmodes[i]) && gm_running(i))
            o += snprintf(now + o, sizeof now - o, "%s%s%s", o ? " " : "", gmode_sym[i], gmode_bg[i] ? "(bg)" : "");
    if (strcmp(now, last)) { lg("game modes running: [%s]", now); snprintf(last, sizeof last, "%s", now); }
}

/* ---- run alone: the game's starts held off while ours runs (PAD-1348) ------
 * The repo's rule for custom modes (Spike 2, PAD-363): while one of ours runs,
 * no game mode, award mode or multiball starts.  On JJP every one of those is
 * an object of a class derived from the engine's Mode (modes, award modes,
 * hurry-ups) or MultiballRule (multiballs), and each class's start is a
 * virtual: the slot Mode::start / MultiballRule::start fills in that base's
 * vtable.  The classes are found by the game's own exported typeinfo (each
 * vtable's word 1, walked up its base chain), never by name, so a title's
 * own classes come with it.  Each class's start slot is pointed at gate_start
 * (data only: the vtables are relocated read-only data, made writable for the
 * one store); the gate refuses the start (returns false, which the game's
 * callers read as "did not start") while a mode of ours holds, and otherwise
 * calls the class's own start as before.  A start the compiler calls direct
 * never reads the slot: the function itself is shut too while a mode of ours
 * holds (PAD-2445, "function gate" below).  One that still gets through meets
 * the old safety net: ours pauses for it, as with game_modes = pause, and the
 * log says it got through. */
#define MAX_HELD_VTS 1024
typedef struct { uintptr_t vt; uintptr_t orig, orig_re; unsigned char mb; unsigned refused; long last_log; } hvt_t;
static hvt_t hvts[MAX_HELD_VTS];
static int nhvt, hvt_modes, hvt_mbs;
static uintptr_t ti_mode, ti_mbr, si_ti_vt, vmi_ti_vt;
static int mb_start_slot = -1;           /* byte offset of MultiballRule::start from the vptr */
static int mode_re_slot = -1, mb_re_slot = -1;   /* ...and of each base's restart: a mode can come back through it */
static uintptr_t mode_start_fn;          /* Mode::start: our own modes' vtable keeps it */
static int hold_wanted;                  /* a loaded mode says game_modes = hold */
static volatile int installed;
static volatile int watching;           /* PAD-1816: no modes, the game's events logged all the same */
static int running(pm_t *m);
static void stage_clear(pm_t *m); static void stage_frame(pm_t *m, int on, int paused);
/* PAD-1971 */
static int player_now(void);
static void hb_tick(void), hold_ball(pm_t *m, int on, const char *why), sg_apply(const char *why);

static int derives(uintptr_t ti, uintptr_t base, int depth)
{
    if (!ti || depth > 12) return 0;
    if (ti == base) return 1;
    uintptr_t tv = *(uintptr_t *)ti;
    if (si_ti_vt && tv == si_ti_vt) return derives(*(uintptr_t *)(ti + 16), base, depth + 1);
    if (vmi_ti_vt && tv == vmi_ti_vt) {
        unsigned n = *(unsigned *)(ti + 20);
        if (n > 16) return 0;
        for (unsigned i = 0; i < n; i++)
            if (derives(*(uintptr_t *)(ti + 24 + 16 * i), base, depth + 1)) return 1;
    }
    return 0;
}

/* A class's name off its typeinfo: "14MikeTeaveeMode" -> "MikeTeaveeMode". */
static const char *class_name(uintptr_t vt)
{
    uintptr_t ti = ((uintptr_t *)vt)[-1];
    const char *n = ti ? *(const char **)(ti + 8) : NULL;
    if (!n) return "?";
    if (*n == '*') n++;
    while (*n >= '0' && *n <= '9') n++;
    return n;
}

/* The mode's own global's name ("mtv_mode"), or its class's. */
static const char *object_name(void *o)
{
    Dl_info di;
    if (dladdr(o, &di) && di.dli_sname && di.dli_saddr == o) return di.dli_sname;
    return class_name(*(uintptr_t *)o);
}

static int byte_off_in(const char *vtname, const char *fn)
{
    uintptr_t *v = sym(vtname); uintptr_t a = (uintptr_t)sym(fn);
    if (!v || !a) return -1;
    for (int i = 2; i < MODE_VT_SLOTS; i++) if (v[i] == a) return (i - 2) * 8;
    return -1;
}

static int page_prot(uintptr_t a)
{
    FILE *f = fopen("/proc/self/maps", "r");
    int prot = PROT_READ;
    if (!f) return prot;
    char line[512];
    while (fgets(line, sizeof line, f)) {
        /* "lo-hi rwxp ..." (no sscanf: glibc 2.38 headers bind it to a symbol the image lacks) */
        char *dash = strchr(line, '-'), *sp = dash ? strchr(dash, ' ') : NULL;
        if (!sp) continue;
        unsigned long lo = hexnum(line), hi = hexnum(dash + 1);
        const char *p = sp + 1;
        if (a >= lo && a < hi) {
            prot = (p[0] == 'r' ? PROT_READ : 0) | (p[1] == 'w' ? PROT_WRITE : 0) | (p[2] == 'x' ? PROT_EXEC : 0);
            break;
        }
    }
    fclose(f);
    return prot;
}

static int store_slot(uintptr_t *slot, uintptr_t val)
{
    uintptr_t page = (uintptr_t)slot & ~(uintptr_t)4095;
    int prot = page_prot((uintptr_t)slot);
    if (!(prot & PROT_WRITE) && mprotect((void *)page, 4096, prot | PROT_WRITE)) return 0;
    __atomic_store_n(slot, val, __ATOMIC_SEQ_CST);
    if (!(prot & PROT_WRITE)) mprotect((void *)page, 4096, prot);
    return 1;
}

static int game_mode_bg(void *o)
{
    for (int i = 0; i < ngm; i++) if (gmodes[i] == o) return gmode_bg[i];
    return 0;
}

/* The mode of ours that holds the game off right now, or NULL: running, not
 * paused for something that got through, not on its way out. */
static int ch_draining;                 /* PAD-1992: a challenge game's challenge is over, its balls draining */
static int gt_pick;
static void mbw_find(void);
static pm_t drain_pm;                   /* PAD-2437: an ended challenge or practice while its balls drain: lets nothing of the game's in */
static int in_game(void);
static pm_t *holder(int mb)
{
    if (ch_draining) return &drain_pm;   /* nothing of the game's starts while they drain */
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (m->game_modes != POLICY_HOLD || !m->mode || m->paused || m->want_end) continue;
        if (mb && !m->hold_multiballs) continue;
        if (running(m) || (m->carried && in_game())) return m;   /* PAD-2493: carried, till it goes on in the new ball */
    }
    return NULL;
}

static int allow_has(pm_t *m, const char *name)
{
    char k[160];
    snprintf(k, sizeof k, " %s ", name);
    return m->allow[0] && m->allow[1] && strstr(m->allow, k) != NULL;
}
static int allowed(pm_t *m, void *o, uintptr_t vt)
{
    return m->allow[1] && (allow_has(m, object_name(o)) || allow_has(m, class_name(vt)));
}

static hvt_t *hvt_of(uintptr_t vt)
{
    for (int i = 0; i < nhvt; i++) if (hvts[i].vt == vt) return &hvts[i];
    return NULL;
}

/* 1 = refuse this start/restart now (and log it, once a second per class). */
/* in_place_of (PAD-1508): the mode of ours that takes this game mode's place now, or NULL.  Only
 * a flag is set here: the gate can run inside our own lock (our multiball start goes through it),
 * so starts_tick, on the game's proc thread, makes the start. */
static const char *start_blocked(pm_t *m);
static int in_game(void);
static int any_ours_running(void);
static pm_t *taker(void *self, hvt_t *h)
{
    char k1[200], k2[200];
    snprintf(k1, sizeof k1, " %s ", object_name(self));
    snprintf(k2, sizeof k2, " %s ", class_name(h->vt));
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (!m->inplace[1] || running(m) || m->pending || !(strstr(m->inplace, k1) || strstr(m->inplace, k2))) continue;
        const char *no = start_blocked(m);
        if (no) { lg("\"%s\": the game's %s starts as it always does - ours not started (%s)", m->name, object_name(self), no); return NULL; }
        return m;
    }
    return NULL;
}

/* PAD-2042 (API 15): a mode's code takes the place of the game's own modes it names in place_of.  The gate holds
 * the game's start off and queues it; place_tick, on the game's proc thread, runs the code's place() for it, then
 * starts ours in its place, or the game's own after all (jm_place_pass): now, or when ours ends. */
#define MAX_PLACE_Q 8
static struct place_ev { void *self; hvt_t *h; int re; char name[96], cls[96]; } place_q[MAX_PLACE_Q];
static volatile int nplace_q;
static struct { void *self; long at; int by; } place_last[16];    /* a start asked again: held while ours runs, or 1 s */
static int place_in_cb, place_pass_asked, ball_serial;
static void *place_letting;      /* the game's mode we start now (let run): its own nested start/restart goes through */

static int place_claims(pm_t *m, const char *k1, const char *k2)
{
    return m->cm && m->cm->api >= 15 && m->cm->place && m->cm->place_of
        && (strstr(m->cm->place_of, k1) || strstr(m->cm->place_of, k2));
}

/* 1 = held off for a place() (queued now, or asked again too soon) */
static int place_hold(void *self, hvt_t *h, const char *what)
{
    char k1[200], k2[200];
    snprintf(k1, sizeof k1, " %s ", object_name(self));
    snprintf(k2, sizeof k2, " %s ", class_name(h->vt));
    int claimed = 0;
    for (int i = 0; i < npm && !claimed; i++) claimed = place_claims(&pms[i], k1, k2);
    if (!claimed || self == place_letting) return 0;
    long t = now_ms();
    for (int i = 0; i < nplace_q; i++) if (place_q[i].self == self) return 1;
    for (int i = 0; i < 16; i++)
        if (place_last[i].self == self && place_last[i].at
            && ((place_last[i].by >= 0 && running(&pms[place_last[i].by])) || t - place_last[i].at < 1000)) {
            h->refused++;
            return 1;
        }
    if (nplace_q >= MAX_PLACE_Q) {
        lg("WARN the game's %s: too many starts at once - it starts as it always does", object_name(self));
        return 0;
    }
    struct place_ev *e = &place_q[nplace_q];
    e->self = self; e->h = h; e->re = !strcmp(what, "restart");
    snprintf(e->name, sizeof e->name, "%s", object_name(self));
    snprintf(e->cls, sizeof e->cls, "%s", class_name(h->vt));
    nplace_q++;
    lg("HELD OFF the game's %s %s (%s) %s: a mode's code decides what runs in its place", h->mb ? "multiball" : "mode",
       e->name, e->cls, what);
    return 1;
}

static void ov_who(char *out, size_t n);
static int refuse(void *self, hvt_t *h, const char *what)
{
    if (!installed || is_ours(self) || game_mode_bg(self)) return 0;
    if (in_game() && place_hold(self, h, what)) return 1;      /* PAD-2042 */
    if (in_game() && !any_ours_running()) {
        pm_t *t = taker(self, h);
        if (t) {
            static char why[MAX_MODES][160];
            snprintf(why[t - pms], sizeof why[0], "in place of the game's %s", object_name(self));
            t->inplace_hit = why[t - pms];
            lg("HELD OFF the game's %s %s (%s): \"%s\" starts in its place", h->mb ? "multiball" : "mode",
               object_name(self), what, t->name);
            return 1;
        }
    }
    pm_t *m = holder(h->mb);
    if (!m || allowed(m, self, h->vt)) return 0;
    h->refused++;
    long t = now_ms();
    if (t - h->last_log >= 1000) {     /* a rule may ask on every switch */
        h->last_log = t;
        char who[256]; ov_who(who, sizeof who);    /* PAD-1991: what in the game asked for it */
        lg("HELD OFF the game's %s %s (%s) %s: \"%s\" is running (%u refused; asked by %s)", h->mb ? "multiball" : "mode",
           object_name(self), class_name(h->vt), what, m->name, h->refused, who);
    }
    return 1;
}

/* ---- function gate (PAD-2445) ------------------------------------------------
 * The slot gate sees only the starts made through the vtable.  A shot rule that
 * knows its multiball calls the function direct, or jumps to it (Godfather's
 * Sicily multiball), and it started under our mode.  So while a mode of ours
 * holds the game off, the first 12 bytes of every start and restart the slots
 * led to become "movabs rax, gate; jmp rax", as with the award gate below.  The
 * gate asks refuse() once.  A start that may go on runs with the game's own
 * bytes back in place, and what that start calls for the same object (a class's
 * own start jumps to the base's) goes through too, and so does what it starts
 * itself (fg_inside).
 * The bytes are read each time a function is shut, not once at install: under
 * the Sentinel envelope a function is decrypted in place by its first call. */
#define MAX_FG 96
#define FG_STALE_MS 5000                 /* a start whose proc was killed half way never comes back to shut it */
static struct {
    unsigned char *f; size_t sz; unsigned char orig[12]; unsigned char on, mb, re, bad; char name[80];
    hvt_t any;                           /* for an object whose class the walk did not find */
} fgs[MAX_FG];
static int nfg, fg_over, fg_none;
static struct { void *self; pthread_t th; int g; long at; uintptr_t sp; } fgl[16];     /* the starts on their way: let through */

static void fg_add(uintptr_t f, int mb, int re)
{
    if (!f) return;
    for (int i = 0; i < nfg; i++) if (fgs[i].f == (unsigned char *)f) return;
    if (nfg >= MAX_FG) { fg_over++; return; }
    fgs[nfg].f = (unsigned char *)f; fgs[nfg].mb = (unsigned char)mb; fgs[nfg].re = (unsigned char)re; nfg++;
}
/* its size and its names: a body the compiler folded with some other function is left alone */
static void cb_fg(const char *name, uintptr_t a, size_t sz)
{
    for (int i = 0; i < nfg; i++) {
        uintptr_t f = (uintptr_t)fgs[i].f;
        if (a > f && a < f + 12) fgs[i].bad = 1;                    /* another function begins inside the 12 bytes */
        if (a != f) continue;
        size_t L = strlen(name);
        int st = L > 8 && !strcmp(name + L - 8, "5startEv"), re = L > 10 && !strcmp(name + L - 10, "7restartEv");
        if (!st && !re) { fgs[i].bad = 1; continue; }
        fgs[i].sz = sz;
        snprintf(fgs[i].name, sizeof fgs[0].name, "%s", name);
    }
}
static int fg_pad(const unsigned char *b)                         /* what the compiler fills up to the next function with */
{
    return b[0] == 0x90 || b[0] == 0xcc || b[0] == 0x66 || (b[0] == 0x0f && b[1] == 0x1f);
}
static int fg_fits(int i)
{
    if (fgs[i].bad || !fgs[i].sz) return 0;
    if (fgs[i].sz >= 12) return 1;
    return fgs[i].sz >= 9 && !((uintptr_t)fgs[i].f & 15) && fg_pad(fgs[i].f + fgs[i].sz);
}

/* 12 bytes of the game's code; prot: the page's own protection */
static int code12(unsigned char *f, const unsigned char *b, int prot)
{
    uintptr_t page = (uintptr_t)f & ~(uintptr_t)4095;
    size_t span = ((uintptr_t)f + 12 > page + 4096) ? 8192 : 4096;
    if (!(prot & PROT_WRITE) && mprotect((void *)page, span, PROT_READ | PROT_WRITE | PROT_EXEC)) return 0;
    memcpy(f, b, 12);
    __builtin___clear_cache((char *)f, (char *)f + 12);
    if (!(prot & PROT_WRITE)) mprotect((void *)page, span, prot ? prot : PROT_READ | PROT_EXEC);
    return 1;
}
static void jump12(unsigned char *b, uintptr_t g)
{
    b[0] = 0x48; b[1] = 0xb8; memcpy(b + 2, &g, 8); b[10] = 0xff; b[11] = 0xe0;   /* movabs rax, g; jmp rax */
}
static long (*const fg_fn[MAX_FG])(void *);
static int fg_shut(int i)
{
    unsigned char b[12];
    if (fgs[i].on) return 1;
    memcpy(fgs[i].orig, fgs[i].f, 12);                            /* as they are now: see above */
    jump12(b, (uintptr_t)fg_fn[i]);
    if (!code12(fgs[i].f, b, page_prot((uintptr_t)fgs[i].f))) return 0;
    fgs[i].on = 1;
    return 1;
}
static void fg_open(int i)
{
    if (fgs[i].on && code12(fgs[i].f, fgs[i].orig, page_prot((uintptr_t)fgs[i].f))) fgs[i].on = 0;
}
static int fg_busy(int i)                                         /* a start of it is on its way */
{
    for (int k = 0; k < 16; k++) if (fgl[k].self && fgl[k].g == i) return 1;
    return 0;
}
static int fg_letting(void *self)
{
    for (int k = 0; k < 16; k++)
        if (fgl[k].self == self && pthread_equal(fgl[k].th, pthread_self())) return 1;
    return 0;
}
/* Called from inside a start that was let through: Guns N' Roses' song starts its Rock Meter from its own setup, and a
 * song without it is half a song.  By the stack, not the thread alone: the game's procs may share a thread. */
#define FG_INSIDE 65536
static int fg_inside(void)
{
    uintptr_t sp = (uintptr_t)__builtin_frame_address(0);
    for (int k = 0; k < 16; k++)
        if (fgl[k].self && fgl[k].sp > sp && fgl[k].sp - sp < FG_INSIDE && pthread_equal(fgl[k].th, pthread_self())) return 1;
    return 0;
}
static int fg_want(int i) { return !fgs[i].bad && holder(fgs[i].mb) != NULL; }

/* the game's own start or restart, let through: every gate of ours calls it here */
static int fg_call(uintptr_t f, void *self)
{
    int g = -1, k;
    for (int i = 0; i < nfg && g < 0; i++) if (fgs[i].f == (unsigned char *)f) g = i;
    for (k = 0; k < 16 && fgl[k].self; k++) {}
    if (k < 16) { fgl[k].th = pthread_self(); fgl[k].g = g; fgl[k].at = now_ms();
                  fgl[k].sp = is_ours(self) ? 0 : (uintptr_t)__builtin_frame_address(0); fgl[k].self = self; }
    if (g >= 0) fg_open(g);
    if (g >= 0 && fgs[g].on) {                                    /* it cannot be opened: calling it would only come back here */
        lg("hold: %s could not be opened; not started", fgs[g].name);
        if (k < 16) fgl[k].self = NULL;
        return 0;
    }
    int r = ((int (*)(void *))f)(self) & 0xff;
    if (k < 16 && fgl[k].self == self) fgl[k].self = NULL;
    if (g >= 0 && !fg_busy(g) && fg_want(g)) fg_shut(g);
    return r;
}

static void passed(void *self, hvt_t *h, const char *what, int r);
static long fg_enter(int i, void *self)                           /* a shut start was called */
{
    uintptr_t f = (uintptr_t)fgs[i].f;
    const char *what = fgs[i].re ? "restart" : "start";
    if (is_ours(self) || fg_letting(self) || fg_inside()) return fg_call(f, self);
    hvt_t *h = hvt_of(*(uintptr_t *)self);
    if (!h) {
        h = &fgs[i].any; h->vt = *(uintptr_t *)self; h->mb = fgs[i].mb;
        h->orig = f; h->orig_re = fgs[i].re ? f : 0;
    }
    if (refuse(self, h, what)) return 0;                          /* "did not start" */
    int r = fg_call(f, self);
    passed(self, h, what, r);
    return r;
}
#define FG(i) static long fg_t_##i(void *self) { return fg_enter(((i) / 10 - 10) * 8 + (i) % 10, self); }   /* 100..217 -> 0..95 */
#define FG8(i) FG(i##0) FG(i##1) FG(i##2) FG(i##3) FG(i##4) FG(i##5) FG(i##6) FG(i##7)
FG8(10) FG8(11) FG8(12) FG8(13) FG8(14) FG8(15) FG8(16) FG8(17) FG8(18) FG8(19) FG8(20) FG8(21)
#define FGP8(i) fg_t_##i##0, fg_t_##i##1, fg_t_##i##2, fg_t_##i##3, fg_t_##i##4, fg_t_##i##5, fg_t_##i##6, fg_t_##i##7
static long (*const fg_fn[MAX_FG])(void *) = { FGP8(10), FGP8(11), FGP8(12), FGP8(13), FGP8(14), FGP8(15),
    FGP8(16), FGP8(17), FGP8(18), FGP8(19), FGP8(20), FGP8(21) };

static void fg_install(void)
{
    for (int i = 0; i < nhvt; i++) { fg_add(hvts[i].orig, hvts[i].mb, 0); fg_add(hvts[i].orig_re, hvts[i].mb, 1); }
    fg_add(mode_start_fn, 0, 0);
    fg_add((uintptr_t)sym("_ZN4Mode7restartEv"), 0, 1);
    if (ti_mbr) {
        fg_add((uintptr_t)sym("_ZN13MultiballRule5startEv"), 1, 0);
        fg_add((uintptr_t)sym("_ZN13MultiballRule7restartEv"), 1, 1);
    }
    walk_dynsym_type(STT_FUNC, cb_fg);
    char list[600]; int w = 0; list[0] = 0;
    for (int i = 0; i < nfg; i++) {
        if (fg_fits(i)) continue;
        fgs[i].bad = 1; fg_none++;
        if (w < (int)sizeof list - 100)
            w += snprintf(list + w, sizeof list - (size_t)w, " %s(%d)", *fgs[i].name ? fgs[i].name : "?", (int)fgs[i].sz);
    }
    lg("hold: function gate on %d start and restart function(s) of the game, shut while a mode of ours holds it%s%s", nfg - fg_none,
       fg_none ? "; gated only through the class's slot:" : "", list);
    if (fg_over) lg("hold: WARN %d more start function(s) than the gate has room for: gated only through the class's slot", fg_over);
}

/* On the proc thread, with mu held: shut or open them to match holder() */
static void fg_sync(void)
{
    pm_t *h0 = holder(0), *h1 = holder(1);
    long t = now_ms();
    for (int k = 0; k < 16; k++) if (fgl[k].self && t - fgl[k].at > FG_STALE_MS) fgl[k].self = NULL;
    unsigned char want[MAX_FG]; int diff = 0;
    for (int i = 0; i < nfg; i++) {
        want[i] = !fgs[i].bad && (fgs[i].mb ? h1 : h0) != NULL;
        if (want[i] && !fgs[i].on && fg_busy(i)) want[i] = 0;     /* open for a start on its way */
        diff += want[i] != fgs[i].on;
    }
    if (!diff) return;
    void *fr[64]; int k = backtrace(fr, 64);
    for (int j = 0; j < k; j++)
        for (int i = 0; i < nfg; i++)
            if ((unsigned char *)fr[j] >= fgs[i].f && (unsigned char *)fr[j] < fgs[i].f + fgs[i].sz) return;   /* next tick */
    int shut = 0, open = 0;
    for (int i = 0; i < nfg; i++) {
        if (want[i] == fgs[i].on) continue;
        if (want[i]) {
            if (fg_shut(i)) shut++;
            else { fgs[i].bad = 1; lg("hold: could not write %s", fgs[i].name); }
        } else { fg_open(i); open += !fgs[i].on; }
    }
    if (shut > 1) lg("hold: %d start function(s) of the game shut: \"%s\" holds the game off", shut, h0 ? h0->name : h1 ? h1->name : "?");
    if (open > 1) lg("hold: the game's start functions open again (%d)", open);
}

static void passed(void *self, hvt_t *h, const char *what, int r)
{
    if (installed && !is_ours(self) && !game_mode_bg(self))
        lg("game %s %s (%s) %s: %s", h->mb ? "multiball" : "mode", object_name(self), class_name(h->vt), what,
           r ? "went ahead" : "declined by the game");
}

static int gate_start(void *self)
{
    hvt_t *h = hvt_of(*(uintptr_t *)self);
    if (!h) {
        lg("WARN start gate called for an unknown class %s; starting it as a Mode", class_name(*(uintptr_t *)self));
        return mode_start_fn ? fg_call(mode_start_fn, self) : 0;
    }
    if (!fg_inside() && refuse(self, h, "start")) return 0;
    int r = fg_call(h->orig, self);
    passed(self, h, "start", r);
    return r;
}

static int gate_restart(void *self)
{
    hvt_t *h = hvt_of(*(uintptr_t *)self);
    if (!h || !h->orig_re) { lg("WARN restart gate: unknown class %s; not restarted", class_name(*(uintptr_t *)self)); return 0; }
    if (!fg_inside() && refuse(self, h, "restart")) return 0;
    int r = fg_call(h->orig_re, self);
    passed(self, h, "restart", r);
    return r;
}

static void cb_hold_vts(const char *name, uintptr_t a, size_t sz)
{
    if (strncmp(name, "_ZTV", 4) || sz < 32 || nhvt >= MAX_HELD_VTS) return;
    uintptr_t *v = (uintptr_t *)a;
    int mb = 0, off, re;
    if (ti_mode && derives(v[1], ti_mode, 0)) { off = VT_START; re = mode_re_slot; }
    else if (ti_mbr && mb_start_slot >= 0 && derives(v[1], ti_mbr, 0)) { off = mb_start_slot; re = mb_re_slot; mb = 1; }
    else return;
    if (off < 0 || (size_t)(16 + off + 8) > sz) return;
    uintptr_t *slot = (uintptr_t *)(a + 16 + off);
    if (!*slot || *slot == (uintptr_t)gate_start) return;
    hvt_t *h = &hvts[nhvt];
    h->vt = a + 16; h->orig = *slot; h->mb = (unsigned char)mb;
    if (!store_slot(slot, (uintptr_t)gate_start)) { lg("hold: could not write %s's start slot", name); return; }
    if (re >= 0 && (size_t)(16 + re + 8) <= sz) {
        uintptr_t *rs = (uintptr_t *)(a + 16 + re);
        if (*rs && *rs != (uintptr_t)gate_restart) {
            h->orig_re = *rs;
            if (!store_slot(rs, (uintptr_t)gate_restart)) h->orig_re = 0;
        }
    }
    nhvt++;
    if (mb) hvt_mbs++; else hvt_modes++;
}

static void types_init(void)
{
    ti_mode = (uintptr_t)sym("_ZTI4Mode");
    ti_mbr = (uintptr_t)sym("_ZTI13MultiballRule");
    uintptr_t si = (uintptr_t)sym("_ZTVN10__cxxabiv120__si_class_type_infoE");
    uintptr_t vmi = (uintptr_t)sym("_ZTVN10__cxxabiv121__vmi_class_type_infoE");
    si_ti_vt = si ? si + 16 : 0; vmi_ti_vt = vmi ? vmi + 16 : 0;
}

static void award_install(void), ex_install(void);
static void install_hold(void)
{
    if (pr_on) hold_wanted = 1;               /* PAD-2437: a practice's end holds the game off too */
    for (int i = 0; i < npm; i++)
        if (pms[i].game_modes == POLICY_HOLD || pms[i].inplace[1] || pms[i].game_over
            || (pms[i].cm && pms[i].cm->api >= 15 && pms[i].cm->place && pms[i].cm->place_of)) hold_wanted = 1;
    if (!hold_wanted) { lg("hold: no mode holds the game off (game_modes pause/end/ignore); the game's starts untouched"); return; }
    types_init();
    mode_start_fn = (uintptr_t)sym("_ZN4Mode5startEv");
    mb_start_slot = byte_off_in("_ZTV13MultiballRule", "_ZN13MultiballRule5startEv");
    mode_re_slot = byte_off_in("_ZTV4Mode", "_ZN4Mode7restartEv");
    mb_re_slot = byte_off_in("_ZTV13MultiballRule", "_ZN13MultiballRule7restartEv");
    if (!ti_mode || !si_ti_vt || VT_START < 0 || !mode_start_fn) {
        lg("hold: FAIL - typeinfo for Mode %p, si typeinfo %p, start slot %#x: the game's starts cannot be held; "
           "a hold mode pauses for them instead", (void *)ti_mode, (void *)si_ti_vt, VT_START);
        return;
    }
    walk_dynsym(cb_hold_vts);
    lg("hold: start gate on %d Mode class(es) (start %#x, restart %#x) and %d MultiballRule class(es) "
       "(start %#x, restart %#x%s)", hvt_modes, VT_START, mode_re_slot, hvt_mbs, mb_start_slot, mb_re_slot,
       ti_mbr ? "" : ", no MultiballRule on this title");
    fg_install();
    award_install();
    ex_install();
}

/* ---- award gate (PAD-1991) --------------------------------------------------
 * A game's award functions (Godfather's family_select_award_func at the scoop)
 * put up their own show (the newspaper headline of the mode it picks), take the
 * speech channel and only then ask a Mode to start.  The start gate refuses the
 * Mode, but the show was already up under ours.  While a mode of ours holds the
 * game off, each award function's first 12 bytes become "movabs rax, gate; jmp
 * rax" to a gate that logs and returns 0; the bytes go back when it ends.  The
 * swap is made on the proc thread, never while one of them is on its stack. */
#define MAX_AWARDS 48
static struct {
    char name[96]; unsigned char *f; size_t sz; unsigned char orig[12]; unsigned refused; long last_log;
    int lock, on; char cls[64], objs[200];      /* PAD-2437: 1 = a multiball's lock award (2 = its lit state's reset): its class, " its globals " */
} awards[MAX_AWARDS];
static int nawards;
static long award_held(int i)
{
    pm_t *m = holder(awards[i].lock);
    awards[i].refused++;
    long t = now_ms();
    if (t - awards[i].last_log >= 1000) {
        awards[i].last_log = t;
        char who[256]; ov_who(who, sizeof who);
        lg("HELD OFF the game's award %s: \"%s\" is running%s (%u refused; asked by %s)", awards[i].name,
           m ? m->name : "a mode of ours", awards[i].lock == 2 ? ", the multiball stays lit" : awards[i].lock ? ", no ball is locked: it goes back into play" : "", awards[i].refused, who);
    }
    return 0;
}
#define AG(i) static long ag_##i(void) { return award_held(((i) / 10 - 1) * 8 + (i) % 10); }   /* ag_10..ag_67 -> 0..47 */
#define AG8(i) AG(i##0) AG(i##1) AG(i##2) AG(i##3) AG(i##4) AG(i##5) AG(i##6) AG(i##7)
AG8(1) AG8(2) AG8(3) AG8(4) AG8(5) AG8(6)
#define AGP8(i) ag_##i##0, ag_##i##1, ag_##i##2, ag_##i##3, ag_##i##4, ag_##i##5, ag_##i##6, ag_##i##7
static long (*const ag_fn[MAX_AWARDS])(void) = { AGP8(1), AGP8(2), AGP8(3), AGP8(4), AGP8(5), AGP8(6) };

static int aw_mystery, aw_dispatch;       /* PAD-2445: mystery functions found; 1 = the second walk, for a title with none */
static void cb_awards(const char *name, uintptr_t a, size_t sz)
{
    /* free functions named *_award_func (_Z<len><name>...), and a mode manager's award()
     * (_ZN<len><...ModeManager>5awardE..., Godfather's at the scoop); an extra ball or tickets still pay.
     * PAD-2437: and a multiball's award_lock / award_locks: 0 is "no lock", and the game kicks the ball
     * out itself with no counter moved.  Let through, it locks the ball for a multiball that is held off,
     * and the ball stays in the lock.
     * PAD-2445: and the mystery award.  Collected under our mode it pays, puts its reveal up under ours, and
     * the hole keeps the ball until the reveal is over.  Refused, it stays lit for after the mode.
     * And <multiball>_qualifying_reset (Godfather's sicily_mb): the game calls it straight after the start
     * without looking whether it started, so a refused start would cost the player the lit multiball. */
    if (nawards >= MAX_AWARDS || strncmp(name, "_Z", 2) || sz < 16) return;
    int member = name[2] == 'N';
    if (member && aw_dispatch) return;
    const char *n = name + 2 + member; int len = 0;
    if (*n < '1' || *n > '9') return;
    while (*n >= '0' && *n <= '9') len = len * 10 + (*n++ - '0');
    if ((int)strlen(n) < len) return;
    if (!member && !aw_dispatch && len > 17 && len < 80 && !strncmp(n + len - 17, "_qualifying_reset", 17)) {
        char obj[80]; snprintf(obj, sizeof obj, "%.*s", len - 17, n);
        uintptr_t *o = (uintptr_t *)sym(obj);
        hvt_t *h = o && !((uintptr_t)o & 7) ? hvt_of(*o) : NULL;
        if (!h || !h->mb) return;                       /* Guns N' Roses' coma_qualifying_reset is a Mode's own count */
        snprintf(awards[nawards].name, sizeof awards[0].name, "%.*s", len, n);
        awards[nawards].lock = 2;
        snprintf(awards[nawards].cls, sizeof awards[0].cls, "%s", class_name(h->vt));
        snprintf(awards[nawards].objs, sizeof awards[0].objs, " %s ", obj);
    } else if (member) {
        const char *fn = n + len;
        int lock = !strncmp(fn, "11award_locksE", 14) ? 2 : !strncmp(fn, "10award_lockE", 13) ? 1 : 0;
        if (!lock && (strncmp(fn, "5awardE", 7) || len < 11 || strncmp(fn - 11, "ModeManager", 11))) return;   /* not ExtraBall's */
        snprintf(awards[nawards].name, sizeof awards[0].name, "%.*s::award%s", len, n, lock == 2 ? "_locks" : lock ? "_lock" : "");
        awards[nawards].lock = lock != 0;
        snprintf(awards[nawards].cls, sizeof awards[0].cls, "%.*s", len, n);
    } else {
        if (aw_dispatch) { if (len < 21 || strncmp(n + len - 21, "mystery_shot_dispatch", 21)) return; }
        else if (len >= 20 && !strncmp(n + len - 20, "mystery_shot_collect", 20)) aw_mystery++;
        else if (len < 11 || strncmp(n + len - 11, "_award_func", 11)) return;
        snprintf(awards[nawards].name, sizeof awards[0].name, "%.*s", len, n);
    }
    awards[nawards].f = (unsigned char *)a; awards[nawards].sz = sz;
    memcpy(awards[nawards].orig, (void *)a, 12);
    nawards++;
}

/* the globals of a lock award's class: allow_game_modes may name either */
static void cb_award_objs(const char *name, uintptr_t a, size_t sz)
{
    if (sz < 16 || !strncmp(name, "_Z", 2) || (a & 7)) return;
    for (int i = 0; i < nawards; i++) {
        if (awards[i].lock != 1) continue;
        char vn[80]; snprintf(vn, sizeof vn, "_ZTV%d%s", (int)strlen(awards[i].cls), awards[i].cls);
        static uintptr_t vt[MAX_AWARDS];
        if (!vt[i]) { uintptr_t v = (uintptr_t)sym(vn); vt[i] = v ? v + 16 : 1; }
        size_t L = strlen(awards[i].objs);
        if (*(uintptr_t *)a == vt[i] && L + strlen(name) + 3 < sizeof awards[i].objs)
            snprintf(awards[i].objs + L, sizeof awards[i].objs - L, "%s%s ", L ? "" : " ", name);
    }
}
static int lock_allowed(pm_t *m, int i)
{
    if (!m->allow[0] || !m->allow[1]) return 0;
    if (allow_has(m, awards[i].cls)) return 1;
    char b[200]; snprintf(b, sizeof b, "%s", awards[i].objs);
    char *sv = NULL;
    for (char *t = strtok_r(b, " ", &sv); t; t = strtok_r(NULL, " ", &sv)) if (allow_has(m, t)) return 1;
    return 0;
}

static void lock_install(void);
static void award_install(void)
{
    walk_dynsym_type(STT_FUNC, cb_awards);
    if (!aw_mystery) { aw_dispatch = 1; walk_dynsym_type(STT_FUNC, cb_awards); }   /* Guns N' Roses collects it in there */
    walk_dynsym(cb_award_objs);
    lock_install();
    char list[1200]; int w = 0; list[0] = 0;
    for (int i = 0; i < nawards && w < (int)sizeof list - 100; i++)
        w += snprintf(list + w, sizeof list - (size_t)w, " %s", awards[i].name);
    if (nawards) lg("hold: award gate on %d of the game's award function(s), shut while a mode of ours holds the game:%s", nawards, list);
    else lg("hold: this game has no award functions (*_award_func) to shut");
}

static int award_write(int i, const unsigned char *b)
{
    return code12(awards[i].f, b, page_prot((uintptr_t)awards[i].f));
}

/* On the proc thread, with mu held: shut or open the award functions to match holder().  A lock award
 * is shut only while the mode refuses the game's multiballs, and not for a multiball it lets run. */
static void award_sync(void)
{
    pm_t *h0 = holder(0), *h1 = holder(1);
    unsigned char want[MAX_AWARDS]; int diff = 0;
    for (int i = 0; i < nawards; i++) {
        want[i] = awards[i].lock ? h1 && !lock_allowed(h1, i) : h0 != NULL;
        diff += want[i] != awards[i].on;
    }
    if (!diff) return;
    void *fr[64]; int k = backtrace(fr, 64);
    for (int j = 0; j < k; j++)
        for (int i = 0; i < nawards; i++)
            if ((unsigned char *)fr[j] >= awards[i].f && (unsigned char *)fr[j] < awards[i].f + awards[i].sz) return;   /* next tick */
    int shut = 0, open = 0; unsigned tot = 0;
    for (int i = 0; i < nawards; i++) {
        unsigned char b[12];
        if (want[i] == awards[i].on) continue;
        if (want[i]) {
            uintptr_t g = (uintptr_t)ag_fn[i];
            memcpy(awards[i].orig, awards[i].f, 12);    /* PAD-2445: as they are now: the envelope may have decrypted it since */
            b[0] = 0x48; b[1] = 0xb8; memcpy(b + 2, &g, 8); b[10] = 0xff; b[11] = 0xe0;   /* movabs rax, g; jmp rax */
        } else memcpy(b, awards[i].orig, 12);
        if (!award_write(i, b)) {
            if (!awards[i].last_log) { awards[i].last_log = 1; lg("hold: could not write %s", awards[i].name); }
            continue;
        }
        awards[i].on = want[i];
        if (want[i]) shut++; else { open++; tot += awards[i].refused; awards[i].refused = 0; }
    }
    if (shut) lg("hold: %d of the game's award function(s) shut: \"%s\" holds the game off", shut, h0 ? h0->name : h1 ? h1->name : "?");
    if (open) lg("hold: the game's award functions open again (%d restored, %u call(s) refused while shut)", open, tot);
}

/* ---- locks (PAD-2437) ---------------------------------------------------------
 * The safety net under the lock awards' gate, with no name of the game's rules in it: how many balls each
 * lock (a MultiballDevice) is told to keep, noted when a mode of ours begins to refuse the game's
 * multiballs.  A lock told to keep more while it runs is told the noted number again, and kicks the
 * ball out.  A ball locked before the mode stays.  Classes with a set_lock_count of their own (the
 * trough, a VUK) count something else and are left alone. */
#define MAX_LOCKDEV 24
static void (*lk_set)(void *, int);
static int (*lk_get)(void *);
static void **lk_list;
static struct { void *o; int n; long last_log; } lkd[MAX_LOCKDEV];
static int nlkd, lk_on;
static uintptr_t lk_skip[8]; static int nlk_skip;
static void cb_lock_own(const char *name, uintptr_t a, size_t sz)
{
    (void)a; (void)sz;
    size_t L = strlen(name);
    const size_t T = sizeof "14set_lock_countEi" - 1;
    if (nlk_skip >= 8 || strncmp(name, "_ZN", 3) || L < T + 5 || L > 90 || strcmp(name + L - T, "14set_lock_countEi")) return;
    if (!strncmp(name + 3, "15MultiballDevice", 17)) return;
    char ti[100]; snprintf(ti, sizeof ti, "_ZTI%.*s", (int)(L - T - 3), name + 3);
    uintptr_t t = (uintptr_t)sym(ti);
    if (t) lk_skip[nlk_skip++] = t;
}
static int lock_ours(void *o)
{
    uintptr_t ti = ((uintptr_t *)*(uintptr_t *)o)[-1];
    for (int i = 0; i < nlk_skip; i++) if (derives(ti, lk_skip[i], 0)) return 0;
    return 1;
}
static void lock_install(void)
{
    lk_set = (void (*)(void *, int))sym("_ZN15MultiballDevice14set_lock_countEi");
    lk_get = (int (*)(void *))sym("_ZN15MultiballDevice22get_enabled_lock_countEv");
    lk_list = sym("_ZN15MultiballDevice8mbd_listE");
    walk_dynsym_type(STT_FUNC, cb_lock_own);
    lg("hold: the game's locks %s", lk_set && lk_get && lk_list ? "watched: a ball locked while a mode of ours refuses the game's multiballs is kicked out"
       : "NOT watched (no MultiballDevice lock count on this title): the lock awards' gate alone");
}
/* on the proc thread, with mu held */
static void lock_watch(void)
{
    if (!lk_set || !lk_get || !lk_list) return;
    pm_t *m = holder(1);
    if (!m) { lk_on = 0; return; }
    if (!lk_on) {
        nlkd = 0;
        int guard = 0;
        for (char *nd = *lk_list; nd && guard++ < 64 && nlkd < MAX_LOCKDEV; nd = *(char **)(nd + 0x18)) {
            void *o = *(void **)(nd + 8);
            if (!o || !*(uintptr_t *)o || !lock_ours(o)) continue;
            lkd[nlkd].o = o; lkd[nlkd].n = lk_get(o); lkd[nlkd].last_log = 0; nlkd++;
        }
        lk_on = 1;
        char b[500]; size_t w = 0; b[0] = 0;
        for (int i = 0; i < nlkd && w < sizeof b - 80; i++) w += (size_t)snprintf(b + w, sizeof b - w, "%s%s %d", i ? ", " : "", object_name(lkd[i].o), lkd[i].n);
        lg("hold: balls locked as \"%s\" takes the game: %s", m->name, nlkd ? b : "no locks on this title");
        return;
    }
    for (int i = 0; i < nlkd; i++) {
        int n = lk_get(lkd[i].o);
        if (n < lkd[i].n) lkd[i].n = n;                  /* let go by the game: not put back */
        if (n <= lkd[i].n || allowed(m, lkd[i].o, *(uintptr_t *)lkd[i].o)) continue;
        lk_set(lkd[i].o, lkd[i].n);
        long t = now_ms();
        if (t - lkd[i].last_log >= 1000) {
            lkd[i].last_log = t;
            lg("hold: %s was told to keep %d ball(s) while \"%s\" runs: back to %d, the ball goes back into play", object_name(lkd[i].o), n, m->name, lkd[i].n);
        }
    }
}

/* ---- exclusive gate (PAD-2447) -------------------------------------------------
 * A lit multiball the start gate refuses stays lit: its lock lights call for a shot that cannot start it, and
 * Godfather keeps the lift ramp up for Sicily, in the way of the left ramp.  The game's own wizard modes have
 * a word for this: game_any_exclusive_modes_running(), which every multiball's rule asks before it lights a
 * lock, counts a shot or raises a ramp.  While a mode of ours refuses the multiballs, that function answers
 * "yes" to THEM, by who asks (the return address).  Everybody else gets the game's own answer: told "yes",
 * Godfather's bad guy and narrow escape let their drop targets fall and stay down.
 * light_locks() gets the real answer too: Turf War's, told "yes", plays "lock is lit", lights nothing, and the
 * lock the player just earned is gone.
 * Nothing of the multiballs' state is touched, so what was lit comes back when the mode ends. */
#define EX_LEN 13                        /* endbr64; sub rsp, 8; mov edi, imm32: whole instructions, none of them relative */
#define MAX_EX_CLS 64
#define MAX_EX_OBJ 128
typedef struct { uintptr_t a; short cls; } ex_fn_t;               /* one function of the game; cls: its multiball, or -1 */
static struct { char name[64]; uintptr_t vt; } ex_cls[MAX_EX_CLS]; static int nex_cls;
static struct { const char *name; short cls; } ex_obj[MAX_EX_OBJ]; static int nex_obj;
static ex_fn_t *ex_fns; static int nex_fns, cap_ex_fns;
static unsigned char *ex_f, *ex_tramp, ex_orig[12]; static size_t ex_sz;
static void (*ex_update)(void);
static int ex_on, ex_bad; static pm_t *ex_for;

static int ex_class(const char *n, int len)
{
    for (int i = 0; i < nex_cls; i++) if ((int)strlen(ex_cls[i].name) == len && !strncmp(ex_cls[i].name, n, (size_t)len)) return i;
    return -1;
}
static void ex_add_class(const char *n, int len)
{
    char vn[96];
    if (len < 1 || len >= (int)sizeof ex_cls[0].name || nex_cls >= MAX_EX_CLS || ex_class(n, len) >= 0) return;
    snprintf(vn, sizeof vn, "_ZTV%d%.*s", len, len, n);
    uintptr_t v = (uintptr_t)sym(vn);
    snprintf(ex_cls[nex_cls].name, sizeof ex_cls[0].name, "%.*s", len, n);
    ex_cls[nex_cls++].vt = v ? v + 16 : 0;
}
/* "9TurfWarMB..." -> 9, *n at the T; 0 = no length there */
static int ex_len(const char **n)
{
    int len = 0; const char *p = *n;
    while (*p >= '0' && *p <= '9' && len < 1000) len = len * 10 + (*p++ - '0');
    if (!len || (int)strlen(p) < len) return 0;
    *n = p;
    return len;
}
static void cb_ex_cls(const char *name, uintptr_t a, size_t sz)
{
    if (strncmp(name, "_ZTI", 4) || a == ti_mbr || (a & 7) || sz < 16) return;
    const char *n = name + 4; int len = ex_len(&n);
    if (len && !n[len] && derives(a, ti_mbr, 0)) ex_add_class(n, len);
}
static void cb_ex_obj(const char *name, uintptr_t a, size_t sz)
{
    if (sz < 16 || (a & 7) || !strncmp(name, "_Z", 2) || strlen(name) < 4 || nex_obj >= MAX_EX_OBJ) return;
    for (int i = 0; i < nex_cls; i++)
        if (ex_cls[i].vt && *(uintptr_t *)a == ex_cls[i].vt) { ex_obj[nex_obj].name = name; ex_obj[nex_obj++].cls = (short)i; return; }
}
/* Whose function it is, by its name: a method of a multiball's class, or a free function with the
 * multiball's global in it (sicily_mb_lock_is_lit, hfb_sicily_mb_qualifying).  -1 = no multiball's. */
static int ex_owner(const char *name)
{
    if (strncmp(name, "_Z", 2) || strstr(name, "light_lock")) return -1;
    const char *n = name + 2;
    if (*n == 'N') { n++; if (*n == 'K') n++; int len = ex_len(&n); return len ? ex_class(n, len) : -1; }
    int len = ex_len(&n), best = -1; size_t bl = 0;
    for (int i = 0; len && i < nex_obj; i++) {
        size_t L = strlen(ex_obj[i].name);
        if (L <= bl) continue;
        for (int k = 0; k + (int)L < len; k++)
            if ((!k || n[k - 1] == '_') && n[k + (int)L] == '_' && !strncmp(n + k, ex_obj[i].name, L)) { best = ex_obj[i].cls; bl = L; break; }
    }
    for (int i = 0; best < 0 && len && i < nex_obj; i++) {        /* Guns N' Roses: coma_qualifying_is_lit builds up coma_mb */
        size_t L = strlen(ex_obj[i].name);
        if (L > 3 && !strcmp(ex_obj[i].name + L - 3, "_mb") && !strncmp(n, ex_obj[i].name, L - 3) && !strncmp(n + L - 3, "_qualify", 8)) best = ex_obj[i].cls;
    }
    return best;
}
static void cb_ex_fn(const char *name, uintptr_t a, size_t sz)
{
    (void)sz;
    if (nex_fns == cap_ex_fns) {
        int c = cap_ex_fns ? cap_ex_fns * 2 : 8192;
        ex_fn_t *p = realloc(ex_fns, (size_t)c * sizeof *p);
        if (!p) return;
        ex_fns = p; cap_ex_fns = c;
    }
    ex_fns[nex_fns].a = a; ex_fns[nex_fns++].cls = (short)ex_owner(name);
}
static int ex_cmp(const void *a, const void *b)
{
    uintptr_t x = ((const ex_fn_t *)a)->a, y = ((const ex_fn_t *)b)->a;
    return x < y ? -1 : x > y;
}
/* The multiball that asks, by the address the answer goes back to.  A helper the compiler made has no name of its
 * own; it stands behind the functions of the rule it was written with, so the nearest name before it is the owner. */
static int ex_asker(uintptr_t ra)
{
    int lo = 0, hi = nex_fns;
    while (lo < hi) { int mid = (lo + hi) / 2; if (ex_fns[mid].a <= ra) lo = mid + 1; else hi = mid; }
    return lo && ra - ex_fns[lo - 1].a < 0x10000 ? ex_fns[lo - 1].cls : -1;      /* further off: not the game's program */
}
static int ex_allowed(pm_t *m, int c)
{
    if (!m->allow[0] || !m->allow[1]) return 0;
    if (allow_has(m, ex_cls[c].name)) return 1;
    for (int i = 0; i < nex_obj; i++) if (ex_obj[i].cls == c && allow_has(m, ex_obj[i].name)) return 1;
    return 0;
}
static __attribute__((noinline)) long ex_gate(void)               /* the game asks: is one of my wizard modes running? */
{
    int c = ex_asker((uintptr_t)__builtin_return_address(0));
    pm_t *m = c >= 0 ? holder(1) : NULL;
    if (m && !ex_allowed(m, c)) return 1;
    return ((long (*)(void))(uintptr_t)ex_tramp)();
}
static int ex_shape(const unsigned char *b)
{
    static const unsigned char want[9] = { 0xf3, 0x0f, 0x1e, 0xfa, 0x48, 0x83, 0xec, 0x08, 0xbf };
    return !memcmp(b, want, sizeof want);
}
static int ex_shut(void)
{
    unsigned char b[12];
    if (!ex_shape(ex_f)) ((long (*)(void))(uintptr_t)ex_f)();     /* only a question; the envelope decrypts it at its first call */
    if (!ex_shape(ex_f)) {
        char h[EX_LEN * 3 + 1]; h[0] = 0;
        for (int i = 0; i < EX_LEN; i++) snprintf(h + i * 3, 4, "%02x ", ex_f[i]);
        lg("hold: game_any_exclusive_modes_running does not start as expected (%s): the lock lights and ramps stay the game's", h);
        return 0;
    }
    if (!ex_tramp) {
        void *p = mmap(NULL, 4096, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (p == MAP_FAILED) { lg("hold: no memory for the exclusive gate: the lock lights and ramps stay the game's"); return 0; }
        ex_tramp = p;
    }
    uintptr_t back = (uintptr_t)ex_f + EX_LEN;
    memcpy(ex_tramp, ex_f, EX_LEN);
    memcpy(ex_tramp + EX_LEN, "\xff\x25\0\0\0\0", 6);             /* jmp *0(%rip): the rest of it, where it always was */
    memcpy(ex_tramp + EX_LEN + 6, &back, 8);
    __builtin___clear_cache((char *)ex_tramp, (char *)ex_tramp + EX_LEN + 14);
    memcpy(ex_orig, ex_f, 12);
    jump12(b, (uintptr_t)ex_gate);
    if (!code12(ex_f, b, page_prot((uintptr_t)ex_f))) { lg("hold: could not write game_any_exclusive_modes_running"); return 0; }
    return 1;
}
static void ex_install(void)
{
    ex_f = sym("_Z32game_any_exclusive_modes_runningv");
    ex_update = (void (*)(void))sym("_Z15update_all_soonv");
    if (!ex_f || !ex_update) {
        ex_f = NULL;
        lg("hold: this game has no game_any_exclusive_modes_running: its lock lights and ramps stay the game's while a mode of ours runs");
        return;
    }
    if (ti_mbr) walk_dynsym(cb_ex_cls);
    for (int i = 0; i < nawards; i++) if (awards[i].lock == 1) ex_add_class(awards[i].cls, (int)strlen(awards[i].cls));
    walk_dynsym(cb_ex_obj);
    walk_dynsym_type(STT_FUNC, cb_ex_fn);
    qsort(ex_fns, (size_t)nex_fns, sizeof *ex_fns, ex_cmp);
    int n = 0, w = 0; char list[900]; list[0] = 0;
    for (int i = 0; i < nex_fns; i++) {
        /* two names on one address: the multiball's counts */
        if (i && ex_fns[i].a == ex_fns[i - 1].a) { if (ex_fns[i].cls < 0) ex_fns[i].cls = ex_fns[i - 1].cls; else ex_fns[i - 1].cls = ex_fns[i].cls; }
        n += ex_fns[i].cls >= 0;
    }
    for (int i = 0; i < nex_cls && w < (int)sizeof list - 70; i++) w += snprintf(list + w, sizeof list - (size_t)w, " %s", ex_cls[i].name);
    if (!n) { ex_f = NULL; lg("hold: no multiball rules found on this title: its lock lights and ramps stay the game's"); return; }
    for (int i = 0; i < nex_fns; i++) if (ex_fns[i].a == (uintptr_t)ex_f && i + 1 < nex_fns) ex_sz = ex_fns[i + 1].a - ex_fns[i].a;
    lg("hold: exclusive gate on %d function(s) of %d multiball(s), their lock lights and ramps off while a mode of ours refuses them:%s",
       n, nex_cls, list);
}
/* On the proc thread, with mu held: shut or open it to match holder(), and have the game redo its lamps and
 * devices (update_all_soon sets a flag its own update reads: the ramp moves by the game's own rule). */
static void ex_sync(void)
{
    pm_t *h = holder(1);
    if (!ex_f || ex_bad || (h != NULL) == ex_on) {
        if (ex_on && h != ex_for) { ex_for = h; ex_update(); }    /* another mode of ours: it may allow others */
        return;
    }
    void *fr[64]; int k = backtrace(fr, 64);
    for (int j = 0; j < k; j++) if ((unsigned char *)fr[j] >= ex_f && (unsigned char *)fr[j] < ex_f + ex_sz) return;   /* next tick */
    if (h) {
        if (!ex_shut()) { ex_bad = 1; return; }
        lg("hold: the game's multiballs told a wizard mode runs: lock lights off, ramps back, while \"%s\" holds the game off", h->name);
    } else {
        if (!code12(ex_f, ex_orig, page_prot((uintptr_t)ex_f))) return;
        lg("hold: the game's multiballs have their lock lights and ramps back");
    }
    ex_on = h != NULL; ex_for = h;
    ex_update();
}

/* ---- sound ----------------------------------------------------------------- */
static __thread int sg_ours;            /* PAD-1971: >0 while a play of ours runs on this thread (game_sounds lets it by) */
static void sg_note_ours(void *se);
static void ov_start(void *v, void *mixer);
static __thread const char *sg_ours_name, *sg_hint;   /* PAD-1991: the sound of ours starting on this thread (ov_start) */
static const char *se_name_of(void *se);
static void play(void *se)
{
    if (!se) return;
    void **vt = *(void ***)se;
    if (!vt) return;
    sg_note_ours(se);
    sg_ours_name = se_name_of(se);
    if (!sg_ours_name) sg_ours_name = sg_hint;
    for (int i = 0; i < 24; i++) {
        Dl_info di;
        if (vt[i] && dladdr(vt[i], &di) && di.dli_sname) {
            size_t L = strlen(di.dli_sname);
            if (L > 18 && !strcmp(di.dli_sname + L - 18, "SoundEffect4playEv")) { sg_ours++; ((vfn0_t)vt[i])(se); sg_ours--; return; }
        }
    }
    void *base = sym("_ZN11SoundEffect4playEv");
    if (base) { sg_ours++; ((vfn0_t)base)(se); sg_ours--; }
}
/* a sound of ours stopped by us: on a muted channel a stop not marked ours is refused (sg_game_may_stop) */
static void stop_ours(void *se)
{
    static void (*stop)(void *);
    if (!stop) stop = (void (*)(void *))sym("_ZN11SoundEffect4stopEv");
    if (se && stop) { sg_ours++; stop(se); sg_ours--; }
}

/* ---- own media: a mode's own sounds, music, picture and video (PAD-1352) ---
 * Files in the mode folder.  Nothing goes through the game's file manager (its
 * loader decrypts every file with a key made from its path and checks it
 * against the dongle-encrypted file list, so a file of ours cannot pass):
 *
 *   sounds   a SoundEffect OF THE GAME'S OWN, copied from one of its se_*
 *            objects on the wanted channel (fanfare by default), given our
 *            sample (al_load_sample, the Allegro the game plays through) and
 *            fresh voices by the game's own SoundEffect::create_sample_instances,
 *            which attaches them to that channel's mixer.  It is played by the
 *            game's own SoundEffect::play, so the game's volume, channel gain,
 *            fades and ducking apply as to its own sounds.
 *   music    the same, copied from a music-channel sound, and made the game's
 *            music the game's own way: a node of ours at the head of
 *            Update<UpdateBGMusic_>::list, the list update_music() asks "what
 *            music now?".  While the mode runs our node answers with our music;
 *            otherwise it passes and the game's own music comes back, stopped
 *            and started by the game's music_request.
 *   picture  al_load_bitmap (PNG/JPG, the game's allegro_image), drawn in the
 *            frame hook.
 *   video    decoded on a thread of ours by the game's own FFmpeg (libavformat/
 *            libavcodec 58 on every JJP title), drawn in the frame hook.  WebM
 *            (VP8/VP9), the format the game's own clips are; no sound.
 *
 * The SoundEffect layout (where its sample, channel and "loaded" byte are) is
 * read off the game's own code, decrypted by the time we look, by matching the
 * instructions that use each field - never a fixed offset.  The offsets on
 * Wonka 03.03: sample +0x58, channel +0x18, loaded +0xd8, stream +0xf0, flags +0x54. */
static int se_sample_off = -1, se_type_off = -1, se_loaded_off = -1, se_stream_off = -1, se_flags_off = -1;
static void **sg_table;                 /* PAD-1971: the game's channel -> mixer table (se_type -> ALLEGRO_MIXER *) */
static int media_sound_ok;              /* layout learned: own sound files can be made */
static void *(*al_load_sample_)(const char *);
static void (*se_csi)(void *, const char *);
static int (*se_is_loaded)(void *), (*se_is_playing)(void *);
static void (*update_music_fn)(void);
static volatile int music_claimed;      /* 1 + the mode whose music our list node gave, 0 = passed */
static long music_asked_at;

typedef struct { const char *name; uintptr_t addr; size_t size; } se_obj_t;
static se_obj_t *ses; static int nses, cap_ses;
static void cb_ses(const char *name, uintptr_t a, size_t sz)
{
    if (strncmp(name, "se_", 3) || sz < 0x100 || sz > 0x1000) return;
    if (nses == cap_ses) { cap_ses = cap_ses ? cap_ses * 2 : 1024; ses = realloc(ses, cap_ses * sizeof *ses); }
    ses[nses].name = name; ses[nses].addr = a; ses[nses].size = sz; nses++;
}

/* The import a `call rel32` at c reaches through the PLT: the stub's
 * `jmp *GOT(%rip)` (after an endbr64 / bnd prefix), its GOT entry. */
static void *call_import(const unsigned char *c)
{
    if (c[0] != 0xe8) return NULL;
    int32_t rel; memcpy(&rel, c + 1, 4);
    const unsigned char *t = c + 5 + rel;
    for (int i = 0; i < 8; i++)
        if (t[i] == 0xff && t[i + 1] == 0x25) {
            int32_t d; memcpy(&d, t + i + 2, 4);
            return *(void *const *)(t + i + 6 + d);
        }
    return NULL;
}
static const unsigned char *call_target(const unsigned char *c)
{
    int32_t rel; memcpy(&rel, c + 1, 4);
    return c + 5 + rel;
}

/* ---- the flippers off (PAD-2437) ------------------------------------------------
 * jjpe_flippers_active(bool) is a question ("may a flipper work now?"), not a switch: asking it with 0
 * turns nothing off.  The switch is a byte of each Flipper that Flipper::realtime_work hands to it: 1 the
 * flipper works, 0 both its coils stay off, held button or not, while the game still reads the buttons.
 * Where the byte is comes off that code (`movzbl d(%reg),%edi; call jjpe_flippers_active`), never a fixed
 * offset.  Each owner has a bit; the flippers are off while any is set, written again every tick, and
 * the bytes go back as they were when the last one clears. */
#define FL_CHALLENGE 1u                  /* a challenge is over, its balls drain */
#define FL_PRACTICE  2u                  /* a practice game's ball is over */
#define FL_CODE      4u                  /* a mode's code: jm_flippers(0) */
#define FL_VIDEO     8u                  /* a video mode's play */
#define FL_PICK      16u                 /* PAD-2493: the mode list, the ball held */
#define MAX_FLIPPERS 16
static struct { volatile unsigned char *b; unsigned char was; } flp[MAX_FLIPPERS];
static int nflp; static unsigned fl_off;
static char fl_why[120] = "not looked for yet";
static size_t fl_work_sz;
static void cb_fl_work(const char *name, uintptr_t a, size_t sz) { (void)a; if (!strcmp(name, "_ZN7Flipper13realtime_workEv")) fl_work_sz = sz; }
/* the byte's offset in a Flipper: every place in the code that hands one to `act` must agree; -1 none, -2 they differ */
static int fl_flag_off(const unsigned char *c, size_t sz, const unsigned char *act)
{
    int off = -1;
    for (size_t i = 7; i + 5 <= sz; i++) {
        if (c[i] != 0xe8 || call_target(c + i) != act) continue;
        int d = -1; int32_t d32;
        if (c[i - 4] == 0x0f && c[i - 3] == 0xb6 && (c[i - 2] & 0xf8) == 0x78 && c[i - 2] != 0x7c) d = c[i - 1] < 0x80 ? c[i - 1] : -1;
        else if (c[i - 7] == 0x0f && c[i - 6] == 0xb6 && (c[i - 5] & 0xf8) == 0xb8 && c[i - 5] != 0xbc) { memcpy(&d32, c + i - 4, 4); d = d32; }
        if (d < 8 || d > 0x400) continue;
        if (off >= 0 && off != d) return -2;
        off = d;
    }
    return off;
}
static void fl_install(void)
{
    const unsigned char *work = sym("_ZN7Flipper13realtime_workEv"), *act = sym("_Z20jjpe_flippers_activeb");
    void *(*get)(int) = (void *(*)(int))sym("_ZN7Flipper11get_flipperEi");
    int (*count)(void) = (int (*)(void))sym("_ZN7Flipper17get_flipper_countEv");
    if (!work || !act || !get || !count) snprintf(fl_why, sizeof fl_why, "this title's engine has no %s", !work ? "Flipper::realtime_work" : !act ? "jjpe_flippers_active" : "list of its flippers");
    else {
        walk_dynsym_type(STT_FUNC, cb_fl_work);
        int off = fl_flag_off(work, fl_work_sz, act), n = count();
        if (off < 0) snprintf(fl_why, sizeof fl_why, "%s in Flipper::realtime_work", off == -1 ? "no on/off byte read" : "two different on/off bytes read");
        else if (n < 1 || n > MAX_FLIPPERS) snprintf(fl_why, sizeof fl_why, "%d flippers listed", n);
        else {
            for (nflp = 0; nflp < n; nflp++) {
                unsigned char *p = get(nflp);
                if (!p || p[off] > 1) { snprintf(fl_why, sizeof fl_why, "flipper %d of %d: %s", nflp + 1, n, p ? "its byte is not 0 or 1" : "missing"); nflp = 0; break; }
                flp[nflp].b = p + off; flp[nflp].was = 1;
            }
            if (nflp) { lg("flippers: %d found, each with its on/off byte at +%#x: a mode can turn them off", nflp, off); return; }
        }
    }
    lg("flippers: FLIPPERS LIVE (%s): a mode cannot turn them off on this title", fl_why);
}
static const char *fl_owner(unsigned by)
{
    return by & FL_CHALLENGE ? "the challenge is over" : by & FL_PRACTICE ? "the practice is over"
         : by & FL_CODE ? "a mode's code" : by & FL_VIDEO ? "a video mode" : by & FL_PICK ? "the mode list" : "nobody";
}
/* 1 = done, 0 = this title's flippers cannot be turned off */
static int fl_set(unsigned by, int off, const char *why)
{
    if (!nflp) return 0;
    unsigned was = fl_off;
    fl_off = off ? was | by : was & ~by;
    if (!was && fl_off) {
        for (int i = 0; i < nflp; i++) { flp[i].was = *flp[i].b; *flp[i].b = 0; }
        lg("flippers: OFF, all %d (%s)", nflp, why);
    } else if (was && !fl_off) {
        for (int i = 0; i < nflp; i++) *flp[i].b = flp[i].was;
        lg("flippers: back on (%s)", why);
    } else if (was != fl_off) lg("flippers: still off: %s (%s)", fl_owner(fl_off), why);
    return 1;
}
/* starts_tick (mu held): kept off, and never left off once the game is over */
static void fl_tick(void)
{
    static long out_since; static int again;
    if (!fl_off) { out_since = 0; again = 0; return; }
    int back = 0;
    for (int i = 0; i < nflp; i++) if (*flp[i].b) { flp[i].was = *flp[i].b; *flp[i].b = 0; back++; }
    if (back && again++ < 5) lg("flippers: the game turned %d on: off again (%s)", back, fl_owner(fl_off));
    long t = now_ms();
    if (in_game()) { out_since = 0; return; }
    if (!out_since) out_since = t;
    else if (t - out_since > 5000) fl_set(~0u, 0, "no ball in play for 5 s");
}

/* `mov disp(%rbx|%rdi|%rbp),%rdi` ending just before p -> disp, or -1. */
static int disp_before(const unsigned char *p)
{
    if (p[-4] == 0x48 && p[-3] == 0x8b && (p[-2] == 0x7b || p[-2] == 0x7f || p[-2] == 0x7d)) return p[-1];
    if (p[-7] == 0x48 && p[-6] == 0x8b && (p[-5] == 0xbb || p[-5] == 0xbf || p[-5] == 0xbd)) { int32_t d; memcpy(&d, p - 4, 4); return d; }
    return -1;
}

static void learn_se_layout(void)
{
    const unsigned char *csi = (const unsigned char *)se_csi, *dp = sym("_ZN11SoundEffect7do_playEb");
    void *create_inst = sym("al_create_sample_instance");
    const unsigned char *pas = sym("_ZN11SoundEffect17play_audio_streamEv");
    if (csi && create_inst)
        for (int i = 8; i < 0x400 && se_sample_off < 0; i++)
            if (csi[i] == 0xe8 && call_import(csi + i) == create_inst) se_sample_off = disp_before(csi + i);
    /* the channel: `movslq disp8(%rbx),%rax` then `mov table(,%rax,8),%rax` */
    if (csi)
        for (int i = 16; i < 0x400 && se_type_off < 0; i++)
            if (csi[i] == 0x48 && csi[i + 1] == 0x8b && csi[i + 2] == 0x04 && csi[i + 3] == 0xc5)
                for (int j = i - 4; j >= i - 16; j--)
                    if (csi[j] == 0x48 && csi[j + 1] == 0x63 && csi[j + 2] == 0x43) {
                        se_type_off = csi[j + 3];
                        int32_t d; memcpy(&d, csi + i + 4, 4);          /* PAD-1971: table = the channels' mixers */
                        sg_table = (void **)(intptr_t)d;
                        break;
                    }
    if (dp) {
        for (int i = 0; i < 0x40 && se_flags_off < 0; i++)       /* testb $0x2,disp8(%rdi): "loaded on demand" */
            if (dp[i] == 0xf6 && dp[i + 1] == 0x47 && dp[i + 3] == 0x02) se_flags_off = dp[i + 2];
        for (int i = 0; i < 0x60 && se_loaded_off < 0; i++)      /* then cmpb $0,disp32(%rdi): is it loaded */
            if (dp[i] == 0x80 && dp[i + 1] == 0xbf && dp[i + 6] == 0x00) memcpy(&se_loaded_off, dp + i + 2, 4);
        /* cmpb $0,disp32(%rbx); jne -> a block calling play_audio_stream: the stream flag */
        for (int i = 0; i < 0x200 && se_stream_off < 0 && pas; i++)
            if (dp[i] == 0x80 && dp[i + 1] == 0xbb && dp[i + 6] == 0x00 && dp[i + 7] == 0x0f && dp[i + 8] == 0x85) {
                int32_t rel; memcpy(&rel, dp + i + 9, 4);
                const unsigned char *t = dp + i + 13 + rel;
                for (int k = 0; k < 24; k++) if (t[k] == 0xe8 && call_target(t + k) == pas) { memcpy(&se_stream_off, dp + i + 2, 4); break; }
            }
    }
    media_sound_ok = se_sample_off > 0 && se_type_off > 0 && se_loaded_off > 0 && al_load_sample_ && se_csi;
    if (sg_table && ((uintptr_t)sg_table < 0x10000 || ((uintptr_t)sg_table & 7))) sg_table = NULL;
    lg("game sounds: the channels' mixers %s", sg_table ? "found (the table create_sample_instances reads)" : "NOT found: game_sounds mutes nothing on this title");
    lg("own sounds: SoundEffect sample +%#x, channel +%#x, loaded +%#x, stream +%#x, flags +%#x (read off the game's "
       "create_sample_instances / do_play)%s", se_sample_off, se_type_off, se_loaded_off, se_stream_off, se_flags_off,
       media_sound_ok ? "" : " - INCOMPLETE: a mode's own sound files are off on this title");
}

static int se_type(const se_obj_t *o) { return *(int *)(o->addr + se_type_off); }
static int se_usable(const se_obj_t *o, int kind)
{
    char *b = (char *)o->addr;
    if (*(uintptr_t *)b == 0 || se_type(o) != kind || !se_is_loaded((void *)b)) return 0;
    if (se_flags_off > 0 && (*(unsigned char *)(b + se_flags_off) & 2)) return 0;    /* loaded on demand: may be unloaded */
    if (se_is_playing && se_is_playing((void *)b)) return 0;                         /* copy it at rest */
    if (kind != 1 && !*(void **)(b + se_sample_off)) return 0;                      /* a sample, not a stream */
    return 1;
}

/* A game SoundEffect on the channel `kind` (or a copy of the named one) with
 * our file as its sample. */
static void *make_own_sound(pm_t *m, const char *file, int kind, const char *like)
{
    char path[700];
    snprintf(path, sizeof path, "%s%s%s", *file == '/' ? "" : moddir, *file == '/' ? "" : "/", file);
    if (access(path, R_OK)) { lg("%s: no file %s", m->file, path); return NULL; }
    const se_obj_t *t = NULL;
    for (int i = 0; i < nses && !t; i++)
        if (*like ? !strcmp(ses[i].name, like) : se_usable(&ses[i], kind)) t = &ses[i];
    if (!t) { lg("%s: no game sound %s to copy for %s", m->file, *like ? like : "on that channel", file); return NULL; }
    void *smp = al_load_sample_(path);
    if (!smp) { lg("%s: Allegro could not read %s (wav, ogg, flac or opus)", m->file, path); return NULL; }
    char *o = calloc(1, t->size < 0x200 ? 0x200 : t->size);
    memcpy(o, (void *)t->addr, t->size);
    *(void **)(o + se_sample_off) = smp;
    if (se_stream_off > 0) o[se_stream_off] = 0;             /* ours is a sample in memory */
    if (se_flags_off > 0) o[se_flags_off] &= (char)~2;
    se_csi(o, path);                                         /* voices on the channel's mixer */
    o[se_loaded_off] = 1;
    lg("%s: own sound %s on channel %d (the game's %s's settings), %s", m->file, file, *(int *)(o + se_type_off),
       t->name, se_is_loaded(o) ? "ready" : "NOT loaded");
    return o;
}

/* ---- our music: a node at the head of the game's music list ---------------- */
typedef struct { void *fn; const char *name; } upd_desc_t;
typedef struct upd_node { int prio; int pad_; upd_desc_t *desc; void *unused; struct upd_node *next; } upd_node_t;
/* PAD-1971: from its start to its very end - its finale, and the total screen its code keeps up (jm_linger).
 * The balls of its own multiball are its own (game_busy_except), not the game's: before, the mode's own
 * multiball handed its music back to the game half a second after the balls came. */
static int music_lingers(const pm_t *m) { return m->linger_until && now_ms() < m->linger_until; }
static int music_wanted(pm_t *m)
{
    if (!m->music) return 0;
    if (!running(m)) return m->running_seen || music_lingers(m);   /* until its end() has run (mode_over), then its total screen */
    return !m->paused && (m->game_modes == POLICY_IGNORE || !game_busy_except(m));
}
static void music_play(int i) { if (i < npm && pms[i].music) { play(pms[i].music); lg("\"%s\": music %s", pms[i].name, pms[i].by_music ? pms[i].by_music : pms[i].music_file); } }
#define MU(i) static void music_fn_##i(void) { music_play(i); }
MU(0) MU(1) MU(2) MU(3) MU(4) MU(5) MU(6) MU(7) MU(8) MU(9) MU(10) MU(11)
MU(12) MU(13) MU(14) MU(15) MU(16) MU(17) MU(18) MU(19) MU(20) MU(21) MU(22) MU(23)
static void (*const music_fns[MAX_MODES])(void) = { music_fn_0, music_fn_1, music_fn_2, music_fn_3, music_fn_4,
    music_fn_5, music_fn_6, music_fn_7, music_fn_8, music_fn_9, music_fn_10, music_fn_11, music_fn_12, music_fn_13,
    music_fn_14, music_fn_15, music_fn_16, music_fn_17, music_fn_18, music_fn_19, music_fn_20, music_fn_21,
    music_fn_22, music_fn_23 };
_Static_assert(sizeof music_fns / sizeof *music_fns == MAX_MODES, "one music function per mode");

/* Called by the game's update_music() before all its own music rules: nonzero
 * with *out set = "this music", 0 = "not me, ask the next". */
static int pad_music_update(void (**out)(void))
{
    void (*song)(void) = ini_music();                              /* PAD-2816: the score feed's question and the name page */
    if (song) { *out = song; music_claimed = 0; return 1; }
    for (int i = 0; i < npm; i++)
        if (music_wanted(&pms[i])) {
            *out = music_fns[i];
            if (music_claimed != i + 1) lg("music: \"%s\"'s own music is the game's music now", pms[i].name);
            music_claimed = i + 1;
            return 1;
        }
    if (music_claimed) lg("music: handed back to the game's own");
    music_claimed = 0;
    return 0;
}
static upd_desc_t music_desc = { (void *)pad_music_update, "pad_custom_mode_music" };
static upd_node_t music_node = { -0x7fffffff, 0, &music_desc, NULL, NULL };

static void music_node_in(void);
static void install_music_node(void)
{
    int need = 0;
    for (int i = 0; i < npm; i++) {
        need |= *pms[i].music_file != 0 || pms[i].nbed;
        for (int k = 0; k < pms[i].nby; k++) need |= pms[i].by[k].which == 4;    /* PAD-2492 */
    }
    need |= vm_wants_music();          /* PAD-1674: a video mode's beds are the game's music while it plays */
    if (need) music_node_in();
}
static void music_node_in(void)
{
    static int in;
    if (in++) return;
    void **list = sym("_ZN6UpdateI14UpdateBGMusic_PPFvvEE4listE");
    update_music_fn = (void (*)(void))sym("_Z12update_musicv");
    if (!list || !update_music_fn || *(int *)((char *)list + 8) != 0x45) {
        lg("music: the game's music list %p (magic %#x) / update_music %p not found; a mode's music is off",
           (void *)list, list ? *(int *)((char *)list + 8) : 0, (void *)update_music_fn);
        update_music_fn = NULL;
        return;
    }
    music_node.next = *list;
    __atomic_store_n((upd_node_t **)list, &music_node, __ATOMIC_SEQ_CST);
    lg("music: our rule heads the game's music list (Update<UpdateBGMusic_>)");
}

/* Ask the game to pick its music again (from a proc, where the game does). */
static void music_reconsider(const char *why)
{
    if (!update_music_fn) return;
    music_asked_at = now_ms();
    lg("music: update_music (%s)", why);
    update_music_fn();
}

/* ---- the game's own sounds while a mode runs (PAD-1971) ---------------------
 * game_sounds / jm_game_sounds mute channels of the game's.  A sound the game
 * starts on a muted channel is not started: its voice is refused at Allegro,
 * which the game reaches through its imports, so this preload sees every start
 * (al_play_sample_instance, al_set_sample_instance_playing, a stream attached or
 * set playing).  What already plays there fades out over SG_FADE_MS when the
 * mute begins.  A voice's channel is the mixer it is attached to, by the game's
 * own channel -> mixer table (learn_se_layout).  Our own plays (play(): a mode's
 * jm_sound, sound_* and music) always pass: a flag on the thread that plays, and
 * the samples we played lately, for a voice the game starts later from a queue. */
static void *gs_real(const char *n);
#define SG_BITS 16
#define SG_SLOTS (1 << SG_BITS)             /* PAD-1971: Godfather alone makes more than 6,000 voices at boot */
#define SG_FADE_MS 300
#define SG_FADES 64
typedef struct { void *v, *mixer; unsigned char stream, ours, dead; } sg_voice_t;
static sg_voice_t sg_map[SG_SLOTS];
static int sg_nmap, sg_full_said;
static pthread_mutex_t sg_mu = PTHREAD_MUTEX_INITIALIZER, sg_apply_mu = PTHREAD_MUTEX_INITIALIZER;
static volatile unsigned sg_mute;           /* the channels muted now (bit = se_type) */
static volatile unsigned at_mute;           /* PAD-2836: the ones an attract item with a sound of its own mutes */
static int at_wants_sounds(void);
static void at_make_sounds(void);
static void *volatile sg_recent[16]; static volatile long sg_recent_at[16]; static unsigned sg_nrecent;
static unsigned long sg_refused, sg_faded, sg_refused_logged;
static unsigned long sg_starts[8];          /* the game's starts while a mode mutes some: [0] no channel known, [1+ch] */
static struct { void *v; int stream; float gain; long t0; } sg_fades[SG_FADES];
static int sg_nfades;
static struct {
    int ok;
    void *(*get_sample)(void *);
    bool (*inst_playing)(void *), (*set_inst_playing)(void *, bool), (*set_inst_gain)(void *, float);
    float (*inst_gain)(void *);
    bool (*stream_playing)(void *), (*set_stream_playing)(void *, bool), (*set_stream_gain)(void *, float);
    float (*stream_gain)(void *);
    unsigned (*inst_length)(void *), (*inst_freq)(void *);
} sga;

/* ---- PAD-2134: music modes - a game sound swapped for the mode's file as it starts ----------------------
 * padsounds.h reads sounds.cfg and picks; here a voice of the game's is matched to its key by its sample's
 * data (al_get_sample hands back the voice's own copy of the sample; the data is the one Allegro loaded) and
 * al_set_sample gives it our file just before it plays.  The voice keeps its first sample for sg_name and the
 * light shows: ps_get_sample stands in for al_get_sample in sga.  Our files are converted to each game sound's
 * own format, so the voice stays on its mixer.  The MODE n LOUDNESS row turns our files up or down by the
 * voice's gain; the game's own gain for it is kept (al_set_sample_instance_gain below). */
static long long cc_value(const char *mode, const char *key, int *found);
#define PS_VOICES 256
typedef struct { void *v, *orig, *gsmp; int key, stream; float base, applied; } ps_voice_t;
static ps_voice_t ps_v[PS_VOICES];
static int ps_nv;
static pthread_mutex_t ps_vmu = PTHREAD_MUTEX_INITIALIZER;   /* taken under sg_mu (sg_start), never the other way */
static void *(*ps_real_get)(void *), *(*ps_real_data)(void *);
static bool (*ps_real_set)(void *, void *);
static unsigned ps_said;
static volatile int ps_loading;                 /* our own al_load_sample (on ps_loader): not a game sound */
static pthread_t ps_loader;

/* ps_vmu held */
static ps_voice_t *ps_voice(void *v, int add)
{
    for (int i = 0; i < ps_nv; i++) if (ps_v[i].v == v) return &ps_v[i];
    if (!add) return NULL;
    if (ps_nv == PS_VOICES) { memmove(ps_v, ps_v + 1, (PS_VOICES - 1) * sizeof *ps_v); ps_nv--; }
    ps_voice_t *e = &ps_v[ps_nv++];
    memset(e, 0, sizeof *e);
    e->v = v; e->key = -1; e->base = -1; e->applied = 1;
    return e;
}
static void *ps_data(void *smp)
{
    if (!ps_real_data) ps_real_data = gs_real("al_get_sample_data");
    return smp && ps_real_data ? ps_real_data(smp) : NULL;
}
static void *ps_get_sample(void *v)
{
    void *o = NULL;
    pthread_mutex_lock(&ps_vmu);
    ps_voice_t *e = ps_nv ? ps_voice(v, 0) : NULL;
    if (e) o = e->orig;
    pthread_mutex_unlock(&ps_vmu);
    return o ? o : ps_real_get ? ps_real_get(v) : NULL;
}
/* the MUSIC MODE row: 1 (the game's own) .. ps_nmodes */
static int ps_mode(void)
{
    if (ps_nmodes < 2) return 1;
    int f = 0;
    long long ix = cc_value("", "musicmode", &f);
    return f && ix >= 0 && ix < ps_nmodes ? (int)ix + 1 : 1;
}
/* PAD-2492: the mode's sounds in the music mode in use as it starts: its sound_by_mode lines for that one, else the
 * plain keys' own.  Its own files come with media_loader: before media_done the plain keys are left alone. */
static volatile int media_done;
static void by_pick(pm_t *m)
{
    if (!m->nby || !media_done) return;
    void **slot[5] = { &m->snd_start, &m->snd_shot, &m->snd_end, &m->snd_complete, &m->music };
    if (!m->by_held) { for (int k = 0; k < 5; k++) m->by_base[k] = *slot[k]; m->by_held = 1; }
    int mm = ps_mode();
    m->by_music = NULL;
    for (int k = 0; k < 5; k++) *slot[k] = m->by_base[k];
    for (int k = 0; k < m->nby; k++) {
        if (m->by[k].mode != mm || !m->by[k].se) continue;
        *slot[m->by[k].which] = m->by[k].se;
        if (m->by[k].which == 4) m->by_music = m->by[k].name;
        lg("\"%s\": music mode %d: %s", m->name, mm, m->by[k].name);
    }
}
static float ps_mode_gain(int m)
{
    char k[16];
    snprintf(k, sizeof k, "mloud%d", m);
    int f = 0;
    long long db = cc_value("", k, &f);
    return f ? ps_db_gain((int)db) : 1.0f;
}
static void ps_log_swap(int k, int pick, int m)
{
    if (ps_said >= 400) return;
    ps_said++;
    lg("sounds: %s -> %s (music mode %d)", ps_keys[k].key, pick >= 0 ? ps_files[pick].name : "the game's own", m);
}
/* a game voice about to start (not ours): its key's pick in the music mode now */
static void ps_swap(void *v)
{
    if (!ps_on || !ps_nkeys || !ps_real_get) return;
    if (!ps_real_set) ps_real_set = gs_real("al_set_sample");
    if (!ps_real_set || (sga.inst_playing && sga.inst_playing(v))) return;   /* al_set_sample would stop a play that is on */
    ps_played(v, -1, 0);                                    /* PAD-2639: the game's own until one of ours is in it */
    void *cur = ps_real_get(v), *curdat = ps_data(cur), *gsmp = NULL;
    int k = -1;
    pthread_mutex_lock(&ps_vmu);
    ps_voice_t *e = ps_nv ? ps_voice(v, 0) : NULL;
    if (e && e->key >= 0) { k = e->key; gsmp = e->gsmp; }
    pthread_mutex_unlock(&ps_vmu);
    if (k < 0) k = ps_key_of_data(curdat, &gsmp);
    if (k < 0 || !gsmp) return;
    int m = ps_mode(), pick = ps_pick_within(k, m, PS_TOGETHER_MS);   /* one play on two channels: one pick */
    void *want = pick >= 0 && ps_files[pick].smp ? ps_files[pick].smp : gsmp;
    if (pick >= 0 && !ps_files[pick].smp) pick = -1;        /* not read as a sample: the game's own */
    float g = pick >= 0 ? ps_mode_gain(m) : 1.0f, set_to = -1;
    pthread_mutex_lock(&ps_vmu);
    e = ps_voice(v, 1);
    if (e->key < 0) { e->orig = cur; e->key = k; e->gsmp = gsmp; }
    if (e->applied != g && sga.inst_gain) {
        if (e->base < 0) e->base = sga.inst_gain(v) / e->applied;
        e->applied = g;
        set_to = e->base * g;
    }
    pthread_mutex_unlock(&ps_vmu);
    int in = 1;
    if (ps_data(want) != curdat) {
        if ((in = ps_real_set(v, want))) ps_log_swap(k, pick, m);
        else lg("sounds: %s could not take %s; the game's own plays", ps_keys[k].key, pick >= 0 ? ps_files[pick].name : "its own");
    }
    if (in && pick >= 0) ps_played(v, pick, m);
    if (set_to >= 0 && sga.set_inst_gain) sga.set_inst_gain(v, set_to);
}
/* a stream starting: one of ours (al_load_audio_stream below) at its mode's loudness */
static void ps_stream_start(void *st)
{
    float set_to = -1;
    pthread_mutex_lock(&ps_vmu);
    ps_voice_t *e = ps_nv ? ps_voice(st, 0) : NULL;
    if (e && e->stream && e->base < 0 && sga.stream_gain) { e->base = sga.stream_gain(st); set_to = e->base * e->applied; }
    pthread_mutex_unlock(&ps_vmu);
    if (set_to >= 0 && sga.set_stream_gain) sga.set_stream_gain(st, set_to);
}
static void ps_forget(void *v)
{
    if (ps_on) ps_played(v, -1, 0);
    pthread_mutex_lock(&ps_vmu);
    ps_voice_t *e = ps_nv ? ps_voice(v, 0) : NULL;
    if (e) *e = ps_v[--ps_nv];
    pthread_mutex_unlock(&ps_vmu);
}
static int sg_len_logged;
static void sg_real(void)
{
    if (sga.ok) return;
    ps_real_get = gs_real("al_get_sample");
    sga.get_sample = ps_real_get ? ps_get_sample : NULL;   /* PAD-2134: a swapped voice still shows the game's sample */
    sga.inst_playing = gs_real("al_get_sample_instance_playing");
    sga.set_inst_playing = gs_real("al_set_sample_instance_playing");
    sga.inst_gain = gs_real("al_get_sample_instance_gain");
    sga.set_inst_gain = gs_real("al_set_sample_instance_gain");
    sga.stream_playing = gs_real("al_get_audio_stream_playing");
    sga.set_stream_playing = gs_real("al_set_audio_stream_playing");
    sga.stream_gain = gs_real("al_get_audio_stream_gain");
    sga.set_stream_gain = gs_real("al_set_audio_stream_gain");
    sga.inst_length = gs_real("al_get_sample_instance_length");
    sga.inst_freq = gs_real("al_get_sample_instance_frequency");
    sga.ok = 1;
}

/* sg_mu held */
static sg_voice_t *sg_slot(void *v, int add)
{
    size_t h = (size_t)(((uint64_t)(uintptr_t)v >> 4) * 0x9E3779B97F4A7C15ull >> (64 - SG_BITS));
    sg_voice_t *tomb = NULL;
    for (int i = 0; i < SG_SLOTS; i++) {
        sg_voice_t *e = &sg_map[(h + (size_t)i) & (SG_SLOTS - 1)];
        if (e->v == v && !e->dead) return e;
        if (e->dead && !tomb) tomb = e;
        if (!e->v) {
            if (!add) return NULL;
            if (tomb) e = tomb;
            else if (sg_nmap >= SG_SLOTS * 3 / 4) {
                if (!sg_full_said) { sg_full_said = 1; lg("game sounds: more than %d voices at once: the newest are not watched", SG_SLOTS * 3 / 4); }
                return NULL;
            } else sg_nmap++;
            memset(e, 0, sizeof *e); e->v = v;
            return e;
        }
    }
    return NULL;
}
/* The table holds the channels' mixers, or (Godfather 02.03, PAD-1971) a pointer to each channel's
 * object in the game's data, the mixer one field inside it: that field's offset is learned from the
 * first voice whose mixer is found there, then used alone. */
static int sg_moff = -1;
static int sg_channel(void *mixer)
{
    if (!sg_table || !mixer) return -1;
    for (int t = 1; t < 7; t++) if (sg_table[t] == mixer) return t;
    for (int t = 1; t < 7; t++) {
        uintptr_t o = (uintptr_t)sg_table[t];
        if (o < 0x10000 || (o & 7)) continue;
        if (sg_moff >= 0) { if (*(void **)(o + (uintptr_t)sg_moff) == mixer) return t; continue; }
        for (int off = 0; off < 0x60; off += 8)
            if (*(void **)(o + (uintptr_t)off) == mixer) {
                sg_moff = off;
                lg("game sounds: each channel's mixer is at +%#x in its object", off);
                return t;
            }
    }
    return -1;
}
static void sg_note_ours(void *se)
{
    if (se_sample_off <= 0 || !se) return;
    void *smp = *(void **)((char *)se + se_sample_off);
    if (!smp) return;
    unsigned k = __atomic_fetch_add(&sg_nrecent, 1, __ATOMIC_RELAXED) & 15;
    sg_recent[k] = smp; sg_recent_at[k] = now_ms();
}
static int sg_recent_sample(void *smp)
{
    if (!smp) return 0;
    long t = now_ms();
    for (int k = 0; k < 16; k++) if (sg_recent[k] == smp && t - sg_recent_at[k] < 3000) return 1;
    return 0;
}
static void jl_voice(void *v);                  /* PAD-2529: room lights, by the feed below */
static int jl_wants_sounds(void);
static void lsh_sound(void *v, int stream);     /* PAD-2139: light shows (jjp_lights.c) */
static volatile int lsh_ses_ready;              /* PAD-2139: media_loader listed the game's se_ */
static void *lsh_ptr(void);
static void lsh_voice_end(void *v);
/* the game's name for a voice: the se_ whose sample it plays (a stream has none) */
static const char *sg_name(void *v, int stream)
{
    if (stream || !sga.get_sample || se_sample_off <= 0) return "a stream";
    void *smp = sga.get_sample(v);
    for (int i = 0; smp && i < nses; i++) if (*(void **)(ses[i].addr + se_sample_off) == smp) return ses[i].name;
    return "a sound of no se_";
}
/* a voice starting: may it?  (attach records its mixer; every start asks) */
static int sg_start(void *v, int stream)
{
    sg_real();
    if (!stream) jl_voice(v);                        /* PAD-2529: before a swap, so a jackpot of a file of ours is one too */
    if (stream) ps_stream_start(v);                  /* PAD-2134 */
    else if (sg_ours <= 0) ps_swap(v);               /* PAD-2134: the music mode's file, before it plays */
    pthread_mutex_lock(&sg_mu);
    sg_voice_t *e = sg_slot(v, 0);
    int ch = e ? sg_channel(e->mixer) : -1;
    unsigned mute = sg_mute;
    int ours = sg_ours > 0 || (mute && !stream && sga.get_sample && sg_recent_sample(sga.get_sample(v)));
    if (e) e->ours = (unsigned char)ours;
    pthread_mutex_unlock(&sg_mu);
    if (ours && !stream && sg_ours > 0) ov_start(v, e ? e->mixer : NULL);     /* PAD-1991 */
    if (ours && !stream && sg_ours > 0 && sga.inst_length && sga.inst_freq && sg_len_logged < 400) {
        unsigned n = sga.inst_length(v), hz = sga.inst_freq(v);   /* how long each of the mode's own sounds runs, to space its cues */
        if (hz) { sg_len_logged++; lg("mode sound: %.2f s long", (double)n / hz); }
    }
    if (mute && !ours) sg_starts[ch >= 0 && ch < 7 ? ch + 1 : 0]++;
    if (ours || ch < 0 || !(mute & (1u << ch))) { if (!ours) { lsh_sound(v, stream); cap_start(v, stream); } return 1; }
    sg_refused++;
    if (sg_refused_logged < 80) { sg_refused_logged++; lg("game sounds: the game's %s (channel %d) not played: muted", sg_name(v, stream), ch); }
    return 0;
}
static void sg_attach(void *v, void *mixer, int stream)
{
    pthread_mutex_lock(&sg_mu);
    sg_voice_t *e = sg_slot(v, 1);
    if (e) { e->mixer = mixer; e->stream = (unsigned char)stream; }
    pthread_mutex_unlock(&sg_mu);
}
static void sg_forget(void *v)
{
    ps_forget(v);                          /* PAD-2134 */
    cap_forget(v);                         /* PAD-2489 */
    pthread_mutex_lock(&sg_mu);
    sg_voice_t *e = sg_slot(v, 0);
    lsh_voice_end(v);                      /* PAD-2139 */
    if (e) { e->dead = 1; e->mixer = NULL; }
    for (int i = 0; i < sg_nfades; i++) if (sg_fades[i].v == v) sg_fades[i--] = sg_fades[--sg_nfades];
    pthread_mutex_unlock(&sg_mu);
}

/* ---- PAD-1991: did each of a mode's own sounds run to its end? ------------------
 * A one-shot sound of ours (jm_sound, sound_*, sound files) is watched from the
 * moment its voice starts.  When it ends, one line says so: "ran to its end",
 * or "CUT" with how far it got and who stopped it (the game's functions that
 * called the stop, by name), and how low its channel was turned meanwhile.
 * Music and loops are not watched.  "mode sound: N of M ran to their end" at
 * each mode's end sums a run. */
#define OV_MAX 48
typedef struct { void *v, *mixer; char name[72]; double len; long t0, low_ms, last_t; float low; double pos; int on; } ov_t;
static ov_t ov[OV_MAX]; static int nov;
static unsigned long ov_full, ov_cut;
static unsigned long sg_kept, sg_kept_logged;   /* the game's stops refused (sg_game_may_stop) */
static pthread_mutex_t ov_mu = PTHREAD_MUTEX_INITIALIZER;
static struct { unsigned (*pos)(void *); int (*mode)(void *); float (*mgain)(void *); void *(*parent)(void *); } ova;
static const char *se_name_of(void *se)
{
    for (int i = 0; se && i < nses; i++) if (ses[i].addr == (uintptr_t)se) return ses[i].name;
    return NULL;
}
static void ov_real(void)
{
    if (ova.pos) return;
    ova.mode = gs_real("al_get_sample_instance_playmode");
    ova.mgain = gs_real("al_get_mixer_gain");
    ova.pos = gs_real("al_get_sample_instance_position");
}
/* the channel's mixer gain times its parents' (the game ducks a channel at its mixer) */
static float ov_chan_gain(void *mx)
{
    return mx && ova.mgain ? ova.mgain(mx) : 1.f;
}
/* who called the stop: the first names on the stack that are not ours */
static void ov_who(char *out, size_t n)
{
    void *bt[16];
    int k = backtrace(bt, 16), w = 0;
    Dl_info me;
    void *self = dladdr((void *)ov_who, &me) ? me.dli_fbase : NULL;
    out[0] = 0;
    for (int i = 1; i < k && w < 3; i++) {
        Dl_info di;
        if (!dladdr(bt[i], &di) || !di.dli_sname || di.dli_fbase == self) continue;   /* the game's frames, not ours */
        if (!strncmp(di.dli_sname, "al_", 3) || !strncmp(di.dli_sname, "ov_", 3) || !strncmp(di.dli_sname, "_al_", 4)) continue;
        size_t L = strlen(out);
        snprintf(out + L, n - L, "%s%s", w ? " < " : "", di.dli_sname);
        w++;
    }
    if (!w) snprintf(out, n, "an unnamed caller");
}
static void ov_start(void *v, void *mixer)
{
    ov_real();
    if (!sga.inst_length || !sga.inst_freq) return;
    if (ova.mode && ova.mode(v) != 0x100) return;               /* ALLEGRO_PLAYMODE_ONCE only: music and loops are not watched */
    unsigned n = sga.inst_length(v), hz = sga.inst_freq(v);
    if (!hz || !n) return;
    pthread_mutex_lock(&ov_mu);
    int i;
    for (i = 0; i < nov && ov[i].v != v; i++) {}
    if (i == nov) { if (nov >= OV_MAX) { pthread_mutex_unlock(&ov_mu); return; } nov++; }
    ov_t *o = &ov[i];
    memset(o, 0, sizeof *o);
    o->v = v; o->mixer = mixer; o->len = (double)n / hz; o->t0 = o->last_t = now_ms(); o->low = 1.f; o->on = 1;
    snprintf(o->name, sizeof o->name, "%s", sg_ours_name ? sg_ours_name : "a sound file of the mode");
    pthread_mutex_unlock(&ov_mu);
}
/* ov_mu held: its end, i the slot (removed) */
static void ov_end(int i, int cut, double at, const char *who)
{
    ov_t *o = &ov[i];
    double ran = (now_ms() - o->t0) / 1000.0;
    char low[96] = "";
    if (o->low_ms >= 100) snprintf(low, sizeof low, "; its channel was turned down to %.0f%% for %.2f s", 100.0 * o->low, o->low_ms / 1000.0);
    if (!cut) { ov_full++; lg("mode sound: %s ran to its end (%.2f s, %.2f s on the clock)%s", o->name, o->len, ran, low); }
    else { ov_cut++; lg("mode sound: %s CUT at %.2f of %.2f s (%.2f s on the clock), stopped by %s%s", o->name, at, o->len, ran, who, low); }
    ov[i] = ov[--nov];
}
/* a stop of the voice v by the game (al_stop_sample_instance, set playing false, detach, destroy) */
static void ov_stop(void *v)
{
    cap_stop(v);                           /* PAD-2489 */
    if (!nov) return;
    pthread_mutex_lock(&ov_mu);
    for (int i = 0; i < nov; i++) {
        if (ov[i].v != v) continue;
        int on = sga.inst_playing && sga.inst_playing(v);
        double at = on && ova.pos && sga.inst_freq && sga.inst_freq(v) ? (double)ova.pos(v) / sga.inst_freq(v) : ov[i].pos;
        if (!on) { ov_end(i, 0, 0, NULL); break; }          /* already over: it ran out (seen before the frame did) */
        if (at >= ov[i].len - 0.03) { ov_end(i, 0, 0, NULL); break; }
        char who[256]; ov_who(who, sizeof who);
        ov_end(i, 1, at, who);
        break;
    }
    pthread_mutex_unlock(&ov_mu);
}
/* every frame: a voice not playing any more ran out; the channel's gain is watched */
static void ov_tick(void)
{
    if (!nov) return;
    long t = now_ms();
    pthread_mutex_lock(&ov_mu);
    for (int i = 0; i < nov; i++) {
        ov_t *o = &ov[i];
        int on = sga.inst_playing && sga.inst_playing(o->v);
        if (!on) {                         /* over: ran out, unless it was well short of its end a frame ago */
            if (o->pos > 0 && o->pos < o->len - 0.15) ov_end(i--, 1, o->pos, "no stop call (its voice went quiet)");
            else ov_end(i--, 0, 0, NULL);
            continue;
        }
        if (ova.pos && sga.inst_freq) { unsigned hz = sga.inst_freq(o->v); if (hz) o->pos = (double)ova.pos(o->v) / hz; }
        float g = ov_chan_gain(o->mixer);
        long dt = t - o->last_t; o->last_t = t;
        if (g < 0.5f) { o->low_ms += dt > 0 && dt < 200 ? dt : 0; if (g < o->low) o->low = g; }
    }
    pthread_mutex_unlock(&ov_mu);
}
/* PAD-1991: the game's stop of one of the mode's own voices on a channel the mode holds (the game's
 * sounds there muted) is refused.  The game stops a whole channel to make room for a line of its own
 * (Godfather's sound_force_speech kills the speech channel): muted, that line never plays, so the
 * stop would only cut the mode's.  Our own plays (sg_ours) may restart a voice; detach and destroy
 * free the game's memory and always go through. */
static int sg_game_may_stop(void *v)
{
    if (sg_ours > 0 || !sg_mute) return 1;
    sg_real();
    pthread_mutex_lock(&sg_mu);
    sg_voice_t *e = sg_slot(v, 0);
    int ch = e && e->ours && !e->stream && !e->dead ? sg_channel(e->mixer) : -1;
    pthread_mutex_unlock(&sg_mu);
    if (ch < 0 || !(sg_mute & (1u << ch)) || !(sga.inst_playing && sga.inst_playing(v))) return 1;
    sg_kept++;
    if (sg_kept_logged < 60) {
        char who[256], name[72] = "a sound of the mode";
        sg_kept_logged++;
        ov_who(who, sizeof who);
        pthread_mutex_lock(&ov_mu);
        for (int i = 0; i < nov; i++) if (ov[i].v == v) { snprintf(name, sizeof name, "%s", ov[i].name); break; }
        pthread_mutex_unlock(&ov_mu);
        lg("mode sound: %s kept playing: the game stopped it (%s), but its channel %d is the mode's now", name, who, ch);
    }
    return 0;
}
static void ov_report(const char *mode)
{
    if (!ov_full && !ov_cut) return;
    lg("\"%s\": mode sound: %lu of %lu of its own sounds ran to their end, %lu cut; %lu stop(s) by the game refused",
       mode, ov_full, ov_full + ov_cut, ov_cut, sg_kept);
    ov_full = ov_cut = 0; sg_kept = sg_kept_logged = 0;
}

/* the mute begins on channels: what the game has playing there fades out (sg_mu held) */
static void sg_fade_out(unsigned chans)
{
    long t = now_ms();
    int n = 0;
    for (int i = 0; i < SG_SLOTS; i++) {
        sg_voice_t *e = &sg_map[i];
        if (!e->v || e->dead || e->ours) continue;
        int ch = sg_channel(e->mixer);
        if (ch < 0 || !(chans & (1u << ch))) continue;
        int on = e->stream ? sga.stream_playing && sga.stream_playing(e->v) : sga.inst_playing && sga.inst_playing(e->v);
        if (!on || sg_nfades >= SG_FADES) continue;
        int k;
        for (k = 0; k < sg_nfades && sg_fades[k].v != e->v; k++) {}
        if (k < sg_nfades) continue;
        sg_fades[k].v = e->v; sg_fades[k].stream = e->stream; sg_fades[k].t0 = t;
        sg_fades[k].gain = e->stream ? (sga.stream_gain ? sga.stream_gain(e->v) : 1) : (sga.inst_gain ? sga.inst_gain(e->v) : 1);
        sg_nfades++; n++;
        lg("game sounds: the game's %s (channel %d) was playing: it fades out", sg_name(e->v, e->stream), ch);
    }
    if (!n) lg("game sounds: nothing of the game's was playing on the channels muted now");
}
/* every frame (per_frame): the fades step down, and stop */
static void sg_fade_tick(void)
{
    if (!sg_nfades) return;
    long t = now_ms();
    pthread_mutex_lock(&sg_mu);
    for (int i = 0; i < sg_nfades; i++) {
        float f = (float)(t - sg_fades[i].t0) / SG_FADE_MS;
        void *v = sg_fades[i].v;
        if (f < 1) {
            float g = sg_fades[i].gain * (1 - f);
            if (sg_fades[i].stream) { if (sga.set_stream_gain) sga.set_stream_gain(v, g); }
            else if (sga.set_inst_gain) sga.set_inst_gain(v, g);
            continue;
        }
        if (sg_fades[i].stream) {          /* stopped, its gain back for its next play */
            if (sga.set_stream_playing) sga.set_stream_playing(v, false);
            if (sga.set_stream_gain) sga.set_stream_gain(v, sg_fades[i].gain);
        } else {
            if (sga.set_inst_playing) sga.set_inst_playing(v, false);
            if (sga.set_inst_gain) sga.set_inst_gain(v, sg_fades[i].gain);
        }
        sg_faded++;
        sg_fades[i--] = sg_fades[--sg_nfades];
    }
    pthread_mutex_unlock(&sg_mu);
}

/* the channels muted now: what the modes on the floor say (one running and not paused, or its end and total
 * screen still up).  From start_mode and jm_game_sounds (proc thread) and every frame (render thread). */
static void sg_apply(const char *why)
{
    unsigned mute = at_mute;                     /* PAD-2836 */
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if ((running(m) && !m->paused) || (!running(m) && (m->running_seen || music_lingers(m)))) mute |= m->gs_now;
    }
    if (mute == sg_mute) return;
    pthread_mutex_lock(&sg_apply_mu);
    unsigned was = sg_mute;
    if (mute == was) { pthread_mutex_unlock(&sg_apply_mu); return; }
    sg_real();
    if (!sg_table) {
        static int said;
        if (!said) { said = 1; lg("game sounds: the game's channels are not known on this title: nothing muted"); }
        pthread_mutex_unlock(&sg_apply_mu);
        return;
    }
    sg_mute = mute;
    lg("game sounds: %s heard now (%s); %d of the game's voices watched", sg_words(mute), why, sg_nmap);
    if (!mute) {
        lg("game sounds: %lu of the game's not played, %lu faded out while muted; its starts by channel: fanfare %lu, speech %lu+%lu, fx %lu+%lu, other %lu, unknown %lu",
           sg_refused, sg_faded, sg_starts[3], sg_starts[4], sg_starts[5], sg_starts[6], sg_starts[7], sg_starts[1] + sg_starts[2], sg_starts[0]);
        sg_refused = sg_faded = 0; sg_refused_logged = 0; memset(sg_starts, 0, sizeof sg_starts);
    }
    if (mute & ~was) { pthread_mutex_lock(&sg_mu); sg_fade_out(mute & ~was); pthread_mutex_unlock(&sg_mu); }
    pthread_mutex_unlock(&sg_apply_mu);
}

/* ---- the music's dip under callouts (PAD-1982) ------------------------------
 * Every frame the game sets each channel's mixer gain to its volume times
 * (1 + fade), the fade being the deepest of the sounds now playing: each
 * SoundEffect carries a fade per channel (Godfather's fanfares and narrator
 * lines all pull the music by 0.85, to 15%, for the whole line).  While a mode
 * with music_duck runs, the music mixer's dip d = -fade is heard as
 * 1 - d * (1 - keep/100): keep 0 = the game's own dip, 100 = none; the game's
 * own attack and release still shape it, so it never steps.  The fade is read
 * from the game's own table, where SoundEffect::calc_fade_values_if_active
 * writes it before the gains are set; its place is decoded from that code (the
 * first movss disp8(%rax),%xmm1 then movss rel32(%rip),%xmm2: the music's
 * field and its slot), never a fixed address.  Every mode run logs how long
 * the music was dipped and how deep, the game's dip and the one heard. */
static volatile float *md_slot; static int md_tried;
static struct { int mode; long last, on, dip_game, dip_heard; float deep_game, deep_heard; double sum_game, sum_heard; } md = { -1 };
static void md_find(void)
{
    md_tried = 1;
    const unsigned char *f = sym("_ZN11SoundEffect26calc_fade_values_if_activeEv");
    if (!f) { lg("music_duck: no SoundEffect::calc_fade_values_if_active on this title; the game's own dip stays"); return; }
    for (int i = 0; i < 0x180; i++)
        if (f[i] == 0xf3 && f[i + 1] == 0x0f && f[i + 2] == 0x10 && f[i + 3] == 0x48 && f[i + 4] < 0x80
            && f[i + 5] == 0xf3 && f[i + 6] == 0x0f && f[i + 7] == 0x10 && f[i + 8] == 0x15) {
            int32_t rel; memcpy(&rel, f + i + 9, 4);
            uintptr_t a = (uintptr_t)(f + i + 13) + (intptr_t)rel;
            if (a < 0x10000 || (a & 3)) break;
            md_slot = (volatile float *)a;
            lg("music_duck: the music's fade is a sound's +%#x, the game's slot %p", f[i + 4], (void *)a);
            return;
        }
    lg("music_duck: the music's fade slot not found in calc_fade_values_if_active; the game's own dip stays");
}
static int md_mode(void)
{
    int c = music_claimed;
    if (c > 0 && c <= npm) return c - 1;
    for (int i = 0; i < npm; i++) if (running(&pms[i])) return i;
    return -1;
}
static void md_report(void)
{
    if (md.mode < 0 || md.mode >= npm || md.on < 500) return;
    double on = md.on / 1000.0;
    lg("\"%s\": music under it %.1f s; the game's callouts dipped it %.0f%% of that time, deepest to %.0f%%, %.0f%% on average; "
       "heard (music_duck %d): dipped %.0f%% of the time, deepest to %.0f%%, %.0f%% on average",
       pms[md.mode].name, on, 100.0 * md.dip_game / md.on, 100.0 * md.deep_game, 100.0 * md.sum_game / md.on,
       pms[md.mode].duck_now, 100.0 * md.dip_heard / md.on, 100.0 * md.deep_heard, 100.0 * md.sum_heard / md.on);
}
static float md_gain(float g)
{
    if (!md_tried) md_find();
    int i = md_mode();
    long t = now_ms();
    if (i != md.mode) {
        md_report();
        memset(&md, 0, sizeof md);
        md.mode = i; md.deep_game = md.deep_heard = 1.f;
    }
    if (i < 0 || !md_slot) { md.last = t; return g; }
    float f = *md_slot;
    if (!(f >= -1.f && f <= 0.f)) f = f < -1.f ? -1.f : 0.f;
    float base = 1.f + f, heard = base;
    int k = pms[i].duck_now;
    if (k > 0 && base > 0.01f) heard = 1.f + f * (1.f - k / 100.f);
    long dt = md.last ? t - md.last : 0;
    if (dt < 0 || dt > 200) dt = 0;
    md.last = t; md.on += dt;
    if (base < 0.97f) md.dip_game += dt;
    if (heard < 0.97f) md.dip_heard += dt;
    md.sum_game += base * dt; md.sum_heard += heard * dt;
    if (base < md.deep_game) md.deep_game = base;
    if (heard < md.deep_heard) md.deep_heard = heard;
    return heard == base ? g : g / base * heard;
}
static float qh_gain(void *mixer, float gain);
static void *volatile music_mx; static volatile float music_gain;   /* PAD-2836: the music's mixer and the gain the game last asked for */
bool al_set_mixer_gain(void *mx, float gain)
{
    static bool (*r)(void *, float); if (!r) r = gs_real("al_set_mixer_gain");
    if (npm && mx && sg_channel(mx) == 1) gain = md_gain(gain);     /* the music channel's mixer */
    if (mx && sg_channel(mx) == 1) {                                /* PAD-2836: silent, not stopped: it plays on after the item */
        music_gain = gain; music_mx = mx;
        if (at_mute) gain = 0;
    }
    return r(mx, qh_gain(mx, gain));                                /* PAD-2488: quiet hours */
}

/* Allegro's audio calls the game makes, each passed on to Allegro's own. */
bool al_attach_sample_instance_to_mixer(void *i, void *mx)
{
    static bool (*r)(void *, void *); if (!r) r = gs_real("al_attach_sample_instance_to_mixer");
    sg_attach(i, mx, 0);
    return r(i, mx);
}
bool al_attach_audio_stream_to_mixer(void *st, void *mx)
{
    static bool (*r)(void *, void *); if (!r) r = gs_real("al_attach_audio_stream_to_mixer");
    sg_attach(st, mx, 1);
    int ok = sg_start(st, 1);              /* a stream plays once attached (Allegro makes them playing) */
    bool b = r(st, mx);
    if (b && !ok && sga.set_stream_playing) sga.set_stream_playing(st, false);
    return b;
}
bool al_play_sample_instance(void *i)
{
    static bool (*r)(void *); if (!r) r = gs_real("al_play_sample_instance");
    return sg_start(i, 0) ? r(i) : false;
}
bool al_set_sample_instance_playing(void *i, bool on)
{
    static bool (*r)(void *, bool); if (!r) r = gs_real("al_set_sample_instance_playing");
    if (on && !sg_start(i, 0)) return false;
    if (!on && !sg_game_may_stop(i)) return true;     /* PAD-1991 */
    if (!on) { ov_stop(i); lsh_voice_end(i); }        /* PAD-1991, PAD-2139 */
    return r(i, on);
}
bool al_stop_sample_instance(void *i)
{
    static bool (*r)(void *); if (!r) r = gs_real("al_stop_sample_instance");
    if (!sg_game_may_stop(i)) return true;                 /* PAD-1991 */
    ov_stop(i);                            /* PAD-1991 */
    lsh_voice_end(i);                      /* PAD-2139 */
    return r(i);
}
bool al_detach_sample_instance(void *i)
{
    static bool (*r)(void *); if (!r) r = gs_real("al_detach_sample_instance");
    ov_stop(i);                            /* PAD-1991 */
    return r(i);
}
bool al_set_audio_stream_playing(void *st, bool on)
{
    static bool (*r)(void *, bool); if (!r) r = gs_real("al_set_audio_stream_playing");
    if (on && !sg_start(st, 1)) return false;
    if (!on) lsh_voice_end(st);            /* PAD-2139 */
    return r(st, on);
}
void al_destroy_sample_instance(void *i)
{
    static void (*r)(void *); if (!r) r = gs_real("al_destroy_sample_instance");
    ov_stop(i);                            /* PAD-1991 */
    sg_forget(i);
    r(i);
}
void al_destroy_audio_stream(void *st)
{
    static void (*r)(void *); if (!r) r = gs_real("al_destroy_audio_stream");
    sg_forget(st);
    r(st);
}

/* PAD-2134: the game's sounds as Allegro loads them (each one's key), and the streams a music mode swaps */
void *al_load_sample(const char *path)
{
    static void *(*r)(const char *); if (!r) r = gs_real("al_load_sample");
    void *smp = r(path);
    if (smp && ps_on && !(ps_loading && pthread_equal(pthread_self(), ps_loader))) {
        int k = ps_key_of_path(path);
        if (k >= 0) ps_note_sample(k, smp, ps_data(smp));
    }
    cap_loaded(smp, path, NULL);           /* PAD-2489 */
    return smp;
}
void al_destroy_sample(void *smp)
{
    static void (*r)(void *); if (!r) r = gs_real("al_destroy_sample");
    if (ps_on) ps_drop_sample(smp);
    cap_gone(smp);                         /* PAD-2489 */
    r(smp);
}
bool al_set_sample(void *i, void *smp)
{
    if (!ps_real_set) ps_real_set = gs_real("al_set_sample");
    float base = -1;
    pthread_mutex_lock(&ps_vmu);                     /* the game gives the voice another sample: ours is over */
    ps_voice_t *e = ps_nv ? ps_voice(i, 0) : NULL;
    if (e) { if (e->applied != 1) base = e->base; *e = ps_v[--ps_nv]; }
    pthread_mutex_unlock(&ps_vmu);
    if (base >= 0 && sga.set_inst_gain) sga.set_inst_gain(i, base);
    return ps_real_set(i, smp);
}
bool al_set_sample_instance_gain(void *i, float g)
{
    static bool (*r)(void *, float); if (!r) r = gs_real("al_set_sample_instance_gain");
    float f = 1;
    pthread_mutex_lock(&ps_vmu);
    ps_voice_t *e = ps_nv ? ps_voice(i, 0) : NULL;
    if (e) { e->base = g; f = e->applied; }
    pthread_mutex_unlock(&ps_vmu);
    return r(i, g * f);
}
bool al_set_audio_stream_gain(void *st, float g)
{
    static bool (*r)(void *, float); if (!r) r = gs_real("al_set_audio_stream_gain");
    float f = 1;
    pthread_mutex_lock(&ps_vmu);
    ps_voice_t *e = ps_nv ? ps_voice(st, 0) : NULL;
    if (e && e->stream) { e->base = g; f = e->applied; }
    pthread_mutex_unlock(&ps_vmu);
    return r(st, g * f);
}
/* a stream of key k's: the music mode's file in its place, or NULL for the game's own */
static __thread int ps_open_key = -1;            /* the music file this thread opened last (al_fopen below) */
static __thread long long ps_open_ms;
static __thread char ps_open_last[160];         /* the last file it opened, for the log */
static __thread void *ps_mem_last;               /* the last memory file it opened (al_open_memfile) */
static void gf_opened(void *fp, const void *mem, long long size);           /* PAD-2497: which game file it is */
void *al_open_memfile(void *mem, int64_t size, const char *mode)
{
    static void *(*r)(void *, int64_t, const char *); if (!r) r = gs_real("al_open_memfile");
    void *fp = r ? r(mem, size, mode) : NULL;
    if (fp) { ps_mem_last = mem; gf_opened(fp, mem, size); }
    return fp;
}
/* the key of the game's SoundEffect (se_<name>) that holds memory p (its file, read in), or -1 */
static int ps_key_of_memory(const void *p)
{
    const char *name = NULL;
    for (int i = 0; p && !name && i < nses; i++)
        for (size_t o = 0; o + 8 <= ses[i].size; o += 8)
            if (*(void **)(ses[i].addr + o) == p) { name = ses[i].name + 3; break; }
    if (!name) return -1;
    char st[160];
    for (int k = 0; k < ps_nkeys; k++) { ps_stem(k, st, sizeof st); if (!strcasecmp(st, name)) return k; }
    return -1;
}
static void *ps_stream_for(int k, size_t bufc, unsigned samples)
{
    static void *(*r)(const char *, size_t, unsigned); if (!r) r = gs_real("al_load_audio_stream");
    int m = ps_mode(), pick = ps_pick_sticky(k, m);
    void *st = pick >= 0 && r ? r(ps_files[pick].path, bufc, samples) : NULL;
    ps_open_key = -1;                            /* Allegro's own al_fopen of our file just now */
    if (pick >= 0 && !st) lg("sounds: Allegro could not read %s; the game's own plays", ps_files[pick].path);
    if (!st) { ps_log_swap(k, -1, m); return NULL; }   /* known, and the game's own this time */
    ps_log_swap(k, pick, m);
    ps_played(st, pick, m);
    float g = ps_mode_gain(m);
    if (g != 1) {
        pthread_mutex_lock(&ps_vmu);
        ps_voice_t *e = ps_voice(st, 1);
        e->key = k; e->stream = 1; e->applied = g;
        pthread_mutex_unlock(&ps_vmu);
    }
    return st;
}
void *al_load_audio_stream(const char *path, size_t bufc, unsigned samples)
{
    static void *(*r)(const char *, size_t, unsigned); if (!r) r = gs_real("al_load_audio_stream");
    int k = ps_on && path ? ps_key_of_path(path) : -1;
    void *st = k >= 0 ? ps_stream_for(k, bufc, samples) : NULL;
    if (!st) { st = r(path, bufc, samples); cap_loaded(st, path, NULL); }     /* PAD-2489 */
    ps_open_key = -1;                            /* Allegro opened the game's file itself */
    return st;
}
static __thread char cap_opened[512];           /* PAD-2489: the file this thread opened last, and when */
static __thread long cap_opened_ms;
/* Godfather's way: the game opens the music file (al_fopen) and makes the stream from the open file, which
 * carries no path; the file this thread opened last says which music it is */
void *al_fopen(const char *path, const char *mode)
{
    static void *(*r)(const char *, const char *); if (!r) r = gs_real("al_fopen");
    void *fp = r ? r(path, mode) : NULL;
    if (fp && path) { snprintf(cap_opened, sizeof cap_opened, "%s", path); cap_opened_ms = ps_ms(); ps_mem_last = NULL; gf_opened(fp, NULL, 0); }
    if (fp && ps_on && path && !(ps_loading && pthread_equal(pthread_self(), ps_loader))) {
        snprintf(ps_open_last, sizeof ps_open_last, "%s", path);
        int k = ps_key_of_path(path);
        if (k >= 0) { ps_open_key = k; ps_open_ms = ps_ms(); }
    }
    return fp;
}
void *al_load_audio_stream_f(void *fp, const char *ident, size_t bufc, unsigned samples)
{
    static void *(*r)(void *, const char *, size_t, unsigned); if (!r) r = gs_real("al_load_audio_stream_f");
    static void (*cl)(void *); if (!cl) cl = gs_real("al_fclose");
    const char *opened = ps_ms() - cap_opened_ms < 2000 ? cap_opened : "";
    void *mem = ps_mem_last, *own;
    int k = ps_open_key >= 0 && ps_ms() - ps_open_ms < 2000 ? ps_open_key : -1;
    if (k < 0 && ps_on) k = ps_key_of_memory(ps_mem_last);      /* Godfather: the file read into its SoundEffect */
    ps_open_key = -1; ps_mem_last = NULL;
    if (k < 0 || !ps_on || !cl) {
        static int told;
        if (ps_on && told < 5) { told++; lg("sounds: a %s stream from an open file we cannot name (last opened: %s); the game's own plays", ident ? ident : "?", *ps_open_last ? ps_open_last : "none"); }
        own = r(fp, ident, bufc, samples);
        cap_loaded(own, mem ? NULL : opened, mem);
        return own;
    }
    void *st = ps_stream_for(k, bufc, samples);
    if (!st) { own = r(fp, ident, bufc, samples); cap_loaded(own, mem ? NULL : opened, mem); return own; }
    cl(fp);                                      /* a stream owns its file: the game's is not used */
    return st;
}
/* PAD-2489: a sample made the same two ways */
void *al_load_sample_f(void *fp, const char *ident)
{
    static void *(*r)(void *, const char *); if (!r) r = gs_real("al_load_sample_f");
    const char *opened = ps_ms() - cap_opened_ms < 2000 ? cap_opened : "";
    void *mem = ps_mem_last, *smp = r ? r(fp, ident) : NULL;
    cap_loaded(smp, mem ? NULL : opened, mem);
    ps_mem_last = NULL;
    return smp;
}

/* ---- video ------------------------------------------------------------------ */
typedef struct video {
    char path[700]; int loop;
    volatile int stop, pause, ended, failed;
    pthread_t th; int started;
    pthread_mutex_t mu;
    unsigned char *front, *back; int w, h; long seq, shown;
    void *bmp; long frames;
} video_t;

/* ---- the stage (API 5, PAD-1948) ---------------------------------------------
 * What a mode's code stages its screen with: layers (a video or a picture of the
 * mode folder each, at a place, with an opacity; 0 is drawn first), drawn over the
 * mode's own video and picture, and text lines over those.  The code asks (proc
 * thread, under mu); the frame pass (render thread) loads, plays, fades and draws. */
#define ST_LAYERS 12
#define ST_LINES 16                /* PAD-2029: 16 text lines (API 13); 8 before */
typedef struct {
    char file[160]; int how, swap;
    video_t *vid; void *bmp; int bw, bh;
    float at0[4], at1[4]; long at_t0; int at_ms;
    float op0, op1; long op_t0; int op_ms;
    /* PAD-1987: what the layer showed before its file changed, kept on the screen (as it was: its
     * place, its opacity) until the new video's first frame is ready, so nothing under it shows for
     * the frame or two the decoder takes */
    video_t *ovid; void *obmp; int obw, obh; long o_t0;
    float o_at[4], o_op; int o_saved;
} st_layer_t;
typedef struct {
    char text[96]; void *font; unsigned rgb;
    float at[4];
    float op0, op1; long op_t0; int op_ms;
    long long n0, n1; long n_t0; int n_ms, counting;
    int under;                  /* drawn under this layer and the ones above it (ST_LAYERS: over them all) */
} st_line_t;
typedef struct stage { st_layer_t ly[ST_LAYERS]; st_line_t ln[ST_LINES]; int panel_off; } stage_t;

static struct {
    int ok;
    int (*open_input)(void **, const char *, void *, void **);
    int (*find_info)(void *, void **);
    int (*best)(void *, int, int, int, const void **, int);
    void *(*alloc_ctx)(const void *);
    int (*par_to_ctx)(void *, const void *);
    int (*open2)(void *, const void *, void **);
    void *(*pkt_alloc)(void);
    void *(*frame_alloc)(void);
    int (*read_frame)(void *, void *);
    int (*send)(void *, const void *);
    int (*recv)(void *, void *);
    void (*pkt_unref)(void *);
    int (*seek)(void *, int, long long, int);
    void (*flush)(void *);
    void (*close_input)(void **);
    void (*free_ctx)(void **);
    void (*pkt_free)(void **);
    void (*frame_free)(void **);
    unsigned (*version)(void);
} av;

static void av_resolve(void)
{
    av.open_input = gs_real("avformat_open_input");    /* PAD-2135: past our hook */
    if (!av.open_input) av.open_input = sym("avformat_open_input");
    av.find_info = sym("avformat_find_stream_info");
    av.best = sym("av_find_best_stream"); av.alloc_ctx = sym("avcodec_alloc_context3");
    av.par_to_ctx = sym("avcodec_parameters_to_context"); av.open2 = sym("avcodec_open2");
    av.pkt_alloc = sym("av_packet_alloc"); av.frame_alloc = sym("av_frame_alloc");
    av.read_frame = sym("av_read_frame"); av.send = sym("avcodec_send_packet");
    av.recv = sym("avcodec_receive_frame"); av.pkt_unref = sym("av_packet_unref");
    av.seek = sym("av_seek_frame"); av.flush = sym("avcodec_flush_buffers");
    av.close_input = sym("avformat_close_input"); av.free_ctx = sym("avcodec_free_context");
    av.pkt_free = sym("av_packet_free"); av.frame_free = sym("av_frame_free"); av.version = sym("avformat_version");
    void **f = (void **)&av.open_input;
    av.ok = 1;
    for (unsigned i = 0; i < (sizeof av - offsetof(__typeof__(av), open_input)) / sizeof(void *); i++) if (!f[i]) av.ok = 0;
    unsigned v = av.version ? av.version() : 0;
    if (av.ok && (v >> 16 < 57 || v >> 16 > 60)) av.ok = 0;     /* the struct reads below are FFmpeg 3.4-6.x's */
    lg("video: the game's FFmpeg %s (libavformat %u.%u)", av.ok ? "ok" : "MISSING or unknown", v >> 16, (v >> 8) & 0xff);
}

/* FFmpeg 3.4-6.x structs, read by the few long-stable fields we need (no
 * FFmpeg headers in the build: the game's own libraries, found by name). */
#define AVF_NB_STREAMS 44
#define AVF_STREAMS    48
#define AVS_TIME_BASE  24
#define AVFR_W 104
#define AVFR_H 108
#define AVFR_FMT 116
#define AVFR_PTS 136
#define AVPKT_STREAM 36

/* The stream's AVCodecParameters: the pointer in the AVStream whose struct
 * says (video, this decoder's codec id, a plausible size). */
/* Is [p, p+n) mapped?  (mincore fails ENOMEM on an unmapped page; never faults.) */
static int mapped(const void *p, size_t n)
{
    uintptr_t a = (uintptr_t)p & ~(uintptr_t)4095, e = (uintptr_t)p + n;
    unsigned char v;
    for (; a < e; a += 4096) if (mincore((void *)a, 4096, &v)) return 0;
    return 1;
}
static const void *find_codecpar(const char *st, const void *dec)
{
    int id = *(const int *)((const char *)dec + 20);           /* AVCodec.id */
    /* FFmpeg 4.x (libavformat 58): AVStream.codecpar is at +208; look there
     * first, then anywhere in the struct - only through mapped pointers: the
     * struct also holds int64 fields (an unset pts is 0x8000000000000000). */
    for (int k = -1; k < 0x200 / 8; k++) {
        int off = k < 0 ? 208 : k * 8;
        const int *p = *(const int *const *)(st + off);
        if (!p || (uintptr_t)p < 0x10000 || ((uintptr_t)p & 7) || (uintptr_t)p >> 47 || !mapped(p, 64)) continue;
        if (p[0] == 0 && p[1] == id && p[14] > 0 && p[15] > 0 && p[14] <= 8192 && p[15] <= 8192) return p;
    }
    return NULL;
}

static inline unsigned char clamp8(int v) { return (unsigned char)(v < 0 ? 0 : v > 255 ? 255 : v); }

/* A decoded frame into premultiplied RGBA (R,G,B,A bytes), BT.601. */
static int frame_to_rgba(const char *fr, unsigned char *out, int w, int h)
{
    int fmt = *(const int *)(fr + AVFR_FMT);
    int sx, sy, full = 0, alpha = 0;
    switch (fmt) {
    case 0: sx = 1; sy = 1; break;              /* yuv420p */
    case 12: sx = 1; sy = 1; full = 1; break;   /* yuvj420p */
    case 4: sx = 1; sy = 0; break;              /* yuv422p */
    case 13: sx = 1; sy = 0; full = 1; break;   /* yuvj422p */
    case 5: sx = 0; sy = 0; break;              /* yuv444p */
    case 14: sx = 0; sy = 0; full = 1; break;   /* yuvj444p */
    case 33: sx = 1; sy = 1; alpha = 1; break;  /* yuva420p (VP8/VP9 with alpha) */
    default: return 0;
    }
    unsigned char *const *d = (unsigned char *const *)fr;
    const int *ls = (const int *)(fr + 64);
    for (int y = 0; y < h; y++) {
        const unsigned char *Y = d[0] + (long)y * ls[0], *U = d[1] + (long)(y >> sy) * ls[1],
                            *V = d[2] + (long)(y >> sy) * ls[2], *A = alpha ? d[3] + (long)y * ls[3] : NULL;
        unsigned char *o = out + (long)y * w * 4;
        for (int x = 0; x < w; x++, o += 4) {
            int c = Y[x], dd = U[x >> sx] - 128, e = V[x >> sx] - 128, r, g, b;
            if (full) { c <<= 8; r = (c + 359 * e) >> 8; g = (c - 88 * dd - 183 * e) >> 8; b = (c + 454 * dd) >> 8; }
            else { c = 298 * (c - 16) + 128; r = (c + 409 * e) >> 8; g = (c - 100 * dd - 208 * e) >> 8; b = (c + 516 * dd) >> 8; }
            int a = A ? A[x] : 255;
            o[0] = (unsigned char)(clamp8(r) * a / 255); o[1] = (unsigned char)(clamp8(g) * a / 255);
            o[2] = (unsigned char)(clamp8(b) * a / 255); o[3] = (unsigned char)a;
        }
    }
    return 1;
}

static void vsleep(video_t *v, long ms) { while (ms > 0 && !v->stop) { usleep(ms > 20 ? 20000 : (unsigned)ms * 1000); ms -= 20; } }

static void *video_worker(void *arg)
{
    video_t *v = arg;
    void *ic = NULL, *ctx = NULL, *pkt = NULL, *fr = NULL; const void *dec = NULL;
    int idx = -1, opened = 0;
    if (av.open_input(&ic, v->path, NULL, NULL) < 0 || !ic) { lg("video: cannot open %s", v->path); goto out; }
    if (av.find_info(ic, NULL) < 0) { lg("video: %s: no stream info", v->path); goto out; }
    idx = av.best(ic, 0 /* AVMEDIA_TYPE_VIDEO */, -1, -1, &dec, 0);
    if (idx < 0 || !dec || (unsigned)idx >= *(unsigned *)((char *)ic + AVF_NB_STREAMS)) { lg("video: %s has no video this FFmpeg decodes", v->path); goto out; }
    const char *st = (*(char *const *const *)((char *)ic + AVF_STREAMS))[idx];
    const void *par = find_codecpar(st, dec);
    {   /* A WebM's transparency: FFmpeg's own VP8/VP9 decoders drop it, its libvpx ones keep it
         * (the game's own see-through clips need them too).  Same codec id, so par still fits. */
        static const void *(*by_name)(const char *);
        if (!by_name) by_name = sym("avcodec_find_decoder_by_name");
        const char *dn = *(const char *const *)dec;
        const void *vpx = !by_name ? NULL : !strcmp(dn, "vp9") ? by_name("libvpx-vp9") : !strcmp(dn, "vp8") ? by_name("libvpx") : NULL;
        if (vpx) dec = vpx;
    }
    int tb_num = *(const int *)(st + AVS_TIME_BASE), tb_den = *(const int *)(st + AVS_TIME_BASE + 4);
    if (tb_num <= 0 || tb_den <= 0) { tb_num = 1; tb_den = 1000; }
    ctx = av.alloc_ctx(dec);
    if (!ctx || !par || av.par_to_ctx(ctx, par) < 0 || av.open2(ctx, dec, NULL) < 0) { lg("video: %s: decoder %s did not open", v->path, *(const char *const *)dec); goto out; }
    opened = 1;
    pkt = av.pkt_alloc(); fr = av.frame_alloc();
    lg("video: %s: %s %dx%d, time base %d/%d", v->path, *(const char *const *)dec, ((const int *)par)[14], ((const int *)par)[15], tb_num, tb_den);
    long t0 = now_ms(); long long first = -1;
    while (!v->stop) {
        if (v->pause) { usleep(20000); t0 += 20; continue; }
        int r = av.read_frame(ic, pkt);
        if (r < 0) {
            if (!v->loop) { v->ended = 1; lg("video: %s ended (%ld frames); its last frame stays", v->path, v->frames); break; }
            av.seek(ic, idx, 0, 1 /* AVSEEK_FLAG_BACKWARD */); av.flush(ctx);
            t0 = now_ms(); first = -1;
            continue;
        }
        if (*(int *)((char *)pkt + AVPKT_STREAM) != idx) { av.pkt_unref(pkt); continue; }
        av.send(ctx, pkt); av.pkt_unref(pkt);
        while (!v->stop && av.recv(ctx, fr) == 0) {
            int w = *(int *)((char *)fr + AVFR_W), h = *(int *)((char *)fr + AVFR_H);
            long long pts = *(long long *)((char *)fr + AVFR_PTS);
            if (pts == (long long)0x8000000000000000ULL) pts = first < 0 ? 0 : first + v->frames;
            if (first < 0) first = pts;
            long due = t0 + (long)((pts - first) * 1000LL * tb_num / tb_den);
            long late = now_ms() - due;
            if (late < 0) vsleep(v, -late);
            if (late > 250) continue;                          /* behind: drop it, keep the clock */
            if (w <= 0 || h <= 0 || w > 8192 || h > 8192) continue;
            if (!v->back || w != v->w || h != v->h) {
                pthread_mutex_lock(&v->mu);
                free(v->back); free(v->front);
                v->back = malloc((size_t)w * h * 4); v->front = calloc(1, (size_t)w * h * 4);
                v->w = w; v->h = h;
                pthread_mutex_unlock(&v->mu);
            }
            if (!frame_to_rgba(fr, v->back, w, h)) {
                if (!v->failed) lg("video: %s: pixel format %d is not one we draw (yuv420p, yuva420p...)", v->path, *(int *)((char *)fr + AVFR_FMT));
                v->failed = 1; continue;
            }
            pthread_mutex_lock(&v->mu);
            unsigned char *t = v->front; v->front = v->back; v->back = t; v->seq++;
            pthread_mutex_unlock(&v->mu);
            v->frames++;
        }
    }
out:
    if (fr) av.frame_free(&fr);
    if (pkt) av.pkt_free(&pkt);
    if (ctx) av.free_ctx(&ctx);
    if (ic) av.close_input(&ic);
    if (!opened) v->failed = 1;
    return NULL;
}

static video_t *video_open(const char *file, int loop)
{
    if (!*file || !av.ok) return NULL;
    video_t *v = calloc(1, sizeof *v);
    snprintf(v->path, sizeof v->path, "%s%s%s", *file == '/' ? "" : moddir, *file == '/' ? "" : "/", file);
    v->loop = loop;
    pthread_mutex_init(&v->mu, NULL);
    if (pthread_create(&v->th, NULL, video_worker, v) == 0) v->started = 1;
    return v;
}
static video_t *video_start(pm_t *m) { return video_open(m->vid_file, m->vid_loop); }

/* PAD-2492: the clip a mode plays once it has ended: one at a time, until it is over, VEND_MAX_MS, or another of our
 * modes starts.  Render thread. */
#define VEND_MAX_MS 30000
static struct { pm_t *m; video_t *v; long until; } vend;
static void video_stop(video_t *v);
static void vend_stop(const char *why)
{
    if (!vend.v) return;
    lg("\"%s\": the clip at its end is over (%s)", vend.m->name, why);
    video_stop(vend.v); vend.v = NULL; vend.m = NULL;
}
static void vend_start(pm_t *m)
{
    if (!*m->vend_file) return;
    vend_stop("another one starts");
    vend.v = video_open(m->vend_file, 0);
    if (!vend.v) return;
    vend.m = m; vend.until = now_ms() + VEND_MAX_MS;
    lg("\"%s\": the clip at its end plays (%s)", m->name, m->vend_file);
}

static void (*al_destroy_bitmap_)(void *);
static void video_stop(video_t *v)       /* render thread: the bitmap is a GL texture */
{
    if (!v) return;
    v->stop = 1;
    if (v->started) pthread_join(v->th, NULL);
    if (v->bmp && al_destroy_bitmap_) al_destroy_bitmap_(v->bmp);
    lg("video: %s stopped after %ld frame(s)", v->path, v->frames);
    free(v->front); free(v->back); pthread_mutex_destroy(&v->mu); free(v);
}

/* ---- the loader: once the game's own sounds are in ---------------------------- */

/* ---- PAD-2134: the sound options' files, once the game's sounds are in ------------------------------------
 * A game sound that Allegro loaded before we could see it (or by another call) is found by its name: the key's
 * file name, as se_<name>.  Each file a sample key plays is read as a sample; a stream key's files are opened
 * by path as the game opens the stream.  Shots and the attract flipper sounds are our own sounds, made like
 * a mode's. */
static pm_t ps_pm = { .file = "sounds.cfg" };
static void *ps_fse[PS_FILES];                   /* a shot's or attract sound's own sound, by file */
static void ps_media(int own)
{
    if (!ps_on) return;
    if (!own) {
        int found = 0, read = 0, unseen = 0;
        for (int k = 0; k < ps_nkeys; k++) {
            if (ps_keys[k].ngsmp || se_sample_off <= 0) continue;
            char stem[160], name[200];
            ps_stem(k, stem, sizeof stem);
            snprintf(name, sizeof name, "se_%s", stem);
            for (int i = 0; i < nses; i++)
                if (!strcasecmp(ses[i].name, name)) {
                    void *smp = *(void **)(ses[i].addr + (uintptr_t)se_sample_off);
                    if (smp) { ps_note_sample(k, smp, ps_data(smp)); found++; }
                    break;
                }
        }
        void *(*ld)(const char *) = gs_real("al_load_sample");
        ps_loader = pthread_self(); ps_loading = 1;
        for (int k = 0; k < ps_nkeys && ld; k++) {
            struct ps_key *e = &ps_keys[k];
            if (!e->ngsmp) { unseen++; continue; }
            int list[PS_MODES + 1 + PS_PICKS * (PS_MODES + 2) + PS_SONGS], n = 0;
            for (int m = 1; m <= PS_MODES; m++) { if (e->set[m] >= 0) list[n++] = e->set[m]; for (int j = 0; j < e->nmturn[m]; j++) list[n++] = e->mturn[m][j]; }
            for (int j = 0; j < e->nturn; j++) list[n++] = e->turn[j];
            if (e->song) for (int j = 0; j < ps_nsongs; j++) list[n++] = ps_songs[j];
            for (int j = 0; j < n; j++) {
                struct ps_file *f = &ps_files[list[j]];
                if (f->smp || f->bad) continue;
                f->smp = ld(f->path);
                if (f->smp) read++;
                else { f->bad = 1; lg("sounds: Allegro could not read %s (wav, ogg, flac or opus); the game's own plays", f->path); }
            }
        }
        ps_loading = 0;
        lg("sounds: %d file(s) ready for the game's sounds (%d found by name), %d game sound(s) not loaded yet or streamed",
           read, found, unseen);
        return;
    }
    if (!media_sound_ok) return;
    for (int i = 0; i < ps_nshots; i++) {
        int f = ps_shots[i].file;
        if (!ps_fse[f]) ps_fse[f] = make_own_sound(&ps_pm, ps_files[f].path, 5, "");
    }
    for (int i = 0; i < ps_nattract; i++) {
        int f = ps_attract[i];
        if (!ps_fse[f]) ps_fse[f] = make_own_sound(&ps_pm, ps_files[f].path, 5, "");
    }
}
/* the shots' switches, watched (before the wrapping) */
static void ps_install(void)
{
    for (int i = 0; i < ps_nshots; i++) ps_shots[i].widx = sw_index(ps_shots[i].sw);
}
/* a switch in a game: its shot sounds (the mode named on the line: only while that game mode runs) */
static void ps_shot(int si)
{
    for (int i = 0; i < ps_nshots; i++) {
        struct ps_shot *s = &ps_shots[i];
        if (s->widx != si || !ps_fse[s->file]) continue;
        if (*s->mode) {
            int on = 0, known = 0;
            for (int g = 0; g < ngm; g++)
                if (gmode_sym[g] && strcasestr(gmode_sym[g], s->mode)) { known = 1; if (gm_running(g)) on = 1; }
            if (!known && s->widx >= 0) { lg("sounds: no game mode %s in this game; the shot sound on %s never plays", s->mode, s->sw); s->widx = -2; }
            if (!on) continue;
        }
        if (ps_said < 400) { ps_said++; lg("sounds: shot %s -> %s", s->sw, ps_files[s->file].name); }
        play(ps_fse[s->file]);
    }
}
static void *media_load(void *arg)
{
    (void)arg;
    int want = 0;
    for (int i = 0; i < npm; i++) {
        want |= pms[i].own_snd[0] | pms[i].own_snd[1] | pms[i].own_snd[2] | pms[i].own_snd[3] | (*pms[i].music_file != 0) | (pms[i].nown != 0) | (pms[i].nbed != 0);
        for (int k = 0; k < pms[i].nat; k++) want |= pms[i].at[k].own;
        for (int k = 0; k < pms[i].nby; k++) want |= pms[i].by[k].own | (pms[i].by[k].which == 4);   /* PAD-2492 */
    }
    want |= vm_wants_music();
    want |= lsh_ptr() != NULL;                  /* PAD-2139: a light show finds its song among the game's se_ */
    want |= ps_on;                              /* PAD-2134: the music modes' files, the shots' and attract sounds */
    want |= ac_spoken;                          /* PAD-2138: the spoken scores' words */
    want |= nmj_on;                             /* PAD-2467: the players' names, spoken */
    want |= cap_wants_sounds();                 /* PAD-2489: a callout is known by its sound too */
    want |= jl_wants_sounds();                  /* PAD-2529: room lights know a jackpot by its sound */
    want |= at_wants_sounds();                  /* PAD-2836: the attract items' sounds */
    if (!want) return NULL;
    al_load_sample_ = sym("al_load_sample");
    se_csi = sym("_ZN11SoundEffect23create_sample_instancesEPKc");
    se_is_loaded = sym("_ZN11SoundEffect9is_loadedEv");
    se_is_playing = sym("_ZN11SoundEffect10is_playingEv");
    if (!se_is_loaded || !se_csi || !al_load_sample_) { lg("own sounds: the game's SoundEffect API is missing; off"); return NULL; }
    walk_dynsym(cb_ses);
    /* the game loads its sounds at power-up: wait until the count settles */
    int last = -1, same = 0;
    for (int t = 0; t < 360 && same < 4; t++) {
        int n = 0;
        for (int i = 0; i < nses; i++) if (*(uintptr_t *)ses[i].addr && se_is_loaded((void *)ses[i].addr)) n++;
        same = n == last && n > 0 ? same + 1 : 0; last = n;
        usleep(500000);
    }
    lg("own sounds: %d of the game's %d sounds loaded", last, nses);
    learn_se_layout();
    lsh_ses_ready = 1;                    /* PAD-2139: ses[] is whole */
    ps_media(0);                          /* PAD-2134: the files the game's sounds swap to */
    for (int i = 0; i < npm; i++) {              /* music = se_*: one of the game's own (PAD-1948) */
        pm_t *m = &pms[i];
        if (strncmp(m->music_file, "se_", 3) || !update_music_fn) continue;
        m->music = sym(m->music_file);
        lg("%s: music %s, %s", m->file, m->music_file, m->music ? "the game's own" : "NOT in this game");
    }
    if (!media_sound_ok) return NULL;
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        for (int s = 0; s < 4; s++) {
            if (!m->own_snd[s]) continue;
            void *o = make_own_sound(m, m->snd_names[s], m->sound_kind, m->sound_like);
            if (s == 0) m->snd_start = o; else if (s == 1) m->snd_shot = o; else if (s == 2) m->snd_end = o; else m->snd_complete = o;
        }
        if (*m->music_file && update_music_fn && !m->music) m->music = make_own_sound(m, m->music_file, 1, m->music_like);
        for (int k = 0; k < m->nat; k++)
            if (m->at[k].own) m->at[k].se = make_own_sound(m, m->at[k].name, m->sound_kind, m->sound_like);
        for (int k = 0; k < m->nby; k++)         /* PAD-2492 */
            if (m->by[k].own && (m->by[k].which < 4 || update_music_fn))
                m->by[k].se = m->by[k].which < 4 ? make_own_sound(m, m->by[k].name, m->sound_kind, m->sound_like)
                                                 : make_own_sound(m, m->by[k].name, 1, m->music_like);
        for (int k = 0; k < m->nown; k++) m->own[k].se = make_own_sound(m, m->own[k].name, m->sound_kind, m->sound_like);
        if (update_music_fn)                     /* PAD-2040: music_files, made as music */
            for (int k = 0; k < m->nbed; k++) m->bed[k].se = make_own_sound(m, m->bed[k].name, 1, m->music_like);
    }
    vm_make_sounds();                     /* PAD-1674 */
    ps_media(1);                          /* PAD-2134: shot and attract sounds */
    ac_media();                           /* PAD-2138 */
    nmj_media();                          /* PAD-2467 */
    at_make_sounds();                     /* PAD-2836: last, a whole clip's sound takes a while to read */
    return NULL;
}
static void *media_loader(void *arg) { media_load(arg); media_done = 1; return NULL; }

/* ---- pictures and video on the screen (render thread) ------------------------ */
static struct {
    int ok;
    void *(*load)(const char *);
    int (*bw)(void *), (*bh)(void *);
    void (*draw_scaled)(void *, float, float, float, float, float, float, float, float, int);
    void (*draw_tinted)(void *, ALLEGRO_COLOR, float, float, float, float, float, float, float, float, int);
    void *(*create)(int, int);
    void *(*lock)(void *, int, int);
    void (*unlock)(void *);
    int (*get_flags)(void);
    void (*set_flags)(int);
} al;

static void al_media_resolve(void)
{
    al.load = sym("al_load_bitmap"); al.bw = sym("al_get_bitmap_width"); al.bh = sym("al_get_bitmap_height");
    al.draw_scaled = sym("al_draw_scaled_bitmap"); al.create = sym("al_create_bitmap");
    al.draw_tinted = sym("al_draw_tinted_scaled_bitmap");
    al.lock = sym("al_lock_bitmap"); al.unlock = sym("al_unlock_bitmap");
    al.get_flags = sym("al_get_new_bitmap_flags"); al.set_flags = sym("al_set_new_bitmap_flags");
    al_destroy_bitmap_ = sym("al_destroy_bitmap");
    al.ok = al.load && al.bw && al.bh && al.draw_scaled && al.create && al.lock && al.unlock && al.get_flags
            && al.set_flags && al_destroy_bitmap_;
}

#define AL_VIDEO_BITMAP 0x400
#define AL_PIXEL_ABGR_8888_LE 25
#define AL_LOCK_WRITEONLY 2

static void load_pictures(void)
{
    static int done;
    if (done) return;
    done = 1;
    int any = 0;
    for (int i = 0; i < npm; i++) any |= *pms[i].pic_file || *pms[i].vid_file || *pms[i].vend_file || pms[i].nprog || *pms[i].code || *pms[i].ts_pic;   /* code: jm_video / jm_picture */
    if (!any && !*gtl.pic_file) return;
    al_media_resolve();
    if (!al.ok) { lg("screen: Allegro bitmap calls missing; pictures and video off"); return; }
    av_resolve();
    int fl = al.get_flags(); al.set_flags(AL_VIDEO_BITMAP);
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (!*m->pic_file) continue;
        char path[700];
        snprintf(path, sizeof path, "%s%s%s", *m->pic_file == '/' ? "" : moddir, *m->pic_file == '/' ? "" : "/", m->pic_file);
        m->pic_bmp = al.load(path);
        if (m->pic_bmp) { m->pic_w = al.bw(m->pic_bmp); m->pic_h = al.bh(m->pic_bmp); lg("%s: picture %s %dx%d", m->file, m->pic_file, m->pic_w, m->pic_h); }
        else { m->pic_failed = 1; lg("%s: Allegro could not read picture %s (png or jpg)", m->file, path); }
    }
    for (int i = 0; i < npm; i++) {               /* a score table's picture (PAD-1992) */
        pm_t *m = &pms[i];
        if (!*m->ts_pic || !m->ts_places) continue;
        char path[700];
        snprintf(path, sizeof path, "%s%s%s", *m->ts_pic == '/' ? "" : moddir, *m->ts_pic == '/' ? "" : "/", m->ts_pic);
        m->ts_bmp = al.load(path);
        if (m->ts_bmp) { m->ts_bw = al.bw(m->ts_bmp); m->ts_bh = al.bh(m->ts_bmp); }
        else lg("%s: score_table_picture: Allegro could not read picture %s", m->file, path);
    }
    for (int i = 0; i < npm; i++) {               /* a board's own picture, under its lines (PAD-1948) */
        pm_t *m = &pms[i];
        if (!*m->prog_pic || !m->nprog) continue;
        char path[700];
        snprintf(path, sizeof path, "%s%s%s", *m->prog_pic == '/' ? "" : moddir, *m->prog_pic == '/' ? "" : "/", m->prog_pic);
        m->prog_bmp = al.load(path);
        if (m->prog_bmp) { m->prog_bw = al.bw(m->prog_bmp); m->prog_bh = al.bh(m->prog_bmp); }
        else lg("%s: progress_picture: Allegro could not read picture %s", m->file, path);
    }
    for (int i = 0; i < npm; i++)                 /* progress boards (PAD-1512) */
        for (int k = 0; k < pms[i].nprog; k++) {
            pm_t *m = &pms[i];
            for (int u = 0; u < 2; u++) {
                const char *f = u ? m->prog[k].unlit : m->prog[k].lit;
                if (!*f) continue;
                char path[700];
                snprintf(path, sizeof path, "%s%s%s", *f == '/' ? "" : moddir, *f == '/' ? "" : "/", f);
                void *b = al.load(path);
                if (!b) { lg("%s: progress %s: Allegro could not read picture %s", m->file, m->prog[k].mode, path); continue; }
                if (u) { m->prog[k].bu = b; m->prog[k].wu = al.bw(b); m->prog[k].hu = al.bh(b); }
                else { m->prog[k].bl = b; m->prog[k].wl = al.bw(b); m->prog[k].hl = al.bh(b); }
            }
        }
    if (*gtl.pic_file) {                          /* the game type menu's picture (PAD-1512) */
        char path[700];
        snprintf(path, sizeof path, "%s%s%s", *gtl.pic_file == '/' ? "" : moddir, *gtl.pic_file == '/' ? "" : "/", gtl.pic_file);
        gtl.pic_bmp = al.load(path);
        if (gtl.pic_bmp) { gtl.pic_w = al.bw(gtl.pic_bmp); gtl.pic_h = al.bh(gtl.pic_bmp); lg("game type menu: picture %s %dx%d", gtl.pic_file, gtl.pic_w, gtl.pic_h); }
        else lg("title.cfg: game_type_picture: Allegro could not read %s (png or jpg)", path);
    }
    al.set_flags(fl);
}

/* Fitted into the box (percent of the screen), aspect kept, centred. */
static void draw_fit(void *bmp, int bw, int bh, const float *at, float W, float H)
{
    float x = at[0] * W / 100, y = at[1] * H / 100, w = at[2] * W / 100, h = at[3] * H / 100;
    float s = w / bw < h / bh ? w / bw : h / bh, dw = bw * s, dh = bh * s;
    al.draw_scaled(bmp, 0, 0, (float)bw, (float)bh, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh, 0);
}

/* The newest decoded frame into the video's texture (render thread). */
static void video_upload(video_t *v)
{
        if (v->seq != v->shown) {
            pthread_mutex_lock(&v->mu);
            if (v->bmp && (al.bw(v->bmp) != v->w || al.bh(v->bmp) != v->h)) { al_destroy_bitmap_(v->bmp); v->bmp = NULL; }
            if (!v->bmp) { int fl = al.get_flags(); al.set_flags(AL_VIDEO_BITMAP); v->bmp = al.create(v->w, v->h); al.set_flags(fl); }
            if (v->bmp) {
                struct { void *data; int format, pitch, pixel_size; } *lr = al.lock(v->bmp, AL_PIXEL_ABGR_8888_LE, AL_LOCK_WRITEONLY);
                if (lr) {
                    for (int y = 0; y < v->h; y++) memcpy((char *)lr->data + (long)y * lr->pitch, v->front + (long)y * v->w * 4, (size_t)v->w * 4);
                    al.unlock(v->bmp);
                }
            }
            v->shown = v->seq;
            pthread_mutex_unlock(&v->mu);
        }
}

static void draw_media(pm_t *m, float W, float H)
{
    if (!al.ok) return;
    video_t *v = m->vid;
    if (v && v->seq) {
        video_upload(v);
        if (v->bmp) draw_fit(v->bmp, v->w, v->h, m->vid_at, W, H);
    }
    if (m->pic_bmp) draw_fit(m->pic_bmp, m->pic_w, m->pic_h, m->pic_at, W, H);
}

/* ---- lamps ----------------------------------------------------------------- */
static void *our_lb;
static lamp_set_t lamp_set;
static lamp_tr_t lamp_tr;
static uintptr_t lamp_vts[8]; static int nlvt;
/* A lamp group (ls_*) is a LampString, not a Lamp: Lamp::set on one writes
 * through a Lamp's layout and lit nothing (PAD-1350, Wonka: lp_gobstopper +
 * ls_golden_tickets stayed dark for the whole mode, lp_gobstopper alone
 * blinked).  A LampString has its own on()/transparent() of the same shape. */
static lamp_set_t ls_on;
static lamp_tr_t ls_tr;
static uintptr_t ls_vt;
static int is_string(void *o) { return ls_vt && *(uintptr_t *)o == ls_vt; }
static void lamp_put(void *o, unsigned r, unsigned g, unsigned b)
{
    if (is_string(o)) ls_on(o, our_lb, r, g, b, 255);
    else lamp_set(o, our_lb, r, g, b, 255);
}
static void lamp_give_back(void *o)
{
    if (is_string(o)) ls_tr(o, our_lb);
    else lamp_tr(o, our_lb);
}

static int lamp_like(void *o)
{
    uintptr_t w = *(uintptr_t *)o;
    for (int i = 0; i < nlvt; i++) if (w == lamp_vts[i]) return 1;
    return 0;
}

static void our_lb_render(void *lb) { (void)lb; }

static int v_is(void *o, const char *vtable)
{
    void *v = sym(vtable);
    return v && *(uintptr_t *)o == (uintptr_t)v + 16;
}

/* LampBuffer::render_all skips a layer whose public `active` bool is false;
 * the game sets that member inline, so no exported call does it.  Its offset
 * is read off render_all's own (decrypted by the time we run) first
 * `cmpb $0x0,disp8(%reg)` - GnR: 80 7d 2c 00, +0x2c. */
static int lb_active_off = -1;
static void find_lb_active(void)
{
    const unsigned char *c = sym("_ZN10LampBuffer10render_allEv");
    if (c)
        for (int i = 0; i < 0x200; i++)
            if (c[i] == 0x80 && c[i + 1] >= 0x78 && c[i + 1] <= 0x7f && c[i + 1] != 0x7c && c[i + 3] == 0x00
                && c[i + 2] >= 0x20 && c[i + 2] < 0x80) { lb_active_off = c[i + 2]; break; }
    if (lb_active_off < 0) { lb_active_off = 0x2c; lg("lamps: render_all pattern not found; active flag assumed at +0x2c"); }
    else lg("lamps: a LampBuffer is composited while its byte +%#x is set (read off render_all)", lb_active_off);
}
static void lb_activate(int on)
{
    if (our_lb && lb_active_off > 0) *((volatile unsigned char *)our_lb + lb_active_off) = (unsigned char)(on != 0);
}

static void build_lamp_buffer(void)
{
    lb_ctor_t ctor = (lb_ctor_t)sym("_ZN10LampBufferC1EiPFvPS_EPKc9lb_flag_t");
    lamp_set = (lamp_set_t)sym("_ZN4Lamp3setER10LampBufferhhhh");
    lamp_tr = (lamp_tr_t)sym("_ZN4Lamp11transparentER10LampBuffer");
    const char *vts[] = { "_ZTV4Lamp", "_ZTV10LampString", "_ZTV14MultiLEDInsert", "_ZTV5Light" };
    for (unsigned i = 0; i < sizeof vts / sizeof *vts; i++) { void *v = sym(vts[i]); if (v) lamp_vts[nlvt++] = (uintptr_t)v + 16; }
    if (!ctor || !lamp_set || !lamp_tr) { lg("lamps: LampBuffer/Lamp API missing; modes run without lamps"); return; }
    ls_on = (lamp_set_t)sym("_ZN10LampString2onER10LampBufferhhhh");
    ls_tr = (lamp_tr_t)sym("_ZN10LampString11transparentER10LampBuffer");
    { void *v = sym("_ZTV10LampString"); ls_vt = (v && ls_on && ls_tr) ? (uintptr_t)v + 16 : 0; }
    /* Above the game's mode layers (GnR: ~0x400-0x4ff), below its award,
     * Bluetooth and flasher layers (1e9+). */
    int prio = 0x7fff;
    our_lb = calloc(1, 0x200);
    ctor(our_lb, prio, our_lb_render, "pad_custom_modes", 0);
    find_lb_active();
    lg("lamps: our LampBuffer %p at priority %#x", our_lb, prio);
    for (int i = 0; i < npm; i++)
        for (int l = 0; l < pms[i].nlamp; l++)
            if (!lamp_like(pms[i].lamp[l])
                || (!ls_vt && v_is(pms[i].lamp[l], "_ZTV10LampString"))) {
                lg("%s: lamp #%d is not a Lamp object (or a lamp group this game cannot set); dropped",
                   pms[i].file, l);
                pms[i].lamp[l] = pms[i].lamp[--pms[i].nlamp]; l--;
            } else if (is_string(pms[i].lamp[l]))
                lg("%s: lamp #%d is a lamp group", pms[i].file, l);
    for (int i = 0; i < npm; i++) {              /* PAD-2493: the shots' lamps the same way; one in both groups is the shots' */
        pm_t *m = &pms[i];
        for (int l = 0; l < m->nsl; l++)
            if (!lamp_like(m->sl[l]) || (!ls_vt && v_is(m->sl[l], "_ZTV10LampString"))) {
                lg("%s: light_shots lamp #%d is not a Lamp object; dropped", m->file, l);
                m->sl[l] = m->sl[--m->nsl]; l--;
            } else
                for (int k = 0; k < m->nlamp; k++) if (m->lamp[k] == m->sl[l]) { m->lamp[k] = m->lamp[--m->nlamp]; k--; }
    }
}

/* ---- smooth lamps and strips (API 7, PAD-1973) ------------------------------
 * The runtime puts every lamp of a mode on every proc tick (~125 a second), so
 * a fade or an effect run here is as smooth as the game's own light shows,
 * whatever rate the mode's tick() runs at. */
static unsigned rgb_mix(unsigned a, unsigned b, int k)          /* k 0..1024: a -> b */
{
    if (k <= 0) return a;
    if (k >= 1024) return b;
    unsigned o = 0;
    for (int sh = 0; sh <= 16; sh += 8) {
        int x = (a >> sh) & 0xff, y = (b >> sh) & 0xff;
        o |= (unsigned)(x + (y - x) * k / 1024) << sh;
    }
    return o;
}
static unsigned code_lamp_now(const struct code_lamp *c, long t)
{
    if (c->fade_ms <= 0 || t - c->t0 >= c->fade_ms) return c->rgb;
    return rgb_mix(c->from, c->rgb, (int)((t - c->t0) * 1024 / c->fade_ms));
}

/* A Lamp's LED channel (LampBuffer::render_all reads it at +0x48).  The game
 * sets it when the lamp is fitted on this machine; a lamp of another model
 * (Godfather's Collector's Edition topper on a Limited Edition) keeps 0. */
#define LAMP_CHANNEL_OFF 0x48
static int lamp_fitted(void *o)
{
    void *v = sym("_ZTV4Lamp");
    if (!o) return 0;
    if (v && *(uintptr_t *)o == (uintptr_t)v + 16)
        return *(volatile unsigned *)((char *)o + LAMP_CHANNEL_OFF) != 0;
    return 1;                                   /* a group, an insert: the game decides */
}

static unsigned fx_rand(void)
{
    static unsigned x = 2463534242u;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    return x;
}

/* One lamp of a strip at time t, before any cross-fade. */
static unsigned strip_lamp(struct strip *s, int i, long t)
{
    long el = t - s->t0, per = s->ms > 0 ? s->ms : 1000;
    int n = s->n, size = s->size > 0 ? s->size : 1;
    switch (s->fx) {
    case 0: return 0;                                                /* JM_FX_DARK */
    case 1: return s->c1;                                            /* JM_FX_FILL */
    case 2: {                                                        /* JM_FX_CHASE */
        long head = (el % per) * (n + size) / per;                   /* runs off the end before it comes round */
        long d = head - i;
        if (d < 0 || d >= size) return s->c2;
        return rgb_mix(s->c1, s->c2, (int)(d * 1024 / size));       /* bright head, tail fading out */
    }
    case 3: {                                                        /* JM_FX_WAVE */
        long ph = ((el % per) * 1024 / per + (long)i * 1024 / size) % 1024;   /* 0..1023 along one wave */
        long k = ph < 512 ? ph * 2 : (1023 - ph) * 2;                /* triangle: smooth enough at 8 bits */
        k = k * k / 1024;                                            /* eased */
        return rgb_mix(s->c2, s->c1, (int)k);
    }
    case 4: case 5: {                                                /* JM_FX_RISE, JM_FX_DRAIN */
        long lit = el >= per ? (long)n * 1024 : el * n * 1024 / per; /* lamps lit so far, x1024 */
        long me = (long)(s->fx == 4 ? i : n - 1 - i) * 1024;
        int k = lit >= me + 1024 ? 1024 : lit <= me ? 0 : (int)(lit - me);
        return s->fx == 4 ? rgb_mix(s->c2, s->c1, k) : rgb_mix(s->c1, s->c2, k);
    }
    case 6: {                                                        /* JM_FX_BREATHE */
        long ph = el % per;
        long k = ph < per / 2 ? ph * 2048 / per : (per - ph) * 2048 / per;
        k = k * k / 1024;
        return rgb_mix(s->c2, s->c1, (int)k);
    }
    case 7: {                                                        /* JM_FX_SPARKLE */
        if (t - s->spark_at[i] >= per && (int)(fx_rand() % 1000) < size * 1000 / (n ? n : 1) / 4) {
            s->spark_at[i] = t;
        }
        long a = t - s->spark_at[i];
        if (a >= per) return s->c1;
        return rgb_mix(s->c2, s->c1, (int)(a * 1024 / per));        /* flash, fading back */
    }
    case 8: {                                                        /* JM_FX_BANDS */
        long pos = ((long)i * 1024 + (el % per) * 2 * size * 1024 / per) % (2048L * size);
        long edge = pos % (1024L * size);
        int on = pos < 1024L * size;
        long k = edge < 1024 ? 1024 - edge : 0;                      /* soft leading edge, one lamp wide */
        return on ? rgb_mix(s->c1, s->c2, (int)k) : rgb_mix(s->c2, s->c1, (int)k);
    }
    }
    return s->c1;
}

static int strip_trace = -1;
static void strips_show(pm_t *m, long t)
{
    if (!m->st) return;
    if (strip_trace < 0) strip_trace = getenv("JJP_MODS_TRACE_LAMPS") != NULL;
    for (int k = 0; k < MAX_STRIPS; k++) {
        struct strip *s = &m->st[k];
        if (!s->n) continue;
        int changed = 0;
        for (int i = 0; i < s->n; i++) {
            unsigned c = m->paused ? 0 : strip_lamp(s, i, t);
            if (!m->paused && s->xf_ms > 0 && t - s->t0 < s->xf_ms)
                c = rgb_mix(s->snap[i], c, (int)((t - s->t0) * 1024 / s->xf_ms));
            if (c != s->shown[i]) changed = 1;
            s->shown[i] = c;
            lamp_put(s->o[i], (c >> 16) & 0xff, (c >> 8) & 0xff, c & 0xff);
        }
        s->updates += changed;
        if (t - s->counted_at >= 1000) {
            if (strip_trace && s->updates)
                lg("\"%s\" strip %d (%s): %u updates in the last second", m->name, k, s->what, s->updates);
            s->updates = 0; s->counted_at = t;
        }
    }
}

static void strips_release(pm_t *m)
{
    if (!m->st) return;
    for (int k = 0; k < MAX_STRIPS; k++) {
        for (int i = 0; i < m->st[k].n; i++) lamp_give_back(m->st[k].o[i]);
        m->st[k].n = 0;
    }
}

/* ---- a drawn light show (API 19, PAD-2369) -----------------------------------
 * Spike 2's patterns (blkshow.h) over the lamps by where they sit on the playfield.  A Lamp says where it is itself:
 * x and y in inches at +0x08 and +0x0c, x from the left edge, y from the flippers' end (DrawnLamps).  Lamps off the
 * playfield (the cabinet's, the topper's, an RGB lamp nobody placed: 0,0) are not in a show. */
#define DRAWN_MAX 2048
#define LAMP_X_OFF 0x08
#define LAMP_Y_OFF 0x0c
#define PF_W_IN 20.1f
#define PF_H_IN 46.0f
static struct { void *o; short x, y; char gi; } *drawn;       /* x 0-300, y 0-600 (0: the backbox end) */
static int ndrawn = -1;
static int gi_name(const char *n)                              /* "lp_gi_jets_1": gi a word of its own */
{
    for (const char *p = n; (p = strstr(p, "gi")); p += 2)
        if ((p == n || p[-1] == '_') && (!p[2] || p[2] == '_' || (p[2] >= '0' && p[2] <= '9'))) return 1;
    return 0;
}
static void cb_drawn(const char *name, uintptr_t addr, size_t size)
{
    static uintptr_t vt;
    if (!vt) { void *v = sym("_ZTV4Lamp"); vt = v ? (uintptr_t)v + 16 : 1; }
    if (size < LAMP_CHANNEL_OFF + 4 || ndrawn >= DRAWN_MAX || (addr & 7) || *(uintptr_t *)addr != vt || !lamp_fitted((void *)addr)) return;
    float x = *(float *)(addr + LAMP_X_OFF), y = *(float *)(addr + LAMP_Y_OFF);
    if (!(x >= 0 && x <= PF_W_IN + 1 && y >= 0 && y <= PF_H_IN + 1) || (x == 0 && y == 0)) return;
    for (int i = 0; i < ndrawn; i++) if (drawn[i].o == (void *)addr) return;
    drawn[ndrawn].o = (void *)addr;
    drawn[ndrawn].x = (short)(x * 300 / PF_W_IN);
    drawn[ndrawn].y = (short)(y * 600 / PF_H_IN);
    drawn[ndrawn].gi = (char)gi_name(name);
    ndrawn++;
}
static void drawn_find(void)
{
    if (ndrawn >= 0) return;
    ndrawn = 0;
    if (!(drawn = calloc(DRAWN_MAX, sizeof *drawn))) return;
    walk_dynsym(cb_drawn);
    int gi = 0, x0 = 999, x1 = -1, y0 = 999, y1 = -1;
    for (int i = 0; i < ndrawn; i++) {
        gi += drawn[i].gi;
        if (drawn[i].x < x0) x0 = drawn[i].x;
        if (drawn[i].x > x1) x1 = drawn[i].x;
        if (drawn[i].y < y0) y0 = drawn[i].y;
        if (drawn[i].y > y1) y1 = drawn[i].y;
    }
    lg("drawn shows: %d lamps have a place on the playfield (%d of them general lighting), x %d-%d, y %d-%d", ndrawn, gi, x0, x1, y0, y1);
}
static void drawn_stop(pm_t *m, const char *why)
{
    if (!m->dr.run.on) return;
    m->dr.run.on = 0;
    if (our_lb) for (int i = 0; i < ndrawn; i++) if (!drawn[i].gi || m->dr.gi_ours) lamp_give_back(drawn[i].o);
    m->dr.gi_ours = 0;
    lg("\"%s\": drawn light show over (%s), %.0f ms", m->name, why, now_ms() - m->dr.run.t0 * 1000.0);
}
/* painted before the mode's own lamps and strips, so a lamp a block lights stays the block's */
static void drawn_show(pm_t *m, long now)
{
    unsigned t = 0;
    if (!m->dr.run.on) return;
    if (!bs_tick(&m->dr.run, m->dr.steps, m->dr.n, now / 1000.0, &t)) { drawn_stop(m, "its last step"); return; }
    const bs_step_t *st = &m->dr.steps[m->dr.run.step];
    int lit = bs_gi_lit(st, t);
    for (int i = 0; i < ndrawn; i++) {
        if (drawn[i].gi) {
            if (st->gi != BS_GI_KEEP) lamp_put(drawn[i].o, lit ? 255 : 0, lit ? 255 : 0, lit ? 255 : 0);
            else if (m->dr.gi_ours) lamp_give_back(drawn[i].o);
            continue;
        }
        uint32_t c = bs_now(&m->dr.run, m->dr.steps, drawn[i].x, drawn[i].y, i, t);
        lamp_put(drawn[i].o, (c >> 16) & 0xff, (c >> 8) & 0xff, c & 0xff);
    }
    m->dr.gi_ours = st->gi != BS_GI_KEEP;
    static int trace = -1; static long last;             /* proof runs: what it put, five times a second */
    if (trace < 0) trace = getenv("JJP_MODS_TRACE_LAMPS") != NULL;
    if (trace && now - last >= 200) {
        long sum[3] = { 0, 0, 0 }; int on = 0;
        for (int i = 0; i < ndrawn; i++) if (!drawn[i].gi) {
            uint32_t c = bs_now(&m->dr.run, m->dr.steps, drawn[i].x, drawn[i].y, i, t);
            if (c) { on++; sum[0] += drawn[i].x; sum[1] += drawn[i].y; }
        }
        last = now;
        lg("\"%s\" show step %d t %u: %d lit, middle %ld,%ld", m->name, m->dr.run.step, t, on, on ? sum[0] / on : 0, on ? sum[1] / on : 0);
    }
}
/* the mode is over: a show that runs on and on finishes the pass it is in */
static void drawn_mode_over(pm_t *m)
{
    if (m->dr.run.on && m->dr.run.forever) { m->dr.run.forever = 0; m->dr.run.left = 1; }
}

static void (*upd_soon)(void);
/* PAD-2493: light_shots - the lamps of the shots that score, in their own colour and pattern (4 a second) */
static void shots_paint(pm_t *m, long t)
{
    if (!m->nsl) return;
    unsigned r = (m->sl_rgb >> 16) & 0xff, g = (m->sl_rgb >> 8) & 0xff, b = m->sl_rgb & 0xff, lv = 255;
    int chase = -1;
    if (m->sl_pat == LP_BLINK) lv = ((t / 125) & 1) == 0 ? 255 : 0;
    else if (m->sl_pat == LP_PULSE) { long ph = t % 250; lv = (unsigned)(ph < 125 ? ph * 510 / 250 : (250 - ph) * 510 / 250); if (lv > 255) lv = 255; }
    else if (m->sl_pat == LP_CHASE) chase = (int)((t / 250) % m->nsl);
    for (int l = 0; l < m->nsl; l++) {
        unsigned v = chase >= 0 ? (l == chase ? 255 : 0) : lv;
        lamp_put(m->sl[l], r * v / 255, g * v / 255, b * v / 255);
    }
    static int trace = -1; static long last;
    if (trace < 0) trace = getenv("JJP_MODS_TRACE_LAMPS") != NULL;
    if (trace && t - last >= 150) {
        last = t;
        lg("\"%s\" shot lamps: %d in #%06x, %s %d", m->name, m->nsl, m->sl_rgb, chase >= 0 ? "chase lit" : "level", chase >= 0 ? chase : (int)lv);
    }
}
static void lamps_show(pm_t *m, int on)
{
    if (!our_lb) return;
    lb_activate(1);
    drawn_show(m, now_ms());                /* PAD-2369: under all the rest */
    unsigned r = (m->lamp_rgb >> 16) & 0xff, g = (m->lamp_rgb >> 8) & 0xff, b = m->lamp_rgb & 0xff;
    for (int l = 0; l < m->nlamp; l++) {
        if (on) lamp_put(m->lamp[l], r, g, b);
        else lamp_put(m->lamp[l], 0, 0, 0);
    }
    long t = now_ms();
    shots_paint(m, t);
    for (int l = 0; l < m->ncl; l++) {     /* the lamps its code lit (PAD-1384), each at its own rate */
        unsigned c = code_lamp_now(&m->cl[l], t);
        long half = m->cl[l].blink > 0 ? 500L / m->cl[l].blink : 0;
        int lit = !m->paused && (half == 0 || ((t / (half ? half : 1)) & 1) == 0);
        lamp_put(m->cl[l].o, lit ? (c >> 16) & 0xff : 0, lit ? (c >> 8) & 0xff : 0, lit ? c & 0xff : 0);
    }
    strips_show(m, t);
}

/* The mode's lamps in its lamp_pattern (PAD-1508), by the clock: lamp_blink is the rate
 * (flashes, pulses or chase steps a second).  solid: on; blink: on and off; pulse: the
 * colour rising and falling; chase: one lamp at a time, in the order of the lamps line. */
static int lamp_trace = -1;                     /* JJP_MODS_TRACE_LAMPS=1: proof runs log what a pattern put */
static void trace_lamps(pm_t *m, const char *what, int v)
{
    static long last;
    if (lamp_trace < 0) lamp_trace = getenv("JJP_MODS_TRACE_LAMPS") != NULL;
    if (!lamp_trace || now_ms() - last < 150) return;
    last = now_ms();
    lg("\"%s\" lamps %s %d", m->name, what, v);
}
static void lamps_pattern(pm_t *m)
{
    int rate = m->lamp_blink > 0 ? m->lamp_blink : 4, pat = m->lamp_pattern;
    if (pat == LP_AUTO) pat = m->lamp_blink > 0 ? LP_BLINK : LP_SOLID;
    long t = now_ms();
    if (pat == LP_SOLID || !our_lb) { lamps_show(m, 1); return; }
    if (pat == LP_BLINK) { lamps_show(m, ((t / (500L / rate)) & 1) == 0); return; }
    lamps_show(m, 1);                           /* its code's lamps, and the lamp layer on */
    unsigned r = (m->lamp_rgb >> 16) & 0xff, g = (m->lamp_rgb >> 8) & 0xff, b = m->lamp_rgb & 0xff;
    if (pat == LP_PULSE) {
        long per = 1000L / rate, ph = t % per;
        unsigned lv = (unsigned)(ph < per / 2 ? ph * 510 / per : (per - ph) * 510 / per);   /* 0..255..0 */
        if (lv > 255) lv = 255;
        for (int l = 0; l < m->nlamp; l++) lamp_put(m->lamp[l], r * lv / 255, g * lv / 255, b * lv / 255);
        trace_lamps(m, "pulse level", (int)lv);
        return;
    }
    int on = m->nlamp ? (int)((t / (1000L / rate)) % m->nlamp) : 0;   /* chase */
    for (int l = 0; l < m->nlamp; l++) lamp_put(m->lamp[l], l == on ? r : 0, l == on ? g : 0, l == on ? b : 0);
    trace_lamps(m, "chase lit", on);
}

static void lamps_release(pm_t *m)
{
    if (!our_lb) return;
    for (int l = 0; l < m->nlamp; l++) lamp_give_back(m->lamp[l]);
    for (int l = 0; l < m->nsl; l++) lamp_give_back(m->sl[l]);
    for (int l = 0; l < m->ncl; l++) lamp_give_back(m->cl[l].o);
    m->ncl = 0;
    strips_release(m);
    if (!m->dr.run.on) lb_activate(0);      /* PAD-2369: a drawn show finishes its pass (code14_frame paints it) */
}

/* ---- balls (PAD-1353) -------------------------------------------------------
 * The engine keeps ONE ball saver (proc 0x191 on Wonka 03.03): "keep N balls
 * in play for T hundredths of a second".  mb_request_balls_into_play(N, T)
 * starts it or raises either; while it runs it serves balls until N are in
 * play and serves back any that drain.  Read off the decrypted code: the game's
 * own ball save is mb_request(balls in play now, s * 100) and its add-a-ball
 * mb_add_balls_into_play(n, n * 200).  So a mode's multiball, add-a-ball and
 * ball save are those calls - engine code, the same on every title. */
static void (*mb_request)(int, int), (*mb_add)(int, int), (*mb_kill_saver)(void);
static int (*saver_running)(void), (*saver_time)(void), (*balls_known)(void);
static void (*pf_force_valid)(void);          /* PAD-2437: the playfield taken as valid (see drain_begin) */
static int pf_forcing;                        /* ... by us: no mode's start */
static int in_game(void);

static int ball_api(void) { return mb_request && mb_add && balls_in_play; }

/* Right after a request of ours: the saver's own clock, which only counts down
 * (in the game's time, not the wall's: the hidden rig runs slow) unless someone
 * asks again.  A request that did not raise it (the game's ran longer) is not ours. */
static void saver_note(pm_t *m, int before)
{
    int t = saver_time && saver_running && saver_running() ? saver_time() : 0;
    if (t > before) { m->saver_ours = 1; m->saver_cs = t; }
}
static int saver_now(void) { return saver_time && saver_running && saver_running() ? saver_time() : 0; }

static void mb_kicks_mark(void);
static void mb_check(pm_t *m);
static void mbw_start(pm_t *m), mbw_tick(void);   /* PAD-2070: the multiball watched */
static void mbw_stop(const char *why);
static void bsv_tick(void), bsv_saved(void), bsv_press(int si);   /* PAD-2743: jjp_ballsave.c */
static int bsv_kick(void *self), bsv_running(void), bsv_waiting(void);
static void drain_tick(void);
static long drain_at;                         /* PAD-2437: when the balls of an ended challenge or practice began to drain */
static void award_sync(void), ex_sync(void);
static int drain_no(const char *name, const char *what)
{
    if (!ch_draining) return 0;
    lg("\"%s\": %s refused: the balls drain, no ball comes back into play", name, what);
    return 1;
}
/* mu held, on the proc thread: the player's play is over.  Every ball goes to the drain and none comes back: no
 * ball save (mb_kill_ballsaver drops the balls it still owed too), no launch, no ball search for a while.  The engine
 * ends a ball only once the playfield is valid (enough switches hit since its launch; until then a drained ball is
 * served again, or with no saver nothing happens at all), so a challenge over before that is made valid here: does
 * nothing when it already is */
static void drain_begin(const char *who)
{
    ch_draining = 1; drain_at = now_ms();
    snprintf(drain_pm.name, sizeof drain_pm.name, "%s", who);
    fg_sync();
    award_sync();                                    /* the game's awards shut first: its hooks run in the next line */
    ex_sync();
    if (pf_force_valid) { pf_forcing = 1; pf_force_valid(); pf_forcing = 0; }   /* may start the game's own ball save */
    if (mb_kill_saver) mb_kill_saver();
    mbw_stop("the balls drain");
}
static void ch_tick(void);                    /* PAD-2070: a challenge ball shows no balls left */

static void serve_multiball(pm_t *m, const char *why)
{
    if (drain_no(m->name, "MULTIBALL")) return;
    if (!ball_api()) { lg("\"%s\": MULTIBALL refused: this game exports no ball saver to ask", m->name); return; }
    int bip = balls_in_play(), known = balls_known ? balls_known() : -1, before = saver_now();
    mb_kicks_mark();
    mb_request(m->mb_balls, m->mb_save * 100);
    m->mb_served = 1; m->mb_checked = 0; m->mb_served_at = now_ms(); m->one_ball_since = 0; m->one_ball_logged = 0;
    saver_note(m, before);
    mbw_start(m);
    lg("\"%s\" MULTIBALL on %s: %d ball(s) in play asked for (%d in play, %d accounted for), ball save %d s",
       m->name, why, m->mb_balls, bip, known, m->mb_save);
}

static void add_a_ball(pm_t *m, const char *sw)
{
    if (drain_no(m->name, "ADD A BALL")) return;
    if (!ball_api()) { lg("\"%s\": ADD A BALL refused: this game exports no ball saver to ask", m->name); return; }
    if (m->adds >= m->add_max) { lg("\"%s\" add a ball on %s: already %d this run", m->name, sw, m->adds); return; }
    int save = m->mb_save > 2 ? m->mb_save : 2;      /* the game's own add-a-ball saves for 2 s */
    int bip = balls_in_play(), before = saver_now();
    mb_add(1, save * 100);
    m->adds++;
    saver_note(m, before);
    mbw_start(m);
    lg("\"%s\" ADD A BALL on %s (%d of %d): %d in play, ball save %d s", m->name, sw, m->adds, m->add_max, bip, save);
}

static void ball_save_start(pm_t *m)
{
    if (drain_no(m->name, "BALL SAVE")) return;
    if (!ball_api()) { lg("\"%s\": BALL SAVE refused: this game exports no ball saver to ask", m->name); return; }
    int bip = balls_in_play(), before = saver_now();
    mb_request(bip > 0 ? bip : 1, m->ball_save * 100);
    saver_note(m, before);
    lg("\"%s\" BALL SAVE %d s (%d in play)", m->name, m->ball_save, bip);
}

/* At the mode's end: a ball save of ours still running stops with it.  The
 * engine has one saver for everyone, so one raised since our last request
 * (its time left is more than it was then) is the game's, and left to run. */
static void saver_release(pm_t *m, const char *why)
{
    if (!m->saver_ours) return;
    m->saver_ours = 0;
    if (!saver_running || !mb_kill_saver || !saver_running()) return;
    if (bsv_running()) return;                       /* PAD-2743: a Ball save block's runs on, with that time in it */
    int t = saver_now();
    if (t > m->saver_cs) {
        lg("\"%s\": the ball save was raised since ours (%d.%02d s left, %d.%02d after ours): the game's, left to run",
           m->name, t / 100, t % 100, m->saver_cs / 100, m->saver_cs % 100);
        return;
    }
    mb_kill_saver();
    lg("\"%s\": ball save ended with the mode (%s, %d.%02d s were left)", m->name, why, t / 100, t % 100);
}

/* ---- coils (PAD-1353) ------------------------------------------------------- */
typedef void (*coil_pulse_t)(void *, unsigned);
typedef void (*coil_duty_t)(void *, unsigned, unsigned, unsigned char);
static coil_pulse_t c_pulse;
static coil_duty_t c_duty;
static vfn0_t c_off;
static unsigned (*c_pattern)(int);
static pthread_mutex_t coil_mu = PTHREAD_MUTEX_INITIALIZER;

static int coil_state(wc_t *c) { return *(volatile int *)((char *)c->obj + COIL_OBJ_STATE); }

/* PAD-1996: the game's coil table is not complete when the runtime installs, on
 * every boot.  Godfather 02.03 (rig, JJP_MODEL=ce) had its shaker, topper flash
 * and knocker missing from it at the install's look on 1 boot in 4 and present
 * on the others: those are the model's own coils, entered once the game knows
 * its model.  So a coil not there yet is looked for again (coil_late, and at a
 * mode's pulse or hold of it) until it is, never written off for the power-up. */
static void **coil_tab;             /* the game's coil_table and its size */
static size_t coil_ntab;
static void **ball_hook[3];         /* hook_trough_coil &c: read at each use, the game may set them late */
static const char *const ball_hook_name[3] = { "hook_trough_coil", "hook_autoplunger_coil", "hook_trough_jam_coil" };
static long coils_looked_at;        /* the install's look */

static int coil_tab_filled(void)
{
    int n = 0;
    for (size_t k = 0; k < coil_ntab; k++) if (coil_tab[k]) n++;
    return n;
}

/* the game's own ball coil this object is (its trough, its plunger), or NULL */
static const char *ball_coil_of(void *o)
{
    for (int b = 0; b < 3; b++) if (o && ball_hook[b] && *ball_hook[b] == o) return ball_hook_name[b] + 5;
    return NULL;
}

/* coil_mu held (or no mode runs yet).  1 when the game's coil table holds the
 * coil: its object kept, its own pulse time read, the coil logged. */
static int coil_find(wc_t *c)
{
    if (c->obj) return 1;
    if (!coil_tab) return 0;
    void *o = sym(c->name);
    size_t k = 0;
    while (o && k < coil_ntab && coil_tab[k] != o) k++;
    if (!o || k == coil_ntab) return 0;
    const char *bn = ball_coil_of(o);
    if (bn && c->pulse_ok) { lg("coils: %s is the game's %s: a mode may not fire it", c->name, bn); c->pulse_ok = c->hold_ok = 0; }
    int own = *(int *)((char *)o + 0x10);
    c->cap_ms = own >= 1 && own <= COIL_PULSE_MAX_MS ? own : own > COIL_PULSE_MAX_MS ? COIL_PULSE_MAX_MS : 32;
    const char *label = *(const char **)((char *)o + 8);
    char late[64] = "";
    if (c->missed) snprintf(late, sizeof late, " - in the table %.1f s after the first look", (now_ms() - coils_looked_at) / 1000.0);
    lg("coils: %s \"%s\": pulse up to %d ms (the game's own %d)%s%s%s", c->name, label ? label : "?", c->cap_ms, own,
       c->pulse_ok ? "" : " - refused", c->hold_ok ? (coil_holds_on && c_duty && c_pattern ? ", holds on" : ", holds off") : "", late);
    __atomic_store_n(&c->obj, o, __ATOMIC_RELEASE);
    return 1;
}

/* Looks again for every coil the table did not hold yet: every 100 ms for a
 * minute, every 5 s after that, until all are found. */
static void *coil_late(void *arg)
{
    (void)arg;
    int said = 0;
    for (;;) {
        long waited = now_ms() - coils_looked_at;
        usleep(waited < 60000 ? 100000 : 5000000);
        char left[300] = ""; size_t o = 0; int n = 0;
        pthread_mutex_lock(&coil_mu);
        for (int i = 0; i < nwc; i++)
            if (!coil_find(&wcs[i])) {
                n++;
                if (o < sizeof left - 70) o += (size_t)snprintf(left + o, sizeof left - o, "%s%s", o ? ", " : "", wcs[i].name);
            }
        pthread_mutex_unlock(&coil_mu);
        if (!n) { lg("coils: every coil of the modes is in the game's coil table now (%d of %zu entries filled)", coil_tab_filled(), coil_ntab); return NULL; }
        if (!said && now_ms() - coils_looked_at >= 60000) {
            said = 1;
            lg("coils: still not in the game's coil table after a minute: %s (%d of %zu entries filled); looked for every 5 s from now",
               left, coil_tab_filled(), coil_ntab);
        }
    }
    return NULL;
}

/* After the game's static constructors: each named coil checked against the
 * engine's coil_table, its own pulse time read, and the coils the game's trough
 * and plunger use (hook_*_coil) refused whatever they are called. */
static void resolve_coils(void)
{
    /* PAD-2691: looked up with no coil in any form too - a mode's code or blocks may name one later */
    c_pulse = (coil_pulse_t)sym("_ZN4Coil10coil_pulseEj");
    c_duty = (coil_duty_t)sym("_ZN4Coil9coil_dutyEjjh");
    c_off = (vfn0_t)sym("_ZN4Coil8coil_offEv");
    c_pattern = (unsigned (*)(int))sym("_Z21coil_get_duty_patterni");
    void **tab = sym("coil_table");
    size_t ntab = 0;
    {
        Dl_info di; const ElfW(Sym) *es = NULL;
        if (tab && dladdr1(tab, &di, (void **)&es, RTLD_DL_SYMENT) && es) ntab = es->st_size / sizeof(void *);
    }
    for (int i = 0; i < 3; i++) ball_hook[i] = sym(ball_hook_name[i]);
    if (!c_pulse || !c_off || !tab || !ntab) {
        if (nwc) lg("coils: FAIL - Coil::coil_pulse %p, coil_off %p, coil_table %p (%zu): modes fire no coils",
           (void *)c_pulse, (void *)c_off, (void *)tab, ntab);
        for (int i = 0; i < nwc; i++) wcs[i].pulse_ok = wcs[i].hold_ok = 0;
        return;
    }
    pthread_mutex_lock(&coil_mu);
    coil_tab = tab; coil_ntab = ntab; coils_looked_at = now_ms();
    int missing = 0;
    for (int i = 0; i < nwc; i++)
        if (!coil_find(&wcs[i])) {
            wcs[i].missed = 1; missing++;
            lg("coils: %s is not in the game's coil table yet (%d of %zu entries filled): looked for again until it is",
               wcs[i].name, coil_tab_filled(), coil_ntab);
        }
    pthread_mutex_unlock(&coil_mu);
    if (missing) {
        pthread_t t;
        if (pthread_create(&t, NULL, coil_late, NULL) == 0) pthread_detach(t);
        else lg("coils: FAIL - no thread to look again; a mode's pulse of a missing coil still looks");
    }
}

static int within_a_minute(long *at, int *n, int cap, long t)
{
    if (t - *at >= 60000) { *at = t; *n = 0; }
    return *n < cap;
}

/* A pulse: the coil's own pulse time, or less, never more. */
static int coil_fire(pm_t *m, int ci, int ms, const char *why)
{
    if (ci < 0) return 0;
    wc_t *c = &wcs[ci];
    pthread_mutex_lock(&coil_mu);
    long t = now_ms();
    const char *no = NULL;
    if (!c->pulse_ok || !c_pulse) no = "not a coil a mode may fire";
    else if (!coil_find(c)) no = "not in the game's coil table (yet)";
    else if (ball_coil_of(c->obj)) no = "the game's own ball coil";
    else if (!in_game()) no = "no ball in play";
    else if (c->holding) no = "a mode holds it";
    else if (coil_state(c)) no = "the game is driving it";
    else if (c->last_pulse && t - c->last_pulse < COIL_PULSE_GAP_MS) no = "it fired under 250 ms ago";
    else if (!within_a_minute(&c->win_at, &c->win_n, COIL_PULSES_A_MIN, t)) no = "20 pulses this minute already";
    if (no) { lg("\"%s\" %s: %s NOT fired (%s)", m->name, why, c->name, no); pthread_mutex_unlock(&coil_mu); return 0; }
    int use = ms > 0 && ms < c->cap_ms ? ms : c->cap_ms;
    c_pulse(c->obj, (unsigned)use);
    c->last_pulse = t; c->win_n++;
    lg("\"%s\" %s: PULSE %s %d ms%s", m->name, why, c->name, use, ms > c->cap_ms ? " (the game's own pulse is the most)" : "");
    pthread_mutex_unlock(&coil_mu);
    return 1;
}

/* PAD-2691: drop targets stood up, or knocked down (jm_drop).  One entry a coil, fired a third of a second apart so two
 * never pull at once; a coil at most once a second.  One already where it was asked to be is left alone, and one that did
 * not get there is tried again, three times in all.  Only with a ball in play. */
#define DROPS_MAX 24
#define DROP_SW 8
#define SWITCH_MADE 62                           /* the engine's switch object: its electrical level, 1 closed */
#define SWITCH_FLAGS 0x24                        /* bit 1: a beam wired the other way round, active while open (The Godfather's drop targets) */
#define SWITCH_ACTIVE(o) (((o)[SWITCH_MADE] != 0) != (((o)[SWITCH_FLAGS] & 2) != 0))   /* a drop target: it is down */
static struct { pm_t *m; int up, ci, n, tries; const volatile unsigned char *sw[DROP_SW]; long due; } dropq[DROPS_MAX];
static long drop_gap, drop_last[MAX_COILS];

static void drop_ask(pm_t *m, int up, int ci, int n, const volatile unsigned char **sw)
{
    int at = -1;
    for (int k = 0; k < DROPS_MAX; k++) {
        if (dropq[k].m) {
            int same = dropq[k].ci == ci;
            for (int a = 0; a < dropq[k].n; a++) for (int c = 0; c < n; c++) if (dropq[k].sw[a] == sw[c]) same = 1;
            if (!same) continue;
            dropq[k].m = NULL;                   /* the newest word on a target is the one that counts */
        }
        if (at < 0) at = k;
    }
    if (at < 0) { lg("\"%s\" drop targets: too many at once, %s left out", m->name, wcs[ci].name); return; }
    dropq[at].up = up; dropq[at].ci = ci; dropq[at].n = n; dropq[at].tries = 0; dropq[at].due = 0;
    for (int k = 0; k < n; k++) dropq[at].sw[k] = sw[k];
    dropq[at].m = m;
}

static void drop_tick(int live, long t)
{
    for (int k = 0; k < DROPS_MAX; k++) {
        pm_t *m = dropq[k].m;
        if (!m) continue;
        const char *c = wcs[dropq[k].ci].name, *way = dropq[k].up ? "up" : "down";
        if (!live) { lg("\"%s\" drop targets: %s left alone (no ball in play)", m->name, c); dropq[k].m = NULL; continue; }
        if (t < dropq[k].due || t < drop_gap) continue;
        int there = dropq[k].n > 0;
        for (int s = 0; s < dropq[k].n; s++) if (SWITCH_ACTIVE(dropq[k].sw[s]) == dropq[k].up) there = 0;
        if (there || (!dropq[k].n && dropq[k].tries)) {
            lg("\"%s\" drop targets: %s %s%s", m->name, c, !there ? "asked " : dropq[k].tries ? "" : "already ", way);
            dropq[k].m = NULL;
            continue;
        }
        if (dropq[k].tries >= 3) { lg("\"%s\" drop targets: %s: not %s after 3 tries", m->name, c, way); dropq[k].m = NULL; continue; }
        long last = drop_last[dropq[k].ci];
        if (last && t - last < 1000) continue;
        dropq[k].tries++;
        if (coil_fire(m, dropq[k].ci, 0, dropq[k].up ? "drop targets up" : "drop targets down")) drop_last[dropq[k].ci] = t;
        dropq[k].due = t + 1000;
        drop_gap = t + 300;
    }
}

/* coil_mu held.  Ends a hold of ours, unless the game drove the coil since:
 * then it is the game's, and no off is sent over it. */
static void coil_let_go(wc_t *c, const char *why)
{
    if (!c->holding) return;
    int st = coil_state(c);
    unsigned pat = *(volatile unsigned *)((char *)c->obj + COIL_OBJ_PATTERN);
    long held = now_ms() - c->held_at;
    if (st == 0 && now_ms() >= c->until - 60)
        lg("%s: hold ended at its time, %ld ms (the engine's own off)", c->name, held);
    else if ((st != 4 && st != 2) || pat != c->pattern)
        lg("%s: the game drove it during our hold (state %d after %ld ms): left to the game, no off", c->name, st, held);
    else {
        c_off(c->obj);
        lg("%s: hold OFF after %ld ms (%s)", c->name, held, why);
    }
    c->holding = 0; c->owner = NULL; c->hold_end = now_ms();
}

static void coil_hold(pm_t *m, const char *why)
{
    int ci = m->coil_hold;
    if (ci < 0) return;
    wc_t *c = &wcs[ci];
    pthread_mutex_lock(&coil_mu);
    long t = now_ms();
    const char *no = NULL;
    if (!coil_holds_on) no = "coil holds are off on this title until title.cfg says coil_holds = on";
    else if (!c->hold_ok || !c_duty || !c_pattern || !c_off) no = "not a coil a mode may hold";
    else if (!coil_find(c)) no = "not in the game's coil table (yet)";
    else if (ball_coil_of(c->obj)) no = "the game's own ball coil";
    else if (!coil_watch_up) no = "no watchdog to end it";
    else if (!in_game()) no = "no ball in play";
    else if (c->holding) no = "it is held already";
    else if (coil_state(c)) no = "the game is driving it";
    else if (c->hold_end && t - c->hold_end < COIL_HOLD_COOL_MS) no = "3 s off between holds";
    else if (!within_a_minute(&c->hwin_at, &c->hwin_n, COIL_HOLDS_A_MIN, t)) no = "6 holds this minute already";
    if (no) { lg("\"%s\" %s: %s NOT held (%s)", m->name, why, c->name, no); pthread_mutex_unlock(&coil_mu); return; }
    int ms = m->coil_hold_ms < COIL_HOLD_MIN_MS ? COIL_HOLD_MIN_MS : m->coil_hold_ms > COIL_HOLD_MAX_MS ? COIL_HOLD_MAX_MS : m->coil_hold_ms;
    int pw = m->coil_hold_power < 1 ? 1 : m->coil_hold_power > COIL_HOLD_POWER_MAX ? COIL_HOLD_POWER_MAX : m->coil_hold_power;
    unsigned pat = c_pattern(pw);
    /* Coil::coil_duty(ms, pattern, steps): the realtime loop plays the pattern
     * for ms and then turns the coil off itself (state 4, counting +0x30 down;
     * Wonka 03.03, emulator-measured).  So the engine bounds the hold too, even
     * if this library stopped; the watchdog ends it earlier when it should. */
    c_duty(c->obj, (unsigned)ms, pat, 32);
    c->pattern = *(volatile unsigned *)((char *)c->obj + COIL_OBJ_PATTERN);
    c->owner = m; c->held_at = t; c->until = t + ms; c->holding = 1; c->hwin_n++;
    lg("\"%s\" %s: HOLD %s %d ms at %d/32 on (pattern %08x)", m->name, why, c->name, ms, pw, pat);
    pthread_mutex_unlock(&coil_mu);
}

static void coil_release_mode(pm_t *m, const char *why)
{
    pthread_mutex_lock(&coil_mu);
    for (int i = 0; i < nwc; i++) if (wcs[i].holding && wcs[i].owner == m) coil_let_go(&wcs[i], why);
    pthread_mutex_unlock(&coil_mu);
}

/* The deadline that does not trust the mode to tick: every 5 ms, off at its
 * time, at the ball's end (the game stops our run proc there), when the mode
 * stops or pauses, and given up the moment the game drives the coil itself. */
static void *coil_watch(void *arg)
{
    (void)arg;
    for (;;) {
        usleep(5000);
        pthread_mutex_lock(&coil_mu);
        long t = now_ms();
        for (int i = 0; i < nwc; i++) {
            wc_t *c = &wcs[i];
            if (!c->holding) continue;
            pm_t *m = c->owner;
            int st = coil_state(c);
            unsigned pat = *(volatile unsigned *)((char *)c->obj + COIL_OBJ_PATTERN);
            const char *why = (st != 4 && st != 2) || pat != c->pattern ? "the game"
                            : t >= c->until + 20 ? "its time" : !in_game() ? "ball end"
                            : !m || !running(m) || m->want_end ? "mode end" : m->paused ? "the mode paused" : NULL;
            if (why) coil_let_go(c, why);
        }
        pthread_mutex_unlock(&coil_mu);
    }
    return NULL;
}

/* ---- our virtuals ---------------------------------------------------------- */
static pm_t *pm_of(void *self) { for (int i = 0; i < npm; i++) if (pms[i].mode == self) return &pms[i]; return NULL; }

static void pad_start_choreo(void *self)
{
    pm_t *m = pm_of(self);
    if (!m) return;
    m->on_run = 1;
    if (m->carry_back_at && now_ms() - m->carry_back_at < 3000) return;   /* PAD-2493: it goes on, it does not start */
    lg("\"%s\": start choreo", m->name);
    play(m->snd_start);
}
static void pad_total_choreo(void *self)
{
    pm_t *m = pm_of(self);
    if (m && m->on_run) lg("\"%s\": total choreo (mode total %lld)", m->name, m->total);
}
/* One tick of a running mode, on its run proc (either engine). */
static void mode_tick(pm_t *m)
{
    /* The lamps, from the mode's own run proc (the game's proc thread, ~125
     * ticks a second, where the game sets its own lamps) - not from the frame
     * hook, whose rate is the renderer's (about 1 a second on a busy hidden
     * rig, which aliased a 1/s blink into solid).  lamp_blink = flashes a
     * second by the clock; 0 = solid. */
    if (!m->paused && !m->want_end) lamps_pattern(m);
    /* sound_at (PAD-1508): a sound when the seconds left reach a number, once a run */
    if (!m->paused && !m->want_end && !m->no_clock)
        for (int k = 0; k < m->nat; k++)
            if (!m->at[k].done && m->at[k].secs < m->seconds && m->secs <= m->at[k].secs) {
                m->at[k].done = 1;
                lg("\"%s\": %d s left - sound_at %s", m->name, m->secs, m->at[k].name);
                play(m->at[k].se);
            }
    vm_tick(m);                           /* PAD-1674: a video mode's play steps here */
    code_tick(m);
    code14_buttons(m);                    /* PAD-2040: a menu's flipper buttons */
    if (m->music && update_music_fn) {    /* our music on while the mode has the floor, the game's otherwise */
        int idx = (int)(m - pms);
        int want = music_wanted(m), have = music_claimed == idx + 1;
        if (want != have && now_ms() - music_asked_at >= 500) music_reconsider(want ? "mode running" : "mode over or paused");
    }
}
static void pad_tick_work(void *self, int arg)
{
    (void)arg;
    pm_t *m = pm_of(self);
    if (!m) return;
    if (!m->on_run) {       /* PAD-2493: a run left from the ball before, its mode over or put aside: it paints nothing */
        lg("\"%s\": a run left over from before is ended", m->name);
        ((vfn0_t)vslot(self, VT_END))(self);
        return;
    }
    m->secs = *(int *)((char *)self + mode_seconds_off);
    mode_tick(m);
    const char *why = m->want_end;
    if (why) {      /* in the mode's own run proc: where the game itself ends a mode */
        m->want_end = NULL;
        ((vfn0_t)vslot(self, VT_END))(self);
        lg("\"%s\" ENDED by %s", m->name, why);
    }
}
/* Mode::end, then the game asked for its own music back (the mode is over). */
static uintptr_t mode_end_fn;
static void pad_end(void *self)
{
    ((vfn0_t)mode_end_fn)(self);
    pm_t *m = pm_of(self);
    if (m && m->music && music_claimed == (int)(m - pms) + 1 && !music_wanted(m)) music_reconsider("mode ended");
}
/* a multiball with no clock, or one whose balls came on its switch, runs to one ball left */
static int timer_held(pm_t *m) { return m->paused || m->no_clock || (m->nmb_on && m->mb_served) || vm_playing(m) || ip_idle(); }
static int pad_is_timer_paused(void *self)
{
    pm_t *m = pm_of(self);
    return m ? timer_held(m) : 0;
}

/* ---- the proc engine's run proc (PAD-1365) ----------------------------------
 * Mode::run_proc's loop with our own body: tick, proc_sleep(1), and a second
 * off the clock every 125 ticks the timer is not held.  It ends by returning
 * (the time, or an end asked for: completion, a multiball down to one ball,
 * game_modes = end); a ball end kills it without a return, as the game's own. */
static void proc_run(int idx)
{
    pm_t *m = &pms[idx];
    m->p_seen = 1;
    int ticks = PROC_TICKS;
    const char *why = "time";
    while (m->p_on) {
        mode_tick(m);
        if (m->want_end) { why = m->want_end; break; }
        p_sleep(1);
        if (!m->p_on) { why = "the runtime"; break; }
        if (!timer_held(m) && --ticks <= 0) {
            ticks = PROC_TICKS;
            if (m->secs > 0) m->secs--;
            if (m->secs <= 0) break;
        }
    }
    m->want_end = NULL;
    m->p_on = 0;
    lg("\"%s\" %s by %s (mode total %lld)", m->name, m->ends_clock && m->secs >= 1 && !strcmp(why, "ball end") ? "stopped" : "ENDED", why, m->total);
    if (m->music && music_claimed == idx + 1 && !music_wanted(m)) music_reconsider("mode ended");
}
#define PR(i) static void proc_run_##i(unsigned h) { (void)h; proc_run(i); }
PR(0) PR(1) PR(2) PR(3) PR(4) PR(5) PR(6) PR(7) PR(8) PR(9) PR(10) PR(11)
PR(12) PR(13) PR(14) PR(15) PR(16) PR(17) PR(18) PR(19) PR(20) PR(21) PR(22) PR(23)
static void (*const proc_runs[])(unsigned) = {
    proc_run_0, proc_run_1, proc_run_2, proc_run_3, proc_run_4, proc_run_5, proc_run_6, proc_run_7, proc_run_8,
    proc_run_9, proc_run_10, proc_run_11, proc_run_12, proc_run_13, proc_run_14, proc_run_15, proc_run_16,
    proc_run_17, proc_run_18, proc_run_19, proc_run_20, proc_run_21, proc_run_22, proc_run_23 };
_Static_assert(sizeof proc_runs / sizeof *proc_runs == MAX_MODES, "one run proc per mode slot");

/* The proc engine's pieces, all engine functions exported on both generations. */
static int proc_api(void)
{
    p_cret = (unsigned (*)(unsigned, void (*)(unsigned), int))sym("_Z9proc_cretjPFvjE14proc_survive_t");
    p_create = (unsigned (*)(unsigned, void (*)(unsigned), int, int))sym("_Z11proc_createjPFvjE18proc_create_flag_t14proc_survive_t");
    p_sleep = (void (*)(unsigned))sym("_Z10proc_sleepj");
    p_exists = (int (*)(unsigned))sym("_Z14proc_id_existsj");
    score_up = (unsigned long long (*)(unsigned long long, int))sym("_Z22score_add_to_player_upyb");
    return (p_cret || p_create) && p_sleep && p_exists && score_up;
}

/* Find each virtual by address.  `nth` picks among equal addresses: the
 * compiler folds identical empty bodies (GnR: is_timer_paused ==
 * ModeManager::hook_start_final_mode; the start and total choreo hooks are one
 * body), and vtable order is declaration order. */
static int vt_find(const char *mangled, int nth, int after)
{
    uintptr_t a = (uintptr_t)sym(mangled);
    if (!a || !mode_vt) return -1;
    for (int i = 2; i < MODE_VT_SLOTS; i++)
        if (mode_vt[i] == a && (i - 2) * 8 > after && nth-- == 0) return (i - 2) * 8;
    return -1;
}

static int resolve_vtable(void)
{
    mode_vt = (uintptr_t *)need("_ZTV4Mode");
    if (!mode_vt) return 0;
    VT_START = vt_find("_ZN4Mode5startEv", 0, -1);
    VT_END = vt_find("_ZN4Mode3endEv", 0, -1);
    VT_SET_TIME = vt_find("_ZN4Mode8set_timeEi", 0, -1);
    VT_IS_RUNNING = vt_find("_ZN4Mode10is_runningEv", 0, -1);
    VT_TIMER_PAUSED = vt_find("_ZN4Mode15is_timer_pausedEv", 0, -1);
    VT_SCORE = vt_find("_ZN4Mode15score_and_totalEy", 0, -1);
    VT_TICK = vt_find("_ZN4Mode14hook_tick_workEi", 0, -1);
    /* the two choreo hooks come right after hook_tick_work */
    VT_START_CHOREO = vt_find("_ZN4Mode25hook_do_mode_start_choreoEv", 0, VT_TICK);
    VT_TOTAL_CHOREO = vt_find("_ZN4Mode25hook_do_mode_total_choreoEv", 0, VT_START_CHOREO);
    if (VT_TOTAL_CHOREO < 0 && VT_START_CHOREO >= 0) VT_TOTAL_CHOREO = vt_find("_ZN4Mode25hook_do_mode_start_choreoEv", 1, VT_TICK);
    lg("Mode vtable: start %#x end %#x set_time %#x is_running %#x timer_paused %#x score %#x tick %#x "
       "start_choreo %#x total_choreo %#x", VT_START, VT_END, VT_SET_TIME, VT_IS_RUNNING, VT_TIMER_PAUSED,
       VT_SCORE, VT_TICK, VT_START_CHOREO, VT_TOTAL_CHOREO);
    return VT_START >= 0 && VT_END >= 0 && VT_SET_TIME >= 0 && VT_IS_RUNNING >= 0 && VT_TIMER_PAUSED >= 0
           && VT_SCORE >= 0 && VT_TICK >= 0 && VT_START_CHOREO >= 0;
}

static int build_mode(pm_t *m, int idx)
{
    if (m->mode) return 1;
    if (engine_proc) {          /* no engine object: m->mode only marks the mode built (and ours) */
        m->mode = calloc(1, 16);
        m->pid = 0x7e00 + idx * 3;    /* clear of the game's (Wonka: 0x7531-0x7535 the highest seen) */
        return 1;
    }
    if (!mode_ctor) return 0;
    m->mode = calloc(1, MODE_OBJ_BYTES);
    /* ids and proc ids clear of the game's (GnR's modes: 0..911, procs 0x27xx-0x28xx) */
    mode_ctor(m->mode, m->name, 990 + idx, NULL, NULL, 0x7e00 + idx * 3, 0x7e01 + idx * 3, 0x7e02 + idx * 3, NULL, NULL);
    if (our_vt[0] == 0 && our_vt[1] == 0) {
        memcpy(our_vt, mode_vt, sizeof our_vt);
        uintptr_t *slots = &our_vt[2];
        slots[VT_START_CHOREO / 8] = (uintptr_t)pad_start_choreo;
        if (VT_TOTAL_CHOREO >= 0) slots[VT_TOTAL_CHOREO / 8] = (uintptr_t)pad_total_choreo;
        slots[VT_TICK / 8] = (uintptr_t)pad_tick_work;
        slots[VT_TIMER_PAUSED / 8] = (uintptr_t)pad_is_timer_paused;
        mode_end_fn = mode_vt[2 + VT_END / 8];
        slots[VT_END / 8] = (uintptr_t)pad_end;
        if (mode_start_fn) slots[VT_START / 8] = mode_start_fn;   /* _ZTV4Mode's own slots are gated (PAD-1348) */
        if (mode_re_slot >= 0 && sym("_ZN4Mode7restartEv")) slots[mode_re_slot / 8] = (uintptr_t)sym("_ZN4Mode7restartEv");
    }
    if (*(uintptr_t **)m->mode != mode_vt + 2)
        lg("WARN ctor vptr %p != Mode vtable %p", *(void **)m->mode, (void *)(mode_vt + 2));
    *(uintptr_t **)m->mode = &our_vt[2];
    return 1;
}

static int running(pm_t *m)
{
    if (!m->mode) return 0;
    if (engine_proc)      /* on, and its proc alive (or not yet run: made, waiting for its first turn) */
        return m->p_on && ((p_exists(m->pid) & 0xff) || (!m->p_seen && now_ms() - m->p_at < 2000));
    return ((vbool_t)vslot(m->mode, VT_IS_RUNNING))(m->mode) & 0xff;
}
/* Points through the game's scoring: Mode::score_and_total, or (the proc
 * engine) the call it makes itself. */
static long long mode_score(pm_t *m, long long pts)            /* what it paid: twice pts for a character's double points */
{
    if (cd_ability(m->run_player) == 3) pts *= 2;              /* PAD-2496: jjp_cards.c AB_POINTS, CR_POINTS */
    if (engine_proc) {
        unsigned long long got = score_up((unsigned long long)pts, 0);
        lg("\"%s\": the game scored %llu (score_add_to_player_up)", m->name, got);
    }
    else ((vull_t)vslot(m->mode, VT_SCORE))(m->mode, (unsigned long long)pts);
    return pts;
}
static int any_ours_running(void) { for (int i = 0; i < npm; i++) if (running(&pms[i]) || pms[i].carried) return 1; return 0; }

static unsigned ts_game_no;                /* PAD-2536: games started since the boot */
static void hc_apply(pm_t *m, int p);
static void start_mode(pm_t *m, int idx)
{
    hc_apply(m, hc_player());                    /* PAD-2130: the player up's handicap and the difficulty */
    if (!build_mode(m, idx)) return;
    by_pick(m);                                  /* PAD-2492: before its first sound */
    m->hits = 0; m->total = 0; m->paused = 0; m->ended_logged = 0; m->running_seen = 1; m->run_player = player_now(); m->ts_run = ts_game_no;
    m->mb_served = m->mb_seen2 = m->adds = m->saver_ours = m->saver_cs = m->mb_checked = 0; m->mb_served_at = m->one_ball_since = 0; m->one_ball_logged = 0;
    m->pending = NULL; m->combo_pos = 0; m->runs_ball++; m->runs_game++;
    m->on_run = 1; m->sel_due = 0; m->carried = 0; m->carry_end = NULL; m->carry_back_at = 0; m->carry_show = 0;   /* PAD-2493 */
    for (int k = 0; k < m->nat; k++) m->at[k].done = 0;
    m->want_end = NULL;         /* an end asked for at a ball end the game got to first is not this run's */
    if (engine_proc) {
        m->secs = m->seconds; m->p_seen = 0; m->p_at = now_ms(); m->p_on = 1;
        unsigned h = p_cret ? p_cret(m->pid, proc_runs[idx], 0) : p_create(m->pid, proc_runs[idx], 2, 0);
        if (!h) { m->p_on = 0; m->running_seen = 0; lg("\"%s\": FAIL - the engine made no proc %#x", m->name, m->pid); return; }
        if (upd_soon) upd_soon();
        lg("\"%s\": start choreo (proc %#x, handle %u)", m->name, m->pid, h);
        play(m->snd_start);
    } else {
        ((vbool_t)vslot(m->mode, VT_START))(m->mode);
        ((vint_t)vslot(m->mode, VT_SET_TIME))(m->mode, m->seconds);
        /* The seconds field: 0x48 on GnR.  Check it, and find it if a title moved it. */
        if (*(int *)((char *)m->mode + mode_seconds_off) != m->seconds) {
            for (int off = 0x20; off < 0x200; off += 4)
                if (*(int *)((char *)m->mode + off) == m->seconds) {
                    lg("mode seconds field is at %#x on this title (not %#x)", off, mode_seconds_off);
                    mode_seconds_off = off; break;
                }
        }
    }
    m->secs = m->seconds;
    if (m->no_clock) lg("\"%s\" STARTED (no clock: %s ends it)", m->name, !m->mb_balls ? "the ball's end" : m->mb_last ? "the last ball's end" : "one ball left");
    else lg("\"%s\" STARTED for %d s", m->name, m->seconds);
    cd_count(3, m->run_player, 1);               /* PAD-2496: AW_STARTED */
    m->gs_now = m->gs_key; m->at_hit = 0;
    m->duck_now = m->duck_key;                   /* PAD-1982: the form's music_duck, this run */        /* PAD-1971: the form's say over the game's sounds, this run */
    if (m->hold_key) hold_ball(m, 1, "its start");
    if (m->mb_balls && !m->nmb_on && !m->mb_code) serve_multiball(m, "the start");
    else if (m->mb_code) lg("\"%s\": the multiball waits for its code (jm_multiball)", m->name);
    else if (m->mb_balls) lg("\"%s\": the multiball waits for its switch (%d s to hit it)", m->name, m->seconds);
    else if (m->ball_save) ball_save_start(m);
    if (m->mb_balls && m->auto_launch) mbw_start(m);       /* PAD-2437: its first ball is launched too */
    coil_fire(m, m->coil_start, m->coil_start_ms, "start");
    on_fire(m, 0, NULL);                       /* PAD-2137: online start */
    if (m->hold_on == 1) coil_hold(m, "start");
    if (*m->vid_file && !m->vid) m->vid = video_start(m);
    if (m->vm_idx) vm_begin(m);           /* PAD-1674: its video mode plays now */
    if (m->music) music_reconsider("mode started");
    m->linger_until = 0; stage_clear(m);  /* a clean stage for its start() */
    m->hud_under = m->hud_key;            /* PAD-1987: `hud = yes`; its code's jm_hud can change it */
    code_started(m);
    sg_apply("its start");                /* PAD-1971: after its start(), which may say otherwise (jm_game_sounds) */
}

/* Mode::end runs on the game's proc thread like all the game's own mode
 * changes: called from a proc (a switch dispatch) it ends the mode at once;
 * called from the render thread it is handed to the mode's own tick hook. */
static int (*am_proc)(void);
static void end_mode(pm_t *m, const char *why)
{
    if (!running(m)) return;
    if (!m->end_why) m->end_why = why;
    if (engine_proc) {          /* our run proc ends itself within a tick (8 ms) */
        if (!m->want_end) { m->want_end = why; m->paused = 0; lg("\"%s\" ending (%s)", m->name, why); }
        return;
    }
    if (am_proc && !am_proc()) {
        if (!m->want_end) { m->want_end = why; m->paused = 0; lg("\"%s\" ending (%s)", m->name, why); }
        return;
    }
    ((vfn0_t)vslot(m->mode, VT_END))(m->mode);
    lg("\"%s\" ENDED by %s", m->name, why);
}

/* ---- the game's own modes, changed (PAD-1351) ------------------------------
 * A <name>.stock file in the mode folder names one of the GAME's modes - its
 * global (Wonka 03.03: cl_mode is Candy Lane) or its class (CandyLaneMode) -
 * and changes how it plays.  No game code is patched: only slots of that
 * class's vtable (relocated read-only data, made writable for the store, as
 * the hold gate does).  Read off Wonka 03.03's decrypted engine:
 *   timer   Mode::start sets a default and each class then sets its own (the
 *           Wonka Bar award modes from an adjustment, 60 - 15 x the setting,
 *           into a timer the class keeps itself).  The mode's run proc is
 *           Mode::start_run_func, which jumps through the class's run_proc
 *           slot: ours runs first and calls the class's own set_time (a
 *           virtual).  With the run proc alive, set_time's restart is a no-op,
 *           exactly as when the game sets a time.
 *   points  every award a mode makes goes through this->score_and_total.  The
 *           game's call sites check the slot still holds the class's own
 *           function and call the slot when it does not, so ours sees every
 *           award and scales or replaces it.
 *   shots   a made shot reaches each mode by a DIRECT call to its class's
 *           shot_dispatch (no vtable), which reads the shot from its proc's
 *           argument (shot_get_proc_shot_id) and first asks this->is_running
 *           (or _or_grace, _or_grace_grace) through the vtable.  Those slots
 *           are wrapped: asked from inside the class's own shot_dispatch (the
 *           return address says so) about a shot in shots_off, the mode
 *           answers "not running" and the shot goes by it.  shots_add gives
 *           the mode a shot when a switch is hit: from the switch's own proc,
 *           the shot id is set (shot_set_proc_shot_id, or the proc argument
 *           shot_get_proc_shot_id reads) and the class's shot_dispatch called.
 * Shot names come from the game's shot table (one entry per shot id, each
 * pointing at its exported shot_made_<name> handler), found in the game's own
 * data by those handlers' addresses; the runtime logs it. */
/* -- the shot table ----------------------------------------------------------- */
static uintptr_t sfn[MAX_SHOT_FNS], sfn_lo, sfn_hi; static char sfn_name[MAX_SHOT_FNS][48]; static int nsfn;
static void cb_shot_fns(const char *name, uintptr_t a, size_t sz)
{
    (void)sz;
    if (strncmp(name, "_Z", 2) || nsfn >= MAX_SHOT_FNS) return;
    const char *p = name + 2;
    while (*p >= '0' && *p <= '9') p++;
    if (strncmp(p, "shot_made_", 10)) return;
    size_t L = strlen(p + 10);
    if (L < 2 || p[10 + L - 1] != 'v') return;       /* takes no arguments: one handler per shot */
    sfn[nsfn] = a;
    snprintf(sfn_name[nsfn], sizeof sfn_name[0], "%.*s", (int)(L - 1), p + 10);
    nsfn++;
}
static int sfn_index(uintptr_t v) { for (int i = 0; i < nsfn; i++) if (sfn[i] == v) return i; return -1; }

static void normalise(char *out, size_t n, const char *in)
{
    size_t o = 0; int us = 0;
    for (; *in && o + 1 < n; in++) {
        char c = *in;
        if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
        if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) { out[o++] = c; us = 0; }
        else if (o && !us) { out[o++] = '_'; us = 1; }
    }
    while (o && out[o - 1] == '_') o--;
    out[o] = 0;
}

/* The game's shot table, by the addresses of its shot_made_* handlers in the
 * game's own (non-code) segments: entries of one stride, each with its shot id
 * a fixed distance from the handler pointer.  jjpstock.py shot_table does the
 * same on a live game's memory. */
#define MAX_HITS 1024
static void read_shot_table(void)
{
    walk_dynsym_type(STT_FUNC, cb_shot_fns);
    if (!nsfn) { lg("shots: no shot_made_* handlers exported; shots are named by number"); return; }
    sfn_lo = sfn_hi = sfn[0];
    for (int i = 1; i < nsfn; i++) { if (sfn[i] < sfn_lo) sfn_lo = sfn[i]; if (sfn[i] > sfn_hi) sfn_hi = sfn[i]; }
    char exe[512]; ssize_t L = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (L <= 0) return;
    exe[L] = 0;
    static uintptr_t hit[MAX_HITS], hlo[MAX_HITS], hhi[MAX_HITS]; static short hfn[MAX_HITS]; int nh = 0;
    FILE *f = fopen("/proc/self/maps", "r");
    if (!f) return;
    char line[700];
    while (fgets(line, sizeof line, f) && nh < MAX_HITS) {
        char *dash = strchr(line, '-'), *sp = dash ? strchr(dash, ' ') : NULL;
        if (!sp || sp[1] != 'r') continue;   /* the Envelope maps the game's data rwx: code segments too */
        char *path = strchr(line, '/');
        if (!path) continue;
        path[strcspn(path, "\n")] = 0;
        if (strcmp(path, exe)) continue;
        uintptr_t lo = hexnum(line), hi = hexnum(dash + 1);
        for (uintptr_t a = (lo + 7) & ~(uintptr_t)7; a + 8 <= hi && nh < MAX_HITS; a += 8) {
            uintptr_t w = *(uintptr_t *)a;
            if (w < sfn_lo || w > sfn_hi) continue;
            int i = sfn_index(w);
            if (i >= 0) { hit[nh] = a; hlo[nh] = lo; hhi[nh] = hi; hfn[nh++] = (short)i; }
        }
    }
    fclose(f);
    if (nh < 4) { lg("shots: the shot table was not found (%d handler pointers); shots are named by number", nh); return; }
    /* the stride: the most common gap between neighbouring hits */
    uintptr_t best_gap = 0; int best_n = 0;
    for (int i = 1; i < nh; i++) {
        uintptr_t g = hit[i] - hit[i - 1]; int n = 0;
        if (g < 16 || g > 512) continue;
        for (int j = 1; j < nh; j++) if (hit[j] - hit[j - 1] == g) n++;
        if (n > best_n) { best_n = n; best_gap = g; }
    }
    if (!best_gap) { lg("shots: no stride in %d handler pointers; shots are named by number", nh); return; }
    /* the longest run of hits a whole number of strides apart (missing entries allowed) */
    int bs = 0, bl = 0;
    for (int i = 0; i < nh;) {
        int j = i + 1;
        while (j < nh && (hit[j] - hit[j - 1]) % best_gap == 0 && (hit[j] - hit[j - 1]) / best_gap <= 8) j++;
        if (j - i > bl) { bl = j - i; bs = i; }
        i = j;
    }
    /* the id: an int a fixed distance from the pointer that counts up one per entry */
    int id_at = 0; int found = 0;
    for (int d = -(int)best_gap + 4; d < (int)best_gap && !found; d += 4) {
        if (d == 0 || d == 4) continue;
        int inside = 1;     /* every probe within the mapping its pointer is in */
        for (int j = bs; inside && j < bs + bl; j++)
            inside = (intptr_t)hit[j] + d >= (intptr_t)hlo[j] && hit[j] + (uintptr_t)(intptr_t)d + 4 <= hhi[j];
        if (!inside) continue;
        int base = *(int *)(hit[bs] + d), ok = base >= 0 && base < MAX_SHOT_IDS;
        for (int j = bs + 1; ok && j < bs + bl; j++)
            ok = *(int *)(hit[j] + d) == base + (int)((hit[j] - hit[bs]) / best_gap);
        if (ok) { id_at = d; found = 1; }
    }
    const char *(*disp)(int) = (const char *(*)(int))sym("_Z13get_shot_name9shot_id_t");
    if (!disp) disp = (const char *(*)(int))sym("_Z13get_shot_name10_shot_id_e");
    nshots = 0;
    for (int j = bs; j < bs + bl && nshots < MAX_SHOT_IDS; j++) {
        int id = found ? *(int *)(hit[j] + id_at) : (int)((hit[j] - hit[bs]) / best_gap);
        shots[nshots].id = id;
        snprintf(shots[nshots].fn, sizeof shots[0].fn, "%s", sfn_name[hfn[j]]);
        snprintf(shots[nshots++].name, sizeof shots[0].name, "%s", sfn_name[hfn[j]]);
    }
    /* one handler for several shots (Wonka: slings, jets, the 3-bank): the
     * game's own display names when each is distinct, else <name>_<id> */
    static char seen[MAX_SHOT_IDS];
    memset(seen, 0, sizeof seen);
    for (int i = 0; i < nshots; i++) {
        if (seen[i]) continue;
        int grp[MAX_SHOT_IDS], ng = 0;
        for (int j = i; j < nshots; j++) if (!strcmp(shots[j].name, shots[i].name)) { grp[ng++] = j; seen[j] = 1; }
        if (ng < 2) continue;
        char dn[MAX_SHOT_IDS][48]; int distinct = disp != NULL;
        for (int g = 0; g < ng && distinct; g++) {
            const char *s = disp(shots[grp[g]].id);
            normalise(dn[g], sizeof dn[g], s ? s : "");
            if (!dn[g][0]) distinct = 0;
            for (int h = 0; h < g && distinct; h++) if (!strcmp(dn[g], dn[h])) distinct = 0;
            for (int h = 0; h < nshots && distinct; h++) if (!strcmp(dn[g], shots[h].name)) distinct = 0;
        }
        for (int g = 0; g < ng; g++) {
            shot_t *s = &shots[grp[g]];
            if (distinct) snprintf(s->name, sizeof s->name, "%s", dn[g]);
            else if (g) { char t[48]; snprintf(t, sizeof t, "%.40s_%d", s->name, s->id); snprintf(s->name, sizeof s->name, "%s", t); }
        }
    }
    char out[4096]; size_t o = 0; out[0] = 0;
    for (int i = 0; i < nshots && o < sizeof out - 64; i++)
        o += snprintf(out + o, sizeof out - o, "%s%d %s", i ? ", " : "", shots[i].id, shots[i].name);
    lg("shots: %d in the game's table (stride %lu, id %s): %s", nshots, (unsigned long)best_gap,
       found ? "read from it" : "by position", out);
}

static int shot_by_name(const char *n)
{
    if (*n >= '0' && *n <= '9') return (int)num(n);
    for (int i = 0; i < nshots; i++) if (!strcmp(shots[i].name, n)) return shots[i].id;
    for (int i = 0; i < nshots; i++) if (!strcmp(shots[i].fn, n)) return shots[i].id;
    return -1;
}
/* every shot a shots_off name means (PAD-2494): the name of a handler several shots share is all of them, so a name
 * read off the game program works on a title whose shot table was never seen */
static int shots_by_name(const char *n, int *out, int max)
{
    int k = 0;
    if (*n < '0' || *n > '9')
        for (int i = 0; i < nshots && k < max; i++) if (!strcmp(shots[i].fn, n)) out[k++] = shots[i].id;
    if (!k && max > 0 && (out[0] = shot_by_name(n)) >= 0) k = 1;
    return k;
}
static const char *shot_name(int id)
{
    for (int i = 0; i < nshots; i++) if (shots[i].id == id) return shots[i].name;
    static char b[16]; snprintf(b, sizeof b, "#%d", id); return b;
}

/* -- the wrapped slots ------------------------------------------------------------ */
static sc_t *sc_of(uintptr_t vt) { for (int i = 0; i < nsc; i++) if (scs[i].vt == vt) return &scs[i]; return NULL; }
static st_t *st_of(void *self)
{
    for (int i = 0; i < nst; i++) if (sts[i].ok && sts[i].obj == self) return &sts[i];
    return NULL;
}

static int st_isr(void *self, int k, void *ra)
{
    sc_t *c = sc_of(*(uintptr_t *)self);
    if (!c || !c->orig_isr[k]) return 0;
    int r = ((vbool_t)c->orig_isr[k])(self) & 0xff;
    if (!r || !stock_ready || (uintptr_t)ra < c->sd_lo || (uintptr_t)ra >= c->sd_hi || !get_shot) return r;
    st_t *s = st_of(self);
    if (!s || !s->noff) return r;
    int shot = get_shot();
    for (int i = 0; i < s->noff; i++)
        if (s->off[i] == shot) {
            s->blocked++;
            lg("STOCK %s: shot %s goes by it (shots_off, %s)", s->mode, shot_name(shot), s->file);
            return 0;
        }
    return r;
}
static int st_isr0(void *s) { return st_isr(s, 0, __builtin_return_address(0)); }
static int st_isr1(void *s) { return st_isr(s, 1, __builtin_return_address(0)); }
static int st_isr2(void *s) { return st_isr(s, 2, __builtin_return_address(0)); }
static int (*const isr_wrap[3])(void *) = { st_isr0, st_isr1, st_isr2 };

static void st_run(void *self, unsigned arg)
{
    sc_t *c = sc_of(*(uintptr_t *)self);
    st_t *s = st_of(self);
    if (s && stock_ready && s->seconds > 0 && VT_SET_TIME >= 0) {
        ((void (*)(void *, int))vslot(self, VT_SET_TIME))(self, s->seconds);
        lg("STOCK %s: timer set to %d s (%s)", s->mode, s->seconds, s->file);
    }
    if (c && c->orig_run) ((void (*)(void *, unsigned))c->orig_run)(self, arg);
}

static unsigned long long st_score(void *self, unsigned long long amt)
{
    sc_t *c = sc_of(*(uintptr_t *)self);
    st_t *s = st_of(self);
    unsigned long long a = amt;
    if (s && stock_ready && amt) {
        if (s->points > 0) a = (unsigned long long)s->points;
        else if (s->points_x != 1000) a = amt / 1000 * (unsigned long long)s->points_x
                                          + amt % 1000 * (unsigned long long)s->points_x / 1000;
        s->asked += (long long)amt; s->scored += (long long)a; s->nscores++;
        int shot = get_shot && am_proc && am_proc() ? get_shot() : -1;
        lg("STOCK %s: award %llu (the game's own %llu)%s%s", s->mode, a, amt, shot >= 0 ? ", shot " : "",
           shot >= 0 ? shot_name(shot) : "");
    }
    return c && c->orig_score ? ((unsigned long long (*)(void *, unsigned long long))c->orig_score)(self, a) : 0;
}

static int wrap_slot(uintptr_t vt, int off, uintptr_t fn, uintptr_t *orig)
{
    if (off < 0) return 0;
    uintptr_t *slot = (uintptr_t *)(vt + (uintptr_t)off);
    if (*slot == fn) return 1;
    *orig = *slot;
    if (!store_slot(slot, fn)) { *orig = 0; return 0; }
    return 1;
}

static sc_t *sc_wire(uintptr_t vt, int need)
{
    sc_t *c = sc_of(vt);
    if (!c) {
        if (nsc >= MAX_STOCK) return NULL;
        c = &scs[nsc++]; memset(c, 0, sizeof *c); c->vt = vt;
        char n[200]; const char *cn = class_name(vt);
        snprintf(n, sizeof n, "_ZN%zu%s13shot_dispatchEv", strlen(cn), cn);
        void *sd = sym(n); Dl_info di; ElfW(Sym) *es = NULL;
        if (sd && dladdr1(sd, &di, (void **)&es, RTLD_DL_SYMENT) && es && es->st_size) {
            c->sd_lo = (uintptr_t)sd; c->sd_hi = (uintptr_t)sd + es->st_size;
        }
    }
    int w = need & ~c->wired;
    if ((w & NEED_TIMER) && wrap_slot(vt, VT_RUN, (uintptr_t)st_run, &c->orig_run)) c->wired |= NEED_TIMER;
    if ((w & NEED_POINTS) && wrap_slot(vt, VT_SCORE, (uintptr_t)st_score, &c->orig_score)) c->wired |= NEED_POINTS;
    if (w & NEED_SHOTS) {
        int ok = 1;
        for (int k = 0; k < 3; k++)
            if (VT_ISR[k] >= 0) ok &= wrap_slot(vt, VT_ISR[k], (uintptr_t)isr_wrap[k], &c->orig_isr[k]);
        if (ok) c->wired |= NEED_SHOTS;
    }
    return c;
}

static uintptr_t find_vt; static void *found_obj;
static void cb_obj_of_vt(const char *name, uintptr_t a, size_t sz)
{
    (void)name;
    if (!found_obj && sz >= 0x60 && *(uintptr_t *)a == find_vt) found_obj = (void *)a;
}

/* The mode a .stock file names: a game global whose vtable derives Mode, or a
 * class name (its object found by vtable). */
static void stock_resolve(st_t *s)
{
    uintptr_t vt = 0; void *o = sym(s->mode);
    if (o && *(uintptr_t *)o) vt = *(uintptr_t *)o;
    else {
        char n[200]; snprintf(n, sizeof n, "_ZTV%zu%s", strlen(s->mode), s->mode);
        uintptr_t v = (uintptr_t)sym(n);
        if (v) { vt = v + 16; find_vt = vt; found_obj = NULL; walk_dynsym(cb_obj_of_vt); o = found_obj; }
    }
    if (!vt || !o) { lg("STOCK %s: no mode called %s in this game (a mode global or its class)", s->file, s->mode); return; }
    if (!ti_mode || !derives(((uintptr_t *)vt)[-1], ti_mode, 0) || (mode_vt && vt == (uintptr_t)(mode_vt + 2))) {
        lg("STOCK %s: %s (%s) is not one of the game's modes", s->file, s->mode, class_name(vt));
        return;
    }
    for (int i = 0; i < nst; i++)
        if (&sts[i] != s && sts[i].ok && sts[i].obj == o) {
            lg("STOCK %s: %s is already changed by %s; this file ignored", s->file, s->mode, sts[i].file);
            return;
        }
    s->obj = o;
    /* the shots, now the table is read */
    char buf[sizeof s->off_names]; snprintf(buf, sizeof buf, "%s", s->off_names);
    for (char *t = strtok(buf, " ,\t"); t && s->noff < MAX_OFF; t = strtok(NULL, " ,\t")) {
        int n = shots_by_name(t, s->off + s->noff, MAX_OFF - s->noff);
        if (!n) lg("STOCK %s: no shot called %s in this game (shots_off)", s->file, t);
        s->noff += n;
    }
    for (int i = 0; i < s->nadd; i++) {
        s->add_shot[i] = shot_by_name(s->add_name[i]);
        if (s->add_shot[i] < 0) lg("STOCK %s: no shot called %s in this game (shots_add)", s->file, s->add_name[i]);
    }
    int need = (s->seconds > 0 ? NEED_TIMER : 0) | (s->points > 0 || s->points_x != 1000 ? NEED_POINTS : 0)
             | (s->noff ? NEED_SHOTS : 0) | NEED_POINTS;   /* awards are always logged */
    s->c = sc_wire(vt, need);
    if (!s->c) { lg("STOCK %s: too many changed classes (max %d)", s->file, MAX_STOCK); return; }
    if ((s->noff || s->nadd) && !s->c->sd_lo)
        lg("STOCK %s: %s has no shot_dispatch of its own; shots_off / shots_add do nothing for it", s->file, class_name(vt));
    if ((need & ~s->c->wired) & (NEED_TIMER | NEED_POINTS | NEED_SHOTS))
        lg("STOCK %s: could not wrap every slot it needs (wanted %#x, have %#x)", s->file, need, s->c->wired);
    s->ok = 1;
    char pts[64];
    if (s->points > 0) snprintf(pts, sizeof pts, "%lld an award", s->points);
    else if (s->points_x != 1000) snprintf(pts, sizeof pts, "x%ld.%03ld", s->points_x / 1000, s->points_x % 1000);
    else snprintf(pts, sizeof pts, "the game's");
    lg("STOCK %s: %s (%s, %p): timer %s%d, points %s, %d shot(s) off, %d added%s", s->file, s->mode,
       class_name(vt), o, s->seconds > 0 ? "" : "the game's/", s->seconds, pts, s->noff, s->nadd,
       s->c->sd_lo ? "" : " (no shot_dispatch)");
}

/* Main thread, first frame after install: the game is fully up (its shot
 * table and objects built), and any engine call here is on a game thread. */
static void stock_install(void)
{
    types_init();
    VT_RUN = byte_off_in("_ZTV4Mode", "_ZN4Mode8run_procEj");
    VT_ISR[0] = byte_off_in("_ZTV4Mode", "_ZN4Mode10is_runningEv");
    VT_ISR[1] = byte_off_in("_ZTV4Mode", "_ZN4Mode19is_running_or_graceEv");
    VT_ISR[2] = byte_off_in("_ZTV4Mode", "_ZN4Mode25is_running_or_grace_graceEv");
    get_shot = (int (*)(void))sym("_Z21shot_get_proc_shot_idv");
    set_shot_fn = (void (*)(int))sym("_Z21shot_set_proc_shot_id9shot_id_t");
    if (!set_shot_fn) set_shot_fn = (void (*)(int))sym("_Z21shot_set_proc_shot_id10_shot_id_e");
    proc_handle = (unsigned (*)(void))sym("_Z18proc_get_my_handlev");
    proc_setarg = (void (*)(unsigned, int, long))sym("_Z12proc_set_argji11proc_args_t");
    lg("stock: run_proc %#x, score %#x, set_time %#x, is_running %#x/%#x/%#x; shot id %s, set by %s",
       VT_RUN, VT_SCORE, VT_SET_TIME, VT_ISR[0], VT_ISR[1], VT_ISR[2], get_shot ? "read" : "NOT READABLE",
       set_shot_fn ? "shot_set_proc_shot_id" : proc_setarg ? "the proc argument" : "nothing");
    read_shot_table();
    for (int i = 0; i < nst; i++) stock_resolve(&sts[i]);
    stock_ready = 1;
}

static int set_shot(int id)
{
    if (set_shot_fn) { set_shot_fn(id); return 1; }
    if (shot_arg < 0 && get_shot) {
        /* shot_get_proc_shot_id = proc_get_arg(proc_get_my_handle(), N): N is
         * its `mov $N,%esi` (be N 00 00 00), readable once the game has called it */
        const unsigned char *c = (const unsigned char *)get_shot;
        for (int i = 0; i < 40; i++)
            if (c[i] == 0xbe && c[i + 2] == 0 && c[i + 3] == 0 && c[i + 4] == 0 && c[i + 1] < 16) { shot_arg = c[i + 1]; break; }
        if (shot_arg < 0) { shot_arg = -2; lg("stock: the shot's proc argument could not be read; shots_add does nothing"); }
        else lg("stock: a shot is the proc's argument %d", shot_arg);
    }
    if (shot_arg < 0 || !proc_handle || !proc_setarg) return 0;
    proc_setarg(proc_handle(), shot_arg, id);
    return 1;
}

/* A switch hit (its own proc, after the game's dispatch): shots_add. */
static void stock_on_switch(int si)
{
    if (!stock_ready) return;
    for (int i = 0; i < nst; i++) {
        st_t *s = &sts[i];
        if (!s->ok || !s->c || !s->c->sd_lo) continue;
        for (int k = 0; k < s->nadd; k++) {
            if (s->add_sw[k] != si || s->add_shot[k] < 0) continue;
            if (!(((vbool_t)vslot(s->obj, VT_IS_RUNNING))(s->obj) & 0xff)) continue;
            int old = get_shot ? get_shot() : -1;
            if (!set_shot(s->add_shot[k])) continue;
            s->added++;
            lg("STOCK %s: %s gives it shot %s (shots_add, %s)", s->mode, wsw[si].name, shot_name(s->add_shot[k]), s->file);
            ((vbool_t)s->c->sd_lo)(s->obj);
            if (old >= 0) set_shot(old);
        }
    }
}

/* Every frame: install once, then log each changed mode's runs. */
static void stock_frame(void)
{
    if (!nst || !installed) return;
    if (!stock_ready) { stock_install(); return; }
    for (int i = 0; i < nst; i++) {
        st_t *s = &sts[i];
        if (!s->ok) continue;
        int r = ((vbool_t)vslot(s->obj, VT_IS_RUNNING))(s->obj) & 0xff;
        if (r && !s->was_running) {
            s->started_ms = now_ms(); s->asked = s->scored = 0; s->nscores = s->blocked = s->added = 0;
            lg("STOCK %s STARTED (the game's own %s)", s->mode, class_name(*(uintptr_t *)s->obj));
        } else if (!r && s->was_running) {
            long t = now_ms() - s->started_ms;
            lg("STOCK %s ENDED after %ld.%ld s: %d award(s), %lld scored (the game's own %lld), %d shot(s) let by, %d added",
               s->mode, t / 1000, t % 1000 / 100, s->nscores, s->scored, s->asked, s->blocked, s->added);
        }
        s->was_running = r;
    }
}

/* ---- game state ------------------------------------------------------------ */
static int in_game(void) { return state_get && state_get() == ingame_state; }

/* Recursive: the game's score hook fires inside our own scoring (on_switch holds mu). */
static pthread_mutex_t mu = PTHREAD_RECURSIVE_MUTEX_INITIALIZER_NP;
static int in_list(const int *l, int n, int v) { for (int i = 0; i < n; i++) if (l[i] == v) return 1; return 0; }

/* Test hook for the emulator, where no ball can reach a game mode's start:
 * JJP_MODS_TEST_GAMEMODE=<global or class>[,...] JJP_MODS_TEST_SWITCH=<switch>[,...]
 * starts the game's mode (its own start, through its vtable) when its switch is
 * hit, so a proof run can show a custom mode yielding to it, or a player playing
 * it (PAD-1512: several, and MultiballRule objects too).  JJP_MODS_TEST_END_SWITCH
 * ends whichever of them runs (PAD-1354).  Unset on a machine. */
#define MAX_TEST 8
static struct { void *o; int sw, mb; const char *name; } tests[MAX_TEST];
static int ntest, test_end_sw = -1;
static int t_mb_start = -1, t_mb_end = -1, t_mb_isr = -1;
static int test_running(int i)
{
    int off = tests[i].mb ? t_mb_isr : VT_IS_RUNNING;
    return off >= 0 && (((vbool_t)vslot(tests[i].o, off))(tests[i].o) & 0xff);
}
static void test_hook(int si)
{
    for (int i = 0; i < ntest; i++) {
        int st = tests[i].mb ? t_mb_start : VT_START, en = tests[i].mb ? t_mb_end : VT_END;
        if (st < 0 || en < 0) {                                      /* a title with no Mode class */
            if (si == tests[i].sw) lg("TEST: %s: no start/end slot (%d, %d)", tests[i].name, st, en);
            continue;
        }
        if (si == test_end_sw && test_running(i)) {
            lg("TEST: ending game %s %s", tests[i].mb ? "multiball" : "mode", tests[i].name);
            ((vfn0_t)vslot(tests[i].o, en))(tests[i].o);
            continue;
        }
        if (si != tests[i].sw) continue;
        if (test_running(i)) { lg("TEST: game %s %s is running already", tests[i].mb ? "multiball" : "mode", tests[i].name); continue; }
        lg("TEST: starting game %s %s", tests[i].mb ? "multiball" : "mode", tests[i].name);
        int ok = ((vbool_t)vslot(tests[i].o, st))(tests[i].o) & 0xff;
        lg("TEST: %s's start said %d; running now %d", tests[i].name, ok, test_running(i));
    }
}
static void test_init(void)
{
    const char *g = getenv("JJP_MODS_TEST_GAMEMODE"), *w = getenv("JJP_MODS_TEST_SWITCH");
    if (!g || !w) return;
    static char gb[512], wb[512];
    snprintf(gb, sizeof gb, "%s", g); snprintf(wb, sizeof wb, "%s", w);
    char *gs = NULL, *ws = NULL;
    /* the hold gate may have pointed MultiballRule's own start slot at itself already: its slot */
    t_mb_start = mb_start_slot >= 0 ? mb_start_slot : byte_off_in("_ZTV13MultiballRule", "_ZN13MultiballRule5startEv");
    t_mb_end = byte_off_in("_ZTV13MultiballRule", "_ZN13MultiballRule3endEv");
    t_mb_isr = byte_off_in("_ZTV13MultiballRule", "_ZN13MultiballRule10is_runningEv");
    for (char *a = strtok_r(gb, ", ", &gs), *b = strtok_r(wb, ", ", &ws); a && b && ntest < MAX_TEST;
         a = strtok_r(NULL, ", ", &gs), b = strtok_r(NULL, ", ", &ws)) {
        void *o = sym(a);
        for (int j = 0; !o && j < ngm; j++)       /* PAD-2042: a title whose modes are no globals: the live one of that class */
            if (gmodes[j] && !strcmp(class_name(*(uintptr_t *)gmodes[j]), a)) o = gmodes[j];
        if (!o || !*(uintptr_t *)o) { lg("TEST hook: no game mode %s", a); continue; }
        int mb = 0;
        if (!ti_mode) types_init();
        if (ti_mbr && derives(((uintptr_t *)*(uintptr_t *)o)[-1], ti_mbr, 0)) mb = 1;
        tests[ntest].o = o; tests[ntest].sw = sw_index(b); tests[ntest].mb = mb; tests[ntest].name = a;
        lg("TEST hook: %s starts game %s %s (%p)", b, mb ? "multiball" : "mode", a, o);
        ntest++;
    }
    if (getenv("JJP_MODS_TEST_END_SWITCH")) test_end_sw = sw_index(getenv("JJP_MODS_TEST_END_SWITCH"));
}

/* ---- start rules (PAD-1354) ------------------------------------------------
 * Besides its start switches a mode can start on a game event (start_on), when
 * one of the game's modes ends (start_after), when the player up's score
 * reaches a value (start_score), or on a combo of switches in order
 * (start_combo).  The events are the game's own hook lists: each
 * Hook<HookX_, Arg>::list global is a FastLinkedList, head {first, magic 0x45},
 * node {int prio, desc *, name, next at +0x18}, desc {fn, name}.  The game
 * walks it (node->desc->fn(arg), stopping at a return > 0) wherever that event
 * happens.  We add one node of ours at the tail of each list a rule needs (an
 * aligned pointer store; the game's own nodes run first), and our fn returns 0.
 *
 * A rule never starts a mode inside the hook: the ball-start hooks run before
 * the ball is in play.  It raises the start (start_count counts it), and the
 * start is done on the game's proc thread at the first moment this ball when
 * no mode of ours runs and nothing the mode yields to does: our nodes on the
 * game's lamp-render, update and switch-dispatch hooks are those moments.  A
 * raised start not done by the ball's end is dropped. */
typedef struct { void *fn; const char *name; } hdesc_t;
typedef struct hnode { int prio, pad; hdesc_t *desc; const char *name; struct hnode *next; char room[64]; } hnode_t;
#define MAX_HOOKS 40
static hnode_t hnodes[MAX_HOOKS];
static hdesc_t hdescs[MAX_HOOKS];
static int nhooks;
static unsigned events_hooked;          /* bit i = EVENTS[i] has our node */
static unsigned want_events;            /* bit i = a loaded mode uses EVENTS[i] */
static long long (*score_get)(int);     /* score_get_player_score(1..4) */
static int (*player_up)(void);          /* game_flow_get_player_up(): 1..4 */
static unsigned char gm_was[MAX_GAME_MODES];
static const char *tick_via;
static int rules_on;                    /* a loaded mode has a rule needing the hooks */

static char hook_want[80]; static uintptr_t hook_found;
static void cb_hook(const char *name, uintptr_t a, size_t sz)
{
    size_t L = strlen(hook_want), n = strlen(name);
    if (!hook_found && sz == 16 && !strncmp(name, hook_want, L) && n > 6 && !strcmp(name + n - 6, "4listE")) hook_found = a;
}
/* Hook<HookX_, ...>::list by its hook name: the mangled name is
 * _ZN4HookI<len>HookX_<arg>E4listE, the arg varying per hook. */
static void **hook_list(const char *hook)
{
    snprintf(hook_want, sizeof hook_want, "_ZN4HookI%zu%s", strlen(hook), hook);
    hook_found = 0;
    walk_dynsym(cb_hook);
    return (void **)hook_found;
}
static int hook_add(const char *hook, void *fn, const char *name)
{
    void **list = hook_list(hook);
    if (!list) { lg("hooks: this game has no %s list", hook); return 0; }
    int magic = *(int *)((char *)list + 8);
    if (magic != 0x45) { lg("hooks: %s list not set up (magic %#x); not used", hook, magic); return 0; }
    if (nhooks >= MAX_HOOKS) { lg("hooks: too many"); return 0; }
    hdesc_t *d = &hdescs[nhooks]; hnode_t *n = &hnodes[nhooks]; nhooks++;
    d->fn = fn; d->name = name;
    n->prio = 0x7ffffff0; n->desc = d; n->name = name;
    hnode_t **pp = (hnode_t **)list; int before = 0;
    while (*pp && (*pp)->prio <= n->prio) { pp = &(*pp)->next; before++; }
    n->next = *pp;
    __atomic_store_n(pp, n, __ATOMIC_SEQ_CST);
    lg("hooks: %s on %s (after the game's %d)", name, hook, before);
    return 1;
}

static int game_busy_for(pm_t *m) { return m->game_modes != POLICY_IGNORE && game_busy() != NULL; }

/* Why the mode may not start (or count toward a start) now, or NULL: start_once,
 * and Spike 2's start_max, cooldown and start_needs (PAD-1508). */
static const char *start_blocked(pm_t *m)
{
    static char why[MAX_MODES][128];
    char *w = why[m - pms];
    const char *hold = pr_pick < 0 ? wk_hold(m->name) : NULL;     /* PAD-2629: another mode has the week; practice is no board run */
    if (hold) return hold;
    if (m->start_once == ONCE_BALL && m->runs_ball) return "already ran this ball (start_once)";
    if (m->start_once == ONCE_GAME && m->runs_game) return "already ran this game (start_once)";
    if (m->start_max > 0 && m->runs_game >= m->start_max) {
        snprintf(w, 128, "started %d time(s) this game, its start_max", m->runs_game);
        return w;
    }
    if (m->cooldown_s > 0 && m->ended_at) {
        long left = m->cooldown_s * 1000L - (now_ms() - m->ended_at);
        if (left > 0) { snprintf(w, 128, "cooling down, %ld s left", (left + 999) / 1000); return w; }
    }
    if (*m->needs) {
        if (m->needs_idx < 0) return "start_needs names no mode of ours";
        const pm_t *n = &pms[m->needs_idx];
        if (!(m->needs_ball ? n->runs_ball : n->runs_game)) {
            snprintf(w, 128, "%s has not run this %s (start_needs)", n->name, m->needs_ball ? "ball" : "game");
            return w;
        }
    }
    return NULL;
}

/* A rule raised a start: count it, and leave it for the tick to start. */
static void raise_start(pm_t *m, const char *why)
{
    const char *no = start_blocked(m);
    if (no) { lg("\"%s\" %s: not counted - %s", m->name, why, no); return; }
    if (running(m) || m->pending) return;
    int need = hc_need(m);                      /* PAD-2130: start_count for the player up */
    if (++m->count < need) { lg("\"%s\" %s: %d of %d", m->name, why, m->count, need); return; }
    if (selects(m)) {                           /* PAD-2493: it goes on the mode list; the count stays met */
        m->count = need;
        if (!m->sel_due) lg("\"%s\" start earned (%s): it goes on the mode list", m->name, why);
        m->sel_due = 2;
        return;
    }
    m->count = 0;
    m->pending = why; m->pending_log = 0; m->at_hit = 0; m->pending_player = co_side();
    lg("\"%s\" start raised: %s", m->name, why);
}

static int ticking;
static int multiball_seen;      /* a multiball ran since the last multiball_end (set in per_frame) */
static void track_tick(int ig);                       /* PAD-1512: "played" below */
static void played_game_start(void), played_ball_start(void);
static int wants_played(void);
static int ngt;                                       /* game types on the attract menu ("game type" below) */
static int ch_any, nts;                               /* PAD-1992: modes with game_over / with a score_table */
static int hk_ch_ball_end(void *a), hk_ts_reset(void *a);
static int hk_attract(void *a), hk_diag(void *a);
static void place_tick(int ig);
/* PAD-2369 (API 19): the game's own light shows, by the name of the function that plays one.  Two shapes, both read off
 * the games: one with no argument starts its own proc and returns (Wonka's leff_wonkavator_lock()); one with an
 * argument is the proc's own body (Guns N' Roses' proc_leff_robot_hit(unsigned)), which the runtime starts as the
 * game does, under an id nothing of the game's has. */
#define GSHOW_PID 0x7ad000u                          /* + its name's own number: two different shows run side by side */
static unsigned gshow_pid(const char *n)
{
    unsigned h = 5381;
    while (*n) h = h * 33 + (unsigned char)*n++;
    return GSHOW_PID + (h & 0xfff);
}
static void gshow_tick(void)                         /* mu held, on the game's proc thread */
{
    static struct { unsigned id; long t0; char name[64]; } on[16];    /* proof runs: how long each one took */
    static int trace = -1;
    if (trace < 0) trace = getenv("JJP_MODS_TRACE_LAMPS") != NULL;
    for (int i = 0; trace && i < 16; i++)
        if (on[i].id && !(p_exists && p_exists(on[i].id))) { lg("the game's light show %s over, %ld ms", on[i].name, now_ms() - on[i].t0); on[i].id = 0; }
    for (int i = 0; i < npm; i++) {
        char want[64], b[96];
        if (!pms[i].gshow[0]) continue;
        snprintf(want, sizeof want, "%s", pms[i].gshow);
        pms[i].gshow[0] = 0;
        if (!in_game()) continue;
        snprintf(b, sizeof b, "_Z%d%sv", (int)strlen(want), want);
        void *f = sym(b);
        if (f) { ((void (*)(void))f)(); lg("\"%s\": the game's light show %s", pms[i].name, want); continue; }
        snprintf(b, sizeof b, "_Z%d%sj", (int)strlen(want), want);
        f = sym(b);
        if (!f || !(p_cret || p_create)) { lg("\"%s\": the game has no light show %s", pms[i].name, want); continue; }
        unsigned id = gshow_pid(want);
        if (p_exists && p_exists(id)) { lg("\"%s\": %s is still playing", pms[i].name, want); continue; }
        unsigned h = p_cret ? p_cret(id, (void (*)(unsigned))f, 0) : p_create(id, (void (*)(unsigned))f, 2, 0);
        lg("\"%s\": the game's light show %s (proc handle %u)", pms[i].name, want, h);
        for (int k = 0; trace && k < 16; k++)
            if (!on[k].id) { on[k].id = id; on[k].t0 = now_ms(); snprintf(on[k].name, sizeof on[k].name, "%s", want); break; }
    }
}
static void starts_tick(const char *via, int force)
{
    static long last;
    if (!installed || !rules_on || ticking || (am_proc && !am_proc())) return;
    long t = now_ms();
    if (!force && t - last < 20) return;
    last = t;
    pthread_mutex_lock(&mu);
    ticking = 1;
    if (!tick_via) { tick_via = via; lg("start rules: ticking on the game's proc thread (first via %s)", via); }
    vm_watch();                   /* PAD-1674: Start mode now, and a video mode's ends from outside */
    int ig = in_game();
    carry_tick(ig);              /* PAD-2493: a mode that runs on goes on in the new ball */
    track_tick(ig);              /* the game's modes and multiballs that started or ended (start_all, game_mode) */
    /* a game mode that ended */
    for (int i = 0; i < ngm; i++) {
        if (is_ours(gmodes[i])) continue;
        int r = gm_running(i);
        if (gm_was[i] && !r && ig)
            for (int k = 0; k < npm; k++)
                if (pms[k].after_sel[i]) {
                    static char why[MAX_MODES][128];
                    snprintf(why[k], sizeof why[k], "after %s ended", gmode_sym[i]);
                    raise_start(&pms[k], why[k]);
                }
        gm_was[i] = (unsigned char)r;
    }
    /* the player up's score */
    if (ig && score_get && player_up) {
        int p = co_side();                    /* PAD-2137: in co-op and teams, the side's score together */
        if (p >= 1 && p <= 8) {
            long long sc = co_side_score(player_up());
            for (int k = 0; k < npm; k++) {
                pm_t *m = &pms[k];
                if (m->start_score > 0 && !(m->score_done & (1u << p)) && sc >= m->start_score) {
                    m->score_done |= 1u << p;
                    static char why[MAX_MODES][96];
                    snprintf(why[k], sizeof why[k], "player %d score %lld reached %lld", p, sc, m->start_score);
                    raise_start(m, why[k]);
                }
            }
        }
    }
    place_tick(ig);               /* PAD-2042: the game's starts a mode's code takes the place of */
    /* in_place_of (PAD-1508): a game start the gate refused for one of ours: start ours now */
    for (int k = 0; k < npm; k++) {
        pm_t *m = &pms[k];
        const char *why = m->inplace_hit;
        if (!why) continue;
        m->inplace_hit = NULL;
        if (!ig || running(m) || any_ours_running()) continue;
        lg("\"%s\" starting: %s", m->name, why);
        m->count = 0;
        start_mode(m, k);
    }
    /* PAD-1971: a mode's music stays through its end and its total screen (music_wanted): the game's own back
     * once those are over, asked for here on the game's proc thread, where the game picks its music */
    for (int k = 0; k < npm && update_music_fn; k++)
        if (pms[k].music && music_claimed == k + 1 && !running(&pms[k]) && !music_wanted(&pms[k]) && t - music_asked_at >= 300)
            music_reconsider(pms[k].linger_until ? "its total screen is over" : "mode over");
    gshow_tick();                 /* PAD-2369: the game's own light shows modes asked for */
    fl_tick();                    /* PAD-2437: the flippers kept off */
    drain_tick();                 /* PAD-2437: an ended challenge's balls: none comes back */
    mbw_tick();                   /* PAD-2070: a ball left in the shooter lane in a mode's multiball */
    bsv_tick();                   /* PAD-2743: the ball save's light, limit and launch */
    ch_tick();                    /* PAD-2070: no balls left shown while a challenge ball plays */
    hb_tick();                    /* PAD-1971: a held ball: the ball search waits, and the hold's own limits */
    sel_tick(ig);                 /* PAD-2493: the mode list's buttons, pick and time */
    /* do one raised start, if the moment is free */
    if (ig && !any_ours_running())
        for (int k = 0; k < npm; k++) {
            pm_t *m = &pms[k];
            if (!m->pending) continue;
            if (m->nstart_at && !m->at_hit) {      /* PAD-1971: earned; it starts when a ball comes to its start_at switch */
                if (!m->pending_log) {
                    lg("\"%s\" start (%s) waits for a ball on %s", m->name, m->pending, wsw[m->start_at_sw[0]].name);
                    m->pending_log = t;
                }
                continue;
            }
            if (game_busy_for(m)) {
                if (t - m->pending_log > 5000) {
                    lg("\"%s\" start (%s) waiting for %s", m->name, m->pending, game_busy());
                    m->pending_log = t;
                }
                continue;
            }
            lg("\"%s\" starting: %s", m->name, m->pending);
            start_mode(m, k);
            break;
        }
    sel_consider(ig);             /* PAD-2493: the starts earned at this moment: a list to pick from */
    cr_consider(ig);              /* PAD-2496: a player's character */
    cd_save_tick(ig);
    sel_let_go();
    if (hold_wanted) award_sync();
    if (hold_wanted) fg_sync();               /* PAD-2445 */
    if (hold_wanted) lock_watch();            /* PAD-2437 */
    if (hold_wanted) ex_sync();               /* PAD-2447 */
    const char *live_on[MAX_MODES];           /* PAD-2633: for the live events */
    int n_live = 0;
    for (int k = 0; k < npm; k++)
        if ((running(&pms[k]) || pms[k].running_seen) && !pms[k].carried) live_on[n_live++] = pms[k].name;   /* until mode_over has told its result (PAD-2750) */
    feed_modes(live_on, n_live);
    ticking = 0;
    pthread_mutex_unlock(&mu);
}

static int last_ball_done = -1;  /* the ball last_ball was raised for (player * 1000 + balls completed) */
static int (*done_balls)(int);   /* score_get_balls_completed(player) */
static void on_event(int e)
{
    if (!installed || pf_forcing) return;
    if (!strcmp(EVENTS[e].word, "last_ball")) {
        int p = player_up ? player_up() : 0, key = p * 1000 + (done_balls && p > 0 ? done_balls(p) : 0);
        if (key == last_ball_done) return;      /* the game's hook and its count both said it */
        last_ball_done = key;
    }
    pthread_mutex_lock(&mu);
    {   /* which ball of which player: the evidence for first/last ball */
        static int (*left)(void); static int r2;
        if (!r2) { r2 = 1; left = (int (*)(void))sym("_Z34game_flow_get_balls_left_player_upv"); }
        int p = player_up ? player_up() : 0;
        if (p > 0 && done_balls) lg("event %s (player %d, %d ball(s) completed, %d left)", EVENTS[e].word, p,
                                    done_balls(p), left ? left() : -1);
        else lg("event %s", EVENTS[e].word);
    }
    /* The game runs its multiball-end hook whenever the ball count settles
     * (MultiballDevice::system_stabilize_proc), one ball or not: it is a
     * multiball's end only after a multiball (Wonka 03.03, PAD-1354). */
    if (!strcmp(EVENTS[e].word, "multiball_end")) {
        if (!multiball_seen) { lg("  (no multiball ran: not a multiball end)"); pthread_mutex_unlock(&mu); return; }
        multiball_seen = 0;
    }
    if (!strcmp(EVENTS[e].word, "ball_saved")) bsv_saved();       /* PAD-2743 */
    unsigned char ended[MAX_MODES] = { 0 };
    for (int k = 0; k < npm; k++) {               /* PAD-2493: ends_on = event; the same one does not start it again */
        static char why[NEVENTS][48];
        if (!(pms[k].ends_ev & (1u << e)) || !running(&pms[k])) continue;
        snprintf(why[e], sizeof why[e], "game event %s", EVENTS[e].word);
        end_mode(&pms[k], why[e]);
        ended[k] = 1;
    }
    for (int k = 0; k < npm; k++)
        if (!ended[k] && (pms[k].start_on & (1u << e))) raise_start(&pms[k], EVENTS[e].word);
    pthread_mutex_unlock(&mu);
    starts_tick(EVENTS[e].hook, 1);
}
#define EV(i) static int ev##i(void *a) { (void)a; on_event(i); return 0; }
EV(0) EV(1) EV(2) EV(3) EV(4) EV(5) EV(6)
static int (*const ev_fns[])(void *) = { ev0, ev1, ev2, ev3, ev4, ev5, ev6 };
_Static_assert(sizeof ev_fns / sizeof *ev_fns == NEVENTS, "one fn per start event");

static int hk_game_start(void *a)
{
    (void)a;
    if (!installed) return 0;
    ps_game_start();                          /* PAD-2134: the jukebox's history starts again */
    pthread_mutex_lock(&mu);
    for (int k = 0; k < npm; k++) {
        pm_t *m = &pms[k];
        m->count = 0; m->score_done = 0; m->runs_game = 0; m->runs_ball = 0; m->pending = NULL; m->combo_pos = 0;
        m->ended_at = 0;
        m->sel_due = 0;
        if (m->carried && !m->carry_end) m->carry_end = "a new game";     /* PAD-2493 */
        m->game_due14 = 1;                    /* PAD-2040: its code's ball("game") */
        for (int a = 0; a < m->nalso; a++) m->also[a].got = 0;
    }
    last_ball_done = -1;
    lg("game start: start counts, score marks and runs reset");
    played_game_start();
    pthread_mutex_unlock(&mu);
    return 0;
}
static int hk_ball_start(void *a)
{
    (void)a;
    if (!installed) return 0;
    pthread_mutex_lock(&mu);
    for (int k = 0; k < npm; k++) {
        pm_t *m = &pms[k];
        m->runs_ball = 0; m->combo_pos = 0;
        if (m->count_reset_ball && m->count) { lg("\"%s\": start count %d reset (new ball)", m->name, m->count); m->count = 0; }
        if (m->count_reset_ball) for (int a = 0; a < m->nalso; a++) m->also[a].got = 0;
    }
    played_ball_start();
    pthread_mutex_unlock(&mu);
    /* last_ball: the game runs HookLastBall_ just before the last ball (Wonka
     * 03.03: a list with no node of the game's own); its own count backs that up
     * on a title that does not, the player up's last ball starting with no balls
     * left (2, 1, 0 on a 3-ball game).  Either raises it once a ball. */
    static int (*left)(void); static int r;
    if (!r) { r = 1; left = (int (*)(void))sym("_Z34game_flow_get_balls_left_player_upv"); }
    if (left && left() == 0 && (want_events & (1u << 2))) on_event(2);
    return 0;
}
static int hk_score(void *a) { (void)a; starts_tick("HookScore_", 0); return 0; }
static int hk_tick_lamp(void *a) { (void)a; starts_tick("HookLampRender_", 0); return 0; }
static int hk_tick_update(void *a) { (void)a; starts_tick("HookUpdate_", 0); return 0; }
static int hk_tick_sw(void *a) { (void)a; starts_tick("HookSwitchDispatchStart_", 0); return 0; }

static void install_rules(void)
{
    if (pr_on) rules_on = 1;                   /* PAD-2132: a practice game's starts and ends are the hooks' */
    for (int k = 0; k < npm; k++) {
        pm_t *m = &pms[k];
        if (m->start_on || m->after[1] || m->start_score > 0 || m->start_once || m->count_reset_ball || m->ncombo >= 2
            || (m->cm && m->cm->idle) || m->start_max || m->cooldown_s || m->nalso || *m->needs || m->inplace[1])
            rules_on = 1;
        if (m->ends_clock || m->ends_ev || m->select) rules_on = 1;               /* PAD-2493 */
        if (m->nall || *m->gtype || (m->cm && m->cm->api >= 2)) rules_on = 1;     /* PAD-1512 */
        if (m->mb_balls || m->nadd || m->game_modes == POLICY_HOLD) rules_on = 1;   /* PAD-2437: lane, locks and awards are kept there */
        if (m->vm_idx) rules_on = 1;           /* PAD-1674: Start mode now and a play's ends are watched there */
        if (!m->after[1]) continue;
        int any = strstr(m->after, " any ") != NULL, hit = 0;
        for (int i = 0; i < ngm; i++) {
            char k1[160], k2[160];
            snprintf(k1, sizeof k1, " %s ", gmode_sym[i]);
            snprintf(k2, sizeof k2, " %s ", gmode_isproc[i] ? gmode_sym[i] : class_name(*(uintptr_t *)gmodes[i]));
            if ((any && !gmode_bg[i]) || strstr(m->after, k1) || strstr(m->after, k2)) { m->after_sel[i] = 1; hit++; }
        }
        lg("\"%s\": start_after%smatches %d game mode(s)", m->name, m->after, hit);
    }
    if (nmj_on && npm) rules_on = 1;       /* PAD-2580: a mode the chat voted for starts on the tick */
    if (!rules_on) { lg("start rules: switches only; no game hooks used"); return; }
    score_get = (long long (*)(int))sym("_Z22score_get_player_scorei");
    player_up = (int (*)(void))sym("_Z23game_flow_get_player_upv");
    done_balls = (int (*)(int))sym("_Z25score_get_balls_completedi");
    unsigned want = 0; int score = 0;
    for (int k = 0; k < npm; k++) { want |= pms[k].start_on | pms[k].ends_ev; if (pms[k].cm && pms[k].cm->api >= 20) { want |= 1u << 4; rules_on = 1; } if (pms[k].start_score > 0) score = 1; }
    want_events = want;
    hook_add("HookGameStart_", (void *)hk_game_start, "pad game start");
    hook_add("HookBallStart_", (void *)hk_ball_start, "pad ball start");
    if (ngt || pr_on) {            /* PAD-1512: the game type menu opens in attract only (PAD-2132: practice too) */
        if (!hook_add("HookAttractModeStart_", (void *)hk_attract, "pad attract"))
            lg("game type: no HookAttractModeStart_ list; attract is the state the game was in at install");
        hook_add("HookDiagStart_", (void *)hk_diag, "pad diag");
    }
    /* PAD-1992: a challenge game's ball end, and the operator's high score reset, which clears the
     * challenge tables too.  HookBallEndFinish_ runs straight before game_flow_advance_player decides
     * what comes next (Godfather 02.03: nothing between them); the game can still light a shoot again
     * during its ball end's bonus, after the prologue (proven on the rig), so the prologue is only the
     * fallback */
    if ((ch_any || pr_on) && !hook_add("HookBallEndFinish_", (void *)hk_ch_ball_end, "pad challenge ball end")
               && !hook_add("HookBallEndPrologue_", (void *)hk_ch_ball_end, "pad challenge ball end")
               && !hook_add("HookBallEndBegin_", (void *)hk_ch_ball_end, "pad challenge ball end"))
        lg("challenge game: FAIL - no ball end hook on this title: the game plays on after the challenge");
    if (nts) hook_add("HookHighScoreReset_", (void *)hk_ts_reset, "pad score table reset");
    for (int e = 0; e < NEVENTS; e++)
        if (want & (1u << e)) {
            if (hook_add(EVENTS[e].hook, (void *)ev_fns[e], EVENTS[e].word)) events_hooked |= 1u << e;
            else lg("start rules: start_on %s cannot work on this title", EVENTS[e].word);
        }
    int ticks = hook_add("HookLampRender_", (void *)hk_tick_lamp, "pad tick")
              + hook_add("HookUpdate_", (void *)hk_tick_update, "pad tick")
              + hook_add("HookSwitchDispatchStart_", (void *)hk_tick_sw, "pad tick");
    if (score) {
        if (!score_get || !player_up) lg("start rules: start_score cannot work (no score_get_player_score/game_flow_get_player_up)");
        else hook_add("HookScore_", (void *)hk_score, "pad score");
    }
    lg("start rules: %d hook(s) in, %d tick hook(s)%s", nhooks, ticks, ticks ? "" : " - FAIL: no moment to start a raised mode");
}

/* ---- a mode's own C++ (PAD-1384) -----------------------------------------------
 * `code = <name>` in a .mode file: <name>.so in the mode folder (built from
 * <name>.cpp by modes/sdk/build_code.sh, or written from blocks by the app),
 * loaded here with dlopen.  Its jm_mode_def points at the callbacks of
 * modes/sdk/jjp_mode.h; its jm_* calls land below, on the mode whose callback
 * is running (code_cur), all on the game's proc thread like the rest of a mode.
 * The .so links no library: its few libc calls and our jm_* resolve against
 * the game's process, so it loads whatever glibc the image has. */
static pm_t *code_cur;
#define JMAPI __attribute__((visibility("default")))

/* The game's names its code uses: its switches must be wrapped and its coils
 * resolved at install, like the ones a .mode file names, so they are read off
 * the library's own string literals (a C++ "switch_x" is one in .rodata). */
static int every_switch_add(void);
/* the string at s, inside a built mode: 1 = one of the game's switches, 2 = a coil, 0 = neither. *end*: the file's */
static int code_name_kind(const char *s, const char *end)
{
    int is_sw = !strncmp(s, "switch_", 7) || !strncmp(s, "dswitch_", 8), is_co = !strncmp(s, "coil_", 5);
    if (!is_sw && !is_co) return 0;
    size_t L = 0;
    while (s + L < end && ((s[L] >= 'a' && s[L] <= 'z') || (s[L] >= 'A' && s[L] <= 'Z') || (s[L] >= '0' && s[L] <= '9') || s[L] == '_')) L++;
    return s[L] || L < 8 || L >= 95 ? 0 : is_sw ? 1 : 2;      /* the whole string is one name */
}

static void code_names(pm_t *m, const char *path)
{
    FILE *f = fopen(path, "rb");
    if (!f) return;
    static char buf[1 << 20];
    size_t n = fread(buf, 1, sizeof buf - 1, f);
    fclose(f);
    buf[n] = 0;
    int nsw = 0, nco = 0, every = 0;
    for (size_t i = 0; i + 6 < n; i++) {
        if (i && buf[i - 1]) continue;                      /* a string's start: after a NUL */
        if (!strcmp(buf + i, "jm:every_switch")) { every = 1; continue; }   /* JM_HEARS_EVERY_SWITCH (PAD-2040) */
        if (!strcmp(buf + i, "jm_saved_put") && !sv_on && !sv_said) { sv_on = 1; lg("%s: its code saves progress: the SAVED PROGRESS row is on", m->file); continue; }   /* PAD-2133 */
        int kind = code_name_kind(buf + i, buf + n);
        if (!kind) continue;
        if (!sym(buf + i)) { lg("%s: its code names %s, which this game does not have", m->file, buf + i); continue; }
        if (kind == 1) { if (sw_index(buf + i) >= 0) nsw++; }
        else if (coil_index(buf + i) >= 0) nco++;
    }
    if (nsw || nco) lg("%s: its code uses %d switch(es) and %d coil(s) of the game's", m->file, nsw, nco);
    if (every) {
        int got = every_switch_add();
        if (got < 0) lg("%s: its code hears every switch, but this game has no switch_table: only the ones it names", m->file);
        else lg("%s: its code hears every switch: %d of the game's (%d wrapped in all)", m->file, got, nwsw);
    }
}

static int load_code(pm_t *m)
{
    char path[700];
    snprintf(path, sizeof path, "%s/%s.so", moddir, m->code);
    void *h = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!h) { lg("%s: FAIL - its code %s.so did not load: %s", m->file, m->code, dlerror()); return 0; }
    const struct jm_mode **def = (const struct jm_mode **)dlsym(h, "jm_mode_def");
    if (!def || !*def) { lg("%s: FAIL - %s.so has no JM_REGISTER (jm_mode_def)", m->file, m->code); return 0; }
    /* API 2 (PAD-1512) added game_mode at the struct's end: a library built for 1 has no such field
     * and is read only up to idle (every read of game_mode checks api >= 2 first) */
    if ((*def)->api < 1 || (*def)->api > JM_API) { lg("%s: FAIL - %s.so is for mode API %d, this runtime takes 1-%d", m->file, m->code, (*def)->api, JM_API); return 0; }
    m->cm = *def;
    code_names(m, path);
    lg("%s: its code %s.so (API %d):%s%s%s%s%s%s%s", m->file, m->code, m->cm->api, m->cm->start ? " start" : "", m->cm->shot ? " shot" : "",
       m->cm->scored ? " scored" : "", m->cm->tick ? " tick" : "", m->cm->end ? " end" : "", m->cm->idle ? " idle" : "",
       m->cm->api >= 2 && m->cm->game_mode ? " game_mode" : "");
    if (m->cm->api >= 14 && (m->cm->always || m->cm->ball || m->cm->button))   /* PAD-2040 */
        lg("%s: its code (API 14):%s%s%s", m->file, m->cm->always ? " always" : "", m->cm->ball ? " ball" : "", m->cm->button ? " button" : "");
    if (m->cm->api >= 15 && m->cm->place)                                       /* PAD-2042 */
        lg("%s: its code (API 15): place, in place of the game's%s", m->file, m->cm->place_of ? m->cm->place_of : " (none named)");
    return 1;
}

/* a callback of its code, with the jm_* calls pointed at it */
#define CODE_CALL(m, cb, ...) do { pm_t *was_ = code_cur; code_cur = (m); (m)->cm->cb(__VA_ARGS__); code_cur = was_; } while (0)

/* PAD-2042: the game's own start, as the gate would have let it through */
static void place_game_start(void *self, hvt_t *h, int re, const char *why)
{
    uintptr_t f = re && h->orig_re ? h->orig_re : h->orig;
    void *was = place_letting;
    place_letting = self;
    int r = fg_call(f, self);               /* PAD-2445: past the function gate too */
    place_letting = was;
    lg("game %s %s (%s) start: %s - %s", h->mb ? "multiball" : "mode", object_name(self), class_name(h->vt), why,
       r ? "went ahead" : "declined by the game");
}

/* PAD-2042: the held-off game starts: each claiming program's place(), then ours or the game's; and a let-run
 * game mode once ours is over */
static void place_tick(int ig)
{
    int n = nplace_q;
    if (n) {
        struct place_ev q[MAX_PLACE_Q];
        memcpy(q, place_q, sizeof q);
        nplace_q = 0;
        for (int e = 0; e < n; e++) {
            char k1[200], k2[200];
            snprintf(k1, sizeof k1, " %s ", q[e].name);
            snprintf(k2, sizeof k2, " %s ", q[e].cls);
            if (!ig) { lg("the game's %s: the ball ended before it was decided - not started", q[e].name); continue; }
            place_pass_asked = 0;
            int started = -1;
            for (int k = 0; k < npm; k++) {
                pm_t *m = &pms[k];
                if (!place_claims(m, k1, k2)) continue;
                int was = running(m) || m->pending;
                lg("\"%s\" code: place(%s, %s)", m->name, q[e].name, q[e].cls);
                place_in_cb = 1;
                CODE_CALL(m, place, q[e].name, q[e].cls);
                place_in_cb = 0;
                if (!was && m->pending && started < 0) started = k;
            }
            int slot = 0;
            for (int i = 0; i < 16; i++) {
                if (place_last[i].self == q[e].self) { slot = i; break; }
                if (place_last[i].at < place_last[slot].at) slot = i;
            }
            place_last[slot].self = q[e].self; place_last[slot].at = now_ms(); place_last[slot].by = started;
            if (started >= 0) {
                pm_t *m = &pms[started];
                if (!any_ours_running()) {
                    lg("\"%s\" starting: in place of the game's %s", m->name, q[e].name);
                    m->pending = NULL; m->count = 0;
                    start_mode(m, started);
                } else lg("\"%s\" start waits: another mode of ours runs (in place of the game's %s)", m->name, q[e].name);
            }
            if (place_pass_asked && started >= 0 && (running(&pms[started]) || pms[started].pending)) {
                pm_t *m = &pms[started];
                m->pass_obj = q[e].self; m->pass_h = q[e].h; m->pass_re = q[e].re; m->pass_ball = ball_serial;
                snprintf(m->pass_name, sizeof m->pass_name, "%s", q[e].name);
                lg("the game's %s starts when \"%s\" ends (let run)", q[e].name, m->name);
            } else if (place_pass_asked) {
                place_last[slot].at = 0;
                place_game_start(q[e].self, q[e].h, q[e].re, "let run now");
            } else if (started >= 0) lg("the game's %s: not started, ours runs in its place", q[e].name);
            else lg("the game's %s: not started (its place script started nothing and did not let it run)", q[e].name);
        }
    }
    for (int k = 0; k < npm; k++) {
        pm_t *m = &pms[k];
        if (!m->pass_obj || running(m) || m->pending) continue;
        void *o = m->pass_obj;
        m->pass_obj = NULL;
        if (!ig || m->pass_ball != ball_serial) { lg("the game's %s: not started after \"%s\" - the ball ended first", m->pass_name, m->name); continue; }
        for (int i = 0; i < 16; i++) if (place_last[i].self == o) place_last[i].at = 0;
        place_game_start(o, (hvt_t *)m->pass_h, m->pass_re, "after ours (let run)");
    }
}

/* the flippers off for any mode whose code has them off */
static int fl_code(const char *who)
{
    int off = 0;
    for (int i = 0; i < npm; i++) off |= pms[i].flip_off;
    return fl_set(FL_CODE, off, who);
}
static void code_started(pm_t *m)
{
    if (our_lb) for (int l = 0; l < m->ncl; l++) lamp_give_back(m->cl[l].o);   /* PAD-2040: lamps its code lit while idle */
    drawn_stop(m, "the mode starts");              /* PAD-2369 */
    m->gauge_n = 0; m->has_pnum = 0; m->gshow[0] = 0;
    m->ncl = 0; m->ctitle[0] = 0; m->started_at = m->code_tick_at = now_ms(); m->end_why = NULL;
    m->btn_take = 0;
    if (m->flip_off) { m->flip_off = 0; fl_code(m->name); }
    m->tick_ms = TICK_MS_DEFAULT;
    memset(m->sw_hits, 0, sizeof m->sw_hits);
    if (m->nall && player_up) {   /* PAD-1512: a start the player up qualified for uses up their start_all modes */
        int p = co_team(player_up());          /* PAD-2137: their side's, in co-op and teams */
        if (p >= 1 && p <= MAX_PLAYERS && __builtin_popcount(m->all_got[p]) >= m->all_need) {
            m->all_got[p] = 0;
            lg("\"%s\": player %d's start_all modes start again from none", m->name, p);
        }
    }
    if (m->cm && m->cm->start) CODE_CALL(m, start);
}
static void code_tick(pm_t *m)
{
    if (!m->cm || !m->cm->tick || m->paused || m->want_end) return;
    long t = now_ms();
    if (t - m->code_tick_at < (m->tick_ms > 0 ? m->tick_ms : TICK_MS_DEFAULT)) return;
    m->code_tick_at = t;
    CODE_CALL(m, tick);
}
static void code_over(pm_t *m, const char *why)
{
    if (m->cm && m->cm->end) CODE_CALL(m, end, why);
}

static pm_t *jm(const char *fn)
{
    if (!code_cur) lg("%s called outside a mode's callback: ignored", fn);
    return code_cur;
}
JMAPI void jm_log(const char *fmt, ...)
{
    char b[400]; va_list ap; va_start(ap, fmt); vsnprintf(b, sizeof b, fmt, ap); va_end(ap);
    lg("\"%s\" code: %s", code_cur ? code_cur->name : "?", b);
}
JMAPI void jm_score(long long pts)
{
    pm_t *m = jm("jm_score");
    if (!m || !running(m) || pts <= 0) return;
    pts = mode_score(m, pts);
    m->total += pts;
    lg("\"%s\" code scored %lld (mode total %lld)", m->name, pts, m->total);
}
JMAPI long long jm_total(void) { pm_t *m = jm("jm_total"); return m ? m->total : 0; }
JMAPI int jm_hits(void) { pm_t *m = jm("jm_hits"); return m ? m->hits : 0; }
JMAPI int jm_switch_hits(const char *sw)
{
    pm_t *m = jm("jm_switch_hits");
    int si = m && sw ? sw_index(sw) : -1;
    return si >= 0 ? m->sw_hits[si] : 0;
}
JMAPI int jm_seconds_left(void) { pm_t *m = jm("jm_seconds_left"); return m ? m->secs : 0; }
JMAPI void jm_set_seconds(int s)
{
    pm_t *m = jm("jm_set_seconds");
    if (!m || !running(m)) return;
    if (s < 1) s = 1;
    if (!engine_proc) ((vint_t)vslot(m->mode, VT_SET_TIME))(m->mode, s);
    m->secs = s;
    lg("\"%s\" code: the clock to %d s", m->name, s);
}
JMAPI void jm_add_seconds(int s) { pm_t *m = jm("jm_add_seconds"); if (m) jm_set_seconds(m->secs + s); }
JMAPI long jm_ms(void) { pm_t *m = jm("jm_ms"); return m && m->started_at ? now_ms() - m->started_at : 0; }
JMAPI int jm_running(void) { pm_t *m = jm("jm_running"); return m ? running(m) : 0; }
JMAPI void jm_end(void)
{
    pm_t *m = jm("jm_end");
    if (m && running(m)) end_mode(m, "its code");
}
JMAPI void jm_start(void)
{
    pm_t *m = jm("jm_start");
    if (!m || running(m) || m->pending) return;
    const char *no = start_blocked(m);
    if (no) { lg("\"%s\" code start: %s", m->name, no); return; }
    m->pending = "its code"; m->pending_log = 0;
    lg("\"%s\" start raised: its code", m->name);
}
/* API 18 (PAD-2240): another of our modes by its file's name without ".mode" ("villain_two"), NULL if none */
static pm_t *pm_named(const char *slug)
{
    size_t L = slug ? strlen(slug) : 0;
    for (int i = 0; L && i < npm; i++)
        if (!strncmp(pms[i].file, slug, L) && !strcmp(pms[i].file + L, ".mode")) return &pms[i];
    return NULL;
}
JMAPI void jm_start_mode(const char *slug)      /* API 18 (PAD-2240): start that mode at the next free moment */
{
    pm_t *me = jm("jm_start_mode"), *m = pm_named(slug);
    if (!me) return;
    if (!m) { lg("\"%s\" code: no mode \"%s\" to start", me->name, slug ? slug : ""); return; }
    if (m == me) { jm_start(); return; }
    if (running(m) || m->pending) return;
    const char *no = start_blocked(m);
    if (no) { lg("\"%s\" start asked by \"%s\": %s", m->name, me->name, no); return; }
    m->pending = "another mode"; m->pending_log = 0;
    lg("\"%s\" start raised: \"%s\" asked", m->name, me->name);
}
JMAPI void jm_end_mode(const char *slug)        /* API 18 (PAD-2240): end that mode now if it runs */
{
    pm_t *me = jm("jm_end_mode"), *m = pm_named(slug);
    if (!me) return;
    if (!m) { lg("\"%s\" code: no mode \"%s\" to end", me->name, slug ? slug : ""); return; }
    if (m == me) { jm_end(); return; }
    if (running(m)) end_mode(m, "another mode");
}
JMAPI void jm_place_pass(void)                  /* API 15 (PAD-2042) */
{
    pm_t *m = jm("jm_place_pass");
    if (!m) return;
    if (!place_in_cb) { lg("\"%s\" code: jm_place_pass outside place(): ignored", m->name); return; }
    place_pass_asked = 1;
    lg("\"%s\" code: let the game's mode run", m->name);
}
JMAPI void jm_title(const char *text)
{
    pm_t *m = jm("jm_title");
    if (m) snprintf(m->ctitle, sizeof m->ctitle, "%s", text ? text : "");
}
/* API 4 (PAD-1948): another video or picture of the mode folder from now on ("" = none).  The
 * frame pass makes the change: a video's bitmap is a GL texture of the render thread. */
JMAPI void jm_video(const char *file)
{
    pm_t *m = jm("jm_video");
    if (!m || !strcmp(m->vid_file, file ? file : "")) return;
    snprintf(m->vid_file, sizeof m->vid_file, "%s", file ? file : "");
    m->vid_swap = 1;
}
JMAPI void jm_picture(const char *file)
{
    pm_t *m = jm("jm_picture");
    if (!m || !strcmp(m->pic_file, file ? file : "")) return;
    snprintf(m->pic_file, sizeof m->pic_file, "%s", file ? file : "");
    m->pic_swap = 1;
}
/* API 5 (PAD-1948): the stage. */
static stage_t *stage_of(pm_t *m)
{
    if (m->stage) return m->stage;
    stage_t *st = m->stage = calloc(1, sizeof *st);
    for (int i = 0; i < ST_LAYERS; i++) {
        st->ly[i].at1[2] = st->ly[i].at1[3] = st->ly[i].at0[2] = st->ly[i].at0[3] = 100;
        st->ly[i].op0 = st->ly[i].op1 = 1;
    }
    for (int i = 0; i < ST_LINES; i++) {
        st_line_t *l = &st->ln[i];
        l->at[0] = 10; l->at[1] = 44; l->at[2] = 80; l->at[3] = 12; l->rgb = 0xffffff; l->op0 = l->op1 = 1; l->under = ST_LAYERS;
    }
    return st;
}
/* Everything off the stage: a mode's start, and the end of its linger. */
static void stage_clear(pm_t *m)
{
    stage_t *st = m->stage;
    if (!st) return;
    for (int i = 0; i < ST_LAYERS; i++) {
        st_layer_t *l = &st->ly[i];
        l->file[0] = 0; l->swap = 1;
        l->at0[0] = l->at0[1] = l->at1[0] = l->at1[1] = 0; l->at0[2] = l->at0[3] = l->at1[2] = l->at1[3] = 100;
        l->at_ms = l->op_ms = 0; l->op0 = l->op1 = 1;
    }
    for (int i = 0; i < ST_LINES; i++) { st->ln[i].text[0] = 0; st->ln[i].counting = 0; st->ln[i].op0 = st->ln[i].op1 = 1; st->ln[i].op_ms = 0; st->ln[i].under = ST_LAYERS; }
    st->panel_off = 0;
}
static float st_ease(long t0, int ms)
{
    if (ms <= 0) return 1;
    float t = (float)(now_ms() - t0) / ms;
    if (t <= 0) return 0;
    if (t >= 1) return 1;
    return t * t * (3 - 2 * t);
}
static float st_op(float a, float b, long t0, int ms) { return a + (b - a) * st_ease(t0, ms); }
static st_layer_t *jm_ly(const char *fn, int layer)
{
    pm_t *m = jm(fn);
    if (!m) return NULL;
    if (layer < 0 || layer >= ST_LAYERS) { lg("\"%s\" code: %s: no layer %d (0-%d)", m->name, fn, layer, ST_LAYERS - 1); return NULL; }
    return &stage_of(m)->ly[layer];
}
static st_line_t *jm_ln(const char *fn, int line)
{
    pm_t *m = jm(fn);
    if (!m) return NULL;
    if (line < 0 || line >= ST_LINES) { lg("\"%s\" code: %s: no text line %d (0-%d)", m->name, fn, line, ST_LINES - 1); return NULL; }
    return &stage_of(m)->ln[line];
}
JMAPI void jm_layer(int layer, const char *file, int how)
{
    st_layer_t *l = jm_ly("jm_layer", layer);
    if (!l) return;
    if (!l->swap) {                              /* PAD-1987: where and how it showed till now, for the cut */
        float e = st_ease(l->at_t0, l->at_ms);
        for (int k = 0; k < 4; k++) l->o_at[k] = l->at0[k] + (l->at1[k] - l->at0[k]) * e;
        l->o_op = st_op(l->op0, l->op1, l->op_t0, l->op_ms); l->o_saved = 1;
    }
    snprintf(l->file, sizeof l->file, "%s", file ? file : "");
    l->how = how; l->swap = 1;
    l->op0 = l->op1 = 1; l->op_ms = 0;
    lg("\"%s\" code: layer %d %s%s", code_cur->name, layer, *l->file ? l->file : "off",
       !*l->file ? "" : how == 2 ? " (loop)" : how == 1 ? " (once, its last frame stays)" : " (once)");
}
JMAPI void jm_layer_off(int layer) { if (jm_ly("jm_layer_off", layer)) jm_layer(layer, "", 0); }
JMAPI void jm_layer_at(int layer, float x, float y, float w, float h)
{
    st_layer_t *l = jm_ly("jm_layer_at", layer);
    if (!l) return;
    l->at0[0] = l->at1[0] = x; l->at0[1] = l->at1[1] = y; l->at0[2] = l->at1[2] = w; l->at0[3] = l->at1[3] = h;
    l->at_ms = 0;
}
JMAPI void jm_layer_move(int layer, float x, float y, float w, float h, int ms)
{
    st_layer_t *l = jm_ly("jm_layer_move", layer);
    if (!l) return;
    float e = st_ease(l->at_t0, l->at_ms);
    for (int k = 0; k < 4; k++) l->at0[k] += (l->at1[k] - l->at0[k]) * e;
    l->at1[0] = x; l->at1[1] = y; l->at1[2] = w; l->at1[3] = h;
    l->at_t0 = now_ms(); l->at_ms = ms > 0 ? ms : 0;
    if (ms <= 0) memcpy(l->at0, l->at1, sizeof l->at0);
}
JMAPI void jm_layer_fade(int layer, int percent, int ms)
{
    st_layer_t *l = jm_ly("jm_layer_fade", layer);
    if (!l) return;
    float to = percent < 0 ? 0 : percent > 100 ? 1 : percent / 100.0f;
    l->op0 = ms > 0 ? st_op(l->op0, l->op1, l->op_t0, l->op_ms) : to;
    l->op1 = to; l->op_t0 = now_ms(); l->op_ms = ms > 0 ? ms : 0;
}
JMAPI int jm_layer_busy(int layer)
{
    st_layer_t *l = jm_ly("jm_layer_busy", layer);
    if (!l || !*l->file) return 0;
    if (l->swap) return 1;                       /* asked, not on the screen yet */
    return l->vid && !l->vid->loop && !l->vid->ended && !l->vid->failed;
}
JMAPI void jm_text(int line, const char *text)
{
    st_line_t *l = jm_ln("jm_text", line);
    if (!l) return;
    snprintf(l->text, sizeof l->text, "%s", text ? text : "");
    l->counting = 0;
}
JMAPI void jm_text_at(int line, float x, float y, float w, float h)
{
    st_line_t *l = jm_ln("jm_text_at", line);
    if (l) { l->at[0] = x; l->at[1] = y; l->at[2] = w; l->at[3] = h; }
}
JMAPI void jm_text_look(int line, const char *font, unsigned rgb)
{
    st_line_t *l = jm_ln("jm_text_look", line);
    if (!l) return;
    l->rgb = rgb & 0xffffff;
    l->font = font && *font ? sym(font) : NULL;
    if (font && *font && !l->font) lg("\"%s\" code: jm_text_look: no font %s in this game (the built-in font)", code_cur->name, font);
}
JMAPI void jm_text_under(int line, int layer)
{
    st_line_t *l = jm_ln("jm_text_under", line);
    if (l) l->under = layer < 0 ? 0 : layer > ST_LAYERS ? ST_LAYERS : layer;
}
JMAPI void jm_text_fade(int line, int percent, int ms)
{
    st_line_t *l = jm_ln("jm_text_fade", line);
    if (!l) return;
    float to = percent < 0 ? 0 : percent > 100 ? 1 : percent / 100.0f;
    l->op0 = ms > 0 ? st_op(l->op0, l->op1, l->op_t0, l->op_ms) : to;
    l->op1 = to; l->op_t0 = now_ms(); l->op_ms = ms > 0 ? ms : 0;
}
JMAPI void jm_text_count(int line, long long from, long long to, int ms)
{
    st_line_t *l = jm_ln("jm_text_count", line);
    if (!l) return;
    l->n0 = from; l->n1 = to; l->n_t0 = now_ms(); l->n_ms = ms > 0 ? ms : 0; l->counting = 1;
}
JMAPI void jm_panel(int show)
{
    pm_t *m = jm("jm_panel");
    if (m) stage_of(m)->panel_off = !show;
}
JMAPI void jm_linger(int ms)
{
    pm_t *m = jm("jm_linger");
    if (!m) return;
    if (ms > 30000) ms = 30000;
    m->linger_until = ms > 0 ? now_ms() + ms : 0;
    lg("\"%s\" code: its stage stays %d ms after it ends", m->name, ms > 0 ? ms : 0);
}

JMAPI int jm_sound(const char *name)
{
    pm_t *m = jm("jm_sound");
    if (!m) return 0;
    for (int k = 0; name && k < m->nown; k++)           /* one of its sound_files (PAD-1948) */
        if (!strcmp(m->own[k].name, name)) { if (m->own[k].se) { sg_hint = m->own[k].name; play(m->own[k].se); sg_hint = NULL; } return m->own[k].se != NULL; }
    void *se = sym(name);
    if (!se) { lg("\"%s\" code: no sound called %s in this game", m->name, name ? name : "(null)"); return 0; }
    lg("\"%s\" code: sound %s", m->name, name);   /* PAD-1982: what a run says, and when */
    play(se);
    return 1;
}
/* A lamp of its code: found, or a new slot (NULL: no such lamp, or full). */
static struct code_lamp *code_lamp_slot(pm_t *m, const char *fn, const char *name, void **op)
{
    void *o = sym(name);
    if (!o || !lamp_like(o)) { lg("\"%s\" code: no lamp called %s in this game", m->name, name ? name : "(null)"); return NULL; }
    if (!m->cl && !(m->cl = calloc(MAX_CODE_LAMPS, sizeof *m->cl))) return NULL;
    int i = 0;
    while (i < m->ncl && m->cl[i].o != o) i++;
    if (i == m->ncl) {
        if (m->ncl >= MAX_CODE_LAMPS) { lg("\"%s\" code: %s: more than %d lamps lit", m->name, fn, MAX_CODE_LAMPS); return NULL; }
        m->ncl++; memset(&m->cl[i], 0, sizeof m->cl[i]);
    }
    *op = o;
    return &m->cl[i];
}
static int code_lamp_set(const char *fn, const char *name, unsigned rgb, int blink, int fade_ms)
{
    pm_t *m = jm(fn);
    if (!m) return 0;
    void *o = NULL;
    struct code_lamp *c = code_lamp_slot(m, fn, name, &o);
    if (!c) return 0;
    long t = now_ms();
    if (lamp_trace < 0) lamp_trace = getenv("JJP_MODS_TRACE_LAMPS") != NULL;
    if (lamp_trace && (c->o != o || c->rgb != (rgb & 0xffffff)))     /* a recording's lamp strip (PAD-1948) */
        lg("\"%s\" code: lamp %s %06x%s", m->name, name, rgb & 0xffffff, fade_ms > 0 ? " (fading)" : "");
    c->from = c->o ? code_lamp_now(c, t) : 0;
    c->o = o; c->rgb = rgb & 0xffffff; c->blink = blink < 0 ? 0 : blink;
    c->fade_ms = fade_ms > 0 ? fade_ms : 0; c->t0 = t;
    return 1;
}
JMAPI int jm_lamp(const char *name, unsigned rgb, int blink)
{
    return code_lamp_set("jm_lamp", name, rgb, blink, 0);
}
JMAPI int jm_lamp_fade(const char *name, unsigned rgb, int ms)
{
    return code_lamp_set("jm_lamp_fade", name, rgb, 0, ms);
}
JMAPI void jm_lamp_off(const char *name)
{
    pm_t *m = jm("jm_lamp_off");
    void *o = m ? sym(name) : NULL;
    for (int i = 0; o && i < m->ncl; i++)
        if (m->cl[i].o == o) {
            if (lamp_trace > 0) lg("\"%s\" code: lamp %s off", m->name, name);
            if (our_lb) lamp_give_back(o);
            m->cl[i] = m->cl[--m->ncl];
            return;
        }
}
JMAPI int jm_lamp_fitted(const char *name)
{
    pm_t *m = jm("jm_lamp_fitted");
    void *o = m && name ? sym(name) : NULL;
    return o && lamp_like(o) && lamp_fitted(o);
}
JMAPI int jm_tick_rate(int per_second)
{
    pm_t *m = jm("jm_tick_rate");
    if (!m) return 0;
    if (per_second < 1) per_second = 1;
    if (per_second > 60) per_second = 60;
    m->tick_ms = 1000 / per_second;
    return 1000 / m->tick_ms;
}
static struct strip *strip_of(pm_t *m, int k, const char *fn)
{
    if (k < 0 || k >= MAX_STRIPS) { lg("\"%s\" code: %s: strip %d (0-%d)", m->name, fn, k, MAX_STRIPS - 1); return NULL; }
    if (!m->st && !(m->st = calloc(MAX_STRIPS, sizeof *m->st))) return NULL;
    return &m->st[k];
}
/* One lamp onto the end of a strip; 1 if it is fitted and was added. */
static int strip_push(struct strip *s, const char *name)
{
    void *o = sym(name);
    if (!o || !lamp_like(o)) return 0;
    if (!lamp_fitted(o) || s->n >= MAX_STRIP_LAMPS) return 0;
    for (int i = 0; i < s->n; i++) if (s->o[i] == o) return 0;
    s->o[s->n] = o; s->shown[s->n] = s->snap[s->n] = 0; s->spark_at[s->n] = -100000;
    s->n++;
    return 1;
}
JMAPI int jm_strip(int k, const char *pattern, int first, int last)
{
    pm_t *m = jm("jm_strip");
    struct strip *s = m ? strip_of(m, k, "jm_strip") : NULL;
    if (!s || !pattern) return 0;
    for (int i = 0; i < s->n; i++) lamp_give_back(s->o[i]);
    s->n = 0; s->fx = 0; s->c1 = s->c2 = 0; s->ms = 1000; s->size = 1; s->t0 = now_ms(); s->xf_ms = 0;
    snprintf(s->what, sizeof s->what, "%s", pattern);
    int named = 0, step = last >= first ? 1 : -1;
    char nm[96];
    if (!strchr(pattern, '%')) { named = 1; strip_push(s, pattern); }
    else
        for (int i = first; ; i += step) {
            snprintf(nm, sizeof nm, pattern, i);
            if (sym(nm)) named++;
            strip_push(s, nm);
            if (i == last || s->n >= MAX_STRIP_LAMPS) break;
        }
    lg("\"%s\" code: strip %d = %s: %d lamps, %d of them on this machine", m->name, k, pattern, named, s->n);
    return s->n;
}
JMAPI int jm_strip_add(int k, const char *name)
{
    pm_t *m = jm("jm_strip_add");
    struct strip *s = m ? strip_of(m, k, "jm_strip_add") : NULL;
    return s && name ? strip_push(s, name) : 0;
}
JMAPI void jm_strip_fx(int k, int fx, unsigned rgb, unsigned rgb2, int ms, int size)
{
    pm_t *m = jm("jm_strip_fx");
    struct strip *s = m ? strip_of(m, k, "jm_strip_fx") : NULL;
    if (!s) return;
    if (fx < 0 || fx > 8) { lg("\"%s\" code: jm_strip_fx: no effect %d", m->name, fx); return; }
    for (int i = 0; i < s->n; i++) s->snap[i] = s->shown[i];
    s->fx = fx; s->c1 = rgb & 0xffffff; s->c2 = rgb2 & 0xffffff;
    s->ms = ms > 0 ? ms : 1000; s->size = size > 0 ? size : 1;
    s->t0 = now_ms();
    s->xf_ms = fx == 1 ? (ms > 0 ? ms : 0) : 200;   /* a fill fades over its ms; the rest fade in quickly */
    if (lamp_trace > 0) lg("\"%s\" code: strip %d effect %d %06x %06x %d ms size %d", m->name, k, fx, s->c1, s->c2, s->ms, s->size);
}
/* PAD-2369 (API 19): what Spike 2's Play a light show, Fill the gauge and Show on the panel blocks do. */
JMAPI int jm_show(const struct jm_show_step *steps, int n, int repeat)
{
    pm_t *m = jm("jm_show");
    if (!m) return 0;
    drawn_stop(m, "another starts");
    if (!steps || n < 1) return 0;
    if (!our_lb) { lg("\"%s\" code: jm_show: no lamps on this game", m->name); return 0; }
    drawn_find();
    if (!ndrawn) { lg("\"%s\" code: jm_show: no lamp of this game says where it is", m->name); return 0; }
    if (n > 64) n = 64;
    if (n > m->dr.cap) {
        bs_step_t *p = realloc(m->dr.steps, n * sizeof *p);
        if (!p) return 0;
        m->dr.steps = p; m->dr.cap = n;
    }
    m->dr.n = 0;
    for (int i = 0; i < n; i++) {
        const struct jm_show_step *a = &steps[i];
        if (a->fx < 0 || a->fx >= BS_COUNT) continue;
        m->dr.steps[m->dr.n++] = (bs_step_t){ .fx = a->fx, .ms = a->ms < 50 ? 50 : a->ms, .x = a->x, .y = a->y, .rate = a->rate,
                                              .gi = a->gi, .blend = a->blend, .a = a->rgb, .b = a->rgb2 };
    }
    if (!m->dr.n) return 0;
    bs_start(&m->dr.run, repeat, running(m), now_ms() / 1000.0);
    lg("\"%s\": drawn light show, %d step(s) over %d lamps, %s", m->name, m->dr.n, ndrawn,
       m->dr.run.forever ? "until the mode ends" : m->dr.run.left > 1 ? "more than once" : "once");
    return 1;
}
JMAPI void jm_game_show(const char *name)
{
    pm_t *m = jm("jm_game_show");
    if (m && name) snprintf(m->gshow, sizeof m->gshow, "%s", name);
}
JMAPI void jm_gauge(long long level, int of, unsigned rgb)
{
    pm_t *m = jm("jm_gauge");
    if (!m) return;
    of = of < 0 ? 0 : of > 12 ? 12 : of;
    if (m->gauge_n != of || m->gauge_v != level) lg("\"%s\": gauge %lld of %d", m->name, level, of);
    m->gauge_v = level; m->gauge_rgb = rgb & 0xffffff; m->gauge_n = of;
}
JMAPI void jm_progress(long long value)
{
    pm_t *m = jm("jm_progress");
    if (!m) return;
    if (!m->has_pnum || m->pnum != value) lg("\"%s\": the panel's number is %lld", m->name, value);
    m->pnum = value; m->has_pnum = 1;
}

JMAPI void jm_strip_off(int k)
{
    pm_t *m = jm("jm_strip_off");
    struct strip *s = m ? strip_of(m, k, "jm_strip_off") : NULL;
    if (!s) return;
    for (int i = 0; i < s->n; i++) lamp_give_back(s->o[i]);
    s->n = 0;
}
JMAPI int jm_coil(const char *name, int ms)
{
    pm_t *m = jm("jm_coil");
    if (!m) return 0;
    int ci = coil_index(name);
    if (ci < 0) { lg("\"%s\" code: %s is not a coil a mode may fire on this game", m->name, name ? name : "(null)"); return 0; }
    coil_fire(m, ci, ms, "its code");
    return 1;
}
/* PAD-2691: "switch_a switch_b": the switches made while its targets are down ("": fired once, never looked at) */
JMAPI int jm_drop(int up, const char *coil, const char *switches)
{
    pm_t *m = jm("jm_drop");
    if (!m) return 0;
    int ci = coil_index(coil ? coil : "");
    if (ci < 0) { lg("\"%s\" code: %s is not a coil a mode may fire on this game", m->name, coil ? coil : "(null)"); return 0; }
    const volatile unsigned char *sw[DROP_SW];
    char all[512], *save = NULL;
    int n = 0;
    snprintf(all, sizeof all, "%s", switches ? switches : "");
    for (char *w = strtok_r(all, " ,", &save); w && n < DROP_SW; w = strtok_r(NULL, " ,", &save)) {
        sw[n] = sym(w);
        if (!sw[n]) { lg("\"%s\" code: jm_drop: no switch called %s in this game", m->name, w); return 0; }
        n++;
    }
    drop_ask(m, up != 0, ci, n, sw);
    return 1;
}
/* PAD-2789: a mode's jm_drop is knocking this target down: its switch is no ball's hit.  An entry stays in the queue for a
 * second after its coil fires, so the switch it makes always comes while it is there. */
JMAPI int jm_drop_moving(const char *sw)
{
    const volatile unsigned char *o = sw && *sw ? sym(sw) : NULL;
    for (int k = 0; o && k < DROPS_MAX; k++) {
        if (!dropq[k].m || dropq[k].up || !dropq[k].tries) continue;
        for (int s = 0; s < dropq[k].n; s++) if (dropq[k].sw[s] == o) return 1;
    }
    return 0;
}
/* PAD-2748: are the drop targets on these switches up, partly down or down (JM_DROP_*); -1 a switch is not this game's */
JMAPI int jm_drop_state(const char *switches)
{
    static int said;
    char all[512], *save = NULL;
    int n = 0, down = 0;
    snprintf(all, sizeof all, "%s", switches ? switches : "");
    for (char *w = strtok_r(all, " ,", &save); w; w = strtok_r(NULL, " ,", &save), n++) {
        const volatile unsigned char *o = sym(w);
        if (!o) {
            if (!said++) lg("code: jm_drop_state: no switch called %s in this game", w);
            return -1;
        }
        down += SWITCH_ACTIVE(o);
    }
    return !n ? -1 : down == n ? JM_DROP_DOWN : down ? JM_DROP_SOME : JM_DROP_UP;
}
JMAPI int jm_multiball(int balls, int save)
{
    pm_t *m = jm("jm_multiball");
    if (!m || !running(m) || balls < 2 || balls > 6) return 0;
    m->mb_balls = balls; m->mb_save = m->b_mb_save = save < 0 ? 0 : save > 120 ? 120 : save;
    serve_multiball(m, "its code");
    return 1;
}
/* PAD-1971: which of the game's own sounds are heard from now on, this run: "all", "none" or the channels heard
 * ("fx", "fx speech"...); "" = the form's game_sounds again.  Its own sounds and music always play. */
JMAPI void jm_game_sounds(const char *which)
{
    pm_t *m = jm("jm_game_sounds");
    if (!m) return;
    m->gs_now = which && *which ? sg_parse(m->file, which) : m->gs_key;
    lg("\"%s\" code: the game's sounds heard: %s", m->name, sg_words(m->gs_now));
    sg_apply("its code");
}
/* PAD-1982: how much of the music a callout's dip keeps from now on, this run: 0 = the game's own dip, 100 = no dip,
 * 70 = a light one; -1 = the form's music_duck again. */
JMAPI int jm_music_duck(int keep_pct)
{
    pm_t *m = jm("jm_music_duck");
    if (!m) return 0;
    m->duck_now = keep_pct < 0 ? m->duck_key : keep_pct > 100 ? 100 : keep_pct;
    lg("\"%s\" code: music_duck %d (the share of the music a callout's dip keeps)", m->name, m->duck_now);
    return 1;
}
/* PAD-1971: 1 = no ball moves (every kick the game asks for is kept, its launch button is its own, the ball search
 * waits); 0 = the ball goes on, the kicks kept are made now.  Its end lets go too. */
JMAPI int jm_hold_ball(int on)
{
    pm_t *m = jm("jm_hold_ball");
    if (!m || (on && !running(m))) return 0;
    hold_ball(m, on, "its code");
    return 1;
}
JMAPI int jm_ball_save(int s)
{
    pm_t *m = jm("jm_ball_save");
    if (!m || !running(m) || s < 1) return 0;
    m->ball_save = m->b_ball_save = s > 120 ? 120 : s;
    ball_save_start(m);
    return 1;
}

/* ---- the game's modes played; a game type (PAD-1512) -----------------------------
 * start_all: a mode starts once the player up has played every one of a list of the
 * game's modes and multiballs this game (or start_all_count of them): the wizard-mode
 * rule, as Godfather's cut Kiss the Ring meant it (its 16 stained-glass panes, the 12
 * jobs and 4 multiballs).  Played = the game started it for that player: one of the
 * game's Mode or MultiballRule objects whose is_running went from false to true with a
 * ball in play (on the proc engine, one of its mode procs coming up).  They are read
 * from the start-rule tick on the game's proc thread; nothing of the game's changes.
 * A mode's code hears every such start and end (game_mode) and can ask what the
 * player up has played (jm_played).  A progress board (progress lines: a picture per
 * start_all mode, lit or not) shows for progress_seconds when a game mode that lit a
 * new one ends, and at a ball's start once one is lit.
 *
 * A game type (game_type) is a mode picked on a menu of ours in attract, as Stern's
 * start menu is: hold both flipper buttons for a second, flippers to choose, Start to
 * play.  A game started with it picked starts that mode on each player's first ball.
 * The buttons are read through the engine's own jjpe_is_left/right_flipper_pressed. */
typedef struct { void *o; const char *name, *cls; int gm; unsigned char mb, was, bg; unsigned played; } trk_t;
#define MAX_TRK 320
static trk_t trk[MAX_TRK];
static int ntrk, trk_on, trk_mbs;
static long bg_snapshot_at;                  /* per_frame's always-on window (defined with it, below) */
static int mb_isr_off = -1;                 /* MultiballRule::is_running's slot, from the vptr */
static uintptr_t mb_vts[MAX_MODE_VTS]; static int nmbvt;

static int trk_is(const trk_t *t, const char *name) { return !strcmp(t->name, name) || !strcmp(t->cls, name); }
static int trk_running(const trk_t *t)
{
    if (!t->mb) return gm_running(t->gm);
    if (*(uintptr_t *)t->o == 0) return 0;
    return ((vbool_t)vslot(t->o, mb_isr_off))(t->o) & 0xff;
}
/* A game multiball running (not one of the title's always-on ones), or NULL.  Before PAD-1512 a
 * game multiball was seen only once a second ball came into play; its MultiballRule says so at once. */
static const char *mb_busy(void)
{
    for (int i = 0; trk_on && i < ntrk; i++)
        if (trk[i].mb && !trk[i].bg && trk_running(&trk[i])) return trk[i].name;
    return NULL;
}
static int player_now(void) { int p = player_up ? player_up() : 0; return p >= 1 && p <= MAX_PLAYERS ? p : 0; }

static void cb_mb_vts(const char *name, uintptr_t a, size_t sz)
{
    if (strncmp(name, "_ZTV", 4) || sz < 32 || nmbvt >= MAX_MODE_VTS) return;
    if (derives(((uintptr_t *)a)[1], ti_mbr, 0)) mb_vts[nmbvt++] = a + 16;
}
static void cb_mb_objs(const char *name, uintptr_t a, size_t sz)
{
    if (sz < 0x40 || ntrk >= MAX_TRK || !strncmp(name, "_ZT", 3)) return;
    uintptr_t w = *(uintptr_t *)a;
    for (int i = 0; i < nmbvt; i++)
        if (w == mb_vts[i]) {
            trk_t *t = &trk[ntrk++];
            t->o = (void *)a; t->name = name; t->cls = class_name(w); t->gm = -1; t->mb = 1; trk_mbs++;
            return;
        }
}

static int wants_played(void)
{
    for (int i = 0; i < npm; i++) if (pms[i].nall || (pms[i].cm && pms[i].cm->api >= 2)) return 1;
    return 0;
}

static void track_init(void)
{
    if (!wants_played()) return;
    for (int i = 0; i < ngm && ntrk < MAX_TRK; i++) {
        trk_t *t = &trk[ntrk++];
        t->o = gmodes[i]; t->name = gmode_sym[i]; t->gm = i;
        t->cls = gmode_isproc[i] ? gmode_sym[i] : class_name(*(uintptr_t *)gmodes[i]);
    }
    if (!engine_proc) {            /* the multiballs: MultiballRule objects, found by the game's typeinfo */
        if (!ti_mode) types_init();
        mb_isr_off = byte_off_in("_ZTV13MultiballRule", "_ZN13MultiballRule10is_runningEv");
        if (ti_mbr && si_ti_vt && mb_isr_off >= 0) { walk_dynsym(cb_mb_vts); walk_dynsym(cb_mb_objs); }
        else lg("played: no MultiballRule::is_running on this title (typeinfo %p, slot %d): its multiballs are not watched",
                (void *)ti_mbr, mb_isr_off);
    }
    trk_on = 1;
    char names[2048]; size_t o = 0; names[0] = 0;
    for (int i = 0; i < ntrk && o < sizeof names - 120; i++)
        o += snprintf(names + o, sizeof names - o, " %s(%s)", trk[i].name, trk[i].cls);
    lg("played: watching %d game mode(s) and %d multiball(s):%s", ntrk - trk_mbs, trk_mbs, names);
    for (int k = 0; k < npm; k++)
        for (int a = 0; a < pms[k].nall; a++) {
            int hit = 0;
            for (int i = 0; i < ntrk; i++) hit += trk_is(&trk[i], pms[k].all_name[a]);
            if (!hit) lg("\"%s\": start_all %s is no game mode or multiball of this title: it can never be played",
                         pms[k].name, pms[k].all_name[a]);
        }
}

/* A start raised now, past start_count (start_all and game_type count on their own). */
static int raise_now(pm_t *m, const char *why)
{
    const char *no = start_blocked(m);
    if (no) { lg("\"%s\" %s: not started - %s", m->name, why, no); return 0; }
    if (running(m) || m->pending) return 0;
    m->pending = why; m->pending_log = 0; m->at_hit = 0; m->pending_player = co_side();
    lg("\"%s\" start raised: %s", m->name, why);
    return 1;
}

static void show_progress(pm_t *m, const char *why)
{
    if (!m->nprog) return;
    m->prog_until = now_ms() + m->prog_secs * 1000L;
    lg("\"%s\": progress board for %d s (%s)", m->name, m->prog_secs, why);
}

static void all_check(pm_t *m, int p, const char *why)
{
    if (!m->nall || !p || __builtin_popcount(m->all_got[p]) < m->all_need) return;
    static char w[MAX_MODES][96];
    snprintf(w[m - pms], sizeof w[0], "player %d played %d of the %d start_all modes (%s)", p, m->all_need, m->nall, why);
    raise_now(m, w[m - pms]);
}

/* mu held, on the game's proc thread (starts_tick) */
static void track_tick(int ig)
{
    if (!trk_on) return;
    int p = co_side();                         /* PAD-2137: what a side played, in co-op and teams */
    for (int i = 0; i < ntrk; i++) {
        trk_t *t = &trk[i];
        if (t->bg || (t->gm >= 0 && (is_ours(t->o) || gmode_bg[t->gm]))) continue;     /* ours, or always on */
        int r = trk_running(t);
        if (r == t->was) continue;
        /* a game mode up in a ball's first two seconds may be one of the title's always-on ones:
         * it is looked at again once per_frame has said (gmode_bg) */
        if (r && bg_snapshot_at >= 0) continue;
        t->was = (unsigned char)r;
        if (r && !ig) continue;              /* a start counts only with a ball in play (ends: the ball's end too) */
        if (r && p) t->played |= 1u << p;
        lg("game %s %s (%s) %s (player %d)", t->mb ? "multiball" : "mode", t->name, t->cls, r ? "started" : "ended", p);
        for (int k = 0; k < npm; k++) {
            pm_t *m = &pms[k];
            if (m->cm && m->cm->api >= 2 && m->cm->game_mode) CODE_CALL(m, game_mode, t->name, t->cls, r);
            if (!r) {
                if (m->prog_lit_by == t) { m->prog_lit_by = NULL; show_progress(m, "a game mode that lit a pane ended"); }
                continue;
            }
            if (!m->nall || !p) continue;
            for (int a = 0; a < m->nall; a++) {
                if (!trk_is(t, m->all_name[a]) || (m->all_got[p] & (1u << a))) continue;
                m->all_got[p] |= 1u << a;
                lg("\"%s\": player %d played %s - %d of %d (start_all)", m->name, p, m->all_name[a],
                   __builtin_popcount(m->all_got[p]), m->all_need);
                if (m->nprog) m->prog_lit_by = t;
            }
            all_check(m, p, t->name);
        }
    }
}

/* ---- the game type menu (render thread, mu held) ---- */
static int gt_idx[MAX_MODES];              /* the modes with a game_type, in load order */
static int gt_is_open(void);
static int gt_open, gt_sel, gt_wait, gt_l, gt_r, gt_pick = -1, gt_left_sel;   /* gt_pick: declared above holder() too */
static long gt_both_since, gt_input_at, gt_left_at;
static unsigned gt_first;                  /* bit p: player p's first ball had its game type start */
static long gt_cover_until;                /* PAD-1987: black until the picked game type's mode is on the screen */
static volatile int attract_st = -1;       /* the game's state in attract (its HookAttractModeStart_) */
static int (*btn_l)(void), (*btn_r)(void);
/* PAD-1992: a challenge game (a game type whose mode has game_over / score_table) */
static int ch_player;                      /* the player whose challenge is on */
static pm_t *ch_mode;                      /* the challenge this game was (its table) */
static int ch_game_ended;                  /* a challenge game has ended: its table shows once attract is back */
static int *gf_ball, *gf_xball, *gf_left;
static int (*gf_reserve)(void);            /* game_flow_game_is_reserve_balls: the game goes by balls left, not the ball number */   /* gf_left: the game's balls left per player (reserve balls play) */            /* the game's ball number (game_flow_get_ball_in_play's), ExtraBall::extra_ball_counter */
static int (*gf_players)(void), (*gf_bpg)(void), (*ini_active)(void);
/* its table in attract (render thread, mu held) */
static pm_t *ts_show;                      /* the table on the screen now */
static long ts_show_until, ts_next_at;
static int ts_hl = -1, ts_in_attract, ts_turn;
static void ch_game_start(void);

static volatile int attract_hooked;         /* the hook has fired: attract_st is the game's word (PAD-1805) */
static volatile int ch_in_game;              /* PAD-1992: a challenge game is on, from its start till attract */
static volatile int ts_game;                 /* PAD-2536: any game is on, from its start till attract */
static int hk_attract(void *a) { (void)a; if (state_get) { attract_st = state_get(); attract_hooked = 1; } ch_in_game = 0; ts_game = 0; return 0; }
static int hk_diag(void *a) { (void)a; attract_st = -2; lg("game type: the service menu - no menu of ours until attract"); return 0; }

/* PAD-2028: with the menu open, the cabinet's Action button starts the game as Start does.  Its press is not the
 * game's: the game's own Start dispatch is called in its place (switch thread), so the game asks for credits and
 * starts exactly as from Start, and the game leaving attract is the menu's pick as ever (menu_frame).  Titles with
 * no Action button (Start is their third button) have nothing to change.  The menu closed: Action is the game's */
static int gt_act_si = -1;                 /* dswitch_action_button's shot slot (wrapped), or -1 */
static void *gt_start_obj;                 /* dswitch_start: its dispatch read at each press (+0x10, as wrapped) */
static const char *gt_label(int sel);
static int gt_swallow(int si, unsigned a)
{
    if (si != gt_act_si || !gt_start_obj || !__atomic_load_n(&gt_open, __ATOMIC_SEQ_CST)) return 0;
    swd_t start = (swd_t)__atomic_load_n((void **)((char *)gt_start_obj + 0x10), __ATOMIC_SEQ_CST);
    if (!start) return 0;
    int sel = __atomic_load_n(&gt_sel, __ATOMIC_SEQ_CST);
    lg("game type menu: Action pressed with %s picked - the game's Start (dispatch %u)",
       gt_label(sel), a);
    start(a);
    return 1;
}

/* ==== PAD-2132: practice mode ========================================================================
 *
 * title.cfg `practice = on` adds a PRACTICE MODE row (On by default), PRACTICE BALL SAVE (Off, 5-60 s) and
 * PRACTICE AUTO QUIT (Off, 5-120 s, 15 by default).  With the row On the game type menu (both flippers held a
 * second in attract) gets a "PRACTICE: <mode>" line for each of our modes and each of the game's own (a game
 * mode object with a start of its own; not one that is always on, not a proc), and opens with no game type too.
 * A game started on one is a practice game: each player's first ball is their only one (as a challenge's,
 * ch_left_none), the mode starts at its start, and 1.5 s after it ends the flippers go off (as a tilt) so the
 * ball drains and the next player's practice comes, then the game ends.  Auto quit ends it the same way when
 * no flipper is pressed for its seconds.  A practice game goes on none of the game's high score tables
 * (ch_in_game) and the score feed posts no report of it.  Back in attract the menu opens again on the same
 * pick: Start plays it again.  MODES.md "Practice mode". */
#define PR_HELP "Lets a player pick one mode to play."              /* mkjjpmodes.py PRACTICE_ROW, word for word */
#define PRS_HELP "Ball save seconds for each practice ball."        /* PRACTICE_SAVE_ROW */
#define PRQ_HELP "Seconds with no flipper before practice ends."    /* PRACTICE_QUIT_ROW */
#define PR_SAVE_STEP 5
#define PR_SAVE_TOP 60
#define PR_SAVE_MOST 120                     /* core/practice.py SAVE_MOST: never a longer save than this */
#define PR_QUIT_STEP 5
#define PR_QUIT_TOP 120
#define PR_QUIT_DEFAULT 15
#define PR_END_QUIET_MS 1500                 /* the mode over: this long, then the flippers go off */
#define PR_MAX (MAX_MODES + 96)
#define PR_WINDOW 12                         /* the menu's lines on the screen at once */
static struct { int pm, gm; char name[40]; } pr_t[PR_MAX];   /* the practice lines: ours (pm) or the game's (gm) */
static int npr;                              /* on the menu now (pr_build) */
static int pr_pick = -1;                     /* this game's practice line, or -1: not a practice game */
static int pr_again_pm = -1, pr_again_gm = -1;   /* the practice game just played: the mode to open the menu on */
static int pr_player, pr_seen, pr_replay, pr_save_s, pr_quit_s, pr_ours_n, pr_game_n;
static long pr_end_at, pr_flip_at;
static void ch_left_none(int p, int at_start);

static void pr_cfg(const char *v)
{
    pr_on = !strcasecmp(v, "on") || !strcasecmp(v, "yes");
    if (!pr_on && *v && strcasecmp(v, "off") && strcasecmp(v, "no")) lg("title.cfg: practice = %s: want on or off; off used", v);
}

static void pr_rows(void)
{
    if (!pr_on) return;
    char line[600]; size_t o;
    cc_declare("", "practice | Practice Mode | Off, On | On | " PR_HELP " On by default.");
    o = (size_t)snprintf(line, sizeof line, "prsave | Practice Ball Save | Off");
    for (int s = PR_SAVE_STEP; s <= PR_SAVE_TOP; s += PR_SAVE_STEP) o += (size_t)snprintf(line + o, sizeof line - o, ", %d", s);
    snprintf(line + o, sizeof line - o, " | Off | " PRS_HELP " Off by default.");
    cc_declare("", line);
    o = (size_t)snprintf(line, sizeof line, "prquit | Practice Auto Quit | Off");
    for (int s = PR_QUIT_STEP; s <= PR_QUIT_TOP; s += PR_QUIT_STEP) o += (size_t)snprintf(line + o, sizeof line - o, ", %d", s);
    snprintf(line + o, sizeof line - o, " | %d | " PRQ_HELP " %d by default.", PR_QUIT_DEFAULT, PR_QUIT_DEFAULT);
    cc_declare("", line);
}

/* the operator's rows (once built, else their defaults) */
static int pr_armed(void)
{
    if (!pr_on) return 0;
    int f; long long v = cc_value("", "practice", &f);
    return f ? v == 1 : 1;
}
static int pr_secs(const char *key, int step, int def)
{
    int f; long long ix = cc_value("", key, &f);
    return f ? (int)ix * step : def;
}

/* A game mode's symbol or class as a menu line: `_ZN4Game11wedding_modeE` / `WeddingMode` -> WEDDING */
static void pr_pretty(const char *s, char *out, size_t n)
{
    char w[96] = ""; const char *p = s;
    if (!strncmp(p, "_Z", 2)) {                       /* the last name of a mangled one */
        p += 2; if (*p == 'L') p++; if (*p == 'N') p++;
        while (*p >= '0' && *p <= '9') {
            int len = 0;                              /* (no strtol: the image's glibc lacks its C23 name) */
            while (*p >= '0' && *p <= '9') len = len * 10 + (*p++ - '0');
            if (len <= 0 || (int)strlen(p) < len) break;
            snprintf(w, sizeof w, "%.*s", len < 95 ? len : 95, p);
            p += len;
        }
    } else snprintf(w, sizeof w, "%s", s);
    if (!*w) snprintf(w, sizeof w, "%s", s);
    static const char *const cut[] = { "g_", "mode_", "the_", "m_" };
    char *b = w;
    for (size_t k = 0; k < sizeof cut / sizeof *cut; k++) if (!strncasecmp(b, cut[k], strlen(cut[k]))) b += strlen(cut[k]);
    size_t L = strlen(b);
    if (L > 5 && !strcasecmp(b + L - 5, "_mode")) b[L -= 5] = 0;
    else if (L > 4 && !strcmp(b + L - 4, "Mode")) b[L -= 4] = 0;
    size_t o = 0;
    for (size_t i = 0; b[i] && o + 2 < n; i++) {
        char c = b[i];
        if (c == '_' || c == ' ') { if (o && out[o - 1] != ' ') out[o++] = ' '; continue; }
        if (i && isupper((unsigned char)c) && islower((unsigned char)b[i - 1]) && o && out[o - 1] != ' ') out[o++] = ' ';
        out[o++] = (char)toupper((unsigned char)c);
    }
    while (o && out[o - 1] == ' ') o--;
    out[o] = 0;
}

/* PAD-2372: every line the menu can show, in its order with no rows, laid out as title.cfg's practice_row lines say */
static void pr_lay_out(void)
{
    char id[72], label[48];
    ml_begin();
    for (int k = 0; k < ngt; k++) if (!wk_hold(pms[gt_idx[k]].name)) ml_cand(ML_TYPE, k, pms[gt_idx[k]].gtype, pms[gt_idx[k]].gtype);
    for (int k = 0; k < npr; k++) {
        snprintf(id, sizeof id, "%s", pr_t[k].pm >= 0 ? pms[pr_t[k].pm].file : pr_t[k].name);
        size_t L = strlen(id);
        if (pr_t[k].pm >= 0 && L > 5 && !strcmp(id + L - 5, ".mode")) id[L - 5] = 0;
        snprintf(label, sizeof label, "PRACTICE: %.21s", pr_t[k].name);   /* core/practice.py ENTRY_CHARS 31 */
        ml_cand(pr_t[k].pm >= 0 ? ML_MODE : ML_GAME, k, id, label);
    }
    ml_build();
}

/* the practice lines, ours first, then the game's (built as the menu opens: always-on ones show up as it plays) */
static void pr_list(void)
{
    npr = pr_ours_n = pr_game_n = 0;
    if (!pr_armed()) return;
    for (int k = 0; k < npm && npr < PR_MAX; k++) {
        pr_t[npr].pm = k; pr_t[npr].gm = -1;
        snprintf(pr_t[npr].name, sizeof pr_t[npr].name, "%s", *pms[k].title ? pms[k].title : pms[k].name);
        for (char *c = pr_t[npr].name; *c; c++) *c = (char)toupper((unsigned char)*c);
        npr++; pr_ours_n++;
    }
    if (VT_START < 0) return;
    for (int i = 0; i < ngm && npr < PR_MAX; i++) {
        if (gmode_isproc[i] || gmode_bg[i] || !gmodes[i] || !*(uintptr_t *)gmodes[i] || is_ours(gmodes[i])) continue;
        char nm[40]; pr_pretty(gmode_sym[i], nm, sizeof nm);
        if (!*nm) continue;
        int dup = 0;
        for (int k = 0; k < npr; k++) if (!strcmp(pr_t[k].name, nm)) dup = 1;
        if (dup) continue;
        pr_t[npr].pm = -1; pr_t[npr].gm = i; snprintf(pr_t[npr].name, sizeof pr_t[npr].name, "%s", nm);
        npr++; pr_game_n++;
    }
}

static void pr_build(void) { pr_list(); pr_lay_out(); }

/* the page of the menu that is up: line 0 the normal game (BACK in a folder), then its lines (padlayout.h) */
static int gt_count(void) { return ml_count(); }
static const char *gt_label(int sel) { return ml_label(sel, gt_normal); }
/* line sel's own number when it is of this kind, else -1: a game type's place in gt_idx, a practice line's in pr_t */
static int gt_ref(int sel, int kind)
{
    int i = ml_at(sel);
    return i >= 0 && ml_it[i].kind == kind ? ml_it[i].ref : -1;
}

/* our mode, or the game's, running (or ours on its way in) */
static int pr_running(void)
{
    if (pr_pick < 0) return 0;
    if (pr_t[pr_pick].pm >= 0) { pm_t *m = &pms[pr_t[pr_pick].pm]; return running(m) || m->pending; }
    return gm_running(pr_t[pr_pick].gm);
}

/* the pick starts once the ball is on the playfield: a game's ball start can take 15 s to serve it (Guns N' Roses),
 * and the mode's time and auto quit would run out in the lane */
static int pr_wait;                       /* the player whose pick waits for the ball, 0 none */
#define PR_WAIT_MS 30000
static void pr_go(int p);

/* a playfield switch: not a cabinet button (dswitch_), the trough, the shooter lane or a tilt */
static int pr_live_sw(int si)
{
    const char *n = wsw[si].name;
    return strncmp(n, "dswitch", 7) && !strstr(n, "trough") && !strstr(n, "shooter") &&
           !strstr(n, "plunger") && !strstr(n, "tilt");
}

/* HookBallStart_ (mu held): player p's practice ball */
static void pr_start(int p)
{
    pr_player = p; pr_seen = 0; pr_end_at = 0; pr_flip_at = now_ms();
    ch_left_none(p, 1);
    pr_wait = p;
    lg("practice: player %d's ball - \"%s\" starts when the ball reaches the playfield", p, pr_t[pr_pick].name);
}

/* on_switch (mu held): the ball is on the playfield - the pick starts, and its clocks */
static void pr_ball_came(int si)
{
    if (!pr_wait || !pr_live_sw(si) || player_now() != pr_wait) return;
    int p = pr_wait; pr_wait = 0;
    pr_flip_at = now_ms();
    lg("practice: the ball is on %s", wsw[si].name);
    pr_go(p);
}

static void pr_go(int p)
{
    const char *nm = pr_t[pr_pick].name;
    if (pr_t[pr_pick].pm >= 0) {
        pm_t *m = &pms[pr_t[pr_pick].pm];
        static char why[64]; snprintf(why, sizeof why, "practice, player %d's ball", p);
        if (!raise_now(m, why) && !running(m)) lg("practice: \"%s\" did not start: the ball plays till it drains", nm);
        m->at_hit = 1;               /* at a ball's start no ball is loose yet: no start_at wait */
    } else {
        void *o = gmodes[pr_t[pr_pick].gm];
        if (!*(uintptr_t *)o) { lg("practice: \"%s\" (%s) is not there now: the ball plays till it drains", nm, gmode_sym[pr_t[pr_pick].gm]); return; }
        ((vbool_t)vslot(o, VT_START))(o);
        lg("practice: the game's \"%s\" (%s) started for player %d", nm, gmode_sym[pr_t[pr_pick].gm], p);
    }
}

/* the practice is over (the mode ended, or no flipper): the flippers off, the ball drains, the game's ball end
 * ends this player's practice (hk_ch_ball_end) */
static void pr_finish(void)
{
    pr_player = 0; pr_end_at = 0; pr_wait = 0;
    drain_begin("the practice's end");
    lg("practice: the ball save ends with the practice ball");
    if (!fl_set(FL_PRACTICE, 1, "the practice is over")) lg("practice: FLIPPERS LIVE (%s): the ball plays till it drains", fl_why);
}

/* starts_tick (mu held) */
static void pr_tick(void)
{
    if (pr_pick < 0 || !pr_player || !in_game() || player_now() != pr_player) return;
    long t = now_ms();
    if (pr_wait) {                                /* no playfield switch heard: the pick starts anyway */
        if (t - pr_flip_at < PR_WAIT_MS) return;
        lg("practice: no playfield switch in %d s - \"%s\" starts now", PR_WAIT_MS / 1000, pr_t[pr_pick].name);
        pr_wait = 0; pr_flip_at = t; pr_go(pr_player);
        return;
    }
    int run = pr_running();
    if (run && !pr_seen) {
        pr_seen = 1;
        int s = pr_save_s > PR_SAVE_MOST ? PR_SAVE_MOST : pr_save_s;
        if (s > 0) {
            if (!ball_api()) lg("practice: ball save %d s refused: this game exports no ball saver to ask", s);
            else { int bip = balls_in_play(); mb_request(bip > 0 ? bip : 1, s * 100); lg("practice: ball save %d s", s); }
        }
    }
    if (pr_seen && !run && !pr_end_at) pr_end_at = t + PR_END_QUIET_MS;
    if (pr_end_at && t >= pr_end_at) {
        lg("practice: \"%s\" ended - player %d's ball drains", pr_t[pr_pick].name, pr_player);
        pr_finish();
        return;
    }
    if (btn_l && btn_r && ((btn_l() & 0xff) || (btn_r() & 0xff))) pr_flip_at = t;
    if (pr_quit_s > 0 && t - pr_flip_at >= pr_quit_s * 1000L) {
        lg("practice: %d s with no flipper - the game ends", pr_quit_s);
        pr_finish();
    }
}

/* HookGameStart_ (mu held), after ch_game_start: menu line sel picked */
static void pr_game_start(int sel)
{
    pr_pick = gt_ref(sel, ML_MODE);
    if (pr_pick < 0) pr_pick = gt_ref(sel, ML_GAME);
    pr_player = 0; pr_seen = 0; pr_end_at = 0; pr_wait = 0;
    if (pr_pick < 0) { pr_replay = 0; return; }
    pr_replay = 1; pr_again_pm = pr_t[pr_pick].pm; pr_again_gm = pr_t[pr_pick].gm;
    ch_in_game = 1;                          /* the game's own high score tables are off till attract */
    pr_save_s = pr_secs("prsave", PR_SAVE_STEP, 0);
    pr_quit_s = pr_secs("prquit", PR_QUIT_STEP, PR_QUIT_DEFAULT);
    lg("practice: \"%s\" picked - a practice game (ball save %d s, auto quit %d s)", pr_t[pr_pick].name, pr_save_s, pr_quit_s);
}

/* a challenge's end or a practice game's: each player's first ball is their only one */
static int ch_ends(void) { return (ch_mode && ch_mode->game_over) || pr_pick >= 0; }

static int gt_is_open(void) { return __atomic_load_n(&gt_open, __ATOMIC_RELAXED); }

static void menu_frame(void)
{
    if (!(ngt || pr_on) || !btn_l || !btn_r || !state_get) return;
    int st = state_get();
    /* game_flow_get_ball_in_play is the ball number, and the game leaves its last one there after a game
     * (Godfather 02.03, PAD-1992): it says "no ball" only before the first game.  The state the game's own
     * attract hook ran in is attract; the ball number is only the guard until that hook has run */
    int attract = attract_st >= 0 && st == attract_st && (attract_hooked || !(ball_flag && ball_flag())) && !ini_open;   /* PAD-2645 */
    long t = now_ms();
    int l = btn_l() & 0xff, r = btn_r() & 0xff;
    if (!attract) {
        if (gt_open) {      /* the game left attract: Start was pressed with the menu up */
            gt_open = 0; gt_left_sel = gt_sel; gt_left_at = t;
            lg("game type menu: the game left attract with %s picked", gt_label(gt_sel));
        }
        gt_both_since = 0; gt_l = l; gt_r = r;
        return;
    }
    if (!gt_open) {
        if (pr_replay && !(ini_active && (ini_active() & 0xff))) {     /* PAD-2132: after a practice game, its pick again */
            pr_build();
            int at = 0;
            for (int k = 0; k < npr && !at; k++)
                if (pr_t[k].pm == pr_again_pm && pr_t[k].gm == pr_again_gm)
                    at = ml_goto(pr_t[k].pm >= 0 ? ML_MODE : ML_GAME, k);
            if (at) {
                gt_open = 1; gt_wait = 1; gt_sel = at; gt_input_at = t; gt_both_since = 0;
                lg("practice: the menu again on %s - Start plays it again", gt_label(gt_sel));
            }
            pr_replay = 0;
        } else if (l && r) {
            if (!gt_both_since) gt_both_since = t;
            else if (t - gt_both_since >= 1000) {
                pr_build();                                        /* PAD-2132 */
                if (gt_count()) {
                    gt_open = 1; gt_wait = 1; gt_sel = 0; gt_input_at = t;
                    lg("game type menu OPEN (both flipper buttons held a second): %d game type(s), %d practice line(s)", ngt, npr);
                }
                gt_both_since = 0;
            }
        } else gt_both_since = 0;
    } else {
        if (gt_wait) { if (!l && !r) gt_wait = 0; }       /* let go of the hold first */
        else {
            static int one;                  /* PAD-2372: the pick before the first flipper of two moved it */
            int was = gt_sel, n = gt_count();
            if (l && r && ml_folders()) {     /* both: into a folder, or back out of one; then let go of both */
                gt_sel = ml_both(gt_l || gt_r ? one : gt_sel);
                gt_wait = 1; gt_input_at = t; was = gt_sel;
                lg("game type menu: both flippers: %s, on %s", ml_heading(gt_title), gt_label(gt_sel));
            } else one = (l && !gt_l) || (r && !gt_r) ? gt_sel : one;
            if (gt_wait) ;
            else if (l && !gt_l) gt_sel = (gt_sel + n) % (n + 1);
            if (!gt_wait && r && !gt_r) gt_sel = (gt_sel + 1) % (n + 1);
            if (gt_sel != was) {
                gt_input_at = t;
                lg("game type menu: %s", gt_label(gt_sel));
            }
        }
        if (t - gt_input_at > ml_secs * 1000L) { gt_open = 0; gt_sel = 0; lg("game type menu: no button for %d s - closed (a normal game)", ml_secs); }
    }
    gt_l = l; gt_r = r;
}

/* HookGameStart_ (mu held): the game type this game is, and every player's played modes from none */
static void played_game_start(void)
{
    int sel = gt_open ? gt_sel : now_ms() - gt_left_at < 10000 ? gt_left_sel : 0;
    gt_open = 0; gt_left_sel = 0; gt_sel = 0; gt_first = 0;
    gt_pick = gt_ref(sel, ML_TYPE) >= 0 ? gt_idx[gt_ref(sel, ML_TYPE)] : -1;
    if (ngt || pr_on) lg("game type: %s", gt_label(sel));
    gt_cover_until = gt_pick >= 0 ? now_ms() + 5000 : 0;   /* the game's own screen never shows before it */
    ch_game_start();                                        /* PAD-1992 */
    pr_game_start(sel);                                     /* PAD-2132: after it (ch_in_game) */
    for (int i = 0; i < ntrk; i++) trk[i].played = 0;
    for (int k = 0; k < npm; k++) {
        memset(pms[k].all_got, 0, sizeof pms[k].all_got);
        pms[k].prog_until = 0; pms[k].prog_lit_by = NULL;
    }
}

/* HookBallStart_ (mu held) */
/* PAD-2070: a challenge ball is the player's only ball, so from its start the game shows none left.  Reserve balls
 * play: the player's balls left go to 0 (and back to 0 if the game raises them while the ball plays); the game still
 * ends at the ball's end as before (hk_ch_ball_end).  Ball number play: the ball number is taken as the last ball
 * from the first player's challenge on, so the game shows the last ball and the next player's challenge is on it too. */
static void ch_left_none(int p, int at_start)
{
    static int again;
    if (at_start) again = 0;
    int reserve = gf_reserve && (gf_reserve() & 0xff), bpg = gf_bpg ? gf_bpg() : 0;
    if (at_start)
        lg("challenge game: player %d's challenge ball starts (%d player(s)): %s play, ball %d of %d, %d ball(s) left", p,
           gf_players ? gf_players() : -1, reserve ? "reserve balls" : "ball number", gf_ball ? *gf_ball : -1, bpg,
           gf_left && p <= 4 ? gf_left[p - 1] : -1);
    if (reserve) {
        if (!gf_left || p < 1 || p > 4 || gf_left[p - 1] <= 0) return;
        if (at_start || again++ < 3)
            lg("challenge game: player %d's %d ball(s) left dropped %s: the challenge ball is the only one", p, gf_left[p - 1],
               at_start ? "at its start" : "again (the game raised them)");
        gf_left[p - 1] = 0;
    } else if (at_start && gf_ball && bpg > 0 && *gf_ball < bpg) {
        lg("challenge game: player %d's challenge: ball %d of %d taken as the last ball from its start", p, *gf_ball, bpg);
        *gf_ball = bpg;
    }
}
/* starts_tick (mu held) */
static void ch_tick(void)
{
    if (ch_mode && ch_mode->game_over && ch_player && in_game() && player_now() == ch_player) ch_left_none(ch_player, 0);
    if (pr_pick >= 0 && pr_player && in_game() && player_now() == pr_player) ch_left_none(pr_player, 0);   /* PAD-2132 */
    pr_tick();
}

static void played_ball_start(void)
{
    int p = player_now();
    fl_set(FL_CHALLENGE | FL_PRACTICE, 0, "a new ball");
    ch_draining = 0;
    if (!p) return;
    if (gt_pick >= 0 && !(gt_first & (1u << p))) {
        gt_first |= 1u << p;
        if (ch_mode) ch_player = p;                         /* PAD-1992: its total is player p's */
        if (ch_mode && ch_mode->game_over) ch_left_none(p, 1);   /* PAD-2070 */
        static char why[64]; snprintf(why, sizeof why, "game type, player %d's first ball", p);
        raise_now(&pms[gt_pick], why);
        if (pms[gt_pick].pending && gt_cover_until < now_ms() + 1000) gt_cover_until = now_ms() + 1000;
        pms[gt_pick].at_hit = 1;     /* PAD-1971: at a ball's start no ball is loose yet: no start_at wait */
    } else if (pr_pick >= 0 && !(gt_first & (1u << p))) {   /* PAD-2132: player p's practice ball */
        gt_first |= 1u << p;
        pr_start(p);
    }
    for (int k = 0; k < npm; k++) {
        pm_t *m = &pms[k];
        if (!m->nall) continue;
        if (m->all_got[co_team(p)]) show_progress(m, "ball start");
        all_check(m, co_team(p), "a start not made last ball");      /* a raised start the ball's end dropped */
    }
}

/* ==== PAD-1992: a challenge game, and a challenge's own high score table ========================
 *
 * game_over = yes on a game_type mode: a game started as that game type is the challenge and nothing
 * more.  Each player's first ball is their challenge (as before); once it is over the flippers go off
 * (as a tilt does) and nothing of the game's starts while the balls drain, and at that ball's end the
 * game's own flow is told it was the last ball: its extra balls are dropped and, after the last
 * player's, its ball number is set to its balls per game, so the game ends there by its own rules
 * (bonus, its own high score entry, game over, attract).  A mode earned in a normal game is untouched.
 *
 * score_table = <places>: the mode's totals (jm_total) go on the mode's own table.  With a game_type only the
 * games started as that type count, each player's challenge; without one (PAD-2536) each player's best run in
 * any game but a practice one.  A challenge game goes on none of the game's own tables (its high scores,
 * Today's High Score, its mode champions).  The table is one more of the game's own high score tables (HighScoreToDate, see
 * hs_install), so a total that makes it is entered on the game's own initials screen at the game's end,
 * as any high score is.  It is kept in /jjpe/perm/padmodes/<mode file>.scores (as the game keeps its own
 * scores there: an update leaves it, a full install starts it empty), never in the game's own files, and
 * cleared by the game's own high score reset.  In attract the table takes the screen for
 * score_table_seconds every score_table_every seconds, in the mode's look. */

static void ts_path(const pm_t *m, char *out, size_t n)
{
    const char *d = getenv("JJP_MODS_PERM");       /* the tests' and the rig's stand-in for /jjpe/perm */
    const char *b = strrchr(m->file, '/');
    char base[128]; snprintf(base, sizeof base, "%s", b ? b + 1 : m->file);
    char *dot = strrchr(base, '.'); if (dot && !strcmp(dot, ".mode")) *dot = 0;
    snprintf(out, n, "%s/padmodes/%s.scores", d && *d ? d : "/jjpe/perm", base);
}

static void ts_sort(pm_t *m)
{
    for (int i = 1; i < m->ts_n; i++)
        for (int j = i; j > 0 && m->ts[j].score > m->ts[j - 1].score; j--) {
            __typeof__(m->ts[0]) t = m->ts[j]; m->ts[j] = m->ts[j - 1]; m->ts[j - 1] = t;
        }
}

/* the table file: a comment line, then "<score> <initials>" a line, best first */
static void ts_load(pm_t *m)
{
    char p[600]; ts_path(m, p, sizeof p);
    m->ts_n = 0;
    int fd = open(p, O_RDONLY);
    if (fd < 0) { lg("\"%s\": score table: none kept yet (%s): %d empty place(s)", m->name, p, m->ts_places); return; }
    char buf[4096]; ssize_t r = read(fd, buf, sizeof buf - 1); close(fd);
    buf[r > 0 ? r : 0] = 0;
    for (char *s, *line = strtok_r(buf, "\n", &s); line && m->ts_n < m->ts_places; line = strtok_r(NULL, "\n", &s)) {
        char *rest = line; long long sc = 0;          /* (no strtoll: the image's glibc lacks its C23 name) */
        while (*rest >= '0' && *rest <= '9') sc = sc * 10 + (*rest++ - '0');
        if (sc <= 0 || *rest != ' ') continue;
        snprintf(m->ts[m->ts_n].ini, sizeof m->ts[0].ini, "%s", rest + 1);
        m->ts[m->ts_n].score = sc; m->ts[m->ts_n].player = 0; m->ts_n++;
    }
    ts_sort(m);
    lg("\"%s\": score table: %d of %d place(s) kept (%s); best %s %lld", m->name, m->ts_n, m->ts_places, p,
       m->ts_n ? m->ts[0].ini : "-", m->ts_n ? m->ts[0].score : 0LL);
}

/* written whole, beside it, then renamed over it: a power cut leaves the old table or the new one */
static void ts_save(pm_t *m, const char *why)
{
    char p[600], tmp[620], dir[600];
    ts_path(m, p, sizeof p);
    snprintf(dir, sizeof dir, "%s", p); *strrchr(dir, '/') = 0;
    mkdir(dir, 0755);
    snprintf(tmp, sizeof tmp, "%s.new", p);
    char buf[1024]; int o = snprintf(buf, sizeof buf, "# PAD custom mode \"%s\": its own high score table (score initials), best first\n", m->name);
    for (int i = 0; i < m->ts_n && o < (int)sizeof buf - 40; i++) o += snprintf(buf + o, sizeof buf - o, "%lld %s\n", m->ts[i].score, m->ts[i].ini);
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0 || write(fd, buf, (size_t)o) != o) {
        lg("\"%s\": score table: FAIL - cannot write %s (%s)", m->name, tmp, strerror(errno));
        if (fd >= 0) close(fd);
        return;
    }
    fsync(fd); close(fd);
    if (rename(tmp, p)) { lg("\"%s\": score table: FAIL - rename to %s (%s)", m->name, p, strerror(errno)); return; }
    int dfd = open(dir, O_RDONLY);
    if (dfd >= 0) { fsync(dfd); close(dfd); }
    lg("\"%s\": score table saved (%s): %d place(s) - %s", m->name, p, m->ts_n, why);
}

/* the place (0 = the best) a total would take, or -1 */
static int ts_rank(const pm_t *m, long long sc)
{
    if (sc <= 0 || !m->ts_places) return -1;
    for (int i = 0; i < m->ts_n; i++) if (sc > m->ts[i].score) return i;
    return m->ts_n < m->ts_places ? m->ts_n : -1;
}

static int ts_insert(pm_t *m, const char *ini, long long sc, int player)
{
    int at = ts_rank(m, sc);
    if (at < 0) return -1;
    int n = m->ts_n < m->ts_places ? m->ts_n + 1 : m->ts_places;
    for (int i = n - 1; i > at; i--) m->ts[i] = m->ts[i - 1];
    snprintf(m->ts[at].ini, sizeof m->ts[at].ini, "%s", ini ? ini : "");
    m->ts[at].score = sc; m->ts[at].player = player; m->ts_n = n;
    return at;
}

/* ---- the table as one of the game's own high score tables -------------------------------------------
 * The game's end (HighScoreToDate::game_end) goes down HighScoreToDate::hstd_list (nodes of { order,
 * table, name, next }): for each table that is enabled it checks for winners; for each player with a
 * winner it runs its own initials entry (game state 10), has each table store the initials and shows its
 * award; the stock tables are objects with a vtable of 13 calls (do_upgrade_db, do_init, do_reset,
 * enabled, check_for_winners, get_winner_entry, store_winner, numentries, get_award_type, numcredits,
 * title, get_score, get_initials).  Ours is one more node: an object of our own with those calls over the
 * mode's .scores file (ClassicHSTD::store_winner writes the game's one high score file, so none of its
 * code is used), enabled in the games whose runs count (ts_counts).  Each table of the game's gets its own copy of its
 * vtable with enabled() off in a challenge game.  Read from Godfather 02.03's code (PAD-1992). */
typedef struct hs_node { int order; void *obj; const char *name; struct hs_node *next; } hs_node;
typedef struct { const void *vt; pm_t *m; char title[10][64]; } pad_hs;
static struct { void *obj; unsigned char (*orig)(void *); } hsw[64];
static int nhsw, hs_ours;

/* PAD-2820: a copy of an object's vtable to put a call of ours in (from the class's typeinfo words on: [2] is its first
 * function).  ALL of it: how many functions a table of the game's has is its class's own matter (13 to 25; Hobbit's
 * ArkChamp 18, its title and initials the last two), and a copy cut short sends the game off into the heap the moment
 * attract shows that page.  The size is the vtable symbol's.  A vtable that is a copy already is copied as it is.
 * NULL: its size is not known, so the object is left as the game made it. */
#define MAX_VT_WORDS 258
static struct { uintptr_t *vt; size_t n; } vt_copies[128];
static int nvt_copies;
static uintptr_t *vt_copy(uintptr_t *vt)
{
    size_t n = 0;
    for (int i = 0; i < nvt_copies; i++) if (vt_copies[i].vt == vt) n = vt_copies[i].n;
    if (!n) {
        const ElfW(Sym) *es = NULL; Dl_info di;
        if (dladdr1(vt, &di, (void **)&es, RTLD_DL_SYMENT) && es && di.dli_saddr == (void *)(vt - 2)) n = es->st_size / sizeof *vt;
    }
    if (n < 2 + 13 || n > MAX_VT_WORDS || nvt_copies >= (int)(sizeof vt_copies / sizeof *vt_copies)) return NULL;
    uintptr_t *c = malloc(n * sizeof *c);
    if (!c) return NULL;
    memcpy(c, vt - 2, n * sizeof *c);
    vt_copies[nvt_copies].vt = c + 2; vt_copies[nvt_copies++].n = n;
    return c;
}

static unsigned char hs_game_enabled(void *o)        /* a table of the game's: off in a challenge game */
{
    for (int i = 0; i < nhsw; i++) if (hsw[i].obj == o) return ch_in_game ? 0 : hsw[i].orig(o);
    return 0;
}
static void hs_nothing(pad_hs *h) { (void)h; }
static unsigned long hs_zero(pad_hs *h) { (void)h; return 0; }
static void hs_do_reset(pad_hs *h, int all)
{
    (void)all;
    pthread_mutex_lock(&mu);
    if (h->m->ts_n) { h->m->ts_n = 0; ts_save(h->m, "the game's high scores were reset"); }
    pthread_mutex_unlock(&mu);
}
/* PAD-2536: does this game count for m's table?  Never a practice game; with a game_type only a game picked as it */
static int ts_counts(const pm_t *m) { return m->ts_places && ts_game && pr_pick < 0 && (!*m->gtype || ch_mode == m); }
/* (mu held) player p's run of m: it waits for the game's end when it is the best of this game.  A run of the game
 * before (a new game started over it) is not this one's */
static void ts_post_run(pm_t *m, int p)
{
    if (p < 1 || p > MAX_PLAYERS || !ts_counts(m) || m->ts_run != ts_game_no) return;
    if ((m->ts_post & (1u << p)) && m->total <= m->ts_best[p]) return;
    m->ts_post |= 1u << p; m->ts_best[p] = m->total;
    lg("score table: player %d's best run of \"%s\" this game: %lld", p, m->name, m->total);
}
static unsigned char hs_enabled(pad_hs *h) { return ts_counts(h->m) != 0; }
static void hs_check(pad_hs *h, const char *fallback)
{
    pthread_mutex_lock(&mu);
    pm_t *m = h->m;
    for (int i = 0; i < m->ts_n; i++) m->ts[i].player = 0;
    /* a run still going, or one its next ball never came for (ends_on = clock): it is over only in attract, too late */
    if (m->carried || m->running_seen) ts_post_run(m, ch_mode == m ? ch_player : m->run_player);
    for (int p = 1; p <= MAX_PLAYERS; p++) {
        if (!(m->ts_post & (1u << p))) continue;
        int at = ts_insert(m, fallback, m->ts_best[p], p);
        if (at >= 0) lg("score table: player %d's %lld makes place %d of \"%s\": the game's own initials entry takes it", p, m->ts_best[p], at + 1, m->name);
        else lg("score table: player %d's %lld does not make \"%s\"", p, m->ts_best[p], m->name);
    }
    m->ts_post = 0;
    pthread_mutex_unlock(&mu);
}
static int hs_winner(pad_hs *h, int p)
{
    for (int i = 0; i < h->m->ts_n; i++) if (h->m->ts[i].player == p) return i;
    return -1;
}
static void hs_store(pad_hs *h, int p, const char *ini)
{
    pthread_mutex_lock(&mu);
    int i = hs_winner(h, p);
    if (i >= 0) {
        pm_t *m = h->m;
        snprintf(m->ts[i].ini, sizeof m->ts[i].ini, "%s", ini ? ini : "");
        for (int k = (int)strlen(m->ts[i].ini) - 1; k >= 0 && m->ts[i].ini[k] == ' '; k--) m->ts[i].ini[k] = 0;
        lg("score table: player %d's %lld entered as \"%s\": place %d", p, m->ts[i].score, m->ts[i].ini, i + 1);
        ts_save(m, "a new score");
        if (m->ts_lit < 0 || i < m->ts_lit) m->ts_lit = i;
        m->ts_fresh = 1; ch_game_ended = 1;     /* attract shows it at once, the best new place lit */
    }
    pthread_mutex_unlock(&mu);
}
static int hs_numentries(pad_hs *h) { return h->m->ts_places; }
static long hs_award_type(pad_hs *h)
{
    long (*f)(void *) = (long (*)(void *))sym("_ZN11SingleChamp14get_award_typeEv");
    return f ? f(h) : 0;                       /* the operator's award setting, as a mode champion's */
}
static long hs_numcredits(pad_hs *h, int i) { (void)h; (void)i; return 0; }   /* no credits for a mode's table */
static const char *hs_title(pad_hs *h, int i) { return i >= 0 && i < h->m->ts_places ? h->title[i] : ""; }
static unsigned long long hs_score(pad_hs *h, int i) { return i >= 0 && i < h->m->ts_n ? (unsigned long long)h->m->ts[i].score : 0; }
static const char *hs_initials(pad_hs *h, int i) { return i >= 0 && i < h->m->ts_n ? h->m->ts[i].ini : ""; }
static const void *const hs_vt[2 + 16] = {
    0, 0,                                      /* offset to top, type info: none (nothing casts a table) */
    (void *)hs_nothing, (void *)hs_nothing, (void *)hs_do_reset, (void *)hs_enabled, (void *)hs_check,
    (void *)hs_winner, (void *)hs_store, (void *)hs_numentries, (void *)hs_award_type, (void *)hs_numcredits,
    (void *)hs_title, (void *)hs_score, (void *)hs_initials, (void *)hs_zero, (void *)hs_zero, (void *)hs_zero,
};

static void hs_install(void)
{
    hs_node **list = sym("_ZN15HighScoreToDate9hstd_listE");
    if (!list || !sym("_ZN15HighScoreToDate8game_endEv")) {
        lg("score table: FAIL - this title has no HighScoreToDate list: its totals are not entered");
        return;
    }
    int game = 0;
    for (hs_node *n = *list; n; n = n->next) {
        if (nhsw >= (int)(sizeof hsw / sizeof *hsw)) { lg("score table: FAIL - over %d tables of the game's: the rest stay on in a challenge game", nhsw); break; }
        uintptr_t *vt = *(uintptr_t **)n->obj, *c = vt_copy(vt);
        if (!c) { lg("score table: the size of table %s is not known; it stays on in a challenge game", n->name ? n->name : "?"); continue; }
        hsw[nhsw].obj = n->obj; hsw[nhsw++].orig = (unsigned char (*)(void *))vt[3];
        c[2 + 3] = (uintptr_t)hs_game_enabled;
        *(uintptr_t **)n->obj = c + 2;
        game++;
    }
    hs_node **tail = list;
    while (*tail) tail = &(*tail)->next;
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (!m->ts_places) continue;
        pad_hs *h = calloc(1, sizeof *h);
        hs_node *n = calloc(1, sizeof *n);
        if (!h || !n) break;
        h->vt = hs_vt + 2; h->m = m;
        char head[48];                         /* the game's entry and award screens name the mode */
        snprintf(head, sizeof head, "%s", *m->gtype ? m->gtype : *m->title ? m->title : m->name);
        for (int k = 0; k < m->ts_places && k < 10; k++)
            if (m->ts_places == 1) snprintf(h->title[k], sizeof h->title[k], "%s", head);
            else snprintf(h->title[k], sizeof h->title[k], "%s #%d", head, k + 1);
        n->order = 5000 + i; n->obj = h; n->name = m->name;
        *tail = n; tail = &n->next;
        hs_ours++;
    }
    lg("score table: %d table(s) of ours in the game's high score list, after its %d own (those are off in a challenge game)", hs_ours, game);
}

/* the game's own ball number: game_flow_get_ball_in_play is `[endbr64] mov rel32(%rip),%eax; ret` on
 * Godfather 02.03 and Guns N' Roses 03.03; anything else is not touched */
static int *ch_ball_var(void)
{
    const unsigned char *p = sym("_Z26game_flow_get_ball_in_playv");
    if (!p) return NULL;
    if (p[0] == 0xf3 && p[1] == 0x0f && p[2] == 0x1e && p[3] == 0xfa) p += 4;
    if (p[0] != 0x8b || p[1] != 0x05 || p[6] != 0xc3) {
        lg("challenge game: game_flow_get_ball_in_play is not a plain read (%02x %02x .. %02x): its ball number is not known", p[0], p[1], p[6]);
        return NULL;
    }
    int32_t rel; memcpy(&rel, p + 2, 4);
    return (int *)(p + 6 + rel);
}
/* the game's balls left for each player (game_flow_get_balls_left_player_num's array): in reserve balls
 * play the game goes on while a player has balls left, whatever the ball number says (Godfather 02.03:
 * game_flow_advance_player, proven on the rig, PAD-1992) */
static int *ch_left_var(void)
{
    const unsigned char *p = sym("_Z35game_flow_get_balls_left_player_numi");
    if (!p) return NULL;
    if (p[0] == 0xf3 && p[1] == 0x0f && p[2] == 0x1e && p[3] == 0xfa) p += 4;
    /* sub $1,%edi; cmp $3,%edi; ja ..; movslq %edi,%rdi; mov abs32(,%rdi,4),%eax */
    static const unsigned char want[] = { 0x83, 0xef, 0x01, 0x83, 0xff, 0x03, 0x77 };
    if (memcmp(p, want, sizeof want) || p[8] != 0x48 || p[9] != 0x63 || p[10] != 0xff
        || p[11] != 0x8b || p[12] != 0x04 || p[13] != 0xbd) {
        lg("challenge game: game_flow_get_balls_left_player_num is not a plain read: its balls left are not known");
        return NULL;
    }
    uint32_t abs; memcpy(&abs, p + 14, 4);
    return (int *)(uintptr_t)abs;
}

/* install: the game's calls these need, the tables read, Start and the action button wrapped */
static void ch_install(void)
{
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (!m->game_over && !m->ts_places) continue;
        if (!*m->gtype && m->game_over) { lg("%s: game_over works in a game picked as its game type: no game_type, ignored", m->file); m->game_over = 0; }
        if (m->game_over) ch_any++;
        if (!m->ts_places) continue;
        nts++; ts_load(m);
        if (!*m->gtype) lg("\"%s\": score table: each player's best run in any game but a practice one", m->name);
    }
    if (!ch_any && !nts && !pr_on) return;                  /* PAD-2132: a practice game ends as a challenge does */
    gf_ball = ch_ball_var();
    gf_left = ch_left_var();
    gf_reserve = (int (*)(void))sym("_Z31game_flow_game_is_reserve_ballsv");
    gf_xball = sym("_ZN9ExtraBall18extra_ball_counterE");
    gf_players = (int (*)(void))sym("_Z25game_flow_get_num_playersv");
    gf_bpg = (int (*)(void))sym("_Z28game_flow_get_balls_per_gamev");
    ini_active = (int (*)(void))sym("_Z26jjpe_enter_initials_activev");
    if (nts || pr_on) hs_install();                         /* PAD-2132: a practice game goes on no table of the game's */
    lg("challenge game: %d mode(s) end the game, %d keep a score table; flippers off %s, ball number %s, extra balls %s, "
       "balls left %s%s, players %s, balls per game %s, the game's own entry %s",
       ch_any, nts, nflp ? "yes" : "NO", gf_ball ? "found" : "MISSING", gf_xball ? "found" : "MISSING",
       gf_left ? "found" : "MISSING", gf_reserve ? " (reserve balls play watched)" : "",
       gf_players ? "yes" : "MISSING", gf_bpg ? "yes" : "MISSING", ini_active ? "watched" : "not known");
    if ((ch_any || pr_on) && (!gf_ball || !gf_bpg || !gf_players)) lg("challenge game: FAIL - this title's game flow is not known: the game plays on after the challenge");
}

/* HookGameStart_ (mu held): the game picked; anything a game left half done is put right */
static void ch_game_start(void)
{
    fl_set(FL_CHALLENGE | FL_PRACTICE, 0, "a new game");
    ch_draining = 0; ch_player = 0; ch_game_ended = 0;
    ts_game = 1; ts_game_no++;
    ts_show = NULL;
    for (int i = 0; i < npm; i++) {
        pms[i].ts_post = 0; pms[i].ts_lit = -1; pms[i].ts_fresh = 0;
        for (int k = 0; k < pms[i].ts_n; k++) pms[i].ts[k].player = 0;
    }
    ch_mode = gt_pick >= 0 && (pms[gt_pick].game_over || pms[gt_pick].ts_places) ? &pms[gt_pick] : NULL;
    ch_in_game = ch_mode != NULL;          /* the game's own high score tables are off till attract */
    if (ch_mode) lg("challenge game: \"%s\"%s%s", ch_mode->name, ch_mode->game_over ? ": the game ends with it" : "",
                    ch_mode->ts_places ? ", its totals go on its own score table" : "");
}

/* mode_finish (mu held): a run is over - for its table; the challenge's, won or lost, ends the challenge */
static void ch_over(pm_t *m)
{
    if (m != ch_mode) { ts_post_run(m, m->run_player); return; }      /* PAD-2536 */
    if (!ch_player) return;
    int p = ch_player; ch_player = 0;
    ts_post_run(m, p);
    if (m->game_over && in_game()) {
        drain_begin(m->name);
        int off = fl_set(FL_CHALLENGE, 1, "the challenge is over");
        lg("challenge game: player %d's challenge is over: flippers %s%s%s, the game's modes held off and no ball back into play, till the ball ends",
           p, off ? "off" : "LIVE (", off ? "" : fl_why, off ? "" : ")");
    }
}

/* HookBallEndPrologue_ (the game's proc thread): before the game decides what comes next */
static int hk_ch_ball_end(void *a)
{
    (void)a;
    if (!installed) return 0;
    pthread_mutex_lock(&mu);
    int p = player_now();
    if (ch_ends() && p && (gt_first & (1u << p))) {          /* PAD-2132: a practice game's too */
        pr_player = 0; pr_end_at = 0; pr_wait = 0;
        if (gf_xball && *gf_xball) { lg("challenge game: player %d's %d extra ball(s) dropped", p, *gf_xball); *gf_xball = 0; }
        int np = gf_players ? gf_players() : 1, bpg = gf_bpg ? gf_bpg() : 0;
        int reserve = gf_reserve && (gf_reserve() & 0xff);
        if (reserve && gf_left && p <= 4) {          /* reserve balls play: this player has played */
            if (gf_left[p - 1]) lg("challenge game: player %d's %d ball(s) left dropped (reserve balls play)", p, gf_left[p - 1]);
            gf_left[p - 1] = 0;
        }
        if (p < np) lg("challenge game: player %d's challenge ball is over: player %d's challenge comes next", p, p + 1);
        else if (reserve) {
            lg("challenge game: player %d's challenge ball is over: the game ends here (no balls left)", p);
            ch_game_ended = 1;
        } else if (gf_ball && bpg > 0) {
            lg("challenge game: player %d's challenge ball is over: the game ends here (its ball %d of %d taken as its last)",
               p, *gf_ball, bpg);
            if (*gf_ball < bpg) *gf_ball = bpg;
            ch_game_ended = 1;
        }
        ch_draining = 0;
    }
    pthread_mutex_unlock(&mu);
    return 0;
}

/* HookHighScoreReset_: the operator cleared the game's high scores: ours go too */
static int hk_ts_reset(void *a)
{
    (void)a;
    pthread_mutex_lock(&mu);
    for (int i = 0; i < npm; i++)
        if (pms[i].ts_places && pms[i].ts_n) { pms[i].ts_n = 0; ts_save(&pms[i], "the game's high scores were reset"); }
    pthread_mutex_unlock(&mu);
    return 0;
}

/* the wait after m's table: two tables are never less than 15 s apart */
static long ts_gap(const pm_t *m) { return (nts > 1 && m->ts_every < 15 ? 15 : m->ts_every) * 1000L; }
static void ts_show_now(pm_t *m, int hl, long t)
{
    ts_show = m; ts_hl = hl;
    ts_show_until = t + (m->ts_secs < 8 && hl >= 0 ? 8 : m->ts_secs) * 1000L;
    lg("score table: \"%s\" on the screen%s", m->name, hl >= 0 ? " (the new place lit)" : "");
    ts_next_at = ts_show_until + ts_gap(m);
}

/* every frame (render thread, mu held): the table's turn in attract */
static void ts_frame(void)
{
    if (!nts || !state_get) return;
    long t = now_ms();
    int st = state_get();
    int attract = attract_st >= 0 && st == attract_st && (attract_hooked || !(ball_flag && ball_flag()))
               && !(ini_active && (ini_active() & 0xff))       /* the game's own entry goes first */
               && !ini_open;                                   /* PAD-2645: and the score feed's asking */
    if (!attract && attract_st >= 0 && st == attract_st && ch_game_ended) {
        static long why_at;                  /* attract by its state, but not yet ours: say why, now and then */
        if (t - why_at > 10000) {
            why_at = t;
            lg("score table: attract waits: ball number %d, attract hooked %d, the game's own entry %d",
               ball_flag ? ball_flag() : -1, attract_hooked, ini_active ? ini_active() & 0xff : -1);
        }
    }
    /* ch_game_ended stays through the game's own end (its bonus, its entry): attract clears it, or the next game */
    if (!attract || !at_champions) { ts_show = NULL; ts_in_attract = 0; return; }   /* PAD-2136: attract_champions */
    if (!ts_in_attract) {                    /* attract again: straight after a game with a new place, else a while in */
        ts_in_attract = 1;
        ts_next_at = t + 15000L;
        if (ch_game_ended && ch_mode && ch_mode->ts_places) ch_mode->ts_fresh = 1;     /* a challenge's, new place or not */
        ch_game_ended = 0;
    }
    if (gt_open) { ts_show = NULL; return; }
    if (at_cur >= 0) return;                 /* PAD-2136: an attract item of the owner's is up */
    if (phj_up) return;                      /* PAD-2466: a photo is */
    if (ts_show && t >= ts_show_until) { ts_next_at = t + ts_gap(ts_show); ts_show = NULL; ts_hl = -1; }
    for (int k = 0; k < npm && !ts_show; k++)      /* PAD-2536: each table with a new place once, one after another */
        if (pms[k].ts_fresh) {
            pms[k].ts_fresh = 0;
            ts_show_now(&pms[k], pms[k].ts_lit, t);
            pms[k].ts_lit = -1;
        }
    if (!ts_show && t >= ts_next_at) {
        for (int k = 0; k < npm; k++) {        /* each table its turn */
            pm_t *m = &pms[(ts_turn + k) % npm];
            if (!m->ts_places) continue;
            ts_turn = (int)(m - pms) + 1;
            ts_show_now(m, -1, t);
            break;
        }
    }
}

JMAPI int jm_player(void) { return player_now(); }
/* PAD-2137 (API 16): online co-op counts - add to one of this game's (the report's "counts"), read it, and 1 when the
 * card plays in a campaign; as Stern's pm_online_add / pm_online_count / pm_online */
JMAPI int jm_online_add(const char *name, long long n) { return feed_online_add(name, n); }
JMAPI long long jm_online_count(const char *name) { return feed_online_count(name); }
JMAPI int jm_online(void) { return feed_online(); }
/* PAD-2010 (API 10): the balls in play now, the count the runtime's own multiball rules read; 0 outside a game or
 * when this game has no count to read. */
JMAPI int jm_balls(void)
{
    int b = balls_in_play && in_game() ? balls_in_play() : 0;
    return b > 0 ? b : 0;
}
/* PAD-2012 (API 11): the multiplier the game's own weapon puts on points now (Godfather: 1x-10x, built on the
 * spinners); 1.0 with no weapon running, outside a game, and on titles without one.  Read through the game's own
 * weapon_calc_score, so it is the multiplier the game would pay with, grace period included. */
JMAPI float jm_weapon_mult(void)
{
    if (!weapon_calc || !in_game()) return 1.0f;
    unsigned long long w = weapon_calc(1000ULL);
    return w ? (float)w / 1000.0f : 1.0f;
}
/* PAD-2012 (API 11): pay pts times the game's weapon multiplier, as the game pays its own shots; returns what it
 * paid (pts itself with no weapon running or no weapon on this title). */
JMAPI long long jm_score_weapon(long long pts)
{
    pm_t *m = jm("jm_score_weapon");
    if (!m || !running(m) || pts <= 0) return 0;
    long long pay = weapon_calc && in_game() ? (long long)weapon_calc((unsigned long long)pts) : pts;
    if (pay <= 0) pay = pts;
    pay = mode_score(m, pay);
    m->total += pay;
    lg("\"%s\" code scored %lld (%lld x weapon %.1f; mode total %lld)", m->name, pay, pts, (double)pay / (double)pts, m->total);
    return pay;
}
JMAPI int jm_played(const char *name)
{
    int p = co_side();
    if (!name || !p) return 0;
    for (int i = 0; i < ntrk; i++) if ((trk[i].played & (1u << p)) && trk_is(&trk[i], name)) return 1;
    return 0;
}
JMAPI int jm_all_played(void)
{
    pm_t *m = jm("jm_all_played");
    int p = co_side();
    return m && p ? __builtin_popcount(m->all_got[p]) : 0;
}

static void on_switch(int si)
{
    if (!installed || !in_game()) return;
    if (strncmp(wsw[si].name, "dswitch_", 8)) ip_played(wsw[si].name);    /* PAD-2164: a playfield switch (not a cabinet button) */
    if (!wsw[si].every) vm_last_sw = si, vm_last_sw_at = now_ms();   /* PAD-1674: the switch that starts a video mode holds its ball */
    pthread_mutex_lock(&mu); carry_tick(1); vm_ball_came(si); pr_ball_came(si); pthread_mutex_unlock(&mu);   /* PAD-1785: a play waiting for it; PAD-2132: a practice pick */
    if (vmp_on_any()) return;               /* a video mode's play has the cabinet: no shots count */
    ps_shot(si);                            /* PAD-2134: the sound options' shot sounds */
    pthread_mutex_lock(&mu);
    for (int k = 0; k < npm; k++) {          /* PAD-1971: an earned start's switch: it starts now, the ball there */
        pm_t *m = &pms[k];
        if (!m->pending || !m->nstart_at || m->at_hit || !in_list(m->start_at_sw, m->nstart_at, si)) continue;
        if (m->pending_player && co_side() != m->pending_player) {   /* PAD-2137: in co-op, the side that earned it */
            lg("\"%s\" start (%s) dropped: player %d earned it, player %d is up", m->name, m->pending, m->pending_player, co_side());
            m->pending = NULL;
            continue;
        }
        m->at_hit = 1;
        lg("\"%s\": a ball on %s - it starts here", m->name, wsw[si].name);
    }
    pthread_mutex_unlock(&mu);
    test_hook(si);
    stock_on_switch(si);
    pthread_mutex_lock(&mu);
    int active = -1;
    for (int i = 0; i < npm; i++) if (running(&pms[i])) { active = i; break; }
    if (active >= 0) {
        pm_t *m = &pms[active];
        if (!m->paused && !m->want_end) {     /* balls and holds first: a switch may also score */
            if (m->nadd && in_list(m->add_sw, m->nadd, si)) add_a_ball(m, wsw[si].name);
            if (m->nmb_on && !m->mb_served && in_list(m->mb_on_sw, m->nmb_on, si)) serve_multiball(m, wsw[si].name);
            if (m->hold_on == 2 && in_list(m->hold_sw, m->nhold_sw, si)) coil_hold(m, wsw[si].name);
        }
        int taken = 0;
        if (!m->paused && !m->want_end) {     /* its code first (PAD-1384): it may take the hit */
            if (m->sw_hits[si] < 65535) m->sw_hits[si]++;
            if (m->cm && m->cm->shot) {
                pm_t *was = code_cur; code_cur = m;
                taken = m->cm->shot(wsw[si].name) == JM_TAKEN;
                code_cur = was;
                if (taken) lg("\"%s\" %s: taken by its code", m->name, wsw[si].name);
            }
        }
        /* Spike 2's rules (PAD-1508): a shot_points line's switches pay its points (and score
         * though not in shots; the first line wins), points_ladder rising pays the Nth scoring
         * shot N x its value, and an end_shots switch ends the mode (scoring first if it scores). */
        int sp = -1;
        for (int k = 0; k < m->nsp && sp < 0; k++) if (in_list(m->sp[k].sw, m->sp[k].n, si)) sp = k;
        int scores = sp >= 0 || in_list(m->shot_sw, m->nshot, si);
        int ends = m->nend && in_list(m->end_sw, m->nend, si);
        if (!taken && !m->paused && !m->want_end && scores) {
            long long value = sp >= 0 ? m->sp[sp].pts : m->points;
            long long pts = m->ladder_rising ? value * (m->hits + 1) : value;
            pts = mode_score(m, pts);
            m->total += pts; m->hits++;
            lg("\"%s\" shot %s: +%lld (hits %d, mode total %lld)", m->name, wsw[si].name, pts, m->hits, m->total);
            if (m->cm && m->cm->scored) CODE_CALL(m, scored, wsw[si].name);
            on_fire(m, 1, wsw[si].name);           /* PAD-2137: online shot */
            if (m->want_end) { /* its code ended it */ }
            else if (m->complete > 0 && m->hits >= m->complete) {
                long long paid = m->complete_points ? mode_score(m, m->complete_points) : 0;
                m->total += paid;
                lg("\"%s\" COMPLETED (+%lld, mode total %lld)", m->name, paid, m->total);
                play(m->snd_complete ? m->snd_complete : m->snd_shot);
                coil_fire(m, m->coil_complete, m->coil_complete_ms, "completion");
                end_mode(m, "completion");
            } else {
                if (!m->shot_every || m->hits % m->shot_every == 0) play(m->snd_shot);
                coil_fire(m, m->coil_shot, m->coil_shot_ms, wsw[si].name);
                if (m->hold_on == 0) coil_hold(m, wsw[si].name);
                if (ends) { lg("\"%s\" end shot %s", m->name, wsw[si].name); end_mode(m, "end shot"); }
            }
        } else if (!taken && !m->paused && !m->want_end && ends) {
            lg("\"%s\" end shot %s (mode total %lld)", m->name, wsw[si].name, m->total);
            end_mode(m, "end shot");
        } else if (m->paused && scores)
            lg("\"%s\" shot %s while paused: not scored", m->name, wsw[si].name);
        pthread_mutex_unlock(&mu);
        return;
    }
    /* its code's idle() (PAD-1384): every switch while no mode of ours runs */
    for (int i = 0; i < npm; i++)
        if (pms[i].cm && pms[i].cm->idle) CODE_CALL(&pms[i], idle, wsw[si].name);
    /* combos: the switches in order, each within combo_seconds of the one before */
    long t = now_ms();
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (m->ncombo < 2 || !in_list(m->combo_sw, m->ncombo, si)) continue;
        if (m->combo_pos > 0 && m->combo_ms > 0 && t - m->combo_t > m->combo_ms) m->combo_pos = 0;   /* 0: no time limit (PAD-1508) */
        if (m->combo_sw[m->combo_pos] == si) m->combo_pos++;
        else m->combo_pos = m->combo_sw[0] == si ? 1 : 0;
        m->combo_t = t;
        if (m->combo_pos >= m->ncombo) {
            m->combo_pos = 0;
            lg("\"%s\" combo made (%d switches)", m->name, m->ncombo);
            raise_start(m, "combo");
        } else if (m->combo_pos > 1) lg("\"%s\" combo %d of %d", m->name, m->combo_pos, m->ncombo);
    }
    sel_switch(si);                /* PAD-2493: the modes on the list: each counts, none starts here */
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (selects(m)) continue;
        int in_start = in_list(m->start_sw, m->nstart, si), in_also = 0;
        for (int a = 0; a < m->nalso; a++) if (in_list(m->also[a].sw, m->also[a].n, si)) in_also = 1;
        if (!in_start && !in_also) continue;
        const char *no = start_blocked(m);
        if (no) { lg("\"%s\" start shot %s: not counted - %s", m->name, wsw[si].name, no); continue; }
        const char *busy = m->game_modes == POLICY_IGNORE ? NULL : game_busy();
        if (busy) { lg("\"%s\" start shot %s: yielded to %s", m->name, wsw[si].name, busy); continue; }
        for (int a = 0; a < m->nalso; a++)         /* start_also (PAD-1508): its other shots, any order */
            if (m->also[a].got < m->also[a].count && in_list(m->also[a].sw, m->also[a].n, si)) {
                m->also[a].got++;
                lg("\"%s\" start_also %d, %s: %d of %d", m->name, a + 1, wsw[si].name, m->also[a].got, m->also[a].count);
            }
        int need = hc_need(m);                    /* PAD-2130: start_count for the player up */
        if (in_start && m->count < need && ++m->count < need) {
            lg("\"%s\" start shot %s: %d of %d", m->name, wsw[si].name, m->count, need);
            break;
        }
        if (m->count < need) continue;  /* a start_also hit before the start shots are made */
        int waiting = 0;
        for (int a = 0; a < m->nalso; a++) if (m->also[a].got < m->also[a].count) waiting++;
        if (waiting) {
            lg("\"%s\": start shots made - waiting for %d start_also line(s)", m->name, waiting);
            if (in_start) break;
            continue;
        }
        m->count = 0;
        for (int a = 0; a < m->nalso; a++) m->also[a].got = 0;
        start_mode(m, i);
        break;
    }
    pthread_mutex_unlock(&mu);
    starts_tick("switch", 1);      /* a combo may just have raised a start */
}

/* One wrapper per wrapped switch: the dispatch is called with the proc's arg
 * only, so each needs its own function to know which switch it is. */
#define W(b, k) static void w##b##_##k(unsigned a)     { if (!sel_swallow((b) * 8 + (k)) && !gt_swallow((b) * 8 + (k), a) && !code_swallow((b) * 8 + (k), a) && !vm_swallow((b) * 8 + (k), a) && wsw[(b) * 8 + (k)].orig) ((swd_t)wsw[(b) * 8 + (k)].orig)(a); on_switch((b) * 8 + (k)); }
#define W8(b) W(b, 0) W(b, 1) W(b, 2) W(b, 3) W(b, 4) W(b, 5) W(b, 6) W(b, 7)
W8(0) W8(1) W8(2) W8(3) W8(4) W8(5) W8(6) W8(7) W8(8) W8(9) W8(10) W8(11)
W8(12) W8(13) W8(14) W8(15) W8(16) W8(17) W8(18) W8(19) W8(20) W8(21) W8(22) W8(23)
W8(24) W8(25) W8(26) W8(27) W8(28) W8(29) W8(30) W8(31) W8(32) W8(33) W8(34) W8(35)
W8(36) W8(37) W8(38) W8(39) W8(40) W8(41) W8(42) W8(43) W8(44) W8(45) W8(46) W8(47)
#define R8(b) w##b##_0, w##b##_1, w##b##_2, w##b##_3, w##b##_4, w##b##_5, w##b##_6, w##b##_7
static swd_t wrappers[MAX_SW] = { R8(0), R8(1), R8(2), R8(3), R8(4), R8(5), R8(6), R8(7), R8(8), R8(9), R8(10), R8(11),
    R8(12), R8(13), R8(14), R8(15), R8(16), R8(17), R8(18), R8(19), R8(20), R8(21), R8(22), R8(23),
    R8(24), R8(25), R8(26), R8(27), R8(28), R8(29), R8(30), R8(31), R8(32), R8(33), R8(34), R8(35),
    R8(36), R8(37), R8(38), R8(39), R8(40), R8(41), R8(42), R8(43), R8(44), R8(45), R8(46), R8(47) };
_Static_assert(sizeof wrappers / sizeof *wrappers == MAX_SW, "one wrapper per shot slot");

/* ---- per frame: pause / end rules, lamps, screen --------------------------- */
/* A mode that stopped running (time, completion, or the game stopping it at
 * ball end): lamps back to the game, the end sound, the log.  Runs in every
 * game state, so the lamps go back during the bonus, not at the next ball. */
static void mode_finish(pm_t *m);
static void mode_over(pm_t *m)
{
    if (!m->running_seen || running(m)) return;
    if (carry_wanted(m)) { mode_carry(m); return; }   /* PAD-2493: ends_on = clock */
    mode_finish(m);
}
static void mode_finish(pm_t *m)
{
    m->on_run = 0; m->running_seen = 0; m->paused = 0; m->p_on = 0;
    m->ended_at = now_ms() | 1;                  /* cooldown (PAD-1508): never 0 */
    const char *ow = m->end_why ? m->end_why : in_game() ? "time" : "ball end";   /* PAD-2137: online won / end */
    int won = !strcmp(ow, "completion") || !strcmp(ow, "end shot") || (!strcmp(ow, "time") && !m->nend && m->complete <= 0);
    if (won) on_fire(m, 2, NULL);
    if (won) cd_count(2, m->run_player, 1);      /* PAD-2496: AW_WON, AW_MODE_POINTS */
    cd_count(1, m->run_player, m->total);
    on_fire(m, 3, NULL);
    code_over(m, m->end_why ? m->end_why : in_game() ? "time" : "ball end");
    code14_over(m);                              /* PAD-2040: flippers, buttons and music back */
    drawn_mode_over(m);                          /* PAD-2369 */
    m->gauge_n = 0; m->has_pnum = 0;
    lamps_release(m);
    if (m->vid) { video_stop(m->vid); m->vid = NULL; }
    vend_start(m);                               /* PAD-2492 */
    coil_release_mode(m, "mode end");
    saver_release(m, in_game() ? "mode end" : "ball end");
    play(m->snd_end);
    lg("\"%s\" over: %d hits, mode total %lld", m->name, m->hits, m->total);
    ch_over(m);                                  /* PAD-1992: a challenge game's challenge */
    feed_board_result(m->name, sizeof m->name, m->run_player, m->total, won, m->started_at ? now_ms() - m->started_at : 0,
                      board_no(m->run_player));  /* PAD-2293: its board, when it has one */
    if (!m->stage) ov_report(m->name);           /* PAD-1991; a stage's waits for its total screen to go */
}

static int was_ingame, last_state = -1, attract_state = -1;
static unsigned long frames;
static long bg_snapshot_at = -1;      /* ms clock */

/* jjpe_state_get() == ingame_state (5) means a BALL is in play: the state
 * leaves it between balls (bonus) and in attract.  A ball ending ends a custom
 * mode, as it ends the game's own: the game stops the mode's run proc there
 * whatever we do.  Start-shot counts reset when a new game leaves attract (the
 * state seen when we installed). */
/* 5 is the ball-in-play state on Guns N' Roses.  On a title whose engine
 * numbers its states otherwise (and whose title.cfg does not say), learn it:
 * the state that holds for a second, away from attract, while the game's own
 * ball-in-play flag is set. */
static void learn_ingame(int st)
{
    static int cand = -1; static long since;
    if (ingame_explicit || ingame_learned || !ball_flag) return;
    if (!ball_flag() || st == attract_state) { cand = -1; return; }
    if (st != cand) { cand = st; since = now_ms(); return; }
    if (now_ms() - since >= 1000) {
        ingame_learned = 1;
        if (st != ingame_state) lg("ball-in-play state is %d on this title (not %d)", st, ingame_state);
        else lg("ball-in-play state %d confirmed", st);
        ingame_state = st;
    }
}

static void per_frame(void)
{
    int st = state_get();
    learn_ingame(st);
    if (st != last_state) {
        lg("game state %d -> %d", last_state, st);
        if (last_state == attract_state && st != attract_state)
            for (int i = 0; i < npm; i++) pms[i].count = 0;
        last_state = st;
    }
    int ig = st == ingame_state;
    if (ig && !was_ingame) {
        lg("ball in play");
        cd_ball(1);                              /* PAD-2496 */
        /* modes running two seconds into a ball, before any of ours, are the
         * title's always-on modes (unless title.cfg named them) */
        if (!background_explicit) bg_snapshot_at = now_ms() + 2000;
    }
    if (!ig && was_ingame) {
        ball_serial++;                           /* PAD-2042: a let-run game mode waits for ours this ball only */
        code14_ball_end();                       /* PAD-2040: ball("drain"), ball("end"), before the modes end */
        for (int i = 0; i < npm; i++) {
            end_mode(&pms[i], "ball end");
            if (pms[i].pending && pms[i].nstart_at && !pms[i].at_hit)      /* PAD-1971: earned, it waits for its switch */
                lg("\"%s\" start (%s) kept: it still waits for a ball on %s", pms[i].name, pms[i].pending, wsw[pms[i].start_at_sw[0]].name);
            else if (pms[i].pending) { lg("\"%s\" start (%s) dropped: the ball ended first", pms[i].name, pms[i].pending); pms[i].pending = NULL; }
            if (pms[i].sel_due) { lg("\"%s\" start dropped: the ball ended before the mode list opened", pms[i].name); pms[i].sel_due = 0; pms[i].count = 0; }
        }
        multiball_seen = 0;
        lg("ball over");
        cd_ball(0);                              /* PAD-2496 */
    }
    was_ingame = ig;
    code14_frame(ig);                            /* PAD-2040: always(), a drain, lamps lit while idle */
    if (!ig) {
        for (int i = 0; i < npm; i++) {
            if (pms[i].carried) carry_frame(&pms[i], st, 0);
            else mode_over(&pms[i]);
        }
        return;
    }
    if (bg_snapshot_at >= 0 && now_ms() >= bg_snapshot_at) {
        bg_snapshot_at = -1;
        if (!any_ours_running()) {
            for (int i = 0; i < ngm; i++) {
                if (gmode_isproc[i]) {
                    proc_counts();
                    if (pcount[i] > gmode_bgn[i]) { gmode_bgn[i] = pcount[i]; lg("always-on game mode: %s (x%d)", gmode_sym[i], pcount[i]); }
                } else if (!gmode_bg[i] && gm_running(i)) { gmode_bg[i] = 1; lg("always-on game mode: %s", gmode_sym[i]); }
            }
            for (int i = 0; i < ntrk; i++)       /* PAD-1512: the game's multiballs the same way */
                if (trk[i].mb && !trk[i].bg && trk_running(&trk[i])) { trk[i].bg = 1; lg("always-on game multiball: %s", trk[i].name); }
        }
    }
    if ((frames & 7) == 0) log_running_set();
    {   /* evidence for every multiball yield */
        static int last_bip = -1;
        int bip = balls_in_play ? balls_in_play() : -1;
        if (bip != last_bip) { lg("balls in play: %d", bip); last_bip = bip; }
        /* PAD-1512: back to one ball is the multiball's end.  Before, once it had lasted half a
         * second nothing cleared it, so "multiball" held every start of ours to the game's end. */
        if (bip > 1) {
            if (!multiball_since) multiball_since = now_ms();
            if (now_ms() - multiball_since >= 500) multiball_seen = 1;
        } else multiball_since = 0;
    }
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (!m->mode) continue;
        if (m->carried) { carry_frame(m, st, 1); continue; }      /* PAD-2493: starts_tick takes it up again */
        int r = running(m);
        if (r) {
            const char *busy = m->game_modes == POLICY_IGNORE ? NULL : game_busy_except(m);
            if (m->want_end) r = 1;                       /* ending: leave it be */
            else if (busy && m->game_modes == POLICY_END) end_mode(m, busy);
            else {
                int p2 = busy != NULL;
                if (p2 != m->paused) {
                    m->paused = p2;
                    lg("\"%s\" %s%s%s", m->name, p2 ? "PAUSED for " : "RESUMED", p2 ? busy : "",
                       p2 && m->game_modes == POLICY_HOLD ? " (it started past the hold)" : "");
                }
            }
        }
        if (m->vid_swap) {                       /* jm_video (PAD-1948) */
            m->vid_swap = 0;
            if (m->vid) { video_stop(m->vid); m->vid = NULL; }
            if (r && *m->vid_file) m->vid = video_start(m);
            lg("\"%s\": video now %s", m->name, *m->vid_file ? m->vid_file : "none");
        }
        if (m->pic_swap) {                       /* jm_picture */
            m->pic_swap = 0;
            if (m->pic_bmp && al_destroy_bitmap_) al_destroy_bitmap_(m->pic_bmp);
            m->pic_bmp = NULL; m->pic_failed = 0;
            if (*m->pic_file && al.ok) {
                char path[700];
                snprintf(path, sizeof path, "%s%s%s", *m->pic_file == '/' ? "" : moddir, *m->pic_file == '/' ? "" : "/", m->pic_file);
                int fl = al.get_flags(); al.set_flags(AL_VIDEO_BITMAP);
                m->pic_bmp = al.load(path);
                al.set_flags(fl);
                if (m->pic_bmp) { m->pic_w = al.bw(m->pic_bmp); m->pic_h = al.bh(m->pic_bmp); }
                else m->pic_failed = 1;
            }
            lg("\"%s\": picture now %s%s", m->name, *m->pic_file ? m->pic_file : "none", m->pic_failed ? " (Allegro could not read it)" : "");
        }
        if (m->vid) m->vid->pause = r && m->paused;
        if (r && m->mb_balls && m->mb_served && !m->want_end && balls_in_play) {
            /* item 167's rule: one ball (or none) for 2 s, once the ball save and 3 s more have passed */
            long t = now_ms();
            if (!m->mb_checked && t - m->mb_served_at >= 3000) { m->mb_checked = 1; mb_check(m); }   /* PAD-1996 */
            if (balls_in_play() > 1) { m->mb_seen2 = 1; m->one_ball_since = 0; }
            else {
                if (!m->one_ball_since) m->one_ball_since = t;
                if (t - m->mb_served_at >= m->mb_save * 1000L + 3000 && t - m->one_ball_since >= 2000) {
                    if (!m->mb_last) end_mode(m, m->mb_seen2 ? "one ball left" : "no second ball was served");
                    else if (!m->one_ball_logged) {   /* PAD-2010: multiball_until = last_ball - the ball's end ends it */
                        m->one_ball_logged = 1;
                        if (m->mb_seen2) lg("\"%s\": one ball left: it plays on to the last ball (multiball_until = last_ball)", m->name);
                        else lg("\"%s\": FAULT - no second ball was served; it plays on with one ball (multiball_until = last_ball)", m->name);
                    }
                }
            }
        }
        if (r && m->paused) { drawn_stop(m, "paused"); lamps_release(m); }          /* the game mode has the lamps */
        else if (!r) mode_over(m);          /* lamps are lit from pad_tick_work */
        if (m->stage) {                          /* its code's stage (API 5); after mode_over: its end() may ask it to stay */
            int linger = !r && m->linger_until && now_ms() < m->linger_until;
            if (!r && !linger && m->linger_until) { m->linger_until = 0; stage_clear(m); lg("\"%s\": its stage is off the screen", m->name); ov_report(m->name); }
            stage_frame(m, r || linger, r && m->paused);
        }
    }
    sg_apply("a mode ended or paused, or its total screen is over");   /* PAD-1971 */
    sg_fade_tick();
    ov_tick();                                                         /* PAD-1991 */
}

static void (*real_flip)(void);
static plot_os_t plot_os;
static jfont_t jfont;

static ALLEGRO_COLOR col(unsigned rgba)
{
    ALLEGRO_COLOR c = { ((rgba >> 24) & 0xff) / 255.0f, ((rgba >> 16) & 0xff) / 255.0f,
                        ((rgba >> 8) & 0xff) / 255.0f, (rgba & 0xff) / 255.0f };
    /* Allegro blends premultiplied */
    c.r *= c.a; c.g *= c.a; c.b *= c.a;
    return c;
}

/* The Allegro calls our screens draw with, resolved once (render thread). */
static struct {
    void (*fill_rect)(float, float, float, float, ALLEGRO_COLOR);
    void (*draw_text)(const void *, ALLEGRO_COLOR, float, float, int, const char *);
    void *(*builtin_font)(void);
    const ALLEGRO_TRANSFORM *(*cur_xf)(void);
    void (*copy_xf)(ALLEGRO_TRANSFORM *, const ALLEGRO_TRANSFORM *);
    void (*ident_xf)(ALLEGRO_TRANSFORM *);
    void (*scale_xf)(ALLEGRO_TRANSFORM *, float, float);
    void (*trans_xf)(ALLEGRO_TRANSFORM *, float, float);
    void (*use_xf)(const ALLEGRO_TRANSFORM *);
    void (*compose_xf)(ALLEGRO_TRANSFORM *, const ALLEGRO_TRANSFORM *);
    ALLEGRO_TRANSFORM base; int has_base;        /* PAD-1987: screen -> the game's own bitmap while drawing into it */
    void (*get_blender)(int *, int *, int *);
    void (*set_blender)(int, int, int);
    void *(*cur_display)(void);
    int (*disp_w)(void *), (*disp_h)(void *);
    void *bfont;
    int ready;
    /* one drawing pass: the game's blender and transform, put back after */
    int bop, bsrc, bdst; ALLEGRO_TRANSFORM old;
    float W, H;
} gx = { .ready = -1 };

/* Use a transform for our drawing, carried into the game's own bitmap when we draw there (PAD-1987). */
static void gx_use(const ALLEGRO_TRANSFORM *t)
{
    if (gx.has_base && gx.compose_xf) { ALLEGRO_TRANSFORM u; gx.copy_xf(&u, t); gx.compose_xf(&u, &gx.base); gx.use_xf(&u); }
    else gx.use_xf(t);
}
static int gx_begin(void)
{
    if (gx.ready < 0) {
        gx.fill_rect = sym("al_draw_filled_rectangle"); gx.draw_text = sym("al_draw_text");
        gx.builtin_font = sym("al_create_builtin_font"); gx.cur_xf = sym("al_get_current_transform");
        gx.copy_xf = sym("al_copy_transform"); gx.ident_xf = sym("al_identity_transform");
        gx.scale_xf = sym("al_scale_transform"); gx.trans_xf = sym("al_translate_transform");
        gx.use_xf = sym("al_use_transform"); gx.compose_xf = sym("al_compose_transform"); gx.get_blender = sym("al_get_blender"); gx.set_blender = sym("al_set_blender");
        gx.cur_display = sym("al_get_current_display"); gx.disp_w = sym("al_get_display_width");
        gx.disp_h = sym("al_get_display_height");
        plot_os = (plot_os_t)sym("_Z24font_plot_outline_shadowPK12ALLEGRO_FONT13ALLEGRO_COLORS2_iS2_iffiPKc");
        jfont = (jfont_t)sym("_ZN8JJPEFont4fontEv");
        gx.ready = gx.fill_rect && gx.draw_text && gx.cur_xf && gx.copy_xf && gx.ident_xf && gx.use_xf && gx.set_blender
                   && gx.get_blender;
        lg("screen: allegro %s, game text %s", gx.ready ? "ok" : "MISSING", plot_os && jfont ? "ok" : "missing (built-in font)");
    }
    if (!gx.ready) return 0;
    gx.W = 1360; gx.H = 768;
    void *d = gx.cur_display ? gx.cur_display() : NULL;
    if (d && gx.disp_w && gx.disp_h) { gx.W = (float)gx.disp_w(d); gx.H = (float)gx.disp_h(d); }
    gx.get_blender(&gx.bop, &gx.bsrc, &gx.bdst);
    gx.set_blender(0 /*ADD*/, 1 /*ONE*/, 3 /*INVERSE_ALPHA*/);
    ALLEGRO_TRANSFORM t; gx.copy_xf(&gx.old, gx.cur_xf()); gx.ident_xf(&t); gx_use(&t);
    gs_ours = 1;                                  /* PAD-1515: our drawing is never named, moved or counted */
    return 1;
}
static void gx_end(void) { gx.use_xf(&gx.old); gx.set_blender(gx.bop, gx.bsrc, gx.bdst); gs_ours = 0; }

/* Text in the built-in font, `scale` times its 8 px, x as Allegro aligns it (1 = centred). */
static void gx_text(unsigned rgba, float x, float y, float scale, int align, const char *s)
{
    if (!gx.bfont && gx.builtin_font) gx.bfont = gx.builtin_font();
    if (!gx.bfont || !gx.scale_xf || !gx.trans_xf) return;
    ALLEGRO_TRANSFORM t; gx.ident_xf(&t); gx.scale_xf(&t, scale, scale); gx.trans_xf(&t, x, y); gx_use(&t);
    gx.draw_text(gx.bfont, col(rgba), 0, 0, align, s);
    gx.ident_xf(&t); gx_use(&t);
}

/* `s` with its top at y, bh high, smaller when it would be wider than bw; x is its left (align 0), middle (1) or right
 * (2), as Allegro has it; in the game's font `f` when there is one, else the built-in font. */
static void gx_text_in(void *f, unsigned rgba, float x, float by, float bw, float bh, int align, const char *s)
{
    static int (*line_h)(const void *);
    static int (*text_w)(const void *, const char *);
    if (!line_h) line_h = sym("al_get_font_line_height");
    if (!text_w) text_w = sym("al_get_text_width");
    if (!gx.scale_xf || !gx.trans_xf || !*s) return;
    if (!(plot_os && f) && !gx.bfont && gx.builtin_font) gx.bfont = gx.builtin_font();
    void *font = plot_os && f ? f : gx.bfont;
    if (!font) return;
    float lh = line_h ? (float)line_h(font) : 8, tw = text_w ? (float)text_w(font, s) : 8.0f * strlen(s);
    if (lh <= 0) lh = 8;
    float sc = bh / lh;
    if (tw > 0 && tw * sc > bw) sc = bw / tw;
    ALLEGRO_TRANSFORM t; gx.ident_xf(&t); gx.scale_xf(&t, sc, sc);
    gx.trans_xf(&t, x, by + (bh - lh * sc) / 2); gx_use(&t);
    ALLEGRO_COLOR black = { 0, 0, 0, 1 };
    if (font == f) plot_os(f, col(rgba), black, 2, black, 3, 0, 0, align, s);
    else gx.draw_text(font, col(rgba), 0, 0, align, s);
    gx.ident_xf(&t); gx_use(&t);
}
/* PAD-1515: the same fitted into a box (pixels), centred in it */
static void gx_text_box(void *f, unsigned rgba, float bx, float by, float bw, float bh, const char *s)
{
    gx_text_in(f, rgba, bx + bw / 2, by, bw, bh, 1, s);
}

/* The mode panel's box in pixels: panel_at, else the panel word's place (PAD-1515) */
static void panel_box(const pm_t *m, float W, float H, float *x0, float *y0, float *x1, float *y1)
{
    if (m->has_panel_at) {
        *x0 = m->panel_at[0] * W / 100; *y0 = m->panel_at[1] * H / 100;
        *x1 = *x0 + m->panel_at[2] * W / 100; *y1 = *y0 + m->panel_at[3] * H / 100;
        return;
    }
    *y0 = m->panel == 1 ? H * 0.70f : m->panel == 2 ? H * 0.03f : H * 0.36f;
    *x0 = W * 0.16f; *x1 = W * 0.84f; *y1 = *y0 + H * 0.27f;
}

/* ---- the stage on the screen (render thread; API 5, PAD-1948) ------------------ */
static void st_layer_drop(st_layer_t *l)
{
    if (l->vid) { video_stop(l->vid); l->vid = NULL; }
    else if (l->bmp && al_destroy_bitmap_) al_destroy_bitmap_(l->bmp);
    l->bmp = NULL;
}
static void st_layer_drop_old(st_layer_t *l)     /* PAD-1987: the one kept for the cut */
{
    if (l->ovid) { video_stop(l->ovid); l->ovid = NULL; }
    else if (l->obmp && al_destroy_bitmap_) al_destroy_bitmap_(l->obmp);
    l->obmp = NULL;
}
static int st_is_video(const char *f)
{
    const char *e = strrchr(f, '.');
    return e && (!strcasecmp(e, ".webm") || !strcasecmp(e, ".mp4") || !strcasecmp(e, ".mkv") || !strcasecmp(e, ".ogv"));
}
/* What the code asked for since the last frame: load, start, stop.  on = the mode runs or lingers. */
static void stage_frame(pm_t *m, int on, int paused)
{
    stage_t *st = m->stage;
    if (!st) return;
    for (int i = 0; i < ST_LAYERS; i++) {
        st_layer_t *l = &st->ly[i];
        if (!on && (l->vid || l->bmp || l->ovid || l->obmp || *l->file)) { st_layer_drop(l); st_layer_drop_old(l); l->file[0] = 0; l->swap = 0; continue; }
        if (l->swap) {
            l->swap = 0;
            /* PAD-1987: a new video has no frame for a frame or two: what the layer showed stays up till
             * it has (a picture is read here, at once, and "" takes the layer off now, as asked) */
            int shown = (l->vid && l->vid->seq && !l->vid->failed) || (!l->vid && l->bmp);
            if (*l->file && st_is_video(l->file) && shown) {
                st_layer_drop_old(l);            /* what is on the screen now stays till the new one is up */
                l->ovid = l->vid; l->obmp = l->vid ? NULL : l->bmp; l->obw = l->bw; l->obh = l->bh;
                l->vid = NULL; l->bmp = NULL; l->o_t0 = now_ms();
                if (!l->o_saved) { memcpy(l->o_at, l->at1, sizeof l->o_at); l->o_op = 1; }
            } else {
                st_layer_drop(l);                /* never shown: the one kept before it stays up instead */
                if (!*l->file || !st_is_video(l->file)) st_layer_drop_old(l);
            }
            l->o_saved = 0;
            if (*l->file && al.ok) {
                if (st_is_video(l->file)) {
                    l->vid = video_open(l->file, l->how == 2);
                    if (!l->vid) { lg("\"%s\": layer %d: video is off, %s not shown", m->name, i, l->file); l->file[0] = 0; }
                } else {
                    char path[700];
                    snprintf(path, sizeof path, "%s%s%s", *l->file == '/' ? "" : moddir, *l->file == '/' ? "" : "/", l->file);
                    int fl = al.get_flags(); al.set_flags(AL_VIDEO_BITMAP);
                    l->bmp = al.load(path);
                    al.set_flags(fl);
                    if (l->bmp) { l->bw = al.bw(l->bmp); l->bh = al.bh(l->bmp); }
                    else { lg("\"%s\": layer %d: Allegro could not read picture %s", m->name, i, path); l->file[0] = 0; }
                }
            }
        }
        if ((l->ovid || l->obmp) && (!l->vid || l->vid->seq || l->vid->failed || now_ms() - l->o_t0 > 1500))
            st_layer_drop_old(l);                /* the new one is up (or never will be) */
        if (l->ovid) l->ovid->pause = paused;
        video_t *v = l->vid;
        if (!v) continue;
        v->pause = paused;
        if (v->failed || (v->ended && l->how == 0)) {      /* a clip played once leaves the stage */
            if (v->failed) lg("\"%s\": layer %d: %s did not play", m->name, i, l->file);
            st_layer_drop(l); l->file[0] = 0;
        }
    }
}
static void stage_draw_text(pm_t *m, float W, float H, int under);
/* The layers, back to front, each text line just under the layer it was put under. */
static void stage_draw_layers(pm_t *m, float W, float H, int from, int to)
{   /* layers from..to-1, each with the text put under it (the first one's text only from layer 0:
     * PAD-1987, the game's score bar between two layers has the text under `from` already) */
    stage_t *st = m->stage;
    if (!st || !al.ok) return;
    for (int i = from; i < to; i++) {
        if (i > from || !from) stage_draw_text(m, W, H, i);
        st_layer_t *l = &st->ly[i];
        void *bmp = l->bmp; int bw = l->bw, bh = l->bh;
        float op, at[4];
        if (l->vid && !l->vid->seq && (l->ovid || l->obmp)) {      /* PAD-1987: the new one's first frame isn't ready */
            bmp = l->obmp; bw = l->obw; bh = l->obh;
            if (l->ovid) { video_upload(l->ovid); bmp = l->ovid->bmp; bw = l->ovid->w; bh = l->ovid->h; }
            op = l->o_op; memcpy(at, l->o_at, sizeof at);
        } else {
            if (l->vid) {
                if (!l->vid->seq) continue;
                video_upload(l->vid);
                bmp = l->vid->bmp; bw = l->vid->w; bh = l->vid->h;
            }
            float e = st_ease(l->at_t0, l->at_ms);
            op = st_op(l->op0, l->op1, l->op_t0, l->op_ms);
            for (int k = 0; k < 4; k++) at[k] = l->at0[k] + (l->at1[k] - l->at0[k]) * e;
        }
        if (!bmp || bw <= 0 || bh <= 0) continue;
        if (op <= 0.003f) continue;
        if (op >= 0.997f || !al.draw_tinted) { draw_fit(bmp, bw, bh, at, W, H); continue; }
        float x = at[0] * W / 100, y = at[1] * H / 100, w = at[2] * W / 100, h = at[3] * H / 100;
        float sc = w / bw < h / bh ? w / bw : h / bh, dw = bw * sc, dh = bh * sc;
        ALLEGRO_COLOR tint = { op, op, op, op };                     /* premultiplied */
        al.draw_tinted(bmp, tint, 0, 0, (float)bw, (float)bh, x + (w - dw) / 2, y + (h - dh) / 2, dw, dh, 0);
    }
}
static void st_commas(long long v, char *out, size_t n)
{
    char raw[32]; snprintf(raw, sizeof raw, "%lld", v < 0 ? -v : v);
    int L = (int)strlen(raw), o = 0;
    if (v < 0 && n > 2) out[o++] = '-';
    for (int i = 0; i < L && o + 2 < (int)n; i++) { out[o++] = raw[i]; if ((L - i - 1) % 3 == 0 && i < L - 1) out[o++] = ','; }
    out[o] = 0;
}
static void stage_draw_text(pm_t *m, float W, float H, int under)
{
    static int (*line_h)(const void *);
    static int (*text_w)(const void *, const char *);
    stage_t *st = m->stage;
    if (!st || !gx.scale_xf || !gx.trans_xf) return;
    if (!line_h) line_h = sym("al_get_font_line_height");
    if (!text_w) text_w = sym("al_get_text_width");
    for (int i = 0; i < ST_LINES; i++) {
        st_line_t *l = &st->ln[i];
        if (l->under != under) continue;
        char num[48]; const char *s = l->text;
        if (l->counting) {
            float e = st_ease(l->n_t0, l->n_ms);
            st_commas(l->n0 + (long long)((double)(l->n1 - l->n0) * e), num, sizeof num);
            s = num;
        }
        float op = st_op(l->op0, l->op1, l->op_t0, l->op_ms);
        if (!*s || op <= 0.003f) continue;
        void *gf = l->font && jfont && plot_os ? jfont(l->font) : NULL;
        if (!gf && !gx.bfont && gx.builtin_font) gx.bfont = gx.builtin_font();
        void *font = gf ? gf : gx.bfont;
        if (!font) continue;
        float bx = l->at[0] * W / 100, by = l->at[1] * H / 100, bw = l->at[2] * W / 100, bh = l->at[3] * H / 100;
        float lh = line_h ? (float)line_h(font) : 8, tw = text_w ? (float)text_w(font, s) : 8.0f * strlen(s);
        if (lh <= 0) lh = 8;
        float sc = bh / lh;
        if (tw > 0 && tw * sc > bw) sc = bw / tw;
        ALLEGRO_COLOR c = { ((l->rgb >> 16) & 0xff) / 255.0f * op, ((l->rgb >> 8) & 0xff) / 255.0f * op, (l->rgb & 0xff) / 255.0f * op, op };
        ALLEGRO_COLOR black = { 0, 0, 0, op };
        ALLEGRO_TRANSFORM t; gx.ident_xf(&t); gx.scale_xf(&t, sc, sc);
        gx.trans_xf(&t, bx + bw / 2, by + (bh - lh * sc) / 2); gx_use(&t);
        if (gf) plot_os(gf, c, black, 2, black, 3, 0, 0, 1, s);
        else gx.draw_text(font, c, 0, 0, 1, s);
        gx.ident_xf(&t); gx_use(&t);
    }
}
/* A mode that is over, its stage still up (jm_linger): a total screen. */
/* PAD-1987: the game's own score bar over a mode's stage (`hud = yes`, jm_hud).  The game draws its
 * frame first, the bar last; on a frame after one that had the bar (its part `hud_part` drawn), our
 * stage's layers under the bar go in just before the game's first draw inside the bar's strip, and
 * the game's draws above the strip after it are left out.  Layers from hud_under up, the panel and
 * the text over everything are drawn at the flip, as always: over the bar.  A frame without the bar
 * (the family chooser, a film of the game's) is ours as before: the stage covers the whole screen. */
static pm_t *hud_m;                               /* the mode whose stage is on the screen, its bar asked for */
static int hud_prev, hud_cur, hud_done, hud_in_flip;
static void *hud_tgt;                             /* where the bar is drawn this frame: the screen, or the game's whole-screen bitmap */
static struct { int frames, bar, injected, scr, surf, skipped; long t; } hud_st;   /* a line a few seconds, for a proof */
static int hud_split(pm_t *m) { return m == hud_m && hud_done ? m->hud_under : 0; }
static void hud_inject(const float *place)     /* place: the bitmap's sx sy ox oy, or NULL for the screen */
{
    static void (*get_clip)(int *, int *, int *, int *), (*set_clip)(int, int, int, int);
    if (!get_clip) { get_clip = sym("al_get_clipping_rectangle"); set_clip = sym("al_set_clipping_rectangle"); }
    pthread_mutex_lock(&mu);
    pm_t *m = hud_m;
    if (m && place && gx.ready > 0 && gx.compose_xf) {      /* the game's bitmap: screen places mapped into it */
        gx.ident_xf(&gx.base); gx.trans_xf(&gx.base, -place[2], -place[3]);
        gx.scale_xf(&gx.base, 1 / place[0], 1 / place[1]); gx.has_base = 1;
    }
    if (m && gx_begin()) {
        int cx = 0, cy = 0, cw = 0, ch = 0, clip = get_clip && set_clip;
        if (clip) { get_clip(&cx, &cy, &cw, &ch); set_clip(0, 0, 8192, 8192); }
        int h = m->hud_under;
        if (running(m)) draw_media(m, gx.W, gx.H);
        stage_draw_layers(m, gx.W, gx.H, 0, h);
        stage_draw_text(m, gx.W, gx.H, h);
        if (clip) set_clip(cx, cy, cw, ch);
        gx_end();
        hud_done = 1;
    }
    gx.has_base = 0;
    pthread_mutex_unlock(&mu);
}
/* At the flip: what the next frame's game draws are checked against. */
static void hud_flip(pm_t *shown)
{
    if (hud_m) {
        hud_st.frames++; hud_st.bar += hud_cur; hud_st.injected += hud_done;
        long t = now_ms();
        if (t - hud_st.t >= 5000) {
            lg("\"%s\": the game's score bar: %d of %d frame(s) had it, the stage went under it on %d (%d drawn on the screen, %d in the game's own bitmap, %d draw(s) above it left out)",
               hud_m->name, hud_st.bar, hud_st.frames, hud_st.injected, hud_st.scr, hud_st.surf, hud_st.skipped);
            memset(&hud_st, 0, sizeof hud_st); hud_st.t = t;
        }
    }
    hud_prev = hud_cur; hud_cur = 0; hud_done = 0; hud_tgt = NULL;
    hud_m = shown && shown->hud_under > 0 && hud_top > 0 ? shown : NULL;
}
JMAPI float jm_hud(int layer)
{
    pm_t *m = jm("jm_hud");
    if (!m) return 100;
    if (layer < 0 || layer > ST_LAYERS) { lg("\"%s\" code: jm_hud: no layer %d (0-%d)", m->name, layer, ST_LAYERS); return hud_top > 0 ? hud_top : 100; }
    m->hud_under = layer;
    lg("\"%s\" code: the game's score bar %s", m->name, !layer ? "off: the stage covers it" : hud_top <= 0 ? "asked for, but this game's bar isn't known (title.cfg hud_bar)" : "over its layers below the one asked for");
    return hud_top > 0 ? hud_top : 100;
}
static int hud_split(pm_t *m);
/* PAD-1987: above the game's score bar the stage is drawn again at the flip, over black and
 * kept to that part of the screen, so nothing of the game's own screen gets through there, whatever
 * call drew it.  The bar's strip keeps what went into the game's frame: the stage with the bar over it. */
static void hud_cover_top(pm_t *m, float W, float H, int h)
{
    static void (*get_clip)(int *, int *, int *, int *), (*set_clip)(int, int, int, int);
    if (!get_clip) { get_clip = sym("al_get_clipping_rectangle"); set_clip = sym("al_set_clipping_rectangle"); }
    if (!h || !get_clip || !set_clip || hud_top <= 0) return;
    int cx, cy, cw, ch, top = (int)(hud_top * H / 100);
    get_clip(&cx, &cy, &cw, &ch);
    set_clip(0, 0, (int)W, top);
    ALLEGRO_COLOR black = { 0, 0, 0, 1 };
    gx.fill_rect(0, 0, W, (float)top, black);
    if (running(m)) draw_media(m, W, H);
    stage_draw_layers(m, W, H, 0, h);
    stage_draw_text(m, W, H, h);
    set_clip(cx, cy, cw, ch);
}
/* PAD-2492: this frame of the clip after a mode (render thread) */
static void vend_frame(void)
{
    if (!vend.v) return;
    if (any_ours_running()) { vend_stop("a mode started"); return; }
    if (vend.v->ended || vend.v->failed) { vend_stop("the clip ran out"); return; }
    if (now_ms() >= vend.until) { vend_stop("30 s"); return; }
    if (!al.ok || !vend.v->seq || !gx_begin()) return;
    video_upload(vend.v);
    if (vend.v->bmp) draw_fit(vend.v->bmp, vend.v->w, vend.v->h, vend.m->vend_at, gx.W, gx.H);
    gx_end();
}

static void draw_linger(pm_t *m)
{
    if (!gx_begin()) return;
    int h = hud_split(m);                         /* PAD-1987: layers under the game's score bar are drawn */
    hud_cover_top(m, gx.W, gx.H, h);
    stage_draw_layers(m, gx.W, gx.H, h, ST_LAYERS);   /* already, with it over them */
    if (h < ST_LAYERS || !h) stage_draw_text(m, gx.W, gx.H, ST_LAYERS);
    gx_end();
}

/* PAD-2369: the gauge's pips, filled from the bottom up the right side (as Pinball Brothers' is drawn) */
static void draw_gauge(pm_t *m, float W, float H)
{
    if (m->gauge_n < 1 || !gx.fill_rect) return;
    float pip = H / 22, gap = pip / 3, x = W - W / 60 - pip, y0 = H * 0.80f;
    for (int k = 0; k < m->gauge_n; k++) {
        float y = y0 - k * (pip + gap) - pip;
        gx.fill_rect(x - 2, y - 2, x + pip + 2, y + pip + 2, col(0x000000c0));
        gx.fill_rect(x, y, x + pip, y + pip, col(k < m->gauge_v ? (m->gauge_rgb << 8) | 0xff : 0x3c3c3cd0));
    }
}

static void draw_screen(pm_t *m)
{
    if (!gx_begin()) return;
    float W = gx.W, H = gx.H;
    int h = hud_split(m);                         /* PAD-1987: under the game's score bar, drawn already */
    if (!h) draw_media(m, W, H);                  /* the mode's video, then its picture, under the panel */
    hud_cover_top(m, W, H, h);
    stage_draw_layers(m, W, H, h, ST_LAYERS);     /* its code's layers (API 5) */
    draw_gauge(m, W, H);
    if (m->panel == 3 || (m->stage && m->stage->panel_off)) { if (h < ST_LAYERS || !h) stage_draw_text(m, W, H, ST_LAYERS); gx_end(); return; }   /* none: no panel and no text, a box or not */
    float x0, y0, x1, y1;
    panel_box(m, W, H, &x0, &y0, &x1, &y1);
    gx.fill_rect(x0, y0, x1, y1, col(m->panel_rgba));
    char total[48], secs[16];
    {   /* 12,345,678 */
        char raw[32]; snprintf(raw, sizeof raw, "%lld", m->has_pnum ? m->pnum : m->total);   /* PAD-2369: jm_progress */
        int L = (int)strlen(raw), o = 0;
        for (int i = 0; i < L; i++) { total[o++] = raw[i]; if ((L - i - 1) % 3 == 0 && i < L - 1) total[o++] = ','; }
        total[o] = 0;
    }
    if (m->no_clock || (m->nmb_on && m->mb_served)) secs[0] = 0;   /* runs to one ball left */
    else snprintf(secs, sizeof secs, "%d", m->secs);
    ALLEGRO_COLOR black = { 0, 0, 0, 1 };
    void *ft = m->font_title && jfont ? jfont(m->font_title) : NULL;
    void *fv = m->font_value && jfont ? jfont(m->font_value) : NULL;
    void *fm = m->font_timer && jfont ? jfont(m->font_timer) : NULL;
    float cx = (x0 + x1) / 2, pw = x1 - x0, ph = y1 - y0;
    const char *title = *m->ctitle ? m->ctitle : m->title;     /* its code's jm_title (PAD-1384) */
    const char *str[3] = { title, total, secs };
    void *fnt[3] = { ft, fv, fm };
    unsigned rgba[3] = { m->title_rgba, m->value_rgba, m->timer_rgba };
    for (int i = 0; i < 3; i++) {
        if (m->has_txt_at[i]) {                  /* PAD-1515: its own box, % of the panel */
            const float *b = m->txt_at[i];
            gx_text_box(fnt[i], rgba[i], x0 + b[0] * pw / 100, y0 + b[1] * ph / 100, b[2] * pw / 100, b[3] * ph / 100, str[i]);
            continue;
        }
        /* the default places: the game font at its own size, else the built-in font 4 times its 8 px */
        float x = i == 2 ? x1 - W * 0.05f : cx;
        static const float gy[3] = { 0.01f, 0.10f, 0.06f }, by[3] = { 0.02f, 0.12f, 0.07f };
        if (plot_os && fnt[i]) plot_os(fnt[i], col(rgba[i]), black, 2, black, 3, x, y0 + H * gy[i], 1, str[i]);
        else gx_text(rgba[i], x, y0 + H * by[i], 4, 1, str[i]);
    }
    stage_draw_text(m, W, H, ST_LAYERS);
    gx_end();
}

/* PAD-1512: the game type menu, over the game's attract */
static void draw_version(void);
static void draw_menu(void)
{
    if (!gx_begin()) return;
    float W = gx.W, H = gx.H, rowh = H * 0.075f;
    int all = gt_count() + 1, n = all < PR_WINDOW ? all : PR_WINDOW;   /* PAD-2132: a window of the lines */
    int first = gt_sel - (n - 1) > 0 ? gt_sel - (n - 1) : 0;
    char title[80];
    if (all > n) snprintf(title, sizeof title, "%s (%d of %d)", ml_heading(gt_title), gt_sel + 1, all);
    else snprintf(title, sizeof title, "%s", ml_heading(gt_title));
    int own = ml_nrow || *ml_title || *ml_normal;     /* PAD-2372: names of the person's own: each fits the panel */
    char hint[128];
    long left = ml_secs - (now_ms() - gt_input_at) / 1000;
    snprintf(hint, sizeof hint, "%s   %ld", !gtl.hint_set && ml_folders() ? ML_HINT : gtl.hint, left > 0 ? left : 0);
    /* its own size: centred, as tall as its lines; a game_type_at box scales the whole layout into it */
    float ph = H * 0.24f + n * rowh, y0 = (H - ph) / 2, x0 = W * 0.22f, x1 = W * 0.78f, s = 1;
    if (gtl.has_at) {
        x0 = gtl.at[0] * W / 100; x1 = x0 + gtl.at[2] * W / 100; y0 = gtl.at[1] * H / 100;
        s = gtl.at[3] * H / 100 / ph; ph *= s; rowh *= s;
    } else if (ph > H * 0.96f) {     /* a full window of lines is taller than the screen: the whole menu shrinks to fit */
        s = H * 0.96f / ph; ph *= s; rowh *= s; y0 = (H - ph) / 2;
    }
    float y1 = y0 + ph, cx = (x0 + x1) / 2, in = (x1 - x0) * 0.054f;
    if (gtl.pic_bmp && al.ok) draw_fit(gtl.pic_bmp, gtl.pic_w, gtl.pic_h, gtl.pic_at, W, H);   /* under the panel */
    if (gtl.panel & 0xff) gx.fill_rect(x0, y0, x1, y1, col(gtl.panel));
    if (gtl.bar & 0xff) {
        gx.fill_rect(x0, y0, x1, y0 + H * 0.006f * s, col(gtl.bar));
        gx.fill_rect(x0, y1 - H * 0.006f * s, x1, y1, col(gtl.bar));
    }
    ALLEGRO_COLOR black = { 0, 0, 0, 1 };
    void *ft = gtl.font_title && jfont ? jfont(gtl.font_title) : NULL;
    void *fi = gtl.font_item && jfont ? jfont(gtl.font_item) : NULL;
    void *fh = gtl.font_hint && jfont ? jfont(gtl.font_hint) : NULL;
    static int (*line_h)(const void *);
    if (!line_h) line_h = sym("al_get_font_line_height");
    /* a game font when title.cfg names one, else the built-in font at `sc` times its 8 px; either
     * one centred on `mid`, so a game font of any size sits where the built-in one does */
#define GT_TEXT(f, rgba, mid, sc, str) do { \
        if (plot_os && (f)) plot_os((f), col(rgba), black, 2, black, 3, cx, (mid) - (line_h ? line_h(f) : 0) / 2.0f, 1, (str)); \
        else gx_text((rgba), cx, (mid) - 4 * (sc) * s, (sc) * s, 1, (str)); } while (0)
    /* PAD-1515: a box of the menu's (% of it) -> pixels */
#define GT_BOX(b, X, Y, BW, BH) float X = x0 + (b)[0] * (x1 - x0) / 100, Y = y0 + (b)[1] * ph / 100, \
        BW = (b)[2] * (x1 - x0) / 100, BH = (b)[3] * ph / 100
    if (gtl.has_t) { GT_BOX(gtl.t_at, bx, by, bw, bh); gx_text_box(ft, gtl.title, bx, by, bw, bh, title); }
    else if (all > n || own) {   /* the longer title in the panel's width */
        float hh = 8 * 4 * s;
        gx_text_box(ft, gtl.title, x0 + in, y0 + H * 0.055f * s - hh / 2, x1 - x0 - 2 * in, hh, title);
    }
    else GT_TEXT(ft, gtl.title, y0 + H * 0.055f * s, 5, title);
    if (gtl.has_l) {                          /* the lines share the box's height, a row each */
        GT_BOX(gtl.l_at, bx, by, bw, bh);
        float rh = bh / n;
        for (int i = 0; i < n; i++) {
            float top = by + i * rh, bot = top + rh * 0.867f;
            const char *str = gt_label(first + i);
            if (first + i == gt_sel && (gtl.pick_bar & 0xff)) gx.fill_rect(bx, top, bx + bw, bot, col(gtl.pick_bar));
            float th = rh * 0.555f;
            gx_text_box(fi, first + i == gt_sel ? gtl.pick : gtl.item, bx + bw * 0.02f, (top + bot - th) / 2, bw * 0.96f, th, str);
        }
    } else for (int i = 0; i < n; i++) {
        float y = y0 + H * 0.13f * s + i * rowh, top = y - H * 0.012f * s, bot = y + rowh - H * 0.022f * s;
        const char *str = gt_label(first + i);
        if (first + i == gt_sel && (gtl.pick_bar & 0xff)) gx.fill_rect(x0 + in, top, x1 - in, bot, col(gtl.pick_bar));
        if (own || gt_ref(first + i, ML_MODE) >= 0 || gt_ref(first + i, ML_GAME) >= 0) {   /* PAD-2132: a practice line is longer: it fits the panel */
            float hh = 8 * 3.2f * s;
            gx_text_box(fi, first + i == gt_sel ? gtl.pick : gtl.item, x0 + in * 1.4f, (top + bot - hh) / 2, x1 - x0 - 2.8f * in, hh, str);
        } else GT_TEXT(fi, first + i == gt_sel ? gtl.pick : gtl.item, (top + bot) / 2, 4, str);
    }
    if (*gtl.hint) {
        if (gtl.has_h) { GT_BOX(gtl.h_at, bx, by, bw, bh); gx_text_box(fh, gtl.hint_rgba, bx, by, bw, bh, hint); }
        else if (plot_os && fh) GT_TEXT(fh, gtl.hint_rgba, y1 - H * 0.065f * s, 2.5f, hint);
        else {      /* the built-in font at 2.5 times its 8 px, narrower when it would run past the panel (PAD-2028) */
            float hh = 8 * 2.5f * s;
            gx_text_box(NULL, gtl.hint_rgba, x0 + in, y1 - H * 0.065f * s - hh / 2, x1 - x0 - 2 * in, hh, hint);
        }
    }
#undef GT_BOX
#undef GT_TEXT
    draw_version();
    gx_end();
}

/* PAD-1992: a challenge's score table in attract, in the mode's look: its picture, the panel
 * (score_table_at), its fonts and colors (the mode's own title and value ones unless it names others) */
static void ts_commas(long long v, char *out, size_t n)
{
    char raw[32]; snprintf(raw, sizeof raw, "%lld", v);
    int L = (int)strlen(raw); size_t o = 0;
    for (int i = 0; i < L && o + 2 < n; i++) { out[o++] = raw[i]; if ((L - i - 1) % 3 == 0 && i < L - 1) out[o++] = ','; }
    out[o] = 0;
}
static void ts_heading(const pm_t *m, char *out, size_t n)
{
    if (*m->ts_title) snprintf(out, n, "%s", m->ts_title);
    else snprintf(out, n, "%s HIGH SCORES", *m->title ? m->title : m->name);
}
/* the screen behind it (the game's attract never shows through), its picture and panel; the panel's box */
static int ts_backdrop(pm_t *m, float *x0, float *y0, float *bw, float *bh, void **ft, void **fl, unsigned *tc, unsigned *lc)
{
    if (!gx_begin()) return 0;
    float W = gx.W, H = gx.H;
    gx.fill_rect(0, 0, W, H, col(0x000000ff));
    if (m->ts_bmp && al.ok) draw_fit(m->ts_bmp, m->ts_bw, m->ts_bh, m->ts_pic_at, W, H);
    *x0 = m->ts_at[0] * W / 100; *y0 = m->ts_at[1] * H / 100; *bw = m->ts_at[2] * W / 100; *bh = m->ts_at[3] * H / 100;
    if (m->ts_panel & 0xff) gx.fill_rect(*x0, *y0, *x0 + *bw, *y0 + *bh, col(m->ts_panel));
    void *a = m->ts_font_title ? m->ts_font_title : m->font_title, *b = m->ts_font_line ? m->ts_font_line : m->font_value;
    *ft = a && jfont ? jfont(a) : NULL; *fl = b && jfont ? jfont(b) : NULL;
    *tc = m->ts_title_rgba ? m->ts_title_rgba : m->title_rgba;
    *lc = m->ts_line_rgba ? m->ts_line_rgba : m->value_rgba;
    return 1;
}
/* PAD-1997: the installed version, small, centred at the foot of the screen */
static void draw_version(void)
{
    if (!*pad_version_line) return;
    float sc = gx.H / 400.0f;
    gx_text(0xb4b4b4ff, gx.W / 2, gx.H - 14 * sc, sc, 1, pad_version_line);
}
static void draw_table(pm_t *m)
{
    float x0, y0, bw, bh; void *ft, *fl; unsigned tc, lc;
    if (!ts_backdrop(m, &x0, &y0, &bw, &bh, &ft, &fl, &tc, &lc)) return;
    char head[96]; ts_heading(m, head, sizeof head);
    gx_text_box(ft, tc, x0 + bw * 0.05f, y0 + bh * 0.04f, bw * 0.9f, bh * 0.12f, head);
    float ry = y0 + bh * 0.21f, rh = bh * 0.75f / (m->ts_places ? m->ts_places : 1), th = rh * 0.62f;
    int lit = (now_ms() / 300) & 1;
    float nw = 0.24f;           /* the names' width: room for initials, and more once a player has typed a name (PAD-2536) */
    for (int i = 0; i < m->ts_n; i++) if (strlen(m->ts[i].ini) > 4) nw = 0.46f;
    for (int i = 0; i < m->ts_places; i++) {
        float ty = ry + i * rh + (rh - th) / 2;
        unsigned c = i == ts_hl && lit ? tc : lc;
        char rank[12], score[40] = "";
        snprintf(rank, sizeof rank, "%d", i + 1);
        if (i < m->ts_n) ts_commas(m->ts[i].score, score, sizeof score);
        gx_text_box(fl, c, x0 + bw * 0.04f, ty, bw * 0.10f, th, rank);
        gx_text_box(fl, c, x0 + bw * 0.16f, ty, bw * nw, th, i < m->ts_n ? m->ts[i].ini : "---");
        if (*score) gx_text_box(fl, c, x0 + bw * (nw + 0.18f), ty, bw * (0.78f - nw), th, score);
    }
    draw_version();
    gx_end();
}
/* PAD-1512: a mode's progress board: each progress line's picture, lit when the player up has
 * played that start_all mode toward the next start, else its unlit picture (if it has one) */
static void draw_progress(pm_t *m)
{
    int p = co_side();
    if (!p || !al.ok || !gx_begin()) return;
    if (m->prog_bmp) draw_fit(m->prog_bmp, m->prog_bw, m->prog_bh, m->prog_at, gx.W, gx.H);
    for (int i = 0; i < m->nprog; i++) {
        int lit = (m->all_got[p] >> m->prog[i].a) & 1;
        void *b = lit ? m->prog[i].bl : m->prog[i].bu;
        if (b) draw_fit(b, lit ? m->prog[i].wl : m->prog[i].wu, lit ? m->prog[i].hl : m->prog[i].hu,
                        m->prog[i].has_at ? m->prog[i].at : m->prog_at, gx.W, gx.H);
    }
    gx_end();
}

/* ==== PAD-1515: the game's own screen - what it draws, by name, moved =========================
 *
 * A JJP game draws its screens in code (Allegro), so there is no scene file to change. But every
 * picture and every line of text it draws goes through Allegro's draw calls, which the game
 * resolves by name like al_flip_display: the runtime defines them, and so sees each draw. A drawn
 * bitmap or font is named by the game's own exported object that holds it - a sprite (sp_*), an
 * animation, an atlas, a movie, a font (font_*), a displayable - found by a reverse index over those
 * objects' words (and one pointer down: an animation's frame list). title.cfg then moves them:
 *
 *   screen_move = <name> <dx> <dy> [<scale> [<ax> <ay>]]   dx dy in percent of the screen; the scale is about
 *                                               (ax, ay), percent of the screen (the part's centre; the
 *                                               layout editor writes it), else about each draw's own centre
 *   screen_hide = <name>                        not drawn at all
 *
 * A move applies only to what is drawn on the screen itself (the display's backbuffer), never to
 * what the game draws into a bitmap of its own first. A census (JJP_MODS_SCREEN_DIR, the layout
 * editor's "the game's own screen"): a file `request` there holding a label makes the runtime save
 * the next frame as <label>.png (the game's frame, before anything of ours is drawn) and every named
 * part drawn in it, with its boxes, as <label>.json. Our own drawing (draw_screen, draw_menu, ...)
 * passes through untouched: `gs_ours` is set between gx_begin and gx_end.
 */
#define GS_NAMES 4096
#define GS_CACHE 16384
#define GS_MOVES 64
#define GS_REC 512
static char (*gs_names)[64];                         /* interned part names */
static int gs_nnames;
static signed char *gs_kind;                         /* per name: 0 unnamed, 1 sprite/picture, 2 font, 3 movie */
static short *gs_move;                               /* per name: its screen_move index, -1 none */
static struct { const void *p; int id; long t; } *gs_cache;
static struct { char name[64]; float dx, dy, sc, ax, ay; int hide, anchored; } gs_moves[GS_MOVES];
static int gs_nmoves;
static int gs_any_moves;
static char gs_dir[512];                             /* the census folder */
static int gs_rec;                                   /* 1: this frame is recorded */
static int gs_depth;                                 /* inside one of the game's draws: a text's glyphs */
static char gs_label[64];
#define GS_RECTS 24
/* a part's box (the union of its draws nearby) and each draw's own box: the layout editor moves those
 * pieces of the frame, not the background between them */
static struct { int id; float x0, y0, x1, y1; char text[48]; int n, nr; float r[GS_RECTS][4]; } gs_recs[GS_REC];
static int gs_nrec;
static long gs_index_t;                              /* when the reverse index was last built (ms) */
static struct { uintptr_t v; int obj, depth; } *gs_idx;
static int gs_nidx, gs_capidx;
static struct { char name[64]; uintptr_t addr; size_t size; int kind; } *gs_objs;
static int gs_nobjs, gs_capobjs;
static uintptr_t gs_vts[96]; static int gs_vkind[96]; static int gs_nvts;

static struct {
    int ok;
    const ALLEGRO_TRANSFORM *(*cur)(void);
    void (*copy)(ALLEGRO_TRANSFORM *, const ALLEGRO_TRANSFORM *);
    void (*compose)(ALLEGRO_TRANSFORM *, const ALLEGRO_TRANSFORM *);
    void (*use)(const ALLEGRO_TRANSFORM *);
    void (*ident)(ALLEGRO_TRANSFORM *);
    void (*translate)(ALLEGRO_TRANSFORM *, float, float);
    void (*scale)(ALLEGRO_TRANSFORM *, float, float);
    void *(*target)(void);
    void *(*backbuffer)(void *);
    void *(*display)(void);
    int (*bw)(void *), (*bh)(void *);
    void *(*parent)(void *);
    int (*text_w)(const void *, const char *);
    int (*ustr_w)(const void *, const void *);
    int (*line_h)(const void *);
    const char *(*cstr)(const void *);
    int (*save)(const char *, void *);
} ga;

static int gs_setup(void)
{
    static int tried;
    if (tried) return ga.ok;
    tried = 1;
    ga.cur = sym("al_get_current_transform"); ga.copy = sym("al_copy_transform");
    ga.compose = sym("al_compose_transform"); ga.use = sym("al_use_transform");
    ga.ident = sym("al_identity_transform"); ga.translate = sym("al_translate_transform");
    ga.scale = sym("al_scale_transform"); ga.target = sym("al_get_target_bitmap");
    ga.backbuffer = sym("al_get_backbuffer"); ga.display = sym("al_get_current_display");
    ga.bw = sym("al_get_bitmap_width"); ga.bh = sym("al_get_bitmap_height");
    ga.parent = sym("al_get_parent_bitmap"); ga.text_w = sym("al_get_text_width");
    ga.ustr_w = sym("al_get_ustr_width"); ga.line_h = sym("al_get_font_line_height");
    ga.cstr = sym("al_cstr"); ga.save = sym("al_save_bitmap");
    ga.ok = ga.cur && ga.copy && ga.compose && ga.use && ga.ident && ga.translate && ga.scale && ga.target
            && ga.backbuffer && ga.display && ga.bw && ga.bh;
    gs_names = calloc(GS_NAMES, sizeof *gs_names);
    gs_kind = calloc(GS_NAMES, 1);
    gs_move = malloc(GS_NAMES * sizeof *gs_move);
    gs_cache = calloc(GS_CACHE, sizeof *gs_cache);
    if (!gs_names || !gs_kind || !gs_move || !gs_cache) ga.ok = 0;
    lg("screen: the game's own drawing %s", ga.ok ? "seen" : "NOT seen (allegro calls missing)");
    return ga.ok;
}

static int gs_intern(const char *n, int kind)
{
    for (int i = 0; i < gs_nnames; i++) if (!strcmp(gs_names[i], n)) return i;
    if (gs_nnames >= GS_NAMES) return -1;
    snprintf(gs_names[gs_nnames], 64, "%s", n);
    gs_kind[gs_nnames] = (signed char)kind;
    gs_move[gs_nnames] = -1;
    for (int m = 0; m < gs_nmoves; m++) if (!strcmp(gs_moves[m].name, n)) gs_move[gs_nnames] = (short)m;
    return gs_nnames++;
}

/* the game's classes whose objects hold what it draws, by their vtable symbols */
static void cb_gs_vts(const char *name, uintptr_t addr, size_t size)
{
    (void)size;
    if (strncmp(name, "_ZTV", 4) || gs_nvts >= 96) return;
    int kind = strstr(name, "Font") ? 2 : strstr(name, "Movie") ? 3
             : strstr(name, "Sprite") || strstr(name, "Anim") || strstr(name, "Atlas") || strstr(name, "Image")
               || strstr(name, "Displayable") || strstr(name, "Bitmap") || strstr(name, "Asset") ? 1 : 0;
    if (!kind) return;
    gs_vts[gs_nvts] = addr + 16; gs_vkind[gs_nvts++] = kind;
}
static void cb_gs_objs(const char *name, uintptr_t addr, size_t size)
{
    if (size < 16 || size > 65536 || !strncmp(name, "_Z", 2)) return;
    uintptr_t vt = *(const uintptr_t *)addr;
    int kind = 0;
    for (int i = 0; i < gs_nvts; i++) if (gs_vts[i] == vt) { kind = gs_vkind[i]; break; }
    if (!kind) return;
    if (gs_nobjs >= gs_capobjs) {
        int cap = gs_capobjs ? gs_capobjs * 2 : 512;
        void *p = realloc(gs_objs, cap * sizeof *gs_objs);
        if (!p) return;
        gs_objs = p; gs_capobjs = cap;
    }
    snprintf(gs_objs[gs_nobjs].name, 64, "%s", name);
    gs_objs[gs_nobjs].addr = addr; gs_objs[gs_nobjs].size = size; gs_objs[gs_nobjs].kind = kind;
    gs_nobjs++;
}

static void gs_idx_add(uintptr_t v, int obj, int depth)
{
    if (v < 0x10000 || (v & 7)) return;
    if (gs_nidx >= gs_capidx) {
        int cap = gs_capidx ? gs_capidx * 2 : 65536;
        void *p = realloc(gs_idx, cap * sizeof *gs_idx);
        if (!p) return;
        gs_idx = p; gs_capidx = cap;
    }
    gs_idx[gs_nidx].v = v; gs_idx[gs_nidx].obj = obj; gs_idx[gs_nidx].depth = depth; gs_nidx++;
}
static int gs_idx_cmp(const void *a, const void *b)
{
    const uintptr_t x = *(const uintptr_t *)a, y = *(const uintptr_t *)b;
    return x < y ? -1 : x > y;
}
/* a read that cannot fault: our own process through process_vm_readv */
static int gs_peek(uintptr_t at, void *out, size_t n)
{
    struct iovec l = { out, n }, r = { (void *)at, n };
    return syscall(SYS_process_vm_readv, getpid(), &l, 1UL, &r, 1UL, 0UL) == (long)n;
}

/* The reverse index: every word of every such object, and the words one pointer down (64 of them):
 * a sprite's bitmap, an animation's frame list, a font's ALLEGRO_FONT. */
static void gs_build_index(void)
{
    if (!gs_nvts) { walk_dynsym(cb_gs_vts); }
    if (!gs_nobjs) { walk_dynsym(cb_gs_objs); lg("screen: %d of the game's objects hold what it draws (%d classes)", gs_nobjs, gs_nvts); }
    gs_nidx = 0;
    uintptr_t buf[64];
    for (int o = 0; o < gs_nobjs; o++) {
        const uintptr_t *w = (const uintptr_t *)gs_objs[o].addr;
        size_t nw = gs_objs[o].size / 8;
        if (nw > 512) nw = 512;
        for (size_t i = 1; i < nw; i++) {
            gs_idx_add(w[i], o, 0);
            if (w[i] >= 0x10000 && !(w[i] & 7) && gs_peek(w[i], buf, sizeof buf))
                for (int k = 0; k < 64; k++) gs_idx_add(buf[k], o, 1);
        }
    }
    qsort(gs_idx, gs_nidx, sizeof *gs_idx, gs_idx_cmp);
    gs_index_t = now_ms();
}
static int gs_lookup(uintptr_t v)
{
    int lo = 0, hi = gs_nidx - 1, best = -1;
    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        if (gs_idx[mid].v < v) lo = mid + 1;
        else { if (gs_idx[mid].v == v) best = mid; hi = mid - 1; }
    }
    if (best < 0) return -1;
    int pick = best;                                  /* a direct hold wins over one pointer down */
    for (int i = best; i < gs_nidx && gs_idx[i].v == v; i++) if (gs_idx[i].depth == 0) { pick = i; break; }
    return gs_idx[pick].obj;
}

/* The part's name for a drawn bitmap or font: its interned id (>= 0) when a game object holds it;
 * when none does, -2 - the id of a label ("bitmap 64x64", "unnamed font"): shown, never moved.
 * -1: no name table. Unnamed answers are asked again after 3 s (the index is built again then). */
static int gs_name_of(const void *p, int is_font)
{
    unsigned h = (unsigned)(((uintptr_t)p >> 4) * 2654435761u) % GS_CACHE, slot = GS_CACHE;
    long t = now_ms();
    for (int k = 0; k < 8; k++) {
        unsigned j = (h + k) % GS_CACHE;
        if (gs_cache[j].p == p) {
            if (gs_cache[j].id >= 0 || t - gs_cache[j].t < 3000) return gs_cache[j].id;
            slot = j; break;
        }
        if (slot == GS_CACHE && (!gs_cache[j].p || gs_cache[j].p == (void *)1)) slot = j;
        if (!gs_cache[j].p) break;
    }
    int obj = -1;
    const void *q = p;
    if (!is_font && ga.parent) { void *par = ga.parent((void *)p); if (par) q = par; }
    if (gs_nidx) obj = gs_lookup((uintptr_t)q);
    if (obj < 0 && t - gs_index_t > 3000) { gs_build_index(); obj = gs_lookup((uintptr_t)q); }
    int ret;
    const char *file = obj < 0 && !is_font && gs_nfiles ? gs_file_of(q) : NULL;
    if (obj >= 0) ret = gs_intern(gs_objs[obj].name, is_font ? 2 : gs_objs[obj].kind);
    else if (file) ret = gs_intern(file, 1);
    else {
        char n[64];
        if (is_font) snprintf(n, sizeof n, "unnamed font");
        else snprintf(n, sizeof n, "bitmap %dx%d", ga.bw((void *)q), ga.bh((void *)q));
        int id = gs_intern(n, is_font ? 2 : 0);
        ret = id >= 0 ? -2 - id : -1;
    }
    if (slot == GS_CACHE) slot = h;                     /* a full run: take its first */
    gs_cache[slot].p = p; gs_cache[slot].id = ret; gs_cache[slot].t = t;
    return ret;
}

/* Where the game draws. Wonka (and its engine) draws its screen into bitmaps of its own - a canvas
 * the size of the screen, and layers it draws into the canvas - and puts the canvas on the display in a
 * draw or three. A SURFACE is a bitmap the game draws into and then draws, itself, onto the display or
 * onto another surface: that draw maps the surface's pixels to the screen's (scale and offset, kept from
 * frame to frame, since a surface is filled before it is composited). Every part drawn into a surface is
 * a part of the screen. gs_where: 0 neither (a target not mapped yet), 1 the display, 2 a surface. */
#define GS_SURF 48
#define GS_TGT 96
/* small: under half the screen - a piece of the HUD drawn whole and then placed (a score box's digits);
 * it is one part, named by the first named part drawn into it (id), moved as a whole */
static struct { void *bmp; float sx, sy, ox, oy; long t; int small, id; } gs_surf[GS_SURF];
static int gs_nsurf_log;
static struct { void *bmp; long t; } gs_tgt[GS_TGT];   /* bitmaps the game has drawn into lately */
static int gs_disp_w, gs_disp_h;
static int gs_where(int *c)
{
    void *d = ga.display();
    if (!d) return 0;
    void *t = ga.target();
    if (t == ga.backbuffer(d)) return 1;
    for (int i = 0; i < GS_SURF; i++) if (gs_surf[i].bmp && gs_surf[i].bmp == t) { *c = i; return 2; }
    long now = now_ms();                              /* a target of the game's: remember it */
    int old = 0;
    for (int i = 0; i < GS_TGT; i++) {
        if (gs_tgt[i].bmp == t) { gs_tgt[i].t = now; return 0; }
        if (gs_tgt[i].t < gs_tgt[old].t) old = i;
    }
    gs_tgt[old].bmp = t; gs_tgt[old].t = now;
    return 0;
}
/* A bitmap drawn onto the display or a surface, at (x0 y0)-(x1 y1) on the screen: when the game has
 * drawn into it, it is a surface (its mapping kept); 1 then (it is not a part itself). */
static int gs_surface_blit(const void *b, float bw, float bh, float x0, float y0, float x1, float y1)
{
    if (!gs_disp_w) { void *d = ga.display(); void *bb = d ? ga.backbuffer(d) : NULL; if (bb) { gs_disp_w = ga.bw(bb); gs_disp_h = ga.bh(bb); } }
    if (!b || bw <= 0 || bh <= 0) return 0;
    int k = -1, old = 0, is_tgt = 0;
    for (int i = 0; i < GS_SURF; i++) {
        if (gs_surf[i].bmp == b) { k = i; break; }
        if (gs_surf[i].t < gs_surf[old].t) old = i;
    }
    if (k < 0) {
        for (int i = 0; i < GS_TGT; i++) if (gs_tgt[i].bmp == b) { is_tgt = 1; break; }
        if (!is_tgt) return 0;
        k = old;
        gs_surf[k].id = -1;
        if (gs_nsurf_log++ < 12)
            lg("screen: the game draws into a %dx%d bitmap and composites it at %.0f,%.0f %.0fx%.0f",
               (int)bw, (int)bh, x0, y0, x1 - x0, y1 - y0);
    }
    gs_surf[k].bmp = (void *)b; gs_surf[k].sx = (x1 - x0) / bw; gs_surf[k].sy = (y1 - y0) / bh;
    gs_surf[k].ox = x0; gs_surf[k].oy = y0; gs_surf[k].t = now_ms();
    gs_surf[k].small = (x1 - x0) * (y1 - y0) < 0.5f * (gs_disp_w ? gs_disp_w : 1360) * (gs_disp_h ? gs_disp_h : 768);
    return gs_surf[k].small ? 2 + k : 1;
}

/* PAD-1987: a game draw while a mode's stage wants the game's score bar over it (hud_m). */
static int gs_hud_box(const void *p, int is_font, int where, int c, float x0, float y0, float x1, float y1)
{
    if (!hud_m || hud_in_flip) return 1;
    if (where == 2 && gs_surf[c].small) {             /* a piece of the HUD being drawn: is it the bar's? */
        if (!hud_cur) { int i = gs_name_of(p, is_font); if (i >= 0 && !strcmp(gs_names[i], hud_part)) hud_cur = 1; }
        return 1;
    }
    int is_part = 0;
    { int i = gs_name_of(p, is_font); if (i >= 0 && !strcmp(gs_names[i], hud_part)) is_part = hud_cur = 1; }
    if (!hud_prev) return 1;
    /* the screen, or a bitmap of the game's the size of the screen that it copies onto it */
    int one = where == 1 || (gs_surf[c].sx > 0.9f && gs_surf[c].sx < 1.1f && gs_surf[c].sy > 0.9f && gs_surf[c].sy < 1.1f
                             && gs_surf[c].ox > -40 && gs_surf[c].ox < 40 && gs_surf[c].oy > -40 && gs_surf[c].oy < 40);
    if (!one) return 1;
    void *tg = ga.target();
    float W = gs_disp_w ? gs_disp_w : 1360, H = gs_disp_h ? gs_disp_h : 768, top = hud_top * H / 100;
    /* the bar starts at its first wide draw in the strip (Godfather's backing), or at the bar's own part
     * when the game paints the bar's backing into its full-screen picture (Guns N' Roses' stage) */
    if (!hud_done && y0 >= top - 1 && ((y1 <= H + 2 && x1 - x0 >= 0.2f * W) || (is_part && y0 < H))) {
        float pl[4] = { gs_surf[c < 0 ? 0 : c].sx, gs_surf[c < 0 ? 0 : c].sy, gs_surf[c < 0 ? 0 : c].ox, gs_surf[c < 0 ? 0 : c].oy };
        hud_inject(where == 2 ? pl : NULL);
        if (hud_done) { hud_tgt = tg; if (where == 1) hud_st.scr++; else hud_st.surf++; }
    }
    if (hud_done && tg == hud_tgt && y0 < top - 1) { hud_st.skipped++; return 0; }   /* above the bar: our stage is there */
    return 1;
}
/* One draw of the game's: its box on the screen (local x y w h through the current transform),
 * recorded for a census and moved or hidden by a screen_move / screen_hide.  Returns 0 to skip
 * the draw (hidden); else 1, with *saved holding the transform to put back when moved > 0. */
static int gs_draw(const void *p, int is_font, float x, float y, float w, float h, const char *text,
                   ALLEGRO_TRANSFORM *saved, int *moved)
{
    *moved = 0;
    if (gs_ours || gs_depth || !installed || !(gs_rec || gs_any_moves || hud_m) || !gs_setup()) return 1;
    int c = -1, where = gs_where(&c);
    if (!where) return 1;
    const ALLEGRO_TRANSFORM *t = ga.cur();
    float xs[4] = { x, x + w, x, x + w }, ys[4] = { y, y, y + h, y + h };
    float x0 = 1e9f, y0 = 1e9f, x1 = -1e9f, y1 = -1e9f;     /* its box where it is drawn */
    for (int i = 0; i < 4; i++) {
        float sx = xs[i] * t->m[0][0] + ys[i] * t->m[1][0] + t->m[3][0];
        float sy = xs[i] * t->m[0][1] + ys[i] * t->m[1][1] + t->m[3][1];
        x0 = sx < x0 ? sx : x0; x1 = sx > x1 ? sx : x1;
        y0 = sy < y0 ? sy : y0; y1 = sy > y1 ? sy : y1;
    }
    float csx = 1, csy = 1;                           /* a surface's pixels on the screen */
    if (where == 2) {
        if (gs_surf[c].small) {                       /* drawn into a piece of the HUD: the piece is the part */
            if (gs_surf[c].id < 0) { int i = gs_name_of(p, is_font); if (i >= 0) gs_surf[c].id = i; }
            if (hud_m) gs_hud_box(p, is_font, where, c, x0, y0, x1, y1);   /* PAD-1987: the bar's piece? */
            return 1;
        }
        csx = gs_surf[c].sx; csy = gs_surf[c].sy;
        x0 = gs_surf[c].ox + x0 * csx; x1 = gs_surf[c].ox + x1 * csx;
        y0 = gs_surf[c].oy + y0 * csy; y1 = gs_surf[c].oy + y1 * csy;
    }
    if (hud_m && !gs_hud_box(p, is_font, where, c, x0, y0, x1, y1)) return 0;   /* PAD-1987 */
    int sf = is_font ? 0 : gs_surface_blit(p, (float)ga.bw((void *)p), (float)ga.bh((void *)p), x0, y0, x1, y1);
    if (sf == 1) return 1;                            /* a screen-sized layer: its parts are what is named */
    int id = gs_name_of(p, is_font);                  /* a piece's own name first (an atlas the game draws into) */
    if (sf >= 2 && id < 0) {                          /* else the first named part drawn into it */
        if (gs_surf[sf - 2].id >= 0) id = gs_surf[sf - 2].id;
        else {
            char n[64]; snprintf(n, sizeof n, "piece %dx%d", ga.bw((void *)p), ga.bh((void *)p));
            int i = gs_intern(n, 0);
            id = i >= 0 ? -2 - i : -1;
        }
    }
    int named = id >= 0;
    if (id < -1) id = -2 - id;                        /* unnamed: recorded by its label, never moved */
    if (gs_rec && id >= 0) {
        int r = -1;                                   /* one record per name and nearby box: a union */
        for (int i = 0; i < gs_nrec; i++)
            if (gs_recs[i].id == id && x0 < gs_recs[i].x1 + 40 && x1 > gs_recs[i].x0 - 40
                && y0 < gs_recs[i].y1 + 40 && y1 > gs_recs[i].y0 - 40) { r = i; break; }
        if (r < 0 && gs_nrec < GS_REC) {
            r = gs_nrec++;
            gs_recs[r].id = id; gs_recs[r].x0 = x0; gs_recs[r].y0 = y0; gs_recs[r].x1 = x1; gs_recs[r].y1 = y1;
            gs_recs[r].n = 0; gs_recs[r].text[0] = 0;
        }
        if (r >= 0 && gs_recs[r].n == 0) gs_recs[r].nr = 0;
        if (r >= 0) {                                 /* this draw's own box, unless one like it is kept */
            int same = 0;
            for (int i = 0; i < gs_recs[r].nr && !same; i++)
                same = x0 >= gs_recs[r].r[i][0] - 1 && y0 >= gs_recs[r].r[i][1] - 1 && x1 <= gs_recs[r].r[i][2] + 1 && y1 <= gs_recs[r].r[i][3] + 1;
            if (!same && gs_recs[r].nr < GS_RECTS) {
                float *q = gs_recs[r].r[gs_recs[r].nr++];
                q[0] = x0; q[1] = y0; q[2] = x1; q[3] = y1;
            }
        }
        if (r >= 0) {
            gs_recs[r].x0 = x0 < gs_recs[r].x0 ? x0 : gs_recs[r].x0; gs_recs[r].y0 = y0 < gs_recs[r].y0 ? y0 : gs_recs[r].y0;
            gs_recs[r].x1 = x1 > gs_recs[r].x1 ? x1 : gs_recs[r].x1; gs_recs[r].y1 = y1 > gs_recs[r].y1 ? y1 : gs_recs[r].y1;
            gs_recs[r].n++;
            if (text && !gs_recs[r].text[0]) snprintf(gs_recs[r].text, sizeof gs_recs[r].text, "%s", text);
        }
    }
    if (!named || gs_move[id] < 0) return 1;
    const typeof(gs_moves[0]) *mv = &gs_moves[gs_move[id]];
    if (mv->hide) return 0;
    /* the move, where the part is drawn: its centre there, the screen's percent in that bitmap's pixels */
    float W = gs_disp_w ? gs_disp_w : 1360, H = gs_disp_h ? gs_disp_h : 768;
    float cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    if (mv->anchored) { cx = mv->ax * W / 100; cy = mv->ay * H / 100; }   /* the whole part scales about one point */
    if (where == 2) { cx = (cx - gs_surf[c].ox) / csx; cy = (cy - gs_surf[c].oy) / csy; }
    ALLEGRO_TRANSFORM m, nt;
    ga.copy(saved, t);
    ga.ident(&m);
    ga.translate(&m, -cx, -cy);
    ga.scale(&m, mv->sc, mv->sc);
    ga.translate(&m, cx + mv->dx * W / 100 / csx, cy + mv->dy * H / 100 / csy);
    ga.copy(&nt, t);
    ga.compose(&nt, &m);
    ga.use(&nt);
    *moved = 1;
    return 1;
}
#define GS_DONE() do { if (moved) ga.use(&saved); } while (0)

static void *gs_real(const char *n) { return dlsym(RTLD_NEXT, n); }

/* The draw calls the game makes, each passed on to Allegro's own. */
void al_draw_bitmap(void *b, float dx, float dy, int fl)
{
    static void (*r)(void *, float, float, int); if (!r) r = gs_real("al_draw_bitmap");
    ALLEGRO_TRANSFORM saved; int moved;
    if (!gs_draw(b, 0, dx, dy, b && ga.bw ? ga.bw(b) : 0, b && ga.bh ? ga.bh(b) : 0, NULL, &saved, &moved)) return;
    gs_depth++; r(b, dx, dy, fl); gs_depth--; GS_DONE();
}
void al_draw_tinted_bitmap(void *b, ALLEGRO_COLOR c, float dx, float dy, int fl)
{
    static void (*r)(void *, ALLEGRO_COLOR, float, float, int); if (!r) r = gs_real("al_draw_tinted_bitmap");
    ALLEGRO_TRANSFORM saved; int moved;
    if (!gs_draw(b, 0, dx, dy, b && ga.bw ? ga.bw(b) : 0, b && ga.bh ? ga.bh(b) : 0, NULL, &saved, &moved)) return;
    gs_depth++; r(b, c, dx, dy, fl); gs_depth--; GS_DONE();
}
void al_draw_bitmap_region(void *b, float sx, float sy, float sw, float sh, float dx, float dy, int fl)
{
    static void (*r)(void *, float, float, float, float, float, float, int); if (!r) r = gs_real("al_draw_bitmap_region");
    ALLEGRO_TRANSFORM saved; int moved;
    if (!gs_draw(b, 0, dx, dy, sw, sh, NULL, &saved, &moved)) return;
    gs_depth++; r(b, sx, sy, sw, sh, dx, dy, fl); gs_depth--; GS_DONE();
}
void al_draw_tinted_bitmap_region(void *b, ALLEGRO_COLOR c, float sx, float sy, float sw, float sh, float dx, float dy, int fl)
{
    static void (*r)(void *, ALLEGRO_COLOR, float, float, float, float, float, float, int);
    if (!r) r = gs_real("al_draw_tinted_bitmap_region");
    ALLEGRO_TRANSFORM saved; int moved;
    if (!gs_draw(b, 0, dx, dy, sw, sh, NULL, &saved, &moved)) return;
    gs_depth++; r(b, c, sx, sy, sw, sh, dx, dy, fl); gs_depth--; GS_DONE();
}
void al_draw_scaled_bitmap(void *b, float sx, float sy, float sw, float sh, float dx, float dy, float dw, float dh, int fl)
{
    static void (*r)(void *, float, float, float, float, float, float, float, float, int);
    if (!r) r = gs_real("al_draw_scaled_bitmap");
    ALLEGRO_TRANSFORM saved; int moved;
    if (!gs_draw(b, 0, dx, dy, dw, dh, NULL, &saved, &moved)) return;
    gs_depth++; r(b, sx, sy, sw, sh, dx, dy, dw, dh, fl); gs_depth--; GS_DONE();
}
void al_draw_tinted_scaled_bitmap(void *b, ALLEGRO_COLOR c, float sx, float sy, float sw, float sh, float dx, float dy,
                                  float dw, float dh, int fl)
{
    static void (*r)(void *, ALLEGRO_COLOR, float, float, float, float, float, float, float, float, int);
    if (!r) r = gs_real("al_draw_tinted_scaled_bitmap");
    ALLEGRO_TRANSFORM saved; int moved;
    if (!gs_draw(b, 0, dx, dy, dw, dh, NULL, &saved, &moved)) return;
    gs_depth++; r(b, c, sx, sy, sw, sh, dx, dy, dw, dh, fl); gs_depth--; GS_DONE();
}
/* the rotated ones: their box is the unrotated one around (dx, dy), as wide as drawn */
void al_draw_rotated_bitmap(void *b, float cx, float cy, float dx, float dy, float a, int fl)
{
    static void (*r)(void *, float, float, float, float, float, int); if (!r) r = gs_real("al_draw_rotated_bitmap");
    ALLEGRO_TRANSFORM saved; int moved;
    if (!gs_draw(b, 0, dx - cx, dy - cy, b && ga.bw ? ga.bw(b) : 0, b && ga.bh ? ga.bh(b) : 0, NULL, &saved, &moved)) return;
    gs_depth++; r(b, cx, cy, dx, dy, a, fl); gs_depth--; GS_DONE();
}
void al_draw_tinted_rotated_bitmap(void *b, ALLEGRO_COLOR c, float cx, float cy, float dx, float dy, float a, int fl)
{
    static void (*r)(void *, ALLEGRO_COLOR, float, float, float, float, float, int);
    if (!r) r = gs_real("al_draw_tinted_rotated_bitmap");
    ALLEGRO_TRANSFORM saved; int moved;
    if (!gs_draw(b, 0, dx - cx, dy - cy, b && ga.bw ? ga.bw(b) : 0, b && ga.bh ? ga.bh(b) : 0, NULL, &saved, &moved)) return;
    gs_depth++; r(b, c, cx, cy, dx, dy, a, fl); gs_depth--; GS_DONE();
}
void al_draw_scaled_rotated_bitmap(void *b, float cx, float cy, float dx, float dy, float xs, float ys, float a, int fl)
{
    static void (*r)(void *, float, float, float, float, float, float, float, int);
    if (!r) r = gs_real("al_draw_scaled_rotated_bitmap");
    ALLEGRO_TRANSFORM saved; int moved;
    float w = b && ga.bw ? ga.bw(b) * xs : 0, h = b && ga.bh ? ga.bh(b) * ys : 0;
    if (!gs_draw(b, 0, dx - cx * xs, dy - cy * ys, w, h, NULL, &saved, &moved)) return;
    gs_depth++; r(b, cx, cy, dx, dy, xs, ys, a, fl); gs_depth--; GS_DONE();
}
void al_draw_tinted_scaled_rotated_bitmap(void *b, ALLEGRO_COLOR c, float cx, float cy, float dx, float dy, float xs, float ys,
                                          float a, int fl)
{
    static void (*r)(void *, ALLEGRO_COLOR, float, float, float, float, float, float, float, int);
    if (!r) r = gs_real("al_draw_tinted_scaled_rotated_bitmap");
    ALLEGRO_TRANSFORM saved; int moved;
    float w = b && ga.bw ? ga.bw(b) * xs : 0, h = b && ga.bh ? ga.bh(b) * ys : 0;
    if (!gs_draw(b, 0, dx - cx * xs, dy - cy * ys, w, h, NULL, &saved, &moved)) return;
    gs_depth++; r(b, c, cx, cy, dx, dy, xs, ys, a, fl); gs_depth--; GS_DONE();
}
void al_draw_tinted_scaled_rotated_bitmap_region(void *b, float sx, float sy, float sw, float sh, ALLEGRO_COLOR c,
                                                 float cx, float cy, float dx, float dy, float xs, float ys, float a, int fl)
{
    static void (*r)(void *, float, float, float, float, ALLEGRO_COLOR, float, float, float, float, float, float, float, int);
    if (!r) r = gs_real("al_draw_tinted_scaled_rotated_bitmap_region");
    ALLEGRO_TRANSFORM saved; int moved;
    if (!gs_draw(b, 0, dx - cx * xs, dy - cy * ys, sw * xs, sh * ys, NULL, &saved, &moved)) return;
    gs_depth++; r(b, sx, sy, sw, sh, c, cx, cy, dx, dy, xs, ys, a, fl); gs_depth--; GS_DONE();
}
/* text: its box from the font's width and line height, as Allegro aligns it (1 centre, 2 right) */
static float gs_ax(float x, float w, int fl) { return (fl & 1) ? x - w / 2 : (fl & 2) ? x - w : x; }
void al_draw_text(const void *f, ALLEGRO_COLOR c, float x, float y, int fl, const char *s)
{
    static void (*r)(const void *, ALLEGRO_COLOR, float, float, int, const char *); if (!r) r = gs_real("al_draw_text");
    ALLEGRO_TRANSFORM saved; int moved = 0;
    if (!gs_ours && installed && (gs_rec || gs_any_moves || hud_m) && gs_setup()) {
        float w = ga.text_w && s ? (float)ga.text_w(f, s) : 0, h = ga.line_h ? (float)ga.line_h(f) : 0;
        if (!gs_draw(f, 1, gs_ax(x, w, fl), y, w, h, s, &saved, &moved)) return;
    }
    gs_depth++; r(f, c, x, y, fl, s); gs_depth--; GS_DONE();
}
void al_draw_ustr(const void *f, ALLEGRO_COLOR c, float x, float y, int fl, const void *u)
{
    static void (*r)(const void *, ALLEGRO_COLOR, float, float, int, const void *); if (!r) r = gs_real("al_draw_ustr");
    ALLEGRO_TRANSFORM saved; int moved = 0;
    if (!gs_ours && installed && (gs_rec || gs_any_moves || hud_m) && gs_setup()) {
        float w = ga.ustr_w && u ? (float)ga.ustr_w(f, u) : 0, h = ga.line_h ? (float)ga.line_h(f) : 0;
        if (!gs_draw(f, 1, gs_ax(x, w, fl), y, w, h, ga.cstr && u ? ga.cstr(u) : NULL, &saved, &moved)) return;
    }
    gs_depth++; r(f, c, x, y, fl, u); gs_depth--; GS_DONE();
}
void al_draw_justified_text(const void *f, ALLEGRO_COLOR c, float x1, float x2, float y, float diff, int fl, const char *s)
{
    static void (*r)(const void *, ALLEGRO_COLOR, float, float, float, float, int, const char *);
    if (!r) r = gs_real("al_draw_justified_text");
    ALLEGRO_TRANSFORM saved; int moved = 0;
    if (!gs_ours && installed && (gs_rec || gs_any_moves || hud_m) && gs_setup()) {
        float h = ga.line_h ? (float)ga.line_h(f) : 0;
        if (!gs_draw(f, 1, x1, y, x2 - x1, h, s, &saved, &moved)) return;
    }
    gs_depth++; r(f, c, x1, x2, y, diff, fl, s); gs_depth--; GS_DONE();
}
void al_destroy_bitmap(void *b)
{
    static void (*r)(void *); if (!r) r = gs_real("al_destroy_bitmap");
    if (gs_cache && b) {
        unsigned h = (unsigned)(((uintptr_t)b >> 4) * 2654435761u) % GS_CACHE;
        for (int k = 0; k < 8; k++) { unsigned j = (h + k) % GS_CACHE; if (gs_cache[j].p == b) { gs_cache[j].p = (void *)1; gs_cache[j].id = -1; } }
    }
    r(b);
}

/* The file a bitmap was loaded from. The game reads an asset through its own file manager (opened by
 * path, decrypted, handed to Allegro as a memory file), so a load carries no path; the last path the
 * loading thread opened does. Interposed: open/open64/fopen/fopen64 (the path, per thread id) and
 * Allegro's loads (the bitmap). JJP_MODS_SCREEN_PROBE=1 logs the first of each. */
#define GS_PATHS 64
static struct { long tid, t; char path[160]; } gs_last[GS_PATHS];
static struct { void *bmp; char name[64]; } *gs_files;
static int gs_capfiles, gs_probe = -1, gs_nprobe[8];
static long gs_tid(void) { return syscall(SYS_gettid); }
/* The copy protection fills the game's import table itself, by name AND library version, so a function whose library
 * has versions (FFmpeg's, the C library's) is bound past this preload, straight to the real one.  Every pointer to the
 * real one in the game's own data is made ours.  Done at the first file seen: the table is full by then. */
int avformat_open_input(void **ps, const char *url, const void *fmt, void **opts);
static int gs_take(const char *name, void *ours)
{
    void *real = gs_real(name);
    char exe[300], line[600]; int n = 0;
    ssize_t k = readlink("/proc/self/exe", exe, sizeof exe - 1);
    if (!real || real == ours || k <= 0) return 0;
    exe[k] = 0;
    static FILE *(*rf)(const char *, const char *); if (!rf) rf = gs_real("fopen");
    FILE *f = rf ? rf("/proc/self/maps", "r") : NULL;
    if (!f) return 0;
    while (fgets(line, sizeof line, f)) {
        char *dash = strchr(line, '-'), *sp = dash ? strchr(dash, ' ') : NULL, *path = strchr(line, '/');
        const char *pr = sp ? sp + 1 : "-";              /* the Envelope maps the game's data rwx */
        if (path) path[strcspn(path, "\n")] = 0;
        if (pr[0] != 'r' || (pr[1] != 'w' && pr[2] == 'x') || !path || strcmp(path, exe)) continue;
        unsigned long a = hexnum(line), b = hexnum(dash + 1);
        for (void **p = (void **)a; p < (void **)b; p++) {
            if (*p != real) continue;
            uintptr_t pg = (uintptr_t)p & ~4095ul;
            if (pr[1] != 'w' && mprotect((void *)pg, 4096, PROT_READ | PROT_WRITE)) continue;
            *p = ours; n++;
            if (pr[1] != 'w') mprotect((void *)pg, 4096, PROT_READ);
        }
    }
    fclose(f);
    return n;
}
static void gs_takes(void)
{
    static volatile int done;
    if (done || (!pcl_on && !pth_on) || __sync_lock_test_and_set(&done, 1)) return;
    int c = gs_take("avformat_open_input", (void *)avformat_open_input), o = gs_take("fopen", (void *)fopen),
        o6 = gs_take("fopen64", (void *)fopen64);
    lg("clips and pictures: the game's own calls taken: %d video open, %d file open", c, o + o6);
}
static char gs_clip[400];                             /* PAD-2135: the clip file the game opened last */
static long gs_clip_tid, gs_clip_t;
static void gs_opened(const char *p, int which)
{
    if (!p || (!installed && !pcl_on && !pth_on)) return;
    const char *dot = strrchr(p, '.');
    if (!dot || strchr(dot, '/')) return;
    if (strstr(p, "/jjpe/")) gs_takes();
    static const char *const ext[] = { ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tga", ".dds", ".webm", ".mp4", ".ogv", NULL };
    int pic = 0;
    for (int i = 0; ext[i]; i++) if (!strcasecmp(dot, ext[i])) pic = 1 + (i >= 7);
    if (!pic || strstr(p, "/padmodes/") || !strstr(p, "/jjpe/")) return;     /* the game's own, never ours */
    if (pic == 2 && (pcl_on || pth_on)) {             /* PAD-2135: a clip, for avformat_open_input below */
        pthread_mutex_lock(&pcl_mx);
        gs_clip_tid = gs_tid(); gs_clip_t = now_ms();
        snprintf(gs_clip, sizeof gs_clip, "%s", p);
        pthread_mutex_unlock(&pcl_mx);
    }
    if (!installed && !pth_on) return;
    if (gs_probe < 0) { const char *e = getenv("JJP_MODS_SCREEN_PROBE"); gs_probe = e && *e == '1'; }
    if (gs_probe && gs_nprobe[which]++ < 6) lg("screen probe: open%d %s", which, p);
    long t = gs_tid();
    int k = (int)(t % GS_PATHS);
    gs_last[k].tid = t; gs_last[k].t = now_ms();
    snprintf(gs_last[k].path, sizeof gs_last[k].path, "%s", p);
}
/* PAD-2497: WHICH FILE THESE BYTES ARE.  Guns N' Roses reads every picture and clip at power up, keeps the decrypted
 * bytes, and makes its bitmaps and players from them later, with no path anywhere near.  gamefiles.cfg (the app's
 * Write, plugins/jjp/pipeline.py _jjp_game_files) lists each file a theme or a random clip stands in for:
 * <size> TAB <hash of its first 4096 bytes> TAB <its path in the game>. */
#define GF_HASH 1024
#define GF_HEAD 4096
static struct gf { struct gf *next; long long size; unsigned long long sum; char *path; } *gf_by[GF_HASH];
static int gf_n;
static unsigned long long gf_sum(const unsigned char *p, size_t n)
{
    unsigned long long h = 14695981039346656037ull;
    for (size_t i = 0; i < n; i++) h = (h ^ p[i]) * 1099511628211ull;
    return h;
}
static void gf_load(void)
{
    char p[700], line[600];
    snprintf(p, sizeof p, "%s/gamefiles.cfg", moddir);
    FILE *f = fopen(p, "r");
    if (!f) return;
    while (fgets(line, sizeof line, f)) {
        line[strcspn(line, "\r\n")] = 0;
        char *s = line, *a = strsep(&s, "\t"), *b = strsep(&s, "\t");
        if (!b || !s || *a == '#') continue;
        struct gf *g = calloc(1, sizeof *g);
        if (!g || asprintf(&g->path, "/%s", s) < 0) break;
        while (*a >= '0' && *a <= '9') g->size = g->size * 10 + *a++ - '0';
        g->sum = hexnum(b);
        g->next = gf_by[g->size % GF_HASH]; gf_by[g->size % GF_HASH] = g; gf_n++;
    }
    fclose(f);
}
static const char *gf_path(const void *head, size_t n, long long size)
{
    unsigned long long h = 0;
    if (size <= 0 || !n) return NULL;
    for (struct gf *g = gf_by[size % GF_HASH]; g; g = g->next) {
        if (g->size != size) continue;
        if (!h) h = gf_sum(head, n);
        if (g->sum == h) return g->path;
    }
    return NULL;
}
/* The memory files open now, by handle: the game opens one for every picture at power up and makes the bitmap from it
 * the first time the picture is drawn, on any thread.  A handle used again takes its new file's place. */
#define GF_FPS 16384
static struct { void *fp; const char *path; } gf_fps[GF_FPS];
static pthread_mutex_t gf_mx = PTHREAD_MUTEX_INITIALIZER;
static int gf_at(void *fp)                            /* its place, or the first free one, or -1 (full) */
{
    unsigned h = (unsigned)((uintptr_t)fp >> 4) * 2654435761u >> 18;
    for (int i = 0; i < 64; i++, h++) if (!gf_fps[h % GF_FPS].fp || gf_fps[h % GF_FPS].fp == fp) return h % GF_FPS;
    return -1;
}
static void gf_opened(void *fp, const void *mem, long long size)
{
    if (!gf_n) return;
    const char *p = mem && size > 0 ? gf_path(mem, size < GF_HEAD ? (size_t)size : GF_HEAD, size) : NULL;
    pthread_mutex_lock(&gf_mx);
    int i = gf_at(fp);
    if (i >= 0 && (p || gf_fps[i].fp)) { gf_fps[i].fp = fp; gf_fps[i].path = p; }
    pthread_mutex_unlock(&gf_mx);
}
static const char *gf_of(void *fp)
{
    if (!gf_n || !fp) return NULL;
    pthread_mutex_lock(&gf_mx);
    int i = gf_at(fp);
    const char *p = i >= 0 && gf_fps[i].fp == fp ? gf_fps[i].path : NULL;
    pthread_mutex_unlock(&gf_mx);
    return p;
}
/* the same, for a clip behind the game's own FFmpeg I/O context, left at its start again */
static const char *gf_clip(void *pb)
{
    static int64_t (*size)(void *), (*seek)(void *, int64_t, int); static int (*rd)(void *, unsigned char *, int);
    if (!gf_n || !pb) return NULL;
    if (!size) size = gs_real("avio_size");
    if (!seek) seek = gs_real("avio_seek");
    if (!rd) rd = gs_real("avio_read");
    if (!size || !seek || !rd) return NULL;
    int64_t n = size(pb);
    unsigned char head[GF_HEAD];
    if (n <= 0 || !gf_by[n % GF_HASH] || seek(pb, 0, SEEK_SET) < 0) return NULL;
    int k = rd(pb, head, n < GF_HEAD ? (int)n : GF_HEAD);
    seek(pb, 0, SEEK_SET);
    return k > 0 ? gf_path(head, k, n) : NULL;
}
/* PAD-2497: the theme's picture for the file this thread opened last, loaded by path (it is a plain file; the game's is
 * encrypted), or NULL: the game's own.  Our picture is the size of the game's, so what it sits in never moves. */
static void *th_bitmap(void *fp, int fl, int flags)
{
    if (!pth_on) return NULL;
    long t = gs_tid();
    int k = (int)(t % GS_PATHS);
    const char *path = gf_of(fp);
    if (!path && gs_last[k].tid == t && *gs_last[k].path && now_ms() - gs_last[k].t <= 500) path = gs_last[k].path;
    if (!path) return NULL;
    const char *own = pth_map(path);
    if (!own) return NULL;
    static void *(*rf)(const char *, int), *(*r)(const char *);
    if (!rf) rf = gs_real("al_load_bitmap_flags");
    if (!r) r = gs_real("al_load_bitmap");
    void *b = flags && rf ? rf(own, fl) : r ? r(own) : NULL;
    static int told;
    if (told < 12 || !b) { told++; lg("themes: %s %s %s", path, b ? "shows" : "stays, could not load", own); }
    return b;
}
static void gs_loaded(void *b, int which)
{
    if (!b || !installed) return;
    long t = gs_tid();
    int k = (int)(t % GS_PATHS);
    if (gs_last[k].tid != t || !*gs_last[k].path || now_ms() - gs_last[k].t > 500) return;
    gs_last[k].tid = 0;                               /* one load per file opened */
    const char *base = strrchr(gs_last[k].path, '/');
    base = base ? base + 1 : gs_last[k].path;
    char n[64]; int o = 0;
    o = snprintf(n, sizeof n, "file_");
    for (const char *c = base; *c && *c != '.' && o < 62; c++) n[o++] = isalnum((unsigned char)*c) ? *c : '_';
    n[o] = 0;
    if (gs_probe > 0 && gs_nprobe[4 + (which & 3)]++ < 6) lg("screen probe: load%d %s -> %s %dx%d", which, gs_last[k].path, n,
                                                            ga.bw ? ga.bw(b) : 0, ga.bh ? ga.bh(b) : 0);
    if (gs_nfiles >= gs_capfiles) {
        int cap = gs_capfiles ? gs_capfiles * 2 : 1024;
        void *q = realloc(gs_files, cap * sizeof *gs_files);
        if (!q) return;
        gs_files = q; gs_capfiles = cap;
    }
    gs_files[gs_nfiles].bmp = b;
    snprintf(gs_files[gs_nfiles].name, sizeof gs_files[0].name, "%s", n);
    gs_nfiles++;
}
static const char *gs_file_of(const void *b)
{
    for (int i = gs_nfiles - 1; i >= 0; i--) if (gs_files[i].bmp == b) return gs_files[i].name;
    return NULL;
}
int open(const char *p, int fl, ...)
{
    static int (*r)(const char *, int, ...); if (!r) r = gs_real("open");
    int mode = 0;
    if (fl & (0100 | 020000000)) { va_list ap; va_start(ap, fl); mode = va_arg(ap, int); va_end(ap); }
    gs_opened(p, 0);
    return r(p, fl, mode);
}
int open64(const char *p, int fl, ...)
{
    static int (*r)(const char *, int, ...); if (!r) r = gs_real("open64");
    int mode = 0;
    if (fl & (0100 | 020000000)) { va_list ap; va_start(ap, fl); mode = va_arg(ap, int); va_end(ap); }
    gs_opened(p, 1);
    return r(p, fl, mode);
}
FILE *fopen(const char *p, const char *m)
{
    static FILE *(*r)(const char *, const char *); if (!r) r = gs_real("fopen");
    gs_opened(p, 2);
    return r(p, m);
}
FILE *fopen64(const char *p, const char *m)
{
    static FILE *(*r)(const char *, const char *); if (!r) r = gs_real("fopen64");
    gs_opened(p, 3);
    return r(p, m);
}
/* PAD-2135: RANDOM CLIPS.  The game reads a clip through its file manager (opened by path, decrypted with a key
 * from that path, checked against the signed list) and hands FFmpeg the bytes through its own I/O context, so the
 * file it opens can't be swapped.  FFmpeg's open can: when the clip just opened (the URL, or the clip file this
 * thread - or failing that any thread - opened in the last 3 s) has extras in clips.cfg, the open reads the plain
 * extra from the modes folder instead, by path.  The game still frees its own I/O context.  AVFormatContext.pb is
 * at 0x20 in every FFmpeg from 2 to 7. */
static const char *th_clip(const char *p)            /* PAD-2497: a theme's clip is always itself, before a random pick */
{
    const char *a = pth_map(p);
    if (a) lg("themes: clip %s plays %s", p, a);
    return a ? a : pcl_on ? pcl_map(p) : NULL;
}
int avformat_open_input(void **ps, const char *url, const void *fmt, void **opts)
{
    static int (*r)(void **, const char *, const void *, void **); if (!r) r = gs_real("avformat_open_input");
    if (!r) return -1;
    if (!pcl_on && !pth_on) return r(ps, url, fmt, opts);
    const char *alt = url && strchr(url, '/') ? th_clip(url) : NULL;
    const char *mem = !alt && ps && *ps ? gf_clip(*(void **)((char *)*ps + 0x20)) : NULL;
    if (mem) {                                        /* its bytes say which clip it is */
        alt = th_clip(mem);
        pthread_mutex_lock(&pcl_mx); *gs_clip = 0; pthread_mutex_unlock(&pcl_mx);
    } else if (!alt) {
        char clip[400] = "";
        long t = gs_tid(), now = now_ms();
        pthread_mutex_lock(&pcl_mx);
        if (*gs_clip && now - gs_clip_t < 3000 && (gs_clip_tid == t || (!gf_n && now - gs_clip_t < 1000))) {
            snprintf(clip, sizeof clip, "%s", gs_clip);
            *gs_clip = 0;
        }
        pthread_mutex_unlock(&pcl_mx);
        if (*clip) alt = th_clip(clip);
    }
    if (!alt) return r(ps, url, fmt, opts);
    void *pb = ps && *ps ? *(void **)((char *)*ps + 0x20) : NULL;
    if (pb) *(void **)((char *)*ps + 0x20) = NULL;   /* FFmpeg opens the file itself */
    if (ps && *ps) {                                   /* and closes it: a game that marked its own I/O as custom */
        static int (*og)(void *, const char *, int, int64_t *);       /* would leave ours open at every close */
        static int (*os)(void *, const char *, int64_t, int);
        if (!og) og = gs_real("av_opt_get_int");
        if (!os) os = gs_real("av_opt_set_int");
        int64_t ff = 0;
        if (og && os && og(*ps, "fflags", 0, &ff) >= 0 && (ff & 0x80)) os(*ps, "fflags", ff & ~(int64_t)0x80, 0);
    }
    int rc = r(ps, alt, fmt, opts);
    if (rc >= 0 || !pb) return rc;
    lg("clips: %s would not open (%d); the game's own plays", alt, rc);
    static void *(*alloc)(void); if (!alloc) alloc = gs_real("avformat_alloc_context");
    if (!alloc || !(*ps = alloc())) return rc;       /* FFmpeg freed the game's context on the failure */
    *(void **)((char *)*ps + 0x20) = pb;
    return r(ps, url, fmt, opts);
}
void *al_load_bitmap_flags_f(void *fp, const char *ident, int fl)
{
    static void *(*r)(void *, const char *, int); if (!r) r = gs_real("al_load_bitmap_flags_f");
    void *b = th_bitmap(fp, fl, 1); if (!b) b = r(fp, ident, fl);
    gs_loaded(b, 0); return b;
}
void *al_load_bitmap_f(void *fp, const char *ident)
{
    static void *(*r)(void *, const char *); if (!r) r = gs_real("al_load_bitmap_f");
    void *b = th_bitmap(fp, 0, 0); if (!b) b = r(fp, ident);
    gs_loaded(b, 1); return b;
}
void *al_load_bitmap_flags(const char *p, int fl)
{
    static void *(*r)(const char *, int); if (!r) r = gs_real("al_load_bitmap_flags");
    gs_opened(p, 2);
    void *b = th_bitmap(NULL, fl, 1); if (!b) b = r(p, fl);
    gs_loaded(b, 2); return b;
}
void *al_load_bitmap(const char *p)
{
    static void *(*r)(const char *); if (!r) r = gs_real("al_load_bitmap");
    gs_opened(p, 2);
    void *b = th_bitmap(NULL, 0, 0); if (!b) b = r(p);
    gs_loaded(b, 3); return b;
}

/* title.cfg: screen_move = <name> <dx> <dy> [<scale>]; screen_hide = <name> */
static void gs_parse(const char *k, const char *v)
{
    char buf[256]; snprintf(buf, sizeof buf, "%s", v);
    char *n = strtok(buf, " \t");
    if (!n) return;
    int m = -1;
    for (int i = 0; i < gs_nmoves; i++) if (!strcmp(gs_moves[i].name, n)) m = i;
    if (m < 0) {
        if (gs_nmoves >= GS_MOVES) { lg("title.cfg: more than %d screen_move / screen_hide lines; %s ignored", GS_MOVES, n); return; }
        m = gs_nmoves++;
        memset(&gs_moves[m], 0, sizeof gs_moves[m]);
        snprintf(gs_moves[m].name, sizeof gs_moves[m].name, "%s", n);
        gs_moves[m].sc = 1;
    }
    if (!strcmp(k, "screen_hide")) gs_moves[m].hide = 1;
    else {
        const char *p = v + (n - buf) + strlen(n);
        float a[5] = { 0, 0, 1, 0, 0 };
        int got = 0;
        for (int i = 0; i < 5; i++) { const char *q = p; float f = fnum(&p); if (p == q) break; a[i] = f; got++; }
        gs_moves[m].dx = a[0]; gs_moves[m].dy = a[1]; gs_moves[m].sc = a[2] > 0 ? a[2] : 1;
        gs_moves[m].anchored = got >= 5; gs_moves[m].ax = a[3]; gs_moves[m].ay = a[4];
    }
    gs_any_moves = 1;
}

/* At each flip, before anything of ours is drawn: a recorded frame is written (its picture and its
 * parts); a request starts the next one. */
static void gs_frame(void)
{
    if (!*gs_dir) {
        const char *e = getenv("JJP_MODS_SCREEN_DIR");
        snprintf(gs_dir, sizeof gs_dir, "%s", e && *e ? e : "/tmp/padmodes/layout");
    }
    char path[700];
    if (gs_rec) {
        gs_rec = 0;
        if (!gs_setup()) return;
        void *d = ga.display();
        void *bb = d ? ga.backbuffer(d) : NULL;
        if (bb) { gs_disp_w = ga.bw(bb); gs_disp_h = ga.bh(bb); }
        snprintf(path, sizeof path, "%s/%s.png", gs_dir, gs_label);
        int saved = bb && ga.save && ga.save(path, bb);
        snprintf(path, sizeof path, "%s/%s.json", gs_dir, gs_label);
        FILE *f = fopen(path, "w");
        if (f) {
            fprintf(f, "{\"label\": \"%s\", \"size\": [%d, %d], \"picture\": %s, \"parts\": [\n", gs_label,
                    gs_disp_w, gs_disp_h, saved ? "true" : "false");
            for (int i = 0; i < gs_nrec; i++) {
                char t[100]; int o = 0;
                for (const char *c = gs_recs[i].text; *c && o < 96; c++) if (*c >= 32 && *c != '"' && *c != '\\') t[o++] = *c;
                t[o] = 0;
                int id = gs_recs[i].id;
                fprintf(f, "  {\"name\": \"%s\", \"kind\": \"%s\", \"box\": [%.1f, %.1f, %.1f, %.1f], \"draws\": %d, \"text\": \"%s\", \"rects\": [",
                        gs_names[id], gs_kind[id] == 2 ? "font" : gs_kind[id] == 3 ? "movie" : gs_kind[id] ? "picture" : "unnamed",
                        gs_recs[i].x0, gs_recs[i].y0, gs_recs[i].x1 - gs_recs[i].x0, gs_recs[i].y1 - gs_recs[i].y0,
                        gs_recs[i].n, t);
                for (int j = 0; j < gs_recs[i].nr; j++)
                    fprintf(f, "%s[%.1f, %.1f, %.1f, %.1f]", j ? ", " : "", gs_recs[i].r[j][0], gs_recs[i].r[j][1],
                            gs_recs[i].r[j][2] - gs_recs[i].r[j][0], gs_recs[i].r[j][3] - gs_recs[i].r[j][1]);
                fprintf(f, "]}%s\n", i + 1 < gs_nrec ? "," : "");
            }
            fprintf(f, "]}\n");
            fclose(f);
        }
        lg("screen census \"%s\": %d part(s) drawn, picture %s", gs_label, gs_nrec, saved ? "saved" : "NOT saved");
        return;
    }
    snprintf(path, sizeof path, "%s/request", gs_dir);
    FILE *f = fopen(path, "r");
    if (!f) return;
    char lab[64] = "";
    if (!fgets(lab, sizeof lab, f)) lab[0] = 0;
    fclose(f);
    unlink(path);
    char *t = trim(lab);
    int o = 0;
    for (char *c = t; *c && o < 60; c++) gs_label[o++] = (isalnum((unsigned char)*c) || *c == '_' || *c == '-') ? *c : '_';
    gs_label[o] = 0;
    if (!*gs_label) snprintf(gs_label, sizeof gs_label, "screen");
    if (!gs_setup()) return;
    gs_nrec = 0;
    gs_rec = 1;
}

#include "jjp_vmode.c"                    /* PAD-1674: video modes */
#include "jjp_ballsave.c"                 /* PAD-2743: a mode's own ball save, light and all */
#include "jjp_trace.c"                    /* PAD-1805: the input trace, for a replay */
#include "jjp_rules.c"                    /* PAD-2493: ends_on, light_shots, starts_on = select */

/* ---- API 14 (PAD-2040): the Blocks editor's whole catalogue -------------------------------------------------------
 * always(): ten times a second while a ball is in play, the mode running or not (a timer's, a combo's, a lit start's
 * lamp); from the frame hook, under mu, as game_mode() is.  ball(): "drain" when the balls in play drop (and the last
 * one, at the ball's end), "end" at the ball's end, before the ball ends the modes.  A lamp its code lights while it is
 * not running shows too (Light the mode at), till the code puts it out, the mode starts or the ball ends.
 * jm_buttons(1): the flipper buttons, read from the mode's run proc (as a video mode reads them), and the Action
 * button, taken in its dispatch (as a held ball takes its launch), come to button(): a menu. */
static int (*b14_l)(void), (*b14_r)(void);
static int api14(pm_t *m) { return m->cm && m->cm->api >= 14; }

/* PAD-2040: code with a "when any switch is hit" script (JM_HEARS_EVERY_SWITCH) hears
 * every switch of the game's switch_table, not only the ones it names: each is wrapped
 * like a named one.  Returns how many it added, -1 with no switch_table. */
static void **ev_table; static int ev_n, ev_got, ev_full;
static void ev_one(const char *name, uintptr_t addr, size_t size)
{
    (void)size;
    if (ev_full || (strncmp(name, "switch_", 7) && strncmp(name, "dswitch_", 8))) return;
    int in = 0;
    for (int k = 0; k < ev_n && !in; k++) in = (uintptr_t)ev_table[k] == addr;
    if (!in) return;                          /* a switch_ name that is not one of the table's Switches */
    if (nwsw >= MAX_SW) { lg("every switch: over %d, the rest not heard", MAX_SW); ev_full = 1; return; }
    int had = nwsw, si = sw_index(name);
    if (si >= had) { wsw[si].every = 1; ev_got++; }
}
static int every_switch_add(void)               /* one walk of the game's symbols: a dladdr a switch took a minute on GNR */
{
    void **t = sym("switch_table");
    const ElfW(Sym) *es = NULL; Dl_info di;
    if (!t || !dladdr1(t, &di, (void **)&es, RTLD_DL_SYMENT) || !es || !es->st_size) return -1;
    ev_table = t; ev_n = (int)(es->st_size / sizeof(void *)); ev_got = 0; ev_full = 0;
    walk_dynsym(ev_one);
    return ev_got;
}

static void code14_install(void)
{
    int n = 0;
    for (int i = 0; i < npm; i++) n += api14(&pms[i]);
    if (!n) return;
    b14_l = (int (*)(void))sym("_Z28jjpe_is_left_flipper_pressedv");
    b14_r = (int (*)(void))sym("_Z29jjpe_is_right_flipper_pressedv");
    lg("API 14: %d mode(s); flipper buttons %s, flippers %s, Action %s", n, b14_l && b14_r ? "readable" : "NOT readable",
       nflp ? "switchable" : "NOT switchable", hb.act_si >= 0 ? wsw[hb.act_si].name : "none on this game");
}

static void blk_out_of_play(pm_t *m, long t);     /* PAD-2392 */
static void code14_lamps_idle(pm_t *m, long t)    /* render thread, under mu */
{
    if (!our_lb) return;
    lb_activate(1);
    drawn_show(m, t);
    if (!m->ncl && !m->dr.run.on) { lb_activate(0); return; }      /* PAD-2369: the show was all there was */
    for (int l = 0; l < m->ncl; l++) {
        unsigned c = code_lamp_now(&m->cl[l], t);
        long half = m->cl[l].blink > 0 ? 500L / m->cl[l].blink : 0;
        int lit = half == 0 || ((t / half) & 1) == 0;
        lamp_put(m->cl[l].o, lit ? (c >> 16) & 0xff : 0, lit ? (c >> 8) & 0xff : 0, lit ? c & 0xff : 0);
    }
}

/* PAD-2746: a Blocks mode changed while Try it's game runs. The emulator's helper (tools/blkwatch_core.py) puts its new
 * code in <PAD_BLK_DIR>/live_<key>.swap, a number on the first line, and reads live_<key>.done: "<number> ok", "wait"
 * or "no <why>". The old code is never unloaded: another thread may be on its way out of it. Nothing of this without
 * PAD_BLK_DIR, which only the emulator sets. */
static void live_say(const char *key, int serial, const char *what)
{
    char p[600], tmp[620];
    snprintf(p, sizeof p, "%s/live_%s.done", blk_bot_dir(), key);
    snprintf(tmp, sizeof tmp, "%s.new", p);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    fprintf(f, "%d %s\n", serial, what);
    if (fclose(f) == 0) rename(tmp, p);
}

/* its key in the helper's commands: its file's name, made safe (core/block_watch.py Watched.add) */
static void live_key(const pm_t *m, char *key)
{
    size_t n = 0;
    if (m->blk_key[0]) { strcpy(key, m->blk_key); return; }
    for (const char *s = m->file; *s && strcmp(s, ".mode") && n < 40; s++)
        key[n++] = (*s >= 'a' && *s <= 'z') || (*s >= 'A' && *s <= 'Z') || (*s >= '0' && *s <= '9') || *s == '-' ? *s : '_';
    key[n] = 0;
}

/* why the game must start again for the code *d* (built as *buf*), or NULL: what is put in place only as it starts */
static const char *live_refused(const pm_t *m, const struct jm_mode *d, const char *buf, size_t n)
{
    const struct jm_mode *c = m->cm;
    const char *const *a = c->api >= 12 ? c->settings : NULL, *const *b = d->api >= 12 ? d->settings : NULL;
    int k = 0;
    while (a && b && a[k] && b[k] && !strcmp(a[k], b[k])) k++;
    if ((a && a[k]) || (b && b[k])) return "the game adds a mode's rows to its settings only when it starts, and they changed";
    const char *pa = c->api >= 15 && c->place && c->place_of ? c->place_of : "";
    const char *pb = d->api >= 15 && d->place && d->place_of ? d->place_of : "";
    if (strcmp(pa, pb)) return "the mode now takes the place of another of the game's own modes";
    for (size_t i = 1; i + 6 < n; i++) {
        if (buf[i - 1]) continue;
        int kind = code_name_kind(buf + i, buf + n), have = 0;
        if (!strcmp(buf + i, "jm_saved_put") && !sv_on) return "the mode now saves progress, which the game sets up only when it starts";
        if (!strcmp(buf + i, "jm:every_switch")) {
            for (int s = 0; s < nwsw; s++) have |= wsw[s].every;
            if (!have) return "the mode now listens to every switch, which the game sets up only when it starts";
        }
        if (!kind || !sym(buf + i)) continue;
        have = 0;
        if (kind == 1) { for (int s = 0; s < nwsw && !have; s++) have = !strcmp(wsw[s].name, buf + i); }
        else for (int s = 0; s < nwc && !have; s++) have = !strcmp(wcs[s].name, buf + i);
        if (!have) return kind == 1 ? "the mode uses a switch that no mode used when the game started"
                                    : "the mode uses a coil that no mode used when the game started";
    }
    return NULL;
}

/* the new code in place of the old -> NULL, or why not */
static const char *live_take(pm_t *m, const char *key, int serial, const char *buf, size_t n)
{
    char path[700];
    snprintf(path, sizeof path, "%s/live_%s.%d.so", blk_bot_dir(), key, serial);
    unlink(path);                                /* never into a file that is loaded */
    FILE *f = fopen(path, "wb");
    if (!f) return "the game could not write the new code";
    int whole = fwrite(buf, 1, n, f) == n;
    if (fclose(f) != 0 || !whole) return "the game could not write the new code";
    void *h = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!h) { const char *err = dlerror(); lg("%s: its changed code did not load: %s", m->file, err ? err : "?"); unlink(path); return "its new code did not load"; }
    unlink(path);
    const struct jm_mode **def = (const struct jm_mode **)dlsym(h, "jm_mode_def");
    if (!def || !*def || (*def)->api < 1 || (*def)->api > JM_API) { dlclose(h); return "its new code is not a mode's"; }
    const char *no = live_refused(m, *def, buf, n);
    if (no) { dlclose(h); return no; }
    if (our_lb && m->ncl) {                      /* lamps its old code lit while idle */
        lb_activate(1);
        for (int l = 0; l < m->ncl; l++) lamp_give_back(m->cl[l].o);
        lb_activate(0);
    }
    m->ncl = 0;
    drawn_stop(m, "its code changed");
    if (m->blk.f) { m->live_frozen = m->blk.f[14]; m->blk_was = m->blk.f; }
    memset(&m->blk, 0, sizeof m->blk);           /* its new code opens the watch file again, with its own blocks */
    m->blk_no = 0;
    m->always_at = 0;
    m->cm = *def;
    lg("%s: its changed code is in (change %d)", m->file, serial);
    return NULL;
}

static void live_tick(long t)                    /* render thread, under mu */
{
    static long at;
    if (!blk_bot_dir() || (t >= at && t - at < 250)) return;
    at = t;
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        char key[48], p[600], first[16], said[200] = "ok";
        if (!m->cm || !m->code[0]) continue;
        live_key(m, key);
        snprintf(p, sizeof p, "%s/live_%s.swap", blk_bot_dir(), key);
        FILE *f = fopen(p, "rb");
        if (!f) continue;
        int serial = fgets(first, sizeof first, f) ? (int)num(first) : 0;
        if (serial <= 0 || serial == m->live_serial) { fclose(f); continue; }
        if (running(m) || m->running_seen || m->pending || m->carried || m->pass_obj || m->vid || music_lingers(m)) {
            if (m->live_told != serial) live_say(key, serial, "wait");
            m->live_told = serial;
            fclose(f);
            continue;
        }
        long from = ftell(f);
        char *buf = NULL;
        size_t n = 0;
        if (fseek(f, 0, SEEK_END) == 0 && ftell(f) > from) {
            size_t want = (size_t)(ftell(f) - from);
            buf = malloc(want + 1);
            fseek(f, from, SEEK_SET);
            if (buf) { n = fread(buf, 1, want, f); buf[n] = 0; }
        }
        fclose(f);
        const char *no = n ? live_take(m, key, serial, buf, n) : "the change was empty";
        free(buf);
        if (no) { lg("%s: change %d is not taken: %s", m->file, serial, no); snprintf(said, sizeof said, "no %s", no); }
        m->live_serial = serial;
        live_say(key, serial, said);
    }
}

/* PAD-2579: what each run did, for the bot, and its start and stop files; in a Try it only (blk_rt.h) */
static void bot_tick(int ig, long t)
{
    static long at;
    char s[200];
    if (!blk_bot_dir()) return;
    blk_bot_game(t, ig);
    int ask = t < at || t - at >= 100;
    if (ask) at = t;
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (!m->blk_key[0]) continue;
        int on = running(m) != 0;
        if (on != m->bot_on) {
            m->bot_on = on;
            if (on) snprintf(s, sizeof s, "START (%d s)", m->seconds);
            else snprintf(s, sizeof s, "END (%s): %d shots, total %lld",
                          m->end_why ? m->end_why : ig ? "time ran out" : "ball end", m->count, (long long)m->total);
            blk_bot_log(t, m->blk_key, s);
        }
        if (!ask) continue;
        if (blk_bot_asked(m->blk_key, "stop")) {
            if (on) end_mode(m, "trigger file");
            m->pending = NULL;                   /* earned by a shot, waiting for a mode of the game's to end */
        }
        if (!blk_bot_asked(m->blk_key, "start")) continue;
        const char *no = on ? "it is running" : !ig || (balls_in_play && balls_in_play() <= 0) ? "no ball is in play" : NULL;
        for (int j = 0; !no && j < npm; j++)
            if (j != i && running(&pms[j])) { static char o[120]; snprintf(o, sizeof o, "%s is running", pms[j].blk_key[0] ? pms[j].blk_key : pms[j].name); no = o; }
        if (!no && game_busy_for(m)) { static char g[120]; snprintf(g, sizeof g, "the game's %s is running", game_busy()); no = g; }
        if (no) { snprintf(s, sizeof s, "not started: %s", no); blk_bot_log(t, m->blk_key, s); continue; }
        m->pending = "trigger file"; m->pending_log = 0;
        lg("\"%s\" start raised: the bot's file", m->name);
    }
}

static void code14_frame(int ig)
{
    long t = now_ms();
    bot_tick(ig, t);
    live_tick(t);
    ps_tick(t);                                  /* PAD-2133: saved progress written ~2 s after a change */
    int b = ig && balls_in_play ? balls_in_play() : 0;
    drop_tick(ig && (!balls_in_play || b > 0), t);       /* PAD-2691 */
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (!api14(m)) continue;
        if (ig && b > 0 && m->last_balls > b && m->cm->ball) {
            lg("\"%s\" code: ball(drain) - %d ball(s) in play, was %d", m->name, b, m->last_balls);
            CODE_CALL(m, ball, "drain");
        }
        if (ig && m->game_due14 && m->cm->ball) { lg("\"%s\" code: ball(game) - a new game", m->name); CODE_CALL(m, ball, "game"); }
        if (ig) m->game_due14 = 0;            /* not at each ball: between balls the state leaves play too */
        if (ig) m->last_balls = b;
        if (!ig) { if (m->blk.f && m->blk.f[5]) blk_out_of_play(m, t); continue; }
        if (m->cm->always && t - m->always_at >= 100) { m->always_at = t; CODE_CALL(m, always); }
        if (!running(m) && (m->ncl || m->dr.run.on)) code14_lamps_idle(m, t);
    }
}

static void code14_ball_end(void)
{
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (!api14(m)) continue;
        if (m->cm->ball) {
            lg("\"%s\" code: ball(drain), ball(end)%s", m->name, running(m) ? " - it was running" : "");
            CODE_CALL(m, ball, "drain");
            CODE_CALL(m, ball, "end");
        }
        m->last_balls = 0;
        if (m->ends_clock && m->running_seen && m->dr.run.on) m->carry_show = m->dr.run.forever;   /* PAD-2493 */
        drawn_stop(m, "ball end");                     /* PAD-2369 */
        if (!running(m) && m->ncl) lamps_release(m);   /* lit while idle: the game's again till its code lights them */
    }
}

static void code14_buttons(pm_t *m)               /* its run proc */
{
    if (!m->btn_take || !api14(m) || !m->cm->button || !b14_l || !b14_r || m->paused) return;
    int l = b14_l() & 0xff, r = b14_r() & 0xff;
    if (l && !m->btn_l_was) { lg("\"%s\" code: button(left)", m->name); CODE_CALL(m, button, "left"); }
    if (r && !m->btn_r_was) { lg("\"%s\" code: button(right)", m->name); CODE_CALL(m, button, "right"); }
    m->btn_l_was = l; m->btn_r_was = r;
}

static int code_swallow(int si, unsigned a)       /* the Action button's dispatch, while a mode holds the buttons */
{
    if (si < 0 || si != hb.act_si) return 0;
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (!m->btn_take || !running(m) || !api14(m) || !m->cm->button) continue;
        lg("\"%s\" code: button(action) - %s is its own, not the game's (dispatch %u)", m->name, wsw[si].name, a);
        pthread_mutex_lock(&mu);
        CODE_CALL(m, button, "action");
        pthread_mutex_unlock(&mu);
        return 1;
    }
    return 0;
}

static void code14_over(pm_t *m)
{
    if (m->btn_take) { m->btn_take = 0; lg("\"%s\": the buttons are the game's again (its end)", m->name); }
    if (m->flip_off) { m->flip_off = 0; fl_code("its end"); lg("\"%s\": flippers back on (its end)", m->name); }
    if (m->music_swapped) { m->music_swapped = 0; m->music = m->music0; }
}

JMAPI long jm_now(void) { return now_ms(); }

/* PAD-2392: called only by Try it's build of a Blocks mode (plugins/jjp/block_modes.py _watch_helpers); with no
 * PAD_BLK_DIR there is no file and each of them does nothing. */
JMAPI void jm_blk_open(const char *key, int blocks, int vars, int timers)
{
    pm_t *m = jm("jm_blk_open");
    if (!m || m->blk.f || m->blk_no) return;
    m->blk_no = 1;                               /* once, whatever comes of it */
    int at = nblk_said;
    for (int i = 0; m->blk_was && i < nblk_said; i++) if (blk_said[i] == m->blk_was) at = i;      /* PAD-2746: its changed code */
    if (at >= (int)(sizeof blk_said / sizeof *blk_said) || !blk_rt_open(&m->blk, key, blocks, vars, timers)) return;
    m->blk.f[14] = m->live_frozen;               /* the clock goes on from the pauses so far */
    snprintf(m->blk_key, sizeof m->blk_key, "%s", key);
    blk_said[at] = m->blk.f;
    __sync_synchronize();
    if (at == nblk_said) nblk_said++;
    lg("%s: watched: %d block(s), as blk_%s", m->file, blocks, key);
}
/* block id runs now -> -1 when the file is not open yet; id -1 asks whether to stop here */
JMAPI int jm_blk_at(int id)
{
    pm_t *m = jm("jm_blk_at");
    if (!m) return 0;
    if (!m->blk.f) return m->blk_no ? 0 : -1;
    return id < 0 ? m->blk.f[12] == 1 : (blk_rt_at(&m->blk, id), 0);
}
JMAPI void jm_blk_say(const long long *vars, const long long *timers)
{
    pm_t *m = jm("jm_blk_say");
    if (!m || !m->blk.f) return;
    int on = running(m);
    for (int i = 0; i < m->blk.nv; i++) m->blk.vars[i] = vars[i];
    for (int i = 0; i < m->blk.nt; i++) m->blk.timers[i] = (int32_t)timers[i];
    blk_rt_say(&m->blk, on, on ? jm_seconds_left() : -1, jm_player(), now_ms());
}
JMAPI void jm_blk_hold(int id)
{
    pm_t *m = jm("jm_blk_hold");
    if (m && m->blk.f) blk_rt_hold(&m->blk, id);
}
static void blk_out_of_play(pm_t *m, long t)     /* no game: always() is not called, so nothing says it is over */
{
    for (int i = 0; i < m->blk.nt; i++) m->blk.timers[i] = -1;
    blk_rt_say(&m->blk, 0, -1, 0, t);
}
JMAPI int jm_can_start(void)
{
    pm_t *m = jm("jm_can_start");
    return m && in_game() && !running(m) && !start_blocked(m);
}
JMAPI int jm_flippers(int on)
{
    pm_t *m = jm("jm_flippers");
    if (!m) return 0;
    if (!nflp) { lg("\"%s\" code: jm_flippers: FLIPPERS LIVE (%s)", m->name, fl_why); return 0; }
    on = on != 0;
    if (!on && !running(m)) { lg("\"%s\" code: jm_flippers(0) only while it runs", m->name); return 0; }
    if (m->flip_off == !on) return 1;
    m->flip_off = !on;
    fl_code("jm_flippers");
    lg("\"%s\" code: flippers %s", m->name, on ? "back on" : "off");
    return 1;
}
JMAPI int jm_buttons(int take)
{
    pm_t *m = jm("jm_buttons");
    if (!m) return 0;
    take = take != 0;
    if (take && !running(m)) { lg("\"%s\" code: jm_buttons(1) only while it runs", m->name); return 0; }
    if (m->btn_take != take) {
        m->btn_take = take;
        m->btn_l_was = m->btn_r_was = 1;          /* a button already down when it takes them is no press */
        lg("\"%s\" code: the flipper buttons and %s are %s", m->name, hb.act_si >= 0 ? "Action" : "(no Action button)",
           take ? "its own (a menu)" : "the game's again");
    }
    return b14_l && b14_r;
}
JMAPI int jm_music(const char *file)
{
    pm_t *m = jm("jm_music");
    if (!m) return 0;
    if (!update_music_fn) { lg("\"%s\" code: jm_music: the game's music is not ours on this title", m->name); return 0; }
    void *se = NULL;
    if (file && *file) {
        for (int k = 0; k < m->nbed && !se; k++) if (!strcmp(m->bed[k].name, file)) se = m->bed[k].se;
        if (!se) { lg("\"%s\" code: jm_music %s: not one of its music_files (or not made)", m->name, file); return 0; }
    }
    if (!m->music_swapped) { m->music0 = m->music; m->music_swapped = 1; }
    m->music = se ? se : m->music0;
    lg("\"%s\" code: music %s", m->name, se ? file : "its own again");
    if (running(m)) music_reconsider("its code's jm_music");
    return 1;
}

/* PAD-1987: from a game type's pick until its mode is on the screen, films and all, black is under
 * it: the game's own screen never shows for a frame at its start. */
static void gt_black(void)
{
    if (!gx_begin()) return;
    ALLEGRO_COLOR black = { 0, 0, 0, 1 };
    gx.fill_rect(0, 0, gx.W, gx.H, black);
    gx_end();
}
/* a layer of its stage waits for its first picture (a new film not decoded yet), or is still fading */
static int stage_waiting(pm_t *m)
{
    if (!m->stage) return 0;
    for (int i = 0; i < ST_LAYERS; i++) {
        st_layer_t *l = &m->stage->ly[i];
        if (l->swap || (l->vid && !l->vid->seq && !l->vid->failed)) return 1;
        if (*l->file && l->op_ms > 0 && now_ms() - l->op_t0 < l->op_ms) return 1;   /* still fading in or out */
    }
    return 0;
}

#include "jjp_attract.c"                  /* PAD-2136 */
#include "jjp_lights.c"                   /* PAD-2139: light shows */
#include "jjp_access.c"                   /* PAD-2138: accessibility */

/* PAD-2134: a flipper pressed in attract plays the next attract sound (in turn, agap seconds apart) */
static void ps_frame(void)
{
    static int was;
    if (!ps_nattract) return;
    if (!btn_l) btn_l = (int (*)(void))sym("_Z28jjpe_is_left_flipper_pressedv");
    if (!btn_r) btn_r = (int (*)(void))sym("_Z29jjpe_is_right_flipper_pressedv");
    if (!btn_l || !btn_r) return;
    int now = (btn_l() ? 1 : 0) | (btn_r() ? 2 : 0), rise = now & ~was;
    was = now;
    if (!rise || in_game() || gt_open || !at_attract()) return;
    int f = ps_attract_next(ps_ms());
    if (f < 0 || !ps_fse[f]) return;
    if (ps_said < 400) { ps_said++; lg("sounds: attract flipper -> %s", ps_files[f].name); }
    play(ps_fse[f]);
}

/* The game's attract hook, for the attract sounds on a card with no attract items or game type menu
 * (those add it themselves): without it, attract is the state the game was in at install */
static void ps_attract_install(void)
{
    if (!ps_nattract || at_hook || ngt || pr_on) return;
    if (!state_get) state_get = (int_fn_t)sym("_Z14jjpe_state_getv");
    if (!ball_flag) ball_flag = (int (*)(void))sym("_Z26game_flow_get_ball_in_playv");
    at_hook = 1;
    if (!hook_add("HookAttractModeStart_", (void *)hk_attract, "pad attract"))
        lg("sounds: no HookAttractModeStart_ list; attract is the state the game was in at install");
    hook_add("HookDiagStart_", (void *)hk_diag, "pad diag");
}

static void jct_install(void), jct_frame(void);  /* PAD-2580: jjp_chat.c */
static int jct_wants_lamps(void), jct_has_dark(void);
static void cap_frame(void);
static int spk_frame(void);                 /* PAD-2799 */
static void spk_draw(void);
static int cap_on;                               /* PAD-2489: jjp_captions.c */
void al_flip_display(void)
{
    if (!real_flip) real_flip = dlsym(RTLD_NEXT, "al_flip_display");
    if (++frames == 1) lg("al_flip_display interposed (first frame)");
    if (installed) {
        pthread_mutex_lock(&mu);
        hud_in_flip = 1;                          /* PAD-1987: our own draws are never the game's bar */
        gs_frame();                               /* PAD-1515: a census of the game's own frame, before ours */
        if (!our_lb && (npm || lsh || jct_wants_lamps() || ini_wants_lamps())) build_lamp_buffer();
        load_pictures();                          /* on the render thread: bitmaps are GL textures */
        vm_start_loader();                        /* PAD-1674: a video mode's pictures, read into memory */
        per_frame();
        stock_frame();
        int asks = ini_frame();                   /* PAD-2645: the score feed asks for initials */
        ini_lights();                             /* PAD-2816 */
        menu_frame();
        phj_frame();                              /* PAD-2466: a photo beside a high score, in attract */
        ts_frame();                               /* PAD-1992: a challenge's score table in attract */
        co_frame();                               /* PAD-2137: co-op's result and records in attract */
        lsh_frame();                              /* PAD-2139: a light show, while its song plays */
        ps_frame();                               /* PAD-2134: the attract flipper sounds */
        ac_frame();                               /* PAD-2138: colour-blind inserts, spoken scores */
        int at_up = at_frame();                   /* PAD-2136: the owner's attract items */
        int spk_up = spk_frame();                 /* PAD-2799: the music screen */
        int drew = 0; pm_t *shown = NULL;
        for (int i = 0; i < npm && !drew; i++)
            if (running(&pms[i]) && !pms[i].paused) {
                if (pms[i].vm_idx) vm_frame(&pms[i]);
                else { if (gt_cover_until && i == gt_pick) gt_black(); draw_screen(&pms[i]); shown = &pms[i]; }   /* PAD-1987 */
                drew = 1;
            }
        vm_frame_idle();
        vend_frame();                            /* PAD-2492: a clip after a mode, under a total screen */
        if (!drew)                               /* a mode that is over, its total screen still up (jm_linger) */
            for (int i = 0; i < npm; i++)
                if (pms[i].stage && !running(&pms[i]) && pms[i].linger_until && now_ms() < pms[i].linger_until) { draw_linger(&pms[i]); shown = &pms[i]; drew = 1; break; }
        hud_flip(shown);                    /* hud = yes on a mode with no code: its picture and video go under the bar too */
        hud_in_flip = 0;
        if (gt_pick >= 0 && gt_cover_until && ((running(&pms[gt_pick]) && !stage_waiting(&pms[gt_pick])) || now_ms() >= gt_cover_until))
            gt_cover_until = 0;
        if (asks) ini_draw();                    /* PAD-2645 */
        else if (sel_open) sel_draw();           /* PAD-2493 */
        else if (gt_open) draw_menu();
        else if (phj_up) phj_draw();             /* PAD-2466 */
        else if (at_up) at_draw();
        else if (ts_show) draw_table(ts_show);
        else if (co_show) co_draw_screen();      /* PAD-2137 */
        else if (spk_up) spk_draw();             /* PAD-2799: a phone's music plays */
        else if (!drew && gt_cover_until) gt_black();
        else if (!drew && in_game()) {           /* a progress board, while no game mode is on the screen */
            long t = now_ms();
            for (int i = 0; i < npm; i++)
                if (pms[i].nprog && t < pms[i].prog_until && !game_busy()) { draw_progress(&pms[i]); break; }
        }
        if (!gt_open && co_game && co_installed && in_game() && now_ms() < co_banner_until) co_draw_banner();   /* PAD-2137 */
        nmj_frame();                             /* PAD-2467: whose turn it is, by name */
        jct_frame();                             /* PAD-2580: the vote in the streamer's chat */
        cap_frame();                             /* PAD-2489: a callout's words, over everything */
        pthread_mutex_unlock(&mu);
    } else if (watching) {                       /* PAD-1816: no modes: the game's events only */
        pthread_mutex_lock(&mu);
        per_frame();
        int asks = ini_frame();                  /* PAD-2645 */
        ini_lights();                            /* PAD-2816 */
        phj_frame();                             /* PAD-2466 */
        int spk_up = spk_frame();                /* PAD-2799: the music screen */
        if (at_frame()) at_draw();               /* PAD-2136: attract items on a folder of no modes */
        else if (spk_up) spk_draw();
        phj_draw();
        if (asks) ini_draw();                    /* PAD-2645 */
        nmj_frame();                             /* PAD-2467 */
        if (!our_lb && (jct_wants_lamps() || ini_wants_lamps())) build_lamp_buffer();
        jct_frame();                             /* PAD-2580 */
        cap_frame();                             /* PAD-2489 */
        pthread_mutex_unlock(&mu);
    } else if (cap_on) {                         /* PAD-2489: captions need no mode of ours */
        pthread_mutex_lock(&mu);
        cap_frame();
        pthread_mutex_unlock(&mu);
    }
    if (real_flip) real_flip();
}

static void hook_crashes(int chain);
/* PAD-1997: pad_version_line from JJP_MODS_VERSION, else the first line of version.txt beside the modes
 * folder ($JJPEDIR/padmodes/version.txt on the machine); printable ASCII only */
static void read_version_line(void)
{
    char buf[sizeof pad_version_line] = "";
    const char *e = getenv("JJP_MODS_VERSION");
    if (e && *e) snprintf(buf, sizeof buf, "%s", e);
    else if (*moddir) {
        char p[600]; snprintf(p, sizeof p, "%s", moddir);
        char *sl = strrchr(p, '/');
        if (sl) {
            snprintf(sl, sizeof p - (size_t)(sl - p), "/version.txt");
            FILE *f = fopen(p, "r");
            if (f) { if (!fgets(buf, sizeof buf, f)) buf[0] = 0; fclose(f); }
        }
    }
    size_t o = 0;
    for (size_t i = 0; buf[i] && buf[i] != '\n' && buf[i] != '\r' && o + 1 < sizeof pad_version_line; i++)
        if (buf[i] >= 32 && buf[i] < 127) pad_version_line[o++] = buf[i];
    pad_version_line[o] = 0;
    if (o) lg("installed: %s", pad_version_line);
}

/* Which engine runs our modes: Mode objects when the title has the Mode class
 * (every title but The Wizard of Oz), else our own procs (PAD-1365).
 * JJP_MODS_ENGINE=proc runs the proc engine on a title that has both: how it
 * is proven on Wonka. */
static int pick_engine(void)
{
    const char *want = getenv("JJP_MODS_ENGINE");
    int force = want && !strcmp(want, "proc");
    mode_ctor = (mode_ctor_t)sym("_ZN4ModeC1EPKciP11ModeManagerP4LampjjjP5AuditS7_");
    int mode_ok = mode_ctor && sym("_ZTV4Mode") && resolve_vtable();
    if (mode_ok && !force) { lg("engine: Mode objects"); return 1; }
    if (proc_api()) {
        engine_proc = 1;
        lg("engine: our own procs (%s): proc %s, proc_sleep, proc_id_exists, score_add_to_player_up%s", force ? "JJP_MODS_ENGINE=proc" :
           "no Mode class", p_cret ? "proc_cret" : "proc_create", upd_soon ? ", update_all_soon" : "");
        return 1;
    }
    lg("engine: no Mode class%s and no proc API (proc_cret/proc_create, proc_sleep, proc_id_exists, score_add_to_player_up)",
       mode_ctor ? " that resolves" : "");
    return 0;
}

/* PAD-1816: a title with no modes still logs what the game does: its state, each
 * ball's start and end, the balls in play and the game modes running, read off
 * the game's own getters every frame (per_frame with no modes of ours), nothing
 * in the game changed.  A replay compares these lines with the machine's; with
 * none it had only the scores to go on. */
static void watch_only(void)
{
    sleep(3);   /* power-up first, as with modes */
    state_get = (int_fn_t)sym("_Z14jjpe_state_getv");
    if (!state_get) { lg("no modes to run; no jjpe_state_get, so the game's events are not logged"); return; }
    balls_in_play = (int_fn_t)sym("_Z28mb_get_logical_balls_in_playv");
    if (!balls_in_play) balls_in_play = (int_fn_t)sym("_Z20mb_get_balls_in_playv");
    ball_flag = (int (*)(void))sym("_Z26game_flow_get_ball_in_playv");
    if (pick_engine()) { if (engine_proc) find_proc_modes(); else find_game_modes(); }
    attract_state = last_state = state_get();
    lg("no modes to run; logging the game's events only (ball-in-play state %d, now %d)", ingame_state, attract_state);
    watching = 1;
    if (nmj_on || jl_wants_sounds() || cap_wants_sounds() || at_wants_sounds()) {   /* PAD-2467: the names' voices, once the game's sounds are in; PAD-2529, PAD-2836 */
        pthread_t mt;
        if (pthread_create(&mt, NULL, media_loader, NULL) == 0) pthread_detach(mt);
    }
    at_install();                        /* PAD-2136 */
    ini_install();                       /* PAD-2645 */
    phj_install();                       /* PAD-2466 */
    jct_install();                       /* PAD-2580 */
}

/* ---- install --------------------------------------------------------------- */
/* ---- PAD-2019: CUSTOM CODE, a section of the game's own SETTINGS menu ------
 * Coin door open, Enter, SETTINGS: beside GAME SETTINGS and the rest sits one
 * more page, CUSTOM CODE, built by the game's own DiagAdjustments constructor
 * under dm_adjustments (last, after the stock sections).  Its rows are the
 * game's own AdjustmentCustom objects of type 0 (the hidden list no page
 * shows), so the game reads, saves and factory-resets them like any other row:
 * an 8-byte file each in its vf/adj folder, named pad_* (the stick's remove
 * deletes them).  The page has a type of its own, CC_TYPE; the only two calls
 * a page uses for its rows, Adjustment::get_adjustment(type, i) and
 * get_adjustment_count(type), first send any type above 8 to an error path.
 * That one branch is pointed at a stub that answers for CC_TYPE from our list
 * and goes on to the error path for anything else.
 *
 * Rows come from a mode (`setting = key | Label | values | default | help` in
 * its .mode file, or the same lines in its code's jm_mode.settings, API 12;
 * read back with jm_setting) and from the stock game (cc_stock below). */
#ifndef MAP_FIXED_NOREPLACE
#define MAP_FIXED_NOREPLACE 0x100000
#endif
#define CC_TYPE 77
#define CC_MAX 48
#define CC_VALS 64
#define CC_HELP_MAX 63            /* a help line under the rows; the same room as a Spike 2 service-menu help line */
#define CC_LABEL_MAX 32
typedef struct {
    char mode[64];                /* the .mode file it came from; "" = a stock-game row */
    char key[24], file[56], group[48], label[CC_LABEL_MAX + 1], help[CC_HELP_MAX + 1];
    char *vals[CC_VALS + 1];      /* the value names, NULL-terminated (AdjustmentCustom's list) */
    long long nums[CC_VALS];      /* a number row: each value's number */
    int nvals, def, numeric;
    void *adj;                    /* the game's AdjustmentCustom, once built */
} cc_row_t;
static cc_row_t cc_rows[CC_MAX];
static int ncc;
static void *cc_adjs[CC_MAX];     /* the built rows, in page order */
static volatile int ncc_adj;
static long long (*cc_get_fn)(void *);
static void **cc_shooter;         /* hook_shooter_switch: the engine's Switch* of the shooter lane */
static int (*cc_balls)(void);
static void *volatile cc_pause_adj;   /* the "Pause timers in the shooter lane" row, once built */
static int cc_timer_hooked;

/* "3-8", "5-60 by 5", "-5-5": a range of numbers -> 1; anything else (names) -> 0.  No sscanf: glibc 2.38
 * headers bind it to a symbol the image lacks. */
static int cc_range(const char *p, long long *a, long long *z, long long *st)
{
    long long n[3] = { 0, 0, 1 };
    for (int i = 0; i < 3; i++) {
        while (*p == ' ') p++;
        if (i == 2) {
            if (!*p) break;
            if (p[-1] != ' ' || strncmp(p, "by ", 3)) return 0;
            p += 3; while (*p == ' ') p++;
        }
        int neg = i < 2 && *p == '-';
        if (neg) p++;
        if (*p < '0' || *p > '9') return 0;
        long long x = 0;
        while (*p >= '0' && *p <= '9' && x < 1000000000000LL) x = x * 10 + (*p++ - '0');
        n[i] = neg ? -x : x;
        while (*p == ' ') p++;
        if (i == 0) { if (*p != '-') return 0; p++; }
    }
    if (*p) return 0;
    *a = n[0]; *z = n[1]; *st = n[2];
    return 1;
}

/* drop row r (a new one, or an earlier one this line was replacing) */
static void cc_drop(cc_row_t *r)
{
    for (int v = 0; v < r->nvals; v++) free(r->vals[v]);
    int i = (int)(r - cc_rows);
    memmove(&cc_rows[i], &cc_rows[i + 1], (size_t)(ncc - i - 1) * sizeof *r);
    ncc--;
}

/* "key | Label | values | default | help" -> a row of mode file `mode` ("" = stock).  Values: names
 * ("Off, On"), or numbers as "3-8" or "5-60 by 5".  Default: one of the values (else the first). */
static int cc_declare(const char *mode, const char *line)
{
    char b[MAX_CFG_LINE], *f[5] = { 0 };
    snprintf(b, sizeof b, "%s", line);
    int nf = 0;
    for (char *s = b; nf < 5; ) {
        f[nf++] = s;
        char *bar = strchr(s, '|');
        if (!bar) break;
        *bar = 0; s = bar + 1;
    }
    for (int i = 0; i < nf; i++) f[i] = trim(f[i]);
    const char *who = *mode ? mode : "stock";
    if (nf < 3 || !*f[0] || !*f[1] || !*f[2]) { lg("%s: setting = %s: wants key | Label | values [| default | help]; skipped", who, line); return 0; }
    for (const char *p = f[0]; *p; p++)
        if (!((*p >= 'a' && *p <= 'z') || (*p >= '0' && *p <= '9') || *p == '_')) { lg("%s: setting %s: a key is a-z, 0-9 and _; skipped", who, f[0]); return 0; }
    if (strlen(f[0]) >= sizeof cc_rows[0].key) { lg("%s: setting %s: key longer than %d; skipped", who, f[0], (int)sizeof cc_rows[0].key - 1); return 0; }
    cc_row_t *r = NULL;
    for (int i = 0; i < ncc; i++) if (!strcmp(cc_rows[i].mode, mode) && !strcmp(cc_rows[i].key, f[0])) r = &cc_rows[i];
    if (!r) {
        if (ncc >= CC_MAX) { lg("%s: setting %s: more than %d rows; skipped", who, f[0], CC_MAX); return 0; }
        r = &cc_rows[ncc++];
    } else for (int v = 0; v < r->nvals; v++) free(r->vals[v]);
    memset(r, 0, sizeof *r);
    snprintf(r->mode, sizeof r->mode, "%s", mode);
    snprintf(r->key, sizeof r->key, "%s", f[0]);
    snprintf(r->label, sizeof r->label, "%s", f[1]);
    if (strlen(f[1]) > CC_LABEL_MAX) lg("%s: setting %s: label cut to %d characters", who, f[0], CC_LABEL_MAX);
    if (nf > 4) {
        snprintf(r->help, sizeof r->help, "%s", f[4]);
        if (strlen(f[4]) > CC_HELP_MAX) lg("%s: setting %s: help cut to %d characters", who, f[0], CC_HELP_MAX);
    }
    /* values: "a-b" / "a-b by s" (numbers), else a comma list of names */
    long long a, z, st;
    if (cc_range(f[2], &a, &z, &st)) {
        if (st < 1 || z < a || (z - a) / st + 1 > CC_VALS) { lg("%s: setting %s: %s is not a range of up to %d values; skipped", who, f[0], f[2], CC_VALS); cc_drop(r); return 0; }
        for (long long v = a; v <= z; v += st) {
            char t[24]; snprintf(t, sizeof t, "%lld", v);
            r->nums[r->nvals] = v; r->vals[r->nvals++] = strdup(t);
        }
        r->numeric = 1;
    } else {
        for (char *s = f[2]; s && *s && r->nvals < CC_VALS; ) {
            char *c = strchr(s, ',');
            if (c) *c = 0;
            char *t = trim(s);
            if (*t) r->vals[r->nvals++] = strdup(t);
            s = c ? c + 1 : NULL;
        }
    }
    if (r->nvals < 2) { lg("%s: setting %s: fewer than two values; skipped", who, f[0]); cc_drop(r); return 0; }
    r->def = 0;
    if (nf > 3 && *f[3]) {
        int d = -1;
        for (int v = 0; v < r->nvals; v++) if (!strcasecmp(r->vals[v], f[3])) d = v;
        if (d < 0) lg("%s: setting %s: default %s is not one of its values; the first (%s) is", who, f[0], f[3], r->vals[0]);
        else r->def = d;
    }
    /* the file: pad_<mode>_<key>, or pad_<key> for the stock game */
    char stem[40] = ""; int k = 0;
    for (const char *p = mode; *p && *p != '.' && k < 20; p++)
        stem[k++] = (char)((isalnum((unsigned char)*p)) ? tolower((unsigned char)*p) : '_');
    stem[k] = 0;
    if (*stem) snprintf(r->file, sizeof r->file, "pad_%s_%s", stem, r->key);
    else snprintf(r->file, sizeof r->file, "pad_%s", r->key);
    return 1;
}

/* The chosen value of row `key` of mode file `mode`: a number row's number, else the value's place (0 = first).
 * Before the game builds the rows (early in power-up) and on a game without the section: the default. */
static long long cc_value(const char *mode, const char *key, int *found)
{
    for (int i = 0; i < ncc; i++) {
        cc_row_t *r = &cc_rows[i];
        if (strcmp(r->mode, mode) || strcmp(r->key, key)) continue;
        long long ix = r->adj && cc_get_fn ? cc_get_fn(r->adj) : r->def;
        if (ix < 0 || ix >= r->nvals) ix = r->def;
        if (found) *found = 1;
        return r->numeric ? r->nums[ix] : ix;
    }
    if (found) *found = 0;
    return 0;
}

/* The two lookups' stub (on the game's proc thread, whenever the page draws or a button moves) */
static void *cc_get_adj(int type, int i) { (void)type; return i >= 0 && i < ncc_adj ? cc_adjs[i] : NULL; }
static int cc_count_adj(int type) { (void)type; return ncc_adj; }

static int cc_poke(unsigned char *at, const void *b, size_t n)
{
    uintptr_t page = (uintptr_t)at & ~(uintptr_t)4095;
    size_t span = ((uintptr_t)at + n > page + 4096) ? 8192 : 4096;
    int prot = page_prot((uintptr_t)at);
    if (!(prot & PROT_WRITE) && mprotect((void *)page, span, PROT_READ | PROT_WRITE | PROT_EXEC)) return 0;
    memcpy(at, b, n);
    __builtin___clear_cache((char *)at, (char *)at + n);
    if (!(prot & PROT_WRITE)) mprotect((void *)page, span, prot ? prot : PROT_READ | PROT_EXEC);
    return 1;
}

/* A page of our stubs within a rel32 jump of the game's code (a non-PIE game: low addresses are free) */
static unsigned char *cc_page, *cc_at;
static unsigned char *cc_stub(uintptr_t near, size_t n)
{
    if (!cc_page) {
        for (uintptr_t h = (near & ~(uintptr_t)0xfffff) - 0x100000; h >= 0x100000 && near - h < 0x70000000; h -= 0x100000) {
            void *p = mmap((void *)h, 4096, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
            if (p == (void *)h) { cc_page = cc_at = p; break; }
            if (p != MAP_FAILED) munmap(p, 4096);
        }
        if (!cc_page) return NULL;
    }
    intptr_t d = (intptr_t)(cc_at - (unsigned char *)near);
    if (cc_at + n > cc_page + 4096 || d > 0x70000000 || d < -0x70000000) return NULL;
    unsigned char *s = cc_at; cc_at += (n + 15) & ~(size_t)15;
    return s;
}
static unsigned char *cc_abs_jmp(unsigned char *p, const void *to)   /* movabs rax, to; jmp rax */
{
    *p++ = 0x48; *p++ = 0xb8; uint64_t v = (uintptr_t)to; memcpy(p, &v, 8); p += 8;
    *p++ = 0xff; *p++ = 0xe0;
    return p;
}

/* get_adjustment / get_adjustment_count: endbr64; push rbx | sub rsp,8; cmp edi,<last type>; ja <error>.
 * The ja goes to a stub: our type -> undo the prologue and tail-call ours; any other -> the game's error path. */
static int cc_redirect(const char *name, void *ours)
{
    unsigned char *f = sym(name);
    if (!f) { lg("custom code: no %s in this game", name); return 0; }
    int undo = 0, o = 4;                                     /* f[0..3] endbr64 */
    if (f[0] != 0xf3 || f[1] != 0x0f || f[2] != 0x1e || f[3] != 0xfa) o = 0;
    unsigned char fix[4]; int nfix;
    if (f[o] == 0x53) { fix[0] = 0x5b; nfix = 1; undo = 1; }                                  /* push rbx -> pop rbx */
    else if (f[o] == 0x48 && f[o + 1] == 0x83 && f[o + 2] == 0xec && f[o + 3] == 0x08) {        /* sub rsp,8 -> add rsp,8 */
        fix[0] = 0x48; fix[1] = 0x83; fix[2] = 0xc4; fix[3] = 0x08; nfix = 4; undo = 4;
    } else nfix = -1;
    unsigned char *c = f + o + undo;
    if (nfix < 0 || c[0] != 0x83 || c[1] != 0xff || c[2] >= CC_TYPE || c[3] != 0x0f || c[4] != 0x87) {
        lg("custom code: %s is not the code it was read from (%02x %02x %02x %02x %02x %02x); no section", name, f[o], f[o + 1], f[o + 2], f[o + 3], f[o + 4], f[o + 5]);
        return 0;
    }
    unsigned char *ja = c + 3;
    int32_t rel; memcpy(&rel, ja + 2, 4);
    unsigned char *err = ja + 6 + rel;
    unsigned char *s = cc_stub((uintptr_t)f, 48);
    if (!s) { lg("custom code: no room for a stub near the game's code; no section"); return 0; }
    unsigned char *p = s;
    *p++ = 0x81; *p++ = 0xff; int32_t t = CC_TYPE; memcpy(p, &t, 4); p += 4;   /* cmp edi, CC_TYPE */
    *p++ = 0x75; *p++ = (unsigned char)(nfix + 12);                              /* jne other */
    memcpy(p, fix, (size_t)nfix); p += nfix;
    p = cc_abs_jmp(p, ours);
    cc_abs_jmp(p, err);                                                          /* other: the game's own error path */
    int32_t nrel = (int32_t)(s - (ja + 6));
    if (!cc_poke(ja + 2, &nrel, 4)) { lg("custom code: could not write %s", name); return 0; }
    return 1;
}

/* game_timers_paused(): Godfather's job timer, its hurry-ups, the 5 Families start, Honor, the weapon,
 * influence and shot timers all ask it, and so do the game's Timers that pause with play.  It says
 * "paused" with no ball in play; a ball waiting in the shooter lane is in play, so they run.  The row
 * makes it say "paused" while one lone ball sits in the lane, until the plunge. */
static int cc_hold(void *caller)
{
    static int was, nseen;
    static void *seen[8];
    void *a = cc_pause_adj;
    unsigned char *sw = cc_shooter ? *cc_shooter : NULL;
    int lane = a && cc_get_fn(a) && sw && sw[0x3e] && (!cc_balls || cc_balls() <= 1);   /* Switch +0x3e: its settled state */
    int on = lane || ip_idle();                 /* PAD-2164: or nobody has played the ball for 6 s */
    if (on != was) { was = on; nseen = 0; lg("custom code: timers %s (%s)", on ? "held" : "running again",
                                             lane ? "a ball in the shooter lane" : on ? "no play for 6 s" : "play"); }
    if (on && nseen < 8) {                      /* name each timer the hold stops, once a hold */
        int k = 0;
        while (k < nseen && seen[k] != caller) k++;
        if (k == nseen) {
            Dl_info di;
            seen[nseen++] = caller;
            lg("custom code: held %s", dladdr(caller, &di) && di.dli_sname ? di.dli_sname : "(unnamed)");
        }
    }
    return on;
}
static void cc_hook_timers(void)
{
    unsigned char *f = sym("_Z18game_timers_pausedv");
    cc_shooter = sym("hook_shooter_switch");
    if (!f || !cc_shooter) return;
    static const unsigned char want[] = { 0xf3, 0x0f, 0x1e, 0xfa, 0x41, 0x54, 0xe8 };    /* endbr64; push r12; call */
    if (memcmp(f, want, sizeof want)) { lg("custom code: game_timers_paused is not the code it was read from; no shooter-lane pause"); return; }
    unsigned char *s = cc_stub((uintptr_t)f, 48);
    if (!s) return;
    unsigned char *p = s;
    static const unsigned char pre[] = { 0x48, 0x8b, 0x3c, 0x24,                        /* mov rdi,[rsp]: who asked (no args to keep) */
                                         0x48, 0x83, 0xec, 0x08, 0x48, 0xb8 };          /* sub rsp,8; movabs rax, */
    memcpy(p, pre, sizeof pre); p += sizeof pre;
    uint64_t fn = (uintptr_t)cc_hold; memcpy(p, &fn, 8); p += 8;
    static const unsigned char post[] = { 0xff, 0xd0, 0x48, 0x83, 0xc4, 0x08,            /* call rax; add rsp,8 */
                                          0x85, 0xc0, 0x74, 0x06,                        /* test eax,eax; jz game */
                                          0xb8, 0x01, 0x00, 0x00, 0x00, 0xc3,            /* mov eax,1; ret */
                                          0x41, 0x54, 0xe9 };                            /* game: push r12; jmp f+6 */
    memcpy(p, post, sizeof post); p += sizeof post;
    int32_t back = (int32_t)((f + 6) - (p + 4)); memcpy(p, &back, 4);
    unsigned char j[5] = { 0xe9 };
    int32_t to = (int32_t)(s - (f + 5)); memcpy(j + 1, &to, 4);
    if (!cc_poke(f, j, sizeof j)) { lg("custom code: could not write game_timers_paused"); return; }
    cc_timer_hooked = 1;
}

/* ---- PAD-2130: a handicap for each player, and a difficulty for every player ------
 * title.cfg `handicap = on` (or the four players' levels, `handicap = 0 2 -1 0`) puts a row per player on
 * CUSTOM CODE, -3 to +3; `difficulty = on` (or the level it starts at, `difficulty = hard`) one more,
 * Very Easy to Extra Hard.  They change our modes only, never the game's own rules: at each start a mode's
 * seconds and ball saves are the player up's share of what the file says, and its shots to finish and
 * starts needed (start_count above 1) the other way round.  A handicap level is 10% a step (+3: 130% of
 * the time, 70% of the shots), a difficulty Spike 2's GAME DIFFICULTY presets (Very Easy 125% / 75%,
 * Easy 110 / 90, Medium as written, Hard 90 / 110, Extra Hard 75 / 125); both on: one share times the
 * other, rounded, never below 1.  The same sums on every runtime: MODES.md "Handicap and difficulty".
 * A title whose menu builds no page plays the levels the title.cfg lines name. */
static int hc_on, hc_def[4];
static int df_on, df_def = 2;
static const char *const DF_NAMES[5] = { "Very Easy", "Easy", "Medium", "Hard", "Extra Hard" };
static const int HC_TIME[7] = { 70, 80, 90, 100, 110, 120, 130 }, DF_TIME[5] = { 125, 110, 100, 90, 75 };
static int hc_time[7] = { 70, 80, 90, 100, 110, 120, 130 };   /* PAD-2496: title.cfg handicap_levels, HC_TIME without it */
static int hc_save[7];                                        /* PAD-2496: handicap_ball_save, seconds, may be minus */

/* PAD-2496: "a b c d e f" for -3 -2 -1 +1 +2 +3 into t[7], level 0 kept: 1 = read, 0 = refused, t untouched */
static int hc_six(const char *v, int lo, int hi, int *t)
{
    int n[6], got = 0;
    while (*v) {
        while (*v == ' ' || *v == '\t' || *v == ',') v++;
        if (!*v) break;
        const char *end = v + (*v == '-');             /* no strtol: the games' glibc lacks its C23 name */
        while (*end >= '0' && *end <= '9') end++;
        long long x = end - v > 5 ? hi + 1LL : num(v);
        if (end == v + (*v == '-') || (*end && *end != ' ' && *end != '\t' && *end != ',') || got == 6 || x < lo || x > hi) return 0;
        n[got++] = (int)x; v = end;
    }
    if (got != 6) return 0;
    for (int i = 0; i < 6; i++) t[i < 3 ? i : i + 1] = n[i];
    return 1;
}

static int hc_name(const char *v)
{
    static const char *const keys[5] = { "very_easy", "easy", "medium", "hard", "extra_hard" };
    for (int i = 0; i < 5; i++) if (!strcasecmp(v, keys[i]) || !strcasecmp(v, DF_NAMES[i])) return i;
    return -1;
}

static void hc_cfg(const char *k, const char *v)
{
    if (!strcmp(k, "handicap_levels")) {            /* PAD-2496 */
        memcpy(hc_time, HC_TIME, sizeof hc_time);
        if (*v && !hc_six(v, 25, 175, hc_time)) lg("title.cfg: handicap_levels = %s: want six percentages, 25 to 175; the usual ones used", v);
        return;
    }
    if (!strcmp(k, "handicap_ball_save")) {
        memset(hc_save, 0, sizeof hc_save);
        if (*v && strcasecmp(v, "off") && strcasecmp(v, "no") && !hc_six(v, -30, 60, hc_save))
            lg("title.cfg: handicap_ball_save = %s: want six numbers of seconds, -30 to 60; none used", v);
        return;
    }
    if (!strcmp(k, "difficulty")) {
        df_on = strcasecmp(v, "off") && strcasecmp(v, "no");
        int d = hc_name(v);
        df_def = d >= 0 ? d : 2;
        if (df_on && d < 0 && strcasecmp(v, "on") && strcasecmp(v, "yes"))
            lg("title.cfg: difficulty = %s: want on, off or very_easy, easy, medium, hard, extra_hard; Medium used", v);
        return;
    }
    hc_on = strcasecmp(v, "off") && strcasecmp(v, "no");
    memset(hc_def, 0, sizeof hc_def);
    if (!hc_on || !strcasecmp(v, "on") || !strcasecmp(v, "yes")) return;
    const char *p = v;
    for (int i = 0; i < 4 && *p; i++) {
        while (*p == ' ' || *p == ',') p++;
        int neg = *p == '-';
        if (*p == '-' || *p == '+') p++;
        if (*p < '0' || *p > '9') { lg("title.cfg: handicap = %s: want on, off or up to four levels -3 to 3", v); break; }
        int n = 0;
        while (*p >= '0' && *p <= '9') n = n * 10 + (*p++ - '0');
        if (neg) n = -n;
        hc_def[i] = n < -3 ? -3 : n > 3 ? 3 : n;
    }
}

static void hc_rows(void)
{
    if (hc_on)
        for (int p = 1; p <= 4; p++) {
            char line[200];
            snprintf(line, sizeof line, "hcap%d | Player %d Handicap | -3-3 | %d | Player %d's custom modes: + easier, - harder. %d by default.",
                     p, p, hc_def[p - 1], p, hc_def[p - 1]);
            cc_declare("", line);
        }
    if (df_on) {
        char line[200];
        snprintf(line, sizeof line, "difficulty | Custom Mode Difficulty | Very Easy, Easy, Medium, Hard, Extra Hard | %s | "
                 "Makes custom modes easier or harder. %s by default.", DF_NAMES[df_def], DF_NAMES[df_def]);
        cc_declare("", line);
    }
}

static int names_level(int p), names_waiting(void);        /* PAD-2690: pad_names.h, with the feed below */

/* player p's level: the one that came with their name, else the operator's (the row once built, else title.cfg's) */
static int hc_level(int p)
{
    if (!hc_on || p < 1 || p > 4 || cp_row()) return 0;   /* PAD-2131: a competition game has no handicap */
    int named = names_level(p);
    if (named) return named;
    char key[8]; snprintf(key, sizeof key, "hcap%d", p);
    int found; long long v = cc_value("", key, &found);
    if (!found) v = hc_def[p - 1];
    return v < -3 ? -3 : v > 3 ? 3 : (int)v;
}
static int df_level(void)
{
    if (!df_on || cp_row()) return 2;               /* PAD-2131: a competition game plays at Normal */
    int found; long long v = cc_value("", "difficulty", &found);
    if (!found) v = df_def;
    return v < 0 || v > 4 ? 2 : (int)v;
}

/* n's share: a time (count = 0) or a count of shots the other way round; 0 stays 0 */
static int hc_scale(int n, int h, int d, int count)
{
    if (n <= 0) return n;
    long th = hc_time[h + 3], td = DF_TIME[d];
    if (count) { th = 200 - th; td = 200 - td; }
    long r = ((long)n * th * td + 5000) / 10000;
    return r < 1 ? 1 : (int)r;
}

/* The player up for a handicap.  game_flow_get_player_up is looked up only when a mode uses start
   rules, so look it up here too: without it every player read as none and got no handicap. */
static int hc_player(void)
{
    if (!player_up) player_up = (int (*)(void))sym("_Z23game_flow_get_player_upv");
    return player_now();
}

static int hc_need(pm_t *m)
{
    if (m->hc_off || m->start_count <= 1) return m->start_count;
    int n = hc_on || df_on ? hc_scale(m->start_count, hc_level(hc_player()), df_level(), 1) : m->start_count;
    return cd_scale(n, hc_player(), 1);          /* PAD-2496 */
}

/* ---- PAD-2137: co-op and teams on the game's own 2-4 player game ------------------------------------
 * title.cfg `coop = on` (or `coop = teams`; `coop = coop` is on) puts a row Co-op Play on CUSTOM CODE:
 * Off, Co-op, Teams (Co-op by default; Teams with `coop = teams`).  It changes our modes and our screens,
 * never the game's own rules or scores: the players of a 2-4 player game play as one side (Co-op) or two
 * (Teams: players 1 and 3 against 2 and 4, Stern's TEAM PLAY 2 VS 2; with 3 players 1 and 3 against 2).
 * A side shares its custom modes: a start_all mode one player played counts for the side, start_score
 * reads the side's scores added up, and a start one player earned can be taken by a teammate.  At each
 * ball start of a game with 2 or more players the sides' scores are up for 4 s.  At the game's end Co-op
 * shows the team's total and keeps the best for each team size (2, 3, 4 players) in
 * <perm>/padmodes/coop.scores (NEW CO-OP RECORD when beaten; shown in attract now and then); Teams shows
 * the winning side.  A one-player game plays as ever.  The score feed reports a co-op game as
 * "cooperation" and a teams game as "team", Stern's words.  MODES.md "Co-op and teams". */
#define CO_HELP "Players share custom modes as 1 or 2 teams."   /* mkjjpmodes.py COOP_ROW, word for word */
static int co_on, co_def = 1;
static volatile int co_game;          /* latched at the game's start: 0 off, 1 co-op, 2 teams */
static int co_players, co_in_game, co_seen_play, co_installed, co_pending, co_show;
static long long co_sc[MAX_PLAYERS + 1], co_best[5], co_res[3];
static int co_res_kind, co_res_size, co_res_new;
static long co_banner_until, co_show_until, co_next_rec;
static long co_hook_at;              /* when the game's attract hook last fired (0: not since the game's start) */
static int co_att_st = -1;           /* the state the game settled in after it: attract */
static long long (*co_score)(int);
static int (*co_up)(void), (*co_num)(void);
static const char *const CO_NAMES[3] = { "Off", "Co-op", "Teams" };

static void co_cfg(const char *v)
{
    co_on = strcasecmp(v, "off") && strcasecmp(v, "no");
    co_def = !strcasecmp(v, "teams") || !strcasecmp(v, "team") ? 2 : 1;
    if (co_on && co_def == 1 && strcasecmp(v, "on") && strcasecmp(v, "yes") && strcasecmp(v, "coop") && strcasecmp(v, "co-op"))
        lg("title.cfg: coop = %s: want on, off, coop or teams; Co-op used", v);
}

static void co_rows(void)
{
    if (!co_on) return;
    char line[200];
    snprintf(line, sizeof line, "coop | Co-op Play | Off, Co-op, Teams | %s | " CO_HELP " %s by default.", CO_NAMES[co_def],
             CO_NAMES[co_def]);
    cc_declare("", line);
}

/* ---- PAD-2133: saved progress - a blocks variable whose reset is "saved" (each player's) or "saved_all"
 * (everyone's) is kept over games and power cycles in <perm>/padmodes/saved.progress (padsaved.h, Stern's
 * store format, PAD-1402). title.cfg `saved_progress = on` adds the SAVED PROGRESS row: Keep / Clear,
 * Clear by default. Clear empties the store at boot or at a game start, and the row goes back to Keep. */
#define SV_HELP "Clear wipes saved mode progress."   /* mkjjpmodes.py SAVED_ROW */
static int sv_tried;
static void (*sv_read_now)(void *);
static void sv_cfg(const char *v) { sv_said = 1; sv_on = strcasecmp(v, "off") && strcasecmp(v, "no"); }   /* title.cfg wins over the code scan */
static void sv_open(void)                      /* the store, once: the first mode call or the row's check */
{
    if (sv_tried) return;
    sv_tried = 1;
    const char *d = getenv("JJP_MODS_PERM");
    char p[600]; snprintf(p, sizeof p, "%s/padmodes/saved.progress", d && *d ? d : "/jjpe/perm");
    ps_init(p);
}
static void sv_rows(void)
{
    if (sv_on) cc_declare("", "saved | Saved Progress | Keep, Clear | Clear | " SV_HELP " Clear by default.");
}
/* A stock row of CUSTOM CODE to the value numbered val (0 the first): the game's own Adjustment::set (its value and its file),
 * else its adj file and a read back. 1 when it was written. */
static int cc_row_set(cc_row_t *r, long long val)
{
    const char *gn = getenv("GAMENAME"), *jd = getenv("JJPEDIR");
    char p[800]; snprintf(p, sizeof p, "%s/%s/vf/adj/%s", jd && *jd ? jd : "/jjpe/gen1", gn ? gn : "", r->file);
    int ok = 0;
    void (*set)(void *, long long) = (void (*)(void *, long long))sym("_ZN10Adjustment3setEx");
    if (set) { set(r->adj, val); ok = 1; }
    else {
        int fd = open(p, O_WRONLY | O_CREAT | O_TRUNC, 0644);
        if (fd >= 0) { ok = write(fd, &val, sizeof val) == (ssize_t)sizeof val; fsync(fd); close(fd); }
        if (sv_read_now) sv_read_now(r->adj);
    }
    return ok;
}
static int cc_row_zero(cc_row_t *r) { return cc_row_set(r, 0); }
static cc_row_t *cc_stock_by_key(const char *key)
{
    for (int i = 0; i < ncc; i++) if (!*cc_rows[i].mode && !strcmp(cc_rows[i].key, key)) return &cc_rows[i];
    return NULL;
}
/* Clear on the row: empty the store, then put the row back to Keep (its adj file, then the game reads it) */
static void sv_check(const char *when)
{
    if (!sv_on || !cc_get_fn) return;
    cc_row_t *r = cc_stock_by_key("saved");
    if (!r || !r->adj || cc_get_fn(r->adj) != 1) return;
    pthread_mutex_lock(&mu);
    sv_open();
    ps_clear("SAVED PROGRESS read Clear");
    pthread_mutex_unlock(&mu);
    int ok = cc_row_zero(r);
    long long now = cc_get_fn(r->adj);
    lg("saved progress: cleared (SAVED PROGRESS read Clear, %s); %s", when,
       now == 0 ? "the row is Keep again" : ok ? "FAIL - the row still reads Clear" : "FAIL - the row's file could not be written");
}
static int sv_hk_game_start(void *a) { (void)a; sv_check("a game start"); return 0; }
static void sv_install(void)
{
    if (sv_on) hook_add("HookGameStart_", (void *)sv_hk_game_start, "pad saved progress game start");
}
JMAPI long long jm_saved_get(const char *key, int player, long long dflt) { sv_open(); return ps_get(key, player, dflt); }
JMAPI void jm_saved_put(const char *key, int player, long long v) { sv_open(); ps_put(key, player, v, now_ms()); }
JMAPI unsigned jm_saved_stamp(void) { sv_open(); return ps_stamp(); }

/* ---- PAD-2131: Prolonged Competition - title.cfg `competition = on` adds the COMPETITION row: Off / On, Off by
 * default, Stern's COMPETITION / UNTIL POWERED OFF. On, every game is a competition game until the machine is
 * switched off: the game's own competition rules held on (competition_player_select_flag, the flag its start
 * menu's Competition pick sets; competition_is_active reads it), no handicap (difficulty Normal), no co-op or
 * teams, and the score feed reports "competition". At power on the row reads Off again. A title without the
 * flag gets the rest, and the log says so. MODES.md "Prolonged Competition". */
#define CP_HELP "Fair games for all until it is switched off."   /* mkjjpmodes.py COMP_ROW, word for word */
static int cp_on;
static volatile int cp_game;                 /* latched at the game's start */
static volatile unsigned char *cp_flag;      /* the game's competition_player_select_flag */
static int cp_held;                          /* we set it (so Off puts it back) */
static void cp_cfg(const char *v)
{
    cp_on = !strcasecmp(v, "on") || !strcasecmp(v, "yes");
    if (!cp_on && strcasecmp(v, "off") && strcasecmp(v, "no")) lg("title.cfg: competition = %s: want on or off; Off used", v);
}
static void cp_rows(void)
{
    if (cp_on) cc_declare("", "comp | Prolonged Competition | Off, On | Off | " CP_HELP " Off by default.");
}
static int cp_row(void)
{
    if (!cp_on) return 0;
    int found; long long v = cc_value("", "comp", &found);
    return found && v == 1;
}
/* power on: the row goes back to Off (Stern's competition ends when the machine is switched off) */
static void cp_boot(void)
{
    if (!cp_on || !cc_get_fn) return;
    cc_row_t *r = cc_stock_by_key("comp");
    if (!r || !r->adj) return;
    if (cc_get_fn(r->adj) != 1) { lg("competition: power on - the row is Off"); return; }
    int ok = cc_row_zero(r);
    lg("competition: power on - row was On, now %s", cc_get_fn(r->adj) == 0 ? "Off"
       : ok ? "FAIL - still On" : "FAIL - its file could not be written");
}
/* the game's flag held while the row is On (the game clears it in attract and at a game's end); put back once Off */
static void cp_hold(const char *why)
{
    if (!cp_flag) return;
    int on = cp_row();
    if (on && !*cp_flag) {
        *cp_flag = 1;
        if (!cp_held) lg("competition: the game's own competition rules on (%s)", why);
        cp_held = 1;
    } else if (!on && cp_held) {
        *cp_flag = 0;
        cp_held = 0;
        lg("competition: the game's own competition rules off (%s)", why);
    }
}
static void *cp_thread(void *a)
{
    (void)a;
    for (;;) { cp_hold("the row"); usleep(100000); }
    return NULL;
}
static int cp_hk_game_start(void *a)
{
    (void)a;
    cp_hold("a game start");
    cp_game = cp_row();
    int (*act)(void) = (int (*)(void))sym("_Z21competition_is_activev");
    lg("competition: game start - %s", !cp_game ? "Off: a standard game"
       : !cp_flag ? "On: no handicap, no co-op (this game has no competition rules of its own)"
       : act && act() ? "On: the game's own competition rules, no handicap, no co-op"
       : "On: FAIL - the game's competition rules read off");
    return 0;
}
static void cp_install(void)
{
    if (!cp_on) return;
    cp_flag = (volatile unsigned char *)sym("competition_player_select_flag");
    if (!cp_flag) lg("competition: this game has no competition rules of its own; a competition game is no handicap and no co-op");
    if (!hook_add("HookGameStart_", (void *)cp_hk_game_start, "pad competition game start"))
        lg("competition: no game start hook on this title");
    pthread_t t;
    if (cp_flag && pthread_create(&t, NULL, cp_thread, NULL) == 0) pthread_detach(t);
    lg("competition: Prolonged Competition on CUSTOM CODE (Off by default)");
}

/* the operator's choice (the row once built, else title.cfg's) */
static int co_style(void)
{
    if (!co_on || cp_row()) return 0;              /* PAD-2131: a competition game is each player for themselves */
    int found; long long v = cc_value("", "coop", &found);
    if (!found) v = co_def;
    return v < 0 || v > 2 ? co_def : (int)v;
}

/* the side player p plays for this game: all one in co-op, 1 and 3 / 2 and 4 in teams, else the player */
static int co_team(int p)
{
    if (p < 1) return 0;
    return co_game == 1 ? 1 : co_game == 2 ? ((p - 1) & 1) + 1 : p;
}
static int co_side(void) { return co_team(player_now()); }

/* player p's score, or in co-op and teams their side's scores added up */
static long long co_side_score(int p)
{
    long long (*get)(int) = score_get ? score_get : co_score;
    if (!get || p < 1) return 0;
    if (!co_game) return get(p);
    int n = co_num ? co_num() : co_players;
    if (n < p) n = p;
    if (n > 4) n = 4;
    long long t = 0;
    for (int q = 1; q <= n; q++) if (co_team(q) == co_team(p)) t += get(q);
    return t;
}

/* the records file: a comment line, then "<players> <score>" a line */
static void co_path(char *out, size_t n)
{
    const char *d = getenv("JJP_MODS_PERM");
    snprintf(out, n, "%s/padmodes/coop.scores", d && *d ? d : "/jjpe/perm");
}
static void co_load(void)
{
    char p[600]; co_path(p, sizeof p);
    memset(co_best, 0, sizeof co_best);
    int fd = open(p, O_RDONLY);
    if (fd < 0) { lg("co-op: no records kept yet (%s)", p); return; }
    char buf[1024]; ssize_t r = read(fd, buf, sizeof buf - 1); close(fd);
    buf[r > 0 ? r : 0] = 0;
    for (char *s, *line = strtok_r(buf, "\n", &s); line; line = strtok_r(NULL, "\n", &s)) {
        if (line[0] < '2' || line[0] > '4' || line[1] != ' ') continue;
        long long sc = num(line + 2);
        if (sc > 0) co_best[line[0] - '0'] = sc;
    }
    lg("co-op: records (%s): 2 players %lld, 3 players %lld, 4 players %lld", p, co_best[2], co_best[3], co_best[4]);
}
static void co_save(const char *why)
{
    char p[600], tmp[620], dir[600];
    co_path(p, sizeof p);
    snprintf(dir, sizeof dir, "%s", p); *strrchr(dir, '/') = 0;
    mkdir(dir, 0755);
    snprintf(tmp, sizeof tmp, "%s.new", p);
    char buf[256]; int o = snprintf(buf, sizeof buf, "# PAD co-op records: players, best team score\n");
    for (int k = 2; k <= 4; k++) if (co_best[k] > 0) o += snprintf(buf + o, sizeof buf - o, "%d %lld\n", k, co_best[k]);
    int fd = open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0 || write(fd, buf, (size_t)o) != o) {
        lg("co-op: records: FAIL - cannot write %s (%s)", tmp, strerror(errno));
        if (fd >= 0) close(fd);
        return;
    }
    fsync(fd); close(fd);
    if (rename(tmp, p)) { lg("co-op: records: FAIL - rename to %s (%s)", p, strerror(errno)); return; }
    int dfd = open(dir, O_RDONLY);
    if (dfd >= 0) { fsync(dfd); close(dfd); }
    lg("co-op: records saved (%s) - %s", p, why);
}

static int co_hk_game_start(void *a)
{
    (void)a;
    pthread_mutex_lock(&mu);
    co_game = co_style();
    cd_new_game();
    co_players = 1; memset(co_sc, 0, sizeof co_sc);
    co_in_game = 1; co_seen_play = 0; co_show = 0; co_pending = 0; co_banner_until = 0;
    co_hook_at = 0; co_att_st = -1;
    lg("co-op: game start - %s", co_game == 1 ? "Co-op: the players are one team"
       : co_game == 2 ? "Teams: players 1 and 3 against 2 and 4" : "Off: each player for themselves");
    pthread_mutex_unlock(&mu);
    return 0;
}
static int co_hk_ball_start(void *a)
{
    (void)a;
    pthread_mutex_lock(&mu);
    int n = co_num ? co_num() : co_players;
    if (co_game && n >= 2) {
        co_banner_until = now_ms() + 4000;
        lg("co-op: ball start - the sides' scores on the screen for 4 s (%d players, %s)", n, co_game == 1 ? "Co-op" : "Teams");
    }
    pthread_mutex_unlock(&mu);
    return 0;
}
static int co_hk_reset(void *a)                  /* the operator cleared the game's high scores: ours go too */
{
    (void)a;
    pthread_mutex_lock(&mu);
    memset(co_best, 0, sizeof co_best);
    co_save("the game's high scores were reset");
    pthread_mutex_unlock(&mu);
    return 0;
}

/* the game is over (mu held): the result, and a new record kept */
static void co_game_end(void)
{
    co_in_game = 0;
    int n = co_players > 4 ? 4 : co_players;
    if (!co_game || n < 2) { if (co_game) lg("co-op: game over - one player: no team result"); return; }
    co_res_size = n; co_res_kind = co_game; co_res_new = 0;
    if (co_game == 1) {
        co_res[0] = 0;
        for (int p = 1; p <= n; p++) co_res[0] += co_sc[p];
        co_res_new = co_res[0] > co_best[n];
        if (co_res_new) { co_best[n] = co_res[0]; co_save("a new record"); }
        lg("co-op: game over - %d players, team score %lld%s (record %lld)", n, co_res[0],
           co_res_new ? " - NEW RECORD" : "", co_best[n]);
    } else {
        co_res[1] = co_res[2] = 0;
        for (int p = 1; p <= n; p++) co_res[co_team(p)] += co_sc[p];
        lg("teams: game over - team 1 (players 1, 3) %lld, team 2 (players 2%s) %lld: %s", co_res[1],
           n >= 4 ? ", 4" : "", co_res[2], co_res[1] == co_res[2] ? "a tie" : co_res[1] > co_res[2] ? "team 1 wins" : "team 2 wins");
    }
    co_pending = 1;
    cd_game_end(n, co_sc);
}

/* The game's attract hook: its game is over.  Godfather calls it while its state is still the one before attract
 * (11, then 4), so attract_st, read in the hook, is not attract there: the game's end is this hook, and attract is
 * the state the game is in half a second after it (co_frame). */
static int co_hk_attract(void *a)
{
    (void)a;
    pthread_mutex_lock(&mu);
    co_hook_at = now_ms(); co_att_st = -1;
    if (co_in_game && co_seen_play) {
        lg("co-op: the game's attract hook (state %d): the game is over", state_get ? state_get() : -1);
        co_game_end();
    }
    pthread_mutex_unlock(&mu);
    return 0;
}

/* every frame (render thread, mu held): the game's scores, its end, and our screens' turn in attract */
static void co_frame(void)
{
    if (!co_installed || !state_get) return;
    long t = now_ms();
    int st = state_get();
    if (co_in_game) {
        int n = co_num ? co_num() : 0, up = co_up ? co_up() : 0;
        if (up > n) n = up;
        if (n > co_players && n <= MAX_PLAYERS) co_players = n;
        for (int p = 1; p <= co_players && p <= 4; p++) { long long s = co_score(p); if (s > co_sc[p]) co_sc[p] = s; }
        if (st != attract_st) co_seen_play = 1;
        /* the game's attract state: Godfather keeps its ball-in-play flag up in attract, so once the attract hook
         * has fired its state is the word, as the score table and the menu take it (PAD-1805) */
        else if (co_seen_play && (attract_hooked || !(ball_flag && ball_flag()))) co_game_end();
    }
    if (co_hook_at && co_att_st < 0 && t - co_hook_at >= 500) co_att_st = st;
    int att = co_att_st >= 0 ? co_att_st : attract_st;
    int attract = !co_in_game && att >= 0 && st == att && (attract_hooked || co_hook_at || !(ball_flag && ball_flag()))
               && !(ini_active && (ini_active() & 0xff))      /* the game's own initials go first */
               && !ini_open;                                  /* PAD-2645: and the score feed's */
    if (!attract) { if (co_show) aw_drop(); co_show = 0; return; }
    if (phj_up) return;                        /* PAD-2466: a photo is up: after it */
    if (co_pending) {
        co_pending = 0; co_show = 1; co_show_until = t + 10000; co_next_rec = co_show_until + 40000;
        lg("co-op: the game's result on the screen");
    }
    if (co_show && t >= co_show_until) co_show = co_show != 2 && cd_next() ? 3 : 0;      /* PAD-2496: its awards */
    if (co_show == 3 && t >= co_show_until) { co_show_until = t + 3500; co_next_rec = t + 40000; }
    if (!co_show && t >= co_next_rec) {
        co_next_rec = t + 48000;
        if (co_best[2] > 0 || co_best[3] > 0 || co_best[4] > 0) {
            co_show = 2; co_show_until = t + 8000;
            lg("co-op: the records on the screen");
        }
    }
}

static void *co_font(int title)
{
    for (int i = 0; i < npm; i++) {
        void *a = title ? pms[i].font_title : pms[i].font_value;
        if (a && jfont) return jfont(a);
    }
    return NULL;
}

/* the result after a game, or the records in attract */
static void co_draw_screen(void)
{
    if (!gx_begin()) return;
    float W = gx.W, H = gx.H;
    void *ft = co_font(1), *fl = co_font(0);
    unsigned gold = 0xffd040ff, white = 0xffffffff, grey = 0xb4b4b4ff;
    char a[48], b[48], line[96];
    gx.fill_rect(0, 0, W, H, col(0x000000ff));
    if (co_show == 1 && co_res_kind == 1) {
        gx_text_box(ft, gold, W * 0.05f, H * 0.10f, W * 0.9f, H * 0.14f, co_res_new ? "NEW CO-OP RECORD" : "CO-OP TEAM SCORE");
        ts_commas(co_res[0], a, sizeof a);
        gx_text_box(fl, white, W * 0.10f, H * 0.34f, W * 0.8f, H * 0.22f, a);
        ts_commas(co_best[co_res_size], b, sizeof b);
        snprintf(line, sizeof line, "%d-PLAYER RECORD  %s", co_res_size, b);
        gx_text_box(fl, grey, W * 0.10f, H * 0.66f, W * 0.8f, H * 0.09f, line);
    } else if (co_show == 1) {
        int w = co_res[1] == co_res[2] ? 0 : co_res[1] > co_res[2] ? 1 : 2;
        snprintf(line, sizeof line, w ? "TEAM %d WINS" : "THE TEAMS TIE", w);
        gx_text_box(ft, gold, W * 0.05f, H * 0.10f, W * 0.9f, H * 0.14f, line);
        for (int k = 1; k <= 2; k++) {
            ts_commas(co_res[k], a, sizeof a);
            snprintf(line, sizeof line, "TEAM %d  %s", k, a);
            gx_text_box(fl, k == w ? white : grey, W * 0.10f, H * (0.30f + 0.18f * k), W * 0.8f, H * 0.12f, line);
        }
        gx_text_box(fl, grey, W * 0.10f, H * 0.84f, W * 0.8f, H * 0.06f,
                    co_res_size >= 4 ? "TEAM 1: PLAYERS 1 AND 3   TEAM 2: PLAYERS 2 AND 4" : "TEAM 1: PLAYERS 1 AND 3   TEAM 2: PLAYER 2");
    } else if (co_show == 3) cd_draw_award(W, H, ft, fl);
    else {
        gx_text_box(ft, gold, W * 0.05f, H * 0.10f, W * 0.9f, H * 0.14f, "CO-OP RECORDS");
        for (int k = 2; k <= 4; k++) {
            if (co_best[k] > 0) ts_commas(co_best[k], a, sizeof a); else snprintf(a, sizeof a, "---");
            snprintf(line, sizeof line, "%d PLAYERS  %s", k, a);
            gx_text_box(fl, white, W * 0.10f, H * (0.18f + 0.17f * k), W * 0.8f, H * 0.11f, line);
        }
    }
    draw_version();
    gx_end();
}

/* at a ball's start: the sides' scores, a strip at the top for 4 s */
static void co_draw_banner(void)
{
    long long (*get)(int) = co_score;
    if (!get || !gx_begin()) return;
    float W = gx.W, H = gx.H, bh = H * 0.10f;
    int n = co_num ? co_num() : co_players;
    if (n > 4) n = 4;
    long long s[3] = { 0, 0, 0 };
    for (int p = 1; p <= n; p++) s[co_team(p)] += get(p);
    char a[48], b[48], line[128];
    ts_commas(s[1], a, sizeof a);
    if (co_game == 1) snprintf(line, sizeof line, "TEAM SCORE  %s", a);
    else { ts_commas(s[2], b, sizeof b); snprintf(line, sizeof line, "TEAM 1  %s     TEAM 2  %s", a, b); }
    gx.fill_rect(0, 0, W, bh, col(0x000000e0));
    gx_text_box(co_font(0), 0xffd040ff, W * 0.05f, bh * 0.14f, W * 0.9f, bh * 0.72f, line);
    gx_end();
}

/* after ch_install: the game's scores and player count, and its hooks */
static void co_install(void)
{
    if (!co_on) return;
    co_score = (long long (*)(int))sym("_Z22score_get_player_scorei");
    co_up = (int (*)(void))sym("_Z23game_flow_get_player_upv");
    co_num = (int (*)(void))sym("_Z25game_flow_get_num_playersv");
    if (!player_up) player_up = co_up;            /* the side of the player up */
    if (!ini_active) ini_active = (int (*)(void))sym("_Z26jjpe_enter_initials_activev");
    if (!co_score || !co_num || !co_up) {
        lg("co-op: FAIL - this game's scores, player up or player count are not known: no co-op");
        return;
    }
    if (!hook_add("HookGameStart_", (void *)co_hk_game_start, "pad co-op game start")) {
        lg("co-op: FAIL - no game start hook on this title: no co-op");
        return;
    }
    hook_add("HookBallStart_", (void *)co_hk_ball_start, "pad co-op ball start");
    hook_add("HookAttractModeStart_", (void *)co_hk_attract, "pad co-op attract");
    hook_add("HookHighScoreReset_", (void *)co_hk_reset, "pad co-op records reset");
    co_load();
    co_next_rec = now_ms() + 20000;
    co_installed = 1;
    lg("co-op: Co-op Play on CUSTOM CODE (%s by default); now %s", CO_NAMES[co_def], CO_NAMES[co_style()]);
}
#include "jjp_cards.c"                    /* PAD-2496: awards, characters, the handicap's ball save */

/* ---- PAD-2137: online co-op counts a mode adds to (PAD-1479's mode-file lines) ----------------------
 *   online = start <count> <n>            as the mode starts
 *   online = shot <count> <n> [<switch>]  on each of its scoring hits (of <switch> only, when named)
 *   online = won <count> <n>              as it ends won: completed, its end shot made, or its clock run
 *                                         out when it has neither shots to finish nor an end shot
 *   online = end <count> <n>              as it ends, however it ends
 * Repeatable; added to the game's report by the score feed (jjp_feed.c), only while a game is played. */
static const char *const ON_WHEN[4] = { "start", "shot", "won", "end" };
static void on_cfg(pm_t *m, const char *v)
{
    char buf[300]; snprintf(buf, sizeof buf, "%s", v);
    char *w[4] = { 0 }; int nw = 0;
    for (char *s, *t = strtok_r(buf, " \t", &s); t && nw < 4; t = strtok_r(NULL, " \t", &s)) w[nw++] = t;
    int when = -1;
    for (int i = 0; nw && i < 4; i++) if (!strcmp(w[0], ON_WHEN[i])) when = i;
    long long n = nw >= 3 ? num(w[2]) : 0;
    if (when < 0 || nw < 3 || !feed_count_name_ok(w[1]) || n == 0 || (nw == 4 && when != 1)) {
        lg("%s: online = %s: want start, shot, won or end, a count's name (letters, digits, _ - .) and a number "
           "(shot: a switch after it, if only that one) (ignored)", m->file, v);
        return;
    }
    if (m->nonl >= (int)(sizeof m->onl / sizeof *m->onl)) { lg("%s: online = %s: 8 online lines a mode (ignored)", m->file, v); return; }
    __typeof__(m->onl[0]) *o = &m->onl[m->nonl++];
    o->when = (unsigned char)when; o->n = n;
    snprintf(o->count, sizeof o->count, "%s", w[1]);
    snprintf(o->sw, sizeof o->sw, "%s", nw == 4 ? w[3] : "");
}
static void on_fire(pm_t *m, int when, const char *sw)
{
    for (int i = 0; i < m->nonl; i++) {
        if (m->onl[i].when != when || (when == 1 && *m->onl[i].sw && (!sw || strcmp(sw, m->onl[i].sw)))) continue;
        if (feed_online_add(m->onl[i].count, m->onl[i].n))
            lg("\"%s\": online %s: %s %+lld (now %lld)", m->name, ON_WHEN[when], m->onl[i].count, m->onl[i].n,
               feed_online_count(m->onl[i].count));
    }
}

static void hc_levels(pm_t *m, int p)
{
    m->seconds = m->b_seconds; m->complete = m->b_complete; m->mb_save = m->b_mb_save; m->ball_save = m->b_ball_save;
    if ((!hc_on && !df_on) || m->hc_off) return;
    int h = hc_level(p), d = df_level();
    if (!h && d == 2) return;
    if (!m->no_clock) m->seconds = hc_scale(m->b_seconds, h, d, 0);
    m->complete = hc_scale(m->b_complete, h, d, 1);
    int s = hc_scale(m->b_mb_save, h, d, 0); m->mb_save = s > 120 ? 120 : s;
    s = hc_scale(m->b_ball_save, h, d, 0); m->ball_save = s > 120 ? 120 : s;
    lg("\"%s\": player %d handicap %+d, difficulty %s: %d s (%d), shots to finish %d (%d), starts %d (%d), ball save %d s (%d), multiball save %d s (%d)",
       m->name, p, h, DF_NAMES[d], m->seconds, m->b_seconds, m->complete, m->b_complete, hc_need(m), m->start_count,
       m->ball_save, m->b_ball_save, m->mb_save, m->b_mb_save);
}
static void hc_apply(pm_t *m, int p)
{
    hc_levels(m, p);
    int a = cd_ability(p);                       /* PAD-2496: and the player's character */
    if (!a) return;
    if (!m->hc_off) {
        if (!m->no_clock) m->seconds = cd_scale(m->seconds, p, 0);
        m->complete = cd_scale(m->complete, p, 1);
    }
    if (a == 4 && m->ball_save < 10) m->ball_save = 10;       /* AB_MODE_SAVE, CR_SAVE */
    lg("\"%s\": player %d's character: %d s, shots to finish %d, ball save %d s", m->name, p, m->seconds, m->complete, m->ball_save);
}

/* title.cfg "stock_setting = <key> | <default>" (one of its values), or "<key> | off the card":
 * what the Service menu tab ticked.  No line: the row is on the card with its own default. */
#define CC_STOCK_CFG 8
static struct { char key[24]; char def[24]; int off; } cc_scfg[CC_STOCK_CFG];
static int ncc_scfg;
static void cc_stock_cfg(const char *v)
{
    char b[96]; snprintf(b, sizeof b, "%s", v);
    char *bar = strchr(b, '|');
    if (!bar) { lg("title.cfg: stock_setting %s: want <key> | <default> or <key> | off the card", v); return; }
    *bar = 0;
    char *k = trim(b), *d = trim(bar + 1);
    int i = 0;
    while (i < ncc_scfg && strcmp(cc_scfg[i].key, k)) i++;
    if (i == ncc_scfg) { if (ncc_scfg >= CC_STOCK_CFG) return; ncc_scfg++; }
    snprintf(cc_scfg[i].key, sizeof cc_scfg[i].key, "%s", k);
    cc_scfg[i].off = !strcasecmp(d, "off the card");
    snprintf(cc_scfg[i].def, sizeof cc_scfg[i].def, "%s", cc_scfg[i].off ? "" : d);
}

/* One stock row, as title.cfg says: left off, or with the default it names (the help says which). */
static void hc_rows(void);
static void cc_stock_row(const char *key, const char *label, const char *vals, const char *def, const char *help)
{
    for (int i = 0; i < ncc_scfg; i++) if (!strcmp(cc_scfg[i].key, key)) {
        if (cc_scfg[i].off) { lg("custom code: %s left off the card (title.cfg)", key); return; }
        if (*cc_scfg[i].def) def = cc_scfg[i].def;
    }
    char spelt[24] = "";                       /* the default as the values spell it ("on" -> "On") */
    for (const char *p = vals; *p; ) {
        const char *c = strchr(p, ',');
        size_t n = c ? (size_t)(c - p) : strlen(p);
        while (n && *p == ' ') { p++; n--; }
        while (n && p[n - 1] == ' ') n--;
        if (n && n < sizeof spelt && strlen(def) == n && !strncasecmp(p, def, n)) { memcpy(spelt, p, n); spelt[n] = 0; }
        p = c ? c + 1 : p + strlen(p);
    }
    if (*spelt) def = spelt;
    char line[256];
    snprintf(line, sizeof line, "%s | %s | %s | %s | %s %s by default.", key, label, vals, def, help, def);
    cc_declare("", line);
}

/* The stock game's rows: only where the game has what each one changes.  The Service menu tab
 * (plugins/jjp/service_menu.py STOCK_ROWS) lists the same rows, word for word. */
/* PAD-2134: MUSIC MODE (the cfg's names) and each mode's LOUDNESS.  The Service menu tab
 * (plugins/jjp/service_menu.py MUSIC_ROWS) lists the same rows, word for word. */
/* PAD-2497: THEME (themes.cfg's names).  Pictures are loaded once, at power up, so they are the new theme's from the
 * next one; clips and music change at once.  service_menu.py THEME_HELP is the same words. */
#define TH_NAMES 8
#define TH_NAME 24
#define TH_HELP "Picks the game's look. Pictures change at the next power up."
static char th_names[TH_NAMES][TH_NAME];
static int th_n, th_music[TH_NAMES + 1];
static void th_load(void)                             /* before the game loads a picture */
{
    char p[700], line[2048];
    snprintf(p, sizeof p, "%s/" PTH_CFG, moddir);
    FILE *f = fopen(p, "r");
    if (!f) return;
    while (fgets(line, sizeof line, f)) {
        line[strcspn(line, "\r\n")] = 0;
        char *s = line, *kind = strsep(&s, "\t"), *a = strsep(&s, "\t"), *b = strsep(&s, "\t");
        if (!a || !b) continue;
        int k = pth_int(a);
        if (!strcmp(kind, "names")) {
            for (char *n; th_n < k && th_n < TH_NAMES && (n = strsep(&b, "|")); th_n++) {
                snprintf(th_names[th_n], TH_NAME, "%.*s", TH_NAME - 1, n);
                for (char *c = th_names[th_n]; *c; c++) if (*c == ',') *c = ' ';
                if (!*trim(th_names[th_n])) snprintf(th_names[th_n], TH_NAME, "Theme %d", th_n + 1);
            }
        } else if (!strcmp(kind, "music") && k >= 1 && k <= TH_NAMES) th_music[k] = pth_int(b);
    }
    fclose(f);
    if (th_n < 2) { th_n = 0; return; }
    int files = pth_load(moddir, "");
    lg("themes: %d (%d file(s)); %s is on", th_n, files, th_names[th_now() - 1]);
}
/* The theme on now, 1 the first: the row, or before the game has built it the row's own file */
static int th_now(void)
{
    cc_row_t *r = cc_stock_by_key("theme");
    long long v = 0;
    if (r && r->adj && cc_get_fn) v = cc_get_fn(r->adj);
    else {
        const char *gn = getenv("GAMENAME"), *jd = getenv("JJPEDIR");
        char p[800]; snprintf(p, sizeof p, "%s/%s/vf/adj/pad_theme", jd && *jd ? jd : "/jjpe/gen1", gn ? gn : "");
        FILE *f = fopen(p, "rb");
        if (f) { if (fread(&v, sizeof v, 1, f) != 1) v = 0; fclose(f); }
    }
    return v >= 0 && v < th_n ? (int)v + 1 : 1;
}
static void th_rows(void)
{
    if (th_n < 2) return;
    char vals[TH_NAMES * (TH_NAME + 2)] = "", line[640];
    for (int i = 0; i < th_n; i++)
        snprintf(vals + strlen(vals), sizeof vals - strlen(vals), "%s%s", i ? ", " : "", trim(th_names[i]));
    snprintf(line, sizeof line, "theme | Theme | %s | %s | " TH_HELP " %s by default.", vals, trim(th_names[0]), trim(th_names[0]));
    cc_declare("", line);
}
/* PAD-2577: THEMES BY DATE (padcalendar.h).  Settled as the game starts, before it reads its settings: the day's theme and
 * its music mode go into the two rows' own files, so the menu shows what is on.  What the operator picked themselves is
 * in padmodes/theme.dates, beside what the rows were left at:
 *     <theme row> <their theme> <dates picked over> <music row> <their music mode> <dates picked over>
 * A row found at another value than that was changed since, and is theirs. */
static int seed_mkdirs(char *p);
static void th_adj_path(char *p, size_t n, const char *row)
{
    const char *gn = getenv("GAMENAME"), *jd = getenv("JJPEDIR");
    snprintf(p, n, "%s/%s/vf/adj/pad_%s", jd && *jd ? jd : "/jjpe/gen1", gn ? gn : "", row);
}
static int th_adj_read(const char *row)               /* 1 the first value, and with no file yet */
{
    char p[800]; th_adj_path(p, sizeof p, row);
    long long v = 0;
    FILE *f = fopen(p, "rb");
    if (f) { if (fread(&v, sizeof v, 1, f) != 1) v = 0; fclose(f); }
    return v >= 0 && v < 99 ? (int)v + 1 : 1;
}
static int th_adj_write(const char *row, int v)
{
    char p[800]; th_adj_path(p, sizeof p, row);
    long long x = v - 1;
    if (th_adj_read(row) == v) return 1;
    int fd = seed_mkdirs(p) ? -1 : open(p, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    int ok = fd >= 0 && write(fd, &x, sizeof x) == (ssize_t)sizeof x;
    if (fd >= 0) { fsync(fd); close(fd); }
    if (!ok) lg("themes by date: FAIL - cannot write %s (%s)", p, strerror(errno));
    return ok;
}
static void th_dates_path(char *p, size_t n)
{
    const char *d = getenv("JJP_MODS_PERM");
    snprintf(p, n, "%s/padmodes/theme.dates", d && *d ? d : "/jjpe/perm");
}
static int th_keep(int at, int mode)                  /* the rows are at these two: the operator's own picks, kept */
{
    char p[600], tmp[620], a[200], b[200], buf[480];
    unsigned skip[CAL_THEMES + 1], mskip[CAL_THEMES + 1];
    int t = cal_keep(&pth_cal, at, skip), m = cal_keep_music(&pth_cal, at, mode, mskip);
    cal_text(skip, a, sizeof a); cal_text(mskip, b, sizeof b);
    int n = snprintf(buf, sizeof buf, "%d %d %s %d %d %s\n", at, t, *a ? a : "-", mode, m, *b ? b : "-");
    th_dates_path(p, sizeof p);
    snprintf(tmp, sizeof tmp, "%s.new", p);
    int fd = seed_mkdirs(p) ? -1 : open(tmp, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    int ok = fd >= 0 && write(fd, buf, (size_t)n) == n;
    if (fd >= 0) { fsync(fd); close(fd); }
    if (!ok || rename(tmp, p)) { lg("themes by date: FAIL - cannot write %s (%s)", p, strerror(errno)); return 0; }
    return 1;
}
static void th_calendar(void)
{
    struct cal *c = &pth_cal;
    char p[600], a[200] = "", b[200] = "";
    int row, mrow, t, m, at = th_adj_read("theme"), mode = th_adj_read("musicmode"), kept = 0;
    if (th_n < 2) return;
    if (at > th_n) at = 1;
    if (mode > 1 && mode > ps_nmodes) mode = 1;
    th_dates_path(p, sizeof p);
    FILE *f = fopen(p, "r");
    if (f) {
        char ln[500] = "";
        if (fgets(ln, sizeof ln, f))
            kept = cal_word(cal_num(cal_num(cal_word(cal_num(cal_num(ln, &row), &t), a, sizeof a), &mrow), &m), b, sizeof b) != NULL;
        fclose(f);
    }
    if (!c->n && !kept) return;
    if (kept) {
        cal_skips(c, a, c->skip); cal_skips(c, b, c->mskip);
        if (at == row) at = t >= 1 && t <= th_n ? t : 1;
        else if (row != t) cal_over(c, c->skip);              /* changed with a dated theme on: a pick */
        if (mode == mrow) mode = m >= 1 && (m == 1 || m <= ps_nmodes) ? m : 1;
        else if (mrow != m) cal_over(c, c->mskip);
    }
    t = at; m = mode;
    at = cal_start(c, at, &mode, th_music, ps_nmodes);
    if (at > th_n || (c->n && !th_keep(at, mode))) { at = t; mode = m; c->on = 0; }      /* nowhere to keep the pick: leave it on */
    th_adj_write("theme", at);
    if (ps_nmodes >= 2) th_adj_write("musicmode", mode);
    if (!c->n) { unlink(p); return; }
    if (!c->today) lg("themes by date: the machine's clock says %d, so it was never set: no theme is put on by date", c->year);
    else if (c->on) lg("themes by date: today is %u: %s is worn (the operator's pick, %s, is kept)", c->today, th_names[at - 1], th_names[t - 1]);
    else lg("themes by date: today is %u: no theme is put on by date; %s is on", c->today, th_names[at - 1]);
}
/* A theme picked in the menu brings its music mode with it, once: the operator can still change MUSIC MODE after */
static void *th_watch(void *arg)
{
    (void)arg;
    for (int was = th_now(), mwas = ps_mode(); ; usleep(200000)) {
        int t = th_now(), mode = ps_mode();
        if (t != was) {
            cc_row_t *m = cc_stock_by_key("musicmode");
            int want = m && m->adj ? cal_music(&pth_cal, t, mode, th_music, m->nvals) : mode;
            if (want != mode && cc_row_set(m, want - 1)) mode = want;
            lg("themes: %s picked%s", th_names[t - 1], th_music[t] && m ? ", with its music mode" : "");
        }
        if ((t != was || mode != mwas) && pth_cal.n) th_keep(t, mode);        /* PAD-2577 */
        was = t; mwas = mode;
    }
    return NULL;
}
static void th_go(void)
{
    pthread_t t;
    if (th_n > 1 && pthread_create(&t, NULL, th_watch, NULL) == 0) pthread_detach(t);
}
#define PS_MODE_HELP "Picks the game's sound set."
#define PS_LOUD_HELP "Turns music mode %d's sounds up or down, in dB."
static void ps_rows(void)
{
    if (ps_nmodes < 2) return;
    char vals[PS_MODES * (PS_NAME + 2)] = "", def[PS_NAME] = "", line[640];
    for (int m = 0; m < ps_nmodes; m++) {
        char b[PS_NAME], *n;
        snprintf(b, sizeof b, "%.*s", PS_NAME - 1, ps_names[m]);
        for (char *c = b; *c; c++) if (*c == ',' || *c == '|') *c = ' ';   /* a value list is comma-separated */
        n = trim(b);
        if (!*n) snprintf(b, sizeof b, m ? "Mode %d" : "Original", m + 1), n = b;   /* a blank value is dropped */
        if (!m) snprintf(def, sizeof def, "%s", n);
        snprintf(vals + strlen(vals), sizeof vals - strlen(vals), "%s%s", m ? ", " : "", n);
    }
    snprintf(line, sizeof line, "musicmode | Music Mode | %s | %s | " PS_MODE_HELP " %s by default.", vals, def, def);
    cc_declare("", line);
    for (int m = 1; m <= ps_nmodes; m++) {
        char key[16], label[32], help[64];
        snprintf(key, sizeof key, "mloud%d", m);
        snprintf(label, sizeof label, "Mode %d Loudness", m);
        snprintf(help, sizeof help, PS_LOUD_HELP, m);
        cc_stock_row(key, label, "-12-12", "0", help);
    }
}

/* ---- PAD-2164: Inactivity pauses timers - title.cfg `idle_pause = on` adds the TIMERS row: Off / On, On by
 * default, Stern's ALLOW INACTIVITY TO PAUSE TIMERS. On, in single-ball play, when no playfield switch has been hit
 * for IP_SECONDS (the cabinet's dswitch_ buttons don't count), the game's own timers wait (game_timers_paused says
 * "paused", the stub the lane row uses) and so do PAD's mode clocks (timer_held); the next playfield switch runs them
 * on. A title without game_timers_paused pauses PAD's clocks only, and the log says so. MODES.md "Inactivity pauses
 * timers". */
#define IP_HELP "Timers wait after 6 seconds with no play."     /* mkjjpmodes.py IDLE_ROW, word for word */
#define IP_SECONDS 6                                          /* core/idle_pause.py SECONDS */
static int ip_on;
static volatile long ip_last;                /* now_ms() of the last playfield switch */
static volatile int ip_was;
static void ip_cfg(const char *v)
{
    ip_on = !strcasecmp(v, "on") || !strcasecmp(v, "yes");
    if (!ip_on && strcasecmp(v, "off") && strcasecmp(v, "no")) lg("title.cfg: idle_pause = %s: want on or off; Off used", v);
}
static void ip_rows(void)
{
    if (ip_on) cc_declare("", "idle | Inactivity Pauses Timers | Off, On | On | " IP_HELP " On by default.");
}
static int ip_row(void)
{
    if (!ip_on) return 0;
    int found; long long v = cc_value("", "idle", &found);
    return !found || v == 1;                 /* no menu of ours: the tick asked for it, so On */
}
static const char *volatile ip_sw;          /* the last playfield switch, for the resume line */
static void ip_played(const char *sw) { ip_sw = sw; ip_last = now_ms(); }
static int ip_idle(void)
{
    if (!ip_on) return 0;
    int idle = in_game() && ip_row() && (!cc_balls || cc_balls() <= 1) && ip_last
               && now_ms() - ip_last >= IP_SECONDS * 1000L;
    if (idle != ip_was) {
        ip_was = idle;
        if (idle) lg("idle_pause: no switch for %d s - timers paused", IP_SECONDS);
        else if (!in_game()) lg("idle_pause: timers resume (the game is over)");
        else lg("idle_pause: timers resume (a playfield switch: %s)", ip_sw ? ip_sw : "?");
    }
    return idle;
}
static void ip_install(void)
{
    if (!ip_on) return;
    ip_last = now_ms();
    if (!ev_table) {
        int got = every_switch_add();
        if (got < 0) lg("idle_pause: this game has no switch_table: only switches a mode names count as play");
        else lg("idle_pause: hears every switch: %d of the game's", got);
    }
    lg("idle_pause: armed - %s", cc_timer_hooked ? "the game's timers (game_timers_paused) and PAD's mode clocks wait"
       : "this game has no game_timers_paused of the known shape: only PAD's mode clocks wait");
}

#include "jjp_quiet.c"                    /* PAD-2488: quiet hours */
#include "jjp_captions.c"                 /* PAD-2489: captions */
#include "jjp_speaker.c"                  /* PAD-2799: a phone's music while no game is on */

static void cc_stock(void)
{
    ip_rows();                                 /* PAD-2164 */
    qh_rows();                                 /* PAD-2488 */
    cap_rows();                                /* PAD-2489 */
    if (cc_timer_hooked)
        cc_stock_row("lanepause", "Pause Timers in Shooter Lane", "Off, On", "Off",
                     "Timers and hurry-ups wait for the plunge.");
    hc_rows();
    co_rows();                                 /* PAD-2137 */
    cp_rows();                                 /* PAD-2131 */
    pr_rows();                                 /* PAD-2132 */
    th_rows();                                 /* PAD-2497 */
    ps_rows();                                 /* PAD-2134 */
    sv_rows();                                 /* PAD-2133 */
    ac_rows();                                 /* PAD-2138 */
    ini_rows();                                /* PAD-2645 */
}

/* In the constructor, before the game runs a line: the code changes (no thread is in them yet). */
static int cc_patched;
static void cc_early(void)
{
    if (!sym("dm_adjustments") || !sym("_ZN15DiagAdjustmentsC1EPKciP8DiagItemP9JJPEAtlasiiS5_i15adj_main_type_tS1_S1_")
        || !sym("_ZN16AdjustmentCustomC1E15adj_main_type_tPKcS2_S2_iS2_PS2_xPFvP10AdjustmentxE10adj_flag_tPFxS5_ESA_SA_SA_Pv")) {
        lg("custom code: this game's menu has no DiagAdjustments / AdjustmentCustom; no section");
        return;
    }
    if (!cc_redirect("_ZN10Adjustment14get_adjustmentE15adj_main_type_ti", (void *)cc_get_adj)) return;
    if (!cc_redirect("_ZN10Adjustment20get_adjustment_countE15adj_main_type_t", (void *)cc_count_adj)) return;
    cc_patched = 1;
    cc_hook_timers();
}

typedef void (*cc_da_ctor_t)(void *self, const char *title, int order, void *parent, void *atlas, int a, int b,
                             void *atlas2, int c, int type, const char *s1, const char *s2);
typedef void (*cc_adj_ctor_t)(void *self, int type, const char *group, const char *file, const char *label, int order,
                              const char *help, char **values, long long def, void *cb, int flags,
                              void *f1, void *f2, void *f3, void *f4, void *arg);

/* Once the game's menu tree is linked: the rows, then the page. */
static void *cc_thread(void *arg)
{
    (void)arg;
    unsigned char *linked = sym("_ZN8DiagItem19parents_initializedE");
    for (int t = 0; t < 1200 && !(linked && *linked && cc_modes_loaded); t++) usleep(100000);
    if (!linked || !*linked) { lg("custom code: the game's menu never finished linking; no section"); return NULL; }
    sleep(1);
    cc_stock();
    cc_get_fn = (long long (*)(void *))sym("_ZN10Adjustment3getEv");
    cc_balls = (int (*)(void))sym("_Z20mb_get_balls_in_playv");
    void (*read_now)(void *) = (void (*)(void *))sym("_ZN10Adjustment14force_read_nowEv");
    cc_adj_ctor_t mk = (cc_adj_ctor_t)sym("_ZN16AdjustmentCustomC1E15adj_main_type_tPKcS2_S2_iS2_PS2_xPFvP10AdjustmentxE10adj_flag_tPFxS5_ESA_SA_SA_Pv");
    cc_da_ctor_t page = (cc_da_ctor_t)sym("_ZN15DiagAdjustmentsC1EPKciP8DiagItemP9JJPEAtlasiiS5_i15adj_main_type_tS1_S1_");
    unsigned char *parent = sym("dm_adjustments");
    if (!cc_get_fn || !read_now) { lg("custom code: no Adjustment::get / force_read_now; no section"); return NULL; }
    int n = 0;
    for (int pass = 0; pass < 2; pass++)                   /* the stock game's rows first, then each mode's */
    for (int i = 0; i < ncc; i++) {
        cc_row_t *r = &cc_rows[i];
        if (!*r->mode != !pass) continue;
        if (*r->mode) {                                    /* a row of a mode that loaded */
            int live = 0;
            for (int k = 0; k < npm; k++) if (!strcmp(pms[k].file, r->mode)) { live = 1; snprintf(r->group, sizeof r->group, "%s", pms[k].name); }
            if (!live) continue;
        } else snprintf(r->group, sizeof r->group, "%s", !strcmp(r->key, "coop") ? "CO-OP PLAY"     /* PAD-2137 */
                        : !strcmp(r->key, "comp") ? "COMPETITION"                                /* PAD-2131 */
                        : !strcmp(r->key, "idle") ? "TIMERS"                                     /* PAD-2164 */
                        : !strcmp(r->key, "quiet") ? "QUIET HOURS"                               /* PAD-2488 */
                        : !strcmp(r->key, "theme") ? "THEMES"                                    /* PAD-2497 */
                        : !strcmp(r->key, "musicmode") || !strncmp(r->key, "mloud", 5) ? "MUSIC MODES"   /* PAD-2134 */
                        : !strcmp(r->key, "colorblind") || !strcmp(r->key, "spoken") ? "ACCESSIBILITY"   /* PAD-2138 */
                        : !strcmp(r->key, "scoreini") ? "SCORE FEED"                             /* PAD-2645 */
                        : !strcmp(r->key, "saved") ? "SAVED PROGRESS"                            /* PAD-2133 */
                        : !strcmp(r->key, "practice") || !strcmp(r->key, "prsave") || !strcmp(r->key, "prquit")
                        ? "PRACTICE"                                                             /* PAD-2132 */
                        : !strncmp(r->key, "hcap", 4) || !strcmp(r->key, "difficulty")
                        ? "HANDICAP" : "STOCK GAME");    /* PAD-2130: the levels under a heading of their own */
        for (char *g = r->group; *g; g++) *g = (char)toupper((unsigned char)*g);
        const char *group = r->group;                      /* one heading per group: the page compares the pointers */
        for (int k = 0; k < i; k++) if (cc_rows[k].adj && !strcmp(cc_rows[k].group, r->group)) { group = cc_rows[k].group; break; }
        void *a = calloc(1, 0x200);
        mk(a, 0, group, r->file, r->label, 0x7f000 + n, r->help, r->vals, r->def, NULL, 0, NULL, NULL, NULL, NULL, NULL);
        read_now(a);
        r->adj = a;
        if (!*r->mode && !strcmp(r->key, "lanepause")) cc_pause_adj = a;
        cc_adjs[n++] = a;
        long long ix = cc_get_fn(a);
        lg("custom code: row %s \"%s\" (%s) = %s%s", r->file, r->label, r->group, ix >= 0 && ix < r->nvals ? r->vals[ix] : "?",
           ix == r->def ? " (its default)" : "");
    }
    if (!n) return NULL;
    /* last in SETTINGS: 10 past its last section */
    int order = 0;
    for (unsigned char *nd = *(unsigned char **)(parent + 0x70); nd; nd = *(unsigned char **)(nd + 0x18))
        if (*(int *)nd > order) order = *(int *)nd;
    order += 10;
    void *pg = calloc(1, 0x400);
    page(pg, "CUSTOM CODE", order, parent, NULL, 0, 0, NULL, 0, CC_TYPE, NULL, NULL);
    ncc_adj = n;
    lg("custom code: section CUSTOM CODE (SETTINGS, order %d) with %d row(s)", order, n);
    sv_read_now = read_now;
    sv_check("boot");                          /* PAD-2133 */
    cp_boot();                                 /* PAD-2131 */
    qh_go();                                   /* PAD-2488 */
    th_go();                                   /* PAD-2497 */
    return NULL;
}

/* PAD-2019: a mode's own row, by key: a number row's number, else the value's place (0 = the first). */
JMAPI long long jm_setting(const char *key)
{
    pm_t *m = jm("jm_setting");
    if (!m || !key) return 0;
    int found;
    long long v = cc_value(m->file, key, &found);
    if (!found) lg("\"%s\" code: jm_setting(%s): no such setting in %s", m->name, key, m->file);
    return v;
}

/* PAD-2293: a board compares like with like: a run made easier or harder than the other machines' does not count */
static const char *board_no(int p)
{
    if (hc_level(p)) return "the player has a handicap";
    if (df_level() != 2) return "Custom Mode Difficulty is not Medium";
    if (co_game && co_players >= 2) return "it is a co-op game";
    return NULL;
}
/* PAD-2101: the score feed (jjp_feed.c) - what the start menu made the game: a game type of ours (PAD-1512) is
 * reported as a challenge game, by its line on the menu; any other game is a standard one */
static void feed_game_type(char *type, size_t tcap, char *chal, size_t ccap)
{
    if (pr_pick >= 0) snprintf(type, tcap, "practice");    /* PAD-2132: jjp_feed.c posts no report of it */
    else if (gt_pick >= 0 && gt_pick < npm) {
        snprintf(type, tcap, "challenge");
        snprintf(chal, ccap, "%s", pms[gt_pick].gtype);
    } else if (cp_game) snprintf(type, tcap, "competition");   /* PAD-2131 */
    else if (co_game && co_players >= 2) snprintf(type, tcap, "%s", co_game == 1 ? "cooperation" : "team");   /* PAD-2137 */
    else snprintf(type, tcap, "standard");
}
static int feed_hook_ready(const char *hook)
{
    void **list = hook_list(hook);
    return list && *(int *)((char *)list + 8) == 0x45;
}
#define FEED_ASKS                         /* PAD-2645: jjp_initials.c */
#include "jjp_feed.c"                     /* PAD-2101: the score feed */

/* PAD-2529: a voice of the game's starting: is it one of the sounds that say a jackpot?  The se_ are found once, when
 * media_loader has listed them. */
static int jl_wants_sounds(void) { return RL_ANY && jl.n_names; }
static void jl_voice(void *v)
{
    static uintptr_t se[JL_SOUNDS];
    static int nse = -1;
    if (!jl.armed || !jl.n_names || !lsh_ses_ready || !sga.get_sample || se_sample_off <= 0) return;
    if (nse < 0) {
        int n = 0;
        for (int i = 0; i < nses && n < JL_SOUNDS; i++) if (jl_is_jackpot(ses[i].name)) se[n++] = ses[i].addr;
        nse = n;
        lg("room lights: %d of %d jackpot sounds are in this game", n, jl.n_names);
    }
    /* a voice holds its own copy of the sample in some builds: the audio they share says which it is */
    void *pcm = ps_data(sga.get_sample(v));
    for (int i = 0; pcm && i < nse; i++)
        if (se_is_loaded((void *)se[i]) && ps_data(*(void **)(se[i] + (uintptr_t)se_sample_off)) == pcm) { jl_jackpot(); return; }
}
#include "jjp_photos.c"                   /* PAD-2466: a photo beside a high score, between games */
#include "jjp_initials.c"                 /* PAD-2645: the score feed asks for the players' initials */

/* ---- PAD-2467: the players' names --------------------------------------------------------------------------
 * pad_names.h says when; here is how a Jersey Jack game shows and speaks one: a strip that slides in from the top of
 * the main screen, and the voice as one of the game's own SoundEffects, on the channel its spoken scores use, so the
 * operator's volume holds.  A voice's samples stay in memory (130 kB each at most, new ones only with new names). */
static pm_t nmj_pm = { .file = "names" };
static struct { unsigned rev; char path[96]; void *se; } nmj_v[4];
static pthread_mutex_t nmj_mu = PTHREAD_MUTEX_INITIALIZER;
static volatile int nmj_ready;                   /* the game's sounds are known: ours can be made */
static void *nmj_said; static long nmj_said_at;

/* (nmj_mu) a voice's file becomes a sound of the game's */
static void nmj_make(int k)
{
    if (!nmj_v[k].path[0]) return;
    nmj_v[k].se = make_own_sound(&nmj_pm, nmj_v[k].path, 5, "");
    unlink(nmj_v[k].path);
    nmj_v[k].path[0] = 0;
}

/* the feed's thread: a voice came */
static int nmj_voice(int player, unsigned rev, const unsigned char *wav, unsigned len)
{
    static const char *const dirs[] = { "/dev/shm", "/tmp", "/jjpe/temp" };
    unsigned at;
    int k = player - 1, ok = 0;
    if (!nm_wave(wav, len, &at)) return 0;
    pthread_mutex_lock(&nmj_mu);
    nmj_v[k].se = NULL; nmj_v[k].rev = rev;
    for (size_t i = 0; i < sizeof dirs / sizeof *dirs && !ok; i++) {
        snprintf(nmj_v[k].path, sizeof nmj_v[k].path, "%s/pad_name_%u_%d.wav", dirs[i], rev, player);
        FILE *f = fopen(nmj_v[k].path, "wb");
        if (!f) continue;
        ok = fwrite(wav, 1, len, f) == len;
        if (fclose(f)) ok = 0;
        if (!ok) unlink(nmj_v[k].path);
    }
    if (!ok) { nmj_v[k].path[0] = 0; lg("names: player %d's voice could not be kept - not spoken", player); }
    else if (nmj_ready) { nmj_make(k); ok = nmj_v[k].se != NULL; }
    pthread_mutex_unlock(&nmj_mu);
    return ok;
}

/* media_loader's end: voices that came before the game's sounds were in */
static void nmj_media(void)
{
    if (!nmj_on) return;
    pthread_mutex_lock(&nmj_mu);
    nmj_ready = 1;
    for (int k = 0; k < 4; k++) nmj_make(k);
    pthread_mutex_unlock(&nmj_mu);
}

/* the render thread, under mu */
static void nmj_frame(void)
{
    if (!nmj_on) return;
    long t = now_ms();
    if (nmj_said && (t - nmj_said_at > 3500 || (t - nmj_said_at > 80 && se_is_playing && !se_is_playing(nmj_said)))) nmj_said = NULL;
    struct names_do d;
    names_step(ac_say.i < ac_say.n || ac_say.cur != NULL || nmj_said != NULL, &d);
    if (d.speak && !pthread_mutex_trylock(&nmj_mu)) {
        int k = d.speak - 1;
        if (nmj_v[k].rev == d.rev && nmj_v[k].se) { nmj_said = nmj_v[k].se; nmj_said_at = t; }
        pthread_mutex_unlock(&nmj_mu);
        play(nmj_said);
    }
    if (!d.player || gt_open || !gx_begin()) return;
    float W = gx.W, H = gx.H, w = W * 0.5f, h = H * 0.2f, x = (W - w) / 2, y = -h + d.a * (h + H * 0.11f);
    void *f = nmj_font && jfont ? jfont(nmj_font) : co_font(0);
    char who[16]; snprintf(who, sizeof who, "PLAYER %d", d.player);
    gx.fill_rect(x, y, x + w, y + h, col(0x000000d8));
    gx.fill_rect(x, y + h - H * 0.006f, x + w, y + h, col(0xffb000ff));
    gx_text_box(f, 0xffb000ff, x + w * 0.05f, y + h * 0.10f, w * 0.9f, h * 0.22f, who);
    gx_text_box(f, 0xffffffff, x + w * 0.05f, y + h * 0.36f, w * 0.9f, h * 0.5f, d.name);
    gx_end();
}

/* PAD-2745: a play option that does something to the game itself, so it installs with no mode of ours */
static int play_wanted(void)
{
    if (ip_on || co_on || cp_on) return 1;
    for (int i = 0; hc_on && i < 7; i++) if (hc_save[i]) return 1;
    return 0;
}

#include "jjp_chat.c"                     /* PAD-2580: the vote in the streamer's Twitch chat */

static void *installer(void *arg)
{
    (void)arg;
    lg("PAD JJP mode SDK %s, modes from %s", SDK_VERSION, moddir);
    load_modes();
    {                                  /* PAD-2101: the score feed, on a card of modes or of only it */
        const char *gn = getenv("GAMENAME");
        if (*game_name && gn && *gn && strcmp(gn, game_name)) lg("score feed: these files are for %s; not this game", game_name);
        else {
            names_voice_here = nmj_voice;            /* PAD-2467 */
            names_on("plain", 1, 1);                 /* ASCII: not every title's font has the accented letters */
            names_take_levels(hc_on);                /* PAD-2690 */
            const char *perm = getenv("JJP_MODS_PERM");              /* PAD-2629: beside the score tables (ts_path) */
            snprintf(wk_file, sizeof wk_file, "%s/padmodes/weekly.board", perm && *perm ? perm : "/jjpe/perm");
            wk_menu_open = gt_is_open;
            feed_install(moddir);
            spk_load(moddir);                        /* PAD-2799 */
            nmj_on = feed.armed && feed.post && feed.live;
        }
    }
    pcl_load(moddir);                  /* PAD-2135: random clips, with modes or alone */
    cc_modes_loaded = 1;               /* PAD-2019: the modes' rows are declared */
    lsh_load();                        /* PAD-2139: the light shows, on a card of modes or of only them */
    if (!ps_on)                        /* PAD-2134: a card of only sound options installs too */
        if (!npm && !nst && !lsh && !pr_on && !ac_wanted() && !play_wanted()) { watch_only(); return NULL; }   /* PAD-2132: practice of the game's own modes */
    /* Wait for the game's static constructors: a Switch gets its dispatch
     * pointer at +0x10 when its ctor runs. */
    for (int t = 0; t < 600; t++) {
        int ok = 1;
        for (int i = 0; i < nwsw; i++)          /* not the every-switch ones (PAD-2040): many never get a dispatch */
            if (!wsw[i].every && !*(void **)((char *)wsw[i].obj + 0x10)) { ok = 0; break; }
        if (ok) break;
        usleep(100000);
    }
    sleep(3);   /* let power-up finish before we touch anything */
    hook_crashes(1);   /* the game has its own crash handler by now: ours logs first, then hands over to it */
    state_get = (int_fn_t)need("_Z14jjpe_state_getv");
    upd_soon = (void (*)(void))sym("_Z15update_all_soonv");
    balls_in_play = (int_fn_t)sym("_Z28mb_get_logical_balls_in_playv");
    if (!balls_in_play) balls_in_play = (int_fn_t)sym("_Z20mb_get_balls_in_playv");
    am_proc = (int (*)(void))sym("_Z16proc_am_i_a_procv");
    weapon_calc = (unsigned long long (*)(unsigned long long))sym("_Z17weapon_calc_scorey");   /* PAD-2012: Godfather */
    ball_flag = (int (*)(void))sym("_Z26game_flow_get_ball_in_playv");
    if (!pick_engine() || !state_get) { lg("FAIL: this game's engine lacks what a mode needs"); return NULL; }
    if (engine_proc) {
        find_proc_modes();
        for (int i = 0; i < npm; i++)
            if (pms[i].game_modes == POLICY_HOLD) { pms[i].game_modes = POLICY_PAUSE; hold_wanted = 1; }
        if (hold_wanted) lg("hold: this engine has no Mode class to hold off; game_modes = hold runs as pause (a game mode that starts under ours pauses it)");
        if (nst) { lg("stock: %d .stock file(s) ignored: changing the game's own modes needs its Mode class", nst); nst = 0; }
    } else {
        find_game_modes();
        install_hold();
    }
    install_music_node();
    {   pthread_t mt;                             /* own sound files, once the game's sounds are in */
        if (pthread_create(&mt, NULL, media_loader, NULL) == 0) pthread_detach(mt); }
    mb_request = (void (*)(int, int))sym("_Z26mb_request_balls_into_playii");
    mb_add = (void (*)(int, int))sym("_Z22mb_add_balls_into_playii");
    mb_kill_saver = (void (*)(void))sym("_Z17mb_kill_ballsaverv");
    saver_running = (int_fn_t)sym("_Z23mb_ballsaver_is_runningv");
    pf_force_valid = (void (*)(void))sym("_Z37valid_playfield_force_valid_playfieldv");
    saver_time = (int_fn_t)sym("_Z21mb_get_ballsaver_timev");
    balls_known = (int_fn_t)sym("_Z35ball_search_get_balls_accounted_forv");
    {
        int want = 0;
        for (int i = 0; i < npm; i++) if (pms[i].mb_balls || pms[i].ball_save || pms[i].nadd) want = 1;
        if (want) lg("balls: the game's ball saver %s (request %p, add %p, kill %p)", ball_api() ? "ok" : "MISSING",
                     (void *)mb_request, (void *)mb_add, (void *)mb_kill_saver);
    }
    resolve_coils();
    {
        int holds = 0;
        for (int i = 0; i < npm; i++) if (pms[i].coil_hold >= 0) holds = 1;
        if (holds) {
            if (!coil_holds_on) lg("coils: holds are off on this title until title.cfg says coil_holds = on (a check on the machine comes first)");
            pthread_t ct;
            if (pthread_create(&ct, NULL, coil_watch, NULL) == 0) { coil_watch_up = 1; pthread_detach(ct); }
            else lg("coils: FAIL - no watchdog thread; no holds");
        }
    }
    /* PAD-1512: the game types on the attract menu, and the game's modes and multiballs watched */
    for (int i = 0; i < npm; i++)
        if (*pms[i].gtype) {
            if (ngt < MAX_GAME_TYPES) gt_idx[ngt++] = i;
            else lg("%s: game_type: the menu shows %d game types; this one is left off", pms[i].file, MAX_GAME_TYPES);
        }
    if (ngt || pr_on) {
        btn_l = (int (*)(void))sym("_Z28jjpe_is_left_flipper_pressedv");
        btn_r = (int (*)(void))sym("_Z29jjpe_is_right_flipper_pressedv");
        if (!btn_l || !btn_r) {
            lg("game type: FAIL - this game exports no jjpe_is_left/right_flipper_pressed: no menu%s", pr_on ? " (and no practice)" : "");
            ngt = 0; pr_on = 0;
        }
        else if (ngt) lg("game type: %d on the attract menu (hold both flipper buttons a second there)", ngt);
    }
    if (pr_on) {                                      /* PAD-2132 */
        pr_build();
        lg("practice: armed - %d of ours, %d of the game's on the menu (the PRACTICE MODE row %s)", pr_ours_n, pr_game_n,
           pr_armed() ? "On" : "Off: none until it is On");
        char names[900]; size_t o = 0; names[0] = 0;
        for (int k = 0; k < npr && o < sizeof names - 60; k++) o += (size_t)snprintf(names + o, sizeof names - o, "%s\"%s\"", k ? ", " : "", pr_t[k].name);
        if (npr) lg("practice: %s", names);
        if (!ev_table) {                              /* the pick starts on the ball's first playfield switch */
            int got = every_switch_add();
            if (got < 0) lg("practice: this game has no switch_table: a pick starts on a switch a mode names");
            else lg("practice: hears every switch, for the ball reaching the playfield: %d of the game's", got);
        }
    }
    if ((ngt || pr_on) && sym("dswitch_action_button")) {      /* PAD-2028: Action starts the picked game too */
        gt_start_obj = sym("dswitch_start");
        if (!gt_start_obj) lg("game type: no dswitch_start on this game: only its own Start starts a game type");
        else if ((gt_act_si = sw_index("dswitch_action_button")) >= 0) {    /* wrapped below */
            if (!gtl.hint_set) snprintf(gtl.hint, sizeof gtl.hint, "%s", GT_HINT_ACTION);
            lg("game type: the Action button starts the picked game too (as Start)");
        }
    }
    track_init();
    fl_install();                 /* PAD-2437 */
    ch_install();                             /* PAD-1992: before the hooks and the wrapping */
    co_install();                             /* PAD-2137: co-op and teams */
    cd_install();                             /* PAD-2496 */
    sv_install();                             /* PAD-2133: saved progress */
    cp_install();                             /* PAD-2131: prolonged competition */
    ip_install();                             /* PAD-2164: inactivity pauses timers */
    install_rules();
    test_init();
    if (hold_wanted) hb_install();             /* PAD-2445: the holes give the ball back while a mode holds the game off */
    if (ch_any || pr_on) hb_install();         /* PAD-2437: the last ball of an ended challenge may be in the shooter lane */
    for (int i = 0; i < npm; i++) if (pms[i].mb_balls || pms[i].nadd) hb_install();   /* PAD-2437: and a multiball's */
    for (int i = 0; i < npm; i++)              /* PAD-1971: a mode may hold the ball (hold_ball, its code's jm_hold_ball) */
        if (pms[i].hold_key || *pms[i].code) {
            hb_install();
            if (hb.act_si < 0 && sym("dswitch_action_button")) hb.act_si = sw_index("dswitch_action_button");   /* wrapped below */
            break;
        }
    sel_install();                            /* PAD-2493: Start and Action, before the wrapping */
    ps_install();                             /* PAD-2134: the shot sounds' switches, before the wrapping */
    code14_install();                         /* PAD-2040: after hb's Action, before the wrapping */
    vm_install();                             /* PAD-1674: before the wrapping: the third button is wrapped too */
    int hooked = 0, every_on = 0, every_off = 0;
    char every_skip[200] = "", every_names[700] = "";
    for (int i = 0; i < nwsw; i++) {
        void **slot = (void **)((char *)wsw[i].obj + 0x10);
        void *orig = *slot;
        if (!orig) { if (!wsw[i].every) lg("switch %s has no dispatch; not a shot on this title", wsw[i].name); continue; }
        Dl_info di; const char *on = "?";
        if (dladdr(orig, &di) && di.dli_sname) on = di.dli_sname;
        const char *label = *(char **)((char *)wsw[i].obj + 8);
        if (wsw[i].every) {                   /* PAD-2040: only a shot's own kind of dispatch, swd_<name>(unsigned) */
            size_t L = strlen(on);
            if (L < 8 || strncmp(on, "_Z", 2) || !strstr(on, "swd_") || on[L - 1] != 'j' || on[L - 2] == 'v') {
                if (every_off++ < 4) snprintf(every_skip + strlen(every_skip), sizeof every_skip - strlen(every_skip), " %s (%s)", wsw[i].name, on);
                continue;
            }
            every_on++;
            snprintf(every_names + strlen(every_names), sizeof every_names - strlen(every_names), " %s", wsw[i].name);
        }
        wsw[i].orig = orig;
        __atomic_store_n(slot, (void *)wrappers[i], __ATOMIC_SEQ_CST);
        if (!wsw[i].every) lg("shot %s \"%s\": dispatch %p (%s) wrapped", wsw[i].name, label ? label : "?", orig, on);
        hooked++;
    }
    if (every_on || every_off)
        lg("every switch: %d more wrapped for code that hears them all (the rest have no dispatch: the game never hands them on):%s",
           every_on, every_names);
    if (every_off)
        lg("every switch: %d left alone, their dispatch not a shot's:%s%s", every_off, every_skip, every_off > 4 ? " ..." : "");
    attract_state = last_state = state_get();
    if (attract_st == -1) attract_st = attract_state;   /* until the game's attract hook says (PAD-1512) */
    at_install();                        /* PAD-2136 */
    ps_attract_install();                /* PAD-2134 */
    ac_install();                      /* PAD-2138 */
    ini_install();                       /* PAD-2645: after the wrapping, and hs_install's tables */
    phj_install();                       /* PAD-2466: after hs_install's tables */
    lg("installed: %d mode(s), %d changed game mode file(s), %d shot switch(es), ball-in-play state %d (now %d)", npm, nst,
       hooked, ingame_state, attract_state);
    jct_install();                     /* PAD-2580 */
    installed = 1;
    return NULL;
}

/* JJP_MODS_SELFTEST=1: resolve the engine, the Mode vtable and every name the
 * mode folder uses, print the verdict, and _exit before the game's main()
 * runs: nothing on screen, no hostname or reboot side effects.  It still needs
 * the TITLE's key: Sentinel's start-up check runs before any preloaded
 * constructor, so without the key the game exits H0007 first.  For a title
 * whose key we lack, the library is load-checked in that image's /bin/true
 * (LD_BIND_NOW) and the engine side by jjpport.py.  Exit 0 = ready, 3 = not. */
static void selftest(void)
{
    int bad = 0;
    const char *must[] = { "_Z14jjpe_state_getv",
                           "_ZN11SoundEffect4playEv", "_ZN10LampBufferC1EiPFvPS_EPKc9lb_flag_t",
                           "_ZN4Lamp3setER10LampBufferhhhh", "_ZN4Lamp11transparentER10LampBuffer",
                           "_ZN10LampBuffer10render_allEv", "_ZN8JJPEFont4fontEv", "al_flip_display" };
    for (unsigned i = 0; i < sizeof must / sizeof *must; i++)
        if (!sym(must[i])) { lg("SELFTEST missing %s", must[i]); bad++; }
    if (!pick_engine()) { lg("SELFTEST no engine to run modes on (no Mode class, no proc API)"); bad++; }
    load_modes();
    for (int i = 0; i < nwsw; i++)
        if (!wsw[i].obj) bad++;
    unsigned want = 0; int score = 0, ticked = 0;
    for (int i = 0; i < npm; i++) {
        want |= pms[i].start_on;
        if (pms[i].start_score > 0) score = 1;
        if (pms[i].start_on || pms[i].after[1] || pms[i].start_score > 0 || pms[i].ncombo >= 2) ticked = 1;
    }
    for (int e = 0; e < NEVENTS; e++)
        if ((want & (1u << e)) && !hook_list(EVENTS[e].hook)) { lg("SELFTEST start_on %s: no %s list", EVENTS[e].word, EVENTS[e].hook); bad++; }
    if (ticked && !hook_list("HookLampRender_") && !hook_list("HookUpdate_") && !hook_list("HookSwitchDispatchStart_")) {
        lg("SELFTEST no tick hook list: a raised start could never be done"); bad++;
    }
    if (score && (!sym("_Z22score_get_player_scorei") || !sym("_Z23game_flow_get_player_upv"))) {
        lg("SELFTEST start_score: no score_get_player_score / game_flow_get_player_up"); bad++;
    }
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        for (int s2 = 0; s2 < 4; s2++)
            if (*m->snd_names[s2] && !m->own_snd[s2] && !(s2 == 0 ? m->snd_start : s2 == 1 ? m->snd_shot : s2 == 2 ? m->snd_end : m->snd_complete)) bad++;
        /* own media: the files are there; the engine pieces that play them are */
        const char *files[8] = { m->own_snd[0] ? m->snd_names[0] : "", m->own_snd[1] ? m->snd_names[1] : "",
                                 m->own_snd[2] ? m->snd_names[2] : "", m->own_snd[3] ? m->snd_names[3] : "",
                                 m->music_file, m->pic_file, m->vid_file, m->vend_file };
        if (!strncmp(m->music_file, "se_", 3)) {      /* the game's own music (PAD-1948): a sound, not a file */
            files[4] = "";
            if (!sym(m->music_file)) { lg("SELFTEST %s: music %s is not a sound of this game", m->file, m->music_file); bad++; }
        }
        for (int k = 0; k < m->nown; k++) {
            char path[700];
            snprintf(path, sizeof path, "%s/%s", moddir, m->own[k].name);
            if (access(path, R_OK)) { lg("SELFTEST %s: no file %s", m->file, path); bad++; }
        }
        for (int k = 0; k < m->nby; k++) {            /* PAD-2492 */
            char path[700];
            snprintf(path, sizeof path, "%s/%s", moddir, m->by[k].name);
            if (m->by[k].own ? access(path, R_OK) != 0 : !sym(m->by[k].name)) { lg("SELFTEST %s: sound_by_mode: no %s", m->file, m->by[k].own ? path : m->by[k].name); bad++; }
        }
        for (int f = 0; f < 8; f++) {
            if (!*files[f]) continue;
            char path[700];
            snprintf(path, sizeof path, "%s%s%s", *files[f] == '/' ? "" : moddir, *files[f] == '/' ? "" : "/", files[f]);
            if (access(path, R_OK)) { lg("SELFTEST %s: no file %s", m->file, path); bad++; }
        }
        const char *media[] = { "_ZN11SoundEffect23create_sample_instancesEPKc", "_ZN11SoundEffect9is_loadedEv",
                                "_ZN11SoundEffect7do_playEb", "al_load_sample", "al_create_sample_instance",
                                "_ZN6UpdateI14UpdateBGMusic_PPFvvEE4listE", "_Z12update_musicv", "al_load_bitmap",
                                "al_draw_scaled_bitmap", "al_lock_bitmap", "avformat_open_input", "avcodec_receive_frame" };
        int uses = m->own_snd[0] | m->own_snd[1] | m->own_snd[2] | m->own_snd[3] | *m->music_file | *m->pic_file | *m->vid_file | *m->vend_file | m->nby;
        for (unsigned k = 0; uses && k < sizeof media / sizeof *media; k++)
            if (!sym(media[k])) { lg("SELFTEST %s: own media needs %s, missing", m->file, media[k]); bad++; }
    }
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if ((m->mb_balls || m->ball_save || m->nadd) && !(sym("_Z26mb_request_balls_into_playii") && sym("_Z22mb_add_balls_into_playii"))) {
            lg("SELFTEST %s: balls asked for, but no ball saver exported", m->file); bad++;
        }
        if ((m->coil_start >= 0 || m->coil_shot >= 0 || m->coil_complete >= 0 || m->coil_hold >= 0)
            && !(sym("_ZN4Coil10coil_pulseEj") && sym("_ZN4Coil9coil_dutyEjjh") && sym("_ZN4Coil8coil_offEv") && sym("coil_table"))) {
            lg("SELFTEST %s: coils named, but no Coil API exported", m->file); bad++;
        }
    }
    /* .stock files: the game's objects are not built yet (this runs before
     * main), so a mode is checked by name: its global or its class's vtable */
    for (int i = 0; i < nst; i++) {
        char n[200]; snprintf(n, sizeof n, "_ZTV%zu%s", strlen(sts[i].mode), sts[i].mode);
        if (!sym(sts[i].mode) && !sym(n)) { lg("SELFTEST %s: no mode called %s", sts[i].file, sts[i].mode); bad++; }
    }
    for (int i = 0; i < npm; i++) {   /* PAD-1512 */
        if (*pms[i].gtype && !(sym("_Z28jjpe_is_left_flipper_pressedv") && sym("_Z29jjpe_is_right_flipper_pressedv"))) {
            lg("SELFTEST %s: game_type, but no jjpe_is_left/right_flipper_pressed", pms[i].file); bad++;
        }
        if (pms[i].nall && !hook_list("HookGameStart_")) { lg("SELFTEST %s: start_all needs HookGameStart_", pms[i].file); bad++; }
        for (int k = 0; k < pms[i].nprog; k++)
            for (int u = 0; u < 2; u++) {
                const char *f = u ? pms[i].prog[k].unlit : pms[i].prog[k].lit;
                char path[700];
                snprintf(path, sizeof path, "%s/%s", moddir, f);
                if (*f && access(path, R_OK)) { lg("SELFTEST %s: no file %s", pms[i].file, path); bad++; }
            }
    }
    lg("SELFTEST %s: pid %d, GAMENAME %s, %d mode(s), %d changed game mode(s), %d shot switch(es), %d problem(s)",
       bad ? "FAIL" : "PASS", getpid(), getenv("GAMENAME") ? getenv("GAMENAME") : "?", npm, nst, nwsw, bad);
    fprintf(stderr, "jjpmodes selftest: %s (%d mode(s), %d problem(s))\n", bad ? "FAIL" : "PASS", npm, bad);
    _exit(bad ? 3 : 0);
}

/* A crash while a mode of ours is loaded leaves its trace in our log before
 * the game dies as it would have (the handler resets itself and re-raises):
 * a machine's log then says where, not just that the game restarted. */
static struct sigaction game_sa[32];      /* the game's own handlers (its trace-F writer), chained to */
/* PAD-2820: after a jump to a bad address the trace itself faults (the unwinder reads the code at that address), and a
 * fault in here ended the game with nothing written: 381 crashes on a Hobbit, a count of 0.  So the record is
 * written first, and a fault while tracing comes back here (crash_back), where the stack is read for callers instead. */
static sigjmp_buf crash_back;
static volatile int crash_tracing;
static pthread_t crash_thread;
static void crash_frame(int i, void *a)
{
    Dl_info di;
    if (dladdr(a, &di) && di.dli_fname)
        lg("  #%d %p %s(%s+%#lx)", i, a, strrchr(di.dli_fname, '/') ? strrchr(di.dli_fname, '/') + 1 : di.dli_fname,
           di.dli_sname ? di.dli_sname : "?", (unsigned long)((char *)a - (char *)(di.dli_saddr ? di.dli_saddr : di.dli_fbase)));
    else lg("  #%d %p", i, a);
}
static void crash_guard(int on)                  /* a fault here reaches on_crash (the signal is held while its handler runs) */
{
    sigset_t s; sigemptyset(&s); sigaddset(&s, SIGSEGV); sigaddset(&s, SIGBUS);
    crash_tracing = on;
    pthread_sigmask(on ? SIG_UNBLOCK : SIG_BLOCK, &s, NULL);
}
static void crash_trace(void *uc)
{
    static void *fr[32];
    crash_thread = pthread_self();
    if (!sigsetjmp(crash_back, 1)) {
        crash_guard(1);
        int n = backtrace(fr, 32);
        crash_guard(0);
        for (int i = 0; i < n; i++) crash_frame(i, fr[i]);
        return;
    }
    if (!uc || sigsetjmp(crash_back, 1)) { lg("  no trace: the stack cannot be read"); return; }
    void **sp = (void **)((ucontext_t *)uc)->uc_mcontext.gregs[REG_RSP];
    static int k;                                /* static, as fr: what a jump back leaves of a local is not sure */
    k = 0;
    crash_guard(1);
    for (int i = 0; i < 256 && k < 16; i++) { Dl_info di; void *a = sp[i]; if (dladdr(a, &di) && di.dli_sname) fr[k++] = a; }
    crash_guard(0);
    lg("  the trace failed; names found on the stack, the nearest first (the first is most likely who called):");
    for (int i = 0; i < k; i++) crash_frame(i, fr[i]);
}
static void on_crash(int sig, siginfo_t *si, void *uc)
{
    if (crash_tracing && pthread_equal(crash_thread, pthread_self())) { crash_tracing = 0; siglongjmp(crash_back, 1); }
    void *rip = uc ? (void *)((ucontext_t *)uc)->uc_mcontext.gregs[REG_RIP] : NULL;
    Dl_info ri; const char *rn = rip && dladdr(rip, &ri) && ri.dli_sname ? ri.dli_sname : "?";
    lg("CRASH signal %d at %p, pc %p (%s+%#lx)", sig, si ? si->si_addr : NULL, rip, rn,
       rip && ri.dli_saddr ? (unsigned long)((char *)rip - (char *)ri.dli_saddr) : 0UL);
    hl_crash(sig, si, rip, rn, rip && ri.dli_saddr ? (unsigned long)((char *)rip - (char *)ri.dli_saddr) : 0UL);   /* PAD-1796 */
    crash_trace(uc);
    struct sigaction *g = sig < 32 ? &game_sa[sig] : NULL;
    if (g && (g->sa_flags & SA_SIGINFO) && g->sa_sigaction) { g->sa_sigaction(sig, si, uc); hl_went_on(sig); return; }
    if (g && g->sa_handler != SIG_DFL && g->sa_handler != SIG_IGN && g->sa_handler) { g->sa_handler(sig); hl_went_on(sig); return; }
    signal(sig, SIG_DFL);
    raise(sig);
}
static const int crash_sigs[] = { SIGSEGV, SIGBUS, SIGILL, SIGFPE, SIGABRT };
static void hook_crashes(int chain)
{
    struct sigaction sa; memset(&sa, 0, sizeof sa);
    sa.sa_sigaction = on_crash; sa.sa_flags = SA_SIGINFO | (chain ? 0 : SA_RESETHAND);
    for (unsigned i = 0; i < sizeof crash_sigs / sizeof *crash_sigs; i++) {
        struct sigaction old;
        sigaction(crash_sigs[i], &sa, &old);
        if (chain && old.sa_sigaction != on_crash) game_sa[crash_sigs[i]] = old;
    }
}

/* PAD-1796: the game sets its own crash handlers as it starts.  With modes the installer
 * chains ours in front (hook_crashes(1)); without, the health thread does, from here. */
static void crashes_guard(void)
{
    struct sigaction cur;
    if (sigaction(SIGSEGV, NULL, &cur) == 0 && cur.sa_sigaction != on_crash) {
        hook_crashes(1);
        lg("health: our crash handler is back in front of the game's");
    }
}

/* PAD-1985: which model the game comes up as.  A JJP game asks its Sentinel key
 * (dongle_get_game_model: 1 Standard, 2 Limited, 3 Collector's Edition) and
 * fits that model's lights: on an LE, Godfather's 226 cabinet border LEDs and its
 * topper strip are "Not Used".  JJP_MODEL = se | le | ce (or 1-3) answers for the
 * key.  The function is still the envelope's 5-byte call into its decryptor at
 * this point (nothing has called it yet), so writing "mov eax, N; ret" over it
 * means the decryptor never runs for it and every caller gets N. */
static int model_of(const char *v)
{
    if (!v || !*v) return 0;
    if (!strcasecmp(v, "se") || !strcasecmp(v, "standard") || !strcmp(v, "1")) return 1;
    if (!strcasecmp(v, "le") || !strcasecmp(v, "limited") || !strcmp(v, "2")) return 2;
    if (!strcasecmp(v, "ce") || !strcasecmp(v, "collectors") || !strcmp(v, "3")) return 3;
    return -1;
}

static void model_override(void)
{
    const char *v = getenv("JJP_MODEL");
    int m = model_of(v);
    if (!m) return;
    static const char *names[] = { "", "Standard", "Limited", "Collector's" };
    if (m < 0) { lg("JJP_MODEL=%s is not se, le or ce; the game takes its model from the key", v); return; }
    unsigned char *f = sym("_Z21dongle_get_game_modelv");
    if (!f) { lg("JJP_MODEL=%s: this game has no dongle_get_game_model; it takes its model from the key", v); return; }
    unsigned char stub[6] = { 0xb8, (unsigned char)m, 0, 0, 0, 0xc3 };      /* mov eax, m; ret */
    uintptr_t page = (uintptr_t)f & ~(uintptr_t)4095;
    size_t span = ((uintptr_t)f + sizeof stub > page + 4096) ? 8192 : 4096;
    int prot = page_prot((uintptr_t)f);
    if (!(prot & PROT_WRITE) && mprotect((void *)page, span, PROT_READ | PROT_WRITE | PROT_EXEC)) {
        lg("JJP_MODEL=%s: could not write the game's code; it takes its model from the key", v);
        return;
    }
    memcpy(f, stub, sizeof stub);
    __builtin___clear_cache((char *)f, (char *)f + sizeof stub);
    if (!(prot & PROT_WRITE)) mprotect((void *)page, span, prot ? prot : PROT_READ | PROT_EXEC);
    lg("model: %s Edition (JJP_MODEL=%s), whatever the key says", names[m], v);
}

/* PAD-2140: default settings and high-score names baked by PAD's Defaults tab.
 * <moddir>/pad_defaults.seed is text: "game <GAMENAME>", then one
 * "<path under the game's folder> <hex bytes>" line per file (vf/adj/<name>,
 * vf/misc/high_scores4, ...).  Each file is written only when the game has
 * none yet, so a fresh machine starts from these values and a machine with
 * its own saved settings keeps them.  Runs before the game reads anything. */
static int seed_mkdirs(char *p)
{
    for (char *s = p + 1; *s; s++) {
        if (*s != '/') continue;
        *s = 0; int r = mkdir(p, 0755); *s = '/';
        if (r && errno != EEXIST) return -1;
    }
    return 0;
}
static int seed_hex(int c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1; }
static void seed_defaults(void)
{
    char path[600]; snprintf(path, sizeof path, "%s/pad_defaults.seed", moddir);
    FILE *f = fopen(path, "r");
    if (!f) return;
    const char *gn = getenv("GAMENAME"), *jd = getenv("JJPEDIR");
    if (!jd || !*jd) jd = "/jjpe/gen1";
    char *line = NULL; size_t cap = 0; ssize_t n;
    int wrote = 0, kept = 0, bad = 0, ok_game = 0;
    while ((n = getline(&line, &cap, f)) > 0) {
        while (n && (line[n - 1] == '\n' || line[n - 1] == '\r' || line[n - 1] == ' ')) line[--n] = 0;
        if (!n || line[0] == '#') continue;
        if (!strncmp(line, "game ", 5)) {
            ok_game = gn && *gn && !strcmp(line + 5, gn);
            if (!ok_game) { lg("defaults: %s is for %s; this game is %s - not seeding", path, line + 5, gn ? gn : "?"); break; }
            continue;
        }
        char *sp = strchr(line, ' ');
        if (!ok_game || !sp || line[0] == '/' || strstr(line, "..")) { bad++; continue; }
        *sp = 0; const char *hx = sp + 1; size_t hl = strlen(hx);
        if (hl % 2) { bad++; continue; }
        char dst[800]; snprintf(dst, sizeof dst, "%s/%s/%s", jd, gn, line);
        struct stat st;
        if (stat(dst, &st) == 0) { kept++; continue; }
        unsigned char *buf = malloc(hl / 2 + 1); size_t bl = 0; int okh = buf != NULL;
        for (size_t i = 0; okh && i < hl; i += 2) {
            int a = seed_hex(hx[i]), b = seed_hex(hx[i + 1]);
            if (a < 0 || b < 0) okh = 0; else buf[bl++] = (unsigned char)(a << 4 | b);
        }
        FILE *o = NULL;
        if (okh && seed_mkdirs(dst) == 0) o = fopen(dst, "wbx");
        if (o && fwrite(buf, 1, bl, o) == bl && fclose(o) == 0) wrote++;
        else { if (o) fclose(o); bad++; lg("defaults: could not write %s", dst); }
        free(buf);
    }
    free(line); fclose(f);
    if (ok_game) lg("defaults: %d file(s) seeded, %d kept (the game's own), %d bad line(s)", wrote, kept, bad);
}
/* PAD-2140: on the emulator, keep what a boot shows of the title's factory settings in
 * <game>/pad_factory for PAD's Default Settings tab: the adj_info.json the game writes every boot
 * (each setting's name, default and range), its name and version, and the high-score files the
 * game made itself this boot (missing at load and not seeded - so the stock names and scores). */
static char fs_game[700];
static char fs_had[96][80];
static int fs_nhad = -1;
static int fs_score_name(const char *n) { return !strncmp(n, "high_scores", 11) || strstr(n, "champ") != NULL; }
static int fs_had_it(const char *n) { for (int i = 0; i < fs_nhad; i++) if (!strcmp(fs_had[i], n)) return 1; return 0; }
static int fs_copy(const char *src, const char *dst)
{
    char tmp[900]; snprintf(tmp, sizeof tmp, "%s.tmp", dst);
    if (seed_mkdirs(tmp)) return -1;
    FILE *i = fopen(src, "rb"); if (!i) return -1;
    FILE *o = fopen(tmp, "wb"); if (!o) { fclose(i); return -1; }
    char b[8192]; size_t k; int ok = 1;
    while ((k = fread(b, 1, sizeof b, i)) > 0) if (fwrite(b, 1, k, o) != k) { ok = 0; break; }
    fclose(i); if (fclose(o)) ok = 0;
    if (!ok || rename(tmp, dst)) { unlink(tmp); return -1; }
    return 0;
}
static void fs_list_misc(void)
{
    char d[800]; snprintf(d, sizeof d, "%s/vf/misc", fs_game);
    fs_nhad = 0;
    DIR *dir = opendir(d); if (!dir) return;
    struct dirent *e;
    while ((e = readdir(dir)) && fs_nhad < 96)
        if (fs_score_name(e->d_name) && strlen(e->d_name) < 80) snprintf(fs_had[fs_nhad++], 80, "%s", e->d_name);
    closedir(dir);
}
static void *factory_snapshot(void *arg)
{
    time_t t0 = (time_t)(intptr_t)arg;
    char p[900], q[900]; struct stat st;
    snprintf(p, sizeof p, "%s/vf/info/adj_info.json", fs_game);
    int w = 0;
    while (w < 300 && !(stat(p, &st) == 0 && st.st_mtime >= t0)) { sleep(2); w += 2; }
    if (w >= 300) return NULL;
    sleep(20);                         /* the score files come with the first attract */
    snprintf(q, sizeof q, "%s/pad_factory/adj_info.json", fs_game);
    if (fs_copy(p, q)) { lg("defaults: could not keep %s", p); return NULL; }
    char ver[64] = "";
    snprintf(p, sizeof p, "%s/vf/info/game_info.json", fs_game);
    FILE *f = fopen(p, "r");
    if (f) {                           /* only the version: the file also names the key */
        char buf[4096]; size_t k = fread(buf, 1, sizeof buf - 1, f); buf[k] = 0; fclose(f);
        char *v = strstr(buf, "\"software_version\"");
        if (v && (v = strchr(v + 18, '"'))) { v++; int j = 0; while (*v && *v != '"' && j < 63) { char c = *v++; if (isalnum((unsigned char)c) || c == '.' || c == '-' || c == '_') ver[j++] = c; } ver[j] = 0; }
    }
    const char *gn = getenv("GAMENAME");
    snprintf(q, sizeof q, "%s/pad_factory/info.json", fs_game);
    if ((f = fopen(q, "w"))) { fprintf(f, "{\"game\": \"%s\", \"version\": \"%s\"}\n", gn ? gn : "", ver); fclose(f); }
    int kept = 0;
    snprintf(p, sizeof p, "%s/vf/misc", fs_game);
    DIR *dir = opendir(p);
    struct dirent *e;
    while (dir && (e = readdir(dir))) {
        if (!fs_score_name(e->d_name) || fs_had_it(e->d_name) || strstr(e->d_name, ".tmp")) continue;
        char s2[900]; snprintf(s2, sizeof s2, "%s/%s", p, e->d_name);
        if (stat(s2, &st) || !S_ISREG(st.st_mode) || st.st_size > (1 << 20)) continue;
        snprintf(q, sizeof q, "%s/pad_factory/misc/%s", fs_game, e->d_name);
        if (fs_copy(s2, q) == 0) kept++;
    }
    if (dir) closedir(dir);
    lg("defaults: kept this boot's settings list and %d fresh score file(s) in %s/pad_factory", kept, fs_game);
    return NULL;
}
static void factory_snapshot_start(void)
{
    const char *gn = getenv("GAMENAME"), *jd = getenv("JJPEDIR");
    if (!getenv("PAD_JJP_EMU") || !gn || !*gn || strchr(gn, '/')) return;
    if (!jd || !*jd) jd = "/jjpe/gen1";
    snprintf(fs_game, sizeof fs_game, "%s/%s", jd, gn);
    fs_list_misc();
    pthread_t t;
    if (pthread_create(&t, NULL, factory_snapshot, (void *)(intptr_t)(time(NULL) - 1)) == 0) pthread_detach(t);
}

#include "jjp_buttons.c"               /* PAD-2373: remote buttons */

__attribute__((constructor)) static void jjpmodes_init(void)
{
    /* LD_PRELOAD rides into every child the game starts (its shell scripts,
     * aplay, ...).  Only the game exports the engine; stay silent elsewhere. */
    if (!dlsym(RTLD_DEFAULT, "_Z14jjpe_state_getv")) return;
    model_override();
    cc_early();                        /* PAD-2019: CUSTOM CODE in SETTINGS, the shooter-lane pause */
    const char *d = getenv("JJP_MODS_DIR");
    if (d && *d) snprintf(moddir, sizeof moddir, "%s", d);
    else {
        Dl_info di;
        if (dladdr((void *)jjpmodes_init, &di) && di.dli_fname) {
            snprintf(moddir, sizeof moddir, "%s", di.dli_fname);
            char *s = strrchr(moddir, '/');
            if (s) snprintf(s, sizeof moddir - (size_t)(s - moddir), "/modes");
        }
    }
    lg("loaded into pid %d", getpid());
    if (cc_patched) qh_early(moddir);  /* PAD-2488: the knocker and shaker, before any thread uses them */
    cap_early(moddir);                 /* PAD-2489: captions.cfg, as early */
    ps_load(moddir);                   /* PAD-2134: sounds.cfg, before the game loads its sounds */
    gf_load();                         /* PAD-2497: gamefiles.cfg */
    th_load();                         /* PAD-2497: themes.cfg, before the game loads its pictures */
    seed_defaults();                   /* PAD-2140: before the game reads vf/ */
    th_calendar();                     /* PAD-2577: the day's theme, before the game reads its rows and its pictures */
    factory_snapshot_start();          /* PAD-2140: the emulator keeps a fresh boot's own files */
    read_version_line();
    hook_crashes(0);
    if (getenv("JJP_MODS_SELFTEST")) selftest();
    pthread_t t;
    if (pthread_create(&t, NULL, installer, NULL) == 0) pthread_detach(t);
    if (cc_patched && pthread_create(&t, NULL, cc_thread, NULL) == 0) pthread_detach(t);
    btn_start();                       /* PAD-2373: remote buttons, with or without modes */
    /* PAD-1805: the input trace runs with or without modes */
    if (pthread_create(&t, NULL, tr_thread, NULL) == 0) pthread_detach(t);
}
