/* PAD-2367: game types and their score tables on the Pinball Brothers games (tools/jjp_emu/MODES.md has the keys):
 *   game_type     a line of the flipper menu (pr_*, pbmodes.h): the mode starts on each player's first ball
 *   game_over     yes: the mode is the whole game: one ball a player, the flippers go off when the mode is over
 *   score_table   the best totals of the mode with three initials each, shown in attract; a player who makes a place
 *                 types the initials with the flippers once the game is back in attract. PAD-2491: a mode with no
 *                 game_type keeps each player's best run of it in any game but a practice one
 * The places are in pad_scores_<mode>.txt beside pad_settings.cfg. The game program (pinprog) keeps all of it; the
 * screen program draws what the shared page says (pbtypes_draw.h), with the looks both read from padmodes.cfg. */

#define GT_MAX 9
#define GT_ALL (GT_MAX + PM_MAX)                                  /* the menu's types, then the tables of modes with none */
#define GT_GAP 15.0                                               /* attract between two tables, at least */
#define GT_PLACES 10
#define GT_FIRST 15.0                                             /* the first table this long into attract */
#define GT_IDLE 20.0                                              /* no press this long keeps the initials typed */
#define GT_REPEAT 0.6                                             /* a flipper held this long runs through the letters */
#define GT_STEP 0.12
#define GT_LETTERS "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 <"

struct gt_row { long long v; char who[4]; };
static struct {
    struct gt_type {
        int pm, over, places, every, secs;                        /* pm: its mode; places 0: no table */
        char name[32], stem[64], title[64], pic[PM_PATH], font[2][PM_PATH];
        int at[4], pic_at[4];
        uint32_t rgb[3];                                          /* the panel, the title, the lines */
        struct gt_row row[GT_PLACES];
        int nrow, lit;                                            /* lit: a place just made + 1, still to be shown */
        double next;
    } t[GT_ALL], *cfg;                                            /* cfg: the one whose lines are being read */
    int n, ntab, any;                                                   /* any: one of them has a table */
    int quiet;                                                    /* attract_champions = off */
    char normal[32], title[36], hint[64], font[3][PM_PATH], pic[PM_PATH];
    int hint_set;                                                 /* game_type_hint is the owner's own words */
    int at[4], title_at[4], lines_at[4], hint_at[4], pic_at[4];
    uint32_t rgb[7];                                              /* panel, bars, title, line, pick, pick's bar, hint */
    /* the game program's */
    int game;                                                     /* this game's type + 1, 0 none */
    unsigned had;                                                 /* the players whose first ball started it */
    long long best[GT_ALL][5];
    struct { int player, n; struct { int t, place; long long total; } at[GT_ALL]; } made[4];   /* a player's places, one
                                                                     lot of initials for them all to come */
    int nmade;
    int cur, inside, both, pos;                                   /* cur: the table up + 1 */
    double until, gap, down[2], last, step;
    char typed[4];
} GT = {.normal = "NORMAL GAME", .title = "GAME TYPE", .hint = "FLIPPERS TO CHOOSE - START TO PLAY",
        .rgb = {0x000000e0u, 0xffdc00ffu, 0xffdc00ffu, 0x9a9a9affu, 0xffffffffu, 0xffffff38u, 0xc8c8c8ffu},
        .pic_at = {0, 0, 100, 100}};

