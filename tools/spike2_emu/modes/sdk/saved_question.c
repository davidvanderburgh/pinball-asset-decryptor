/* saved_question.c - PAD-2829: "use saved progress?" at a player's first ball.
 *
 * The app's own mode: saved_question.py puts it in the project (modes/saved_question, GENERATED) while Play options has
 * the question ticked and a mode of the project keeps progress between games. The runtime decides who is asked and what
 * the answer does (pad_mode_runtime.c "USE IT OR NOT"); this draws the question, with the kit's menu: the flippers move,
 * Action picks, a plunge or the time takes the one shown. Start goes on adding players: a group presses it a few times
 * in a row, and the second press must not answer for player 1. YES is the one it opens on.
 *
 * A build with no screens of ours on it has nothing to ask with, so nobody is asked and the saved progress is used. */
#include "pad_mode.h"
#include "intricate_kit.h"

#define MODE_NAME "SAVED PROGRESS QUESTION"
#ifndef ASK_MS
#define ASK_MS 15000u
#endif
#define FIND_MS 20000u                       /* the menu's screens are in the scene the game loads by its first ball */

static const char *const ANSWERS[2] = { "YES", "NO, START OVER" };
static struct kit_menu menu = { .scene = "hud", .node = "PadMode_saved_question_Menu1", .first = 1 };
static unsigned asked;                       /* the player the menu is open for */
static unsigned long wait_ms;                /* since when a question waits for its screens */
static char head[32];

/* what was picked, told at once: the ball that took it is in play, and the modes' ball begins */
static void answer(void)
{
    if (!menu.fresh) return;
    menu.fresh = 0;
    pm_saved_use(asked, menu.taken == 1);
}

static void on_tick(void)
{
    int due = pm_saved_ask(1);
    unsigned p = pm_player();
    if (menu.open && (p != asked || pm_saved_using(p) != 2)) kit_menu_close(&menu);
    if (kit_menu_tick(&menu) >= 0) pm_saved_use(asked, menu.taken == 1);      /* (its time ran out) */
    else if (due && !menu.open) {
        if (!menu.found) {
            if (!wait_ms) wait_ms = pm_ms() | 1ul;
            if (!pm_can(PM_CAN_SCREENS) || pm_ms() - wait_ms > FIND_MS) {
                pm_log("no screen to ask with: player %u's saved progress is used", p);
                pm_saved_use(p, 1);
                wait_ms = 0;
            }
            return;
        }
        wait_ms = 0;
        asked = p;
        pm_snprintf(head, sizeof head, p > 1 ? "PLAYER %u: USE SAVED PROGRESS?" : "USE SAVED PROGRESS?", p);
        menu.shown_head = 0;
        kit_menu_open(&menu, head, ANSWERS, 2, 0, ASK_MS, KIT_MENU_HOLD_LANE);
    }
}

static void on_shot(uint64_t shot)
{
    kit_menu_shot(&menu, shot);
    answer();
}

static const struct pm_mode saved_question = { .name = MODE_NAME, .tick = on_tick, .shot = on_shot };
PM_REGISTER(saved_question);
