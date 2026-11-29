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

Godzilla LE 1.16's Action press reaches the auto plunger through a second, older switch layer the hider never touches
(disassembly, C:/tmp/PAD-1656/re): the cabinet switch template table (0x7a1e50) has switch 135 LOCKDOWN BUTTON with
its own handler (0x18d7e8), run on both edges from a per-tick poll (0x296c3c, just before the record drain), which
reads its own button bitmap (0x7c93cc) and calls the framework's "Action launches the ball" routine 0x38bbec; that
checks FG_MBDEV_AUTO_PLUNGER_PLAYER_CONTROL and _BALL_IN_DEVICE and branches to the device eject (0x386c14, r2 = 8),
which pulses node 8 coil 4. It is not the launch-button handler the port named (`site ball_launch` 0x386db4, a
handler of framework event 197), which is why wrapping that alone held nothing. The flippers have the same layer
(templates 137 / 139: PAD-1078's language keys).

So the port names every routine of that shape (`portchallenge.launch_hold_lines`: a `push {..., lr}` function that
loads both flags into r0, then `mov r2, #8` and branches to the eject most of them share; `ball_launch` itself left
out): **three on all 53 newest builds** (Godzilla LE 0x386e30, 0x38b1d8 = the flippers launch it under adjustment 97
FLIPPER BALL LAUNCH, 0x38bbec = Action; X-Men LE 0x133cc8, 0x13805c, 0x138a70). The runtime wraps each
(`site launch_hold_<n>`, up to 4) and `ball_launch`; `sg_launch_held` holds them all while a screen game lasts, and
while a menu hides the buttons only within LAUNCH_PRESS_MS (400) of a hidden button's press or while it is held, so a
ball the game serves and launches by itself still goes. The runtime's own challenge launch passes (sg_own_launch).
Why X-Men's hidden Action does not reach its own routine is not traced (its handler may read the record's level byte).

Recipes (`ports/recipes/*.recipe.gz`) were rebuilt for the 53 changed ports, so a derived build's drafted port carries
the sites too. Older versions' shipped ports are left as they were (the latest-versions rule David set for co-op,
PAD-1017).

## Proof (emulator, hidden, muted, real speed)

`tools/spike2_emu/modes/newbuild/sgjob.sh` (rigbatch job), `sgdrive.py` (the presses, in the game's time, one process),
`sgcheck.py` (the verdict), `sdk/screen_game_test_mode.c` (SG TEST logs the block; CLOCK WATCH, a layer beside it,
logs `pm_paused`). Each card's buttons.cfg is the one the app's own Try it build writes.

The job: a game with its ball left in the shooter lane; screen game on; the sequence (taps of all four, Action held
1.5 s, the left flipper held 0.7 s, Action mashed 24 times at 8 a second, 24 alternating flipper presses), 20 s more
in it, off; twenty enters and leaves 30 steps each way with left flipper taps through them; on, then the mode ending
itself; a menu's hold on Action and Start with presses of both; Action (or the plunger) to launch, a scoop hold of 14 s
on Godzilla; a tilt and a drain. The flipper rules (padled v7) are read before, in it, 20 s on, after, after the
cycles and after the outside end.

| | Godzilla LE 1.16 | Uncanny X-Men LE 0.98 |
|---|---|---|
| presses L / R / A / S | 14 / 13 / 26 / 1 | 14 / 13 / 26 / 1 |
| Action tap, hold (ms); hold steps | 150, 1516; 91 | 150, 1515; 91 |
| mash, alternation rate (a second) | 8, 8 | 8, 8 |
| alternations | 26 | 26 |
| bits | 0x1f | 0x17 (no ball search site) |
| flipper rules in it | 8.0, 8.5, 8.6 cleared, the rest untouched; all back after | 8.0, 8.5, 8.6 the same |
| coil pulses in its 36 s | none | none |
| twenty in and out; layer paused | 20 / 20; 23 times | 20 / 20; 22 times |
| scoop | held 13.2 s, let go as it ended | (no scoop) |
| menu hold | no launch, no pulse | the same |
| next ball | player 1 | player 1 |

Run 1 (before the holds) had Godzilla's ball launched by the first hidden Action press and a player added by the hidden
Start; run 3 (with them) 24 of 24 checks, X-Men 23 of 23.

## The game's own launches (the last gap)

The 53-build sweep's served-ball step failed on 10 builds; their reruns, with the logs kept, split them:

- **A real gap, Guardians LE 1.15.** With the ball held in the lane, the game launched it itself during the alternating
  flipper presses (node 8 coil 4, 70.6 s), past every launch routine, with the player-control flag set until that very
  tick, so the flag hold (`sg_wait_hold`) could not see it coming. Every route that kicks a ball out of a ball device
  ends in the device KIND's fire handler, (device, kind), from one framework table of 16-byte entries (handler at +8,
  kinds 0-8): Godzilla LE 1.16 0x667eb4 through its dispatcher 0x386d60 (called by the eject's process 0x38a9dc and by
  the serve state machine 0x38a780), Guardians LE 1.15 0x531f20 with the dispatch inlined. So the port names the four
  distinct handlers (`site device_fire_<n>`) and the halfword the launch routines read the auto plunger's device from
  (`data plunger_device`, Godzilla 0x7d3930 + 20; `portchallenge.device_fire_lines`: four handlers on all 53 newest
  builds), and while a screen game keeps the ball they do nothing for the plunger's device (`sg_fire_held`). They open
  `add r3, r0, r0, lsl #2`, so `hook_wrap_at(.., 0)` now also takes a register data-processing first word.
  A screen game begun with the ball in play holds a ball served to the lane meanwhile the same way (`PM_SG_BALL` is
  set whenever the fire is held), so a ball save's serve no longer goes into play with the flippers off.
- **The job's own faults.** It armed the served-ball hold on the drain's stale lane level (the lane reads the ball ~1 s
  after it went: Iron Maiden Pro, Jurassic Park), the game's log stamped the lane's closing 3 ms after the hold began
  (Guardians), and slot 2 still has `dump/ballfeed.off` (a table controller's, 2026-10-27): no ball reaches its lane
  (Beatles, Iron Maiden LE, Rush Pro, Godzilla there). Step 4a now begins the screen game with the ball in play and
  drains it (`sg.save`); the check allows the 50 ms; the job fails at once on a slot with ballfeed.off, and the sweeps
  park slot 2.

Proof of the fire handlers alone: `PAD_TEST_SG_FIRE_ONLY=1` (launch routines and the flag left to the game) on Godzilla
LE, Guardians LE and Rush Pro: every screen game check passed, the log saying the plunger's fire was held back each
time; only the menu's hold failed, as it must (the switch takes the menu's launch hold away too).
