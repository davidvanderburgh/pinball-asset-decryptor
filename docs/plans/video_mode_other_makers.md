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
| Pinball Brothers (Alien, ABBA, Queen; Predator) | yes: native x86-64 programs; the rigs already preload `pbioshim.so` / `pbshim.so`; a `.upd` is a plain tar the app writes (`plugins/pb/pipeline.py`) | yes: vidprog presents with `SDL_RenderPresent` (both rigs hook it) | yes: pinprog reads the boards over USB serial (PB I/O frames `0x54 0x31 sw state`; Predator's FAST lines) | **runtime built, played and matched on Alien; pays into the game's score where the program keeps its symbols** (below) |
| Dutch Pinball: The Big Lebowski | yes: the multi-boot `start` script (`padselect_dp.sh`) runs the game; a preload goes on its line | yes: pygame on SDL 1.2's software surface: `SDL_Flip` / `SDL_UpdateRect` | yes: libpinproc's events (`dpprocsw.c` already reads them through the game's own library); in the game's own Python, its `dp` modes' SWITCH_STOP | **runtime built, played and matched; pays into the game's score** (below) |
| Dutch Pinball: Alice's Adventures in Wonderland | **no route onto the machine today**: `/opt/pinterface` is a stripped native program and no writer of the app's reaches `/opt/pinterface`, an init script or `/etc/ld.so.preload` (the SSD writer stops at `/opt/assets/alice`; re-imaging is out of scope, `plugins/dp/pipeline.py`) | yes in the emulator (SDL2) | yes in the emulator (`ftdi_read_data`) | wall until a writer reaches its root |
| American Pinball (Houdini, Hot Wheels, Oktoberfest, Legends of Valhalla, Galactic Tank Force) | yes: SkeletonGame (PyProcGameHD) Python; the `.pkg` writer re-zips the game folder with no signature (`plugins/ap/pipeline.py`), so a module of ours goes in beside the game's | yes: SDL2 through pySDL2 (`SDL_RenderPresent`); Hot Wheels on draw through the native `apiav` | yes: a procgame mode above the game's, `SwitchStop`; `enable_flippers` | **runtime built, played and matched on Houdini; pays into the game's score**; Hot Wheels and Tank draw through `apiav`, not yet (below) |
| Spike 1 (2015-2016 DMD titles) | yes, but not by a preload: the game is a **static** armel program (no `PT_INTERP`, so `LD_PRELOAD` is ignored); our code has to be grown into the game file as Spike 2's game program was (PAD's ELF ext segment), and the card writer refreshes `/spk/index/*.sidx` | yes: the DMD frame is one 2048-byte `write()` to `/dev/spi0` (4 planes of 128x32) | yes: the flipper and Start buttons are the CPU expander's `SPI_IOC_MESSAGE` read (`CPUSPI_read_inputs`) | **runtime grown in, played and matched on GOT LE; dots exact on the DMD; pays; written to a card** (below) |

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
- **Mode Select (PAD-2107).** With two or more of the card's own video modes, that hold opens a list of
  them over the game (CHOOSE A MODE): the flippers move the bar and wrap, Action picks, 10 s picks the
  highlighted one. Proven on Dune in the emulator: moves, wrap, Action pick, the time-out pick.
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

## Pinball Brothers: the runtime

`tools/padvm/padvm_pbio.c` (built by `tools/padvm/build.py` into the checked-in `padvm_pbio.so`, against glibc 2.30,
the machine's Buildroot root). One object preloaded into both of the machine's programs, a different part in each,
the two sharing the play through `$PADVM_DIR/padvm.shared` (mapped into both). The app writes what it reads
(`plugins/pb/video_modes.py` over `core/video_mode/host_files.py`). The engine side (config, replays, stepping, the
END line) is `tools/padvm/padvm_play.h`, shared with Barrels of Fun's runtime.

- **pinprog (the rules): buttons, coils, start and end.** The I/O board's switch change is the frame
  `0x54 0x31 <sw> <1|0>`; while a play runs a frame of a button it owns is rewritten in place to "open". Every coil
  goes off with the board's own master switch (`0x14 0`, what the game sends outside a game) and the game's last value
  comes back at the end; the board's ACK to each of our frames is taken out of the stream, so the game's count of
  frames in flight never moves.
- **Buttons.** The LEFT and RIGHT BUTTONs and Action: the LAUNCH BUTTON (Alien, ABBA), or on Queen, which has none
  (its flippers launch the ball), the START BUTTON. The upper flipper buttons and the launch button are kept from the
  rules too.
- **Ball hold.** The shooter lane: nothing launches it with the coils off. It leaving the lane ends the play.
- **Start.** In a game (the coils on), the ball in the lane, both flipper buttons held 1 s; or `<slug>.start`. Not on
  Queen, where both flippers held launch the ball: there a play starts only when asked for, until the start rules
  (PAD-1668) give it a trigger of its own.
- **End.** The engine's own; the tilt or the coin door's ESCAPE; the ball leaving the lane.
- **vidprog (the screens): the engine and the picture.** Each `SDL_RenderPresent` of the largest renderer (Alien's
  1366x768 main LCD, not the 800x480 Airlock) steps the engine as wall time passes, the buttons read from the shared
  levels, and copies its newest frame (drawn on its own thread, straight alpha) over the game's picture, the game's
  scale, viewport and clip put back after.
- **Score.** When the engine ends a play itself (won or lost) in a game, pinprog pays it (the play's score times its
  scale, at least its floor) into the player's score through the game's own FreeWPC `score_long_unmultiplied`, found
  in the program's symbol table; the rules run on GNU Pth (one OS thread, cooperative), so the call from inside the
  game's own read is made between two of its tasks. Alien 4.1.1 keeps its symbols; **Alien 4.1.2 and 4.0 are
  stripped**, and compiled differently: there `score_copy` and the multiplier are inlined into
  `score_long_unmultiplied`, which tail-jumps into `score_award`. `plugins/pb/score_sigs.py` finds the four places
  without symbols, from signatures made once off 4.1.1 (`score_sigs.json`: masked byte patterns only, nothing of the
  program kept): the call by 4.1.1's shape or the later compiler's inlined one; `in_game` and `scores` by their place
  in FreeWPC's own `direct` / `permanent` sections (the same size in all three builds); `player_up` by the small
  functions that use it, each matching once and all agreeing. `plugins/pb/video_modes.build(pinprog=...)` writes
  them into the `.vmcfg` as `scoreat <call> <in_game> <player_up> <scores> <bps> <size> <fnv64>`, and the door uses
  them only on that very program (size and FNV-1a 64 of the whole file: 4.0 and 4.1.2 are the same size). The
  machine's update gates its preload on the program's md5 for the same reason. Proven in the rig: the win replay on
  Alien 4.1.2 and on Alien 4.0 (from its restore image) - "the game's score call from the mode's file", END at the
  native hash, "paid 500000 into the game's score: player 1 0 -> 500000", the game running on; and the 4.1.2 mode
  played on 4.0: "this game program is not the one the mode's score places were found in", no pay, END still at the
  native hash. Queen 2.1G and ABBA 1.41 / 1.45 keep their symbols (the door's own lookup); the signatures, run
  on them as a check, give exactly their symbol tables' four places too.

## Predator (FAST Neuron; emulator, hidden, muted; `PROOF_RIG=pb_emu tools/padvm/proof_pbio.sh`)

The same two programs as the other PB titles, so the same runtime (`padvm_pbio.so`) with a second board protocol,
`tools/padvm/pbio_fast.h` (the `.vmcfg`'s `proto fast`; `plugins/pb/video_modes.py` reads Predator from
`tools/pb_emu/pbtitles.py`): the FAST lines as Barrels of Fun's door reads them, the flippers' and the auto-launcher's
drivers (`block 16`) turned off with `TL:` and given back. Three things Predator does its own way, read off its
program (it keeps full symbols): its FAST code wraps the port in a FILE (`fdopen`) and reads lines with `fgets` in
an OS thread of its own (`fast_thread`), so the runtime wraps `fgets` on the board's ports; a FAST board sends a
line only when a switch changes (a ball resting in the shooter lane sends none), so the play is also ticked from
`pth_nap`, which every FreeWPC task sleeps through; and a play is paid from there too, inside a game task on the main
thread, never from the board's thread. The rig (`tools/pb_emu/run_game.sh`) takes `PADVM_DIR`. Proven on Predator
1.0.1: a game started (four coins a credit), the play asked for with the ball in the shooter lane, the drivers off
(`8 9 A B 14 15` flippers, `10` the auto-launcher), `END steps=3141 hash=01442fa9ef7e2654 outcome=1 score=33000`,
the drivers back, "paid 500000 into the game's score: player 1 0 -> 500000", the game running on; the mode drawn
over Predator's 1920x1080 screen (`after_pb_predator_game.png`). Alien 4.1.2 and Labyrinth replayed after the change:
the same hashes, Alien paid.

## Proof on Alien (emulator, hidden, muted; `tools/padvm/proof_pbio.sh`)

Night Harbour built by `plugins/pb/video_modes.py` for Alien 4.1.2 (`pbap412.upd` over the 4.0 restore ISO), on rig
slot 4; the same two recordings, the same chosen steps, the app's player's frames from the same pack.

| | Alien 4.1.2 (Pinball Brothers) |
|---|---|
| win replay END | 3141 steps, 01442fa9ef7e2654, won, 33000: the native's |
| loss replay END | 5723 steps, 242b9c6419f06780, lost, 4000: the native's |
| frames vs the app's player (the main LCD, 680x384) | win 0.55 to 1.49 of 255 at 5 steps; loss 0.82 to 1.53 at 6 steps |
| live play in a game, started the player's way | both flipper buttons held 1.6 s with the ball in the lane: "begins (both flippers held, the ball in the shooter lane)" |
| the buttons | every left, right and launch tap reached the engine; 30 presses kept from the rules |
| the coils | the board's master switch off for the play (its state: disabled), the game's own 1 back at the end |
| the ball | in the shooter lane all through the play and after it; the launch button launched it once the play was over |
| a tilt | ended the play, everything given back; the game ran on |
| paying (Alien 4.1.1, its symbols) | the win replay in a game: "paid 500000 into the game's score: player 1 0 -> 500000" (the mode's floor), and the game's own score panel showed PLAYER 1 500,000 |
| drawing | its own thread, 14 to 28 ms a 1366x768 frame on the emulator's software renderer; vidprog copies it |

## Dutch Pinball, The Big Lebowski: the runtime

The game is a frozen Python 2.7 program (PyInstaller) on Dutch Pinball's own `dp` framework, pygame on SDL 1.2: it reads
no PYTHONPATH and no sitecustomize. So the runtime is Python, run inside the game's own interpreter:

- **The door.** `tools/padvm/padvm_py.so` (5 KB, built by `build.py`) is preloaded into the game; the first time a
  process's main thread sleeps with its interpreter up (select: every pass of the game's loops) it takes the
  interpreter's lock and runs `$PADVM_DIR/padvm_proc.py` there, once a process (a forked child runs it for itself).
  Running it from inside SDL_Flip crashed the screen's process (pygame re-entered mid-flip): the sleep is the safe
  moment.
- **Two processes.** dp is `multiprocessed`: the screen is drawn by a forked child. `tools/padvm/padvm_proc.py`
  installs itself in each and the two share the play through a mapped file, as Pinball Brothers' do.
- **The rules' process: buttons, flippers, ball, start and end, score.** A dp Mode of ours at priority 100000, above
  every mode of the game's, with switch handlers on the play's buttons (flipperLwL, flipperLwR, launchButton, and
  flipperUpR) that answer SWITCH_STOP while a play runs. A game's start clears the mode queue, so the rules' tick
  puts the mode back. The flippers go off with the game's own `enable_flippers(False)` and come back as they were;
  the launch coil (`autoFire`) fires nothing while it plays, so the ball waits in the shooter lane, which also stops
  the game's ball search (`ballsearch_stop_switches`). A play starts on both flipper buttons held 1 s with the ball
  in the lane and a ball in progress (the game keeps the flippers off until the ball is launched), or on
  `<slug>.start`; it ends on the engine's end, `tilt` or `slamTilt`, or the
  ball leaving the lane. A play the engine ended itself, in a game, is paid into the current player's score.
- **The screen's process: the engine and the picture.** libpadvm (the same engine and software backend as every
  runtime's, loaded through ctypes) steps as wall time passes at each `pygame.display.flip` / `update`, the buttons
  read from the shared levels, and its newest frame (straight alpha) is blitted over the game's 1366x512 picture, the
  stage fitted at one scale (907x512), centred.

## Proof on The Big Lebowski (emulator, hidden, muted; `tools/padvm/proof_dp.sh`)

Night Harbour built by `plugins/dp/video_modes.py` for The Big Lebowski 1.15 (the machine's disk image with
`TBL-v1.15.zip` over it), on rig slot 2, the game on its own fake board (this rig has no ball model: the shooter lane's
switch is pressed as the ball would). The same two recordings, the same chosen steps.

| | The Big Lebowski 1.15 (Dutch Pinball) |
|---|---|
| win replay END | 3141 steps, 01442fa9ef7e2654, won, 33000: the native's (and again on the final runtime) |
| loss replay END | 5723 steps, 242b9c6419f06780, lost, 4000: the native's |
| frames vs the app's player (the stage cut from the 1366x512 screen, 680x384) | win 1.64 to 2.63 of 255 at 5 steps; loss 1.96 to 2.60 at 6 steps (the stage is drawn at 907x512 here, then compared up-scaled) |
| started the player's way | both flipper buttons held 1.6 s with the ball in the lane and a ball in progress: "begins (both flippers held, the ball in the shooter lane)" |
| the buttons | the taps reached the engine; 4 presses kept from the game's modes (SWITCH_STOP) |
| the flippers, the launch coil | `enable_flippers(False)` and `autoFire` held off for the play; the flippers back as they were |
| a tilt | ended the play, everything given back; the game ran on |
| paying | a play the engine ended in a game: "paid 500000 into the game's score: Player 1 0 -> 500000", and the game's own screen showed 500,000 |
| drawing | its own thread in the screen's process, about 6 ms a 1366x512 frame; pygame blits it |

## American Pinball: the runtime

AP's games are Python 2.7 SkeletonGame (PyProcGameHD) programs, the game and its procgame in the `.pkg`. The runtime is
The Big Lebowski's Python file (`tools/padvm/padvm_proc.py`), which also speaks procgame, run in the game's own
interpreter by the same door (`padvm_py.so`); on AP it is one process, the rules and the screen together:

- **Rules: on GameController.tick.** A procgame Mode at priority 100000 whose handlers on the play's buttons answer
  SwitchStop while a play runs (put back when a game clears the queue). Each field of the `.vmcfg` names the games'
  alternatives (`flipperLwL|leftFlipper|flipperL`, `ActionButton|...|startButton`, `shooter|shooterLane|...`) and
  the runtime takes the first the running game has, so one folder fits every title; Houdini, a manual plunger with
  no Action button, plays with Start as Action. The flippers off with the game's `enable_flippers(False)`, the launch
  coil (`autoFire`) held off, ends on the engine, `tilt` / `slamTilt` or the ball leaving the lane, a finished play
  paid into `current_player().score`.
- **Screen: on the HD display manager's flip.** SkeletonGame's `sdl2_DisplayManager.flip()` presents its renderer;
  just before, libpadvm's newest frame (through ctypes) goes into a streaming texture of ours and is copied over the
  main window's picture, the renderer's target, scale, viewport and clip put back after. Houdini's second display
  (its own window) is the game's.
- **Not yet: Hot Wheels, Galactic Tank Force** (and Barry-O's BBQ). They draw through `apiav`, AP's native A/V
  program, not the game's renderer: the rules part works there as on Houdini, but the picture needs a native screen
  part inside `apiav` (as Pinball Brothers' vidprog has).

## Proof on Houdini (emulator, hidden, muted; `tools/padvm/proof_ap.sh`)

Night Harbour built by `plugins/ap/video_modes.py`, Houdini 21.10.25 on rig slot 1 (the rig serves the ball to the
shooter lane as SkeletonGame's trough does). The same two recordings, the same chosen steps.

| | Houdini 21.10.25 (American Pinball) |
|---|---|
| win replay END | 3141 steps, 01442fa9ef7e2654, won, 33000: the native's |
| loss replay END | 5723 steps, 242b9c6419f06780, lost, 4000: the native's |
| frames vs the app's player (the 1366x768 main screen, 680x384) | win 0.55 to 1.49 of 255 at 5 steps; loss 0.82 to 1.53 at 6 steps |
| started the player's way | both flipper buttons held 1.6 s with the ball in the lane, in a game: "begins (both flippers held, the ball in the shooter lane)" |
| the buttons | the taps reached the engine; 3 presses kept from the game's modes (SwitchStop) |
| a tilt | ended the play, the flippers back; the game ran on |
| paying | each replay, played in a game, paid its 500,000 (the floor): "Magician 1 0 -> 500000", shown on the game's own score panel |
| drawing | its own thread, about 11 ms a 1366x768 frame; SDL copies it |

## Spike 1: the runtime

`tools/padvm/s1/padvm_s1.c` with the engine and PAD-1676's dots renderer (`vm_dots.c`, brought onto this branch as
PAD-1676 has it, with the engine's word runs, its WebAssembly rebuild, schema and plan), compiled for ARMv5TE with zig,
linked against the game program's own symbols and grown into it by `tools/padvm/s1grow.py`
(`plugins/stern/spike1_video_modes.py` builds it, and its `write_card` puts it on a card). The video mode is compiled
in: its pack, its pictures at 1/8 for the dots, its bands, what it pays, and the title's switches from its switch map
(all 7 curated titles wire: the flipper buttons, Start as Action, the upper flipper buttons kept too, the shooter lane,
tilt and slam). The game's own functions it goes through, by their C++ names:

- **The screen:** `display_pack_buffer_4_planes`, the display thread packing a frame into the 4 bit-planes
  `/dev/spi0` takes, reached through the display device table's pointer (s1grow retargets pointer words as well as
  BL / B calls). `sys_display_show_buffers_pdi` misses the game's animations. While a play runs the packer is handed
  the play's 16-shade dots instead of the game's frame; the game's buffers are never touched.
- **The buttons:** `sys_node_board_device_switch_update_inputs`, each node board's 8 switch bytes (active low): the
  levels and presses read, the play's buttons handed on open while it runs.
- **In a game:** the game's own `sys_game_do_game_start_processing` / `sys_game_do_endgame_processing`; the game's
  end ends a play.
- **The ball:** GOT LE launches the served ball itself (`auto_plunger_event_handler`). Both flipper buttons down as
  the ball comes to rest in the shooter lane ask for the play, and the plunger's event is kept back while it runs and
  handed back to the game at its end. (A title whose player plunges takes the plain start: both flippers held 1 s
  with the ball in the lane.)
- **Flippers and score:** `sys_flippers_off_pdi` / `on_pdi`; a play the engine ends itself, in a game, pays through
  `sys_score_add_player_up_score`.
- **On a card:** `write_card` grows the card's `<TITLE>/game` to the grown program (`core/ext4_grow`) and rewrites
  its `.sidx` record, digests and both size fields.

## Proof on Game of Thrones LE 1.37 (emulator, hidden, muted; `tools/padvm/proof_s1.sh`, `scripts/proof_pad1677_s1.py`)

| | GOT LE 1.37 (Spike 1) |
|---|---|
| win replay END | 3141 steps, 01442fa9ef7e2654, won, 33000: the native's |
| loss replay END | 5723 steps, 242b9c6419f06780, lost, 4000: the native's |
| dots at the 11 held steps | the runtime's dots hash is the native runner's (`vmrun --dots ... --mono` with the document's bands) at each; the DMD frame the game sent (the `/dev/spi0` capture) differs from the native dots in 0 of 4096 dots at each |
| started the player's way, in a game | both flipper buttons down as the ball was served: "the ball is in the shooter lane (flipper buttons LR, in a game 1)", "the game's auto-plunger kept back for the play", "begins" |
| the won replay, started that way | END the native's; "paid 500000 into the game's score"; the plunger's event handed back, the flippers back, the game on to its own house choice |
| live buttons, a tilt | 37 button changes reached the engine and were kept from the game; the tilt ended the play, everything given back; the game ran on |
| the card | `write_card` on a copy of GOT's card: GOT_LE/game grown to 6,592,424 bytes, its `.sidx` record's HMAC, MD5 and both sizes read back as the grown program's; the rig, booted from that card, runs the grown program ("ready in the game program", its segment at 0x500000) |

Found on the way: the rig's ball keeper "plunges" by itself 2.5 s after a serve (the player it stands in for);
`S1_LAUNCH_AFTER=0` now leaves the ball in the lane for `s1ball.py plunge` or the game's own plunger.

## Budgets

The machines here draw in software (`vm_host.c`) and upload one frame a display refresh; their columns are
placeholders until each is measured, as the plan's section 5 says of the others. `budgets.OTHER_PLAN_COLUMN` names
each column and `tests/test_pad1677_other_makers.py` keeps this table and `budgets.py` in step.

| Budget | Barrels of Fun | Pinball Brothers | Dutch Pinball | American Pinball |
|---|---| --- | --- | --- |
| Pictures in memory (packed atlases, after premultiply) | 96 MB | 96 MB | 96 MB | 96 MB |
| Texel format in memory | RGBA8, 4 bytes | RGBA8, 4 bytes | RGBA8, 4 bytes | RGBA8, 4 bytes |
| Atlases on the card | raw (`.a<N>.rgba`, read as they are) | raw (`.a<N>.rgba`, read as they are) | raw (`.a<N>.rgba`, read as they are) | raw (`.a<N>.rgba`, read as they are) |
| Largest atlas | 4096 x 4096 | 4096 x 4096 | 4096 x 4096 | 4096 x 4096 |
| Things alive at once | 400 | 400 | 400 | 400 |
| Quads drawn a frame (things + glyphs + particles) | 2000 | 2000 | 2000 | 2000 |
| Draw calls a frame (one per atlas and blend run) | n/a | n/a | n/a | n/a |
| Card space for one video mode (pictures, sounds, clips) | 256 MB | 256 MB | 256 MB | 256 MB |
| Drawing's part of a frame | its own thread: about 18 ms a 1280x720 frame on the emulator's software GL (llvmpipe), the game's thread only uploads it | its own thread, the screen program only copies it (to measure) | its own thread in the screen's process; pygame blits it (about 6 ms a 1366x512 frame in the emulator) | its own thread; the frame drawn on the HD display's renderer before it presents (about 11 ms a 1366x768 frame in the emulator) |

## The rest, done

Every title in the ticket now plays a video mode in a real game in the emulator, ends on the native hash
(`END steps=3141 hash=01442fa9ef7e2654`) and pays into the player's score.

- **Spike 1, all seven.** `spike1_video_modes.variant` reads each program: KISS LE and Ghostbusters LE as Game of
  Thrones; Whoa Nellie, can crusher and Primus are the older framework - a 32-bit
  `sys_score_add_player_up_score(unsigned long)` and no `auto_plunger_event_handler` (their single ball waits in the
  lane); WWE LE has no 4-plane packer (inlined into `sys_display_show_buffers_pdi`), so the runtime hooks that and
  packs the dots into `g_display_packed` itself, in the layout `s1dmd.py` decodes; Ghostbusters LE's program ends
  past 0x500000, so the blob goes on the next megabyte (`s1grow.base_for`). In the rig (`proof_s1.sh`): the title
  comes from `$S1_WORK/game -> cache/<TITLE>-<version>/game` (its curated switch map); `S1_COINS` / `S1_COIN_WAIT`
  give the keeper's coin pulses time to count before Start; `S1_PULSE_S` holds a press longer for the older titles,
  which run slowly in the emulator; `S1_L` / `S1_R` are the title's flipper switches (Ghostbusters LE: 8 25 / 8 24);
  `S1_ASK=1` asks for the play once the game runs (the older single-ball titles serve the ball before a game has
  begun). KISS LE, WWE LE and Ghostbusters LE started by both flipper buttons held as the ball came; Whoa Nellie,
  can crusher and Primus asked once their game ran. All six: "a game starts", END at the native hash, every held DMD
  frame equal to the native dots (0 dots differ), "paid 500000 into the game's score".
- **American Pinball's apiav titles** (Barry-O's BBQ Challenge, Hot Wheels, Galactic Tank Force). The game's Python
  draws nothing; `apiav` draws every screen. The game's Python keeps the rules (`padvm_proc.py`, `draw native` in
  the `.vmcfg`: `SharedNative`, the play in `padvm_pbio.c`'s `shared_t` layout, the buttons in slots 0 1 2), and the
  Pinball Brothers runtime is preloaded into `apiav` (role `apiav` / `apiav.pad`), runs the engine and draws on its
  main screen through `SDL_RenderPresent`. `write_pkg` keeps the real program as `apiav.pad` with a starting script
  in its place (falling back to `/game` if the OS runs a copy), puts the loader in every launcher the machine might
  start (the title folder's own and the top one, each pointing at the one `pad/vm`) and `padvm_pbio.so` beside the
  mode. Proven from each title's own package written back: BBQ (Python 3.12, `tools/ap_emu/apiav`: "Chef 1 0 ->
  500000"), Hot Wheels (Python 2, `tools/ap_emu`: "Driver 1 0 -> 500000"), Galactic Tank Force 26.07.27B (Python 3,
  `tools/ap_emu`: "Hunter 1 0 -> 500000"); shots `after_ap_bbq_game.png`, `after_ap_hotwheels_game.png`,
  `after_ap_tank_game.png`. The rigs learned `apiav.pad` (their watcher and prepare).
- **Pinball Brothers.** Alien 4.1.1, 4.1.2, 4.0 and Predator played and paid; Queen 2.1G and ABBA 1.41 / 1.45 keep their
  symbols, which the runtime reads as on Alien 4.1.1 (their rig images were pruned; the stripped-build signatures
  give exactly their symbol tables' places as a check).

## Delivery: the update carries the mode (done)

- **Barrels of Fun.** `mkbofmulti.py build --video-mode <the app's built folder>` puts it in `padselect/vm` beside
  `padvm_fast.so` (refused without a `.vmcfg` or the runtime). The profile hook exports `PADVM_DIR`,
  `PADVM_ONLY=GDCraze` and puts `padvm_fast.so` first in `LD_PRELOAD`, and writes Godot's own
  `/home/pinball/craze/override.cfg` (first line `; PAD video mode (PAD-1677)`, `rendering_method="gl_compatibility"`:
  proven to skip Vulkan and start on OpenGL); the guard takes our override away on any update that goes ahead.
  `tools/bof_emu/machine_sim.sh` on Labyrinth: every check passes, with its H checks (installed, preloaded first,
  only in the game, the override) and F (the override went with a normal update).
- **The Big Lebowski.** `mkdpmulti.py build --video-mode <folder>` puts it in `pad/vm` (kept on a menu rewrite);
  the launcher `padselect_dp.sh` preloads `padvm_py.so` with `PADVM_DIR` before `exec ./start`.
  `tools/dp_emu/machine_sim.sh` (stock 1.15 + a 1.15 build, through the machine's own USB update, Version Select,
  run.sh and the menu): PASS, and the runtime is up in the built image's two processes ("ready in the rules'
  process", "ready in the screen's process", the mode above the game's, the ball held in the shooter lane). The
  sim's stock 1.15 fallback stops with "Cannot open self" with or without the preload (the sim's, not ours).
- **Pinball Brothers.** `plugins/pb/video_modes.write_update(vm, title, pinprog, "pbpad_<slug>.upd")`: the machine's
  updater (`/etc/init.d/S12zupdate.sh`) unpacks every `pb*.upd` on the USB stick over `/` with no signature, so the
  update is small: `etc/pinball.conf` (the title's own `gamedir=` line, then the preload: both init scripts source
  it just before `./pinprog` / `./vidprog`) and `game/<dir>/pad/` (`padvm_pbio.so`, `pinprog.size`, `vm/`). The
  preload is exported only while pinprog is the size the mode was built for, so a later update of the maker's plays
  as it shipped. `tools/padvm/proof_pb_update.sh` in the machine's own OS (the Alien image with 4.1.1, as an overlay):
  its own updater installs it, pinprog starts the init script's way with the door preloaded and reaches attract with
  the play's shared file mapped; a changed pinprog starts with no preload: OK.
- **American Pinball.** `plugins/ap/video_modes.write_pkg(vm, <the title's own game-code .pkg>, out)`: the package
  back (AES-CBC around the zip of `/game/<dir>`, the same key) with the mode in `pad/vm` beside the launcher and a
  short loader at the launcher's top (after its docstring and any `from __future__`; replaced, never doubled, on a
  second write). The game runs on the machine's own Python, so no preload: once the game's own import of
  `procgame.game` has finished, the loader runs `pad/vm/padvm_proc.py` once, which puts the mode on procgame's tick and
  the HD display's flip; no folder = the game as it shipped. Proven (`tools/padvm/proof_ap.sh` with
  `PROOF_DELIVERED=1`): Houdini's own package written back with Night Harbour, booted in the rig with no
  `PADVM_DIR` and no preload: "ready in the game", the play started by both flipper buttons, `END steps=3141
  hash=01442fa9ef7e2654 outcome=1 score=33000` (the native win), paid 500000 into the player's score, the game
  running on.
- **Pinball Brothers' Predator.** Its update is the machine's `/opt/game` alone (no init script or conf in it, and
  no pb-os image here), so `write_fast_update` makes the next delta after the update the user brings
  (`pbpp_predator_game_1_0_1_1.upd` after `..._1_0_1.upd`): the game's own programs as `opt/game/pinprog.pad` and
  `vidprog.pad` (beside their media, which vidprog looks for beside itself), the runtime and `vm/` in
  `opt/game/pad/`, and in the programs' place `#!/bin/sh` wrappers that `exec` them with the runtime preloaded (the
  runtime takes `<prog>.pad` as its role). The maker's next update puts the real programs back. Proven in the rig
  (its prepare stacks the three updates as the machine lays them; it now patches the programs wherever they are and
  finds the wrapped game): booted with no `PADVM_DIR`, the play ran to `END ... hash=01442fa9ef7e2654`, "paid 500000
  into the game's score: player 1 0 -> 500000", the game running on.
- **Spike 1.** The card takes the grown game program (`plugins/stern/spike1_video_modes.write_card`, above).

**PAD-2119: the tab on every maker, and Spike 1's Write.** The Video Modes tab shows on Barrels of Fun, Dutch Pinball,
American Pinball, Pinball Brothers, CGC and Stern Spike 1 (`Capabilities.video_modes`, `pb_modes`; the window's
`video_modes_on`). Spike 1's Write (`Spike1WritePipeline`, phase *Video mode*) grows the project's first video mode by
name (`modes/<slug>/video_mode.json`, the folder the tab works in, as CGC's Write) into the copy's game program
(`spike1_video_modes.plan` before the copy, refusing a title with no switch map; `write_project_mode` after it). The
runtime builds with zig when it is installed, else with the executor's `arm-linux-gnueabihf-gcc` and GNU ld (what the
installer has: ziglang is not shipped). Proven on the gcc build from the app's own Write of each card, booted in the
emulator off that card: GOT LE, Whoa Nellie and WWE LE (results in the ticket).

**In the app.** The video mode editor's Pack card has *Make the machine's files…* for Barrels of Fun, Pinball
Brothers, Dutch Pinball and American Pinball (`core/video_mode/deliver.py`): the user brings the game's own file (its
update or game-code package), which also says the title; the mode is packed (refused over budget, as Pack for the
card is) and written under the mode's `build/<machine>/`: a `pbpad_<slug>.upd` for a USB stick, an AP package with
the mode in it, or the folder the Multi-boot tab's new *Video mode* row (Barrels of Fun and The Big Lebowski) puts in
the multi-boot update (`--video-mode`). The builders take the runtime from `tools/padvm` when the menu folder has
none. Shots: `before/after_vmodes_make_files.png`, `before/after_multiboot_bof_video_mode.png`.
