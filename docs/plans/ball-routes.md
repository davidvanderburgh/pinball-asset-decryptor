# Balls on the playfield page: shot routes (PAD-1975)

Stages 1 and 2 of the ball work: balls drawn on the shared playfield page, and shots as named
routes a play-through can call. Stages 3 and 4 (an auto-player that picks the shots, and a panel
on the page with Auto-play and Record film) came with PAD-1978; see the end of this file. None of
it is collision physics.

## What it does

* **A ball layer on the page** (`tools/spike2_emu/pfpage/pf.js`, shared by JJP and Spike 2).
  Steel balls with a short trail, the flipper bats drawn and raised when they flip. The page host
  sends ball positions in its frame events (`balls`: `{b: [[id, x, y]], f: [flippers up],
  spec?}`), at the page's 40 frames a second.
* **One motion model, both platforms** (`tools/spike2_emu/ballpath.py`). A route is a smoothed
  path (Catmull-Rom) through switch places, named places and points. Speed follows energy: it
  slows up the table and up ramps, gains coming down, and loses more on ramps and wireforms
  (`RAMP_A`) than on the playfield (`ROLL_A`). A ramp's top can state its speed, because a made
  ramp arrives there barely rolling. Switches are pressed as the ball reaches them, and released
  after about a ball's length of travel. A hold waits for its coil to fire (JJP), or `max_s`.
* **Balls follow the rig's feeder.** `Table` follows the feeder's counts (trough, shooter lane,
  balls in play): a ball the game serves appears in the shooter lane, the game's own launch sends
  it up the plunge path, and a drain the feeder makes on its own takes a ball off the table. The
  feeders: JJP's `jjpball.Feeder`, Spike 2's `plunge.py` trough through `balldrive.Spike2Feed`.
