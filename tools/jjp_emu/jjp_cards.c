/* jjp_cards.c - PAD-2496: what a Co-op or Teams game has besides its result, and a handicap level's own ball save.
 *
 * Included by jjpmodes.c after co-op (it uses its co_ names).  title.cfg:
 *   awards = on | <key>[: words], ...      cards after the game's result, 3.5 s each: who had the most of what
 *   characters = on, character1..8 = <name> | <ability> | <line>
 *                                          each player picks one at their first ball, on the mode list's panel
 *   handicap_ball_save = <six numbers>     seconds a level adds to the game's own ball save, or takes off it
 * tools/jjp_emu/mkjjpmodes.py has the words and sums (AWARDS, ABILITIES, award_won); every maker's runtime works them
 * out the same way.  MODES.md "Awards and characters". */

enum { AW_POINTS, AW_MODE_POINTS, AW_WON, AW_STARTED, AW_BALL, AW_KINDS };
static const struct { const char *key, *words; int on; } AW_ALL[AW_KINDS] = {
    { "points", "MOST POINTS", 1 }, { "mode_points", "MOST CUSTOM MODE POINTS", 0 }, { "modes_won", "MOST MODES WON", 1 },
    { "modes_started", "MOST MODES STARTED", 1 }, { "longest_ball", "LONGEST BALL (SEC)", 1 } };
#define AW_MS 3500
static struct { int kind; char words[28]; } aw_want[AW_KINDS];
static int aw_n;
static long long aw_count[AW_KINDS][5];                        /* by player, 1 up */
static struct { char title[28], who[24], count[32], name[17]; } aw_q[AW_KINDS];
static int aw_qn, aw_qi;

#define CR_MAX 8
#define CR_TIME 125
#define CR_COUNT 75
#define CR_POINTS 2
#define CR_SAVE 10
#define CR_MS 20000
enum { AB_NONE, AB_TIME, AB_SHOTS, AB_POINTS, AB_MODE_SAVE, AB_SAVE, AB_KINDS };
static const char *const AB_KEYS[AB_KINDS] = { "none", "more_time", "fewer_shots", "double_points", "mode_save", "ball_save" };
typedef struct { char name[17]; int ability; char line[23]; } cr_t;
static const cr_t CR_DEF[4] = { { "THE CLOCK", AB_TIME, "Modes last longer" }, { "THE ACE", AB_SHOTS, "Modes need fewer shots" },
                                { "THE STAR", AB_POINTS, "Modes score double" }, { "THE GUARD", AB_SAVE, "Longer ball save" } };
static cr_t cr[CR_MAX];
static int cr_n, cr_on, cr_pick[5];                            /* by player: the character's place, -1 none yet */
static int cd_ball_p, cd_valid, cd_save_done; static long cd_ball_at, cd_valid_at;   /* the ball in play now */

static void cd_word(char *out, size_t n, const char *s, size_t len, int up)
{
    size_t o = 0; int sp = 0;
    while (len && isspace((unsigned char)*s)) { s++; len--; }
    for (; len && o + 1 < n; s++, len--) {
        if (isspace((unsigned char)*s)) { sp = 1; continue; }
        if (sp && o + 2 < n) out[o++] = ' ';
        sp = 0;
        out[o++] = up ? (char)toupper((unsigned char)*s) : *s;
    }
    out[o] = 0;
}

static void cd_cfg(const char *k, const char *v)
{
    if (!strcmp(k, "awards")) {
        aw_n = 0;
        if (!*v || !strcasecmp(v, "off") || !strcasecmp(v, "no")) return;
        int all = !strcasecmp(v, "on") || !strcasecmp(v, "yes");
        for (int i = 0; all && i < AW_KINDS; i++) if (AW_ALL[i].on) {
            aw_want[aw_n].kind = i; snprintf(aw_want[aw_n++].words, 28, "%s", AW_ALL[i].words);
        }
        for (const char *s = v; !all && s; ) {
            const char *e = strchr(s, ','), *c = strchr(s, ':');
            size_t len = e ? (size_t)(e - s) : strlen(s);
            if (c && c >= s + len) c = NULL;
            char key[20]; cd_word(key, sizeof key, s, c ? (size_t)(c - s) : len, 0);
            int i = 0; while (i < AW_KINDS && strcasecmp(key, AW_ALL[i].key)) i++;
            if (i == AW_KINDS) lg("title.cfg: awards: %s is not an award (ignored)", key);
            else if (aw_n < AW_KINDS) {
                aw_want[aw_n].kind = i;
                aw_want[aw_n].words[0] = 0;
                if (c) cd_word(aw_want[aw_n].words, 28, c + 1, len - (size_t)(c + 1 - s), 1);
                if (!aw_want[aw_n].words[0]) snprintf(aw_want[aw_n].words, 28, "%s", AW_ALL[i].words);
                aw_n++;
            }
            s = e ? e + 1 : NULL;
        }
        return;
    }
    if (!strcmp(k, "characters")) { cr_on = !strcasecmp(v, "on") || !strcasecmp(v, "yes"); return; }
    if (cr_n >= CR_MAX || !*v) return;                         /* characterN */
    const char *a = strchr(v, '|'), *b = a ? strchr(a + 1, '|') : NULL;
    cr_t c; memset(&c, 0, sizeof c);
    char ab[20] = "";
    cd_word(c.name, sizeof c.name, v, a ? (size_t)(a - v) : strlen(v), 1);
    if (a) cd_word(ab, sizeof ab, a + 1, b ? (size_t)(b - a - 1) : strlen(a + 1), 0);
    if (b) cd_word(c.line, sizeof c.line, b + 1, strlen(b + 1), 0);
    if (*ab) while (c.ability < AB_KINDS && strcasecmp(ab, AB_KEYS[c.ability])) c.ability++;
    if (!*c.name || c.ability == AB_KINDS) { lg("title.cfg: %s = %s: want a name | an ability | a line (ignored)", k, v); return; }
    cr[cr_n++] = c;
}

