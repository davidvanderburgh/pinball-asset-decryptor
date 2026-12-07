// Kiss the Ring - the final wizard mode Godfather never got (PAD-1948).
//
// JJP shipped its narrator lines, its music, two "bad guy hit" fanfares and its
// art, and no rules.  These rules are ours, staged the way the game stages Honor
// and Baptism, from what is in the game:
//
//   THE OPENING.  The Don's office, a kiss on his hand, the ring.  The four other
//   families are named one by one.  (A shot made skips it.)
//
//   A 4-ball multiball with no clock.  The four families stand between you and
//   the ring, one at a time: Tattaglia, Cuneo, Stracci, then Barzini.  Each has
//   its colour: the screen, the playfield and the ring all turn to it.
//     1. EARN THEIR RESPECT: make 3 of the 5 lit shots (left ramp, upper loop,
//        both orbits, the scoop).  Each pays more than the one before.
//     2. TAKE DOWN THE DON: the bad guy lights.  Two hits bring the family down
//        (the game's two Kiss the Ring fanfares, and that family's end in the
//        film), and the balls come back up to four with a short ball save.
//   With all four families down the scoop lights: KISS THE RING.  It pays the
//   mode's whole total again, and the mode is won: the window, the total counted
//   up, the champion's line.
//   One ball left ends it, as any multiball; its total is shown either way.
//
// Its settings (how it starts, its music) are in kiss_the_ring.mode.  The block
// between the two "title's names" lines is all that names this game's switches,
// lamps, sounds, coils and fonts; the files it shows are pack.cfg's.
#include "jjp_mode.h"

// ---- this title's names ---------------------------------------------------
#define NSHOT 5
static const char *const SHOT[NSHOT] = { "switch_l_ramp_made", "switch_u_loop_ramp_made", "switch_l_orbit_hi",
                                         "switch_r_orbit_hi", "switch_scoop" };
static const char *const SHOT_LAMP[NSHOT] = { "ls_l_ramp_arrows", "lp_upper_loop_arrow_1_1", "ls_l_orbit_arrows",
                                              "ls_r_orbit_arrows", "lp_scoop_arrow_1_1" };
static const char *const DON_SW[2] = { "switch_drop_target", "dswitch_bad_guy" };
static const char *const DON_LAMP = "ls_bad_guy_shoot_me";
static const char *const RING_SW = "switch_scoop";
static const char *const RING_LAMP = "ls_scoop_shoot_me";
static const char *const WINDOW_LAMP = "ls_window";
static const char *const GI_LAMP = "ls_gi";
static const char *const RAIL_LAMP[2] = { "ls_hotrail_l", "ls_hotrail_r" };
static const char *const FLASH_LAMP[2] = { "ls_l_flasher_rgb", "ls_r_flasher_rgb" };
static const char *const BACK_LAMP = "ls_backpanel";
static const char *const FOUNTAIN_LAMP[3] = { "ls_fountain_ring_1", "ls_fountain_ring_2", "ls_fountain_ring_3" };
static const char *const COIL_SHAKER = "coil_motor_shaker";
static const char *const COIL_KNOCKER = "coil_knocker_1";
static const char *const COIL_TOPPER = "coil_flash_bulb_topper";
#define NFAMILY 4
static const struct family {
    const char *name, *shield, *called, *down, *bell;
    unsigned rgb;
} FAMILY[NFAMILY] = {
    { "TATTAGLIA", "ls_tattaglia_shield_bad_guys", "se_VO_GF_Narrator_TheTattagliaFamily_1",
      "se_VO_GF_Narrator_YouHaveOurRespect", "se_Fanfare_Baptism_church_bell_1", 0x20c040 },
    { "CUNEO", "ls_cuneo_shield_bad_guys", "se_VO_GF_Narrator_TheCuneoFamily_1",
      "se_VO_GF_Narrator_CuneoCapoIsDead1", "se_Fanfare_Baptism_church_bell_2", 0x2070ff },
    { "STRACCI", "ls_stracci_shield_bad_guys", "se_VO_GF_Narrator_TheStratcciFamily_1",
      "se_VO_GF_Narrator_StracciCapoIsDown1", "se_Fanfare_Baptism_church_bell_3", 0xffb000 },
    { "BARZINI", "ls_barzini_shield_bad_guys", "se_VO_GF_Narrator_TheBarziniFamily_1",
      "se_VO_GF_Narrator_BarzinniCapoIsDown1", "se_Fanfare_Baptism_church_bell_4", 0xb040ff },
};
static const char *const SND_SHOT[4] = { "se_Fanfare_WizardMode_Honor_ShotMade_1", "se_Fanfare_WizardMode_Honor_ShotMade_2",
                                         "se_Fanfare_WizardMode_Honor_ShotMade_3", "se_Fanfare_WizardMode_Honor_ShotMade_4" };
