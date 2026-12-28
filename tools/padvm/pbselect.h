/* PAD-2493: Stern's bigger rules on Pinball Brothers: a mode that runs on after its ball (ends_on = clock), and the list
 * a start shot opens when it has met the starts of modes that are picked (starts_on = select).  MODES.md says what each
 * means; tools/spooky_emu/modes/proc/padmodes_proc.py is the same rules on American Pinball.  Every function here runs on
 * the game's own thread, in pm_tick. */
static void pm_end(int i, int result, const char *why);
static int pm_eligible(int i);
static const char *pm_blocked(pm_mode_t *m, int up);

static int pm_any(void)
{
    for (int i = 0; i < PM.n; i++) if (PM.m[i].on) return 1;
    return 0;
}

/* ---- what a running mode has of the game's, taken and given back (at its start and end, and around a ball's end) */
static void pm_lamps_take(pm_mode_t *m, double now)
{
    for (int k = 0; k < m->nlamps; k++) {
        int l = m->lamps[k];
        m->saved[k] = (int)PM.lamp_modes[l];
        if (PM.lamp_colors) m->saved_rgb[k] = ac_orig(0, l);       /* PAD-2138: the game's, never remapped twice */
        if (PM.leff_modes && PM.leff_colors) {
            m->saved_leff[k] = PM.leff_modes[l];
            m->saved_leff_rgb[k] = ac_orig(1, l);
        }
        pm_lamp_paint(m, k, now, 1);
    }
}

static void pm_lamps_back(pm_mode_t *m)
{
    for (int k = 0; k < m->nlamps; k++) {
        int l = m->lamps[k], pat = k >= m->nl0 ? m->shot_pat : m->r.pat;
        int colour = k >= m->nl0 ? m->shot_has_rgb : m->has_rgb;
        if ((colour || pat == PMR_PULSE || pat == PMR_CHASE) && PM.lamp_colors) ac_put(0, l, m->saved_rgb[k]);   /* PAD-2138 */
        PM.lamp_set((unsigned)l, (unsigned)m->saved[k]);
        if (PM.leff_modes && PM.leff_colors) {
            PM.leff_modes[l] = m->saved_leff[k];
            ac_put(1, l, m->saved_leff_rgb[k]);
        }
    }
}

/* the coil it holds and its ball save */
static void pm_hands_back(pm_mode_t *m, double now)
{
    if (m->hold_coil >= 0 && now < m->hold_end && PM.sol_stop) {
        PM.sol_stop((unsigned)m->hold_coil);
        say("modes: coil %d let go", m->hold_coil);
    }
    /* our ball save ends with us: the game's timer goes back to what it had of its own (its timer stands still at
     * times, so it is not counted against the clock), unless the game raised it past all of that */
    if (m->save_ours && PM.tm_running && PM.ball_save_mode) {
        uint8_t *t = pm_save_timer();
        int own = m->save_pre - (int)(now - m->save_t0);
        if (own < 0) own = 0;
        if (!t) say("modes: the game's ball save had already ended");
        else if (*t <= m->save_pre + m->save_ours + 1) {
            *t = (uint8_t)(own < *t ? own : *t);
            say("modes: the ball save ends with the mode%s", own ? " (the game's own runs on)" : "");
        } else say("modes: the game's own ball save runs on (the game raised it to %d s)", *t);
    }
    m->save_ours = 0;
    m->hold_end = 0;
}

/* ---- ends_on = clock */
static int pm_carries(int i, double now)
{
    pm_mode_t *m = &PM.m[i];
    return m->ends_kind == PM_ENDS_CLOCK && m->clock && m->t_end > now && !(playing && play_mode == i);
}

/* mode i's ball is over and its clock is not: it waits for the next ball, everything of the game's given back */
static void pm_carry(int i, const char *why, double now)
{
    pm_mode_t *m = &PM.m[i];
    m->carried = 1;
    if (m->mb_phase == 2) m->mb_phase = 0;                         /* its multiball is over: it goes on with one ball */
    m->one_ball = m->mb_phase != 1;
    m->mb_seen = m->mb_told = 0;
    m->one_since = 0;
    pm_lamps_back(m);
    px_end(i);
    pm_hands_back(m, now);
    if (PM.music_of == i) pm_music_next();
    if (PB.menu_i == i) pb_menu_close(0);
    say("modes: %s: %s and it runs on, %d s left (ends_on = clock)", m->title, why, (int)(m->t_end - now + 0.999));
    if (!PM.sh) return;
    int next = pm_newest();
    if (next >= 0) { pm_panel(next); return; }
    PM.sh->on = PM.sh->running = 0;
    PM.sh->seq++;
}

/* the ball is over (*why*): the modes end, the newest first, but for those whose clock is what ends them */
static void pm_ball_over(const char *why)
{
    uint32_t seen = 0;
    double now = now_s();
    for (;;) {
        int i = -1;
        for (int j = 0; j < PM.n; j++)
            if (PM.m[j].on && !PM.m[j].carried && !(seen >> j & 1) && (i < 0 || PM.m[j].order > PM.m[i].order)) i = j;
        if (i < 0) return;
        seen |= 1u << i;
        if (pm_carries(i, now)) pm_carry(i, why, now);
        else pm_end(i, 3, why);
    }
}

