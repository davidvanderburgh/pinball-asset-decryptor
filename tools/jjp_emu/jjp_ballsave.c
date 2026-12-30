/* PAD-2743: a mode's own ball save with its light, a grace period, a launch by the player, a limit and a stop
 * (jjp_mode.h jm_ball_saver, API 20).  #included by jjpmodes.c after jjp_vmode.c.
 *
 * The engine has ONE ball saver for everyone (jjpmodes.c "balls").  This asks it for the seconds and the grace
 * together, and keeps its own count of what is left of OUR save by the saver's own clock: what that clock lost since
 * the last look is taken off ours too, so a hidden rig running slow, or an engine that holds its clock, holds ours.
 * A saver raised by anybody else is never cut short: ours then only counts (its light, its limit), and ends by itself.
 *
 * Every function here runs on the game's proc thread with mu held, but bsv_kick, bsv_press and bsv_lit. */
#define BSV_LAMP "lp_shoot_again"
#define BSV_RGB 0xffffffu
#define BSV_SERVED_MS 3000            /* a saved ball is out of the trough by then: the saver may be cut */
#define BSV_HAND_MS 60000             /* no ball in the lane for this long: the launches are the game's again */
#define BSV_LANE_GONE_MS 700          /* off the lane switch this long: the ball is launched, not bouncing */
static struct {
    volatile int on;
    int balls, left, last, flash, grace, saves, max, other, manual, cut, phase;     /* times in the saver's hundredths */
    long cut_at, saved_at;
    volatile int hand, pressed;       /* a saved ball is the player's to launch; they pressed the launch button */
    int lane_seen; long hand_at, lane_gone, press_at;
    void *lamp, *lb; unsigned rgb;
    char lamp_name[80], who[80];
} bsv;
static unsigned bsv_saves;            /* every ball given back since power up, by any ball save */

static void bsv_lamp_buffer(void)     /* its own layer, over every other: the game lights its ball save lamp in one of its top layers (1e9 up) */
{
    lb_ctor_t ctor = (lb_ctor_t)sym("_ZN10LampBufferC1EiPFvPS_EPKc9lb_flag_t");
    if (bsv.lb || !our_lb || !ctor || lb_active_off <= 0) return;
    bsv.lb = calloc(1, 0x200);
    if (bsv.lb) ctor(bsv.lb, 0x7ffffff0, our_lb_render, "pad_ball_save", 0);
}
static void bsv_light(int lit)        /* 1 lit, 0 dark, -1 the game's again */
{
    if (!bsv.lamp || !bsv.lb) return;
    unsigned c = lit > 0 ? bsv.rgb : 0;
    if (lit < 0) { if (is_string(bsv.lamp)) ls_tr(bsv.lamp, bsv.lb); else lamp_tr(bsv.lamp, bsv.lb); }
    else (is_string(bsv.lamp) ? ls_on : lamp_set)(bsv.lamp, bsv.lb, c >> 16 & 255, c >> 8 & 255, c & 255, 255);
    *((volatile unsigned char *)bsv.lb + lb_active_off) = (unsigned char)(lit >= 0);
}
static void bsv_end(const char *why)
{
    if (!bsv.on) return;
    bsv.on = 0;
    bsv_light(-1);
    lg("ball save of \"%s\" over (%s): %d ball(s) saved", bsv.who, why, bsv.saves);
}
/* the engine's saver set to `cs` hundredths, up or down.  Down only when it is ours alone.  The engine puts some grace
 * of its own on every request (GNR 03.03: 2.00 s), which is taken off again: the first one tells how much. */
static void bsv_ask(int cs)
{
    static int extra;
    for (int k = 0; k < 2; k++) {
        if (saver_now() > cs && !bsv.other) mb_kill_saver();
        mb_request(bsv.balls, cs > extra ? cs - extra : 1);
        bsv.last = saver_now();
        if (k || bsv.other || extra || bsv.last <= cs + 5) break;
        extra = bsv.last - cs;
        lg("ball save: the engine adds %d.%02d s of its own to a save: taken off", extra / 100, extra % 100);
    }
}
/* our time is up with the engine's saver still on (a short one, all its own grace): over too, but for a ball it still
 * has to give back */
static void bsv_cut_rest(void)
{
    if (!bsv.other && saver_now() > 0 && balls_in_play() >= bsv.balls && now_ms() - bsv.saved_at > BSV_SERVED_MS) mb_kill_saver();
}

