# PAD-1656: the buttons as levels, and screen game state

Epic: video mode maker (plan and umbrella PAD-1654). A video mode is played with the flipper buttons and Action while
the ball is held, so the Mode SDK needs two things it lacked: what the buttons are doing right now, and one call that
makes the pinball game wait.

## What was there

Buttons reached a mode only as shots (PAD-1403: press, release, held 1 s / 3 s, combos), counted on the switch
drain's thread (`btn_edge`: `btn_press_n` / `btn_release_n` per switch, in a game only). A menu could hide its
buttons from the game (`pm_button_hide`, PAD-1051's hider); flippers off was the whole-game owner's (`pm_flippers`,
PAD-1406); the scoop held a ball 10 s at most (`pm_scoop_hold`); the ball search was put off only inside a scoop hold.

## What this adds (pad_mode.h, pad_mode_runtime.c, desk_harness.c)

- **`pm_input()`**, a block filled once a tick before the modes' ticks (`in_tick`) from the same edge counters, against
  seen counts of its own: per button (left, right, Action, Start) `known`, `down` (switch_held: the true level even while
  hidden), `pressed` / `released` (edge COUNTS this step, so a tap inside one step is never lost), `held_steps` /
  `held_ms`, `last_hold_ms`, `per_sec` (a 32-entry ring of press times), `presses`; and `alternations` / `alt_step` /
  `alt_per_sec`, counted on the drain's thread at each counted flipper press (`in_press_edge`), so their order is the
  drain's. The step itself is ONE function, `pm__input_fold` in pad_mode.h behind `PM_INPUT_FOLD`, which the runtime,
  the desk harness and the tests all compile.
- **The switches**: buttons.cfg now starts with `input left|right|action|start <id>` lines
  (`cabinet_buttons.input_lines`, from the card's own program), written even for a title with no free shot bits; a card
  written before them is read by the names of its button shots and the port's `switch` lines. No new game sites.
- **`pm_screen_game(1/0)`, `pm_screen_game_on()`**: the four buttons hidden (the hider, asked through `coop_hides` →
  `sg_hides`, no lapse), the flippers off (the framework's flippers_off with the flipper policy's query answered off,
  re-off each tick), a ball in the scoop held while it lasts (scoop_wrap's loop runs on, up to `PM_SG_MAX_MS`), the
  runtime's own challenge launch waiting, `ball_search_delay` every tick, and `pm_paused()` 1 for every other running
  mode of ours. Left with all of it given back by the call, the owner's `pm_end`, the owner not running, the ball's end,
  the game's end, a tilt or 5 minutes (`sg_tick`, `on_ball_end`, `pm_end`).

## Findings on the way

1. **Godzilla hears Action and Start a second way.** With switches 34 and 36 hidden (level byte released, handler bits
   held back), the first hidden Action press fired the auto plunger (node 8 coil 4, 150/255 for 60 ms) 32 ms later and
   the ball left the lane, and a hidden Start in ball 1 added player 2 (the next ball was player 2's). PAD-1114 had seen
   the Action half. X-Men 0.98 hears neither another way. Fix: while a screen game lasts, and while a menu hides Start or
   Action (PAD-1404's menus had the same leak, proven only on X-Men), the game's own add a player
   (`site coop_add_player`: co-op's wrap asks `sg_holds_add` when co-op is on, else `sg_add_wrap`) answers 0, and the
   auto plunger's launch is held (see "The Action launch" below).
2. **X-Men's switch service table read the shooter lane open with the ball in it**; the lane is read from the drain's
   own record (`switch_held`) now.
3. A cleared flipper rule disappears from padled's rule table (its input byte goes too), so the rig check compares
   rule sets, not powers.

## The Action launch

(filled in with the route found and its proof)

## Proof (emulator, hidden, muted, real speed)

`tools/spike2_emu/modes/newbuild/sgjob.sh` (rigbatch job), `sgdrive.py` (the presses, in the game's time, one process),
`sgcheck.py` (the verdict), `sdk/screen_game_test_mode.c` (SG TEST logs the block; CLOCK WATCH, a layer beside it,
logs `pm_paused`). Each card's buttons.cfg is the one the app's own Try it build writes.

(results table filled in from the final run)
