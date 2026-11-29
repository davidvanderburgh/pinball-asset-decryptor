# PAD-1672: video modes on every Spike 2 title

Epic: video mode maker (plan and umbrella PAD-1654, `video_mode_maker.md`). Built on PAD-1655 (moving pictures),
PAD-1656 (the buttons as levels, screen game state) and PAD-1660 (a video mode inside a real game, proven on Godzilla
LE 1.16 and Uncanny X-Men Pro 0.98). This ticket is the rollout: the worked example played inside a real game on the
newest build of every title in the library, a verdict per build, and the app refusing a video mode where one cannot
play.

## What is per title, and what turned out generic

PAD-1655 named the per-title parts: where the ball waits while a video mode plays, which cabinet buttons it reads and
keeps from the game, and anything a title's screen does differently. Each was checked on every newest build:

- **The drawing is generic.** It draws at the game's own `eglSwapBuffers` slot (found from the program's relocations,
  no `site` line) and lays the 1360x768 stage on whatever surface the game swaps, at one scale, centred
  (`gfx_draw`: `k = min(w / 1360, h / 768)`, the rest of the surface the stage's clear colour). 50 newest builds
  swap a 1360x768 surface (the glass column below: the machine's own frame, shot from the rig), so `k = 1`. Three
  swap 800x480: James Bond 60th LE, Jurassic Park Pin and Star Wars ELG (the home-sized glass). There `k = 0.588`:
  the stage is 800x452, centred, with a band of the stage's clear colour 14 px high above and below, never
  stretched, and their held frames match the app player's laid the same way (mean difference 0.57 to 1.76 of 255,
  against 0.80 to 2.64 on the 1360x768 builds). So no title needs a mapping of its own: the one rule covers both
  glass sizes. Titles whose display differs inside that surface (Elvira's and Deadpool's era HUDs,
  Jaws's 3D scene, the plain-C titles) do not matter to it: the video mode draws over the finished frame, after the
  game's renderer, and a stage that covers the glass (Night Harbour's does) shows none of the game's display. No
  Spike 2 title turns its glass.
- **The ball, the flippers and the buttons are per port, and every newest port has them.** A screen game needs the
  buttons hidden from the game (the switch drain read on its own level: `site switch_edge` with `value
  switch_desc_via`), the flippers off and on, the game's own add a player answered no, and every launch of the auto
  plunger held (the device kinds' fire handlers and `data plunger_device`, PAD-1656). All 53 newest ports carry them;
  the ball search's site (`ball_search_delay`) is not needed (12 have it; without it the screen game's bits are 0x17,
  and the replays, 52 and 95 game seconds with the ball held in the lane, still ended on the native engine's step,
  hash and score on every build).
- **The Action button is per cabinet.** The Beatles, Iron Maiden (LE and Pro), Jurassic Park The Pin and Star Wars
  ELG have none (`cabinet_buttons.NO_ACTION`): their buttons.cfg names no Action, so the engine would never see Action
  and a phase that fires or thrusts with it could not be played. Fixed here: on a cabinet with no Action button, Start
  plays Action's part (`vm_runtime.h`, `vmr_act`; a screen game already hides Start from the game and holds the game's
  add a player, PAD-1656). The log says so once: `this cabinet has no Action button: Start plays its part`.

## Where a video mode cannot play: the profile's part `video`

`mode_project._video_cannot` (in every profile from a port, and the hand-made Godzilla Pro 1.15 one):

- Spike 3: "Video modes do not play on Spike 3 games yet." (PAD-1673's).
- A Spike 2 port without the screen game's sites (`VIDEO_SITES`, the level read, `data plunger_device`): "The app has
  not found how <title> keeps the ball, the flippers and the buttons from the game while a video mode plays (each
  title's newest version has it: update the machine's game to play one)." That is 26 older Spike 2 ports (PAD-1656
  put the sites on the newest ports only, as co-op did, PAD-1017); a build the app derives from a recipe carries them.
- `VIDEO_CANNOT`: a newest build the sweep found cannot, with its reason. Empty: every newest build passed.

Where it shows:

- **The Modes tab**: the video mode's row says "not on this game" (a warn chip in place of the Video pill), its
  tooltip "Not on this game: <reason> Write and Try it refuse a project with it for this card."
- **Write's change list**: "NIGHT HARBOUR (video mode): refused on this card, Write stops at it: <reason>".
- **Write and Try it** (`mode_write.code_plan`): a `ModeWriteError` with the reason and what to do (leave it out of the
  project, or move it to another).
