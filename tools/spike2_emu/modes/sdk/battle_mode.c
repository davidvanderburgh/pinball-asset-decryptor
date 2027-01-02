/* PAD-2078: the split flipper battle - two players, one game: player 1 has the left flipper, player 2 the right.
 *
 * The app (pinball_decryptor/plugins/stern/battle_build.py) makes a code mode of this file for a card project with
 * the battle ticked on its Play options page: it puts the battle's settings in front of it as BATTLE_CFG (the text
 * split_battle.cfg_text writes), its pictures in <slug>.padgfx and its music on beds of its own (assets.json). Picked
 * on the start menu's Challenge list, the challenge game's one ball is the whole fight:
 *
 *   select    player 1 picks a fighter (left flipper back, right flipper on, Action picks), then player 2
 *   place     the place they fight at, the same way
 *   intro     the two face off
 *   rounds    each round lights each player's shots (the side across from their flipper) in their colour: all of
 *             them, a few moving on, or a few at random; in any round the owner's number of them are bonus shots
 *             (round 6), worth 2x or 3x, blinking or fading, staying put or moving once hit and/or every few
 *             seconds. A round's swap shots (round 9) are one player's for a few seconds, then the other's, back
 *             and forth, lit for whoever holds them and blinking for 2 s before they change hands. The challenge's
 *             ball is served only as round 1's card shows. A lit hit harms the rival and fills
 *             the power bar; a full bar fires the ability by itself (both players may fill theirs at once, so no
 *             button fires it). The ball save lasts the round. At its end the flippers go dead and the next screen
 *             (the next round's card, the combos, the ending) comes at once: the balls drain behind it, the last
 *             one back to the shooter lane (or the scoop), held, and the next round waits only for that.
 *   combo     right before the last round played: button combos (L R A). Both players' portraits first (round 6), then before
 *             each turn the next player's, a pause to change places. Player 1's is shown a few seconds and hidden,
 *             then they enter it against the clock; then player 2's, a different one; and so on, each pair longer.
 *             Whoever makes more gets back a part of their health.
 *   ending    more health wins: the loser's fighter is sent through a building, the winner's celebrates and scores;
 *             then the game ends the way its own challenges do (round 6): no end of ball bonus, no next ball, its
 *             high score entry and attract mode, the ending's screen kept up until the game is over.
 *
 * Music: each part's bed, and (round 6) another for music modes 2.. the card's MUSIC MODE setting picks.
 * Auto quit (round 6): no flipper pressed for the owner's seconds (the operator's BATTLE AUTO QUIT when the card has
 * it) and the battle ends the game.
 *
 * Round 18 (DoomWalrus666): Mind Control, an ability that makes the rival's flipper fire from your button for a few
 * seconds (pm_flipper_follow). Allies: after the fighter, each player picks one of up to 3 allies ("ally" lines,
 * the operator's BATTLE ALLIES), which comes in by itself on its trigger (time, low health, Action, hits, falling
 * behind, a knockout save) to heal, harm, freeze, ... a set number of times. The tournament: a second start menu
 * entry beside the battle (BATTLE TOURNAMENT) where each player picks 3 fighters in order and uses one per round,
 * health full again each round; more rounds won wins, then more health left.
 *
 * Without BATTLE_CFG (the SDK's own compile check) it carries a small battle of its own. */
#include "pad_mode.h"
#include "pad_mode_assets.h"

#ifndef BATTLE_CFG
#define BATTLE_CFG "battle on\ntitle KAIJU BATTLE\ngfx kaiju_battle.padgfx\nnumbers 1000 50 250\n" \
    "round 1 75 all 0 0 0 1 0 0 2 blink hit 10\nround 2 60 rotate 2 10 0 1 2 30 2 blink hit 10\n" \
    "round 3 30 random 2 0 1 3 0 0 2 blink hit 10\nidle 60\ncombo 1 3 3 1 3 3 20 4 3\nside 1 0x00600000 PLAYER 1\nside 2 0x08180000 PLAYER 2\n" \
    "fighter 1 3c8cff blast 15 0 f1_1 GODZILLA|1954|ATOMIC BREATH|The first.\n" \
    "fighter 2 ff3c3c freeze 5 0 f2_1 MEGALON|1973|DRILL LOCK|The drill.\n" \
    "place place_1 TOKYO\n"
#endif
#ifndef BATTLE_SLUG
#define BATTLE_SLUG "kaiju_battle"
#endif

#define TPS        60
#define NF         10
#define NPLACE     8
#define SW         1360.0f
#define SH         768.0f

static struct pa_assets own = { .folder = BATTLE_SLUG };

/* ---- the settings ------------------------------------------------------------------------------------------ */
struct fighter { unsigned rgb; char kind[10]; unsigned value; int autofire; char pic[12];
                 char name[16]; char sub[62]; char ability[18]; char bio[182];
                 char does[100];                /* round 16: what the ability does, in a sentence */
                 unsigned size;                 /* round 11: its own size, % of the battle's (0 = 100) */
                 unsigned hold_ms; int shake;     /* round 11: its special move's least time on screen, its shake */
                 unsigned own;                    /* round 20: its own colour (rgb is the player's with simple colours) */
                 char spic[12];                   /* ... and its drawn card in the player's colour ("" none) */
                 unsigned power;                  /* PAD-2738: its own power bar damage to fill, tenths (0 the battle's) */
                 char cword[68];                /* PAD-2257: the word for its colour in the helper text */
                 int front; };                    /* PAD-2844: drawn over the other player's fighter */
/* a fighter's own animation (PAD-2078 round 2): a sheet of frames on the set, cols across */
enum { A_IDLE, A_HIT, A_SPECIAL, A_HURT, A_N };     /* round 10: A_HURT, the owner's picture as it is hit */
struct anim { char pic[16]; unsigned fw, fh, cols, n, fps, loop; };
/* a bonus group (round 6, two of them from round 7, three from round 14): n of a player's lit shots, g[0] worth 2x,
 * g[1] 3x and g[2] 4x, all lit at once; look 0 blink, 1 fade (round 15: 2 strobe, 3 heartbeat, 4 colour and white,
 * 5 chase); move 0 stay, 1 once hit, 2 every *every* s, 3 both */
struct bgrp { unsigned n, look, move, every; };
#define NBG 3
enum { LK_BLINK, LK_FADE, LK_STROBE, LK_BEAT, LK_WHITE, LK_CHASE, LK_N };
static const char *const look_word[LK_N] = { "blink", "fade", "strobe", "beat", "white", "chase" };
static const char *const look_shown[LK_N] = { "BLINKING", "FADING", "STROBE", "HEARTBEAT", "COLOR AND WHITE",
                                              "CHASING" };
static int s_eq(const char *a, const char *b);
static unsigned look_of(const char *w)
{
    unsigned k;
    for (k = 0; k < LK_N; k++) if (s_eq(w, look_word[k])) return k;
    return LK_BLINK;
}
/* round 9: the round's swap shots (mask) are one player's for swap_secs, then the other's, back and forth, player
 * swap_first (0, 1) first; 0 none */
struct round { unsigned secs; char lit[8]; unsigned count, every, balls, add_balls, add_at; struct bgrp g[NBG];
               uint64_t swap; unsigned swap_secs, swap_first; };
/* round 18 (DoomWalrus666: "Allies ... 3 per player to choose from, pick 1"): an ally comes into the fight when its
 * trigger says, does its ability (a fighter's, or "power": the power bar filled by value %), up to `uses` times.
 * Triggers: T_TIME every tval s of a round, T_HEALTH its player's health under tval %, T_ACTION its player holds their
 * flipper and presses Action, T_HITS every tval lit hits of its player's, T_BEHIND its player behind by tval % of the
 * health, T_KO a hit that would knock its player out (they stay in with 1) */
#define NA 3
enum { T_TIME, T_HEALTH, T_ACTION, T_HITS, T_BEHIND, T_KO, T_N };
static const char *const trig_word[T_N] = { "time", "health", "action", "hits", "behind", "ko" };
struct ally { unsigned rgb; char kind[10]; unsigned value; int trig; unsigned tval, uses; char pic[12], snd[16];
              char name[16]; char does[100]; char when[80]; unsigned own; };
#define NMUSIC 8                             /* music modes with music of their own (split_battle.MUSIC_MODES_MAX) */
#define NSLOT 14                             /* the music parts; SLOTS */
#define NROUND 9                             /* round 23: the most rounds a battle has (split_battle.ROUNDS_MAX) */
#define NHARM 48                             /* ... and the most shots with a harm of their own */
struct hshot { uint64_t mask; unsigned harm; };
static struct {
    int on;
    char title[32], gfx[48];
    /* round 23 (DoomWalrus666: "Left Spinner = 0.3 harm per spin"): health, harm and the power bar are in TENTHS */
    unsigned health, damage, power;          /* power: the harm lit shots deal to fill the bar */
    unsigned n_rounds, min_rounds;           /* round 23: the rounds set up, the fewest the operator may pick */
    unsigned healths[NROUND];                /* round 23: each round's health (variable health), [0] 0 = off */
    struct hshot hs[NHARM]; int nh;          /* round 23: the shots with a harm of their own */
    struct round r[NROUND];
    unsigned combo_on, combo_count, combo_first, combo_grow, combo_secs, combo_show, combo_heal;
    unsigned combo_intro, combo_pause;       /* round 6: both portraits first; the next player's before each turn */
    unsigned idle;                           /* round 6: seconds with no flipper before the battle quits, 0 never */
    unsigned size;                           /* round 10: the fighters' height on the fight screen, % of FIGHTER_H */
    unsigned card;                           /* round 14: seconds each round's card (its objectives) shows */
    unsigned end_s;                          /* round 15: seconds the victory screen (and BATTLE OVER) stays up */
    unsigned win_wait, win_speed;            /* round 21: seconds the winner glows first; the victory's speed, percent */
    int load_s;                              /* PAD-2200: the loading picture's least seconds, -1 no loading picture */
    uint64_t side[2];
    char side_title[2][24];
    struct fighter f[2][NF];
    int nf[2];
    struct anim an[2][NF][A_N];
    char intro[2][NF][16];                   /* a fighter's intro video: its clip's cue ("" none; round 3) */
    char snd[2][NF][3][16];                  /* round 16: a fighter's own sounds, [special move, victory, (round 17)
                                              * picked on the select screen]: calls */
    unsigned outline;                        /* round 16: the rim round words in a fighter's colour (white, black) */
    char place_pic[NPLACE][12], place[NPLACE][24];
    int nplace;
    char music[NMUSIC][NSLOT][16];           /* [music mode - 1][SLOTS]: a bed */
    unsigned flipper[2];                     /* each player's flipper(s), the framework's indexes as bits */
    struct ally al[2][NA];                   /* round 18: each side's allies ("ally" lines) */
    int na[2], allies_on;                    /* ... how many; "allies on" (the owner's Allies tick box) */
    struct anim aan[2][NA][2];               /* round 22: an ally's own pictures, standing and its special move */
    int tourney_on;                          /* round 18: "tournament on" - the start menu offers the tournament too */
    int simple_on; unsigned simple[2];       /* round 20: "simple <rgb1> <rgb2>" - one colour for all of a player's */
    char helper[2][164];                     /* round 20: "helper <side> <words>" - the message under each name */
    char simple_word[2][68];                 /* PAD-2257: "simpleword <side> <word>" - the word for simple[side] */
    unsigned back, small;                    /* round 23: "back 1" a dark plate behind the small words of the fight;
                                              * "small <percent>" their size */
    /* round 26 (DoomWalrus666: "a beep ... for the last 5 seconds", "timer numbers bold and flashing red", "GI goes
     * dark when the timer hits zero"): "tick <s> <cue>", "timeup <cue>", "timer <s> <rgb>", "gidark 1" */
    unsigned tick_s; char tick_cue[16], timeup_cue[16];
    unsigned timer_s, timer_rgb; int gi_dark;
    /* round 26: the tiebreaker, "tie <on> <least ms> <most ms> <title ms> <how-to ms> <get ready ms>"; its words
     * ("tiesay <title|how|ready|attack> <words>") are pictures of the set, drawn from the font only without them */
    int tie_on; unsigned tie_min, tie_max, tie_title, tie_how, tie_ready;
    char tie_say[4][164];
    char tie_cue[2][16];                     /* PAD-2844: the sounds of GET READY and ATTACK, "tiesound ready|attack <cue>" */
    unsigned rwin;                           /* PAD-2844: seconds a tournament round's winner shows, "roundwin <s>", 0 off */
} cfg;
/* round 19 (DoomWalrus666: "all the game elements can be set differently for tournament setup"): the numbers a fight
 * plays by, a set for the normal battle and one for the tournament ("tour <line>" lines in battle.cfg; with none, the
 * tournament plays by the normal set). cfg holds the fight's own set: on_pick loads it. */
/* round 28 (DoomWalrus666: "change elements of the fighters based on whether it is normal version or tournament
 * version"): what a fighter can have another value of in the tournament. Only these: the lines after the "tour" ones
 * (sounds, pictures) are both versions' */
struct ftune { char kind[10]; unsigned value; char ability[18], does[100]; unsigned size, hold_ms, power; int shake, front; };
struct play { struct ftune ft[2][NF]; unsigned health, damage, power, card, end_s, win_wait, win_speed; struct round r[NROUND];
              unsigned n_rounds, min_rounds, healths[NROUND]; struct hshot hs[NHARM]; int nh;
              unsigned combo_on, combo_count, combo_first, combo_grow, combo_secs, combo_show, combo_heal;
              unsigned combo_intro, combo_pause; };
static struct play play_norm, play_tour;
static void play_save(struct play *p)
{
    int k, i;
    for (k = 0; k < 2; k++) for (i = 0; i < NF; i++) {
        const struct fighter *f = &cfg.f[k][i];
        struct ftune *t = &p->ft[k][i];
        __builtin_memcpy(t->kind, f->kind, sizeof t->kind);
        __builtin_memcpy(t->ability, f->ability, sizeof t->ability);
        __builtin_memcpy(t->does, f->does, sizeof t->does);
        t->value = f->value; t->size = f->size; t->hold_ms = f->hold_ms; t->power = f->power; t->shake = f->shake; t->front = f->front;
    }
    p->health = cfg.health; p->damage = cfg.damage; p->power = cfg.power; p->card = cfg.card; p->end_s = cfg.end_s;
    p->win_wait = cfg.win_wait; p->win_speed = cfg.win_speed;
    __builtin_memcpy(p->r, cfg.r, sizeof p->r);
    p->n_rounds = cfg.n_rounds; p->min_rounds = cfg.min_rounds; p->nh = cfg.nh;
    __builtin_memcpy(p->healths, cfg.healths, sizeof p->healths);
    __builtin_memcpy(p->hs, cfg.hs, sizeof p->hs);
    p->combo_on = cfg.combo_on; p->combo_count = cfg.combo_count; p->combo_first = cfg.combo_first;
    p->combo_grow = cfg.combo_grow; p->combo_secs = cfg.combo_secs; p->combo_show = cfg.combo_show;
    p->combo_heal = cfg.combo_heal; p->combo_intro = cfg.combo_intro; p->combo_pause = cfg.combo_pause;
}
static void play_load(const struct play *p)
{
    int k, i;
    for (k = 0; k < 2; k++) for (i = 0; i < NF; i++) {
        struct fighter *f = &cfg.f[k][i];
        const struct ftune *t = &p->ft[k][i];
        __builtin_memcpy(f->kind, t->kind, sizeof f->kind);
        __builtin_memcpy(f->ability, t->ability, sizeof f->ability);
        __builtin_memcpy(f->does, t->does, sizeof f->does);
        f->value = t->value; f->size = t->size; f->hold_ms = t->hold_ms; f->power = t->power; f->shake = t->shake; f->front = t->front;
    }
    cfg.health = p->health; cfg.damage = p->damage; cfg.power = p->power; cfg.card = p->card; cfg.end_s = p->end_s;
    cfg.win_wait = p->win_wait; cfg.win_speed = p->win_speed;
    __builtin_memcpy(cfg.r, p->r, sizeof cfg.r);
    cfg.n_rounds = p->n_rounds; cfg.min_rounds = p->min_rounds; cfg.nh = p->nh;
    __builtin_memcpy(cfg.healths, p->healths, sizeof cfg.healths);
    __builtin_memcpy(cfg.hs, p->hs, sizeof cfg.hs);
    cfg.combo_on = p->combo_on; cfg.combo_count = p->combo_count; cfg.combo_first = p->combo_first;
    cfg.combo_grow = p->combo_grow; cfg.combo_secs = p->combo_secs; cfg.combo_show = p->combo_show;
    cfg.combo_heal = p->combo_heal; cfg.combo_intro = p->combo_intro; cfg.combo_pause = p->combo_pause;
}
static unsigned char drawn_f[2][NF];   /* PAD-2169: fighters whose card the app drew (battle.cfg `drawn` lines) */

static const char *const SLOTS[NSLOT] = { "intro", "round1", "round2", "combo", "round3", "ending", "select",
                                           "round4", "round5", "round6", "round7", "round8", "round9",      /* round 23 */
                                           "tie" };                 /* round 27 */
#define M_SELECT 6                           /* round 7: the fighter select's music, till the intros */
#define M_TIE 13                             /* round 27: the tiebreaker's, from its first text to the victory */

static int s_eq(const char *a, const char *b) { while (*a && *a == *b) { a++; b++; } return *a == *b; }
static void s_cpy(char *d, unsigned cap, const char *s, unsigned n)
{
    unsigned i = 0;
    while (i + 1 < cap && i < n && s[i]) { d[i] = s[i]; i++; }
    d[i] = 0;
}
static const char *word(const char *s, char *out, unsigned cap)
{
    unsigned n = 0;
    while (*s == ' ') s++;
    while (*s && *s != ' ' && *s != '\n') { if (n + 1 < cap) out[n++] = *s; s++; }
    out[n] = 0;
    return s;
}
static unsigned long num(const char *w)
{
    unsigned long v = 0;
    int hex = w[0] == '0' && (w[1] == 'x' || w[1] == 'X');
    if (hex) w += 2;
    for (; *w; w++) {
        int c = *w, d = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10
                       : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
        if (d < 0 || (!hex && d > 9)) break;
        v = v * (hex ? 16 : 10) + (unsigned)d;
    }
    return v;
}
static uint64_t num64(const char *w)
{
    uint64_t v = 0;
    if (w[0] == '0' && (w[1] == 'x' || w[1] == 'X')) w += 2;
    for (; *w; w++) {
        int c = *w, d = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10
                       : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
        if (d < 0) break;
        v = v * 16u + (unsigned)d;
    }
    return v;
}
/* the rest of the line, up to '|' or the line's end */
static const char *field(const char *s, char *out, unsigned cap)
{
    unsigned n = 0;
    while (*s == ' ') s++;
    while (*s && *s != '|' && *s != '\n') { if (n + 1 < cap) out[n++] = *s; s++; }
    while (n && out[n - 1] == ' ') n--;
    out[n] = 0;
    return *s == '|' ? s + 1 : s;
}

/* PAD-2251: the inserts battle.cfg's `insert` lines tie to a shot (a port whose lamp lines tie few inserts to its
 * switches: most Spike 2 ports, every Spike 3 one); tied once, as the battle first lights its shots */
#define N_TIES 160
static struct { uint64_t mask; char name[40]; } ties[N_TIES];
static int n_ties, ties_done;

static void tie_inserts(void)
{
    int j, k, n = 0;
    if (ties_done) return;
    ties_done = 1;
    for (j = 0; j < n_ties; j++)
        if ((k = pm_lamp_find(ties[j].name)) >= 0 && pm_lamp_tie(k, ties[j].mask)) n++;
    if (n_ties) pm_log("battle: %d of %d inserts tied to their shots by name", n, n_ties);
}

/* PAD-2251: a card with no `flippers` line (every title but Godzilla) gives each player the flippers its main one's
 * button fires: player 1 those on flipper 0's button, player 2 flipper 1's (an upper flipper the same button fires is
 * frozen with it). Unknown records keep flipper 0 and flipper 1 alone */
static int flips_named, flips_done;

static void flips_by_button(void)
{
    int n, i, b0, b1;
    unsigned m0 = 0, m1 = 0;
    if (flips_done || flips_named) return;
    flips_done = 1;
    n = pm_flipper_count();
    b0 = pm_flipper_button(0);
    b1 = pm_flipper_button(1);
    if (n < 2 || b0 < 0 || b1 < 0 || b0 == b1) return;
    for (i = 0; i < n && i < 8; i++) {
        int b = pm_flipper_button((unsigned)i);
        if (b == b0) m0 |= 1u << i;
        else if (b == b1) m1 |= 1u << i;
    }
    cfg.flipper[0] = m0;
    cfg.flipper[1] = m1;
    pm_log("battle: flippers by button - player 1 0x%x, player 2 0x%x (of %d)", m0, m1, n);
}

/* round 23 (DoomWalrus666: a dark gray MECHAGODZILLA cannot be read): the words of a picked colour in one that can be
 * (split_battle.readable, worked out as the card is built); lights, frames and bars keep the picked one */
enum { TT_TITLE, TT_HOW, TT_READY, TT_ATTACK, TT_N };          /* round 26: the tiebreaker's four texts */
static const char *const tie_word[TT_N] = { "title", "how", "ready", "attack" };
#define N_INKS 40
static struct { unsigned from, to; } inks[N_INKS];
static int n_inks;

static void parse(void)
{
    const char *s = BATTLE_CFG;
    char w[64];
    cfg.flipper[0] = 1u; cfg.flipper[1] = 2u;
    cfg.health = 1000; cfg.damage = 50; cfg.power = 250; cfg.n_rounds = cfg.min_rounds = 3; cfg.small = 100;
    cfg.idle = 60; cfg.size = 200; cfg.card = 3;
    cfg.end_s = 8; cfg.win_wait = 2; cfg.win_speed = 100; cfg.rwin = 3;
    cfg.load_s = -1;
    cfg.timer_s = 5; cfg.timer_rgb = PM_RGB(255, 0, 0);
    cfg.outline = PM_RGB(255, 255, 255);
    int in_tour = 0, have_tour = 0;
    while (*s) {
        const char *line = s;
        int is_tour;
        s = word(s, w, sizeof w);
        is_tour = s_eq(w, "tour");             /* round 19: "tour <numbers|card|end|round|swap|combo ...>",
                                                * round 28: "tour <fkind|fsize|fpower|special ...>" */
        if (is_tour) s = word(s, w, sizeof w);
        if (is_tour != in_tour) {              /* cfg holds the set the line is for while it is read */
            if (is_tour) {
                if (!have_tour) { play_save(&play_tour); have_tour = 1; }   /* starts as the normal set */
                play_save(&play_norm); play_load(&play_tour);
            } else { play_save(&play_tour); play_load(&play_norm); }
            in_tour = is_tour;
        }
        if (s_eq(w, "battle")) cfg.on = 1;
        else if (s_eq(w, "title")) field(s, cfg.title, sizeof cfg.title);
        else if (s_eq(w, "gfx")) word(s, cfg.gfx, sizeof cfg.gfx);
        else if (s_eq(w, "numbers")) {
            s = word(s, w, sizeof w); cfg.health = (unsigned)num(w);
            s = word(s, w, sizeof w); cfg.damage = (unsigned)num(w);
            s = word(s, w, sizeof w); cfg.power = (unsigned)num(w);
            if (!cfg.power) cfg.power = 1;
        } else if (s_eq(w, "rounds")) {    /* round 23: rounds <how many> <the operator's fewest> */
            s = word(s, w, sizeof w); cfg.n_rounds = (unsigned)num(w);
            word(s, w, sizeof w); cfg.min_rounds = (unsigned)num(w);
            if (cfg.n_rounds < 1) cfg.n_rounds = 1;
            if (cfg.n_rounds > NROUND) cfg.n_rounds = NROUND;
            if (cfg.min_rounds < 1) cfg.min_rounds = 1;
            if (cfg.min_rounds > cfg.n_rounds) cfg.min_rounds = cfg.n_rounds;
        } else if (s_eq(w, "healths")) {   /* round 23: healths <round 1's> ... - none after it: one health for all */
            unsigned k;
            for (k = 0; k < NROUND; k++) { s = word(s, w, sizeof w); cfg.healths[k] = *w ? (unsigned)num(w) : 0; }
        } else if (s_eq(w, "harm")) {      /* round 23: harm <mask> <tenths>; harm 0 0 - none (the set starts over) */
            uint64_t m;
            s = word(s, w, sizeof w); m = num64(w);
            word(s, w, sizeof w);
            if (!m) cfg.nh = 0;
            else if (cfg.nh < NHARM) { cfg.hs[cfg.nh].mask = m; cfg.hs[cfg.nh++].harm = (unsigned)num(w); }
        } else if (s_eq(w, "ink")) {       /* round 23: ink <rgb> <rgb> - words picked in the first drawn in the second */
            if (n_inks < N_INKS) {
                s = word(s, w, sizeof w); inks[n_inks].from = (unsigned)num64(w) & 0xffffffu;
                word(s, w, sizeof w); inks[n_inks++].to = (unsigned)num64(w) & 0xffffffu;
            }
        } else if (s_eq(w, "back")) {      /* round 23: back <0|1> */
            word(s, w, sizeof w); cfg.back = num(w) != 0;
        } else if (s_eq(w, "small")) {     /* round 23: small <percent> */
            word(s, w, sizeof w); cfg.small = (unsigned)num(w);
            if (cfg.small < 100) cfg.small = 100;
            if (cfg.small > 150) cfg.small = 150;
        } else if (s_eq(w, "size")) {      /* round 10: size <percent> */
            word(s, w, sizeof w); cfg.size = (unsigned)num(w);
            if (cfg.size < 100) cfg.size = 100;
            if (cfg.size > 200) cfg.size = 200;
        } else if (s_eq(w, "end")) {       /* round 15: end <seconds> */
            word(s, w, sizeof w); cfg.end_s = (unsigned)num(w);
            if (cfg.end_s < 3) cfg.end_s = 3;
            if (cfg.end_s > 60) cfg.end_s = 60;
        } else if (s_eq(w, "winwait")) {   /* round 21: winwait <seconds> */
            word(s, w, sizeof w); cfg.win_wait = (unsigned)num(w);
            if (cfg.win_wait > 10) cfg.win_wait = 10;
        } else if (s_eq(w, "roundwin")) {  /* PAD-2844: roundwin <seconds> */
            word(s, w, sizeof w); cfg.rwin = (unsigned)num(w);
            if (cfg.rwin > 10) cfg.rwin = 10;
        } else if (s_eq(w, "winspeed")) {  /* round 21: winspeed <percent> */
            word(s, w, sizeof w); cfg.win_speed = (unsigned)num(w);
            if (cfg.win_speed < 25) cfg.win_speed = 25;
            if (cfg.win_speed > 200) cfg.win_speed = 200;
        } else if (s_eq(w, "loading")) {   /* PAD-2200: loading <seconds> - the set's "loading" picture first */
            word(s, w, sizeof w); cfg.load_s = num(w);
            if (cfg.load_s < 0) cfg.load_s = 0;
            if (cfg.load_s > 10) cfg.load_s = 10;
        } else if (s_eq(w, "card")) {      /* round 14: card <seconds> */
            word(s, w, sizeof w); cfg.card = (unsigned)num(w);
            if (cfg.card < 1) cfg.card = 1;
            if (cfg.card > 30) cfg.card = 30;
        } else if (s_eq(w, "idle")) {
            word(s, w, sizeof w); cfg.idle = (unsigned)num(w);
        } else if (s_eq(w, "round")) {
            unsigned k;
            struct round *r;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            if (k >= 1 && k <= NROUND) {
                r = &cfg.r[k - 1];
                s = word(s, w, sizeof w); r->secs = (unsigned)num(w);
                s = word(s, r->lit, sizeof r->lit);
                s = word(s, w, sizeof w); r->count = (unsigned)num(w);
                s = word(s, w, sizeof w); r->every = (unsigned)num(w);
                {
                    unsigned n, gi, k2;
                    s = word(s, w, sizeof w); n = (unsigned)num(w);
                    s = word(s, w, sizeof w); r->balls = (unsigned)num(w);
                    s = word(s, w, sizeof w); r->add_balls = (unsigned)num(w);
                    s = word(s, w, sizeof w); r->add_at = (unsigned)num(w);
                    s = word(s, w, sizeof w); gi = (unsigned)num(w) == 3 ? 1u : 0u;   /* a card before: 2x */
                    r->g[gi].n = n;
                    for (k2 = 0; k2 < NBG; k2++, gi = k2) {    /* the first group, then the 3x (round 7), the 4x */
                        struct bgrp *g = &r->g[gi];
                        if (k2) { s = word(s, w, sizeof w); if (!*w) break; g->n = (unsigned)num(w); }
                        s = word(s, w, sizeof w); g->look = look_of(w);
                        s = word(s, w, sizeof w);
                        g->move = s_eq(w, "stay") ? 0u : s_eq(w, "time") ? 2u : s_eq(w, "both") ? 3u : 1u;
                        s = word(s, w, sizeof w); g->every = (unsigned)num(w);
                    }
                    for (gi = 0; gi < NBG; gi++) {
                        if (r->g[gi].every < 2) r->g[gi].every = 10;
                        if (r->g[gi].n > 4) r->g[gi].n = 4;
                    }
                }
            }
        } else if (s_eq(w, "swap")) {             /* round 9: swap <round> <mask> <seconds> <first player> */
            unsigned k;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            if (k >= 1 && k <= NROUND) {
                struct round *r = &cfg.r[k - 1];
                s = word(s, w, sizeof w); r->swap = num64(w);
                s = word(s, w, sizeof w); r->swap_secs = (unsigned)num(w);
                s = word(s, w, sizeof w); r->swap_first = (unsigned)num(w) == 2 ? 1u : 0u;
                if (r->swap_secs < 2) r->swap_secs = 10;
            }
        } else if (s_eq(w, "combo")) {
            s = word(s, w, sizeof w); cfg.combo_on = (unsigned)num(w);
            s = word(s, w, sizeof w); cfg.combo_count = (unsigned)num(w);
            s = word(s, w, sizeof w); cfg.combo_first = (unsigned)num(w);
            s = word(s, w, sizeof w); cfg.combo_grow = (unsigned)num(w);
            s = word(s, w, sizeof w); cfg.combo_secs = (unsigned)num(w);
            s = word(s, w, sizeof w); cfg.combo_show = (unsigned)num(w);    /* seconds the combo shows */
            s = word(s, w, sizeof w); cfg.combo_heal = (unsigned)num(w);    /* % of full health the winner gets back */
            s = word(s, w, sizeof w); cfg.combo_intro = (unsigned)num(w);   /* round 6: s, 0 none */
            s = word(s, w, sizeof w); cfg.combo_pause = (unsigned)num(w);
            if (cfg.combo_intro > 15) cfg.combo_intro = 15;
            if (cfg.combo_pause > 15) cfg.combo_pause = 15;
            if (!cfg.combo_secs) cfg.combo_secs = 3;
            if (!cfg.combo_show) cfg.combo_show = 3;
        } else if (s_eq(w, "side")) {
            unsigned k;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            if (k >= 1 && k <= 2) {
                s = word(s, w, sizeof w); cfg.side[k - 1] = num64(w);
                field(s, cfg.side_title[k - 1], sizeof cfg.side_title[0]);
            }
        } else if (s_eq(w, "insert")) {    /* PAD-2251: insert <mask> <name>: an insert a shot has by name only */
            if (n_ties < N_TIES) {
                s = word(s, w, sizeof w); ties[n_ties].mask = num64(w);
                field(s, ties[n_ties].name, sizeof ties[0].name);
                if (ties[n_ties].mask && ties[n_ties].name[0]) n_ties++;
            }
        } else if (s_eq(w, "flippers")) {
            s = word(s, w, sizeof w); cfg.flipper[0] = (unsigned)num(w);
            s = word(s, w, sizeof w); cfg.flipper[1] = (unsigned)num(w);
            flips_named = 1;
        } else if (s_eq(w, "fighter")) {
            unsigned k;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            if (k >= 1 && k <= 2 && cfg.nf[k - 1] < NF) {
                struct fighter *f = &cfg.f[k - 1][cfg.nf[k - 1]++];
                s = word(s, w, sizeof w); f->rgb = f->own = (unsigned)num64(w) & 0xffffffu;
                s = word(s, f->kind, sizeof f->kind);
                s = word(s, w, sizeof w); f->value = (unsigned)num(w);
                s = word(s, w, sizeof w); f->autofire = (int)num(w);
                s = word(s, f->pic, sizeof f->pic);
                s = field(s, f->name, sizeof f->name);
                s = field(s, f->sub, sizeof f->sub);
                s = field(s, f->ability, sizeof f->ability);
                s = field(s, f->bio, sizeof f->bio);
                field(s, f->does, sizeof f->does);          /* round 16; a card before it has none */
            }
        } else if (s_eq(w, "anim")) {      /* anim <side> <fighter> idle|hit|special <pic> fw fh cols n fps loop */
            char a[16], st[12];
            unsigned k, i, j, v[6];
            s = word(s, a, sizeof a); k = (unsigned)num(a);
            s = word(s, a, sizeof a); i = (unsigned)num(a);
            s = word(s, st, sizeof st);
            if (k >= 1 && k <= 2 && i >= 1 && i <= NF) {
                int x = s_eq(st, "idle") ? A_IDLE : s_eq(st, "hit") ? A_HIT : s_eq(st, "special") ? A_SPECIAL
                      : s_eq(st, "hurt") ? A_HURT : -1;
                struct anim *an;
                if (x >= 0) {
                    an = &cfg.an[k - 1][i - 1][x];
                    s = word(s, an->pic, sizeof an->pic);
                    for (j = 0; j < 6; j++) { s = word(s, a, sizeof a); v[j] = (unsigned)num(a); }
                    an->fw = v[0]; an->fh = v[1]; an->cols = v[2] ? v[2] : 1; an->n = v[3];
                    an->fps = v[4] ? v[4] : 12; an->loop = v[5];
                    if (!an->fw || !an->fh || !an->n) an->pic[0] = 0;
                }
            }
        } else if (s_eq(w, "aanim")) {     /* round 22: aanim <side> <ally> idle|special <pic> fw fh cols n fps loop */
            unsigned k, i, j, v[6];
            struct anim *an;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            s = word(s, w, sizeof w); i = (unsigned)num(w);
            s = word(s, w, sizeof w);
            if (k >= 1 && k <= 2 && i >= 1 && i <= NA) {
                an = &cfg.aan[k - 1][i - 1][s_eq(w, "special") ? 1 : 0];
                s = word(s, an->pic, sizeof an->pic);
                for (j = 0; j < 6; j++) { s = word(s, w, sizeof w); v[j] = (unsigned)num(w); }
                an->fw = v[0]; an->fh = v[1]; an->cols = v[2] ? v[2] : 1; an->n = v[3];
                an->fps = v[4] ? v[4] : 12; an->loop = v[5];
                if (!an->fw || !an->fh || !an->n) an->pic[0] = 0;
            }
        } else if (s_eq(w, "fkind")) {     /* round 28: fkind <side> <fighter> <kind> <value> <ability>|<what it does> */
            unsigned k, i;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            s = word(s, w, sizeof w); i = (unsigned)num(w);
            if (k >= 1 && k <= 2 && i >= 1 && i <= NF) {
                struct fighter *f = &cfg.f[k - 1][i - 1];
                s = word(s, f->kind, sizeof f->kind);
                s = word(s, w, sizeof w); f->value = (unsigned)num(w);
                s = field(s, f->ability, sizeof f->ability);
                field(s, f->does, sizeof f->does);
            }
        } else if (s_eq(w, "fsize")) {     /* round 11: fsize <side> <fighter> <percent> - one fighter's own size */
            unsigned k, i;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            s = word(s, w, sizeof w); i = (unsigned)num(w);
            word(s, w, sizeof w);
            if (k >= 1 && k <= 2 && i >= 1 && i <= NF) {
                unsigned v = (unsigned)num(w);
                cfg.f[k - 1][i - 1].size = v < 50 ? 50 : v > 150 ? 150 : v;
            }
        } else if (s_eq(w, "fpower")) {    /* PAD-2738: fpower <side> <fighter> <tenths> - its own harm that fills the bar */
            unsigned k, i;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            s = word(s, w, sizeof w); i = (unsigned)num(w);
            word(s, w, sizeof w);
            if (k >= 1 && k <= 2 && i >= 1 && i <= NF) cfg.f[k - 1][i - 1].power = (unsigned)num(w);
        } else if (s_eq(w, "special")) {   /* round 11: special <side> <fighter> <ms> <shake> <front> - its special move held
                                            * at least <ms> on screen, shaking when <shake> is 1; PAD-2844: <front> 1
                                            * draws it over the other player's fighter */
            unsigned k, i, v;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            s = word(s, w, sizeof w); i = (unsigned)num(w);
            s = word(s, w, sizeof w); v = (unsigned)num(w);
            s = word(s, w, sizeof w);
            if (k >= 1 && k <= 2 && i >= 1 && i <= NF) {
                cfg.f[k - 1][i - 1].hold_ms = v > 6000u ? 6000u : v;
                cfg.f[k - 1][i - 1].shake = num(w) ? 1 : 0;
                word(s, w, sizeof w);
                cfg.f[k - 1][i - 1].front = num(w) ? 1 : 0;
            }
        } else if (s_eq(w, "drawn")) {     /* PAD-2169: drawn <side> <fighter> - the app drew its card, no ability on it */
            unsigned k, i;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            word(s, w, sizeof w); i = (unsigned)num(w);
            if (k >= 1 && k <= 2 && i >= 1 && i <= NF) drawn_f[k - 1][i - 1] = 1;
        } else if (s_eq(w, "spic")) {      /* round 20: spic <side> <fighter> <picture>, the drawn card's simple one */
            unsigned k, i;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            s = word(s, w, sizeof w); i = (unsigned)num(w);
            if (k >= 1 && k <= 2 && i >= 1 && i <= NF) word(s, cfg.f[k - 1][i - 1].spic, sizeof cfg.f[0][0].spic);
        } else if (s_eq(w, "simple")) {    /* round 20: simple <rgb1> <rgb2> */
            s = word(s, w, sizeof w); cfg.simple[0] = (unsigned)num64(w) & 0xffffffu;
            word(s, w, sizeof w); cfg.simple[1] = (unsigned)num64(w) & 0xffffffu;
            cfg.simple_on = 1;
        } else if (s_eq(w, "helper")) {    /* round 20: helper <side> <words> */
            unsigned k;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            if (k >= 1 && k <= 2) field(s, cfg.helper[k - 1], sizeof cfg.helper[0]);
        } else if (s_eq(w, "cword")) {     /* PAD-2257: cword <side> <fighter> <word>, its colour's word */
            unsigned k, i;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            s = word(s, w, sizeof w); i = (unsigned)num(w);
            if (k >= 1 && k <= 2 && i >= 1 && i <= NF) field(s, cfg.f[k - 1][i - 1].cword, sizeof cfg.f[0][0].cword);
        } else if (s_eq(w, "simpleword")) {    /* PAD-2257: simpleword <side> <word> */
            unsigned k;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            if (k >= 1 && k <= 2) field(s, cfg.simple_word[k - 1], sizeof cfg.simple_word[0]);
        } else if (s_eq(w, "outline")) {   /* round 16: outline <rgb> */
            word(s, w, sizeof w); cfg.outline = (unsigned)num64(w) & 0xffffffu;
        } else if (s_eq(w, "fsound")) {    /* round 16: fsound <side> <fighter> special|win|pick <cue> */
            unsigned k, i;
            int which;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            s = word(s, w, sizeof w); i = (unsigned)num(w);
            s = word(s, w, sizeof w);
            which = s_eq(w, "special") ? 0 : s_eq(w, "win") ? 1 : s_eq(w, "pick") ? 2 : -1;
            if (k >= 1 && k <= 2 && i >= 1 && i <= NF && which >= 0)
                word(s, cfg.snd[k - 1][i - 1][which], sizeof cfg.snd[0][0][0]);
        } else if (s_eq(w, "allies")) {    /* round 18: allies on|off */
            word(s, w, sizeof w); cfg.allies_on = s_eq(w, "on");
        } else if (s_eq(w, "tournament")) {   /* round 18: tournament on|off */
            word(s, w, sizeof w); cfg.tourney_on = s_eq(w, "on");
        } else if (s_eq(w, "ally")) {      /* round 18: ally <side> <n> <rgb> <kind> <value> <trigger> <tvalue> <uses>
                                            * <pic|-> <snd|-> name|does|when */
            unsigned k, i, t;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            s = word(s, w, sizeof w); i = (unsigned)num(w);
            if (k >= 1 && k <= 2 && i >= 1 && i <= NA) {
                struct ally *a = &cfg.al[k - 1][i - 1];
                s = word(s, w, sizeof w); a->rgb = a->own = (unsigned)num64(w) & 0xffffffu;
                s = word(s, a->kind, sizeof a->kind);
                s = word(s, w, sizeof w); a->value = (unsigned)num(w);
                s = word(s, w, sizeof w);
                for (t = 0, a->trig = T_TIME; t < T_N; t++) if (s_eq(w, trig_word[t])) a->trig = (int)t;
                s = word(s, w, sizeof w); a->tval = (unsigned)num(w);
                s = word(s, w, sizeof w); a->uses = (unsigned)num(w);
                if (a->uses < 1) a->uses = 1;
                if (a->uses > 3) a->uses = 3;
                s = word(s, a->pic, sizeof a->pic);
                if (s_eq(a->pic, "-")) a->pic[0] = 0;
                s = word(s, a->snd, sizeof a->snd);
                if (s_eq(a->snd, "-")) a->snd[0] = 0;
                s = field(s, a->name, sizeof a->name);
                s = field(s, a->does, sizeof a->does);
                field(s, a->when, sizeof a->when);
                if ((int)i > cfg.na[k - 1]) cfg.na[k - 1] = (int)i;
            }
        } else if (s_eq(w, "tick")) {      /* round 26 */
            s = word(s, w, sizeof w); cfg.tick_s = (unsigned)num(w);
            word(s, cfg.tick_cue, sizeof cfg.tick_cue);
        } else if (s_eq(w, "timeup")) word(s, cfg.timeup_cue, sizeof cfg.timeup_cue);
        else if (s_eq(w, "timer")) {
            s = word(s, w, sizeof w); cfg.timer_s = (unsigned)num(w);
            word(s, w, sizeof w); cfg.timer_rgb = (unsigned)num64(w) & 0xffffffu;
        } else if (s_eq(w, "gidark")) { word(s, w, sizeof w); cfg.gi_dark = num(w) != 0; }
        else if (s_eq(w, "tie")) {
            s = word(s, w, sizeof w); cfg.tie_on = num(w) != 0;
            s = word(s, w, sizeof w); cfg.tie_min = (unsigned)num(w);
            s = word(s, w, sizeof w); cfg.tie_max = (unsigned)num(w);
            s = word(s, w, sizeof w); cfg.tie_title = (unsigned)num(w);
            s = word(s, w, sizeof w); cfg.tie_how = (unsigned)num(w);
            word(s, w, sizeof w); cfg.tie_ready = (unsigned)num(w);
            if (cfg.tie_max < cfg.tie_min) cfg.tie_max = cfg.tie_min;
        } else if (s_eq(w, "tiesound")) {  /* PAD-2844: tiesound ready|attack <cue> */
            s = word(s, w, sizeof w);
            word(s, cfg.tie_cue[s_eq(w, "attack")], sizeof cfg.tie_cue[0]);
        } else if (s_eq(w, "tiesay")) {
            unsigned k;
            s = word(s, w, sizeof w);
            for (k = 0; k < 4; k++) if (s_eq(w, tie_word[k])) field(s, cfg.tie_say[k], sizeof cfg.tie_say[0]);
        } else if (s_eq(w, "intro")) {     /* intro <side> <fighter> <cue>: the clip (and call) of that cue */
            unsigned k, i;
            s = word(s, w, sizeof w); k = (unsigned)num(w);
            s = word(s, w, sizeof w); i = (unsigned)num(w);
            if (k >= 1 && k <= 2 && i >= 1 && i <= NF) s = word(s, cfg.intro[k - 1][i - 1], sizeof cfg.intro[0][0]);
        } else if (s_eq(w, "place")) {
            if (cfg.nplace < NPLACE) {
                s = word(s, cfg.place_pic[cfg.nplace], sizeof cfg.place_pic[0]);
                field(s, cfg.place[cfg.nplace], sizeof cfg.place[0]);
                cfg.nplace++;
            }
        } else if (s_eq(w, "music")) {
            int k, m = 0, at;
            char slot[16];
            s = word(s, slot, sizeof slot);
            for (at = 0; slot[at] && slot[at] != '@'; at++) {}
            if (slot[at] == '@') { m = (int)num(slot + at + 1) - 1; slot[at] = 0; }     /* "round1@2": music mode 2's */
            for (k = 0; k < NSLOT && m >= 0 && m < NMUSIC; k++)
                if (s_eq(slot, SLOTS[k])) word(s, cfg.music[m][k], sizeof cfg.music[0][0]);
        }
        s = line;
        while (*s && *s != '\n') s++;
        if (*s) s++;
    }
    if (in_tour) { play_save(&play_tour); play_load(&play_norm); }
    play_save(&play_norm);
    if (!have_tour) play_tour = play_norm;     /* no "tour" lines: the tournament plays by the normal set */
    if (!cfg.title[0]) s_cpy(cfg.title, sizeof cfg.title, "KAIJU BATTLE", 32);
}

