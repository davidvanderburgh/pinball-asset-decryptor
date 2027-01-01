/* motion.h - how the menu moves (PAD-2764): the times and the curves, and no drawing, so a
 * test can ask them anything.  The Multi-boot tab's preview (webui/static/js/tabs/multiboot.js,
 * MOVE_MS and friends) moves by the same numbers; tests/test_pad2764_menu_motion.py compares them. */
#ifndef CODESELECT_MOTION_H
#define CODESELECT_MOTION_H

#define MOVE_MS     170     /* the highlight (or the row) from one card to the next */
#define GROW_MS     260     /* the chosen card, until it fills the screen */
#define PULSE_MS    300     /* one beat of the countdown line, at the start of a second */
#define PULSE_LAST  5       /* the seconds at the end that beat */
#define PULSE_GROW  0.12f   /* how much bigger the line is at the top of a beat */

/* fast at once, slow at the end: 0..1 in, 0..1 out */
float motion_ease(float t);

/* WHERE THE HIGHLIGHT IS, in cards.  On a carousel it is UNWRAPPED (one past the last card is
 * the first card again), so the row always goes the way the flipper pointed. */
struct motion {
    int n, carousel;
    float from, to;
    long long t0;
    int on;
};

void  motion_rest(struct motion *m, int n, int carousel, int hl);      /* standing on card hl */
/* the highlight went to card hl, one card in direction dir, at `now`: the move starts from
 * wherever the last one had got to */
void  motion_press(struct motion *m, int dir, int hl, long long now);
float motion_pos(const struct motion *m, long long now);
int   motion_done(const struct motion *m, long long now);

/* the countdown line's size `ms` after its number changed: 1 outside a beat */
float motion_pulse(long long ms);

#endif
