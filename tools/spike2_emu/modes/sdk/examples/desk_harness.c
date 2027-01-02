/* desk_harness.c - play modes at the DESK, without the game (item 152).
 *
 * Compiled for the PC (Linux, or any ELF toolchain: it finds the modes through the same
 * pm_modes section the runtime walks) with one or more mode files, it stands in for the
 * runtime: it calls every mode's init, ticks, shots, ball ends and events the way the game
 * does, and answers every pm_ call from a small fake game that prints what the modes do.
 *
 *   gcc -std=gnu17 -I.. -o harness desk_harness.c ghidorah_heads.c oxygen_destroyer.c ...
 *   ./harness shot "Powerline left" shot "Powerline center" shot "Powerline right" secs 5
 *
 * Commands (arguments, in order):
 *   tick <n>            n game ticks (60 a second; the clock advances 1000/60 ms each)
 *   secs <s>            s seconds of ticks
 *   ms <n>              n milliseconds of ticks
 *   shot <name>         the game dispatches 0x1, then the named shot's bit (as Godzilla does),
 *                       then 50 ms of ticks pass
 *   raw <mask>          one dispatch of a mask as given
 *   event <name>        the game fires a named event (skill_shot, ball_start ...)
 *   battle <0|1>        the game's own kaiju battle is active or not
 *   pick <slot>         PAD-706: the player picks battle <slot> on the battle selection screen (a mode that claimed it
 *                       is called: "PICK <slot> -> 1" taken); a battle given back prints "ROSTER OVER WON|lost"
 *   pickmore <name>     PAD-707: the player picks new monster <name> on the selection screen ("PICKMORE <name> -> 1")
 *   multiball <0|1>     the game's own multiball is active or not
 *   timed <0|1>         one of the game's other modes is active (Jet Fighter Attack: PAD-347)
 *   aside <0|1>         PAD-1834: the screen of a mode of the game's that just ended is still up (pm_aside says so
 *                       with none of the game's modes running: Jet Fighter Attack's award)
 *   balls <n>           the balls in play
 *   women <n>           PAD-889: James Bond's Bond Women multiplier runs at <n>X (1 = none runs): pm_bond_women_mult
 *                       says it, and the game's scoring multiplies every pm_score_add by it, as Bond's does
 *   ball_end            the ball drained (PAD-622: a hold a mode asks for runs as ticks, then "BALL END goes on")
 *   tilt                the ball in play tilted: its ball_end holds nothing
 *   player <n>          the player up
 *   game_over           pm_in_game() falls
 *   new_game            a new game: player 1, every score 0, pm_in_game() 1 (and no game mode completed)
 *   done <id>           PAD-747: the player up completes the game's own mode <id> (pm_game_modes_done counts it);
 *                       ids 100 and up are ones the runtime cannot see completed
 *   trigger <file>      /dump/<file> appears (a mode's test trigger), with optional text: trigger f=text
 *   covered <0|1>       a display of the game's has the screen (a mode's words, or a note, wait for it)
 *   film <0|1>          PAD-1464: the game's start-of-game film is playing (pm_start_film: a menu at the game's start waits)
 *   words <0|1>         a screen of the game's own has its words up (PAD-662: pm_game_words, a mode's step aside)
 *   rescene             the game makes its HUD scene again (PAD-390): every node found so far is an old copy,
 *                       renamed "STALE:<name>", and the next lookups find fresh ones
 *   clipend             PAD-1660: the clip playing comes to its end by itself (pm_clip_playing falls)
 *   cliptaken           PAD-1835: the game plays a clip of its own over ours ("CLIP TAKEN"): pm_clip_playing falls and
 *                       pm_clip_taken counts it, as the runtime does
 *   service             PAD-1660: the coin door's Service Select pressed (pm_service_presses counts it)
 *   lamps               print every insert held now: "HELD <name> <rrggbb> <pattern> <ms> <mode>"
 *   scoop               a ball settles in the scoop: held for the running mode's pm_scoop_hold, then kicked
 *                       (PAD-1801: or for a mode lit to start there, pm_scoop_lit: "SCOOP ball held for the lit mode")
 *   press <button>      PAD-1656: a cabinet button goes down (left, right, action, start): pm_input sees it from the
 *                       next tick, and the button's press shot is dispatched as the runtime does ("Left flipper
 *                       button" ...), when the fake game names one
 *   release <button>    it comes up (its "... released" shot, when named)
 *   tap <button> [ms]   press, ms of ticks (default 100; 0 = within one tick), release, then 50 ms of ticks
 *   mash <button> <per_s> <secs>   taps at per_s a second (each down half the period) for secs
 *   alternate <per_s> <secs>       left and right flipper taps in turn, per_s presses a second in all, for secs
 *   inputlog <0|1>      print "INPUT <step> L<down><pressed><released>/<held_steps> R.. A.. S.. alt <n>/<step>" on
 *                       every tick where something moved (the harness's own view of the block it hands the modes)
 *
 * Every line a mode logs is printed as "<ms> [<mode>] <text>", every score as "SCORE +<n>",
 * every word written to a screen as "WORDS <node>: <words>", every show/hide as "SHOW <node> 0|1",
 * every light command as "LIGHTS <command>" and every callout as "CALLOUT <id> [n]".
 * A mode's OWN sounds and clip (pad_mode_assets.h) print as "SOUND <request>", "FADE <request> <ms>",
 * "STOP <request>", "SID <request> <sid>", "PRIO <request> <priority> <flags>" and "CLIP <name>";
 * its <folder>.assets file is read from $HARNESS_DUMP (the rig's /dump).
 * The playfield's inserts (item 157) print as "LAMP <name> <rrggbb> <pattern> <ms> <mode>" when held,
 * "LAMP OFF <name> <mode>" when handed back and "LAMP PRIORITY <p> <mode>"; the display priority as
 * "DISPLAY <p> <mode>" ("DISPLAY 0" given up, "DISPLAY released" when its mode ended without it).
 * A light show's paints (pm_lamp_paint, with HARNESS_PLACES=1) print nothing; "END paints <n>" counts them.
 * With HARNESS_PAINT_LOG=1 too, each paint that changes an insert prints as "PAINT <name> <rrggbb> <mode>" (PAD-1801).
 * A held mechanism (PAD-395) prints as "HOLD <coil> <ms> <mode>", "HOLD <coil> refused - <why>" and
 * "LET GO <coil> after <ms> ms (<why>)"; the scoop as "SCOOP HOLD <ms> <mode>", "SCOOP ball held <ms> ms"
 * and "SCOOP KICK after <ms> ms (<why>)".
 * A screen game (PAD-1656, pm_screen_game) prints "SCREENGAME ON <bits> <mode>" and "SCREENGAME OFF <bits> <mode>
 * (<why>)": while it lasts the other modes read pm_paused() 1 and a ball settling in the scoop is held until it ends.
 * Moving pictures (PAD-1660, pm_gfx_*) print "GFX LOAD <file> -> <set>", "GFX COVER <0|1>" when it changes, "GFX CLEAR"
 * and "GFX FREE <set>"; the lists are counted ("END gfx lists <n> quads <n>"), never printed - except, with
 * HARNESS_GFX_LISTS=1 (PAD-1669's desk match check), the list on the glass while a video mode is held at a step (the
 * first list ended after it logs "held at step <n>", the one a shot of the machine sees):
 * "GFXLIST <n> <entries>", "GFXC <cover> <rrggbb>", then one line per call in call order, "GFXQ pic sx sy sw sh x y ax
 * ay kx ky turn alpha <tint hex> depth add" (a box is a quad of picture 0 and its colour, as pm_gfx_box makes it).
 * The last line says how many inserts are still held and the display priority still held.
 */
#define _GNU_SOURCE
#define PM_INPUT_FOLD           /* PAD-1656: the runtime's own step of the input block */
#include "pad_mode.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdarg.h>

extern const struct pm_mode *const __start_pm_modes[];
extern const struct pm_mode *const __stop_pm_modes[];

/* ---- the fake game ------------------------------------------------------------------------ */
static const struct { const char *name; uint64_t mask; } SHOTS[] = {    /* godzilla_le-1.16.port */
    { "Left ramp", 0x00100000ull }, { "Right ramp", 0x00200000ull }, { "Building", 0x00400000ull },
    { "Godzilla target", 0x00080000ull }, { "Maser target", 0x08000000ull },
    { "Powerline left", 0x10000000ull }, { "Powerline center", 0x20000000ull },
    { "Powerline right", 0x40000000ull }, { "Shield target left", 0x80000000ull },
    { "Shield target center", 0x100000000ull }, { "Shield target right", 0x200000000ull },
    { "Skill shot", 0x400000000ull }, { "Big loop", 0x1000000000ull }, { "Slingshot", 0x2ull },
    { "Left return lane", 0x4ull }, { "Right return lane", 0x10ull }, { "Pop bumper", 0x40ull },
    { "Mecha exit bottom", 0x10000000000ull }, { "Left spinner", 0x200ull },
    { "Top spinner", 0x2000ull }, { "Shield ramp spinner", 0x20000ull },
    { "Right spinner", 0x20000ull },                    /* PAD-658: the same spinner, as a Pro's port names it */
    { "Right scoop", 0x0100000000000000ull },           /* PAD-658: `switch` lines of the port, the scoop */
    { "Mecha exit top", 0x0200000000000000ull },        /* and the top of the Mecha lane */
    { "Action button", 0x1000000000000000ull },         /* a `switch` line of the port (PAD-228) */
    { "Left flipper button", 0x2000000000000000ull },   /* PAD-1404: the flippers and Start as button shots */
    { "Right flipper button", 0x4000000000000000ull },  /* (PAD-228's bits; Start one of PAD-1403's) */
    { "Start button", 0x0400000000000000ull },
    { "Right flipper button released", 0x0800000000000000ull },
    { "Trough", 0x8000000000000000ull },                /* the trough's switches (PAD-416): a drain */
};
#define N_SHOTS (int)(sizeof SHOTS / sizeof SHOTS[0])
static const struct { const char *name; int id; } EVENTS[] = {
    { "game_start", 0x4d }, { "ball_start", 0x25 }, { "ball_end", 0x34 }, { "bonus_start", 0x27 },
    { "bonus_end", 0x28 }, { "tilt_warning", 0xc8 }, { "tilt", 0xc6 }, { "game_over", 0x47 },
    { "skill_shot", 0xd0 }, { "multiball_start", 0xd1 }, { "multiball_end", 0xd2 },
    { "mystery_award", 0xd3 },   /* PAD-1876: the game's mystery award (PAD-1715: a port's `event mystery_award`) */
};
#define N_EVENTS (int)(sizeof EVENTS / sizeof EVENTS[0])

static unsigned long now_ms, ticks;
static unsigned player = 1;
static int in_game = 1, battle, multiball, timed, aside_up;
static int wizard_way = -1;               /* PAD-503: the game's own mini-wizard check (`way`); -1 = no such check */
static uint64_t score[5];
static const struct pm_mode *current, *running;
static char trigger_file[64], trigger_text[128];

struct fake_node { char name[160]; };
static struct fake_node nodes[4096];   /* every mode's HUD: ~42 nodes, and 80 more for 40 gauge slices (PAD-416) */
static int n_nodes;

static void *fake(const char *path)
{
    int i;
    const char *gone = getenv("HARNESS_NO_NODE");     /* PAD-709: a card built without this node (a part of its name) */
    if (gone && gone[0] && strstr(path, gone)) return 0;
    for (i = 0; i < n_nodes; i++)
        if (!strcmp(nodes[i].name, path)) return &nodes[i];
    if (n_nodes == 4096) return 0;
    snprintf(nodes[n_nodes].name, sizeof nodes[n_nodes].name, "%s", path);
    return &nodes[n_nodes++];
}

