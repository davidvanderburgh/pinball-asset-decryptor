/* pad_mode.h - write a game mode of your own for a Stern Spike 2 pinball machine, in C.
 *
 * Read MODE_SDK.md first, then template_mode.c, which uses almost every call below.
 *
 * WHAT A MODE IS. A few functions the game calls: once at boot, 60 times a second, on
 * every shot, and when the ball drains. Your mode decides when it starts, what scores
 * while it runs, and what the display, speakers and lights do - using the GAME'S OWN
 * scoring, sound, light and display code through the calls in this header, so it
 * behaves like a mode the game shipped with.
 *
 * HOW IT GETS INTO THE GAME. Your .c files are compiled together with
 * pad_mode_runtime.c into one shared object (build_mode.sh), which the machine preloads
 * into the game. At boot the runtime reads the PORT for the game on the card
 * (ports/<game>-<version>.port): where each game function is in THIS build, plus that
 * build's shot names, scenes and callouts. Nothing in this header is an address, so the
 * same mode source runs on any game and version that has a port.
 *
 * THE SAFETY GATE. Before hooking anything the runtime checks, for every function the
 * port names, the first two machine instructions against what the port says they
 * should be. If the core ones do not match - a port for another game or version - it
 * hooks NOTHING, calls none of your code, logs why, and the game runs stock. An address
 * outside the game's own code is never read, and the core is checked before the rest.
 *
 * THE RULES THAT KEEP A GAME RUNNING (MODE_SDK.md explains each):
 *   1. Never block. Every callback runs on a game thread; return quickly.
 *   2. No malloc, no files beyond pm_trigger/pm_log, no libc beyond pm_snprintf.
 *      The object is built -nostdlib: there is no allocator inside it.
 *   3. Keep state in static variables. Stack is fine for small buffers.
 *   4. One of our modes runs at a time: call pm_begin() before you start, pm_end()
 *      when you finish, and do not start if pm_begin() says no.
 *   5. A call that returns failure (0 / NULL) means this game's port lacks that
 *      capability, or the thing asked for is not there. Carry on without it.
 */
#ifndef PAD_MODE_H
#define PAD_MODE_H

#include <stdarg.h>
#include <stdint.h>

#ifdef PM_LIVE
/* PAD-2704: Try it's own build (build_mode.sh -l), never a card's: every call here is exported, so one mode compiled
 * again (-s) can be loaded into the running game and use the runtime that is there. */
#pragma GCC visibility push(default)
#endif

/* ---- a mode: define one of these and register it ----------------------------------
 * Every callback is optional (leave it 0). All of them run on the game's own threads -
 * which ones is logged at every boot (MODE_SDK.md, "What is measured").
 *
 *   static const struct pm_mode my_mode = {
 *       .name = "RAMP FRENZY", .init = on_init, .tick = on_tick,
 *       .shot = on_shot, .ball_end = on_ball_end,
 *   };
 *   PM_REGISTER(my_mode);
 */
struct pm_mode {
    const char *name;                 /* shown in the log; keep it short */
    void (*init)(void);               /* once, on the game's first tick (the game is up; its
                                         scenes may still be loading - see pm_node) */
    void (*tick)(void);               /* 60 times a second, on the game's scheduler thread */
    void (*shot)(uint64_t shot);      /* every shot the game dispatches - see pm_shot() */
    void (*ball_end)(void);           /* the ball in play drained */
    void (*event)(unsigned id);       /* one of the game's EVENTS fired (ball start, multiball
                                         start...): see pm_event(). Called from the tick, within
                                         a tick of the game's own broadcast. */
};

#define PM_REGISTER(m)                                                                 \
    static const struct pm_mode *const pm__register_##m                               \
        __attribute__((used, section("pm_modes"))) = &(m)

#ifdef PM_LIVE
/* PAD-2704: a mode the running game can be given again: its folder name, and whether it is in the middle of something
 * though it is not running (its TOTAL is up): 2 = it runs, 1 = it is finishing, 0 = it can be changed now */
struct pm_live_id {
    const struct pm_mode *mode;
    const char *slug;
    int (*busy)(void);
};
#endif

/* ---- what this game can do ----------------------------------------------------------
 * A port lists only what was found and checked for its build. Ask before relying on a
 * capability, or just call - a missing one fails safely. */
#define PM_CAN_CALLOUT      0x0001u   /* pm_callout, pm_callout_nth */
#define PM_CAN_LIGHTS       0x0002u   /* pm_lights */
#define PM_CAN_SCREENS      0x0004u   /* pm_node, pm_text, pm_show, pm_set_text */
#define PM_CAN_CLIPS        0x0008u   /* pm_clip */
#define PM_CAN_OWN_SOUND    0x0010u   /* pm_callout_own_sound */
#define PM_CAN_MESSAGES     0x0020u   /* pm_message_set / pm_message_restore */
#define PM_CAN_AWARD_SCREEN 0x0040u   /* pm_award_screen */
#define PM_CAN_EVENTS       0x0080u   /* .event callbacks, pm_event */
#define PM_CAN_SWITCH_SHOTS 0x0200u   /* shots from switches: the port's `switch` lines (see shots) */

int pm_can(unsigned what);            /* 1 if EVERY bit in `what` is available */
const char *pm_game(void);            /* the port's game, e.g. "godzilla_pro" */
const char *pm_version(void);         /* the port's version, e.g. "1.15" */

/* ---- the game, right now ----------------------------------------------------------- */
int pm_in_game(void);                 /* a game is being played (not attract, not a menu) */
unsigned pm_player(void);             /* the player up, 1-4; 0 when no game */
uint64_t pm_score(unsigned player);   /* that player's score */

/* ---- shots --------------------------------------------------------------------------
 * A SHOT is a 64-bit mask the game hands every mode when a playfield switch means
 * something: one bit per shot (a ramp, a target...). A single switch can dispatch twice -
 * first 0x1 ("a playfield switch was hit"), then its own shot bit - so test bits, never
 * compare the whole mask. On a title whose rules send no shot for some switches (The
 * Beatles' standups and lanes), the port can map those switches to shot bits of their own
 * (`switch` lines, PM_CAN_SWITCH_SHOTS): each hit comes to .shot like any other shot,
 * from the tick. The port names this game's shots, switch ones included: */
uint64_t pm_shot(const char *name);   /* the named shot's mask, or 0 if this game has none */
const char *pm_shot_name(uint64_t shot);          /* the first named shot in `shot`, or 0 */
int pm_shot_count(void);                          /* how many named shots the port has */
const char *pm_shot_at(int i, uint64_t *mask);    /* the i-th named shot (0-based), or 0 */

/* ---- one mode at a time ------------------------------------------------------------ */
int pm_begin(void);        /* 1 = your mode is now the one running; 0 = another one is */
void pm_end(void);         /* your mode stopped running */
int pm_running(void);      /* your mode is the one running */
int pm_other_running(void);   /* PAD-675: another of our modes is the one running (not yours) */
void pm_running_name(const char *name);   /* PAD-363: after pm_begin, the name the runtime's own lines give
                                             your mode while it runs (one object running several modes) */
unsigned pm_begun(void);   /* PAD-413: how many times one of our modes has begun. Remember it at your end: when it
                              moves, another mode has the screen, so drop your ending (total, own screen) at once.
                              A full-screen clip of yours still playing is stopped by the runtime then. */

/* ---- several of yours at once: layers (PAD-1401) -----------------------------------------
 * pm_begin keeps your modes to one at a time: that one is the BASE. A mode that begins with
 * pm_begin_layer runs OVER it instead, beside up to 7 more layers, ranked by its priority (0-255;
 * the later begun is over at the same one). A game-long mode of yours (the whole game, PAD-1400)
 * is the base; modes stacking on it are layers, and a multiball or wizard over them a higher one.
 * The layers share by rank: a shot reaches your running modes top-down first (pm_shot_claim keeps
 * it from the ones under), an insert a higher one holds stays its while a lower one paints it (the
 * lower light waits under it and is back when it lets go), and one HUD shows: the top one's. The
 * game's modes, held off by the base, stay held off; a layer asking pm_block_game_modes never takes
 * that hold over. The backdrop is the base's. pm_end ends a layer as it ends the base; ending the
 * base does not end the layers (a mode that lives inside another ends itself: pm_mode_running_named). */
#define PM_LAYER_PAUSE_BELOW 0x1u  /* while it runs, your modes under it stand still (pm_paused) */
int pm_begin_layer(unsigned priority, unsigned flags);   /* 1 = your mode runs now, as a layer */
int pm_layer_top(void);       /* your mode runs and none of yours runs over it: its HUD and screen show */
int pm_paused(void);          /* your mode runs under a layer begun with PM_LAYER_PAUSE_BELOW: hold its
                                 clock, score nothing, wait */
int pm_layers(void);          /* how many layers run (the base not counted) */
int pm_mode_running_named(const char *name);   /* one of yours by that name runs (as pm_running_name
                                                  named it, or its .name; case aside) */
void pm_shot_claim(void);     /* in .shot, while yours runs: the shot is yours - the modes of yours running
                                 under it see pm_shot_taken() */
int pm_shot_taken(void);      /* in .shot: a mode of yours running over yours claimed this shot */
void pm_as(const struct pm_mode *m);   /* one object running several modes at once (mode_file.c): the calls that
                                          follow are made as m, another pm_mode of the same object (registered or
                                          not), until the callback returns; its .shot, while m runs as a layer, is
                                          called in m's place */

/* ---- scoring ------------------------------------------------------------------------
 * Through the game's own scoring, so its playfield multiplier and its rules about when a
 * score may be added apply. Returns what was actually added (can be 0). A title whose
 * scores are 32-bit (The Beatles: the port's score_add32) multiplies the points and adds
 * them with no carry check, so the points are cut to the room left below 4,294,967,295
 * divided by the multiplier (the port's data score_mult): the score stops at the top
 * instead of wrapping, and at the top an award adds 0. */
uint64_t pm_score_add(unsigned player, uint64_t points);
/* PAD-314: takes points away. The loss is written straight into the game's score table (the
 * same u64[4] / u32[4] pm_score reads), cut to the player's score so it never passes 0 - the
 * scores are unsigned, so below 0 would read as an enormous number - and the game's scoring
 * call is then given 0 points so whatever it does on a change (its score display) runs. No
 * multiplier: a loss is the flat number asked for. Returns what was taken (can be 0). */
uint64_t pm_score_sub(unsigned player, uint64_t points);

/* ---- sound --------------------------------------------------------------------------
 * A callout is one of the game's own speech/sound requests, by id. The port names the
 * useful ones by role: pm_callout_id("ten_seconds"), "countdown", "time_up". */
unsigned pm_callout_id(const char *role);        /* 0 if the port has no such role */
void pm_callout(unsigned id);
void pm_callout_nth(unsigned id, unsigned n);    /* a numbered variant (a countdown's "3"); on the
                                                    countdown role n counts from the port's
                                                    `value countdown_first` (the clip "one" is in) */
/* A sound the card never shipped: carried by the game's callout `carrier`, with the
 * sound container key the build gave your appended sound (Modes tab / Write).
 * Countdown variants n = 0..4 are proven; others are not measured. */
int pm_callout_own_sound(unsigned carrier, const unsigned char key[8]);
/* A sound REQUEST by id, straight to the game's sound code: no city variant is swapped in.
 * A sound of your own is a request whose record the build re-pointed (Modes tab / Write,
 * MODE_SDK.md "Sounds of your own"). Each returns 0 when the port lacks the call. */
int pm_sound(unsigned request);          /* start it; 1 if the port has the call */
int pm_sound_active(unsigned request);   /* 1 while a channel plays it */
int pm_sound_stop(unsigned request);     /* stop every channel playing it; 1 if one was */
/* How a request competes for its sound bus (music, voice and each effect bus hold ONE sound
 * at a time): a new request takes a bus from a playing one of LOWER priority, or of EQUAL
 * priority when the playing one's steal flag (bit 0) is set; otherwise it is not played.
 * Sets the request's priority and flags (-1 leaves one as it is) and returns the old pair as
 * priority << 8 | flags, or -1 when the port has no request table (data sound_requests) or
 * the record does not look like one. Only for a request the game never plays itself, such
 * as the carrier of a sound of your own - and give it back with pm_sound_priority_stock once
 * your sound is over (PAD-682: a carrier can still be one the game plays where no census
 * reached; Bond LE's music carrier 94 is Bird One Multiball's music). */
int pm_sound_priority(unsigned request, int priority, int flags);
/* PAD-682: the card's own priority and flags back on `request` (as pm_sound_priority first found them; a swap still
 * armed on it puts those back too when it lapses). Returns the pair it had, or -1 without a request table. */
int pm_sound_priority_stock(unsigned request);
/* Item 150 follow-up (MODE_SDK.md "A music bed of your own"):
 * pm_sound_sid points `request` at ONE sound id until it is called again with sid 0, which puts
 * the request's own list back. The one music carrier plays a different bed for every mode this
 * way: each bed is a sound id the build bound to an appended record and no request names.
 * 1 = done; 0 when the port has no request table or the record does not look like one.
 * pm_sound_fade fades every channel playing `request` down to silence over `ms`, then stops it
 * (a stop at full level is a click); 1 if one was playing. Without the port's channel and voice
 * offsets it stops at once. pm_sound() on a request still fading ends that fade first.
 * pm_sound_playing fills up to `max` requests (and their bus bits: 0x01 music, 0x02 voice) of
 * the channels playing now; returns how many play, or -1 when the port has no channel table. */
int pm_sound_sid(unsigned request, unsigned sid);
/* PAD-1637: the operator's MUSIC MODE now, 1..n (1 on a card without one): a mode's own sounds can have a file of
 * their own for each music mode, on carriers of their own (mode_file.c `music@2` and the like) */
unsigned pm_music_mode(void);
/* Item 163: a sound of your own with NO stock sound id touched. For ONE play, every lookup of the
 * carrier's own record key `stock` takes `ours` instead - a record the build appended that no
 * descriptor names - and `request` plays at `priority` (no steal flag); the key and priority come
 * back by themselves once `ms` (+1/8 +1 s; 10 s when 0) have passed. Call it
 * right before pm_sound(request). The carrier's descriptor still says the bus, the loop and how
 * long it plays, so `ours` must be no longer than the carrier's own record. 1 = armed; 0 when
 * the port has no sound_lookup site (then do NOT play: the carrier would play its own line). */
int pm_sound_swap(unsigned request, const unsigned char stock[8], const unsigned char ours[8], int priority, unsigned ms);
int pm_sound_fade(unsigned request, unsigned ms);
/* PAD-678: `steps` (1/3 dB each) more taken off every voice playing `request`, on top of its own volume, ramped
 * over `ms`; steps 0 ramps it back. As the game ducks its music under a clip's sound. Ends by itself when the
 * request stops or a pm_sound_fade starts on it. 1 = done; 0 when it does not play or the port has no voice offsets. */
int pm_sound_duck(unsigned request, unsigned steps, unsigned ms);
int pm_sound_playing(unsigned *requests, unsigned *buses, int max);
/* PAD-415: the game's own hit sounds, a rising run the port names (`value hit_sound_<n>`, n from 1, low to high: on
 * Godzilla its eight pitched orchestra hits), so every hit of a mode is heard - while one of ours runs the game's
 * rules see no shots, and play no sound of their own for them. pm_hit_sound(n) plays the n-th (past the last, the
 * last), so a mode's hits can climb as it goes; never two within 100 ms (a spinner's run is one sound).
 * 1 = played; 0 = the port names none, or too soon. pm_hit_sounds: how many the port names (0 = none here). */
