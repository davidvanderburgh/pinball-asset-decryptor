# Barrels of Fun custom modes (PAD-2156)

Rule-type custom modes (the `.mode` key=value files the Modes tab edits for JJP, Spooky and Pinball
Brothers) for the Barrels of Fun games: Labyrinth, Dune and Winchester Mystery House.

## How it runs

- Every BoF game is a native x86-64 Godot 4 program (`GDCraze.x86_64`, its pack inside) on BoF's
  "cooper" framework: autoloads `Game`, `Modes`, `Audio`, `Switches`, `Coils`, `Leds`, `Flippers`,
  `Fast`, `Events`, `Delays`. Looney Tunes (Spooky, PAD-2125) is the same kind of program on GDToons.
- So the runtime is Spooky's Godot one, `tools/spooky_emu/modes/godot/pad_modes.gd`, unchanged for
  Looney Tunes. It finds the game's autoloads by node path and sets `host` to `gdtoons` or `cooper`.
  On cooper it uses the trough's `add_balls(n, stealth)`, the coil names from the `Coils` script's
  constants, the `Fast` hardware node, and `game_tilted`.
- It loads the way Godot loads any autoload: an `override.cfg` beside the program with
  `[autoload] PadModes="*<folder>/pad_modes.gd"`. No game file changes.
- `in_place_of`: the runtime gives the game's `Modes` autoload a script that extends the game's
  and looks at `add(name)` first (the same `PLACE_SRC` as Looney Tunes). Modes that run the game
  itself (type 0, priority 9000 and up, attract, base, bonus, match, ...) are the port's
  `place_never`: the check refuses them by name and the form does not offer them.
- Not on BoF: `video_mode` (padvm_gd.so has not been watched on a BoF screen), `start_hold`
  and `penalty` (Spooky's Godot runtime has neither).

## Ports

`tools/bof_emu/modes/mkbofmodes.py port` turns the runtime's own report (`PADMODES_PORT`, written
from inside the running game: switches, lamps, sounds, the game's modes and their types, fonts,
coils, and a measured `Game.score`) into `tools/bof_emu/modes/ports/<game>-<version>.json`. The
report comes from a rig run with `BOF_PADMODES_PORT=1` (`tools/bof_emu/run_game.sh`). A port is
refused when the report is from another version or the points were measured under a multiplier.

## The app

- `plugins/bof/custom_modes.py`: titles, mode folders (seeded from `tools/bof_emu/modes/examples`),
  the shared checker (`mkspkmodes.check_modes`, engine `godot`), the build (runtime + modes into a
  folder) and the Try folder for the emulator.
- `webui/modes_bof.py`: the Modes tab's `bof_*` calls, sharing the JS maker with Spooky and PB
  (`modes_jjp.js`, `BofModes`). The registry flag is `bof_modes`.
- **Try it** stages the modes and starts the game on the Emulate BoF tab with
  `BOF_PAD_OVERLAY=<folder>`; `run_game.sh` copies it beside the game and adds the autoload.

## On a machine

BoF's updater takes a whole `.fun`, and PAD can write one only through the multi-boot builder,
which today knows Labyrinth only (`mkbofmulti.py` `TITLES`). So:

- Labyrinth: Build writes a modes folder; the Multi-boot tab's **Custom modes** row
  (`mkbofmulti.py build --modes DIR`) puts it in the update at `padselect/pad/`, and the boot hook
  writes the `override.cfg` autoload beside whichever build the menu starts (with the video mode's
  renderer line when there is one).
- Dune and Winchester: Build is off and says why; the modes play in the emulator.

## Proof (BoF rig, muted and hidden)

- Winchester 2026.04.29, `D:\Pinball\images\BoF\winchester.fun`:
  - Spirit Rush: started on its two inlanes, scored 250000 x 3, completed with its 2000000
    bonus, with its sounds and lamps.
  - Seance Frenzy: three targets started it, the knocker pulsed, a 10 s ball save and an
    added ball came from the game's own trough, the flasher fired on each of four ramp shots
    (the rig's driver log: 0x1A four times), and it completed (+3000000).
  - Web Trap: held MAGNET_WEB 1500 ms through `Coils.dangerous_hold` and let it go (driver
    0x1F on, off 1.5 s later).
  - Skill Swap (`in_place_of = skillshot`): the game's skillshot was held off at the plunge
    and ours started in its place.
  - The game logged no script errors.
- 2026-12-16, after main was merged in (PB modes, PAD-2120; handicap and difficulty, PAD-2130), all
  three titles again, each with four modes (a two-inlane rush, a three-target frenzy, a magnet
  trap, Skill Swap in place of the skillshot) and the score feed on; muted, hidden, rig slot 1:
  - Dune 2026.11.10 (`dune.fun`): every mode started; Spice Rush and Worm Frenzy completed with
    their bonuses; Worm Trap held magnet_worm 1500 ms. Its port comes from this run. A one-player
    game tilted on each ball reached game over: the feed sent `game_end` and the game's report
    (HTTP 200).
  - Winchester 2026.04.29: the same, Web Trap holding magnet_web.
  - Labyrinth 2026.01.30 with `handicap = 0 2` and `difficulty = hard`: the levels page opened in
    attract on both flipper buttons, two handicap rows changed, it saved to the game's user folder
    and closed; each mode then scaled for the player up (player 2 at +3: Skill Swap 18 s, not 15).
  - No game logged a script error.
  - The rig's plain drain is always ball-saved: tilt three times, then drain, to end a ball.
  - Looney Tunes 2025.10.08 on the same runtime, with `difficulty = hard`: Carrot Chase and
    Spinner Frenzy started, Carrot Chase completed, the clocks scaled for Hard (27 s from 30), no
    script errors. The runtime's rework for BoF leaves Looney Tunes as it was.
