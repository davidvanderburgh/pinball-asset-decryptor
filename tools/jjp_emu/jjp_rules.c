/* PAD-2493: what ends a mode, the lamps of the shots that score, and the list of modes to pick from.
 * Included by jjpmodes.c after jjp_vmode.c (the held ball and the drawing are used here).
 *
 *   ends_on = clock        the mode runs on into the next ball while its clock has time left.  The engine stops the
 *                          mode's own proc at every ball end, so the run is put aside ("carried"): its clock goes on
 *                          by the wall, what it lit, played or held goes back to the game, and the next ball of the
 *                          same player takes it up where it was.
 *   ends_on = event <e>    the game event ends it (on_event in jjpmodes.c)
 *   light_shots            shotlamps.cfg, written by mkjjpmodes.py: the inserts of the shots that score, a second
 *                          group with a colour and a pattern of its own (shots_paint in jjpmodes.c)
 *   starts_on = select     an earned start opens a list of the modes earned at that moment: the flippers move, Start
 *                          or Action picks.  On a switch a ball rests on, the ball is held and the flippers are off. */

#define SEL_MAX 12                           /* rows at most */
#define SEL_WINDOW 5                         /* rows on the screen at once */
#define SEL_HELD_MS 9000                     /* with the ball held */
#define SEL_FREE_MS 10000                    /* with the ball in play */

/* ---- shotlamps.cfg ---------------------------------------------------------- */
static void shotlamps_load(void)
{
    char path[700];
    snprintf(path, sizeof path, "%s/%s", moddir, "shotlamps.cfg");
    FILE *f = fopen(path, "r");
    if (!f) return;
    static char line[8192];
    while (fgets(line, sizeof line, f)) {
        char *save = NULL, *file = strtok_r(line, " \t\r\n", &save), *w = strtok_r(NULL, " \t\r\n", &save);
        if (!file || *file == '#' || !w) continue;
        pm_t *m = NULL;
        for (int i = 0; i < npm; i++) if (!strcmp(pms[i].file, file)) m = &pms[i];
        if (!m) continue;
        if (!strcmp(w, "hold")) {
            while ((w = strtok_r(NULL, " \t\r\n", &save)) && m->nsel_hold < MAX_SEL_HOLD) {
                int si = sw_index(w);
                if (si >= 0) m->sel_hold[m->nsel_hold++] = si;
            }
            continue;
        }
        m->sl_rgb = parse_rgba(w, 0xffffffff) >> 8;
        w = strtok_r(NULL, " \t\r\n", &save);
        if (!w) continue;
        m->sl_pat = !strcmp(w, "solid") ? LP_SOLID : !strcmp(w, "pulse") ? LP_PULSE : !strcmp(w, "chase") ? LP_CHASE : LP_BLINK;
        int gone = 0;
        while ((w = strtok_r(NULL, " \t\r\n", &save)) && m->nsl < MAX_SHOT_LAMPS) {
            void *o = sym(w);
            if (o) m->sl[m->nsl++] = o;
            else { gone++; lg("%s: light_shots: no lamp %s in this game", m->file, w); }
        }
        lg("%s: light_shots: %d lamp(s) in #%06x, %s%s", m->file, m->nsl, m->sl_rgb,
           m->sl_pat == LP_SOLID ? "solid" : m->sl_pat == LP_PULSE ? "pulse" : m->sl_pat == LP_CHASE ? "chase" : "blink",
           gone ? " (some are not in this game)" : "");
    }
    fclose(f);
}

/* ---- a mode that runs on after its ball (ends_on = clock) ------------------- */
/* asked when its proc has stopped: did the ball's end stop it, with time left? */
static int carry_wanted(pm_t *m)
{
    if (!m->ends_clock || m->no_clock || m->game_over || vm_playing(m)) return 0;
    if (m->end_why) return !strcmp(m->end_why, "ball end") && m->secs >= 1;
    return m->secs >= 2;
}