/* a ball is up: the modes that waited for it go on, the oldest first, or end when it is another player's */
static void pm_carry_on(int up)
{
    double now = now_s();
    for (;;) {
        int i = -1;
        for (int j = 0; j < PM.n; j++)
            if (PM.m[j].on && PM.m[j].carried && (i < 0 || PM.m[j].order < PM.m[i].order)) i = j;
        if (i < 0) return;
        pm_mode_t *m = &PM.m[i];
        if (up != m->run_up) {
            char why[32];
            snprintf(why, sizeof why, "player %d is up", up);
            pm_end(i, 3, why);
            continue;
        }
        if (now >= m->t_end) { pm_end(i, 2, "time"); continue; }
        m->carried = 0;
        say("modes: %s: goes on in the new ball, %d s left", m->title, (int)(m->t_end - now + 0.999));
        pm_lamps_take(m, now);
        px_apply();                                               /* hold_ball held the last ball, not this one */
        if (pm_music_file(m)[0]) pm_music_play(i);
        if (PM.sh) PM.sh->runs[i]++;
        pm_panel(pm_newest());
    }
}

/* ---- starts_on = select */
static struct {
    int nw, wmode[PM_MAX], wfrom[PM_MAX], wsw;                    /* the starts earned this tick */
    char wwhy[PM_MAX][80];
    int from[PB_MITEMS], sw, up;                                  /* the open list's (its rows: PB_L) */
    char why[PB_MITEMS][80], told[80];
    int chars;                                                    /* PAD-2496: the list is this player's characters */
} SEL = {.wsw = -1, .sw = -1};
enum { SEL_COUNT, SEL_ALL, SEL_SCORE };                           /* what has to be put back when nothing is picked */

/* a mode that is picked from the list; with no buttons to drive one its start shot starts it */
static int sel_lists(const pm_mode_t *m)
{
    return m->select && PB.btn[0] >= 0 && PB.btn[1] >= 0 && PB.btn[2] >= 0;
}

static void sel_want(int i, const char *why)
{
    for (int k = 0; k < SEL.nw; k++) if (SEL.wmode[k] == i) return;
    if (!SEL.nw) SEL.wsw = -1;
    if (SEL.wsw < 0) SEL.wsw = pm_firing_sw;
    SEL.wmode[SEL.nw] = i;
    SEL.wfrom[SEL.nw] = !strcmp(why, "start_score") ? SEL_SCORE : strstr(why, "start_all modes") ? SEL_ALL : SEL_COUNT;
    snprintf(SEL.wwhy[SEL.nw++], sizeof SEL.wwhy[0], "%s", why);
}

/* its start stays earned: a met count asks again at the next hit by itself, these two have to be asked for */
static void sel_again(int i, int from, int up)
{
    if (from == SEL_ALL) PM.m[i].all_due = 1;
    if (from == SEL_SCORE) PM.m[i].score_seen[co_side(up) - 1] = 0;
}

