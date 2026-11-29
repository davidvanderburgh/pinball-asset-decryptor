# PAD-1677: video modes on the makers with no mode runtime of their own

Epic: video mode maker (plan and umbrella PAD-1654, `video_mode_maker.md`). Built on PAD-1660 (a video mode inside a
Spike 2 game) and PAD-1675's `vm_host.c` (the engine with a software drawing backend, one native library).

Spike 1, American Pinball, Dutch Pinball, Pinball Brothers and Barrels of Fun each have a plugin, an emulator and a
card or update writer, and no way for PAD's code to run in the game. For each, in its emulator: can our code be loaded
into the game, can the screen be drawn on every frame, can the buttons be read and hidden? Where all three are yes, a
minimal runtime (engine, backend, buttons, start and end, ball hold, score) and the worked example (Night Harbour,
original placeholder art) played and matched; where one is no, the wall, with its evidence.

## Verdicts

| Maker | Our code in the game | Drawn every frame | Buttons read and hidden | State |
|---|---|---|---|---|
| Barrels of Fun (Labyrinth, Dune, Winchester; Godot 4) | yes: a preload. The multi-boot update already preloads PAD's `padmenu.so` into the game on real machines (`mkbofmulti.py` HOOK_BLOCK) | yes: Godot finds `glXSwapBuffers` / `eglSwapBuffers` through dlsym; ours is handed back and draws over the frame | yes: the FAST Neuron's `-L:` / `/L:` lines, read and rewritten in `read()`; the flipper rules turned off with `TL:` | **runtime built, played and matched on Labyrinth** (below) |
| Pinball Brothers (Alien, ABBA, Queen; Predator) | yes: native x86-64 programs; the rigs already preload `pbioshim.so` / `pbshim.so`; a `.upd` is a plain tar the app writes (`plugins/pb/pipeline.py`) | yes: vidprog presents with `SDL_RenderPresent` (both rigs hook it) | yes: pinprog reads the boards over USB serial (PB I/O frames `0x54 0x31 sw state`; Predator's FAST lines) | to build |
| Dutch Pinball: The Big Lebowski | yes: the multi-boot `start` script (`padselect_dp.sh`) runs the game; a preload goes on its line | yes: pygame on SDL 1.2's software surface: `SDL_Flip` / `SDL_UpdateRect` | yes: libpinproc's events (`dpprocsw.c` already reads them through the game's own library) | to build |
| Dutch Pinball: Alice's Adventures in Wonderland | **no route onto the machine today**: `/opt/pinterface` is a stripped native program and no writer of the app's reaches `/opt/pinterface`, an init script or `/etc/ld.so.preload` (the SSD writer stops at `/opt/assets/alice`; re-imaging is out of scope, `plugins/dp/pipeline.py`) | yes in the emulator (SDL2) | yes in the emulator (`ftdi_read_data`) | wall until a writer reaches its root |
| American Pinball (Houdini, Hot Wheels, Oktoberfest, Legends of Valhalla, Galactic Tank Force) | yes: SkeletonGame (PyProcGameHD) Python; the `.pkg` writer re-zips the game folder with no signature (`plugins/ap/pipeline.py`), so a module of ours goes in beside the game's | yes: SDL2 through pySDL2 (`SDL_RenderPresent`); Hot Wheels on draw through the native `apiav` | yes: a procgame mode above the game's, `SwitchStop`; `enable_flippers` | to build |
| Spike 1 (2015-2016 DMD titles) | yes, but not by a preload: the game is a **static** armel program (no `PT_INTERP`, so `LD_PRELOAD` is ignored); our code has to be grown into the game file as Spike 2's game program was (PAD's ELF ext segment), and the card writer refreshes `/spk/index/*.sidx` | yes: the DMD frame is one 2048-byte `write()` to `/dev/spi0` (4 planes of 128x32) | yes: the flipper and Start buttons are the CPU expander's `SPI_IOC_MESSAGE` read (`CPUSPI_read_inputs`) | to build (the heaviest: a grown ARM program, the dots renderer from PAD-1676) |

Multimorphic is out of scope: there is no plugin or emulator for it.

## Barrels of Fun: the runtime

`tools/padvm/padvm_fast.c` (built by `tools/padvm/build.sh` into the checked-in `padvm_fast.so`; its header says it
all). One object, preloaded into the game, with the engine and its software drawing backend linked in
(`vm_engine.c` + `vm_host.c`, the same code as libpadvm). The app writes what it reads (`plugins/bof/video_modes.py`
over `core/video_mode/host_files.py`): `<slug>.vmpack` (compiled as the app's player compiles it, seed 1),
`<slug>.vmcfg` and each picture sheet premultiplied (`<slug>.a<N>.rgba`).

- **Buttons.** The left and right flipper buttons and Action: the cabinet's ACTION button where it has one (Dune,
  Winchester), else the launch button (Labyrinth). Each title's switch numbers come from its profile
  (`tools/bof_emu/profiles`, read off the game). While a play runs every line of a button it owns is rewritten in
  place to "not pressed" (the same bytes: the game's serial library throws on an empty read), so the game never
  sees a press; the engine reads the levels, a tap inside a step reading held for that step.
- **Flippers.** The Neuron fires the flippers by the game's own `DL:` rules. The runtime learns from the game's lines
  which drivers' rules watch a button the play owns (Labyrinth: C, D, E, F, 19, 1A) and sends `TL:<driver>,02` for
  each and for the launch driver (10) when a play starts, rewrites any `TL:` the game sends them while it runs, and
  sends the game's own last control back at the end. The board's `TL:P` reply to each of its own lines is taken out
  of the stream.
- **Ball hold.** The ball waits in the shooter lane: the launch button is the play's, the launch driver is off. The
  ball leaving the lane ends the play.
- **Start.** In a game (the flippers on), the ball in the shooter lane, both flipper buttons held 1 s. Or
  `<slug>.start` naming a token not started on yet (the proofs, Try it).
- **End.** The engine's own (won or lost); a tilt or the coin door's EXIT; the ball leaving the lane. Every end gives
  back the drivers' controls and the overlay. Its last line is vmrun's END line.
- **Screen.** A BoF game draws every display into one window (Labyrinth and Dune 1280x1110: the 1280x720 backbox
  display over the 1280x390 playfield strip; Winchester 3286x768). The play is drawn on the main display only
  (`screen` in the `.vmcfg`), the stage fitted at one scale, centred.
- **Score.** The play's score is its own and its END line's. A BoF game's score lives inside its Godot program,
  which has no door for it (no score interface in its FAST lines or files): the play does not pay into the game's
  score. That is a wall for this maker until the game's own scripts (the `.pck`) are changed.
- **On the machine.** The cabinet's titles are built for Forward+ (Vulkan); the runtime draws with GL, as every BoF
  run in the emulator does (`--rendering-method gl_compatibility`, which draws the titles the same). A machine with
  a video mode runs the game that way.

## Proof (emulator, hidden, muted; `scripts/pad1677_runs.py`, `scripts/proof_pad1677_rig.py`, `tools/padvm/proof_bof.sh`)

Night Harbour (the worked example, original placeholder art), built by `plugins/bof/video_modes.py` for Labyrinth
(`lab.fun`, Godot 4.4.1). Its two recordings from the native engine on that pack are PAD-1660's: the bot playing to a
win and nothing pressed to a loss (each clip card ended 120 steps in). Each was replayed inside a real game on rig
slot 2 (a game coined and started, the ball in the shooter lane, the play asked for), held at each chosen step for a
grab of the game's window; the app's player replayed the same recording to the same steps.

| | Labyrinth (Barrels of Fun) |
|---|---|
| win replay END | 3141 steps, 01442fa9ef7e2654, won, 33000: the native's |
| loss replay END | 5723 steps, 242b9c6419f06780, lost, 4000: the native's |
| frames vs the app's player (stage cut from the main display, 680x384) | win 0.70 to 1.79 of 255 at 5 steps; loss 1.09 to 1.79 at 6 steps |
| live play on the cabinet's buttons | every left, right and launch tap reached the engine; 37 presses kept from the game |
| the flippers | the game's rules on drivers C, D, E, F, 19, 1A found from its `DL:` lines; those and the launch driver (10) sent `02` at the start, the game's own `00` back at the end |
| the ball | in the shooter lane all through the play and after it; the launch button launched it once the play was over |
| started the player's way | both flipper buttons held 1.6 s with the ball in the lane: "begins (both flippers held, the ball in the shooter lane)" |
| a tilt; the coin door's EXIT | each ended the play with everything given back; the game ran on |
| drawing | its own thread, 12 to 22 ms a 1280x720 frame on the emulator's software GL; the game's thread uploads it |

Found on the way: Godot looks GL up through dlopen and dlsym (glad), so a preload's own `glXSwapBuffers` is never
called: the runtime wraps dlsym. Answering other preloads' `RTLD_NEXT` lookups through it needs each later library's
handle from `dlopen(RTLD_NOLOAD)`: glibc's lookup on a start-up library's link map, used as a handle, crashes (no
search list until it is dlopen'ed). And the rig's `shot.sh` trims dark edges, which cut Night Harbour's near-black
top: the proof grabs the display untrimmed.

## Budgets

The machines here draw in software (`vm_host.c`) and upload one frame a display refresh; their columns are
placeholders until each is measured, as the plan's section 5 says of the others. `budgets.OTHER_PLAN_COLUMN` names
each column and `tests/test_pad1677_other_makers.py` keeps this table and `budgets.py` in step.

| Budget | Barrels of Fun |
|---|---|
| Pictures in memory (packed atlases, after premultiply) | 96 MB |
| Texel format in memory | RGBA8, 4 bytes |
| Atlases on the card | raw (`.a<N>.rgba`, read as they are) |
| Largest atlas | 4096 x 4096 |
| Things alive at once | 400 |
| Quads drawn a frame (things + glyphs + particles) | 2000 |
| Draw calls a frame (one per atlas and blend run) | n/a |
| Card space for one video mode (pictures, sounds, clips) | 256 MB |
| Drawing's part of a frame | its own thread: about 18 ms a 1280x720 frame on the emulator's software GL (llvmpipe), the game's thread only uploads it |

## What is left (in this ticket)

In the order they are being done; each ends with its own played and matched worked example (or its wall) here, its
column in "Budgets", its key in `budgets.MACHINES` and its words in MODE_LIMITS.md.

1. **Pinball Brothers.** Two native programs. A vidprog preload draws (`SDL_RenderPresent`, the rigs already hook it:
   `pbioshim.c`, `pbshim.c`); a pinprog preload reads the buttons and keeps them from the rules (Alien, ABBA, Queen:
   the PB I/O board's `0x54 0x31 <sw> <state>` frames; Predator: FAST lines, as `padvm_fast.c` reads them) and turns
   the flippers off (`0x14` coils / `0x57` rules; Predator `TL:`); the two share the play through shared memory.
   Score: FreeWPC's `score_add` has its symbol in pinprog (not stripped), so a play can pay. Ball hold: the shooter
   lane (the launch button is the play's). Carried by a `.upd` (plain tar, `plugins/pb/pipeline.py`).
2. **Dutch Pinball, The Big Lebowski.** A preload on the multi-boot `start` line: `SDL_Flip` / `SDL_UpdateRect` of
   SDL 1.2's software surface to draw; libpinproc's event read (`PRGetEvents`) to read and drop the buttons; the
   flipper rules through the same library. Alice: the wall above.
3. **American Pinball.** A procgame mode of ours above the game's (SwitchStop, `enable_flippers`), libpadvm through
   ctypes, its frame drawn through pySDL2 (SkeletonGame titles) or `apiav` (Hot Wheels on); pays through
   `player.score`. Carried in the `.pkg` (`plugins/ap/pipeline.py`).
4. **Spike 1.** The engine and a dots backend (PAD-1676's dots style) built for armel and grown into the static game
   program as a new segment (as Spike 2's grown game program), hooking the `/dev/spi0` frame write and the
   CPU expander's switch read; the card writer refreshes `.sidx`.
5. **Barrels of Fun on the machine.** The multi-boot update (`mkbofmulti.py`) carries `padvm_fast.so` and a title's
   built folder, adds it to the hook's `LD_PRELOAD` and passes `--rendering-method gl_compatibility` to the game.
