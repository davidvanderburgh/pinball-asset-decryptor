/* padrules_votes.h - PAD-2580: what the chat's vote can have done on a Chicago Gaming remake, and (PAD-2633) which mode
 * runs, for the feed's live events, and (PAD-2690) the handicap that came with each player's name, and (PAD-2750) how
 * each run of a mode went.
 *
 * The vote is asked for and drawn by the score feed's library (tools/cgc_emu/cgc_chat.h); the game's score, lamps and
 * modes are the modes' library's.  The feed finds `pad_votes` by name, writes one wish at a time and adds 1 to `ask`;
 * pv_tick, on the game's own thread, does it and sets `got`.  No call goes from one library into the other.
 *
 * Included twice by each host: at its top for the struct (its lamps ask pad_votes.dark first), then with PV_HOST after
 * padrules.h for the rest.  The host gives pv_unpay(points) and, where the game has a ball save to ask for, PV_SAVE. */
#ifndef PV_MAGIC
#define PV_MAGIC 0x34565450u            /* "PTV4": another shape of the struct, another number */
#define PV_MODES 24
#define PV_ENDS 8                       /* the last runs kept for the feed, which looks some 100 times a second */
enum { PV_NONE, PV_MODE, PV_PAY, PV_UNPAY, PV_BALL_SAVE };
struct pad_votes {
    uint32_t magic;                     /* set last */
    int n, save;                        /* the modes; the game has a ball save to ask for */
    const char *name[PV_MODES];         /* as the player sees them */
    volatile int dark;                  /* the feed's: every lamp off while it is set */
    volatile int busy;                  /* a mode of ours or, where it can be told, of the game's runs */
    volatile uint32_t ask, got;         /* a wish was made; it was seen to */
    volatile int what, rc;              /* PV_...; 1 done, 0 not now, -1 never */
    volatile int64_t arg;               /* the mode, the points or the seconds */
    const char *volatile why;
    volatile int active;                /* the mode running now, 1 up; 0 none */
    int levels;                         /* the card has the Handicap option: the feed asks for the names' levels */
    volatile signed char level[4];      /* the feed's: the handicap that came with each player's name, 0 none */
    struct { int mode, player, won; int64_t points; } end[PV_ENDS];     /* run k at k % PV_ENDS: mode 0 up, player 1..4 */
    volatile uint32_t ends;             /* how many runs ended since power-on; written after the run's own fields */
};
#define PR_ENDED(i, who, was_won, pts) do { \
        uint32_t k_ = pad_votes.ends; \
        pad_votes.end[k_ % PV_ENDS].mode = (i); \
        pad_votes.end[k_ % PV_ENDS].player = (who) + 1; \
        pad_votes.end[k_ % PV_ENDS].won = (was_won); \
        pad_votes.end[k_ % PV_ENDS].points = (int64_t)(pts); \
        __sync_synchronize(); \
        pad_votes.ends = k_ + 1; \
    } while (0)
#endif

#if defined PV_HOST && !defined PV_HOST_IN
#define PV_HOST_IN
static void pv_init(void)
{
    int i;
    for (i = 0; i < PR.d->count && i < PV_MODES; i++) pad_votes.name[i] = PRD[i].title;
    pad_votes.n = i;
#ifdef PV_SAVE
    pad_votes.save = 1;
#endif
#ifdef PR_NAMED
    pad_votes.levels = PR_NAMED;
#endif
    __sync_synchronize();
    pad_votes.magic = PV_MAGIC;
}

#ifdef PR_NAMED                         /* padrules_data.h; Pedretti's game has no score feed, so no names and none of this */
/* PAD-2690: mode i's values when the player up has a handicap with their name, by that and the game's difficulty (0 Very
 * Easy .. 4, the host's prh_difficulty); 0: they have none, and the operator's hold. As padpage.h's pg_scale. */
static int prh_difficulty(void);
static unsigned pv_scale(unsigned n, int h, int count, unsigned cap)
{
    static const unsigned char D[5] = {125, 110, 100, 90, 75};
    unsigned th = PR_PAGE.share[h + 3], td = D[prh_difficulty()], r;
    if (!n) return 0;
    if (count) { th = 200 - th; td = 200 - td; }
    r = (unsigned)(((unsigned long long)n * th * td + 5000u) / 10000u);
    return r < 1 ? 1 : r > cap ? cap : r;
}

static const struct pr_lrow *prh_named(int i)
{
    static struct pr_lrow row[PR_MAX_MODES];
    const struct pr_mode *m = &PRD[i];
    struct pr_lrow *r = &row[i];
    int h = pad_votes.level[prh_player() & 3];
    if (!PR_NAMED || !h || h < -3 || h > 3 || !(PR_PAGE.takes >> i & 1)) return 0;
    r->seconds = (uint16_t)pv_scale(m->seconds, h, 0, 0xFFFF);
    r->complete = (uint16_t)pv_scale(m->complete, h, 1, 0xFFFF);
    r->start_count = m->start_count <= 1 ? m->start_count : (uint16_t)pv_scale(m->start_count, h, 1, 0xFFFF);
    r->ball_save = (uint8_t)pv_scale(m->ball_save, h, 0, 120);
    return r;
}
#endif

static int pv_do(int what, int64_t arg, const char **why)
{
    *why = "the machine did not know it";
    if (arg <= 0 && what != PV_MODE) return -1;
    if (what == PV_MODE && (arg < 0 || arg >= pad_votes.n)) return -1;
    if (!PR.in_game || !prh_ball()) { *why = "no ball was in play"; return 0; }
    switch (what) {
    case PV_MODE:
        *why = "another mode was still running";
        if (PR.active >= 0 || prh_busy()) return 0;
        *why = "the mode may not start again yet";
        if (pr_blocked((int)arg)) return -1;
        pr_start((int)arg, "the chat's vote");
        return 1;
    case PV_PAY:
        for (; arg > 0; arg -= 1000000000) prh_award(arg > 1000000000 ? 1000000000u : (uint32_t)arg);
        return 1;
    case PV_UNPAY:
        pv_unpay((uint64_t)arg);
        return 1;
#ifdef PV_SAVE
    case PV_BALL_SAVE:
        *why = "the game gave no ball save";
        return prh_ball_save((int)arg) ? 1 : 0;
#endif
    }
    return -1;
}

static void pv_tick(void)
{
    const char *why = "";
    pad_votes.busy = PR.active >= 0 || prh_busy();
    pad_votes.active = PR.active >= 0 && PR.active < pad_votes.n ? PR.active + 1 : 0;
    if (pad_votes.got == pad_votes.ask) return;
    __sync_synchronize();
    pad_votes.rc = pv_do(pad_votes.what, pad_votes.arg, &why);
    pad_votes.why = why;
    __sync_synchronize();
    pad_votes.got = pad_votes.ask;
}
#endif
