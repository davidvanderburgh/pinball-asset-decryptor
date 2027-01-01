/* jjp_mode.h - the C++ API of a JJP custom mode (PAD-1384).
 *
 * A mode is a <name>.mode file (its settings: name, start, scoring shots,
 * seconds, sounds, lamps, screen - the Modes tab's form) and, for a mode with
 * rules of its own, `code = <name>`: <name>.cpp, built to <name>.so beside it
 * (build_code.sh), which the runtime (jjpmodes.so, already inside the game)
 * loads and calls at the moments below.  The Blocks editor writes this same
 * C++ from its blocks.
 *
 *   #include "jjp_mode.h"
 *   static int jackpots;
 *   static void start() { jackpots = 0; jm_title("SUPER JACKPOTS"); }
 *   static int shot(const char *sw) {
 *       if (jm_is(sw, "switch_target_tv")) { jm_score(5000000); jackpots++; return JM_TAKEN; }
 *       return JM_GO_ON;
 *   }
 *   JM_REGISTER({ .api = JM_API, .start = start, .shot = shot });
 *
 * Rules (the game's own proc thread runs every call):
 *   - never block, never sleep, no threads: a call returns at once;
 *   - no C++ standard library (no new/delete, std::, exceptions, RTTI): the
 *     game's machine has its own, and a mode carries none of it.  Classes,
 *     templates, lambdas, constexpr and statics are all fine; keep state in
 *     statics;
 *   - names (switches, lamps, sounds, coils) are the game's own, as in the
 *     form, written as string literals ("switch_target_tv"): the runtime
 *     finds the switches and coils a mode's code uses by its literals, and the
 *     Modes tab's Check reads them against the game.
 *
 * Every jm_* call acts on the mode whose callback is running; called at any
 * other time it does nothing (logged).  Everything is logged to
 * /jjpe/temp/jjpmodes.log with the mode's name.
 */
#ifndef JJP_MODE_H
#define JJP_MODE_H

#include <stdio.h>     /* snprintf - plain C library calls a mode may make (build_code.sh lists them) */
#include <string.h>

#define JM_API 23       /* 23 (PAD-2748): jm_drop_state; 22 (PAD-2789): jm_drop_moving; 21 (PAD-2743): jm_ball_saver, jm_ball_saver_stop, jm_ball_saver_left, jm_ball_save_on, jm_ball_saves; 20 (PAD-2691): jm_drop; 19 (PAD-2369): jm_show, jm_game_show, jm_gauge, jm_progress; 18 (PAD-2240): jm_start_mode, jm_end_mode; 17 (PAD-2133): jm_saved_get, jm_saved_put, jm_saved_stamp; 16 (PAD-2137): jm_online_add, jm_online_count, jm_online; 15 (PAD-2042): place_of, place, jm_place_pass; 14 (PAD-2040): always, ball, button, jm_can_start, jm_flippers, jm_buttons, jm_music, jm_now; 13 (PAD-2029): 16 text lines (0-15), was 8; 12 (PAD-2019): settings, jm_setting; 11 (PAD-2012): jm_weapon_mult, jm_score_weapon; 10 (PAD-2010): jm_balls; 9 (PAD-1987): jm_hud; 8 (PAD-1982): jm_music_duck; 7 (PAD-1973): jm_lamp_fade, jm_lamp_fitted, jm_tick_rate, jm_strip...; 6 (PAD-1971): jm_game_sounds, jm_hold_ball; 5 (PAD-1948): the stage (jm_layer..., jm_text..., jm_panel, jm_linger); 4 (PAD-1948): jm_video, jm_picture; 3 (PAD-1674): jm_video_*; 2 (PAD-1512): game_mode, jm_player, jm_played, jm_all_played; a library built for an older one still loads */
#define JM_GO_ON 0      /* shot(): the form's own handling goes on (points, sounds, completion) */
#define JM_TAKEN 1      /* shot(): this hit is the code's alone - the form scores nothing for it */