/* every mode has had its look at this tick's switches and events: the starts that were earned open the list */
static void sel_open(int live, int up)
{
    int n = SEL.nw, held = 0;
    SEL.nw = 0;
    if (!n) return;
    const char *no = !live ? "no ball is in play" : PB.menu_i >= 0 || PL.open || PR.open || (PM.sh && PM.sh->co_on) ? "a menu is up"
        : playing ? "a video mode plays" : pm_any() ? "one of your modes runs" : NULL;
    if (no) {
        char t[80];
        snprintf(t, sizeof t, "%s: %s", no, PM.m[SEL.wmode[0]].title);
        if (SEL.wsw >= 0 || strcmp(t, SEL.told)) say("modes: mode list: not opened (%s): %s%s", no, PM.m[SEL.wmode[0]].title, n > 1 ? " and more" : "");
        snprintf(SEL.told, sizeof SEL.told, "%s", t);
        for (int k = 0; k < n; k++) sel_again(SEL.wmode[k], SEL.wfrom[k], up);
        return;
    }
    SEL.told[0] = 0;
    PB_L.n = 0;
    for (int k = 0; k < n && PB_L.n < PB_MITEMS; k++) {
        int i = SEL.wmode[k];
        pm_mode_t *m = &PM.m[i];
        const char *b = m->pend ? "it waits for its start_at switch" : !pm_eligible(i) ? "it runs only inside another mode" : pm_blocked(m, up);
        if (b) { say("modes: mode list: %s is not listed: %s", m->title, b); continue; }
        int r = PB_L.n++;
        PB_L.mode[r] = i;
        SEL.from[r] = SEL.wfrom[k];
        snprintf(SEL.why[r], sizeof SEL.why[r], "%s", SEL.wwhy[k]);
        snprintf(PB_L.item[r], sizeof PB_L.item[r], "%.39s", m->title);
        if (SEL.wsw >= 0 && pm_in(m->select_hold, m->nselect_hold, SEL.wsw)) held = 1;
    }
    if (!PB_L.n) return;
    uint32_t same = 0;                                            /* rows that read the same show the modes' names */
    for (int a = 0; a < PB_L.n; a++)
        for (int b = 0; b < PB_L.n; b++) if (a != b && !strcmp(PB_L.item[a], PB_L.item[b])) same |= 1u << a;
    for (int a = 0; a < PB_L.n; a++)
        if ((same >> a & 1) && PM.m[PB_L.mode[a]].name[0]) snprintf(PB_L.item[a], sizeof PB_L.item[a], "%.39s", PM.m[PB_L.mode[a]].name);
    const char *title = "CHOOSE A MODE";
    for (int a = PB_L.n - 1; a >= 0; a--) if (PM.m[PB_L.mode[a]].select_title[0]) title = PM.m[PB_L.mode[a]].select_title;
    snprintf(PB_L.title, sizeof PB_L.title, "%s", title);
    if (PM.live_balls && *PM.live_balls > 1) held = 0;            /* the other balls need the flippers */
    double now = now_s();
    SEL.sw = SEL.wsw;
    SEL.up = up;
    PB.menu_k = PB.menu_sel = 0;
    PB.menu_secs = held ? 9 : 10;
    PB.menu_dead = now + PB.menu_secs;
    PB.menu_last = now;
    PB.menu_held = held;
    PB.menu_i = PB_LIST;
    if (held) {
        if (!PG.on) {                                             /* the hole's own kick waits, and is asked for again */
            pthread_mutex_lock(&wr_mx);
            PG.nkept = 0;
            PG.sw_t = now;
            PG.on = 1;
            pthread_mutex_unlock(&wr_mx);
        }
        PX.hold_by = PB_LIST;
        PX.hold_t = now;
        if (PM.fast && !C.ok) pb_flips(); else coils(0);
    }
    pb_menu_share();
    char rows[PB_MITEMS * 42] = "", from[24] = "an event";
    for (int a = 0, o = 0; a < PB_L.n; a++) o += snprintf(rows + o, sizeof rows - (size_t)o, "%s%s", a ? ", " : "", PB_L.item[a]);
    if (SEL.sw >= 0) snprintf(from, sizeof from, "switch %d", SEL.sw);
    say("modes: mode list: \"%s\" open on %s: %s (%s)", PB_L.title, from, rows,
        held ? "the ball held, the flippers off" : "the flippers still flip");
}

/* the list is down (pb_menu_close): the row picked starts, or every start stays earned */
static void sel_closed(int pick)
{
    int up = SEL.up, s = co_side(up) - 1;
    if (SEL.chars) {                                              /* PAD-2496 */
        const cr_t *c = &cr[PB_L.mode[PB.menu_sel]];
        SEL.chars = 0;
        if (!pick) return;
        cr_pick[up] = PB_L.mode[PB.menu_sel];
        say("characters: player %d is %s (%s)", up, c->name, AB_KEYS[c->ability]);
        return;
    }
    if (pick) {
        int row = PB.menu_sel, i = PB_L.mode[row];
        pm_mode_t *m = &PM.m[i];
        say("modes: mode list: %s picked", PB_L.item[row]);
        for (int k = 0; k < PB_L.n; k++) {
            PM.m[PB_L.mode[k]].count[s] = 0;
            pmr_clear_also(&PM.m[PB_L.mode[k]].r, s);
        }
        if (m->vmode[0] && !m->nstart_at && PG.on && PX.hold_by == PB_LIST)
            for (int k = 0; k < m->nvkick; k++)
                if (m->vkick_sw[k] == SEL.sw) {                   /* its video mode keeps the ball, and kicks it out at its end */
                    pthread_mutex_lock(&wr_mx);
                    PG.nkept = 0;
                    pthread_mutex_unlock(&wr_mx);
                    break;
                }
        pm_firing_sw = SEL.sw;
        pm_earned(i, up, SEL.why[row], 1);
        pm_firing_sw = -1;
    } else
        for (int k = 0; k < PB_L.n; k++) sel_again(PB_L.mode[k], SEL.from[k], up);
    if (PG.on && PX.hold_by == PB_LIST) px_let_go("the list is closed");
}

/* PAD-2496: another row is lit: the characters' heading says what that one does */
static void sel_moved(void)
{
    if (SEL.chars) cr_title(PB_L.title, sizeof PB_L.title, SEL.chars, PB_L.mode[PB.menu_sel]);
}

/* the list comes down with nothing picked when its ball is over or another of ours has started */
static void sel_tick(int g, int t, int live, int up)
{
    if (PB.menu_i != PB_LIST) return;
    const char *why = !g ? "the game is over" : t ? "a tilt" : !live || up != SEL.up ? "the ball ended"
        : pm_any() ? "another of your modes started" : NULL;
    if (!why) return;
    say("modes: %s list: closed, nothing picked (%s)", SEL.chars ? "character" : "mode", why);
    pb_menu_close(0);
}