static const char *const SND_OPEN_BELL = "se_Fanfare_Baptism_church_enter_bell";
static const char *const SND_OPEN = "se_VO_GF_Narrator_KissTheRing";
static const char *const SND_OPEN_RULES = "se_VO_GF_Narrator_TakeOutTheOtherHeadsOfFamily1";
static const char *const SND_NAMED = "se_Fanfare_Baptism_church_select_ding";
static const char *const SND_DON_LIT = "se_Fanfare_WizardMode_Honor_ScoopIsLit";
static const char *const SND_DON_CALL = "se_VO_GF_Narrator_TheFamilyHeadsAreVulnerableTakeEmOut";
static const char *const SND_DON_HIT = "se_Fanfare_WizardMode_KissTheRing_BadGuyHit_1";
static const char *const SND_DON_DOWN = "se_Fanfare_WizardMode_KissTheRing_BadGuyHit_2";
static const char *const SND_GUN = "se_SFX_baptism_revolver_1";
static const char *const SND_HALFWAY = "se_VO_GF_Narrator_KissTheRing2";
static const char *const SND_RING_LIT = "se_VO_GF_Narrator_KissTheRing3";
static const char *const SND_RING = "se_Fanfare_WizardMode_Honor_ScoopCollected";
static const char *const SND_CHAMPION = "se_VO_GF_Narrator_KissTheRingChampion1";
static const char *const SND_TALLY = "se_Fanfare_WizardMode_Honor_PointsTally";
static const char *const SND_WELL_DONE = "se_VO_GF_Narrator_TheGrandChampionWellDone";
static const char *const SND_LOST = "se_VO_GF_Narrator_BetterLuckNextTime1";
static const char *const FONT_TITLE = "font_baptisim_intro_1";
static const char *const FONT_LINE = "font_baptism_info_1";
static const char *const FONT_TOTAL = "font_baptisim_total_1";
// ---- end of this title's names ---------------------------------------------

// ---- the files it shows (pack.cfg takes them from the owner's own game) -------
static const char *const BG_FAMILY[NFAMILY] = { "ktr_family_1.webm", "ktr_family_2.webm", "ktr_family_3.webm", "ktr_family_4.webm" };
static const char *const CREST[NFAMILY] = { "ktr_crest_1.webm", "ktr_crest_2.webm", "ktr_crest_3.webm", "ktr_crest_4.webm" };
static const char *const TROPHY[NFAMILY] = { "ktr_trophy_1.png", "ktr_trophy_2.png", "ktr_trophy_3.png", "ktr_trophy_4.png" };
static const char *const BANNER[NFAMILY] = { "ktr_banner_1.png", "ktr_banner_2.png", "ktr_banner_3.png", "ktr_banner_4.png" };
static const char *const DOWN[NFAMILY] = { "ktr_down_1.webm", "ktr_down_2.webm", "ktr_down_3.webm", "ktr_down_4.webm" };
static const char *const MAKE[3] = { "ktr_make_1.webm", "ktr_make_2.webm", "ktr_make_3.webm" };