/* a line of padmodes.cfg -> 1 it was one of these; mode: the mode block it is in, -1 before the first */
static int gt_cfg(const char *k, const char *v, int mode)
{
    if (!strncmp(k, "tm_", 3)) {
        static const struct { const char *k; int *at; } box[] = {{"tm_at", GT.at}, {"tm_title_at", GT.title_at},
            {"tm_lines_at", GT.lines_at}, {"tm_hint_at", GT.hint_at}, {"tm_pic_at", GT.pic_at}};
        if (!strcmp(k, "tm_normal")) snprintf(GT.normal, sizeof GT.normal, "%s", v);
        else if (!strcmp(k, "tm_title")) snprintf(GT.title, sizeof GT.title, "%s", v);
        else if (!strcmp(k, "tm_hint")) GT.hint_set = 1, snprintf(GT.hint, sizeof GT.hint, "%s", strcmp(v, "none") ? v : "");
        else if (!strcmp(k, "tm_pic")) pm_file(GT.pic, v);
        else if (!strcmp(k, "tm_quiet")) GT.quiet = atoi(v) == 1;
        else if (!strncmp(k, "tm_font", 7) && k[7] >= '0' && k[7] <= '2') pm_file(GT.font[k[7] - '0'], v);
        else if (!strncmp(k, "tm_rgb", 6) && k[6] >= '0' && k[6] <= '6') GT.rgb[k[6] - '0'] = pm_hex(v);
        else for (unsigned i = 0; i < sizeof box / sizeof *box; i++) if (!strcmp(k, box[i].k)) pm_box(box[i].at, v);
        return 1;
    }
    int own = !strcmp(k, "scores");                               /* PAD-2491: a table with no game type */
    if (!own && strncmp(k, "type", 4) && strncmp(k, "table", 5)) return 0;
    if (own || !strcmp(k, "type")) {
        GT.cfg = NULL;
        if (mode < 0 || (own ? GT.ntab >= PM_MAX : GT.n >= GT_MAX)) return 1;
        struct gt_type *t = GT.cfg = own ? &GT.t[GT_MAX + GT.ntab++] : &GT.t[GT.n++];
        memset(t, 0, sizeof *t);
        t->pm = mode;
        t->at[0] = 20; t->at[1] = 8; t->at[2] = 60; t->at[3] = 84;
        t->pic_at[2] = t->pic_at[3] = 100;
        t->rgb[0] = 0x000000c8u; t->rgb[1] = 0xffffffffu; t->rgb[2] = 0xffdc00ffu;
        snprintf(t->name, sizeof t->name, "%s", v);
        return 1;
    }
    struct gt_type *t = GT.cfg && GT.cfg->pm == mode ? GT.cfg : NULL;
    if (!t) return 1;
    if (!strcmp(k, "type_over")) t->over = atoi(v) == 1;
    else if (!strcmp(k, "table")) {                               /* table <places> <every s> <seconds> <file stem> */
        if (sscanf(v, "%d %d %d %63s", &t->places, &t->every, &t->secs, t->stem) != 4 || t->places < 1) t->places = 0;
        if (t->places > GT_PLACES) t->places = GT_PLACES;
        if (t->places) GT.any = 1;
    }
    else if (!strcmp(k, "table_title")) snprintf(t->title, sizeof t->title, "%s", v);
    else if (!strcmp(k, "table_at")) pm_box(t->at, v);
    else if (!strcmp(k, "table_pic")) pm_file(t->pic, v);
    else if (!strcmp(k, "table_pic_at")) pm_box(t->pic_at, v);
    else if (!strcmp(k, "table_font0")) pm_file(t->font[0], v);
    else if (!strcmp(k, "table_font1")) pm_file(t->font[1], v);
    else if (!strcmp(k, "table_rgb")) sscanf(v, "%x %x %x", &t->rgb[0], &t->rgb[1], &t->rgb[2]);
    return 1;
}

/* ------------------------------------------------------------------------------------------ the places */
/* where a total comes in, from 0 (the older of two equal ones stays above), -1 none */
static int gt_place(const struct gt_type *t, long long v)
{
    int i = 0;
    while (i < t->nrow && t->row[i].v >= v) i++;
    return v <= 0 || i >= t->places ? -1 : i;
}

static int gt_put(struct gt_type *t, long long v, const char *who)
{
    int i = gt_place(t, v);
    if (i < 0) return -1;
    if (t->nrow < t->places) t->nrow++;
    for (int k = t->nrow - 1; k > i; k--) t->row[k] = t->row[k - 1];
    t->row[i].v = v;
    snprintf(t->row[i].who, sizeof t->row[i].who, "%.3s", who);
    return i;
}

static void gt_file(const struct gt_type *t, char *out, size_t n) { snprintf(out, n, "%s/pad_scores_%s.txt", PM.dir, t->stem); }

