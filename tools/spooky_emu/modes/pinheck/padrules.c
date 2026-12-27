/* PAD-2493: what ends a mode, and the list of modes to pick from. #included by padheck.c after start().
 *
 *   ends_on = clock    the mode runs on into the same player's next ball while its clock has time left. Between the
 *                      balls it holds nothing: no text, lamps, coil, ball save, quiet or hold on the game's own modes.
 *   ends_on = event    raise_ev() stops it (padheck.c)
 *   starts_on = select an earned start goes on a list drawn on the text lines: the flippers move (they flip too: the
 *                      game reads them itself), the launch button picks where the game has one (PICK_BIT), and the
 *                      highlighted one starts when the time runs out. */

/* ---- a mode that runs on after its ball */
static void carry_out(int i, const char *why)
{
    u32 now = GAME_millis;
    give_back(i, now);
    quiet_set(i, 0);
    R.m[i].carry = R.player;
    log3(i, "runs on after the ball, seconds left ", 1, (R.m[i].ends_at - now + 999) / 1000, 0);
    log3(i, "  (", 0, 0, why);
}

/* the ball is over (its end or a tilt): every mode ends but the ones that run on */
static void ball_over(const char *why)
{
    int i;
    for (i = 0; i < D.count; i++)
        if (R.m[i].running && !R.m[i].carry) {
            if (D.mode[i].ends_on == ENDS_CLOCK && R.m[i].ends_at > GAME_millis)
                carry_out(i, why);
            else
                stop(i, why);
        }
    draw(GAME_millis);
}

/* a new ball is live: the modes that ran on go on, when their player is still up */
static void carry_next(void)
{
    u32 now = GAME_millis;
    int i;
    for (i = 0; i < D.count; i++) {
        if (!R.m[i].running || !R.m[i].carry)
            continue;
        if (R.m[i].carry != GAME_player) {
            R.m[i].carry = 0;
            stop(i, "another player is up)");
            continue;
        }
        R.m[i].carry = 0;
        quiet_set(i, D.mode[i].rules & RULE_QUIET);
        if (D.mode[i].hold_mode == HOLD_ON_START)
            hold_on(i, now);
        R.shown = i;
        log3(i, "goes on in the new ball, seconds left ", 1,
             R.m[i].ends_at > now ? (R.m[i].ends_at - now + 999) / 1000 : 0, 0);
    }
}

/* ---- the list */
#define SEL_MS 10000u

static int ours_running(void)
{
    int i;
    for (i = 0; i < D.count; i++)
        if (R.m[i].running)
            return 1;
    return 0;
}

static void sel_close(const char *why)
{
    if (!R.sel_n)
        return;
    R.sel_n = 0;
    if (why)
        log3(-1, "mode list: closed, nothing picked (", 0, 0, why);
    draw(GAME_millis);
}

/* every mode had its look at the switch or the event: the starts earned at that moment make the list */
static void sel_consider(u32 now)
{
    u32 want = R.sel_want;
    int i;
    R.sel_want = 0;
    if (!want || R.sel_n)
        return;
    if (!R.live || GAME_tilt || ours_running()) {
        log3(-1, "mode list: not opened, ", 0, 0, !R.live || GAME_tilt ? "no ball in play" : "a mode of ours is running");
        return;                                     /* the counts stay met: the next hit asks again */
    }
    for (i = 0; i < D.count && R.sel_n < SEL_MAX; i++)
        if (want & (1u << i)) {
            log3(i, "is on the mode list", 0, 0, 0);
            R.sel_mode[R.sel_n++] = (u8)i;
        }
    R.sel_i = 0;
    R.sel_prev = GAME_cabinet;
    R.sel_until = now + SEL_MS;
    log3(-1, "mode list: open, modes ", 1, R.sel_n, 0);
    draw(now);
}

static void sel_pick(u32 now, const char *why)
{
    int i = R.sel_mode[R.sel_i], k;
    const char *no = blocked(i, now);
    log3(i, "picked from the mode list (", 0, 0, why);
    for (k = 0; k < R.sel_n; k++) {
        int j = R.sel_mode[k];
        R.m[j].hits = R.m[j].got[0] = R.m[j].got[1] = R.m[j].got[2] = 0;
    }
    R.sel_n = 0;
    if (no) {
        log3(i, "  not started: ", 0, 0, no);
        draw(now);
        return;
    }
    earned_now(i, now);
    draw(now);
}

