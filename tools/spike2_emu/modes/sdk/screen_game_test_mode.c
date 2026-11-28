/* screen_game_test_mode.c - a rig instrument for PAD-1656: the buttons as levels (pm_input) and screen game state
 * (pm_screen_game), proven through a scripted swpoke sequence (newbuild/sgjob.sh).
 *
 * Two modes in one object. SG TEST begins 2 s into a game, as the base; CLOCK WATCH begins beside it as a layer and
 * says each time its pm_paused() changes (a screen game pauses the other modes of ours). SG TEST logs a line for
 * every step where a button moved (pm_input):
 *   in <step> <L|R|A|S> p<pressed> r<released> d<down> hs<held_steps> was<held_steps the step before> lh<last_hold_ms>
 *      ps<per_sec> n<presses> alt <alternations>+<alt_step> aps<alt_per_sec> sg<pm_screen_game_on>
 * and "alt <step> <alternations>+<alt_step> aps<n>" for a step with alternations and no flipper edge of its own.
 * Trigger files in /dump (looked for every 6 ticks):
 *   sg.on / sg.off     pm_screen_game(1) / pm_screen_game(0), the bits logged
 *   sg.arm             pm_screen_game(1) on the first step pm_ball_in_shooter_lane() reads 1 (at once where it is
 *                      -1), logged as sg.on's: the ball held as it is served (Rush Pro launches its own ~0.55 s on)
 *   sg.save            pm_screen_game(1) at once with the ball in play, logged "SG ON (save)": the rig drains it and
 *                      the ball the game serves back (a ball save's) must stay in the shooter lane
 *   sg.cycle "<n> <steps>"   n times: enter, <steps> steps later leave, <steps> steps later the next enter
 *   sg.end             SG TEST ends itself with pm_end() while in screen game: the runtime must give it all back
 *   sg.begin           SG TEST begins again (after sg.end)
 *   bh.on              PAD-1404's menu hold: pm_button_hide(Action | Start) renewed every tick for 6 s ("BH ON <n>",
 *                      "BH OFF"), no screen game
 * The ball's end and the next ball's start are logged with the player up and the score.
 * Build: build_mode.sh -o sg.so screen_game_test_mode.c */
#include "pad_mode.h"

static const struct pm_mode sg_test, clock_watch;
static unsigned long ticks, in_game_ticks;
static int begun, cyc_left, cyc_steps, cyc_at, cyc_on, cyc_done, bh_left, armed;
static unsigned prev_held[PM_BTN_N];

static unsigned num(const char **s)
{
    unsigned v = 0;
    while (**s == ' ') (*s)++;
    while (**s >= '0' && **s <= '9') v = v * 10 + (unsigned)(*(*s)++ - '0');
    return v;
}

static void log_input(void)
{
    const struct pm_input *in = pm_input();
    int k, said_alt = 0;
    for (k = 0; k < PM_BTN_N; k++) {
        const struct pm_button_level *b = &in->b[k];
        if (b->pressed || b->released) {
            pm_log("in %lu %c p%u r%u d%u hs%u was%u lh%u ps%u n%u alt %u+%u aps%u sg%d", in->step, "LRAS"[k],
                   b->pressed, b->released, b->down, b->held_steps, prev_held[k], b->last_hold_ms, b->per_sec,
                   b->presses, in->alternations, in->alt_step, in->alt_per_sec, pm_screen_game_on());
            if (k <= PM_BTN_RIGHT) said_alt = 1;
        }
        prev_held[k] = b->held_steps;
    }
    if (in->alt_step && !said_alt) pm_log("alt %lu %u+%u aps%u", in->step, in->alternations, in->alt_step, in->alt_per_sec);
}

static void enter(const char *why)
{
    unsigned bits = pm_screen_game(1);
    pm_log("SG ON (%s): bits 0x%02x, on %d", why, bits, pm_screen_game_on());
}

static void leave(const char *why)
{
    unsigned bits = pm_screen_game(0);
    pm_log("SG OFF (%s): bits 0x%02x given back, on %d, score %llu", why, bits, pm_screen_game_on(),
           (unsigned long long)pm_score(1));
}