#ifdef __cplusplus
extern "C" {
#endif

/* The moments a mode is called at.  Leave out any it does not need (C++20
 * designated initializers, in this order). */
struct jm_mode {
    int api;                              /* JM_API */
    void (*start)(void);                  /* it has just started (its form's start sound, multiball... done) */
    int (*shot)(const char *sw);          /* any switch hit while it runs: JM_TAKEN or JM_GO_ON */
    void (*scored)(const char *sw);       /* after the form scored one of its scoring shots */
    void (*tick)(void);                   /* ten times a second while it runs (not while paused); jm_tick_rate changes it */
    void (*end)(const char *why);         /* it is over: "time", "completion", "its code", "ball end"... */
    void (*idle)(const char *sw);         /* any switch hit in a game while it is NOT running: jm_start() starts it */
    /* API 2 (PAD-1512): one of the GAME's modes or multiballs started (1) or ended (0), with a ball
     * in play, whether this mode runs or not.  name is its global ("boxing_mode"), cls its class
     * ("BoxingMode"; on The Wizard of Oz both are its mode proc's name).  jm_start() starts this mode. */
    void (*game_mode)(const char *name, const char *cls, int started);
    /* API 12 (PAD-2019): the mode's own rows under CUSTOM CODE in the game's SETTINGS menu, NULL-ended,
     * each as a .mode file's `setting =` line: "key | Label | values | default | help", e.g.
     *   static const char *const rows[] = { "shots | Shots to Finish | 3-8 | 5 | Shots it takes to finish the mode.", 0 };
     *   JM_REGISTER({ .api = JM_API, .start = start, .settings = rows });
     * The operator's choice is kept on the machine; jm_setting reads it. */
    const char *const *settings;
    /* API 14 (PAD-2040): the Blocks editor's whole catalogue.  A library built for 13 or less has none of these. */
    void (*always)(void);                 /* ten times a second (as the frames allow) while a ball is in play, whether
                                             this mode runs or not: timers, combos, a lit start's lamp */
    void (*ball)(const char *what);       /* "game": a new game is on; "drain": a ball drained (the last one too);
                                             "end": the ball is over (before it ends the mode); whether it runs or not */
    void (*button)(const char *which);    /* while it holds the buttons (jm_buttons): "left", "right" (a flipper
                                             button pressed) or "action" (the Action button: the game never sees it) */
    /* API 15 (PAD-2042): in the place of the game's own modes.  place_of names them, " name name " (each a global
     * or a class, as game_mode() gets them).  When the game is about to start one of them in a game, its start is
     * held off and place() runs (whether this mode runs or not): jm_start() there starts this mode in its place
     * at once, and jm_place_pass() lets the game's mode run after all (now, or when this mode ends if place()
     * started it, unless the ball ended first). */
    const char *place_of;
    void (*place)(const char *name, const char *cls);
};

/* -- points and time -------------------------------------------------------- */
void jm_score(long long points);        /* through the game's own scoring; adds to the mode total */
long long jm_total(void);               /* the mode total of this run */
int jm_hits(void);                      /* the form's scoring shots made this run */
int jm_switch_hits(const char *sw);     /* hits of one switch this run (taken or not) */
int jm_seconds_left(void);
void jm_set_seconds(int seconds);       /* the clock to this (1 or more) */
void jm_add_seconds(int seconds);       /* more time (negative: less, never under 1) */
long jm_ms(void);                       /* ms since it started */
/* -- the mode ---------------------------------------------------------------- */
long long jm_setting(const char *key); /* one of its rows under CUSTOM CODE (API 12): a number row's number, else the value's place (0 = the first) */
void jm_end(void);                      /* end it now ("its code") */
void jm_start(void);                    /* from idle(): start it at the next free moment, as a start rule does */
int jm_running(void);
void jm_start_mode(const char *mode);   /* API 18: another of your modes, by its file name without .mode, at its next free moment */
void jm_end_mode(const char *mode);     /* API 18: end another of your modes now, if it is running */
void jm_place_pass(void);               /* from place() (API 15): the game's mode runs after all */
void jm_title(const char *text);        /* the panel's title this run (empty: the form's title) */
/* -- the game's things, by its own names ------------------------------------- */
int jm_sound(const char *name);         /* a game sound (se_...); 0 = no such sound */
int jm_lamp(const char *name, unsigned rgb, int flashes_a_second);   /* lp_/ls_ in the mode's own lamp layer */
void jm_lamp_off(const char *name);     /* back to the game */
int jm_coil(const char *name, int ms);  /* pulse a coil the form may fire (0 ms = its own pulse) */
/* API 20 (PAD-2691): stand drop targets up (1) or knock them down (0) with this coil.  switches: the ones made while they are
 * down, spaces between ("": fire once).  Already there: left alone; not there a second later: tried again, 3 times in all. */
int jm_drop(int up, const char *coil, const char *switches);
/* API 22 (PAD-2789): 1 while a jm_drop(0, ...) is knocking the target of this switch down: a hit on it is not a ball's */
int jm_drop_moving(const char *sw);
/* API 23 (PAD-2748): are the drop targets on these switches (spaces between) up, partly down or down right now, whoever moved
 * them.  -1: this game has no switch of one of the names, so it is none of the three. */
#define JM_DROP_UP 0
#define JM_DROP_SOME 1
#define JM_DROP_DOWN 2
int jm_drop_state(const char *switches);
int jm_multiball(int balls, int ball_save_seconds);
int jm_ball_save(int seconds);
/* A ball save with all its parts (API 20, PAD-2743).  It goes on after the mode ends, unless it is stopped, and ends
 * with the ball.  It never cuts short a save the game itself is giving.
 *   seconds     1-120, with the insert lit
 *   grace_ms    a ball that drains this long after the light went out is still given back
 *   flash_ms    the insert flashes for this much of the end
 *   max_saves   this many balls given back end it (0: no limit)
 *   manual      1: the player launches a saved ball; 0: the game does
 *   keep        1: while one is running, that one goes on as it is; 0: it starts again with these
 *   insert      the lamp (lp_/ls_); NULL or "": the game's own shoot again; "none": no light
 *   rgb         its colour (0: white)
 * jm_ball_saver_stop ends it as running out does: its flash, then its grace.
 * jm_ball_saver_left: milliseconds of light left.  jm_ball_save_on: a ball that drains now is given back, by any save.
 * jm_ball_saves: the balls given back since power up, by any save. */
struct jm_ball_saver { int seconds, grace_ms, flash_ms, max_saves, manual, keep; const char *insert; unsigned rgb; };
int jm_ball_saver(const struct jm_ball_saver *s);
int jm_ball_saver_stop(void);
int jm_ball_saver_left(void);
int jm_ball_save_on(void);
unsigned jm_ball_saves(void);
int jm_balls(void);                     /* the balls in play now, 1-6 (0: no game).  Since API 10 (PAD-2010). */
float jm_weapon_mult(void);             /* the game's weapon multiplier now (Godfather 1x-10x; 1.0: none).  API 11 (PAD-2012). */
long long jm_score_weapon(long long pts); /* score pts times the game's weapon multiplier; returns what it paid.  API 11. */
/* -- a clean choreography (API 6, PAD-1971) ------------------------------------ */
void jm_game_sounds(const char *which); /* the game's own sounds heard from now on: "all", "none", or the channels heard
                                           ("fx", "speech", "fanfare": "fx" = effects only); "" = the form's game_sounds.
                                           Its own sounds and music always play.  Its end puts the game's back. */
int jm_hold_ball(int on);               /* 1: no ball moves (every kick the game asks for waits, the launch button does
                                           nothing, the ball search waits); 0: the ball goes on.  hold_ball = yes holds it
                                           from the start; its end lets go.  Serve a code multiball after letting go. */
/* -- light shows (API 7, PAD-1973) ---------------------------------------------
 * The runtime puts the mode's lamps about 125 times a second, so fades and
 * strip effects run smoothly on their own: the code only says what to show
 * next.  Up to 512 lamps of its own, and 16 strips of up to 160 lamps. */
int jm_lamp_fade(const char *name, unsigned rgb, int ms);   /* from the colour it shows now to rgb over ms (0x000000: fade out) */
int jm_lamp_fitted(const char *name);   /* 1: the lamp is on this machine.  0: no such lamp, or not on this model
                                           (Godfather's Collector's Edition topper on a Limited Edition) */
int jm_tick_rate(int per_second);       /* tick() this many times a second, 1 to 60 (10 at each start); returns the rate set */
#define JM_FX_DARK    0   /* every lamp off (the strip keeps them from the game) */
#define JM_FX_FILL    1   /* every lamp rgb, faded from what it showed over ms */
#define JM_FX_CHASE   2   /* size lamps of rgb, tail fading to rgb2, run first to last once every ms */
#define JM_FX_WAVE    3   /* a smooth wave between rgb and rgb2, size lamps long, rolls one length every ms */
#define JM_FX_RISE    4   /* rgb fills from the first lamp to the last over ms, then stays (the rest rgb2) */
#define JM_FX_DRAIN   5   /* lit rgb, goes out to rgb2 from the last lamp to the first over ms */
#define JM_FX_BREATHE 6   /* the whole strip glows from rgb2 to rgb and back once every ms */
#define JM_FX_SPARKLE 7   /* lamps of rgb flash rgb2 at random, about size at a time, each fading over ms */
#define JM_FX_BANDS   8   /* blocks of size lamps, rgb and rgb2 by turns, slide one pair of blocks every ms */
int jm_strip(int strip, const char *pattern, int first, int last);   /* strip 0-15: "lp_l_rail_%02d", 1, 62 (or a single lamp
                                           or group name); last < first runs it backwards.  Lamps not on this machine are
                                           left out.  Returns how many it has (0: none here - light something else) */
int jm_strip_add(int strip, const char *name);   /* one more lamp at its end (1: added) */
void jm_strip_fx(int strip, int fx, unsigned rgb, unsigned rgb2, int ms, int size);   /* its effect from now on, faded in */
void jm_strip_off(int strip);           /* its lamps back to the game */
/* API 19 (PAD-2369): a light show drawn over the whole playfield by where each lamp sits, Spike 2's patterns.  Its steps
 * play in order, `repeat` times (0: until the mode ends); a new show takes the old one's place.  The mode's own lamps
 * and strips stay on top of it.  1: it plays. */
enum { JM_SHOW_BURST, JM_SHOW_IMPLODE, JM_SHOW_SWEEP_UP, JM_SHOW_SWEEP_DOWN, JM_SHOW_SWEEP_LR, JM_SHOW_SWEEP_RL, JM_SHOW_SPIN,
       JM_SHOW_RAINBOW, JM_SHOW_STROBE, JM_SHOW_SPARKLE, JM_SHOW_FIRE, JM_SHOW_PULSE, JM_SHOW_CHASE_RING, JM_SHOW_FADE_OUT,
       JM_SHOW_BOLTS, JM_SHOW_SPIRAL_OUT, JM_SHOW_SPIRAL_IN, JM_SHOW_RIPPLE, JM_SHOW_BOUNCE, JM_SHOW_FADE_IN, JM_SHOW_SOLID };
struct jm_show_step {
    int fx, ms;                         /* JM_SHOW_*, how long (50 ms or more) */
    unsigned rgb, rgb2;                 /* its two colours, 0xRRGGBB */
    int x, y;                           /* where it centres: x 0-300 left to right, y 0-600 backbox end to flippers */
    int rate;                           /* ms: a strobe's flash, a chase's step... */
    int gi;                             /* the general lighting: 0 the game's, 1 dark, 2 flashing at rate */
    int blend;                          /* ms it blends in from the step before */
};
int jm_show(const struct jm_show_step *steps, int n, int repeat);
void jm_game_show(const char *name);    /* one of the game's own light shows, by its function's name ("leff_wonkavator_lock"); it ends by itself */
void jm_gauge(long long level, int of, unsigned rgb);   /* `level` of `of` (1-12) pips lit up the right side; of 0: gone */
void jm_progress(long long value);      /* the panel shows this number in place of the mode's total, until the mode ends */
/* -- the game's own modes, this game (PAD-1512) -------------------------------- */
int jm_player(void);                    /* the player up, 1-8 (0: no game) */
int jm_played(const char *name);        /* the player up has played that game mode or multiball (global or class) this game */
int jm_all_played(void);                /* how many of this mode's start_all modes the player up has played toward its next start */
/* -- API 16 (PAD-2137): online co-op (the Network tab's Online co-op) --------- */
int jm_online_add(const char *name, long long n);   /* add n to that online count, sent with this game's scores (1: added; 0: no feed, no game, or 8 counts already) */
long long jm_online_count(const char *name);        /* that count so far this game */
int jm_online(void);                    /* 1: this machine plays in an online co-op campaign */
/* -- API 17 (PAD-2133): saved progress (kept over games and power cycles) ------ */
long long jm_saved_get(const char *key, int player, long long dflt); /* a saved value: player 1-8, 0 = everyone's; dflt when none */
void jm_saved_put(const char *key, int player, long long v);         /* save it (written ~2 s later); key: letters, digits, _ . : - */
unsigned jm_saved_stamp(void);         /* changes when the operator clears saved progress: read the values again */
/* -- API 14 (PAD-2040) ------------------------------------------------------- */
long jm_now(void);                      /* a clock in ms that runs all game, running or not (timers in always()) */
int jm_can_start(void);                 /* 1: a start now would start it (a game is on, it is not running, nothing in its way) */
int jm_flippers(int on);                /* 0: the flippers go dead while it runs at once; 1: back.        Its end
                                           puts them back.  0 = this game cannot (the log says FLIPPERS LIVE) */
int jm_buttons(int take);               /* 1: while it runs, the flipper buttons and the Action button are its own: each press
                                           comes to button(), and the game sees no Action (no launch) - a menu.  The flippers
                                           still flip.  0: the game's again; its end gives them back.  0 = no buttons to read */
int jm_music(const char *file);         /* its music from now on: one of its music_files ("boss.wav"), "" = its own music
                                           again.  0 = not one of its music_files, or the game's music is not ours here */
/* -- the music under callouts (API 8, PAD-1982) ------------------------------- */
int jm_music_duck(int keep_pct);        /* how much of the music a callout keeps from now on: 0 = the game's own dip
                                           (Godfather drops it to 15% for every fanfare and line), 70 = a light dip,
                                           100 = no dip; -1 = the form's music_duck again.  Its end puts it back. */
/* -- a video mode (API 3, PAD-1674): a mode with `video_mode = <slug>` plays it when it starts and ends when it is
 *    won or lost, end() saying "won" or "lost".  These read its last play, in end() or after it. */
int jm_video_outcome(void);             /* 1 won, 0 lost, -1 not played to its end (yet, or ended from outside: a tilt...) */
long long jm_video_score(void);         /* the video mode's own score of that play */
long long jm_video_paid(void);          /* the pinball points it paid: its score x score_scale, at least its floor */
int jm_video_playing(void);             /* 1 while its play is on the screen */
/* -- its screen (API 4, PAD-1948): another video or picture of the mode folder from now on, in the form's
 *    video_at / picture_at box ("" = none).  The form's own video and picture are what a run starts with only
 *    until the code first changes them: set them in start(). */
void jm_video(const char *file);        /* "phase2.webm" */
void jm_picture(const char *file);      /* "boss.png" */

/* -- the stage (API 5) ---------------------------------------------------------
 * For a mode staged like one of the game's own: clips over clips, titles that
 * fade in, a total that counts up.  12 layers (0-11; 0 is drawn first) each show
 * one video or picture of the mode folder, over the mode's own video and picture.
 * 16 text lines (0-15) are drawn over the layers, in one of the game's fonts.
 * Places are x y w h in percent of the screen; a video or picture keeps its
 * shape and is centred in its place.  A video with transparency (a .webm with
 * alpha) shows what is under it.  All of it leaves the screen when the mode
 * ends, unless end() asks it to stay (jm_linger). */
#define JM_ONCE 0       /* a video plays once, then its layer is empty again */
#define JM_HOLD 1       /* a video plays once and its last frame stays */
#define JM_LOOP 2       /* a video plays round and round */
void jm_layer(int layer, const char *file, int how);          /* "intro.webm" or "crest.png"; "" takes it off; full opacity */
void jm_layer_off(int layer);
void jm_layer_at(int layer, float x, float y, float w, float h);            /* its place, at once (default 0 0 100 100) */
void jm_layer_move(int layer, float x, float y, float w, float h, int ms);  /* glides there over ms */
void jm_layer_fade(int layer, int percent, int ms);            /* its opacity to percent over ms (0 ms: at once) */
int jm_layer_busy(int layer);                                  /* 1 while a JM_ONCE or JM_HOLD video has not reached its end */
void jm_text(int line, const char *text);                      /* "" takes it off */
void jm_text_at(int line, float x, float y, float w, float h); /* the text is as tall as its place, narrower when too wide, centred */
void jm_text_look(int line, const char *font, unsigned rgb);   /* one of the game's fonts ("font_..."), and a colour */
void jm_text_under(int line, int layer);                       /* drawn under that layer and the ones above it (a clip on it covers the text) */
void jm_text_fade(int line, int percent, int ms);
void jm_text_count(int line, long long from, long long to, int ms);   /* a number counting up: 12,345,678 */
void jm_panel(int show);                                       /* the form's panel (title, total, clock): 0 hides it */
void jm_linger(int ms);                                        /* from end(): the stage stays up this long after the mode (a total screen) */
/* The game's own score bar (crest, player, score, balls, credits) over the stage, below `layer`:
 * layers from `layer` up, the panel and every text line not under a lower layer stay over it, so a
 * full-screen film on a top layer still covers it.  12 keeps it over every layer, 0 covers it again
 * (the default, unless the mode has `hud = yes`).  Returns the bar's top in percent of the screen:
 * lay the stage out above it.  100 when this game's bar isn't known (title.cfg `hud_bar`): then
 * the stage covers the whole screen.  While the game's own screen has no bar (a chooser, the game's
 * own film) the stage covers the whole screen there too, and the bar comes back with it.
 * Since API 9 (PAD-1987). */
float jm_hud(int layer);
void jm_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
/* sw is the game's name for a switch: jm_is(sw, "switch_target_tv") */
static inline int jm_is(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}

#ifdef __cplusplus
}
#define JM_C_BEGIN extern "C" {
#define JM_C_END }
#else
#define JM_C_BEGIN
#define JM_C_END
#endif
/* A mode library links no C runtime start files; a static object with a
 * destructor still names this (and then __cxa_atexit, which the check refuses). */
JM_C_BEGIN __attribute__((weak, visibility("hidden"))) void *__dso_handle = &__dso_handle; JM_C_END
/* JM_REGISTER({ .api = JM_API, .start = ..., ... }); once per mode */
#define JM_REGISTER(...) static const struct jm_mode jm_mode_this_ = __VA_ARGS__; \
    JM_C_BEGIN __attribute__((visibility("default"), used)) const struct jm_mode *jm_mode_def = &jm_mode_this_; JM_C_END \
    static_assert(1, "")
/* JM_HEARS_EVERY_SWITCH; once, at file scope (API 14, PAD-2040): its shot() and idle() hear
 * every switch of the game, not only the ones its code names.  Without it a switch the code
 * never names in a string ("switch_x") is not passed to it. */
#define JM_HEARS_EVERY_SWITCH \
    __attribute__((used)) static const char jm_every_switch_[] = "\0jm:every_switch"
#endif