static void mode_carry(pm_t *m)
{
    m->on_run = 0; m->running_seen = 0; m->paused = 0; m->p_on = 0; m->want_end = NULL; m->end_why = NULL;
    m->carried = 1; m->carry_out = !in_game(); m->carry_end = NULL;
    m->carry_at = now_ms(); m->carry_until = m->carry_at + m->secs * 1000L;
    lg("\"%s\": the ball ended and it runs on, %d s left (ends_on = clock)", m->name, m->secs);
    /* everything it had goes back to the game till the next ball; what its code set is kept for then */
    m->carry_ncl = m->ncl;
    for (int k = 0; k < MAX_STRIPS; k++) m->carry_st[k] = m->st ? m->st[k].n : 0;
    if (m->dr.run.on) { m->carry_show = m->dr.run.forever; drawn_stop(m, "the ball ended"); }
    lamps_release(m);
    m->carry_btn = m->btn_take; m->btn_take = 0;
    m->carry_flip = m->flip_off;
    if (m->flip_off) { m->flip_off = 0; fl_code("the ball's end"); }
    if (m->vid) { video_stop(m->vid); m->vid = NULL; }
    coil_release_mode(m, "ball end");
    saver_release(m, "ball end");
    hold_ball(m, 0, "the ball is over");
    sg_apply("the ball's end");
}

/* the render thread (per_frame): a video is stopped there */
static void carry_finish(pm_t *m, const char *why)
{
    int timed = !strcmp(why, "time");
    m->carried = 0; m->carry_end = NULL; m->running_seen = 1;
    m->end_why = timed ? "time" : "ball end";
    if (timed) m->secs = 0;
    lg("\"%s\" ENDED by %s (mode total %lld)", m->name, timed ? "time, between balls" : why, m->total);
    mode_finish(m);
}
static void carry_frame(pm_t *m, int st, int ig)
{
    if (!ig) m->carry_out = 1;
    if (!m->carry_end && now_ms() >= m->carry_until) m->carry_end = "time";
    if (!m->carry_end && !ig && st == attract_state) m->carry_end = "the game's end";
    if (m->carry_end) carry_finish(m, m->carry_end);
}

static void carry_resume(pm_t *m, int idx)
{
    int left = (int)((m->carry_until - now_ms() + 999) / 1000);
    if (left < 1) { m->carry_end = "time"; return; }
    m->carried = 0; m->running_seen = 1; m->want_end = NULL; m->end_why = NULL; m->paused = 0; m->ended_logged = 0;
    m->mb_served = m->mb_seen2 = m->adds = m->saver_ours = m->saver_cs = m->mb_checked = 0;
    m->mb_served_at = m->one_ball_since = 0; m->one_ball_logged = 0;
    m->on_run = 1; m->carry_back_at = now_ms();                 /* pad_start_choreo says nothing: it is no new start */
    for (int k = 0; k < m->nat; k++) if (m->at[k].secs >= left) m->at[k].done = 1;
    m->secs = left;
    if (engine_proc) {
        m->p_seen = 0; m->p_at = now_ms(); m->p_on = 1;
        unsigned h = p_cret ? p_cret(m->pid, proc_runs[idx], 0) : p_create(m->pid, proc_runs[idx], 2, 0);
        if (!h) {
            m->p_on = 0; m->running_seen = 0; m->carried = 1;
            m->carry_end = "the engine: it made no proc for the new ball";
            return;
        }
        if (upd_soon) upd_soon();
    } else {
        ((vbool_t)vslot(m->mode, VT_START))(m->mode);
        ((vint_t)vslot(m->mode, VT_SET_TIME))(m->mode, left);
    }
    m->code_tick_at = now_ms();
    if (!m->ncl) m->ncl = m->carry_ncl;
    for (int k = 0; m->st && k < MAX_STRIPS; k++) if (!m->st[k].n) m->st[k].n = m->carry_st[k];
    if (m->carry_show && m->dr.n) bs_start(&m->dr.run, 0, 1, now_ms() / 1000.0);
    m->carry_show = 0;
    if (m->carry_btn) { m->btn_take = 1; m->btn_l_was = m->btn_r_was = 1; }
    if (m->carry_flip) { m->flip_off = 1; fl_code(m->name); }
    if (m->hold_on == 1) coil_hold(m, "the new ball");
    if (*m->vid_file && !m->vid) m->vid = video_start(m);
    if (m->music) music_reconsider("the mode goes on");
    sg_apply("the new ball");
    lg("\"%s\": goes on in the new ball, %d s left", m->name, left);
}
/* the game's proc thread, mu held */
static void carry_tick(int ig)
{
    if (!ig) return;
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (!m->carried || m->carry_end) continue;
        long t = now_ms();
        if (!m->carry_out && t - m->carry_at < 1500) continue;     /* the ball it was on is still ending */
        int p = player_now();
        static char why[MAX_MODES][40];
        if (p && m->run_player && p != m->run_player) {
            snprintf(why[i], sizeof why[i], "player %d is up", p);
            m->carry_end = why[i];
        } else if (t >= m->carry_until) m->carry_end = "time";
        else carry_resume(m, i);
    }
}