static void sg_tick(void)
{
    char t[32];
    const char *p;
    ticks++;
    in_game_ticks = pm_in_game() ? in_game_ticks + 1 : 0;
    if (!pm_running()) {
        if (in_game_ticks == 120 && !begun && pm_begin()) {
            begun = 1;
            pm_log("SG TEST START (player %u, known L%u R%u A%u S%u)", pm_player(), pm_input()->b[0].known,
                   pm_input()->b[1].known, pm_input()->b[2].known, pm_input()->b[3].known);
        }
        if (ticks % 6 == 0 && pm_trigger("sg.begin") && pm_in_game() && pm_begin()) pm_log("SG TEST START again");
        return;
    }
    log_input();
    if (armed && pm_ball_in_shooter_lane()) {           /* every step: the serve's own launch comes ~0.5 s on */
        pm_log("SG ARMED: a ball in the shooter lane (%d)", pm_ball_in_shooter_lane());
        enter("trigger");
        armed = 0;
    }
    if (bh_left) {                                       /* a menu's hold, renewed every tick */
        if (!--bh_left) {
            pm_button_hide(0);
            pm_log("BH OFF");
        } else
            pm_button_hide(pm_shot("Action button") | pm_shot("Start button"));
    }
    if (cyc_left) {                                      /* the cycle runs on the steps themselves */
        if (++cyc_at >= cyc_steps) {
            cyc_at = 0;
            if (!cyc_on) {
                enter("cycle");
                cyc_on = 1;
            } else {
                leave("cycle");
                cyc_on = 0;
                cyc_done++;
                if (!--cyc_left) pm_log("SG CYCLES DONE %d", cyc_done);
            }
        }
        return;
    }
    if (ticks % 6) return;
    if (pm_trigger("bh.on")) {
        bh_left = 360;
        pm_log("BH ON %d", pm_button_hide(pm_shot("Action button") | pm_shot("Start button")));
    }
    if (pm_trigger("sg.on")) enter("trigger");
    if (pm_trigger("sg.arm")) armed = 1, pm_log("SG ARM (the lane reads %d)", pm_ball_in_shooter_lane());
    if (pm_trigger("sg.save")) pm_log("SG SAVE: the ball in play (the lane reads %d)", pm_ball_in_shooter_lane()), enter("save");
    if (pm_trigger("sg.off")) leave("trigger");
    if (pm_trigger_text("sg.cycle", t, sizeof t)) {
        p = t;
        cyc_left = (int)num(&p);
        cyc_steps = (int)num(&p);
        if (cyc_steps < 1) cyc_steps = 30;
        cyc_at = cyc_on = cyc_done = 0;
        pm_log("SG CYCLES %d of %d steps each way", cyc_left, cyc_steps);
    }
    if (pm_trigger("sg.end")) {
        pm_log("SG TEST ENDS ITSELF (screen game on %d)", pm_screen_game_on());
        pm_end();
        pm_log("SG TEST ENDED: screen game on %d", pm_screen_game_on());
    }
}

static void sg_ball_end(void)
{
    if (pm_running()) pm_log("SG BALL END player %u score %llu screen game %d", pm_player(),
                             (unsigned long long)pm_score(pm_player()), pm_screen_game_on());
}

static void sg_event(unsigned id)
{
    if (pm_event("ball_start") >= 0 && id == (unsigned)pm_event("ball_start"))
        pm_log("SG BALL START player %u score %llu", pm_player(), (unsigned long long)pm_score(pm_player()));
}

static const struct pm_mode sg_test = {
    .name = "SG TEST", .tick = sg_tick, .ball_end = sg_ball_end, .event = sg_event,
};
PM_REGISTER(sg_test);

static void watch_tick(void)
{
    static int was = -1, on;
    int now;
    if (!pm_running()) {
        if (begun && !on && pm_in_game() && pm_begin_layer(5, 0)) {
            on = 1;
            pm_log("CLOCK WATCH START (a layer beside SG TEST)");
        }
        return;
    }
    now = pm_paused();
    if (now != was) pm_log("CLOCK WATCH paused %d (screen game %d)", now, pm_screen_game_on());
    was = now;
}

static const struct pm_mode clock_watch = { .name = "CLOCK WATCH", .tick = watch_tick };
PM_REGISTER(clock_watch);