static unsigned long gfx_held_step;    /* PAD-1669: a hold was logged (its step + 1): print the next list ended */
static void gfx_print_held(unsigned long step);
void pm_log(const char *fmt, ...)
{
    va_list ap;
    char line[1024];
    const char *h;
    va_start(ap, fmt);
    vsnprintf(line, sizeof line, fmt, ap);
    va_end(ap);
    printf("%6lu [%s] %s\n", now_ms, current && current->name ? current->name : "?", line);
    if ((h = strstr(line, ": held at step ")) != 0) gfx_held_step = strtoul(h + 15, 0, 10) + 1;
}
int pm_snprintf(char *o, unsigned long cap, const char *fmt, ...)
{
    va_list ap;
    int n;
    va_start(ap, fmt);
    n = vsnprintf(o, cap, fmt, ap);
    va_end(ap);
    return n;
}
void pm_commas(char *out, unsigned cap, uint64_t v)
{
    char d[32];
    int n = snprintf(d, sizeof d, "%llu", (unsigned long long)v), i, k = 0;
    for (i = 0; i < n && k + 2 < (int)cap; i++) {
        if (i && (n - i) % 3 == 0) out[k++] = ',';
        out[k++] = d[i];
    }
    out[k] = 0;
}
unsigned long pm_ms(void) { return now_ms; }
int pm_can(unsigned what) { (void)what; return 1; }
const char *pm_game(void) { return "godzilla_le"; }
const char *pm_version(void) { return "1.16"; }
int pm_in_game(void) { return in_game && player; }
unsigned pm_player(void) { return player; }
uint64_t pm_score(unsigned p) { return p >= 1 && p <= 4 ? score[p] : 0; }
static unsigned women_mult = 1;            /* PAD-889: `women <n>` */
unsigned pm_bond_women_mult(void) { return women_mult; }
uint64_t pm_score_add(unsigned p, uint64_t v)
{
    if (p < 1 || p > 4) return 0;
    v *= women_mult;                       /* the game's playfield multiplier, which Bond counts the multiplier into */
    score[p] += v;
    printf("%6lu SCORE +%llu (player %u: %llu)\n", now_ms, (unsigned long long)v, p, (unsigned long long)score[p]);
    return v;
}
uint64_t pm_shot(const char *name)
{
    /* PAD-2829: HARNESS_NO_BUTTON_SHOTS=1 is a game whose cabinet buttons are no shots (most Spike 3 builds) */
    const char *e = getenv("HARNESS_NO_BUTTON_SHOTS");
    int i;
    if (e && e[0] == '1' && strstr(name, "button")) return 0;
    for (i = 0; i < N_SHOTS; i++)
        if (!strcmp(SHOTS[i].name, name)) return SHOTS[i].mask;
    return 0;
}
const char *pm_shot_name(uint64_t shot)
{
    int i;
    for (i = 0; i < N_SHOTS; i++)
        if (shot & SHOTS[i].mask) return SHOTS[i].name;
    return 0;
}
int pm_shot_count(void) { return N_SHOTS; }
const char *pm_shot_at(int i, uint64_t *mask)
{
    if (i < 0 || i >= N_SHOTS) return 0;
    if (mask) *mask = SHOTS[i].mask;
    return SHOTS[i].name;
}
static const struct pm_mode *disp_owner;   /* the display arbitration's state (pm_display_priority) */
static unsigned disp_prio;
static unsigned long disp_linger_until;   /* pm_end_holding: the hold kept for an ending, until then */
static void disp_linger_release(const char *why);
static unsigned begun;                     /* PAD-413: pm_begun */
static void backdrop_other_began(void);    /* PAD-658: the backdrop, below */
static void backdrop_mode_ended(void);
static void backdrop_hold_over(void);
static int clip_on;                        /* PAD-413: our full-screen clip plays (until it is stopped) */
static const struct pm_mode *clip_owner;
static const struct pm_mode *refused[16];   /* PAD-399: as the runtime, a refusal is said once until it changes */
static void refused_forget(void) { memset(refused, 0, sizeof refused); }
static int refused_said(const struct pm_mode *m)
{
    unsigned i;
    for (i = 0; i < sizeof refused / sizeof refused[0]; i++) {
        if (refused[i] == m) return 1;
        if (!refused[i]) { refused[i] = m; return 0; }
    }
    return 0;
}
/* PAD-1401: layers, as the runtime keeps them (pad_mode_runtime.c, "layers"): the base is `running`; up to 8 more of
 * ours run over it, ranked by priority, the later begun over at the same one */
#define LAYERS_MAX 8
static struct { const struct pm_mode *m; unsigned prio, flags, seq; } layers[LAYERS_MAX];
static int n_layers;
static unsigned layer_seq;
static int layer_of(const struct pm_mode *m)
{
    int i;
    for (i = 0; m && i < n_layers; i++)
        if (layers[i].m == m) return i;
    return -1;
}
static int runs_now(const struct pm_mode *m) { return m && (m == running || layer_of(m) >= 0); }
static long layer_rank(const struct pm_mode *m)
{
    int i = layer_of(m);
    if (!m) return -1;
    if (m == running) return 0;
    return i < 0 ? -1 : (long)(layers[i].prio + 1) * 65536L + (long)(layers[i].seq & 0xffffu);
}
int pm_begin_layer(unsigned prio, unsigned flags)
{
    int i;
    if (!current) return 0;
    if (prio > 255) prio = 255;
    if (current == running) return 1;
    if ((i = layer_of(current)) >= 0) { layers[i].prio = prio; layers[i].flags = flags; return 1; }
    if (n_layers >= LAYERS_MAX) {
        pm_log("not started: %d modes of ours already run over the base mode - the most at once", LAYERS_MAX);
        return 0;
    }
    i = n_layers++;
    layers[i].m = current, layers[i].prio = prio, layers[i].flags = flags, layers[i].seq = ++layer_seq;
    begun++;
    printf("%6lu LAYER BEGIN %s %u%s (%d run)\n", now_ms, current->name, prio, flags & PM_LAYER_PAUSE_BELOW ? " pause" : "",
           (running ? 1 : 0) + n_layers);
    if (clip_on && clip_owner != current) {
        printf("%6lu CLIP STOPPED %s (another mode began)\n", now_ms, clip_owner ? clip_owner->name : "-");
        clip_on = 0;
    }
    return 1;
}
int pm_layer_top(void)
{
    long r = layer_rank(current);
    int i;
    if (r < 0) return 0;
    for (i = 0; i < n_layers; i++)
        if (layer_rank(layers[i].m) > r) return 0;
    return 1;
}
static const struct pm_mode *sg_owner;       /* PAD-1656: the mode in screen game state */
int pm_paused(void)
{
    long r = layer_rank(current);
    int i;
    if (r < 0) return 0;
    if (sg_owner && current != sg_owner) return 1;   /* PAD-1656: the others' clocks wait */
    for (i = 0; i < n_layers; i++)
        if ((layers[i].flags & PM_LAYER_PAUSE_BELOW) && layer_rank(layers[i].m) > r) return 1;
    return 0;
}
int pm_layers(void) { return n_layers; }
int pm_mode_running_named(const char *name)
{
    int i;
    if (running && running->name && !strcasecmp(running->name, name)) return 1;
    for (i = 0; i < n_layers; i++)
        if (layers[i].m->name && !strcasecmp(layers[i].m->name, name)) return 1;
    return 0;
}
static long shot_claim = -1;
static int shot_delivering;
void pm_shot_claim(void)
{
    long r = layer_rank(current);
    if (shot_delivering && r >= 0 && r > shot_claim) shot_claim = r;
}
int pm_shot_taken(void)
{
    long r = layer_rank(current);
    return shot_delivering && r >= 0 && shot_claim > r;
}
static void lamps_layer_ended(const struct pm_mode *m);   /* the fake inserts, below */

int pm_begin(void)
{
    if (layer_of(current) >= 0) return 1;
    if (running && running != current) {
        if (!refused_said(current)) pm_log("not started: %s is running", running->name);
        return 0;
    }
    if (running != current) {
        refused_forget();
        begun++;
    }
    running = current;
    if (disp_linger_until && disp_owner != current) disp_linger_release("another mode began");
    if (clip_on && clip_owner != current) {    /* as the runtime: the last one's ending clip gives way */
        printf("%6lu CLIP STOPPED %s (another mode began)\n", now_ms, clip_owner ? clip_owner->name : "-");
        clip_on = 0;
    }
    backdrop_other_began();
    return 1;
}
unsigned pm_begun(void) { return begun; }
static void mechs_let_go(const char *why);   /* PAD-395: the held mechanisms, below */
static unsigned sg_leave(const char *why);   /* PAD-1656, below */
void pm_end(void)
{
    int li = layer_of(current), j;
    if (sg_owner && sg_owner == current) sg_leave("the mode ended");
    if (li >= 0) {                               /* PAD-1401: a layer ends; the rest run on */
        for (j = li + 1; j < n_layers; j++) layers[j - 1] = layers[j];
        n_layers--;
        printf("%6lu LAYER END %s (%d run)\n", now_ms, current->name, (running ? 1 : 0) + n_layers);
        lamps_layer_ended(current);
        if (!running && !n_layers) mechs_let_go("the mode ended");
        return;
    }
    if (running == current) running = 0, refused_forget();
    if (!running) backdrop_mode_ended();
    if (!running && !n_layers) mechs_let_go("the mode ended");
}
int pm_running(void) { return runs_now(current); }
int pm_other_running(void) { return running && running != current; }   /* PAD-675 */
unsigned pm_callout_id(const char *role)
{
    return !strcmp(role, "countdown") ? 1287 : !strcmp(role, "ten_seconds") ? 1291 : !strcmp(role, "time_up") ? 1295 : 0;
}
void pm_callout(unsigned id) { if (id) printf("%6lu CALLOUT %u\n", now_ms, id); }
void pm_callout_nth(unsigned id, unsigned n) { if (id) printf("%6lu CALLOUT %u %u\n", now_ms, id, n); }
int pm_lights(const char *c) { printf("%6lu LIGHTS %s\n", now_ms, c); return 1; }
int pm_lights_as(unsigned o, const char *c) { (void)o; return pm_lights(c); }
const char *pm_scene_id(const char *role) { (void)role; return 0; }
void *pm_node(const char *scene, const char *path) { (void)scene; return fake(path); }
void *pm_text(const char *scene, const char *path) { (void)scene; return fake(path); }
void pm_show(void *node, int on) { printf("%6lu SHOW %s %d\n", now_ms, ((struct fake_node *)node)->name, on); }
void pm_set_text(void *text, const char *words)
{
    const char *n = ((struct fake_node *)text)->name, *dot = strrchr(n, '.');
    printf("%6lu WORDS %s: %s\n", now_ms, dot ? dot + 1 : n, words);
}
int pm_clip(const char *name)
{
    printf("%6lu CLIP %s\n", now_ms, name);
    clip_on = 1;
    clip_owner = current;
    return 1;
}
int pm_clip_playing(void) { return clip_on; }
static unsigned clip_taken;                /* PAD-1835 */
unsigned pm_clip_taken(void) { return clip_taken; }
void pm_clip_stop(void)
{
    if (clip_on) printf("%6lu CLIP STOPPED\n", now_ms);
    clip_on = 0;
}

