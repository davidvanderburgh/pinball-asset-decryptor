# PAD-1675: video modes on Spooky games

Epic: video mode maker (plan and umbrella PAD-1654, `video_mode_maker.md`). Built on PAD-1660 (a video mode inside a
real Spike 2 game), PAD-1674 (the same on JJP: this branch takes its editor hand-over and its build's shape) and the
Spooky custom modes runtimes (`spooky_modes.md`, PAD-1387 to PAD-1623), which share JJP's `.mode` keys.

## The shape

Spooky's mode runtimes are C# on Unity (six titles), Python 2.7 on P-ROC (two), GDScript on Godot (one) and MIPS C on
pinHeck (three). The first three can each load a native library (DllImport, ctypes, a GDExtension); none has a GPU path
the plan's backend rules (section 4) can be met through without shaders of our own: a built Unity player compiles no
shader at run time, and the shaders every Unity build carries blend straight alpha with no textured additive. So the
engine and its drawing backend are **one native library, `libpadvm.so`** (`core/video_mode/engine/vm_host.c`,
`build.py host`): it steps `vm_engine.c` and draws each list in software, on a thread of its own, into a frame of
RGBA pixels the runtime uploads to a texture over its game. One drawing backend for every Spooky runtime that can
take one, written once in C beside the engine; nothing is ported to a second language.

- **The library**: x86-64 Linux against glibc 2.17 (every Spooky image loads it; it needs `libm`, `libpthread`, libc
  2.16), prebuilt with its source hash (`prebuilt/libpadvm.so.sha`, a test says when it is older than its C). The
  backend: list order, the clear (the bars too) when the list covers the game, premultiplied pictures (the build writes
  them raw, `<slug>.a<N>.rgba`), both blends, bilinear and clamped (nearest where an atlas asks), shake and flash, the
  stage fitted at one scale, centred; coverage at pixel centres and sampling at texel centres, as GL does, so a frame
  is the app's WebGL frame to within rounding. A runtime hands the drawing thread the newest list (`pvm_submit`, only
  when the engine has stepped) and takes the finished frame (`pvm_take`): the game never waits on our drawing.
- **The build** (`plugins/spooky/video_modes.py`): the document in the title's mode folder beside its `.mode`, as on
  JJP; `build` compiles it as the app's player compiles it for this title (its fonts baked, seed 1, the cabinet's own
  button words) and writes the pack, the `.vmcfg` (the seed, the three buttons by switch name, the pay, each sheet and
  its size, each sound and clip), the raw sheets, the sounds (48 kHz WAV) and the clips as VP8 webm (the only codec
  Unity's VideoPlayer plays on Linux). The check, Try it and Write build first; nothing is written while the inputs'
  digest is the same. `mkspkmodes.py` checks `video_mode` (named when not built, refused by name on a title whose
  runtime does not play one: the one table is `VIDEO_RUNTIMES`) and stages the files with `libpadvm.so` in `pad/`.
- **The Unity runtime** (`tools/spooky_emu/modes/unity`): `PadVideo.cs` plays a mode's `video_mode`; `padgate.c`, in
  the loader, holds the ball (below); each framework's glue gives it `FlippersOff/On`, `SwitchHeld` and `SearchPause`.
  Every title's `PadModes.dll` is rebuilt with it.
- **The app**: the Spooky Modes page's list has **New video mode** where the title's runtime plays one (else a line
  saying why not); a video mode's row has a Video pill and its own page (Open in the Video modes editor; its buttons,
  the ball, the screen, how it was built) with the form as Settings. The Video modes tab shows on a Spooky game and
  takes the title (`vmodes.use_spooky`): its place bar names the game, its three buttons and its screen; the packer's
  Spooky budgets; the cabinet's button words.

## A play on Unity