// ---- the stage: who stands on which layer, and where (percent of the screen) ---
enum { L_BG, L_FRAME, L_CREST, L_CALL, L_BANNER, L_TROPHY, L_X = L_TROPHY + NFAMILY, L_ACCENT, L_FULL };
enum { T_BANNER, T_TOTAL_LABEL, T_TOTAL, T_LINE1, T_LINE2, T_TITLE };
static const float TROPHY_AT[NFAMILY][4] = { { 75.5f, 16, 10, 26 }, { 87, 16, 10, 26 }, { 75.5f, 45, 10, 26 }, { 87, 45, 10, 26 } };

#define SHOTS_FOR_RESPECT 3
#define DON_HITS 2
#define GOLD 0xffd478
#define PALE 0xfaf4d2
#define WHITE 0xffffff
#define CORLEONE 0xff2020
static const long long SHOT_VALUE = 2000000, UNLIT_VALUE = 250000, DON_HIT_VALUE = 10000000,
                       DON_DOWN_VALUE = 25000000, RING_FLOOR = 100000000, TRIBUTE_VALUE = 500000;

enum { OPENING, RESPECT, DON, RING, WON };
static int phase, fam, made_count, don_hits;
static bool made[NSHOT];
static long phase_at, don_hit_at, burst_until, ripple_at, shown_total_at;
static int cue;                         // the next cue of the scene playing (the opening, the finale)
static long long before_ring;
static bool dead[24];                   // a lamp this game does not have: asked for once

// ---- lamps ------------------------------------------------------------------
enum { ID_SHOT, ID_DON = ID_SHOT + NSHOT, ID_RING, ID_WINDOW, ID_GI, ID_RAIL, ID_FLASH = ID_RAIL + 2, ID_BACK = ID_FLASH + 2,
       ID_FOUNTAIN, ID_SHIELD = ID_FOUNTAIN + 3 };
static void lamp(int id, const char *name, unsigned rgb, int flash)
{
    if (!dead[id] && !jm_lamp(name, rgb, flash)) dead[id] = true;
}
static void lamp_off(int id, const char *name) { if (!dead[id]) jm_lamp_off(name); }

static unsigned dim(unsigned rgb, int percent)
{
    unsigned r = ((rgb >> 16) & 0xff) * percent / 100, g = ((rgb >> 8) & 0xff) * percent / 100, b = (rgb & 0xff) * percent / 100;
    return r << 16 | g << 8 | b;
}
static unsigned colour() { return phase == RESPECT || phase == DON ? FAMILY[fam].rgb : phase == OPENING ? CORLEONE : GOLD; }

// A burst: the flashers and the back panel strobe for a moment (a shot, a hit, a family down).
static void burst(int ms) { burst_until = jm_ms() + ms; ripple_at = jm_ms(); }