static void gt_load(void)
{
    for (int k = 0; k < GT_ALL; k++) {
        struct gt_type *t = &GT.t[k];
        char p[800], ln[120];
        if (!t->places) continue;
        gt_file(t, p, sizeof p);
        FILE *f = fopen(p, "r");
        while (f && fgets(ln, sizeof ln, f)) {
            long long v;
            int off = 0;
            if (sscanf(ln, " %lld%n", &v, &off) != 1) continue;   /* the heading, or not a row */
            char *who = ln + off, *e;
            while (*who == ' ') who++;
            for (e = who + strlen(who); e > who && (unsigned char)e[-1] <= ' '; ) *--e = 0;
            gt_put(t, v, who);
        }
        if (f) fclose(f);
        say("modes: score table: \"%s\": %d of %d places taken", t->name, t->nrow, t->places);
    }
    if (GT.n) say("modes: game types: %d on the menu", GT.n);
    if (GT.ntab) say("modes: score tables: %d, of the modes' best runs in any game", GT.ntab);
}

static void gt_save(const struct gt_type *t)
{
    char p[800], tmp[810];
    gt_file(t, p, sizeof p);
    snprintf(tmp, sizeof tmp, "%s.tmp", p);
    FILE *f = fopen(tmp, "w");
    if (!f) { say("modes: score table: NOT saved (%s: %s)", tmp, strerror(errno)); return; }
    fprintf(f, "# PAD score table of %s: a total and its initials a line, best first\n", t->name);
    for (int i = 0; i < t->nrow; i++) fprintf(f, "%lld %s\n", t->row[i].v, t->row[i].who);
    int bad = fflush(f) || fsync(fileno(f));
    if (fclose(f) || bad || rename(tmp, p)) say("modes: score table: NOT saved (%s: %s)", p, strerror(errno));
    else say("modes: score table: saved to %s", p);
}

/* ------------------------------------------------------------------------------------------ the game */
static const char *gt_playing(void) { return GT.game ? GT.t[GT.game - 1].name : NULL; }   /* the game type being played */
static int gt_entering(void) { return GT.nmade > 0; }
static int gt_new(void)                                          /* a table with a place to show, + 1; 0 none */
{
    for (int k = 0; k < GT_ALL; k++) if (GT.t[k].places && GT.t[k].lit) return k + 1;
    return 0;
}
static int gt_up(void) { return GT.nmade > 0 || GT.cur || gt_new(); }

/* the menu's pick as a game starts: type + 1, 0 none -> 1 its mode is the whole game */
static int gt_game_start(int type)
{
    GT.game = type; GT.had = 0;
    memset(GT.best, 0, sizeof GT.best);
    if (!type) return 0;
    say("modes: game type: \"%s\" picked%s", GT.t[type - 1].name, GT.t[type - 1].over ? " - its mode is the whole game" : "");
    return GT.t[type - 1].over;
}

/* a type that is not the whole game: its mode starts as each player's first ball reaches play */
static void gt_ball(int up, int bu, int in_play)
{
    if (!GT.game || !in_play || bu != 1 || up < 1 || up > 4 || GT.had >> up & 1) return;
    struct gt_type *t = &GT.t[GT.game - 1];
    GT.had |= 1u << up;
    if (!t->over && !PM.m[t->pm].on) pm_start(t->pm, "game type");
}

/* a run of a mode is over: it counts for its player in its game type's game, or with no game type in any game but a
 * practice one */
static void gt_ran(int i)
{
    const pm_mode_t *m = &PM.m[i];
    if (m->run_up < 1 || m->run_up > 4) return;
    for (int k = 0; k < GT_ALL; k++) {
        if (!GT.t[k].places || GT.t[k].pm != i) continue;
        if (k < GT_MAX ? GT.game != k + 1 : PR.game && !PR.whole) continue;
        if (m->total > GT.best[k][m->run_up]) GT.best[k][m->run_up] = m->total;
    }
}

static void gt_begin(double now)
{
    GT.typed[0] = 0; GT.pos = 0; GT.both = 0; GT.down[0] = GT.down[1] = 0; GT.last = now;
}

