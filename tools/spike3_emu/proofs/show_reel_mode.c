/* show_reel_mode.c - PAD-2506 rig instrument (never a card's mode): the game's own light shows played one after another
 * by their numbers, from the first to the last named in the port ("value reel_first" / "reel_last" / "reel_ms"), in a mode that runs
 * from 6 s into a game. A number the game cannot be asked for by itself stops the game: the log's last "reel: #N" is it
 * (reelproof.sh, `text show_hangs` in the port). */
#include "pad_mode.h"

static int at, last = -1, each = 700;

static void on_tick(void)
{
    static unsigned long t0, next;
    if (!pm_in_game()) { t0 = 0; return; }
    if (!t0) {
        at = (int)pm_port_value("reel_first", 1);
        last = (int)pm_port_value("reel_last", 0);
        each = (int)pm_port_value("reel_ms", 700);
        t0 = pm_ms(); next = t0 + 6000;
        pm_log("reel: in a game, %d to %d, %d ms each", at, last, each);
    }
    if (pm_ms() < next || at > last + 1) return;
    if (!pm_running() && !pm_begin()) return;
    if (at > last) { pm_log("reel: DONE at %d", last); at++; return; }
    pm_log("reel: #%d", at);
    pm_log("reel: #%d answered %d", at, pm_game_show_number(at));
    at++;
    next = pm_ms() + (unsigned)each;
}

static const struct pm_mode show_reel = { .name = "showreel", .tick = on_tick };
PM_REGISTER(show_reel);