// The whole playfield, ten times a second.
static void lamps()
{
    long t = jm_ms();
    int beat = (int)(t / 100);
    unsigned c = colour();
    // the room: the general lighting in the family's colour, the rails answering each other
    lamp(ID_GI, GI_LAMP, dim(c, phase == DON ? 35 : 60), 0);
    for (int s = 0; s < 2; s++)
        lamp(ID_RAIL + s, RAIL_LAMP[s], ((beat / 5) & 1) == s ? c : dim(GOLD, 45), 0);
    // a burst: flashers and back panel, white against the colour
    if (t < burst_until) {
        unsigned f = (beat & 1) ? WHITE : c;
        lamp(ID_FLASH, FLASH_LAMP[0], f, 0);
        lamp(ID_FLASH + 1, FLASH_LAMP[1], (beat & 1) ? c : WHITE, 0);
        lamp(ID_BACK, BACK_LAMP, f, 0);
    } else {
        lamp_off(ID_FLASH, FLASH_LAMP[0]);
        lamp_off(ID_FLASH + 1, FLASH_LAMP[1]);
        lamp(ID_BACK, BACK_LAMP, dim(c, 40), 0);
    }
    // the fountain: a ripple outward after every burst, else a slow turn
    for (int k = 0; k < 3; k++) {
        long since = t - ripple_at - k * 150;
        bool on = since >= 0 && since < 300;
        if (ripple_at == 0 || t - ripple_at > 900) on = (beat / 4) % 3 == k;
        lamp(ID_FOUNTAIN + k, FOUNTAIN_LAMP[k], on ? c : dim(c, 15), 0);
    }
    // the shots: the ones still to make run in the family's colour, one after another
    int hot = (beat / 2) % NSHOT;
    for (int i = 0; i < NSHOT; i++) {
        if (phase == RESPECT && !made[i]) lamp(ID_SHOT + i, SHOT_LAMP[i], i == hot ? WHITE : c, 0);
        else if (phase == RESPECT) lamp(ID_SHOT + i, SHOT_LAMP[i], dim(GOLD, 35), 0);
        else if (phase == RING) lamp(ID_SHOT + i, SHOT_LAMP[i], i == hot ? GOLD : dim(CORLEONE, 50), 0);
        else if (phase == WON) lamp(ID_SHOT + i, SHOT_LAMP[i], FAMILY[(i + beat / 2) % NFAMILY].rgb, 0);
        else lamp_off(ID_SHOT + i, SHOT_LAMP[i]);
    }
    if (phase == DON) lamp(ID_DON, DON_LAMP, (beat & 1) ? WHITE : c, 0);
    else lamp_off(ID_DON, DON_LAMP);
    if (phase == RING) lamp(ID_RING, RING_LAMP, (beat & 1) ? WHITE : GOLD, 0);
    else lamp_off(ID_RING, RING_LAMP);
    lamp(ID_WINDOW, WINDOW_LAMP, phase >= RING ? WHITE : GOLD, phase >= RING ? 4 : 1);
    // the four shields: a family that fell is gold, the one you face beats, the rest wait
    for (int f = 0; f < NFAMILY; f++) {
        if (phase == WON) lamp(ID_SHIELD + f, FAMILY[f].shield, FAMILY[(f + beat / 3) % NFAMILY].rgb, 0);
        else if (phase == OPENING) lamp(ID_SHIELD + f, FAMILY[f].shield, t > 4600 + f * 300 ? FAMILY[f].rgb : 0, 0);
        else if (f < fam || phase == RING) lamp(ID_SHIELD + f, FAMILY[f].shield, GOLD, 0);
        else if (f == fam) lamp(ID_SHIELD + f, FAMILY[f].shield, (beat / (phase == DON ? 1 : 3)) & 1 ? c : dim(c, 25), 0);
        else lamp(ID_SHIELD + f, FAMILY[f].shield, dim(FAMILY[f].rgb, 20), 0);
    }
}

// The shaker: the game allows it one short pulse at a time, so a rumble is a run of them.
static int rumble_left;
static long rumble_at;
static void rumble(int pulses) { rumble_left = pulses; rumble_at = 0; }
static void rumbling()
{
    if (!rumble_left || jm_ms() < rumble_at) return;
    jm_coil(COIL_SHAKER, 0);
    rumble_left--;
    rumble_at = jm_ms() + 300;
}

// ---- the screen ---------------------------------------------------------------
static void say(const char *text)                  // the banner along the bottom
{
    jm_text(T_BANNER, text);
    jm_text_fade(T_BANNER, 0, 0);
    jm_text_fade(T_BANNER, 100, 350);
}

static void trophies()                             // a family that fell fades; the one you face is bright
{
    for (int f = 0; f < NFAMILY; f++) {
        bool down = phase >= RING || f < fam;
        jm_layer_fade(L_TROPHY + f, down ? 22 : f == fam ? 100 : 60, 600);
    }
}