static void gt_game_end(double now)
{
    static struct gt_type t;
    static int at[GT_ALL][5];                                     /* the place each player ends up with + 1 */
    memset(at, 0, sizeof at);
    GT.game = 0;
    for (int k = 0; k < GT_ALL; k++) {                            /* every total in a copy: who is still there after it */
        if (!GT.t[k].places) continue;
        t = GT.t[k];
        for (int p = 1; p <= 4; p++) if (GT.best[k][p] > 0) gt_put(&t, GT.best[k][p], (char[2]){(char)p, 0});
        for (int i = 0; i < t.nrow; i++) if (t.row[i].who[0] >= 1 && t.row[i].who[0] <= 4) at[k][(int)t.row[i].who[0]] = i + 1;
        for (int p = 1; p <= 4; p++) {
            if (GT.best[k][p] <= 0) continue;
            if (at[k][p]) say("modes: score table: player %d's %lld makes place %d of \"%s\"", p, GT.best[k][p], at[k][p], t.name);
            else say("modes: score table: player %d's %lld makes no place of \"%s\"", p, GT.best[k][p], t.name);
        }
    }
    for (int p = 1; p <= 4 && GT.nmade < 4; p++) {                /* a player's places together, the best one first */
        __typeof__(GT.made[0]) *m = &GT.made[GT.nmade];
        m->player = p; m->n = 0;
        for (int i = 1; i <= GT_PLACES; i++) for (int k = 0; k < GT_ALL; k++) if (at[k][p] == i) {
            m->at[m->n].t = k; m->at[m->n].place = i; m->at[m->n++].total = GT.best[k][p];
        }
        if (m->n) GT.nmade++;
    }
    memset(GT.best, 0, sizeof GT.best);
    gt_begin(now);
}

/* ------------------------------------------------------------------------------------------ in attract */
static void gt_show(int k, int lit, double now)
{
    struct gt_type *t = &GT.t[k];
    if (!t->nrow) return;
    t->lit = 0;
    GT.cur = k + 1; GT.until = now + t->secs;
    for (int i = 0; i < t->nrow; i++) {
        PM.sh->gt_row[i].v = t->row[i].v;
        snprintf(PM.sh->gt_row[i].who, sizeof PM.sh->gt_row[i].who, "%s", t->row[i].who);
    }
    PM.sh->gt_nrow = t->nrow; PM.sh->gt_lit = lit; PM.sh->gt_table = k + 1;
    PM.sh->seq++;
    say("modes: score table: \"%s\" shown (%d place%s)", t->name, t->nrow, t->nrow == 1 ? "" : "s");
}

static void gt_hide(double now)
{
    if (PM.sh->gt_ask) { PM.sh->gt_ask = 0; PM.sh->seq++; }
    if (!GT.cur) return;
    int every = GT.t[GT.cur - 1].every;
    GT.t[GT.cur - 1].next = now + every;
    GT.gap = now + (every < GT_GAP ? every : GT_GAP);
    GT.cur = 0;
    PM.sh->gt_table = 0; PM.sh->seq++;
}

/* the tables with a new place, one after the other, the place lit */
static int gt_show_new(double now)
{
    int k = gt_new();
    if (k) gt_show(k - 1, GT.t[k - 1].lit - 1, now);
    return k;
}

/* the first player's places go into their tables with what is typed */
static void gt_enter(const char *why, double now)
{
    static __typeof__(GT.made[0]) m;
    char who[4];
    m = GT.made[0];
    snprintf(who, sizeof who, "%s", strspn(GT.typed, " ") < strlen(GT.typed) ? GT.typed : "---");
    memmove(GT.made, GT.made + 1, sizeof GT.made - sizeof GT.made[0]);
    GT.nmade--;
    for (int j = 0; j < m.n; j++) {
        struct gt_type *t = &GT.t[m.at[j].t];
        int i = gt_put(t, m.at[j].total, who);
        if (i < 0) continue;
        t->lit = i + 1;
        say("modes: score table: player %d's %lld entered as \"%s\": place %d of \"%s\" (%s)", m.player, m.at[j].total, who,
            i + 1, t->name, why);
        gt_save(t);
    }
    gt_begin(now);
    if (GT.nmade) return;
    PM.sh->gt_ask = 0; PM.sh->seq++;
    gt_show_new(now);
}