The mode starts on any of its start rules (New video mode starts it on the title's first VUK: Scooby-Doo's `left_vuk`).
The ball is held where it went in: **the coil gate** (`padgate.c`) wraps `write` (the preloaded loader) and Mono's
`write_serial` (the dllmap loader), and while a play runs it drops every board message that fires a coil, Warden's
(pulses 132 133 148 149 166, holds 129 186 187, 191, `set_pwm` with a power) and Pinotaur's (23, 18 on), keeping the
last one per coil. So the game's own eject of the holder, its ball search and its rumble never reach the board, with
no title's eject logic to know. The flippers go off through the game's own call, the game's ball search is told to
wait where the glue can (Scooby-Doo's `Base_mode.disable_ball_search`), the game's music is muted. The engine steps
60 times a second of wall time in the runtime's frame (at most 4 a frame; a stall is not owed), reading the flipper
buttons and the third button as held levels (`Switches.active` on Scooby-Doo). Sound cues play through the voice
channel's and the music's mixer groups; a clip plays full screen through VideoPlayer and its end moves the engine on
(no file: 2 s). Won or lost it pays through the game's own scoring (its score x the pay scale, at least its floor) and
the mode ends; every end from outside (the ball's end, a tilt, the game's end) does the same clean-up: the gate off,
**the ball kicked out by the coil the game asked most for while it held** (its kept message sent once), the flippers
back (not after a tilt), the music back, the overlay gone, the library's pictures freed. Its last line is vmrun's END.

## A play on P-ROC (Rick and Morty)

`tools/spooky_emu/modes/proc/padvideo_proc.py`, beside the P-ROC runtime in the update's `pad/` package (Python 2.7,
read by Python 3 for the tests). The machine's OS gives it ctypes, pySDL2 and numpy. libpadvm loads with ctypes; each
finished frame goes into one SDL streaming texture (`SDL_UpdateTexture`, the display's own size: SkeletonGame's
`ScaledLayer` scales a frame once and caches it, so it cannot show a moving picture) that is the `pySurface` of a
SkeletonGame `Frame` on the runtime's mode layer (priority 9500, over every game mode). **The hold** is SkeletonGame's:
while a play runs, the coil drivers' `pulse`, `patter`, `schedule` and `enable` are held back at their class (the last
call per driver kept; `disable` still goes; a driver that only lights something, a name with light, flash, lamp, LED,
GI or spot in it, is never held back), and at the end the ball is kicked out by **the driver named after the holder
that started the play** (`scoop` -> `scoopEject`), else the one asked most. The flippers go off through
`game.enable_flippers(False)`, the ball search through `game.ball_search`. While a play runs the runtime takes its three
buttons' switch events for itself (SwitchStop): Start would otherwise add a player and a flipper button change the
game's lanes. Sounds go through the game's sound controller (the beds as its music), a clip through SkeletonGame's
`MovieLayer` (H.264 mp4: the build writes each runtime's codec), pays through `game.score`.

## The glue per Unity framework (what the play asks of the game)

| Framework | Flippers off / back | A switch's level | Ball search held |
|---|---|---|---|
| Scooby-Doo | `Warden.disable_flippers()`; back as `Warden.flipper_state` was (all, or the lower pair) | `Switches.active[n]` | `Base_mode.disable_ball_search` (private: reflection), as it was |
| Beetlejuice | `Warden.disable_flippers()`; back only if `Warden.flippers_are_enabled` was; kept off while the game turns them on (its watchdog answer) | `Switches.get_switch_by_number(n).isActive` | a request of ours in the game's own `Game.DisableBallSearchRequests` |
| Evil Dead | `autoactions.disable_flippers()`; back with `enable_flippers()`, and the lower playfield's when it was on | `switches.getState(n)` | our Mode in the ball search's suppressor list (`addSearchSuppressor`), as the game's own video mode does |
| Halloween, Ultraman | the controller's `disable_flippers()` / `enable_flippers()` (one call for all four) | `SwitchConfig.getState(n, Pinotar.keystates[n])` | `ballsearch.disableSearch()`, back with `reset_search()` |
| Texas Chainsaw | `flippermode.disable_flippers()` / `enable_flippers()` | `getSwitchState((byte)n)` | `ballsearch.searchEnabled`, as it was |

Where the framework lets a mode stop a switch (Halloween, Ultraman, Texas Chainsaw), a play's three buttons go to it only:
Start, the third button on Halloween and Ultraman, would otherwise add a player.

**The kick** at a play's end is the coil named after the holder that started it (Scooby-Doo `left_vuk`, Looney Tunes
`VUK`), else the coil the game asked for most in the hold's first five seconds (a holder retries its eject then; a
flasher or the ball search later), else the only coil of the holder's kind (Ultraman's `rightscoop` switch is ejected by
its `middle_scoop` coil, as its house mode does).

