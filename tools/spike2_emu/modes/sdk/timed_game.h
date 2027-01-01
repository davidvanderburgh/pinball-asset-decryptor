/* PAD-2778: TIMED GAME - every player gets the same minutes of play.
 *
 * Picked on the start menu, the game plays its own rules and modes as ever, but each player has one long ball: a
 * drained ball comes straight back until that player's minutes are gone, and the first drain after that ends their
 * turn. The minutes are the service menu's TIMED GAME row (2 to 15). The clock counts only while a ball is in play.
 *
 * Included by pad_mode_runtime.c after the timed practice (ftq_*), which has one clock that never stops and one player.
 *
 * timedgame.cfg beside the runtime (plugins/stern/timed_game.py):
 *   row <address>              the TIMED GAME row's value, read as each game starts
 *   minutes <n>                the minutes when the game had no room for the row
 *   left|right|action <id>     the flipper buttons' and the Action button's switches, for the pick on the BALL line
 *   caption <id>               Standard's caption message, where the start menu is an object (Bond 60th)
 *   table <address>, ball <n>  the message table and its "BALL %d" line, where the port has none
 * On a start menu PAD draws (modeselect.cfg `takeover`) the entry's place is that file's `timed <folder path>|<name>`. */

/* timed: the pure part (tests/test_pad2778_timed_game.py compiles from here to "timed: end") */
#define TMG_MIN 2u
#define TMG_MAX 15u
#define TMG_START 5u                    /* the row's start value, and what an unreadable row means */
#define TMG_STEP_MAX 500ul              /* a tick later than this counts as this: a stalled game eats no time */
#define TMG_SERVE_MS 3000ul             /* a ball given back and not seen in the shooter lane: in play by now */
#define TMG_TURN_MS 20000ul             /* ... a turn's first ball */
#define TMG_SAVE_AHEAD_MS 4000ul        /* the ball save is asked for again this long before it runs out */
#define TMG_RETRY_MS 2000ul
enum { TMG_IDLE, TMG_TURN, TMG_SERVE, TMG_PLAY, TMG_OVER };

struct tmg_clock {
    unsigned long left[5];              /* each player's ms left, 1-4 */
    unsigned long last, at;             /* the last step, and when this state began */
    unsigned who, turns, saves;         /* the player up, the ball starts and the saved balls seen so far */
    int st, lane_was;
};
/* what the game says now: a ball in the shooter lane (1, 0, or -1 not known), the balls in play (-1 not known), the
 * player up (0 none), and the counts of ball starts and of balls a ball save gave back */
struct tmg_now { int lane, balls; unsigned player, turns, saves; };

static unsigned tmg_minutes_of(unsigned v) { return v < TMG_MIN || v > TMG_MAX ? TMG_START : v; }

static void tmg_clock_begin(struct tmg_clock *c, unsigned minutes, const struct tmg_now *g, unsigned long now)
{
    unsigned p;
    for (p = 0; p < 5; p++) c->left[p] = minutes * 60000ul;
    c->last = c->at = now;
    c->who = g->player;
    c->turns = g->turns;
    c->saves = g->saves;
    c->st = TMG_TURN;
    c->lane_was = g->lane == 1;
}

static void tmg_state(struct tmg_clock *c, int st, unsigned long now)
{
    c->st = st;
    c->at = now;
    c->lane_was = 0;
}

/* one look at the game; 1 when this one took the player's last moment */
static int tmg_clock_step(struct tmg_clock *c, const struct tmg_now *g, unsigned long now)
{
    unsigned long step = now - c->last, quiet;
    unsigned p = g->player;
    int saved = g->saves != c->saves;
    c->last = now;
    c->saves = g->saves;
    if (step > TMG_STEP_MAX) step = TMG_STEP_MAX;
    if (c->st == TMG_IDLE || !p || p > 4u) return 0;
    if (p != c->who || g->turns != c->turns) {              /* the next turn */
        c->who = p;
        c->turns = g->turns;
        tmg_state(c, TMG_TURN, now);
    }
    if (c->st == TMG_OVER) {                                /* its bonus; a game whose ball start is not heard of */
        if (g->lane != 1 || now - c->at < 1000ul) return 0;
        tmg_state(c, TMG_TURN, now);
    }
    if (c->st == TMG_TURN || c->st == TMG_SERVE) {          /* a ball on its way to the player: the clock waits */
        if (g->lane == 1) { c->lane_was = 1; return 0; }
        quiet = c->st == TMG_SERVE ? TMG_SERVE_MS : TMG_TURN_MS;
        if (!c->lane_was && now - c->at < quiet) return 0;
        tmg_state(c, TMG_PLAY, now);
        return 0;
    }
    if (g->balls <= 1 && (saved || g->lane == 1)) {         /* the only ball drained and is given back, or fell back */
        tmg_state(c, TMG_SERVE, now);
        c->lane_was = g->lane == 1;
        return 0;
    }
    if (!g->balls || !c->left[p]) return 0;
    c->left[p] = c->left[p] > step ? c->left[p] - step : 0;
    return !c->left[p];
}

