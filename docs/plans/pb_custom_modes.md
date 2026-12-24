# Pinball Brothers custom modes (PAD-2032)

Rule-type custom modes (the `.mode` key=value files the Modes tab edits for
JJP and Spooky) for the Pinball Brothers titles: Queen, ABBA, Alien (PB I/O
boards) and Predator (FAST board).

## How it runs on the machine

- The game program (`pinprog`, FreeWPC rules on GNU Pth) gets the PAD preload
  `padvm_pbio.so`, the same one the PB video modes use. Its rules engine lives
  in `tools/padvm/pbmodes.h` and reads `pad/vm/padmodes.cfg`.
- The engine follows switch edges (PB I/O frames, or FAST `/sw:` lines on
  Predator) and the game's own state bytes (in game, tilt, bonus, player and
  ball up, valid playfield), and acts through the game's own calls: add score
  (BCD), play a sound, fire a coil, flash a lamp.
- The video program (`vidprog`, SDL2) draws a small panel with the running
  mode's name, shots and time, using a font found in the game's own folder.
- Modes don't need the video mode: they have their own cfg. A modes update
  and a video-mode update both write `pad/vm`, and the files add up, so both
  play.

## Ports

`tools/pb_modes/mkpbmodes.py port` finds the addresses in a stripped
`pinprog` by strings, table shapes and the call patterns of a known build
(`--ref`), and writes `tools/pb_modes/ports/<label>.json`. Every shipped
build has one: Queen 2.1G, ABBA 1.41/1.45, Alien 4.1/4.1.1/4.1.2, Predator
1.0/1.0.1. A build is matched by its program size and hash, so a mode can
never run on a program it wasn't made for. The port also holds `text_id`, a
hash of the program's `.text`, `.rodata` and `.data`: the emulator gives
Predator's program another loader path (patchelf), which changes the file but
not those, and the runtime accepts either match.

## The app

- `plugins/pb/custom_modes.py`: titles, mode folders (seeded from
  `tools/pb_modes/examples`), the shared checker (`mkspkmodes.check_modes`,
  engine `freewpc`), the build (stock update + preload + cfg → a PB update),
  and the Try folder for the emulator.
- `webui/modes_pb.py`: the Modes tab RPCs (`pb_*`), sharing the JS form with
  Spooky (`MakerModes` in `modes_jjp.js`).
- Emulate tab: `launch_file(path, vm_dir=)` passes `PADVM_DIR` to the rig.
- Help: `PB_MODES_HELP` when the manufacturer has `pb_modes`.

## The Spooky keys (PAD-2034)

PB runs every key Spooky does, on all four games. The checker refuses none
of them now.

- multiball, multiball_on, add_ball, ball_save: `set_ball_count` serves the
  balls, and `ballsave_add_time` adds the save. When the mode ends, the
  game's ball-save timer (its timed mode, seconds at +0x88) is cut back to
  what the game had of its own before the mode added time, unless the game
  raised it past that. The timer stands still at times, so it isn't counted
  against the clock.
- coil_hold, coil_hold_on: `sol_general` (pull %, pull ms, hold %, hold ms).
  On FAST, a hold over 200 ms goes to the long-pulse driver (DL mode 70),
  and the game puts its default config back afterwards.
- lamp_color, lamp_blink: `lamp_set_mode` and `lamp_color_data`
  (0x00RRGGBB, 0-15 a channel). A lamp held by a show takes the show's
  tables (`leff_modes`, `leff_color_data`, found by `_leff_tables` beside
  the lamp tables), so the mode writes those too while it runs. Some lamps
  are painted by other game code and never show the colour: ABBA's
  HOTEL_STANDUP (19) and Alien's 22 and 24.
- sound_channel, music; picture, picture_at, video, video_at, video_loop;
  font_title, font_value, font_timer: through the video program, as on
  Spooky.
- start_after, inside: start_after follows the game's own timed modes. ABBA's
  game modes are all multiballs, so it fires there only after one.

## Proof

`tools/pb_modes/proof_pbmodes.sh <vm dir> <out dir>` plays the Queen example
modes on a rig slot: start, shots, completion, a timeout, and a tilt.