static void gt_ask(void)
{
    char a[48], b[32] = "";
    int k = GT.made[0].at[0].t, n = (int)strlen(GT.typed), c = GT_LETTERS[GT.pos];
    snprintf(a, sizeof a, "PLAYER %d - PLACE %d", GT.made[0].player, GT.made[0].at[0].place);
    for (int i = 0, at = 0; i < 3; i++)
        at += snprintf(b + at, sizeof b - at, i < n ? "%s%c" : i > n ? "%s-" : "%s[%c]", i ? "  " : "",
                       i < n ? GT.typed[i] : c == ' ' ? '_' : c);
    if (PM.sh->gt_ask == k + 1 && !strcmp(PM.sh->gt_who, b) && !strcmp(PM.sh->gt_whose, a)) return;
    snprintf(PM.sh->gt_whose, sizeof PM.sh->gt_whose, "%s", a);
    snprintf(PM.sh->gt_who, sizeof PM.sh->gt_who, "%s", b);
    PM.sh->gt_ask = k + 1;
    PM.sh->seq++;
}

/* the initials: left and right flipper step through the letters, both together take one. l, r: held now, -1 no buttons */
static void gt_pick(int l, int r, double now)
{
    static const int all = (int)sizeof GT_LETTERS - 1;
    int move = 0, d[2] = {l > 0, r > 0};
    if (l < 0 || r < 0) { gt_enter("no flipper buttons", now); return; }
    if (d[0] && d[1]) GT.both = 1;
    if ((d[0] && !GT.down[0]) || (d[1] && !GT.down[1])) { GT.last = now; GT.step = now + GT_REPEAT; }
    else if (!GT.both && d[0] != d[1] && now >= GT.step) { GT.step = now + GT_STEP; GT.last = now; move = d[1] ? 1 : -1; }
    if (!d[0] && !d[1] && (GT.down[0] || GT.down[1])) {
        double since = GT.down[0] > GT.down[1] ? GT.down[0] : GT.down[1];
        if (GT.both) {
            GT.both = 0;
            int n = (int)strlen(GT.typed), c = GT_LETTERS[GT.pos];
            if (c == '<') { if (n) GT.typed[n - 1] = 0; }
            else { GT.typed[n] = (char)c; GT.typed[n + 1] = 0; }
            if (strlen(GT.typed) >= 3) { gt_enter("all three letters", now); return; }
        } else if (now - since < GT_REPEAT) move = GT.down[1] ? 1 : -1;
    }
    for (int k = 0; k < 2; k++) GT.down[k] = !d[k] ? 0 : GT.down[k] ? GT.down[k] : now;
    GT.pos = (GT.pos + move + all) % all;
    if (now - GT.last >= GT_IDLE) { gt_enter("20 s with no press", now); return; }
    gt_ask();
}

/* each tick, game program; busy: a menu, the settings page or a co-op result is up */
static void gt_tick(int in_game, int busy, int l, int r, double now)
{
    if (!GT.any || !PM.sh) return;
    if (in_game) {
        while (GT.nmade) gt_enter("a game started", now);
        gt_hide(now);
        for (int k = 0; k < GT_ALL; k++) GT.t[k].lit = 0;
        GT.inside = 0;
        return;
    }
    if (busy) { gt_hide(now); GT.last = now; return; }
    if (!GT.inside) { GT.inside = 1; for (int k = 0; k < GT_ALL; k++) GT.t[k].next = now + GT_FIRST; }
    if (GT.nmade) { gt_pick(l, r, now); return; }
    if (GT.cur) { if (now >= GT.until) gt_hide(now); if (GT.cur || !gt_new()) return; }
    if (gt_show_new(now)) return;
    if (GT.quiet || PM.sh->att_up || now < GT.gap) return;                        /* off: a table shows only when a place was just made */
    int due = -1;                                                 /* the one that has waited longest */
    for (int k = 0; k < GT_ALL; k++)
        if (GT.t[k].places && now >= GT.t[k].next && (due < 0 || GT.t[k].next < GT.t[due].next)) due = k;
    if (due < 0) return;
    GT.t[due].next = now + GT.t[due].every;
    gt_show(due, -1, now);
}