/* ---- the fight's state ---------------------------------------------------------------------------------------- */
enum { P_IDLE, P_WAIT, P_SELECT, P_PLACE, P_CLIPS, P_INTRO, P_READY, P_ROUND, P_COMBO, P_FINALE, P_ENDING, P_QUIT,
       P_LOAD,                               /* PAD-2200: the loading picture, before the fighter select */
       P_TIE,                                /* round 26: the tiebreaker, after the last round's TIME'S UP */
       P_ALLY,                               /* round 18: a player picks their ally, after their fighter(s) */
       P_RWIN };                             /* PAD-2844: a tournament round's winner, before the next round's card */
static struct {
    int phase;
    unsigned long t0;                        /* the phase began (ms) */
    int who;                                 /* select / combo: whose turn (0, 1) */
    int cur[2], pick[2], place;              /* the cursor, the fighters picked, the place */
    int round;                               /* 0..2 */
    unsigned long round_t0, round_ms, paused_ms;
    int health[2], power[2], ready[2], hits[2];
    unsigned long until_freeze[2], until_steal[2], until_shield[2], until_double[2], until_all[2];
    uint64_t lit[2], bon[2][NBG];            /* each side's lit shots; its 2x, 3x and 4x bonus shots among them */
    unsigned long next_bonus[NBG];             /* round 6: each bonus group moves on every few seconds */
    int swap_who, swap_warn;                 /* round 9: who holds the round's swap shots; they blink before a swap */
    unsigned long next_swap;
    unsigned rot[2];
    unsigned long next_move;                 /* rotate / random: the next change */
    int added;                               /* round 2's balls were added */
    int last_save;                           /* round 10: the last ball's own save as the serves end */
    unsigned long flash_until[2];            /* a hit's flash on the HUD */
    int act[2];                              /* the fight screen: what each fighter is doing (A_*), since act_t0 */
    unsigned long act_t0[2], act_ms[2], hurt_until[2];
    char note[64]; unsigned long note_until; unsigned note_rgb;
    /* combo */
    int combo_k, combo_pos, combo_len, combo_result;    /* result: 0 going, 1 done, -1 missed */
    int combo_stage;                         /* C_SHOW the combo shows, C_ENTER hidden: enter it, C_RESULT, C_OVER */
    char combo_seq[16], combo_prev[16];
    unsigned long combo_t0;
    int combo_won[2], combo_healed;
    /* a round's end: the balls drain behind the next screen */
    int draining, home;
    int trough;                              /* round 13: the ball kept in the trough through the combos */
    int cheer;                               /* the ending: the winner's blow (1), then its special (2) */
    unsigned long drain_t0;
    int winner;                              /* -1 a draw */
    unsigned long fin_t0;                    /* round 21: the winner's own moment began (ms), 0 the balls still drain */
    int ko, gi;                              /* ... a health was at 0; the GI as we have it (GI_*) */
    unsigned long gi_at;                     /* round 26: the red's next step in the tiebreaker */
    unsigned tick_last;                      /* round 26: the second the last tick was for */
    /* round 26: the tiebreaker - its stage (TI_*) since tie_t0, the secret wait before ATTACK (ms), who won it, and
     * how: tie_early whose press came too soon (-1 none), tie_ms the winning press after ATTACK; tie_again both at once */
    int tie_stage, tie_done, tie_win, tie_early, tie_again;
    unsigned long tie_t0, tie_wait, tie_ms;
    int held_end;                            /* the ending holds the game's end of ball */
    int sg;                                  /* screen game held */
    unsigned long sg_asked;
    int clip_who, clip_on;                   /* the intro videos: whose is next (0, 1, 2 = done); one playing */
    unsigned clip_taken;
    int ended;                               /* round 6: the game was asked to end the game its own way */
    int bld_said;                            /* PAD-2222: the ending said which building it draws */
    int wait_ball;                           /* round 14: ... from our tick: the cover stays up to the game's end of ball */
    unsigned long ended_t0, idle_t0;         /* ... when; the last flipper press (the auto quit's clock) */
    unsigned idle_secs;
    unsigned nrounds;                        /* PAD-2169: the rounds this battle plays (BATTLE ROUNDS, 1 .. 3) */
    int combo, powers;                       /* PAD-2169: the combo phase plays; the power bar and abilities are on */
    /* round 18: Mind Control - until then player s's button fires the rival's flipper (and theirs does nothing) */
    unsigned long until_mind[2];
    int mind_by[2];                          /* ... whose button flipper t follows now (-1 its own), as the runtime has it */
    /* round 18: allies - the one each player picked (-1 none), its comings left, its trigger's clock or count, armed
     * (a health / behind trigger comes again only once the player is out of it), the last coming (ms) */
    int ally[2], ally_left[2], ally_armed[2];
    unsigned long ally_next[2], ally_t[2];
    int simple, helper;                      /* round 20: one colour a player, the helper text (the operator's rows) */
    int allies;                              /* this fight has allies (the owner's and BATTLE ALLIES) */
    /* round 18: the tournament - each player's 3 fighters in order, one a round; the rounds won; the health left at
     * each round's end, added up (the tie break); the combo winner's power head start for the last round */
    int tourney, npick, picks[2][NROUND], wins[2], tot_health[2], head[2], hits0[2], round_won;
    int full;                                /* round 23: a whole health bar, in tenths (this round's in a tournament) */
    /* PAD-2844: the round's winner on the screen - since when (ms, 0 still TIME'S UP), and what comes after it: the fight
     * is over, with a tiebreaker; the winner's points are given; the round's first save waits for the ball (ms, 0 no) */
    unsigned long rw_t0, save_owed;
    int rw_over, rw_tie, scored;
    /* PAD-2844: each timed ability running for player s, by kind (TK_*): its name, its colour, its end (ms) */
    struct timed { char name[18]; unsigned rgb; unsigned long until; } timed[2][6];
    /* PAD-2792: the balls this round is to have in play (added ones too); when fewer were first seen with no save
     * running; and since when the lane and the playfield are empty, as the balls go home before the combos */
    unsigned want;
    unsigned long short_t0, clear_t0, lane_t0;
    int guard;                               /* round 23: the trough holds a drain with no save, while a round plays */
    unsigned long guard_at, kept_at, save_until;
    int res[NROUND];                              /* round 22: who won each tournament round: 0 not played, 1, 2, 3 a draw */
} b;

static int pic_dot;                             /* round 20: the helper text's circle, "dot" (white: tinted) */
static int pic_bld, pic_flame, pic_smoke;     /* round 17: the ending's "building", "flame", "smoke" */
static int pic_tie[TT_N], pic_tiebg;          /* round 26: the tiebreaker's texts and its ruined city */
static int pic_load;                         /* PAD-2200: the set's "loading" picture, 0 none */
static int set_h, font, font_t, font_n, font_x, font_ts, font_ns, font_xs, use_f, pic_f[2][NF], pic_place[NPLACE], pic_a[2][NF][A_N];
static int pic_map[5];                       /* round 14: the VS screen's playfield, each player's shots, swap halves */
static unsigned rng = 2078u;
static unsigned rnd(unsigned n) { rng = rng * 1103515245u + 12345u; return n ? (rng >> 16) % n : 0; }
static int running;
static int slot_claimed = -1;
static int slot_tourney = -1;            /* round 18: the tournament's own start menu entry, beside the battle's */
static int pic_al[2][NA];                /* round 18: the allies' pictures */
static int pic_aa[2][NA][2];             /* round 22: ... standing in the fight, and doing their special move */
static int menu_ok;                     /* PAD-2169: the start menu took the battle once (menu_sync may) */

static unsigned long now_ms(void) { return pm_ms(); }
/* now, for a time where 0 means "not set". Never ahead of now: "| 1" is by one on an even ms, and the time since it
 * then wraps to weeks (the winner's glow was over as it began). */
static unsigned long now_set(void) { unsigned long t = now_ms(); return t ? t : 1ul; }
static unsigned long in_phase(void) { return now_ms() - b.t0; }
static void phase(int p) { b.phase = p; b.t0 = now_ms(); }

static struct fighter *fig(int side) { return &cfg.f[side][b.pick[side] < cfg.nf[side] ? b.pick[side] : 0]; }
/* PAD-2738 (DoomWalrus666: "separate Power Bar Damage to Fill value per character"): the harm that fills player s's bar */
static int power_need(int s) { return (int)(fig(s)->power ? fig(s)->power : cfg.power ? cfg.power : 1); }
/* PAD-2257 (DoomWalrus666: "have the text name the color itself"): player *s*'s helper message, every {COLOR} in it
 * the word for the colour they play in now - the picked fighter's, or their simplified one while the operator has the
 * simple colours on. A colour with no word leaves no gap; a message too long for *out* ends at a whole character. */
#define HELPER_CAP 512
static const char *helper_text(int s, char *out, unsigned cap)
{
    static const char tok[] = "{COLOR}";
    const char *m = cfg.helper[s], *c = b.simple ? cfg.simple_word[s] : fig(s)->cword;
    unsigned n = 0, k;
    while (*m) {
        for (k = 0; tok[k] && m[k] == tok[k]; k++) ;
        if (!tok[k]) {
            const char *p = c;
            m += k;
            if (!*c && *m == ' ' && (!n || out[n - 1] == ' ')) m++;
            while (*p && n + 1 < cap) out[n++] = *p++;
            if (*p) { m = p; break; }
        } else if (n + 1 < cap) out[n++] = *m++;
        else break;
    }
    if (*m) while (n && ((unsigned char)*m & 0xc0) == 0x80) { m--; n--; }      /* cut inside a character: drop it */
    while (n && out[n - 1] == ' ') n--;
    out[n] = 0;
    return out;
}

/* round 16 (DoomWalrus666: "allow for each character to have a sound that plays during their special move and during
 * victory"): the owner's sound of player *s*'s fighter, 0 its special move, 1 its victory, 2 (round 17) its pick */
static void fighter_sound(int s, int which)
{
    const char *cue = cfg.snd[s][b.pick[s] < NF ? b.pick[s] : 0][which];
    if (!cue[0]) return;
    pm_log("battle: player %d's %s sound (%s)", s + 1, which == 2 ? "pick" : which ? "victory" : "special move", cue);
    pa_call(&own, cue);
}

static void note(const char *s, unsigned rgb, unsigned ms)
{
    s_cpy(b.note, sizeof b.note, s, 63);
    b.note_rgb = rgb;
    b.note_until = now_ms() + ms;
}

/* the part's bed: the card's MUSIC MODE's own when the owner gave it one (round 6), else music mode 1's */
static const char *bed_of(int slot)
{
    unsigned m = pm_music_mode();
    return m >= 2 && m <= NMUSIC && cfg.music[m - 1][slot][0] ? cfg.music[m - 1][slot] : cfg.music[0][slot];
}
/* round 23: a round's music slot; rounds 4 to 9 with none of their own go on with the round's before them */
static int round_bed(int r)
{
    static const int at[NROUND] = { 1, 2, 4, 7, 8, 9, 10, 11, 12 };
    int k = r < 0 ? 0 : r >= NROUND ? NROUND - 1 : r;
    while (k > 2 && !bed_of(at[k])[0]) k--;
    return at[k];
}
static void music(int slot)
{
    unsigned m = pm_music_mode();
    const char *bed;
    if (slot < 0 || slot >= NSLOT || !own.running) return;
    bed = bed_of(slot);
    if (bed[0]) {
        pa_music_first(&own, bed);
        pm_log("battle: %s's music %s (music mode %u)", SLOTS[slot], bed, m);
    }
}

/* the screen game: buttons hidden, flippers dead, the ball held in the shooter lane */
static void hold(int on)
{
    if (on && !b.sg) {
        unsigned got = pm_screen_game(1);
        b.sg = got != 0;
        pm_log("battle: screen game %s (0x%x)", b.sg ? "on" : "refused", got);
    } else if (!on && b.sg) {
        pm_screen_game(0);
        b.sg = 0;
    }
}

static uint64_t bit_n(uint64_t mask, unsigned n)      /* the n-th set bit of mask */
{
    unsigned i;
    for (i = 0; i < 64; i++)
        if ((mask >> i) & 1u) { if (!n) return (uint64_t)1 << i; n--; }
    return 0;
}
static unsigned bits(uint64_t m) { unsigned n = 0; while (m) { m &= m - 1; n++; } return n; }

/* side s's shots now: its own, less the round's swap shots, and those while it holds them (round 9) */
static uint64_t shots_of(int s)
{
    const struct round *r = &cfg.r[b.round];
    if (b.phase != P_ROUND && b.phase != P_READY) return cfg.side[s];
    return (cfg.side[s] & ~r->swap) | (b.swap_who == s ? r->swap : 0);
}

/* PAD-2078 round 10 (DoomWalrus666: "blinking or fading bonus shots show the wrong colours"): only the shots that go
 * dark are given back. Letting every insert go and holding them again showed the game's own colours between the two
 * (a lamp tick), and the bonus shots that move in time are lit again every few seconds */
static uint64_t lit_now;
static int fx_dirty;                       /* round 15: light() changed the lamps; fx_tick paints its looks again */
static int fx_logs;                        /* round 15: the first steps of each round are logged (the proof reads them) */
static void lamps_off(void) { pm_lamp_release_all(); lit_now = 0; b.gi = 0; }
/* side s's lit shots now */
static uint64_t lit_of(int s) { return b.until_all[s] > now_ms() ? shots_of(s) : b.lit[s]; }
/* round 15: the looks the runtime has no pattern for, painted by the mode at each step (fx_tick) */
static int fx_paints(unsigned look) { return look == LK_STROBE || look == LK_BEAT || look == LK_WHITE; }
static void light(void)
{
    tie_inserts();
    flips_by_button();
    int s;
    uint64_t want = 0;
    for (s = 0; s < 2; s++) {
        uint64_t m = b.lit[s];
        if (b.until_all[s] > now_ms()) m = shots_of(s);
        want |= m;
    }
    if (lit_now & ~want) pm_lamp_release_shot(lit_now & ~want);
    lit_now = want;
    for (s = 0; s < 2; s++) {
        unsigned rgb = fig(s)->rgb;
        uint64_t m = b.lit[s];
        if (b.until_all[s] > now_ms()) m = shots_of(s);
        uint64_t any = b.bon[s][0] | b.bon[s][1] | b.bon[s][2];
        uint64_t warn = b.swap_warn ? m & ~any & cfg.r[b.round].swap : 0;   /* round 9: about to change hands */
        int g;
        for (g = 0; g < NBG; g++) {                /* each bonus group its own look (round 7: all at once) */
            static const unsigned pulse[NBG] = { 700, 500, 340 }, flash[NBG] = { 160, 110, 70 },
                                  step[NBG] = { 260, 200, 140 };
            const struct bgrp *bg = &cfg.r[b.round].g[g];
            if (!(b.bon[s][g] & m)) continue;
            if (fx_paints(bg->look)) { fx_dirty = 1; continue; }
            pm_lamp_shot(b.bon[s][g] & m, rgb, bg->look == LK_FADE ? PM_LAMP_PULSE : bg->look == LK_CHASE
                         ? PM_LAMP_CHASE : PM_LAMP_BLINK, bg->look == LK_FADE ? pulse[g] : bg->look == LK_CHASE
                         ? step[g] : flash[g]);
        }
        if (warn) pm_lamp_shot(warn, rgb, PM_LAMP_BLINK, 250);
        if (m & ~any & ~warn)
            pm_lamp_shot(m & ~any & ~warn, rgb, b.until_steal[!s] > now_ms() ? PM_LAMP_PULSE : PM_LAMP_SOLID, 600);
    }
}

/* PAD-2738: each player's lit shots and the bonus ones, once a change has settled: what a bot that plays the battle
 * aims at (tools/battlebot_core.py) */
static void lit_note(void)
{
    static uint64_t was[2 + NBG];
    static unsigned long at;
    uint64_t is[2 + NBG];
    int i, same = 1;
    for (i = 0; i < 2; i++) is[i] = b.until_all[i] > now_ms() ? shots_of(i) : b.lit[i];
    for (i = 0; i < NBG; i++) is[2 + i] = b.bon[0][i] | b.bon[1][i];
    for (i = 0; i < 2 + NBG; i++) if (is[i] != was[i]) same = 0;
    if (same || now_ms() - at < 250u) return;
    at = now_ms();
    for (i = 0; i < 2 + NBG; i++) was[i] = is[i];
    pm_log("battle: lit 0x%llx 0x%llx, 2x 0x%llx, 3x 0x%llx, 4x 0x%llx", (unsigned long long)is[0],
           (unsigned long long)is[1], (unsigned long long)is[2], (unsigned long long)is[3], (unsigned long long)is[4]);
}

/* round 15 (DoomWalrus666: "Besides blinking and fading what other animations can we do with the LEDs"): strobe, three
 * quick flashes then a rest; heartbeat, two beats then a rest; colour and white, the player's colour then white in
 * turn. The 3x and 4x groups go a little faster than the 2x. Each group is held solid in its step's colour (dark: 0),
 * painted again only when the step changes or light() changed the lamps */
static int fx_step(unsigned look, int g, unsigned long t)
{
    unsigned long ph;
    t = t * (unsigned long)(4 + g) / 4u;
    if (look == LK_STROBE) { ph = t % 1000u; return ph < 300u && ph % 100u < 50u; }
    if (look == LK_BEAT) { ph = t % 1100u; return ph < 130u || (ph >= 260u && ph < 390u); }
    return (t / 300u) & 1u ? 2 : 1;                /* LK_WHITE */
}
static void fx_tick(void)
{
    static unsigned last;
    unsigned st = 0, now_st;
    unsigned long t = now_ms();
    int s, g;
    if (!lit_now) { last = 0; return; }
    for (s = 0; s < 2; s++)
        for (g = 0; g < NBG; g++) {
            unsigned look = cfg.r[b.round].g[g].look;
            if (fx_paints(look) && (b.bon[s][g] & lit_of(s) & lit_now))
                st |= (unsigned)fx_step(look, g, t) << (2 * (s * NBG + g));
        }
    if (st == last && !fx_dirty) return;
    for (s = 0; s < 2; s++)
        for (g = 0; g < NBG; g++) {
            uint64_t mask = b.bon[s][g] & lit_of(s) & lit_now;
            unsigned look = cfg.r[b.round].g[g].look, sh = 2u * (unsigned)(s * NBG + g);
            if (!mask || !fx_paints(look)) continue;
            now_st = (st >> sh) & 3u;
            if (!fx_dirty && now_st == ((last >> sh) & 3u)) continue;
            pm_lamp_shot(mask, now_st == 2 ? PM_RGB(255, 255, 255) : now_st ? fig(s)->rgb : 0, PM_LAMP_SOLID, 0);
            if (fx_logs < 12) {
                fx_logs++;
                pm_log("battle: lamps - player %d's %ux shots (0x%llx) %s: %s", s + 1, 2u + (unsigned)g,
                       (unsigned long long)mask, look_word[look % LK_N],
                       now_st == 2 ? "white" : now_st ? "the player's colour" : "dark");
            }
        }
    last = st;
    fx_dirty = 0;
}

/* round 6: side s's bonus shots of group g (0 2x, 1 3x, 2 4x) - the round's number of its lit shots in no other group
 * (all of those when fewer), those still lit kept unless *fresh*, never one of *avoid* while there are others */
static void pick_group(int s, int g, uint64_t avoid, int fresh)
{
    uint64_t others = 0, lit, keep, free_;
    unsigned want = cfg.r[b.round].g[g].n, guard = 0;
    int j;
    for (j = 0; j < NBG; j++) if (j != g) others |= b.bon[s][j];
    lit = b.lit[s] & ~others;
    keep = fresh ? 0 : b.bon[s][g] & lit & ~avoid;
    if (!want || !lit) { b.bon[s][g] = 0; return; }
    if (want >= bits(lit)) { b.bon[s][g] = lit; return; }
    b.bon[s][g] = keep;
    while (bits(b.bon[s][g]) < want && guard++ < 128) {
        free_ = lit & ~b.bon[s][g] & ~avoid;
        if (!free_) free_ = lit & ~b.bon[s][g];
        b.bon[s][g] |= bit_n(free_, rnd(bits(free_)));
    }
}
/* every group: the 4x shots first, then the 3x, the 2x from the lit shots left */
static void pick_bonus(int s, uint64_t avoid, int fresh)
{
    if (fresh) b.bon[s][0] = b.bon[s][1] = b.bon[s][2] = 0;
    pick_group(s, 2, avoid, fresh);
    pick_group(s, 1, avoid, fresh);
    pick_group(s, 0, avoid, fresh);
}

static void pick_lit(int s, int fresh)
{
    struct round *r = &cfg.r[b.round];
    uint64_t mine = cfg.side[s] & ~r->swap, held = b.swap_who == s ? r->swap : 0;   /* round 9: swap shots apart */
    unsigned n = bits(mine), k, want;
    if (s_eq(r->lit, "all") || !n) { b.lit[s] = mine | held; pick_bonus(s, 0, fresh); return; }
    want = r->count ? r->count : 2;
    if (want > n) want = n;
    b.lit[s] = 0;
    if (s_eq(r->lit, "rotate")) {
        if (!fresh) b.rot[s] = (b.rot[s] + want) % n;
        for (k = 0; k < want; k++) b.lit[s] |= bit_n(mine, (b.rot[s] + k) % n);
    } else {
        unsigned guard = 0;
        while (bits(b.lit[s]) < want && guard++ < 64) b.lit[s] |= bit_n(mine, rnd(n));
    }
    b.lit[s] |= held;                              /* the swap shots are always lit for whoever holds them */
    pick_bonus(s, 0, fresh);
}

/* ---- the fight ----------------------------------------------------------------------------------------------- */
/* how long fighter s shows a hit: 450 ms of shaking red, 900 ms with the owner's picture of it hit (round 10) */
static unsigned long hurt_ms(int s)
{
    return pic_a[s][b.pick[s] < NF ? b.pick[s] : 0][A_HURT] ? 900u : 450u;
}

/* 1 when the game refused the freeze (PAD-2251: a title whose flipper code the runtime can't hold, Transformers,
 * AC/DC on Spike 3) */
static int freeze_apply(void)
{
    unsigned m = 0;
    int s;
    for (s = 0; s < 2; s++)
        if (b.until_freeze[s] > now_ms()) m |= cfg.flipper[!s];    /* s froze the rival's */
    if (m != pm_flippers_frozen() && !pm_flipper_freeze(m) && m) {
        pm_log("battle: the flipper freeze was refused - the rival's flipper plays on");
        return 1;
    }
    return 0;
}

/* round 18 (DoomWalrus666: "Mind Control, where P2's flipper is activated by P1's button presses"): while player s's
 * Mind Control runs, the rival's flipper follows s's button (pm_flipper_follow) and the rival's own button does
 * nothing. A frozen flipper stays frozen: the freeze wins */
static unsigned flip_index(unsigned mask) { unsigned i; for (i = 0; i < 8; i++) if ((mask >> i) & 1u) return i; return 0; }
static void mind_apply(void)
{
    int t;
    for (t = 0; t < 2; t++) {                      /* t: the flipper's owner; by: whose button it follows */
        int by = b.until_mind[!t] > now_ms() && !(pm_flippers_frozen() & cfg.flipper[t]) ? !t : -1;
        if (by == b.mind_by[t]) continue;
        if (by >= 0) {
            if (!pm_flipper_follow(flip_index(cfg.flipper[t]), (int)flip_index(cfg.flipper[by]))) {
                pm_log("battle: Mind Control was refused - player %d's flipper stays theirs", t + 1);
                b.until_mind[!t] = 0;
                continue;
            }
            pm_log("battle: player %d controls player %d's flipper (%lu s)", by + 1, t + 1,
                   (b.until_mind[by] - now_ms() + 999) / 1000u);
        } else {
            pm_flipper_follow(flip_index(cfg.flipper[t]), -1);
            pm_log("battle: player %d's flipper is theirs again", t + 1);
        }
        b.mind_by[t] = by;
    }
}