static int bsv_start(pm_t *m, const struct jm_ball_saver *s)
{
    if (!s || s->seconds < 1) return 0;
    if (drain_no(m->name, "BALL SAVE")) return 0;
    if (!ball_api() || !mb_kill_saver || !saver_running || !saver_time) {
        lg("\"%s\": BALL SAVE refused: this game exports no ball saver to ask", m->name);
        return 0;
    }
    if (!in_game()) return 0;
    if (bsv.on && s->keep && !bsv.cut && bsv.left > bsv.grace) {
        lg("\"%s\" BALL SAVE: one is running with %d.%02d s left, kept as it is", m->name, (bsv.left - bsv.grace) / 100, (bsv.left - bsv.grace) % 100);
        return 1;
    }
    int now = saver_now(), bip = balls_in_play(), ours = bsv.on && !bsv.other;
    void *lamp = NULL;
    const char *ln = s->insert && *s->insert ? s->insert : BSV_LAMP;
    if (strcmp(ln, "none")) {
        lamp = sym(ln);
        if (lamp && !lamp_like(lamp)) lamp = NULL;
        if (!lamp) lg("\"%s\" BALL SAVE: no lamp called %s on this game: no light", m->name, ln);
    }
    if (bsv.lamp && bsv.lamp != lamp) bsv_light(-1);
    bsv_lamp_buffer();
    mbw_find();                                  /* the lane and its auto launch */
    int secs = s->seconds > 120 ? 120 : s->seconds, held = ours ? bsv.balls : 1;
    snprintf(bsv.who, sizeof bsv.who, "%s", m->name);
    snprintf(bsv.lamp_name, sizeof bsv.lamp_name, "%s", lamp ? ln : "none");
    bsv.lamp = lamp;
    bsv.rgb = s->rgb ? s->rgb & 0xffffff : BSV_RGB;
    bsv.grace = (s->grace_ms > 10000 ? 10000 : s->grace_ms < 0 ? 0 : s->grace_ms) / 10;
    bsv.flash = (s->flash_ms < 0 ? 0 : s->flash_ms) / 10;
    bsv.max = s->max_saves < 0 ? 0 : s->max_saves;
    bsv.manual = s->manual != 0;
    bsv.left = secs * 100 + bsv.grace;
    bsv.balls = bip > held || !ours ? (bip > 0 ? bip : 1) : held;     /* a saved ball not served yet is still owed */
    bsv.saves = 0; bsv.cut = 0; bsv.phase = 0;
    if (!ours) bsv.other = now > 0;
    bsv.on = 1;
    bsv_ask(bsv.left);
    lg("\"%s\" BALL SAVE %d s, flashing its last %d ms, grace %d ms, light %s, launched by %s, %s%d%s (%d in play; the engine's saver %d.%02d s%s)",
       m->name, secs, bsv.flash * 10, bsv.grace * 10, bsv.lamp_name, bsv.manual ? "the player" : "the game",
       bsv.max ? "at most " : "no limit (", bsv.max, bsv.max ? " saved" : ")", bip, bsv.last / 100, bsv.last % 100,
       bsv.other ? ", the game's own is running too" : "");
    return 1;
}
/* it goes out as a save that runs out does: the flash, then the grace */
static int bsv_stop(const char *who)
{
    if (!bsv.on || bsv.cut) return 0;
    int to = bsv.flash + bsv.grace;
    if (bsv.left > to) {
        bsv.left = to;
        if (!bsv.other) bsv_ask(to);
    }
    lg("\"%s\" BALL SAVE stopped: its last %d ms, then %d ms of grace", who, (bsv.left > bsv.grace ? bsv.left - bsv.grace : 0) * 10,
       (bsv.left < bsv.grace ? bsv.left : bsv.grace) * 10);
    return 1;
}
static int bsv_left_ms(void) { return bsv.on && !bsv.cut && bsv.left > bsv.grace ? (bsv.left - bsv.grace) * 10 : 0; }

/* the game's ball save hook (HookBallSave_): one ball given back */
static void bsv_saved(void)
{
    bsv_saves++;
    if (!bsv.on || bsv.cut) return;
    bsv.saves++; bsv.saved_at = now_ms();
    lg("ball save of \"%s\": ball %d%s saved, %s", bsv.who, bsv.saves, bsv.max && bsv.saves >= bsv.max ? " (the last)" : "",
       bsv.manual ? "the player launches it" : "the game launches it");
    if (bsv.manual) {
        bsv.pressed = 0; bsv.lane_seen = 0; bsv.lane_gone = 0; bsv.press_at = 0; bsv.hand_at = now_ms();
        __atomic_store_n(&bsv.hand, 1, __ATOMIC_SEQ_CST);
    }
    if (bsv.max && bsv.saves >= bsv.max) { bsv.cut = 1; bsv.cut_at = now_ms(); bsv_light(-1); }
}