int pm_hit_sound(int n);
int pm_hit_sounds(void);

/* ---- lights -------------------------------------------------------------------------
 * One command in the game's own light language, e.g.
 *   "blele --sweep 0 --lts 224 --red 0 --green 255 --blue 0 --freq 10 --use_alpha 1 --alpha 255"
 * The port supplies the owner id. Returns 1 only if it ran under a live show - without
 * one the game takes the command and lights nothing. MODE_SDK.md, "Lights". */
int pm_lights(const char *command);
int pm_lights_as(unsigned owner, const char *command);    /* a specific owner id */

/* ---- named inserts: the playfield's lamps, one by one (MODE_SDK.md "Lights: named inserts")
 * The port's `lamp` lines name every insert on the playfield (the game's own names: "LEFT RAMP",
 * "MASER", "POWERLINE LEFT"...) and the shots the game itself ties to each. A mode HOLDS an insert
 * with a colour and a pattern; while it holds it, that is what the insert shows, on top of the
 * game's own light shows, and every insert it does not hold keeps doing what the game wants (its
 * modes, battles, multiballs, attract). Releasing hands the insert back to the game at once.
 *
 * It rides the game's own layering: the game lights through LAYERS (lamp groups), each with a
 * priority, composited bottom to top every frame; a layer covers only the lights it holds. The
 * runtime gives the mode a layer of its own at priority 255 (the top) unless the mode asks for a
 * lower one, so a game show of a higher priority covers it there.
 *
 *   pm_lamp_shot(pm_shot("Left ramp"), PM_RGB(255, 0, 0), PM_LAMP_BLINK, 0);
 *   pm_lamp_set("TANK 2,ADV TRAIN,TANK 3", PM_RGB(255, 200, 0), PM_LAMP_CHASE, 150);
 *   ...
 *   pm_lamp_release_all();                    at the mode's end: the game has them back
 *
 * `names` is one insert or several separated by commas (case does not matter); a CHASE runs
 * across them in the order given, one lit at a time. `period_ms` 0 takes the pattern's own
 * (blink 500, pulse 1600, chase 150 a step). Each returns how many inserts it held or released;
 * 0 when none of the names is in the port, or the port has no lamp lines (pm_can(PM_CAN_LAMPS)). */
#define PM_CAN_LAMPS        0x2000u   /* pm_lamp_*: the port names inserts and the game's lamp layers */
#define PM_LAMP_SOLID       0
#define PM_LAMP_BLINK       1         /* on half the period, off half */
#define PM_LAMP_PULSE       2         /* breathes between dim and full */
#define PM_LAMP_CHASE       3         /* one insert of the set at a time, stepping every period */
#define PM_RGB(r, g, b)     ((((unsigned)(r) & 255u) << 16) | (((unsigned)(g) & 255u) << 8) | ((unsigned)(b) & 255u))
int pm_lamp_count(void);                                   /* how many inserts the port names */
const char *pm_lamp_at(int i, uint64_t *shots);            /* the i-th insert's name, and its shots */
int pm_lamp_find(const char *name);                        /* its index, or -1 */
int pm_lamp_tie(int i, uint64_t shots);                    /* PAD-2251: insert i lights for these shots too */
int pm_lamp_xy(int i, int *x, int *y);                     /* its place on the playfield picture (the port's
                                                              "at X,Y"; x 0-300 across, y 0-600 down); 0 = not placed */
int pm_lamp_paint(int i, unsigned rgb);                    /* hold ONE insert solid in rgb, quietly: a light
                                                              show paints them all every tick, only changes reach
                                                              the game; release them as usual */
int pm_lamp_set(const char *names, unsigned rgb, int pattern, unsigned period_ms);
int pm_lamp_shot(uint64_t shots, unsigned rgb, int pattern, unsigned period_ms);   /* a shot's inserts */
int pm_lamp_all(unsigned rgb, int pattern, unsigned period_ms);      /* every insert the port names */
int pm_lamp_release(const char *names);
int pm_lamp_release_shot(uint64_t shots);
int pm_lamp_release_all(void);                             /* every insert THIS mode holds (its cabinet lights too) */
/* PAD-2078 round 21: the playfield's GI red. pm_gi_red(1) holds every GI light of the playfield for your mode: red
 * where it can be red (a red string, or a light with a red channel), dark where not; the coin door's and the backbox's
 * stay the game's. On a title with no red GI, every insert with a red channel is held red instead. Returns how many
 * lights went red. pm_gi_red(0), pm_lamp_release_all or the mode's end gives them back. */
int pm_gi_red(int on);
/* The same lights at a level of red, 0 dark .. 255 full, for a glow that comes and goes: ask it as often as you like.
 * pm_gi_dark(1) holds every GI light of the playfield dark, the inserts left alone (0: this title has none);
 * pm_gi_dark(0) or pm_gi_red(0) gives back what any of the three took. */
int pm_gi_glow(unsigned level);
int pm_gi_dark(int on);
/* PAD-1040: the cabinet's EXPRESSION LIGHTS - the blades down the cabinet's sides and the backbox speaker lights
 * (Led Zeppelin, Rush, Foo Fighters...), the port's `cablamp` lines. They are lights of the game's own light table, held
 * on the mode's lamp layer exactly as inserts are, so a mode's cabinet light show covers the game's own while it runs.
 * Each has a place on the CABINET drawing (the same 0-300 x 0-600 a light show's patterns run over: the left blade
 * down x 12, the right down x 288, bottom up; the speaker ring at the top), so a show's patterns play on it too. */
int pm_cab_count(void);                                    /* how many cabinet lights the port names (0: none) */
const char *pm_cab_at(int i);                              /* the i-th one's name ("EXPRESSIVE LIGHTING L 1") */
int pm_cab_xy(int i, int *x, int *y);                      /* its place on the cabinet drawing; 0 = not placed */
int pm_cab_paint(int i, unsigned rgb);                     /* hold it solid in rgb, quietly (as pm_lamp_paint) */
int pm_cab_release_all(void);                              /* every cabinet light THIS mode holds: the game's again */
int pm_lamp_release_inserts(void);                         /* every insert THIS mode holds, its cabinet lights kept */
/* PAD-1040: one of the card's own expression light shows (cabshow.cfg) by its name, over the cabinet's lights at once
 * (the game's sound plays it too); 1 = it runs. pm_cab_show_stop ends it: the lights are the game's again. */
int pm_cab_show(const char *name);
int pm_cab_show_stop(void);
/* PAD-415: a hit answers at once. The inserts of `shots` strobe in `rgb` (60 ms on, 60 off) for `ms` (0 = 480; at
 * most 2000) over whatever the mode holds them in, then show it again; one the mode does not hold is held for the
 * strobe only and handed back to the game after it, and one the mode releases while it strobes finishes the strobe
 * first. Returns how many inserts strobe (0: none tied to those shots, or no PM_CAN_LAMPS). */
int pm_lamp_flash(uint64_t shots, unsigned rgb, unsigned ms);
/* This mode's layer priority, 1-255 (255 when never called): a game show above it covers its
 * inserts. The inserts it holds move to the new layer. Returns the priority now in force. */
int pm_lamp_priority(unsigned priority);
/* The game's lamp layers right now, bottom to top: each one's priority, with 0x100 added for a
 * layer of ours. Returns how many there are (up to max), or -1 without the port's layer list. */
int pm_lamp_layers(unsigned *priorities, int max);
/* PAD-945: what the GAME shows on insert i now - the top of its own layers holding each light, none of ours - as
 * 0xRRGGBB (a one-light insert: its level as a grey); -1 when i is not an insert or the port names no lamp layers. */
int pm_lamp_game_rgb(int i);

/* ---- the display --------------------------------------------------------------------
 * A SCREEN of your own is a node the build added to the game's "hud" scene (the Modes
 * tab does this). For a mode in the card project's folder modes/<folder>/ its names are
 * "PadMode_<folder>_Screen" and "PadMode_<folder>_Screen.PadMode_<folder>_Screen_Words"
 * (MODE_SDK.md, "Screens"). `scene` is a role the port names
 * ("hud") or a 40-hex scene id. A node is drawn only while its timeline AND this flag
 * allow it, and a built screen is VISIBLE by default - so find it and hide it. A scene
 * can load after your init runs: pm_node returns 0 until it has, so keep trying from
 * your tick (twice a second is plenty) until it is found. */
const char *pm_scene_id(const char *role);                /* the port's scene for a role */
void *pm_node(const char *scene, const char *path);       /* a picture/group node, or 0 */
void *pm_text(const char *scene, const char *path);       /* a text node, or 0 */
void pm_show(void *node, int on);
void pm_set_text(void *text, const char *words);

/* ---- clips --------------------------------------------------------------------------
 * A full-screen video from the game's in-game video bank, by name - a stock clip, or one
 * the build added. The runtime keeps drawing it every frame until it ends. */
int pm_clip(const char *name);        /* 1 if the game started it */
int pm_clip_playing(void);
unsigned pm_clip_taken(void);  /* PAD-1835: clips of ours the game's own clip took off the one surface this
                                  boot (pm_clip_playing is 0 from then); a change is the edge */
void pm_clip_stop(void);
int pm_game_clip(const char *name, int loop);  /* for a test (PAD-725): a clip of the video bank put on its
                                              surface as the GAME puts its own (clip v2), so the runtime's
                                              clip-back and backdrop take it for the game's; 1 = played */

/* ---- the backdrop: a clip BEHIND the HUD (hud-layers) ---------------------------------
 * The game's own battles play their clip in the main-play background's place, with the score
 * panel, the top bar and the timers drawn over it. pm_backdrop does the same for a mode: the clip
 * (a stock one, or one the build added) loops in the city's place until the mode ends it (0 or
 * ""), pm_end, or the ball ends. The game's own framed awards (the Maser) still play in that
 * place and the loop comes back after them. A full-screen clip of yours (pm_clip, over
 * everything, the HUD too) is played first when both are asked for: the loop waits for it. */
#define PM_CAN_BACKDROP     0x20000u  /* pm_backdrop / pm_backdrop_once */
int pm_backdrop(const char *name);         /* 1 = asked for; 0 = this port cannot */
int pm_backdrop_once(const char *name);    /* play this once in the loop's place, then the loop again */
int pm_backdrop_showing(void);             /* 1 while the backdrop is on the glass */

/* ---- the game's own message screens (optional, title specific) --------------------- */
int pm_message_set(unsigned id, const char *words);   /* show `words` wherever id is shown */
void pm_message_restore(unsigned id);
int pm_award_screen(unsigned type, unsigned message_id, uint64_t value);

/* ---- anything else a port carries ---------------------------------------------------- */
const char *pm_port_text(const char *name);           /* a `text` line, or 0 */
long pm_port_value(const char *name, long fallback);  /* a `value` line, or fallback */

/* ---- helpers --------------------------------------------------------------------------- */
void pm_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));  /* /dump/mode.log */
unsigned long pm_ms(void);            /* milliseconds since boot */
int pm_trigger(const char *name);     /* 1, once, when the file /dump/<name> appears */
long pm_read_file(const char *path, char *buf, unsigned long cap);  /* bytes read, or -1 */
int pm_trigger_text(const char *name, char *out, unsigned cap);  /* ...and its first line */
void pm_commas(char *out, unsigned cap, uint64_t value);          /* 1234567 -> "1,234,567" */
int pm_snprintf(char *out, unsigned long cap, const char *fmt, ...)
    __attribute__((format(printf, 3, 4)));

/* ---- the game's own modes ------------------------------------------------------------
 * Is one of the GAME'S modes going on (a battle, a multiball)? Asked through the game's
 * own mode manager, with the queries the game itself uses (MODE_SDK.md, "The game's own
 * modes"). "Running" means ACTIVE to the game: the mode is started for the player up, or
 * its timer or start sequence is still live. A mode that should not stack on the game's
 * own asks before it starts. */
#define PM_STOCK_ANY        0x1u      /* any of the game's modes */
#define PM_STOCK_MULTIBALL  0x2u      /* a multiball */
#define PM_STOCK_BATTLE     0x4u      /* a battle (Godzilla's kaiju battles) */
/* Of the kinds asked for, the first one active (checked BATTLE, then MULTIBALL, then ANY);
 * 0 = none of them; -1 = this port cannot tell (no stock queries for a kind asked) */
int pm_stock_mode_running(unsigned kinds);
const char *pm_stock_mode_what(unsigned kind);   /* "a battle", "a multiball", "a stock mode" */
/* PAD-347: STACKING. Stern never shows two modes' words at once: one mode has the middle of the
 * screen, the others keep to their badges at the edge. While one of the game's own modes runs for
 * the player up, the middle is the game's: a mode that keeps running beside it moves its words out
 * of the way (the title and instruction line, the counters along the top, a screen of its own) and
 * keeps only what sits at the edges. pm_aside() says when: the kind running (PM_STOCK_BATTLE, then
 * PM_STOCK_MULTIBALL, then PM_STOCK_ANY) or 0. Cheap to call every tick (the game is asked at most
 * five times a second); 0 on a port that cannot tell, and outside a game. */
int pm_aside(void);
/* PAD-347 / PAD-363: ISOLATION. A mode may keep the game's own modes from STARTING while it runs: the
 * start of each mode the port names (generated from the game program; never a multiball's start - on James Bond, PAD-578, Jetpack and Bird One
 * Multiball's lock-open check, refused with 0, so no lock lights or counts) is refused at its
 * entry, so that mode never begins and the rule that asked carries on. Which ones: the mode's own list
 * (pm_block_list: n of the game's mode ids, 0-127 - the port's `text block_name_<id>` names them), or the
 * port's checked defaults (`text block_default <ids>`). On Godzilla a blocking mode also keeps a battle from
 * being lit or its select screen from opening at the scoop. 1 = blocking (0 to stop); ends by itself with the
 * mode; 0 when the port cannot. pm_block_list is called before pm_block_game_modes; n = 0: the defaults again.
 * An id the port does not name is left out. */
#define PM_CAN_BLOCK_GAME   0x40000u  /* pm_block_game_modes, pm_block_list */
int pm_block_game_modes(int on);
int pm_block_list(const unsigned char *ids, int n);
/* PAD-398: while a mode of ours blocks, every rule of the game's the port names (`site block_rule_<n>`, `text
 * block_rule_name_<n>`: Godzilla's Destruction Jackpot, its building locks, the bridge, the cities...) is shown
 * no shots - nothing of the game's lights, locks, counts or awards - except the ones the mode KEEPS: n indices
 * <n> of those lines. Called from the mode's own files as they are read (a mode file's `keep_rules`, a code
 * mode's assets file); it holds for the calling mode from its next pm_block_game_modes(1). 0 when the port
 * cannot block. */