/* ---- PAD-1660: moving pictures (pm_gfx_*), counted ---------------------------------------------------- */
static int gfx_sets, gfx_open, gfx_cover_on = -1;
static unsigned long gfx_lists, gfx_quads, gfx_list_n;
int pm_gfx_load(const char *file)
{
    printf("%6lu GFX LOAD %s -> %d\n", now_ms, file, gfx_sets + 1);
    return ++gfx_sets;
}
int pm_gfx_ready(int set) { return set > 0; }
int pm_gfx_preload(const char *file) { (void)file; return 0; }   /* PAD-1831: the desk reads it when it loads */
void pm_gfx_unpreload(const char *file) { (void)file; }
static unsigned desk_service;
unsigned pm_service_presses(void) { return desk_service; }
int pm_service_known(void) { return 1; }
void pm_gfx_free(int set) { printf("%6lu GFX FREE %d\n", now_ms, set); }
int pm_gfx_picture(int set, const char *name) { (void)set; return name && name[0] ? 1 + (int)strtol(name + 1, 0, 10) : 0; }
int pm_gfx_picture_size(int pic, unsigned *w, unsigned *h) { (void)pic; if (w) *w = 64; if (h) *h = 64; return 1; }
int pm_gfx_font(int set, const char *name) { (void)set; (void)name; return 1; }
void pm_gfx_stage(unsigned w, unsigned h) { (void)w; (void)h; }
/* PAD-1669: the calls of the list being made, and of the last one ended (the one on the glass) */
#define GFX_CAP 4096
static struct pm_quad gfx_cur[GFX_CAP], gfx_last[GFX_CAP];
static unsigned gfx_ncur, gfx_nlast;
static int gfx_cov_cur, gfx_cov_last;
static unsigned gfx_covrgb_cur, gfx_covrgb_last;
int pm_gfx_begin(void) { gfx_open = 1; gfx_list_n = 0; gfx_ncur = 0; return 1; }
int pm_gfx_quad(const struct pm_quad *q)
{
    if (!gfx_open) return 0;
    if (q && gfx_ncur < GFX_CAP) gfx_cur[gfx_ncur++] = *q;
    gfx_list_n++;
    return 1;
}
int pm_gfx_box(float x, float y, float w, float h, unsigned rgb, float alpha, float depth)
{
    struct pm_quad q = { 0 };
    if (!gfx_open) return 0;
    q.sw = w; q.sh = h; q.x = x; q.y = y; q.alpha = alpha; q.depth = depth;
    q.tint = rgb ? rgb : 0x000001u;          /* as the runtime's pm_gfx_box: a box's 0 is black */
    if (gfx_ncur < GFX_CAP) gfx_cur[gfx_ncur++] = q;
    gfx_list_n++;
    return 1;
}
static void gfx_print_held(unsigned long step)
{
    unsigned i;
    const char *on = getenv("HARNESS_GFX_LISTS");
    if (!on || !on[0] || on[0] == '0') return;
    printf("GFXLIST %lu %u\n", step, gfx_nlast);
    printf("GFXC %d %06x\n", gfx_cov_last, gfx_covrgb_last & 0xffffffu);
    for (i = 0; i < gfx_nlast; i++) {
        const struct pm_quad *q = &gfx_last[i];
        printf("GFXQ %d %.6g %.6g %.6g %.6g %.6g %.6g %.6g %.6g %.6g %.6g %.6g %.6g %06x %.6g %d\n", q->pic, q->sx, q->sy,
               q->sw, q->sh, q->x, q->y, q->ax, q->ay, q->scale_x, q->scale_y, q->turn, q->alpha, q->tint & 0xffffffu,
               q->depth, q->blend == PM_GFX_ADD);
    }
    printf("GFXEND %lu\n", step);
}
float pm_gfx_text(int font, const char *s, float x, float y, float size, int align, unsigned rgb, float alpha, float depth)
{
    (void)align; (void)depth;
    printf("GFXTEXT font %d at %.6g,%.6g size %.6g rgb %06x alpha %.3g: %s\n", font, x, y, size, rgb & 0xffffffu, alpha, s);
    return 0;
}
float pm_gfx_text_width(int font, const char *s, float size) { (void)font; (void)s; (void)size; return 0; }
int pm_gfx_end(void)
{
    if (!gfx_open) return 0;
    gfx_open = 0; gfx_lists++; gfx_quads += gfx_list_n;
    memcpy(gfx_last, gfx_cur, gfx_ncur * sizeof gfx_cur[0]);
    gfx_nlast = gfx_ncur;
    gfx_cov_last = gfx_cov_cur; gfx_covrgb_last = gfx_covrgb_cur;
    if (gfx_held_step) { gfx_print_held(gfx_held_step - 1); gfx_held_step = 0; }   /* the list drawn after the hold */
    return 1;
}
void pm_gfx_clear(void) { printf("%6lu GFX CLEAR\n", now_ms); }
void pm_gfx_cover(int on, unsigned rgb)
{
    gfx_cov_cur = on; gfx_covrgb_cur = rgb;
    if (on != gfx_cover_on) printf("%6lu GFX COVER %d\n", now_ms, on);
    gfx_cover_on = on;
}
/* hud-layers: the backdrop (a clip behind the HUD). PAD-658, as the runtime: the mode that asked owns it (running, or
 * showing a note); it stays behind an ending held with pm_end_holding until the hold is over */
static char backdrop_now[96];
static const struct pm_mode *backdrop_owner;
static int backdrop_lingers;
static void backdrop_off(const char *why)
{
    if (backdrop_now[0]) printf("%6lu BACKDROP OFF%s%s\n", now_ms, why ? " " : "", why ? why : "");
    backdrop_now[0] = 0;
    backdrop_owner = 0;
    backdrop_lingers = 0;
}
int pm_backdrop(const char *name)
{
    if (running && running != current) return 0;
    backdrop_lingers = 0;
    if (!name || !*name) {
        backdrop_off(0);
        return 1;
    }
    backdrop_owner = current;
    if (strcmp(backdrop_now, name)) printf("%6lu BACKDROP %s\n", now_ms, name);
    snprintf(backdrop_now, sizeof backdrop_now, "%s", name);
    return 1;
}
static void backdrop_mode_ended(void)
{
    if (backdrop_now[0] && backdrop_owner == current && disp_linger_until && disp_owner == current) {
        backdrop_lingers = 1;
        printf("%6lu BACKDROP KEPT behind %s's ending\n", now_ms, current && current->name ? current->name : "?");
        return;
    }
    backdrop_off("(the mode ended)");
}
static void backdrop_other_began(void)
{
    if (backdrop_now[0] && backdrop_owner != current) backdrop_off("(another mode began)");
}
static void backdrop_hold_over(void)
{
    if (backdrop_lingers && !running) backdrop_off("(its ending is over)");
}
int pm_backdrop_once(const char *name)
{
    if (!backdrop_now[0]) return 0;
    printf("%6lu BACKDROP ONCE %s\n", now_ms, name);
    return 1;
}
int pm_backdrop_showing(void) { return backdrop_now[0] != 0; }
/* hud-layers: MELTDOWN's balls - the serve answers at once; "balls N" sets the count in play */
static int balls_in_play = 1;
int pm_multiball_start(unsigned balls, unsigned save_s)
{
    printf("%6lu MULTIBALL %u balls, save %u s\n", now_ms, balls, save_s);
    balls_in_play = (int)balls;
    return 1;
}
int pm_multiball_add(unsigned n, unsigned save_s)
{
    printf("%6lu ADD-A-BALL %u, save %u s\n", now_ms, n, save_s);
    balls_in_play += (int)n;
    return 1;
}
int pm_balls_in_play(void) { return balls_in_play; }
/* PAD-1668: an extra ball given (counted, said); the operator's VIDEO MODES (HARNESS_VIDEO_MODES, 2 Normal unless
 * said); the card's saved progress, kept in memory for the run (one value a key and player) */
static int extra_balls_given;
int pm_extra_ball(void)
{
    printf("%6lu EXTRA BALL (%d given)\n", now_ms, ++extra_balls_given);
    return 1;
}
int pm_video_modes(void)
{
    const char *e = getenv("HARNESS_VIDEO_MODES");
    return e && *e >= '0' && *e <= '3' ? *e - '0' : 2;
}
#define DESK_SAVED_MAX 32
static struct { char key[48]; unsigned p; long long v; } desk_saved[DESK_SAVED_MAX];
static int desk_nsaved;
long long pm_saved_get(const char *key, unsigned player, long long dflt)
{
    int i;
    for (i = 0; i < desk_nsaved; i++)
        if (desk_saved[i].p == player && !strcmp(desk_saved[i].key, key)) return desk_saved[i].v;
    return dflt;
}
int pm_saved_put(const char *key, unsigned player, long long value)
{
    int i;
    if (!key || strlen(key) > 47) return 0;
    for (i = 0; i < desk_nsaved; i++)
        if (desk_saved[i].p == player && !strcmp(desk_saved[i].key, key)) break;
    if (i == desk_nsaved) {
        if (desk_nsaved >= DESK_SAVED_MAX) return 0;
        snprintf(desk_saved[i].key, sizeof desk_saved[i].key, "%s", key);
        desk_saved[i].p = player;
        desk_nsaved++;
    }
    if (desk_saved[i].v != value) printf("%6lu SAVED %s player %u = %lld\n", now_ms, key, player, value);
    desk_saved[i].v = value;
    return 1;
}
unsigned pm_saved_stamp(unsigned player) { (void)player; return 1; }
int pm_ball_save(unsigned seconds)
{
    printf("%6lu BALL SAVE %u s\n", now_ms, seconds);
    return 1;
}
int pm_drain_to_one(void)   /* PAD-733: the runtime's dead flippers until one ball is left */
{
    printf("%6lu DRAIN TO ONE (%d in play) %s\n", now_ms, balls_in_play, current && current->name ? current->name : "?");
    return balls_in_play >= 2;
}
/* PAD-379: the shield platform, AWAY until a mode turns it; it takes SHIELD_TURN_MS to get there.
 * HARNESS_SHIELD=none is a Pro (fixed shields: no platform), =off an operator who switched the motor off. */
#define SHIELD_TURN_MS 1000
static int shield_at = PM_SHIELD_AWAY, shield_to = PM_SHIELD_AWAY;
static unsigned long shield_due;
static int shield_kind(void)
{
    static int k = -1;
    if (k < 0) {
        const char *e = getenv("HARNESS_SHIELD");
        k = e && !strcmp(e, "none") ? 1 : e && !strcmp(e, "off") ? 2 : 0;
    }
    return k;
}
int pm_shield(int where)
{
    if (shield_kind() == 1) return 0;
    printf("%6lu SHIELD %s%s\n", now_ms, where == PM_SHIELD_TOWARD ? "toward the player" : "away",
           shield_kind() == 2 ? " - refused, the motor is off" : "");
    if (shield_kind() == 2) return 0;                   /* the game's go-to refuses a motor switched off */
    if (where != shield_to) {
        shield_to = where;
        shield_due = now_ms + SHIELD_TURN_MS;
    }
    return 1;
}
int pm_shield_position(void)
{
    if (shield_kind() == 1) return -1;
    return shield_at == shield_to ? shield_at : 0;
}
/* PAD-392: the runtime keeps it turned while the mode runs (its limits are the runtime's, not modelled here) */
int pm_shield_keep(int where)
{
    if (shield_kind() == 1) return 0;
    printf("%6lu SHIELD KEEP %s\n", now_ms, where == PM_SHIELD_TOWARD ? "toward the player" :
           where == PM_SHIELD_AWAY ? "away" : "off");
    if (where == PM_SHIELD_TOWARD || where == PM_SHIELD_AWAY) pm_shield(where);
    return 1;
}
/* PAD-589: the building (Godzilla Premium/LE) - a BUILDING line for each floor asked for, there at once (the stepper's
 * travel and the runtime's limits are not modelled here); HARNESS_BUILDING=none is a Pro (no building) */
static int building_at;
static int building_none(void)
{
    const char *e = getenv("HARNESS_BUILDING");
    return e && !strcmp(e, "none");
}
int pm_building(int floor)
{
    if (building_none() || floor < 0 || floor > 3) return 0;
    printf("%6lu BUILDING floor %d\n", now_ms, floor);
    building_at = floor;
    return 1;
}
int pm_building_floor(void) { return building_none() ? -1 : building_at; }
/* PAD-414: the shaker - a SHAKE line for each one asked for (the runtime's 30 s a minute is not modelled here, but
 * PAD-658's one at a time is: a longer one takes over, a shorter one is skipped); HARNESS_SHAKER=none: a game without
 * one */
