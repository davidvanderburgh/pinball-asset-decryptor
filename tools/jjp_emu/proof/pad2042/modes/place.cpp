// A mode - made of blocks in the app's Modes tab (PAD-1384).
// The app writes this file again from its.blocks.json at every change: change the blocks, not this.
// Its settings (start, scoring shots, seconds, sounds, lamps, screen) are its .mode file.
#include "jjp_mode.h"

static long long v0_n;   // n (kept)

static void start()
{
    // script 2
    jm_score(1000LL);
}

static void place(const char *name, const char *cls)
{
    if (jm_is(name, "cl_mode") || jm_is(cls, "cl_mode")) {   // script 1
        v0_n += 1LL;
        jm_log("%s", "the game starts Candy Lane");
        if ((v0_n == 1LL)) {
            jm_place_pass();
        } else {
            jm_start();
            if ((v0_n != 3LL)) {
                jm_place_pass();
            }
        }
    }
}

static void ball(const char *what)
{
    if (jm_is(what, "game")) {   // a new game: nothing carried over from the last one
        v0_n = 0;
    }
    if (jm_is(what, "end")) {
    }
}

JM_REGISTER({ .api = JM_API, .start = start, .ball = ball, .place_of = " cl_mode ", .place = place });