/* the player's ball ended: 1 when they have time left (a tilt, or a save the game refused) and shoot again */
static int tmg_ball_over(struct tmg_clock *c, unsigned long now)
{
    if (c->st == TMG_IDLE || c->st == TMG_OVER) return 0;
    tmg_state(c, TMG_OVER, now);
    return c->who >= 1u && c->who <= 4u && c->left[c->who] != 0;
}

/* the seconds of ball save to ask for, 0 none now: never past the player's own time, at most the game's 120 */
static unsigned tmg_save_wanted(const struct tmg_clock *c, unsigned long until, unsigned long now)
{
    unsigned long left = c->who <= 4u ? c->left[c->who] : 0, secs;
    if (c->st != TMG_PLAY || !left) return 0;
    if (until && until > now && until - now > TMG_SAVE_AHEAD_MS) return 0;
    if (until && until > now && until - now + 500ul >= left) return 0;     /* it lasts to the end already */
    secs = (left + 999ul) / 1000ul;
    return secs > 120ul ? 120u : (unsigned)secs;
}

/* the words on the game's BALL line */
static void tmg_words(char *w, unsigned cap, unsigned long left_ms)
{
    unsigned long s = (left_ms + 999ul) / 1000ul;
    if (!s) pm_snprintf(w, cap, "LAST BALL");
    else pm_snprintf(w, cap, "TIME %lu:%02lu", s / 60ul, s % 60ul);
}
/* timed: end */

#if PM_A64
static const char *const TMG_CFGS[] = { "/games/pad/padmode/timedgame.cfg", "/dump/timedgame.cfg" };
#else
static const char *const TMG_CFGS[] = { "/usr/local/padmode/timedgame.cfg", "/dump/timedgame.cfg" };
#endif
#define TMG_MSG_ID 0xC0095u                     /* our borrow of the BALL line (COOP_MSG_ID + 5) */
#define TMG_KIND 0x400u                         /* the entry's kind on a list menu until a pick makes it Standard's */
#define TMG_PICK_MS 20000ul                     /* a game beginning this soon after the menu showed our entry is it */
static struct {
    int armed, live, line;                      /* line: picked on the BALL line (no start menu, or no room on it) */
    pm_addr row;
    unsigned start;                             /* the cfg's minutes: no row to read */
    unsigned left, right, action;
    unsigned caption;                           /* Standard's caption message, for the object menu (Bond 60th) */
    unsigned minutes, overs, game, game_over_n;  /* this game's length; the counts as it began */
    unsigned hs_game, hs_minutes;               /* the game whose high score is a timed game's */
    unsigned long began, saved_until, gone;
    int pending;                                /* the start menu's cursor is on our entry */
    unsigned long seen;                         /* ... when it was last */
    int gave;                                   /* an extra ball of ours waits in the game's count */
    int stopping;                               /* the time is up: the game's own ball saves are ended too */
    char shown[24];
    struct tmg_clock c;
} tmg;
static char tmg_name[40] = "TIMED GAME";        /* the entry's name: its address marks our entry on a list menu */

static unsigned tmg_row_minutes(void)
{
    return tmg_minutes_of(tmg.row ? *(volatile const unsigned *)(unsigned long)tmg.row : tmg.start);
}

static const char *tmg_entry_name(void)
{
    pm_snprintf(tmg_name, sizeof tmg_name, "TIMED GAME %u MIN", tmg_row_minutes());
    return tmg_name;
}

/* the entry on a start menu PAD letters: the owner's own name as it is; else the minutes, alone where the heading over
 * them already says TIMED GAME (*headed*) */