* **Across processes.** The driver (`jjpdrive.py`, `balldrive.py`) owns the table and writes its
  plan (every ball's timed track for the next moments, the flips) atomically to a file: JJP
  `PAD_BALL_PLAN` (`/var/tmp/jjp_balls.json`), Spike 2 `<dump>/padballs.json`. The page reads it
  (`PlanReader`, a few times a second, not every frame) and works out the positions itself for
  each frame. The writer's clock is WSL's and the page's is Windows'. The reader estimates the
  difference from the plans' own timestamps (the largest writer-minus-reader of the last few).
  `PageBalls` sends one empty frame when the plan goes, so no ball is left behind on the page.
* **Route files** per title, drafted from the tables (`ballpath.py draft`), checked on the
  picture (`show`) and fixed by hand. MODES.md ("Balls on the playfield page") has the grammar.
* **Steps.** `shoot <route>[ &]`, `settle`, and `plunge` / `drain` moving balls, in jjpdrive's
  steps and in balldrive's. `shot <png>` stays the screenshot.
* **Spike 2 rig job.** `routecheck.sh`: boot, start a game, play every route once, verdict.

## Choices

* **Routes, not physics.** A play-through wants the same shot made every time, at a believable
  pace; collision physics would add misses and stalls, which belong to stage 3 if anywhere.
* **The driver owns the balls, the page only draws.** One process presses switches, so a page
  opened twice never presses twice. A JJP page with no driver running still draws its own balls
  from its feeder, watching only (`BALLS_PRESS`).
* **Wall-clock plans.** A plan is keyframes in the writer's time, so the page interpolates
  smoothly at its own rate and a slow file read never freezes a ball mid-flight.
* **The plan file is world-readable.** A rig job writes it as root; the page reads it as the
  user (on Windows over the WSL share). A 0600 file shut the page out with no error at all.
* **Plunge accepts a ball the game launched itself.** Godzilla auto-launches; "plunge" then
  reports the ball already in play instead of failing.

## Proof

* Godfather (JJP): the Kiss the Ring play-through in the mode repo shoots routes through every
  family, the Don, the ring (held in the scoop) and the 4-ball multiball. Film:
  `C:\tmp\ktr_rec\kiss_the_ring_godfather.mp4`.
* Godzilla Pro 1.16.0 (Spike 2): `routecheck.sh` on a rig (pass: all 8 routes, drain home), the
  page filmed headless at the same time: the ball flies each route with its trail and the
  flipper bats lift. Film and before/after shots in `work/artifacts/PAD-1975`.
* `tests/test_ball_routes.py`.

## Every title (follow-up, same ticket)

Drafts now ship for the 30 other Spike 2 titles that place their switches on the
picture, and for Wonka. Three fixes came out of drafting them all:

* Flipper sides are read as whole words, so Jaws LE's main, middle and upper
  right bats stay three flippers instead of one averaged bat.
* A title's saved JJP device dump names its switches "name", not "symbol"; the
  draft reads both. The flipper buttons sit on the cabinet board, so a saved
  dump falls back to `dswitch_l_flipper_lo` / `dswitch_r_flipper_lo`.
* `balldrive.py` counts the presses it makes and fails, naming the switch, when
  a route names a switch the game does not have (Godzilla LE calls Pro's Right
  Spinner "Shield Ramp Spinner").


## The five titles that "could not start a game" (PAD-1979)

PAD-1975's all-title sweep failed Avengers LE/Pro, D&D LE, King Kong LE/Pro, Star Wars LE and both
Stranger Things at boot or at Start. None of it was the titles: the shared card store
(`/mnt/wsl/cards`, cardstore.ps1) had been unmounted by a WSL restart since logon, `~/cardcache`
pointed at nothing, and every card booted off D: through 9p on four rigs at once. Starved, Avengers
hung loading its first scenes (a cereal "unregistered polymorphic type (Font)" error, gone with
the store mounted, then the game's own 10 s watchdog), others crashed or hung at Start or never left Tech
Alerts. With the store mounted the same eight reached attract in 23-41 s and started a game, 8/8.

`storemount.sh` now mounts the store again (cardmount.sh before it picks a cache, rigbatch once
per batch), one rig at a time, and when it cannot it warns plainly instead of the old quiet
"cache not usable - booting from the original".

King Kong LE and Pro had two faults of their own once the store was back:

- **A crash in the game's own code, at boot or at Start** (3 of 11 LE starts, 2 of 4 Pro). King
  Kong keeps a global list of objects (0x8a497c LE, 0x89445c Pro) that the main thread adds to and
  that event 133's handler walks from a worker thread with no lock. When an add grows the list mid-walk,
  the walk reads the freed old block, whose first word glibc has made a free-list link (often NULL),
  and dies at 0x7c240 / 0x7b9a4 with r0=0. hwshim now gives the list room for 65536 entries at the
  game's first `pthread_create`, before any other thread runs, so it never grows under the walk. It
  matches each build on the handler's own code and leaves any other build alone (`PAD_KONG_LIST=0`
  turns it off). A/B on LE: 0 of 10 crashed with it, 2 of 10 without.
- **Start refused for want of credit** (10 of 27 LE starts, looking like a frozen game). The left
  chute takes a quarter and King Kong charges $1.00 a credit, so `plunge.py game`'s one coin a try
  left 3/4 of a credit after three tries. It only passed when an earlier run had left change in the
  slot's NVRAM ("CREDITS 3/4" on the attract). `game` now puts a dollar in (four coins); the
  window's Insert coin button stays one coin a press.

## Stages 3 and 4: the auto-player and Record film (PAD-1978)

* **The auto-player** (`tools/spike2_emu/autoplay.py`, both platforms). It drives the same
  `ballpath.Table`: it plunges a served ball after a moment, and for each ball resting on a flipper
  it aims for a moment, then shoots a route from that flipper. Routes it has not played weigh 4x,
  routes played often weigh less, the last shot almost never repeats, and a shot across from the
  other flipper weighs a third. With chance `PAD_AUTO_MISS` (0.12) it flips and lets the ball
  drain instead, which is how the game reaches its end. While no ball has come it taps the
  Action (or Launch / Fire) button every 6 s, because a screen before a ball can wait for it
  (Godzilla's Kaiju Battle Select). The game is over when it has missed at least once and no ball
  has been anywhere for 45 s (`PAD_AUTO_OVER_S`). A step in both drivers: `auto [game | <n>
  shots | <s>s]`.
* **Spike 2** runs it in WSL as `balldrive.py --auto` (it starts a game when none is on, as
  routecheck does: coin, Start). The page server starts that process and stops it with a stop file
  (`--stop-file`), a Windows path passed to WSL as its `/mnt/...` twin. **JJP** runs it inside
  `jjppf.py`'s own tick on the table it already has, and waits for a game started by hand.
* **The panel.** PLAY & FILM under BALLS on the page: Auto-play / Stop auto-play, Record film /
  Stop and save film, Show film, and one status line (`pfplay.caption` turns the driver's lines
  into it). The server sends it as `play` in `/state` and as `play` events.
* **Record film** (`tools/spike2_emu/pfplay.py` `Film`). The page paints its stage onto a canvas
  30 times a second (the picture with its CSS filter and opacity, the photo, the lights-and-balls
  canvas) and records that canvas with MediaRecorder: MP4 (H.264) where the window can, else WebM.
  Each second goes to the server as `film chunk <n> <base64>`, in order (a missing one is refused),
  into a `.part` file renamed when the film ends. WebM is turned into MP4 with ffmpeg when there is
  one. Films go to `Videos\PAD films` (`PAD_FILMS` overrides). Nothing new is installed: the app's
  Python has no Playwright, so PAD-1975's `pfrec` recorder is not used here.

### Choices

* The auto-player always makes the shot it picks. Misses are the drains it chooses; a missed ramp
  that comes back to a flipper would need physics this model does not have.
* Spike 2 starts the game itself because the rig needs no coins from the player; JJP does not,
  because a JJP game takes credits the operator sets up.

## Flippers sit on the picture's own (PAD-2474)

`flipperfit.py` finds each bat's outline in a Stern service drawing and fits a teardrop to it, so
the pivot and the tip are right to a fraction of a pixel. `ballpath.py draft` uses it, and

    python ballpath.py flippers routes/<game>.json --tables <title's tables>

re-measures a route file that already exists, adds a bat for a flipper coil it has none for, and
keeps each bat's swing and button. It says which bats it could not measure: one with a ramp
printed over it keeps its angle and moves to its coil, because the tables place a flipper's coil
on its pivot. Check those by eye. Iron Maiden's and King Kong's upper bats and Avengers' upper
left were set that way. Godfather and Wonka have a photo, not a drawing, so theirs were read off
the photo (Godfather's shows only the holes the bats turn in).