static unsigned long shake_until;
static int shake_none(void)
{
    const char *e = getenv("HARNESS_SHAKER");
    return e && !strcmp(e, "none");
}
static int shake_go(const char *what, unsigned ms)
{
    if (shake_none()) return 0;
    if (now_ms < shake_until && now_ms + ms <= shake_until) {
        printf("%6lu SHAKE %s - skipped, the one running outlasts it\n", now_ms, what);
        return 0;
    }
    if (now_ms < shake_until) printf("%6lu SHAKE taken over\n", now_ms);
    shake_until = now_ms + ms;
    printf("%6lu SHAKE %s\n", now_ms, what);
    return 1;
}
int pm_shake(unsigned ms, unsigned strength)
{
    char w[48];
    snprintf(w, sizeof w, "%u ms at %u", ms, strength);
    return strength < 4 && shake_go(w, ms);
}
int pm_shake_game(const char *name)
{
    char w[48];
    snprintf(w, sizeof w, "the game's %s", name);
    return shake_go(w, !strcmp(name, "multiball_start") ? 9000u : !strcmp(name, "rumble") ? 3000u : 500u);
}
void pm_shake_stop(void) { if (now_ms < shake_until) printf("%6lu SHAKE stopped\n", now_ms); shake_until = 0; }
int pm_shaking(void) { return now_ms < shake_until; }
void pm_shake_outlast(void) { if (now_ms < shake_until) printf("%6lu SHAKE runs out after the end\n", now_ms); }
static void shield_knock(uint64_t mask)
{
    if (shield_kind() || shield_at != PM_SHIELD_TOWARD || shield_to != PM_SHIELD_TOWARD ||
        !(mask & 0x380000000ull)) return;
    shield_to = PM_SHIELD_AWAY;                 /* the game's own reaction to a shield hit: it turns the platform away */
    shield_due = now_ms + SHIELD_TURN_MS;
    printf("%6lu SHIELD knocked away by the hit\n", now_ms);
}
static void shield_tick(void)
{
    if (shield_at == shield_to || now_ms < shield_due) return;
    shield_at = shield_to;
    printf("%6lu SHIELD stopped %s\n", now_ms, shield_at == PM_SHIELD_TOWARD ? "toward the player" : "away");
}
/* PAD-395: the held mechanisms and the scoop (pad_mode_runtime.c "the magnet", "the scoop"), with the runtime's
 * limits on a hold that a mode cannot change: 100..5000 ms, only the running mode, one hold of a coil at a time,
 * 3 s from the last one's end; all let go when the mode ends or the ball does. A ball that settles in the scoop
 * (the `scoop` command) waits for the running mode's hold, then the game kicks it out. HARNESS_COILS=none is a
 * game with neither. */
static struct { const char *name; unsigned long started, until, ended; } coil_h[] = {
    { "magnet", 0, 0, 0 }, { "mg_magnet", 0, 0, 0 }, { "bridge", 0, 0, 0 },
    { "right_return_up", 0, 0, 0 },     /* PAD-621: James Bond's post, held up to the game's own 14 s */
};
#define N_COILS (int)(sizeof coil_h / sizeof coil_h[0])
static unsigned scoop_ms;
static unsigned long scoop_from, scoop_until;
static int no_coils(void) { const char *e = getenv("HARNESS_COILS"); return e && !strcmp(e, "none"); }
static int coil_at(const char *name)
{
    for (int i = 0; i < N_COILS && name; i++)
        if (!strcmp(coil_h[i].name, name)) return i;
    return -1;
}
static void coil_off(int i, const char *why)
{
    printf("%6lu LET GO %s after %lu ms (%s)\n", now_ms, coil_h[i].name, now_ms - coil_h[i].started, why);
    coil_h[i].until = 0;
    coil_h[i].ended = now_ms;
}
static int lit_held;                         /* PAD-1801: the ball in the scoop is held for the lit mode */
static void scoop_kick(const char *why)
{
    printf("%6lu SCOOP KICK after %lu ms (%s)\n", now_ms, now_ms - scoop_from, why);
    scoop_until = 0;
    lit_held = 0;
}
static void mechs_let_go(const char *why)
{
    for (int i = 0; i < N_COILS; i++)
        if (coil_h[i].until) coil_off(i, why);
    scoop_ms = 0;
    if (scoop_until) scoop_kick(why);
}
static void mechs_tick(void)
{
    for (int i = 0; i < N_COILS; i++)
        if (coil_h[i].until && now_ms >= coil_h[i].until) coil_off(i, "its time ran out");
    if (scoop_until && now_ms >= scoop_until) scoop_kick("its time ran out");
}
int pm_coil_hold(const char *name, unsigned ms)
{
    int i = coil_at(name);
    const char *why = 0;
    if (i < 0 || no_coils()) return 0;
    if (!pm_running()) why = "not the running mode";
    else if (coil_h[i].until) why = "a hold is already on";
    else if (coil_h[i].ended && now_ms - coil_h[i].ended < 3000) why = "within 3 s of the last";
    if (why) {
        printf("%6lu HOLD %s refused - %s\n", now_ms, name, why);
        return 0;
    }
    if (ms < 100) ms = 100;
    if (ms > (strcmp(name, "right_return_up") ? 5000u : 14000u)) ms = strcmp(name, "right_return_up") ? 5000u : 14000u;
    coil_h[i].started = now_ms;
    coil_h[i].until = now_ms + ms;
    printf("%6lu HOLD %s %u ms %s\n", now_ms, name, ms, current && current->name ? current->name : "?");
    return 1;
}
void pm_coil_release(const char *name)
{
    int i = coil_at(name);
    if (i >= 0 && pm_running() && coil_h[i].until) coil_off(i, "the mode let go");
}
int pm_coil_holding(const char *name) { int i = coil_at(name); return i >= 0 && coil_h[i].until != 0; }
int pm_coil_known(const char *name) { return !no_coils() && coil_at(name) >= 0; }
int pm_scoop_hold(unsigned ms)
{
    if (no_coils() || !pm_running()) return 0;
    if (ms && ms < 100) ms = 100;
    if (ms > 10000) ms = 10000;
    scoop_ms = ms;
    printf("%6lu SCOOP HOLD %u %s\n", now_ms, ms, current && current->name ? current->name : "?");
    if (!ms && scoop_until) scoop_kick("the mode let go");
    return 1;
}
void pm_scoop_release(void) { if (pm_running() && scoop_until) scoop_kick("the mode let go"); }
int pm_scoop_holding(void) { return scoop_until != 0; }
/* PAD-622: the end of a ball held for a mode's total (the runtime's ball_end_hold_run) */
static unsigned beh_ms;
static int beh_asking, beh_release, beh_holding, tilted;
int pm_ball_end_hold(unsigned ms)
{
    if (!beh_asking || !ms || tilted) return 0;
    if (ms > 10000) ms = 10000;
    if (ms > beh_ms) beh_ms = ms;
    beh_holding = 1;
    printf("%6lu BALL END HOLD %u %s\n", now_ms, ms, current && current->name ? current->name : "?");
    return 1;
}
void pm_ball_end_release(void) { if (beh_holding) beh_release = 1; }
int pm_ball_end_holding(void) { return beh_holding; }
/* PAD-1785: a mode waiting for the ball before its screen game (pm_screen_game(PM_SG_WHEN_HELD)), renewed per ask */
static const struct pm_mode *sg_wait_by;
static unsigned long sg_wait_at;
static int sg_waits(void) { return sg_wait_by && !sg_owner && runs_now(sg_wait_by) && in_game && now_ms - sg_wait_at < 1000; }
/* PAD-1801: a mode lit to start at the scoop (the runtime's pm_scoop_lit) */
static const struct pm_mode *lit_by;
static unsigned long lit_at;
static int lit_waits(void) { return lit_by && in_game && now_ms - lit_at < 1000; }
int pm_scoop_lit(int on)
{
    if (!on) { if (lit_by && lit_by == current) lit_by = 0; return 0; }
    if (!pm_in_game() || !current) return 0;
    if (lit_by && lit_by != current && lit_waits()) return 0;
    if (lit_by != current) printf("%6lu SCOOP LIT %s\n", now_ms, current->name);
    lit_by = current;
    lit_at = now_ms;
    return 1;
}
int pm_scoop_lit_held(void) { return lit_held && scoop_until && lit_by && lit_by == current; }
static void scoop_settle(void)
{
    scoop_from = now_ms;
    if (sg_owner || sg_waits()) {                          /* PAD-1656: held while the game on the screen lasts */
        scoop_until = (unsigned long)-1;
        printf("%6lu SCOOP ball held for the screen game\n", now_ms);
        return;
    }
    if (lit_waits()) {                                     /* PAD-1801: a second for the lit mode to begin */
        lit_held = 1;
        scoop_until = now_ms + 1000;
        printf("%6lu SCOOP ball held for the lit mode %s\n", now_ms, lit_by->name);
        return;
    }
    if (scoop_ms && running) {
        scoop_until = now_ms + scoop_ms;
        printf("%6lu SCOOP ball held %u ms\n", now_ms, scoop_ms);
    } else
        printf("%6lu SCOOP KICK at once (no hold)\n", now_ms);
}
const char *pm_port_text(const char *name)
{
    if (!strcmp(name, "example_lights_on"))
        return "blele --sweep 0 --lts 224 --red 0 --green 255 --blue 0 --freq 10 --use_alpha 1 --alpha 255";
    if (!strcmp(name, "example_lights_off"))
        return "blele --sweep 1 --lts 224 --fade 20 --rgb 0 --freq 10 --delay_start 15 --end 1";
    return 0;
}
long pm_port_value(const char *name, long fallback) { (void)name; return fallback; }

/* PAD-706: Godzilla's battle selection screen - seven slots a mode may claim; `pick <slot>` is the player picking one
 * (or the game's city pick restarting a lost battle: the same call), pm_roster_over the battle given back */
static int (*roster_fn[16])(unsigned);
static const struct pm_mode *roster_by[16];
int pm_roster_slots(void) { return 7; }
int pm_roster_claim(unsigned slot, int (*on_pick)(unsigned slot))
{
    if (slot >= 7 || !on_pick) return 0;
    roster_fn[slot] = on_pick;
    roster_by[slot] = current;
    printf("ROSTER CLAIM %u %s\n", slot, current ? current->name : "?");
    return 1;
}
void pm_roster_release(unsigned slot) { if (slot < 16) roster_fn[slot] = 0; }
void pm_roster_over(int won) { printf("%6lu ROSTER OVER %s\n", now_ms, won ? "WON" : "lost"); }
void pm_roster_done(void) { pm_roster_over(0); }
/* PAD-2293: a finished run, as the mode boards would note it */
int pm_board_result(const char *mode, unsigned player, long long points, int won, unsigned seconds)
{
    printf("%6lu BOARD %s player %u: %lld%s in %us\n", now_ms, mode, player, points, won ? " WON" : "", seconds);
    return 0;
}
int pm_roster_callout(unsigned slot, unsigned id) { (void)id; return slot < 7 && roster_fn[slot]; }
/* PAD-707: new monsters on the selection screen; `pickmore <name>` is the player picking that monster on
 * the list's own screen (its on_pick called as the runtime's menu calls it) */
static struct { int (*fn)(unsigned); const struct pm_mode *by; char name[40]; unsigned slot; } more_m[16];
static int more_n;
static const char *more_picked;
int pm_roster_more(unsigned slot, const char *name, const char *page, unsigned callout, int (*on_pick)(unsigned slot))
{
    if (slot >= 7 || !on_pick || !name || more_n >= 16) return -1;
    more_m[more_n].fn = on_pick;
    more_m[more_n].by = current;
    more_m[more_n].slot = slot;
    snprintf(more_m[more_n].name, sizeof more_m[more_n].name, "%s", name);
    printf("ROSTER MORE %u %s page %s callout %u\n", slot, name, page ? page : "-", callout);
    return more_n++;
}
void pm_roster_more_leave(const char *name) { (void)name; }
int pm_roster_more_count(void) { return more_n; }
const char *pm_roster_more_picked(void) { return more_picked; }
long pm_roster_start_after(void) { return pm_port_value("roster_start_after_ms", 0); }
int pm_roster_closing(void) { return 0; }   /* PAD-733: the desk has no selection screen to close */
int pm_roster_more_progress(long done, long of)   /* PAD-733: the count on its tile */
{
    printf("%6lu   ROSTER COUNT %ld/%ld\n", now_ms, done, of);
    return more_n > 0;
}
int pm_roster_more_shots(uint64_t shots)   /* PAD-733: what its tile blinks on the playfield */
{
    printf("%6lu   ROSTER SHOTS %08x_%08x\n", now_ms, (unsigned)(shots >> 32), (unsigned)shots);
    return more_n > 0;
}

/* PAD-710: the game's own modes 0-127 a mode may claim; `gamestart <id>` is the game starting one (a rule of its own,
 * as the player earns it), pm_place_over the outcome the game's own stop is run with */