Proven on the rig (2026-12-11), each with a mode started by its shots, scored
(the game's own score rising by the mode's points), completed with its bonus,
and ended by a tilt, the panel drawn in the game's own font: Queen 2.1G,
Alien 4.1.2 (the stripped program), ABBA 1.45 and Predator 1.0.1 (FAST).

`tools/pb_modes/proof_pbmodes_keys.sh` (modes from `proof_pbmodes_keys.py`)
plays every Spooky key on a rig slot. It passed on Queen 2.1G, Alien 4.1.2,
ABBA 1.45 and Predator 1.0.1 (2026-12-11). On FAST it shows the hold coil
fired with its long-pulse config. The FAST emulator's state lists each
driver's last firing (`fired`).

## Blocks (PAD-2035)

A PB mode can be made of blocks, as on Spike 2 and JJP: the Modes tab's New mode asks "from blocks or with the
form". The editor is the JJP one (`modes_blocks.js` with kit `pb`); the palette shows only what the game can run
(`blocks_names(...)["has"]`, from `tools/pb_modes/pbblocks.py` `catalogue()`).

Nothing is compiled. The program is saved beside the mode (`1_spin.blocks.json`); Build writes it into
padmodes.cfg as plain lines (`bvars`, `btimers`, `bfile`, `bstock`, one `bs <hat> <body>` a script), and the
preload's interpreter (`tools/padvm/pbblocks.h`, included by `pbmodes.h`) plays them. Every build of every PB
title is covered by the same preload; `PB_W` in pbblocks.h is `pbblocks.WORDS` (a test pins it).

Each script is read once while padmodes.cfg loads (a dry walk): one that cannot be read is left out and the log
says so. That walk runs before the game's places are known, so it never reads game memory.

### Audit: Spike 2's and JJP's catalogue against what a PB game can do

| Block | PB | How |
|---|---|---|
| When it starts / ends, a scoring shot, any scoring shot, any switch, every N s, N s left | yes | pm_start / pm_end / pm_shot / pm_switch / pm_tick hooks |
| When the ball ends, a ball drains | yes | the game's ball and player up; `live_balls` dropping |
| When a game mode starts / ends, game mode played, a game mode running | yes | the game's timed-mode table (`tm_running`, `game_mode_addr`) |
| Timers, ms left, When a timer runs out | yes | the runtime's clock |
| When a variable changes (PAD-2234) | yes | the JJP compiler's `always()` poll |
| Combos, combos in a row, steps made | yes | switch steps with a time limit |
| Light the mode at a shot, put out, lit, could start now | yes | a lamp held for the player up; its switch starts the mode |
| Start / end the mode, add / set time, score, variables, if, set hits | yes | the runtime |
| Multiball, ball save | yes | `ball_set`, `save_add` |
| Lamps, fade, lights off, light show (dark, fill, chase, wave, rise, drain, breathe) | yes | `lamp_set` with the game's colour tables |
| Game sounds, coils (fire, or hold 100-5000 ms on a hold coil) | yes | `sound`, `sol` / `sol_general` |
| Words, screen text, counters 1-3, award, title, panel on / off | yes | lines the video program draws over the game (shared page `PMD4`) |
| Drawn light shows (Spike 2's, the mode's own), the game's light shows, gauge, panel number, menus | yes | PAD-2036, below |
| Its own sound, music, clip over the screen | yes | the video program's mixer and video player |
| Flippers off / on, hold a ball, music dip, game sounds off | no | PB games give a mode no hook for them (a held menu hides the flippers only while it is open) |
| Weapon multiplier, a setting, lamp fitted, all played, video mode result | no | JJP-only calls |

### Proof

`tools/pb_modes/proof_pbblocks.py <port> <out>` writes two modes that between them use every hat, block, value
and condition PB offers; `proof_pbblocks.sh` plays them on a rig slot, hidden and muted. Passed on Queen 2.1G,
Alien 4.1.2, ABBA 1.45 and Predator 1.0.1 (FAST) on 2026-12-11. Each step showed in padvm.log and on the screen:
lit at a shot then started by it, all seven conditions both ways, words, screen text, counters, award, panel,
own sound, music and clip, a timer running out, a combo, add and set time, N s left, scoring, the mode ending
itself, multiball (2 balls in play), the hold coil held 1 s, a game sound, a drain, the ball's end and the
game's skill shot starting (the played hat). ABBA has no skill shot: there the proof's last stage hits both scoops
and the Super Trouper, SOS and captive targets until the game's own Super Trouper multiball starts, and the hat fires. The
lamps turned the mode's green and faded to red.