static const char *tmg_menu_name(const char *name, int headed)
{
    static char w[40];
    if (!str_eq(name, "TIMED GAME")) return name;
    pm_snprintf(w, sizeof w, headed ? "%u MINUTES EACH" : "TIMED GAME %u MIN", tmg_row_minutes());
    return w;
}

static void tmg_line(const char *w)             /* 0: the game's words back */
{
    if (!w) {
        if (tmg.shown[0]) pm_message_restore(TMG_MSG_ID);
        tmg.shown[0] = 0;
        return;
    }
    if (coop_ball_msg < 0 || str_eq(w, tmg.shown)) return;
    if (ball_line_borrow(TMG_MSG_ID, w)) str_copy(tmg.shown, sizeof tmg.shown, w, sizeof tmg.shown);
}

/* D&D's character select covers the BALL line while the first ball waits: its own title says the pick then. 0: the
 * game's words back */
#define TMG_SIGN_ID 0xC0096u
static void tmg_sign(const char *w)
{
    static int at = -2;                         /* the title's message, -1: this game has none */
    char t[48];
    if (!w) { pm_message_restore(TMG_SIGN_ID); return; }
    if (at == -2) at = coop_msg_find("%s SELECT A CHARACTER");
    if (at < 0) return;
    pm_snprintf(t, sizeof t, "%s ON", w);
    message_borrow(TMG_SIGN_ID, (unsigned)at, t);
    say("timed game: the character select's title says %s", t);
}

static void tmg_off(const char *why)
{
    volatile unsigned char *n;
    if (!tmg.live) return;
    tmg.live = 0;
    tmg.c.st = TMG_IDLE;
    tmg_line(0);
    if (tmg.gave && (n = extra_ball_byte()) && *n == 1u) *n = 0;     /* the next game's first ball owes nothing */
    tmg.gave = 0;
    say("timed game: over (%s)", why);
}

/* on until its game is over: the ticks stop with the game, so the getters ask here too */
static int tmg_on(void)
{
    if (tmg.live && prc_overs() != tmg.overs) tmg_off("the game ended");
    return tmg.live;
}

/* the start menu's cursor was on our entry a moment ago, and no game has begun since */
static int tmg_pending(void)
{
    return tmg.pending && pm_ms() - tmg.seen < TMG_PICK_MS;
}

/* the cursor on our entry: co-op's and Prolonged Competition's own words for the same line stay off it */
static int tmg_cursor(void) { return tmg.pending; }

static int tmg_one_ball(void) { return tmg_on() || (tmg_pending() && !pm_in_game()); }

/* this player's time is gone: an extra ball the game gave them is not played */
static int tmg_no_extra(void)
{
    return tmg_on() && !(tmg.c.who >= 1u && tmg.c.who <= 4u && tmg.c.left[tmg.c.who]);
}

static unsigned tmg_report_minutes(void) { return tmg_on() ? tmg.minutes : 0u; }

static void tmg_see(struct tmg_now *g)
{
    int ev = pm_event("ball_start");
    g->lane = msel_lane();
    if (g->lane < 0) g->lane = game_flag((unsigned)pm_port_value("ball_launch_flag", 0));
    g->balls = pm_balls_in_play();
    g->player = pm_player();
    g->turns = ev >= 0 ? event_count(ev) : 0u;
    g->saves = pm_ball_saves();
}

/* *out*: the launch itself took the pick, so the first ball is on its way out and its clock waits for nothing */
static void tmg_begin(const char *how, int out)
{
    struct tmg_now g;
    tmg.pending = 0;
    if (!tmg.armed) return;
    if (tmg.live) tmg_off("a new pick");
    tmg.minutes = tmg_row_minutes();
    tmg.overs = prc_overs();
    tmg.game = tmg.hs_game = chg_game_now();
    tmg.hs_minutes = tmg.minutes;
    tmg.began = pm_ms();
    tmg.saved_until = tmg.gone = 0;
    tmg.gave = tmg.stopping = 0;
    tmg.live = 1;
    tmg_see(&g);
    tmg_clock_begin(&tmg.c, tmg.minutes, &g, tmg.began);
    if (out) tmg.c.lane_was = 1;
    chg_balls_set(1);
    insider_taint("this is a timed game", 0);
    say("timed game: %u minute(s) for each player (%s) - a drained ball comes back until they are gone", tmg.minutes, how);
}

