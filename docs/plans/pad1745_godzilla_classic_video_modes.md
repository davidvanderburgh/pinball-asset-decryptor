# PAD-1745: Godzilla showcase video modes played the way two classic video modes played

David's ask (2026-11-30): a Fish Tales inspired video mode example for Godzilla and a Bram Stoker's Dracula inspired
one, with new generated artwork, each following the original's layout, interaction and rules (researched).

Two more showcase modes beside PAD-1711's four, made the same way and kept outside the app the same way (PAD ships no
game content): `scripts/make_godzilla_video_modes_2.py` makes them, `scripts/gz_vm_art3.py` cuts and frames the art,
`scripts/pad1745_art_prompts.json` records each picture's prompt and seed (Z-Image-Turbo on David's PC, picks in
`Documents\development\imagegen\picks`, prefixed `f_` and `d_`). Nothing is taken from either game: only how each plays.

## What the originals do (rule sheets)

Sources: the Keefer Fish Tales rule sheet and the Kevin Martin Bram Stoker's Dracula rule sheet (bmigaming.com),
the Pinball Primer pages for both, the Dracula manual. Neither describes exact dot positions on the 128 x 32 screen.

- **Fish Tales (Williams 1992)**: waterskiers cross the screen in three rows, near, middle and far; the launch
  handle's button (and, unannounced, the flippers) fires a torpedo, which takes time to arrive, so you lead them.
  20 seconds, 20 torpedoes, 20 targets. Near 500K, middle 1M, far 1.5M; 15 to 19 hits 10M, all 20 20M. After a few
  far-row hits the next far one is an "EB" (extra ball); missed, it is gone (PAD-1715: it crosses once). It ends when the time or the
  torpedoes run out, and pays what you hit.
- **Bram Stoker's Dracula (Williams 1993)**: werewolves come from the left, the right or both, growing as they come
  and baring their teeth at the last. The left flipper shoots left, the right flipper right. Five more bullets than
  wolves. One that reaches you ends it with nothing more. A wolf pays more the closer it is (up to 1M); finishing pays
  5M a level (five levels, 25M at the fifth), plus a bonus for bullets left (5: 10M down to 1: 100K), and level 2
  gives an extra ball.

## The two modes

| Mode | After | How it plays |
|---|---|---|
| Godzilla: Torpedo Bay (`gz_torpedo_bay`) | Fish Tales | A sunny bay; the monster wades at the foot of it, seen from behind. Patrol boats (near), gunboats (middle) and destroyers (far) cross in three rows, alternate rows the other way. Any button fires an atomic torpedo straight up the bay; it runs at 600 px/s, so you lead the boat. 20 s, 20 torpedoes, 18 boats and two rival monsters (PAD-1763). Near 500, middle 1000, far 1500; 15 hits +10000, 20 hits +10000 more. Three far hits bring Ebirah, the giant lobster, along the far row: hit, it lights an add-a-ball with a sound of its own; three middle hits bring a Battra larva along the middle row the other way, for 3,000. Each cries as it surfaces and crosses once: missed, it is gone (PAD-1715). Every shot, hit and miss has a sound. Ends when the clock or the rack is empty, never lost. |
| Godzilla: Blood Moon (`gz_blood_moon`) | Dracula | A castle under a blood moon; the monster stands in the middle of the road. Twelve beasts come from either side, a game kind of "defend": the left flipper breathes fire to the left at the nearest one there, the right to the right; the monster turns to face each as it closes in. Seventeen breaths. A beast grows as it crosses three marks (far, middle, near with its fangs bared): 100 for a kill, +400 past the middle mark, +500 more past the near one. One that reaches the monster, or a flipper pressed with no breath left, loses. Won pays 5000 a play growing 100% a level (five levels, each 12% faster), 2000 for every breath left, and an add-a-ball. |

Both are one screen between an intro and a won or lost clip, as the originals were.

### How the rule cards do it

- **The torpedo rack** (Torpedo Bay is a custom phase): a press spawns an invisible trigger on the launcher; a
  trigger touching the "magazine" spawns the torpedo and takes one from the rack. The magazine is removed with the
  last torpedo, so presses after it fire nothing, and a timer lets the last one run before the phase is won.
- **Rows and bonuses**: each row's boat is its own thing; a torpedo touching it removes both, scores the row,
  counts the hit (and the far hits). Counters crossing 14.5 and 19.5 pay the accuracy bonus; far crossing 2.5 brings
  the tug, whose leaving starts the timer that brings it again.
- **Growing beasts** (the defend kind has one enemy and never flips it): invisible marks on the road on each side.
  A beast touching the far mark turns to face in (its picture has left and right frames); the middle mark makes it
  bigger, scores and turns the monster to it (the nearer threat, not the newest); the near mark bares its fangs, scores and growls. Score for
  getting close is scored as it gets close: any beast past a mark must still be killed to win, so it is the same
  reward for a won play.
- **Breaths**: a counter from 17 with a minimum of -1; each flipper press takes one; under -0.5 (pressed with none
  left) loses.
- **Pays**: the leftover-bullet bonus is "2000 per breath left" (the original's table is not linear; the pays table
  takes a per-value amount, not a lookup).

## Planned play (`scripts/pad1745_play.py`)

