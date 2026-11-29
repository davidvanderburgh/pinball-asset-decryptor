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

## Buttons per title

| Title | Left | Right | Third (the prompts say) |
|---|---|---|---|
| Scooby-Doo | `left_flipper_button` | `right_flipper_button` | `action_button` (ACTION) |
| Beetlejuice | `left_flipper_button` | `right_flipper_button` | `action_button` (ACTION) |
| Evil Dead, Texas Chainsaw Massacre | `leftFlipper` | `rightFlipper` | `actionButton` (ACTION) |
| Halloween, Ultraman | `leftFlipper` | `rightFlipper` | `startButton` (START: no Action button) |

## The verdict per runtime and title

| Runtime | Title | Verdict |
|---|---|---|
| Unity | **Scooby-Doo 2025.12.01.09** | **plays**: proven in the emulator (below); New video mode offered |
| Unity | Beetlejuice, Evil Dead, Texas Chainsaw Massacre (Warden), Halloween, Ultraman (Pinotaur) | can take it: the runtime carries the play and the gate covers both boards; each framework's glue (flippers, switch levels, ball search) is next on this branch, then each is offered |
| P-ROC | Rick and Morty | can take it (Python 2.7's ctypes loads the library; its HD display is SkeletonGame's SDL2): next on this branch |
| P-ROC | Alice Cooper's Nightmare Castle | **cannot**: its screen is a separate Unity player the game sends commands to (`||{'cmd':...}` over TCP, `spooky_modes.md` ticket 5); nothing the game's program runs can put a frame on it |
| Godot | Looney Tunes (both builds) | to try: a GDExtension loaded by the autoload (`GDExtensionManager`), if Spooky's custom 4.1 build allows one; if it does not, it stops there (no second engine) |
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
4. In the app's test harness no maker is picked, and the editor's follow-the-maker step undid the title the Modes page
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