/* every STARTM_POLL_TICKS of the game's tick */
static void tmg_tick(void)
{
    struct tmg_now g;
    unsigned long now = pm_ms();
    unsigned secs, game;
    int was;
    char w[24];
    if (!tmg.armed) return;
    if (!tmg_on()) {
        if (!tmg.pending) return;
        if (!tmg_pending()) { tmg.pending = 0; return; }
        if (!pm_in_game() || !pm_player()) return;
        tmg_begin("picked on the start menu", 0);
        return;
    }
    game = chg_game_now();
    if (game != tmg.game) {                             /* some builds count the game after its first ball's start */
        if (now - tmg.began > 5000ul) {                 /* Start held with the left flipper: a new game, no game over */
            tmg.hs_game = 0;
            tmg_off("another game began");
            return;
        }
        tmg.game = tmg.hs_game = game;
    }
    if (!pm_player()) {
        if (!tmg.gone) tmg.gone = now | 1ul;
        else if (now + 1ul - tmg.gone > 5000ul) tmg_off("no player is up");
        return;
    }
    tmg.gone = 0;
    insider_taint("this is a timed game", 0);
    tmg_see(&g);
    was = tmg.c.st;
    if (tmg_clock_step(&tmg.c, &g, now)) {
        say("timed game: player %u's time is up - the next drain ends the turn", tmg.c.who);
        tmg.saved_until = 0;
    }
    if (tmg.c.st != was) {
        if (tmg.c.st == TMG_TURN) tmg.gave = 0, tmg.saved_until = 0;
        if (tmg.c.st == TMG_SERVE) tmg.saved_until = 0;
        say("timed game: player %u, %lu s left - %s", tmg.c.who, tmg.c.left[tmg.c.who] / 1000ul,
            tmg.c.st == TMG_PLAY ? "the clock runs" : tmg.c.st == TMG_SERVE
            ? "a ball is given back, the clock waits" : "the clock waits for the launch");
    }
    if ((secs = tmg_save_wanted(&tmg.c, tmg.saved_until, now)) != 0) {
        if (pm_ball_save(secs)) tmg.saved_until = now + secs * 1000ul;
        else tmg.saved_until = now + TMG_SAVE_AHEAD_MS + TMG_RETRY_MS;     /* a drain being served: soon again */
    }
    if (tmg.c.st == TMG_PLAY && !tmg.c.left[tmg.c.who] && pm_ball_save_left() > 0) pm_ball_save_end();
    if (tmg.c.st == TMG_OVER) { tmg_line(0); return; }
    tmg_words(w, sizeof w, tmg.c.left[tmg.c.who]);
    tmg_line(w);
}

/* from on_ball_end, on the game's thread, before its take-an-extra-ball test */
static void tmg_ball_end(void)
{
    volatile unsigned char *n;
    if (!tmg_on()) return;
    tmg_line(0);
    n = extra_ball_byte();
    if (!tmg_ball_over(&tmg.c, pm_ms())) {
        if (n && *n && tmg_no_extra()) *n = 0;
        say("timed game: player %u's turn is over", tmg.c.who);
        return;
    }
    if (n && !*n) { *n = 1; tmg.gave = 1; }
    say("timed game: player %u's ball ended with %lu s left - %s", tmg.c.who, tmg.c.left[tmg.c.who] / 1000ul,
        n ? "they shoot again" : "this build names no extra ball count, so the turn is over");
}

/* in the game's player change: a build with no balls-per-game getter to answer is told the last player's ball is past
 * any game's last one */
static unsigned tmg_change(unsigned r0, unsigned r1, unsigned r2, unsigned r3)
{
    volatile unsigned char *up = (volatile unsigned char *)(unsigned long)data("coop_player");
    volatile unsigned char *n = extra_ball_byte();
    unsigned was = up ? up[1] : 0, p = pm_player(), ret, last = p && p >= prc_players() && !(n && *n);
    int forced = up && last && !chg_balls_hooked();
    if (forced) up[1] = 100;
    ret = coop_change_game(r0, r1, r2, r3);
    if (forced && (ret & 0xffu)) up[1] = (unsigned char)was;
    say("timed game: the player change after player %u of %u - %s", p, prc_players(), !(ret & 0xffu) ? "the game is over"
        : pm_player() == p ? "the same player again" : "the next player");
    return ret;
}

