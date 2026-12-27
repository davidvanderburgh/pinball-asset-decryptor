/* padcards.c - PAD-2496 on the pinHeck games: the awards after a co-op or teams game, the characters its players pick
   and the handicap's change to the game's own ball save.  Part of padheck.c, which has the section's lookup (cards())
   and the abilities' sums beside the levels'.  The words and sums are tools/jjp_emu/mkjjpmodes.py's (award_won);
   MODES.md "Awards and characters". */
#ifdef TEXT_ABI_AMH
#define AW_CARD_MS 5000u                            /* two short lines: the words and the count take turns */
#else
#define AW_CARD_MS 3500u
#endif
#define CR_LIST_MS 20000u

/* player p's count for an award */
static u32 aw_count(int kind, int p)
{
    return kind == AW_SCORE ? CARDS.score[p] : kind == AW_MODE_POINTS ? CARDS.points[p] : kind == AW_WON ? CARDS.won[p] :
           kind == AW_STARTED ? CARDS.started[p] : CARDS.longest[p];
}

/* who won it: PLAYER 2, PLAYERS 1+3, ALL PLAYERS; the count, 0 when nobody has any; *one: the only winner, or -1 */
static u32 aw_winner(int kind, char *who, int *one)
{
    int q, k = 0, n = R.co_n > 4 ? 4 : R.co_n;
    u32 best = 0;
    char *p = who;
    *one = -1;
    for (q = 0; q < n; q++)
        if (aw_count(kind, q) > best)
            best = aw_count(kind, q);
    if (!best)
        return 0;
    for (q = 0; q < n; q++)
        if (aw_count(kind, q) == best) {
            *one = q;
            k++;
        }
    if (k == 1) {
        put_num(put_str(p, "PLAYER ", 8), (u32)*one + 1);
        return best;
    }
    *one = -1;
    if (k == n) {
        put_str(p, "ALL PLAYERS", 12);
        return best;
    }
    p = put_str(p, "PLAYERS ", 8);
    for (q = 0, k = 0; q < n; q++)
        if (aw_count(kind, q) == best)
            p = put_num(put_str(p, "+", k++ ? 1 : 0), (u32)q + 1);
    return best;
}

/* the next award somebody has won goes up as a card of its own; 0: there is none left */
static int aw_next(u32 now)
{
    const struct pad_cards *c = cards();
    char b[120], who[24], *p;
    int one;
    while (c && CARDS.card < c->awards) {
        const struct pad_award *a = &c->award[CARDS.card++];
        u32 n = aw_winner(a->kind, who, &one);
        p = put_str(put_str(b, "co-op: award ", 14), a->words, 27);
        if (!n) {
            put_str(p, ": nobody has any", 20);
            co_log(b);
            continue;
        }
        p = put_num(put_str(put_str(put_str(p, ": ", 2), who, 24), " with ", 6), n);
        if (one >= 0 && character(one))
            put_str(put_str(p, " as ", 4), character(one)->name, 16);
        co_log(b);
        R.co_show = 3;
        R.co_until = now + AW_CARD_MS;
        return 1;
    }
    return 0;
}

#ifdef TEXT_ABI_AMH
/* part 0 or 1 of words too long for a line, cut at a space; words that fit are both parts */
static void line_part(char *to, const char *s, int part)
{
    int n = len_of(s, 27), cut = n;
    if (n > TEXT_MAX)
        for (cut = TEXT_MAX; cut > 1 && s[cut] != ' '; cut--)
            ;
    if (n > TEXT_MAX && cut <= 1)
        cut = TEXT_MAX;
    if (part && cut < n)
        put_str(to, s + cut + (s[cut] == ' '), TEXT_MAX);
    else
        put_str(to, s, cut);
}
#endif

