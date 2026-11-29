# PAD-1660: Spike 2, a video mode plays inside a real game, start to finish

Epic: video mode maker (plan and umbrella PAD-1654, `video_mode_maker.md`). Built on PAD-1655 (moving pictures),
PAD-1656 (the buttons as levels, screen game state), PAD-1657 (the engine), PAD-1658 (packing) and PAD-1667 (sound).

## The shape

A video mode goes on the card as a **code mode of its own**, so every route a code mode takes (Write, Try it, Start
mode now's trigger, the card's `pad_modes.zip`, Copy to) carries it with nothing of its own.

- `plugins/stern/video_mode_build.py` (`refresh`, called beside the blocks modes' refresh wherever a build lists the
  code modes): from `modes/<slug>/video_mode.json` it writes `<slug>.c` (generated: the defines and four includes),
  `assets.json` (its sounds as PAD-1667's machine files, its clips by cue `v<n>`) and `machine/` (the pack as
  `vm_data.h`, the engine's sources, the picture set `<slug>.padgfx`, the WAVs, a stamp). It compiles the document as
  the app's player does (`compile_for_machine`: the fonts as baked, the same pictures, seed 1), so the machine's draw
  lists are the player's for the same buttons. Nothing is written while the stamp's digest of the inputs is the same.
  One video mode of a project carries the engine's code, the others its header (one copy in mode.so). Over the
  machine's budgets (PAD-1658's pack check) or not compiling: refused with the person's words, as a code mode that
  does not load is.
- `tools/spike2_emu/modes/sdk/vm_runtime.h`: the runtime (below). `MODE_SDK.md` "A video mode on the machine".
- The picture set goes beside mode.so: `mode_install.py` takes `<slug>.padgfx` beside `<slug>.assets`; Try it's
  `tryit.sh` and the card runs' `cardmodes.sh` carry and clear it in `/dump`.
- The change scan names it "NIGHT HARBOUR (video mode): its game on the screen ..., its pictures ..., its clips,
  music and calls"; the Modes tab lists it once (its video row; `list_all` says kind `video`); `pad_modes.zip`
  carries its source and leaves `machine/` out.

## A play (`vm_runtime.h`)

Start mode now in a game: `pm_begin`, `pm_screen_game(1)` (ball held, flippers dead, the buttons the mode's, the
search waiting), the picture set loads (the engine waits up to 3 s for the GPU), the game's music fades. 60 engine
steps a game second, the flipper buttons and Action as held (a tap inside a step reads held for that step); sound cues
through `vm_sound.h`; a clip card plays the mode's clip full screen with nothing of ours over it and tells the engine
when it ended (no file: the engine's card stands 120 steps, as in the app's player); the newest list drawn at the game's
next frame. The end and every end from outside (a tilt or slam, the ball's end, the game's end, the service menu, the
screen game's cap or the game taking it back) do the same: music fades, list off, cover off, set freed,
`pm_screen_game(0)`, `pm_end`. Its last log line is vmrun's `END steps hash outcome score`.

What it pays and how a game starts it are PAD-1668's; Try it from the editor is PAD-1669's.

## Findings on the way

1. **Black was drawn white.** The SDK reads a tint (or a box colour) of 0 as "no tint", and black packs to 0: the
   words' outline glyphs (tinted black) came out as a white halo. The runtime (and PAD-1662's `vm_test_mode.c`) send
   black as 1/255 of blue.
2. **The service menu opens over a game that goes on.** Service Select in a game shows Godzilla's SERVICE MENU while
   `pm_in_game()` stays 1 (the probe started the mode on top of it). The card's own SERVICE SELECT switch now goes in
   buttons.cfg (`input service <id>`, `cabinet_buttons.switch_ids`), the runtime counts its presses in the switch
   drain (`pm_service_presses()`), and the video mode ends when it moves.
3. **Try it never copied anything but `.assets`** from a code mode's set, and the installer refused any other name:
   the first run drew with no pictures while its hashes still matched (the engine was right, the set was missing).
4. A built video mode looked like a code mode to the Modes tab (counted "in C", opened in the C pane) and the change
   scan skipped a project of video modes only; both fixed.

## Proof (emulator, hidden, muted, real speed; `scripts/proof_pad1660_rig.py`, `scripts/pad1660_runs.py`)

Night Harbour (the worked example, original placeholder art, sounds and clips). Two recordings from the native engine
on the machine's own pack: the engine's bot playing to a win (3141 steps, score 33000, hash 01442fa9ef7e2654) and
nothing pressed to a loss (each clip ended 120 steps in; 5723 steps, score 4000, hash 242b9c6419f06780). The app's
player replays both to the same hashes and is shot at 11 chosen steps; on each machine, Try it builds the card from
the app (served headless on its own rig slot), a real game is started, each recording is replayed through the
runtime (`/dump/<slug>.replay`), held at each chosen step for the machine's shot.

| | Godzilla LE 1.16 | Uncanny X-Men Pro 0.98 |
|---|---|---|
| card files from Try it | night_harbour.assets, night_harbour.padgfx | the same |
| win replay END | 3141 steps, 01442fa9ef7e2654, won, 33000: the native's | the same |
| loss replay END | 5723 steps, 242b9c6419f06780, lost, 4000: the native's | the same |
| frames vs the app's player, 11 steps | mean difference 0.56 to 1.55 of 255 (scaling) | the same |
| live play on the cabinet's buttons | 133 presses, the engine handed them (40 changes logged), intro and lost clips full screen, ended lost by itself | the same |
| flipper rules after | back (8.0, 8.2, 8.3, 8.5, 8.6, 8.7) | back |
| 10 minutes played on | 364 flipper taps, balls launched and drained; no fault line in the game's log before, during or after | 365 taps; none |
| a tilt | the mode ended with the ball, everything given back | ended with the game's end |
| a slam | ended: the game is over | the same |
| Service Select (with the fix) | ended: the service menu was opened, every screen game bit given back | the same (bits 0x17 given back: X-Men has no ball search site) |

Before the fix (run 3) the mode stayed over the service menu on both titles. The outside ends were run again with it
(`--outside-only`): Godzilla's tilt, Service Select and slam each ended the play with the same clean-up.