The engine's bot plays a custom phase by pressing Action ten times a second: Torpedo Bay's rack is empty in two
seconds and nothing is hit. So for the films and the proof Torpedo Bay is played by a plan: it reads the mode's own
spawn table, leads every boat by the torpedo's run, keeps a shot only if the engine scores it, and plans the EB tug
from the third far hit. `scripts/pad1711_capture.bot_run` uses it for the folders named in `PLANS`; the result is a
buttons file like the bot's, played with `vmrun --inputs`. Blood Moon is the defend kind and the bot plays it.

## Findings

1. `gz_vm_art2.biggest` returned an empty sprite for these pictures (its flood-fill labels collide), so the boats
   vanished from the poster; `gz_vm_art3.solid` drops specks with a real connected-parts pass instead.
2. A sheet of more than 2048 px wraps to two rows; cropping a frame from it by the sheet's full height doubled the
   monster in the poster. Crop by the frame height.
3. A flat breath at head height passed over the beasts on the road; the breath is drawn from the jaws down onto the
   road at the near mark, where they fall.

## Proof

- Engine, the app's player (Edge) and films: `scripts/pad1711_capture.py <modes> <out>`. Torpedo Bay: won, 38,000 =
  all 19 boats, the EB tug and both accuracy bonuses. Blood Moon: won, 12,000 = all twelve beasts killed with their
  fangs bared. The player replays each to the native engine's hash.
- Godzilla LE 1.16 in the emulator (rig 1, hidden, muted): `PAD_PROOF_WHO=PAD-1745 scripts/proof_pad1711_rig.py
  <modes> <out> --slot 1`: both built onto the card by Try it, started inside a game, played to a win on the
  native engine's steps and hash.
- The share file `godzilla_classic_video_modes.zip` (Save to a file's own code) loads into a Godzilla project with
  both modes carried.

Re-proved after the monster's turn moved to the middle mark (2026-11-30, rig 2, hidden, muted): Blood Moon won, 1831
steps, f3ea871a4165ade7, the native's; Torpedo Bay (rig 1): won, 1591 steps, 77015b06f14e808a, the native's, 38,000.

## Retuned (David, 2026-11-30: "way too easy"; "the boats need to move a bit faster")

- Blood Moon had no speed ramp at all: the engine ramps only a phase with a length, and it had none. Now 24 s with a
  ramp from 1x to 2.6x on an ease-in curve (the pack closes in faster and faster), 16 beasts one every 1.3 s (was 12
  every 1.9 s), 21 breaths, base speed 170 (was 150), each level 15% faster (was 12%).
- Torpedo Bay's boats about 45% faster: near 440, middle 340, far 240 px/s, the EB tug 340. The tug now scores 2,500
  itself (it scored nothing, so the planned play could not tell a hit on it from a miss).
- The planned play searches wider per boat and spends every torpedo left over on the first step that scores.

Re-proved (rig 1, hidden, muted, Godzilla LE 1.16): Blood Moon won, 1671 steps, the native's hash; Torpedo Bay won,
40,500 (every boat, the tug, both bonuses), 1591 steps, the native's hash. The app's player replays both to the native
hash; films and the share file made again.

## Second retune (David, 2026-11-30: "at least four times as fast"; misses should not fly off the top)

- Blood Moon's ramp now ends at 4x (was 2.6x).
- Torpedo Bay: a straight mover does not feel a phase's ramp (the engine scales only what a kind moves itself), so
  the boats speed up by tier instead: each row's boat is four things, 1x, 1.6x, 2.5x and 4x, and a boat launched in
  each quarter of the 20 seconds is that quarter's (4x in the last five seconds). The EB tug runs at 520 px/s.
- A miss runs on to the far shore: the torpedo launches straight below the bay's lighthouse (x 704) and shrinks and
  fades as it goes; an invisible line at the horizon takes it with a little spray. The first three misses hit the
  lighthouse: scorched, burning, then its top blown off and smoking (four frames of the patch it stands in), each
  with a blast and a shake.
- The planned play misses three times early on purpose, so the film shows the lighthouse go; it hits the other 17
  (the 15-hit bonus, the EB tug).

Re-proved (rig 2, hidden, muted, Godzilla LE 1.16): Blood Moon won, 1652 steps, the native's hash; Torpedo Bay won,
28,000, 1372 steps, the native's hash. The app's player replays both to the native hash.

## The special targets are rival monsters (PAD-1763)

A player's suggestion David passed on (2026-12-01): "the special high value ships should be rival kaiju, like Ebirah,
Battra larva". The EB tug is now Ebirah (the giant lobster; EB still means extra ball), swimming the far row after
three far hits, 2,500 and the add-a-ball. A second special, a Battra larva, takes one middle-row gunboat's place (6
gunboats, not 7, so there are still 20 targets for 20 torpedoes and the all-20 bonus still means all of them): it
swims the middle row right to left at 600 px/s after three middle-row hits, for 3,000 and a red flash. Both are new
generated pictures (`f_ebirah` seed 3, `f_battra_larva` seed 1 in `pad1745_art_prompts.json`), swimming low in the
water with a wake; each has its own synthesized cry as it surfaces, and the Battra larva its own hit sound.