static int (*place_fn[128])(unsigned);
static const struct pm_mode *place_by[128];
int pm_place_claim(unsigned id, int (*on_start)(unsigned id))
{
    if (id >= 128 || !on_start) return 0;
    place_fn[id] = on_start;
    place_by[id] = current;
    printf("PLACE CLAIM %u %s\n", id, current ? current->name : "?");
    return 1;
}
void pm_place_release(unsigned id) { if (id < 128) place_fn[id] = 0; }
int pm_place_counts(unsigned id) { return id < 128; }
const char *pm_game_mode_name(unsigned id) { return id < 128 ? "Desk Mode" : 0; }
void pm_place_over(int won) { printf("%6lu PLACE OVER %s\n", now_ms, won ? "COMPLETED" : "not completed"); }
void pm_place_passable(unsigned id) { (void)id; }
int pm_place_pass(void) { printf("%6lu PLACE PASSED\n", now_ms); return 1; }
int pm_game_mode_start(unsigned id) { (void)id; return 0; }
int pm_game_mode_stop(unsigned id, int won) { (void)id; (void)won; return 0; }
int pm_clip_swap_next(const char *ours, unsigned ms) { (void)ours; (void)ms; return 0; }
int pm_game_mode_follow(unsigned id, unsigned *starts, unsigned *stops) { (void)id; if (starts) *starts = 0; if (stops) *stops = 0; return 0; }

/* PAD-747: the game's modes each player completed this game (the `done <id>` command); 100 and up are not seen */
static unsigned char desk_done[5][128];
int pm_game_mode_done_seen(unsigned id) { return id < 100; }
int pm_game_mode_done(unsigned id) { return id < 100 ? desk_done[player <= 4 ? player : 0][id] : -1; }
int pm_game_modes_done(const unsigned char *ids, unsigned n)
{
    unsigned k, seen = 0, done = 0;
    for (k = 0; k < (n ? n : 100); k++) {
        unsigned id = n ? ids[k] : k;
        if (id >= 100) continue;
        seen++;
        done += in_game && desk_done[player <= 4 ? player : 0][id];
    }
    return seen ? (int)done : -1;
}
int pm_trigger_text(const char *name, char *out, unsigned cap)
{
    if (!trigger_file[0] || strcmp(name, trigger_file)) return 0;
    trigger_file[0] = 0;
    if (out && cap) snprintf(out, cap, "%s", trigger_text);
    return 1;
}
int pm_trigger(const char *name) { return pm_trigger_text(name, 0, 0); }
/* /dump/<name> is read from $HARNESS_DUMP/<name> when that is set (a code mode's <folder>.assets,
 * pad_mode_assets.h); the card's /usr/local/padmode is never there */
long pm_read_file(const char *path, char *buf, unsigned long cap)
{
    const char *dir = getenv("HARNESS_DUMP");
    char p[512];
    FILE *f;
    long n;
    if (!dir || strncmp(path, "/dump/", 6)) return -1;
    snprintf(p, sizeof p, "%s/%s", dir, path + 6);
    f = fopen(p, "rb");
    if (!f) return -1;
    n = (long)fread(buf, 1, cap, f);
    fclose(f);
    return n;
}

/* ---- the fake sound engine (the mode's own sounds, pad_mode_assets.h) -------------------------------
 * A request plays until it is stopped or faded. Request 125 (Godzilla's music carrier) plays on the
 * music bus, every other on the voice bus. The GAME'S music, request 67 at priority 1, plays from the
 * start, as in attract and in play. Every call is printed: SOUND, FADE, STOP, SID, PRIO. */
#define MUSIC_CARRIER 125u
#define GAME_MUSIC    67u
static struct { unsigned req, bus; } snd_on[16] = { { GAME_MUSIC, 1 } };
static int snd_n = 1;
static struct { unsigned req; int pair; } snd_prio[32];
static int snd_prio_n;

static int snd_find(unsigned req)
{
    int i;
    for (i = 0; i < snd_n; i++)
        if (snd_on[i].req == req) return i;
    return -1;
}
static void snd_drop(unsigned req)
{
    int i = snd_find(req);
    if (i >= 0) snd_on[i] = snd_on[--snd_n];
}
int pm_sound(unsigned request)
{
    printf("%6lu SOUND %u\n", now_ms, request);
    if (snd_find(request) < 0 && snd_n < 16) {
        snd_on[snd_n].req = request;
        snd_on[snd_n++].bus = (request == MUSIC_CARRIER || request == GAME_MUSIC) ? 1u : 2u;
    }
    return 1;
}
int pm_sound_active(unsigned request) { return snd_find(request) >= 0; }
int pm_sound_stop(unsigned request)
{
    int was = snd_find(request) >= 0;
    printf("%6lu STOP %u\n", now_ms, request);
    snd_drop(request);
    return was;
}
int pm_sound_fade(unsigned request, unsigned ms)
{
    int was = snd_find(request) >= 0;
    if (was) printf("%6lu FADE %u %u\n", now_ms, request, ms);
    snd_drop(request);
    return was;
}
int pm_sound_duck(unsigned request, unsigned steps, unsigned ms)
{
    if (snd_find(request) < 0) return 0;
    printf("%6lu DUCK %u %u %u\n", now_ms, request, steps, ms);
    return 1;
}
int pm_sound_sid(unsigned request, unsigned sid)
{
    printf("%6lu SID %u %u\n", now_ms, request, sid);
    return 1;
}
int pm_sound_swap(unsigned request, const unsigned char stock[8], const unsigned char ours[8], int priority, unsigned ms)
{
    int i;
    (void)stock;
    printf("%6lu SWAP %u p%d %u ", now_ms, request, priority, ms);
    for (i = 0; i < 8; i++) printf("%02x", ours[i]);            /* which record: the test reads it */
    printf("\n");
    return 1;
}
int pm_sound_playing(unsigned *requests, unsigned *buses, int max)
{
    int i;
    for (i = 0; i < snd_n && i < max; i++) {
        requests[i] = snd_on[i].req;
        buses[i] = snd_on[i].bus;
    }
    return snd_n;
}
int pm_sound_priority(unsigned request, int priority, int flags)
{
    int i, old;
    for (i = 0; i < snd_prio_n && snd_prio[i].req != request; i++) ;
    if (i == snd_prio_n) {
        if (snd_prio_n == 32) return -1;
        snd_prio[snd_prio_n].req = request;
        snd_prio[snd_prio_n++].pair = (request == MUSIC_CARRIER || request == GAME_MUSIC) ? (1 << 8 | 1) : (2 << 8 | 1);
    }
    old = snd_prio[i].pair;
    if (priority >= 0 || flags >= 0) {
        snd_prio[i].pair = ((priority >= 0 ? priority : old >> 8) << 8) | (flags >= 0 ? flags : (old & 0xff));
        printf("%6lu PRIO %u %d %d\n", now_ms, request, snd_prio[i].pair >> 8, snd_prio[i].pair & 0xff);
    }
    return old;
}
int pm_sound_priority_stock(unsigned request)
{
    int i, old;
    for (i = 0; i < snd_prio_n && snd_prio[i].req != request; i++) ;
    if (i == snd_prio_n) return -1;
    old = snd_prio[i].pair;
    snd_prio[i].pair = (request == MUSIC_CARRIER || request == GAME_MUSIC) ? (1 << 8 | 1) : (2 << 8 | 1);
    return old;
}
int pm_stock_mode_running(unsigned kinds)
{
    if ((kinds & PM_STOCK_BATTLE) && battle) return PM_STOCK_BATTLE;
    if ((kinds & PM_STOCK_MULTIBALL) && multiball) return PM_STOCK_MULTIBALL;
    if ((kinds & PM_STOCK_ANY) && (battle || multiball || timed)) return PM_STOCK_ANY;
    return 0;
}
/* PAD-768: a pick ends the game's timed mode (`timed 1`), as the runtime runs its own STOP; never a battle or multiball */
int pm_game_modes_end(const char *why)
{
    if (!in_game || !timed) return 0;
    timed = 0;
    printf("%6lu GAME MODES END 1 (%s)\n", now_ms, why ? why : "");
    return 1;
}
int pm_aside(void)
{
    int k = in_game ? pm_stock_mode_running(PM_STOCK_BATTLE | PM_STOCK_MULTIBALL | PM_STOCK_ANY) : 0;
    return k ? k : (in_game && aside_up ? (int)PM_STOCK_ANY : 0);
}
/* PAD-503: the game's own check before one of its mini-wizards (Bond: a henchman, villain or Q Branch mode in its way) */
int pm_game_wizard_way(void)
{
    return in_game && player ? wizard_way : -1;
}
/* PAD-521: the game's own status bar - "STATUSBAR <percent> <rrggbb> <words> <mode>" each time it changes, "STATUSBAR OFF" */
int pm_status_bar(const char *words, unsigned rgb, int percent)
{
    static char had[64];
    static unsigned had_rgb;
    static int had_pct = -2;
    if (!words || !*words) {
        if (had[0]) printf("%6lu STATUSBAR OFF %s\n", now_ms, current && current->name ? current->name : "?");
        had[0] = 0;
        had_pct = -2;
        return 1;
    }
    if (strcmp(had, words) || had_rgb != rgb || had_pct != percent)
        printf("%6lu STATUSBAR %d %06x %s %s\n", now_ms, percent, rgb & 0xffffffu, words,
               current && current->name ? current->name : "?");
    snprintf(had, sizeof had, "%s", words);
    had_rgb = rgb;
    had_pct = percent;
    return 1;
}
/* ---- PAD-1656: the buttons right now (pm_input) and screen game state (pm_screen_game) ------------------------
 * The same pm__input_fold the runtime runs, fed from the press / release commands: the edges since the last tick and
 * the level now, all four buttons known (Action not with HARNESS_NO_ACTION=1); alternations counted at each flipper press, in command order. */
static const char *const IN_NAMES[PM_BTN_N] = { "left", "right", "action", "start" };
static const char *const IN_SHOTS[PM_BTN_N] = { "Left flipper button", "Right flipper button", "Action button",
                                                "Start button" };
static unsigned in_dp[PM_BTN_N], in_dr[PM_BTN_N], in_alts;
static int in_level[PM_BTN_N], in_last_flip = -1, in_log;
static struct pm_input in_now;
static struct pm__input_hist in_hist;
const struct pm_input *pm_input(void) { return &in_now; }
void pm_input_reset(void) { pm__input_reset(&in_now, &in_hist); in_last_flip = -1; }

static void in_tick(void)
{
    /* PAD-1672: HARNESS_NO_ACTION=1 is a cabinet with no Action button (The Beatles': buttons.cfg names none) */
    static int known[PM_BTN_N] = { 1, 1, 1, 1 };
    int lv[PM_BTN_N], k, moved = 0;
    { const char *e = getenv("HARNESS_NO_ACTION"); known[PM_BTN_ACTION] = !(e && e[0] == '1'); }
    for (k = 0; k < PM_BTN_N; k++) lv[k] = in_game && in_level[k];
    pm__input_fold(&in_now, &in_hist, in_dp, in_dr, lv, known, in_alts, now_ms, 0, 0);
    for (k = 0; k < PM_BTN_N; k++) {
        moved |= in_now.b[k].down || in_now.b[k].pressed || in_now.b[k].released;
        in_dp[k] = in_dr[k] = 0;
    }
    moved |= in_alts != 0;
    in_alts = 0;
    if (in_log && moved) {
        printf("%6lu INPUT %lu", now_ms, in_now.step);
        for (k = 0; k < PM_BTN_N; k++)
            printf(" %c%d%d%d/%u", "LRAS"[k], in_now.b[k].down, in_now.b[k].pressed, in_now.b[k].released,
                   in_now.b[k].held_steps);
        printf(" alt %u/%u\n", in_now.alternations, in_now.alt_step);
    }
}

static int in_button(const char *name)
{
    int k;
    for (k = 0; k < PM_BTN_N; k++)
        if (!strcmp(name, IN_NAMES[k])) return k;
    fprintf(stderr, "no button named %s (left, right, action, start)\n", name);
    exit(2);
}

static void dispatch(uint64_t mask);
static void in_edge(int k, int down)
{
    char nm[64];
    uint64_t m;
    if (down == in_level[k]) return;
    in_level[k] = down;
    if (!in_game) return;                    /* out of a game nothing counts (the runtime's btn_edge) */
    if (down) {
        in_dp[k]++;
        if (k <= PM_BTN_RIGHT) {
            if (in_last_flip >= 0 && in_last_flip != k) in_alts++;
            in_last_flip = k;
        }
    } else in_dr[k]++;
    snprintf(nm, sizeof nm, down ? "%s" : "%s released", IN_SHOTS[k]);
    if ((m = pm_shot(nm))) dispatch(m);      /* the button shot, as the runtime's btn_tick hands it */
}