static void clear_timed(void)
{
    int s;
    for (s = 0; s < 2; s++)
        b.until_freeze[s] = b.until_steal[s] = b.until_shield[s] = b.until_double[s] = b.until_all[s]
            = b.until_mind[s] = 0;
    for (s = 0; s < 12; s++) b.timed[s / 6][s % 6].until = 0;
    if (pm_flippers_frozen()) pm_flipper_freeze(0);
    mind_apply();
}

/* the fight screen: fighter s starts an animation (its own frames' length, or the drawn move's) */
static unsigned long act_len(int s, int what)
{
    struct anim *an = &cfg.an[s][b.pick[s] < NF ? b.pick[s] : 0][what];
    unsigned long ms = what == A_SPECIAL ? 1800u : 700u;
    if (an->pic[0] && !an->loop && an->fps) {
        ms = (unsigned long)an->n * 1000u / an->fps;
        if (ms < 400) ms = 400;
        if (ms > 3000) ms = 3000;
    }
    /* round 11 (DoomWalrus666: "adjust how long the special attack image is held"): the owner's least time on
     * screen; an animation shorter than it stays on its last frame */
    if (what == A_SPECIAL && fig(s)->hold_ms > ms) ms = fig(s)->hold_ms;
    return ms;
}
static void act(int s, int what)
{
    b.act[s] = what;
    b.act_t0[s] = now_ms();
    b.act_ms[s] = act_len(s, what);
}

static void ally_come(int s, const char *why);
/* PAD-2844: the abilities that last for seconds, and where each one's end is kept */
enum { TK_FREEZE, TK_MIND, TK_STEAL, TK_SHIELD, TK_DOUBLE, TK_ALL, TK_N };
static const char *const timed_word[TK_N] = { "freeze", "mind", "steal", "shield", "double", "lightall" };
static unsigned long *until_of(int s, int k)
{
    switch (k) {
    case TK_FREEZE: return &b.until_freeze[s];
    case TK_MIND:   return &b.until_mind[s];
    case TK_STEAL:  return &b.until_steal[s];
    case TK_SHIELD: return &b.until_shield[s];
    case TK_DOUBLE: return &b.until_double[s];
    default:        return &b.until_all[s];
    }
}
static unsigned long timed_left(int s, int k)   /* ms, 0 not running */
{
    unsigned long until = b.timed[s][k].until, now = now_ms();
    return until > now && *until_of(s, k) == until ? until - now : 0;
}
#define D1 "%d.%d"                            /* tenths, as a number with one decimal */
#define T1(x) (int)(x) / 10, (int)(x) % 10
static int harm(int to, int amount, const char *why)      /* (tenths) the harm done: none through a shield */
{
    if (amount <= 0) return 0;
    if (b.until_shield[to] > now_ms()) { note("SHIELDED!", fig(to)->rgb, 900); return 0; }
    b.health[to] -= amount;
    if (b.health[to] < 0) b.health[to] = 0;
    b.flash_until[to] = now_ms() + 400;
    pm_log("battle: %s loses " D1 " (%s) - health " D1 " / " D1, fig(to)->name, T1(amount), why, T1(b.health[0]),
           T1(b.health[1]));
    /* round 18: an ally that comes in on a knockout keeps its player in, with 1 health, then does its ability */
    if (b.health[to] <= 0 && b.phase == P_ROUND && b.ally[to] >= 0 && b.ally_left[to] > 0
        && cfg.al[to][b.ally[to]].trig == T_KO) {
        b.health[to] = b.full < 10 ? b.full : 10;
        ally_come(to, "a knockout");
    }
    return amount;
}

static void power_up(int s, int amount);
/* PAD-2251: a Freeze or Mind Control the game won't let the battle do still counts - the rival loses twice its
 * seconds in health (%) instead, so a fighter with one is no weaker on such a title */
static void flipper_ability_refused(int s, const char *kind, unsigned value)
{
    pm_log("battle: player %d's %s hits instead (the game keeps its flippers)", s + 1, kind);
    harm(!s, b.full * (int)value * 2 / 100, kind);
}
static int serve_more(unsigned n);
/* what an ability of *kind* and *value* does for player s (a fighter's special, or (round 18) an ally's) */
static void apply_kind(int s, const char *kind, unsigned value, const char *name, unsigned rgb)
{
    unsigned long until = now_ms() + (unsigned long)value * 1000u;
    int k;
    /* round 23 (DoomWalrus666: the button went on firing the rival's flipper after the round): no flipper is taken
     * but while a round plays */
    if (b.phase != P_ROUND && (s_eq(kind, "freeze") || s_eq(kind, "mind"))) {
        pm_log("battle: player %d's %s has no round to play in", s + 1, kind);
        return;
    }
    if (s_eq(kind, "blast")) harm(!s, b.full * (int)value / 100, "blast");
    else if (s_eq(kind, "freeze")) {
        b.until_freeze[s] = until;
        if (freeze_apply()) { b.until_freeze[s] = 0; flipper_ability_refused(s, kind, value); }
        mind_apply();
    }
    else if (s_eq(kind, "mind")) {                                                  /* round 18 */
        b.until_mind[s] = until;
        mind_apply();
        if (!b.until_mind[s]) flipper_ability_refused(s, kind, value);
    }
    else if (s_eq(kind, "steal")) b.until_steal[s] = until;
    else if (s_eq(kind, "shield")) b.until_shield[s] = until;
    else if (s_eq(kind, "heal")) {
        b.health[s] += b.full * (int)value / 100;
        if (b.health[s] > b.full) b.health[s] = b.full;
    } else if (s_eq(kind, "double")) b.until_double[s] = until;
    else if (s_eq(kind, "drain")) { b.power[!s] = 0; b.ready[!s] = 0; }
    else if (s_eq(kind, "lightall")) b.until_all[s] = until;
    else if (s_eq(kind, "power")) power_up(s, (int)(power_need(s) * value / 100u));                 /* round 18: allies only */
    else if (s_eq(kind, "addball")) {
        if (!serve_more(value ? value : 1)) pm_log("battle: the added ball was refused");
    }
    /* PAD-2844 (DoomWalrus666: "keep the special ability name on the screen ... A timer should also appear above the
     * character"): the ones that last, unless the game refused it */
    for (k = 0; k < TK_N; k++) {
        if (!s_eq(kind, timed_word[k]) || *until_of(s, k) != until) continue;
        s_cpy(b.timed[s][k].name, sizeof b.timed[s][k].name, name, sizeof b.timed[s][k].name - 1);
        b.timed[s][k].rgb = rgb;
        b.timed[s][k].until = until;
        pm_log("battle: player %d's %s lasts %u s", s + 1, b.timed[s][k].name, value);
    }
}

static void fire(int s)
{
    struct fighter *f = fig(s);
    char line[64];
    if (!b.ready[s]) return;
    b.ready[s] = 0;
    b.power[s] = 0;
    pm_snprintf(line, sizeof line, "%s: %s!", f->name, f->ability);
    note(line, f->rgb, 2500);
    act(s, A_SPECIAL);
    fighter_sound(s, 0);
    pm_log("battle: player %d fires %s (%s %u)", s + 1, f->ability, f->kind, f->value);
    apply_kind(s, f->kind, f->value, f->ability, f->rgb);
    light();
}

/* round 18: player s's ally comes in (its trigger said so): its note, its sound, its ability; one coming less */
#define ALLY_SHOW_MS 3000u                   /* round 22: it stands beside its player this long */
static void ally_come(int s, const char *why)
{
    struct ally *a;
    char line[64];
    if (b.ally[s] < 0 || b.ally_left[s] <= 0) return;
    a = &cfg.al[s][b.ally[s]];
    b.ally_left[s]--;
    b.ally_t[s] = now_set();
    pm_snprintf(line, sizeof line, "%s JOINS THE FIGHT!", a->name);
    note(line, a->rgb, ALLY_SHOW_MS);
    if (a->snd[0]) pa_call(&own, a->snd);
    pm_log("battle: player %d's ally %s comes in (%s, %s) - %d left", s + 1, a->name, a->kind, why, b.ally_left[s]);
    apply_kind(s, a->kind, a->value, a->name, a->rgb);
    light();
}

/* round 18: each round tick, whether player s's ally's trigger says it comes in now. A health or behind trigger
 * comes once as its player gets into it, and again only after they got out of it; at most one coming in 3 s */
#define ALLY_GAP_MS 3000u
static void ally_check(int s, const struct pm_input *in)
{
    struct ally *a;
    int full = b.full ? b.full : 1000, want = 0, cond;
    const char *why = "";
    if (b.ally[s] < 0 || b.ally_left[s] <= 0 || now_ms() - b.ally_t[s] < ALLY_GAP_MS) return;
    a = &cfg.al[s][b.ally[s]];
    switch (a->trig) {
    case T_TIME:   want = now_ms() >= b.ally_next[s]; why = "its time"; break;
    case T_HITS:   want = (unsigned long)b.hits[s] >= b.ally_next[s]; why = "its hits"; break;
    case T_ACTION: want = in->b[PM_BTN_ACTION].pressed && in->b[s ? PM_BTN_RIGHT : PM_BTN_LEFT].down;
                   why = "the Action button"; break;
    case T_HEALTH: case T_BEHIND:
        cond = a->trig == T_HEALTH ? b.health[s] * 100 < full * (int)a->tval
             : (b.health[!s] - b.health[s]) * 100 > full * (int)a->tval;
        if (!cond) { b.ally_armed[s] = 1; return; }
        want = b.ally_armed[s];
        why = a->trig == T_HEALTH ? "low health" : "falling behind";
        break;
    default: return;                               /* T_KO: harm() */
    }
    if (!want) return;
    b.ally_armed[s] = 0;
    if (a->trig == T_TIME) b.ally_next[s] = now_ms() + (unsigned long)a->tval * 1000u;
    if (a->trig == T_HITS) b.ally_next[s] = (unsigned long)b.hits[s] + a->tval;
    ally_come(s, why);
}

/* round 23 (DoomWalrus666: "Power Bar Damage to Fill"): the bar fills by the harm lit shots do (tenths);
 * power_need fills it. An ally's power and the combos' head start are a share of that */
static void power_up(int s, int amount)
{
    if (!b.powers || b.ready[s] || amount <= 0) return;     /* PAD-2169: BATTLE ABILITIES Off - no bar, no ability */
    b.power[s] += amount;
    if (b.power[s] >= power_need(s)) {
        b.power[s] = power_need(s);
        b.ready[s] = 1;
        pm_log("battle: player %d's power is full - %s ready", s + 1, fig(s)->ability);
        fire(s);                                    /* by itself: both players may be full at once */
    }
}

/* PAD-2078 round 10 (DoomWalrus666: "add the pop bumper as a shot"): a shot counts at most once every REPEAT_MS -
 * a pop bumper kicks the ball back three or four times a second, a spinner spins on. Round 23: one with a harm of its
 * own (DoomWalrus666: "Left Spinner = 0.3 harm per spin") counts every time */
#define REPEAT_MS 500u
static uint64_t own_harm(void)
{
    uint64_t m = 0;
    int i;
    for (i = 0; i < cfg.nh; i++) m |= cfg.hs[i].mask;
    return m;
}
/* a hit's harm: the most of its shots' */
static int hit_harm(uint64_t hit)
{
    unsigned most = hit & ~own_harm() ? cfg.damage : 0;
    int i;
    for (i = 0; i < cfg.nh; i++) if ((cfg.hs[i].mask & hit) && cfg.hs[i].harm > most) most = cfg.hs[i].harm;
    return (int)most;
}
static uint64_t repeat_cut(uint64_t shot)
{
    static unsigned long last[64];
    unsigned long now = now_ms();
    uint64_t keep = shot & own_harm();
    unsigned i;
    shot &= ~keep;
    for (i = 0; i < 64; i++) {
        if (!((shot >> i) & 1u)) continue;
        if (last[i] && now - last[i] < REPEAT_MS) continue;
        keep |= (uint64_t)1 << i;
        last[i] = now;
    }
    return keep;
}

static void on_shot(uint64_t shot)
{
    int s, changed = 0;
    if (!running || b.phase != P_ROUND) return;
    if (!(shot = repeat_cut(shot))) return;
    for (s = 0; s < 2; s++) {                       /* the shots on side s are player s's */
        uint64_t m = b.until_all[s] > now_ms() ? shots_of(s) : b.lit[s];
        uint64_t hit = shot & m;
        int by = s, x;
        if (!hit) continue;
        if (b.until_steal[!s] > now_ms()) by = !s;  /* the rival steals them */
        {
            struct round *r = &cfg.r[b.round];
            int g = (b.bon[s][2] & hit) ? 2 : (b.bon[s][1] & hit) ? 1 : (b.bon[s][0] & hit) ? 0 : -1;   /* 4x first */
            int bonus = g >= 0, bx = bonus ? 2 + g : 1;
            char line[32];
            x = bx;
            if (b.until_double[by] > now_ms()) x *= 2;
            b.hits[by]++;
            act(by, A_HIT);
            b.hurt_until[!by] = now_ms() + hurt_ms(!by);
            if (bonus) {
                pm_snprintf(line, sizeof line, "%dX BONUS HIT!", bx);
                note(line, fig(by)->rgb, 1000);
                pm_log("battle: player %d hits a bonus shot (%dx, %s)", by + 1, bx, look_word[r->g[g].look % LK_N]);
            }
            power_up(by, harm(!by, hit_harm(hit) * x, bonus ? "a bonus hit" : x > 1 ? "a double hit" : "a lit hit"));
            if (s_eq(r->lit, "random")) { pick_lit(s, 0); changed = 1; }
            if (bonus && (r->g[g].move & 1u)) {                        /* moves on */
                pick_group(s, g, b.bon[s][g] & hit, 0);
                changed = 1;
                pm_log("battle: player %d's %dx bonus shot moves on once hit (now 0x%llx)", by + 1, bx,
                       (unsigned long long)b.bon[s][g]);
            }
        }
    }
    if (changed) light();
}

/* round 10 (DoomWalrus666: "stop serving balls when 2 seconds are left"): a multiball's ball save, the seconds of
 * the round left less SERVE_STOP_MS, so no ball comes into play as the round ends (1 to 120 s) */
#define SERVE_STOP_MS 2000u
static unsigned serve_secs(unsigned secs)
{
    unsigned s = secs > SERVE_STOP_MS / 1000u + 1u ? secs - SERVE_STOP_MS / 1000u : 1u;
    return s > 120u ? 120u : s;
}

/* round 10 (DoomWalrus666: "flippers fire during the combo battle"): no round plays, no flippers - the cards between
 * rounds, the combos, the ending and the auto quit. A drain to one has them dead and gives them back after its 30 s
 * or as the ball comes home; the screen game kills them only once one ball is left. So they are put off here as well,
 * asked again every half second while refused (a drain to one running). Back as a round begins */
static void flips_tick(void)
{
    static unsigned long last;
    int want = !b.ended && (b.phase == P_READY || b.phase == P_COMBO || b.phase == P_FINALE || b.phase == P_ENDING
                             || b.phase == P_QUIT || b.phase == P_TIE || b.phase == P_RWIN);
    /* a drain to one still running has them dead already (and refuses ours): its end gives them back as the ball
     * comes home, and the screen game takes them then */
    if (!want || (b.draining && !b.sg && !(b.trough && pm_trough_kept())) || pm_flippers_off() || now_ms() - last < 500u) return;
    last = now_ms();
    if (pm_flippers(0)) pm_log("battle: the flippers are off (no round playing)");
}

/* round 23 (DoomWalrus666: a tournament over after two rounds): a ball save lasts 120 s at most and a round up to 300,
 * so a drain late in a long round ended the ball, and the match with it. The save is asked again before it runs out,
 * and (Spike 2) the trough keeps a ball that drains with none: it is served again */
#define SAVE_AHEAD_MS 30000u
static int round_save(unsigned secs)
{
    if (secs > 120u) secs = 120u;
    if (secs < 1u) secs = 1u;
    /* PAD-2792 (DoomWalrus666: "every single ball should continue to be saved ... for the remainder of the round"):
     * the save serves until every ball of the round is in play again, not only as many as are left */
    if (!(b.want >= 2 ? pm_multiball_start(b.want, secs) : pm_ball_save(secs))) return 0;
    b.save_until = now_ms() + secs * 1000u;
    b.short_t0 = 0;
    return 1;
}
/* PAD-2792: n more balls in this round, saved with the others until it ends (0: refused) */
static int serve_more(unsigned n)
{
    unsigned long end = b.round_t0 + b.round_ms, now = now_ms();
    unsigned was = b.want;
    if (b.phase != P_ROUND || now >= end) return 0;
    b.want = b.want + n > 6u ? 6u : b.want + n;
    if (round_save(serve_secs((unsigned)((end - now) / 1000u)))) return 1;
    b.want = was;
    return 0;
}
static void guard_off(void)
{
    if (!b.guard) return;
    b.guard = 0;
    b.kept_at = 0;
    pm_trough_hold(0);
}
static void guard_tick(void)
{
    unsigned long now = now_ms(), end = b.round_t0 + b.round_ms, stop = b.want >= 2 ? SERVE_STOP_MS : 0;
    if (now >= end) return;
    /* PAD-2792: fewer balls than the round has and no save running (it was cut short): on again at once, for all of
     * them. Where the port cannot tell that a save runs, after the 6 s its serves may take */
    if (b.want >= 2 && pm_balls_in_play() < (int)b.want && pm_ball_save_left() <= 0 && now + stop + 1000u < end) {
        if (!b.short_t0) b.short_t0 = now;
        if (now - b.short_t0 >= (pm_ball_save_left() < 0 ? 6000u : 500u) && now >= b.guard_at) {
            b.guard_at = now + 3000u;
            pm_log("battle: round %d - %d of %u balls in play and no save: all of them come back (%s)", b.round + 1,
                   pm_balls_in_play(), b.want,
                   round_save((unsigned)((end - now - stop + 999u) / 1000u)) ? "on" : "refused");
            return;
        }
    } else b.short_t0 = 0;
    if (now + SAVE_AHEAD_MS >= b.save_until && b.save_until + 500u + stop < end && now >= b.guard_at) {
        b.guard_at = now + 5000u;
        pm_log("battle: round %d - the ball save is renewed (%s)", b.round + 1,
               round_save((unsigned)((end - now - (end - now > stop ? stop : 0) + 999u) / 1000u)) ? "on" : "refused");
        return;
    }
    if (!b.guard) {
        if (b.guard_at < now && now - b.round_t0 > 3000u && pm_balls_in_play() > 0) {
            b.guard_at = now + 10000u;
            b.guard = pm_trough_hold(1);
        }
        return;
    }
    if (!pm_trough_kept()) { b.kept_at = 0; return; }
    if (!b.kept_at) { b.kept_at = now; return; }
    if (now - b.kept_at < 500u || now + SERVE_STOP_MS >= end) return;   /* PAD-2792: so late, round_end has it */
    guard_off();
    b.guard_at = now + 3000u;
    pm_log("battle: round %d - a ball drained with no save: it is served again (%s)", b.round + 1,
           round_save((unsigned)((end - now - stop + 999u) / 1000u)) ? "on" : "refused");
}

/* the round's ball(s) and their save, *secs* of the round left. Refused (PAD-2844): the trough keeps the drain and
 * guard_tick asks again, so a ball that did not come out is not the battle's end */
static void round_ball(unsigned secs)
{
    if (round_save(b.want >= 2 ? serve_secs(secs) : secs)) return;
    pm_log("battle: round %d's %s was refused", b.round + 1, b.want >= 2 ? "multiball" : "ball save");
    b.guard = pm_trough_hold(1);
}

enum { GI_GAME, GI_RED, GI_DARK, GI_GLOW };
static void round_begin(void)
{
    struct round *r = &cfg.r[b.round];
    int s;
    fx_logs = 0;
    b.swap_who = (int)r->swap_first;               /* round 9: the swap shots' first holder */
    b.swap_warn = 0;
    b.next_swap = now_ms() + (unsigned long)r->swap_secs * 1000u;
    for (s = 0; s < 2; s++) { b.rot[s] = 0; pick_lit(s, 1); }
    b.next_move = now_ms() + (r->every ? r->every : 6u) * 1000u;
    for (s = 0; s < NBG; s++) b.next_bonus[s] = now_ms() + (unsigned long)r->g[s].every * 1000u;   /* s: group */
    /* PAD-2844 (DoomWalrus666: "no ball in the shooter lane until the round's timer has started"): round 1's ball too is
     * served only now; its save starts once the ball is there (two serves at once would be two balls) */
    b.save_owed = pm_challenge_serve_owed() && pm_challenge_serve() ? now_set() : 0;
    if (b.save_owed) pm_log("battle: round %d - the ball is served now", b.round + 1);
    b.added = 0;
    b.last_save = 0;
    b.round_t0 = now_ms();
    b.round_ms = (unsigned long)r->secs * 1000u;
    for (s = 0; s < 2; s++) {
        b.hits0[s] = b.hits[s];                    /* round 18: the tournament's round goes to more hits on a tie */
        if (b.ally[s] >= 0 && cfg.al[s][b.ally[s]].trig == T_TIME)     /* round 18: a time ally's clock, each round */
            b.ally_next[s] = now_ms() + (unsigned long)cfg.al[s][b.ally[s]].tval * 1000u;
    }
    if (b.trough) {                                /* round 13: the ball kept through the combos is served now */
        pm_trough_hold(0);
        b.trough = 0;
        pm_log("battle: round %d - the ball comes out of the trough", b.round + 1);
        if (pm_balls_in_play() > 0) pm_log("battle: round %d - a ball was in play already", b.round + 1);
    }
    hold(0);                                       /* the ball is let go: the game kicks it out */
    if (pm_flippers_off() && !pm_flippers(1)) pm_log("battle: round %d - the flippers did not come back", b.round + 1);
    pm_gfx_cover(1, PM_RGB(6, 6, 14));             /* the fight screen all round: none of the game's own screen */
    b.guard = 0;
    b.guard_at = b.kept_at = 0;
    b.save_until = now_ms();
    b.short_t0 = b.clear_t0 = b.lane_t0 = 0;
    b.want = r->balls < 1 ? 1u : r->balls > 6 ? 6u : r->balls;
    if (!b.save_owed) round_ball(r->secs);
    music(round_bed(b.round));
    b.tick_last = 0;
    if (b.gi == GI_DARK) pm_log("battle: round %d - the GI is back (%d light(s))", b.round + 1, pm_gi_dark(0));
    b.gi = GI_GAME;                                /* round 26: "turn back on when the next round's timer starts" */
    light();
    phase(P_ROUND);
    pm_log("battle: round %d - %u s, %s lit", b.round + 1, r->secs, r->lit);
    if (b.helper) {                                /* PAD-2257: what each player reads this round */
        char t[HELPER_CAP];
        int k;
        for (k = 0; k < 2; k++)
            if (cfg.helper[k][0]) pm_log("battle: player %d helper text: %s", k + 1, helper_text(k, t, sizeof t));
    }
    if (r->swap)
        pm_log("battle: round %d - shots 0x%llx swap every %u s, player %d first", b.round + 1,
               (unsigned long long)r->swap, r->swap_secs, b.swap_who + 1);
    for (s = 0; s < NBG; s++)
        if (r->g[s].n)
            pm_log("battle: round %d - %u %ux bonus shot(s) %s %s", b.round + 1, r->g[s].n, 2u + (unsigned)s,
                   look_word[r->g[s].look % LK_N],
                   r->g[s].move == 0 ? "stay" : r->g[s].move == 1 ? "move once hit" : r->g[s].move == 2
                   ? "move in time" : "move once hit and in time");
}

static void combo_start(void);
static void ending(const char *why);

/* the balls drain behind whatever shows: once one ball is left it is held (flippers dead, a ball served to the
 * shooter lane or landing in the scoop stays there); it is home in the lane or the scoop */
#define CLEAR_MS 1500u                       /* PAD-2792: a ball a save had begun to serve is in the lane by then */
static void drain_tick(void)
{
    int lane, held, kept;
    unsigned long el;
    /* PAD-2792 (DoomWalrus666: "All balls should be drained before the combo phase begins"): with the trough holding, a
     * ball that comes to the lane (a serve begun before the save ended) goes out and drains, early or late; PAD-2844:
     * whatever shows while no round plays */
    if (b.trough && !b.ended && b.phase != P_ROUND) pm_lane_launch();
    if (!b.draining) return;
    el = now_ms() - b.drain_t0;
    lane = pm_ball_in_shooter_lane();
    held = pm_ball_held();
    kept = b.trough && pm_trough_kept();
    if (b.trough) {                                /* home: none in play and the lane empty, for a moment */
        unsigned long now = now_ms();
        if (!kept || lane == 1) b.clear_t0 = 0;
        else if (!b.clear_t0) b.clear_t0 = now;
        if (lane != 1) b.lane_t0 = 0;
        else if (!b.lane_t0) b.lane_t0 = now;
        /* a port that names no launch: the lane is its home, once the game has had 5 s to send the ball out itself */
        if (!(b.clear_t0 && now - b.clear_t0 >= CLEAR_MS) && el <= 25000u
            && !(b.lane_t0 && now - b.lane_t0 >= 5000u && pm_balls_in_play() <= 1 && pm_lane_launch() < 0)) return;
        b.draining = 0;
        b.home = 1;
        hold(1);                                   /* only now: it holds the plunger too */
        pm_log("battle: %s (%lu ms)", kept && lane != 1 ? "every ball is home in the trough" : lane == 1
               ? "a ball stays in the shooter lane: it could not be sent out" : "a ball is not home yet", el);
        return;
    }
    if (!b.sg && pm_in_game() && ((pm_balls_in_play() <= 1 && (lane == 1 || kept)) || el > 20000u)) hold(1);
    if ((b.sg && (lane == 1 || held == PM_HELD_LANE || held == PM_HELD_SCOOP || kept) && el > 600u) || el > 25000u) {
        b.draining = 0;
        b.home = 1;
        pm_log("battle: the ball is home (%s, %lu ms)", lane == 1 || held == PM_HELD_LANE ? "the shooter lane"
               : held == PM_HELD_SCOOP ? "the scoop" : kept ? "the trough" : "not found", el);
    }
}

/* round 23: a whole health bar - one health for the fight, or (variable health) the sum of the rounds played; in a
 * tournament each character's is its own round's */
static int full_health(void)
{
    unsigned k, sum = 0;
    if (!cfg.healths[0]) return (int)cfg.health;
    if (b.tourney) return (int)(cfg.healths[b.round] ? cfg.healths[b.round] : cfg.health);
    for (k = 0; k < b.nrounds && k < NROUND; k++) sum += cfg.healths[k];
    return (int)sum;
}
static int head_start(int s) { return power_need(s) * (b.head[s] > 99 ? 99 : b.head[s]) / 100; }

/* round 18 (DoomWalrus666: "1 character per round ... health refreshed each round"): the tournament's next round -
 * each player's next fighter in their order, full health, an empty power bar (but for the combo winner's head start) */
static void tourney_round(void)
{
    int s;
    b.full = full_health();
    for (s = 0; s < 2; s++) {
        b.pick[s] = b.picks[s][b.round < NROUND ? b.round : NROUND - 1];
        b.health[s] = b.full;
        b.power[s] = head_start(s);
        b.ready[s] = 0;
        b.head[s] = 0;
        b.act[s] = A_IDLE;
    }
    pm_log("battle: tournament round %d - %s vs %s, health " D1, b.round + 1, fig(0)->name, fig(1)->name, T1(b.full));
}

/* round 18: the tournament's round is over - it goes to more health, then more hits in it; 1 when the match is over.
 * Round 22 (DoomWalrus666: "Every round should be played so each character selection is utilized"): only once its last
 * round is played, whatever the lead */
static int tourney_round_over(void)
{
    int h0 = b.hits[0] - b.hits0[0], h1 = b.hits[1] - b.hits0[1], w;
    char line[40];
    w = b.health[0] > b.health[1] ? 0 : b.health[1] > b.health[0] ? 1 : h0 > h1 ? 0 : h1 > h0 ? 1 : -1;
    b.round_won = w;
    b.res[b.round < NROUND ? b.round : NROUND - 1] = w < 0 ? 3 : w + 1;
    b.tot_health[0] += b.health[0] * 100 / (b.full > 0 ? b.full : 1);    /* round 23: in percent, rounds may differ */
    b.tot_health[1] += b.health[1] * 100 / (b.full > 0 ? b.full : 1);
    if (w >= 0) b.wins[w]++;
    b.note_until = 0;
    if (w >= 0) {
        pm_log("battle: round %d goes to player %d (wins %d-%d)", b.round + 1, w + 1, b.wins[0], b.wins[1]);
        pm_snprintf(line, sizeof line, "ROUND %d GOES TO PLAYER %d", b.round + 1, w + 1);
        if (!cfg.rwin) note(line, fig(w)->rgb, 3500);      /* PAD-2844: else the screen says it */
    } else {
        pm_log("battle: round %d is a draw (wins %d-%d)", b.round + 1, b.wins[0], b.wins[1]);
        pm_snprintf(line, sizeof line, "ROUND %d IS A DRAW", b.round + 1);
        if (!cfg.rwin) note(line, 0, 3500);
    }
    return b.round + 1u >= b.nrounds;
}

/* round 26 (DoomWalrus666: "a tie breaker phase ... if both players have the same amount of round wins", "exactly the
 * same amount of health" in the normal battle): the fight is over with nobody ahead */
static int tied(void)
{
    return cfg.tie_on && (b.tourney ? b.wins[0] == b.wins[1] : b.health[0] == b.health[1]);
}
static void tie_start(void);

/* what comes after a round: the tiebreaker, the end, the combos or the next round's card */
static void round_next(void)
{
    b.act[0] = b.act[1] = A_IDLE;
    if (b.rw_tie) { tie_start(); return; }
    if (b.rw_over) { ending(b.tourney ? "every round is played" : "the last round is over"); return; }
    b.round++;
    /* the combos come before the last round played (PAD-2169) */
    if (b.round + 1u == b.nrounds && b.combo) { combo_start(); return; }
    if (b.tourney) tourney_round();                /* round 18: the next fighters, fresh */
    phase(P_READY);                                /* the next round's card; the round waits for the ball */
}

/* PAD-2844 (DoomWalrus666: "No ball should be in the shooter Lane until the gameplay timer of a round has started",
 * "Never put balls into the shooter Lane during any part of the tiebreaker"): after every round the balls drain and stay
 * in the trough (no save, the drain handled), and the next round serves them as its clock starts. The last round's too:
 * the game ends from the trough (pm_trough_end_known). Without the hold (a port with no drain_rule_call, a tilt), or
 * with a last round whose ball could not end there, as before: a ball back to the lane, or all of them out */
static void round_end(void)
{
    int n = pm_balls_in_play(), over, tie, out = 0;
    clear_timed();
    lamps_off();
    b.draining = 1;
    b.home = 0;
    b.drain_t0 = now_ms();
    b.save_owed = 0;
    over = b.tourney ? tourney_round_over() : b.health[0] <= 0 || b.health[1] <= 0 || b.round + 1u >= b.nrounds;
    tie = over && tied();
    if (!over || tie || pm_trough_end_known()) b.trough = pm_trough_hold(1);
    if (b.trough) {
        b.guard = 0;                               /* the same hold goes on */
        pm_ball_save_end();
        pm_flippers(0);                            /* PAD-2792: dead flippers, and a plunger that still fires */
        pm_log("battle: round %d over - %d ball(s) drain and stay in the trough", b.round + 1, n);
    } else {
        guard_off();
        if (over && !tie) {                        /* round 21 ("The balls should all drain") */
            out = pm_drain_all();
            pm_log("battle: the fight is over - %s", out ? "every ball drains" : "the last ball comes to the shooter lane");
        }
        if (!out && n >= 2 && pm_drain_to_one()) pm_log("battle: round %d over - %d balls drain to one", b.round + 1, n);
        else if (!out) {
            pm_ball_save(30);
            hold(1);                               /* flippers dead; the served ball is held in the lane */
            pm_log("battle: round %d over - the ball drains and comes back (no trough hold)", b.round + 1);
        }
    }
    pm_gfx_cover(1, PM_RGB(6, 6, 14));
    if (tie) pm_log("battle: a tie - the tiebreaker comes next");
    b.rw_over = over;
    b.rw_tie = tie;
    b.rw_t0 = 0;
    if (b.tourney && cfg.rwin) { b.act[0] = b.act[1] = A_IDLE; phase(P_RWIN); return; }
    round_next();
}

/* PAD-2844 (DoomWalrus666: "the winning character name ... 'Character Name' Wins!, along with the health score ... the
 * winner glows, vibrates and does its special move for 3 seconds"): a tournament round's winner, after a moment of
 * TIME'S UP! or K.O.!; its special move runs again until the owner's seconds are up. After the last round it stays until
 * the balls are home, so TIME'S UP! does not show a second time */
#define RW_UP_MS 900u
static unsigned long rwin_left(void)
{
    unsigned long all = cfg.rwin * 1000u, el = b.rw_t0 ? now_ms() - b.rw_t0 : 0;
    return el < all ? all - el : 0;
}
static void step_rwin(void)
{
    int w = b.round_won;
    if (!b.rw_t0) {
        if (in_phase() < RW_UP_MS) return;
        b.rw_t0 = now_set();
        if (w >= 0) { act(w, A_SPECIAL); fighter_sound(w, 0); }
        pm_log("battle: round %d's winner shows for %u s - %s, health " D1 " to " D1, b.round + 1, cfg.rwin,
               w < 0 ? "a draw" : fig(w)->name, T1(b.health[0]), T1(b.health[1]));
    }
    if (w >= 0 && b.act[w] == A_IDLE && rwin_left() > 600u) act(w, A_SPECIAL);
    if (!rwin_left() && !(b.rw_over && !b.rw_tie && b.draining && !b.home)) round_next();
}

/* round 1's card. PAD-2844: the challenge's ball stays held back until the round's clock starts (round_begin) */
static void ready_first(void)
{
    phase(P_READY);
    if (b.tourney && b.round == 0)
        pm_log("battle: tournament round 1 - %s vs %s, health " D1, fig(0)->name, fig(1)->name, T1(b.full));
}

