/* tests/test_pad2495_pinheck.py: every part of padcode.c a mode's code reaches. kit.o is this file built by codemodes.py
   (the test says how); the test compares nothing with it but what the runtime does. */
#include "pad_mode.h"

static int hit, first = 41, bad, a[4];
static const char *const LAMPS[] = {"lamp_10", "lamp_11", 0};
const char *names[] = {"nobody", "one", "two"};

static int deep(volatile int *p)
{
    volatile int x[8];
    x[0] = *p + 1;
    return deep(x) + x[0];
}

void idle(pad_mode *m, const char *sw)
{
    int *p = 0, z = 0, one = 1;
    if (is(sw, "switch_20") && m->can_start())
        m->start();
    if (is(sw, "switch_21"))
        while (1)
            bad++;
    if (!is(sw, "switch_22"))
        return;
    bad++;
    if (bad == 1)
        m->log(m->text("%d", *p));
    if (bad == 2)
        m->log(m->text("%d", bad / z));
    if (bad == 3)
        a[bad + m->player()] = 1;
    if (bad > 3)
        m->log(m->text("%d", deep(&one)));
}

void start(pad_mode *m)
{
    hit = 0;
    first++;
    m->lights(1, LAMPS, "chase", 0xFFFFFF, 0, 200, 1);
    m->lamp("LAMP 5", 0xFFFFFF, 0);
    m->lamp("nope", 0xFFFFFF, 0);
    m->sound("c01");
    m->saved_put("n", m->saved_get("n", 0, 7) + 1, 0);
    m->log(m->text("%d %d s %.2f %s n=%lld [%6.2f|%-4d|%4x|%03d|%c%%|%u]", first, m->seconds_left(), m->now(), names[m->player()],
                   m->saved_get("n", 0, 0), 3.14159, -7, 255, 7, 'Z', 4000000000u));
}

int shot(pad_mode *m, const char *sw)
{
    if (is(sw, "switch_30")) {
        hit++;
        m->score(1234567LL * hit);
        m->add_seconds(10);
        m->lamp_off("lamp_5");
        m->log(m->text("hit %d: %lld, %d s, %lld", m->hits(sw), m->total(), m->seconds_left(), m->total() * 1000000007LL / 13 % 1000003));
        return 1;
    }
    return 0;
}

void scored(pad_mode *m, const char *sw) { m->log(m->text("scored %s %d", sw, m->hits(0))); }
void tick(pad_mode *m) { if (hit == 2) m->end(); }
void end(pad_mode *m, const char *why) { m->log(m->text("over (%s) %lld", why, m->total())); }
void ball(pad_mode *m, const char *what) { m->log(m->text("ball %s", what)); }