/* ---- the list of modes (starts_on = select) --------------------------------- */
static struct {
    int n, row[SEL_MAX], due[SEL_MAX], at;   /* due: 1 a switch earned it, 2 a rule did */
    char title[40], label[SEL_MAX][64];
    long opened, until;
    int held, pick, l_was, r_was, moved;
    int chars;                               /* PAD-2496: the player who picks a character, 0 for the mode list */
} sel;
static int sel_ok;                           /* the flippers can be read and a pick button is there */
static int sel_sw = -1;                      /* the switch that earned the last start */
static int sel_start_si = -1, sel_act_si = -1;
static int sel_btn_si = -1; static long sel_btn_until;   /* the pick's own release is not the game's either */

static int selects(const pm_t *m) { return m->select && sel_ok; }

static void sel_names(int *rows, int n, char *out, size_t room)
{
    size_t o = 0;
    out[0] = 0;
    for (int i = 0; i < n && o < room - 70; i++) o += (size_t)snprintf(out + o, room - o, "%s%s", i ? ", " : "", pms[rows[i]].name);
}

static void sel_close(const char *why)
{
    if (!sel_open) return;
    __atomic_store_n(&sel_open, 0, __ATOMIC_SEQ_CST);
    fl_set(FL_PICK, 0, "the mode list is closed");
    if (why) lg("mode list: closed, nothing picked (%s)", why);
}
/* the held ball: on its way, unless the mode picked holds it itself */
static void sel_let_go(void)
{
    if (!sel_open && hb.on && hb.m == &sel_pm) hold_ball(&sel_pm, 0, "the mode list is closed");
}

/* switches: 1 = a start of a select mode was earned (its own count and start_also met) */
static void sel_switch(int si)
{
    if (sel_open) return;
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (!selects(m) || m->pending || m->carried) continue;
        int in_start = in_list(m->start_sw, m->nstart, si), in_also = 0;
        for (int a = 0; a < m->nalso; a++) if (in_list(m->also[a].sw, m->also[a].n, si)) in_also = 1;
        if (!in_start && !in_also) continue;
        const char *no = start_blocked(m);
        if (no) { lg("\"%s\" start shot %s: not counted - %s", m->name, wsw[si].name, no); continue; }
        const char *busy = m->game_modes == POLICY_IGNORE ? NULL : game_busy();
        if (busy) { lg("\"%s\" start shot %s: yielded to %s", m->name, wsw[si].name, busy); continue; }
        for (int a = 0; a < m->nalso; a++)
            if (m->also[a].got < m->also[a].count && in_list(m->also[a].sw, m->also[a].n, si)) {
                m->also[a].got++;
                lg("\"%s\" start_also %d, %s: %d of %d", m->name, a + 1, wsw[si].name, m->also[a].got, m->also[a].count);
            }
        int need = hc_need(m);
        if (in_start && m->count < need && ++m->count < need)
            lg("\"%s\" start shot %s: %d of %d", m->name, wsw[si].name, m->count, need);
        if (m->count < need) continue;
        int waiting = 0;
        for (int a = 0; a < m->nalso; a++) if (m->also[a].got < m->also[a].count) waiting++;
        if (waiting) { lg("\"%s\": start shots made - waiting for %d start_also line(s)", m->name, waiting); continue; }
        if (!m->sel_due) m->sel_due = 1;         /* the counts stay met: a list that cannot open is asked again */
        sel_sw = si;
        lg("\"%s\" start earned (%s): it goes on the mode list", m->name, wsw[si].name);
    }
}