int pm_block_rules_keep(const unsigned char *ns, int n);
int pm_block_rules_keep_names(const char *names);   /* the same by name: "Destruction Jackpot, Bridge" */
/* PAD-1400: THE WHOLE GAME. A mode that IS the game: while it runs and a ball is in play, the game's own rules are
 * switched off underneath it. Every one of the game's modes and rules the port names is held off (as
 * pm_block_game_modes(1), with the mode's own list and kept rules), and the game's OWN calls are refused at their
 * entry: its rules hear no shot (your .shot still does), it adds no points, makes no call and serves no multiball
 * or rule ball save. Your own pm_score_add, pm_callout, pm_multiball_start... go through as always, so every point
 * is yours. What stays the game's: ball handling, the trough, ball search, tilt (its warning too), the node bus,
 * display and audio, each ball's start (up to its first switch), the end of the ball and its bonus, and the end
 * of the game with its high-score entry, from the scores you gave. The mode keeps running through a drain (do not
 * pm_end in .ball_end; a mode file's `game_modes own_game` does this for you) and ends at the game's end.
 * 1 = on (0 to give the game its rules back; pm_end does too); 0 when this port cannot (no score_add or callout
 * site to hold back), or the caller is not the running mode. The log says, each ball, how many of the game's
 * calls were held back. */
int pm_own_game(int on);
int pm_own_game_on(void);    /* 1 while a mode of ours has the whole game */
/* PAD-2200: while the calling mode has the whole game (pm_own_game(1)), on = a Start adds no player (Start's
 * other uses, its reset with the left flipper, stay). Given back with the game. 1 = taken, 0 = the mode has no game. */
int pm_no_new_players(int on);
/* PAD-1406: THE FLIPPERS, for the mode that has the whole game (its rules are the ones that would kill them). Off and
 * back on through the game's own all-flippers off and on (each flipper's enable, which the node board's rule follows:
 * the coils fire at the game's own powers, from the board, as ever). The flippers alone: slingshots, pop bumpers,
 * kickbacks and the ball devices play on. pm_flippers(0): off, while the ball lasts; pm_flippers(1): back on - only
 * flippers a mode switched off (a tilt, the game's end of a ball and its own dead flippers are never undone). They
 * come back by themselves when the mode ends or gives the game its rules back mid-ball, and at the next ball (the
 * game's own ball start). 1 = done (or already off); 0 = refused, the reason in mode.log: not the mode that has the
 * whole game, no game in play, a tilt, a drain to one running (pm_drain_to_one), or the port names no flippers off/on
 * (`site flippers_off` / `flippers_on`: every newest Spike 2 build). pm_flippers_off: 1 while a mode has them off. */
int pm_flippers(int on);
int pm_flippers_off(void);
/* PAD-2682: the pop bumpers, softer or harder while this mode runs: `which` is one the port names (`text pop_bumpers`:
 * "Left pop bumper") or "all", `percent` 25 to 150 of the machine's own strength (the operator's setting, when the game
 * has one; anything outside is brought inside). pm_pop_normal: the machine's own again. What changes is how long the coil is on: 8 ms at least, 48 at most (or the
 * operator's own, when that is longer). The game's own table and its own way to send it; the board fires them as ever.
 * They go back when the mode or the ball ends, on a tilt and at the end of the game. Two modes at once: the last one
 * asked wins, and the other's comes back when it ends. 1 = done; 0 = refused, the reason in mode.log.
 * pm_pop_known: 1 when this game has pop bumpers a mode can change. */
int pm_pop_power(const char *which, long long percent);
int pm_pop_normal(const char *which);
int pm_pop_known(void);
/* PAD-2741: the slingshots, the same way: `which` is one the port names (`text slingshots`: "Left slingshot") or "all".
 * 8 ms at least, 64 at most (the operator's own setting goes that far on every game). Star Wars Pro and LE keep their
 * third slingshot among the pop bumpers: it is a slingshot here too, 48 ms at most. */
int pm_sling_power(const char *which, long long percent);
int pm_sling_normal(const char *which);
int pm_sling_known(void);
/* PAD-2742: the spinning disc in the playfield and the magnet under it (The Beatles' record, the Turtles' pizza), while
 * this mode runs. `what`: "disc" the motor alone, "magnet" the magnet alone, "both". `dir`: "cw" or "ccw" where the
 * machine turns it both ways (Turtles Premium/LE), anything else the way it last went. `ms`: how long. `on_ms` / `off_ms`:
 * in pulses, each 100 ms to 5 s (on_ms 0 = steady all through).
 *   - the motor: at most 30 s at a time, and as long a rest as it ran after that; a change of direction stops it 400 ms
 *     first, as the game does. The disc has one speed.
 *   - the magnet: one of the game's held coils (`text disc_magnet`), with pm_coil_hold's limits; in pulses it may last
 *     longer than 5 s, never hotter than the longest steady hold. With "both" it may let go before the disc stops.
 *   - "disc" and "magnet" are asked for apart: spin the disc for 10 s, then pulse the magnet meanwhile.
 *   - the game goes first: while it turns the disc itself, yours waits, then turns for what is left of `ms`.
 * They stop when the time is up, on pm_disc_stop (the same `what`), when the mode or the ball ends, on a tilt and at the
 * end of the game. 1 = what was asked for runs ("both": either of the two); 0 = refused, the reason in mode.log (the
 * operator switched it off, no game, too soon). pm_disc_known: 1 when this game has such a disc. */
int pm_disc(const char *what, const char *dir, long long ms, long long on_ms, long long off_ms);
int pm_disc_stop(const char *what);
int pm_disc_known(void);
/* PAD-2078: single flippers kept off, by the framework's flipper index (bit 0 = the first flipper the game lists, on
 * Godzilla the lower left; bit 1 the lower right): pm_flipper_freeze(1u << 1) kills the right flipper alone, 0 gives
 * every frozen one back. The same limits as pm_flippers (the mode that has the whole game, in a game, not tilted, not
 * in a drain to one), and the build's flipper policy must sit where every newest Spike 2 build has it (else 0).
 * Dropped at the ball's end, a tilt and the mode's end. pm_flippers_frozen: the mask kept off now. */
int pm_flipper_freeze(unsigned mask);
unsigned pm_flippers_frozen(void);
/* PAD-2078 round 18: one flipper fired by another's button, by the framework's flipper index: pm_flipper_follow(1, 0)
 * has the lower right flipper flip when the LEFT button is pressed (at its own power, from the node board's own rule,
 * as ever), and its own button does nothing; pm_flipper_follow(1, -1) gives it its button back. The same limits as
 * pm_flipper_freeze, and the build's flipper records must be where every newest Spike 2 build has them
 * (pm_flipper_follow_known); else 0. Dropped at the ball's end, a tilt and the mode's end.
 * pm_flipper_following: the flipper it follows now, -1 its own. */
int pm_flipper_follow(unsigned flipper, int follows);
int pm_flipper_follow_known(void);
int pm_flipper_count(void);                       /* PAD-2251: the flippers the framework's table has, 0 unknown */
int pm_flipper_button(unsigned flipper);          /* its button, node << 8 | input; -1 unknown */
int pm_flipper_following(unsigned flipper);
/* PAD-1406: THE GAME'S OWN ONE-SHOT DEVICES, for the mode that has the whole game: a toy or kicker the game fires as one
 * pulse (Uncanny X-Men's Sentinel kicking target, "sentinel_kick"), fired through the game's own function for it, at
 * the operator's power and time for it. 1 = fired; 0 = refused, the reason in mode.log: not the whole game's mode, no
 * game, a tilt, the operator disabled it, less than 1 s since the last, 20 already this minute, or this game has no
 * such device (pm_coil_pulse_known). Coils a mode holds (pm_coil_hold) that the game's rules drive - X-Men's Cerebro
 * post and Sentinel jaw (and on the LE its hand and finger) - are likewise the whole game's mode's alone. */
int pm_coil_pulse(const char *name);
int pm_coil_pulse_known(const char *name);
/* PAD-2681: THE GAME'S DROP TARGETS, for any mode, by the port's name for the bank ("left", "center"): pm_drop_raise puts
 * its targets back up and pm_drop_knock knocks them down, through the game's own routine for it (its coil, the operator's
 * power, its retries; nothing moves when the operator disabled them, and the game's rules may move them again). A bank has one coil for
 * all of its targets, so they move together; "*" = every bank. 1 = the game was asked; 0 = refused, the reason in mode.log: no such bank,
 * no knock-down coil fitted, no game, a tilt, under 1 s since the last, or 20 this minute. pm_drop_known: 0 = no such
 * bank here, else bit 0 = it can be put up, bit 1 = it can be knocked down. */
int pm_drop_raise(const char *name);
int pm_drop_knock(const char *name);
int pm_drop_known(const char *name);
/* PAD-2739: whether they are up or down now, off the targets' own switches as the game's own checks read them. target 0 =
 * the whole bank ("*" = every bank together): PM_DROP_UP (every target up), PM_DROP_SOME (some of them down) or
 * PM_DROP_DOWN (every one down); target 1, 2 .. = that one of the bank, in the order the port names them, UP or DOWN.
 * -1 = not known: no such bank or target, or the game has not made it yet. It moves nothing and may be asked at any time. */
#define PM_DROP_UP    0
#define PM_DROP_SOME  1
#define PM_DROP_DOWN  2
int pm_drop_state(const char *name, int target);
/* PAD-2789: how many times a target of the bank was hit since power up ("*" = of any bank): a mode keeps the number it
 * saw last and acts on each one more. Counted in a game with no tilt, for a bank asked about at least once (ask from the
 * first tick). A reset, a target found down, and the falls of pm_drop_knock are not hits. */
unsigned pm_drop_hits(const char *name);
/* PAD-1406: THE GAME'S BALL DEVICES - locks, scoops, VUKs - for the mode that has the whole game, by the game's own name
 * for them ("UPPER LOCK", "left_scoop": any case, _ for a space). pm_device_keep(name, n): the device keeps n balls and
 * the framework ejects the rest, its own way (the device's power, its retries) - the call the game's own lock rules
 * make. 0 = let every ball go; a large n = hold whatever lands (n is cut to the device's capacity). The game's own keep
 * comes back when the mode ends. 1 = done; 0 = refused, the reason in mode.log: not the whole game's mode, no game, a
 * tilt, the trough or the auto plunger, a kind of device the game's call does not take, or no such device here.
 * pm_device_balls: the balls in it now (-1 = no such device). pm_device_known: 1 when this game has it. */
int pm_device_keep(const char *name, unsigned n);
int pm_device_balls(const char *name);
int pm_device_known(const char *name);
/* PAD-1406: THE GAME'S KICKBACKS, for the mode that has the whole game: pm_kickback(1) switches every kickback the game
 * has on (its node board rule fires it from its switch, at the game's power), pm_kickback(0) off, through the framework's
 * own switch for each; what each was is put back when the mode ends. 1 = done; 0 = refused (not the whole game's mode, no
 * game, a tilt, or no kickback here: of the newest builds only Guardians of the Galaxy has any). */
int pm_kickback(int on);
int pm_kickback_known(void);
/* PAD-1406: A TOY'S OWN MOVES, for the mode that has the whole game: pm_toy(name, action) gives the game's own command
 * for that move (Uncanny X-Men LE: pm_toy("sentinel_head", "up") / "down" - the Sentinel head, driven by its motor to
 * its own switch the way the service menu's test page does; the game itself ignores it while the head moves or unless
 * it sits at the other end). 1 = given; 0 = refused, the reason in mode.log (not the whole game's mode, no game, a
 * tilt, under 1 s since the last move, or no such toy or move here). pm_toy_known: 1 when this game has that move. */
int pm_toy(const char *name, const char *action);
int pm_toy_known(const char *name, const char *action);

/* ---- events -------------------------------------------------------------------------------
 * The game's rules talk through numbered EVENTS (a ball started, a multiball started, the
 * skill shot was made). The port names the ones measured for its build (`event` lines,
 * MODE_SDK.md "Events"); a mode's .event callback gets each named one as it fires:
 *
 *   static void on_event(unsigned id) { if ((int)id == pm_event("ball_start")) ... }
 *
 * Only events the port names are delivered, once per firing, on the tick thread. */
int pm_event(const char *name);       /* the named event's id, or -1 if this port has none */
const char *pm_event_name(unsigned id);                  /* the port's name for an id, or 0 */

/* ---- the battle roster (item 146; title specific: Godzilla) ---------------------------
 * Godzilla's battles are picked on its BATTLE SELECTION screen from a roster of seven
 * slots (0 Ebirah, 1 Titanosaurus, 2 Gigan, 3 Megalon, 4 King Ghidorah, 5 Megalon & Gigan,
 * 6 King Ghidorah & Gigan). A mode can CLAIM one slot: when the player picks it, the
 * game's battle for that slot does not start and `on_pick(slot)` runs instead, on the
 * game's thread, at the moment the battle would have started. on_pick returns 1 when it
 * took the pick (the battle is skipped) and 0 to let the game's own battle run.
 * The roster is a fixed-size table in the game's code: a mode takes a slot's place, it
 * cannot add an eighth. The slot's name and art on the selection screen are the card
 * build's job (MODE_SDK.md, "A monster in the roster"). */
#define PM_CAN_ROSTER       0x0100u   /* pm_roster_claim (0x0080 is item 147's PM_CAN_EVENTS) */
int pm_roster_slots(void);                                        /* 0 when the port has no roster */
int pm_roster_claim(unsigned slot, int (*on_pick)(unsigned slot)); /* 1 = claimed */
void pm_roster_release(unsigned slot);
/* When a mode started by a pick ends, call this: the battle rule then does what it does when one
 * of the game's battles stops (the ramps light again, so another battle can be qualified). Until
 * then the ramps stay dark and the scoop opens nothing, as during a battle of the game's own.
 * It acts only on a pick a mode took and has not given back yet, and only for the player who picked:
 * called while another player is up it waits until that player is up again, and after the game has
 * ended it does nothing (a new game lights every player's ramps). A mode that never calls it gets it
 * called at the end of the ball its pick was taken in. */
void pm_roster_done(void);
/* PAD-706: the same, saying how the battle went. Where the port can (Godzilla: `site battle_stop`), a pick
 * COUNTS AS THE BATTLE IT REPLACED: at the pick the battle's own start bookkeeping is done (its STARTED audit,
 * the city holds it; the battle itself does not run), and here the battle's own stop runs with the outcome, so
 * the game counts it as it counts its own: won (1) = the slot shows Completed, the COMPLETED audit, the city's
 * win and its award, the wizard and tier-2 progress that follow; lost (0) = as a battle the player lost.
 * pm_roster_done() is pm_roster_over(0). */
void pm_roster_over(int won);
/* The slot's spoken name. When the cursor lands on a slot the selection screen plays that slot's
 * callout (Godzilla: slot 0 says "Ebirah!"). A claimed slot is SILENT, so the old monster's name is
 * never heard over the new art; this sets a sound request id of the mode's own for the slot it holds
 * (0 = silent), and releasing the slot puts the game's back. 1 = written; 0 when the caller does not
 * hold the slot or the port has no `data roster_screen_table`. */
