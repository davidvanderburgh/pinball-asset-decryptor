# Video mode maker: the plan (PAD-1654, umbrella of the epic)

David's ask (2026-11-28): an epic for a video mode maker, Stern first and then the
other makers, with a WYSIWYG editor, a way to sample a mode on the computer, and a
"very high end, professional" look and feel. The reference is a video of custom code
on a Spike 2 machine, 3:27 to 10:30.

A **video mode** is a small game on the machine's screen, played with the left flipper
button, the right flipper button and the Action button while the ball is held. It is a
chain of short **phases** with **clips** between them, and it ends in a win or a loss
that pays into the pinball game.

This file is the plan the rest of the epic is held to: what the reference does, the
document format, the contract between the engine and each screen, the budgets, the
editor's design language, and the ticket map. It is kept current as the tickets land.

Never name a tester or the reference video's maker in anything public.

Contents: [1 The reference](#1-the-reference-taken-apart) ·
[1b The industry](#1b-video-modes-the-industry-made) ·
[2 Game kinds](#2-game-kinds-and-where-each-was-seen) ·
[3 The document](#3-the-document-video_modejson-format-1) ·
[4 Draw list](#4-the-draw-list-and-the-backend-contract) ·
[5 Budgets](#5-budgets-per-machine) ·
[6 Design language](#6-the-editors-design-language) ·
[7 Ticket map](#7-the-ticket-map) ·
[8 Decisions](#8-decisions)

---

## 1 The reference, taken apart

Taken from the video itself: a frame every 3 seconds from 3:27 to 10:30, cropped to the
machine's screen (141 frames), plus enlarged key frames. Timestamps are the video's.
What could not be read in a 3-second frame is marked *(from the record)*: David's own
account of the video in the epic tickets.

The video shows **three video modes**, one after another. Each opens with a clip and a
title card ("OBJECTIVE ... GET READY"), runs phases separated by comic-panel clips, and
ends on a win clip.

### What every phase shares (the HUD anatomy)

Seen in every playable frame, so it is the default HUD of every game kind:

| Place | What | Seen |
|---|---|---|
| Top left | Health as 6 green pips; turns orange/amber when low | 3:42 onwards |
| Top centre | A thin white progress bar: how far through the phase | 3:42, 6:03, 9:18 |
| Top right | Combo ("COMBO 8 x2", "COMBO 17 x5") and the score | 4:12, 5:00 |
| Centre | Callouts in big yellow outlined capitals: "PHASE 1 - ITS WEAK SPOTS!", "DODGE RIGHT!", "BANK LEFT!" | 4:18, 5:00, 7:27 |
| Centre | A **tell**: a large button glyph inside a ring that runs down like a clock | 5:00, 6:48, 9:36 |
| Upper centre | Result marks: X for a miss, star for a hit, "1/4" style counters, "HITS 0/2" | 5:00, 6:48, 9:36, 10:03 |
| Bottom | The **prompt bar**: three slots that mirror the three buttons, left glyph + word, Action glyph + word, right glyph + word ("LANE · SHOOT · LANE", "FLY · · FLY", "HOLD · MASH", "CLIMB · · CLIMB") | every playable frame |
| Edge | A yellow frame around the whole screen flashes on danger or a hit | 4:24, 6:15, 6:18 |
| Bottom strip | An instruction line in small capitals: "ACTION AS THE SIGHT CROSSES EACH ONE", "HOLD LEFT FLIPPER + MASH ACTION" | 4:24, 7:21 |

Transitions are white flashes (5:21, 7:00) and cuts to comic-panel clips. Hits throw
sparks and burst light (5:15, 5:18).

### Mode 1: the boat chase (3:27 to about 5:25)

| Time | Phase | What the player does | On screen | How it ends |
|---|---|---|---|---|
| 3:27-4:09 | **Chase** | Flippers move the boat between three lanes; Action fires straight up the screen (a tracer line) | Boat at the bottom on a scrolling sea; planes and drones fly in from the horizon; a ring locks on an enemy (3:45, 3:54); prompt bar LANE · SHOOT · LANE; score climbs per kill | Reaches the warship (cut to a clip of it, 4:09) |
| 3:36 | Quick shot | A single overhead plane; FIRE prompt only | Plane crossing a still sea | One shot or it passes |
| 4:15-4:36 | **Boss: weak spots** | Action when the sweeping sight crosses a weak spot | The ship head-on, 3 to 5 red-ringed weak spots, "PHASE 1 - ITS WEAK SPOTS!", then "PHASE 2"; prompt bar FIRE only | All weak spots of both phases hit (4:36 shows the row of rings) |
| 4:45 | **Mash** | "TURBO - ACTION!": hit Action fast | A big ring around the Action glyph over a hero close-up | Meter filled |
| 4:57-5:09 | **Boss 2: dodge then hit** | Dodge the way the tell shows ("DODGE RIGHT!"); then *(from the record)* hold Action and steer a sight without overheating ("HOLD + CHARGE", 5:06) | A flying boss; "DODGE 4/6 - THEN HER LIGHTNING", "HITS 0/2"; prompt bar FLY · · FLY; a crosshair and a charge ring | Six dodges then two hits |
| 5:12 | **Alternate** | "LEFT - RIGHT - LEFT - RIGHT!" to charge | A horizontal meter with arrows either side | Meter full |
| 5:15 | **Release** | "UNLEASH - THE TORNADO!": one Action press | The Action glyph in a ring | Press lands; explosion, white flash, win clip (5:18-5:24) |

### Mode 2: the space flight (5:27 to about 8:27)

| Time | Phase | What the player does | On screen | How it ends |
|---|---|---|---|---|
| 5:27-6:03 | Clips, title card | - | Comic clips, a neon title sign; "OBJECTIVE / REACH THE WARSHIP / GET READY" | Card times out |
| 6:06-6:33 | **Thrust flight** | *(from the record)* hold Action to rise, let go to fall; the right flipper fires | The ship on the left over a scrolling field; columns of fire from top and bottom leave gaps; enemies and pickups drift in; the yellow edge flashes on a hit | Reaches the warship |
| 6:36-6:57 | **Boss: engines** | "ITS ENGINES - ONE AT A TIME!": aim and fire at each engine in turn | A big warship at the right, a reticle with button glyphs on the engine | Every engine down |
| 6:48 | **Quick dodge** | "LASER VOLLEY - DODGE RIGHT!" | A big arrow in a countdown ring; X and star marks for misses and hits | The window closes |
| 7:21-8:24 | **Tug of war** | "BANK LEFT!" / "BANK RIGHT!": hold the named flipper and mash Action; at intervals "LEFT - RIGHT!": alternate the flippers to shake an enemy off; "THROW IT! - ACTION": one press | A tug meter across the top with a sun icon; HOLD · MASH prompt bar; a second bar ("strength") for the shake-off | The pull reaches the end |
| 8:27 | **Final mash** | "MASH ACTION" against a count-down from 8 | A big number and a meter with threshold marks | Time up; the mark reached sets the result |
| 8:30-9:15 | Clips | - | Win clips; the third mode's intro panels | - |

### Mode 3: the rooftop fight (9:15 to 10:30)

| Time | Phase | What the player does | On screen | How it ends |
|---|---|---|---|---|
| 9:18 | Title card | - | "OBJECTIVE / CLIMB TO THE ROOF" | - |
| 9:21-9:45 | **Climb** (alternate) | Alternate the flippers to climb; quick presses on "NOW!" | Prompt bar CLIMB · · CLIMB; an orange vertical meter at the left; the progress bar is the height | The roof |
| 9:36 | **Button sequence** | "DODGE THE SHOTS!": enter the shown run of glyphs (left, right, right...) in time | A row of glyphs with a cursor, "1/4", a timing bar under it, "NEXT!" in the corners | All entered or the bar runs out |
| 9:54-10:09 | **Rhythm / sequence** | "SLASH THE ROBOT!": hit each coloured glyph as it reaches the mark | Glyphs travelling along a track, "1/2", X marks at the top | The run ends |
| 10:12-10:27 | Fight | *(from the record)* fast dodges and **hold a shield** | Health turns amber; X marks fill | Health or misses |

### What winning and losing pay *(from the record)*

Winning or losing plays a different clip and pays into the pinball game: multipliers,
add-a-balls, an extra ball, a jackpot bonus. The video does not show the playfield side
legibly; PAD-1668 owns it.

## 1b Video modes the industry made

David asked (2026-11-28) for a survey of real machines' video modes before the plan
was settled, so the kinds cover what pinball has done, not only the reference. About
60 machines from 1991 to 2025 were checked against their rule sheets
(pinballrulesheets.com, the old Tilt Forums sheets; ipdb and the funet / lysator rule
archives; bmigaming.com; pinballprimer.github.io), with Pinside and Kineticist where
they could be read. Values are the rule sheets'; a few sheets disagree with each other.

### The catalog

| Machine | Mode | Buttons | What you do | Ends / pays |
|---|---|---|---|---|
| Terminator 2 (Williams 1991) | the first DMD video mode | flippers move a crosshair; it fires by itself | shoot terminators, a plane, a falling extra-ball box | 3 hits on you or all killed; about 8-10M |
| Fish Tales (Williams 1992) | boat shoot | rod button or flippers fire torpedoes | boats cross at three depths; lead the shot | 20 s, 20 torpedoes; far boats pay more, 20/20 pays 20M, extra ball |
| The Getaway (Williams 1992) | lane race | hold a flipper to steer; gearshift picks speed | dodge cars in 3 lanes, pseudo-3D | higher gear pays more (about 16M in 4th, 27M in 5th); ranked the best 90s mode |
| Doctor Who (Bally 1992) | Dalek escape | one flipper short jump, both long jump | a runner jumping hazards in waves; fixed or random on hard | each wave relights it; extra ball on waves 2-3 |
| Black Rose (Bally 1992) | three micro-games | Fire button | knife throw (time it), walk the plank (mash), rigging swing (time it) | prize shown first |
| Guns N' Roses (DE 1994), Harley-Davidson (Sega 1999) | Gilby Rolls | flippers steer | a motorbike in 3 lanes; pass cars, hit pedestrians | a car ends it; fixed course, can be learned |
| Indiana Jones (Williams 1993) | Escape in the Cart | flippers pick the way at each fork | a mine cart speeding up; 25 right choices | 5M + 1M a turn, 30M to finish |
| ST:TNG (Williams 1993) | Shuttle Simulation | flippers left, right, centre | a tunnel of 10 caverns with forks; same layout every time | 1M a cavern, 50M artifact, extra ball for perfect; **declinable for 25M** |
| Dracula (Williams 1993) | werewolf hunt | flippers fire left and right | werewolves from both sides; 5 spare bullets | one reaches you: no bonus; pays per bullet left |
| Tales from the Crypt (DE 1993) | Door Prize | flippers pick a door, button opens | points or a victim behind each of 3 doors | the victim ends it; 3 rounds may give an extra ball |
| Jurassic Park (DE 1993) | skill shot, shoot out | trigger or left flipper | fire when the dinosaur is in the sights | timing, never takes the ball |
| The Shadow (Bally 1994) | Duel of Wills | trigger clears the screen once | dodge falling daggers | points rise per dodge; one is an extra ball |
| Corvette (Bally 1994), Viper (Sega 1998), Baywatch (Sega 1995) | drag race / beach run | mash (Corvette: left accelerates, right shifts) | race a computer opponent | win starts a multiball (Corvette); losing pays by progress (Viper) |
| Batman Forever (Sega 1995) | Rooftop Chase | hold a flipper to be in that lane, release drifts back | dodge in two sections, collect in two | fixed course; 100-150M |
| Apollo 13 (Sega 1995) | lunar landing | a flipper is a side thruster, both thrust up | land on a pad | 50/75/100M by pad, a crash still pays by time |
| Attack from Mars (Bally 1995) | Saucer Attack | flippers aim an auto-firing cannon; launch button is a smart bomb, once | Space Invaders style; at 50 saucers a mothership boss | a landed saucer ends it; 635M for all |
| Congo (Williams 1995), Indy 500 (Bally 1995), No Fear (Williams 1995) | boat, caution lap, motorbike | flippers steer (Congo: speeds up the longer you hold) | dodge waves; No Fear has 3 tracks so it cannot be memorised | finish bonus |
| Johnny Mnemonic (Williams 1995) | SNARF | four buttons move in 2D | collect dots before time runs out | a worst-of-the-90s pick |
| Theatre of Magic (Bally 1995) | Digital Pinball | flippers work tiny on-screen flippers | clear targets in 20 s | 40M or an extra ball; a worst-of-the-90s pick |
| Space Jam (Sega 1996) | hoop catch | flippers move the hoop | catch 16 shots | 50K each, 200K for all |
| Medieval Madness (Williams 1997) | Save the Children | flippers move, a button clears | defend three babies from buzzards | 30 kills wins; one baby taken loses |
| Starship Troopers (Sega 1997), X-Files (Sega 1998), Lost World (Sega 1997) | psychic test, trivia, vine swing | left cycles / right locks; flippers pick an answer; one press | guess a card; pick an answer; time one press | flat prize; tiny |
| Revenge from Mars (Williams 1999) | Pinball 2000 video on the playfield | action buttons aim / choose | mini-games while the ball plays (one holds the ball) | "Flawless" bonus on every mode |
| Terminator 3 (Stern 2003) | T2's mode with tanks | flippers aim, trigger fires | 3 hits and you lose | flawless bonus |
| Ghostbusters (Stern 2016) | Don't Cross the Streams; ESP cards | each flipper sweeps its stream; pick a card or cash out | catch 15 ghosts; double-or-nothing up to 64M | 60-80M; pays so much it became the only choice |
| Houdini (American 2017) | King of Cards | hold a flipper to set the throw, release to throw | throw cards through hoops that speed up | 45 s (operator 40-60 s); extra ball |
| Star Wars (Stern 2017) | asteroid flight | flippers steer, centre button boosts | dodge asteroids | per dodge, big no-hit bonus; levels stack |
| Pirates of the Caribbean (JJP 2018) | Liar's Dice | pick a stake, or walk away | double or nothing on points, gold or tilt warnings | walk away any time; rules screen |
| Oktoberfest (American 2019) | Tap-It! | flippers move, hold the button to fill | serve 20 customers, 4 misses allowed | 2-4K each |
| Elvira's House of Horrors (Stern 2019), Sonic (JJP 2024), Labyrinth | wheel stop, spin dash, the duel | one button in a window | stop a moving marker on the target | nothing if not stopped in 6 s |
| Godzilla (Stern 2021) | Fight or Flee | left fights, right flees | a decision on the two flippers | flee banks jackpot + time left |
| Venom (Stern 2023) | Scream | each flipper strikes its side | infected come from both sides | 10M just for starting, 10M for clearing |
| Jaws (Stern 2024) | Shark Hunter | flippers fire harpoons | shoot sharks, spare divers; harpoon pickups | 3000 x the video score; also playable from a menu |
| Harry Potter (JJP 2025) | spell training | flippers and Action | memorise a spell sequence, then enter it | +1x multiball scoring per spell |
| Munsters, Jurassic Park (Stern) | pizza eating, T-Rex pummel | Action mash | 6-10 s mash | per press |
| Evil Dead (Spooky 2024), Beetlejuice (Spooky 2022) | 80s-style video mode; shooting gallery | flippers move, Action shoots | zombies and a final beast | small pay: flavour |

Most modern titles have none at all (Stern's Batman 66, Deadpool, Black Knight, Iron
Maiden, Mandalorian, Foo Fighters, King Kong, TMNT, James Bond; JJP's Wonka, Toy Story,
Avatar; Spooky's Halloween, Ultraman; and more), and what modern games do have is often
a screen decision or a timing meter rather than a game. Pinside is split on video modes
(a poll had 62% wanting them back; others call them "not pinball"), which is a reason
for the maker's lessons below, not against the feature.

### What the survey teaches the maker

These are now rules of the format and the editor:

1. **Short, and the operator can change it.** Real ones run 6 to 60 s (Houdini 45 s,
   adjustable 40-60 s). Phases default to 20-45 s; `operator` lets the owner shorten or
   lengthen every phase by a percentage, or switch the mode off.
2. **Pay must not outweigh the playfield.** Ghostbusters' 60-80M video mode became the
   only thing anyone played and its skill-shot route had to be removed. The cost report
   (PAD-1658) and the pinball side (PAD-1668) warn when a mode's best pay is more than a
   set share of a good ball's score.
3. **Failing still pays something.** A floor (Venom pays 10M just for starting), a
   crash that still pays by time (Apollo 13), pay by progress (Viper): `pays.start_score`
   and `pays.floor`.
4. **Let the player say no.** ST:TNG offers 25M instead; Godzilla, Pirates and
   Ghostbusters let you cash out or walk away; Hot Wheels skips its film on a double
   flip: `entry.declinable`, `entry.decline_score`, `entry.skip_clips`, the `pick` kind's
   `cash_out`.
5. **Learnable or fresh, by choice.** Harley-Davidson, Batman Forever and ST:TNG are the
   same every time and players learn routes; No Fear has three tracks and Doctor Who's
   hard setting is random so nobody can: a phase's `layout` is `fixed` or `per_play`.
6. **One hidden extra ball.** Nearly every 90s mode slips an extra-ball item into the
   stream (T2, Getaway, Fish Tales, The Shadow, Attack from Mars, Doctor Who): an award
   `when` `collected` `of` a thing.
7. **Perfect and leftovers pay.** Flawless bonuses (Revenge from Mars, T3, Star Wars),
   bullets left (Dracula), time left (Godzilla): `when` `flawless`, and `per` on an award.
8. **The Action button is a special.** Smart bomb once per mode (Attack from Mars, The
   Shadow): a phase's `bomb`. Boost (Star Wars). Limited `ammo` (Fish Tales 20
   torpedoes, Houdini's cards). Auto-fire with aiming only (T2, Attack from Mars).
9. **Risk for reward.** The Getaway's gears: faster pays more (`gears`, `gear_button`).
10. **It gets harder.** Carts and saucers speed up within a phase (`ramp`), and a mode
    played again starts a level higher and pays more (Star Wars, Game of Thrones, Junk
    Yard): `levels`.
11. **Playable on its own.** Stern's challenge menus and Jaws' Shark Hunter play a video
    mode outside a game: `entry.from_attract`.
12. **Video score is its own scale.** Jaws pays 3000 x the video score: `pays.score_scale`.

Left out, with reasons: pinball inside pinball (Theatre of Magic, and one of the worst
rated) needs a ball physics engine for one example; free 2D movement (Johnny Mnemonic)
needed four buttons and is also rated among the worst; both stay possible as a
`custom` phase with rule cards.

## 2 Game kinds and where each was seen

The `kind` of a phase. Every kind traces back to the reference (section 1) or to real
machines (section 1b).

| Kind | What it is | In the reference | On real machines |
|---|---|---|---|
| `chase` | Steer between lanes, freely, or hold to sit in a side lane; Action fires; things to shoot, dodge and pick up arrive on a timeline; the world scrolls in layers | 3:27-4:09 | Getaway, Gilby Rolls / Harley, Batman Forever, Congo, Indy 500, No Fear, Star Wars (2017) |
| `thrust` | Hold a button to rise, let go to fall; another button fires; gaps, enemies and pickups scroll in | 6:06-6:33 | - |
| `aim` | A sight sweeps, is steered or fires by itself; Action fires or is held; ammo or an overheat meter limit it | 4:15, 5:06 | Terminator 2 and 3, Fish Tales, Attack from Mars, Jaws, Beetlejuice, Jurassic Park |
| `boss` | A big thing with weak points that open on a pattern, attacks to dodge, a health bar, stages | 4:15-4:36, 6:36-6:57 | Attack from Mars' mothership, Evil Dead's beast |
| `mash` | Hit a button fast to fill a meter against a drain, or race a rival | 4:45, 8:27 | Corvette, Viper, Baywatch, Munsters, Jurassic Park (Stern), X-Files |
| `alternate` | Left, right, left, right to fill a meter | 5:12, 9:21 | - |
| `tug` | Hold the named flipper and mash Action, while a second threat needs alternating | 7:21-8:24 | - |
| `rhythm` | Prompts travel to a hit line in time with the music; early, good and perfect windows | 9:54-10:09 | - |
| `sequence` | A shown, hidden or memorised run of buttons to enter in time | 9:36 | Harry Potter (memorise, then enter) |
| `dodge` | A tell, then a short window to press the named button | 4:57, 6:48 | The Shadow, Godzilla (Fight or Flee as a choice) |
| `shield` | A tell, then hold a button for a time | *(from the record)* | - |
| `timing` | A marker sweeps a bar; press, or hold and release, inside the window | 5:15 ("UNLEASH") | Black Rose, Lost World, Elvira's wheel, Sonic, Labyrinth, Houdini, Hot Wheels |
| `defend` | Enemies come from the sides or the top; the flipper on that side strikes; a few may get through | - | Venom, Dracula, Medieval Madness, Ghostbusters' streams |
| `catch` | Move a catcher between lanes or freely to catch falling things | - | Space Jam, Oktoberfest |
| `runner` | A runner jumps hazards: one flipper a short jump, both a long one | - | Doctor Who |
| `lander` | Side thrusters on the flippers, both (or Action) thrust up; land on a pad with fuel left | - | Apollo 13 |
| `route` | The way forks; pick left or right in time as it speeds up; learnable when fixed | - | Indiana Jones mine cart, ST:TNG shuttle |
| `pick` | Choose a door, card or answer with the buttons; prizes, doubles and a bust; cash out any time | - | Tales from the Crypt, Ghostbusters ESP, Pirates' Liar's Dice, Starship Troopers, X-Files trivia, Jack*Bot |
| `custom` | Starts empty; built from things and rule cards only (PAD-1665) | - | anything else (Tap-It, digital pinball, 2D chases) |

A single press after a charge ("UNLEASH", "THROW IT") is a `timing` phase with a wide
window; title cards are part of every phase (its `title` and `objective`).

## 3 The document: video_mode.json, format 7

Format 6 (PAD-1665) plays the rule cards: a card's `when` gained `dir` and its then-steps `on`, `at`, `x`, `y`,
`spread`, `count`, `colour`, `animation` and the `move` step; a card can be turned `off`; values gained the `timer` type
and a custom phase its `health`. A format 5 file migrates unchanged but for its number (its cards keep their shape;
they were kept unplayed and now play). The cards are written up in full in `docs/plans/video_mode_rules.md`.


Format 4 (PAD-1666) added the HUD's looks and text styles, `multiplier` and `popup` parts, `particles`, a
thing's `trail`, the style's new switches and amounts, `combo`, and a font's `outline`; a format 3 file
migrates unchanged but for its number (no multiplier, the old bursts as presets).

Format 2 (PAD-1667) added the music's `fade_s` and beat grid (`tempo_bpm`, `beat_offset_s`,
`beats_per_bar`) to `sounds` and let a `rhythm` phase take its tempo from its music; a format 1
file migrates unchanged but for its number.

Format 3 (PAD-1664) added a phase's `tracks` and `sound_track` (below); a format 2 file migrates
unchanged but for its number.

One file per video mode: `<project>/modes/<slug>/video_mode.json`, beside the mode's art,
sound and clip files. The schema is
`pinball_decryptor/core/video_mode/video_mode.schema.json` (JSON Schema 2020-12); the
app reads a file only through `pinball_decryptor/core/video_mode/document.py`
(`load`, `migrate`, `check`), and `tests/test_video_mode_schema.py` loads the same schema.
The web UI gets it from the app over RPC (the editor, PAD-1661: `vmodes.edit_open` and `edit_commit`); there is no
second copy.

**Units.** Places and sizes are stage pixels on the 1360x768 stage, origin top left,
y down. Times are seconds (the compiler turns them into steps). Turns are degrees,
clockwise. Colours are `#rrggbb` or `#rrggbbaa`. Speeds are pixels a second.

**Ids.** Lower case, `[a-z][a-z0-9_]*`, up to 40 characters, unique within their own
list; things and values share one namespace (a win condition's `of` may name either).
A picture and the thing drawn with it may share a name. The mode's own `id` is its slug.

**Files** are paths inside the mode folder, never absolute, never climbing out with `..`.

### Versions: how a later PAD reads an older file

- `format` is a whole number, 5 today (format 5, PAD-1662, added the chase jump, the ramp curve, aim fire_per_s and catch fall_speed). **Any** change to what a file may hold bumps it,
  even an added optional field: the schema refuses unknown keys, so an older PAD would
  refuse such a file anyway, and a plain refusal beats a field dropped in silence.
- A newer PAD reads an older file by running `MIGRATIONS[n]` for each step n to n+1, in
  turn: pure functions in `document.py` that never touch the disk. The file on disk is
  rewritten in the new format only when the user saves.
- Each format gets a frozen fixture, `tests/data/video_mode/format_<n>.json`, kept for
  good; the test loads every one through the migrations.
- An older PAD refuses a newer file in plain words ("saved by a newer PAD (format 2; this
  PAD reads up to 1). Update PAD to open it.") and never writes it.
- `editor` is the one free-form object: the editor's own state, kept and written back,
  never read by the engine, so editor-only changes do not need a format bump.

### Top level

| Field | Meaning |
|---|---|
| `format` | 5 (format 4, PAD-1666, is the same without a chase's `jump`, a ramp's `curve`, an aim's `fire_per_s` and a catch's `fall_speed`, PAD-1662; format 3, PAD-1666's way in, also without the HUD's styles, `particles`, `trail` and `combo`; format 2, PAD-1667, also without a phase's `tracks` and `sound_track`, PAD-1664; format 1 also without the music's fade and beat grid) |
| `kind` | Always `"pad-video-mode"`, so a stray JSON file is refused |
| `id` | The mode's slug, its folder name |
| `title` | Shown in the modes list and on the card (40 characters) |
| `notes` | The author's own notes |
| `seed` | The random seed; the same seed and the same inputs play the same game |
| `stage` | The stage (below) |
| `assets` | `pictures`, `sounds`, `fonts`, `clips`, `particles` |
| `values` | Meters and counters of the mode's own |
| `things` | What can be on the stage: one entry per kind of thing, placed or spawned by phases |
| `phases` | The playable parts |
| `flow` | The storyboard: clips, phases and ends wired together |
| `hud` | Health, meters, score, prompts, callouts |
| `cues` | Sounds on events |
| `style` | The look and the feel switches |
| `combo` | Kills close together chain a combo and a multiplier: `window_s`, `every` (kills a step of the multiplier; 0 none), `max` |
| `pays` | What it pays into the pinball game |
| `entry` | How it may be entered: `declinable` (offer a choice, paying `decline_score` instead), `skip_clips` (`none`, `double_flip`, `action`), `from_attract` (also playable on its own from attract mode) |
| `levels` | A mode played again gets harder and pays more: `carry` (`none`, per `player`, or for the whole `game`), `max_level`, `speed_step_pct`, `pay_step_pct` |
| `operator` | The owner's setting on the mode's row: `can_turn_off`, and the range `length_pct_min` to `length_pct_max` every phase's length may be scaled by. `wait_banner`: a SHOOT THE SCOOP banner across the screen while the mode waits for the ball (off by default). Only JJP waits; on Spike 2 a mode started with the ball rolling is only lit (below), and nothing of ours draws on the game's screen then |
| `editor` | The editor's own state |

**Lit, not waiting (PAD-1801).** On Spike 2, a video mode started while the ball is rolling is only lit. The game
plays on as normal: no ball save, nothing of ours paused, and the flippers and the game's modes are the player's. The
scoop's inserts run the mode's light pattern and, on Godzilla, its HUD object reads VIDEO MODE LIT. The play starts
when a ball lands in the scoop (`pm_scoop_lit`: the scoop holds that ball for it). It stays lit for that player
through the end of a ball, waits out a multiball until one ball is left, and goes out when the game ends. A block mode
that asked for it hears "lit" (`played` 2) after 2 s, so the mode ends and stops holding off the game's modes. A ball
already on its way to the scoop in those 2 s plays it for that mode instead.

**Ours first at the scoop (PAD-1822).** The game also lights its own awards at the scoop (on Godzilla a battle, a
power-up, an ally, a Mecha spot). Before, a ball that reached the scoop with a battle lit there opened the battle's
selection screen first; the battle started, and the video mode only began about 30 s later, over the running battle.
Now, while a video mode is lit there, the game's rules do not hear that scoop shot, so this ball is the video mode's
and its play begins at once. Whatever the game had lit at the scoop stays lit and is awarded on the next ball there.
A port says which bits of the rules' shot are the scoop (`value scoop_shot_lo` / `scoop_shot_hi`; Godzilla LE and Pro:
hi 0x20). A port without them behaves as before.
PAD-1844 gave the same values to the other titles whose rules hear the scoop as a shot: Avengers LE, Deadpool,
Dungeons & Dragons, John Wick, King Kong, Mandalorian, Sword of Rage and Venom. Each bit was read on the rig and is
sent by the scoop alone, so no other shot goes unheard while a mode is lit. Sword of Rage's castle shares one bit with
a drop target, so that bit (`scoop_shot_also_lo`) is taken off only a shot that also carries the castle's own bit.
The older Spike 2 titles' rules have no per-shot handler to filter, so their own scoop awards still came first.
PAD-1855 fixed that at the scoop itself. The game gives its scoop award inside its scoop handler, when the ball has
settled. So while a mode of ours waits for that ball, the runtime holds it for our mode first and only runs the game's
handler once the play is over: the game's award, its own keep or its lock then happens on that same ball, after ours.
This holds on every title with a scoop hold. Rig proof, newest build of each of the 21 plain-C and James Bond ports
plus Godzilla LE, King Kong Pro and Sword of Rage LE: before, the game's scoop score was in before the ball was held
(Star Wars LE 1,440,990, James Bond LE 135,070, Aerosmith 505,070); now the score is unchanged through the play and
the same award lands after it, then the game kicks the ball out as ever.

**Ready at the scoop (PAD-1831).** While a video mode is lit, its pictures are read from the card in the background
(`pm_gfx_preload`) and sent to the GPU a little each frame. So the ball in the scoop starts the play at once, instead
of the screen standing still for about 3 s while a 40 MB set loads. If the mode goes out unplayed, the pictures are let
go. A play that a block mode asked for never starts a multiball of its own: its add-a-balls were that mode's to use,
and that mode has already ended by the time the ball reaches the scoop, so the ball just leaves the scoop and play
goes on. Only a play started on its own (Start mode now) turns its add-a-balls into a multiball.

### `stage`

| Field | Meaning |
|---|---|
| `width`, `height` | 1360 and 768: the one stage every mode is designed on |
| `steps_per_second` | 60: the engine's fixed step |
| `background` | The colour behind everything |
| `safe` | A box (`x`, `y`, `w`, `h`) the editor shows as the safe area: inside every machine's visible glass |
| `dots` | Dot-matrix screens: `band_top`, the top of the 1360x340 band of the stage they show (section 4) |

### `assets`

`pictures`: each has `id`, `file` (a PNG, or a sheet), and for a sheet `frame_w`,
`frame_h` and `frames` (count, read left to right, top to bottom); `anchor` (0..1 of the
frame, the point that sits at a thing's x, y); a default `hitbox`; and `animations`, each
with `id`, `frames` (indexes into the sheet), `fps` and `loop`.
A `hitbox` has a `shape` (`box` with `x`, `y`, `w`, `h`, or `circle` with `x`, `y`, `r`),
relative to the anchor.
A picture may also have `sharp` (format 7, PAD-1673): the same sheet drawn larger, 1 to 4 times its size with the
same layout, for a screen that shows the stage larger than 1360x768 (Spike 3's 1920x1080 at 1.40625). Only that
machine's picture set carries it; the engine, the app's player and every size in the document stay the plain
sheet's, so what plays is the same.

`sounds`: `id`, `file`, `role` (`music`, `effect` or `callout`), `volume` (0..1), `loop`,
`loop_start_s` (where a looping music bed loops back to). Music only (format 2): `fade_s`
(how long the bed fades in when it takes over, and out when it stops; absent 1 s), and its
beat grid: `tempo_bpm`, `beat_offset_s` (where the first beat falls in the file) and
`beats_per_bar` (absent 4), which a `rhythm` phase on that music and the timeline read.

`fonts`: `id`, `face` (the card's own font, written `card:<name>`, or a font file in the
mode folder named in `file`), `size` in stage pixels, `outline` (px of outline baked round each
glyph; absent a twelfth of the size, at least 2). The app draws the same face: the packer bakes each
font's glyphs three ways from it (fill, outline, and a ramp for gradients), see section 4 "HUD and feel".

`particles` (format 3): a burst or a trail, `id`, a `preset` (`spark`, `smoke`, `debris`, `glow`) and what
it changes: `count`, `speed` ([low, high] px/s), `direction` and `spread` (degrees, the whole fan),
`life_s`, `size` and `size_end` (px), `gravity` (px/s/s, down is +), `drag` (the share of speed kept
after a second), `colour` and `colour_end`, `blend`, `glow` (1 to 3 nested boxes, a soft edge),
`streak` (a streak along its speed), `picture` (drawn instead of a box).

`clips`: `id`, `file` (made with the existing clip tools and film_cut.py), `skippable`.

### `values`

Meters, counters and timers the phases, HUD and rules read and change: `id`, `type` (`meter`, `counter` or
`timer`), `start`, `min`, `max`, `drain_per_s` (a meter that empties by itself). A timer (format 6) counts down by itself
in seconds from its `start`, is reset each phase like a meter, stops at 0 and runs again when a card sets it.

### `things`

One entry per kind of thing: `id`, `picture`, `animation` (one of the picture's),
`scale`, `team` (`player`, `enemy`, `enemy_shot`, `player_shot`, `pickup`, `health`,
`scenery`; collisions are by team), `health`, `points` (score when destroyed), `hitbox`
(overrides the picture's), `blend` (`normal` or `add`), `depth` (higher draws in front),
`mover`, and `trail` (format 3): `particles` (a particle's id or a preset) left behind every
`every_s`.

A `mover` has a `type`: `none`, `straight` (`speed` along `direction`), `lanes` and
`free` (steered by the player), `thrust` (rise and fall), `path` (`path` points,
`easing`, `loop`), `home` (on a `target`, turning at `turn_per_s`), `scroll` (with the
world), `orbit` (`radius`). `easing` is one of `linear`, `in`, `out`, `in_out`,
`back_out`, `bounce_out`, `elastic_out`, `step`.

### `phases`

| Field | Meaning |
|---|---|
| `id` | The phase's id |
| `kind` | One of the game kinds of section 2 |
| `title`, `objective` | The title card: "Chase" / "Reach the warship" |
| `length_s` | How long it runs; 0 or absent: until a win or lose condition |
| `dots_band_top` | Dot-matrix screens (PAD-1676): this phase's own band of the stage (1360x340 from here); absent: the stage's `stage.dots.band_top` |
| `music` | A sound whose role is music |
| `background` | Layers: `picture`, `speed` (scroll, pixels a second), `y`, `tile`, `alpha` |
| `settings` | The kind's own settings (below); the schema checks them against the kind |
| `place` | Things on the stage at the first step: `thing`, `x`, `y`, `scale`, `turn`, `depth`, `hidden`, `locked` (editor only: cannot be dragged) |
| `spawns` | Things that arrive: `thing`, `at_s`, `every_s`, `count`, `x`, `y`, `spread` (random spread from the seed), `lane`, `mover` (overrides the thing's) |
| `rules` | When-this-then-that cards (PAD-1665): `when` (`event`, `a`, `b`, `button`, `value`) and `then`, a list of (`do`, `target`, `value`) |
| `win`, `lose` | Conditions, any one of which ends the phase: `when` (`time_up`, `survive_s`, `score`, `kills`, `pickups`, `goal`, `health_gone`, `misses`, `boss_down`, `hits`, `accuracy`, `ammo_out`, `landed`, `crashed`, `cashed_out`, `busted`), `value`, `of` (a thing or a value) |
| `layout` | `per_play` (spawns, forks and picks drawn from a new seed each play) or `fixed` (the same every time, so it can be learned) |
| `ramp` | The difficulty curve: speed over the phase, `speed_from` at the start to `speed_to` at the end (1 = as set), eased by `curve` (`linear`, `in`, `out`, `in_out`; format 5) |
| `bomb` | A once-or-few-times screen clear: `button` and `uses` |
| `tracks` | The timeline's keyframed motion of placed things (format 3, below) |
| `sound_track` | The timeline's sounds at set times: `at_s` and `sound` (format 3) |

Rule events: `touch`, `value_crosses`, `timer_ends`, `pressed`, `held`, `mashed`,
`released`, `leaves_screen`, `phase_starts`. Rule actions: `add_health`, `score`,
`spawn`, `remove`, `move`, `animate`, `sound`, `shake`, `flash`, `change_value`, `set_value`,
`go_to`, `win`, `lose`. A card's `when` names its `event` and what it needs (`a` and `b`, `button`, `value`, `dir`);
each then-step its `do` and what that needs (`target`, `value`, `on`, `at`, `x`, `y`, `spread`, `count`, `colour`,
`animation`); `off` keeps a card unplayed. In full: `docs/plans/video_mode_rules.md` (PAD-1665).

### The settings of each kind

Buttons are `left`, `right` and `action` everywhere.

- `chase`: `player` (a thing), `steer` (`lanes`, `free`, or `hold`: held flipper puts
  it in that side's lane, release drifts back), `lanes` (2 to 7), `steer_speed`, `fire`
  (`action` or `none`), `shot` (the thing fired), `fire_per_s`, `ammo` (0 or absent:
  unlimited), `gears` (1 to 5 speeds, each faster and paying more) shifted with
  `gear_button`, `scroll_speed`, `health`, `hurt_blink_s`, `jump` (a button or `none`: in the air for
  `jump_s` the player passes over enemies and their shots and still catches pickups; format 5).
- `thrust`: `player`, `thrust_button`, `fire_button` (or `none`), `shot`, `ammo`,
  `gravity`, `thrust`, `max_fall`, `scroll_speed`, `health`.
- `aim`: `sight` (a thing), `move` (`sweep` along `sweep_path` over `sweep_s`, or
  `steer` at `steer_speed`), `fire` (`press`, `hold`, or `auto`: it fires by itself and
  the player only aims), `ammo`, `heat` (a meter), `heat_per_s`, `cool_per_s`,
  `overheat_lock_s`, `fire_per_s` (held or automatic fire; format 5).
- `boss`: `boss` (a thing), `hit_with` (`sight` or `shots`), `sight`, `weak_points`
  (`x`, `y` relative to the boss, `r`, `hits`, and the open pattern `open_s`,
  `closed_s`, `offset_s`), `attacks` (`thing`, `every_s`, `aim`: `player` or
  `straight`), `stages`.
- `mash`: `meter`, `button`, `per_press`, `drain_per_s`, `goal`, `rival_per_s` (a
  computer rival filling its own bar: a drag race; first to the goal wins).
- `alternate`: `meter`, `per_pair`, `drain_per_s`, `start_side` (`left`, `right`,
  `either`), `goal`.
- `tug`: `meter`, `hold` (`left`, `right`, or `shown`: the screen names it and it
  changes every `switch_every_s`), `per_press`, `pull_back_per_s`, and the second threat
  `shake_every_s` / `shake_pairs` (alternations to shake it off), `goal`.
- `rhythm`: `music`, `tempo_bpm`, `offset_ms` (both absent: the music's own beat grid,
  format 2), `travel_beats` (how early a prompt appears), `chart` (`beat`, `button`,
  `hold_beats`), `perfect_ms`, `good_ms`.
- `sequence`: `buttons` (a fixed run) or `length` (random from the seed), `shown`,
  `flash_s` (shown this long, then hidden: enter it from memory), `per_press_s`,
  `rounds`.
- `dodge`: `buttons` (the ones a tell may name), `tell_s`, `window_s`, `count`.
- `shield`: `button`, `tell_s`, `hold_s`, `count`.
- `timing`: `input` (`press`, or `hold_release`: hold to charge, let go in the window),
  `button`, `sweep_s` (one crossing of the bar), `window_from` and `window_to` (0..1 of
  the bar), `shrink_pct` (the window narrows each round), `rounds`.
- `defend`: `enemy` (a thing), `from` (`sides`: the flipper on that side strikes, or
  `top`), `speed`, `every_s`, `count`, `reach` (how far a strike lands), `let_through`
  (how many may pass before it is lost).
- `catch`: `catcher` (a thing), `move` (`lanes` or `free`), `lanes`, `speed`,
  `misses_allowed`, `fall_speed` (for falling things with no mover of their own; format 5); what
  falls comes from the phase's `spawns`.
- `runner`: `runner` (a thing), `jump` (a button), `long_jump` (`both_flippers`, a
  button, or `none`), `jump_px`, `long_jump_px`, `scroll_speed`, `waves`.
- `lander`: `ship` (a thing), `gravity`, `side_thrust` (the flippers push it sideways),
  `up` (`action` or `both_flippers`), `up_thrust`, `fuel_s`, `max_land_speed`, and
  `pads` (`x`, `w`, `points`).
- `route`: `vehicle` (a thing), `forks` (the right side at each fork, `left` or
  `right`) or `fork_count` (drawn from the seed), `speed`, `speed_up_pct` (per fork).
- `pick`: `choices` (2: the flippers, or 3: left, Action, right), `outcomes` (`label`,
  `weight`, `result` `prize` / `double` / `bust`, `amount`), `bank_start`, `cash_out`
  (the button that banks and ends it, or `none`), `rounds`. With `layout` `fixed` the
  draws are the same every play, which tournament settings need.
- `custom`: `health` (lives: 0 takes the player thing's health, or none); the rest is things and rule cards
  (PAD-1665).

### `tracks` and `sound_track` (format 3, PAD-1664)

A phase's timeline. Each track drives one property of one placed thing over the phase's play:
`place` (its index in the phase's `place` list), `prop` and `keys`. `prop` is `motion` (where its anchor is),
`scale` (times the thing's own), `turn` (degrees), `alpha` (0..1) or `tint` (a colour multiplied over the
picture). A thing has at most one track of each `prop`.

A key: `at_s` (seconds into the play, after the title card; keys run in time order, at least a step apart), its
value (`x` and `y` for motion, `v` for scale, turn and alpha, `tint` for tint), and how it moves on to the next:
`ease`, one of the easings, or `curve`, an easing of its own written as CSS cubic-bezier `[x1, y1, x2, y2]`
(x within 0..1, y within -1..2, so it may overshoot). A motion key may carry bezier handles about itself, `out`
(towards the next key) and `in` (from the one before), each `[dx, dy]` in stage px: the path between two keys is
the cubic through key, key + out, next + in, next, so a motion path is drawn with handles like any vector path.
Before its first key a property holds the first key's value, after its last the last's. A motion track takes the
thing off its mover; keyed things are not lost off the stage (the engine keeps them within a stage's width and
height of it). A motion track on a kind's player overrides its steering, and the compiler says so.

`sound_track` entries play a `sound` at `at_s`, as the step's sound cues (and so on the machine, PAD-1667's route).

Markers and the loop region are the editor's: markers (`at_s`, `label`) live in `editor.markers` by phase id, so
they need no format bump; the loop region is the user's view, kept in the browser.

### `flow`

`start` names the first card; `cards` lists them. A card has an `id` and a `card` type:

- `clip`: plays `clip`, `then` goes on.
- `phase`: plays `phase`; goes to `won` or `lost`; `tries` lets a lost phase restart
  before taking `lost`.
- `end`: the video mode is over with an `outcome`, `won` or `lost`.

The checker refuses a flow that cannot be played: a card that names nothing, a card that
cannot be reached from `start`, a card from which no end can be reached (an endless
loop), no end at all, or no end for a win.

### `hud`

Each part: `id`, `part` (`health`, `meter`, `score`, `combo`, `timer`, `lives`,
`progress`, `prompts`, `callout`, `counter`, `text`, and in format 3 `multiplier` and `popup`), `x`, `y`,
`w`, `h`, `value` (the meter or counter it shows), `look` (`bar`, `pips`, `hearts`, `ring`, `number`,
`glyphs`), `font`, `colour`, `accent` (a bar's frame; the prompts' colour for a held button), `text` (`{n}`
is the number), `phases` (shown only in these; absent: all).

Format 3: words take `align` (`auto`, `left`, `centre`, `right`), `outline`, `shadow` and `gradient`
(colours; the gradient runs from `colour` at the top to it at the bottom). `danger` is the colour a
health, lives, timer or meter part turns, pulsing, at or under `low` (a share of full, absent 0.34);
`zones` (up to 4, `from`, `to`, `colour`) are a meter's danger zones, where its fill takes the zone's
colour and pulses. `count_up` (seconds) rolls a score or counter up to a new number; `pop` grows a number
that went up for a moment. `picture` draws pips, hearts and lives from a picture (frame 0 full, frame 1
empty). A `popup` part is pop-up words: on each happening in `on` (`kill`, `pickup`, `hit`, `hurt`,
`fire`, `prompt_good`, `prompt_perfect`, `prompt_miss`; absent `kill`) its `text` (absent `+{n}`, the
points) rises `rise` px from where it happened over `life_s`; a happening with no place (a prompt) uses
the part's own `x`, `y`.

### `cues`

`on` (`fire`, `hit`, `kill`, `pickup`, `hurt`, `prompt_good`, `prompt_perfect`,
`prompt_miss`, `phase_start`, `phase_won`, `phase_lost`, `won`, `lost`), `sound`,
`duck_music` (lower the music under it).

### `style`

`preset` (`clean`, `arcade`, `comic`, `retro_pixel`), and switches for each effect:
`shake`, `flash`, `particles`, `hit_stop`, `crt`; `transition` between phases (`cut`,
`fade`, `white_flash`, `wipe`, `iris`).

Format 3: every effect has its switch, so each can be turned off per mode: `shake`, `flash`, `particles`,
`trails`, `hit_stop`, `squash`, `blink`, `popups`, `count_up`, `pulse`, `crt` (absent: on, except
`hit_stop` and `crt`). Their amounts: `shake_amount` (1 as designed), `hit_stop_frames`, `transition_s`
(the way out of a phase and the way into the next), `crt_strength`. `bursts` names the particle each
happening throws (`kill`, `hurt`, `pickup`, `hit`, `fire`, `boss`): a particle's id, a preset, or `none`
(absent: spark, debris, glow, spark, none, smoke). A preset is a starting point applied once
(`core/video_mode/feel.py` `apply_preset`); the maker's changes after it are kept.

### `pays`

`multiplier_in` (a multiplier earned before the mode scales its score), `start_score`
(paid just for starting), `floor` (the least a finished mode pays, won or lost),
`score_scale` (pinball points per video point; Jaws pays 3000), and `awards`: `when`
(`won`, `lost`, `phase_won` with `phase`, `each_kill`, `pickups_reach` with `at`,
`start`, `flawless` (no hit taken), `collected` `of` a thing: the hidden extra ball),
`award` (`score`, `add_a_ball`, `extra_ball`, `light_jackpot`, `multiplier`,
`saved_value` with `name`), `amount`, and `per` (multiply the amount by what is left at
the end: `time_left_s`, `health_left`, `ammo_left`, or a value's id).

### The worked example: Night Harbour

`pinball_decryptor/core/video_mode/examples/night_harbour.json`, an original boat chase
shaped like the reference's first mode, with placeholder art paths (PAD-1670 makes the
art). It checks clean, in format 4 (`tests/data/video_mode/format_1.json`, `format_2.json` and
`format_3.json` are the frozen fixtures, and `format_4.json`), with the comic style preset applied. In short:

```
flow:   c_intro (clip "intro")
          -> c_chase  phase "chase"     won -> c_boss    lost -> c_lost
          -> c_boss   phase "boss"      won -> c_charge  lost -> c_lost   (2 tries)
          -> c_charge phase "charge"    won -> c_won     lost -> c_won    (pays less)
        c_won  (clip "won_clip")  -> e_won  (end, won)
        c_lost (clip "lost_clip") -> e_lost (end, lost)
```

- `"chase"`: kind `chase`. The boat (`player_boat`, 6 health, pips top left) steers
  between 3 lanes at the bottom; Action fires `player_bolt` 6 times a second straight up.
  Ten `drone`s fly a curved path from the right every 3 s; `mine`s scroll in lane 1
  every 2.5 s; four `crate`s (pickups, counted in `crates`) in lane 2. Sea and skyline
  scroll at different speeds. Won after 45 s or 10 drones down; lost if health is gone.
- `"boss"`: kind `boss`. The `warship` bobs in an orbit with three weak points that open
  2 s and close 1.5 s, staggered; the `sight` sweeps and Action hits whatever open weak
  point it is over; each needs 2 hits. A homing `shell` every 3 s. Won when the boss is
  down; lost at 40 s or no health. Two tries.
- `"charge"`: kind `alternate`. Left-right pairs add 9 to `charge` against a drain of 12
  a second; the bar is shown only in this phase. Won at 100 within 10 s.
- HUD: health pips, progress bar, combo, score, the crates counter, the prompt bar, the
  callout line. Style: `comic`, white flash between phases.
- Pays: 500 a kill; an add-a-ball for the boss; a lit jackpot for the charge; an extra
  ball at 4 crates; a saved value on a win.

```json
{
  "format": 2, "kind": "pad-video-mode", "id": "night-harbour", "title": "Night Harbour",
  "stage": {"width": 1360, "height": 768, "steps_per_second": 60, "background": "#05080f"},
  "phases": [{
    "id": "boss", "kind": "boss", "title": "Warship", "objective": "Hit the weak spots",
    "length_s": 40, "music": "boss_music",
    "settings": {"boss": "warship", "hit_with": "sight", "sight": "sight",
      "weak_points": [{"x": -180, "y": -20, "r": 34, "hits": 2, "open_s": 2.0, "closed_s": 1.5, "offset_s": 0}],
      "attacks": [{"thing": "shell", "every_s": 3, "aim": "player"}]},
    "place": [{"thing": "warship", "x": 680, "y": 330}, {"thing": "sight", "x": 400, "y": 300}],
    "win": [{"when": "boss_down"}],
    "lose": [{"when": "time_up"}, {"when": "health_gone"}]
  }]
}
```
(An excerpt; the file is the whole of it.)

## 4 The draw list and the backend contract

The engine (PAD-1657) never draws. Each step it fills a **draw list**; a thin backend per
place draws it: WebGL in the app (PAD-1659), the game's GL frame on Spike 2 (PAD-1655)
and Spike 3 (PAD-1673), the Allegro draw hook on JJP (PAD-1674), on Spooky one software backend in a
native library every runtime that can loads (PAD-1675, `pad1675_video_modes_on_spooky.md`), a dots renderer on CGC and Spike 1 dot-matrix titles (PAD-1676/1677).

### Determinism

The engine keeps its state in fixed point (signed 16.16) and integer steps; no floats
in the rules. The same document, seed and inputs give a bit-identical draw list on x86,
ARM and WebAssembly, so a draw list hash is the match check (PAD-1669). The draw list
itself carries fixed-point numbers; a backend converts to its own floats at the last
moment.

### The entries

```c
typedef struct {            /* one quad: everything on the stage is one of these */
    uint16_t atlas;         /* which packed atlas (PAD-1658) */
    uint16_t blend;         /* PM_BLEND_NORMAL or PM_BLEND_ADD */
    uint16_t sx, sy, sw, sh;/* source box in the atlas, texels */
    int32_t  x, y;          /* where the anchor lands, stage px, 16.16 */
    int32_t  ax, ay;        /* the anchor inside the source box, 0..1 in 16.16 */
    int32_t  scale_x, scale_y; /* 16.16; negative flips */
    int32_t  turn;          /* degrees clockwise, 16.16 */
    uint32_t tint;          /* 0xRRGGBBAA, straight alpha; 0xFFFFFFFF = none */
    uint8_t  alpha;         /* 0..255, multiplies the tint's alpha */
    int16_t  depth;         /* already applied to the order; kept for debugging */
} pm_vm_quad;

typedef struct {            /* a filled box: bars, meters, flashes, letterbox */
    int32_t x, y, w, h;     /* stage px, 16.16 */
    uint32_t colour;        /* 0xRRGGBBAA, straight alpha */
    uint16_t blend;
} pm_vm_box;

typedef struct {            /* once per list */
    int32_t shake_x, shake_y;   /* camera offset this step, stage px 16.16 */
    uint32_t flash;             /* a full-stage colour over everything, 0 = none */
    uint32_t clear;             /* the stage background */
    uint16_t cover_game;        /* 1 = hide the game's own display (PAD-1655) */
} pm_vm_frame;
```

The list is a header (`pm_vm_frame`) then entries in **draw order**, each tagged quad or
box. **Words are quads**: the packer (PAD-1658) bakes each font of the document into a
glyph atlas from the same face (the card's font on the machine, the same file in the
app), and the engine lays text out into glyph quads with the font's own metrics. So
every backend draws only quads and boxes, text measures the same everywhere, and
outline, shadow and gradient are glyph-atlas variants, not backend features.

### What each backend must do

1. **Order.** Draw entries in list order (painter's algorithm), no reordering and no
   depth buffer. The engine has already sorted by depth, then by the order things were
   made (stable).
2. **Clear.** Fill the stage with `clear` first when `cover_game` is 1; when it is 0
   the stage is drawn over the game's own display (a HUD over the game).
3. **Premultiplied pictures.** Atlases are premultiplied at pack time. The colour a
   quad writes is `texel * T`, where `T = (tint.rgb * a, a)` and
   `a = tint.a * alpha / 255`.
4. **Blending.** `normal`: `out = src + dst * (1 - src.a)` (GL `ONE, ONE_MINUS_SRC_ALPHA`).
   `add`: `out = src + dst` (GL `ONE, ONE`). Boxes use the same, with their colour
   premultiplied by the backend.
5. **Sampling.** Bilinear, clamped; atlases carry 2 texels of extruded edge so nothing
   bleeds. Integer-scale pixel art may ask for nearest (a per-atlas flag).
6. **Shake and flash.** Offset every entry by `shake_*`; draw `flash` last over the
   whole stage with normal blending.
7. **State.** Restore every piece of GPU state it touched before handing the frame back
   to the game (PAD-1655), and free its textures when the mode ends.
8. **Cadence.** The engine steps a fixed 60 times a second. A backend draws when its
   screen wants a frame (about 29 a second on a real Spike 2, 60 in the app) and, before
   drawing, runs as many steps as wall time has passed, at most 4 (beyond that the game
   slows rather than skips). It draws the newest list; there is no blending between two
   steps, so the frame at step N is the same picture everywhere.

### Packed pictures (PAD-1658)

`core/video_mode/pack.py` is what a backend loads. Per machine it writes `atlas.json` and
the atlases into `<mode>/build/<backend>/`, only through `for_card`, which refuses
(naming the sprites to shrink) when the mode is over a budget of section 5.

- Every frame is trimmed to its visible pixels (a tiled background is not, and its edge
  extrudes by wrapping), frames that are the same texel for texel are kept once, and all
  are packed (MaxRects, largest first) into the smallest power-of-two atlas that holds
  them, else pages of the machine's largest. 2 texels of extruded edge round each.
- `webgl`: `atlas_<n>.png`. Every machine: `atlas_<n>.pmat`, a 16-byte header (`PMAT`,
  u16 version 1, u16 format 1 = RGBA8 premultiplied, u16 width, u16 height, u16 flags:
  bit 0 nearest, bit 1 zlib, u16 0) and the texels, rows top down, zlib-compressed.
- `atlas.json`: per picture, per frame, `atlas`, `sx sy sw sh` (texels), `ax ay` (the
  anchor inside the source box, 16.16, exactly what `pm_vm_quad` carries), `fw fh ox oy`
  (the frame before the trim); per font, its glyphs the same way with `adv`, `x`, `y`.
  `texel_scale` is stage px per texel: 1, or 8 on dot-matrix screens, whose art is packed
  at 1/8 (they show the stage at 1/10.625).
- Memory is every atlas at 4 bytes a texel; card space is the written atlases plus the
  mode's sounds, clips and font files as they are.

### The stage on other screens

Every mode is made on the 1360x768 stage. A screen of `W` x `H` shows it at a uniform
scale `s = min(W / 1360, H / 768)`, centred: a stage point `(x, y)` lands at
`(x * s + (W - 1360 s) / 2, y * s + (H - 768 s) / 2)`. Bars left over are filled with
`clear`. Never stretched.

- Spike 2 is 1360x768: `s = 1`, no bars.
- A 1920x1080 screen (Spike 3): `s = 1080 / 768 = 1.40625` (16:9 is a hair wider than the stage's 1360:768,
  so the stage is 1912.5 x 1080 with 3.75 px bars left and right; PAD-1674 found the earlier `1.4118` here was
  the width's ratio, which would cut 8 px off the stage's top and bottom). The runtime draws the whole stage at
  that scale with linear filtering (PAD-1673); sharper art for it is in `video_mode_spike3.md`.
- A 1680x1050 screen (16:10, a JJP cabinet's second choice): `s = 1.2353`, 51 px bars top and bottom.
- A screen the game turns (portrait glass): the backend rotates the whole stage; the
  document does not change.
- Titles whose screen differs (PAD-1672, 1674) get their own `W`, `H` in that ticket's
  verdict table. On JJP the screen is the cabinet's monitor, not the title's: the game takes the best
  the monitor offers of 1920x1080, 1680x1050, 1366x768 and 1360x768 (the image's `setdisplayconf`),
  and the runtime reads the display's size each frame (`pad1674_video_modes_on_jjp.md`).

**Dot-matrix screens** (128x32: CGC remakes, Spike 1 dot-matrix titles, PAD-1676/1677).
They show a 4:1 band of the stage: 1360x340 from `stage.dots.band_top` (default 214,
the middle). 1360/340 = 128/32, so the scale is uniform: each dot averages a 10.625-px
square (box filter in linear light), then is quantised to the panel's levels (16
shades of the dot colour on a mono panel, the remake's palette on a colour one). Words
are not shrunk: the dots renderer draws them with a dot font at dot size, laid out on
the same anchor. The editor shows the band and a "dots" preview (PAD-1676) so a maker
can keep the action inside it.

As built (PAD-1676): `engine/vm_dots.c` is the dots renderer, one C file the dot-matrix machines' runtimes and the
app's WebAssembly both carry, so the app's dots preview and the machine's panel are the same dots by construction (the
proof compares them dot for dot). It samples the band 2 x 2 a dot (a sample every 5.3125 stage px), inverts each quad
exactly as the WebGL backend places it, blends premultiplied (normal and add), averages a dot's samples in linear
light and quantises: 16 levels a channel on a colour panel (the "dots" style: coloured dots; CGC's LCD shows any
colour), or 16 shades of one dot colour on a mono one. Pictures are sampled from 1/8 copies made once in
`core/video_mode/dots.py` (the same bytes for the app and the card; Night Harbour's are 83 KB). Words: the engine keeps
each run of words it lays out (`vm_wordrun`, beside the draw list, never hashed, so no hash changed), and the renderer
draws them in PAD's 3 x 5 dot font (tools/pinheck_emu/tinyfont.py) at a whole number of dots a font pixel, centred on
the run's anchor, its outline as the font grown by half a dot. Two rules the band needs, found on the worked example:
**the HUD is pinned** (words on the stage but outside the band are moved to the panel's nearest edge, a run that would
cover one pinned there before it moving a line in, as a dot-matrix game keeps its score in view; words off the stage
stay off), and **a phase may move the band** (`phases[].dots_band_top`; the stage's `stage.dots.band_top` otherwise):
Night Harbour's chase plays at the stage's foot (428, the player's boat), its boss near the top (200), so no one band
showed both. The editor has the two fields ("Dots band", in the phase and stage groups) and its Glass overlay shows
the phase's band; the player has a Stage / Dots switch that adds the 128 x 32 panel under the stage, drawn by the
WebAssembly renderer, with the band outlined on the stage.

### Chicago Gaming's remakes (PAD-1676)

CGC has no mode SDK; what it has is PAD-877's code mods (`pad_mods/` C, built against the card's own glibc 2.13 by the
Write). The remakes' program (`emumm`: CGC's WPC-95 emulator running the Williams ROM, CGC's LCD, menus and sound on
top; one thread; it keeps its symbols) gives a video mode everything it needs at two places it already calls, with
nothing new asked of the machine:

- **The freeze is CGC's own.** The main loop asks `sam_dmd_need_override()` ("is my menu or an error screen up?") and,
  while it says yes, stops stepping the 6809 and draws CGC's overlay: the Williams game stands still where it is, the
  ball held, flippers and rules dead, the board exchange (`io`) and sound going on. The runtime rewrites that function
  (by name) to also say yes while a video mode plays. On the rig, no coil fired while a play ran.
- **The drawing is at the frame flip.** The LCD gets each frame through libdrm's `drmModeSetCrtc`; the runtime
  (preloaded) wraps it and, before the frame goes out, steps the engine by wall time (60 a second, at most 4 a frame),
  draws the dots and paints them over the DMD's place on that frame (Medieval Madness: 128 x 32 dots of 10 px from
  y 150 of the 1280 x 768 LCD, round dots on black). It follows the frame buffers from libdrm's own calls (`open`,
  MAP_DUMB, `mmap`, `drmModeAddFB`).
- **The buttons** are the program's own switch state: the left and right flipper buttons (bank 1 bits 3 and 1) and the
  launch button (switch 11) as Action, read as levels; the frozen ROM sees none of it.
- **Start**: in a game (the ROM's players count, RAM 0x170D, is 1-4), the game's own video mode lit (Medieval Madness's
  rules light it after F-I-R-E is spelt as often as its LANE VIDEO setting asks, 8 by default: RAM 0x02CB bit 3) and the
  ball settled in the LEFT POPPER: the game's flag is cleared (its own video mode never plays as well) and ours starts.
  Medieval Madness collects its video mode at a shot the rig does not model as a hole, so the LEFT POPPER is the hold
  this runtime uses; the game's own lit rule is what earns it.
- **Pays**: through PAD-1668's `vm_pays.h`, the app player's own calculator (the document's `pays` compiled by
  `pays.py` into the library), its points into the player up's score in the ROM's own BCD (RAM 0x16A0, 5 bytes a
  player; player up 0x03B2, PAD-1695: 0x1166 is not it). The add-a-balls, extra balls and jackpots it counts are logged, not given yet (item 3
  below). Then the freeze lifts and the game kicks the ball out of the popper by its own rules.
- **Ends from outside**: CGC's menu or an error screen coming up, or the game no longer in play, end the play with no
  award.
- **On the card**: the Write builds `pad_video_modes.so` beside the program (one video mode a card, the first by name)
  and puts one preload line in `launch.sh`, before the line that starts the program (and takes it out when the project
  has no video mode); `modes/` never ships. Titles are a table (`plugins/cgc/video_modes.py` TITLES): what was read
  off each title on the rig. Since PAD-1695 every remake is mapped (Attack From Mars, Monster Bash and Cactus Canyon
  below); another version of a card is refused naming the ones that are.
- **The other remakes (PAD-1695, `pad1695_cgc_video_modes_other_remakes.md`).** Attack From Mars and Monster Bash run
  the same emumm, so they take the same runtime with their own RAM read off the rig. None of the three has a lit video
  mode to take over (Attack From Mars's SAUCER ATTACK is a random scoop award played on the spot), so every third ball
  a player puts in the title's hold starts one (AFM left popper, MB right popper, CC saloon popper). Cactus Canyon runs
  CGC's own engine (`pin`): the runtime reads it through its own functions by name (`z5_sw_get` and its WPC switch
  map, `nvram_read`, `NVP_get_scores`, `sys`), pauses it by swapping two of its game loop's hooks (the game's tasks
  stand still, its 1 ms IRQ still times every coil; the paused loop feeds its lockup watchdog, `sys+0x112`, as
  `sys_exec` would, and drops the switch presses the IRQ saw, or Start, its Action button, adds a player after the play)
  and turns its flippers off with its own `sys_flippers_off`; its
  256 x 64 panel shows each dot as 2 x 2 of its own lamps. Found on the way: the WPC titles keep their players' scores
  6 bytes apart (Attack From Mars 7, with 6-byte scores), not 5, so PAD-1676's Medieval Madness paid players 2-4 into
  the wrong bytes; fixed and proven on the rig.

The proof (rig, hidden, muted; `scripts/proof_pad1676_rig.py`, results in `pad1676_cgc_video_modes.md`): Night Harbour
in dots style inside Medieval Madness 3.0, the win and the loss replayed from the app's recordings, ended on the desk's
own END lines (steps, hash, outcome, score), their dots on the LCD the desk's dot for dot at every chosen step, and the
app's WebAssembly dots the native's at every one of them.

**What a full mode maker on CGC would take beyond this:**

1. **Every remake mapped** - done by PAD-1695 for Attack From Mars, Monster Bash and Cactus Canyon (above). Pulp
   Fiction (SDL/GLES, no DMD) would need a backend of its own.
2. **The game's own collect shot.** Starting exactly where the game would collect its video mode needs that shot per
   title (on Medieval Madness it is not one of the three holes the rig models), so the ball is held where the game
   itself would hold it.
3. **The other awards.** `add_a_ball`, `extra_ball`, `light_jackpot`, `multiplier` and `saved_value` reach into each
   ROM's own rules (its extra-ball count, its jackpot flags): an address and a way to set each, per title, proven.
4. **Sound.** The remakes play CGC's own sound engine (DCS replacement, `audio_play_sound`); a mode's music and calls
   need its sounds packed as CGC's and played through that engine while the 6809 is frozen (CGC's menu plays its own
   sounds the same way), with ducking of whatever the frozen game left playing.
5. **Clips.** No clip plays on a dots panel today (a clip card stands 2 s, as in the app with no file); dot-matrix clips
   would be the 1/8 frames of the clip run through the same renderer, or a WPC-style animation in the card's art.
6. **Several video modes a card**, each with its own start (the game's lit rule, a hole, a combo), and the operator's
   on/off and length setting in CGC's own menu (`sam_menu_adj*`).
7. **The real machine.** The rig answers libdrm and the boards; on a BeagleBone the frame flip, the switch state while
   frozen (`io` keeps running under CGC's menu, so it should) and the cost of drawing 4096 dots in software (about
   1280 x 320 pixels a frame) on the Cortex-A8 must be measured, and the engine step against the 2 ms budget.
8. **Spike 1 dot-matrix titles** (PAD-1677) take the same renderer; only their runtime is new.

### The engine (PAD-1657)

`pinball_decryptor/core/video_mode/engine/`: `vm_engine.h` / `vm_engine.c` are the whole
engine; `vm_tables.h` (made by `gen_tables.py`) holds its sine, arctangent and power
tables, so no float is used at run time. `vm_bot.c` (a test player), `vm_cli.c` (vmrun,
the native runner) and `vm_wasm.c` (the WebAssembly exports) are never in the machine's
object. `vm_engine.js` is the module the app's player loads; `vm_run.mjs` is vmrun's twin
on WebAssembly. `build.py` builds all three ways: `wasm` (committed as `vm_engine.wasm`,
with the source hash in `vm_engine.wasm.sha`, since a user's PC has no compiler),
`native`, and `arm` (mode.so's own flags; it refuses the object if it calls anything the
mode rules ban; it needs only libgcc's division helpers and `memset`). The mode runtime
links it by passing `vm_engine.c` to `build_mode.sh` beside the mode (PAD-1660).

The compiler is `compiler.py` (`compile_doc`, `compile_file`): ids become indexes, seconds
become steps, pixels a second become 16.16 a step, and the lanes and path lengths are
worked out there, so the C side never parses JSON. It reports every problem as "place:
what" (the checker's, then its own, such as a spawn lane past the chase's lanes or a
document bigger than the engine's tables) and keeps a list of notes for what plays
differently today (placeholder art, kinds and conditions still to come). `harness.py` is
the text harness: `python -m pinball_decryptor.core.video_mode.harness MODE.json --bot`
plays a mode in a terminal, events in words and the stage drawn in letters.

**Interface.** `vm_load` (the pack; every index is checked, a broken pack is refused),
`vm_start(seed, level)`, then `vm_step(input)` 60 times a second. The input is one word a
step: bit 0 left flipper held, bit 1 right, bit 2 Action, bit 3 the host saying the clip it
was asked for has ended. Out of each step come `e.list` (the draw list above; its
canonical words, `vm_list_words`, are what WebAssembly hands to JavaScript), `e.events`
and `e.cues`, and the run's hash (FNV-1a over every step's draw list words, events and
cues).

**Events** for the pinball side: `CLIP_START` (clip, skippable), `CLIP_STOP` (clip,
skipped), `PHASE_START` (phase, try), `PHASE_WON` (phase, steps left, health),
`PHASE_LOST` (phase, tries left), `SCORE` (added, total), `KILL` (thing, points),
`PICKUP` (thing, so far), `HURT` (health left), `FIRE`, `HIT` (weak point, hits left),
`FINISHED` (won, score, no hit taken). What `pays` makes of them is PAD-1668's. **Sound
cues** (`sound`, `op`, `duck`, `fade`): play a sound (from `cues`); the music is this bed from
now, fading in over `fade` steps as the one before fades out; the music stops, fading out
(PAD-1667: only a change is cued, so the music plays on through a result card, a phase tried
again and a next phase with the same bed; a cutscene, a phase without music and the end stop
it).

**A step**: the input's edges; the kind's own play; spawns; movers; collisions by team;
meters draining; the win conditions, then the lose ones (so a boss downed on the step the
last health goes is a win); then the draw list, built from scratch. A phase opens with
its title card (1.5 s, the opening transition in its first 0.3 s) and closes on CLEAR!,
BOSS DOWN!, TRY AGAIN or FAILED (1 s); a clip card waits for the host's bit (or the skip
`entry.skip_clips` names, when the clip is skippable).

**How the kinds play today.** `chase`: the lanes are rows, spread evenly from the top of
the phase's lowest background layer (the sea) to the stage's foot; a left press moves one
lane up, a right press one lane down (`hold`: the held side's lane, the middle when let
go; `free`: steer up and down); Action held fires `shot` at `fire_per_s`; a spawn's
`lane` puts it in that row; gears shift on `gear_button`; `jump` lifts the player for
`jump_s` (drawn larger on an arc), passing over enemies and their shots while still
catching pickups. `boss`: the sight sweeps across the weak points by itself and an Action
press hits the open one it is over (`hit_with: shots`: the player's shots must strike an
open one); the flippers move the player along the bottom; attacks leave the boss on their
beat, aimed at the player; each of its `stages` after the first is called "PHASE n" with a
flash, closes every weak point again and attacks faster (a beat of every x 4/(4+stage)).
`alternate`: a left then a right (or the other way) adds `per_pair`. `mash`: each press adds
`per_press`, against a rival bar when `rival_per_s` is set. `thrust`: hold to rise, let go to
fall, leaving the screen is a crash. `aim` (PAD-1662): the sight moves along `sweep_path`
(default a line across the middle), sweeping there and back by itself or steered along it
by the flippers; a shot lands where it is and hits the front-most enemy or pickup under it;
`press` is a shot a press (a press that hits nothing is a miss), `hold` fires while held,
`auto` fires whenever something is under it; the `heat` meter fills per shot or while held,
and full locks the gun for `overheat_lock_s` ("OVERHEAT!") while it cools; an enemy that
gets away is a miss. `defend`: enemies come from a side (or down one of three columns from
the top) toward the placed player-team thing; the flipper on that side (left, Action, right
for columns) strikes the nearest one inside `reach`, a wasted strike locks that side for a
fifth of a second; one that reaches the middle has got through, and more than
`let_through` loses (the health pips are how many more may). `catch`: the catcher moves
between columns (or freely) along the foot; a spawn's `lane` is a column and what it brings
falls at `fall_speed`; a pickup reaching the ground is a miss and more than
`misses_allowed` loses; `goal` is every spawn fallen. `runner`: the runner stands on its
placed ground line; the jump button is a short jump, `long_jump` a long one (both flippers:
together, or the second within 8 steps of the first); the phase's spawns are one wave, and
the next of `waves` comes 15% faster once a wave has passed ("WAVE n"); `goal` is the last
wave cleared. `lander`: gravity pulls, the flippers push sideways and Action (or both
flippers) up while `fuel_s` lasts; touching the ground (70 px above the foot) on a pad at
no more than `max_land_speed` lands and pays the pad's points, anything else crashes; a
landing wins the phase and a crash loses it unless a condition said otherwise first.
`route`: the track forks every 2.2 s of travel; the player picks a side with a flipper
before the fork, and the closed way shows a red block for the last 60% of the run in; the
wrong way or no pick is a hurt; `forks` fixes the open sides, else `fork_count` draws them
(from the document's seed with `layout: fixed`, so it can be learned); every fork is
`speed_up_pct` faster; `goal` is the last fork passed. The `bomb` clears every enemy and
enemy shot on the stage on a press of its button, `uses` times. A phase's `ramp` is its
difficulty curve: the world's speed (scrolling, sweeps, falls, arrivals) eased from
`speed_from` to `speed_to` by `curve`. `tug`, `rhythm`, `sequence`, `dodge`, `shield`,
`timing` and `pick` play their things, spawns and conditions only until PAD-1663, and the
compiler says so. A pickup counts into the counter named after it (`crate` into `crates`)
until rule cards (PAD-1665) name the link. A homer gives up after 10 s; anything moving more than 256 px
off the stage is gone.

**Proved by** `tests/test_video_mode_engine.py`: golden replays (the bot's winning run of
Night Harbour, a random-button run, a random run on the 300-thing desk) give the
recorded hash on native and on WebAssembly, and the two print the same events, cues and
draw lists line for line; the same hash on Windows (zig), Linux (gcc) and 32-bit ARM
(the Spike 2 cross compiler, under qemu); Night Harbour plays start to finish in the text
harness; a million steps of random buttons (and the bot with one step in four random,
so every phase is reached) never leave bounds, under the address and undefined-behaviour
sanitizers on Linux; 120 broken packs are refused or played safely, never crash.

### The player in the app (PAD-1659)

**Play** on the Video modes tab opens the player (`webui/static/js/tabs/vmodes_play.js`; its Python half is
`vmodes.py` `play_open` / `play_save` / `play_recording`). `play_open` compiles the document and hands the page the
pack, the engine's two files (`vm_engine.js` is imported and `vm_engine.wasm` fetched through the app's own file
route), and each picture, font, sound and clip by the index the engine names it. The page is the WebGL backend of
section 4: it draws the draw list in order into one vertex buffer per frame, one draw call per run of the same
texture and blend, premultiplied (`UNPACK_PREMULTIPLY_ALPHA_WEBGL`), shake and flash as the rules say, on the stage
fitted to the pane at the screen's own pixels. Until PAD-1658's atlases are loaded by the app, a quad's `atlas` is
the picture's index and its source box is in the picture's sheet, so each sheet is its own texture; a picture with
no file yet is a team-coloured placeholder of the compiler's size, and the placeholder font's glyph grid is drawn
by the page. The cadence is rule 8: steps as wall time passes, at most 4 a frame, the newest list drawn; the
**machine rate** draws on a 29-a-second schedule while the engine keeps its 60 steps.

Buttons: Left Shift / Right Shift / Space / Enter, a gamepad's LB / RB / A / Start (triggers too), and on-screen
buttons. Start begins again when the play is over, or ends a clip (the host's `VM_IN_CLIP_DONE`); a clip with a
file plays as video over the stage, one without stands 2 s as a card. Sounds go through Web Audio, off until turned
on, by the machine's rules (section "Sound" below).

Every play keeps its input word a step. **Replay** plays them again from the same card and seed and must end on the
same draw list hash; **Save** keeps them as `<mode>/replays/<time>.inputs` with a `.json` (seed, card, steps, hash).
**Start here** starts the engine at any card of the flow: `vmw_start_at` in `vm_wasm.c` and `--card` in `vmrun` and
`vm_run.mjs`, which set the start card for that one `vm_start` (the engine's own C is unchanged). **Hit boxes** (H)
come from `vmw_hits`, the collisions' own boxes. The budgets panel meters quads, things and picture memory against
the machine picked, and counts draw calls as the machine makes them, from where PAD-1658's packer puts each frame.

**Proved by** `tests/test_video_mode_player.py` (every card of Night Harbour started natively and on WebAssembly
gives the same lines; the player's calls on `vm_engine.js` and a recorded play give the native hash; 300 things
with their hit boxes; the tab's calls; the Modes tab's video rows and wizard) and `scripts/shot_pad1659.py` in Edge
on David's PC (WebGL2 on the RTX 5090): a 283-step play from the chase, its replay in the player and the native
build on the same buttons all ended on one hash; the intro clip played and 13 effects and the chase music played
through Web Audio (Edge muted); the machine rate drew 29 frames a second at 60 steps; the 300-thing desk took
0.044 ms a step and 0.16 ms to draw a frame (about 1% of a 60 fps frame).

The Modes tab lists video modes with the rest (a Video pill; picking one opens it on the Video modes tab), and the
New mode wizard has a fourth way, **Video mode**, that needs a project but no card.

### The editor in the app (PAD-1661)

**Edit** on the Video modes tab opens the editor (`webui/static/js/tabs/vmodes_edit.js`; its Python half is
`vmodes.py` `edit_open` / `edit_commit` / `edit_undo` / `edit_redo`; the undo history is
`core/video_mode/history.py`), laid out as section 6 draws it: the toolbar, Layers and Assets on the left, the stage
with its rulers in the middle, the inspector on the right and a status line under them.

**The stage is the engine.** The engine takes a still of the phase, `vm_edit_still` (its first step as `phase_start`
leaves it, past the opening transition; the title card only when **Title** is on), and the player's WebGL backend
draws its draw list under a zoom and pan (`GLStage.setView`). A drag rewrites the places it moves in the engine's
loaded tables (`vmw_place_set`, editor only, never in the machine's object) and takes the still again on every
frame, so what the editor shows while dragging is what the engine draws, not a second drawing of it. The selection
boxes, handles, hit testing and snapping use the engine's own geometry of each placed thing (`vmw_place_boxes`:
place j is live thing j, since a phase's places spawn first, in order). A change that adds or removes things waits
for the pack the compiler makes of it (milliseconds). The engine and compiler hold 1024 placed things (they held
256; a phase may place 300).

**What it does.** Things and pictures dragged from Assets onto the stage (a picture becomes a thing of its own, team
scenery); move, scale (from the opposite handle) and turn (the round handle) with handles, Shift for steps; snapping
to the grid, the guides, the stage, the safe area and other things' edges and centres, with the gap to the thing
snapped to shown in px (Ctrl places freely); zoom at the pointer (Ctrl wheel), pan (wheel, Space drag, middle drag),
Fit and 100%; rulers with the cursor and the selection marked, guides dragged out of them and back to remove them;
the safe area and the machine's glass as overlays (the dot-matrix band, or a screen's frame); hit boxes (H) from the
engine's collisions; multi-select (Shift, a box), group and ungroup, align and distribute (one thing: to the stage),
copy and paste (between phases too), duplicate (Ctrl D, or Alt drag leaving the original), nudges, lock and hide;
Layers in draw order with their depth, dragged to reorder (the moved rows take a depth between their new neighbours',
the rest keep theirs); the inspector for the phase (title, objective, length, stage colour, safe area), for one
thing (place, size in px, scale, turn, depth, picture, animation, team, health, points, blend, hit box, how it moves)
and for several (align bar, place, arrange). Number fields scrub on drag and take typed numbers and arrows. A command
palette (Ctrl K) names every command, which with Tab, the arrows and F6 makes the editor whole from the keyboard;
`?` shows the shortcut sheet. **Play** (F5) opens the player on the phase's card, and Back to editing returns.

**Every change is one step.** The page sends the whole document after a change to `edit_commit`, which checks it,
compiles it and saves it (there is no save button), or refuses it whole with every reason and the page puts its copy
back. The history keeps each step as a diff (`{"p", "a", "b"}` a value set, `{"p", "i", "a", "b"}` a list spliced),
appended to `<mode>/.video_mode_history.jsonl` with the document's fingerprint, so undo and redo have no limit and
survive a reload; a file changed by something else starts a new history. The tab's own changes (bring art in, a
picture's settings, backgrounds) are steps too. Groups and guides live in the document's `editor` object; the view
(zoom, the overlays, the docks' widths) is the user's own, kept in the browser.

**Proved by** `tests/test_video_mode_editor.py` (300 random documents through a step and back, exactly; 500 mixed
edits through the tab's calls with the app closed and opened half-way, undone one by one to the empty document and
redone; a refused change saves nothing; a file changed outside starts afresh; the still of Night Harbour's boss
phase is where the game's own first 18 steps leave its things, a rewritten place moves in it, and
`tests/data/video_mode/stage_300.json`'s 300 placed things take a still in well under a frame; 1024 places compile,
1200 do not) and `scripts/shot_pad1661.py` in Edge: a 3 s drag on the 300-thing stage drew about 76 frames a second
at about 0.5 ms of work a frame; a phase laid out from nothing with the mouse only (dragged from Assets, a box drawn,
aligned and distributed) and with the keyboard only (the palette, Tab, arrows, Ctrl D, align), and the keyboard one
undone, after a reload of the page, back to an empty stage.

### Sound (PAD-1667)

**One set of rules, written once** in `core/video_mode/sound.py` and followed by the player (Web Audio) and the
machine (`pad_mode_assets.h`), so what the editor plays is what the machine plays:

- **One music voice.** The machine's music is one carrier playing one bed at a time, so a music change is the
  bed playing fading out over the new bed's `fade_s`, then the new one fading in over the same; a stop fades
  the playing bed out over its own; from quiet a bed fades in. The engine cues only a change (music plays on
  through result cards, retries and a next phase on the same bed); a cutscene, a phase without music and the
  end stop it. A looping bed goes back to `loop_start_s`.
- **Ducking.** A sound ducks the music wherever it plays when it is a `callout` or any cue of it says
  `duck_music` (the machine ducks per call, not per event): 28 volume steps of 1/3 dB (about 9.3 dB), down over
  150 ms, back over 400 ms, the machine's own dip.
- **One voice for effects and callouts**, as a mode's calls share the voice bus: a new one fades the one still
  sounding (30 ms) and starts once it is gone (167 ms, the emulator's median); an effect (a priority 3 call) whose previous play still sounds is
  skipped; a callout (priority 4) played again starts over. `sound.cue_log` is this rule in step time, and
  the player's log and the rig's are held to it.
- **Volumes** are each sound's `volume`; on the machine it is baked into the sound's file.

**The Sound card** on the Video modes tab: each sound with its waveform (`sound.peaks`, made off the page's thread;
the timeline's sound track is the same `<Wave>`), its loop point dragged on it, a music bed's fade shaded and its
beat grid drawn (bars strong); its role, volume, loop, fade, tempo, first beat and beats a bar; **Find the beat**
(`sound.find_beat`: onsets matched against themselves a beat later, 60 to 200 a minute, then the first beat's
phase; within 0.25 a minute and 12 ms on the test beds); music per phase; sounds on events; and the count against
the machine picked (`sound.machine_plan`), with what is left. A sound with no file yet plays a placeholder the app
makes (`sound.placeholder_wav`: a blip, a two-note chime, or bars of bass and click on the bed's own grid), as a
picture without one is a placeholder. Each sound change is one named step in the editor's undo history
(PAD-1661), undone from the tab's head or the editor alike (Ctrl+Z, Ctrl+Y).

**On the machine** (Spike 2; Spike 3 has the same mode runtime): `sound.machine_plan` puts the first music a phase
plays on the mode's own music, every other bed on a further bed by name (`pa_music_bed`'s), and each effect and
callout a cue plays on a call of the mode's own; a sound nothing plays is left off. The route carries **16 calls and
the mode's own music plus 6 more beds**; Night Harbour uses 5 and 2. No cap was raised: a mode that needs more is
told so (cue fewer sounds, let phases share music) - one sound can serve several events. `sound.machine_files`
writes the machine's 48 kHz WAVs and the code mode's `assets.json` sound fields; because the machine loops a record
from its start, each bed is baked: the whole file once, then its loop body again and again until it outlasts every
phase that plays it, each try with its cards (`sound.bed_seconds`, 150 s at most, the build's own cap on a bed). `engine/vm_sound.h` plays each
step's cues: `pa_call` for a sound, `pa_music_change` for the music. `pad_mode_assets.h` gained `pa_music_change`
(fade out, then the new bed in; or quiet without giving the game's music back, which `pa_end` does) and a call line's
`noduck` (the build writes it for a sound that does not duck; every other call ducks the music, as before).
Jersey Jack, Spooky and the dot-matrix machines count the sounds with no cap until their tickets set one.

**Proved by** `tests/test_video_mode_sound.py` (format 2 and its checks; the engine's music cues by phase, retries
and cutscenes; ducking per sound; the plan, its names and its over-the-cap words; baked beds; the machine's files;
`noduck` in the .assets file; `pa_music_change` and `noduck` on the desk against stand-ins of the runtime; the
placeholder and the beat finder; the player's Sounds class against `cue_log`; the tab's edits, undo and redo),
`scripts/shot_pad1667.py` (the shots, and the bot's winning run replayed in the app's player with sound on in Edge,
muted at the process: its 55 cues the native build's, step for step, 52 sounds and 2 beds played through Web Audio)
and `scripts/proof_pad1667_rig.py` (the same run on James Bond LE 1.06 in the emulator, muted: see the ticket).

### The storyboard and the timeline (PAD-1664)

**The storyboard** (`webui/static/js/tabs/vmodes_story.js`; the toolbar's Storyboard button, Ctrl B) shows the whole
mode's `flow` as a board over the stage: cards laid out left to right by their distance from the start, the ends on
a row below, wires coloured by what takes them (won `--ok`, lost `--err`, a clip's then `--ink-3`, a phase's tries a
dashed `--info` loop). Clicking a phase card opens it on the stage. A wire is made by dragging from a card's won,
lost or then port (or W / L and the arrows from the keyboard); while it is dragged, only the cards that leave a flow
the checker accepts light up, and each of the others says why not, by the same rules as `document.py`'s flow check
(ported to `flowProblems`), so the board cannot be wired wrong. A "+" on any wire inserts a clip (from the mode's
clips, made with the tab's clip tools) or a phase of any of the 19 kinds (`document.phase_template`, through
`vmodes.phase_template`, which adds the placeholder things, meters and pictures the kind needs so it checks and
compiles); the new phase's loss goes where the card before it sends its own. Deleting a card sends what led to it
to where it led. The side panel holds a card's settings (title, objective, tries, clip, outcome, the start).

**The timeline** (`webui/static/js/tabs/vmodes_timeline.js`, a dock under the stage) shows the phase's seconds:
markers, then each placed thing with its tracks (position, scale, turn, fade, tint), its spawn waves and the sounds.
Keys are dragged in time (snapped to quarter seconds, the music's beats when it has a tempo, markers, other keys and
the playhead; Ctrl: by single steps) and double-clicked into a track; K adds keys at the playhead for the picked
things. Picking a key opens it in the inspector: its value, its time, the eight easing presets or a curve of its own
(two handles, as CSS cubic-bezier), and for position the path's handles (Smooth, Straight). The picked things'
motion paths are drawn on the stage as dashed `--info` beziers with their keys as diamonds and the picked key's
handles; dragging a key or handle there reshapes the path (Alt: one handle on its own). Moving a thing that has a
position track, at any playhead, makes or moves its key there instead of its place. Spawn waves are bars with a
tick per spawn: dragged to move, their end dragged to change the count, painted by dragging across an empty
stretch of a thing's row. Shift drag on the ruler marks a loop region (L turns it off and on), and the play button
(or a tap of Space) plays the phase in the editor with nothing pressed, looping there. Markers live in
`editor.markers`; the loop and the snap are the user's, in the browser.

**Scrubbing is replaying.** At the playhead the stage is the engine's own replay of the phase from its card's start
with nothing pressed (`vm_edit_seek_begin`, `vm_edit_seek_step`, `vm_edit_seek_draw`; the title card's steps are not
played, since their only lasting work is a flash that is gone by their end), never a second drawing of it. The
WebAssembly side keeps a snapshot of the play state every second (`vmw_seek`), so a seek restores the one at or
before it and plays at most 59 steps; a change to the tables throws away only the snapshots it can have changed
(`vmw_seek_dirty`). With the flag `VM_SEEK_ENDLESS` the phase never ends, so the whole timeline can be seen past a
loss. Live drags of keys put them into the loaded tables (`vmw_key_set`, `vmw_key_at`, `vmw_key_insert`) and the
stage follows every frame; the change is committed as one undo step when the pointer lets go, and a refused change
puts the last pack back.

**Proved by** `tests/test_video_mode_timeline.py` (the document's rules in plain words; the compiler's tables and
refusals; keyed things where the keys say, against the same maths in floats; a scrub word for word the game's list at
that step, on native and WebAssembly in any order; 60 s of timeline scrubbed: ~10 ms for the first seek to the end,
then ~0.1 ms a seek; the keyframe goldens on the Spike 2's ARM build of the engine under qemu, the same hashes as
native and WebAssembly), `tests/test_video_mode_story.py` (every kind's template checks and compiles, in Night
Harbour's flow and a new mode's), the keyframe goldens in `test_video_mode_engine.py`, and `scripts/shot_pad1664.py`
in Edge: the boat chase rebuilt on the board (intro, chase, boss with two tries, aim, charge, won or lost) with the
board's own insert; in the app, 300 seeks across a minute at ~0.05 ms each, the stage at a scrub the same list as
the game at that step, the app's engine replaying the keyframe golden to the hash the ARM build gives, a path key
dragged on the stage and a thing dragged at 14 s making a key exactly where it was dropped, both undone.

### HUD and feel (PAD-1666)

**All of it is the engine's.** The HUD's looks, its words' styles and every effect are drawn by `vm_engine.c` into
the same draw list of quads and boxes, so the machine shows what the app shows and no backend gained a feature:

- **Words** are glyph quads from fonts baked once (`core/video_mode/fonts.py`) from the game's own glyph table
  (`card:<name>` in the extracted project; `card:default` is its largest named face) or the font file a font names;
  a stand-in is the app's own condensed face. Each glyph is baked three ways, white so the quad's tint colours it:
  its fill, its outline (the fill's alpha grown by a disc of the font's `outline` px) and a ramp (the fill's alpha
  times how far down the line it is). A styled word is up to four passes: the shadow (outline glyph, offset), the
  outline, the fill, and the ramp tinted the gradient's foot colour over it, so a two-colour gradient runs evenly
  across a whole word. The app's player and editor load one sheet a font and compile with its metrics; the machine's
  pack carries the same glyphs (item index the code point, +1000 outline, +2000 ramp, named in `atlas.json`).
- **The HUD's looks**: pips, hearts (seven boxes a heart), bars with a sheen and danger zones (a tinted band and a
  foot strip; the fill takes a zone's colour and pulses), rings of 24 dots, numbers. A part at or under `low` turns
  its `danger` colour and pulses. Scores and counters roll up to a new number over `count_up`; a number that went
  up pops for 10 steps. The prompts put each button's word in its place (left flipper, Action, right flipper) and
  light the held one; PAD-1663's round buttons draw for its own kinds. The combo multiplies kill points by
  `1 + (combo - 1) / every`, up to `max`.
- **Pop-up words** rise from where a kill, pick-up, hit, hurt or shot happened (24 alive at once; the oldest makes
  room), and a prompt's judgement from the part's own place.
- **Particles**: an emitter table of the document's particles then the four presets (spark, smoke, debris, glow),
  512 alive; a burst per happening (`style.bursts`) and a thing's `trail`. Each particle is a box (1 to 3 nested
  for a glow, stretched along its speed for a streak) or the particle's picture, growing and changing colour as it
  ages, full strength for 60% of its life then fading. Drag and gravity in 16.16 a step.
- **The feel**: shake (scaled by `shake_amount`), a red flash on a hurt and a white one when a boss goes down,
  hit-stop (`hit_stop_frames` on a kill or hit, two more on a hurt, three times on a boss), squash and stretch on a
  hit thing and a hurt player, the damage blink, transitions out of a phase as well as into the next
  (`transition_s`), and a CRT look (192 scan-line boxes and a 16-box edge).
- **Every effect has a switch** (`style`: VM_FX_* bits), so each can be turned off per mode; the editor shows what
  each costs, and `feel.costs` reports each effect's draw list entries at its worst against the machine's "Quads
  drawn a frame" row.
- **Style presets** (`feel.STYLE_PRESETS`: arcade, comic, clean, retro pixel) set the whole feel and every HUD part's
  look, colours and text style at once, adding pop-up words when there are none; places, sizes, fonts and values
  stay the maker's. Applied once as one undo step; the worked example carries the comic preset.

**In the editor** the still is taken with every HUD part showing sample numbers (`vm_edit_still` flag 2: a score,
a combo and its multiplier, the prompts, each pop-up at its own place), and the engine works out each part's box
from the entries it drew (`vmw_hud_boxes`). Parts are picked over things (the HUD is drawn on top), dragged with the
same snapping (`vmw_hud_set` moves them live), nudged, removed, listed under HUD in Layers and added from the HUD
palette under Assets (drag onto the stage or Enter). The HUD inspector covers place and size, look, what it shows,
colour and frame, words (text with `{n}`, font, align, outline, shadow, gradient, count-up, pop), danger colour and
low point, danger zones, a pop-up's happenings, rise and life, and its phases. **Style** opens the look and feel:
the presets, the cost against the machine's budget, each effect's switch with its cost and amount, the transition,
the bursts, the combo, and the particle editor (preset, count, speed, aim, spread, life, sizes, gravity, drag,
streak, glow, colours, blend) whose preview is the engine bursting the particle over the stage (`vm_edit_burst`,
editor only).

**Proved by** `tests/test_video_mode_feel.py`: format 3 reads on as 4; every preset checks, compiles, keeps the
maker's places and fits Spike 2's budget; a run shows shake, flashes, squash, blink, CRT, particles, pop-ups and the
count-up, and with every switch off (and each alone) shows none of it; hit-stop lengthens a run; the combo
multiplies; every preset gives the same hash natively and in WebAssembly; the busiest frame of glow bursts stays
under 1500 entries; a card's glyph table bakes fill, outline and ramp at the asked size into the sheet and the
pack; the editor's HUD boxes come from the engine and move where they are put; the tab gives the presets, switches
and costs and applies a preset as one undo step. On 32-bit ARM (the Spike 2 cross compiler, mode.so's rules, run
under qemu) the bot's winning run gives the golden hash, and a deliberately heavy setup (glow bursts on every
happening, smoke trails on every enemy and shot, CRT on) took 159 us a step against the 2 ms budget, its busiest
frame 1,374 entries of 1,500. In the app (Edge, `scripts/shot_pad1666.py`) the bot's run played at 55 to 57 frames
a second with 0.04 ms a step and 0.06 ms a frame of drawing. The same run on a real game's display in the emulator is
PAD-1669's match check, once PAD-1660 plays a video mode inside a game.

## 5 Budgets per machine

**Spike 2 is measured** (PAD-1655 in the emulator, `video_mode_spike2_drawing.md`; checked
against the cost report by PAD-1679): its runtime sends every picture to GL as RGBA8, and its
"KB of pictures on GL" line read 12,039 KB for a set whose atlases are exactly that at 4 bytes a
texel; its set file (`.padgfx`) holds the texels raw, so a Spike 2 atlas costs the card what it
costs memory. It kept 48 MB and 2048 x 2048. PAD-1679 packed the worked example (Night
Harbour) in the Video modes tab, wrote its atlas as a `.padgfx` with PAD-1655's writer and loaded
it on Godzilla Premium 1.16 in the emulator: the report said 8,388,608 bytes of memory and the
runtime "8192 KB of pictures on GL" (0% apart); the report's card bytes were the file's 8,388,672
plus the font tables the file will carry (0.04%). PAD-1655's frame costs are here too (time on
the game's GL thread, the list build on the tick, pictures sent a frame, sets at once); "things
alive" and "engine step" are the engine's own (PAD-1657 on the desk, PAD-1660 on Spike 2), and what the emulator cannot see
is the real GPU's fill (PAD-575): 1500 quads draw about 6.8 screens of pixels a frame, so the
runtime's budget line ("frames went to the glass") is the meter on a real machine. **Spike 3 is measured** (PAD-1673 in the emulator, `video_mode_spike3.md`): the same runtime and set
file in `mode64.so`, drawn at the game's own page flip; the worked example held 7,753 KB on GL, the runtime read
a largest picture side of 4096, and our part of a frame was 0.07 to 0.09 ms. Its GPU (the CM4's V3D) keeps
pictures in system memory, not a carve-out, so 128 MB stays a share of what the game leaves. **JJP is measured where it says so** (PAD-1674, on Wonka 03.03 in the emulator: `pad1674_video_modes_on_jjp.md`). **The other
columns are placeholders** until each
platform ticket measures its own and replaces its column; PAD-1658's cost report and PAD-1669's
budget meter read this table through `budgets.py`, and `tests/test_video_mode_pack.py` keeps the
two in step (memory, largest atlas, card space, texel format, how the card holds an atlas).

| Budget | Spike 2 | Spike 3 | JJP | Spooky | Dots (CGC, Spike 1) | Placeholder until |
|---|---|---|---|---|---|---|
| Pictures in memory (packed atlases, after premultiply) | 48 MB | 128 MB | 96 MB | 96 MB | 4 MB | Spike 2 measured (12 MB run, 48 MB kept); Spike 3 measured (PAD-1673: 7.6 MB run, 128 MB kept, its GPU's pictures in system memory); PAD-1674 / 1675 / 1676 |
| Texel format in memory | RGBA8, 4 bytes | RGBA8, 4 bytes | RGBA8, 4 bytes | RGBA8, 4 bytes | RGBA8, 4 bytes | Spike 2 measured; same |
| Atlases on the card | raw (`.padgfx`, mapped in) | raw (`.padgfx`, mapped in) | compressed (a PNG a picture, Allegro premultiplies as it loads) | raw (premultiplied `<slug>.a<N>.rgba`: libpadvm reads them as they are) | compressed | Spike 2 measured; Spike 3 measured (the same set file and loader, mode64.so); same |
| Largest atlas | 2048 x 2048 | 4096 x 4096 | 4096 x 4096 | 4096 x 4096 | 512 x 512 | Spike 2 measured (the emulator's GL takes 4096); Spike 3 measured (the runtime read 4096 off its GL, and the CM4's V3D 4.2 takes 4096); same |
| Things alive at once | 300 | 500 | 400 | 400 | 100 | desk measured (PAD-1657: 306 alive, ~33 us a step on x86); then each platform |
| Quads drawn a frame (things + glyphs + particles) | 1500 | 3000 | 2000 | 2000 | 400 | Spike 2 measured (1500 at 30 a second); same |
| Draw calls a frame (one per atlas and blend run) | 16 | 32 | 24 | 24 | n/a | Spike 2 measured (4 to 6 for packed art, 512 still held); same |
| Drawing's part of a frame (the game's GL thread, average) | 0.3 ms | 0.3 ms | 0.2 to 0.7 ms measured | none on the game's thread but a texture upload: libpadvm draws on a thread of its own, 12.6 to 15.1 ms a frame measured (software, PAD-1675) | to measure | Spike 2 measured (0.1 ms at 300 quads, 0.1 to 0.3 at 1500); Spike 3 measured (0.07 ms at 338 quads, 0.08 to 0.09 at 150 to 170, 6.4 ms worst); PAD-1673 / 1674 / 1675 / 1676; PAD-1674 measured on Wonka (Mesa's software GL: a real GPU is faster) |
| Draw list build on the tick | 0.75 ms | 0.75 ms | in the engine step | to measure | to measure | Spike 2 measured (0.12 to 0.15 ms at 300 quads, 0.55 to 0.75 at 1500); Spike 3 measured (0.10 ms at 338 quads, 0.03 at 150 to 250); same; PAD-1674: the list is built by the step itself (no tick of its own) |
| Pictures sent to the GPU a frame (a set loads over several) | 6 MB | 6 MB | 2 pictures a frame (a 7.6 MB set in 0.25 to 0.5 s) | one frame a frame (the stage at its own size, 4 MB), the GPU scales it | to measure | Spike 2 measured (a 12 MB set took 2 frames, the worst 22 ms); Spike 3: the same runtime's limit; same; PAD-1674 measured on Wonka |
| Picture sets loaded at once | 8, up to 96 MB a set | 8, up to 96 MB a set | 1 on the GPU (one play at a time), every video mode's in memory | to measure | to measure | Spike 2: the runtime's own limits (PAD-1655); Spike 3: the runtime's own limits, as Spike 2's; same; PAD-1674: the runtime's own |
| Engine step on the machine's CPU | 2 ms | 1 ms | 2 ms | 2 ms | 2 ms | PAD-1660 on Spike 2 (desk: ~300 us on emulated ARM); then each platform; PAD-1674 on JJP: 0.03 to 0.05 ms measured on Wonka (x86 in the emulator) |
| Card space for one video mode (pictures, sounds, clips) | 128 MB | 256 MB | 256 MB | 256 MB | 16 MB | PAD-1658 / each platform |
| Sounds | 16 calls, its own music and 6 more beds (the mode sound route; not raised) | as Spike 2 | per runtime | per runtime | per runtime | PAD-1667 |

The engine itself is fixed-size (no malloc): its tables are sized from the largest
column above at compile time (`VM_MAX_*` in `vm_engine.h`: 512 things alive, 1024 placed things, 3072 draw
list entries, 96 kinds of thing, 32 phases; about 0.6 MB, kept static).

**Measured on the desk (PAD-1657)**, `tests/data/video_mode/desk_300.json` (306 things
alive: 150 orbiting, 150 on looping paths, mines, crates and shots, all colliding): a step
costs about 33 us on a desktop x86 (Windows and Linux alike), about 54 us in WebAssembly
under Node (the draw list copied out to JavaScript included), and about 300 us on 32-bit
ARM emulated under qemu, which is slower than the real chip. The Spike 2 figure is
PAD-1660's to measure, with a video mode inside a real game.

## 6 The editor's design language

The bar every editor ticket (PAD-1659, 1661-1667, 1669-1671) is held to. It uses the
app's own tokens (`app.css`) and parts (`ui.js`), so the editor looks like the rest of
PAD, not like a different program in a frame. The four mock-ups in
`docs/plans/video_mode_maker/` (shot for the gate) are the reference for it.

### Layout

```
+-------------------------------------------------------------------------------+
| toolbar 44px: mode name · phase picker · undo/redo · zoom · Play · Try on machine|
+--------------+-------------------------------------------------+--------------+
| Layers       |                                                 | Inspector    |
| 240px        |       THE STAGE (1360x768, fitted, centred)     | 300px        |
| (resizable   |       on --bg, with the safe area and bezel     | (resizable   |
|  200-360)    |                                                 |  260-420)    |
|              |                                                 |              |
+--------------+-------------------------------------------------+--------------+
| Timeline 200px (resizable 120-50%): tracks, playhead, keyframes, markers       |
+-------------------------------------------------------------------------------+
| play bar 36px: play/pause · step · restart · time · speed · frame cost · budget |
+-------------------------------------------------------------------------------+
```

- The stage is always in the middle and always the biggest thing. Docks collapse to a
  28px rail (their icon) and remember their size per user.
- Nothing jumps: panels have fixed widths while their content changes, lists keep their
  scroll on a refresh, numbers use tabular figures, and loading states hold the size of
  what will appear.
- Storyboard (phase picker) is a full-width board above the stage when opened, or a
  strip of cards in the toolbar's phase picker.

### Type

The app's faces only: `--sans` (IBM Plex Sans) for words, `--cond` (Plex Sans
Condensed) for panel headings and labels in tight places, `--mono` (Plex Mono) for
numbers in fields, the timeline's time and the frame cost. Sizes: 11px labels (upper
case, +0.06em tracking, `--ink-3`), 12px field text and lists, 13px body, 15px panel
titles, 20px empty-state headings. Weights 400, 500 and 600, nothing else.

### Spacing

A 4px grid. Panel padding 12px; between fields 8px; between groups 16px with an 11px
label above. Rows in Layers 28px; inspector fields 28px high; toolbar buttons 28px.
Radii: 6px for controls and cards (the app's most common), 10px for panels that float
(menus, the command palette), 999px for chips.

### Colour

- Surfaces: `--bg` behind the stage, `--bg-2` docks, `--panel` cards and fields,
  `--panel-2` hover, `--panel-3` pressed; `--line` / `--line-2` borders.
- Ink: `--ink` text, `--ink-2` secondary, `--ink-3` labels and hints.
- **`--accent` (amber) means "selected or active"** and nothing else: the selection, the
  playhead, the active tool, the primary button. Never decoration.
- `--ok`, `--warn`, `--err` only for budgets and checks (the budget meter goes
  `--ok` then `--warn` then `--err`); `--info` for hints and guides.
- Teams carry fixed hues on the stage overlay (hit boxes, layer dots): player `--info`,
  enemies `--err`, shots `--warn`, pickups `--ok`, scenery `--ink-3`.
- The stage itself shows the mode's own colours untouched: the editor never tints art.
- Light theme comes free from `:root.light`; every mock-up and screen is checked in both.

### Motion

Fast and quiet. 120ms for hovers and presses, 180ms for panels opening and docks
resizing, 240ms for the storyboard board; easing `cubic-bezier(.2,.75,.25,1)` (the
app's own). Nothing animates while the user drags. The stage and the player render at
60 fps on canvas; panels never re-render on a stage drag frame. `prefers-reduced-motion`
turns the panel motion off.

### Selection and handles

- A selected thing: a 1px `--accent` box at its bounds, eight 8px square handles
  (`--panel` fill, 1px `--accent` border), a round turn handle 24px above the top edge,
  the anchor as a small `--accent` cross. Multi-select: one box around all, each item
  dashed.
- Hover: a 1px `--accent-line` box, no handles.
- Snapping: guides in `--info`, 1px, with the distance in a small `--mono` chip.
- Hit boxes (toggle H): team colour, 1px, 20% fill.
- Locked things show a lock on hover and do not take a drag.

### Empty states

Every empty place says what goes there and offers the first step: an empty stage shows
"Drop pictures here, or pick a game kind" with the phase picker; empty Layers shows
"Nothing on the stage yet"; an empty timeline shows "Add a spawn wave" and "Add a
keyframe". The `Empty` part of ui.js, one sentence, one button, no illustration.

### Shortcuts

| Keys | Does |
|---|---|
| Space | Play / pause (in the editor); held while dragging: pan |
| `.` / `,` | Step one frame forward / back |
| Home | Back to the phase's first step |
| Ctrl+Z / Ctrl+Shift+Z | Undo / redo (unlimited, survives a reload) |
| Ctrl+C / Ctrl+V / Ctrl+D | Copy / paste / duplicate |
| Delete | Remove the selection |
| Arrows / Shift+arrows | Nudge 1px / 10px |
| Ctrl+G / Ctrl+Shift+G | Group / ungroup |
| Ctrl+A | Select everything on the stage |
| Ctrl+0 / Ctrl+1 / Ctrl+wheel | Zoom to fit / 100% / zoom at the pointer |
| H | Show hit boxes |
| K | Add a keyframe at the playhead |
| Ctrl+P | Phase picker |
| Ctrl+K | Command palette |
| F5 / Shift+F5 | Play this phase / the whole mode from its start (PAD-1671: as built, F5 is the phase on the stage) |
| Ctrl+H | History: every change and the versions kept (PAD-1671) |
| F6 / Shift+F6 | The next / the last panel: stage, inspector, layers, timeline |
| Right-click, the Menu key, Shift+F10 | The menu of what is under the pointer, or of what is picked (PAD-1671) |
| ? | The shortcut sheet |
| Left Shift / Right Shift / Space / Enter | While playing: left flipper / right flipper / Action / Start |

### The mock-ups

Static HTML in `docs/plans/video_mode_maker/`, linking the real `app.css` so the tokens
and fonts are the app's own, with original placeholder art drawn in SVG:

- `stage.html`: the editor with Night Harbour's chase phase selected on the stage.
- `phases.html`: the storyboard and the game kind picker (all 18 kinds and the empty phase, grouped).
- `timeline.html`: the boss phase with its timeline open, keyframes and spawn waves.
- `play.html`: the mode playing in the app, with the play bar and the budget meter.

`scripts/shot_pad1654.py` shoots them in dark and light.

## 7 The ticket map

Merge order runs in waves; a ticket may start when everything it waits on is on main.
Status is kept current here as tickets land.

| Wave | Ticket | What | Waits on | Status |
|---|---|---|---|---|
| 0 | PAD-1654 | This plan, the format and its schema, the design language and mock-ups | - | released (v1.641.0) |
| 1 | PAD-1655 | Spike 2: a mode draws moving pictures on the glass every frame (the risk of the epic; measures the Spike 2 budgets) | - | released (v1.645.0; its budgets are in section 5) |
| 1 | PAD-1656 | Mode SDK: held buttons, mash and alternate rates; screen-game state | - | queued |
| 1 | PAD-1657 | The engine: one C core, native and WebAssembly; the compiler from this format | PAD-1654 | released (v1.646.0) |
| 1 | PAD-1658 | Pictures: sprite sheets, animations, backgrounds, atlases, the cost report | PAD-1654 | released (v1.643.0; Spike 2 card cost checked by PAD-1679, v1.644.0) |
| 2 | PAD-1659 | In the app: play it at 60 fps with keyboard or gamepad | PAD-1657, 1658 | released (v1.647.0) |
| 2 | PAD-1660 | Spike 2: a video mode plays inside a real game | PAD-1655, 1656, 1657, 1658 | released (v1.660.0) |
| 3 | PAD-1661 | Editor: the stage, the layers and the inspector | PAD-1659 | released (v1.648.0) |
| 3 | PAD-1667 | Sound: music per phase, effects on events | PAD-1659 | on its branch |
| 3 | PAD-1668 | In the pinball game: how it starts, what it pays | PAD-1660 | queued |
| 3 | PAD-1669 | Try it on the emulator; the app-machine match check | PAD-1659, 1660 | queued |
| 3 | PAD-1672 | Every Spike 2 title | PAD-1660 | done, waiting to ship (`pad1672_video_modes_every_spike2_title.md`) |
| 3 | PAD-1673 | Spike 3 | PAD-1660 | queued |
| 3 | PAD-1674 | JJP | PAD-1660 | done, waiting to ship (`pad1674_video_modes_on_jjp.md`) |
| 3 | PAD-1675 | Spooky | PAD-1660 | done on its branch: every Unity title, Rick and Morty (P-ROC) and Looney Tunes (Godot) play, proven; pinHeck and Alice Cooper cannot (`pad1675_video_modes_on_spooky.md`) |
| 3 | PAD-1676 | Chicago Gaming remakes (dots) | PAD-1660 | done (the dots renderer, the app's Dots view, Medieval Madness) |
| 3 | PAD-1695 | The other CGC remakes | PAD-1676 | done, waiting to ship: Attack From Mars, Monster Bash, Cactus Canyon (`pad1695_cgc_video_modes_other_remakes.md`) |
| 3 | PAD-1677 | Spike 1, American, Dutch, Pinball Brothers, Barrels of Fun | PAD-1660 | done, waiting to ship: every title plays and pays in the emulator; Alice is a wall (`video_mode_other_makers.md`) |
| 4 | PAD-1662 | Game kinds 1: chase, thrust, aim, boss; and from the survey defend, catch, runner, lander, route; the phase picker and the kinds' inspector pages | PAD-1661 | done, waiting to ship |
| 4 | PAD-1663 | Game kinds 2: mash, alternate, tug, rhythm, sequence, dodge, shield; and from the survey timing, pick | PAD-1661 | queued |
| 4 | PAD-1664 | Editor: storyboard, cutscenes, timeline with keyframes | PAD-1661 | done, waiting to ship (format 3) |
| 4 | PAD-1666 | HUD and feel | PAD-1661 | done, waiting to ship (format 4) |
| 5 | PAD-1665 | Rule cards | PAD-1662, 1663 | queued |
| 5 | PAD-1670 | Starter games, guide page, limits page | PAD-1662, 1663, 1664, 1666, 1667, 1668 | queued |
| 6 | PAD-1671 | The professional finish pass | PAD-1665, 1669, 1670 | done, waiting to ship (the checklist, each line proven, is section 9) |

Format changes: a ticket that needs a field this format lacks adds it in its own
branch with a format bump, a migration, a frozen fixture and its rows in section 3, in
that order; two tickets that bump at once take numbers in merge order.

## 8 Decisions

- **One schema file, loaded by the app and the tests**, with a small validator in the
  app for the keywords it uses (the app ships its own Python, without jsonschema). The
  test proves the schema uses no keyword the validator does not understand, and, where
  jsonschema is installed, that both agree (checked by hand on this branch: 21 of 21
  broken documents judged the same).
- **Any change bumps the format**, with a migration and a frozen fixture per step,
  rather than "unknown fields ignored": a silently dropped field is worse than a plain
  refusal.
- **Ids unique per list**, things and values sharing one namespace, rather than unique
  across the whole document: a picture and its thing naturally share a name.
- **Fixed-point engine state** for bit-identical draw lists on x86, ARM and WebAssembly.
- **Words are glyph quads** baked from the document's fonts, so backends draw only quads
  and boxes and text measures the same everywhere.
- **No blending between steps**: the frame at step N is the same picture on every
  screen, which the match check needs.
- **Dot-matrix screens show a 4:1 band** of the stage rather than a squashed whole.
- **Seven kinds added from the survey** of real machines (`timing`, `defend`, `catch`,
  `runner`, `lander`, `route`, `pick`), split between PAD-1662 and PAD-1663, rather than
  leaving them to rule cards: each is used by several shipped games.
- **Not kinds:** pinball inside pinball and free 2D movement, each from one poorly rated
  90s game; a `custom` phase can still build them.
- **The survey's lessons are format fields**, not editor advice: short adjustable
  length, a pay floor, decline and cash-out, fixed or per-play layouts, levels, the
  hidden extra ball, flawless and leftover pay.
- **The engine's input is one word a step** (three buttons held, and the host's "the
  clip ended"), so a recorded run is one byte a step and replays anywhere; the engine
  finds presses and releases itself, and PAD-1656's rates come from the same edges.
- **A chase's lanes are rows** across the lowest background layer, with left up and right
  down: the document's things scroll in from the right along the sea, so rows are what a
  spawn's `lane` can mean. A top-down chase would want columns: that is a field to add
  (with a format bump) when a kind needs it.
- **Win before lose on the same step**, and a clock that runs out with no condition met
  loses the phase.
- **A key without a handle has it a third of the way to its neighbour** (PAD-1664), so an unhandled motion segment
  is a straight line travelled at the pace its ease says; a cubic with its handles on its ends would ease in and out
  by itself, and a "linear" key would not be.
- **Scrubbing replays from the phase's start with nothing pressed**, through snapshots a second apart, rather than
  interpolating a recorded run: what the timeline shows is the game, so a key's effect on collisions and spawns is
  seen too.
- **Outline, shadow and gradient are baked glyph variants** (PAD-1666): an outline glyph and a ramp glyph per letter,
  tinted, rather than offset copies of the fill or a backend shader: two to four quads a styled letter, any colours,
  the same on every backend.
- **A preset is applied once**, not kept live: it writes the looks into the document, so the maker's changes after it
  stay and a later preset is a new step, not a theme that overrides.
- **The HUD and its effects are on the engine's list, inside the machine's quad budget**, each switchable and costed,
  rather than a second layer a backend draws.
- **The machine's limits stand** (PAD-1671): the finish pass asked for a 100-phase, 2000-thing project at 60 fps,
  and the engine holds 32 phases and 1024 placed things. The limits are the machines' memory, in every runtime
  built so far, so they were not raised for the editor's sake: speed is proven at the engine's capacity, and a
  bigger file opens, says what is too big and can be cut down (section 9).
- **A step is written before its document** (PAD-1671), so a kill between the two leaves a history that still
  leads to the file; the other order lost every undo.
- **Going back to a version is one more step**, not a rewind: the history is never cut, and going back can be
  undone like any change.
- **F5 plays the phase on the stage, Shift+F5 the whole mode** (PAD-1671): the plan had them the other way
  round, but the editor shipped with F5 on the phase and that is what a maker tuning a phase presses most.
- **Pictures without a file yet are drawn as placeholders** the size of their hitbox, and
  fonts use monospace placeholder metrics, until PAD-1658 packs the real atlases and
  glyphs; the compiler takes both as inputs, so nothing in the engine changes then.

## 9 The finish pass (PAD-1671): the checklist, each line proven

One pass over the whole editor against section 6, after its parts existed. Everything found was fixed in the same
ticket. Two scripts are the proof and stay in the repo: `scripts/proof_pad1671.py` drives the running app through
each line below and writes `pad1671_proof.json` (the numbers here are that file's, from the final run), and
`scripts/hallway_pad1671.py` is the hallway sitting. `scripts/shot_pad1671.py` shoots every editor screen at any
window size, scaling and theme, with an audit of what runs off the window, what is cut by its own box and which
settings have no hover help. `tests/test_video_mode_finish.py` holds what lives in Python.

| # | The line | How it was proven | Result |
|---|---|---|---|
| 1 | Every screen from 1280x720 to 4K, at 100, 150 and 200 percent | 12 screens shot and audited at 1280x720, 1920x1080 and 3840x2160 at 100%, 1920x1080 at 150% and 2560x1440 at 200% (both 1280x720 in page pixels), 4K at 150% and at 200% | Nothing off the window or cut at any of the seven. Before: at 1280x720 the toolbar ran off the right edge (zoom, commands, shortcuts, Style and Play could not be reached), the player's bar lost Save, Replay and the frame cost, the empty timeline's two buttons hung below the dock |
| 2 | Dark and light | All 17 screens shot in both | Clean in both; the new parts are drawn with the app's tokens |
| 3 | No layout jump on any state change | The frame's 15 boxes (toolbar, docks, stage, timeline, status bar, the toolbar's right cluster) measured before and after 21 state changes: picking, saving, undo, History, palette, sheet, phases, playing, zoom, a menu | None moved by a pixel |
| 4 | Every action by keyboard, listed in a sheet (press ?) | A sitting with the keyboard only, 31 steps: F6 round the four panels, Tab and arrows, the menu by Shift F10 walked with the arrows, Ctrl K, History, a version kept by typing, the phase picker, the storyboard, a keyframe, F5 and Shift F5 | All 31 pass; the sheet lists every key the editor takes. New: Layers walk with the arrows (Space hides, Enter goes to the settings), menus walk with the arrows, Shift F5 plays the whole mode, Ctrl H opens History, closing the sheet gives the keys back |
| 5 | A command palette | Ctrl K; it gained History, Keep this version, Play the whole mode, the three docks, Bring art in, Done | Runs a command by name in the keys-only sitting |
| 6 | Right-click menus everywhere a thing can be clicked | A right-click on 13 kinds of target: a thing, the empty stage and a HUD part on the stage; a layer, a HUD part and an asset in the docks; a keyframe, a spawn wave and a marker on the timeline; a phase card and an end on the storyboard; a mode and a picture on the mode's page | Each opens its own menu (before: none anywhere). The Menu key and Shift F10 open the same menu for what is picked |
| 7 | Files dropped from Explorer onto the stage and the assets | Two pictures dropped on the stage, a numbered run and a text file on Assets, a text file alone | On the stage each picture becomes a thing where it was dropped, picked, as one undo step; a numbered run comes in as one animation; what is not art is named and left out; nothing usable is refused in words with nothing changed. Before: the stage said "Drop pictures here" and a drop did nothing |
| 8 | Empty, loading and error states with a way forward | The empty stage, Layers, Assets, timeline and History read; a refused change; a mode too big for a machine | Each says what goes there and offers the first step; a refused change is put back and says why and that nothing is lost; see line 11 for the too-big file |
| 9 | Hover help on every setting | The audit lists every input and select with no help of its own, on every screen | None left (about 110 gained their own words; a numeric field says what it is, then how to scrub it). Buttons whose label did not say enough gained help too |
| 10 | Focus rings | Tab pressed 140 times through the editor; each stop's ring read from its computed style | 140 stops over 54 kinds of control, every one with a ring. The stage, layer rows, number fields and the rails were strengthened to the app's 2px accent ring |
| 11 | A 100-phase, 2000-thing project opens in under two seconds and edits at 60 fps | See "Big projects" below | Opens in 0.08 s at worst over nine opens; dragging runs at 80 frames a second, worst gap 15.6 ms |
| 12 | Crash safety: kill the app mid-edit, nothing lost | The app's process killed (not closed) during a run of edits, then started again on the same project; and `test_killed_mid_edit_nothing_saved_is_lost`, eight kills of a process editing flat out | In the app: 25 edits had been reported saved, the file held 26, the history held every step and walked back to the start. See "Crash safety" below for what was wrong |
| 13 | Version history of a mode with restore | Five edits, one click back to the second and forward to the fifth, a version kept, the mode wrecked, the version gone back to, that undone, then all the way back | Every document matched what it had been at that point |
| 14 | The hallway test | See "The hallway test" below | The boat chase built in 2.2 minutes of clicks, keys and dropped files, 22 steps, and won |

### Big projects

The engine holds 32 phases, 1024 placed things and 96 storyboard cards (`vm_engine.h`): that is the biggest mode
any machine can run, so it is the project the speed was measured on (32 phases of 32 things). A 100-phase,
2000-thing file is more than a machine holds and cannot be drawn; it is measured for opening, and for what the
editor does with it.

| | Night Harbour | 32 phases, 1024 things | 100 phases, 2000 things |
|---|---|---|---|
| Edit pressed to the editor ready, three opens | 0.06, 0.06, 0.06 s | 0.08, 0.06, 0.06 s | 0.07, 0.06, 0.06 s |

On the 1024-thing mode: a thing dragged for three seconds drew 240 frames, 80 a second,
the average gap 12.4 ms and the worst 15.6 ms, the editor's own work
0.36 ms a frame; a change (a nudge, from the key to Saved: checked, compiled, the step and the
file written and synced) took 86 ms; picking another thing redrew the panels
in 8 ms and changing phase in 8 ms.

The 100-phase file used to leave the editor dead, with one raw line on the stage ("Failed to fetch dynamically
imported module"). It now opens
(in 0.09 s) onto a note on the stage that says the stage cannot draw it yet, what is too big (100
phases against 32, 2000 placed things against 1024, 102 cards against 96) and that everything else still works.
It can be cut down in the editor: a mode that does not compile takes changes (it could otherwise never be made to
fit), and the stage came back when it was cut to 30 phases (0.39 s for that change). A mode that
compiles is still never let slip into one that does not.

### Crash safety

What was wrong: a change wrote the document first and its undo step second. Killed between the two, the file led
nowhere in the history, and the next open threw the whole undo history away; a history line cut short by the kill
did the same. Now the step is written before the document, both are synced to the disk, opening looks the file's
fingerprint up among every step (so the cursor lands where the file really is, and the step being saved is a redo
away), and a torn last line is dropped rather than the history. The document itself was already swapped in whole.

### Version history

`core/video_mode/versions.py`: a version is the whole document kept beside the mode (`.versions/`), by hand with a
name, or by the app each time the editor opens a mode that has changed since the last one (the newest 20 of the
app's own are kept; one kept by hand stays until removed). History (the clock, Ctrl H) lists the versions and every
change, newest first; a click on a change goes back to just after it in one move, and Go back on a version puts it
in as one more step, so Ctrl Z undoes going back. A shared modes file carries neither the undo history nor the
versions: they are the maker's working files (it used to carry the history).

### The hallway test

The reference's boat chase, built from the Night Harbour starter in one sitting in the app, with clicks, keys and
two picture files dropped from a folder: New video mode from the starter; the first-run tour read; a health pickup
and a torpedo dropped onto the chase, given their teams, a mover and spawn waves; a Mash, a Quick dodge and an Aim
and fire phase (Action held, a sight steered, heat that locks it out) put in on the storyboard between the boss
and the charge; the aim phase named; the result kept as a version. Then the whole mode was played from its start by
the engine's test player, natively and in the app: won on both, 5517 steps, score
40100, the same draw list hash (7be9835168ce44d5). 16 undo steps, no page
error.

Every stumble, and what was done about it:

| The stumble | What it was | Now |
|---|---|---|
| One Ctrl Z took back two changes | The mode page's undo keys were a hook below the page's early returns, so its listener stayed on while the editor was open: the page undid, then the editor undid again (on main since the page gained undo) | One Ctrl Z, one step (`proof_pad1671.py undo`, run against main and the branch) |
| A thing added, then Ctrl Z: the inspector broke and the editor stopped answering | The step back took away the picked thing, and the panels drew once more with the old selection while the pictures loaded | The selection is cut to what is still there before anything draws |
| A thing clicked in Layers, Delete pressed: a spawn wave vanished instead | The wave just added on the timeline kept the Delete key | The last thing clicked owns Delete |
| "dodge" typed in the phase picker, Enter: a Chase was added | The kind listed first was the one picked, and Chase's description says "dodge" | The kind whose name matches what was typed is picked, in both pickers |
| A picture dragged in from a folder did nothing, though the stage says "Drop pictures here" | No drop handler | Line 7 |
| The shortcut sheet closed and the keys did nothing until the stage was clicked | Focus was left on nothing | Closing it gives the keys back to the stage |
| At 1280x720 there was no Play button | The toolbar ran off the edge | Line 1 |
| The mode's name read "Night ..." on a wide window | The name gave way before anything else | The name keeps its room; the switches fold first |
| "Add a spawn wave" and "Add a keyframe" could not be clicked on an empty timeline | They hung below the dock's edge | One compact line that fits the smallest timeline |
| New video mode opened with its starter cards as a heap of bare pictures and run-together words | The cards' styles were in the Modes tab's stylesheet, which the Video modes tab never loads (found by David at the gate: the pair was shot and not looked at) | The cards bring their own stylesheet, whichever tab draws them |
| A file too big for a machine opened onto a dead editor and a raw error | A mode that does not compile sent the page no engine and no stage size | "Big projects" above |
