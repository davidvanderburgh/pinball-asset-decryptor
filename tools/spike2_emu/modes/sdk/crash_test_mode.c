/* crash_test_mode.c - a rig instrument for the crash records (PAD-1788), never a card's mode.
 *
 * Trigger file in /dump, read twice a second:
 *   crash_test "null"   the mode's tick writes through a null pointer: the game dies, and its crash record must
 *                       say PAD's mode library and this mode.
 *   crash_test "hang"   the mode's tick spins for 8 s: the game's tick stops without the game dying, and
 *                       /dump/pad_crashes/hangs.log must mark it, then say when it went on. */
#include "pad_mode.h"

static unsigned ticks;

static void on_tick(void)
{
    char t[32];
    if (++ticks % 30 || !pm_trigger_text("crash_test", t, sizeof t)) return;
    if (t[0] == 'n') {
        pm_log("crash test: writing through a null pointer");
        *(volatile int *)0 = 1;
    } else if (t[0] == 'h') {
        unsigned long t0 = pm_ms();
        pm_log("crash test: spinning in the tick for 8 s");
        while (pm_ms() - t0 < 8000) {}
        pm_log("crash test: the tick goes on");
    }
}

static const struct pm_mode crash_test = { .name = "crash_test", .tick = on_tick };
PM_REGISTER(crash_test);
