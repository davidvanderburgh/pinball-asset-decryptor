# PAD-2040: JJP modes get the full Spike 2 block catalogue

Split out of PAD-2032. The JJP Blocks editor had a small catalogue: start/end, a switch hit, a scoring
shot, every N s, N s left, a game mode played, and score, clock, variables, the game's sounds, lamps,
coils and the panel title. Spike 2's has timers, menus, combos, light shows, the HUD and more.

## Audit: Spike 2's catalogue against what a JJP game can do

| Spike 2 | JJP | How |
|---|---|---|
| When any switch / a ball drains / the ball ends | yes | `shot()`/`idle()`; new `ball("drain"/"end")` (API 14) |
| When a timer runs out, timers, ms left | yes | `always()` + `jm_now()` (API 14), kept by the compiler |
| When a variable changes (PAD-2234) | yes | `always()` compares each watched variable with its last-seen copy; `start()` and a saved reload take the starting values in quietly |
| Menus, When the player picks, item picked | yes | `jm_buttons(1)` + `button()` (API 14), text lines 10-12, `jm_hold_ball` |
| Combos, combos in a row, shots made of a combo | yes | switch steps (JJP has no "lit shot"/"any shot" steps) |
| Light the mode / put out / lit / could start now | yes | a lamp at a switch for the player up; `jm_can_start()` (API 14) |
| Flippers off / on | yes | `jm_flippers` (API 14) |
| Hold a ball, let go | as "every ball" | `jm_hold_ball` (JJP holds every ball, not one device) |
| Words, HUD line/title, counters, award | yes | stage text lines 0-6, `jm_title` |
| Light show, lights off, fade | yes | `jm_strip` + `jm_strip_fx`, `jm_lamp_fade` |
| Its own sound, music, clip | yes | `jm_sound`, `jm_music` + `music_files` (API 14), `jm_layer` |
| Game sounds, music dip | yes | `jm_game_sounds`, `jm_music_duck` |
| When its video mode is over, how it went, is playing | yes | `end()` with a video mode; `jm_video_*` |
| Weapon multiplier, a setting, player up, game mode played, lamp fitted | yes | JJP calls (`jm_weapon_mult`, `jm_setting`...) |
| Callouts, GI, game shows, mechanisms, shields, building, kickbacks, toys, spare I/O, online counts, challenges, battles, roster, completed, Bond Women, gauge, progress panel | no | Stern-only hooks; JJP games have none |

## Runtime: mode API 14

`always()`, `ball(what)`, `button(which)`, `jm_now`, `jm_can_start`, `jm_flippers`, `jm_buttons`, `jm_music`
and the `music_files` key. A program using none of the new blocks compiles to the same C++ as before
(checked against main for the starter program and an older program).

## What the GNR rig run found

- "When any switch is hit" heard nothing but the switches a program named: the runtime
  wraps only those. Code with such a script now carries `JM_HEARS_EVERY_SWITCH`, and the
  runtime then wraps every switch of the game's `switch_table` (one walk of the symbols;
  MAX_SW is 384). On GNR that adds 18: the cabinet buttons. The other playfield switches
  (slings, trough, optos) have no dispatch, so no mode code can hear them; the tooltip says so.
- The installer waited a minute for every wrapped switch to get a dispatch; the swept
  ones are left out of that wait.
- `ball("game")` fired again at ball 2 (the state leaves play between balls). It now
  fires once, after the game's own game-start hook.

## Proof

Tests: `tests/test_pad2040_jjp_full_block_catalogue.py`. In a game: the JJP emulator, hidden and muted.
