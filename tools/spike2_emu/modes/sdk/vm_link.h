/* vm_link.h - another mode of ours asks for a video mode and hears how it went (PAD-1668).
 *
 * A video mode is a code mode of its own in mode.so (vm_runtime.h). A mode that wants it played - a blocks mode's
 * "Play video mode" step - and the video mode share one struct per video mode, a weak global the linker makes one
 * (as the blocks' shared variables are): pad_vm_<ident>, <ident> the video mode's folder with anything but letters,
 * digits and _ made _. Both sides define it with PAD_VM_LINK(ident).
 *
 *   the asker      sets ask_mult (the multiplier it passes in, 1 none), then ask++ (remember the new value);
 *                  the play is over when answered == that value, and the rest says how it went.
 *   the video mode  present = 1 once its pack loaded (0: not on this card, or it would not load - an ask is never
 *                  answered then, so the asker says so at once); on an ask it begins as a LAYER over the asker
 *                  (PM_LAYER_PAUSE_BELOW: the asker stands still under it); at its end, or if it cannot begin, it
 *                  fills the results and sets answered = ask.
 *
 * played: 1 played to its end; 0 not played (the operator's VIDEO MODES is Off, no game, another screen game, a
 * tilt); -1 cut short (a tilt or slam, the service menu, the game's end) - what it earned until then is in the rest;
 * 2 lit (PAD-1801): asked for with the ball rolling, it is lit to start when the ball lands in the scoop and the
 * asker is answered at once, so it does not hold the game up; that later play pays the player itself (its
 * add-a-balls a multiball of its own) and answers no one.
 * Each number is the play's: points (as given to the player, the multiplier and the level in), phases won and lost,
 * the video score, kills, pickups, best combo, and what it leaves to the asker: add-a-balls (for the multiball it
 * starts next), extra balls (given already), jackpots lit, multiplier steps. */
#ifndef VM_LINK_H
#define VM_LINK_H

struct pad_vm_link {
    volatile unsigned present, ask, answered;
    volatile int ask_mult;
    int played, won, phases_won, phases_lost, score, kills, pickups, best_combo;
    int add_a_balls, extra_balls, jackpots, multiplier;
    long long points;
    unsigned won_mask, lost_mask;
};

#define PAD_VM_LINK(ident) __attribute__((weak)) struct pad_vm_link pad_vm_##ident

#endif
