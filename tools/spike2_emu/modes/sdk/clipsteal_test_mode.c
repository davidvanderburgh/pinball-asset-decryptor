/* clipsteal_test_mode.c - a rig instrument for PAD-1835, never a card's mode: the game's own clip takes the one video
 * surface a set time into a clip of ours, as Godzilla's scoop award took a video mode's opening clip 65 ms in.
 *
 * Trigger file in /dump (read twice a second):
 *   clipsteal.arm  "<clip> <ms>"   the next clip of ours that starts playing is taken <ms> after it began, by
 *                                  pm_game_clip("<clip>") - the game's clip_play, called as the game calls it */
#include "pad_mode.h"

static unsigned ticks;
static char clip[64];
static unsigned long delay_ms, began;
static int armed, was_on;

static void on_tick(void)
{
    char t[96];
    unsigned i;
    int on = pm_clip_playing();
    if (!(++ticks % 30) && pm_trigger_text("clipsteal.arm", t, sizeof t)) {
        for (i = 0; t[i] && t[i] != ' ' && i + 1 < sizeof clip; i++) clip[i] = t[i];
        clip[i] = 0;
        delay_ms = 0;
        while (t[i] == ' ') i++;
        for (; t[i] >= '0' && t[i] <= '9'; i++) delay_ms = delay_ms * 10 + (unsigned long)(t[i] - '0');
        armed = clip[0] != 0;
        pm_log("clipsteal: armed - \"%s\" takes the next clip of ours %lu ms in", clip, delay_ms);
    }
    if (armed && on && !was_on) began = pm_ms();
    if (armed && on && pm_ms() - began >= delay_ms) {
        armed = 0;
        pm_log("clipsteal: the game's \"%s\" %lu ms into ours: %d", clip, pm_ms() - began, pm_game_clip(clip, 0));
    }
    was_on = on;
}

static const struct pm_mode clipsteal_test = {
    .name = "CLIPSTEAL TEST",
    .tick = on_tick,
};
PM_REGISTER(clipsteal_test);