enum { C_SHOW, C_ENTER, C_RESULT, C_OVER, C_INTRO, C_TURN };
#define COMBO_RESULT_MS 1000u
#define COMBO_OVER_MS   2500u

/* a combo for this turn: as long as the pair's, never the one before it */
static void combo_new(void)
{
    int k, tries;
    s_cpy(b.combo_prev, sizeof b.combo_prev, b.combo_seq, sizeof b.combo_seq - 1);
    b.combo_len = (int)(cfg.combo_first + cfg.combo_grow * (unsigned)b.combo_k);
    if (b.combo_len < 1) b.combo_len = 1;
    if (b.combo_len > 15) b.combo_len = 15;
    for (tries = 0; tries < 16; tries++) {
        for (k = 0; k < b.combo_len; k++) b.combo_seq[k] = "LRA"[rnd(3)];
        b.combo_seq[b.combo_len] = 0;
        if (!s_eq(b.combo_seq, b.combo_prev)) break;
    }
}

/* the combo shows now (presses meanwhile count for nothing), then hides for the player to enter it */
static void combo_show_now(void)
{
    b.combo_stage = C_SHOW;
    b.combo_t0 = now_ms();
    pm_input_reset();
    pm_log("battle: player %d's turn at combo %d: %s (shown %u s, %u s to enter)", b.who + 1, b.combo_k + 1,
           b.combo_seq, cfg.combo_show, cfg.combo_secs);
}

static void combo_turn(int who)
{
    b.who = who;
    combo_new();
    b.combo_pos = 0;
    b.combo_result = 0;
    /* round 6: a pause showing whose turn it is, so the players change places (none before player 1's first turn
     * after the intro, which shows both) */
    if (!cfg.combo_pause || b.combo_stage == C_INTRO) { combo_show_now(); return; }
    b.combo_stage = C_TURN;
    b.combo_t0 = now_ms();
    pm_input_reset();
    pm_log("battle: the combos - player %d's turn next (%u s to change places)", who + 1, cfg.combo_pause);
}

static void combo_start(void)
{
    b.combo_k = 0;
    b.combo_won[0] = b.combo_won[1] = 0;
    b.combo_healed = -1;
    b.combo_seq[0] = 0;
    music(3);
    phase(P_COMBO);
    if (cfg.combo_intro || b.draining) {           /* round 6: both players' portraits first; PAD-2792: none, but
                                                    * the balls still drain - they show until the balls are home */
        b.combo_stage = C_INTRO;
        b.combo_t0 = now_ms();
        b.who = 0;
        pm_log("battle: the combo battle's intro (%u s)", cfg.combo_intro);
        return;
    }
    b.combo_stage = C_OVER + 100;                  /* no intro: player 1's first turn pauses as every other */
    combo_turn(0);
}

/* the combos are over: whoever made more gets back combo_heal % of full health */
static void combo_over(void)
{
    int w = b.combo_won[0] > b.combo_won[1] ? 0 : b.combo_won[1] > b.combo_won[0] ? 1 : -1;
    b.combo_stage = C_OVER;
    b.combo_t0 = now_ms();
    b.combo_healed = 0;
    if (w >= 0 && b.tourney) {                     /* round 18: health is fresh each round - a power head start */
        b.who = w;
        b.head[w] = (int)cfg.combo_heal;
        pm_log("battle: the combos are over - %d / %d made, player %d starts the last round with %u%% power",
               b.combo_won[0], b.combo_won[1], w + 1, cfg.combo_heal);
        return;
    }
    if (w >= 0) {
        int full = b.full, add = b.full * (int)cfg.combo_heal / 100;
        b.who = w;
        if (b.health[w] + add > full) add = full - b.health[w];
        if (add < 0) add = 0;
        b.health[w] += add;
        b.combo_healed = add;
        if (add) act(w, A_SPECIAL);
    }
    pm_log("battle: the combos are over - %d / %d made, %s", b.combo_won[0], b.combo_won[1],
           w < 0 ? "a tie: no health back" : w ? "player 2 gets health back" : "player 1 gets health back");
    if (w >= 0) pm_log("battle: player %d gets back " D1 " (%u%%) - health " D1 " / " D1, w + 1, T1(b.combo_healed),
                       cfg.combo_heal, T1(b.health[0]), T1(b.health[1]));
}

/* round 10 (DoomWalrus666: "the final victory screen freezes with no way back"): the ending and the auto quit's
 * screen count down END_MS to the game's end; Action, or both flippers at once, skip the wait */
#define END_MS (cfg.end_s * 1000u)           /* round 15: the owner's seconds (8 on a card before them) */
/* round 21: the victory screen's count - the owner's seconds, but never so few that a slowed push is cut off */
#define PUSH_MS 4000u                        /* the push's own length at 100 %: the blow, the fall, the special move */
/* round 22: the tournament's victory: the blow, then (T_GROW) every winner's special move, T_NEXT s apart. Round 23: up
 * to nine of them, closer together, so the whole of it stays within about 9 s */
static float t_next(void) { return b.nrounds <= 6 ? 0.55f : 3.0f / (float)(b.nrounds - 1); }
#define T_NEXT t_next()
#define T_GROW 2.9f                          /* round 26: one blow for all of them, so it no longer waits for each */
#define TOUR_PUSH_MS ((unsigned long)(1000.0f * (T_GROW + 2.4f + T_NEXT * (float)(b.nrounds - 1))))
static unsigned long win_ms(void)
{
    unsigned long push = cfg.win_speed && cfg.win_speed < 100u ? PUSH_MS * 100u / cfg.win_speed : 0;
    if (b.tourney && b.winner >= 0) push = TOUR_PUSH_MS * 100u / (cfg.win_speed ? cfg.win_speed : 100u);
    return END_MS > push ? END_MS : push;
}
static unsigned long push_ms(void) { return in_phase() * cfg.win_speed / 100u; }   /* the push's own clock */
static int skip_pressed(const struct pm_input *in)
{
    if (in->b[PM_BTN_ACTION].pressed) return 1;
    return (in->b[PM_BTN_LEFT].pressed || in->b[PM_BTN_RIGHT].pressed) && in->b[PM_BTN_LEFT].down
           && in->b[PM_BTN_RIGHT].down;
}

/* who won, and (round 6) the winner's score for the game's high score entry: once, before the game's end of ball */
static void decide(void)
{
    uint64_t pts;
    unsigned p = pm_player();
    b.winner = b.health[0] > b.health[1] ? 0 : b.health[1] > b.health[0] ? 1
             : b.hits[0] > b.hits[1] ? 0 : b.hits[1] > b.hits[0] ? 1 : -1;
    if (b.tourney)                                 /* round 18: most rounds won, then the health left, added up */
        b.winner = b.wins[0] > b.wins[1] ? 0 : b.wins[1] > b.wins[0] ? 1
                 : b.tot_health[0] > b.tot_health[1] ? 0 : b.tot_health[1] > b.tot_health[0] ? 1 : -1;
    if (b.tie_done) b.winner = b.tie_win;          /* round 26: the tiebreaker said it */
    if (b.winner < 0 || b.scored) return;
    b.scored = 1;
    pts = 1000000ull + 1000ull * (uint64_t)(b.health[b.winner] > 0 ? b.health[b.winner] : 0)
        + 1000ull * (uint64_t)b.hits[b.winner];
    pm_log("battle: player %d wins %llu points", b.winner + 1, (unsigned long long)pm_score_add(p ? p : 1u, pts));
}

static void ending(const char *why)
{
    clear_timed();
    guard_off();
    lamps_off();
    decide();
    pm_log("battle: the end (%s) - health " D1 " / " D1 ", %s", why, T1(b.health[0]), T1(b.health[1]),
           b.winner < 0 ? "a draw" : b.winner ? "player 2 wins" : "player 1 wins");
    if (b.tourney && b.winner >= 0)
        pm_log("battle: player %d wins the tournament (rounds %d-%d)", b.winner + 1, b.wins[0], b.wins[1]);
    if (b.tourney) {                               /* round 22: each character's round */
        int r;
        for (r = 0; r < (int)b.nrounds; r++)
            pm_log("battle: tournament round %d - %s vs %s: %s", r + 1, cfg.f[0][b.picks[0][r]].name,
                   cfg.f[1][b.picks[1][r]].name, b.res[r] == 1 ? "player 1's" : b.res[r] == 2 ? "player 2's" : "a draw");
    }
    if (b.tourney && b.winner < 0) pm_log("battle: the tournament is a draw (rounds %d-%d)", b.wins[0], b.wins[1]);
    pm_gfx_cover(1, PM_RGB(6, 6, 14));
    b.act[0] = b.act[1] = A_IDLE;
    b.cheer = 0;
    b.bld_said = 0;
    b.fin_t0 = 0;
    b.ko = !b.tie_done && (b.health[0] <= 0 || b.health[1] <= 0);
    phase(P_FINALE);
}

/* round 21 (DoomWalrus666: "make sure that the victory screen is timed in a way for all players to be ready to watch
 * it"): the flippers are dead and the GI red from the last hit; the balls drain under K.O.! / TIME'S UP!, then the
 * winner glows and shakes for the owner's seconds, and only then the victory screen */
static void victory(void)
{
    pm_log("battle: the victory screen (%lu s, the push at %u%%)", win_ms() / 1000u, cfg.win_speed);
    music(5);
    if (b.winner >= 0) fighter_sound(b.winner, 1);
    phase(P_ENDING);
}
static unsigned long finale_left(void)         /* the most the finale still takes, from a ball's end */
{
    unsigned long all = cfg.win_wait * 1000u, el = b.fin_t0 ? now_ms() - b.fin_t0 : 0;
    return el < all ? all - el : 0;
}
static void step_finale(void)
{
    if (!b.fin_t0) {
        if (b.draining && !b.home) return;         /* drain_tick gives up on a stuck ball after 25 s */
        b.fin_t0 = now_set();
        pm_log("battle: the balls are home - %s for %u s", b.winner < 0 ? "a draw" : "the winner glows", cfg.win_wait);
    }
    if (!finale_left()) victory();
}
/* the GI: red from the last hit until the game has its lights back. Round 26: with the owner's "lights out", dark from
 * the end of each round until the next one starts (its card and the combos too); the tiebreaker's red comes and goes */
#define GLOW_MS 1600u
static float wave(unsigned long ms, unsigned period);
static void gi_tick(void)
{
    int want = GI_GAME, n;
    if (b.ended && !pm_ball_end_holding()) return;
    if (b.phase == P_TIE) want = b.tie_stage ? GI_GLOW : cfg.gi_dark ? GI_DARK : GI_GAME;
    else if (b.phase == P_FINALE || b.phase == P_ENDING)
        want = cfg.gi_dark && b.phase == P_FINALE && !b.fin_t0 && !b.ko ? GI_DARK : GI_RED;
    else if (b.phase == P_RWIN || ((b.phase == P_READY || b.phase == P_COMBO) && b.round > 0)) want = cfg.gi_dark ? GI_DARK : GI_GAME;
    if (want == GI_GLOW && now_ms() >= b.gi_at) {
        b.gi_at = now_ms() + 50u;
        n = pm_gi_glow((unsigned)(140.0f - 115.0f * wave(now_ms() - b.tie_t0 + GLOW_MS / 4u, GLOW_MS)));
        if (b.gi != GI_GLOW) pm_log("battle: the tiebreaker - the red GI fades in and out (%d light(s))", n);
        b.gi = GI_GLOW;
    }
    if (want == b.gi || want == GI_GAME || want == GI_GLOW) return;
    b.gi = want;
    if (want == GI_DARK) {
        n = pm_gi_dark(1);
        pm_log("battle: the GI goes dark (%d light(s))", n);
        return;
    }
    n = pm_gi_red(1);
    pm_log("battle: the playfield turns red (%d light(s))", n);
}

/* ---- round 26: the tiebreaker --------------------------------------------------------------------------------- */
/* TIME'S UP while the balls drain, the title, how to play, GET READY, then nothing but the two of them shaking for a
 * time nobody is told, and ATTACK: the first press of their own flipper button from there wins, a press before it (once
 * GET READY is gone) loses at once. Both in one tick: again from GET READY. Nobody for TIE_WAIT_MS: the old rule */
enum { TI_UP, TI_TITLE, TI_HOW, TI_READY, TI_COUNT, TI_ATTACK, TI_RESULT };
#define TIE_UP_MS     3200u
#define TIE_FIRST_MS  1400u                  /* ... of it TIME'S UP!, then IT'S A TIE! */
#define TIE_WAIT_MS   60000u
#define TIE_RESULT_MS 2000u
static void tie_to(int stage)
{
    b.tie_stage = stage;
    b.tie_t0 = now_set();
    if (stage == TI_READY || stage == TI_ATTACK) {  /* PAD-2844: the owner's sounds for the two */
        const char *cue = cfg.tie_cue[stage == TI_ATTACK];
        if (cue[0]) {
            pm_log("battle: the tiebreaker's %s sound (%s)", stage == TI_ATTACK ? "ATTACK" : "GET READY", cue);
            pa_call(&own, cue);
        }
    }
}
static void tie_start(void)
{
    b.tie_done = b.tie_again = 0;
    b.tie_early = b.tie_win = -1;
    b.act[0] = b.act[1] = A_IDLE;
    phase(P_TIE);
    tie_to(TI_UP);
    if (b.rw_t0) b.tie_t0 -= TIE_FIRST_MS;         /* PAD-2844: the round's winner had its TIME'S UP! */
    if (b.tourney) pm_log("battle: the tiebreaker - round wins %d-%d", b.wins[0], b.wins[1]);
    else pm_log("battle: the tiebreaker - health " D1 " / " D1, T1(b.health[0]), T1(b.health[1]));
}
/* it is decided (or given up): PAD-2844, the ball stays in the trough and the game ends from there. Where that is not
 * known it is served to the shooter lane, where the screen game holds it until the game ends */
static void tie_over(const char *why)
{
    if (b.trough && !pm_trough_end_known()) {
        pm_trough_hold(0);
        b.trough = 0;
        pm_ball_save(10);
    }
    ending(why);
    b.fin_t0 = now_set();
}
static void step_tie(const struct pm_input *in)
{
    unsigned long el = now_ms() - b.tie_t0;
    int p0 = in->b[PM_BTN_LEFT].pressed != 0, p1 = in->b[PM_BTN_RIGHT].pressed != 0;
    /* PAD-2844 (DoomWalrus666: "TOO CLOSE should be very rare"): both in one step are told apart by when each button's
     * switch closed, to the millisecond; only the same one is again */
    unsigned long m0 = in->press_ms[PM_BTN_LEFT], m1 = in->press_ms[PM_BTN_RIGHT], m;
    switch (b.tie_stage) {
    case TI_UP:
        if (el < TIE_UP_MS || (b.draining && !b.home)) return;
        music(M_TIE);                              /* round 27 (DoomWalrus666); none: the last round's plays on */
        tie_to(cfg.tie_title ? TI_TITLE : cfg.tie_how ? TI_HOW : TI_READY);
        return;
    case TI_TITLE:
        if (el >= cfg.tie_title) tie_to(cfg.tie_how ? TI_HOW : TI_READY);
        return;
    case TI_HOW:
        if (el >= cfg.tie_how) tie_to(TI_READY);
        return;
    case TI_READY:
        if (el < cfg.tie_ready) return;
        b.tie_wait = cfg.tie_min + rnd(cfg.tie_max - cfg.tie_min + 1u);
        pm_input_reset();                          /* what is held already, or was pressed at GET READY, does not count */
        tie_to(TI_COUNT);
        pm_log("battle: the tiebreaker - ATTACK comes in %lu ms", b.tie_wait);
        return;
    case TI_COUNT:
    case TI_ATTACK:
        if (p0 && p1 && m0 != m1) {
            pm_log("battle: the tiebreaker - both in one step, player %d by %lu ms", m1 < m0 ? 2 : 1,
                   m1 < m0 ? m0 - m1 : m1 - m0);
            p0 = m0 < m1;
            p1 = !p0;
        }
        if (p0 && p1) {
            b.tie_again = 1;
            tie_to(TI_RESULT);
            pm_log("battle: the tiebreaker - both at once: again");
        } else if (p0 || p1) {
            int s = p1;
            m = s ? m1 : m0;                       /* a press just before ATTACK came up, seen a step later, is too soon */
            b.tie_early = b.tie_stage == TI_COUNT || m < b.tie_t0 ? s : -1;
            b.tie_win = b.tie_early < 0 ? s : !s;
            b.tie_ms = el = m > b.tie_t0 ? m - b.tie_t0 : 0;
            tie_to(TI_RESULT);
            if (b.tie_early >= 0) pm_log("battle: the tiebreaker - player %d is too soon (%lu ms in, ATTACK at %lu)", s + 1,
                                         el, b.tie_wait);
            else pm_log("battle: the tiebreaker - player %d is first, %lu ms after ATTACK", s + 1, el);
        } else if (b.tie_stage == TI_COUNT && el >= b.tie_wait) {
            tie_to(TI_ATTACK);
            pm_log("battle: the tiebreaker - ATTACK");
        } else if (b.tie_stage == TI_ATTACK && el >= TIE_WAIT_MS) {
            pm_log("battle: the tiebreaker - nobody pressed in %u s", TIE_WAIT_MS / 1000u);
            tie_over("nobody pressed in the tiebreaker");
        }
        return;
    default:
        if (el < TIE_RESULT_MS) return;
        if (b.tie_again) { b.tie_again = 0; tie_to(TI_READY); return; }
        b.tie_done = 1;
        tie_over("the tiebreaker is won");
    }
}

/* round 6: the game ends the way its own challenges do - no end of ball bonus, no next ball: its high score entry,
 * then attract. 1 when the game took it (the ending's screen stays up until the game is over) */
static int end_game(const char *why)
{
    int r;
    if (b.ended) return 1;
    /* PAD-2222 (DoomWalrus666: "Two players logging in indicates that those are the players participating in Split
     * flipper, not that a second game should be played"): the game ends for every player, not only for the one up -
     * player 2's ball began the battle again */
    r = pm_challenge_end_game();
    pm_log("battle: %s - the game ends %s", why, r ? "as its own challenges do" : "(refused: the old way)");
    if (!r) return 0;
    b.ended = 1;
    b.ended_t0 = now_ms();
    /* round 14: ended from our tick, the game's in-game flag drops at once, but its end of ball (the high scores, the
     * match) waits for the ball to reach the drain. The cover stays up until that end of ball, so the game's own
     * screen does not show while the ball rolls down. on_ball_end clears it: there this ball end is that end */
    b.wait_ball = 1;
    /* round 26: a kept ball would leave the game waiting for it. PAD-2844: but where the game can end it in the trough,
     * the runtime does, and lets the hold go itself */
    if (pm_trough_kept() && pm_trough_end_known()) pm_log("battle: the ball stays in the trough - the game ends there");
    else if (b.trough || b.guard) pm_trough_hold(0);
    b.trough = b.guard = 0;
    clear_timed();
    lamps_off();
    hold(0);                                       /* the game's own end runs; our cover stays */
    return 1;
}

static unsigned long reread_at;             /* PAD-2222: when the set is read ahead again for the next battle */

static void finish(const char *why)
{
    if (!running) return;
    running = 0;
    reread_at = now_set();
    clear_timed();
    lamps_off();
    hold(0);
    if (b.clip_on && pm_clip_playing()) pm_clip_stop();
    b.clip_on = 0;
    pm_gfx_cover(0, 0);
    pm_gfx_clear();
    pa_end(&own);
    pm_log("battle: over (%s)", why);
    phase(P_IDLE);
    pm_end();
}

/* ---- drawing ----------------------------------------------------------------------------------------------- */
static float clampf(float v, float lo, float hi) { return v < lo ? lo : v > hi ? hi : v; }
static void box(float x, float y, float w, float h, unsigned rgb, float a, float d) { pm_gfx_box(x, y, w, h, rgb, a, d); }
static void frame(float x, float y, float w, float h, float t, unsigned rgb, float a, float d)
{
    box(x, y, w, t, rgb, a, d); box(x, y + h - t, w, t, rgb, a, d);
    box(x, y, t, h, rgb, a, d); box(x + w - t, y, t, h, rgb, a, d);
}
/* PAD-2078 round 15 (DoomWalrus666: "different font options for the authors for different parts of the mode"): the
 * set's fonts "title" (big words, 44 and up), "name" (the fighters' names: ntext, notext, nfit) and "text" (the rest) */
/* round 16: words under SMALL_BELOW px come from the part's small bake ("<part>_s"): the 48 px one shrunk to a third
 * filled in (heavy faces turned to white bars); a set from before has none and draws from the big one as it did */
#define SMALL_BELOW 30.0f
static int fnt(float size)
{
    int f = use_f ? use_f : size >= 44.0f ? font_t : font_x, sm = 0;
    if (size < SMALL_BELOW) sm = f == font_n ? font_ns : f == font_t ? font_ts : f == font_x ? font_xs : 0;
    return sm ? sm : f;
}
static int luma(unsigned rgb) { return (int)((((rgb >> 16) & 255) * 30 + ((rgb >> 8) & 255) * 59 + (rgb & 255) * 11) / 100); }
/* PAD-2078 round 14 (DoomWalrus666: "SPACEGODZILLA WINS ... sometimes it cannot be read against the background.
 * Please always apply a white outline"): words in a fighter's colour get a rim, the words drawn round it; round 16
 * ("allow for black or white outlines on the text"): the owner's colour, cfg.outline */
/* a frame's list takes PM_GFX_MAX_QUADS (2048) quads, one a glyph: rims are four more of each glyph, so they draw
 * from RIM_QUADS a frame (reset in draw()); once spent, the words come plain rather than half the screen dropping */
#define RIM_QUADS 1000
#define RIM_LEAST 16.0f
static int rim_left = RIM_QUADS;
/* a quad's tint 0 is "none, the picture's own colours" (pad_mode_runtime.c), and a font's own colour is white: black
 * (PM_RGB(0, 0, 0) is 0) is drawn as the nearest black there is, or black rims came out white */
static unsigned ink(unsigned rgb) { return rgb ? rgb : PM_RGB(1, 1, 1); }
/* round 23: a picked colour as its words are drawn (battle.cfg's `ink` lines) */
static unsigned word_rgb(unsigned rgb)
{
    int i;
    for (i = 0; i < n_inks; i++) if (inks[i].from == (rgb & 0xffffffu)) return PM_RGB(inks[i].to >> 16 & 255, inks[i].to >> 8 & 255, inks[i].to & 255);
    return rgb;
}
/* round 23: "Small text: Large" - words under 30 px a quarter bigger, never past 30 */
static float sm(float size)
{
    float v = size * (float)cfg.small / 100.0f;
    return size >= SMALL_BELOW || cfg.small <= 100 ? size : v > SMALL_BELOW ? SMALL_BELOW : v;
}
/* round 23: tenths as the players read them: "5", "5.5" */
static const char *num1(char out[16], int v)
{
    if (v % 10) pm_snprintf(out, 16, D1, T1(v));
    else pm_snprintf(out, 16, "%d", v / 10);
    return out;
}
static int glyphs(const char *s) { int n = 0; for (; *s; s++) if (*s != ' ' && (*s & 0xC0) != 0x80) n++; return n; }
static void rtext(const char *s, float x, float y, float size, int align, unsigned rgb, unsigned rim, float a, float d)
{
    static const float ox[4] = { 0.7071f, -0.7071f, -0.7071f, 0.7071f };
    static const float oy[4] = { 0.7071f, 0.7071f, -0.7071f, -0.7071f };
    float t;
    int k, f, cost;
    if (!font || !s || !*s) return;
    size = sm(size);
    t = clampf(size / 18.0f, 1.5f, 4.0f) * 1.2f;
    f = fnt(size);
    cost = 4 * glyphs(s);
    if (size >= RIM_LEAST && cost <= rim_left) {
        rim_left -= cost;
        for (k = 0; k < 4; k++)
            pm_gfx_text(f, s, x + ox[k] * t, y + oy[k] * t, size, align, ink(rim), a, d - 0.01f);
    }
    pm_gfx_text(f, s, x, y, size, align, ink(rgb), a, d);
}
static void otext(const char *s, float x, float y, float size, int align, unsigned rgb, float a, float d)
{
    rtext(s, x, y, size, align, word_rgb(rgb), cfg.outline, a, d);
}
/* round 16 (DoomWalrus666: "Have black or white outlines on text, author's choice"): a player's words get the owner's
 * rim (otext, notext). Round 23 ("text that is not player specific should be white with a black outline"): every other
 * word is that, whatever the rim; *rgb* only says which are the dark words on a light plate, drawn as they are */
static void text(const char *s, float x, float y, float size, int align, unsigned rgb, float a, float d)
{
    if (luma(rgb) >= 60) { rtext(s, x, y, size, align, PM_RGB(255, 255, 255), 0, a, d); return; }
    if (font) pm_gfx_text(fnt(sm(size)), s, x, y, sm(size), align, ink(rgb), a, d);
}
/* round 14: *size*, made smaller (to *least*) when *s* would be wider than *w* */
static float fit(const char *s, float size, float w, float least)
{
    float tw = font && s && *s ? pm_gfx_text_width(fnt(sm(size)), s, sm(size)) : 0;
    if (tw > w) size = size * w / tw;
    while (tw > w && size > least && pm_gfx_text_width(fnt(sm(size)), s, sm(size)) > w + 1) size *= 0.94f;   /* (sm) */
    return size < least ? least : size;
}
/* round 23: "Dark backing behind text" - the small words of the fight on a part-solid plate of their own */
static void plated(const char *s, float x, float y, float size, int align, unsigned rgb, int player, float d)
{
    float w = font && cfg.back && s && *s ? pm_gfx_text_width(fnt(sm(size)), s, sm(size)) + 24 : 0;
    if (w > 0) box(align == PM_ALIGN_CENTER ? x - w / 2 : align == PM_ALIGN_RIGHT ? x - w + 12 : x - 12, y - 4, w,
                   sm(size) * 1.2f + 8, PM_RGB(0, 0, 0), 0.62f, d - 0.05f);
    if (player) otext(s, x, y, size, align, rgb, 1, d);
    else text(s, x, y, size, align, PM_RGB(255, 255, 255), 1, d);
}
/* round 15: a fighter's name, in the names' font */
static void ntext(const char *s, float x, float y, float size, int align, unsigned rgb, float a, float d)
{
    use_f = font_n; otext(s, x, y, size, align, rgb, a, d); use_f = 0;
}
static void notext(const char *s, float x, float y, float size, int align, unsigned rgb, float a, float d)
{
    use_f = font_n; otext(s, x, y, size, align, rgb, a, d); use_f = 0;
}
static float nfit(const char *s, float size, float w, float least)
{
    float r;
    use_f = font_n; r = fit(s, size, w, least); use_f = 0;
    return r;
}
/* round 14 (DoomWalrus666: "Bio text ... doesn't fit properly under their portrait. Please wrap the text"): *s* cut
 * into lines no wider than *w* at *size*, at the spaces; the number of lines, max + 1 when they do not all fit */
#define WRAP_LINES 6
static int wrap(const char *s, float size, float w, char out[WRAP_LINES][96], int max)
{
    char cur[96] = "", word_[96], t[192];
    int n = 0, k;
    if (max > WRAP_LINES) max = WRAP_LINES;
    while (s && *s) {
        while (*s == ' ') s++;
        if (!*s) break;
        for (k = 0; *s && *s != ' '; s++) if (k < 95) word_[k++] = *s;
        word_[k] = 0;
        pm_snprintf(t, sizeof t, cur[0] ? "%s %s" : "%s%s", cur, word_);
        if (cur[0] && pm_gfx_text_width(fnt(sm(size)), t, sm(size)) > w) {
            if (n >= max) return max + 1;
            pm_snprintf(out[n++], 96, "%s", cur);
            pm_snprintf(cur, sizeof cur, "%s", word_);
        } else pm_snprintf(cur, sizeof cur, "%s", t);
    }
    if (cur[0]) {
        if (n >= max) return max + 1;
        pm_snprintf(out[n++], 96, "%s", cur);
    }
    return n;
}
/* round 14: *s* wrapped into the box w x h from its top centre x, y; the size comes down till every line fits */
static void text_box(const char *s, float x, float y, float w, float h, float size, unsigned rgb, float a, float d)
{
    char ln[WRAP_LINES][96];
    int n = 0, i;
    if (!font || !s || !*s) return;
    for (; size >= 12; size -= 2) {
        n = wrap(s, size, w, ln, (int)(h / (sm(size) * 1.2f)));
        if (n <= (int)(h / (sm(size) * 1.2f))) break;
    }
    if (size < 12) { size = 12; n = wrap(s, size, w, ln, WRAP_LINES); if (n > WRAP_LINES) n = WRAP_LINES; }
    for (i = 0; i < n; i++) text(ln[i], x, y + (float)i * sm(size) * 1.2f, size, PM_ALIGN_CENTER, rgb, a, d);
}
/* PAD-2169: a card the app drew for a fighter with no picture gets its ability written across the bottom, where the
 * app used to print it into the picture - only while BATTLE ABILITIES is On (a small card has no room for it) */
static void card_ability(int side, int i, float x, float bottom, float h, float a, float d)
{
    if (!b.powers || side < 0 || side > 1 || i < 0 || i >= NF || !drawn_f[side][i] || h < 150.0f) return;
    text(cfg.f[side][i].ability, x, bottom - h * 46.0f / 340.0f, h * 24.0f / 340.0f, PM_ALIGN_CENTER,
         PM_RGB(255, 230, 90), a, d + 0.1f);
}
/* PAD-2078 round 10 (DoomWalrus666: "portraits are badly framed"): a portrait fills w x h without being stretched,
 * its middle part shown (the owner frames it in the app: the set's portrait is cut from their picture as framed) */
static void framed(struct pm_quad *q, unsigned pw, unsigned ph, float w, float h)
{
    float k = w / (float)pw > h / (float)ph ? w / (float)pw : h / (float)ph, sw = w / k, sh = h / k;
    q->sx = ((float)pw - sw) / 2; q->sy = ((float)ph - sh) / 2; q->sw = sw; q->sh = sh;
    q->scale_x = q->scale_y = k;
}

static void portrait(int side, int i, float x, float y, float w, float h, float a, float turn, float d)
{
    struct pm_quad q;
    unsigned pw = 0, ph = 0;
    int pic = i >= 0 && i < NF ? pic_f[side][i] : 0;
    if (!pic || !pm_gfx_picture_size(pic, &pw, &ph) || !pw || !ph) {
        box(x - w / 2, y - h / 2, w, h, cfg.f[side][i].rgb, a * 0.8f, d);
        ntext(cfg.f[side][i].name, x, y - 14, 26, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), a, d + 0.1f);
        return;
    }
    q.pic = pic;
    framed(&q, pw, ph, w, h);
    q.x = x; q.y = y; q.ax = q.ay = 0.5f;
    q.turn = turn; q.alpha = a; q.tint = 0; q.depth = d; q.blend = PM_GFX_NORMAL;
    pm_gfx_quad(&q);
    card_ability(side, i, x, y + h / 2, h, a, d);
}
static void picture_fill(int pic, float x, float y, float w, float h, float a, float d)
{
    struct pm_quad q;
    unsigned pw = 0, ph = 0;
    if (!pic || !pm_gfx_picture_size(pic, &pw, &ph) || !pw || !ph) return;
    q.pic = pic; q.sx = q.sy = 0; q.sw = q.sh = 0;
    q.x = x; q.y = y; q.ax = q.ay = 0;
    q.scale_x = w / (float)pw; q.scale_y = h / (float)ph;
    q.turn = 0; q.alpha = a; q.tint = 0; q.depth = d; q.blend = PM_GFX_NORMAL;
    pm_gfx_quad(&q);
}
static float clamp01(float v) { return v < 0 ? 0 : v > 1 ? 1 : v; }
static int blink(unsigned ms) { return (now_ms() / ms) & 1u; }