static unsigned sg_bits;
static unsigned long sg_since;
static unsigned sg_leave(const char *why)
{
    unsigned bits = sg_bits;
    if (!sg_owner) return 0;
    printf("%6lu SCREENGAME OFF %02x %s (%s)\n", now_ms, bits, sg_owner->name, why);
    sg_owner = 0;
    sg_bits = 0;
    if (scoop_until == (unsigned long)-1) scoop_kick("the game on the screen is over");
    return bits;
}
int pm_ball_held(void);
unsigned pm_screen_game(int on)
{
    if (!on) {
        if (sg_wait_by == current) sg_wait_by = 0;
        return sg_owner && sg_owner == current ? sg_leave("the mode left it") : 0u;
    }
    if (sg_owner == current && current) return sg_bits;
    if (sg_owner || !runs_now(current) || !pm_in_game() || tilted) {
        printf("%6lu SCREENGAME REFUSED %s\n", now_ms, current && current->name ? current->name : "?");
        return 0;
    }
    if (on == PM_SG_WHEN_HELD && !pm_ball_held()) {   /* PAD-1785: the ball rolls: the flippers stay the player's */
        if (sg_wait_by != current) printf("%6lu SCREENGAME WAITS %s\n", now_ms, current->name);
        sg_wait_by = current;
        sg_wait_at = now_ms;
        return PM_SG_WAITING;
    }
    if (sg_wait_by == current) printf("%6lu SCREENGAME WAITED %lu ms %s\n", now_ms, now_ms - sg_wait_at, current->name);
    sg_wait_by = 0;
    pm_input_reset();
    sg_owner = current;
    sg_since = now_ms;
    sg_bits = PM_SG_BUTTONS | PM_SG_FLIPPERS | PM_SG_BALL | PM_SG_SEARCH | PM_SG_CLOCK;
    if (scoop_until) scoop_until = (unsigned long)-1;   /* a ball held now stays */
    printf("%6lu SCREENGAME ON %02x %s\n", now_ms, sg_bits, current->name);
    return sg_bits;
}
int pm_screen_game_on(void) { return sg_owner != 0; }
static int desk_lane;                        /* the `lane 1|0` command: a ball waits in the shooter lane */
int pm_ball_in_shooter_lane(void) { return in_game && desk_lane; }
int pm_trough_hold(int on) { (void)on; return 0; }   /* PAD-2078 round 13: no trough on the desk */
int pm_trough_kept(void) { return 0; }
int pm_drain_all(void) { return in_game && balls_in_play > 0; }   /* PAD-2078 round 21: the desk's drain does the rest */
int pm_gi_red(int on) { printf("%6lu GI %s\n", now_ms, on ? "RED" : "THE GAME'S"); return on ? 1 : 0; }
int pm_gi_glow(unsigned level) { static int said; if (!said++) printf("%6lu GI GLOWS (%u)\n", now_ms, level); return 1; }
int pm_gi_dark(int on) { printf("%6lu GI %s\n", now_ms, on ? "DARK" : "THE GAME'S"); return on ? 1 : 0; }
int pm_ball_held(void)
{
    if (!in_game || balls_in_play >= 2) return 0;
    return scoop_until ? PM_HELD_SCOOP : desk_lane ? PM_HELD_LANE : 0;
}
static void sg_tick(void)
{
    if (!sg_owner) return;
    if (!runs_now(sg_owner)) sg_leave("its mode is not running");
    else if (!pm_in_game()) sg_leave("the game ended");
    else if (tilted) sg_leave("the ball tilted");
    else if (now_ms - sg_since >= PM_SG_MAX_MS) sg_leave("the most a screen game lasts");
}

/* PAD-1404: a menu's buttons held back from the game - "BTNHIDE <shots> <mode>" each time the ask changes */
static uint64_t btnhide_had;
int pm_button_hide(uint64_t shots)
{
    if (btnhide_had != shots)
        printf("%6lu BTNHIDE %llx %s\n", now_ms, (unsigned long long)shots, current && current->name ? current->name : "?");
    btnhide_had = shots;
    return shots ? 4 : 0;
}
/* PAD-2829: the same by the buttons pm_input reads - "BTNHIDE input <which> <mode>" */
int pm_input_hide(unsigned which)
{
    if (btnhide_had != (which ? 1ull << 63 | which : 0))
        printf("%6lu BTNHIDE input %x %s\n", now_ms, which, current && current->name ? current->name : "?");
    btnhide_had = 1ull << 63 | which;
    if (!which) btnhide_had = 0;
    return which ? 4 : 0;
}
/* PAD-503: a lit mode's claim on its shot - "LITCLAIM <shots> <mode>" each time a mode's claim changes */
int pm_lit_claim(uint64_t shots)
{
    static const struct pm_mode *who[8];
    static uint64_t had[8];
    int k;
    for (k = 0; k < 8 && who[k] && who[k] != current; k++) ;
    if (k == 8) return 0;
    who[k] = current;
    if (had[k] != shots)
        printf("%6lu LITCLAIM %llx %s\n", now_ms, (unsigned long long)shots, current && current->name ? current->name : "?");
    had[k] = shots;
    return shots != 0;
}
/* PAD-347: "BLOCK 1 <mode>" when a mode keeps the game's modes from starting, "BLOCK 0 <mode>" when it lets go */
int pm_block_game_modes(int on)
{
    printf("%6lu BLOCK %d %s\n", now_ms, on ? 1 : 0, current && current->name ? current->name : "?");
    return 1;
}
/* PAD-363: "BLOCKLIST <ids> <mode>" - the game's mode ids a mode holds off ("defaults": the port's) */
int pm_block_list(const unsigned char *ids, int n)
{
    int i;
    printf("%6lu BLOCKLIST", now_ms);
    for (i = 0; i < n; i++) printf(" %u", ids[i]);
    printf("%s %s\n", n ? "" : " defaults", current && current->name ? current->name : "?");
    return 1;
}
/* PAD-398: "KEEPRULES <n> ... <mode>" when a mode says which of the game's rules go on counting while it blocks */
int pm_block_rules_keep(const unsigned char *ns, int n)
{
    int i;
    printf("%6lu KEEPRULES", now_ms);
    for (i = 0; i < n; i++) printf(" %u", ns[i]);
    printf("%s %s\n", n ? "" : " none", current && current->name ? current->name : "?");
    return 1;
}
int pm_block_rules_keep_names(const char *names)
{
    printf("%6lu KEEPRULES_NAMED %s %s\n", now_ms, names && names[0] ? names : "none",
           current && current->name ? current->name : "?");
    return 1;
}
void pm_running_name(const char *name) { (void)name; }   /* PAD-373: a blocks mode names itself */
const char *pm_stock_mode_what(unsigned kind)
{
    return kind & PM_STOCK_BATTLE ? "a battle" : kind & PM_STOCK_MULTIBALL ? "a multiball" : "a stock mode";
}
int pm_event(const char *name)
{
    int i;
    for (i = 0; i < N_EVENTS; i++)
        if (!strcmp(EVENTS[i].name, name)) return EVENTS[i].id;
    return -1;
}
const char *pm_event_name(unsigned id)
{
    int i;
    for (i = 0; i < N_EVENTS; i++)
        if (EVENTS[i].id == (int)id) return EVENTS[i].name;
    return 0;
}

/* ---- the fake inserts (item 157): the Premium 1.16 port's lamp lines the modes can reach ---------- */
/* (x, y): each insert's place on the playfield picture (the port's "at X,Y"), given out only with
 * HARNESS_PLACES=1 (PAD-376: a light show paints them); the GI strings are not placed */
static const struct { const char *name; uint64_t shot; int x, y; } LAMPS[] = {    /* godzilla_le-1.16.port `lamp` */
    { "LEFT RAMP", 0x100000ull, 69, 272 }, { "RIGHT RAMP", 0x200000ull, 199, 189 }, { "BUILDING", 0xc00000ull, 123, 202 },
    { "MAGNA GRAB", 0x80000ull, 89, 260 }, { "MASER", 0x8000000ull, 51, 417 }, { "MASER READY", 0, 67, 425 },
    { "POWERLINE LEFT", 0x10000000ull, 104, 219 }, { "POWERLINE CENTER", 0x20000000ull, 144, 216 },
    { "POWERLINE RIGHT", 0x40000000ull, 212, 204 },
    { "SHIELD LEFT", 0x80000000ull, 189, 335 }, { "SHIELD CENTER", 0x100000000ull, 199, 346 },
    { "SHIELD RIGHT", 0x200000000ull, 215, 356 },
    { "SKILL SHOT", 0x400000000ull, 49, 284 }, { "BIG LOOP", 0x1000000000ull, 195, 251 },
    { "TOP SPINNER", 0x3800ull, 165, 207 },
    { "POP BUMPER", 0x40ull, 251, 413 }, { "TANK 2", 0, 76, 287 }, { "HEAT RAY", 0, 180, 144 },
    { "LOWER PLAYFIELD GI-WHT(X9)", 0, 0, 0 }, { "UPPER PLAYFIELD GI-WHT(X12)", 0, 0, 0 },
    /* PAD-658: the right side's inserts the pack lights by name, and the flashers; PAD-669: the spinners'
     * and the Mecha lane's shot ties as the port has them (ATTACK MECHA is the shield ramp spinner's) */
    { "LEFT SPINNER", 0x800000200ull, 55, 373 }, { "SELECT CITY", 0x2000000000ull, 236, 380 },
    { "MECHA LANE", 0x14000000000ull, 282, 393 }, { "ATTACK MECHA", 0x20000ull, 200, 381 }, { "TANK 6", 0, 227, 394 },
    { "SCOOP BB-BATTLE", 0, 254, 346 }, { "SCOOP BB-GODZILLA PWR UP", 0, 254, 346 },
    { "SCOOP BB-SUMMON ALLY", 0, 254, 346 }, { "SCOOP BB MECHA SPOT", 0, 259, 337 },
    { "TAIL WHIP", 0, 176, 297 }, { "DESTRUCTION JACKPOT", 0, 170, 273 }, { "KAIJU", 0, 127, 392 },
    { "GODZILLA SPOT", 0, 33, 205 }, { "GLOBE FLASH", 0, 287, 206 }, { "TOP SPINNER FLASH", 0x2000ull, 172, 100 },
    { "RIGHT RETURN LANE", 0x10ull, 242, 472 }, { "MASER FLASH", 0x200ull, 30, 388 },
    { "BUILDING SPOT", 0, 57, 382 },
};
#define N_LAMPS (int)(sizeof LAMPS / sizeof LAMPS[0])
static const char *const PATTERN[] = { "solid", "blink", "pulse", "chase" };
static struct { const struct pm_mode *owner; unsigned rgb, ms; int pattern; } held[N_LAMPS];
static int covered;
static int game_words;                 /* PAD-662: `words` */
static int start_film;                 /* PAD-1464: `film` */

static const char *mode_name(const struct pm_mode *m) { return m && m->name ? m->name : "?"; }

static int lamp_is(int k, const char *s, size_t len)
{
    size_t i;
    while (len && *s == ' ') { s++; len--; }
    while (len && s[len - 1] == ' ') len--;
    if (strlen(LAMPS[k].name) != len) return 0;
    for (i = 0; i < len; i++)
        if ((s[i] >= 'a' && s[i] <= 'z' ? s[i] - 32 : s[i]) != LAMPS[k].name[i]) return 0;
    return 1;
}

