/* padrules_votes.h - PAD-2580: what the chat's vote can have done on a Chicago Gaming remake, and (PAD-2633) which mode
 * runs, for the feed's live events.
 *
 * The vote is asked for and drawn by the score feed's library (tools/cgc_emu/cgc_chat.h); the game's score, lamps and
 * modes are the modes' library's.  The feed finds `pad_votes` by name, writes one wish at a time and adds 1 to `ask`;
 * pv_tick, on the game's own thread, does it and sets `got`.  No call goes from one library into the other.
 *
 * Included twice by each host: at its top for the struct (its lamps ask pad_votes.dark first), then with PV_HOST after
 * padrules.h for the rest.  The host gives pv_unpay(points) and, where the game has a ball save to ask for, PV_SAVE. */
#ifndef PV_MAGIC
#define PV_MAGIC 0x32565450u            /* "PTV2": another shape of the struct, another number */
#define PV_MODES 24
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
};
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
    __sync_synchronize();
    pad_votes.magic = PV_MAGIC;
}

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