static void cd_new_game(void)
{
    memset(aw_count, 0, sizeof aw_count);
    aw_qn = aw_qi = 0;
    for (int p = 0; p < 5; p++) cr_pick[p] = -1;
}

/* n more of an award's count for player p in a co-op or teams game (the longest ball: the longest) */
static void cd_count(int kind, int p, long long n)
{
    if (!co_game || p < 1 || p > 4) return;
    if (kind != AW_BALL) aw_count[kind][p] += n;
    else if (n > aw_count[kind][p]) aw_count[kind][p] = n;
}

static const cr_t *cr_of(int p) { return co_game && cr_on && p >= 1 && p <= 4 && cr_pick[p] >= 0 ? &cr[cr_pick[p]] : NULL; }
static int cd_ability(int p) { const cr_t *c = cr_of(p); return c ? c->ability : AB_NONE; }

/* who won an award and its count: PLAYER 2, PLAYERS 1+3, ALL PLAYERS; 0 when nobody has any */
static long long aw_won(const long long *n, int players, char *who, size_t room, int *one)
{
    long long best = 0; int k = 0;
    for (int p = 1; p <= players; p++) if (n[p] > best) best = n[p];
    if (!best) return 0;
    for (int p = 1; p <= players; p++) if (n[p] == best) { k++; *one = p; }
    if (k == 1) snprintf(who, room, "PLAYER %d", *one);
    else if (k == players) snprintf(who, room, "ALL PLAYERS");
    else {
        int o = snprintf(who, room, "PLAYERS "), first = 1;
        for (int p = 1; p <= players; p++) if (n[p] == best) { o += snprintf(who + o, room - o, first ? "%d" : "+%d", p); first = 0; }
    }
    if (k != 1) *one = 0;
    return best;
}

/* the game is over, its result known: the cards to follow it */
static void cd_game_end(int n)
{
    aw_qn = aw_qi = 0;
    memcpy(aw_count[AW_POINTS], co_sc, sizeof aw_count[0]);
    for (int i = 0; i < aw_n; i++) {
        int one = 0; char who[24];
        long long best = aw_won(aw_count[aw_want[i].kind], n, who, sizeof who, &one);
        if (!best) { lg("co-op: award %s: nobody has any", aw_want[i].words); continue; }
        const cr_t *c = one ? cr_of(one) : NULL;
        snprintf(aw_q[aw_qn].title, sizeof aw_q[0].title, "%s", aw_want[i].words);
        snprintf(aw_q[aw_qn].who, sizeof aw_q[0].who, "%s", who);
        ts_commas(best, aw_q[aw_qn].count, sizeof aw_q[0].count);
        snprintf(aw_q[aw_qn].name, sizeof aw_q[0].name, "%s", c ? c->name : "");
        aw_qn++;
        lg("co-op: award %s: %s with %lld%s%s", aw_want[i].words, who, best, c ? " as " : "", c ? c->name : "");
    }
}

/* the next award's card, when there is one */
static int cd_next(void)
{
    if (aw_qi >= aw_qn) return 0;
    aw_qi++;
    lg("co-op: award card %d of %d on the screen", aw_qi, aw_qn);
    return 1;
}
static void aw_drop(void) { aw_qi = aw_qn; }                 /* a game started, or the operator's menu: no more cards */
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
    snprintf(sel.title, sizeof sel.title, "PLAYER %d: %s", sel.chars, *cr[sel.row[sel.at]].line ? cr[sel.row[sel.at]].line : "CHOOSE");
    for (char *s = sel.title; *s; s++) *s = (char)toupper((unsigned char)*s);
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
    for (int pass = 0; pass < 2 && !sel.n; pass++)             /* the ones nobody has; all of them once each is taken */
        for (int i = 0; i < cr_n; i++) {
            int taken = 0;
            for (int q = 1; q < 5; q++) if (cr_pick[q] == i) taken = 1;
            if (taken && !pass) continue;
            sel.row[sel.n] = i;
            snprintf(sel.label[sel.n++], sizeof sel.label[0], "%s", cr[i].name);
        }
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
    if (!pf_forcing && !cd_valid) { cd_valid_at = now_ms(); cd_valid = 1; }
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
    int p = hc_player(), add = hc_save[hc_level(p) + 3] + (cd_ability(p) == AB_SAVE ? CR_SAVE : 0);
    if (!add) { if (cd_valid) cd_save_done = 1; return; }
    if (sel_open || (cr_wanted() && cr_n && co_game && !cd_valid)) return;      /* the pick may change it */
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
    if (cr_on && !cr_n) { memcpy(cr, CR_DEF, sizeof CR_DEF); cr_n = 4; }
    cd_new_game();
    if (!co_on && (aw_n || cr_on)) lg("co-op: awards and characters need the Co-op Play row: none");
    if (!co_on) aw_n = cr_on = 0;
    if (cr_on || save) hook_add("HookValidPlayfield_", (void *)cd_hk_valid, "pad ball launched");
    if (aw_n || cr_on || save) lg("co-op: %d award(s), %d character(s)%s", aw_n, cr_on ? cr_n : 0, save ? "; the handicap changes the ball save" : "");
}