#define SEL_X 40.0f                          /* the select screen's grid: its part of the screen */
#define SEL_Y 124.0f
#define SEL_W 800.0f
#define SEL_H 570.0f
#define SEL_ASPECT (144.0f / 184.0f)         /* a card's width to its height */
static void draw_select(void)
{
    int s = b.phase == P_SELECT ? b.who : 0, i;
    struct fighter *f;
    char line[64];
    box(0, 0, SW, SH, PM_RGB(8, 8, 20), 1, 0);
    if (b.tourney)                                 /* round 18: a fighter a round, in order */
        pm_snprintf(line, sizeof line, "PLAYER %d - PICK FIGHTER %d OF %u", s + 1, b.npick + 1, b.nrounds);
    else
        pm_snprintf(line, sizeof line, "PLAYER %d - CHOOSE YOUR FIGHTER", s + 1);
    otext(line, 40, 24, 44, PM_ALIGN_LEFT, cfg.f[s][0].rgb ? cfg.f[s][b.cur[s]].rgb : PM_RGB(255, 255, 255), 1, 2);
    text(cfg.side_title[s], 40, 78, 26, PM_ALIGN_LEFT, PM_RGB(200, 200, 210), 1, 2);
    {   /* PAD-2078 round 10 (DoomWalrus666: "the select screen should resize to the number of characters"): the
         * grid's columns and rows that give the biggest cards for this side's fighters, centred in its part */
        int n = cfg.nf[s] > 0 ? cfg.nf[s] : 1, c, cols = 1, rows;
        float cw = 0, chh, gx = 20, gy = 34, x0, y0, ts;
        for (c = 1; c <= n; c++) {
            int r = (n + c - 1) / c;
            float w = SEL_W / (float)c - gx, h = (SEL_H / (float)r - gy) * SEL_ASPECT;
            if ((w < h ? w : h) > cw + 0.5f) { cw = w < h ? w : h; cols = c; }
        }
        rows = (n + cols - 1) / cols;
        chh = cw / SEL_ASPECT;
        x0 = SEL_X + (SEL_W - (float)cols * (cw + gx) + gx) / 2;
        y0 = SEL_Y + (SEL_H - (float)rows * (chh + gy) + gy) / 2;
        ts = clampf(cw / 8.0f, 18, 28);
        for (i = 0; i < cfg.nf[s]; i++) {
            float x = x0 + (float)(i % cols) * (cw + gx), y = y0 + (float)(i / cols) * (chh + gy);
            int on = i == b.cur[s];
            portrait(s, i, x + cw / 2, y + chh / 2, cw - 4, chh - 4, on ? 1.0f : 0.55f, 0, 1);
            frame(x, y, cw, chh, on ? 6 : 3, cfg.f[s][i].rgb, on && blink(250) ? 0.6f : 1.0f, 3);
            ntext(cfg.f[s][i].name, x + cw / 2, y + chh + 4, nfit(cfg.f[s][i].name, ts, cw + gx - 4, 12), PM_ALIGN_CENTER,
                 PM_RGB(255, 255, 255), on ? 1 : 0.7f, 2);
            if (b.tourney && b.phase == P_SELECT) {    /* round 18: the order picked so far */
                int j;
                for (j = 0; j < b.npick; j++)
                    if (b.picks[s][j] == i) {
                        char nb[4];
                        float bs = clampf(cw / 3.5f, 30, 54);
                        box(x + 4, y + 4, bs, bs, PM_RGB(255, 210, 40), 0.95f, 3.2f);
                        pm_snprintf(nb, sizeof nb, "%d", j + 1);
                        text(nb, x + 4 + bs / 2, y + 4 + bs * 0.12f, bs * 0.8f, PM_ALIGN_CENTER, PM_RGB(20, 20, 20), 1, 3.3f);
                    }
            }
        }
    }
    f = &cfg.f[s][b.cur[s]];
    box(860, 130, 460, 600, f->rgb, 0.18f, 1);
    frame(860, 130, 460, 600, 4, f->rgb, 1, 3);
    portrait(s, b.cur[s], 1090, 300, 260, 300, 1, 0, 2);
    notext(f->name, 1090, 460, nfit(f->name, 40, 430, 20), PM_ALIGN_CENTER, f->rgb, 1, 3);
    text(f->sub, 1090, 506, fit(f->sub, 22, 430, 14), PM_ALIGN_CENTER, PM_RGB(220, 220, 230), 1, 3);
    pm_snprintf(line, sizeof line, "%s", b.powers ? f->ability : "");   /* PAD-2169: no ability with it Off */
    if (b.powers && f->does[0]) {    /* round 16 (DoomWalrus666: "Display what each character's special ability does
                                      * on their character card"): its name, what it does under it, then the bio */
        text(line, 1090, 540, fit(line, 26, 430, 16), PM_ALIGN_CENTER, PM_RGB(255, 230, 90), 1, 3);
        text_box(f->does, 1090, 572, 420, 50, 19, PM_RGB(255, 236, 150), 1, 3);
        text_box(f->bio, 1090, 628, 420, 96, 20, PM_RGB(230, 230, 240), 1, 3);
    } else {
        text(line, 1090, 548, fit(line, 28, 430, 16), PM_ALIGN_CENTER, PM_RGB(255, 230, 90), 1, 3);
        text_box(f->bio, 1090, 594, 420, 128, 22, PM_RGB(230, 230, 240), 1, 3);   /* round 14: wrapped, in the box */
    }
    text("FLIPPER BUTTONS TO CHANGE SELECTION    ACTION: PICK", 680, 730, 22, PM_ALIGN_CENTER,
         PM_RGB(160, 160, 180), 1, 3);
}

/* round 18: an ally's picture, or its colour with its name */
static void ally_card(int side, int i, float x, float y, float w, float h, float a, float d)
{
    struct pm_quad q;
    unsigned pw = 0, ph = 0;
    int pic = i >= 0 && i < NA ? pic_al[side][i] : 0;
    if (i < 0 || i >= NA) return;
    if (!pic || !pm_gfx_picture_size(pic, &pw, &ph) || !pw || !ph) {
        box(x - w / 2, y - h / 2, w, h, cfg.al[side][i].rgb, a * 0.8f, d);
        ntext(cfg.al[side][i].name, x, y - 12, clampf(w / 7.0f, 12, 24), PM_ALIGN_CENTER, PM_RGB(255, 255, 255), a, d + 0.1f);
        return;
    }
    q.pic = pic;
    framed(&q, pw, ph, w, h);
    q.x = x; q.y = y; q.ax = q.ay = 0.5f;
    q.turn = 0; q.alpha = a; q.tint = 0; q.depth = d; q.blend = PM_GFX_NORMAL;
    pm_gfx_quad(&q);
}

/* round 18 (DoomWalrus666: "Allies - 3 per side to choose from, each player picks 1"): the ally pick */
static void draw_ally(void)
{
    int s = b.who, i, n = cfg.na[s];
    char line[64];
    float cw = 360, gx = 40, x0 = 680 - ((float)n * (cw + gx) - gx) / 2;
    box(0, 0, SW, SH, PM_RGB(8, 8, 20), 1, 0);
    pm_snprintf(line, sizeof line, "PLAYER %d - CHOOSE AN ALLY", s + 1);
    otext(line, 40, 24, 44, PM_ALIGN_LEFT, fig(s)->rgb, 1, 2);
    pm_snprintf(line, sizeof line, "TO FIGHT BESIDE %s", fig(s)->name);
    text(line, 40, 78, 26, PM_ALIGN_LEFT, PM_RGB(200, 200, 210), 1, 2);
    for (i = 0; i < n; i++) {
        struct ally *a = &cfg.al[s][i];
        float x = x0 + (float)i * (cw + gx), y = 130;
        int on = i == b.cur[s];
        box(x, y, cw, 580, a->rgb, on ? 0.22f : 0.1f, 1);
        frame(x, y, cw, 580, on ? 6 : 3, a->rgb, on && blink(250) ? 0.6f : 1.0f, 3);
        ally_card(s, i, x + cw / 2, y + 160, cw - 60, 280, on ? 1.0f : 0.55f, 2);
        notext(a->name, x + cw / 2, y + 318, nfit(a->name, 36, cw - 20, 16), PM_ALIGN_CENTER, a->rgb, 1, 3);
        text_box(a->does, x + cw / 2, y + 372, cw - 30, 90, 20, PM_RGB(255, 236, 150), on ? 1 : 0.7f, 3);
        text_box(a->when, x + cw / 2, y + 470, cw - 30, 70, 19, PM_RGB(230, 230, 240), on ? 1 : 0.7f, 3);
        pm_snprintf(line, sizeof line, a->uses > 1 ? "COMES IN %u TIMES" : "COMES IN ONCE", a->uses);
        text(line, x + cw / 2, y + 546, 20, PM_ALIGN_CENTER, PM_RGB(160, 200, 255), on ? 1 : 0.7f, 3);
    }
    text("FLIPPER BUTTONS TO CHANGE SELECTION    ACTION: PICK", 680, 730, 22, PM_ALIGN_CENTER,
         PM_RGB(160, 160, 180), 1, 3);
}

static void draw_place(void)
{
    int i;
    box(0, 0, SW, SH, PM_RGB(8, 8, 20), 1, 0);
    picture_fill(pic_place[b.place], 0, 0, SW, SH, 0.45f, 0.5f);
    text("CHOOSE THE BATTLEGROUND", 680, 40, 48, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), 1, 2);
    for (i = 0; i < cfg.nplace; i++) {
        float y = 150 + (float)i * 70;
        int on = i == b.place;
        box(430, y, 500, 58, on ? PM_RGB(255, 200, 40) : PM_RGB(40, 40, 60), on ? 0.9f : 0.7f, 1);
        text(cfg.place[i], 680, y + 10, 36, PM_ALIGN_CENTER, on ? PM_RGB(20, 20, 20) : PM_RGB(230, 230, 230), 1, 2);
    }
    text("FLIPPERS: CHOOSE    ACTION: FIGHT HERE", 680, 730, 22, PM_ALIGN_CENTER, PM_RGB(180, 180, 200), 1, 3);
}

/* PAD-2078 round 14 (DoomWalrus666: "a diagram of the playfield ... with each player's shots highlighted in their
 * color, the shots that switch should show both colors"): the app's playfield picture h tall, top centre at x, y, each
 * player's marks tinted in their fighter's colour (a swap shot: its left half player 1's, its right half player 2's) */
static void draw_map(float x, float y, float h, float a, float d)
{
    unsigned pw = 0, ph = 0;
    int i;
    if (!pic_map[0] || !pm_gfx_picture_size(pic_map[0], &pw, &ph) || !ph || a <= 0) return;
    for (i = 0; i < 5; i++) {
        struct pm_quad q;
        if (!pic_map[i]) continue;
        q.pic = pic_map[i];
        q.sx = q.sy = q.sw = q.sh = 0;
        q.x = x; q.y = y; q.ax = 0.5f; q.ay = 0;
        q.scale_x = q.scale_y = h / (float)ph;
        q.turn = 0; q.alpha = a; q.depth = d + 0.01f * (float)i; q.blend = PM_GFX_NORMAL;
        q.tint = i == 0 ? 0 : fig(i == 1 || i == 3 ? 0 : 1)->rgb;
        pm_gfx_quad(&q);
    }
}

/* round 16 (DoomWalrus666: "Allow for the Round opening to be skipped by pressing both flippers - put this
 * instruction on screen"): the VS screen and each round's card; a press this soon after it came up does not count */
#define SKIP_AFTER_MS 700u
static unsigned long skipped;                /* the round card a player skipped: its b.t0 + 1 */
static void skip_hint(float a)
{
    box(SW / 2 - 230, SH - 44, 460, 36, PM_RGB(0, 0, 0), 0.6f * a, 6);
    text("PRESS BOTH FLIPPERS TO SKIP", SW / 2, SH - 40, 24, PM_ALIGN_CENTER, PM_RGB(220, 220, 230), a, 6.1f);
}
/* round 23: 4 to 9 a side - a grid of up to three across and three down each side of the VS, each fighter under its
 * round's number; every one is in within two seconds */
static void draw_lineup_grid(float t, int n)
{
    int cols = n <= 4 ? 2 : 3, rows = (n + cols - 1) / cols, s, i;
    float z = rows > 2 ? 1.0f : 1.3f, px = cols == 2 ? 200 : 152, py = rows > 2 ? 204 : 250, pw = 108 * z, ph = 132 * z;
    float bw = px - 6 > pw + 10 ? px - 6 : pw + 10;
    char line[8];
    for (i = 0; i < n; i++) {
        float k = clamp01((t - 1.2f * (float)i / (float)(n - 1)) / 0.6f), y = 402 + ((float)(i / cols) - (float)(rows - 1) / 2) * py - 14;
        int c = i % cols, last = n - (n - 1) / cols * cols, in_row = i / cols == rows - 1 ? last : cols;
        k = k * k * (3 - 2 * k);
        for (s = 0; s < 2; s++) {
            float mid = s ? SW - 242 : 242, x = mid + ((float)c - (float)(in_row - 1) / 2) * px + (s ? 520 : -520) * (1 - k);
            struct fighter *f = &cfg.f[s][b.picks[s][i]];
            box(x - bw / 2, y - ph / 2 - 5, bw, ph + 40, PM_RGB(0, 0, 0), 0.6f, 0.8f);   /* round 26: the name's width */
            portrait(s, b.picks[s][i], x, y, pw, ph, 1, 0, 1);
            frame(x - pw / 2 - 2, y - ph / 2 - 2, pw + 4, ph + 4, 4, f->rgb, 1, 1.2f);
            pm_snprintf(line, sizeof line, "%d", i + 1);
            box(x - pw / 2, y - ph / 2, 30, 32, PM_RGB(0, 0, 0), 0.75f, 1.3f);
            text(line, x - pw / 2 + 15, y - ph / 2 + 2, 26, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), k, 2);
            notext(f->name, x, y + ph / 2 + 6, nfit(f->name, 26, bw - 14, 9), PM_ALIGN_CENTER, f->rgb, k, 2);
        }
    }
}
/* round 26: small words in *w*: on one line, or on two at the spaces once that would take them under 15 px */
static void sub_lines(const char *s, float x, float y, float size, float w, int al, float a, float d)
{
    char ln[WRAP_LINES][96];
    int n, i;
    float f = fit(s, size, w, 10);
    if (f >= 15) { text(s, x, y, f, al, PM_RGB(230, 230, 230), a, d); return; }
    for (f = 17; f > 10 && (n = wrap(s, f, w, ln, 2)) > 2; f -= 1) ;
    n = wrap(s, f, w, ln, 2);
    if (n > 2) n = 2;
    for (i = 0; i < n; i++) text(ln[i], x, y + (float)i * f * 1.2f, f, al, PM_RGB(230, 230, 230), a, d);
}
/* round 22 (DoomWalrus666: "The VS sequence in Tournament version should show all three characters selected for each
 * side"): a row a round, its two fighters facing each other across the playfield, coming in one row after another */
static void draw_lineup(float t)
{
    int s, i;
    char line[16];
    int n = (int)b.nrounds;
    if (n > 3) { draw_lineup_grid(t, n); return; }
    for (i = 0; i < n; i++) {
        float k = clamp01((t - 0.35f * (float)i) / 0.8f), y = 392 + 190 * ((float)i - (float)(n - 1) / 2);
        for (s = 0; s < 2; s++) {
            float dir = s ? -1.0f : 1.0f, x = (s ? SW + 200 : -200) + dir * 325 * k, tx = x + dir * 88;
            struct fighter *f = &cfg.f[s][b.picks[s][i]];
            int al = s ? PM_ALIGN_RIGHT : PM_ALIGN_LEFT;
            box(s ? SW - k * 552 : 0, y - 88, 552 * k, 176, PM_RGB(0, 0, 0), 0.45f, 0.8f);
            portrait(s, b.picks[s][i], x, y, 140, 170, 1, 0, 1);
            frame(x - 73, y - 88, 146, 176, 4, f->rgb, 1, 1.2f);
            pm_snprintf(line, sizeof line, "ROUND %d", i + 1);
            text(line, tx, y - 66, 24, al, PM_RGB(255, 230, 90), k, 2);
            /* round 26 (DoomWalrus666: "character names ... stick out of the box"): the box ends 552 from the screen's
             * edge and the words begin 213 in, so they have 322 */
            notext(f->name, tx, y - 32, nfit(f->name, 46, 322, 12), al, f->rgb, k, 2);
            sub_lines(f->sub, tx, y + 26, 22, 322, al, k, 2);
        }
    }
}
static void draw_intro(void)
{
    float t = (float)in_phase() / 1000.0f, k = clamp01(t / 1.2f), z;
    box(0, 0, SW, SH, PM_RGB(4, 4, 10), 1, 0);
    picture_fill(pic_place[b.place], 0, 0, SW, SH, 0.6f, 0.5f);
    box(0, 0, SW / 2, SH, fig(0)->rgb, 0.25f, 0.6f);
    box(SW / 2, 0, SW / 2, SH, fig(1)->rgb, 0.25f, 0.6f);
    if (b.tourney) draw_lineup(t);
    else {
        portrait(0, b.pick[0], -300 + k * 640, 380, 380, 460, 1, 0, 1);
        portrait(1, b.pick[1], SW + 300 - k * 640, 380, 380, 460, 1, 0, 1);
        notext(fig(0)->name, 340, 630, nfit(fig(0)->name, 44, 640, 16), PM_ALIGN_CENTER, fig(0)->rgb, k, 2);
        notext(fig(1)->name, SW - 340, 630, nfit(fig(1)->name, 44, 640, 16), PM_ALIGN_CENTER, fig(1)->rgb, k, 2);
        text(fig(0)->sub, 340, 682, 22, PM_ALIGN_CENTER, PM_RGB(230, 230, 230), k, 2);
        text(fig(1)->sub, SW - 340, 682, 22, PM_ALIGN_CENTER, PM_RGB(230, 230, 230), k, 2);
    }
    if (t > 1.2f) {
        z = 1.0f + 2.0f * (1.0f - clamp01((t - 1.2f) / 0.4f));
        text("VS", 680, 230 - 40 * z, 110 * z, PM_ALIGN_CENTER, PM_RGB(255, 220, 40), clamp01((t - 1.2f) / 0.3f), 3);
    }
    draw_map(680, 360, 380, clamp01((t - 1.6f) / 0.4f), 2.5f);   /* round 14: under the VS, between the portraits */
    text(cfg.place[b.place], 680, 40, 40, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), clamp01(t - 2.0f), 3);
    skip_hint(k);
}

static void bar(float x, float y, float w, float h, float v, unsigned rgb, int right, float d)
{
    float fw = w * clamp01(v);
    box(x, y, w, h, PM_RGB(30, 30, 40), 0.85f, d);
    box(right ? x + w - fw : x, y, fw, h, rgb, 1, d + 0.1f);
    frame(x, y, w, h, 2, PM_RGB(230, 230, 230), 0.9f, d + 0.2f);
}

/* ---- the fight screen (PAD-2078 round 2): both fighters over the place, moving ----------------------------------- */
static float wave(unsigned long ms, unsigned period)   /* -1..1, a sine near enough (Bhaskara) */
{
    float k = (float)(ms % period) / (float)period, h = k < 0.5f ? k * 2 : (k - 0.5f) * 2;
    float v = 16 * h * (1 - h) / (5 - 4 * h * (1 - h));
    return k < 0.5f ? v : -v;
}
static float arc(float k) { k = clamp01(k); return 4 * k * (1 - k); }   /* 0 -> 1 -> 0 */
static void spark(float x, float y, float w, float h, float turn, unsigned rgb, float a, float d)
{
    struct pm_quad q;
    q.pic = 0; q.sx = q.sy = 0; q.sw = w; q.sh = h;
    q.x = x; q.y = y; q.ax = q.ay = 0.5f; q.scale_x = q.scale_y = 1;
    q.turn = turn; q.alpha = a; q.tint = rgb; q.depth = d; q.blend = PM_GFX_ADD;
    pm_gfx_quad(&q);
}
#define FEET  (SH - 14)
#define FIGHTER_H 380.0f                     /* a fighter's height at size 100 (its frames fit 300 x 380 there) */
#define FIGHTER_W 300.0f
#define FIGHTER_WMAX 600.0f                  /* round 10: the widest a fighter's frames show at size 100 */
/* PAD-2222 (DoomWalrus666: "titles always appear over top of any characters"): the depth of the fight screen's
 * titles, over the fighters (2 to 2.2) and everything they throw (their hits' flashes reach 4) */
#define D_TITLE 5.0f
static float fighter_x(int s) { return s ? SW - 330 : 330; }
/* PAD-2844 (DoomWalrus666: "Player 1 characters should appear on top of Player 2 ... a check box that allows a character
 * to be on top"): player 1's fighter is drawn over player 2's, unless only player 2's has the owner's In front tick */
static float fighter_d(int s) { return s == (fig(1)->front && !fig(0)->front) ? 2.1f : 2.0f; }
/* round 10: the owner's fighter size as a scale (2 by default), no taller than the screen above the ground.
 * round 11: times side s's fighter's own size (Ghidorah bigger than Godzilla). The tallest fighter of the battle
 * (either side, picked or not) is kept to the screen and all shrink with it, so the sizes keep their difference
 * and a fighter is the same size whoever it fights */
static unsigned fsize(const struct fighter *f) { return f->size ? f->size : 100; }
static float big(int s)
{
    float k = (float)(cfg.size ? cfg.size : 200) / 100.0f, top = (FEET - 6) / FIGHTER_H, most;
    unsigned hi = 0, i, j;
    for (j = 0; j < 2; j++)
        for (i = 0; i < (unsigned)cfg.nf[j]; i++)
            if (fsize(&cfg.f[j][i]) > hi) hi = fsize(&cfg.f[j][i]);
    if (!hi) hi = 100;
    k = k < 1 ? 1 : k;
    most = k * (float)hi / 100.0f;
    if (most > top) k *= top / most;
    k *= (float)fsize(fig(s)) / 100.0f;
    return k < 0.3f ? 0.3f : k;
}

/* fighter s's body, its anchor (feet: ay 1, middle: ay 0.5) at x, y: its own frames for `what` (else its standing
 * ones) `age` ms in, else its portrait in its colour's frame. The fight screen, the combos and the ending all show it */
static void body(int s, int what, unsigned long age, float x, float y, float sc, float turn, float a, unsigned tint,
                 float d, float ay)
{
    int i = b.pick[s] < NF ? b.pick[s] : 0, art = pic_a[s][i][what] ? what : pic_a[s][i][A_IDLE] ? A_IDLE : -1;
    struct fighter *f = fig(s);
    struct pm_quad q;
    q.x = x; q.y = y; q.ax = 0.5f; q.ay = ay; q.turn = turn; q.alpha = a; q.tint = tint; q.depth = d;
    q.blend = PM_GFX_NORMAL;
    if (art >= 0) {
        struct anim *an = &cfg.an[s][i][art];
        unsigned no, t = art == A_IDLE && what != A_IDLE ? (unsigned)(now_ms() - b.t0) : (unsigned)age;
        no = (unsigned)((unsigned long)t * an->fps / 1000u);
        no = an->loop ? no % an->n : (no < an->n ? no : an->n - 1);
        q.pic = pic_a[s][i][art];
        q.sx = (float)((no % an->cols) * an->fw); q.sy = (float)((no / an->cols) * an->fh);
        q.sw = (float)an->fw; q.sh = (float)an->fh;
        {   /* round 10: frames FIGHTER_H tall at scale 1, whatever size they were built; PAD-2078 round 12
             * (DoomWalrus666: "Destoroyah at 135% looks much smaller than Desugoji at 100%"): by their height alone,
             * so a winged fighter is as tall as the rest at the same size, no wider than FIGHTER_WMAX */
            float fx = an->fw ? FIGHTER_WMAX / (float)an->fw : 1, fy = an->fh ? FIGHTER_H / (float)an->fh : 1;
            q.scale_x = q.scale_y = sc * (fx < fy ? fx : fy);
        }
        pm_gfx_quad(&q);
    } else {
        unsigned pw = 0, ph = 0;
        int pic = pic_f[s][i];
        float w = 300 * sc, h = 364 * sc, top = y - h * ay;
        if (turn == 0) frame(x - w / 2 - 5, top - 5, w + 10, h + 10, 5, f->rgb, a, d - 0.05f);
        if (pic && pm_gfx_picture_size(pic, &pw, &ph) && pw && ph) {
            q.pic = pic;
            framed(&q, pw, ph, w, h);
            pm_gfx_quad(&q);
            card_ability(s, i, x, top + h, h, a, d);
        } else box(x - w / 2, top, w, h, f->rgb, 0.9f * a, d);
    }
}

/* round 22: *n* tells which of side s's three tournament fighters the drawing calls that follow show; as_was() ends it */
static int as_kept;
static void as_fighter(int s, int n) { as_kept = b.pick[s]; b.pick[s] = b.picks[s][n]; }
static void as_was(int s) { b.pick[s] = as_kept; }

/* round 22 (DoomWalrus666: "track how many rounds have been won by each character"): side s's fighters in the
 * order they fight, each with how its round went; x the middle of the first, y the top */
static void draw_tally(int s, float y, float a, float d)
{
    int i, n = (int)b.nrounds;
    for (i = 0; i < n && n > 3; i++) {             /* round 23: 4 to 9, smaller, five to a row */
        int won = b.res[i] == s + 1, lost = b.res[i] == 2 - s, now = !b.res[i] && i == b.round;
        float x = (s ? SW - 90 - 56 * (float)((n < 5 ? n : 5) - 1) : 90) + (float)(i % 5) * 56, ty = y + (float)(i / 5) * 86;
        char line[12];
        box(x - 27, ty - 3, 54, 84, PM_RGB(8, 8, 20), 0.85f * a, d - 0.05f);
        portrait(s, b.picks[s][i], x, ty + 28, 46, 56, lost ? 0.4f * a : a, 0, d);
        frame(x - 25, ty, 50, 58, won || now ? 4 : 2, won ? PM_RGB(255, 210, 40) : now ? PM_RGB(255, 255, 255)
              : PM_RGB(120, 120, 135), a, d + 0.1f);
        if (b.res[i]) pm_snprintf(line, sizeof line, "%s", won ? "WON" : lost ? "LOST" : "DRAW");
        else pm_snprintf(line, sizeof line, "%d", i + 1);
        text(line, x, ty + 60, fit(line, 20, 52, 14), PM_ALIGN_CENTER, PM_RGB(255, 255, 255), a, d + 0.1f);
    }
    for (i = 0; i < n && n <= 3; i++) {
        int won = b.res[i] == s + 1, lost = b.res[i] == 2 - s, now = !b.res[i] && i == b.round;
        float x = s ? SW - 114 + (float)(i - n + 1) * 74 : 114 + (float)i * 74;
        char line[12];
        box(x - 35, y - 3, 70, 108, PM_RGB(8, 8, 20), 0.85f * a, d - 0.05f);
        portrait(s, b.picks[s][i], x, y + 38, 60, 73, lost ? 0.4f * a : a, 0, d);
        frame(x - 32, y, 64, 77, won || now ? 4 : 2, won ? PM_RGB(255, 210, 40) : now ? PM_RGB(255, 255, 255)
              : PM_RGB(120, 120, 135), a, d + 0.1f);
        if (b.res[i]) pm_snprintf(line, sizeof line, "%s", won ? "WON" : lost ? "LOST" : "DRAW");
        else pm_snprintf(line, sizeof line, "ROUND %d", i + 1);
        text(line, x, y + 80, fit(line, 20, 68, 14), PM_ALIGN_CENTER, won ? PM_RGB(255, 220, 60) : lost ? PM_RGB(255, 110, 90)
             : PM_RGB(230, 230, 240), a, d + 0.1f);
    }
}

/* round 11 (DoomWalrus666: "nice if the special attack image vibrated"): its special move's shake, across (0) or
 * down (1), while it shows - none when the owner unticked Shake */
static float special_shake(int s, unsigned long now, float z, int down)
{
    if (!fig(s)->shake) return 0;
    return down ? ((now / 45u) & 1u ? 4.0f : -4.0f) * z : ((now / 30u) & 1u ? 9.0f : -9.0f) * z;
}

/* round 21: the winner's own moment, after the balls are home and before the victory screen */
static int glows(int s)
{
    return (b.phase == P_FINALE && b.fin_t0 && b.winner == s)
        || (b.phase == P_RWIN && b.rw_t0 && b.round_won == s);        /* PAD-2844 */
}
/* PAD-2844: a timed ability of player s's runs (the most seconds left, in ms) */
static unsigned long timed_any(int s)
{
    unsigned long most = 0, l;
    int k;
    for (k = 0; k < TK_N; k++) if ((l = timed_left(s, k)) > most) most = l;
    return most;
}

/* round 21: a glowing fighter's light, pulsing behind it (round 26: the tiebreaker's two have it as well) */
static void glow_light(int s, unsigned long now, float x, float y, float z, float sc)
{
    float p = 0.5f + 0.5f * wave(now, 500), gy = y - FIGHTER_H * sc / 2;
    unsigned rgb = fig(s)->rgb;
    int j;
    for (j = 0; j < 6; j++)
        spark(x, gy, (760 + 120 * p) * z, 26 * z, (float)j * 30.0f + (float)(now % 9000u) / 25.0f, rgb,
              0.35f + 0.25f * p, 1.85f);
    spark(x, gy, 420 * sc, FIGHTER_H * sc + 90, 0, rgb, 0.35f + 0.3f * p, 1.9f);
    spark(x, gy, 280 * sc, FIGHTER_H * sc + 20, 0, PM_RGB(255, 255, 255), 0.15f + 0.25f * p, 1.95f);
}

static void draw_fighter(int s)
{
    int what = b.act[s];
    unsigned long now = now_ms(), age = now - b.act_t0[s];
    struct fighter *f = fig(s);
    float dir = s ? -1.0f : 1.0f, x = fighter_x(s), y = FEET, z = big(s), sc = z, turn = 0, k, grow;
    unsigned tint = 0;
    if (what != A_IDLE && age >= b.act_ms[s]) { b.act[s] = what = A_IDLE; age = now - b.t0; }
    k = what == A_IDLE ? 0 : (float)age / (float)(b.act_ms[s] ? b.act_ms[s] : 1);
    y += 8 * wave(now + (unsigned long)s * 650u, 1300);  /* standing: breathing */
    sc += 0.015f * z * wave(now + (unsigned long)s * 650u, 1300);
    /* the ability's swell: a third bigger, less for a big fighter (a little past the screen's top at the most) */
    grow = (FEET - 6) / (FIGHTER_H * z) - 1;
    grow = grow > 0.35f ? 0.35f : grow < 0.08f ? 0.08f : grow;
    if (what == A_HIT) { x += dir * 150 * arc(k); y -= 30 * arc(k); turn = dir * 8 * arc(k); }
    else if (what == A_SPECIAL) { sc += grow * z * arc(k); y -= 50 * arc(k); x += special_shake(s, now, z, 0);
                                  y += special_shake(s, now, z, 1); }
    if (b.hurt_until[s] > now) {
        x += (now / 40) & 1 ? 12 : -12;
        x -= dir * 30;
        if (pic_a[s][b.pick[s] < NF ? b.pick[s] : 0][A_HURT]) {   /* round 10: the owner's picture of it hit */
            what = A_HURT;
            age = now - (b.hurt_until[s] - hurt_ms(s));
            sc = z;
        } else tint = PM_RGB(255, 120, 110);
    }
    if (b.until_freeze[!s] > now) tint = PM_RGB(150, 210, 255);             /* frozen by the rival */
    if (glows(s)) {                                /* round 21: it shakes, whatever its Shake box says */
        x += ((now / 30u) & 1u ? 9.0f : -9.0f) * z;
        y += ((now / 45u) & 1u ? 4.0f : -4.0f) * z;
        sc += 0.04f * z * wave(now, 500);
    } else if (glows(!s)) tint = PM_RGB(95, 95, 110);
    /* the ground: a shadow and the fighter's colour under its feet */
    box(fighter_x(s) - 120 * z, FEET - 6, 240 * z, 14, PM_RGB(0, 0, 0), 0.5f, 1);
    box(fighter_x(s) - 110 * z, FEET + 8, 220 * z, 5, f->rgb, 0.95f, 1.05f);
    otext(s ? "P2" : "P1", fighter_x(s) + dir * (110 * z + 30), FEET - 14, 20, PM_ALIGN_CENTER, f->rgb, 1, 1.05f);
    /* auras of what holds: a shield round it, a glow for double / steal / all lit */
    if (b.until_shield[s] > now)
        frame(x - 170 * z, y - FIGHTER_H * sc - 30, 340 * z, FIGHTER_H * sc + 40, 6, PM_RGB(120, 220, 255),
              0.55f + 0.35f * wave(now, 500), 2.4f);
    if (glows(s) || timed_any(s)) glow_light(s, now, x, y, z, sc);      /* PAD-2844: every ability that lasts */
    body(s, what, what == A_IDLE ? now - b.t0 : age, x, y, sc, turn, 1, tint, fighter_d(s), 1.0f);
    /* the move's light: a hit's burst on the rival, the ability's flash and rings */
    if (what == A_HIT && k < 1) {
        float rx = fighter_x(!s), ry = FEET - FIGHTER_H * big(!s) * 0.55f, r = (40 + 160 * k) * z;
        int j;
        for (j = 0; j < 8; j++)
            spark(rx, ry, r * 1.6f, 10, (float)j * 22.5f + k * 40, f->rgb, 0.9f * (1 - k), 3);
        spark(rx, ry, r, r, 45, PM_RGB(255, 255, 255), 0.6f * (1 - k), 3.1f);
        otext("HIT!", rx, ry - 140 * z - 40 * k, 44 * z, PM_ALIGN_CENTER, f->rgb, 1 - k, 3.2f);
    }
    if (what == A_SPECIAL && k < 1) {
        int j;
        spark(SW / 2, SH / 2, SW, SH, 0, f->rgb, 0.45f * (1 - k), 4);
        for (j = 0; j < 3; j++) {
            float r = (80 + 420 * clamp01(k * 1.4f - (float)j * 0.15f)) * z;
            frame(x - r, y - 190 * z - r, r * 2, r * 2, 6, f->rgb, 0.8f * (1 - k), 3);
        }
        if (s_eq(f->kind, "blast") || s_eq(f->kind, "drain") || s_eq(f->kind, "freeze") || s_eq(f->kind, "steal")) {
            float bx = fighter_x(s), ex = fighter_x(!s), len = (ex - bx) * clamp01(k * 2.5f);
            spark(bx + len / 2, FEET - FIGHTER_H * z * 0.6f, len < 0 ? -len : len, 46 * z * (1 - k * 0.5f), 0,
                  s_eq(f->kind, "freeze") ? PM_RGB(150, 220, 255) : f->rgb, 0.9f * (1 - k), 3.3f);
        }
        if (s_eq(f->kind, "heal"))
            rtext("+", x + 60 * z * wave(now, 600), y - (300 + 200 * k) * z, 90 * z, PM_ALIGN_CENTER, PM_RGB(90, 255, 120), 0,
                  1 - k, 3.3f);
    }
    if (b.until_freeze[!s] > now)                       /* the frozen fighter's ice */
        spark(fighter_x(s), FEET - 190 * z, 320 * z, 390 * z, 0, PM_RGB(60, 120, 200), 0.35f, 2.6f);
}

/* round 22 (DoomWalrus666: "choose an image for each ally, as well as a special move image for each ally"): the ally in
 * the fight while it is in - it runs in from its player's side to stand in front of them, does its special move, and
 * goes. With no picture for one of the two it shows the other's place with its portrait */