/* the game's end, before its high scores: a timed game goes on a board of its own, one for each length */
static void tmg_scores_end(void)
{
    char t[40];
    if (!tmg.hs_game || tmg.hs_game != chg_game_now()) return;
    tmg.hs_game = 0;
    pm_snprintf(t, sizeof t, "TIMED GAME %u MIN", tmg.hs_minutes);
    chg_scores_picked(~0u, t, 0);
}

/* ---- the start menu ---------------------------------------------------------------------------------------------- */
static void tmg_cursor_on(int on)
{
    if (on != tmg.pending) say("timed game: %s %s on the start menu", tmg_entry_name(), on ? "picked" : "no longer picked");
    tmg.pending = on;
    if (on) tmg.seen = pm_ms();
}

static void tmg_no_room(unsigned cap)
{
    if (tmg.line) return;
    tmg.line = 1;
    say("timed game: no room on the start menu (it holds %u) - picked on the BALL line instead", cap);
    tmg_line_arm();
}

static int tmg_entry_at(const unsigned char *ent, unsigned kat, unsigned nat)
{
    return *(const unsigned *)(ent + kat) == TMG_KIND || *(const pm_addr *)(ent + nat) == (pm_addr)(unsigned long)tmg_name;
}

/* a menu of records (comp_menu_built's shape): Standard's entry once more, under our name */
static void tmg_menu_built(pm_reg *r)
{
    unsigned char *fsp;
    unsigned *count = menu_count_of(r, &fsp);
    unsigned char *list = fsp + pm_port_value("challenge_menu_list_at", 0);
    unsigned cap = (unsigned)pm_port_value("challenge_menu_cap", 0), es = (unsigned)pm_port_value("challenge_menu_entry", 12);
    unsigned kat = MENU_KIND_AT, cat = MENU_CAPTION_AT, nat = MENU_NAME_AT, i, k, n, tmpl = 0;
    static int said;
    if (!count || custom_menus_off()) return;
    n = *count;
    if (n > cap || !n || (es != 12 && es != 16 && es != 20 && es != 24) || kat + 4 > es || nat + sizeof(pm_addr) > es
        || cat + 2 > es || (sizeof(pm_addr) == 8 && (nat & 7)))
        return;
    for (i = 0; i < n; i++) {
        if (tmg_entry_at(list + es * i, kat, nat)) return;              /* an every-frame site: there already */
        if (!*(unsigned *)(list + es * i + kat)) tmpl = i;
    }
    if (n >= cap) { tmg_no_room(cap); return; }
    for (k = 0; k < es; k++) list[es * n + k] = list[es * tmpl + k];
    *(unsigned *)(list + es * n + kat) = TMG_KIND;
    tmg_entry_name();
    *(pm_addr *)(list + es * n + nat) = (pm_addr)(unsigned long)tmg_name;
    *count = n + 1;
    if (!said++) say("timed game: on the start menu as entry %u of %u (%s)", n + 1, n + 1, tmg_name);
}

static void tmg_menu_picked(pm_reg *r)
{
    long back = pm_port_value("challenge_menu_pick_back", 0), kreg = pm_port_value("challenge_menu_pick_reg", 3);
    unsigned char *ent = back > 0 ? (unsigned char *)(unsigned long)(r[3] - (unsigned)back) - MENU_KIND_AT : 0;
    int on;
    if (back <= 0 && (kreg < 0 || kreg > (sizeof(pm_addr) == 8 ? 8 : 3))) return;
    on = back > 0 ? tmg_entry_at(ent, MENU_KIND_AT, MENU_NAME_AT) : (unsigned)r[kreg] == TMG_KIND;
    tmg_cursor_on(on);
    if (!on) return;
    if (back > 0) *(unsigned *)(ent + MENU_KIND_AT) = 0;                /* the game plays it as Standard */
    else r[kreg] = 0;
}

/* a menu of game-mode indices (comp_menu_frame's shape): Standard's index once more, its name message ours while the
 * cursor is on it */
static unsigned long tmg_frame_sp;
static unsigned tmg_frame_at, tmg_frame_msg;
static void tmg_frame_restore(void)
{
    if (tmg_frame_msg) pm_message_restore(tmg_frame_msg);
    tmg_frame_msg = 0;
}

