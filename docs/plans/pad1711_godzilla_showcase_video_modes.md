# PAD-1711: Godzilla showcase video modes in two art styles

David's ask (2026-11-29): video modes for Godzilla that show what the video mode maker can do, to share on Discord.
Wanted: a variety of game kinds, both of the two art directions he sent, working end to end on the emulated machine,
playable in the Video modes tab, and screen-capture videos of them.

The two art directions (his pictures): a modern 16-bit pixel-art city at dusk with a big shaded monster and a HUD
along the top and foot; and an 8-bit home-computer look, fat scanlined pixels in sixteen colours on black, a city of
slabs seen from up and to the side.

## What was made

Four video modes, twelve different game kinds, made by `scripts/make_godzilla_video_modes.py` (the modes) and
`scripts/gz_vm_art.py` (every drawing, and the pixel font as a TrueType file). Nothing is taken from a game or a
film: every picture is drawn from shapes by the script, every sound and tune synthesized, every clip rendered.

| Mode | Look | Phases (game kind) |
|---|---|---|
| Godzilla: Tokyo Twilight (`gz_tokyo_twilight`) | A, 16-bit | AIR RAID (defend: left flipper tail whip, right claw) → ATOMIC BREATH (aim and fire, with heat) → TOPPLE IT (mash) |
| Godzilla: Titan Clash (`gz_titan_clash`) | A, 16-bit | INCOMING! (quick dodge) → TITAN-X (boss, weak points; two tries) → BEAM LOCK (tug of war) |
| Godzilla: Block City (`gz_block_city`) | B, 8-bit | FEEDING TIME (catch) → MONSTER STOMP (rhythm, on a chip tune) → ROAR BACK (button sequence from memory) |
| Godzilla: Bay Run (`gz_bay_run`) | B, 8-bit | CROSS THE BAY (chase in lanes, Action breathes fire) → BRACE! (hold shield) → STOMP ASHORE (alternate) |

Each has an intro, a win and a loss clip, its own music and effects, pays (points, an add-a-ball, a lit jackpot, a
flawless bonus, a saved best), levels and the operator's row, as the starters have. The AIR RAID phase uses rule
cards on top of its kind: a press plays the monster's tail-whip or claw animation and a timer puts it back to
breathing.

## Where they live

Outside the app. PAD ships no game content, so these are not starters in the New mode wizard: the scripts are in
`scripts/`, and what they write is a folder a mode. They reach a project the way any shared mode does: the Modes
tab's **Load from a file** takes `godzilla_showcase_modes.zip` (made with the same code as **Save to a file**).

## Findings