int pm_roster_callout(unsigned slot, unsigned id);
/* PAD-707: new monsters on the battle selection screen (MORE KAIJU). The roster cannot grow, but its SCREEN can: the
 * card build lays the screen out again with a tile of your own for each new monster (its scene is the card's own, so
 * a Heisei card keeps its art), and the runtime walks the cursor over them. Each new monster stands in `slot`'s place
 * (a place no mode holds itself): with the cursor on its tile the game's own cursor is parked on that place, so the
 * game's timer, its pick and its battle bookkeeping stay the game's - and a pick there is the monster's: it gets
 * `on_pick(slot)` exactly as a claimed slot's pick (return 1 = taken; 0 lets the place's own battle run), and its
 * pm_roster_over gives the place's battle back, won or lost. A pick of the place's own tile is the place's own battle.
 * A monster lost is the one the game's city pick plays again. `page` names its nodes in the selection scene
 * (`PadSel_<folder>`: the Modes tab and the blocks write it, the card build adds `<page>_Lit`, `_Lock`, `_Done`,
 * `_Portrait` and its grey tile); `callout` (0 = silent) is played, through the game's own callout, as the cursor
 * lands on it. Several places may have new monsters; at most 5 fit the screen. Returns the monster's place in the
 * list (its names' order, 0..), or -1. pm_roster_more_leave takes the calling mode's monster `name` off; a place is
 * the game's alone again when no monster stands in it. pm_roster_start_after: how long to wait after on_pick before
 * showing the mode's start - the game's screen closing (the port's roster_start_after_ms). */
int pm_roster_more(unsigned slot, const char *name, const char *page, unsigned callout, int (*on_pick)(unsigned slot));
void pm_roster_more_leave(const char *name);
int pm_roster_more_count(void);
const char *pm_roster_more_picked(void);   /* inside on_pick: the name of the new monster picked (0 = a place's own pick) */
long pm_roster_start_after(void);
/* PAD-733: the count on the calling mode's new monster's tile, as the game's own places show theirs ("2/5": the hits
 * made of the hits needed), for the player up, until the game ends; written each time the selection screen opens (the
 * card build's `<page>_Prog`; a card without it shows nothing). of <= 0 shows none. 1 = kept; 0 when the calling mode
 * has no new monster on the screen. */
int pm_roster_more_progress(long done, long of);
/* PAD-733: the shots the calling mode's new monster blinks on the playfield while the selection screen's cursor is on
 * its tile, as the game's own battles blink theirs (yellow; every other shot's insert dark, the cabinet's left alone);
 * 0 = none, the game's lights as they are. 1 = kept; 0 when the calling mode has no new monster on the screen. */
int pm_roster_more_shots(uint64_t shots);
/* PAD-733: 1 while the selection screen a pick was taken on is still closing - start the picked mode on the first tick
 * this is 0, its start clip at once: the game's own battle is in its intro there. (The runtime watches the game's
 * display effects: the close is one, Premium/LE 1.16's 132; the port's roster_start_after_ms is the most it waits.) */
int pm_roster_closing(void);

/* ---- display priority (item 154 display; MODE_SDK.md "Display priority") ------------------
 * The game decides what is on its screen with PRIORITIES, on two levels: its DISPLAY EFFECTS
 * (152 on Godzilla, each with a priority 1-255: BATTLE IS LIT 177, a multiball's jackpot 184,
 * the tilt warning 241), one at a time, a higher one taking over and a lower one waiting; and,
 * inside its layered-display effect (priority 1), its LAYERED displays (the shot awards: LOOPS,
 * the Maser and powerline clips; the mode starts and totals), ranked the same way among
 * themselves. pm_display_priority makes your RUNNING mode, to that arbitration, a display of
 * `priority` (1-255, the display-effect scale): until you call it with 0, or your mode ends,
 *   - a display effect of the game's comes through only when its own priority beats `priority`
 *     (the battle select screen 196, the tilt warning 241); a lower one waits (BATTLE IS LIT
 *     177), or is refused, as it would be behind one of the game's own effects;
 *   - a layered display the game flags as a MODE START or TOTAL counts as one of the game's mode
 *     displays (priority 184): it comes through when that beats yours;
 *   - any other FULL-SCREEN layered display (LOOPS, combos, bonus) waits;
 *   - a FRAMED layered display (the Maser, powerline, building clips, drawn inside the score
 *     frame, under your screen) plays as the game layers it, except while your own clip plays.
 * A display that comes through covers your screen for its length; your screen is in view again
 * when it ends (nothing to call). Your clip stops being drawn the moment the game plays another
 * clip. 1 = held; 0 = the port has no display arbitration (PM_CAN_DISPLAY_PRIORITY), or your
 * mode is not the one running. */
#define PM_CAN_DISPLAY_PRIORITY 0x4000u   /* pm_display_priority (0x0100 is the roster's) */
int pm_display_priority(unsigned priority);
/* 1 while a display of the game's has the screen (an effect over the layered display, or a
 * layered foreground: your screen is under it); 0 otherwise. With no priority held (your mode
 * is not running: a qualification note) it looks at the game's display now (PAD-658). */
int pm_display_covered(void);
/* PAD-1464: 1 while the game's own start-of-game film plays (the video it shows over the whole glass when Start is
 * pressed: Uncanny X-Men 0.98's GameIntro, about 15 s, no flipper skips it), and in the first moment of a game before
 * the game has asked for it; 0 otherwise (a later ball, a later player, a title whose Start plays none). Every screen
 * of yours is under that film, so a menu, a screen or a clock at the game's start waits it out (the kit's menu does:
 * kit_menu). Found by the clip the game asks for as its game starts, on every Spike 2 build with clips. */
int pm_start_film(void);
/* PAD-2829: 1 while the game's start film plays or the player up is being asked about saved progress: something
 * else has the glass and the buttons at the game's start, so a menu of yours waits (the kit's does by itself). */
int pm_start_busy(void);
/* PAD-662: 1 while a screen of the game's own is on the glass under the HUD - a background of its layered display
 * other than the main play (Godzilla's city): a mode of the game's, a multiball, a qualifying screen like
 * Mechagodzilla's DEFENSE NEO BARRIER, any of them, listed or not. Its scene letters the game's words where a mode's
 * are (a title above the score panel, an instruction line under it, counters along the top), so a mode's words step
 * aside while it is up: the kit HUD moves its lines into the award line and hides its counters, a qualification note
 * goes into the award line, a mode's own screen is hidden. 0 when the game's own words are not up - the main play, a
 * mode's clip drawn in that screen's place (its words are not drawn then) - outside a game, or on a port without the
 * backdrop lines. Watched as drawn; cheap to call every tick. Unlike pm_aside it never ends or refuses a mode. */
int pm_game_words(void);
/* Your mode is over (as pm_end: another may begin at once) but its ENDING - a full-screen clip, its
 * total - should keep the screen: the display priority it holds stays for `ms` more, so an award of
 * the game's that waited through the mode does not take the one video surface from the ending clip.
 * The hold goes when the time is up, another mode begins, the ball or the game ends, or you call
 * pm_display_priority(0). 1 = ended (the hold kept if one was held); 0 = your mode was not running. */
int pm_end_holding(unsigned ms);

/* ---- the game's own rules: their shot handlers (item 160; MODE_SDK.md "Counts as") ----------
 * A rule the game shipped with (Godzilla's battle vs Ebirah, its tank attack multiball) is a
 * compiled object; the port names it (`rule <id> <vtable> <label>`) with the manager's get and
 * the slot numbers of its build. Its SHOT HANDLER tests the raw shot mask for fixed bits, so a
 * shot it does not know can only count for it by ARRIVING as the bit it tests. The runtime
 * wraps that vtable slot (the object's vtable is checked against the port first) and, from
 * stock.cfg beside the mode files (`counts_as <rule> <shot> -> <shot>`, re-read twice a
 * second), REPLACES a mapped dispatch with the target bit while that bit is lit in the rule's
 * own per-player mask - never ORed in, never once the rule has cleared it. The stand-in's
 * inserts are held (pm_lamp_*) while the target is lit. An empty table plays every rule stock.
 *
 * From C a mode may add rows, or take a rule's handler over entirely (item 161): a hook sees
 * every shot before the game's handler, may change *shot, and returns 1 to let the game's
 * handler run with it or 0 to keep it from running at all. Every call answers 0 (or -1) on a
 * port without `rule` lines (pm_can(PM_CAN_STOCK_RULES)). */
#define PM_CAN_STOCK_RULES  0x8000u   /* the port names rules, the manager's get and the shot slot */
typedef int (*pm_stock_shot_fn)(unsigned rule, uint64_t *shot, void *object);
int pm_stock_rule_count(void);                                  /* rules the port names */
int pm_stock_rule_at(int i, unsigned *id, const char **label);  /* the i-th; 1 = filled */
void *pm_stock_rule_object(unsigned rule);          /* the rule's object; 0 until the manager is built */
int pm_stock_rule_active(unsigned rule);            /* 1 / 0 for the player up; -1 unknown */
uint64_t pm_stock_rule_field(unsigned rule);        /* the rule's lit mask for the player up */
int pm_stock_rule_hook(unsigned rule, pm_stock_shot_fn fn);     /* 1 = the handler is wrapped and yours */
void pm_stock_rule_unhook(unsigned rule);           /* the wrap stays; it passes through again */
/* a counts-as row from C (kept across stock.cfg reloads); to = 0 removes the row for `from`.
 * `to` must be ONE bit outside `from`. 1 = the table now holds it. */
int pm_stock_counts_as(unsigned rule, uint64_t from, uint64_t to);

/* ---- a multiball of your own (item 167; MODE_SDK.md "A multiball of your own") ---------------
 * Every Spike 2 build shares the framework's ball code, and one call of it is how the game's
 * own multiballs put balls in play: "serve balls until `balls` are in play, with a ball save".
 * The port names it (`site multiball_serve`, found on every build by its code) beside the
 * framework's count of the balls in play (`site balls_in_play`). A mode calls it when it
 * starts; the game's trough and auto-launcher do the serving, its ball saver hands a drained
 * ball back for `ballsave_s` seconds, and the game's own end of ball comes only when the LAST
 * ball drains (the events, `.ball_end`, the bonus: all as the game's multiballs have them).
 * The game never knows the multiball is yours: its mode manager runs nothing for it, so its
 * own multiball display, jackpots and music stay off - the mode's screen, clip, sounds and
 * lights are what the player sees and hears.
 * pm_multiball_start: 1 = the game is serving; 0 = it refused (no game in play, a tilt, the
 * port lacks the call). `balls` is the TOTAL wanted in play, 2 to 6, cut to the balls the
 * machine has. pm_multiball_add asks for `n` more than are in play now (an add-a-ball).
 * pm_balls_in_play: the framework's count (2 or more during a multiball; while balls are being
 * served it answers the balls asked for); -1 when the port has no balls_in_play site. A mode
 * ends its multiball itself: when the count has been 1 for a couple of seconds after the ball
 * save is over (mode_file.c does exactly that). */
#define PM_CAN_MULTIBALL    0x10000u  /* pm_multiball_start / pm_multiball_add (and pm_balls_in_play) */
int pm_multiball_start(unsigned balls, unsigned ballsave_s);
int pm_multiball_add(unsigned n, unsigned ballsave_s);
int pm_balls_in_play(void);
/* A ball save on its own, with no multiball (MODE_SDK.md "A ball save of your own"). The game's
 * own one-ball saves (Godzilla's Planet X hurry-up: 10 s; its adjustment-timed mode-start save)
 * go through the same framework call as a multiball, asking for no more balls than are in play,
 * with a ball save: "serve balls until the count in play are in play, with a ball save". So
 * pm_ball_save asks exactly that: for `seconds` (1-120) a drained ball is served back and the
 * ball does not end. It needs what a multiball needs (PM_CAN_MULTIBALL). 1 = the save is on;
 * 0 = the game refused (no game in play, a tilt) or the port lacks the call. During the game's
 * own multiball it only lengthens that multiball's save (the framework keeps the longer). */
int pm_ball_save(unsigned seconds);
/* PAD-2743: a ball save with everything about it said (MODE_SDK.md "A ball save, light and all"). It is the game's own
 * save, as pm_ball_save's; the runtime runs the light, the limit and the launch on top. One at a time, whichever mode
 * started it; it goes on after that mode ends, until its time is up, pm_ball_saver_stop, the ball's end, or a tilt.
 * seconds: 1-120. grace_ms: a ball is still saved this long after the light is out (0-10000). flash_ms: the insert
 * blinks for the last of the time (0 = never). max_saves: this many balls, then it ends (0 = no limit). manual: 1 = a
 * saved ball waits in the shooter lane for the player. keep: 1 = one already running keeps its time and nothing
 * changes; 0 = it starts over with these. insert: the port's name for the light, or several with commas; 0 or "" = the
 * game's own shoot again insert, "none" = no light. rgb: its colour (0 = white).
 * pm_ball_saver: 1 = on (or kept), 0 = refused, the reason in mode.log.
 * pm_ball_saver_stop: the light blinks its last flash_ms and the grace follows, as when the time runs out; 1 = there
 *   was one. A save the game is giving, or a multiball's, is left as it is.
 * pm_ball_saver_left: ms until its light goes out; 0 = none.
 * pm_ball_save_on: 1 = a ball that drains now is given back, by this, any other ball save or the game's own.
 * pm_ball_saves: how many balls have been given back since power up, by any ball save. A multiball's own balls and a
 *   ball's first serve do not count. */
struct pm_ball_saver {
    unsigned seconds, grace_ms, flash_ms, max_saves;
    int manual, keep;
    const char *insert;
    unsigned rgb;
};
int pm_ball_saver(const struct pm_ball_saver *s);
int pm_ball_saver_stop(void);
unsigned pm_ball_saver_left(void);
int pm_ball_save_on(void);
unsigned pm_ball_saves(void);
/* PAD-1668: an extra ball for the player up, played as the game's own (its take-an-extra-ball count one higher: the
 * port's `site challenge_extra_ball`, or `data extra_ball_count`). 1 = given; 0 = no game, a tilt, nine waiting, or
 * not on this game. */
int pm_extra_ball(void);
/* PAD-733: drain to one ball - a multiball that ends with two or more balls still up (MODE_SDK.md "Drain to one
 * ball"). The game's flippers go dead (the flippers alone: pops, slings and the ball devices keep working) until the
 * balls drain; the last one's drain is a ball save's - the game serves it back to the shooter lane and the SAME ball
 * goes on (no bonus, no next ball). The flippers come back as that ball comes home, and in any case at the ball's
 * end, a tilt or the game's end (the game's own next ball brings them back then), and after 30 s. Call it as your
 * mode ends (in its end, before or after pm_end). 1 = started (or already draining); 0 = fewer than two balls are
 * in play, no game in play, a tilt, or the port names no flippers off/on (`site flippers_off` / `flippers_on`) or no
 * multiball serve. */
int pm_drain_to_one(void);
/* PAD-2078 round 21: every ball drains and none comes back. The flippers go dead and the ball save ends, as with
 * pm_drain_to_one, but the last ball is not served again: its drain ends the ball. For a mode that is over with the ball
 * (its .ball_end may keep the game waiting: pm_ball_end_hold). A ball waiting in the shooter lane cannot drain: it stays
 * there. 1 = they drain; 0 = no game, a tilt, no ball in play, or no flippers off/on here. A drain to one still running becomes this one. */
int pm_drain_all(void);

