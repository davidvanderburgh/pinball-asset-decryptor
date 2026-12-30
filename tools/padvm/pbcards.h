/* PAD-2496: a Co-op or Teams game's awards and characters on Pinball Brothers' games, and the game's own ball save,
 * longer or shorter by a player's level and character. pbmodes.h includes it after pbselect.h, whose list the characters
 * are picked from; the words, counts and winners are tools/jjp_emu/padcards.h's, the same as every maker's. */

static struct { int up, over, saved; double at; } CD;            /* the ball in play: whose, ended, its save done, since when */

/* points of a mode of ours, for the player up */
static long cd_pts(long v)
{
    return v > 0 && cd_ability(*PM.player_up) == AB_POINTS ? v * CR_POINTS : v;
}

/* mode m starting, after pl_levels: its values for the player's character */
static void cd_levels(pm_mode_t *m, int up)
{
    const cr_t *c = cr_of(up);
    if (cr_on && (m->hc_off || !(PL.hc_on || PL.df_on))) {        /* nothing scaled them: as written, not as last played */
        m->seconds = m->b_seconds; m->complete = m->b_complete; m->start_count = m->b_start_count; m->ball_save = m->b_ball_save;
    }
    if (!c || c->ability == AB_NONE) return;
    if (!m->hc_off) {
        m->seconds = cd_scale(m->seconds, up, 0);
        m->complete = cd_scale(m->complete, up, 1);
    }
    if (c->ability == AB_MODE_SAVE && m->ball_save < CR_SAVE) m->ball_save = CR_SAVE;
    say("modes: \"%s\": %s (%s): %d s, shots to finish %d, ball save %d s", m->title, c->name, AB_KEYS[c->ability],
        m->seconds, m->complete, m->ball_save);
}

static int cr_wanted(void)
{
    return cr_on && cr_n && CO.game && PB.btn[0] >= 0 && PB.btn[1] >= 0 && PB.btn[2] >= 0;
}

/* A player of a co-op or teams game with no character yet picks one while their ball waits to be launched. */
static void cr_consider(int live, int up, int pf)
{
    if (!cr_wanted() || !live || pf || CO.players < 2 || up < 1 || up > 4 || cr_pick[up] >= 0) return;
    if (PB.menu_i >= 0 || PL.open || PR.open || playing || pm_any()) return;
    double now = now_s();
    PB_L.n = cr_free(PB_L.mode);
    if (PB_L.n > PB_MITEMS) PB_L.n = PB_MITEMS;
    char rows[PB_MITEMS * 20] = "";
    for (int a = 0, o = 0; a < PB_L.n; a++) {
        snprintf(PB_L.item[a], sizeof PB_L.item[a], "%s", cr[PB_L.mode[a]].name);
        o += snprintf(rows + o, sizeof rows - (size_t)o, "%s%s", a ? ", " : "", PB_L.item[a]);
    }
    if (PM.sh && PM.sh->co_on) { PM.sh->co_on = 0; PM.sh->seq++; }     /* the list says whose ball it is */
    SEL.chars = SEL.up = up;
    PB.menu_k = PB.menu_sel = PB.menu_held = 0;
    PB.menu_secs = CR_MS / 1000;
    PB.menu_dead = now + PB.menu_secs;
    PB.menu_last = now;
    cr_title(PB_L.title, sizeof PB_L.title, up, PB_L.mode[0]);
    PB.menu_i = PB_LIST;
    pb_menu_share();
    say("characters: player %d picks from %s", up, rows);
}

/* The game's own ball save: once a ball, when it runs; or, where the game gives none, started 2 s into the ball. */
static void cd_save_tick(int live, int up)
{
    if (!live || CD.saved || CD.over || PR.game || up < 1 || up > 4) return;
    if (names_waiting()) return;                                  /* PAD-2690: a player's name may bring their level */
    int add = pl_hc_save[pl_hc(up) + 3] + (cd_ability(up) == AB_SAVE ? CR_SAVE : 0);
    if (!add) { if (CD.at > 0) CD.saved = 1; return; }
    if (SEL.chars || (cr_wanted() && CO.players >= 2 && cr_pick[up] < 0)) return;      /* the pick may change it */
    for (int i = 0; i < PM.n; i++) if (PM.m[i].on && PM.m[i].save_ours) return;        /* it is a mode's of ours just now */
    uint8_t *t = pm_save_timer();
    int own = t ? *t : 0;
    if (!own && (add < 0 || CD.at <= 0 || now_s() - CD.at < 2)) return;
    CD.saved = 1;
    int want = own + add;
    want = want < 0 ? 0 : want > 250 ? 250 : want;
    if (own) *t = (uint8_t)want;                                  /* (0: the game's own tick ends it) */
    else if (PM.save_add) PM.save_add((unsigned)want);
    else { say("ball save: the cfg has no place for it"); return; }
    say("ball save: player %d's is %d s, the game's own %d s and %+d", up, want, own, add);
}

/* each pm_tick, before co_tick: the ball in play, its length, the pick and the save */
static void cd_tick(int live, int up, int pf, int new_ball)
{
    double now = now_s();
    if (CD.at > 0 && (!live || new_ball)) { cd_count(AW_BALL, CD.up, (long long)(now - CD.at)); CD.at = 0; CD.over = 1; }
    if (new_ball) { CD.at = 0; CD.over = CD.saved = 0; }
    if (live && pf && CD.at <= 0 && !CD.over) { CD.at = now; CD.up = up; }
    if (SEL.chars && PB.menu_i == PB_LIST && live && pf && up == SEL.chars) {
        say("characters: the ball is in play");
        pb_menu_close(1);
    }
    cr_consider(live, up, pf);
    cd_save_tick(live, up);
}
