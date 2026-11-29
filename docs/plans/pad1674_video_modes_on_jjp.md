# PAD-1674: video modes on JJP games

Epic: video mode maker (plan and umbrella PAD-1654, `video_mode_maker.md`). Built on PAD-1660 (a video mode inside a real
Spike 2 game) and the JJP custom modes runtime (`tools/jjp_emu/jjpmodes.c`, MODES.md). The SDK's own account is
MODES.md "Video modes (PAD-1674)"; this is the plan, the findings, the proof and the verdict per title.

## The shape

The engine goes in `jjpmodes.so`, and a video mode is a mode of the folder's like any other: its `.mode` says what starts
it and `video_mode = <slug>`; the document is the Stern one (`<title folder>/<slug>/video_mode.json`), made in the same
editor.

- **The runtime** (`tools/jjp_emu/jjp_vmode.c`, included by `jjpmodes.c`; `buildmods.sh` compiles
  `pinball_decryptor/core/video_mode/engine/vm_engine.c` beside it and links both against the image's glibc). At boot it
  reads each video mode's `.vmcfg` and `.vmpack` (the engine checks the pack then: a broken one never starts), finds the
  game's ball devices, gates their kicks, wraps the third button's switch, and on the first frame reads every picture
  into memory on a thread of its own. A play: the mode starts (any start rule, one of ours at a time); the ball is held,
  the flippers go dead, the ball search waits, the clock is held, the game's music hands over; the engine steps 60 times
  a second in the mode's own run proc on the game's proc thread; the newest list is drawn in the `al_flip_display`
  hook; won or lost, it pays through the game's scoring and the mode ends with why `won` / `lost`; every end from
  outside (a tilt, the ball's end, the game's end) does the same clean-up.
- **The app** (`plugins/jjp/video_modes.py`): `new_video_mode` (the document, one ready-made phase when a kind is
  picked, and the `.mode`, started at the title's first VUK, scoop or saucer switch, `game_modes = hold`), `build`
  (the pack compiled as the app's player compiles it for this title, the pictures as the player draws them, the sounds
  as PAD-1667's machine files, the clips; skipped while the inputs' digest is the same), `refresh` (run by every check:
  the tab's, Try it's, Build's and the stick's), `place` (what the editor says about the title). The checker
  (`mkjjpmodes.py`) knows the two keys and names a built file that is missing; `folder_files` carries `.vmpack` and
  `.vmcfg` with the pictures, sounds and clips, never the document.
- **The editor** is the Video modes tab on the title (`vmodes.use_jjp`): its folder the title's mode folder, the JJP
  machine's budgets, the compile given the cabinet's button words; a place bar names the game, its three buttons and the
  screens the stage is fitted to. It follows the maker: on a JJP card it opens that card's title. The JJP Modes page:
  New mode has a fourth way, Video mode; a video mode's row has its own page (Open in the Video modes editor) and the
  form as Settings.
- **The mode's code** (API 3): `jm_video_outcome`, `jm_video_score`, `jm_video_paid`, `jm_video_playing`: a mode reads
  how its play went in `end()`.

## Buttons, and the screen per title

**Buttons.** The flipper buttons as the game reads them, `jjpe_is_left/right_flipper_pressed()` (levels, and still read
with the flippers off). The third button is the cabinet's: `dswitch_action_button` on Guns N' Roses (and its LE),
Elton John, Godfather, Pirates and The Hobbit; on Wonka, Toy Story 4, Dialed In and The Wizard of Oz there is no Action
or launch button (a plunger, and an autolaunch coil for the game's own use), so it is **Start** (`dswitch_start`). The
play takes the switch's dispatch (the game never sees the press: no launch, no player added) and reads its level
through the game's own `jjpe_is_start_button_pressed()` where the title has it; else (every Action title: Guns N'
Roses has no such read for Action) the switch is made to report its releases too while the play is on, and the level is
its presses and releases. **The prompts say so**: the compile swaps the engine's fixed words for a Start
cabinet (`compiler.START_BUTTON_WORDS`: `MASH START!`, `HOLD START`, `START  FIRE`, an S on the button's disc), in the
app's player as on the machine, and the player's pad says Start (its own play-again button becomes Again).

**The screen.** A JJP title's screen is the cabinet's monitor: the image's `setdisplayconf` gives the main display the
best the monitor offers of 1920x1080, 1680x1050, 1366x768 and 1360x768 (Wonka 03.03's scripts; the legacy script also
names the titles with a second display: Wonka, The Hobbit, Pirates and Guns N' Roses have two, Dialed In three). The
runtime reads the display's size every frame (`al_get_display_width/height`) and fits the 1360x768 stage at one scale,
centred:

| Main screen | Scale | Bars |
|---|---|---|
| 1920x1080 | 1.4062 (1080/768) | 4 px left and right (16:9 is a hair wider than 1360:768) |
| 1680x1050 | 1.2353 | 51 px top and bottom |
| 1366x768 | 1.0 | 3 px left and right |
| 1360x768 | 1.0 | none |

(The plan said 1.4118 for 1920x1080, the width's ratio, which would have cut 8 px off the stage's top and bottom;
corrected there.) A JJP game draws in the display's own pixels, so nothing turns.

## Findings on the way

1. **A JJP VUK is not a BallHolder.** Wonka's `vuk_tv` is a `VUKEjectTV`, a `MultiballDevice` (the same family as its
   locks, its trough and its shooter lane's `Autoplunger`). The hold is a gate in the class's `kick(int)` vtable slot:
   found at boot by walking the game's exported objects (each class looked up once; Wonka: 7 places, 7 gates, from
   18,717 exports), each place named with its switch and coil read off the object. While a play holds a device the game
   asks it to kick about once a second (11 times in a 95 s play); every one is kept, its coil never fires (watched each
   tick), and the last is made when the play ends.
2. **A switch's dispatch comes on its close only, unless its flags say otherwise.** Start held for 1.5 s read as a
   2-step tap; the Switch object holds no level byte (a probe of every change while held found only a counter at +0x44).
   The game's own `jjpe_is_start_button_pressed()` is Start's level. Guns N' Roses exports no such read for Action, so:
   a dump of Wonka's Switch objects (104 bytes on every title) shows the dispatch flags at +0x20, bit 0 set on the
   switches the game needs released (the flipper buttons 0x13, a VUK 0x17) and clear on Start (0x12). Setting it for
   the play made Start report its releases: six dispatches, pressed / released, each the game's own read at that
   moment; a 2 s hold read as 121 steps, a tap as 18, a 1.5 s hold as 90. The flags go back when the play ends.
3. **The mode started again 24 ms after it ended** on the rig: the ball held in the VUK was still on its switch when the
   kept kick was made, and the game reported it again. A video mode now has a cooldown of at least 5 s, armed the
   moment its play ends (the frame hook that marks a mode's end runs later).
4. **The rig's ball feeder drained a held ball** (nothing touched the playfield for 20 s). `jjpdrive.py` has
   `ballin` / `ballout` (a ball resting in a VUK: its switch closed, the idle drain paused), and `mark` / `waitnew` so a
   wait never matches an earlier play's line.
5. `strtol` in the runtime pulled in glibc 2.38's `__isoc23_strtol`, which no JJP image has; the runtime parses its
   numbers itself.

## Proof (emulator, Wonka 03.03, hidden, muted, real speed)

`scripts/pad1674_runs.py` builds Night Harbour (the plan's worked example, original placeholder art, sounds and clips)
for Wonka as the Modes tab builds it, and records two plays on the native engine from that pack: the engine's bot
playing to a win, nothing pressed to a loss. The rig (`C:/tmp/PAD-1674/rig1/run.sh`, `jjpdrive.py` steps): the stock
Wonka ISO with the runtime and the mode folder preloaded, a game started, the ball put into the TV VUK (its start),
each recording replayed through the runtime and held at chosen steps for the frame grab. `scripts/proof_pad1674_rig.py
app` has the app's player, open on Wonka, replay the same recordings and cut them at the same steps; `pairs` puts the
machine's stage (cut out of the display where the runtime drew it) beside the app's.

| Wonka 03.03 | 1360x768 | 1920x1080 | 1680x1050 |
|---|---|---|---|
| the stage on the display | x1.0 at 0,0 | x1.4062 at 4,0 | x1.2353 at 0,51 (bars top and bottom) |
| loss END | 5723 steps, 242b9c6419f06780, lost, 4000: the native's and the app's | the same | the same |
| win END | 3141 steps, 01442fa9ef7e2654, won, 33000: the native's and the app's | the same | the same |
| frames vs the app's player (5 steps) | 1.32 to 1.87 of 255 apart | 1.31 to 1.79 | 1.10 to 1.74 |
| the same, without the rig's black right edge (1% of the display, there on the game's own frames too) | 1.04 to 1.65 | 1.08 to 1.61 | 0.64 to 1.53 |
| the ball | held in vuk_tv: 11 kicks kept, its coil never driven; kicked out at the end | the same | the same |
| pays, through the game's scoring | its floor 500,000 + 250,000 for starting; mode total 750,000 | the same | |
| its code (`nh_outcome.so`) | `end(lost)`: outcome 0, score 4000, paid 500000; `end(won)`: 1, 33000, 500000 | - | - |

The app's player on Wonka replayed both recordings whole to the native hashes (`app.json`). Live, on the cabinet's
buttons (1360x768): the left and right flipper buttons read as held levels (`L--`, `-R-`) with the flippers off, each
Start press reached the engine and not the game, the intro clip played full screen through the game's FFmpeg (h264
680x384, 58 frames) and its end moved the engine on; the music became the chase bed at step 120 and the boss bed at
2970, 77 effect calls played. A stop file ended a play (`jm_video_outcome` -1); four tilt-bob hits ended one through the
game's `HookTilt_` ("a tilt", the flippers left to the game, the kept kick made, the code told it was not played to its
end). With the game's own `jjpe_is_start_button_pressed()` (1680x1050 run), Start held for 2 s read as held for 121 steps (before it, from the dispatch, a held press read as a 2-step tap).

**Measured** (the plan's section 5, JJP column; the emulator draws with Mesa's software GL, so drawing times are an
upper bound a real GPU beats): drawing the list 0.18 to 0.74 ms a frame on average (the worst frame 55 to 125 ms, the
one the pictures went to the GPU on; Night Harbour draws about 150 quads in 4 to 6 runs); the engine's step on the
game's CPU 0.03 to 0.05 ms on average; the pictures in memory 7.6 MB (12 sheets, read in 56 ms at boot) and on the GPU
245 to 500 ms after a play began, two sheets a frame.

**The cabinet's word on the machine.** Masher (one mash phase, made with New video mode on Wonka) played from its
engine-bot recording through the runtime: END 228 steps, 39471099f751549d, won, the native's and the app's; held at
step 160 the machine drew `MASH START!` with an S on the button, 0.61 of 255 from the app's player's frame
(`proof_pair_masher_start_prompt.png`). **A clip's own sound**: Night Harbour's intro clip given a sound track, played
live: "clip 0 plays full screen, its sound with it" (the build's `night_harbour.v0.wav`, a SoundEffect of the game's on
the mode's channel), the clip ended at step 116 and the play went on; Start held 1.5 s read as held for 91 steps.

## The verdict per title

Read off each title's own root, restored from its stock ISO in the app's Linux (`jjpport.py --video-into`, the `video` section of its port report, which the Video modes editor shows), with this branch's runtime built against that root's glibc. Plays = every piece a play uses is there (the flipper reads, flippers off, the ball-search pause, the tilt hook, a kick gate to hold the ball, the third button) and every Allegro call the backend draws with.

| Title | Third button | Holds the ball in (the game's own devices) | Allegro calls | Runtime | Verdict |
|---|---|---|---|---|---|
| Guns N' Roses 03.03 | Action | ComaLockup, GuitarLockup, VUKCenterScoop, MultiballDevice, VUKUPF | all 8 | builds (421 KB) | **plays** |
| Guns N' Roses LE (custom LOTLJ 1.0 on 3.03) | Action | ComaLockup, GuitarLockup, VUKCenterScoop, MultiballDevice, VUKUPF | all 8 | builds (409 KB) | **plays** |
| The Wizard of Oz 08.02 | Start | RampLockup, VUKCastleDoor, VUKCrystalBall, MultiballDevice, MonkeyDoorLockup, VUKThrone, VUKWinkie | all 8 | builds (409 KB) | **plays** |
| Willy Wonka 03.03 | Start | VUKEjectTV, LockupElevator, MultiballDevice, LockupGobstopper, VUKEjectElevator | all 8 | builds (409 KB) | **plays** |
| The Godfather 02.03 | Action | BadGuyLock, LockupTrough, MultiballDevice, Scoop, UTurnLeft | all 8 | builds (409 KB) | **plays** |
| Dialed In 02.02 | Start | RampLockup, VUKUnderground, MultiballDevice, VUKEject | all 8 | builds (409 KB) | **plays** |
| Elton John 02.03 | Action | CrocLockup, CrocKickout, LeftLaneVUK, PianoLockup, MultiballDevice, RocketmanKicker | all 8 | builds (409 KB) | **plays** |
| The Hobbit 04.02 | Action | VUKRadagast, MultiballDevice, VUKBalin | all 8 | builds (409 KB) | **plays** |
| Pirates of the Caribbean 01.01 | Action | VUKBumpers, ChestLockup, MultiballDevice, Cannon, VUKShip, ScoopLeft | all 8 | builds (409 KB) | **plays** |
| Toy Story 4 02.04 | Start | VUKEjectBuzz, CenterScoopVUK, MultiballDevice, VUKEjectSkillShot, Lockup | all 8 | builds (409 KB) | **plays** |
| Harry Potter, Avatar, Sonic | | | | | **out**: blocked on keys (PAD-1355) |

Harry Potter, Avatar and Sonic stay out: their binaries export no engine (233 to 246 names), so no custom mode of ours
runs on them, and their keys are blocked (PAD-1355).

## Decisions

- The engine is linked into the runtime, not into each mode's code: the document's pack is data (`.vmpack`), so a
  video mode needs no compiler on the user's PC and one runtime plays every one.
- The ball is held where it went in, through the game's own device; a video mode is started from a VUK, scoop or
  saucer (New video mode picks the title's first). Started from anywhere else it plays with the ball live
  ("not held" in the log), as a Spike 2 mode does when the game will not wait.
- The third button is Start where a title has no Action button, and the prompts and the player say Start.
- Proven on Wonka at its three likely main screens rather than on a second title: only Wonka's key is on this PC (a
  title's key carries the AES key its code is decrypted with). Every other title is checked statically above.