#define ALLY_ACT_AT 500u
#define ALLY_ACT_MS 1900u
static void draw_ally_in(int s)
{
    int i = b.ally[s], sp, j, art;
    unsigned long now = now_ms(), age;
    struct ally *al;
    float dir = s ? -1.0f : 1.0f, x, y = FEET, k, in, sc = 1, h = 360;
    if (!b.allies || i < 0 || b.phase != P_ROUND || !b.ally_t[s]) return;
    age = now - b.ally_t[s];
    if (age >= ALLY_SHOW_MS) return;
    al = &cfg.al[s][i];
    sp = age >= ALLY_ACT_AT && age < ALLY_ACT_AT + ALLY_ACT_MS;
    k = sp ? (float)(age - ALLY_ACT_AT) / (float)ALLY_ACT_MS : 0;
    in = clamp01((float)age / 400.0f) - clamp01(((float)age - (float)(ALLY_SHOW_MS - 400u)) / 400.0f);
    in = in * (2 - in);
    x = (s ? SW + 260 : -260) + dir * 790 * in;
    y += 6 * wave(now, 900);
    if (sp) {
        sc += 0.22f * arc(k);
        x += ((now / 30u) & 1u ? 8.0f : -8.0f);
        y += ((now / 45u) & 1u ? 4.0f : -4.0f) - 30 * arc(k);
        for (j = 0; j < 6; j++)
            spark(x, y - h * sc / 2, 620, 22, (float)j * 30.0f + (float)(now % 9000u) / 25.0f, al->rgb, 0.55f * (1 - k), 2.42f);
        for (j = 0; j < 2; j++) {
            float r = 80 + 340 * clamp01(k * 1.4f - (float)j * 0.2f);
            frame(x - r, y - h / 2 - r, r * 2, r * 2, 6, al->rgb, 0.8f * (1 - k), 2.45f);
        }
    }
    box(x - 120, FEET - 6, 240, 12, PM_RGB(0, 0, 0), 0.5f, 2.4f);
    art = pic_aa[s][i][sp] ? sp : -1;
    if (art < 0 && sp && pic_aa[s][i][0]) art = 0;
    if (art >= 0) {
        struct anim *an = &cfg.aan[s][i][art];
        struct pm_quad q;
        float fx = 440.0f / (float)an->fw, fy = h / (float)an->fh;
        unsigned no = (unsigned)((sp && art ? age - ALLY_ACT_AT : age) * an->fps / 1000u);
        no = an->loop ? no % an->n : no < an->n ? no : an->n - 1;
        q.pic = pic_aa[s][i][art];
        q.sx = (float)((no % an->cols) * an->fw); q.sy = (float)((no / an->cols) * an->fh);
        q.sw = (float)an->fw; q.sh = (float)an->fh;
        q.x = x; q.y = y; q.ax = 0.5f; q.ay = 1; q.turn = 0; q.alpha = 1; q.tint = 0; q.depth = 2.5f;
        q.blend = PM_GFX_NORMAL;
        q.scale_x = q.scale_y = sc * (fx < fy ? fx : fy);
        pm_gfx_quad(&q);
    } else {
        float ch = 270 * sc, cw = 220 * sc;
        ally_card(s, i, x, y - ch / 2, cw, ch, 1, 2.5f);
        frame(x - cw / 2 - 4, y - ch - 4, cw + 8, ch + 8, 5, al->rgb, 1, 2.52f);
    }
}

static void draw_stage(float dim)
{
    box(0, 0, SW, SH, PM_RGB(10, 10, 24), 1, 0);
    picture_fill(pic_place[b.place], 0, 0, SW, SH, 1, 0.5f);
    if (dim > 0) box(0, 0, SW, SH, PM_RGB(0, 0, 0), dim, 0.6f);
    draw_fighter(0);
    draw_fighter(1);
    draw_ally_in(0);
    draw_ally_in(1);
}

/* round 20 (DoomWalrus666: "HELPER TEXT ... white with a black outline near the Character name and power bar. A
 * colored-in circle of the characters color should appear next to the text ... same approximate size as a letter"):
 * under each player's panel, clear of the ally's chip at the screen's edge */
static int helper_shows(void) { return b.helper && b.phase == P_ROUND && (cfg.helper[0][0] || cfg.helper[1][0]); }
static void draw_helper(int s)
{
    float size, tx = s ? SW - 104 : 104, cx = s ? SW - 88 : 88, cy;
    unsigned pw = 0, ph = 0;
    int k, n = 1;
    char t[HELPER_CAP], ln[WRAP_LINES][96];
    if (!helper_text(s, t, sizeof t)[0]) return;
    size = fit(t, 26, 366, 13);
    if (cfg.back) box(s ? SW - 470 : 74, 125, 396, 44, PM_RGB(0, 0, 0), 0.62f, 5.2f);
    if (size < 20) {                               /* PAD-2257: long with its word: two lines (round 23: 20 px of them) */
        for (size = 20; size > 13 && (n = wrap(t, size, 366, ln, 2)) > 2; size -= 1) ;
        if (n > 2) n = 2;
        for (k = 0; k < n; k++)
            text(ln[k], tx, 125 + 21 * (float)k, size, s ? PM_ALIGN_RIGHT : PM_ALIGN_LEFT, PM_RGB(255, 255, 255), 1, 5.3f);
    } else text(t, tx, 130, size, s ? PM_ALIGN_RIGHT : PM_ALIGN_LEFT, PM_RGB(255, 255, 255), 1, 5.3f);
    if (!pic_dot || !pm_gfx_picture_size(pic_dot, &pw, &ph) || !pw || !ph) return;
    cy = 130 + size * 0.56f;
    for (k = 0; k < 2; k++) {                      /* its black rim, then the player's colour */
        struct pm_quad q;
        q.pic = pic_dot; q.sx = q.sy = 0; q.sw = (float)pw; q.sh = (float)ph;
        q.x = cx; q.y = cy; q.ax = q.ay = 0.5f; q.turn = 0; q.alpha = 1;
        q.scale_x = q.scale_y = (k ? 20.0f : 26.0f) / (float)pw;
        q.tint = k ? ink(fig(s)->rgb) : ink(0);
        q.depth = 5.3f + 0.02f * (float)k; q.blend = PM_GFX_NORMAL;
        pm_gfx_quad(&q);
    }
}

/* round 26: centred words in *rgb* itself, their strokes 4 px heavier, a rim round them that shows on the dark panel
 * and the fight whatever the colour */
static void bold(const char *s, float x, float y, float size, unsigned rgb, float d)
{
    static const float ox[8] = { 1, 0.7071f, 0, -0.7071f, -1, -0.7071f, 0, 0.7071f };
    static const float oy[8] = { 0, 0.7071f, 1, 0.7071f, 0, -0.7071f, -1, -0.7071f };
    unsigned rim = luma(rgb) < 60 ? PM_RGB(255, 255, 255) : 0;
    int k, f = fnt(size);
    if (!font) return;
    for (k = 0; k < 8; k++) pm_gfx_text(f, s, x + ox[k] * 6, y + oy[k] * 6, size, PM_ALIGN_CENTER, ink(rim), 1, d - 0.02f);
    for (k = 0; k < 8; k++) pm_gfx_text(f, s, x + ox[k] * 2, y + oy[k] * 2, size, PM_ALIGN_CENTER, ink(rgb), 1, d - 0.01f);
    pm_gfx_text(f, s, x, y, size, PM_ALIGN_CENTER, ink(rgb), 1, d);
}

/* PAD-2844: what player s has running, over its fighter and everything thrown: the ability's name in its colour and the
 * seconds left under it, red for the last three */
static void draw_timed(int s, float dn)
{
    float y = FEET - FIGHTER_H * big(s) - 104, least = 184 + dn;
    int k;
    if (y < least) y = least;
    for (k = 0; k < TK_N; k++) {
        unsigned long left = timed_left(s, k);
        unsigned sec = (unsigned)((left + 999u) / 1000u);
        char line[12];
        if (!left) continue;
        otext(b.timed[s][k].name, fighter_x(s), y, fit(b.timed[s][k].name, 36, 420, 18), PM_ALIGN_CENTER, b.timed[s][k].rgb, 1, 5.3f);
        pm_snprintf(line, sizeof line, "%u", sec);
        bold(line, fighter_x(s), y + 38, 60, sec <= 3u && blink(250) ? PM_RGB(255, 60, 40) : PM_RGB(255, 255, 255), 5.35f);
        y += 108;
    }
}

static void draw_hud(void)
{
    int s;
    float dn = helper_shows() ? 30 : 0;            /* round 20: the lines under the panels make room for the helper text */
    char line[48];
    unsigned long left = b.phase == P_ROUND && b.round_ms > now_ms() - b.round_t0
                       ? b.round_ms - (now_ms() - b.round_t0) : 0;
    for (s = 0; s < 2; s++) {
        struct fighter *f = fig(s);
        float x = s ? SW - 470 : 10, ix = s ? SW - 80 : 10, nx = s ? SW - 90 : 90;
        int fl = b.flash_until[s] > now_ms();
        box(x, 6, 460, 118, PM_RGB(0, 0, 0), cfg.back ? 0.78f : 0.55f, 5);
        frame(x, 6, 460, 118, 3, f->rgb, 1, 5.1f);
        portrait(s, b.pick[s], ix + 35, 52, 64, 80, 1, 0, 5.2f);
        notext(f->name, nx, 12, nfit(f->name, 30, 364, 14), s ? PM_ALIGN_RIGHT : PM_ALIGN_LEFT, f->rgb, 1, 5.3f);
        bar(s ? SW - 460 : 90, 50, 370, 24, (float)b.health[s] / (float)(b.full ? b.full : 1000),
            fl ? PM_RGB(255, 255, 255) : PM_RGB(60, 220, 90), s, 5.3f);
        if (!b.powers) continue;                   /* PAD-2169: BATTLE ABILITIES Off - no power bar */
        bar(s ? SW - 460 : 90, 82, 250, 16, (float)b.power[s] / (float)power_need(s),
            b.ready[s] && blink(150) ? PM_RGB(255, 255, 255) : f->rgb, s, 5.3f);
        /* round 16 (DoomWalrus666: "special ability name ... gets covered up by the P2 power bar"): its own line
         * under the power bar, inside the panel, made smaller to fit */
        pm_snprintf(line, sizeof line, "%s", f->ability);
        text(line, s ? SW - 90 : 90, 100, fit(line, 20, 370, 20), s ? PM_ALIGN_RIGHT : PM_ALIGN_LEFT,
             b.ready[s] ? PM_RGB(255, 230, 90) : PM_RGB(200, 200, 210), 1, 5.3f);
    }
    box(SW / 2 - 110, 6, 220, 118, PM_RGB(0, 0, 0), 0.65f, 5);
    if (b.phase == P_COMBO) {    /* between rounds: no round clock runs */
        text("COMBO", SW / 2, 44, 48, PM_ALIGN_CENTER, PM_RGB(255, 230, 90), 1, 5.3f);
    } else if (b.phase == P_TIE) {               /* round 26 */
        text("TIE", SW / 2, 44, 48, PM_ALIGN_CENTER, PM_RGB(255, 80, 60), 1, 5.3f);
    } else if (b.phase == P_FINALE) {            /* round 21 */
        text(b.tie_done ? "TIE" : b.ko ? "K.O." : "TIME", SW / 2, 44, 48, PM_ALIGN_CENTER, PM_RGB(255, 80, 60), 1, 5.3f);
    } else if (b.phase == P_RWIN) {              /* PAD-2844: the rounds won so far */
        pm_snprintf(line, sizeof line, "ROUND %d OF %u", b.round + 1, b.nrounds);
        text(line, SW / 2, 12, fit(line, 28, 208, 16), PM_ALIGN_CENTER, PM_RGB(255, 255, 255), 1, 5.3f);
        pm_snprintf(line, sizeof line, "%d - %d", b.wins[0], b.wins[1]);
        text(line, SW / 2, 50, 56, PM_ALIGN_CENTER, PM_RGB(255, 230, 90), 1, 5.3f);
    } else {
        /* PAD-2844: how many there are, so a battle set to fewer on the machine shows it */
        if (b.tourney) pm_snprintf(line, sizeof line, "ROUND %d/%u  %d-%d", b.round + 1, b.nrounds, b.wins[0], b.wins[1]);
        else pm_snprintf(line, sizeof line, "ROUND %d", b.round + 1);
        text(line, SW / 2, 12, fit(line, 28, 208, 16), PM_ALIGN_CENTER, PM_RGB(255, 255, 255), 1, 5.3f);
        pm_snprintf(line, sizeof line, "%lu", (left + 999) / 1000);
        /* round 26 (DoomWalrus666: "the timer numbers bold and flashing red for the last 5 seconds") */
        if (b.phase == P_ROUND && left <= cfg.timer_s * 1000u)
            bold(line, SW / 2, 37, 76, blink(250) ? cfg.timer_rgb : PM_RGB(255, 255, 255), 5.3f);
        else text(line, SW / 2, 44, 64, PM_ALIGN_CENTER, PM_RGB(255, 230, 90), 1, 5.3f);
    }
    if (b.phase == P_ROUND && cfg.r[b.round].swap && b.next_swap > now_ms()       /* round 9: the swap's clock */
        && b.next_swap < b.round_t0 + b.round_ms) {
        pm_snprintf(line, sizeof line, "SWAP IN %lu", (b.next_swap - now_ms() + 999) / 1000);
        plated(line, SW / 2, 188 + dn, b.swap_warn && blink(250) ? 40 : 34, PM_ALIGN_CENTER, 0, 0, 5.3f);
    }
    if (b.note_until > now_ms())
        plated(b.note, SW / 2, 136 + dn, 40, PM_ALIGN_CENTER, b.note_rgb, b.note_rgb != 0, 5.4f);
    for (s = 0; s < 2; s++)
        if (b.until_freeze[!s] > now_ms())
            plated(s ? "RIGHT FLIPPER FROZEN" : "LEFT FLIPPER FROZEN", s ? SW - 240 : 240, 140 + dn, 26,
                   PM_ALIGN_CENTER, 0, 0, 5.4f);
        else if (b.until_mind[!s] > now_ms())      /* round 18 */
            plated(s ? "RIGHT FLIPPER MIND CONTROLLED" : "LEFT FLIPPER MIND CONTROLLED", s ? SW - 240 : 240, 140 + dn, 24,
                   PM_ALIGN_CENTER, 0, 0, 5.4f);
    if (b.phase == P_ROUND) for (s = 0; s < 2; s++) draw_timed(s, dn);
    if (dn > 0) for (s = 0; s < 2; s++) draw_helper(s);
    for (s = 0; s < 2; s++) {                      /* round 18: the ally's chip, a pip for each time it can still come */
        int a = b.ally[s], j;
        float x = s ? SW - 66 : 10;
        if (!b.allies || a < 0) continue;
        ally_card(s, a, x + 28, 162, 52, 60, b.ally_t[s] + ALLY_SHOW_MS > now_ms() && blink(120) ? 1.0f : 0.85f, 5.2f);
        for (j = 0; j < b.ally_left[s]; j++)
            box(x + 4 + (float)j * 18, 196, 12, 8, cfg.al[s][a].rgb, 1, 5.3f);
    }
}

static void draw_ready(void)
{
    static const char *const how[3] = { "ALL", "ROTATE", "RANDOM" };
    struct round *r = &cfg.r[b.round];
    char line[64];
    int k = s_eq(r->lit, "all") ? 0 : s_eq(r->lit, "rotate") ? 1 : 2;
    draw_stage(0.55f);
    draw_hud();
    if (b.tourney) pm_snprintf(line, sizeof line, "ROUND %d OF %u", b.round + 1, b.nrounds);      /* PAD-2844 */
    else pm_snprintf(line, sizeof line, "ROUND %d", b.round + 1);
    text(line, 680, 250, 120, PM_ALIGN_CENTER, PM_RGB(255, 220, 40), 1, D_TITLE);
    if (b.tourney) {                               /* round 18: this round's fighters */
        pm_snprintf(line, sizeof line, "%s  VS  %s", fig(0)->name, fig(1)->name);
        text(line, 680, 366, fit(line, 30, 900, 16), PM_ALIGN_CENTER, PM_RGB(255, 255, 255), 1, 5.0f);
        draw_tally(0, 132, 1, 5.2f);                /* round 22 */
        draw_tally(1, 132, 1, 5.2f);
    }
    {                       /* round 7: the lines sit on a dark band in front of the portraits, none cut off by them */
        int n = (r->g[0].n != 0) + (r->g[1].n != 0) + (r->g[2].n != 0) + (r->swap != 0);
        float h = n ? 510.0f + 44.0f * (float)n - 398.0f : (r->balls >= 2 || r->add_balls) ? 104.0f : 60.0f;
        box(390, 398, 580, h, PM_RGB(6, 6, 14), 0.82f, 4.9f);
    }
    if (k == 0) pm_snprintf(line, sizeof line, "%u SECONDS - EVERY SHOT LIT", r->secs);
    else if (k == 1) pm_snprintf(line, sizeof line, "%u SECONDS - %u LIT, MOVING ON", r->secs, r->count);
    else pm_snprintf(line, sizeof line, "%u SECONDS - %u LIT AT RANDOM", r->secs, r->count);
    text(line, 680, 410, 36, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), 1, 5.0f);
    {                                              /* round 6; round 7: a line for each group */
        int g, y = 510;
        for (g = NBG - 1; g >= 0; g--) {
            if (!r->g[g].n) continue;
            pm_snprintf(line, sizeof line, "%u %uX BONUS SHOT%s EACH (%s)", r->g[g].n, 2u + (unsigned)g,
                         r->g[g].n > 1 ? "S" : "", look_shown[r->g[g].look % LK_N]);
            text(line, 680, (float)y, 30, PM_ALIGN_CENTER, PM_RGB(255, 230, 90), 1, 5.0f);
            y += 44;
        }
        if (r->swap) {                             /* round 9 */
            pm_snprintf(line, sizeof line, "%u %s EVERY %u SECONDS", bits(r->swap),
                         bits(r->swap) > 1 ? "SHOTS SWAP" : "SHOT SWAPS", r->swap_secs);
            text(line, 680, (float)y, 30, PM_ALIGN_CENTER, PM_RGB(120, 220, 255), 1, 5.0f);
        }
    }
    if (r->balls >= 2) {
        pm_snprintf(line, sizeof line, "%u-BALL MULTIBALL", r->balls);
        text(line, 680, 460, 30, PM_ALIGN_CENTER, PM_RGB(255, 160, 60), 1, 5.0f);
    } else if (r->add_balls) {
        pm_snprintf(line, sizeof line, "%u MORE BALLS AT %u SECONDS", r->add_balls, r->add_at);
        text(line, 680, 460, 30, PM_ALIGN_CENTER, PM_RGB(255, 160, 60), 1, 5.0f);
    }
    skip_hint(1);
    (void)how;
}

static void draw_combo(void)
{
    char line[64];
    int k, show = b.combo_stage == C_SHOW, enter = b.combo_stage == C_ENTER;
    float x0, left;
    unsigned long used = now_ms() - b.combo_t0;
    unsigned long lim = (unsigned long)(show ? cfg.combo_show : cfg.combo_secs) * 1000u;
    struct fighter *f = fig(b.who);
    draw_stage(0.7f);
    draw_hud();
    if (b.combo_stage == C_INTRO || b.combo_stage == C_TURN) {     /* round 6 */
        float t = (float)used / 1000.0f, k = clamp01(t / 0.6f);
        unsigned lim_s = b.combo_stage == C_INTRO ? cfg.combo_intro : cfg.combo_pause;
        box(0, 0, SW, SH, PM_RGB(4, 4, 12), 0.75f, 5.5f);
        if (b.combo_stage == C_INTRO) {
            portrait(0, b.pick[0], -200 + k * 520, 420, 320, 390, 1, 0, 6);
            portrait(1, b.pick[1], SW + 200 - k * 520, 420, 320, 390, 1, 0, 6);
            text("COMBO BATTLE", 680, 170, 80, PM_ALIGN_CENTER, PM_RGB(255, 230, 90), k, 6.2f);
            text("GET READY!", 680, 280, 48, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), k, 6.2f);
            otext("PLAYER 1", 320, 630, 36, PM_ALIGN_CENTER, fig(0)->rgb, k, 6.2f);
            otext("PLAYER 2", SW - 320, 630, 36, PM_ALIGN_CENTER, fig(1)->rgb, k, 6.2f);
            text("PLAYER 1 GOES FIRST", 680, 700, 30, PM_ALIGN_CENTER, PM_RGB(220, 220, 230), k, 6.2f);
        } else {
            portrait(b.who, b.pick[b.who], 680, 400, 300, 360, k, 0, 6);
            frame(680 - 156, 400 - 186, 312, 372, 6, f->rgb, k, 6.1f);
            pm_snprintf(line, sizeof line, "PLAYER %d - YOUR TURN", b.who + 1);
            otext(line, 680, 150, 64, PM_ALIGN_CENTER, f->rgb, 1, 6.2f);
            ntext(fig(b.who)->name, 680, 600, 40, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), 1, 6.2f);
        }
        pm_snprintf(line, sizeof line, "%lu", ((unsigned long)lim_s * 1000u > used
                                               ? (unsigned long)lim_s * 1000u - used + 999u : 0u) / 1000u);
        if (b.combo_stage == C_INTRO && used >= (unsigned long)lim_s * 1000u)     /* PAD-2792: the count is out, */
            text("BALLS DRAINING", 680, 400, 40, PM_ALIGN_CENTER, PM_RGB(255, 230, 90), 1, 6.2f);  /* a ball is not */
        else
            text(line, 680, b.combo_stage == C_INTRO ? 400 : 660, 56, PM_ALIGN_CENTER, PM_RGB(255, 230, 90), 1, 6.2f);
        return;
    }
    if (b.combo_stage == C_OVER) {
        int w = b.combo_won[0] > b.combo_won[1] ? 0 : b.combo_won[1] > b.combo_won[0] ? 1 : -1;
        pm_snprintf(line, sizeof line, "COMBOS MADE  %d - %d", b.combo_won[0], b.combo_won[1]);
        text(line, 680, 220, 48, PM_ALIGN_CENTER, PM_RGB(255, 230, 90), 1, 6);
        if (w < 0) text("A TIE", 680, 300, 64, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), 1, 6);
        else {
            pm_snprintf(line, sizeof line, "PLAYER %d WINS THE COMBOS", w + 1);
            otext(line, 680, 300, 56, PM_ALIGN_CENTER, fig(w)->rgb, 1, 6);
            if (b.tourney && b.head[w] > 0) {      /* round 18 */
                pm_snprintf(line, sizeof line, "+%d%% POWER NEXT ROUND", b.head[w]);
                text(line, 680, 380, 56, PM_ALIGN_CENTER, PM_RGB(255, 230, 90), 1, 6);
            } else if (b.combo_healed > 0) {
                char h0[16];
                pm_snprintf(line, sizeof line, "+%s HEALTH", num1(h0, b.combo_healed));
                text(line, 680, 380, 64, PM_ALIGN_CENTER, PM_RGB(90, 255, 120), 1, 6);
            }
        }
        return;
    }
    pm_snprintf(line, sizeof line, "PLAYER %d - COMBO %d OF %u", b.who + 1, b.combo_k + 1, cfg.combo_count);
    otext(line, 680, 170, 44, PM_ALIGN_CENTER, f->rgb, 1, 6);
    if (show || enter)
        text(show ? "WATCH!" : "GO!", 680, 232, 48, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), 1, 6);
    x0 = 680 - (float)b.combo_len * 45;
    for (k = 0; k < b.combo_len; k++) {     /* shown while it shows; then hidden, each button shown as it is made */
        char c[2];
        int done = k < b.combo_pos, seen = show || done || b.combo_stage == C_RESULT;
        c[0] = seen ? b.combo_seq[k] : '?'; c[1] = 0;
        box(x0 + (float)k * 90 + 5, 320, 80, 100, done ? f->rgb : PM_RGB(40, 40, 60), 0.95f, 6);
        frame(x0 + (float)k * 90 + 5, 320, 80, 100, 3, enter && k == b.combo_pos ? PM_RGB(255, 255, 255)
              : PM_RGB(90, 90, 110), 1, 6.1f);
        text(c, x0 + (float)k * 90 + 45, 335, 64, PM_ALIGN_CENTER, seen ? PM_RGB(255, 255, 255)
             : PM_RGB(120, 120, 150), 1, 6.2f);
    }
    if (show || enter) {
        left = lim > used ? (float)(lim - used) / (float)lim : 0;
        bar(380, 460, 600, 20, left, show ? PM_RGB(200, 200, 220) : f->rgb, 0, 6);
    }
    text("L = LEFT FLIPPER    R = RIGHT FLIPPER    A = ACTION", 680, 520, 24, PM_ALIGN_CENTER,
         PM_RGB(180, 180, 200), 1, 6);
    if (b.combo_result)
        text(b.combo_result > 0 ? "COMBO!" : "MISSED", 680, 580, 64, PM_ALIGN_CENTER,
             b.combo_result > 0 ? PM_RGB(80, 255, 120) : PM_RGB(255, 70, 60), 1, 6.3f);
}

/* round 10: the end screens' count to the start menu, and what skips it */
static void draw_count(void)
{
    char line[80];
    unsigned long el = in_phase();
    unsigned long all = b.phase == P_ENDING ? win_ms() : END_MS;
    unsigned left = el >= all ? 0u : (unsigned)((all - el + 999u) / 1000u);
    box(0, SH - 70, SW, 70, PM_RGB(0, 0, 0), 0.55f, 4);
    if (b.ended && !(b.phase == P_ENDING && pm_ball_end_holding())) {   /* round 21: held for the count: it shows */
        text("GAME OVER - BACK TO THE START MENU", 680, SH - 56, 34, PM_ALIGN_CENTER, PM_RGB(255, 220, 40), 1, 5);
        return;
    }
    pm_snprintf(line, sizeof line, "START MENU IN %u  -  PRESS ACTION OR BOTH FLIPPERS", left);
    text(line, 680, SH - 56, 34, PM_ALIGN_CENTER, PM_RGB(255, 220, 40), 1, 5);
}

/* PAD-2078 round 17 (DoomWalrus666: "the opponent to fall through a realistic building and lay in the rubble on fire"):
 * the set's "building" picture (the owner's, else the app's brick block) cut into B_COLS x B_ROWS pieces. The loser
 * hits it at B_HIT s: the pieces burst out from the blow, spin, and come down in a heap with the loser in it (some in
 * front of it), a broken stump left standing; then it burns: flames ("flame", FLAME_FRAMES frames side by side) over
 * the heap and the loser, a glow, smoke ("smoke") and embers rising */
#define B_COLS 5
#define B_ROWS 10
#define B_HIT 2.2f
#define B_FIRE 2.9f
#define FLAME_FRAMES 6
static float hash01(unsigned n)                /* 0..1, the same for the same n */
{
    n = (n ^ 61u) ^ (n >> 16); n *= 9u; n ^= n >> 4; n *= 0x27d4eb2du; n ^= n >> 15;
    return (float)(n & 0xffffu) / 65535.0f;
}
static float root(float v)                     /* the square root, near enough (no maths library in a mode) */
{
    union { float f; unsigned u; } x;
    int k;
    if (v <= 0) return 0;
    x.f = v; x.u = (x.u >> 1) + 0x1fc00000u;   /* a first guess from the exponent */
    for (k = 0; k < 3; k++) x.f = 0.5f * (x.f + v / x.f);
    return x.f;
}
static void cut(int pic, float sx, float sy, float sw, float sh, float x, float y, float sc, float ay, float turn,
                float a, unsigned tint, float d, unsigned blend)
{
    struct pm_quad q;
    q.pic = pic; q.sx = sx; q.sy = sy; q.sw = sw; q.sh = sh;
    q.x = x; q.y = y; q.ax = 0.5f; q.ay = ay; q.scale_x = q.scale_y = sc;
    q.turn = turn; q.alpha = a; q.tint = tint; q.depth = d; q.blend = blend;
    pm_gfx_quad(&q);
}
static float bk = 1.0f;                       /* round 22: the building's size, its rubble's and its fire's */
static float heap_h(float x, float cx)         /* the rubble's height over the ground at x: highest in the middle */
{
    float k = 1.0f - (x > cx ? x - cx : cx - x) / (340.0f * bk);
    return k > 0 ? 170.0f * bk * k * (0.6f + 0.4f * k) : 0;
}
static int stump(int c, int r)                 /* the pieces left standing: the ground floors' sides */
{
    return (r >= B_ROWS - 2 && c != B_COLS / 2) || (r == B_ROWS - 3 && (c == 0 || c == B_COLS - 1));
}
/* the building at bx (its left), its foot on the ground, t s into the ending; the blow at ix, iy */
static void draw_building(float bx, float t, float ix, float iy)
{
    unsigned pw = 0, ph = 0;
    float bw, bh, top, cw, ch, cx;
    int c, r;
    if (!pm_gfx_picture_size(pic_bld, &pw, &ph) || !pw || !ph) return;
    bw = (float)pw * bk; bh = (float)ph * bk; top = FEET - bh; cw = bw / B_COLS; ch = bh / B_ROWS; cx = bx + bw / 2;
    for (r = 0; r < B_ROWS; r++)
        for (c = 0; c < B_COLS; c++) {
            unsigned n = (unsigned)(r * B_COLS + c) * 7u + 3u;
            float hx = bx + ((float)c + 0.5f) * cw, hy = top + ((float)r + 0.5f) * ch;
            float dx = hx - ix, dy = hy - iy, dist = dx * dx + dy * dy, start, u, fx, fy, tl, p, x, y, turn, d = 1.0f;
            unsigned tint = 0;
            int front;
            if (stump(c, r) || t < B_HIT) {
                cut(pic_bld, (float)c * cw / bk, (float)r * ch / bk, cw / bk, ch / bk, hx, hy, bk, 0.5f, 0, 1,
                    t > B_FIRE ? PM_RGB(200, 180, 170) : 0, 1.0f, PM_GFX_NORMAL);
                continue;
            }
            dist = root(dist > 1 ? dist : 1);
            start = B_HIT + dist / (900.0f * bk) + 0.08f * hash01(n);
            u = t - start;
            fx = cx + (hx - cx) * 1.7f + (dx / dist) * 60.0f * bk + (hash01(n + 1) - 0.5f) * 120.0f * bk;
            fx = clampf(fx, cx - 330 * bk, cx + 330 * bk);
            fy = FEET - 18 * bk - heap_h(fx, cx) * (0.2f + 0.6f * (1.0f - (float)r / B_ROWS) + 0.2f * hash01(n + 2));
            tl = 0.35f + root(fy - hy > 0 ? (fy - hy) * 2 / (1600.0f * bk) : 0);
            p = clamp01(u / tl);
            x = hx + (fx - hx) * (1 - (1 - p) * (1 - p));
            y = hy + (fy - hy) * p * p - 80.0f * bk * hash01(n + 3) * arc(p) * 0.5f;
            turn = (hash01(n + 4) - 0.5f) * 220.0f * p;
            front = hash01(n + 5) < 0.35f && (fx > cx ? fx - cx : cx - fx) < 140 * bk;
            if (p >= 1) { d = front ? 1.3f : 1.0f + 0.01f * hash01(n + 6); tint = PM_RGB(170, 150, 140); }
            else d = 1.32f;                         /* in the air: over the loser */
            cut(pic_bld, (float)c * cw / bk, (float)r * ch / bk, cw / bk, ch / bk, x, y, bk, 0.5f, turn, 1, tint, d, PM_GFX_NORMAL);
        }
}
/* the dust of the blow, then the fire over the heap (and on the loser at lx, ly), its smoke and embers */
static void draw_fire(float cx, float t, float ix, float iy, float lx, float ly)
{
    unsigned long now = now_ms();
    unsigned fw = 0, fh = 0, sw = 0, sh = 0;
    float g = clamp01((t - B_FIRE) / 1.0f);
    int i;
    if (pic_smoke && pm_gfx_picture_size(pic_smoke, &sw, &sh) && sw && sh && t > B_HIT) {
        float p = clamp01((t - B_HIT) / 1.8f);  /* the dust of the blow, spreading and settling */
        for (i = 0; i < 10; i++) {
            float ang = (float)i * 36.0f, ox = wave((unsigned long)(ang * 10) + 900, 3600), oy = wave((unsigned long)(ang * 10), 3600);
            cut(pic_smoke, 0, 0, (float)sw, (float)sh, ix + ox * 220 * bk * p, iy + (oy * 120 * p + 140 * p * p) * bk,
                (1.2f + 2.0f * p) * bk, 0.5f, ang, 0.55f * (1 - p), PM_RGB(170, 150, 125), 1.4f, PM_GFX_NORMAL);
        }
        if (t > B_HIT + 0.4f) {                 /* the ground dust as the heap lands */
            float q = clamp01((t - B_HIT - 0.4f) / 2.0f);
            for (i = 0; i < 6; i++)
                cut(pic_smoke, 0, 0, (float)sw, (float)sh, cx + ((float)i - 2.5f) * 90 * bk * (1 + q), FEET - (30 + 20 * q) * bk,
                    (1.5f + 1.5f * q) * bk, 0.5f, (float)i * 50, 0.5f * (1 - q), PM_RGB(150, 135, 115), 1.41f, PM_GFX_NORMAL);
        }
    }
    if (g <= 0) return;
    if (pic_smoke && sw && sh) {                /* the fire's glow on the heap and behind it */
        float fl = 0.85f + 0.15f * wave(now, 470);
        cut(pic_smoke, 0, 0, (float)sw, (float)sh, cx, FEET - 90 * bk, 6.0f * bk, 0.5f, 0, 0.55f * g * fl, PM_RGB(255, 110, 30),
            0.95f, PM_GFX_ADD);
        cut(pic_smoke, 0, 0, (float)sw, (float)sh, cx, FEET - 110 * bk, 4.0f * bk, 0.5f, 90, 0.25f * g * fl, PM_RGB(255, 150, 60),
            1.45f, PM_GFX_ADD);
        for (i = 0; i < 8; i++) {    /* smoke: puffs rising, growing and thinning, one after another */
            unsigned per = 3200u, at = (unsigned)((now + (unsigned long)i * 400u) % per);
            float a = (float)at / (float)per, fade = a < 0.15f ? a / 0.15f : 1 - (a - 0.15f) / 0.85f;
            cut(pic_smoke, 0, 0, (float)sw, (float)sh, cx + (((float)i - 3.5f) * 40 + 70 * a * wave(at + (unsigned)i * 300u, 3200)) * bk,
                FEET - (150 + 400 * a) * bk, (0.9f + 2.6f * a) * bk, 0.5f, (float)i * 45 + 60 * a, 0.6f * g * fade, PM_RGB(55, 50, 50),
                1.5f, PM_GFX_NORMAL);
        }
    }
    if (pic_flame && pm_gfx_picture_size(pic_flame, &fw, &fh) && fw && fh) {
        float w1 = (float)fw / FLAME_FRAMES;
        for (i = 0; i < 12; i++) {   /* 9 over the heap, 3 on the loser */
            int on = i >= 9;
            unsigned fr = (unsigned)((now / 70u + (unsigned)i * 2u) % FLAME_FRAMES);
            float x = on ? lx + ((float)i - 10) * 55 * bk : cx + (((float)i - 4) * 58 + (hash01((unsigned)i + 90) - 0.5f) * 24) * bk;
            float y = on ? ly + 10 * bk : FEET - 8 - heap_h(x, cx) * 0.85f;
            float sc = bk * g * (on ? 0.75f : 0.7f + 0.6f * hash01((unsigned)i + 40)) * (1 + 0.1f * wave(now + (unsigned long)i * 137u, 380));
            float d = on ? 1.25f : 1.35f;
            if (i < 9 && (i == 0 || i == 8)) sc *= 0.6f;
            cut(pic_flame, (float)fr * w1, 0, w1, (float)fh, x, y, sc, 0.93f, 0, 0.95f, 0, d, PM_GFX_NORMAL);
            cut(pic_flame, (float)fr * w1, 0, w1, (float)fh, x, y + 6, sc * 1.35f, 0.93f, 0, 0.35f, 0, d + 0.01f, PM_GFX_ADD);
        }
    }
    for (i = 0; i < 12; i++) {       /* embers */
        unsigned per = 1800u + 150u * (unsigned)(i % 4), at = (unsigned)((now + (unsigned long)i * 233u) % per);
        float a = (float)at / (float)per;
        spark(cx + (((float)i - 5.5f) * 45 + 40 * wave(at + (unsigned)i * 500u, 1400)) * bk, FEET - (120 + 380 * a) * bk, 5, 5,
              45, PM_RGB(255, 170, 60), g * (1 - a), 1.55f);
    }
}