static int bsv_running(void) { return bsv.on; }
static int bsv_waiting(void) { return bsv.hand; }

/* the launch button's press (its switch's wrapper, the game's switch thread) */
static void bsv_press(int si)
{
    if (bsv.hand && si == hb.act_si) { bsv.pressed = 1; }
}
/* vm_kick_gate: a kick the game asks of the auto launch while the saved ball is the player's to launch */
static int bsv_kick(void *self)
{
    if (!bsv.hand || bsv.pressed || !mbw.plunger || self != mbw.plunger) return 0;
    static long said;
    long t = now_ms();
    if (t - said > 2000) { said = t; lg("ball save: the game asked %s to kick: left to the player", mbw.plunger_name); }
    return 1;
}
static void bsv_hand_tick(long t)
{
    if (!bsv.hand) return;
    const char *why = NULL;
    int lane = mbw.lane && mbw.lane[62];
    if (!in_game()) why = "the ball is over";
    else if (lane) { bsv.lane_seen = 1; bsv.lane_gone = 0; }
    else if (bsv.lane_seen && !bsv.lane_gone) bsv.lane_gone = t;
    else if (bsv.lane_seen && t - bsv.lane_gone >= BSV_LANE_GONE_MS) why = "the player launched it";
    if (!why && !lane && t - bsv.hand_at > BSV_HAND_MS) why = "no ball came to the lane";
    if (!why && lane && bsv.pressed) {           /* the game launches on its button by itself; one it leaves is kicked here */
        if (!bsv.press_at) { bsv.press_at = t; lg("ball save: the launch button, with the saved ball in the lane"); }
        else if (t - bsv.press_at >= 400 && mbw.plunger) { bsv.press_at = 0; bsv.pressed = 0; vm_kick_now(mbw.plunger, 1); }
    }
    if (!why) return;
    __atomic_store_n(&bsv.hand, 0, __ATOMIC_SEQ_CST);
    lg("ball save: the saved ball is the game's again (%s)", why);
}
static void bsv_tick(void)
{
    long t = now_ms();
    bsv_hand_tick(t);
    if (!bsv.on) return;
    if (!in_game()) { bsv_end("the ball is over"); return; }
    if (ch_draining) { bsv_end("the balls drain"); return; }
    int now = saver_now();
    if (bsv.cut) {                               /* the limit is reached: the engine's saver goes once that ball is served */
        if (now && (t - bsv.cut_at < BSV_SERVED_MS || balls_in_play() < bsv.balls) && t - bsv.cut_at < 4 * BSV_SERVED_MS) return;
        if (now && !bsv.other) mb_kill_saver();
        bsv_end("its limit is reached");
        return;
    }
    if (!now) { bsv_end(bsv.last > 100 && bsv.left > 100 ? "the game ended it" : "its time is up"); return; }
    if (now > bsv.last) { if (!bsv.other) lg("ball save: the game raised the saver to %d.%02d s: its own runs on after ours", now / 100, now % 100); bsv.other = 1; }
    else bsv.left -= bsv.last - now;
    bsv.last = now;
    if (bsv.left <= 0) { bsv_cut_rest(); bsv_end("its time is up"); return; }
    int lit = bsv.left - bsv.grace, ph = lit <= 0 ? 3 : lit <= bsv.flash ? 2 : 1;
    if (ph != bsv.phase) {
        lg(ph == 3 ? "ball save: the light is out (%d ms of grace left)" : ph == 2 ? "ball save: the light flashes (%d ms left)"
                   : "ball save: the light is on (%d ms left)", (ph == 3 ? bsv.left : lit) * 10);
        bsv.phase = ph;
    }
    bsv_light(ph == 3 ? (bsv.other ? -1 : 0) : ph == 1 || t / 125 % 2 == 0);       /* the game's own save goes on: its light too */
}

JMAPI int jm_ball_saver(const struct jm_ball_saver *s) { pm_t *m = jm("jm_ball_saver"); return m ? bsv_start(m, s) : 0; }
JMAPI int jm_ball_saver_stop(void) { pm_t *m = jm("jm_ball_saver_stop"); return m ? bsv_stop(m->name) : 0; }
JMAPI int jm_ball_saver_left(void) { return jm("jm_ball_saver_left") ? bsv_left_ms() : 0; }
JMAPI int jm_ball_save_on(void) { return jm("jm_ball_save_on") && in_game() && saver_now() > 0 && !bsv.cut; }
JMAPI unsigned jm_ball_saves(void) { return bsv_saves; }