static void tmg_menu_frame(pm_reg *r)
{
    unsigned char *sp = FULL_SP(r);
    long lreg = pm_port_value("comp_menu_frame_list_reg", -1), nreg = pm_port_value("comp_menu_frame_count_reg", -1);
    long last_at = pm_port_value("comp_menu_frame_last_at", -1);
    unsigned last = pm_port_value("comp_menu_frame_count_last", 0) ? 1u : 0u;
    unsigned moved = pm_port_value("comp_menu_frame_moved", 0) ? 1u : 0u;
    unsigned cap = (unsigned)pm_port_value("comp_menu_frame_cap", 0);
    unsigned creg = (unsigned)pm_port_value("comp_menu_frame_cursor_reg", 99);
    unsigned breg = (unsigned)pm_port_value("comp_menu_frame_buttons_reg", moved ? 0 : 99);
    unsigned idx = (unsigned)pm_port_value("comp_menu_end_index", 0), msg = (unsigned)pm_port_value("comp_menu_end_msg", 0);
    unsigned *list, *count, n, at, c;
    int copy = 0;
    if (lreg > FULL_REG_LAST || nreg > FULL_REG_LAST || creg > FULL_REG_LAST || breg > FULL_REG_LAST) return;
    if (custom_menus_off()) { tmg_frame_restore(); tmg_cursor_on(0); return; }
    list = lreg >= 0 ? (unsigned *)(unsigned long)r[lreg]
                     : (unsigned *)(sp + (unsigned)pm_port_value("comp_menu_frame_list_at", 0));
    count = nreg >= 0 ? (unsigned *)&r[nreg] : (unsigned *)(sp + (unsigned)pm_port_value("comp_menu_frame_count_at", 0));
    if (lreg < 0) list = frame_list_read(r, "comp_menu_frame", list, cap, &copy);
    n = *count + last;
    if (!idx || !msg || n > cap) return;
    if ((unsigned long)sp != tmg_frame_sp || tmg_frame_at >= n || list[tmg_frame_at] != idx) {      /* a new menu */
        tmg_frame_sp = (unsigned long)sp;
        tmg_frame_restore();
        at = frame_append_at(list, n, copy);
        if (at >= cap) { tmg_frame_at = cap; tmg_no_room(cap); return; }
        tmg_frame_at = at;
        list[at] = idx;
        frame_own(list, at);
        *count += at + 1 - n;
        if (last_at > 0) *(unsigned *)(sp + last_at) = at;
        say("timed game: on the start menu as entry %u of %u (game-mode index %u)", at + 1, at + 1, idx);
    }
    c = moved ? (unsigned)r[creg]
        : comp_frame_cursor((unsigned)r[creg], *count + last, sty_menu_up() ? 0u : r[breg] & 4u,
                            sty_menu_up() ? 0u : r[breg] & 2u);
    tmg_cursor_on(c == tmg_frame_at);
    if (tmg.pending) {
        pm_message_set(msg, tmg_entry_name());
        tmg_frame_msg = msg;
    } else
        tmg_frame_restore();
}

/* Bond 60th's menu, an object (comp_menu_obj_built) */
static unsigned long tmg_obj_menu;
static unsigned tmg_obj_at;
static void tmg_menu_obj_built(pm_reg *r)
{
    unsigned reg = (unsigned)pm_port_value("comp_menu_obj_reg", 13), vec = (unsigned)pm_port_value("comp_menu_obj_vec", 0);
    unsigned (*add)(unsigned, unsigned, unsigned, unsigned, unsigned, unsigned, unsigned)
        = (unsigned (*)(unsigned, unsigned, unsigned, unsigned, unsigned, unsigned, unsigned))(unsigned long)
          fn("comp_menu_obj_add_fn");
    unsigned char *menu;
    unsigned n;
    if (reg > 12 || !vec || !add || custom_menus_off()) return;
    menu = (unsigned char *)(unsigned long)r[reg];
    n = (*(unsigned *)(menu + vec + 4) - *(unsigned *)(menu + vec)) / 24u;
    if (!n) return;
    tmg_entry_name();
    add((unsigned)r[reg], 1u, (unsigned)pm_port_value("comp_menu_obj_end_kind", 0), 0u, 0u,
        tmg.caption, (unsigned)(unsigned long)tmg_name);
    if ((*(unsigned *)(menu + vec + 4) - *(unsigned *)(menu + vec)) / 24u != n + 1) {
        say("timed game: the start menu's add did not take the entry");
        return;
    }
    tmg_obj_menu = (unsigned long)menu;
    tmg_obj_at = n;
    say("timed game: on the start menu as entry %u of %u (%s)", n + 1, n + 1, tmg_name);
}