/* round 21: the last hit landed or the time ran out - the fight stands still while the balls drain, then the winner */
static void draw_finale(void)
{
    char line[48];
    float k = clamp01((float)in_phase() / 250.0f);
    draw_stage(b.fin_t0 ? 0.55f : 0.25f);
    draw_hud();
    if (!b.fin_t0) {
        text(b.ko ? "K.O.!" : "TIME'S UP!", SW / 2, 230, 130 + 70 * (1 - k), PM_ALIGN_CENTER, PM_RGB(255, 60, 40), k, 6);
        return;
    }
    if (b.winner < 0) { text("A DRAW!", SW / 2, 170, 90, PM_ALIGN_CENTER, PM_RGB(255, 220, 40), 1, 6); return; }
    if (b.tourney) pm_snprintf(line, sizeof line, "PLAYER %d WINS!", b.winner + 1);   /* its last fighter may have lost */
    else pm_snprintf(line, sizeof line, "%s WINS!", fig(b.winner)->name);
    otext(line, SW / 2, 150, fit(line, 80, 1200, 30), PM_ALIGN_CENTER, fig(b.winner)->rgb, 1, 6);
}

/* PAD-2844: a tournament round's winner: its name, the health each had left, and the winner glowing (draw_fighter) */
static void draw_rwin(void)
{
    int w = b.round_won;
    float k = clamp01((float)(b.rw_t0 ? now_ms() - b.rw_t0 : in_phase()) / 250.0f);
    char line[48], h[16];
    draw_stage(b.rw_t0 ? 0.45f : 0.25f);
    draw_hud();
    if (!b.rw_t0) {
        text(b.health[0] <= 0 || b.health[1] <= 0 ? "K.O.!" : "TIME'S UP!", SW / 2, 230, 130 + 70 * (1 - k), PM_ALIGN_CENTER,
             PM_RGB(255, 60, 40), k, 6);
        return;
    }
    if (w < 0) {
        pm_snprintf(line, sizeof line, "ROUND %d IS A DRAW", b.round + 1);
        text(line, SW / 2, 150, 80, PM_ALIGN_CENTER, PM_RGB(255, 220, 40), k, 6);
    } else {
        pm_snprintf(line, sizeof line, "%s WINS!", fig(w)->name);
        otext(line, SW / 2, 150, fit(line, 88, 1200, 30), PM_ALIGN_CENTER, fig(w)->rgb, k, 6);
    }
    otext(num1(h, b.health[0]), SW / 2 - 44, 254, 92, PM_ALIGN_RIGHT, fig(0)->rgb, k, 6);
    text("-", SW / 2, 254, 92, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), k, 6);
    otext(num1(h, b.health[1]), SW / 2 + 44, 254, 92, PM_ALIGN_LEFT, fig(1)->rgb, k, 6);
    if (w >= 0 && b.health[0] == b.health[1])      /* level: the round went to more hits */
        pm_snprintf(line, sizeof line, "MORE HITS  %d - %d", b.hits[0] - b.hits0[0], b.hits[1] - b.hits0[1]);
    else pm_snprintf(line, sizeof line, "HEALTH LEFT");
    text(line, SW / 2, 358, 32, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), k, 6);
}

/* round 26 (DoomWalrus666: "the losing characters stacked in a group and all pushed into 1 large building at the same
 * time ... the winning characters closer together, even slightly stacked, and bigger"): the tournament's victory, t s
 * into the push. Every winner strikes at once, the losers fly as one group through one tall building and lie stacked in
 * its fire; then (round 22) the winners grow, close together, and each does its special move in front of the others */
#define T_BLD 1.2f                           /* the one building's size there */
static void draw_ending_tour(float t, unsigned bph)
{
    int w = b.winner, l = !w, n, j;
    float dir = w ? -1.0f : 1.0f, g = clamp01((t - T_GROW) / 0.7f), k = clamp01((t - 1.0f) / 1.5f);
    unsigned long now = now_ms();
    char line[48];
    int N = (int)b.nrounds;
    float half = (float)(N - 1) / 2, cx = SW / 2 + dir * 430, iy, rest;
    float lose = N <= 3 ? 0.42f : N <= 5 ? 0.36f : 0.30f;              /* the losers' size, the winners' before and after */
    float small = N <= 3 ? 0.46f : N <= 5 ? 0.40f : 0.34f, large = N <= 3 ? 0.78f : N <= 5 ? 0.66f : 0.56f;
    float ls = N > 1 ? 300.0f / (float)(N - 1) : 0, ws = N > 1 ? 420.0f / (float)(N - 1) : 0, wl = N > 1 ? 760.0f / (float)(N - 1) : 0;
    if (ls > 80) ls = 80;                          /* a step from one to the next: the losers', the winners' */
    if (ws > 90) ws = 90;
    if (wl > 150) wl = 150;
    g = g * g * (3 - 2 * g);
    bk = T_BLD;
    if ((float)bph * bk > FEET - 20) bk = (FEET - 20) / (float)bph;
    iy = FEET - (float)bph * bk * 0.55f;
    rest = FEET - 85 * bk;
    draw_building(cx - 130.0f * bk, t, cx, iy);
    for (n = 0; n < N; n++) {                      /* the losers, as one; the odd ones behind and a little higher */
        float at = (float)n - half, sc, x0 = SW / 2 + dir * 70 + at * ls, y0, x, y, up = (n & 1) ? 34.0f : 0;
        float x1 = cx + at * (N > 1 ? 330.0f / (float)N : 0), low = rest - (float)((n * 2) % 3) * 26.0f * bk;
        as_fighter(l, n);
        sc = big(l) * lose;
        y0 = FEET - FIGHTER_H * sc / 2 - up;
        x = x0 + (x1 - x0) * k;
        y = y0 + (iy - up - y0) * k - 150 * arc(k * 0.9f);
        if (t > 2.5f) {                            /* through the floors, down into the heap */
            y += 0.5f * 1800 * (t - 2.5f) * (t - 2.5f);
            if (y > low) y = low;
        }
        if (k <= 0) y += 5 * wave(now + (unsigned long)n * 400u, 1300);
        body(l, k > 0 && k < 1 ? A_HURT : A_IDLE, 0, x, y, sc, k * dir * (78.0f + 24.0f * hash01((unsigned)n + 11)), 1,
             k > 0 && k < 1 ? PM_RGB(255, 120, 110) : t > B_FIRE ? PM_RGB(190, 160, 150) : 0,
             (t > 2.4f ? 1.2f : (n & 1) ? 1.8f : 2.0f) + 0.004f * (float)n, 0.5f);
        as_was(l);
    }
    draw_fire(cx, t, cx, iy, cx, rest);
    bk = 1.0f;
    if (k > 0 && k < 1) {                          /* the blow that takes them all */
        float x = SW / 2 + dir * 70 + (cx - SW / 2 - dir * 70) * k, y = iy + 120 * (1 - k);
        spark(x, y, 420 + 300 * k, 420 + 300 * k, 45, PM_RGB(255, 255, 255), 0.6f * (1 - k), 2.5f);
        for (j = 0; j < 6; j++)
            spark(x, y, 700 + 300 * k, 16, (float)j * 30 + k * 50, PM_RGB(255, 210, 90), 0.8f * (1 - k), 2.5f);
    }
    for (n = 0; n < N; n++) {                      /* the winners */
        float at = (float)n - half, ta = t - 1.0f, ts = t - T_GROW - 0.5f - T_NEXT * (float)n;
        float x0 = SW / 2 - dir * 350 + at * ws, x1 = SW / 2 - dir * 170 + at * wl, x = x0 + (x1 - x0) * g;
        float y = FEET + 6 * wave(now + (unsigned long)n * 430u, 1300), z, sc, ka, d;
        int what = A_IDLE;
        unsigned long age = now - b.t0, len;
        as_fighter(w, n);
        z = big(w);
        sc = z * (small + (large - small) * g);
        d = 2.2f + 0.02f * (float)n;
        if (n & 1) { y -= 34 + ((N > 3 ? 130 : 60) - 34) * g; d = 2.0f + 0.02f * (float)n; }   /* the row behind */
        if (ta > 0 && ta < 0.7f) {                 /* the blow, all of them */
            what = A_HIT; age = (unsigned long)(ta * 1000.0f);
            x += dir * 230 * arc(ta / 0.7f); y -= 30 * arc(ta / 0.7f);
            d += 0.2f;
        } else if (ts > 0) {
            len = act_len(w, A_SPECIAL);
            age = (unsigned long)(ts * 100000.0f / (float)(cfg.win_speed ? cfg.win_speed : 100u));
            if (age < len) {                       /* its special move, in front of the others */
                what = A_SPECIAL;
                ka = (float)age / (float)len;
                sc += 0.10f * z * arc(ka); y += (FEET + 4 - y) * arc(ka) - 20 * arc(ka);
                x += special_shake(w, now, z * 0.7f, 0); y += special_shake(w, now, z * 0.7f, 1);
                d = 2.6f + 0.02f * (float)n;
                spark(SW / 2, SH / 2, SW, SH, 0, fig(w)->rgb, 0.16f * (1 - ka), 1.8f);
                for (j = 0; j < 3; j++) {
                    float r = (80 + 420 * clamp01(ka * 1.4f - (float)j * 0.15f)) * z * 0.7f;
                    frame(x - r, y - FIGHTER_H * sc / 2 - r, r * 2, r * 2, 6, fig(w)->rgb, 0.8f * (1 - ka), 2.58f);
                }
            } else age = now - b.t0;
        }
        if (g > 0 && 132 * sc < SW / 2) x = x < 132 * sc ? 132 * sc : x > SW - 132 * sc ? SW - 132 * sc : x;  /* on screen, however big */
        if (g > 0) spark(x, y - FIGHTER_H * sc / 2, 330 * sc, FIGHTER_H * sc + 40, 0, fig(w)->rgb,
                         g * (0.2f + 0.1f * wave(now, 500)) * (N > 5 ? 0.5f : 1.0f), 1.95f);
        box(x - 120 * sc, FEET - 5, 240 * sc, 12, PM_RGB(0, 0, 0), N > 5 ? 0.25f : 0.5f, 1.5f);
        body(w, what, age, x, y, sc, 0, 1, 0, d, 1.0f);
        as_was(w);
    }
    pm_snprintf(line, sizeof line, "PLAYER %d WINS THE TOURNAMENT", w + 1);
    otext(line, SW / 2, 26, fit(line, 60, N > 3 ? 640 : 800, 30), PM_ALIGN_CENTER, fig(w)->rgb, clamp01(t - 1.0f), D_TITLE);
    if (b.wins[0] != b.wins[1]) {
        pm_snprintf(line, sizeof line, "%d ROUND%s TO %d", b.wins[w], b.wins[w] == 1 ? "" : "S", b.wins[l]);
        text(line, SW / 2, 100, 40, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), clamp01(t - 1.0f), D_TITLE);
    } else text(b.tie_done ? "ROUNDS LEVEL - WON IN THE TIEBREAKER" : "ROUNDS LEVEL - MORE HEALTH LEFT WINS", SW / 2, 104, 30, PM_ALIGN_CENTER, PM_RGB(255, 255, 255),
                clamp01(t - 1.0f), D_TITLE);
    draw_tally(0, 14, 1, D_TITLE);
    draw_tally(1, 14, 1, D_TITLE);
    draw_count();
}

/* round 26 (DoomWalrus666: the tiebreaker): the last round's two over a ruined city, each with the victory building
 * behind; the words over them are pictures of the set (any font, and ATTACK's fire), ATTACK's ATT_FRAMES one under
 * the other */
#define ATT_FRAMES 4
static void tie_text(int i, float y, float z, float a)
{
    unsigned pw = 0, ph = 0;
    int fr = 0, nf = i == TT_ATTACK ? ATT_FRAMES : 1;
    if (a <= 0) return;
    if (!pic_tie[i] || !pm_gfx_picture_size(pic_tie[i], &pw, &ph) || !pw || !ph) {
        float size = fit(cfg.tie_say[i], i == TT_HOW ? 34 : i == TT_ATTACK ? 170 : 80, 1240, 16) * z;
        text(cfg.tie_say[i], SW / 2, y - size / 2, size, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), a, D_TITLE + 1);
        return;
    }
    if (nf > 1) fr = (int)((now_ms() / 80u) % (unsigned)nf);
    ph /= (unsigned)nf;
    if (i == TT_HOW) box(SW / 2 - (float)pw / 2 - 26, y - (float)ph / 2 - 14, (float)pw + 52, (float)ph + 28, PM_RGB(0, 0, 0),
                         0.66f * a, D_TITLE + 0.9f);
    cut(pic_tie[i], 0, (float)fr * (float)ph, (float)pw, (float)ph, SW / 2, y, z, 0.5f, 0, a, 0, D_TITLE + 1, PM_GFX_NORMAL);
}
static void tie_fighter(int s, int lit)
{
    unsigned long now = now_ms();
    /* PAD-2844 (DoomWalrus666: "the same size as in the standard gameplay"): and where they stand there */
    float dir = s ? -1.0f : 1.0f, z = big(s), sc = z, x = fighter_x(s), y = FEET;
    int out = b.tie_stage == TI_RESULT && !b.tie_again && b.tie_win != s;
    y += 6 * wave(now + (unsigned long)s * 650u, 1300);
    if (lit) {                                     /* they shake and glow, and harder at ATTACK */
        float amp = b.tie_stage == TI_ATTACK ? 1.5f : 1.0f;
        x += ((now / 30u) & 1u ? 8.0f : -8.0f) * z * amp;
        y += ((now / 45u) & 1u ? 4.0f : -4.0f) * z * amp;
        sc += 0.04f * z * wave(now + (unsigned long)s * 170u, 500);
        glow_light(s, now + (unsigned long)s * 170u, x, y, z, sc);
    }
    box(fighter_x(s) - 120 * z, FEET - 6, 240 * z, 14, PM_RGB(0, 0, 0), 0.5f, 1.5f);
    if (b.tie_stage == TI_RESULT && b.tie_win == s) x += dir * 60 * clamp01((float)(now - b.tie_t0) / 200.0f);
    body(s, A_IDLE, now - b.t0, x, y, sc, 0, 1, out ? PM_RGB(95, 95, 110) : 0, fighter_d(s), 1.0f);
}
static void draw_tie(void)
{
    unsigned long el = now_ms() - b.tie_t0;
    float in = clamp01((float)el / 250.0f), z = 1.0f + 0.6f * (1 - in);
    char line[48];
    int s, st = b.tie_stage;
    unsigned bpw = 0, bph = 0;
    if (st == TI_UP) {                             /* the balls drain behind it */
        int first = el < TIE_FIRST_MS;
        float k = clamp01((float)(first ? el : el - TIE_FIRST_MS) / 250.0f);
        draw_stage(0.35f);
        draw_hud();
        text(!first ? "IT'S A TIE!" : b.health[0] <= 0 || b.health[1] <= 0 ? "K.O.!" : "TIME'S UP!", SW / 2, 230,
             130 + 70 * (1 - k), PM_ALIGN_CENTER, PM_RGB(255, 60, 40), k, 6);
        if (!first) {
            char h0[16], h1[16];
            if (b.tourney) pm_snprintf(line, sizeof line, "ROUNDS WON  %d  -  %d", b.wins[0], b.wins[1]);
            else pm_snprintf(line, sizeof line, "HEALTH LEFT  %s  -  %s", num1(h0, b.health[0]), num1(h1, b.health[1]));
            text(line, SW / 2, 390, 40, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), k, 6);
        }
        return;
    }
    box(0, 0, SW, SH, PM_RGB(10, 6, 10), 1, 0);
    picture_fill(pic_tiebg ? pic_tiebg : pic_place[b.place], 0, 0, SW, SH, 1, 0.5f);
    if (pic_bld && pm_gfx_picture_size(pic_bld, &bpw, &bph) && bpw && bph) {
        bk = 1.12f;
        if ((float)bph * bk > FEET - 20) bk = (FEET - 20) / (float)bph;
        for (s = 0; s < 2; s++) draw_building((s ? SW - 180 : 180) - (float)bpw * bk / 2, 0, 0, 0);
        bk = 1.0f;
    }
    for (s = 0; s < 2; s++) tie_fighter(s, st == TI_COUNT || st == TI_ATTACK || (st == TI_RESULT && !b.tie_again && b.tie_win == s));
    if (st == TI_TITLE) tie_text(TT_TITLE, 190, 1.0f + 0.05f * clamp01((float)el / 4000.0f), in);
    else if (st == TI_HOW) tie_text(TT_HOW, 190, 1, in);
    else if (st == TI_READY) tie_text(TT_READY, 240, z, in);
    else if (st == TI_ATTACK) tie_text(TT_ATTACK, 280, (1.0f + 0.5f * (1 - in)) * (1.0f + 0.04f * wave(now_ms(), 420)), 1);
    else if (st == TI_RESULT) {
        if (b.tie_again) {
            text("TOO CLOSE!", SW / 2, 170, 120, PM_ALIGN_CENTER, PM_RGB(255, 220, 40), in, 6);
            text("BOTH AT ONCE - ONCE MORE", SW / 2, 310, 40, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), in, 6);
        } else if (b.tie_early >= 0) {
            text("TOO SOON!", SW / 2, 170, 120, PM_ALIGN_CENTER, PM_RGB(255, 220, 40), in, 6);
            pm_snprintf(line, sizeof line, "PLAYER %d PRESSED BEFORE ATTACK", b.tie_early + 1);
            text(line, SW / 2, 310, 40, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), in, 6);
        } else {
            pm_snprintf(line, sizeof line, "PLAYER %d FIRST!", b.tie_win + 1);
            otext(line, SW / 2, 170, 110, PM_ALIGN_CENTER, fig(b.tie_win)->rgb, in, 6);
            pm_snprintf(line, sizeof line, "%lu.%03lu SECONDS", b.tie_ms / 1000u, b.tie_ms % 1000u);
            text(line, SW / 2, 310, 40, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), in, 6);
        }
    }
}

static void draw_ending(void)
{
    float t = (float)push_ms() / 1000.0f, k = clamp01((t - 1.0f) / 1.5f);
    int w = b.winner < 0 ? 0 : b.winner, l = !w, i, j;
    char line[48];
    float bx = w ? 200 : SW - 420;                 /* the building, on the loser's side */
    unsigned bpw = 0, bph = 0;
    int real = pic_bld && pm_gfx_picture_size(pic_bld, &bpw, &bph) && bpw && bph;   /* round 17 */
    float bs = !real ? 1 : (float)bph * 1.12f > FEET - 20 ? (FEET - 20) / (float)bph : 1.12f;   /* round 26: 12 % bigger */
    float cx = real ? (w ? 170 + (float)bpw * bs / 2 : SW - 170 - (float)bpw * bs / 2) : bx + 110;
    float ix = cx, iy = real ? FEET - (float)bph * bs * 0.55f : 470;
    int tour = b.tourney && b.winner >= 0 && real;       /* PAD-2844: won in the tiebreaker, the same victory */
    if (!b.bld_said) {                             /* PAD-2222: which building the ending shows */
        b.bld_said = 1;
        if (b.winner < 0) pm_log("battle: the ending - a draw, no building");
        else if (real) pm_log("battle: the ending - the building picture (%ux%u)%s%s", bpw, bph,
                              pic_flame ? ", its fire" : "", pic_smoke ? ", its smoke" : "");
        else pm_log("battle: the ending - no building picture in the set (%d), the plain one", set_h);
        if (tour) pm_log("battle: the ending - one building, all %u losers through it at once", b.nrounds);
    }
    box(0, 0, SW, SH, PM_RGB(6, 6, 14), 1, 0);
    picture_fill(pic_place[b.place], 0, 0, SW, SH, 0.4f, 0.5f);
    if (tour) { draw_ending_tour(t, bph); return; }
    bk = bs;                                       /* the building, its heap and its fire; 1 again below */
    if (real) draw_building(cx - (float)bpw * bs / 2, t, ix, iy);
    else for (i = 0; i < 9; i++)                   /* the building: floors of windows, falling apart once hit */
        for (j = 0; j < 4; j++) {
            float fall = t > 2.2f ? (t - 2.2f) * (t - 2.2f) * (float)(60 + 25 * ((i * 7 + j * 3) % 5)) : 0;
            float drift = t > 2.2f ? clampf((t - 2.2f) * (float)(((i + j) % 3) - 1) * 70, -140, 140) : 0;
            float y = 200 + (float)i * 60 + fall, rest = 660 - (float)(8 - i) * 14 - (float)((i * 5 + j) % 3) * 8;
            if (y > rest) y = rest;                /* the floors come to rest in a heap of rubble */
            box(bx + (float)j * 55 + drift, y, 50, 54, PM_RGB(70, 70, 90), 1, 1);
            box(bx + (float)j * 55 + 14 + drift, y + 14, 22, 24,
                (i + j) % 3 ? PM_RGB(255, 220, 120) : PM_RGB(40, 40, 50), 1, 1.1f);
        }
    if (b.winner >= 0) {
        unsigned long now = now_ms(), age = now - b.act_t0[w];
        int what = b.act[w];
        float dir = w ? -1.0f : 1.0f, wx = SW / 2 - dir * 270, wy = FEET, z = big(w), sc = z, ka;
        float lx0 = SW / 2 + dir * 130, lx = lx0 + (cx - lx0) * k;
        float ly = 470 - 220 * arc(k * 0.9f) + 150 * k * k, rest = FEET - 85 * bs;
        if (real && t > 2.5f) {                    /* round 17: through the floors, down into the heap */
            ly += 0.5f * 1800 * (t - 2.5f) * (t - 2.5f);
            if (ly > rest) ly = rest;
        }
        if (what != A_IDLE && age >= b.act_ms[w]) b.act[w] = what = A_IDLE;
        ka = what == A_IDLE ? 0 : (float)age / (float)(b.act_ms[w] ? b.act_ms[w] : 1);
        wy += 8 * wave(now, 1300);
        if (what == A_HIT) { wx += dir * 150 * arc(ka); wy -= 30 * arc(ka); }
        else if (what == A_SPECIAL) { sc += 0.08f * z * arc(ka); wy -= 50 * arc(ka); wx += special_shake(w, now, z, 0);
                                      wy += special_shake(w, now, z, 1); }
        /* the loser's fighter: knocked through the building, left lying in it */
        if (real)                                  /* round 17: lying in the rubble, scorched, on fire */
            body(l, A_IDLE, 0, lx, ly, 0.85f * big(l), k * dir * 90.0f, 1,
                 k > 0 && k < 1 ? PM_RGB(255, 120, 110) : t > B_FIRE ? PM_RGB(190, 160, 150) : 0, t > 2.4f ? 1.2f : 2, 0.5f);
        else
            body(l, A_IDLE, 0, lx, ly, 0.85f * big(l), k * dir * 90.0f, 1.0f - 0.45f * clamp01((t - 2.6f) / 1.0f),
                 k > 0 && k < 1 ? PM_RGB(255, 120, 110) : 0, t > 2.4f ? 1.2f : 2, 0.5f);
        if (real) draw_fire(cx, t, ix, iy, lx, ly);
        bk = 1.0f;
        if (k > 0 && k < 1)
            spark(lx, ly, (200 + 200 * k) * z, (200 + 200 * k) * z, 45, fig(w)->rgb, 0.7f * (1 - k), 2.5f);
        /* the winner's: the blow, then its special move */
        box(wx - 120 * z, FEET - 6, 240 * z, 14, PM_RGB(0, 0, 0), 0.5f, 1.5f);
        body(w, what, what == A_IDLE ? now - b.t0 : age, wx, wy, sc, 0, 1, 0, 2.2f, 1.0f);
        pm_snprintf(line, sizeof line, "%s WINS!", fig(w)->name);
        otext(line, 680, 40, fit(line, 72, 1240, 30), PM_ALIGN_CENTER, fig(w)->rgb, clamp01(t - 2.0f), D_TITLE);
        if (b.tourney) pm_snprintf(line, sizeof line, "PLAYER %d WINS THE TOURNAMENT", w + 1);   /* round 18 */
        else pm_snprintf(line, sizeof line, "PLAYER %d", w + 1);
        text(line, 680, 130, 36, PM_ALIGN_CENTER, PM_RGB(255, 255, 255), clamp01(t - 2.0f), D_TITLE);
    } else {
        bk = 1.0f;
        draw_fighter(0);
        draw_fighter(1);
        text("A DRAW!", 680, 60, 80, PM_ALIGN_CENTER, PM_RGB(255, 220, 40), 1, D_TITLE);
    }
    if (b.tourney) pm_snprintf(line, sizeof line, "ROUNDS WON  %d  -  %d", b.wins[0], b.wins[1]);
    else {                                         /* PAD-2702: said, not bare */
        char h0[16], h1[16];
        pm_snprintf(line, sizeof line, "HEALTH LEFT  %s  -  %s", num1(h0, b.health[0]), num1(h1, b.health[1]));
    }
    /* up here: at the bottom it ran into the fighter's ability and the fire */
    if (b.tie_done) {                              /* round 26 */
        char u[64];
        pm_snprintf(u, sizeof u, "TIEBREAKER  -  %s", line);
        text(u, 680, 180, 36, PM_ALIGN_CENTER, PM_RGB(230, 230, 230), 1, D_TITLE);
    } else text(line, 680, 180, 36, PM_ALIGN_CENTER, PM_RGB(230, 230, 230), 1, D_TITLE);
    draw_count();
}

static void draw(void)
{
    if (!pm_gfx_begin()) return;
    rim_left = RIM_QUADS;
    switch (b.phase) {
    case P_LOAD:   picture_fill(pic_load, 0, 0, SW, SH, 1, 0.5f); break;     /* PAD-2200 */
    case P_SELECT: draw_select(); break;
    case P_ALLY:   draw_ally(); break;        /* round 18 */
    case P_PLACE:  draw_place(); break;
    case P_CLIPS:  break;                 /* the clip, or the cover between */
    case P_INTRO:  draw_intro(); break;
    case P_READY:  draw_ready(); break;
    case P_ROUND:  draw_stage(0); draw_hud(); break;
    case P_COMBO:  draw_combo(); break;
    case P_TIE:    draw_tie(); break;         /* round 26 */
    case P_FINALE: draw_finale(); break;      /* round 21 */
    case P_RWIN:   draw_rwin(); break;        /* PAD-2844 */
    case P_ENDING: draw_ending(); break;
    case P_QUIT:
        box(0, 0, SW, SH, PM_RGB(6, 6, 14), 1, 0);
        text("BATTLE OVER", 680, 280, 96, PM_ALIGN_CENTER, PM_RGB(255, 220, 40), 1, 2);
        text("NO FLIPPER PRESSED", 680, 410, 40, PM_ALIGN_CENTER, PM_RGB(230, 230, 230), 1, 2);
        draw_count();
        break;
    default: break;
    }
    pm_gfx_end();
}

/* ---- the steps ----------------------------------------------------------------------------------------------- */
static void begin_fight(void)
{
    int s, i;
    char nm[32];
    if (!pm_begin()) {
        pm_log("battle: another mode is running - the pick is lost");
        b.phase = P_IDLE;              /* PAD-2222: not asked again every tick */
        return;
    }
    running = 1;
    pm_own_game(1);
    pm_no_new_players(1);   /* PAD-2200: a Start in the battle added player 2, whose turn began it again */
    b.sg = 0;
    hold(1);
    set_h = pm_gfx_load(cfg.gfx);
    font = set_h ? pm_gfx_font(set_h, "") : 0;
    font_t = set_h ? pm_gfx_font(set_h, "title") : 0;      /* round 15: a set from before has one font: all use it */
    font_n = set_h ? pm_gfx_font(set_h, "name") : 0;
    font_x = set_h ? pm_gfx_font(set_h, "text") : 0;
    if (!font_t) font_t = font;
    if (!font_n) font_n = font;
    if (!font_x) font_x = font;
    font_ts = set_h ? pm_gfx_font(set_h, "title_s") : 0;
    font_ns = set_h ? pm_gfx_font(set_h, "name_s") : 0;
    font_xs = set_h ? pm_gfx_font(set_h, "text_s") : 0;
    /* round 20 (DoomWalrus666: "all of the Player 1 character colors should match the Simplified Color choice"): the
     * operator's BATTLE SIMPLE COLORS row, as the fight starts; Off, each fighter's and ally's own colour again */
    b.simple = cfg.simple_on && pm_cfg_setting("battlesimple.cfg", 1) != 0;
    b.helper = pm_cfg_setting("battlehelper.cfg", 1) != 0;
    for (s = 0; s < 2; s++) {
        for (i = 0; i < NF; i++) cfg.f[s][i].rgb = b.simple ? cfg.simple[s] : cfg.f[s][i].own;
        for (i = 0; i < NA; i++) cfg.al[s][i].rgb = b.simple ? cfg.simple[s] : cfg.al[s][i].own;
    }
    pm_log("battle: colours %s, helper text %s", b.simple ? "simple - one a player" : "each fighter's own",
           b.helper && (cfg.helper[0][0] || cfg.helper[1][0]) ? "on" : "off");
    for (s = 0; s < 2; s++)
        for (i = 0; i < cfg.nf[s]; i++) {
            pic_f[s][i] = set_h && b.simple && cfg.f[s][i].spic[0] ? pm_gfx_picture(set_h, cfg.f[s][i].spic) : 0;
            if (!pic_f[s][i]) pic_f[s][i] = set_h ? pm_gfx_picture(set_h, cfg.f[s][i].pic) : 0;
        }
    pic_dot = set_h ? pm_gfx_picture(set_h, "dot") : 0;
    for (i = 0; i < cfg.nplace; i++) pic_place[i] = set_h ? pm_gfx_picture(set_h, cfg.place_pic[i]) : 0;
    pic_load = set_h && cfg.load_s >= 0 ? pm_gfx_picture(set_h, "loading") : 0;    /* PAD-2200 */
    pic_bld = set_h ? pm_gfx_picture(set_h, "building") : 0;                      /* round 17 */
    pic_tiebg = set_h ? pm_gfx_picture(set_h, "tiebg") : 0;                       /* round 26 */
    for (i = 0; i < TT_N; i++) {
        char t[16];
        pm_snprintf(t, sizeof t, "tie_%s", tie_word[i]);
        pic_tie[i] = set_h ? pm_gfx_picture(set_h, t) : 0;
    }
    pic_flame = set_h ? pm_gfx_picture(set_h, "flame") : 0;
    pic_smoke = set_h ? pm_gfx_picture(set_h, "smoke") : 0;
    {                                              /* round 14: battle_build.MAP_NAMES */
        static const char *const maps[5] = { "pfmap", "pfmap1", "pfmap2", "pfmapw1", "pfmapw2" };
        for (i = 0; i < 5; i++) pic_map[i] = set_h ? pm_gfx_picture(set_h, maps[i]) : 0;
    }
    for (s = 0; s < 2; s++)
        for (i = 0; i < NF; i++) {
            int x;
            for (x = 0; x < A_N; x++)
                pic_a[s][i][x] = set_h && cfg.an[s][i][x].pic[0] ? pm_gfx_picture(set_h, cfg.an[s][i][x].pic) : 0;
        }
    b.act[0] = b.act[1] = A_IDLE;
    pm_gfx_cover(1, PM_RGB(8, 8, 20));
    own.music_waits = 1;                           /* round 27: a part with no music before it leaves the game's on */
    pa_start(&own);
    music(bed_of(M_SELECT)[0] ? M_SELECT : 0);     /* round 7: the fighter select's own, else the intro's */
    for (s = 0; s < 2; s++) {
        b.power[s] = 0; b.ready[s] = 0; b.hits[s] = 0; b.cur[s] = 0;
        b.combo_won[s] = 0;
        b.wins[s] = b.tot_health[s] = b.head[s] = b.hits0[s] = 0;     /* round 18 */
        b.ally[s] = -1; b.ally_left[s] = 0; b.ally_armed[s] = 1; b.ally_t[s] = b.ally_next[s] = 0;
        for (i = 0; i < NROUND; i++) b.picks[s][i] = 0;
    }
    b.npick = 0;
    b.round_won = 0;
    for (i = 0; i < NROUND; i++) b.res[i] = 0;
    b.allies = cfg.allies_on && (cfg.na[0] || cfg.na[1]) && pm_cfg_setting("battleallies.cfg", 1) != 0;
    for (s = 0; s < 2; s++)
        for (i = 0; i < NA; i++)
            pic_al[s][i] = set_h && i < cfg.na[s] && cfg.al[s][i].pic[0] ? pm_gfx_picture(set_h, cfg.al[s][i].pic) : 0;
    for (s = 0; s < 2; s++)
        for (i = 0; i < NA * 2; i++)
            pic_aa[s][i / 2][i & 1] = set_h && i / 2 < cfg.na[s] && cfg.aan[s][i / 2][i & 1].pic[0]
                                    ? pm_gfx_picture(set_h, cfg.aan[s][i / 2][i & 1].pic) : 0;
    b.draining = 0;
    b.home = 0;
    b.ended = b.wait_ball = 0;
    b.trough = 0;
    b.scored = 0;
    b.rw_t0 = b.save_owed = 0;
    b.tie_done = b.tie_stage = b.tie_again = 0;
    b.gi = GI_GAME;
    b.idle_t0 = now_ms();
    b.idle_secs = (unsigned)pm_cfg_setting("battleidle.cfg", (int)cfg.idle);    /* round 6: BATTLE AUTO QUIT */
    if (b.idle_secs > 600u) b.idle_secs = 600u;
    pm_log("battle: auto quit after %u s with no flipper%s", b.idle_secs, b.idle_secs ? "" : " (off)");
    /* PAD-2169 (DoomWalrus666): the operator's NUMBER OF ROUNDS (round 23: one row each for the normal battle and the
     * tournament, from the owner's fewest rounds to all of them), BATTLE COMBO PHASE and BATTLE ABILITIES rows, as the
     * fight starts; with no row, the battle as the owner made it (all its rounds, its combos, its power bars) */
    {
        int n = pm_cfg_setting(b.tourney ? "battletrounds.cfg" : "battlerounds.cfg", (int)cfg.n_rounds);
        b.nrounds = n < (int)cfg.min_rounds ? cfg.min_rounds : n > (int)cfg.n_rounds ? cfg.n_rounds : (unsigned)n;
    }
    b.combo = cfg.combo_on && cfg.combo_count && b.nrounds >= 2u && pm_cfg_setting("battlecombo.cfg", 1) != 0;
    b.powers = pm_cfg_setting("battlepower.cfg", 1) != 0;
    pm_log("battle: %u round%s, combo phase %s, power bars and abilities %s", b.nrounds, b.nrounds == 1u ? "" : "s",
           b.combo ? "on" : "off", b.powers ? "on" : "off");
    b.round = 0;
    b.full = full_health();
    b.health[0] = b.health[1] = b.full;
    pm_log("battle: full health " D1 "%s, a lit hit " D1 ", " D1 " damage fills the power bar, %d shot(s) with their own",
           T1(b.full), cfg.healths[0] ? " (by round)" : "", T1(cfg.damage), T1(cfg.power), cfg.nh);
    pm_log("battle: %s, allies %s", b.tourney ? "the tournament - a fighter for each round" : "one fighter each",
           b.allies ? "on" : "off");
    clear_timed();
    b.guard = 0;
    b.place = 0;
    b.who = 0;
    rng ^= (unsigned)now_ms();
    pm_input_reset();
    /* PAD-2200 (DoomWalrus666: "a loading screen for the mode ... that the author can choose"): the owner's picture
     * from the pick until every picture is on the GPU (and its seconds are up); it goes first in the set, so it is
     * the first one there. The flippers do nothing on it. */
    phase(pic_load ? P_LOAD : P_SELECT);
    if (pic_load) pm_log("battle: loading picture up, %d s at least", cfg.load_s);
    s_cpy(nm, sizeof nm, cfg.title, 31);
    pm_log("battle: %s begins - set %d, font %d, %d + %d fighters, %d places", nm, set_h, font, cfg.nf[0],
           cfg.nf[1], cfg.nplace);
}

