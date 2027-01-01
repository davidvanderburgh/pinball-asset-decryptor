/* pbio_fast.h - padvm_pbio.c's second board protocol: a FAST Neuron (Pinball Brothers' Predator; PAD-1677).
 *
 * Predator is the same two programs as PB's other games (pinprog the rules, vidprog the screen), but pinprog talks to
 * a FAST Neuron over /dev/ttyACM*: ASCII lines ended by '\r', as Barrels of Fun's game does (padvm_fast.c, whose
 * line code this is). The .vmcfg says which (`proto fast`, plugins/pb/video_modes.py).
 *
 *   THE BUTTONS. The board pushes "-L:<hex>" (active) and "/L:<hex>" (inactive). Each moves the shared level (the
 *   screen's process reads the presses); while a play runs, a line of a switch the play owns is rewritten in place to
 *   "/L:" - the same bytes - so the rules never see a press.
 *   THE FLIPPERS AND THE LAUNCHER. The board fires them by the rules the game set with DL: and turns each on and off
 *   with TL:<driver>,<control> (02 off). The game's lines teach us which drivers watch a button the play owns and its
 *   last control of each; a play sends TL:<d>,02 for those and the `block` drivers (the auto-launcher), rewrites the
 *   game's own TL for them while it runs, and gives the game's last control back at the end. Each of our lines is
 *   answered "TL:P"; that many replies are taken out of the stream.
 */
#define NDRV 256

static volatile int fast_fd = -1;                    /* the port the switch lines come on: where our TL: lines go */
static volatile int drv_sw[NDRV];                    /* a driver's rule switch (DL:), -1 none */
static volatile int game_ctl[NDRV];                  /* the game's last TL control of a driver, -1 never */
static volatile int ours_pending;                    /* "TL:P" replies owed to our own lines */
static volatile int n_game_tl;
static int fast_init_done, dl_logged;
static volatile int flip_off, flip_sw[2] = {-1, -1};    /* PAD-2369: a mode has the flippers off; their buttons */

static void fast_init(void)
{
    if (fast_init_done) return;
    fast_init_done = 1;
    for (int d = 0; d < NDRV; d++) { drv_sw[d] = -1; game_ctl[d] = -1; }
}

static int hexval(const char *s, int n, int *ok)
{
    int v = 0, any = 0;
    for (int i = 0; i < n; i++) {
        char c = s[i];
        int d = c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
        if (d < 0) break;
        v = v * 16 + d;
        any = 1;
    }
    *ok = any;
    return v;
}

static int fast_blocked(int d)
{
    if (d >= 0 && d < NDRV && owned(drv_sw[d])) return 1;
    for (int i = 0; i < C.nblock; i++) if (C.block[i] == d) return 1;
    return 0;
}

/* PAD-2369: driver d is a flipper's: its rule watches a flipper button */
static int fast_flipper(int d)
{
    return d >= 0 && d < NDRV && drv_sw[d] >= 0 && (drv_sw[d] == flip_sw[0] || drv_sw[d] == flip_sw[1]);
}

/* one line from the board (b, L bytes, no end): 1 to pass it on (maybe rewritten in place), 0 to take it out */
static int fast_one(int fd, char *b, size_t L)
{
    if (L >= 4 && (b[0] == '-' || b[0] == '/') && b[1] == 'L' && b[2] == ':') {
        int ok, sw = hexval(b + 3, (int)L - 3, &ok);
        if (ok && sw >= 0 && sw < NSW) {
            int act = b[0] == '-';
            if (fast_fd != fd) say("the board's switch lines come on fd %d", fd);
            fast_fd = fd;
            if (S) {
                if (act && !S->lv[sw]) S->presses[sw]++;
                S->lv[sw] = (uint8_t)act;
            }
            if (playing) {
                if (act && is_end(sw)) { end_why = 1; end_sw = sw; }
                if (sw == C.hold && !act) end_why = 2;
                if (owned(sw)) { if (act) n_held_back++; b[0] = '/'; }
            }
            if (pm_menu_hides(sw)) b[0] = '/';
        }
    } else if (L == 4 && !memcmp(b, "TL:P", 4) && ours_pending > 0) {
        ours_pending--;
        return 0;
    }
    return 1;
}

/* the board's lines into the game through read(): levels, the play's buttons held at their level, our replies out */
static size_t fast_in(int fd, char *b, size_t n, size_t cap)
{
    fast_init();
    size_t out = 0, i = 0;
    while (i < n) {
        size_t j = i;
        while (j < n && b[j] != '\r' && b[j] != '\n') j++;
        if (j >= n) { memmove(b + out, b + i, n - i); out += n - i; break; }
        if (fast_one(fd, b + i, j - i)) {
            memmove(b + out, b + i, j + 1 - i);
            out += j + 1 - i;
        }
        i = j + 1;
    }
    if (out == 0 && n > 0) {                          /* all of it was ours: one line that changes nothing */
        char t[16];
        int l = snprintf(t, sizeof t, "/L:%02X\r", C.sw_left & 0xff);
        if ((size_t)l <= cap) { memcpy(b, t, (size_t)l); out = (size_t)l; }
        else { b[0] = '\r'; out = 1; }
    }
    return out;
}

/* the board's lines through the C library's FILE (Predator: fast_read's fgets on an fdopen'd port, in its own OS
 * thread): each line is handled whole, and one read can hold several (PAD-2748); our own replies are taken out, and a read
 * of nothing else is read past */