static void tmg_menu_obj_pick(pm_reg *r)
{
    unsigned reg = (unsigned)pm_port_value("comp_menu_obj_pick_reg", 13), at = (unsigned)pm_port_value("comp_menu_obj_index", 0);
    if (reg > 12 || !at) return;
    tmg_cursor_on((unsigned long)r[reg] == tmg_obj_menu && *(const unsigned *)(unsigned long)(r[reg] + at) == tmg_obj_at);
}

/* ---- its place on a start menu of our own (the frame menus: Godzilla, Foo Fighters, Avengers) ---------------------- */
static int tmg_slot(const char *path, const char *name)
{
    int k;
    for (k = 0; k < N_OWN_CHALLENGE && own_challenge[k].fn; k++) ;
    if (k >= N_OWN_CHALLENGE) return 0;
    own_challenge[k].fn = msel_take;
    own_challenge[k].by = 0;
    own_challenge[k].launch = 0;
    challenge_words(own_challenge[k].name, name);
    str_copy(own_challenge[k].folder, sizeof own_challenge[k].folder, path, sizeof own_challenge[k].folder);
    own_challenge[k].stock = FRAME_TIMED_STOCK;
    return 1;
}

/* modeselect.cfg `timed <folder path>|<name>` */
static void tmg_place(const char *p)
{
    char path[FRAME_PATH_MAX];
    unsigned i = 0;
    while (*p && *p != '|' && i + 1 < sizeof path) path[i++] = *p++;
    path[i] = 0;
    if (*p == '|' && p[1]) tmg_slot(path, p + 1);
}

/* ---- the pick on the BALL line, while a game's first ball waits (msel_ball_tick's) --------------------------------- */
static int tmg_on_line(void) { return tmg.armed && tmg.line && !custom_menus_off(); }

static void tmg_line_arm(void)
{
    if (coop_ball_msg < 0) coop_ball_find();
    if (coop_ball_msg < 0 || !tmg.left || !tmg.right) {
        say("timed game: cannot be picked on this build - %s", coop_ball_msg < 0
            ? "no \"BALL %d\" line was found to show it on" : "the cfg names no flipper buttons");
        return;
    }
    if (!msel.left) msel.left = tmg.left;
    if (!msel.right) msel.right = tmg.right;
    if (!msel.action) msel.action = tmg.action;
    msel.ball = 1;
    msel_live = 1;
}

/* ---- arming ------------------------------------------------------------------------------------------------------ */
static int tmg_read(char *raw, unsigned cap)
{
    long n = -1;
    unsigned k;
    for (k = 0; k < sizeof TMG_CFGS / sizeof TMG_CFGS[0] && n < 0; k++) n = pm_read_file(TMG_CFGS[k], raw, cap - 1);
    if (n <= 0) return 0;
    raw[n] = 0;
    return (int)n;
}

/* the card has the option: it wants the whole arming (msel_wanted's) */
static int tmg_wanted(void)
{
    static char raw[512];
    return tmg_read(raw, sizeof raw) > 0;
}