## A play on Godot (Looney Tunes)

`tools/spooky_emu/modes/godot/pad_video.gd`, beside the Godot runtime. The engine is `padvm_gd.so` (`padgd.c`: libpadvm
as a GDExtension registering the class PadVM against Godot 4.1's C interface, written out in the file as far as it is
used), loaded at run time with `GDExtensionManager.load_extension(padvm.gdextension)` and made with
`ClassDB.instantiate`, its methods called by name. **The hold is the Warden's own queue**: Looney's Warden collects every
board message in `outbound_message_queue` and sends them in its `_process`; the play's node runs before every other node
(`process_priority`) and takes the coil-firing ones out first (the Warden opcodes as on the Unity Warden titles). The
flippers go off through `Flippers.disable()`, the buttons are `Warden.switch_states`, the frames an `ImageTexture` on a
CanvasLayer (layer 200) over the game, clips Theora `.ogv` through `VideoStreamPlayer`.

## Buttons per title

| Title | Left | Right | Third (the prompts say) |
|---|---|---|---|
| Scooby-Doo | `left_flipper_button` | `right_flipper_button` | `action_button` (ACTION) |
| Beetlejuice | `left_flipper_button` | `right_flipper_button` | `action_button` (ACTION) |
| Evil Dead, Texas Chainsaw Massacre | `leftFlipper` | `rightFlipper` | `actionButton` (ACTION) |
| Halloween, Ultraman | `leftFlipper` | `rightFlipper` | `startButton` (START: no Action button) |
| Rick and Morty | `flipperLwL` | `flipperLwR` | `startButton` (START: no Action button) |
| Looney Tunes | `flipper_button_ll` | `flipper_button_lr` | `action` (ACTION) |

## The verdict per runtime and title

| Runtime | Title | Verdict |
|---|---|---|
| Unity | **Scooby-Doo 2025.12.01.09** | **plays**: proven in the emulator (below); New video mode offered |
| Unity | **Beetlejuice 2026.09.15.11, Evil Dead 2026.07.15, Texas Chainsaw Massacre 1.00 (Warden), Halloween 1.18.1, Ultraman 1.18 (Pinotaur)** | **plays**: each proven in the emulator (below); New video mode offered |
| P-ROC | **Rick and Morty 2022.09.02** | **plays**: proven in the emulator (below); New video mode offered |
| P-ROC | Alice Cooper's Nightmare Castle | **cannot**: its screen is a separate Unity player the game sends commands to (`||{'cmd':...}` over TCP, `spooky_modes.md` ticket 5); nothing the game's program runs can put a frame on it |
| Godot | **Looney Tunes 2025.10.08** (and 2025.03.01, the same runtime) | **plays**: proven on 2025.10.08 in the emulator (below), libpadvm loaded as a GDExtension; New video mode offered on both builds |
| pinHeck | Jetsons, Domino's, Rob Zombie's Spookshow | **cannot**: the screen is a 128x32 dot-matrix display run by a Propeller chip of its own, which takes 16-byte commands from the game's PIC (a card video by name, a line of text, a score); nothing can be drawn on it from the PIC |

The Modes page offers New video mode for exactly the titles marked plays (`mkspkmodes.VIDEO_RUNTIMES`); the others say
why on the page and in the check.

## Findings on the way

1. **A replay hold must not wait on deleting a file.** The proof's driver writes the go file as root; the game could
   not delete it, so every hold after the first let go at once (the frames were late, 6 to 15 of 255 off). A hold now
   lets go on a go file naming its own step.
2. **A held play redrew the same list every frame** (2681 frames a minute at 16 ms each): the runtime now hands the
   drawing thread a list only when the engine has stepped.