static int fast_fgets_line(int fd, char *s)
{
    fast_init();
    char *out = s;
    int keep = 0;
    do {
        size_t L = strcspn(s, "\r\n"), all = L + strspn(s + L, "\r\n");
        if (fast_one(fd, s, L)) { memmove(out, s, all); out += all; keep = 1; }
        s += all;
    } while (*s);
    *out = 0;
    return keep;
}

/* the game's lines to the board: which drivers fire on the play's buttons, and the game's own control of each */
static int pg_take(int d);                                         /* PAD-2367: pbgate.h */
static int pq_take(int d);                                         /* PAD-2488: pbquiet.h */
static void pq_exp(char *s, size_t L);
static void fast_out(char *b, size_t n)
{
    fast_init();
    size_t i = 0;
    while (i < n) {
        size_t j = i;
        while (j < n && b[j] != '\r') j++;
        size_t L = j - i;
        if (L > 3 && b[i + 2] == ':' && (b[i] == 'D' || b[i] == 'T') && b[i + 1] == 'L') {
            char *s = b + i + 3, *e = b + j, *c1 = memchr(s, ',', (size_t)(e - s));
            int ok, d = hexval(s, (int)(e - s), &ok);
            if (ok && c1 && d >= 0 && d < NDRV) {
                if (b[i] == 'D') {
                    char *c2 = memchr(c1 + 1, ',', (size_t)(e - c1 - 1));
                    if (c2) {
                        int ok2, sw = hexval(c2 + 1, (int)(e - c2 - 1), &ok2);
                        if (ok2) drv_sw[d] = sw;
                        if (ok2 && C.ok && owned(sw) && dl_logged++ < 16)
                            say("the game's rule on driver %X watches switch %d (a button the play owns): %.*s", d, sw,
                                (int)L, b + i);
                    }
                } else {
                    int ok2, ctl = hexval(c1 + 1, (int)(e - c1 - 1), &ok2);
                    if (ok2) {
                        game_ctl[d] = ctl;
                        if (playing && fast_blocked(d) && e - c1 - 1 >= 2) { c1[1] = '0'; c1[2] = '2'; n_game_tl++; }
                        else if (flip_off && fast_flipper(d) && e - c1 - 1 >= 2) { c1[1] = '0'; c1[2] = '2'; }    /* PAD-2369 */
                        /* PAD-2037: a custom mode's play holds the ball in a hole: the game's kicks of it kept back */
                        else if (playing && play_mode >= 0 && d == play_kick && ctl == 1 && e - c1 - 1 >= 2) {
                            c1[1] = '0'; c1[2] = '2'; n_game_tl++;
                        }
                        else if (ctl == 1 && e - c1 - 1 >= 2 && (pq_take(d) || pg_take(d))) { c1[1] = '0'; c1[2] = '2'; }     /* PAD-2367 */
                    }
                }
            }
        } else pq_exp(b + i, L);                                  /* PAD-2488: the shaker motor's line */
        i = j + 1;
    }
}

/* our own line to the board, between the game's (never inside one) */
static void fast_line(const char *s)
{
    int fd = fast_fd;
    if (fd < 0 || !real_write) return;
    pthread_mutex_lock(&wr_mx);
    ours_pending++;
    if (real_write(fd, s, strlen(s)) < 0) ours_pending--;
    pthread_mutex_unlock(&wr_mx);
}

static void fast_drivers(int off)
{
    char s[32], said[400] = "";
    size_t k = 0;
    fast_init();
    if (off) n_game_tl = 0;
    for (int d = 0; d < NDRV; d++) {
        /* a driver the game never sent a control for follows its DL: rule (control 00), and goes back to it */
        if (!fast_blocked(d) || (game_ctl[d] < 0 && drv_sw[d] < 0)) continue;
        int ctl = off || (flip_off && fast_flipper(d)) ? 2 : (game_ctl[d] < 0 ? 0 : game_ctl[d]);
        snprintf(s, sizeof s, "TL:%X,%02X\r", d, ctl);
        fast_line(s);
        if (k < sizeof said - 12) k += (size_t)snprintf(said + k, sizeof said - k, " %X=%02X", d, ctl);
    }
    say("%s: the play's drivers %s:%s", C.slug, off ? "off" : "back as the game had them", said);
}

/* PAD-2369: a mode's flippers block: only the flippers' drivers, and back to the game's last control of each. *held*:
 * a menu has the drivers off, and gives them back itself when it closes. */
static void fast_flippers(int off, int left, int right, int held)
{
    char s[32], said[200] = "";
    size_t k = 0;
    fast_init();
    if (off == flip_off) return;
    flip_sw[0] = left;
    flip_sw[1] = right;
    flip_off = off;
    for (int d = 0; d < NDRV; d++) {
        if (!fast_flipper(d) || (!off && (held || (playing && fast_blocked(d))))) continue;
        int ctl = off ? 2 : (game_ctl[d] < 0 ? 0 : game_ctl[d]);
        snprintf(s, sizeof s, "TL:%X,%02X\r", d, ctl);
        fast_line(s);
        if (k < sizeof said - 12) k += (size_t)snprintf(said + k, sizeof said - k, " %X=%02X", d, ctl);
    }
    say("modes: the flippers %s:%s", off ? "off" : "back as the game had them", said);
}

/* the game has the flippers on: a ball in play */
static int fast_flippers_on(void)
{
    fast_init();
    for (int d = 0; d < NDRV; d++)
        if (game_ctl[d] == 0 && (drv_sw[d] == C.sw_left || drv_sw[d] == C.sw_right)) return 1;
    return 0;
}
