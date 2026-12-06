// Kiss the Ring - the final wizard mode Godfather never got (PAD-1948).
//
// JJP shipped its narrator lines, its music, two "bad guy hit" fanfares and its
// art, and no rules.  These rules are ours, built from what is in the game:
//
//   A 4-ball multiball with no clock.  The four other families stand between
//   you and the ring, one at a time: Tattaglia, Cuneo, Stracci, then Barzini.
//     1. EARN THEIR RESPECT: make 3 of the 5 lit shots (left ramp, upper loop,
//        both orbits, the scoop).  Each pays more than the one before.
//     2. HIT THE DON: the bad guy lights.  Two hits bring the family down
//        (the game's two Kiss the Ring fanfares), and the balls come back
//        up to four with a short ball save.
//   With all four families down the scoop lights: KISS THE RING.  It pays
//   the mode's whole total again, and the mode is won.
//   One ball left ends it, as any multiball.
//
// Its settings (how it starts, its music, its screen) are in kiss_the_ring.mode.
// The block between the two "title's names" lines is all that names this
// game's switches, lamps, sounds and pictures.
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
#define NFAMILY 4
static const struct family {
    const char *name, *shield, *called, *down, *video;
    unsigned rgb;
} FAMILY[NFAMILY] = {
    { "TATTAGLIA", "ls_tattaglia_shield_bad_guys", "se_VO_GF_Narrator_TheTattaglias_1",
      "se_VO_GF_Narrator_YouHaveOurRespect", "ktr_family_1.webm", 0x2060ff },
    { "CUNEO", "ls_cuneo_shield_bad_guys", "se_VO_GF_Narrator_TheCuneos_1",
      "se_VO_GF_Narrator_CuneoCapoIsDead1", "ktr_family_2.webm", 0x20c040 },
    { "STRACCI", "ls_stracci_shield_bad_guys", "se_VO_GF_Narrator_StracciFamily1",
      "se_VO_GF_Narrator_StracciCapoIsDown1", "ktr_family_3.webm", 0xc040ff },
    { "BARZINI", "ls_barzini_shield_bad_guys", "se_VO_GF_Narrator_TheBarzini_1",
      "se_VO_GF_Narrator_BarzinniCapoIsDown1", "ktr_family_4.webm", 0xff2020 },
};
static const char *const RING_VIDEO = "ktr_ring.webm";
static const char *const SND_SHOT[4] = { "se_Fanfare_WizardMode_Honor_ShotMade_1", "se_Fanfare_WizardMode_Honor_ShotMade_2",
                                         "se_Fanfare_WizardMode_Honor_ShotMade_3", "se_Fanfare_WizardMode_Honor_ShotMade_4" };
static const char *const SND_DON_LIT = "se_Fanfare_WizardMode_Honor_ScoopIsLit";
static const char *const SND_DON_HIT = "se_Fanfare_WizardMode_KissTheRing_BadGuyHit_1";
static const char *const SND_DON_DOWN = "se_Fanfare_WizardMode_KissTheRing_BadGuyHit_2";
static const char *const SND_HALFWAY = "se_VO_GF_Narrator_KissTheRing2";
static const char *const SND_RING_LIT = "se_VO_GF_Narrator_KissTheRing3";
static const char *const SND_RING = "se_Fanfare_WizardMode_Honor_ScoopCollected";
static const char *const SND_CHAMPION = "se_VO_GF_Narrator_KissTheRingChampion1";
// ---- end of this title's names ---------------------------------------------

#define SHOTS_FOR_RESPECT 3
#define DON_HITS 2
#define GOLD 0xffd000
static const long long SHOT_VALUE = 2000000, UNLIT_VALUE = 250000, DON_HIT_VALUE = 10000000,
                       DON_DOWN_VALUE = 25000000, RING_FLOOR = 100000000;

enum { RESPECT, DON, RING, WON };
static int phase, fam, made_count, don_hits;
static bool made[NSHOT];
static long don_hit_at;

static void show()
{
    char t[64];
    if (phase == RESPECT) {
        int left = SHOTS_FOR_RESPECT - made_count;
        snprintf(t, sizeof t, "%s   %d SHOT%s TO THE DON", FAMILY[fam].name, left, left == 1 ? "" : "S");
    } else if (phase == DON) {
        int left = DON_HITS - don_hits;
        snprintf(t, sizeof t, "HIT DON %s   %d TO GO", FAMILY[fam].name, left);
    } else if (phase == RING) snprintf(t, sizeof t, "KISS THE RING");
    else snprintf(t, sizeof t, "THE RING IS YOURS");
    jm_title(t);
}

