/* aaiw_pick.h - PAD-2621: a co-op player picks a character on Alice's Adventures in Wonderland, part of padrules_aaiw.c.
 *
 * The cabinet has two flipper buttons and Start, and Start adds a player on ball 1.  So the list is picked from with the
 * flippers alone, while the player's first ball waits in the lane: the left one goes back, the right one on, and both held
 * together take the name shown.  Launching the ball or CR_MS takes it too.  A flipper steps as it is let go: by then it
 * is known not to be the first of both.  The includer has padcards.h and PR_SAY; players count from 1. */
#define AP_SHOWN 2000                    /* ms the picked name stays */
static struct {
    int up;                              /* the player picking, 0 nobody */
    int n, at, rows[CR_MAX];
    int left, right;                     /* a press of the flipper that is still to count */
    int wait;                            /* 1 a flipper was held as the list opened, or both took: all up first */
    uint32_t ends;
    int took;                            /* the player whose picked name still shows, 0 nobody */
    uint32_t shown;
} AP;

static void ap_take(uint32_t now, const char *how)
{
    int c = AP.rows[AP.at];
    cr_pick[AP.up] = c;
    PR_SAY("characters: player %d is %s, %s (%s)", AP.up, cr[c].name, AB_KEYS[cr[c].ability], how);
    AP.took = AP.up;
    AP.shown = now + AP_SHOWN;
    AP.up = 0;
}

static void ap_open(int up, uint32_t now, int held)
{
    char names[CR_MAX * 19] = "";
    int k, o = 0;
    AP.n = cr_free(AP.rows);
    for (k = 0; k < AP.n; k++)
        o += snprintf(names + o, sizeof names - (size_t)o, "%s%s", k ? ", " : "", cr[AP.rows[k]].name);
    AP.up = up;
    AP.at = AP.left = AP.right = AP.took = 0;
    AP.wait = held;
    AP.ends = now + CR_MS;
    PR_SAY("characters: player %d picks from %.110s", up, names);
}

/* Each tick.  lane: a player's ball waits to be launched; play: it is in play; up: whose; left, right: the flippers. */
static void ap_tick(uint32_t now, int lane, int play, int up, int left, int right)
{
    int step = 0;
    if (AP.took && (int32_t)(now - AP.shown) >= 0) AP.took = 0;
    if (AP.up && (!PADCARDS_GAME || up != AP.up || (!lane && !play))) {
        PR_SAY("characters: player %d's list closed", AP.up);        /* a tilt, the game over: asked again next ball */
        AP.up = 0;
    }
    if (!AP.up) {
        if (lane && PADCARDS_GAME && cr_on && cr_n && up >= 1 && up <= 4 && cr_pick[up] < 0) ap_open(up, now, left || right);
        return;
    }
    if (play) { ap_take(now, "launched"); return; }
    if ((int32_t)(now - AP.ends) >= 0) { ap_take(now, "time is up"); return; }
    if (AP.wait) { AP.wait = left || right; return; }
    if (left && right) { ap_take(now, "both flippers"); return; }
    if (AP.left && !left) step = -1;
    if (AP.right && !right) step = 1;
    AP.left = left;
    AP.right = right;
    if (step && AP.n > 1) {
        AP.at = (AP.at + step + AP.n) % AP.n;
        PR_SAY("characters: player %d looks at %s", AP.up, cr[AP.rows[AP.at]].name);
    }
}

/* What the panel shows, heading, name and how to pick; 0 nothing. */
static int ap_panel(char *title, size_t nt, char *name, size_t nn, char *hint, size_t nh)
{
    const char *who;
    *hint = 0;
    if (AP.up) {
        who = cr[AP.rows[AP.at]].name;
        cr_title(title, nt, AP.up, AP.rows[AP.at]);
        snprintf(name, nn, AP.n > 1 ? "<  %s  >" : "%s", who);
        snprintf(hint, nh, "Press both flippers to pick");
        return 1;
    }
    if (!AP.took || cr_pick[AP.took] < 0) return 0;
    cr_title(title, nt, AP.took, cr_pick[AP.took]);
    snprintf(name, nn, "%s", cr[cr_pick[AP.took]].name);
    return 1;
}
