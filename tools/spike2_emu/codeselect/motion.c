/* motion.c - see motion.h. */
#include "motion.h"

/* a picture is on the glass a frame after it is worked out: a move that started at 0 would
 * spend its first frame standing still */
#define LEAD_MS 16

float motion_ease(float t)
{
    if (t <= 0) return 0;
    if (t >= 1) return 1;
    t = 1 - t;
    return 1 - t * t * t;
}

void motion_rest(struct motion *m, int n, int carousel, int hl)
{
    m->n = n;
    m->carousel = carousel;
    m->from = m->to = (float)hl;
    m->t0 = 0;
    m->on = 0;
}

void motion_press(struct motion *m, int dir, int hl, long long now)
{
    m->from = motion_pos(m, now);
    if (m->carousel) m->to += (float)dir;
    else m->to = (float)hl;             /* a row that stands still: straight back across at the end */
    m->t0 = now - LEAD_MS;
    m->on = 1;
}

float motion_pos(const struct motion *m, long long now)
{
    if (!m->on) return m->to;
    return m->from + (m->to - m->from) * motion_ease((float)(now - m->t0) / MOVE_MS);
}

int motion_done(const struct motion *m, long long now)
{
    return !m->on || now - m->t0 >= MOVE_MS;
}

float motion_pulse(long long ms)
{
    float t = (float)ms / PULSE_MS;
    if (ms < 0 || ms >= PULSE_MS) return 1;
    return 1 + PULSE_GROW * 4 * t * (1 - t);
}
