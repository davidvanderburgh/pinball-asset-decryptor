/* padcards.h - PAD-2496: the awards at the end of a Co-op or Teams game and the characters its players pick, the part
 * that is the same on every maker whose runtime is C (jjp_cards.c, tools/padvm/pbmodes.h, tools/padvm/padrules_aaiw.c).
 *
 * The includer defines PADCARDS_SAY(format, ...), its log, and PADCARDS_GAME, not 0 in a co-op or teams game, and calls
 * cd_cfg with title.cfg's awards, characters and character1..8.  Players count from 1.  tools/jjp_emu/mkjjpmodes.py has
 * the words and sums (AWARDS, ABILITIES, award_won); every runtime works them out the same way.  MODES.md "Awards and
 * characters". */
#ifndef PADCARDS_H
#define PADCARDS_H
#include <ctype.h>
#include <stdio.h>
#include <string.h>
#include <strings.h>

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

static void cd_commas(long long v, char *out, size_t n)
{
    char d[32]; int len = snprintf(d, sizeof d, "%lld", v); size_t o = 0;
    for (int i = 0; i < len && o + 2 < n; i++) {
        if (i && d[i - 1] != '-' && (len - i) % 3 == 0) out[o++] = ',';
        out[o++] = d[i];
    }
    out[o] = 0;
}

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
            if (i == AW_KINDS) PADCARDS_SAY("title.cfg: awards: %s is not an award (ignored)", key);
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
    if (!*c.name || c.ability == AB_KINDS) { PADCARDS_SAY("title.cfg: %s = %s: want a name | an ability | a line (ignored)", k, v); return; }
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
    if (!PADCARDS_GAME || p < 1 || p > 4) return;
    if (kind != AW_BALL) aw_count[kind][p] += n;
    else if (n > aw_count[kind][p]) aw_count[kind][p] = n;
}

static const cr_t *cr_of(int p) { return PADCARDS_GAME && cr_on && p >= 1 && p <= 4 && cr_pick[p] >= 0 ? &cr[cr_pick[p]] : NULL; }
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
static void cd_game_end(int n, const long long *sc)
{
    aw_qn = aw_qi = 0;
    memcpy(aw_count[AW_POINTS], sc, sizeof aw_count[0]);
    for (int i = 0; i < aw_n; i++) {
        int one = 0; char who[24];
        long long best = aw_won(aw_count[aw_want[i].kind], n, who, sizeof who, &one);
        if (!best) { PADCARDS_SAY("co-op: award %s: nobody has any", aw_want[i].words); continue; }
        const cr_t *c = one ? cr_of(one) : NULL;
        snprintf(aw_q[aw_qn].title, sizeof aw_q[0].title, "%s", aw_want[i].words);
        snprintf(aw_q[aw_qn].who, sizeof aw_q[0].who, "%s", who);
        cd_commas(best, aw_q[aw_qn].count, sizeof aw_q[0].count);
        snprintf(aw_q[aw_qn].name, sizeof aw_q[0].name, "%s", c ? c->name : "");
        aw_qn++;
        PADCARDS_SAY("co-op: award %s: %s with %lld%s%s", aw_want[i].words, who, best, c ? " as " : "", c ? c->name : "");
    }
}

/* the next award's card, when there is one */
static int cd_next(void)
{
    if (aw_qi >= aw_qn) return 0;
    aw_qi++;
    PADCARDS_SAY("co-op: award card %d of %d on the screen", aw_qi, aw_qn);
    return 1;
}
static void aw_drop(void) { aw_qi = aw_qn; }                 /* a game started, or the operator's menu: no more cards */

/* the characters a player may pick, into rows: the ones nobody has; all of them once each is taken */
static int cr_free(int *rows)
{
    int n = 0;
    for (int pass = 0; pass < 2 && !n; pass++)
        for (int i = 0; i < cr_n; i++) {
            int taken = 0;
            for (int q = 1; q < 5; q++) if (cr_pick[q] == i) taken = 1;
            if (!taken || pass) rows[n++] = i;
        }
    return n;
}
/* the list's heading over character c: PLAYER 2: MODES LAST LONGER */
static void cr_title(char *out, size_t n, int p, int c)
{
    snprintf(out, n, "PLAYER %d: %s", p, *cr[c].line ? cr[c].line : "CHOOSE");
    for (char *s = out; *s; s++) *s = (char)toupper((unsigned char)*s);
}
/* a mode's seconds, or its shots with count, for player p's character: rounded, at least 1, 0 stays 0 */
static int cd_scale(int n, int p, int count)
{
    int a = cd_ability(p), pct = count ? (a == AB_SHOTS ? CR_COUNT : 100) : a == AB_TIME ? CR_TIME : 100;
    if (n <= 0 || pct == 100) return n;
    n = (n * pct + 50) / 100;
    return n < 1 ? 1 : n;
}
/* no awards and characters without the co-op row (co), the usual four when none is written; 1 when there is something */
static int cd_ready(int co)
{
    if (cr_on && !cr_n) { memcpy(cr, CR_DEF, sizeof CR_DEF); cr_n = 4; }
    cd_new_game();
    if (!co && (aw_n || cr_on)) PADCARDS_SAY("co-op: awards and characters need the Co-op Play row: none");
    if (!co) aw_n = cr_on = 0;
    return aw_n || cr_on;
}
#endif