// The screen every family is played on: the ring in its colour, its crest, the families still standing.
static void board()
{
    jm_layer(L_FRAME, "ktr_frame.png", JM_HOLD);
    for (int f = 0; f < NFAMILY; f++) {
        jm_layer(L_TROPHY + f, TROPHY[f], JM_HOLD);
        jm_layer_at(L_TROPHY + f, TROPHY_AT[f][0], TROPHY_AT[f][1], TROPHY_AT[f][2], TROPHY_AT[f][3]);
    }
    jm_layer_at(L_CREST, 3, 8, 21, 44);
    jm_layer_at(L_CALL, 5, 54, 17, 38);
    jm_layer_at(L_BANNER, 27, 81, 46, 17);
    jm_text_at(T_BANNER, 33, 86.5f, 34, 6.5f);
    jm_text_look(T_BANNER, FONT_LINE, PALE);
    jm_text_at(T_TOTAL_LABEL, 76, 76, 20, 4.5f);
    jm_text_look(T_TOTAL_LABEL, FONT_LINE, GOLD);
    jm_text(T_TOTAL_LABEL, "MODE TOTAL");
    jm_text_at(T_TOTAL, 75, 81.5f, 22, 8);
    jm_text_look(T_TOTAL, FONT_TOTAL, PALE);
    jm_text_count(T_TOTAL, jm_total(), jm_total(), 0);
    for (int l = T_BANNER; l <= T_TOTAL; l++) jm_text_under(l, L_FULL);    // a film clip covers them
    jm_text(T_LINE1, "");
    jm_text(T_LINE2, "");
    jm_text(T_TITLE, "");
}

static void total_to(long long from)               // the mode total rolls up to what it is now
{
    jm_text_count(T_TOTAL, from, jm_total(), 700);
}

static void next_family()
{
    char t[64];
    phase = RESPECT;
    phase_at = jm_ms();
    made_count = 0;
    don_hits = 0;
    for (int i = 0; i < NSHOT; i++) made[i] = false;
    jm_layer(L_BG, BG_FAMILY[fam], JM_LOOP);
    jm_layer(L_CREST, CREST[fam], JM_HOLD);
    jm_layer(L_CALL, MAKE[SHOTS_FOR_RESPECT - 1], JM_HOLD);
    jm_layer(L_BANNER, BANNER[fam], JM_HOLD);
    trophies();
    snprintf(t, sizeof t, "EARN THE RESPECT OF THE %s FAMILY", FAMILY[fam].name);
    say(t);
    jm_sound(FAMILY[fam].called);
    jm_log("family %d of %d: %s", fam + 1, NFAMILY, FAMILY[fam].name);
}

static void ring_is_lit()
{
    phase = RING;
    phase_at = jm_ms();
    jm_layer(L_BG, "ktr_ring.webm", JM_LOOP);
    jm_layer(L_CREST, "ktr_crest_don.webm", JM_HOLD);
    jm_layer(L_CALL, "ktr_scoop.webm", JM_LOOP);
    jm_layer(L_BANNER, "ktr_banner_ring.png", JM_HOLD);
    trophies();
    say("ALL FOUR FAMILIES ARE DOWN   KISS THE RING");
    jm_sound(SND_RING_LIT);
    jm_log("all four families are down: the ring is lit");
}

// The opening is over (played out, or a shot was made): the first family.
static void begin()
{
    jm_layer_off(L_FULL);
    board();
    fam = 0;
    next_family();
}