1. **A picture wider than 2048 px stopped the card's build with the set writer's own error** ("picture a3 is
   2784x416 - 1 to 2048 a side"): the monster's six frames were one row. The mode checked clean and played in the
   app; only the build for a Spike 2 said no, and named no picture a person knows. Fixed twice: the sheets are laid
   out in rows (`gz_vm_art.sheet`), and `video_mode_build.build` now refuses such a picture in words, naming it and
   saying what to do (`tests/test_pad1711_video_mode_wide_picture.py`).
2. The tug of war's two captions ("HOLD ACTION" over the flipper, "MASH TO PULL" over Action) stand 150 px apart
   whatever the font, so a wide face overlaps them. The showcase gives the prompts a 17 px size of its pixel font.
3. The boss's sight sweeps one line through the mean height of its weak points, so weak points must sit in a row:
   Titan-X's are its two shoulder cannons and its visor, not its chest.
4. A non-looping animation holds its last frame, so a strike animation ends on the idle frame and a timer card
   starts the idle animation again.

## Proof

- `scripts/pad1711_capture.py`: the engine's bot wins each mode on the pack the app and the machine both play; the
  app's own player (Edge) replays those buttons, stepped by the script so the film is exactly the play, and must end
  on the native engine's hash. `--stills` shoots two frames a phase; without it, `<mode>.mp4` with the play's own
  sounds mixed from its cues.
- `scripts/proof_pad1711_rig.py`: Godzilla LE 1.16 in the emulator (hidden, muted, a rig slot of the ticket's): Try
  it builds the card with the four modes, a game is started, each mode is played by the same buttons inside the
  game and must end won on the native engine's steps and hash; two frames a phase are shot off the machine's screen.

## Results (2026-11-29)

| Mode | Bot's play | App's player (Edge) | Godzilla LE 1.16 in the emulator (rig 1, hidden, muted) |
|---|---|---|---|
| Tokyo Twilight | won, 18,900, 3049 steps | replay ends on the native hash | won, 3049 steps, hash e3acdbff56155061: the native's |
| Titan Clash | won, 26,600 | the same | won, 2437 steps, 1de0336ba494ed93: the native's |
| Block City | won, 22,050, 4399 steps | the same | won, 4399 steps, 2b32b9646eba97f4: the native's |
| Bay Run | won, 7,750 | the same | won, 3557 steps, afc58f8804f90dbf: the native's |

The app plays the document's own seed and the machine's replay file seed 1, so the two columns are two plays (the
first emulator run fed the machine the other seed's buttons: all four ran to their ends, two lost; the proof now
records its bot run with seed 1). Films: one a mode (41 to 73 s, 1360 x 768, 30 frames a second, with sound) and a
49 s cut of all twelve phases (`scripts/pad1711_trailer.py`).

## Second pass: "a little rough around the edges" (David, 2026-11-29)

Looked at again frame by frame, the first pass had: a toy-like monster with a grain texture and two near-identical
frames; half its phases a still picture with buttons on it; no breath to be seen; a HUD floating unframed with
small prompt words (and the tug's captions overlapping); title clips in the starters' soft-glow style. Redone:

- **The monster** redrawn (150 x 120 design units): a longer tail, heavy thighs, a small head under a brow, jagged
  back plates; cel shading with a scale pattern instead of grain; nine frames (three of breathing with the tail
  swaying, the whip, the claw, two roaring with the plates and mouth lit, two walking). Look B draws the same
  shapes flat, with a brace pose.
- **Every phase moves.** The monster is a thing in every phase (never baked into the backdrop) and rule cards make
  it answer the buttons: whip, claw and bark on the dodge; a shove a press on the mash; a step a flipper on the
  rhythm, the sequence and the alternate (where each step also walks it 14 px ashore); a brace while Action is held
  on the shield. Clouds drift as a layer, fires burn as animated things, the quay's guns flash.
- **The breath is seen**: the aim phase's sight is a burning flare that trails glow, and the mouth burns too.
- **The beam lock is live**: the beam is nine pieces from the mouth to the machine's cannon, each blue or red, and
  a card a mark of the tug's meter turns one over and moves the flare where they meet, so the beams push back and
  forth with the pull.
- **The tower goes over** in four frames as the mash meter passes 30, 60 and 88, each with a shake, a flash and a
  boom.
- **The HUD is framed**: a strip along the top with the monster's portrait and one along the foot with a slot for
  each button's word (plain where a kind draws its own big buttons), as two pictures placed in every phase. The
  prompt words are 26 px (15 px in Titan Clash, for the tug's captions).
- **The clips** are drawn in each look (`gz_vm_art.pixel_clip`): bars close in, the title's letters drop and land
  with a jolt, the line under is typed out, blinds wipe it away; look B opens on a tape loader's stripes.

Proved again after it (2026-11-29, rig 1, hidden, muted, Godzilla LE 1.16): Tokyo Twilight won in 2985 steps
(b21b2e548f3aec8b), Titan Clash 2453 (95966fb8c73b571c), Block City 4393 (d55136c11bb3c32f), Bay Run 3557
(51d921040d6ef75c), each the native engine's steps and hash; the app's player replays each to its native hash, and
the films and the 49 s cut were made again from those plays.

## Third pass: "it should be video game quality" (David, 2026-11-29)

Script-drawn art had reached its ceiling, so the art's source changed. David asked for a free, open-source
generator (Claude cannot make pictures, and the one connector on offer was neither): an open image model run on his
own RTX 5090. FLUX.1-schnell needs a Hugging Face account, so the model is **Z-Image-Turbo** (Apache 2.0, no
account, about 31 GB), driven by `scripts/pad1711_imagegen.py` from `scripts/pad1711_art_prompts.json` (every
chosen picture's prompt and seed). The pictures are not in the repo: `gz_vm_art2.py` reads them from a folder.

- **Cut out**: each sprite is generated on a flat backdrop (magenta for look A, black for look B) and cut from it by
  a flood from the picture's edge, with the backdrop's bleed into the edge taken off (`gz_vm_art2.cutout`).
- **A soft puppet, not pose swaps** (`gz_vm_art2.Rig`): the one standing drawing is bent by weighted bones (head,
  jaw, tail, tail tip, both arms, chest, both legs) into a six-frame breathing and swaying loop at 10 frames a
  second, and into the two steps. The claw, the whip and the roar are their own generated drawings of the same
  monster (the same prompt and seed with the pose changed kept it the same animal); the roar pulses between itself
  and a copy with its plates brightened.
- **Look A**: the monster (twelve 640 x 512 frames on one 1920 x 2048 sheet), its back view, the helicopter, the
  missile (its flame moved from nose to tail), the block of flats turned over in four stages, the war machine, and
  three whole cities (dusk, night, burning). The procedural beams, flares and HUD strips of the second pass stay.
- **Look B**: the generated pictures cut to 8 x 4 px cells with a darkened scanline row (`c64ify`); mapping them to
  the home computer's exact sixteen colours was tried and made mud of them, so their own colours are kept. The
  monster (eight frames), its back view for the catch, the swimmer, the city, the night quay (its water also a strip
  in front of the monster, so it wades), the bay as two strips mirrored to tile, gunboat, mine, barrel, bomb.
- **Explosions** are a generated sprite a burst throws (`particles` with a `picture`), not coloured squares.
- The HUD portrait is the generated monster's own head.

Proved on the generated art (2026-11-29, rig 1, hidden, muted, Godzilla LE 1.16; every mode's picture set built
inside the machine's budget): Tokyo Twilight won in 3017 steps (153338fe90013a10), Titan Clash 2477
(edbc60ffb82dbfcf), Block City 4387 (d1ad7b6c47fc7985), Bay Run 3557 (05698c2a6825c62b), each the native engine's
steps and hash. The app's player replays each to its native hash; the films and the 49 s cut are from those plays.

The generator, its model and every picture it made live in `C:\Users\david\Documents\development\imagegen` (moved
from the ticket's scratch at David's ask; its README says how to run it). `gz_vm_art2.py` reads `picks\` there.

**The catcher had no head** (David, 2026-11-29): the 8-bit back view was generated with arms raised but no head. Made
again asking for the head turned in profile (seed 21), fitted to its frame whole; Block City proved again on the
emulator (rig 1, hidden, muted): won in 4387 steps, d1ad7b6c47fc7985, the native's (the draw list is the same: only
the pixels changed). The films and both cuts were made again. David's project copy of gz_block_city was left as it
was (built in the app since it was loaded); the share file carries the fixed one.