- **The "?" window's Which games table and MODE_LIMITS.md**: "video modes" in each build's extras where it can play,
  and a quick answer.

## The sweep (emulator, hidden, muted, 4x)

One rigbatch job, `tools/spike2_emu/modes/newbuild/vmjob.sh`, verdict by `vmcheck.py`, on every newest build. Staged
as Write stages a code mode: Night Harbour (the worked example, original placeholder art) built once into a mode.so
(`night_harbour.c` + `mode_file.c`, `build_mode.sh`) with its picture set, and per build the port, its buttons.cfg (the
card's switches for the four buttons and Service Select) and its `.assets` (written from that build's profile). The
sounds and clips go on a card through its sound bank and video set as PAD-1660 proved on two titles; here the engine's
clip cards stand 120 steps as a clip with no file does, which is what the recordings expect.

Per build: boot, a game with its ball left in the shooter lane; the two recordings of `scripts/pad1660_runs.py` (the
engine's bot to a win, 3141 steps; nothing pressed to a loss, 5723 steps) replayed through the runtime, held at 11
chosen steps for a shot of the glass, each END against the native engine's; Service Select during a play (the service
menu ends it); a live play on the cabinet's buttons (`vmdrive.py play`, Start for Action where there is none) ended by
a tilt; the pinball game played on for a minute (flipper rules read before and after, balls launched and drained); a
play ended by the slam (the game's end). `vmcheck.py` (29 checks, 30 with no Action button): the screen game kept the
ball, the flippers and the buttons (bits 0x07 at least) every play; every picture in the set; both ENDs the native's
step for step; every chosen step held and shot; the ball still in the lane as the game got it back; each play ended
with everything given back, the outside ones by the outside cause (not won or lost); the flipper rules the same after
the plays and after the play on; the game went on through the play on (balls launched and drained, the slam's play
begun with no new game); no fault line in the game's log. `scripts/pad1672_verdicts.py` compares
each held frame with the app player's frame of the same step (PAD-1660's, laid on the machine's glass as the runtime
lays the stage) and writes the table below.

### Verdicts

All 53 newest builds pass (the clean sweep's run; for the builds rig faults stopped (finding 4) and Led Zeppelin's skipped endings (finding 3), the run on the final job after it). The END hashes are the native engine's on every build (win 01442fa9ef7e2654 at step 3141, loss 242b9c6419f06780 at step 5723).

| Build | Verdict | Checks | Screen game bits | Win END hash | Loss END hash | Frames vs the app (n, mean difference of 255) | Glass | Ended by Service Select / tilt / slam | Notes |
|---|---|---|---|---|---|---|---|---|---|
| Aerosmith 1.16 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Aerosmith LE 1.16 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Avengers: Infinity Quest LE 1.12 | pass | 29/29 | 0x1f | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Avengers: Infinity Quest Pro 1.12 | pass | 29/29 | 0x1f | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Batman 66 1.14 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| The Beatles 1.29 | pass | 30/30 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes | Start plays Action. |
| Deadpool LE 1.16 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Deadpool Pro 1.16 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Dungeons & Dragons LE 1.11 | pass | 29/29 | 0x1f | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Dungeons & Dragons Pro 1.11 | pass | 29/29 | 0x1f | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Elvira 1.13 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Foo Fighters LE 1.05 | pass | 29/29 | 0x1f | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Foo Fighters Pro 1.05 | pass | 29/29 | 0x1f | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Godzilla Premium/LE 1.16 | pass | 29/29 | 0x1f | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Godzilla Pro 1.16 | pass | 29/29 | 0x1f | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Guardians of the Galaxy 1.15 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Guardians of the Galaxy LE 1.15 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Iron Maiden LE 1.18 | pass | 30/30 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes | Start plays Action. |
| Iron Maiden Pro 1.18 | pass | 30/30 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes | Start plays Action. |
| James Bond 60th LE 1.11 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.57 to 1.76 | 800x480 | yes/yes/yes |  |
| James Bond 007 LE 1.06 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| James Bond 007 Pro 1.06 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Jaws LE 1.02 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Jaws Pro 1.02 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| John Wick LE 1.02 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| John Wick Pro 1.02 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Jurassic Park LE 1.16 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Jurassic Park Pro 1.16 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Jurassic Park Pin 1.05 | pass | 25/25 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.57 to 1.76 | 800x480 | yes/-/- | Start plays Action. No tilt or slam switch (a home edition). |
| King Kong LE 1.01 | pass | 29/29 | 0x1f | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| King Kong Pro 1.01 | pass | 29/29 | 0x1f | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Led Zeppelin LE 1.22 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Led Zeppelin Pro 1.22 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| The Mandalorian LE 1.45 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| The Mandalorian Pro 1.45 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Metallica Remastered 1.05 | pass | 29/29 | 0x1f | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| The Munsters LE 1.28 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| The Munsters Pro 1.28 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Rush LE 1.19 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Rush Pro 1.19 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Star Wars ELG 1.10 | pass | 25/25 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.57 to 1.76 | 800x480 | yes/-/- | Start plays Action. No tilt or slam switch (a home edition). |
| Star Wars LE 1.31 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Star Wars Pro 1.31 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Stranger Things 1.13 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Stranger Things LE 1.13 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Sword of Rage LE 1.19 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Sword of Rage Pro 1.19 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| TMNT LE 1.59 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| TMNT Pro 1.59 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Uncanny X-Men LE 0.98 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Uncanny X-Men Pro 0.98 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Venom LE 1.07 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |
| Venom Pro 1.07 | pass | 29/29 | 0x17 | 01442fa9ef7e2654 | 242b9c6419f06780 | 11, 0.80 to 2.64 | 1360x768 | yes/yes/yes |  |