/* the game's proc thread, mu held, the moment's raises and hits all in */
static void sel_consider(int ig)
{
    if (sel_open) return;
    int rows[SEL_MAX], n = 0, by_sw = 0;
    char names[500];
    for (int i = 0; i < npm; i++) {
        pm_t *m = &pms[i];
        if (!m->sel_due) continue;
        const char *no = m->pending ? "its start is on its way" : running(m) || m->carried ? "it runs" : start_blocked(m);
        if (!no && game_busy_for(m)) {
            if (m->sel_due == 2) continue;       /* a rule's start waits for the game's mode to end */
            no = game_busy();
        }
        if (no) { lg("mode list: %s is not listed: %s", m->name, no); m->sel_due = 0; continue; }
        if (n >= SEL_MAX) { lg("mode list: %s is not listed: %d are", m->name, SEL_MAX); m->sel_due = 0; continue; }
        if (m->sel_due == 1) by_sw = 1;
        rows[n++] = i;
    }
    if (!n) return;
    const char *why = !ig ? "no ball in play" : any_ours_running() ? "one of your modes runs" : vmp_on_any() ? "a video mode plays"
                    : gt_open ? "a menu is up" : NULL;
    if (why) {
        static long said;
        sel_names(rows, n, names, sizeof names);
        if (by_sw || now_ms() - said > 5000) { lg("mode list: not opened (%s): %s", why, names); said = now_ms(); }
        for (int i = 0; i < n; i++) if (pms[rows[i]].sel_due == 1) pms[rows[i]].sel_due = 0;
        return;
    }
    memset(&sel, 0, sizeof sel);
    snprintf(sel.title, sizeof sel.title, "CHOOSE A MODE");
    for (int i = n - 1; i >= 0; i--) if (*pms[rows[i]].seltitle) snprintf(sel.title, sizeof sel.title, "%s", pms[rows[i]].seltitle);
    for (int i = 0; i < n; i++) {                /* two rows that read the same show the modes' names */
        const pm_t *m = &pms[rows[i]];
        const char *s = *m->title ? m->title : m->name;
        for (int k = 0; k < n; k++)
            if (k != i && !strcmp(s, *pms[rows[k]].title ? pms[rows[k]].title : pms[rows[k]].name)) { s = m->name; break; }
        snprintf(sel.label[i], sizeof sel.label[i], "%s", s);
        sel.row[i] = rows[i]; sel.due[i] = m->sel_due;
    }
    sel.n = n;
    long t = now_ms();
    int holds = 0;
    for (int i = 0; i < n && by_sw; i++) if (in_list(pms[rows[i]].sel_hold, pms[rows[i]].nsel_hold, sel_sw)) holds = 1;
    __atomic_store_n(&sel_open, 1, __ATOMIC_SEQ_CST);
    if (holds && (!balls_in_play || balls_in_play() <= 1)) {
        hold_ball(&sel_pm, 1, "the mode list");
        sel.held = hb.on && hb.m == &sel_pm;
    }
    if (sel.held) fl_set(FL_PICK, 1, "the mode list");
    sel.opened = t; sel.until = t + (sel.held ? SEL_HELD_MS : SEL_FREE_MS);
    sel.l_was = btn_l ? btn_l() & 0xff : 0; sel.r_was = btn_r ? btn_r() & 0xff : 0;   /* a button already down is no press */
    char list[SEL_MAX * 66] = ""; size_t o = 0;
    for (int i = 0; i < n; i++) o += (size_t)snprintf(list + o, sizeof list - o, "%s%s", i ? ", " : "", sel.label[i]);
    lg("mode list: \"%s\" open on %s: %s (%s)", sel.title, by_sw && sel_sw >= 0 ? wsw[sel_sw].name : "a rule", list,
       sel.held ? "the ball held, the flippers off" : "the flippers still flip");
}