/* the card's lines: how many */
static int aw_lines(char l[3][TEXT_MAX + 8], u32 now)
{
    const struct pad_award *a = &cards()->award[CARDS.card - 1];
    char who[24];
    int one;
    u32 n = aw_winner(a->kind, who, &one);
#ifdef TEXT_ABI_AMH
    u32 turn = R.co_until > now ? 3 - (R.co_until - now - 1) / (AW_CARD_MS / 4) : 3;
    line_part(l[0], a->words, turn & 1);
    if (turn < 2)
        put_str(l[1], who, TEXT_MAX);
    else
        put_score(l[1], n);
    return 2;
#else
    char *p;
    (void)now;
    put_str(l[0], a->words, 27);
    put_str(l[1], who, 24);
    p = put_score(l[2], n);
    if (one >= 0 && character(one))
        put_str(put_str(p, "  ", 2), character(one)->name, 13);
    return 3;
#endif
}

static void cd_new_game(void)
{
    int q;
    CARDS.card = CARDS.list = 0;
    CARDS.at = 0;
    for (q = 0; q < 4; q++) {
        CARDS.score[q] = CARDS.points[q] = 0;
        CARDS.longest[q] = 0;
        CARDS.won[q] = CARDS.started[q] = CARDS.pick[q] = 0;
    }
}

static void cd_ball_end(void)
{
    u32 s = (GAME_millis - CARDS.at) / 1000;
    if (CARDS.at && s > CARDS.longest[CARDS.up])
        CARDS.longest[CARDS.up] = (u16)(s > 0xFFFF ? 0xFFFF : s);
    CARDS.at = 0;
}

/* The game's own ball save: once a ball, when it runs; or, where the game gives none, started 2 s into the ball. */
static void cd_save_tick(u32 now)
{
    const struct pad_cards *c = cards();
    int p = player_up(), i, own = (int)GAME_save_timer, add, want;
    char b[120], *q;
    if (!c || CARDS.saved || !CARDS.at || GAME_tilt)
        return;
    add = c->saves[p] + (ability() == AB_SAVE ? 10 : 0);
    if (!add) {
        CARDS.saved = 1;
        return;
    }
    if (now < R.our_save_until)
        return;                                     /* it is a mode's of ours just now */
    for (i = 0; i < D.count; i++)
        if (R.m[i].running && now < R.m[i].save_until)
            return;
    if (!own && now - CARDS.at < 2000)
        return;
    CARDS.saved = 1;
    if (!own && add < 0)
        return;
    want = own + add * 1000;
    GAME_save_timer = want > 0 ? (u32)want : 1;     /* 1 ms: the game's own countdown ends it, its lamp too */
    q = put_num(put_str(b, "ball save: player ", 20), (u32)p + 1);
    q = put_num(put_str(q, "'s is ", 6), want > 0 ? (u32)(want + 500) / 1000 : 0);
    q = put_num(put_str(q, " s, the game's own ", 20), (u32)(own + 500) / 1000);
    q = put_num(put_str(q, add < 0 ? " s and -" : " s and +", 8), (u32)(add < 0 ? -add : add));
    co_log(b);
}

/* every ms of a game: the scores while the game still has them, the ball in play */
static void cd_tick(u32 now)
{
    int q;
    if (R.active && R.co)
        for (q = 0; q < R.co_n && q < 4; q++)
            if (GAME_score_array[q + 1] > CARDS.score[q])
                CARDS.score[q] = GAME_score_array[q + 1];
    if (!R.live) {
        cd_ball_end();
        return;
    }
    if (!CARDS.at && !CARDS.over && GAME_phase == 3) {
        CARDS.at = now ? now : 1;
        CARDS.up = (u8)player_up();
        CARDS.over = 1;
    }
    cd_save_tick(now);
}

/* ---- the characters, on the list of modes (padrules.c) */
#define CAB_R (1u << 3)
#define CAB_L (1u << 4)