static int on_pick(unsigned slot)
{
    if (!cfg.on || cfg.nf[0] < 1 || cfg.nf[1] < 1) return 0;
    if (running) {                     /* PAD-2222: a battle is on (a later player's turn): not begun again */
        pm_log("battle: picked (challenge %u) while a battle is on - not begun again", slot);
        return 0;
    }
    b.tourney = slot_tourney >= 0 && slot == (unsigned)slot_tourney;    /* round 18 */
    pm_log("battle: picked (challenge %u)%s", slot, b.tourney ? " - the tournament" : "");
    play_load(b.tourney ? &play_tour : &play_norm);   /* round 19: the fight's own numbers */
    pm_log("battle: %s set - health " D1 ", lit hit " D1 ", power " D1 ", %u rounds (%u at least), combo %s", b.tourney
           ? "tournament" : "normal", T1(cfg.health), T1(cfg.damage), T1(cfg.power), cfg.n_rounds, cfg.min_rounds,
           cfg.combo_on ? "on" : "off");
    b.phase = P_WAIT;
    return 1;
}

/* ---- the intro videos (PAD-2078 round 3): player 1's fighter's, then player 2's, full screen, with their sound;
 * then the drawn VS. Both flippers pressed together skip one (never Start or Action, which a player may press
 * by mistake). A fighter with none is passed by. ---- */
#define CLIP_GAP_MS  500u                    /* a clip started in the shot that started something loses the surface */
#define CLIP_MAX_MS  32000u                  /* the longest an intro holds the fight up (the app keeps them to 30 s) */
static void intros(void)
{
    if (bed_of(M_SELECT)[0]) music(0);             /* round 7: the intro's music takes over from the select's */
    b.clip_who = 0;
    b.clip_on = 0;
    phase(P_CLIPS);
}

/* both flippers held, with one of them pressed this step: the two players pressing together */
static int both_flippers(const struct pm_input *in)
{
    const struct pm_button_level *l = &in->b[PM_BTN_LEFT], *r = &in->b[PM_BTN_RIGHT];
    return l->down && r->down && (l->pressed || r->pressed);
}

static void clip_done(const char *why)
{
    if (pm_clip_playing()) pm_clip_stop();
    pm_log("battle: player %d's intro video %s", b.clip_who + 1, why);
    b.clip_on = 0;
    b.clip_who++;
    pm_gfx_cover(1, PM_RGB(4, 4, 10));
    phase(P_CLIPS);
}

static void step_clips(const struct pm_input *in)
{
    const char *cue;
    while (b.clip_who < 2 && !cfg.intro[b.clip_who][b.pick[b.clip_who]][0]) b.clip_who++;
    if (b.clip_who >= 2) { phase(P_INTRO); return; }
    cue = cfg.intro[b.clip_who][b.pick[b.clip_who]];
    if (!b.clip_on) {
        if (in_phase() < CLIP_GAP_MS) return;
        if (!pa_clip_name(&own, cue)) { pm_log("battle: intro %s is not on the card", cue); b.clip_who++; return; }
        b.clip_taken = pm_clip_taken();
        pm_gfx_cover(0, 0);                  /* nothing of ours over the clip */
        pa_clip_full(&own, cue);
        pa_call(&own, cue);                  /* its sound, when the video had some */
        b.clip_on = 1;
        phase(P_CLIPS);
        pm_log("battle: player %d's intro video (%s) for %s", b.clip_who + 1, cue, fig(b.clip_who)->name);
        return;
    }
    if (in_phase() > 1000u && both_flippers(in)) clip_done("skipped");
    else if (pm_clip_taken() != b.clip_taken) clip_done("was taken by the game's own clip");
    else if (in_phase() > 600u && !pm_clip_playing()) clip_done("ended");
    else if (in_phase() > CLIP_MAX_MS) clip_done("ran out of time");
}

#define LOAD_MAX_MS 20000u                   /* PAD-2200: the loading picture's longest, whatever is not up */
static void step_load(void)
{
    int ready = pm_gfx_ready(set_h);
    if (in_phase() < (unsigned long)cfg.load_s * 1000u || (!ready && in_phase() < LOAD_MAX_MS)) return;
    pm_log("battle: loading picture down after %lu ms - %s", in_phase(),
           ready ? "every picture is up" : "ran out of time");
    pm_input_reset();
    phase(P_SELECT);
}

/* round 18: the tournament's picks so far for player s include fighter i. Round 23: a side with fewer fighters than
 * rounds may pick one again once every one of them has fought as often */
static int picked(int s, int i)
{
    int j, k, mine = 0, least = NROUND + 1;
    if (!b.tourney) return 0;
    for (k = 0; k < cfg.nf[s]; k++) {
        int c = 0;
        for (j = 0; j < b.npick; j++) if (b.picks[s][j] == k) c++;
        if (k == i) mine = c;
        if (c < least) least = c;
    }
    return mine > least;
}

static void ally_take(int s, int i);

/* player s is ready: player 2's pick next, then the place or the intros */
static void next_side(int s)
{
    b.cur[s] = 0;
    if (s == 0) { b.who = 1; b.npick = 0; phase(P_SELECT); }
    else if (cfg.nplace > 1) phase(P_PLACE);
    else intros();
}

/* player s has their fighter(s): their ally next (round 18: one alone is theirs with no pick) */
static void side_done(int s)
{
    b.cur[s] = 0;
    if (b.allies && cfg.na[s] >= 2) { phase(P_ALLY); return; }
    if (b.allies && cfg.na[s] == 1) ally_take(s, 0);
    next_side(s);
}

static void step_select(const struct pm_input *in)
{
    int s = b.who, n = cfg.nf[s], k;
    if (in->b[PM_BTN_LEFT].pressed)
        for (k = 0, b.cur[s] = (b.cur[s] + n - 1) % n; k < n && picked(s, b.cur[s]); k++) b.cur[s] = (b.cur[s] + n - 1) % n;
    if (in->b[PM_BTN_RIGHT].pressed)
        for (k = 0, b.cur[s] = (b.cur[s] + 1) % n; k < n && picked(s, b.cur[s]); k++) b.cur[s] = (b.cur[s] + 1) % n;
    if (in->b[PM_BTN_ACTION].pressed || in->b[PM_BTN_START].pressed || in_phase() > 30000u) {
        b.pick[s] = b.cur[s];
        pm_log("battle: player %d picks %s (%s %s %u, bar fills at " D1 ", size %u%%)", s + 1, cfg.f[s][b.cur[s]].name,
               cfg.f[s][b.cur[s]].ability, cfg.f[s][b.cur[s]].kind, cfg.f[s][b.cur[s]].value,
               T1(cfg.f[s][b.cur[s]].power ? cfg.f[s][b.cur[s]].power : cfg.power), fsize(&cfg.f[s][b.cur[s]]));
        fighter_sound(s, 2);                        /* round 17: the fighter's own pick sound */
        if (b.tourney) {                            /* round 18: one for each round, in the order they fight */
            b.picks[s][b.npick++] = b.cur[s];
            pm_log("battle: player %d's fighter %d of %u is %s", s + 1, b.npick, b.nrounds, cfg.f[s][b.cur[s]].name);
            if (b.npick < (int)b.nrounds) {
                for (k = 0; k < n && picked(s, b.cur[s]); k++) b.cur[s] = (b.cur[s] + 1) % n;
                phase(P_SELECT);
                return;
            }
            b.pick[s] = b.picks[s][0];
        }
        side_done(s);
    }
}

/* round 18: player s's ally is ally i */
static void ally_take(int s, int i)
{
    struct ally *a = &cfg.al[s][i];
    b.ally[s] = i;
    b.ally_left[s] = (int)a->uses;
    b.ally_armed[s] = 1;
    b.ally_t[s] = 0;
    b.ally_next[s] = a->trig == T_HITS ? (unsigned long)a->tval : 0;
    pm_log("battle: player %d's ally is %s (%s %u, comes in on %s %u, %u time%s)", s + 1, a->name, a->kind, a->value,
           trig_word[a->trig % T_N], a->tval, a->uses, a->uses == 1u ? "" : "s");
}

static void step_ally(const struct pm_input *in)
{
    int s = b.who, n = cfg.na[s];
    if (n < 1) n = 1;
    if (in->b[PM_BTN_LEFT].pressed) b.cur[s] = (b.cur[s] + n - 1) % n;
    if (in->b[PM_BTN_RIGHT].pressed) b.cur[s] = (b.cur[s] + 1) % n;
    if (in->b[PM_BTN_ACTION].pressed || in->b[PM_BTN_START].pressed || in_phase() > 30000u) {
        ally_take(s, b.cur[s]);
        if (cfg.al[s][b.cur[s]].snd[0]) pa_call(&own, cfg.al[s][b.cur[s]].snd);
        next_side(s);
    }
}

/* round 6: the auto quit - no flipper pressed for the operator's (or the owner's) seconds ends the battle and the
 * game. Its clock waits while an intro video or the ending plays */
static void idle_tick(const struct pm_input *in)
{
    if (!b.idle_secs || b.ended || b.phase == P_TIE || b.phase == P_RWIN || b.phase == P_FINALE || b.phase == P_ENDING || b.phase == P_QUIT || b.phase == P_CLIPS || b.phase == P_LOAD
        || in->b[PM_BTN_LEFT].down || in->b[PM_BTN_RIGHT].down || in->b[PM_BTN_LEFT].pressed
        || in->b[PM_BTN_RIGHT].pressed) {
        b.idle_t0 = now_ms();
        return;
    }
    if (now_ms() - b.idle_t0 < (unsigned long)b.idle_secs * 1000u) return;
    pm_log("battle: auto quit - no flipper pressed for %u s", b.idle_secs);
    clear_timed();
    lamps_off();
    b.draining = 0;
    phase(P_QUIT);
    pm_gfx_cover(1, PM_RGB(6, 6, 14));
    hold(1);                                       /* flippers dead: the ball drains or waits in the lane */
}

/* the auto quit's screen stays up until the ball is home (lane or scoop) or drains (on_ball_end): the game's own end
 * with a ball still out showed nothing new until it drained (rig: 45 s of a frozen battle screen) */
static void quit_tick(const struct pm_input *in)
{
    int lane = pm_ball_in_shooter_lane(), held = pm_ball_held(), skip = in_phase() > 1500u && skip_pressed(in);
    if (b.ended) return;
    /* round 10 (DoomWalrus666: "BATTLE OVER stays up very long until pinballs missing"): the screen counts down
     * END_MS and the game ends at 0 or at Action / both flippers, wherever the ball is - with the flippers dead a
     * ball out drains, one in the lane goes out to drain as the game's challenges end (PAD-1715) */
    if (skip || in_phase() >= END_MS) {
        pm_log("battle: auto quit - %s, the ball %s", skip ? "a player skips the wait" : "the count is over",
               lane == 1 || held == PM_HELD_LANE ? "in the shooter lane" : held == PM_HELD_SCOOP ? "in the scoop"
               : "out");
        if (!end_game("nobody is playing")) finish("auto quit: nobody is playing");
    }
}

/* the game is ending (its own end, as its challenges end): our cover says so, until the game is over. Action or both
 * flippers, or ENDED_MAX_MS with the game still on, give the screen back to the game */
#define ENDED_MAX_MS 45000u                /* round 14: a real ball goes from the shooter lane to the drain first */
static void ended_tick(const struct pm_input *in)
{
    unsigned long el = now_ms() - b.ended_t0;
    if (el > ENDED_MAX_MS && !pm_ball_end_holding()) { finish("the game did not end"); return; }
    /* round 18: a drain to one's last ball ends the game from the game's own bus call (rig: Godzilla LE 1.17, the
     * tournament's 3-ball round) - no end of ball follows, so once the game is out and its balls are down, it is over */
    if (b.wait_ball && !pm_in_game() && el > 2000u && (pm_balls_in_play() == 0 || b.draining || b.home)) {
        b.wait_ball = 0;
        pm_log("battle: the game is over, %lu ms after the battle ended it (no end of ball came)", el);
        return;
    }
    if (b.phase == P_RWIN || b.phase == P_FINALE || (b.phase == P_ENDING && in_phase() <= 1500u)) return;   /* round 21: not skipped yet */
    if (el > 1500u && skip_pressed(in)) {
        if (pm_ball_end_holding()) pm_ball_end_release();
        finish("a player skips the game's end");
    }
}

static void step_place(const struct pm_input *in)
{
    int n = cfg.nplace;
    if (in->b[PM_BTN_LEFT].pressed) b.place = (b.place + n - 1) % n;
    if (in->b[PM_BTN_RIGHT].pressed) b.place = (b.place + 1) % n;
    if (in->b[PM_BTN_ACTION].pressed || in->b[PM_BTN_START].pressed || in_phase() > 20000u) {
        pm_log("battle: the fight is at %s", cfg.place[b.place]);
        intros();
    }
}

static void step_round(const struct pm_input *in)
{
    struct round *r = &cfg.r[b.round];
    unsigned long el = now_ms() - b.round_t0;
    int s, moved = 0;
    if (!s_eq(r->lit, "all") && now_ms() >= b.next_move) {
        for (s = 0; s < 2; s++) pick_lit(s, 0);
        b.next_move = now_ms() + (r->every ? r->every : 6u) * 1000u;
        moved = 1;
    }
    {                                              /* round 6: each bonus group moves on on its own clock */
        int g;
        for (g = 0; g < NBG; g++) {
            if (!r->g[g].n || !(r->g[g].move & 2u) || now_ms() < b.next_bonus[g]) continue;
            for (s = 0; s < 2; s++) pick_group(s, g, b.bon[s][g], 0);
            pm_log("battle: the %dx bonus shots move on (player 1 0x%llx, player 2 0x%llx)", 2 + g,
                   (unsigned long long)b.bon[0][g], (unsigned long long)b.bon[1][g]);
            b.next_bonus[g] = now_ms() + (unsigned long)r->g[g].every * 1000u;
            moved = 1;
        }
    }
    if (r->swap && b.next_swap < b.round_t0 + b.round_ms) {   /* round 9: they change hands on their clock; never
                                                              * as the round ends (its note would sit on the next card) */
        if (!b.swap_warn && now_ms() + 2000u >= b.next_swap) { b.swap_warn = 1; moved = 1; }
        if (now_ms() >= b.next_swap) {
            uint64_t from = r->swap;
            b.swap_who = !b.swap_who;
            b.swap_warn = 0;
            b.next_swap = now_ms() + (unsigned long)r->swap_secs * 1000u;
            for (s = 0; s < 2; s++) {
                b.lit[s] = (b.lit[s] & ~from) | (b.swap_who == s ? from : 0);
                b.bon[s][0] &= b.lit[s];
                b.bon[s][1] &= b.lit[s];
                b.bon[s][2] &= b.lit[s];
                pick_bonus(s, 0, 0);
            }
            note(b.swap_who ? "SHOTS SWAP TO PLAYER 2" : "SHOTS SWAP TO PLAYER 1", fig(b.swap_who)->rgb, 1500);
            pm_log("battle: round %d - shots 0x%llx swap to player %d", b.round + 1, (unsigned long long)from,
                   b.swap_who + 1);
            moved = 1;
        }
    }
    for (s = 0; s < 2; s++) {
        if (b.until_freeze[s] && b.until_freeze[s] <= now_ms()) {
            b.until_freeze[s] = 0; freeze_apply(); mind_apply(); moved = 1;
        }
        if (b.until_mind[s] && b.until_mind[s] <= now_ms()) { b.until_mind[s] = 0; mind_apply(); }   /* round 18 */
        if (b.until_all[s] && b.until_all[s] <= now_ms()) { b.until_all[s] = 0; moved = 1; }
        if (b.until_steal[s] && b.until_steal[s] <= now_ms()) { b.until_steal[s] = 0; moved = 1; }
    }
    if (moved) light();
    lit_note();
    for (s = 0; s < 2; s++) ally_check(s, in);     /* round 18: the allies' triggers (Action only for an Action ally) */
    if (r->add_balls && !b.added && el >= (unsigned long)r->add_at * 1000u) {
        b.added = 1;
        note("MORE BALLS!", 0, 1500);
        if (!serve_more(r->add_balls))
            pm_log("battle: round %d's added balls were refused", b.round + 1);
        else pm_log("battle: round %d - %u balls added at %lu s", b.round + 1, r->add_balls, el / 1000u);
    }
    /* round 10: the multiball's serves end SERVE_STOP_MS before the clock does; a last ball left alone then keeps a
     * save of its own, so its drain in those seconds does not end the battle */
    if (b.want >= 2 && !b.guard && !b.last_save && b.round_ms > SERVE_STOP_MS && el + SERVE_STOP_MS >= b.round_ms
        && pm_balls_in_play() <= 1) {              /* PAD-2792: with the trough holding, it stays there instead */
        b.last_save = 1;
        pm_log("battle: round %d - one ball left as the serves end: its own save %s", b.round + 1,
               pm_ball_save(5) ? "is on" : "was refused");
    }
    /* PAD-2844: with the trough holding, every save ends that early: a ball given back as the clock ran out was in the
     * lane after the round */
    if (b.guard && !b.last_save && b.round_ms > SERVE_STOP_MS && el + SERVE_STOP_MS >= b.round_ms && el < b.round_ms) {
        b.last_save = 1;
        b.save_until = b.round_t0 + b.round_ms;
        pm_ball_save_end();
        pm_log("battle: round %d - the serves end, a ball that drains now stays in the trough", b.round + 1);
    }
    /* round 26: a tick for each of the last seconds, and the time-up sound - neither for a knockout */
    if (b.health[0] > 0 && b.health[1] > 0) {
        unsigned sec = el < b.round_ms ? (unsigned)((b.round_ms - el + 999u) / 1000u) : 0;
        if (sec && sec <= cfg.tick_s && sec != b.tick_last && cfg.tick_cue[0]) {
            b.tick_last = sec;
            pm_log("battle: tick, %u s left", sec);
            pa_call(&own, cfg.tick_cue);
        }
        if (!sec && cfg.timeup_cue[0]) {
            pm_log("battle: the time-up sound (%s)", cfg.timeup_cue);
            pa_call(&own, cfg.timeup_cue);
        }
    }
    if (el >= b.round_ms || b.health[0] <= 0 || b.health[1] <= 0) { round_end(); return; }
    /* PAD-2844: served as the clock started, the ball goes out by itself where the game leaves it in the lane */
    if (pm_ball_in_shooter_lane() != 1) b.lane_t0 = 0;
    else if (!b.lane_t0) b.lane_t0 = now_set();
    else if (el < 15000u && now_ms() - b.lane_t0 > 1200u) pm_lane_launch();
    if (b.save_owed) {                             /* round 1's ball is there (or 4 s late): the round's save, now */
        if (!b.lane_t0 && pm_balls_in_play() <= 0 && now_ms() - b.save_owed < 4000u) return;
        b.save_owed = 0;
        round_ball((unsigned)((b.round_ms - el + 999u) / 1000u));
    }
    guard_tick();
}

static void step_combo(const struct pm_input *in)
{
    unsigned long used = now_ms() - b.combo_t0;
    char want;
    int got = 0;
    switch (b.combo_stage) {
    case C_INTRO:                                   /* round 6: both portraits, then player 1's turn */
        /* PAD-2792: the turns wait for the balls (drain_tick gives up on a stuck one after 25 s) */
        if (used >= (unsigned long)cfg.combo_intro * 1000u && (b.home || !b.draining)) combo_turn(0);
        return;
    case C_TURN:                                    /* round 6: the next player's portrait while they change places */
        if (used >= (unsigned long)cfg.combo_pause * 1000u) combo_show_now();
        return;
    case C_SHOW:                                    /* the combo shows; presses meanwhile count for nothing */
        if (used >= (unsigned long)cfg.combo_show * 1000u) {
            b.combo_stage = C_ENTER;
            b.combo_t0 = now_ms();
            pm_input_reset();
        }
        return;
    case C_RESULT:                                  /* the result shows a moment, then the next turn */
        if (used < COMBO_RESULT_MS) return;
        if (b.who == 0) combo_turn(1);
        else if (++b.combo_k < (int)cfg.combo_count) combo_turn(0);
        else combo_over();
        return;
    case C_OVER:
        if (used >= COMBO_OVER_MS) { if (b.tourney) tourney_round(); phase(P_READY); }
        return;
    default:
        break;
    }
    want = b.combo_seq[b.combo_pos];
    if (in->b[PM_BTN_LEFT].pressed) got = 'L';
    else if (in->b[PM_BTN_RIGHT].pressed) got = 'R';
    else if (in->b[PM_BTN_ACTION].pressed) got = 'A';
    if (got && got == want) {
        if (++b.combo_pos >= b.combo_len) {
            b.combo_result = 1;
            b.combo_won[b.who]++;
            act(b.who, A_HIT);
            pm_log("battle: player %d makes combo %d (%s)", b.who + 1, b.combo_k + 1, b.combo_seq);
            b.combo_stage = C_RESULT;
            b.combo_t0 = now_ms();
        }
    } else if (got || used >= (unsigned long)cfg.combo_secs * 1000u) {
        b.combo_result = -1;
        pm_log("battle: player %d misses combo %d (%s at %d)", b.who + 1, b.combo_k + 1,
               got ? "a wrong button" : "the time ran out", b.combo_pos);
        b.combo_stage = C_RESULT;
        b.combo_t0 = now_ms();
    }
}

/* PAD-2169: the operator's SPLIT FLIPPER BATTLE row (On by default): Off takes the battle off the start menu, On puts
 * it back. Looked at about once a second in attract, so a change in the service menu counts from the next game. */
/* Simon (2026-12-23: 'make tournament - "Split Flipper Tournament" ... and normal, "Split Flipper Normal" ... Then make a
 * folder called Split flipper and put them as choices within it'): the tournament is an entry of its own beside the
 * battle's, while the owner made one and the operator's BATTLE TOURNAMENT is On. Both go in an ordinary folder, unless
 * the start menu map gave them a place (pm_challenge_folder then leaves them there). practice_menu.py card_keys names
 * the two on the map's card lines by these words */
#define SPLIT_FOLDER "SPLIT FLIPPER"
#define NORMAL_WORDS "SPLIT FLIPPER NORMAL"
#define TOURNEY_WORDS "SPLIT FLIPPER TOURNAMENT"
static int battle_add(void)                      /* the battle's own entry: its title while it has no tournament */
{
    char t[32];
    s_cpy(t, sizeof t, cfg.tourney_on ? NORMAL_WORDS : cfg.title, 31);
    return pm_challenge_add(t, on_pick);
}
static void tourney_sync(int battle_on)
{
    static int added, home = -1;                 /* home: the battle's entry in the folder, -1 none */
    int on = battle_on && slot_claimed >= 0 && cfg.tourney_on && pm_cfg_setting("battletourney.cfg", 1) != 0;
    /* added once whatever the operator's row says: the place the map keeps for it is taken, then let go of below - an
     * untaken place would stay on the start menu as an entry that is not set up */
    if ((on || (!added && cfg.tourney_on)) && slot_tourney < 0) {
        slot_tourney = pm_challenge_add(TOURNEY_WORDS, on_pick);
        if (slot_tourney < 0) { pm_log("battle: no room on the start menu for the tournament"); return; }
        pm_challenge_hold_serve((unsigned)slot_tourney, 1);
        added = 1;
        pm_challenge_folder((unsigned)slot_tourney, SPLIT_FOLDER);
        pm_log("battle: the tournament is on the start menu (slot %d)", slot_tourney);
    }
    if (!on && slot_tourney >= 0) {
        pm_challenge_release((unsigned)slot_tourney);
        slot_tourney = -1;
        pm_log("battle: the tournament is off the start menu");
    }
    if (slot_claimed >= 0 && home != (slot_tourney >= 0 ? slot_claimed : -1)) {   /* alone it needs no folder */
        home = slot_tourney >= 0 ? slot_claimed : -1;
        pm_challenge_folder((unsigned)slot_claimed, home >= 0 ? SPLIT_FOLDER : "");
    } else if (slot_claimed < 0)
        home = -1;                               /* taken off with its folder: added again it goes back in */
}

static void menu_sync(void)
{
    int on;
    if (!menu_ok) return;                          /* never on this card's menu: nothing to switch */
    on = pm_cfg_setting("battlemenu.cfg", 1) != 0;
    if (on && slot_claimed < 0) {
        slot_claimed = battle_add();
        if (slot_claimed >= 0) pm_challenge_hold_serve((unsigned)slot_claimed, 1);
        pm_log("battle: SPLIT FLIPPER BATTLE On - back on the start menu (slot %d)", slot_claimed);
    } else if (!on && slot_claimed >= 0) {
        pm_challenge_release((unsigned)slot_claimed);
        slot_claimed = -1;
        pm_log("battle: SPLIT FLIPPER BATTLE Off - taken off the start menu");
    }
    tourney_sync(on);
}

/* PAD-2222: the battle ended the game, but on a port that does not name the game's count of players a later player's
 * ball may still start (the runtime ends it at once): between the balls the game is not in play for a moment, and the
 * cover stays up 3 s for the next ball to start, so the game's own screen does not show */
static unsigned long gap_t0;
static int more_balls(void)
{
    if (!b.ended || pm_players() || !pm_player()) return 0;
    if (!gap_t0) gap_t0 = now_set();
    if (now_ms() - gap_t0 < 3000u) return 1;
    return 0;
}

/* the winner's move on the victory screen, as slow or quick as the push */
static void cheer(int what)
{
    act(b.winner, what);
    b.act_ms[b.winner] = b.act_ms[b.winner] * 100u / (cfg.win_speed ? cfg.win_speed : 100u);
}

static void on_tick(void)
{
    const struct pm_input *in;
    static unsigned menu_t;
    pa_tick(&own);
    if (b.phase == P_IDLE) {
        if (cfg.on && !pm_in_game() && ++menu_t >= TPS) { menu_t = 0; menu_sync(); }
        /* PAD-2222 ("on the third game played, there was a long hold/freeze of the start menu, the loading screen
         * never showed"): the read ahead of on_init is used up by the first battle, so each later one read the whole
         * set in the game's tick as it was picked, the loading picture in it too. Read ahead again once the last
         * battle's pictures are let go */
        if (reread_at && now_ms() - reread_at > 3000u) {
            reread_at = 0;
            pm_log("battle: the pictures read ahead again for the next battle (%s)",
                   pm_gfx_preload(cfg.gfx) ? "reading" : "not: read when it is picked");
        }
        return;
    }
    if (b.phase == P_WAIT) { begin_fight(); return; }
    if (!running) return;
    /* round 21: while we hold the game's end of ball it says no game already - the finale and the victory still play */
    if (!pm_in_game() && !b.wait_ball && !pm_ball_end_holding() && !more_balls()) { finish("the game ended"); return; }
    if (pm_in_game()) gap_t0 = 0;
    in = pm_input();
    idle_tick(in);
    flips_tick();
    switch (b.phase) {
    case P_LOAD:   step_load(); break;
    case P_SELECT: step_select(in); break;
    case P_ALLY:   step_ally(in); break;      /* round 18 */
    case P_PLACE:  step_place(in); break;
    case P_CLIPS:  step_clips(in); break;
    case P_INTRO:
        if (in_phase() > 6500u) ready_first();
        else if (in_phase() > SKIP_AFTER_MS && both_flippers(in)) { pm_log("battle: a player skips the VS screen"); ready_first(); }
        break;
    case P_READY:                                  /* round 16: both flippers skip the round's card */
        if (skipped != b.t0 + 1u && in_phase() > SKIP_AFTER_MS && both_flippers(in)) {
            skipped = b.t0 + 1u;
            pm_log("battle: a player skips round %d's card", b.round + 1);
        }
        if ((in_phase() > cfg.card * 1000u || skipped == b.t0 + 1u) && (b.home || !b.draining)) round_begin();
        break;
    case P_ROUND:  step_round(in); break;
    case P_COMBO:  step_combo(in); break;
    case P_TIE:    step_tie(in); break;       /* round 26 */
    case P_RWIN:                                   /* PAD-2844 */
        step_rwin();
        if (b.ended) ended_tick(in);
        break;
    case P_FINALE:                                 /* round 21: not skipped, so both players look up */
        step_finale();
        if (b.ended) ended_tick(in);
        break;
    case P_ENDING:
        if (b.winner >= 0 && b.cheer == 0 && push_ms() > 1000u) { b.cheer = 1; cheer(A_HIT); }
        if (b.winner >= 0 && b.cheer == 1 && push_ms() > 2600u) { b.cheer = 2; cheer(A_SPECIAL); }
        if (!b.ended && (in_phase() >= win_ms() || (in_phase() > 1500u && skip_pressed(in)))
            && !end_game(in_phase() >= win_ms() ? "the ending is over" : "a player skips the ending"))
            finish("the ending is over");
        if (b.ended && in_phase() >= win_ms() && pm_ball_end_holding()) pm_ball_end_release();   /* its match, now */
        if (b.ended) ended_tick(in);
        break;
    case P_QUIT:
        quit_tick(in);
        if (b.ended) ended_tick(in);
        break;
    }
    drain_tick();
    fx_tick();
    if (running) gi_tick();
    if (running) draw();
}

static void on_ball_end(void)
{
    if (running && b.ended && b.wait_ball) {       /* round 14: the game's own end of ball - the screen is the game's */
        b.wait_ball = 0;
        pm_log("battle: the game's end of ball, %lu ms after the battle ended it", now_ms() - b.ended_t0);
        return;
    }
    if (!running || b.phase == P_IDLE || b.ended) return;
    if (b.phase == P_QUIT) {                       /* the auto quit's ball drained: the game ends, no bonus */
        end_game("nobody is playing - the ball drained");
        b.wait_ball = 0;                           /* round 14: this ball end is the game's end already */
        return;
    }
    if (b.phase != P_ENDING) {                     /* the finale and the victory play before the game's own end of ball */
        /* PAD-2844: the last round's balls are out (no trough hold) while its winner shows: that goes on first */
        int shown = b.phase == P_RWIN && b.rw_over && !b.rw_tie;
        if (shown) decide();
        else if (b.phase != P_FINALE) ending("the ball drained for good");
        b.draining = 0;
        b.home = 1;
        pm_ball_end_hold((unsigned)((shown ? RW_UP_MS + rwin_left() + cfg.win_wait * 1000u : finale_left()) + win_ms() + 500u));
    } else if (in_phase() < win_ms())
        pm_ball_end_hold((unsigned)(win_ms() + 500u - in_phase()));
    end_game("the ball drained");                  /* round 6: from here, no bonus: the game is over */
    b.wait_ball = 0;                               /* round 14: this ball end is the game's end already */
}

static void on_init(void)
{
    char t[32];
    parse();
    if (!cfg.on) { pm_log("battle: off"); return; }
    pa_load(&own);
    pm_gfx_preload(cfg.gfx);
    s_cpy(t, sizeof t, cfg.title, 31);
    slot_claimed = battle_add();
    menu_ok = slot_claimed >= 0;
    if (slot_claimed >= 0)                         /* round 6: no ball in the shooter lane until round 1 */
        pm_log("battle: the challenge's ball %s", pm_challenge_hold_serve((unsigned)slot_claimed, 1)
               ? "waits for round 1" : "is served at once (no hold on this card)");
    if (slot_claimed >= 0 && !pm_challenge_seats((unsigned)slot_claimed, 2))    /* PAD-2844: its rival by phone */
        pm_log("battle: a player 2 logged in by phone is not added on this card");
    pm_log("battle: %s on the Challenge list (slot %d): %d + %d fighters, %d places, %u rounds, first %u s", t,
           slot_claimed, cfg.nf[0], cfg.nf[1], cfg.nplace, cfg.n_rounds, cfg.r[0].secs);
    b.mind_by[0] = b.mind_by[1] = -1;
    b.ally[0] = b.ally[1] = -1;
    if (menu_ok) tourney_sync(pm_cfg_setting("battlemenu.cfg", 1) != 0);
    pm_log("battle: allies %s (%d + %d), tournament %s", cfg.allies_on ? "on" : "off", cfg.na[0], cfg.na[1],
           cfg.tourney_on ? "on" : "off");
}

static const struct pm_mode battle_mode = {
    .name = "BATTLE", .init = on_init, .tick = on_tick, .shot = on_shot, .ball_end = on_ball_end,
};
PM_REGISTER(battle_mode);