3. **The rig's lease lapses during a long run** (a Spike 2 batch took the slot): the driver renews it every 30 s and
   stops nothing on a slot that is no longer its own.
4. **SkeletonGame keeps its lights among its coils**: the first Rick and Morty loss "kicked" a speaker light (the
   driver the game asked for most while the ball was held) and left the ball in the scoop. Lights are never held back
   now, and the kick is the holder's own coil.
5. A play's settings were kept under the mode's `video` key, which the P-ROC runtime already reads as a mode's own
   video file: it tried to play them as a clip. They have a key of their own.
6. **Looney Tunes' Godot takes a native extension at run time**: its binary carries `GDExtensionManager.load_extension`
   and 4.1's interface functions, so the engine goes in as a GDExtension (the header could not be fetched by this ticket's
   run: the interface is written out in `padgd.c`, and the rig proves it).
7. **A holder's eject is not always asked for while the ball sits**: Ultraman's game asked for no coil during the play,
   and Looney Tunes asked for its drop target, vault and crate coils, never its VUK's; the count-based kick fired the
   drop target. The kick is now the holder's own coil by name first.
8. **A sensor beside a holder is not a holder**: New video mode put Texas Chainsaw's start on `VUK_good` (a ball made it
   up the VUK); it now skips such names (`NOT_HOLDERS`) and starts on `back_right_VUK`.
9. In the app's test harness no maker is picked, and the editor's follow-the-maker step undid the title the Modes page
   had just handed it; it now keeps it.

## Proof (emulator, Scooby-Doo 2025.12.01.09, hidden, muted, real speed)

`scripts/pad1675_runs.py` builds Night Harbour (the plan's worked example, original placeholder art, sounds and clips)
for Scooby-Doo as the Modes page builds it, records two plays on the native engine from that pack (the bot to a win,
nothing pressed to a loss) and stages the Try it folders. The rig (`C:/tmp/PAD-1675/rig/run.sh`): the stock update with
the Try it folder as the game's `pad/`, a game started and plunged, the ball put in the left VUK (its switch held
closed), each recording replayed through the runtime and held at chosen steps for a screen grab.
`scripts/proof_pad1675_rig.py app` has the app's player, opened on Scooby-Doo, replay the same recordings and cut them
at the same steps; `pairs` puts the machine's stage (cut out of the 1920x1080 screen where the runtime fitted it) beside
the app's.