static void sel_tick(int ig)
{
    if (!sel_open) return;
    if (!ig) { sel_close("the ball ended"); return; }
    if (any_ours_running()) { sel_close("another of your modes started"); return; }
    if (vmp_on_any()) { sel_close("a video mode plays"); return; }
    if (sel.chars && cd_valid) { lg("characters: the ball is in play"); cr_take(); return; }      /* PAD-2496 */
    long t = now_ms();
    int l = btn_l ? btn_l() & 0xff : 0, r = btn_r ? btn_r() & 0xff : 0, was = sel.at;
    if (l && !sel.l_was) sel.at = (sel.at + sel.n - 1) % sel.n;
    if (r && !sel.r_was) sel.at = (sel.at + 1) % sel.n;
    sel.l_was = l; sel.r_was = r;
    if (sel.at != was) lg("mode list: on %s", sel.label[sel.at]);
    if (sel.at != was && sel.chars) cr_head();
    if (sel.held && !(hb.on && hb.m == &sel_pm)) { sel.held = 0; fl_set(FL_PICK, 0, "the ball goes on"); }
    if (!__atomic_exchange_n(&sel.pick, 0, __ATOMIC_SEQ_CST)) {
        if (t < sel.until) return;
        lg("mode list: the menu's time ran out");
    }
    if (sel.chars) { cr_take(); return; }
    pm_t *m = &pms[sel.row[sel.at]];
    lg("mode list: %s picked", m->name);
    for (int i = 0; i < sel.n; i++) {
        pm_t *c = &pms[sel.row[i]];
        c->count = 0; c->sel_due = 0;
        for (int a = 0; a < c->nalso; a++) c->also[a].got = 0;
    }
    m->pending = "picked from the list"; m->pending_log = 0; m->pending_player = co_side();
    m->at_hit = sel.due[sel.at] == 1;            /* a start_at switch is a rule's start's: a shot is there already */
    if (sel.held && sel_sw >= 0) { vm_last_sw = sel_sw; vm_last_sw_at = t; }     /* a video mode keeps the hole the ball sits in */
    sel_close(NULL);
}

/* a pick's press is not the game's: Start would add a player, Action would do what the game has on it */
static int sel_swallow(int si)
{
    if (si != sel_start_si && si != sel_act_si) return 0;
    if (__atomic_load_n(&sel_open, __ATOMIC_SEQ_CST)) {
        if (sel.chars && si == sel_start_si && sel_act_si >= 0) return 0;     /* PAD-2496: Start adds a player; Action picks */
        if (now_ms() - sel.opened > 150) {
            __atomic_store_n(&sel.pick, 1, __ATOMIC_SEQ_CST);
            sel_btn_si = si; sel_btn_until = now_ms() + 700;
        }
        return 1;
    }
    return si == sel_btn_si && now_ms() < sel_btn_until;
}