// The total screen: the window, the word, the count.  The finale ends on it, and so does a loss.
static void total_screen(const char *title, const char *line, long long from)
{
    for (int l = L_FRAME; l < L_ACCENT; l++) jm_layer_off(l);
    jm_text(T_BANNER, "");
    jm_text(T_TOTAL_LABEL, "");
    jm_text(T_LINE2, "");
    jm_layer(L_BG, "ktr_window.webm", JM_LOOP);
    jm_text(T_TITLE, title);
    jm_text_at(T_TITLE, 10, 5, 80, 15);
    jm_text_look(T_TITLE, FONT_TITLE, GOLD);
    jm_text_fade(T_TITLE, 0, 0);
    jm_text_fade(T_TITLE, 100, 600);
    jm_text(T_LINE1, line);
    jm_text_at(T_LINE1, 20, 21, 60, 6);
    jm_text_look(T_LINE1, FONT_LINE, PALE);
    jm_text_fade(T_LINE1, 100, 0);
    jm_layer(L_ACCENT, "ktr_total.webm", JM_HOLD);
    jm_layer_at(L_ACCENT, 26, 54, 48, 26);
    jm_text_at(T_TOTAL, 20, 80, 60, 15);
    jm_text_look(T_TOTAL, FONT_TOTAL, PALE);
    jm_text_count(T_TOTAL, from, jm_total(), 4000);
    shown_total_at = jm_ms();
}

// ---- the mode's moments -------------------------------------------------------
static void start()
{
    phase = OPENING;
    phase_at = 0;
    cue = 0;
    fam = 0;
    don_hit_at = -10000;
    burst_until = ripple_at = shown_total_at = 0;
    rumble_left = 0;
    for (unsigned i = 0; i < sizeof dead / sizeof *dead; i++) dead[i] = false;
    jm_panel(0);
    jm_layer(L_BG, "ktr_black.png", JM_HOLD);
    jm_layer(L_FULL, "ktr_office.webm", JM_HOLD);          // the Don's office
    jm_layer_fade(L_FULL, 0, 0);
    jm_layer_fade(L_FULL, 100, 500);
    lamps();
}