Two bugs the rig found are fixed: the dry walk read the player up before the game's places were set (pinprog
crashed at start), and the ball-end hat fired as the game's first ball came up.

## Light shows, gauge, panel number and menus (PAD-2036)

Spike 2's blocks that PB lacked after PAD-2035, now on every PB title:

- **Drawn light shows** (`show`): Spike 2's ready-made shows (`SHOWS`), a block's own steps, or the mode's own named
  shows (the Light shows page, Spike 2's `LightShowsView`). They need the lamps' places: each port's `lamp_xy`
  (mkpbmodes `lamp_places`, on the editor's 300 x 600 picture). GI lamps (named GI) follow the step's GI setting.
  Build writes `bxy` (places), `bgi` (GI lamps) and one `bfx` line a show with its steps; pbblocks.h's FX engine is
  a port of Spike 2's `_SHOW_C`, painting the game's 4-bit colours. One drawn show at a time a mode; lamps the
  mode's other blocks hold are repainted by them when it ends. A show that runs until the mode ends finishes its pass.
- **The game's light shows** (`game_show`): the game's own leffs by name (port `game_shows`, addr `leff_start` /
  `leff_stop`); those a mode started are stopped when it ends.
- **Gauge** (`hud_gauge`, 1-12 pips up the right side) and **progress** (`hud_progress`, the panel's number in place
  of the mode's total), drawn by the video program from the shared page (`PMD4`).
- **Menus** (`menu_open`, `menu_close`, the hat and value `menu_pick`): picked with the left and right buttons and
  Action (the launch button, else Start: `bbuttons`), one `bmenu` line each. Held (`lane` / `scoop`): the game
  sees no flipper or Action presses and its coils are off until the menu closes. Not held (`none`): the flippers
  still flip, only Action is hidden. Any open menu stops the mode's clock (JJP and Spike 2 do the same). On its
  timeout the highlighted choice is picked. A held menu is not held while a video mode plays.

Proof: `tools/pb_modes/proof_pb2036.py <port> <out>` writes the mode SHO; `proof_pb2036.sh` plays it hidden and
muted. Passed on Queen 2.1G, Alien 4.1.2, ABBA 1.45 and Predator 1.0.1 (FAST) on 2026-12-11. Both drawn shows
changed the lamps, the game's show started and stopped, the gauge filled, the panel showed 1,234,567 and then 222,
the held menu moved and picked "Time", and the quick menu ran out and picked its default.

## In the place of the game's own modes (PAD-2038)

As on Spike 2, a PB mode can start instead of one of the game's own modes. The form has "Starts in place of the
game's mode" (`in_place_of`). Blocks have the hat "When the game starts one of its modes" (`game_mode`) and the
statement "Let the game's mode run" (`place_pass`). The semantics are Spike 2's:

- The hat runs when the game is about to start that mode. The game's mode does not start.
- With Start the mode in the script, ours runs in its place.
- Let the game's mode run: if the script started nothing, the game's mode starts at once. If it started ours, the
  game's mode starts when ours ends, unless the ball ended first.

### How

FreeWPC starts every timed mode through `timed_mode_begin(ops)` and every multiball through `mb_mode_start(ops)`.
`mkpbmodes._mode_starts` finds both by what they do:

- `timed_mode_begin`: the one routine the timed modes' objects are passed to that calls through a pointer.
- `mb_mode_start`: the one routine the multiballs' objects are passed to that reads `ops->[0x30]` and `ops->[0x18]`.

It then finds every 5-byte call or tail jump to them. Where a build kept the symbol, the find is checked against it.
The port records the two addresses (`addr.tm_begin`, `addr.mb_start`), the call sites (`place_calls`) and the modes
they start (`place_modes`). Alien 4.1.2 loads the mode a few instructions before the call, past a store or a stack
fix-up, so the finder looks back past instructions that neither touch rdi nor branch.

| Build | Call sites | Modes that can be replaced |
|---|---|---|
| Queen 2.1G | 15 | all 14 |
| ABBA 1.41 / 1.45 | 16 | all 5 (multiballs) |
| Alien 4.1 / 4.1.1 / 4.1.2 | 14 / 14 / 15 | all 8 |
| Predator 1.0 / 1.0.1 | 17 | all 10 |

padmodes.cfg gets a `calls` line, `place t|m <ops>` per form mode and `bs place t|m:<ops>` per hat. At start the
preload checks each site is still a call to a start. It puts two thunks (`movabs r11, hook; jmp r11`) on a page
within 2 GB of the code and points each site's rel32 at them. A start of a mode nobody claimed goes straight on to
the game's routine. Blocks programs are saved and loaded through PB's own copy of the blocks module, which knows the
new hat; the shared JJP one would drop it.

### Proof

`tools/pb_modes/proof_pbmodes_place.py <port> <out>` writes two folders. `form` has a mode in the place of the
game's skill shot (ABBA: the Super Trouper multiball). `blocks` has a mode whose script counts the starts: the
first lets the game's mode run, the second starts ours and lets the game's run after it, and the third starts ours
in its place. `proof_pbmodes_place.sh` plays each on a rig slot, hidden and muted, one ball per start. Passed on
2026-12-11 on Queen 2.1G, Alien 4.1.2, ABBA 1.45 and Predator 1.0.1 (FAST). padvm.log showed, in order: the
game's own mode running on ball 1, ours then "the game's ... starts now" on ball 2, and "ours runs in its place"
with the game's mode never running on ball 3. The form mode ran in its place on every ball.

## Handicap and difficulty (PAD-2130)

The same title.cfg keys as Spooky (`handicap`, `difficulty`, mode `use_handicap = no`).
mkpbmodes writes them as `levels hc_on h1 h2 h3 h4 df_on df` and `pbuttons <left> <right>` in
padmodes.cfg; pbmodes.h scales each mode at its start for the player up and logs the line.
The page: hold both flipper buttons 5 s in attract (left = next row, right = next value, both =
save and close, 20 s idle also saves), drawn in the shared menu box; the buttons are hidden
from the game while it is open. Saved to `$PADVM_DIR/pad_settings.cfg`.
Note: Queen also reacts to both flippers held in attract with its short "TOURNAMENT RULES
ENABLED / PRESS START NOW" offer, during our 5 s hold; it times out by itself unless Start
is pressed. Proven on the Queen rig: +1 to +2 and Easy to Medium on the page, saved, then Ramp
Frenzy "36 s (30), shots to finish 3 (4)".

## Spike 2's newer rules (PAD-2366)

`shot_points`, `points_ladder`, `end_shots`, `start_max`, `cooldown`, `start_also`, `start_needs`, `sound_at`,
`sound_shot_every` and `lamp_pattern` work as MODES.md describes them, on all four games. `penalty` does not: a mode
here can only add points. mkpbmodes writes the keys to padmodes.cfg and `tools/padvm/pbrules.h` holds the rules on
their own, with no game in them, so `tests/pb_rules_harness.c` can play them.

`start_on` also takes `last_ball` (once per player, not again when an extra ball replays the ball), `ball_saved`,
`extra_ball` (when it is awarded) and `multiball_end` (any multiball, the game's or ours).

`ball_saved` has no address in the port. The runtime looks for the game's ball-save code when it loads, by its shape,
and watches the call. If it doesn't find exactly one match it leaves the game alone and says so in padvm.log. The scan
finds one match in Queen 2.1G, ABBA 1.45, Alien 4.1.2 and Predator 1.0.1. The other builds with a port (ABBA 1.41,
Alien 4.1 and 4.1.1, Predator 1.0) were not to hand to check.

A `chase` paints its dark lamps black rather than switching them off: the game also keeps an on/off bit for each lamp
and lights a lamp in mode 0 whose bit is set.

### Proof

`tools/pb_modes/proof_pb2366.py modes <dir>` writes the modes and `proof_pb2366.sh` plays them on a rig slot, hidden
and muted. Passed on 2026-12-24 on Predator 1.0.1 (FAST): every key above, and `ball_saved` from the game's own save,
`multiball_end` after a two-ball multiball, and `extra_ball` with the game's count raised in its memory. A second,
plain game (`last`) started the `last_ball` mode on ball 3, and not again when the extra ball replayed ball 3. A game
gives back a ball that touched no playfield switch, so the script taps one before each drain.