| Scooby-Doo 2025.12.01.09 | |
|---|---|
| the stage on the screen | 1920x1080: x1.4062, 4 px bars left and right (a 1365x768 frame scaled by the GPU) |
| win END | 3141 steps, 01442fa9ef7e2654, won, 33000: the native's and the app's |
| loss END | 5723 steps, 242b9c6419f06780, lost, 4000: the native's and the app's (each clip ended 120 steps in) |
| frames vs the app's player | win: 1.38, 1.50, 1.15, 1.14, 0.58 of 255 at steps 450, 1187, 2507, 2554, 2904; loss: 1.38, 1.53, 0.87, 0.93, 0.87, 0.93 at steps 450, 1560, 3300, 3643, 4616, 4959 |
| the ball | held in `left_vuk`: in the win the game asked 53 times to fire coil 24 (the VUK's eject) and once coil 16, in the loss 75 times coil 24, twice coil 27 and once coil 16, all held back; coil 24 fired once at the end of each, the ball out |
| pays, through the game's scoring | its start 250,000 + its floor 500,000 (won 33,000 x 1, lost 4,000 x 1, both under the floor): mode total 750,000 each |
| flippers | off through `Warden.disable_flippers()`, back after |
| live play on the cabinet's buttons | the rig pressed the left flipper, Action and the right flipper every 7 s: 20 changes reached the engine as held levels (`L--`, `L-A`, `LRA`, `-RA`...), the intro clip played full screen through VideoPlayer (VP8) and its end moved the engine on, and the play ended lost by itself at step 1713 with the ball held (35 ejects held back) and kicked out; the flippers back |
| drawing | 12.6 to 15.1 ms a frame (14.6 in the loss) on average on the drawing thread (the rig's CPU, software GL beside it), the game's own frames going on |

### Rick and Morty 2022.09.02 (P-ROC, hidden, muted, real speed)

The same recordings (Night Harbour's draw lists are the same on every title: its own prompts never name the third
button), the stock `rm-gamecode-20220902.pkg` with the Try it folder as the game's `pad/`, a game started, the ball
put in the scoop (its switch held closed), replayed and held for screen grabs (`C:/tmp/PAD-1675/rig/run_rm.sh`).

| Rick and Morty 2022.09.02 | |
|---|---|
| the stage on the screen | 1280x720: x0.9375 at 0,0 (the display's own size, drawn there by libpadvm) |
| win END | 3141 steps, 01442fa9ef7e2654, won, 33000: the native's and the app's |
| frames vs the app's player | win: 1.46, 1.58, 1.20, 1.20, 0.61 of 255 at steps 450, 1187, 2507, 2554, 2904 |
| the ball | held in the scoop: the game's `scoopEject` held back, fired at the end |
| pays | its start 250,000 + its floor 500,000 through `game.score`: mode total 750,000 |
| drawing | 13.1 ms a frame on average on the drawing thread |
| the total at the end (PAD-1849, rig shot PAD-1860) | the won play's last frame held 3000 ms with TOTAL 750,000 in libpadvm's band (start 250,000 + floor 500,000), then `scoopEject` fired, the flippers back and the game's own screen with the score up by 750,000; one play, no traceback (`modes/proc/vmtotal_rig.sh`) |
| loss END | 5723 steps, 242b9c6419f06780, lost, 4000: the native's and the app's; frames 1.46, 1.6, 0.96, 1.0, 0.96, 1.0 of 255 at steps 450, 1560, 3300, 3643, 4616, 4959 |
| live play on the cabinet's buttons | the rig pressed the lower flippers and Start every 7 s: 45 changes reached the engine as held levels, no player was added (Start was the play's), the intro clip and the lost clip played full screen through the movie layer, and the play ended lost by itself with `scoopEject` held back and fired at the end; the flippers back |

### Every other Unity title, and Looney Tunes (Godot): hidden, muted, real speed

The same recordings (the draw lists are the same on every title), each stock update with the Try it folder, a game
started, the ball put in the title's holder (its switch held closed), the winning recording replayed and held for screen
grabs (`C:/tmp/PAD-1675/rig/run.sh`, the update, the holder and the third button as arguments).

| Title (holder) | win END | frames vs the app (steps 450, 1187, 2507, 2554, 2904) | the ball |
|---|---|---|---|
| Beetlejuice 2026.09.15.11 (`juno_scoop`) | 3141, 01442fa9ef7e2654, won, 33000 | 1.38, 1.50, 1.15, 1.14, 0.58 | coil 29 asked 166 times, held back; fired at the end |
| Evil Dead 2026.07.15 (`cabin_vuk`) | the same | the same | coil 29 asked 1473 times, held back; fired at the end |
| Texas Chainsaw 1.00 (`back_right_VUK`) | the same | the same | held |
| Halloween 1.18.1 (`rightscoop`) | the same | the same | held (the game asked for no coil) |
| Ultraman 1.18 (`rightscoop`) | the same | the same | the game asked for no coil; `middle_scoop` pulsed at the end |
| Scooby-Doo 2025.12.01.09, again on the final runtime (`left_vuk`) | the same | the same | coil 24 asked 53 times, held back; `left_vuk` pulsed at the end |
| Looney Tunes 2025.10.08 (`vuk`, Godot) | the same | 1.42, 1.52, 1.06, 1.06, 0.68 | it asked for its drop target, vault and crate coils (held back), never the VUK's; `VUK` (coil 19) pulsed at the end |

Live on Halloween (Start its third button): 21 changes of the three buttons reached the engine as held levels, the intro
clip played full screen and its end moved the engine on, Start added no player, the play ended by itself. Live on Looney Tunes: 64 changes reached the engine, the intro clip (Theora) played full
screen and its end moved the engine on, the play ended lost by itself.
Drawing on the drawing thread: 11 to 16 ms a frame on average (the rig's CPU, software GL beside it).