// The opening and the finale: one cue after another, by the clock.
static void tick()
{
    long t = jm_ms() - phase_at;
    rumbling();
    if (phase == OPENING) {
        if (cue == 0 && t >= 2300) {                       // the kiss on the Don's hand
            cue++;
            jm_layer(L_FULL, "ktr_kiss.webm", JM_ONCE);
            jm_layer(L_BG, "ktr_ring.webm", JM_LOOP);      // the ring is under it when it clears
            jm_layer(L_FRAME, "ktr_frame.png", JM_HOLD);
            jm_sound(SND_OPEN_BELL);
            jm_coil(COIL_TOPPER, 0);
            burst(900);
        }
        if (cue == 1 && t >= 3500) {
            cue++;
            jm_sound(SND_OPEN);
            jm_text(T_LINE1, "FOUR FAMILIES STAND BETWEEN YOU AND THE RING");
            jm_text_at(T_LINE1, 30, 80, 40, 6);
            jm_text_look(T_LINE1, FONT_LINE, PALE);
            jm_text_fade(T_LINE1, 0, 0);
            jm_text_fade(T_LINE1, 100, 500);
        }
        for (int f = 0; f < NFAMILY; f++)                  // the four families, named one by one
            if (cue == 2 + f && t >= 4600 + f * 300) {
                cue++;
                static const float AT[NFAMILY] = { 2.5f, 14.5f, 73.5f, 85.5f };
                jm_layer(L_TROPHY + f, TROPHY[f], JM_HOLD);
                jm_layer_at(L_TROPHY + f, AT[f], 30, 12, 34);
                jm_layer_fade(L_TROPHY + f, 0, 0);
                jm_layer_fade(L_TROPHY + f, 100, 350);
                jm_sound(SND_NAMED);
            }
        if (cue == 2 + NFAMILY && t >= 6000) {
            cue++;
            jm_sound(SND_OPEN_RULES);
            jm_text(T_LINE2, "EARN THEIR RESPECT   TAKE DOWN EVERY DON");
            jm_text_at(T_LINE2, 30, 88, 40, 6);
            jm_text_look(T_LINE2, FONT_LINE, GOLD);
            jm_text_fade(T_LINE2, 0, 0);
            jm_text_fade(T_LINE2, 100, 500);
        }
        if (cue == 3 + NFAMILY && t >= 8300) {             // the four glide to where they wait
            cue++;
            for (int f = 0; f < NFAMILY; f++)
                jm_layer_move(L_TROPHY + f, TROPHY_AT[f][0], TROPHY_AT[f][1], TROPHY_AT[f][2], TROPHY_AT[f][3], 700);
            jm_text_fade(T_LINE1, 0, 500);
            jm_text_fade(T_LINE2, 0, 500);
        }
        if (cue == 4 + NFAMILY && t >= 9100) begin();
    } else if (phase == WON) {
        if (cue == 0 && t >= 1300) {                       // the window, and the ring is yours
            cue++;
            total_screen("THE RING IS YOURS", "ALL FOUR FAMILIES KISSED THE RING", before_ring);
            jm_layer_off(L_ACCENT);                        // the total comes a moment later
            jm_text_count(T_TOTAL, before_ring, before_ring, 0);
            jm_text_fade(T_TOTAL, 0, 0);
            shown_total_at = 0;
            jm_sound(SND_CHAMPION);
            jm_coil(COIL_KNOCKER, 0);
        }
        if (cue == 1 && t >= 3600) {
            cue++;
            jm_layer(L_ACCENT, "ktr_total.webm", JM_HOLD);
            jm_layer_at(L_ACCENT, 26, 54, 48, 26);
            jm_text_fade(T_TOTAL, 100, 300);
            jm_text_count(T_TOTAL, before_ring, jm_total(), 4500);
            jm_sound(SND_TALLY);
            shown_total_at = jm_ms();
        }
        if (cue == 2 && t >= 8200) {                       // the count lands
            cue++;
            jm_coil(COIL_KNOCKER, 0);
            rumble(3);
            burst(1500);
        }
        if (cue == 3 && t >= 9800) { cue++; jm_sound(SND_WELL_DONE); }
        if (cue == 4 && t >= 12500) { cue++; jm_end(); return; }
    }
    lamps();
}