/* ---- the magnet (PAD-381; MODE_SDK.md "The magnet") ------------------------------------------
 * A grab with the playfield magnet, for `ms` milliseconds. You ask for a time and nothing else:
 * the powers are the operator's own magnet adjustments (draw power for the draw time, then hold
 * power), and the runtime decides whether you may and lets go by itself. It is a coil on 48 V, so
 * the limits are the runtime's and cannot be raised:
 *   - `ms` is clamped to 100..5000, the draw time included. The whole grab goes to the board as ONE
 *     command that ends by itself, and is never re-sent: if your mode, the runtime or the game
 *     stops, the magnet still lets go when that time is up.
 *   - only while your mode runs, in a game (not attract, not tilted), with the magnet not disabled
 *     in the settings, while none of the game's own magnet sequences runs, one grab at a time, 3 s
 *     from the end of one grab to the start of the next, at most 6 grabs a minute.
 *   - the runtime lets go at the grab's end, when you call pm_magnet_release, when your mode ends,
 *     when the ball ends, and when the game ends or tilts. If the game starts a magnet sequence of
 *     its own while you hold, yours steps aside and the game drives the magnet.
 *   - the grab runs as a game process of the runtime's that takes control of the magnet, as the
 *     game's own grabs do (without it the game switches the magnet off at once); if the game ends
 *     that process (a drain, a tilt), the magnet goes off the game's own way.
 * pm_magnet_grab: 1 = grabbing; 0 = refused (the reason is in mode.log). Godzilla only (the port's
 * `site coil_fire` and `value magnet_dev`); PM_CAN_COILS says whether this game has it. */
#define PM_CAN_COILS        0x200000u /* pm_magnet_grab / pm_magnet_release / pm_magnet_holding */
int pm_magnet_grab(unsigned ms);
void pm_magnet_release(void);
int pm_magnet_holding(void);
/* PAD-381: the same hold for any coil of that kind the port names (`text held_coils`; Godzilla Premium/LE:
 * "magnet" the Godzilla magnet, "mg_magnet" the Mechagodzilla magnet, "bridge" the bridge diverter), with
 * the same limits each: one command from a process of the runtime's that controls the coil, the coil's own
 * powers, at most 5000 ms, 3 s between holds, 6 a minute, never while the game uses it.
 * pm_magnet_grab(ms) is pm_coil_hold("magnet", ms). pm_coil_known: 1 when this game has that coil. */
int pm_coil_hold(const char *name, unsigned ms);
void pm_coil_release(const char *name);
int pm_coil_holding(const char *name);
int pm_coil_known(const char *name);

/* ---- the scoop (PAD-381; MODE_SDK.md "The scoop") ---------------------------------------------
 * Hold a ball that lands in the scoop for `ms` milliseconds while your mode runs, then let the game
 * kick it out. You ask for a time and nothing else: the kick-out is the game's own, at the operator's
 * SCOOP KICK POWER, with the game's own retries, and nothing here fires a coil. The game's own use of
 * a landing ball (its rules, a select screen) always comes first; your hold starts when it is done.
 *   - `ms` is 100..10000; 0 = no hold (and a ball held now goes). It applies to every ball that
 *     settles in the scoop while your mode runs.
 *   - the hold ends at its time, on pm_scoop_release, when your mode ends, and when the game ends or
 *     tilts.
 * pm_scoop_hold: 1 = set; 0 = not the running mode, or no PM_CAN_SCOOP on this game (the port's
 * `site scoop_handler`, `data scoop_slot`, `value scoop_event`). pm_scoop_holding: 1 while a ball is held. */
#define PM_CAN_SCOOP        0x100000u /* pm_scoop_hold / pm_scoop_release / pm_scoop_holding */
int pm_scoop_hold(unsigned ms);
void pm_scoop_release(void);
int pm_scoop_holding(void);
/* PAD-1801: a mode LIT to start at the scoop, not running yet, has the next ball that settles there held for it:
 * pm_scoop_lit(1) every tick while it is lit (1 = the scoop is its; 0 = another mode of ours has it lit, no game, or
 * no PM_CAN_SCOOP), pm_scoop_lit(0) to let it go. pm_scoop_lit_held: 1 = a ball is held there for it now - begin, and
 * ask for the screen game (PM_SG_WHEN_HELD) on the same tick: the ball stays held while that lasts. A ball held for a
 * lit mode that does not begin within a second goes out as usual. */
int pm_scoop_lit(int on);
int pm_scoop_lit_held(void);

/* ---- the shield platform (PAD-379) ---------------------------------------------------------------
 * Godzilla Premium/LE carries its three shield targets on a platform a motor turns. AWAY: the spinner
 * side faces the player and the shields cannot be reached from the flippers - the game's home, and
 * where most of its battles play. TOWARD: the shield targets face the flippers (parts of the game's
 * Mechagodzilla multiball). pm_shield asks the game's own motor to turn the platform: 1 = turning (it
 * takes about a second to get there) or already there; 0 = refused (an operator switched the motor off
 * in the adjustments) or not on this machine (a Pro: its shield targets are fixed and always face the
 * player; or the port has no shield lines). pm_shield_position says where it
 * is now: PM_SHIELD_AWAY or PM_SHIELD_TOWARD once it has stopped there, 0 while it turns (or before
 * the game has found it), -1 when there is no platform. A mode that turns it toward the player turns
 * it back AWAY when it ends - unless the game's own mode began, which then has the platform
 * (intricate_kit.h: kit_shields_in / kit_shields_out). An operator who switched the motor off in the
 * adjustments keeps it AWAY: pm_shield says 0 and the position stays AWAY.
 * PAD-392: the limits are the runtime's and cannot be raised - only while your mode runs, in a game, and
 * never while one of the game's own modes or multiballs runs (the game has the platform then); 1.5 s from
 * one move's start to the next, at most 12 moves a minute (0 = refused, the reason in mode.log). When
 * your mode ends, the ball ends, or the game ends or tilts, the runtime turns the platform back where it
 * was before your first move - unless the game has since turned it itself. PAD-409: from your first move
 * until then, the game's own background return of the platform to its resting place (every ~3 s) waits, so
 * it stays where you put it; the game's ball search and its own modes still move it.
 * pm_shield_keep turns it and KEEPS it there while your mode runs: the game's ball search swings the
 * platform and leaves it AWAY, so a platform found resting elsewhere for 1.5 s is turned back, within the
 * same limits. It is kept only while the game's own shield feature (on Godzilla: Mechagodzilla Shield)
 * sees no shots - your mode blocks the game's rules (PAD-398, the default) and does not keep that one
 * counting. While that feature counts, the game turns the platform back about 2 s after every move, and
 * pm_shield_keep turns it once and leaves it to the game. 1 = keeping it (0 = stop keeping; it stays where
 * it is); 0 = no platform or your mode is not running. */
#define PM_CAN_SHIELD       0x80000u  /* pm_shield / pm_shield_position / pm_shield_keep */
#define PM_SHIELD_AWAY      1
#define PM_SHIELD_TOWARD    2
int pm_shield(int where);
int pm_shield_position(void);
int pm_shield_keep(int where);

/* ---- the building (PAD-393) -----------------------------------------------------------------------
 * Godzilla Premium/LE's building rides a stepper. pm_building asks the game to move it to a FLOOR, 0 (where
 * the game keeps it at rest, beside its home switch) .. 3 (the furthest the game sends it), at the operator's own building speed settings: the
 * floors are the game's own, so nothing a mode asks can drive it past the travel the game itself uses.
 * The limits are the runtime's and cannot be raised:
 *   - only while your mode runs, in a game (not attract, not tilted); never while the building is busy
 *     (moving, homing, or one of the game's own building sequences runs), switched off in the settings
 *     (BUILDING STEPPER DISABLED) or faulted; 3 s from one move's start to the next; at most 6 a minute.
 *   - when your mode ends, the ball ends, or the game ends or tilts, the runtime puts the building back
 *     on the floor it was at before your first move - unless the game has since moved it itself.
 * pm_building: 1 = sent (or already there); 0 = refused (the reason is in mode.log) or no building on this
 * machine (a Pro, or a port without the building lines). pm_building_floor: the floor it is stopped at,
 * -2 while it moves (or before the game has homed it), -1 when there is no building. */
#define PM_CAN_BUILDING     0x400000u /* pm_building / pm_building_floor */
int pm_building(int floor);
int pm_building_floor(void);

/* ---- the game's own light shows (PAD-411) -----------------------------------------------------------
 * The game's playfield shows (a jackpot's, a multiball's start, the attract run's) are processes of its own:
 * each makes a lamp group, plays its layered light-language commands (several effects over the game's light
 * sets, with their delays and loops), sleeps through the show and stops every effect it started. The port
 * names them (`site show_<n>`, `text show_name_<n>`); pm_game_show(n) plays show n exactly that way - the
 * game's own process body, run as a process of the runtime's (`value show_proc`, an id the game never uses),
 * so its timing, its colours and its clean-up are the game's. One at a time: a new one replaces one still
 * playing. 1 = playing; 0 = refused (only while your mode runs, or in the first 2 s after it ended - its
 * ending's show; in a game; no such show; the reason in mode.log). A show keeps playing after your mode ends (an ending's show is meant to), but never longer than
 * 20 s - some of the game's run until stopped - and the ball ending stops it as it stops every process of the
 * game's. pm_game_show_stop ends it now: the game's own exit hook takes its lights away. pm_game_show_playing:
 * 1 while one plays. pm_game_shows: how many the port names (0 = none on this game). */
#define PM_CAN_GAME_SHOWS   0x800000u /* pm_game_show / pm_game_show_stop / pm_game_show_playing / pm_game_shows */
int pm_game_show(int n);
int pm_game_show_named(const char *name);   /* the same by the port's name for it (`text show_name_<n>`, any case) */
void pm_game_show_stop(void);
int pm_game_show_playing(void);
int pm_game_shows(void);
/* PAD-1476: any of the game's light shows by the game's OWN number for it (the numbers its own modes start them by:
 * the Modes tab lists them per mode), through its own show starter, stopped by its own "stop every show with this
 * number" (`site show_start`, `site show_stop_number`, `value show_count`). The same limits as pm_game_show (the
 * running mode, in a game, one at a time, not while the ball ends, 20 s at most); pm_game_show_named("#211") is
 * the same. pm_game_show_numbers: how many numbers the game's table has (0 = not on this game). */
int pm_game_show_number(int num);
int pm_game_show_numbers(void);

/* ---- the shaker (PAD-414, PAD-474; MODE_SDK.md "The shaker") ---------------------------------------
 * Godzilla Premium/LE can have a shaker motor in the cabinet (optional on a Premium, fitted on an LE), and so
 * can every other Spike 2 title with one (PAD-474: the port's shaker lines, read by shaker_lines.py).
 * pm_shake shakes it for `ms` at a `strength` through the game's own shake call - the one every shake of the
 * game's goes through - so the operator's SHAKER MOTOR setting always applies (off = nothing; a lower
 * setting cuts every shake shorter) and the board stops each shake by itself when its time is up. (Where the
 * game's call takes a kind of shake, not a time - Aerosmith, Guardians, Elvira, Sword of Rage - the runtime
 * sends the shake the way that call sends its own: the setting first, then one timed command at its power.)
 * `strength` is one the game uses: PM_SHAKE_HARD (0, its battle hits and jackpots) .. PM_SHAKE_SOFT (3,
 * its long rumbles); most titles shake at one strength only, PM_SHAKE_HARD. The limits are the runtime's and
 * cannot be raised:
 *   - `ms` is at least 100 and never longer than the game's own longest shake at that strength (Godzilla:
 *     1000 ms at 0 and 1, 5000 ms at 2 and 3; the port's `text shake_max_ms`).
 *   - only while your mode runs, in a game (not attract, not tilted); never with the shaker set to off (or
 *     none fitted), or while one of the game's own shakes runs; at most 30 s of the motor running in any minute
 *     (counted as it runs: a shake cut short counts what ran; PAD-670: the game's own shakes count too - the
 *     ceiling is the motor's, measured against the game's busiest minute, MODE_SDK.md). PAD-658: one of yours at a
 *     time, as the game's own call has it - a longer one takes the motor over, a shorter one is skipped (0).
 *   - the runtime stops your shake when the ball ends, or the game ends or tilts (and on pm_shake_stop) -
 *     unless the game has since asked for a shake of its own, which it leaves to run. PAD-658: your mode's end
 *     leaves it to run out (as pm_shake_outlast did for the ending one).
 * pm_shake_game plays one of the GAME's own shakes by name, as the program has it (the port's `text
 * shake_<name>` lines): on Godzilla "hit" (200 ms, hard: a battle's shot), "big_hit" (334 ms), "jackpot"
 * (500 ms, hard: every super jackpot), "rumble" (3000 ms, soft: O2 Destroyer), "multiball_start" (five
 * shakes over 4 s: the Godzilla Multiball start); on the other titles the one the game calls most in each
 * length: "tap", "short", "medium", "long", "rumble". Same limits; its steps are one shake (their span is what a
 * longer one is measured by).
 * pm_shake / pm_shake_game: 1 = shaking; 0 = refused (the reason is in mode.log) or no shaker on this
 * game's port (PM_CAN_SHAKER). pm_shaking: 1 while a shake of yours runs. */
#define PM_CAN_SHAKER       0x1000000u /* pm_shake / pm_shake_game / pm_shake_stop / pm_shaking / pm_shake_outlast */
#define PM_SHAKE_HARD       0
#define PM_SHAKE_STRONG     1
#define PM_SHAKE_MEDIUM     2
#define PM_SHAKE_SOFT       3
int pm_shake(unsigned ms, unsigned strength);
int pm_shake_game(const char *name);
void pm_shake_stop(void);
int pm_shaking(void);
/* A shake as your mode ENDS: call pm_shake or pm_shake_game, then pm_shake_outlast, then end the mode - the
 * end then leaves that one shake to run out (its own length); a ball end, game end or tilt still stops it. */
void pm_shake_outlast(void);

/* ---- the game's own mini-wizards (PAD-436; MODE_SDK.md "The game's own mini-wizards") ---------------------
 * James Bond LE 1.06 has four, each with its insert on the Right ramp: 1 Chaos at Crab Key (Dr. No), 2 Ahoy
 * Mr. Bond (From Russia With Love), 3 Goldfinger's Jackpot, 4 Duel on the Disco Volante (Thunderball). The game
 * lights them when a part (henchman, villain, Q Branch, gadget) is collected in all six films, and the Right
 * ramp starts the one selected. pm_game_wizard hands the player up one of them, the game's own way:
 *   PM_WIZARD_LIGHT  select it and light it: the game's start shot (the Right ramp) starts it
 *   PM_WIZARD_START  the same, then the game's own start of it at once - if the game would start one now (none
 *                    running, nothing of its own in the way: its own check); otherwise it stays lit and the
 *                    runtime starts it the moment the game would, that ball (then the start shot does)
 * Until the game starts it, it is the only one lit and the one selected (PAD-457): the game's own lighting and
 * its selection shots cannot hand the start shot another; what the game lit itself is lit again once it started.
 * Several handed over start in the order given. It runs the game's mode: its shots, lights, screens, sounds and
 * award, as when the game starts it. No mode of
 * yours has to be running, and one that is keeps running beside it. A wizard the player has played this game
 * plays again. PM_WIZARD_LIT (1): lit for the start shot; PM_WIZARD_STARTED (2); 0: not on this game, no game,
 * no such wizard (mode.log says which). pm_game_wizard_named: the same by the port's name for it (`text
 * wizard_name_<n>`, any case). pm_game_wizards: how many the port names (0 = none on this game).
 * PAD-473, the C++ titles (MODE_SDK.md "The game's own mini-wizards on the other titles"): the port names each one's
 * mode object, and PM_WIZARD_START calls its own START as the game's rules do - at once, or the moment none of the
 * game's own modes is in its way (nor a mode of yours holding them off), that ball (PM_WIZARD_WAITING, 3, until
 * then). PM_WIZARD_LIGHT starts the game's own mode that lights it for a start shot where it has one, and is a start
 * where it has none. The game's own rules still light and start them too. */
