/* A mode in C, the language of the game's own code. Every function is optional; delete the ones you do not need.
   The .mode file still sets its name, time, screen and sounds, and what starts it.
   Save, then press Try it. Check builds it and says the line of a mistake. */
#include "pad_mode.h"

static int jackpots;


/* The mode has just started. */
void start(pad_mode *m)
{
    jackpots = 0;
    m->hud("HIT ANYTHING");
}


/* A switch was hit while the mode runs. Return 1 to keep the form from scoring it. */
int shot(pad_mode *m, const char *sw)
{
    jackpots++;
    m->score(1000 * jackpots);
    if (jackpots == 10) {
        m->award("TEN HITS", "MORE TIME", 2000);
        m->add_seconds(10);
    }
    return 0;
}


/* Ten times a second while the mode runs. */
void tick(pad_mode *m)
{
    if (m->total() >= 1000000) m->end();
}


/* The mode is over: time ran out, the ball ended, or its own code ended it. */
void end(pad_mode *m, const char *why)
{
    m->log(m->text("%d hits, %lld points (%s)", jackpots, m->total(), why));
}


/* A switch was hit in a game while the mode is not running. */
/* void idle(pad_mode *m, const char *sw)
{
    if (is(sw, "name of a switch") && m->can_start()) m->start();
} */
