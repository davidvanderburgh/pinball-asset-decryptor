/* PAD-2367: hold_ball and auto_launch on Pinball Brothers, at the wire: the game's coil requests as they go to the board
 * (game_out, fast_out).  While a mode holds the ball every request of a coil in the cfg's gate line is taken back and
 * remembered, and asked for again, in order, when the ball is let go; the launch coil's are not (its button is dead
 * meanwhile).  The game's ball search asks too: a request counts only soon after a switch closed, so the search's
 * kicks are not played back.  With auto_launch = no the launch coil fires only on its button (both flippers held
 * where the machine has none, PAD-2743; px_tick kicks when the game does not answer that press).  One thread writes to
 * the board at a time (wr_mx); the mode engine's thread changes `on` and reads what was kept. */
#define PG_KEEP 16
#define PG_PRESS 1.0                       /* the launch button's press counts this long */
#define PG_ASK 12.0                        /* a kick asked for this long after the last switch is the ball search's */
static struct {
    uint8_t can[256];
    volatile int on, by_hand;              /* the ball is held; balls wait for the plunge */
    int launch, lane, button;              /* coil, switch, switch: -1 none */
    int flip[2];                           /* PAD-2743: the flipper buttons that launch where there is no button */
    volatile double pass[256];             /* our own request of this coil is on its way: until when it goes through */
    int kept[PG_KEEP];
    volatile int nkept, dropped;
    volatile double sw_t, press_t;
    volatile uint8_t lv[256];              /* each switch, closed or not: our own, a video mode installed or not */
} PG = {.launch = -1, .lane = -1, .button = -1, .flip = {-1, -1}};

/* the game asks for coil d: 1 = the board must not get it (wr_mx held) */
static int pg_take(int d)
{
    if (d < 0 || d > 255 || (!PG.on && !PG.by_hand)) return 0;
    double now = now_s();
    if (now < PG.pass[d]) return 0;
    if (PG.on && PG.can[d]) {
        PG.dropped++;
        if (d == PG.launch || now - PG.sw_t > PG_ASK) return 1;
        for (int k = 0; k < PG.nkept; k++) if (PG.kept[k] == d) return 1;
        if (PG.nkept < PG_KEEP) { PG.kept[PG.nkept] = d; PG.nkept++; }
        return 1;
    }
    if (PG.by_hand && d == PG.launch && !((PG.button >= 0 && PG.lv[PG.button]) || now - PG.press_t < PG_PRESS)) {
        PG.dropped++;
        return 1;
    }
    return 0;
}

static void pg_edge(int sw, int on)
{
    if (sw >= 0 && sw < 256) PG.lv[sw] = on ? 1 : 0;
    if (!on) return;
    PG.sw_t = now_s();
    if (sw == PG.button) PG.press_t = PG.sw_t;
    if (PG.button < 0 && PG.flip[0] >= 0 && PG.flip[1] >= 0 && (sw == PG.flip[0] || sw == PG.flip[1])
        && PG.lv[PG.flip[0]] && PG.lv[PG.flip[1]]) PG.press_t = PG.sw_t;
}