#define PM_CAN_GAME_WIZARDS 0x2000000u /* pm_game_wizard / pm_game_wizard_named / pm_game_wizards */
#define PM_WIZARD_LIGHT     0
#define PM_WIZARD_START     1
#define PM_WIZARD_LIT       1
#define PM_WIZARD_STARTED   2
#define PM_WIZARD_WAITING   3   /* PAD-473, the C++ titles: to start the moment nothing of the game's is in its way */
int pm_game_wizard(int n, int how);
int pm_game_wizard_named(const char *name, int how);
int pm_game_wizards(void);
/* PAD-457: claim one - this card's modes hand it out, so the game's own lighting (a part in all six films) leaves it
 * unlit from now on and it lights only when a mode hands it over; the game still lights the unclaimed ones. A mode
 * that hands one over claims it as it loads (a mode file's `game_wizard`, a blocks mode's init). 1 = claimed, 0 = not
 * on this game, no such wizard, or the port names no `site wizard_light` (then the game lights it too). */
int pm_game_wizard_claim(int n);
int pm_game_wizard_claim_named(const char *name);
/* PAD-503: the game's own check before it starts one of its mini-wizards (Bond: none of them running, no henchman,
 * villain or Q Branch mode, no Victory Laps - the port's `site wizard_way`). 1 = nothing of the game's is in the way,
 * 0 = something is, -1 = no game, or this game's port names no such check. From a tick, shot or event callback (the
 * game's own thread). A blocks mode lit at a shot (Light the mode at) waits on it, as the game's own mini-wizards do. */
int pm_game_wizard_way(void);
/* PAD-503: a mode lit at a shot claims it, renewed every tick while it would start there now (the player up's, nothing
 * of its own or the game's in its way; 0 = no claim). A hit on a claimed shot's switch holds the game's own mode starts
 * off (the ones the port's block_start lines hook) while the game handles that switch, so the shot starts the lit mode
 * and not, on James Bond's Right ramp, one of the game's henchman or villain modes. A claim not renewed for 250 ms is
 * gone; one of your modes beginning ends a hold. Shots from switches only (the port's switch lines). 1 = claimed. */
int pm_lit_claim(uint64_t shots);
/* PAD-1404: a menu's buttons to itself (MODE_SDK.md "A menu picked with the flippers"). The switches behind the button
 * shots in `shots` (pm_shot("Left flipper button") ...: the card's buttons.cfg, PAD-1403, or the port's own `switch`
 * lines for them, Godzilla's) are held back from the game
 * while you ask - Start adds no player, Action launches no ball, a flipper press changes no lanes - and your button
 * shots still come for every press. Ask again every tick while you want them: an ask not renewed for 500 ms lapses,
 * and pm_button_hide(0) ends it at once; each switch is the game's again from its next press or release. The flippers
 * themselves still flip (the node boards fire them). The number of switches held back; 0 = none (no button shot in
 * `shots`, not in a game, or a build whose switch drain the runtime cannot hide from: the game sees them too). */
int pm_button_hide(uint64_t shots);
/* PAD-2829: the same hold for a game that gives its flipper buttons no shots (most Spike 3 builds): `which` is the
 * buttons pm_input() reads, 1u << PM_BTN_LEFT and so on. Renewed every tick, ended by pm_input_hide(0) and answered
 * just as pm_button_hide is (there is one hold: the last of the two asked is the one that stands). */
int pm_input_hide(unsigned which);

/* ---- PAD-1656: the cabinet buttons as levels (MODE_SDK.md "The buttons right now") ---------------------------------
 * The button shots above say that something happened; a game played on the screen (a video mode) asks what the
 * buttons are doing NOW: is the left flipper button down this step, how long has Action been held, how fast is it
 * being mashed, are the flippers being alternated. pm_input() answers, filled once a step (each tick, before your
 * .tick runs) from the same press and release edges the button shots count (the framework's switch drain, PAD-1403):
 *
 *   const struct pm_input *in = pm_input();
 *   if (in->b[PM_BTN_ACTION].down && in->b[PM_BTN_ACTION].held_steps > 30) ...   held half a second
 *   if (in->b[PM_BTN_LEFT].pressed) ...                                            a press this step
 *   meter += in->alt_step;                                                         flippers alternated this step
 *
 * pressed / released COUNT the edges this step, so a tap shorter than a step reads pressed 1, released 1, down 0
 * (never lost), and a mash faster than the steps still counts every press. held_steps is 1 on the step the button
 * goes down and counts on while it stays down; a release and a new press in one step start it again at 1. per_sec
 * is the presses in the last second (a mash at 8 a second reads 8). An alternation is a flipper button press that is
 * the OTHER flipper from the flipper press before it (L R L R = 3), counted in the order the drain saw them. Only
 * while a game is played: out of one every button reads up and nothing counts. presses and alternations count up
 * from the game's start, pm_input_reset() or pm_screen_game(1). A button the game has not (three titles have no
 * Action button), or a build whose buttons cannot be read, reads known 0 and never moves. Spike 2 only for now. */
#define PM_BTN_LEFT   0
#define PM_BTN_RIGHT  1
#define PM_BTN_ACTION 2
#define PM_BTN_START  3
#define PM_BTN_N      4
struct pm_button_level {
    unsigned char known;              /* 1 = this game has the button and the runtime reads it */
    unsigned char down;               /* held now */
    unsigned char pressed;            /* presses this step (0 = none) */
    unsigned char released;           /* releases this step */
    unsigned held_steps;              /* steps it has been down, 1 on the step it went down; 0 while up */
    unsigned held_ms;                 /* milliseconds since its press, timed from the switch edge itself (a slow
                                       * frame does not stretch it) */
    unsigned last_hold_ms;            /* how long the last press was held, set at its release, edge to edge (a tap
                                       * inside one step too) */
    unsigned per_sec;                 /* presses in the last second: the mash rate */
    unsigned presses;                 /* presses since the game began, pm_input_reset or pm_screen_game(1) */
};
struct pm_input {
    struct pm_button_level b[PM_BTN_N];
    unsigned long step;               /* steps filled so far (one a tick) */
    unsigned alternations;            /* flipper presses that were the other flipper from the one before */
    unsigned alt_step;                /* of those, this step */
    unsigned alt_per_sec;             /* in the last second */
    unsigned long press_ms[PM_BTN_N]; /* PAD-2844: pm_ms() at each button's last press, timed as its switch closed and
                                       * not at the step that saw it: two presses in one step still have an order */
};
const struct pm_input *pm_input(void);   /* never 0 */
/* PAD-1660: the coin door's Service Select pressed in a game opens the service menu while the game goes on (Spike 2:
 * the game still reads as in a game). A mode that covers the screen (a video mode) ends when this count moves.
 * pm_service_known: 1 when the build named the switch (buttons.cfg `input service <id>`), else it never moves. */
unsigned pm_service_presses(void);
int pm_service_known(void);
void pm_input_reset(void);               /* presses, alternations and the last second's counts back to 0 */

/* ---- PAD-1656: screen game state (MODE_SDK.md "A game on the screen") -------------------------------------------
 * While a game plays on the screen the pinball game must wait. pm_screen_game(1) puts it there, for the calling mode
 * (running, base or layer, in a game), wrapping what the SDK already has:
 *   PM_SG_BUTTONS   the flipper buttons, Action and Start are hidden from the game (pm_button_hide's hider, held for
 *                   you while it lasts: Start adds no player, Action launches no ball, a flipper press changes no
 *                   lanes) - pm_input and your button shots still see every press;
 *   PM_SG_FLIPPERS  the flippers are dead (the game's all-flippers off; slings, pops and ball devices play on);
 *   PM_SG_BALL      a ball in the scoop, or one that lands there, is held (past pm_scoop_hold's 10 s, for as long as
 *                   it lasts, up to PM_SG_MAX_MS); a ball waiting in the shooter lane stays there, since Action is
 *                   the game's no more (a cabinet's manual plunger is the player's own hand), and a ball the game
 *                   would launch by itself (a ball save's serve, a ball left in the lane past the game's own time)
 *                   stays too: the auto plunger does not fire for the game while it lasts. Begun with the ball in
 *                   play, a ball the game serves to the lane meanwhile is held the same way. Left with it still
 *                   there, Action or the plunger launches it;
 *   PM_SG_SEARCH    the game's ball search is put off every step, as its own holds put it off;
 *   PM_SG_CLOCK     the other modes of yours that run (the base under a layer, the layers beside it) read pm_paused()
 *                   1: their clocks wait, they score nothing (mode_file.c's modes do so by themselves). Your own clock
 *                   is yours to stop: pm_screen_game_on() says it lasts.
 * It returns the PM_SG_ bits that took (0 = refused: not the running mode, no game, a tilt, or another mode has it;
 * a part this port lacks is simply missing from the bits). pm_screen_game(0) leaves it and puts all of it back: the
 * buttons are the game's from their next press or release, the flippers on (unless the game or a mode has them off
 * for its own reason), the ball let go (the game kicks it out), the search's own countdown from its whole time. It
 * is left by itself, all of it given back, when the mode ends (pm_end, or ended from outside), the game ends, the
 * ball tilts, or PM_SG_MAX_MS pass. Returns the bits given back. Spike 2 only for now. */
#define PM_SG_BUTTONS   0x01u
#define PM_SG_FLIPPERS  0x02u
#define PM_SG_BALL      0x04u
#define PM_SG_SEARCH    0x08u
#define PM_SG_CLOCK     0x10u
#define PM_SG_MAX_MS    300000u
/* PAD-1785: pm_screen_game(PM_SG_WHEN_HELD) begins it only while the ball is held (pm_ball_held: in the scoop or the
 * shooter lane, one ball in play). With the ball rolling it begins nothing and answers PM_SG_WAITING: the flippers and
 * buttons stay the player's, and while you go on asking (every tick; a second without an ask ends the wait) a ball
 * that lands in the scoop is held for you. The call that finds the ball held begins it as pm_screen_game(1) does. A
 * port that can tell neither (pm_ball_held -1) begins it at once. A mode that begins its screen game mid-ball (a
 * video mode a mystery award asks for) asks this way: flippers taken from a rolling ball drain it. */
#define PM_SG_WHEN_HELD 2
#define PM_SG_WAITING   0x20u
unsigned pm_screen_game(int on);
/* PAD-1785: where the ball is: PM_HELD_SCOOP held in the scoop, PM_HELD_LANE waiting in the shooter lane, 0 in play
 * (or more than one ball in play, or no game), -1 when this port knows neither its scoop nor its shooter lane. */
#define PM_HELD_SCOOP   1
#define PM_HELD_LANE    2
int pm_ball_held(void);
int pm_screen_game_on(void);             /* 1 while a mode of yours has the game in screen game state */
/* 1 while a ball waits in the shooter lane (the game's launch flag, or its shooter lane switch as the switch drain
 * has it), 0 when none does, -1 where the port knows neither. A video mode that starts as the ball is served calls
 * pm_screen_game(1) on the first step this reads 1: the game's own launch (Rush, Godzilla: ~0.5 s after the serve)
 * is held from then on. */
int pm_ball_in_shooter_lane(void);
/* PAD-2078 round 13: the ball kept in the trough. pm_trough_hold(1), for the mode that has the whole game (pm_own_game),
 * makes a drain stay in the trough: the game's drain is answered as handled, so it serves no ball and ends no ball, and
 * a drain to one arms no ball save. A ball save already running still serves. The next serve the mode asks for
 * (pm_ball_save, pm_multiball_start) brings a ball back out; pm_trough_hold(0) gives the drain back to the game.
 * 1 = set (0 refused: not the whole game's mode, no game, a tilt, or no drain hook). Given back by itself when the mode
 * ends or gives the game back. pm_trough_kept: 1 while the hold is on and no ball is in play. Spike 2 only. */
int pm_trough_hold(int on);
int pm_trough_kept(void);
/* PAD-2844: 1 when a ball kept in the trough can end there. pm_challenge_end_ball / _end_game with pm_trough_kept()
 * then end the ball (and the game) with none served; keep the hold on and serve nothing. 0: let the hold go and serve
 * the ball first, as before. */
int pm_trough_end_known(void);
/* PAD-2792: a ball waiting in the shooter lane sent out by the mode, a screen game's hold on the plunger or not. 1 = the
 * game was asked to launch it (call it at every tick until pm_ball_in_shooter_lane() reads 0), 0 = no ball waits, no game
 * or a tilt, -1 = this port names no launch. With the flippers off and the trough held it drains and stays home. */
int pm_lane_launch(void);
/* PAD-2792: the ball save running now, whoever asked for it: milliseconds left, 0 = none, -1 = this port cannot tell;
 * and its end at once (1 = none runs any more, 0 = this port cannot). A ball already being served still comes. */
long pm_ball_save_left(void);
int pm_ball_save_end(void);

#ifdef PM_INPUT_FOLD
/* PAD-1656: the one step of the input block, shared by the runtime and the desk harness (and lifted by the tests):
 * presses[k] / releases[k] the edges since the last step, level[k] held now, known[k], alts the alternations since
 * the last step, now the step's ms; press_ms[k] / release_ms[k] the ms of the button's latest press / release edge
 * (0, or a null array: not known - the step's own ms stands in). No allocation, no libc. */
#define PM__IN_RING 32
struct pm__input_hist {
    unsigned long down_at[PM_BTN_N];
    unsigned long press_at[PM_BTN_N][PM__IN_RING];
    unsigned press_w[PM_BTN_N];
    unsigned long alt_at[PM__IN_RING];
    unsigned alt_w;
};
static inline unsigned pm__in_last_second(const unsigned long *ring, unsigned w, unsigned long now)
{
    unsigned i, n = 0, have = w < PM__IN_RING ? w : PM__IN_RING;
    for (i = 0; i < have; i++)
        if (now - ring[i] < 1000ul) n++;
    return n;
}
static inline void pm__input_reset(struct pm_input *in, struct pm__input_hist *h)
{
    int k;
    for (k = 0; k < PM_BTN_N; k++) in->b[k].presses = 0, in->b[k].per_sec = 0, h->press_w[k] = 0;
    in->alternations = in->alt_step = in->alt_per_sec = 0;
    h->alt_w = 0;
}
static inline void pm__input_fold(struct pm_input *in, struct pm__input_hist *h, const unsigned *presses,
                           const unsigned *releases, const int *level, const int *known, unsigned alts,
                           unsigned long now, const unsigned long *press_ms, const unsigned long *release_ms)
{
    int k;
    unsigned j;
    in->step++;
    for (k = 0; k < PM_BTN_N; k++) {
        struct pm_button_level *b = &in->b[k];
        unsigned dp = known[k] ? presses[k] : 0u, dr = known[k] ? releases[k] : 0u;
        int was = b->down, now_down = known[k] && level[k];
        /* PAD-1656: hold times from the edges (Led Zeppelin Pro under a busy rig: a 153 ms tap read 216 ms by the
         * steps that saw it, the step after its release coming 85 ms late) */
        unsigned long pt = press_ms && press_ms[k] && press_ms[k] <= now ? press_ms[k] : now;
        unsigned long rt = release_ms && release_ms[k] && release_ms[k] <= now ? release_ms[k] : now;
        unsigned long from = dp && rt > pt ? pt : was ? h->down_at[k] : rt;   /* the press the release ended */
        b->known = (unsigned char)(known[k] != 0);
        b->pressed = (unsigned char)(dp > 255u ? 255u : dp);
        b->released = (unsigned char)(dr > 255u ? 255u : dr);
        if (dp) in->press_ms[k] = pt;
        if (dr) b->last_hold_ms = rt > from ? (unsigned)(rt - from) : 0u;   /* a tap in one step: its own edges */
        b->down = (unsigned char)(now_down != 0);
        if (!now_down) b->held_steps = 0, b->held_ms = 0;
        else if (dp || !was) { h->down_at[k] = dp ? pt : now; b->held_steps = 1; b->held_ms = (unsigned)(now - h->down_at[k]); }
        else { b->held_steps++; b->held_ms = (unsigned)(now - h->down_at[k]); }
        b->presses += dp;
        for (j = 0; j < dp && j < PM__IN_RING; j++) h->press_at[k][h->press_w[k]++ % PM__IN_RING] = now;
        if (h->press_w[k] >= 2u * PM__IN_RING) h->press_w[k] = PM__IN_RING + h->press_w[k] % PM__IN_RING;
        b->per_sec = pm__in_last_second(h->press_at[k], h->press_w[k], now);
    }
    in->alt_step = alts;
    in->alternations += alts;
    for (j = 0; j < alts && j < PM__IN_RING; j++) h->alt_at[h->alt_w++ % PM__IN_RING] = now;
    if (h->alt_w >= 2u * PM__IN_RING) h->alt_w = PM__IN_RING + h->alt_w % PM__IN_RING;
    in->alt_per_sec = pm__in_last_second(h->alt_at, h->alt_w, now);
}
#endif