/* a player's ball waits to be launched and they have none yet: the list opens */
static void cr_consider(u32 now)
{
    const struct pad_cards *c = cards();
    int p = player_up(), q, k, pass;
    if (!c || !c->chars || !R.co || !R.active || R.sel_n || GAME_tilt || R.player != GAME_player || co_players() < 2 ||
        CARDS.pick[p] || CARDS.over || (R.live && GAME_phase == 3))
        return;
    for (pass = 0; pass < 2 && !R.sel_n; pass++)    /* the ones nobody has; all of them once each is taken */
        for (k = 0; k < c->chars; k++) {
            int taken = 0;
            for (q = 0; q < 4; q++)
                taken |= CARDS.pick[q] == k + 1;
            if (!taken || pass)
                R.sel_mode[R.sel_n++] = (u8)k;
        }
    CARDS.list = (u8)(p + 1);
    R.sel_i = 0;
    R.sel_prev = GAME_cabinet;
    R.sel_until = now + CR_LIST_MS;
    log3(-1, "characters: the list is up for player ", 1, CARDS.list, 0);
    draw(now);
}

static void cr_take(u32 now, const char *why)
{
    int k = R.sel_mode[R.sel_i];
    char b[120], *p;
    CARDS.pick[CARDS.list - 1] = (u8)(k + 1);
    p = put_num(put_str(b, "characters: player ", 20), CARDS.list);
    p = put_str(put_str(p, " is ", 4), cards()->ch[k].name, 16);
    put_str(put_str(p, " (", 2), why, 40);
    co_log(b);
    R.sel_n = CARDS.list = 0;
    draw(now);
}

/* the list while it is up for a character: 1 when it was */
static int cr_tick(u32 now, u16 rose)
{
    if (!CARDS.list)
        return 0;
    if (!R.active || GAME_player != CARDS.list) {
        R.sel_n = CARDS.list = 0;
        log3(-1, "characters: the list closed, nobody picked", 0, 0, 0);
        draw(now);
    } else if (rose & (CAB_L | CAB_R)) {
        R.sel_i = (u8)(rose & CAB_L ? (R.sel_i ? R.sel_i : R.sel_n) - 1 : (R.sel_i + 1) % R.sel_n);
        draw(now);
#ifdef PICK_BIT
    } else if (rose & (1u << PICK_BIT)) {
        cr_take(now, "the launch button)");
#endif
    } else if (R.live && GAME_phase == 3)
        cr_take(now, "the ball is in play)");
    else if (now >= R.sel_until)
        cr_take(now, "the time ran out)");
    else if (now - R.drawn_ms >= 100)
        draw(now);
    return 1;
}

/* the list's lines for the character shown: how many */
static int cr_lines(char l[3][TEXT_MAX + 8], u32 now)
{
    const struct pad_character *c = &cards()->ch[R.sel_mode[R.sel_i]];
    u32 left = R.sel_until > now ? (R.sel_until - now + 999) / 1000 : 0;
    char *p;
#ifdef TEXT_ABI_AMH
    u32 turn = (now / 1200) & 3;                    /* PLAYER 2, what it does in two parts, FLIPPERS 18 */
    if (!turn)
        put_num(put_str(l[0], "PLAYER ", 8), CARDS.list);
    else if (turn == 3 || !c->line[0])
        put_num(put_str(l[0], "FLIPPERS ", 9), left);
    else
        line_part(l[0], c->line, (int)turn - 1);
    p = l[1];
    if (R.sel_n > 1 && len_of(c->name, 16) <= TEXT_MAX - 4)
        put_str(put_str(put_str(p, "< ", 2), c->name, 16), " >", 2);
    else
        put_str(p, c->name, 16);
    return 2;
#else
    put_str(put_num(put_str(l[0], "PLAYER ", 8), CARDS.list), ": CHOOSE", 8);
    p = put_str(l[1], "< ", R.sel_n > 1 ? 2 : 0);
    p = put_str(put_str(p, c->name, 16), " >", R.sel_n > 1 ? 2 : 0);
    put_num(put_str(p, "  ", 2), left);
    if (c->line[0] && (now / 2000 & 1) == 0)
        put_str(l[2], c->line, 22);
    else
#ifdef PICK_BIT
        put_str(l[2], "FLIPPERS MOVE  LAUNCH PICKS", 28);
#else
        put_str(l[2], "FLIPPERS MOVE", 14);
#endif
    return 3;
#endif
}