## Findings on the way

1. **No Action button, no Action.** Above: Start plays its part now.
2. **A tilt reads as the game's end in the play's words.** The runtime counts a player as in a game only while the
   game is not busy (`pm_in_game`: no `mode_mask_busy` bit), and a tilted ball draining is busy, so on some titles the
   tilt's play ends saying "the game is over" (Aerosmith, Avengers) where others say "the ball ended". It is the same
   end either way, with everything given back, and the game goes on: the next ball is served and the slam's play
   begins in the same game. The check is that a tilt (not the mode, won or lost) ended it, and that the slam's play
   began with no new game asked for.
3. **The job's own faults, fixed in it.** A live play of 25 s let Night Harbour end itself lost before the tilt came
   (3 s now: on a starved rig 10 s still could, and the check names the cause). With the tilt and a drain before Service Select, The Beatles' and
   D&D LE's games were over by then and took ten game minutes to start again (Service Select goes first now). A Start
   the game took late left the first flipper rule read empty (no flippers in attract): the rules are compared in a
   game, after the plays and after the play on. Rig 1's runs died twice at 40 s when another ticket's run took the rig
   (its renderer's X display went away): a rig fault, not the mode's. Jurassic Park Pin and Star Wars ELG (the home
   editions) have no tilt and no slam switch: their live play ends by itself and there is no slam play, and the check
   counts what the cabinet has (25 checks there). The job learns that from the run's switch table, which the rig
   writes in the background after boot: Led Zeppelin's came late, a read before it found no tilt and no slam, and
   both endings were skipped there (24 checks). The job waits for the table now (up to 120 game seconds; never
   written, both are taken as there, so a missing switch fails by name). The flipper rules compared are those the plays switch off (the
   service menu's read shows which); a rule the game itself sets and drops in play (TMNT's 8.6 and 8.7, Led
   Zeppelin's) is not one of them.
4. **Rig faults in the clean sweep, not the mode's.** Ubuntu's disk filled to the last byte part way through (other
   tickets' caches); every run on two rigs then died at boot with the renderer's bus error, and the tilt of the run
   on the third went unanswered (Elvira). Freeing the sweep's own old run folders gave it 3 GB back. With the PC
   that busy, rigs ran the video mode at a fifth of its 60 steps a second (Rush: over 11000 steps dropped to stalls):
   Rush LE's and Pro's loss replays outlived the screen game's wait cap in game seconds and were cut off (steps 3477
   and 3470, "the game took its wait back"), and Metallica's live play ran on past a tilt the game never answered.
   A 150 ms pendulum touch is under 40 ms of the wall at 4x, which a starved game can miss: the job now holds the
   tilt and the slam 600 game ms, hits the pendulum again (up to three rounds) when the play has not ended 30 game
   seconds after a round, and logs each press (tilt.txt). Guardians LE's flipper rules were read once just as the
   play on's last ball ended (the game's own bonus, its flippers off): the job reads them again every 5 game seconds,
   up to 30, so a play that really left them off still fails. The builds those faults stopped were run again on a
   quieter PC; their verdicts are the table's.
   Venom LE's game segfaulted once in the earlier sweep, after the slam's play had ended and everything was given
   back (the game over); its two runs after that and the clean sweep's were clean.