/* before the switches are wrapped */
static void sel_install(void)
{
    int any = 0;
    for (int i = 0; i < npm; i++) any |= pms[i].select;
    if (!any && !cr_wanted()) return;
    snprintf(sel_pm.name, sizeof sel_pm.name, "the mode list");
    if (!btn_l) btn_l = (int (*)(void))sym("_Z28jjpe_is_left_flipper_pressedv");
    if (!btn_r) btn_r = (int (*)(void))sym("_Z29jjpe_is_right_flipper_pressedv");
    if (sym("dswitch_start")) sel_start_si = sw_index("dswitch_start");
    if (sym("dswitch_action_button")) sel_act_si = sw_index("dswitch_action_button");
    sel_ok = btn_l && btn_r && (sel_start_si >= 0 || sel_act_si >= 0);
    if (!sel_ok) { lg("mode list: no flipper buttons or no Start button to read on this game: a start shot starts its mode at once"); return; }
    if (any) hb_install();
    if (hb.act_si < 0) hb.act_si = sel_act_si;
    lg("mode list: the flippers move, %s%s%s picks", sel_start_si >= 0 ? "Start" : "", sel_start_si >= 0 && sel_act_si >= 0 ? " or " : "",
       sel_act_si >= 0 ? "Action" : "");
}

/* the render thread, mu held */
static void sel_draw(void)
{
    if (!sel.n || !gx_begin()) return;
    float W = gx.W, H = gx.H, rowh = H * 0.075f;
    int n = sel.n < SEL_WINDOW ? sel.n : SEL_WINDOW, first = sel.at - (n - 1) > 0 ? sel.at - (n - 1) : 0;
    float ph = H * 0.24f + n * rowh, y0 = (H - ph) / 2, x0 = W * 0.22f, x1 = W * 0.78f, y1 = y0 + ph, in = (x1 - x0) * 0.054f;
    char title[60], hint[100];
    if (sel.n > n) snprintf(title, sizeof title, "%s (%d of %d)", sel.title, sel.at + 1, sel.n);
    else snprintf(title, sizeof title, "%s", sel.title);
    long left = (sel.until - now_ms() + 999) / 1000;
    snprintf(hint, sizeof hint, "FLIPPERS TO CHOOSE - %s TO %s   %ld", sel_act_si >= 0 ? "ACTION" : "START",
             sel.chars ? "PICK" : "PLAY", left > 0 ? left : 0);
    void *ft = gtl.font_title && jfont ? jfont(gtl.font_title) : NULL;
    void *fi = gtl.font_item && jfont ? jfont(gtl.font_item) : NULL;
    void *fh = gtl.font_hint && jfont ? jfont(gtl.font_hint) : NULL;
    gx.fill_rect(x0, y0, x1, y1, col(gtl.panel & 0xff ? gtl.panel : 0x000000e0));
    if (gtl.bar & 0xff) {
        gx.fill_rect(x0, y0, x1, y0 + H * 0.006f, col(gtl.bar));
        gx.fill_rect(x0, y1 - H * 0.006f, x1, y1, col(gtl.bar));
    }
    gx_text_box(ft, gtl.title, x0 + in, y0 + H * 0.055f - 16, x1 - x0 - 2 * in, 32, title);
    for (int i = 0; i < n; i++) {
        int k = first + i, on = k == sel.at;
        float y = y0 + H * 0.13f + i * rowh, top = y - H * 0.012f, bot = y + rowh - H * 0.022f, hh = 8 * 3.2f;
        if (on) gx.fill_rect(x0 + in, top, x1 - in, bot, col(gtl.pick_bar & 0xff ? gtl.pick_bar : 0xffffff38));
        gx_text_box(fi, on ? gtl.pick : gtl.item, x0 + in * 1.4f, (top + bot - hh) / 2, x1 - x0 - 2.8f * in, hh, sel.label[k]);
    }
    gx_text_box(fh, gtl.hint_rgba, x0 + in, y1 - H * 0.065f - 10, x1 - x0 - 2 * in, 20, hint);
    gx_end();
}