static void lamps()
{
    for (int i = 0; i < NSHOT; i++) {
        if (phase == RESPECT && !made[i]) jm_lamp(SHOT_LAMP[i], GOLD, 3);
        else jm_lamp_off(SHOT_LAMP[i]);
    }
    if (phase == DON) jm_lamp(DON_LAMP, FAMILY[fam].rgb, 8);
    else jm_lamp_off(DON_LAMP);
    if (phase == RING) jm_lamp(RING_LAMP, 0xffffff, 8);
    else if (phase != RESPECT) jm_lamp_off(RING_LAMP);
    for (int f = 0; f < NFAMILY; f++) {
        if (f < fam || phase >= RING) jm_lamp(FAMILY[f].shield, GOLD, 0);          // a family that kissed the ring
        else if (f == fam) jm_lamp(FAMILY[f].shield, FAMILY[f].rgb, phase == DON ? 8 : 2);
        else jm_lamp_off(FAMILY[f].shield);
    }
}

static void next_family()
{
    phase = RESPECT;
    made_count = 0;
    don_hits = 0;
    for (int i = 0; i < NSHOT; i++) made[i] = false;
    jm_video(FAMILY[fam].video);
    jm_log("family %d of %d: %s", fam + 1, NFAMILY, FAMILY[fam].name);
}

static void start()
{
    fam = 0;
    don_hit_at = -10000;
    next_family();
    jm_lamp(WINDOW_LAMP, GOLD, 1);
    show();
    lamps();
}

static int shot(const char *sw)
{
    if (phase == WON) return JM_TAKEN;
    if (phase == RING) {
        if (!jm_is(sw, RING_SW)) return JM_TAKEN;
        long long pay = jm_total() > RING_FLOOR ? jm_total() : RING_FLOOR;
        jm_score(pay);
        jm_sound(SND_RING);
        jm_sound(SND_CHAMPION);
        phase = WON;
        jm_log("KISSED THE RING: %lld, mode total %lld", pay, jm_total());
        show();
        lamps();
        jm_end();
        return JM_TAKEN;
    }
    if (phase == DON) {
        if (!jm_is(sw, DON_SW[0]) && !jm_is(sw, DON_SW[1])) return JM_TAKEN;
        if (jm_ms() - don_hit_at < 700) return JM_TAKEN;      // the Don's two switches see one hit
        don_hit_at = jm_ms();
        don_hits++;
        if (don_hits < DON_HITS) {
            jm_score(DON_HIT_VALUE * (fam + 1));
            jm_sound(SND_DON_HIT);
            jm_log("Don %s hit %d of %d", FAMILY[fam].name, don_hits, DON_HITS);
        } else {
            jm_score(DON_DOWN_VALUE * (fam + 1));
            jm_sound(SND_DON_DOWN);
            jm_sound(FAMILY[fam].down);
            jm_log("the %s family is down, mode total %lld", FAMILY[fam].name, jm_total());
            fam++;
            jm_multiball(4, 10);                                // the balls back up to four
            if (fam == 2) jm_sound(SND_HALFWAY);
            if (fam < NFAMILY) next_family();
            else {
                phase = RING;
                jm_video(RING_VIDEO);
                jm_sound(SND_RING_LIT);
                jm_log("all four families are down: the ring is lit");
            }
        }
        show();
        lamps();
        return JM_TAKEN;
    }
    for (int i = 0; i < NSHOT; i++) {
        if (!jm_is(sw, SHOT[i])) continue;
        if (made[i]) { jm_score(UNLIT_VALUE); return JM_TAKEN; }
        made[i] = true;
        made_count++;
        jm_score(SHOT_VALUE * (fam + 1) * made_count);
        jm_sound(SND_SHOT[(made_count - 1) & 3]);
        jm_log("%s: respect %d of %d from the %s family", sw, made_count, SHOTS_FOR_RESPECT, FAMILY[fam].name);
        if (made_count >= SHOTS_FOR_RESPECT) {
            phase = DON;
            jm_sound(SND_DON_LIT);
            jm_sound(FAMILY[fam].called);
            jm_log("Don %s is lit", FAMILY[fam].name);
        }
        show();
        lamps();
        return JM_TAKEN;
    }
    return JM_TAKEN;
}

static void end(const char *why)
{
    jm_log("over (%s): %s, %d of %d families down, %lld points", why, phase == WON ? "WON" : "not won",
           fam, NFAMILY, jm_total());
}

JM_REGISTER({ .api = JM_API, .start = start, .shot = shot, .end = end });