static void tmg_arm(void)
{
    static char raw[512];
    int n = tmg_read(raw, sizeof raw), i, start = 0, ok, k, own = 0, list, frame, objm;
    pm_addr table = 0;
    long ball = -1;
    if (!n) return;
    for (i = 0; i <= n; i++)
        if (i == n || raw[i] == '\n' || raw[i] == '\r') {
            const char *p = raw + start;
            raw[i] = 0;
            start = i + 1;
            if (str_starts(p, "row ")) {
                p += 4;
                tmg.row = (pm_addr)number(&p, &ok);
                tmg.row = ok && tmg.row ? setting_addr(tmg.row) : 0;
                if (tmg.row && !maps_has(tmg.row, sizeof(unsigned), MAP_R)) tmg.row = 0;
            } else if (str_starts(p, "minutes ")) { p += 8; tmg.start = (unsigned)number(&p, &ok); }
            else if (str_starts(p, "left ")) { p += 5; tmg.left = (unsigned)number(&p, &ok); }
            else if (str_starts(p, "right ")) { p += 6; tmg.right = (unsigned)number(&p, &ok); }
            else if (str_starts(p, "action ")) { p += 7; tmg.action = (unsigned)number(&p, &ok); }
            else if (str_starts(p, "caption ")) { p += 8; tmg.caption = (unsigned)number(&p, &ok); }
            else if (str_starts(p, "table ")) { p += 6; table = (pm_addr)number(&p, &ok) + (pm_addr)game_base; }
            else if (str_starts(p, "ball ")) { p += 5; ball = (long)number(&p, &ok); }
        }
    chg_getters_hook();
    balls_at_arm();
    if (!chg_balls_hooked() && !(data("coop_player") && data("coop_players") && chg_change_hook())) {
        say("timed game: off - this build names neither the balls in a game nor the change of player, so it could not "
            "end a turn");
        return;
    }
    chg_change_hook();
    if (!fn("multiball_serve") || !startm_hook()) {
        say("timed game: off - %s", fn("multiball_serve") ? "the game's tick could not be hooked"
            : "this build names no ball save");
        return;
    }
    chg_scores_arm();
    if (coop_ball_msg < 0) coop_ball_find();
    if (coop_ball_msg < 0) ball_line_cfg(table, ball, "timed game");
    tmg.armed = 1;
    objm = tmg.caption && site("comp_menu_obj_built") && site("comp_menu_obj_pick") && fn("comp_menu_obj_add_fn")
        && pm_port_value("comp_menu_obj_vec", 0) > 0 && pm_port_value("comp_menu_obj_index", 0) > 0
        && pm_port_value("comp_menu_obj_end_kind", 0) > 0;
    frame = !objm && site("comp_menu_frame") && pm_port_value("comp_menu_frame_cap", 0) > 0
        && (pm_port_value("comp_menu_frame_list_at", 0) > 0 || pm_port_value("comp_menu_frame_list_reg", -1) >= 0)
        && (pm_port_value("comp_menu_frame_count_at", 0) > 0 || pm_port_value("comp_menu_frame_count_reg", -1) >= 0)
        && pm_port_value("comp_menu_end_index", 0) > 0 && pm_port_value("comp_menu_end_msg", 0) > 0;
    list = site("challenge_menu") && site("challenge_menu_pick") && pm_port_value("challenge_menu_cap", 0) > 0
        && pm_port_value("challenge_menu_list_at", 0) > 0
        && (pm_port_value("challenge_menu_count_at", 0) > 0 || pm_port_value("challenge_menu_count_reg", -1) >= 4);
    for (k = 0; k < N_OWN_CHALLENGE; k++) own |= own_challenge[k].fn && own_challenge[k].stock == FRAME_TIMED_STOCK;
    if (site("challenge_menu_frame") && pm_challenge_menu()) {
        if (!own && !msel_takeover) own = tmg_slot("", "TIMED GAME");
        say("timed game: armed - %s", own ? "an entry of the start menu" : "its entry is not on the start menu's map");
        return;
    }
    if ((objm || frame || list) && start_menu_yields("timed game", frame)) objm = frame = list = 0;
    if (frame) {
        static const char *const msg_d[] = { "message_count", "message_remap", "message_table", 0 };
        if (have_data(msg_d)) can |= PM_CAN_MESSAGES;
        else frame = 0;
    }
    if (objm ? hook_full(fn("comp_menu_obj_built"), tmg_menu_obj_built) && hook_full(fn("comp_menu_obj_pick"), tmg_menu_obj_pick)
        : frame ? hook_full(fn("comp_menu_frame"), tmg_menu_frame)
        : list && (pm_port_value("challenge_menu_count_reg", -1) >= 0 ? hook_full(fn("challenge_menu"), tmg_menu_built)
                                                                     : hook(fn("challenge_menu"), tmg_menu_built))
               && hook(fn("challenge_menu_pick"), tmg_menu_picked)) {
        say("timed game: armed - on the start menu (%s), %u minute(s) now", objm ? "an object" : frame ? "indices" : "records",
            tmg_row_minutes());
        return;
    }
    tmg.line = 1;
    tmg_line_arm();
    say("timed game: armed - this game's start menu takes no entry of ours: picked on the BALL line while a game's first "
        "ball waits");
}