static int shot(const char *sw)
{
    if (phase == WON) {                                    // the families pay their tribute while the total counts
        for (int i = 0; i < NSHOT; i++)
            if (jm_is(sw, SHOT[i])) { jm_score(TRIBUTE_VALUE); burst(300); }
        return JM_TAKEN;
    }
    if (phase == OPENING) {
        bool is_shot = false;
        for (int i = 0; i < NSHOT; i++) is_shot |= jm_is(sw, SHOT[i]);
        if (!is_shot) return JM_TAKEN;
        begin();                                           // a shot made: straight to the first family, and it counts
    }
    if (phase == RING) {
        if (!jm_is(sw, RING_SW)) return JM_TAKEN;
        before_ring = jm_total();
        long long pay = before_ring > RING_FLOOR ? before_ring : RING_FLOOR;
        jm_score(pay);
        phase = WON;
        phase_at = jm_ms();
        cue = 0;
        jm_layer(L_FULL, "ktr_kiss.webm", JM_ONCE);        // the kiss
        jm_sound(SND_RING);
        rumble(4);
        jm_coil(COIL_TOPPER, 0);
        burst(2500);
        jm_log("KISSED THE RING: %lld, mode total %lld", pay, jm_total());
        lamps();
        return JM_TAKEN;
    }
    if (phase == DON) {
        if (!jm_is(sw, DON_SW[0]) && !jm_is(sw, DON_SW[1])) return JM_TAKEN;
        if (jm_ms() - don_hit_at < 700) return JM_TAKEN;      // the Don's two switches see one hit
        don_hit_at = jm_ms();
        don_hits++;
        long long from = jm_total();
        if (don_hits < DON_HITS) {
            jm_score(DON_HIT_VALUE * (fam + 1));
            jm_sound(SND_DON_HIT);
            jm_layer(L_ACCENT, "ktr_pulse.webm", JM_ONCE);
            rumble(1);
            burst(700);
            say("ONE MORE");
            jm_log("Don %s hit %d of %d", FAMILY[fam].name, don_hits, DON_HITS);
        } else {
            jm_score(DON_DOWN_VALUE * (fam + 1));
            jm_layer(L_FULL, DOWN[fam], JM_ONCE);          // that family's end, as the film has it
            jm_layer(L_X, "ktr_x.webm", JM_ONCE);          // and its crest crossed out
            jm_layer_at(L_X, TROPHY_AT[fam][0], TROPHY_AT[fam][1], TROPHY_AT[fam][2], TROPHY_AT[fam][3]);
            jm_sound(SND_DON_DOWN);
            jm_sound(SND_GUN);
            jm_sound(FAMILY[fam].bell);
            jm_sound(FAMILY[fam].down);
            rumble(3);
            jm_coil(COIL_KNOCKER, 0);
            jm_coil(COIL_TOPPER, 0);
            burst(2200);
            jm_log("the %s family is down, mode total %lld", FAMILY[fam].name, jm_total());
            fam++;
            jm_multiball(4, 10);                                // the balls back up to four
            if (fam == 2) jm_sound(SND_HALFWAY);
            if (fam < NFAMILY) next_family();
            else ring_is_lit();
        }
        total_to(from);
        lamps();
        return JM_TAKEN;
    }
    for (int i = 0; i < NSHOT; i++) {
        if (!jm_is(sw, SHOT[i])) continue;
        long long from = jm_total();
        if (made[i]) { jm_score(UNLIT_VALUE); total_to(from); return JM_TAKEN; }
        made[i] = true;
        made_count++;
        jm_score(SHOT_VALUE * (fam + 1) * made_count);
        jm_sound(SND_SHOT[(made_count - 1) & 3]);
        jm_layer(L_ACCENT, "ktr_pulse.webm", JM_ONCE);
        burst(500);
        jm_log("%s: respect %d of %d from the %s family", sw, made_count, SHOTS_FOR_RESPECT, FAMILY[fam].name);
        if (made_count >= SHOTS_FOR_RESPECT) {
            char t[64];
            phase = DON;
            phase_at = jm_ms();
            jm_layer(L_CALL, "ktr_takedown.webm", JM_LOOP);
            snprintf(t, sizeof t, "TAKE DOWN DON %s", FAMILY[fam].name);
            say(t);
            jm_sound(SND_DON_LIT);
            jm_sound(SND_DON_CALL);
            jm_log("Don %s is lit", FAMILY[fam].name);
        } else jm_layer(L_CALL, MAKE[SHOTS_FOR_RESPECT - made_count - 1], JM_HOLD);
        total_to(from);
        lamps();
        return JM_TAKEN;
    }
    return JM_TAKEN;
}

static void end(const char *why)
{
    jm_log("over (%s): %s, %d of %d families down, %lld points", why, phase == WON ? "WON" : "not won",
           fam, NFAMILY, jm_total());
    jm_layer_off(L_FULL);
    if (phase == WON) {
        if (!shown_total_at) total_screen("THE RING IS YOURS", "ALL FOUR FAMILIES KISSED THE RING", before_ring);
        jm_linger(jm_ms() - shown_total_at > 4500 ? 2500 : 6000);
        return;
    }
    char line[64];
    snprintf(line, sizeof line, "%d OF %d FAMILIES DOWN", fam, NFAMILY);
    total_screen("KISS THE RING", line, 0);
    jm_sound(SND_TALLY);
    jm_sound(SND_LOST);
    jm_linger(7000);
}

JM_REGISTER({ .api = JM_API, .start = start, .shot = shot, .tick = tick, .end = end });
