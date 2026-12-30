/* jjp_cards.c - PAD-2496: what a Co-op or Teams game has besides its result, and a handicap level's own ball save.
 *
 * Included by jjpmodes.c after co-op (it uses its co_ names).  title.cfg:
 *   awards = on | <key>[: words], ...      cards after the game's result, 3.5 s each: who had the most of what
 *   characters = on, character1..8 = <name> | <ability> | <line>
 *                                          each player picks one at their first ball, on the mode list's panel
 *   handicap_ball_save = <six numbers>     seconds a level adds to the game's own ball save, or takes off it
 * tools/jjp_emu/mkjjpmodes.py has the words and sums (AWARDS, ABILITIES, award_won); every maker's runtime works them
 * out the same way.  MODES.md "Awards and characters". */

#define PADCARDS_SAY lg
#define PADCARDS_GAME co_game
#include "padcards.h"                     /* the words, the counts, who won, the characters: as every maker's */
static int cd_ball_p, cd_valid, cd_save_done; static long cd_ball_at, cd_valid_at;   /* the ball in play now */

static void cd_draw_award(float W, float H, void *ft, void *fl)
{
    int i = aw_qi - 1;
    if (i < 0 || i >= aw_qn) return;
    gx_text_box(ft, 0xffd040ff, W * 0.05f, H * 0.10f, W * 0.9f, H * 0.14f, aw_q[i].title);
    gx_text_box(fl, 0xffffffff, W * 0.10f, H * 0.34f, W * 0.8f, H * 0.20f, aw_q[i].who);
    gx_text_box(fl, 0xb4b4b4ff, W * 0.10f, H * 0.62f, W * 0.8f, H * 0.11f, aw_q[i].count);
    if (*aw_q[i].name) gx_text_box(fl, 0xffd040ff, W * 0.10f, H * 0.78f, W * 0.8f, H * 0.10f, aw_q[i].name);
}

/* ---- the characters: the mode list's panel, buttons and time (jjp_rules.c) ---- */
static int cr_wanted(void) { return co_on && cr_on; }
static void cr_head(void)
{
    cr_title(sel.title, sizeof sel.title, sel.chars, sel.row[sel.at]);
}
static void cr_take(void)
{
    const cr_t *c = &cr[sel.row[sel.at]];
    cr_pick[sel.chars] = sel.row[sel.at];
    lg("characters: player %d is %s (%s)", sel.chars, c->name, AB_KEYS[c->ability]);
    sel_close(NULL);
}
/* a player of a co-op or teams game with none yet, their ball still waiting to be launched */
static void cr_consider(int ig)
{
    if (!cr_wanted() || !cr_n || !ig || !co_game || !co_installed || !sel_ok || cd_valid || !co_num || co_num() < 2) return;
    int p = co_up ? co_up() : 0;
    if (p < 1 || p > 4 || cr_pick[p] >= 0 || sel_open || any_ours_running() || vmp_on_any() || (hb.on && hb.m)) return;
    long t = now_ms();
    memset(&sel, 0, sizeof sel);
    sel.n = cr_free(sel.row);
    for (int i = 0; i < sel.n; i++) snprintf(sel.label[i], sizeof sel.label[0], "%s", cr[sel.row[i]].name);
    sel.chars = p;
    cr_head();
    sel.opened = t; sel.until = t + CR_MS;
    sel.l_was = btn_l() & 0xff; sel.r_was = btn_r() & 0xff;
    __atomic_store_n(&sel_open, 1, __ATOMIC_SEQ_CST);
    lg("characters: player %d picks from %d", p, sel.n);
}

/* ---- the ball in play: its length, and the game's own ball save ---- */
static int cd_hk_valid(void *a)
{
    (void)a;
    if (!pf_forcing && !cd_valid) { cd_valid_at = now_ms(); cd_valid = 1; lg("co-op: the ball is on the playfield"); }
    return 0;
}
static void cd_ball(int on)
{
    if (on) { cd_ball_p = co_up ? co_up() : hc_player(); cd_ball_at = now_ms(); cd_valid = 0; cd_save_done = 0; return; }
    if (cd_ball_at) cd_count(AW_BALL, cd_ball_p, (now_ms() - cd_ball_at) / 1000);
    cd_ball_at = 0;
}
/* The game's own ball save, longer or shorter by the player's level and character: once a ball, when it is seen to run;
 * or, where the game gives none, started 2 s into the ball.  The engine keeps one saver: a request raises it and
 * mb_kill_ballsaver stops it, so a shorter one is stopped and asked for again. */
static void cd_save_tick(int ig)
{
    if (!ig || !cd_ball_at || cd_save_done || !ball_api() || ch_draining) return;
    if (names_waiting()) return;                            /* PAD-2690: a player's name may bring their level */
    int p = hc_player(), add = hc_save[hc_level(p) + 3] + (cd_ability(p) == AB_SAVE ? CR_SAVE : 0);
    if (!add) { if (cd_valid) cd_save_done = 1; return; }
    if (sel_open || (cr_wanted() && cr_n && co_game && !cd_valid && cr_pick[p] < 0)) return;      /* the pick may change it */
    if (any_ours_running()) { cd_save_done = 1; return; }                       /* the saver may be ours */
    int cs = saver_now(), bip = balls_in_play();
    if (bip < 1 || (cs <= 0 && (add < 0 || !cd_valid || now_ms() - cd_valid_at < 2000))) return;
    cd_save_done = 1;
    int want = cs + add * 100;
    if (want < 0) want = 0;
    if (want < cs && !mb_kill_saver) { lg("ball save: this game's cannot be cut short"); return; }
    if (want < cs) mb_kill_saver();
    if (want) mb_request(bip, want);
    lg("ball save: player %d's is %d s, the game's own %d s and %+d (now %d s)", p, want / 100, cs / 100, add, saver_now() / 100);
}

static void cd_install(void)
{
    int save = 0;
    for (int i = 0; i < 7; i++) if (hc_save[i]) save = 1;
    cd_ready(co_on);
    if (cr_on || save) rules_on = 1;      /* PAD-2745: both are kept on the tick, so it runs with no mode of ours too */
    if (cr_on || save) hook_add("HookValidPlayfield_", (void *)cd_hk_valid, "pad ball launched");
    if (aw_n || cr_on || save) lg("co-op: %d award(s), %d character(s)%s", aw_n, cr_on ? cr_n : 0, save ? "; the handicap changes the ball save" : "");
}