int pm_lamp_count(void) { return N_LAMPS; }
const char *pm_lamp_at(int i, uint64_t *shots)
{
    if (i < 0 || i >= N_LAMPS) return 0;
    if (shots) *shots = LAMPS[i].shot;
    return LAMPS[i].name;
}
int pm_lamp_find(const char *name)
{
    int k;
    for (k = 0; k < N_LAMPS; k++)
        if (lamp_is(k, name, strlen(name))) return k;
    return -1;
}
int pm_lamp_tie(int i, uint64_t shots) { (void)i; (void)shots; return 0; }    /* PAD-2251: the desk's ties are fixed */
/* PAD-1401: a light of a running mode under a layer of ours that holds the insert waits under it (one deep here) */
static struct { const struct pm_mode *owner; unsigned rgb, ms; int pattern; } under[N_LAMPS];
static void lamp_hold(int k, unsigned rgb, int pattern, unsigned ms)
{
    if (pattern < 0 || pattern > 3) pattern = 0;
    if (!ms) ms = pattern == PM_LAMP_BLINK ? 500 : pattern == PM_LAMP_PULSE ? 1600 : pattern == PM_LAMP_CHASE ? 150 : 0;
    if (held[k].owner && held[k].owner != current && runs_now(current) && runs_now(held[k].owner)
        && layer_rank(held[k].owner) > layer_rank(current)) {
        under[k].owner = current, under[k].rgb = rgb & 0xffffffu, under[k].pattern = pattern, under[k].ms = ms;
        printf("%6lu LAMP UNDER %s %06x %s %u %s\n", now_ms, LAMPS[k].name, rgb & 0xffffffu, PATTERN[pattern], ms,
               mode_name(current));
        return;
    }
    if (held[k].owner && held[k].owner != current && runs_now(held[k].owner))
        under[k].owner = held[k].owner, under[k].rgb = held[k].rgb, under[k].pattern = held[k].pattern,
        under[k].ms = held[k].ms;
    held[k].owner = current;
    held[k].rgb = rgb & 0xffffffu;
    held[k].pattern = pattern;
    held[k].ms = ms;
    printf("%6lu LAMP %s %06x %s %u %s\n", now_ms, LAMPS[k].name, held[k].rgb, PATTERN[pattern], ms, mode_name(current));
}
static void lamp_off(int k)
{
    printf("%6lu LAMP OFF %s %s\n", now_ms, LAMPS[k].name, mode_name(current));
    held[k].owner = 0;
    if (under[k].owner && under[k].owner != current && runs_now(under[k].owner)) {   /* PAD-1401: handed down */
        held[k].owner = under[k].owner, held[k].rgb = under[k].rgb, held[k].pattern = under[k].pattern,
        held[k].ms = under[k].ms;
        printf("%6lu LAMP BACK %s %06x %s\n", now_ms, LAMPS[k].name, held[k].rgb, mode_name(held[k].owner));
    }
    under[k].owner = 0;
}
static void lamps_layer_ended(const struct pm_mode *m)
{
    int k;
    for (k = 0; k < N_LAMPS; k++)
        if (under[k].owner == m) under[k].owner = 0;
}
/* each name of a comma-separated list: fn(k) for an insert found; unknown names are printed */
static int lamp_each(const char *names, void (*fn)(int, unsigned, int, unsigned), unsigned rgb, int pattern, unsigned ms,
                     int release)
{
    const char *s = names, *e;
    int n = 0, k;
    while (s && *s) {
        for (e = s; *e && *e != ','; e++) ;
        for (k = 0; k < N_LAMPS && !lamp_is(k, s, (size_t)(e - s)); k++) ;
        if (k == N_LAMPS) printf("%6lu LAMP UNKNOWN %.*s\n", now_ms, (int)(e - s), s);
        else if (!release) { fn(k, rgb, pattern, ms); n++; }
        else if (held[k].owner == current) { lamp_off(k); n++; }
        s = *e ? e + 1 : e;
    }
    return n;
}
int pm_lamp_set(const char *names, unsigned rgb, int pattern, unsigned ms)
{
    return lamp_each(names, lamp_hold, rgb, pattern, ms, 0);
}
int pm_lamp_shot(uint64_t shots, unsigned rgb, int pattern, unsigned ms)
{
    int k, n = 0;
    for (k = 0; k < N_LAMPS; k++)
        if (LAMPS[k].shot & shots) { lamp_hold(k, rgb, pattern, ms); n++; }
    return n;
}
int pm_lamp_release(const char *names) { return lamp_each(names, 0, 0, 0, 0, 1); }
int pm_lamp_release_shot(uint64_t shots)
{
    int k, n = 0;
    for (k = 0; k < N_LAMPS; k++)
        if ((LAMPS[k].shot & shots) && held[k].owner == current) { lamp_off(k); n++; }
    return n;
}
int pm_lamp_release_all(void)
{
    int k, n = 0;
    for (k = 0; k < N_LAMPS; k++)
        if (held[k].owner && held[k].owner == current) { lamp_off(k); n++; }
    return n;
}
/* PAD-415: a hit's strobe and the game's hit sounds. Off unless HARNESS_HITS=1 (the examples' own tests count every
 * line), on: "STROBE <shots>" and "HIT SOUND <n>", and a port with eight of them. */
static int hits_on(void)
{
    static int on = -1;
    if (on < 0) { const char *e = getenv("HARNESS_HITS"); on = e && e[0] == '1'; }
    return on;
}
int pm_lamp_flash(uint64_t shots, unsigned rgb, unsigned ms)
{
    int k, n = 0;
    if (!hits_on()) return 0;
    for (k = 0; k < N_LAMPS; k++)
        if (LAMPS[k].shot & shots) n++;
    if (n) printf("%6lu STROBE %llx %06x %u\n", now_ms, (unsigned long long)shots, rgb & 0xffffffu, ms);
    return n;
}
int pm_hit_sounds(void) { return hits_on() ? 8 : 0; }
int pm_hit_sound(int n)
{
    if (!hits_on()) return 0;
    printf("%6lu HIT SOUND %d\n", now_ms, n);
    return 1;
}
/* PAD-411: the game's own light shows - none on the desk, so the examples play their own kit shows as before */
int pm_game_show(int n) { (void)n; return 0; }
int pm_game_show_named(const char *name) { (void)name; return 0; }
void pm_game_show_stop(void) {}
int pm_game_show_playing(void) { return 0; }
int pm_game_shows(void) { return 0; }
/* hud-layers: the inserts are placed only with HARNESS_PLACES=1 (PAD-376), so the examples' shows
 * paint none unless a test asks. A paint holds the insert solid, quietly: no LAMP line, but every
 * change of colour is counted ("END paints <n>") and "lamps" lists the painted inserts as HELD. */
static unsigned long paints;
static int places(void)
{
    static int on = -1;
    if (on < 0) { const char *e = getenv("HARNESS_PLACES"); on = e && e[0] == '1'; }
    return on;
}
int pm_lamp_xy(int i, int *x, int *y)
{
    if (!places() || i < 0 || i >= N_LAMPS || !(LAMPS[i].x || LAMPS[i].y)) return 0;
    *x = LAMPS[i].x;
    *y = LAMPS[i].y;
    return 1;
}
int pm_lamp_paint(int i, unsigned rgb)
{
    if (!places() || i < 0 || i >= N_LAMPS) return 0;
    rgb &= 0xffffffu;
    if (held[i].owner == current && held[i].pattern == PM_LAMP_SOLID && held[i].rgb == rgb) return 1;
    held[i].owner = current;
    held[i].rgb = rgb;
    held[i].pattern = PM_LAMP_SOLID;
    held[i].ms = 0;
    paints++;
    if (getenv("HARNESS_PAINT_LOG")) printf("%6lu PAINT %s %06x %s\n", now_ms, LAMPS[i].name, rgb, mode_name(current));
    return 1;
}
int pm_lamp_priority(unsigned p)
{
    printf("%6lu LAMP PRIORITY %u %s\n", now_ms, p, mode_name(current));
    return (int)p;
}
int pm_lamp_layers(unsigned *priorities, int max) { (void)priorities; (void)max; return -1; }
static int lamps_held(void)
{
    int k, n = 0;
    for (k = 0; k < N_LAMPS; k++) n += held[k].owner != 0;
    return n;
}

/* the display arbitration, as the runtime keeps it: only the RUNNING mode may hold a priority */
static void disp_linger_release(const char *why)
{
    printf("%6lu DISPLAY released %s (%s)\n", now_ms, mode_name(disp_owner), why);
    disp_prio = 0;
    disp_owner = 0;
    disp_linger_until = 0;
    backdrop_hold_over();
}

int pm_display_priority(unsigned p)
{
    if (!p) {
        if (disp_prio && disp_owner == current) {
            printf("%6lu DISPLAY 0 %s\n", now_ms, mode_name(current));
            disp_prio = 0;
            disp_owner = 0;
            disp_linger_until = 0;
            backdrop_hold_over();
        }
        return 1;
    }
    if (!runs_now(current)) return 0;
    disp_prio = p > 255 ? 255 : p;
    disp_owner = current;
    printf("%6lu DISPLAY %u %s\n", now_ms, disp_prio, mode_name(current));
    return 1;
}
int pm_display_covered(void) { return covered; }      /* PAD-658: held or not (a note looks too) */
int pm_start_film(void) { return in_game && start_film; }   /* PAD-1464 */
int pm_start_busy(void) { return pm_start_film(); }          /* PAD-2829 */
/* nobody is asked on the desk, but with HARNESS_ASK=1 the player up is, once: "SAVEDUSE <player> <on>" is the answer */
static int ask_told;
static int ask_due(void) { const char *e = getenv("HARNESS_ASK"); return e && e[0] == '1' && in_game && !ask_told; }
int pm_saved_ask(int on) { return on && ask_due(); }
int pm_saved_use(unsigned player, int on)
{
    if (ask_due()) printf("%6lu SAVEDUSE %u %d\n", now_ms, player, on != 0);
    ask_told = 1;
    return on != 0;
}
int pm_saved_using(unsigned player) { (void)player; return ask_due() ? 2 : 1; }
int pm_game_words(void) { return in_game && game_words; }   /* PAD-662 */
int pm_end_holding(unsigned ms)
{
    if (!running || running != current) return 0;
    if (disp_prio && disp_owner == current && ms) {
        disp_linger_until = now_ms + ms;
        printf("%6lu DISPLAY lingers %s %u ms\n", now_ms, mode_name(current), ms);
    }
    pm_end();
    return 1;
}

/* ---- the runtime's part: call every mode ----------------------------------------------------- */
#define EACH_MODE(m) for (const struct pm_mode *const *pp = __start_pm_modes; pp < __stop_pm_modes && ((m) = *pp, 1); pp++)

static void tick(void)
{
    const struct pm_mode *m;
    ticks++;
    now_ms = ticks * 1000 / 60;
    shield_tick();
    mechs_tick();
    in_tick();                                   /* PAD-1656: before the modes' ticks, as the runtime's */
    sg_tick();
    EACH_MODE(m) if (m->tick) { current = m; m->tick(); }
    current = 0;
    if (disp_prio && running != disp_owner && disp_linger_until && !running && now_ms < disp_linger_until) {
        /* an ending: the hold stays (pm_end_holding) */
    } else if (disp_prio && running != disp_owner && disp_linger_until) {
        disp_linger_release(running ? "another mode began" : "its ending is over");
    } else if (disp_prio && running != disp_owner) {    /* the runtime's display_tick does the same */
        printf("%6lu DISPLAY released %s (the mode that held it ended)\n", now_ms, mode_name(disp_owner));
        disp_prio = 0;
        disp_owner = 0;
    }
}

static void dispatch(uint64_t mask)
{
    const struct pm_mode *m, *order[LAYERS_MAX + 1];
    int n = 0, i, j;
    shield_knock(mask);
    shot_claim = -1;
    shot_delivering = 1;
    for (i = 0; i < n_layers; i++) order[n++] = layers[i].m;   /* PAD-1401: ours running, top-down, first */
    if (n && running) order[n++] = running;
    for (i = 1; i < n; i++)
        for (j = i; j > 0 && layer_rank(order[j]) > layer_rank(order[j - 1]); j--) {
            const struct pm_mode *t = order[j];
            order[j] = order[j - 1];
            order[j - 1] = t;
        }
    for (i = 0; i < n; i++)
        if (order[i]->shot) { current = order[i]; order[i]->shot(mask); }
    EACH_MODE(m) {
        for (i = 0; i < n && order[i] != m; i++) ;
        if (i == n && m->shot) { current = m; m->shot(mask); }
    }
    current = 0;
    shot_delivering = 0;
}

static void ticks_for_ms(unsigned long ms)
{
    unsigned long until = now_ms + ms;
    while (now_ms < until) tick();
}