static void sel_tick(u32 now)
{
    u16 cab = GAME_cabinet, rose = (u16)(cab & ~R.sel_prev);
    if (!R.sel_n)
        return;
    R.sel_prev = cab;
    if (cr_tick(now, rose))                         /* PAD-2496: it is up for a character */
        return;
    if (!R.live || GAME_tilt) {
        sel_close("the ball is over)");
        return;
    }
    if (ours_running()) {
        sel_close("another mode of ours started)");
        return;
    }
    if (rose & (CAB_L | CAB_R)) {
        R.sel_i = (u8)(rose & CAB_L ? (R.sel_i ? R.sel_i : R.sel_n) - 1 : (R.sel_i + 1) % R.sel_n);
        log3(R.sel_mode[R.sel_i], "highlighted on the mode list", 0, 0, 0);
        draw(now);
    }
#ifdef PICK_BIT
    if (rose & (1u << PICK_BIT)) {
        sel_pick(now, "the launch button)");
        return;
    }
#endif
    if (now >= R.sel_until)
        sel_pick(now, "the time ran out)");
    else if (now - R.drawn_ms >= 100)
        draw(now);
}

/* the highlighted mode's name; two that read the same show their files' names */
static int sel_name(int i, char *out)
{
    const char *t = D.mode[i].title;
    int k, n = len_of(t, 16), j;
    for (k = 0; k < R.sel_n; k++) {
        const char *o = D.mode[R.sel_mode[k]].title;
        if (R.sel_mode[k] == i)
            continue;
        for (j = 0; j < 16 && t[j] == o[j] && t[j]; j++)
            ;
        if (j == 16 || t[j] == o[j])
            return screen_line(out, D.names[i]);
    }
    for (k = 0; k < n; k++)
        out[k] = t[k];
    out[n] = 0;
    return n;
}

static void sel_text(u32 now)
{
    char l[3][TEXT_MAX + 8], name[TEXT_MAX + 8], *p;
    u32 left = R.sel_until > now ? (R.sel_until - now + 999) / 1000 : 0, key = 0x2493;
    int k, n = 2, at = 0, i = R.sel_mode[R.sel_i], len = CARDS.list ? 0 : sel_name(i, name);
    const char *t = "CHOOSE A MODE\0\0", *c;
    if (CARDS.list) {                                   /* PAD-2496: the characters, over the same lines */
#ifndef TEXT_ABI_AMH
        at = 3;
#endif
        n = cr_lines(l, now);
        goto show;
    }
    for (k = R.sel_n - 1; k >= 0; k--)              /* the first one that has a title of its own */
        if (D.mode[R.sel_mode[k]].select_title[0])
            t = D.mode[R.sel_mode[k]].select_title;
#ifdef TEXT_ABI_AMH
    /* two lines of 13: the title and the flippers' line in turn, then the name */
    if ((now / 1500) & 1)
        put_num(put_str(l[0], "FLIPPERS ", 9), left);
    else {
        for (k = 0; k < 16 && k < TEXT_MAX && t[k]; k++)
            l[0][k] = t[k];
        l[0][k] = 0;
    }
    p = put_str(l[1], name, len);
    if (len <= TEXT_MAX - 4 && R.sel_n > 1) {
        p = put_str(put_str(l[1], "< ", 2), name, len);
        put_str(p, " >", 2);
    }
#else
    at = 3, n = 3;
    for (k = 0; k < 16 && t[k]; k++)
        l[0][k] = t[k];
    l[0][k] = 0;
    p = R.sel_n > 1 ? put_str(l[1], "< ", 2) : l[1];
    p = put_str(p, name, len > 20 ? 20 : len);
    if (R.sel_n > 1)
        p = put_str(p, " >", 2);
    put_num(put_str(p, "  ", 2), left);
#ifdef PICK_BIT
    put_str(l[2], R.sel_n > 1 ? "FLIPPERS MOVE  LAUNCH PICKS" : "LAUNCH STARTS IT", 28);
#else
    put_str(l[2], "FLIPPERS MOVE", 14);
#endif
#endif
show:
    for (k = 0; k < n; k++)
        for (c = l[k]; *c; c++)
            key = key * 31 + (u8)*c;
    if (R.drawn_lines && (R.drawn_lines != at + 1 || R.co_l2))
        undraw();
    if (R.drawn_lines && key == R.drawn_key && now - R.drawn_ms < 1000)
        return;
    R.drawn_key = key;
#ifndef TEXT_ABI_AMH
    GAME_text_show(GAME_this, 3, 1);
    R.drawn_to = (u8)(at + n - 1);
#endif
    R.drawn_lines = (u8)(at + 1);
    for (k = 0; k < n; k++) {
#ifndef TEXT_ABI_AMH
        text_line_clear(at + k);
#endif
        centred(at + k, l[k], len_of(l[k], TEXT_MAX));
    }
    R.drawn_ms = now;
}