/* ---- the game's own status bar (PAD-521; MODE_SDK.md "The game's status bar") ------------------------------------
 * James Bond LE shows each of its own modes in a coloured bar under the TV: the mode's name, the bar in the mode's
 * colour, and its clock as a progress wipe draining along it (Goldfinger's Jackpot: gold). pm_status_bar puts a mode
 * of yours there the same way: `words` (shown in the game's own lettering, so capitals), `rgb` (PM_RGB) and
 * `percent` 0-100 of the wipe (-1 = no wipe). Call it again to change any of them (cheap when nothing changed).
 * NULL or "" gives the bar back as it was. The runtime keeps it up while you hold it (a game display that hides it
 * is answered on the next tick) and gives it back by itself when the game is over. 1 = shown; 0 = this game's port
 * names no status bar (pm_can(PM_CAN_STATUS_BAR)), or the game has none yet. */
#define PM_CAN_STATUS_BAR   0x4000000u /* pm_status_bar */
int pm_status_bar(const char *words, unsigned rgb, int percent);

/* ---- the Bond Women multiplier (PAD-889; title specific: James Bond LE and Pro 1.06) --------------------------------
 * The game's own 2X-7X: each Bond Woman the player collects adds one (2X at the first, 7X at the sixth), and the
 * multiplier then runs for a time of its own. While it runs the game counts it into its playfield multiplier, which
 * pm_score_add's points go through - a mode's points are already multiplied by it, as the game's own are. This says
 * what it is now: the game's own answer (`site bond_women_mult`, its getter), 1 when none runs or the port names none
 * (the 60th Anniversary builds have no Bond Women). From a tick, shot or event callback (the game's own thread). */
unsigned pm_bond_women_mult(void);

/* ---- the game's Challenge list (PAD-615, PAD-619; title specific: Bond, Stranger Things, Rush, Sword of Rage) -
 * A Player Challenge game: the player picks one of the game's challenges as the game starts and plays it on one
 * ball, the game ending at that ball's end. A mode can CLAIM one of the challenges (slot 0.. in the order of the
 * game's menu; Bond: 0 Chaos at Crab Key, 1 Ahoy Mr. Bond, 2 Goldfinger's Jackpot, 3 Duel on the Disco Volante,
 * 4 Her Majesty's Secret Service): when a challenge game with that pick reaches its ball's start, the game's own
 * challenge does not start and on_pick(slot) runs instead, on the game's thread, at the moment it would have
 * started. on_pick returns 1 when it took the pick (start your mode: pm_begin from the next tick) and 0 to let the
 * game's own run. The menu cannot grow: a mode takes a challenge's place, under that challenge's name. A claim
 * holds until released, game after game; one mode per challenge. A challenge game a mode takes is one ball. */
#define PM_CAN_CHALLENGE    0x8000000u /* pm_challenge_claim */
int pm_challenge_slots(void);                                        /* 0 when the port names no challenges */
const char *pm_challenge_name(unsigned slot);                        /* "Ahoy Mr. Bond", or 0 */
int pm_challenge_named(const char *name);                            /* its slot, any case, or -1 */
int pm_challenge_claim(unsigned slot, int (*on_pick)(unsigned slot)); /* 1 = claimed */
void pm_challenge_release(unsigned slot);             /* a challenge claimed, or one added below */
/* The game's own start menu (CHOOSE YOUR MODE OF PLAY, both flipper buttons held in attract; PAD-619: every build
 * of Bond's generation) lists the challenges one entry at a time, CHALLENGE over the name. Where the port names it:
 * pm_challenge_title shows `words` (in capitals) in place of the name of a challenge the calling mode holds, and
 * pm_challenge_add puts a challenge of the mode's own in the menu, after the game's: picked, the game makes a
 * one-ball challenge game of it (challenge 0's, whose own start does not run, or the plain one) and on_pick(slot) runs
 * at the ball's start, as for a claimed one. It returns the new one's slot (16 and
 * up; pm_challenge_name gives its words) or -1. The menu has room for a few (Bond: 9, 7 of them the game's): as many
 * as fit are shown; the rest are logged. */
#define PM_CAN_CHALLENGE_MENU 0x0400u /* pm_challenge_title / pm_challenge_add */
int pm_challenge_menu(void);                                         /* 1 = the start menu is ours to change */
int pm_challenge_title(unsigned slot, const char *words);            /* 1 = shown; the holder only */
int pm_challenge_add(const char *words, int (*on_pick)(unsigned slot)); /* its slot, or -1 */
/* PAD-1715: a challenge the calling mode added goes in the folder `words` (in capitals; "" or 0 takes it out). Where
 * the menu's one MODE CHALLENGE entry steps through the modes' own (Godzilla), a folder is ONE step there, under its
 * own name: Start (or Action) on it opens it - no game begins - and the flippers step through its modes, past either
 * end back out to the folder; Start on one of them begins it. Where the game's start cannot be held back the folder's
 * modes are steps of their own as before. */
int pm_challenge_folder(unsigned slot, const char *words);           /* 1 = set; the adder only */
/* PAD-2078 round 20: the challenge `slot` is another version of the challenge `base` (both the mode's own): the start menu
 * shows base, Action on it opens NORMAL and the versions' words (at most 23 letters), the flippers walk them, Action
 * takes one, Start begins it; none taken: base. Where the menu has no such step, slot stays an entry of its own. No
 * words: undone */
int pm_challenge_version(unsigned slot, unsigned base, const char *words);   /* 1 = set; the adder only (0: its map place) */
/* PAD-643: a challenge game's ball waits in the shooter lane as the mode starts. Where the port names the game's
 * launch (pm_ball_launch_known), the runtime launches it for the player - by default once the mode's start clip is
 * over; pm_challenge_launch(slot, ms) changes that for a challenge the calling mode holds or added: ms after the mode
 * began, or PM_LAUNCH_PLAYER (the player launches it). And the game's own ball-start work it leaves out of every
 * challenge game (the port's challenge_plain sites: Bond's skill shot, with the left flipper button's loop at the
 * launch) runs in a mode's challenge game as at a standard ball's start. */
#define PM_LAUNCH_CLIP    0
#define PM_LAUNCH_PLAYER  (-1)
int pm_challenge_launch(unsigned slot, int ms);                     /* 1 = set; the holder only */
int pm_ball_launch_known(void);                                      /* 1 = the port names the game's launch */
/* PAD-2078: a challenge game serves its ball as the ball starts, before the mode that took the pick has begun. A mode
 * with screens of its own first (a fighter pick, an intro) keeps that ball back: pm_challenge_hold_serve(slot, 1) for an
 * own challenge it added (from on_init, after pm_challenge_add), and the ball start's serve is not made while that
 * challenge is the pick; pm_challenge_serve() makes it (from the game's next bus call) when the mode is ready - 1 = a
 * serve was owed and now comes. pm_challenge_serve_owed: 1 while one is kept back. Needs the port's `site serve_ball`.
 * pm_challenge_end_ball() ends the challenge game's ball the game's own way while your mode runs on, so your screen
 * stays up to the game's end: from your tick, the game's "end this ball now" (flippers off, the ball drains, no bonus,
 * then game over and its high scores); from your .ball_end, the ball now ending plays no bonus. Call pm_end once
 * pm_in_game() is 0. 1 = done; 0 = not your mode's challenge game, or the port cannot (then pm_end ends it as before). */
int pm_challenge_hold_serve(unsigned slot, int on);                 /* 1 = set; the adder only */
int pm_challenge_serve(void);
int pm_challenge_serve_owed(void);
/* PAD-2844: the challenge *slot* (this mode's own, its serve held) is for *n* players: each next one who is logged in
 * (Insider Connected) joins by the game's own add, as their Start would. 0 where the port names no add. */
int pm_challenge_seats(unsigned slot, unsigned n);
int pm_challenge_end_ball(void);
/* PAD-2222: pm_challenge_end_game() ends it as pm_challenge_end_ball does, and the game with it for every player: in a
 * game of 2-4 (the Split Flipper Battle's two fighters, logged in as players 1 and 2) no later player's ball comes and
 * the challenge's pick is not played again for them. The game's player change alone sees the players up to this one,
 * its bonus, match and high scores see them all (PAD-2792); a port with no `data coop_players`: each later player's ball ends as it starts, with no bonus. 1 = done, 0 as
 * pm_challenge_end_ball. pm_players(): the game's count of players now (1-4), 0 when the port does not name it. */
int pm_challenge_end_game(void);
unsigned pm_players(void);
/* PAD-2078 round 6: the value now of a service menu row the Write added for a mode, named by its cfg file beside the
 * runtime (e.g. "battleidle.cfg": BATTLE AUTO QUIT, seconds); *fallback* when the card has no such row. */
int pm_cfg_setting(const char *name, int fallback);

/* ---- the end of a ball held for a mode's total (PAD-622; MODE_SDK.md "Holding the end of a ball") ------------
 * The game's own mini-wizards (James Bond) show their TOTAL when the ball drains in one, and the game's end of ball
 * (its bonus, the next ball, a challenge game's end) waits for it. Called from your .ball_end, pm_ball_end_hold
 * does the same for your mode: once every mode's .ball_end has run, the game's end of ball waits up to `ms` (the
 * longest any mode asked; 10000 at most, 45000 for the mode that has the whole game), the game's own process sleeping a tick at a time as the scoop's hold does.
 * Your tick goes on meanwhile, so the total you show then is drawn. The hold ends at its time, on
 * pm_ball_end_release (from your tick), or at once on a tilted ball. 1 = it will hold; 0 = not from .ball_end, a
 * tilted ball, or no PM_CAN_BALL_END_HOLD (the port's `site proc_sleep`). pm_ball_end_holding: 1 from the ask until
 * the game's end of ball goes on (watch it from your tick to take the total down then). The flippers are off for the
 * hold, as at the game's own end of ball (PAD-1521; the port's flippers_off), and the game's next ball brings them back. */
#define PM_CAN_BALL_END_HOLD 0x0800u  /* pm_ball_end_hold / pm_ball_end_release / pm_ball_end_holding */
int pm_ball_end_hold(unsigned ms);
void pm_ball_end_release(void);
int pm_ball_end_holding(void);

/* ---- a mode in the place of one of the game's own modes (PAD-710; MODE_SDK.md "A mode in the place of one of the
 * game's") ----------------------------------------------------------------------------------------------------------
 * The game's modes the port names a start of (`text block_name_<id>`, the ids pm_block_list takes) are the ones a mode
 * can take the place of. A mode CLAIMS one: when the game starts it (a rule of the game's, as the player earns it),
 * its start does not run and on_start(id) runs instead, on the game's thread, at that moment. on_start returns 1 when
 * it took it (start your mode: pm_begin from the next tick) and 0 to let the game's own start. Not while another mode
 * of ours runs (pm_block_game_modes decides then). A claim holds until released; one mode per game mode.
 * Where the port names the game's mode framework (every C++ title), the mode COUNTS AS the game's mode it replaced:
 * at the take, what the game's own START writes for its bookkeeping (its start count, its STARTED audit where the
 * game keeps one; the mode itself does not run), and at pm_place_over(won) the game's own STOP of it with the
 * outcome - won (1) = completed, as when the player completes the game's mode: its COMPLETED audit, its wins, and the
 * wizards and unlocks the game gates on it; lost (0) = as when the player loses it. A mode that never calls it at the
 * end of the ball it took the place in counts as lost. On a plain-C title (no mode class) it counts through the
 * mode's own books the port names: its STARTED audit and PLAYED flag at the take, its COMPLETED flag and audit when
 * completed. pm_place_counts(id): 1 when it counts as id here. */
#define PM_CAN_PLACE        0x10000000u /* pm_place_claim */
int pm_place_claim(unsigned id, int (*on_start)(unsigned id));   /* 1 = claimed */
void pm_place_release(unsigned id);
int pm_place_counts(unsigned id);                                /* 1 = it counts as the game's mode id */
const char *pm_game_mode_name(unsigned id);                      /* "Hoth I" (the port's name), or 0 */
void pm_place_over(int won);                                     /* the mode that took the place ends */
/* PAD-2005: hand the place back - the game's own mode starts after all, as if never taken. pm_place_passable(id) on a
 * claimed id first (as it loads): the take then holds the game's STARTED notice back until the mode in its place ends,
 * so a pass counts the start once. pm_place_pass() runs the game's START for the place the player up's mode holds (call
 * it from the tick, not from on_start; end your own mode first or the game's mode gives way to it): 1 = it ran, 0 =
 * nothing held or it cannot here (a plain-C title's start takes arguments of its own): end it with pm_place_over. */
void pm_place_passable(unsigned id);
int pm_place_pass(void);
int pm_game_mode_start(unsigned id);  /* for a test: the game's START of mode id, as its rules call it (a plain-C
                                         start only while claimed: the claim refuses it); 1 = called */
/* PAD-768: a battle picked on the game's selection screen wins over the game's own modes running then (David: "Anything
 * from the Kaiju Battle select screen should override the mini modes"): each of them running for the player up that
 * ours would give way to (Godzilla's Jet Fighter Attack) is ended through its own STOP, lost, as its clock running out
 * would, its TOTAL screen skipped (its points are in the score already; the port's `stock_award_at` /
 * `battle_total_at`) - never a multiball, a battle, or one the port names beside ours (`text stock_any_beside`). Called by the
 * blocks and mode files as a pick's mode starts. `why` is for the log. The number ended; -1 = the port cannot (no mode
 * framework STOP, or its "a mode is active" query is not the known shape). */
int pm_game_modes_end(const char *why);