int main(int argc, char **argv)
{
    const struct pm_mode *m;
    int k;
    EACH_MODE(m) if (m->init) { current = m; m->init(); }
    current = 0;
    ticks_for_ms(1000);
    for (k = 1; k < argc; k++) {
        const char *c = argv[k];
        if (!strcmp(c, "tick")) { long n = atol(argv[++k]); while (n-- > 0) tick(); }
        else if (!strcmp(c, "secs")) ticks_for_ms((unsigned long)(atof(argv[++k]) * 1000.0));
        else if (!strcmp(c, "ms")) ticks_for_ms((unsigned long)atol(argv[++k]));
        else if (!strcmp(c, "shot")) {
            uint64_t mask = pm_shot(argv[++k]);
            if (!mask) { fprintf(stderr, "no shot named %s\n", argv[k]); return 2; }
            printf("%6lu >> shot %s\n", now_ms, argv[k]);
            dispatch(0x1);
            dispatch(mask);
            ticks_for_ms(50);
        } else if (!strcmp(c, "switches")) {          /* PAD-675: n playfield switch hits (0x1 each), 20 ms apart */
            long n = atol(argv[++k]);
            printf("%6lu >> switches %ld\n", now_ms, n);
            while (n-- > 0) { dispatch(0x1); ticks_for_ms(20); }
        } else if (!strcmp(c, "raw")) {
            dispatch(strtoull(argv[++k], 0, 0));
        } else if (!strcmp(c, "event")) {
            int id = pm_event(argv[++k]);
            printf("%6lu >> event %s\n", now_ms, argv[k]);
            EACH_MODE(m) if (m->event && id >= 0) { current = m; m->event((unsigned)id); }
            current = 0;
        } else if (!strcmp(c, "pick")) {                /* PAD-706: the player picks battle slot n */
            unsigned slot = (unsigned)atoi(argv[++k]);
            int took = -1;
            printf("%6lu >> pick %u\n", now_ms, slot);
            if (slot < 16 && roster_fn[slot]) { current = roster_by[slot]; took = roster_fn[slot](slot); current = 0; }
            printf("%6lu PICK %u -> %d\n", now_ms, slot, took);
            ticks_for_ms(50);
        } else if (!strcmp(c, "pickmore")) {            /* PAD-707: the player picks a new monster on the screen (MORE KAIJU */
            const char *who = argv[++k];
            int took = -1, j;
            printf("%6lu >> pickmore %s\n", now_ms, who);
            for (j = 0; j < more_n; j++)
                if (!strcmp(more_m[j].name, who)) {
                    current = more_m[j].by; more_picked = more_m[j].name;
                    took = more_m[j].fn(more_m[j].slot);
                    more_picked = 0; current = 0;
                    break;
                }
            printf("%6lu PICKMORE %s -> %d\n", now_ms, who, took);
            ticks_for_ms(50);
        } else if (!strcmp(c, "gamestart")) {           /* PAD-710: the game starts its own mode n */
            unsigned id = (unsigned)atoi(argv[++k]);
            int took = -1;
            printf("%6lu >> gamestart %u\n", now_ms, id);
            if (id < 128 && place_fn[id]) { current = place_by[id]; took = place_fn[id](id); current = 0; }
            printf("%6lu GAMESTART %u -> %d\n", now_ms, id, took);
            ticks_for_ms(50);
        } else if (!strcmp(c, "battle")) { battle = atoi(argv[++k]); printf("%6lu >> battle %d\n", now_ms, battle); }
        else if (!strcmp(c, "multiball")) { multiball = atoi(argv[++k]); printf("%6lu >> multiball %d\n", now_ms, multiball); }
        else if (!strcmp(c, "timed")) { timed = atoi(argv[++k]); printf("%6lu >> timed %d\n", now_ms, timed); }
        else if (!strcmp(c, "aside")) { aside_up = atoi(argv[++k]); printf("%6lu >> aside %d\n", now_ms, aside_up); }
        else if (!strcmp(c, "way")) { wizard_way = atoi(argv[++k]); printf("%6lu >> way %d\n", now_ms, wizard_way); }
        else if (!strcmp(c, "shield")) {             /* the game turns the platform itself (its ball search) */
            shield_to = shield_at = !strcmp(argv[++k], "toward") ? PM_SHIELD_TOWARD : PM_SHIELD_AWAY;
            printf("%6lu >> shield %s\n", now_ms, argv[k]);
        } else if (!strcmp(c, "balls")) { balls_in_play = atoi(argv[++k]); printf("%6lu >> balls in play %d\n", now_ms, balls_in_play); }
        else if (!strcmp(c, "women")) {              /* PAD-889 */
            women_mult = (unsigned)atoi(argv[++k]);
            if (!women_mult) women_mult = 1;
            printf("%6lu >> Bond Women multiplier %uX\n", now_ms, women_mult);
        }
        else if (!strcmp(c, "ball_end")) {
            printf("%6lu >> ball_end\n", now_ms);
            beh_ms = 0;
            beh_release = 0;
            beh_asking = 1;
            EACH_MODE(m) if (m->ball_end) { current = m; m->ball_end(); }
            current = 0;
            beh_asking = 0;
            mechs_let_go("the ball ended");
            sg_leave("the ball ended");          /* PAD-1656 */
            if (beh_ms) {                            /* the game's end of ball waits (the modes' ticks go on) */
                unsigned long until = now_ms + beh_ms;
                while (!beh_release && now_ms < until) tick();
            }
            beh_holding = 0;
            tilted = 0;
            printf("%6lu BALL END goes on\n", now_ms);
        } else if (!strcmp(c, "tilt")) {           /* PAD-622: this ball tilted */
            printf("%6lu >> tilt\n", now_ms);
            tilted = 1;
        } else if (!strcmp(c, "press") || !strcmp(c, "release")) {   /* PAD-1656: a cabinet button */
            int b = in_button(argv[++k]);
            printf("%6lu >> %s %s\n", now_ms, c, argv[k]);
            in_edge(b, c[0] == 'p');
        } else if (!strcmp(c, "lane")) {           /* PAD-1656: a ball waits in the shooter lane (1) or not */
            desk_lane = atoi(argv[++k]) != 0;
            printf("%6lu >> lane %d\n", now_ms, desk_lane);
        } else if (!strcmp(c, "tap")) {
            int b = in_button(argv[++k]);
            long ms = k + 1 < argc && argv[k + 1][0] >= '0' && argv[k + 1][0] <= '9' ? atol(argv[++k]) : 100;
            printf("%6lu >> tap %s %ld ms\n", now_ms, IN_NAMES[b], ms);
            in_edge(b, 1);
            ticks_for_ms((unsigned long)ms);
            in_edge(b, 0);
            ticks_for_ms(50);
        } else if (!strcmp(c, "mash") || !strcmp(c, "alternate")) {
            int alt = c[0] == 'a', b = alt ? PM_BTN_LEFT : in_button(argv[++k]), n;
            double per = atof(argv[++k]), secs = atof(argv[++k]);
            unsigned long period = per > 0 ? (unsigned long)(1000.0 / per) : 1000ul;
            printf("%6lu >> %s %s %g a second for %g s\n", now_ms, c, alt ? "flippers" : IN_NAMES[b], per, secs);
            for (n = 0; n < (int)(per * secs + 0.5); n++) {
                int which = alt ? (n & 1 ? PM_BTN_RIGHT : PM_BTN_LEFT) : b;
                in_edge(which, 1);
                ticks_for_ms(period / 2);
                in_edge(which, 0);
                ticks_for_ms(period - period / 2);
            }
        } else if (!strcmp(c, "inputlog")) {
            in_log = atoi(argv[++k]);
        } else if (!strcmp(c, "scoop")) {          /* PAD-395: a ball settles in the scoop */
            printf("%6lu >> scoop\n", now_ms);
            scoop_settle();
        } else if (!strcmp(c, "points")) {         /* PAD-503: the game scores for the player up */
            unsigned long long v = strtoull(argv[++k], 0, 0);
            if (player >= 1 && player <= 4) score[player] += v;
            printf("%6lu >> points %llu\n", now_ms, v);
        } else if (!strcmp(c, "hold")) {           /* PAD-503: the game holds play for a moment and carries on (James
                                                    * Bond's end of a mode or multiball: pm_in_game() is 0 meanwhile) */
            unsigned long ms = (unsigned long)(atof(argv[++k]) * 1000.0);
            printf("%6lu >> hold %lu ms\n", now_ms, ms);
            in_game = 0;
            ticks_for_ms(ms);
            in_game = 1;
            printf("%6lu >> hold over\n", now_ms);
        } else if (!strcmp(c, "player")) player = (unsigned)atoi(argv[++k]);
        else if (!strcmp(c, "done")) {               /* PAD-747: the player up completes one of the game's modes */
            unsigned id = (unsigned)atoi(argv[++k]);
            if (id < 128) desk_done[player <= 4 ? player : 0][id] = 1;
            printf("%6lu >> done %u (player %u)\n", now_ms, id, player);
            ticks_for_ms(50);
        }
        else if (!strcmp(c, "game_over")) in_game = 0;
        else if (!strcmp(c, "new_game")) {
            int p;
            for (p = 0; p < 5; p++) score[p] = 0;
            memset(desk_done, 0, sizeof desk_done);
            in_game = 1;
            player = 1;
            printf("%6lu >> new_game\n", now_ms);
        } else if (!strcmp(c, "service")) {     /* PAD-1660: the coin door's Service Select (the service menu) */
            desk_service++;
            printf("%6lu >> service\n", now_ms);
            ticks_for_ms(50);
        } else if (!strcmp(c, "cliptaken")) {   /* PAD-1835: the game's own clip takes the one surface */
            if (clip_on) { printf("%6lu CLIP TAKEN\n", now_ms); clip_taken++; }
            clip_on = 0;
            ticks_for_ms(50);
        } else if (!strcmp(c, "clipend")) {     /* PAD-1660: the clip playing comes to its end by itself */
            if (clip_on) printf("%6lu CLIP ENDED\n", now_ms);
            clip_on = 0;
            ticks_for_ms(50);
        } else if (!strcmp(c, "trigger")) {
            const char *eq = strchr(argv[++k], '=');
            size_t n = eq ? (size_t)(eq - argv[k]) : strlen(argv[k]);
            snprintf(trigger_file, sizeof trigger_file, "%.*s", (int)n, argv[k]);
            snprintf(trigger_text, sizeof trigger_text, "%s", eq ? eq + 1 : "");
            ticks_for_ms(600);                 /* the modes look twice a second */
        } else if (!strcmp(c, "rescene")) {
            for (int i = 0; i < n_nodes; i++)
                if (strncmp(nodes[i].name, "STALE:", 6)) {
                    char was[160];
                    snprintf(was, sizeof was, "%s", nodes[i].name);
                    snprintf(nodes[i].name, sizeof nodes[i].name, "STALE:%.150s", was);
                }
            printf("%6lu >> rescene\n", now_ms);
        } else if (!strcmp(c, "covered")) {
            covered = atoi(argv[++k]);
            printf("%6lu >> covered %d\n", now_ms, covered);
        } else if (!strcmp(c, "film")) {
            start_film = atoi(argv[++k]);
            printf("%6lu >> film %d\n", now_ms, start_film);
        } else if (!strcmp(c, "words")) {
            game_words = atoi(argv[++k]);
            printf("%6lu >> words %d\n", now_ms, game_words);
        } else if (!strcmp(c, "lamps")) {
            int n = 0;
            for (int i = 0; i < N_LAMPS; i++)
                if (held[i].owner) {
                    printf("%6lu HELD %s %06x %s %u %s\n", now_ms, LAMPS[i].name, held[i].rgb, PATTERN[held[i].pattern],
                           held[i].ms, mode_name(held[i].owner));
                    n++;
                }
            if (!n) printf("%6lu HELD none\n", now_ms);
        } else {
            fprintf(stderr, "unknown command %s\n", c);
            return 2;
        }
    }
    printf("%6lu END score player 1 %llu\n", now_ms, (unsigned long long)score[1]);
    printf("%6lu END lamps held %d, display priority %u\n", now_ms, lamps_held(), disp_prio);
    if (places()) printf("%6lu END paints %lu\n", now_ms, paints);
    if (gfx_lists) printf("%6lu END gfx lists %lu quads %lu\n", now_ms, gfx_lists, gfx_quads);
    return 0;
}