/* ---- the game's own modes the player has completed (PAD-747; MODE_SDK.md "The game's modes completed") -------------
 * The runtime keeps, for each player, which of the game's modes (the ids pm_block_list takes) the player has completed
 * this game, as the game records it: a C++ title's mode STOP entered with "completed", a plain-C title's COMPLETED
 * audit or flag. A new game forgets it. pm_game_mode_done(id): 1 completed by the player up, 0 not yet, -1 the runtime
 * cannot see that one's completion here. pm_game_modes_done(ids, n): how many of those n ids (n = 0: every one it can
 * see) the player up has completed this game; -1 when it can see none of them. A mode of yours in one's place that
 * ends won (pm_place_over(1)) counts as that mode completed. */
#define PM_CAN_GAME_DONE    0x20000000u /* pm_game_mode_done / pm_game_modes_done */
int pm_game_mode_done(unsigned id);
int pm_game_mode_done_seen(unsigned id);                         /* 1 = its completion is seen here */
int pm_game_modes_done(const unsigned char *ids, unsigned n);

/* ---- a mode that runs WITH one of the game's own modes: its intro and outro (PAD-1537) -----------------------------
 * pm_game_mode_follow(id, &starts, &stops): what the runtime sees of the game's mode id - 1 its start (the game's START
 * going ahead: not taken by a mode in its place, not held off), 2 its every stop (a C++ title's STOP, any outcome), 4
 * its stop only when it is completed (a plain-C title's COMPLETED audit or flag); 0 = none, or not a mode the port
 * names. starts / stops (may be 0): how many of each this boot, counted on the game's thread - a change is the edge. */
int pm_game_mode_follow(unsigned id, unsigned *starts, unsigned *stops);
int pm_clip_swap_next(const char *ours, unsigned ms);   /* every one-shot clip the game plays in the next ms (400
                                                          when 0) plays `ours`, a clip of the video bank; 1 = armed */
int pm_game_mode_stop(unsigned id, int won);   /* for a test: the game's STOP of its mode id (C++ titles), as its clock
                                                  running out calls it, while it runs for the player up; 1 = called */

/* ---- spare switches and driver outputs (PAD-826; MODE_SDK.md "Spare switches and outputs") -------------------------
 * For hardware a mod ADDS: a switch wired to a node board input the game has no switch on, a coil, flasher or toy
 * wired to a driver output the game never fires. Both are named by the board's own numbers: the node (8, 9 ... as the
 * switch list names it) and, for a switch, its input bit 0..63 (the switch list's `bit`), for an output its number
 * 0..8. The runtime reads the game's own tables live and takes ONLY what nothing of the game's uses: an input with no
 * switch of the game's, an output with no coil of the game's (on a board that drives coils). Anything else is
 * refused, said in mode.log, and never touched.
 *
 * pm_spare_shot: the input as a SHOT of its own: a fresh shot bit, named `name` (pm_shot finds it), that comes to every
 * mode's .shot each time the switch CLOSES (two ticks the same: a bounce is not a hit). Closed is the input reading 0,
 * Stern's own way for a switch (`active_high` 1: closed reads 1, an opto's). 0 = refused, or no PM_CAN_SPARE_SWITCHES.
 * Ask again with the same node and input for the same mask. At most 8 per game.
 * pm_spare_switch: 1 closed, 0 open, -1 not a spare input here (or not readable now).
 *
 * pm_spare_drive: ONE command to a spare output, ended on the board by itself: `pulse_power` (1..255) for `pulse_ms`,
 * then `hold_power` (0..255; 0 = none) for `hold_ms`. The runtime's limits, which cannot be raised (it is 48 V into
 * wiring PAD has never seen):
 *   - only the running mode, in a game (not attract, not tilted);
 *   - pulse_ms 1..1000, the whole command at most 5000 ms;
 *   - at most half the time on: an output's commands over any 10 s add up to 5000 ms or less;
 *   - a new command to an output replaces the one running there (a flasher's pattern).
 * Every spare output a mode drove goes off (the board's OFF) when the mode ends, the ball ends, and the game ends or
 * tilts. pm_spare_drive: 1 = sent; 0 = refused (mode.log says why). pm_spare_pulse(n, o, power, ms) is
 * pm_spare_drive(n, o, power, ms, 0, 0). pm_spare_off: the board's OFF now, for an output this mode drove.
 * pm_spare_output: 1 when that output is spare here (no coil of the game's on it), else 0. */
#define PM_CAN_SPARE_SWITCHES 0x40000000u /* pm_spare_shot / pm_spare_switch */
#define PM_CAN_SPARE_COILS    0x80000000u /* pm_spare_drive / pm_spare_pulse / pm_spare_off / pm_spare_output */
uint64_t pm_spare_shot(unsigned node, unsigned input, const char *name, int active_high);
int pm_spare_switch(unsigned node, unsigned input);
int pm_spare_drive(unsigned node, unsigned output, unsigned pulse_power, unsigned pulse_ms, unsigned hold_power,
                   unsigned hold_ms);
int pm_spare_pulse(unsigned node, unsigned output, unsigned power, unsigned ms);
void pm_spare_off(unsigned node, unsigned output);
int pm_spare_output(unsigned node, unsigned output);

/* ---- PAD-1402: saved progress - numbers a mode keeps between games ------------------------------------------------
 * A small store on the card (/dump/pad_saved_progress, 16 KB) that outlives the game, the power-off and a new game:
 * a Story mode's chapter, New Game Plus, a character unlocked for good. Values are long longs by `key` (letters,
 * digits and _ . : -, up to 47), per OWNER: player 0 is the machine's (one for everyone), players 1-4 that player's -
 * their Stern Insider Connected login while they are logged in, else the game's player slot. The service menu's SAVED
 * PROGRESS row (Keep / Clear) clears every value, and so does a factory reset. The store is on only when the card's
 * modes use it (the Write looks for `pm_saved_` in their C); otherwise get answers dflt and put does nothing.
 *
 * pm_saved_get: the value, or dflt when there is none (or the store is off).
 * pm_saved_put: 1 kept (written to the card within two seconds), 0 not (store off, a bad key). Cheap when unchanged.
 * pm_saved_stamp: changes whenever player p's owner changes (they log in or out) or the store is cleared - read your
 *   values again then. 0 when the store is off. */
long long pm_saved_get(const char *key, unsigned player, long long dflt);
int pm_saved_put(const char *key, unsigned player, long long value);
unsigned pm_saved_stamp(unsigned player);

/* PAD-2829: use the saved progress this game, or start over? The app's Play options has a tick that asks each player who
 * has something saved at their first ball (its own small mode, saved_question.c). Your mode needs nothing for it: until
 * the answer pm_saved_get answers the saved values and your game_start and ball_start events wait; after a NO it answers
 * dflt (and what this game put), pm_saved_stamp changes so you read again, and nothing that player puts is written. The
 * next game asks again. Player 0's values are everyone's and never start over. A mode can ask in its own way:
 * pm_saved_ask(1) every tick from the first: 1 while the player up is to be asked now (something is saved for them, they
 *   have not answered, and the game's start film and co-op's picks are over); pm_saved_ask(0) asks no more.
 * pm_saved_use: the answer. 1 uses what is saved, 0 starts that player over for this game. Works without asking too.
 * pm_saved_using: 1 that player's saved progress is used, 0 this game starts over (or the store is off), 2 not
 *   answered yet. */
int pm_saved_ask(int on);
int pm_saved_use(unsigned player, int on);
int pm_saved_using(unsigned player);

/* ---- PAD-1668: the operator's VIDEO MODES -------------------------------------------------------------------------
 * A card that carries a video mode has VIDEO MODES in the game's own service menu (Adjustments, beside CO-OP PLAY):
 * the operator's say over how the video modes play. pm_video_modes: 0 Off, 1 Short, 2 Normal, 3 Long - read from
 * the row each call, so a change in the menu counts at once; 2 when the card has no such setting (or its value cannot
 * be read). Never outside 0..3. */
int pm_video_modes(void);

/* ---- PAD-1479: online co-op - counts sent with each game's report ----------------------------------------------
 * The score feed (PAD-1204; MODE_SDK.md "Online co-op") posts each game's report to the owner's server; with online
 * co-op on it names the campaign, team and machine, and carries the game's online COUNTS: numbers your modes add up
 * through the game ("pokemon_rescued", "cities_saved"), up to 8 names a game (letters, digits, _ - . up to 23).
 * The server adds them to the team's totals. The counts start from nothing at each game's start.
 * pm_online_add: 1 counted; 0 not (the feed is off, no game is being played, 8 names already, a bad name).
 * pm_online_count: this game's count so far (0 when none). pm_online: 1 when the card plays in a campaign. */
int pm_online_add(const char *name, long long n);
long long pm_online_count(const char *name);
int pm_online(void);

/* ---- PAD-2293: mode boards - one score board for the machines that run the same mode ---------------------------
 * When the owner has joined a board for your mode (the app's Network tab), tell the runtime how each run went as the
 * mode ends: its name as in the app's Modes list, the player (1 up), the points it made, 1 when it was won, and how
 * long it ran. The best run of each player goes to the board when the game is over. Mode files and blocks modes do
 * this by themselves. 1: it counts; 0: it does not (no board for this mode, the player has a handicap, GAME DIFFICULTY
 * is not Normal, a co-op or team game). Nothing on the machine changes either way. */
int pm_board_result(const char *mode, unsigned player, long long points, int won, unsigned seconds);

/* ---- PAD-1655: moving pictures on the glass (MODE_SDK.md "Moving pictures") --------------------------------------
 * Your mode draws pictures of its own over the game's display, placed freely every frame: what a video mode is built
 * from. Pictures come in a SET, one file the app packs (PNGs and the card's own fonts, `.padgfx`; gfx_set.py), beside
 * mode.so on the card or in /dump in the emulator. They are drawn at the end of each of the game's frames, over all of
 * it, at the game's own frame rate; nothing of the game's display is held back, and when your mode ends what it drew
 * is gone at the next frame, its pictures freed, and the display is the game's exactly as it was.
 *
 * Coordinates are on a STAGE, 1360x768 unless pm_gfx_stage says otherwise, top left 0,0, y down; it is scaled to the
 * machine's screen in proportion and centred. Build a LIST each tick between pm_gfx_begin and pm_gfx_end; the newest
 * one finished is what every frame draws (draw nothing new and the last list stays; pm_gfx_clear takes it off).
 * Quads are drawn by `depth`, lowest first, and in call order among equals. Only a running mode draws.
 *
 * pm_gfx_load: the set's handle (1..8), or 0 (not found, not a set, 8 held, or no drawing on this game: the log says
 *   which). Its pictures go to the GPU over the next frames (a few MB a frame); pm_gfx_ready says when they are all
 *   there - a quad of a picture not yet there is left out. The set is freed when your mode ends, or by pm_gfx_free.
 * pm_gfx_preload (PAD-1831): start reading a set's file now, on a thread of its own, while the game plays on, so a later
 *   pm_gfx_load of the same file does not stop the game while it reads (a 40 MB set takes over 2 s from the card).
 *   1 reading, 2 read (pm_gfx_load takes it at once), 0 not (no file, or no thread on this game: pm_gfx_load reads it
 *   itself). Call it as often as you like. A set loaded before your mode runs goes to the GPU a little a frame, so it
 *   can be there before the mode begins. pm_gfx_unpreload lets go of a read you no longer want.
 * pm_gfx_picture: a picture of the set by its name (the PNG's, without .png), or 0. pm_gfx_picture_size its size.
 * pm_gfx_font: a font of the set by name ("" or 0: its first), or 0.
 * pm_gfx_quad: one picture (or, pic 0, a plain box sw x sh in tint's colour); sx, sy, sw, sh the part of the picture
 *   (sw or sh 0: all of it); its ANCHOR ax, ay (0..1 inside that part: 0, 0 its top left, 0.5, 0.5 its centre) lands
 *   at x, y, and it is scaled (scale_x / scale_y, 0 = 1, negative flips) and turned (degrees, clockwise) about it;
 *   alpha 0..1 (0 draws nothing: set it); tint PM_RGB multiplied in (0 = none, the picture's own colours); blend
 *   PM_GFX_NORMAL (over) or PM_GFX_ADD (light added: glows, sparks). Pictures are drawn premultiplied (a set's
 *   picture may be stored either way; gfx_set.py says which). 1 added, 0 not (no list open, a bad picture,
 *   PM_GFX_MAX_QUADS in the list already - said once in the log).
 * pm_gfx_box: a plain box, top left x, y. pm_gfx_text: words in a font of a set, each line's top at y, x at its
 *   left / centre / right edge (PM_ALIGN_*), `size` the line's pixel size (0: the size it was packed at); '
' starts a
 *   line; returns the widest line's width. pm_gfx_text_width measures without drawing.
 * pm_gfx_cover: 1 covers the whole of the game's display with rgb under your quads, so its HUD and clips do not show
 *   through (the game goes on drawing under it); 0 shows it again. It ends with your mode. */
#define PM_GFX_MAX_QUADS 2048
#define PM_GFX_NORMAL    0
#define PM_GFX_ADD       1
#define PM_ALIGN_LEFT    0
#define PM_ALIGN_CENTER  1
#define PM_ALIGN_RIGHT   2
struct pm_quad {
    int pic;                          /* pm_gfx_picture's; 0 = a plain box */
    float sx, sy, sw, sh;             /* the part of the picture, in its pixels (sw, sh 0: the whole picture) */
    float x, y;                       /* where its anchor lands on the stage */
    float ax, ay;                     /* the anchor inside the part, 0..1 (0, 0: top left) */
    float scale_x, scale_y;           /* 0 = 1 */
    float turn;                       /* degrees, clockwise */
    float alpha;                      /* 0..1 */
    unsigned tint;                    /* PM_RGB; 0 = none */
    float depth;                      /* lowest first */
    unsigned blend;                   /* PM_GFX_NORMAL or PM_GFX_ADD */
};
int pm_gfx_load(const char *file);
int pm_gfx_preload(const char *file);
void pm_gfx_unpreload(const char *file);
int pm_gfx_ready(int set);
void pm_gfx_free(int set);
int pm_gfx_picture(int set, const char *name);
int pm_gfx_picture_size(int pic, unsigned *w, unsigned *h);
int pm_gfx_font(int set, const char *name);
void pm_gfx_stage(unsigned w, unsigned h);
int pm_gfx_begin(void);
int pm_gfx_quad(const struct pm_quad *q);
int pm_gfx_box(float x, float y, float w, float h, unsigned rgb, float alpha, float depth);
float pm_gfx_text(int font, const char *s, float x, float y, float size, int align, unsigned rgb, float alpha,
                  float depth);
float pm_gfx_text_width(int font, const char *s, float size);
int pm_gfx_end(void);
void pm_gfx_clear(void);
void pm_gfx_cover(int on, unsigned rgb);

/* ---- PAD-2555: chat's vote ----------------------------------------------------------------
 * A streamer's viewers vote on what happens next; the app counts, the runtime does what won. A mode object that has
 * modes to be voted for hands over `at` once: at(i, name, cap) writes mode i's name and answers 1, 0 for one that is
 * not to be voted for (or an empty place), -1 past the last. When one of them wins, pm_chat_pick() is its i + 1 (else 0)
 * on every tick nothing of ours runs, for up to 30 s: start it, then pm_chat_answer(1, 0), or pm_chat_answer(0, why)
 * when it cannot start. */
void pm_chat_modes(int (*at)(int i, char *name, unsigned cap));
int pm_chat_pick(void);
void pm_chat_answer(int ok, const char *why);

#ifdef PM_LIVE
#pragma GCC visibility pop
#endif
#endif
