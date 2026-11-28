# Video mode rule cards (PAD-1665)

Epic: the video mode maker (PAD-1654, `docs/plans/video_mode_maker.md`). Freedom past the game kinds without code:
cards that say "when this happens, then do that", a custom phase made of nothing else, and a documented step hook
in the C SDK for those who want code of their own.

## What a card is

A phase's `rules` is a list of cards (format 6). A card:

```json
{"when": {"event": "touch", "a": "basket", "b": "apple"},
 "then": [{"do": "score", "value": 100}, {"do": "remove", "on": "b"}, {"do": "change_value", "target": "caught", "value": 1}]}
```

`off: true` keeps a card without playing it (the editor's eye switch). Up to 64 cards a phase, 8 steps a card.

### When (the event)

| Event | Fields | Runs |
|---|---|---|
| `touch` | `a`, `b`: things | once for each pair of an `a` and a `b` that start to overlap (their hit boxes); not again while they stay overlapped. Hidden things never touch |
| `value_crosses` | `a`: a value, `dir` (`up`/`down`), `value`: the level | once each time the value passes the level: from under it to at or over it going up, from over it to at or under it going down |
| `timer_ends` | `a`: a timer | the step the timer reaches 0 |
| `pressed`, `released` | `button` | the step the button goes down, or up |
| `held` | `button`, `value`: seconds | `value` 0: every step it is held (moving a thing); more: once a hold, when it has been held that long |
| `mashed` | `button`, `value`: presses | when it has been pressed that many times within a second; it counts again from nothing after |
| `leaves_screen` | `a`: a thing | as one of them leaves the stage: wholly off it and moving away (one spawned above the stage and falling has not left), or at the end of a path that does not loop |
| `phase_starts` | | once, on the first play step (after the title card) |

### Then (the steps)

| Step | Fields | Does |
|---|---|---|
| `add_health` | `value` | adds (or with a minus, takes) health; a take counts as a hurt (the event, the burst, a small shake) |
| `score` | `value` | adds to the mode's score (a minus takes off, never under 0) |
| `spawn` | `target` (a thing), `at` (`a`, `b`: on the card's thing; `xy`: at `x`, `y`), `count` (1 to 8), `spread` | makes new things; `spread` puts each up to that many px left or right, from the play's seed |
| `remove` | `on` (`a`, `b`, or `all` with `target`) | the thing is gone (no points: score on the same card). The player, a boss or a sight is never removed: its kind needs it |
| `move` | `on`, `x`, `y` | moves it by px, kept on the stage |
| `animate` | `on`, `animation` | plays one of its picture's animations from now |
| `sound` | `target` | plays a sound (the mode's sound rules: `docs/plans/video_mode_maker.md`, "Sound") |
| `shake`, `flash` | `value` (px), `colour` | the camera shakes, the stage flashes (both follow the mode's effect switches) |
| `change_value`, `set_value` | `target`, `value` | a value changed or set, kept inside its range; a timer set starts counting down |
| `go_to` | `target`: a phase | straight to the storyboard's card for that phase |
| `win`, `lose` | | ends the phase, won or lost, this step |

`a` and `b` are the card's own two things: a touch card's two, or (for `remove`, `animate`, `spawn ... at a`) the
thing a leaves-the-screen card saw go.

### Numbers: values gain a timer

A value is a `meter` (fills and drains, reset each phase), a `counter` (kept for the whole mode) or, new in format
6, a `timer`: seconds that count down by themselves from its `start`, reset each phase, stopped at 0 until a card sets
it again. The engine keeps every value as 16.16, so a value is at most 32,767 (the compiler now says so in words; a
counter with no `max` used to overflow it). Any value can be shown on the HUD (a `counter` or `meter` part naming it).

### The custom phase

The game kind that starts empty (`kinds.py`, group "Your own"): its only setting is `health` (lives the HUD shows and
cards take; 0: the player thing's own health, or none). It does nothing by itself: unlike the other kinds that have
no steering of their own, it does not slide its player with the flippers, so the flippers are free for the cards.

## How the engine plays them

`engine/vm_rules.c`, included by `vm_engine.c`. Two tables after the particles (pack version 6): cards
`[event, a, b, button, value, dir, act0, nact]` and steps `[do, target, on, value, x, y, spread, extra]`; a phase
record names its first card and count. Each play step, after the things have moved and before they collide:

1. timers count down; one that reaches 0 has ended this step;
2. every card whose event happened is queued with what it happened to, **at most 128 runs a step** (more are
   dropped and counted in `rules_dropped`);
3. the values are noted as this pass saw them: a crossing is between two passes, so a value a card changes is seen
   crossing by the next step's pass, never this one's;
4. the queued runs do their steps in card order (a thing a step works on must still be the one the card saw: a slot
   freed and taken again is not).

So a step's work has a ceiling whatever the cards say, nothing a card does can make it run again within the same
step, and the same cards, seed and buttons give the same draw list on every machine. Documents without cards play
exactly as before (every golden of the earlier tickets is unchanged).

A touch pair is remembered as one bit per touch card on each thing (32 touch cards a phase at most). A thing a
leaves-the-screen card watches goes the moment its picture is wholly off the stage and moving away; any other keeps
the old rule (gone 256 px past the edge), so a missed apple costs a life as it vanishes, not a second later.

## The budget check

`rules.loops(doc)` runs with the compiler (so the editor refuses the change that makes one, with the message in its
status line and under the cards), before anything is played. It names, in plain words, the cards that would spawn
without end:

- a touch card that spawns on its own toucher something that touches it again, alone or in a ring of cards
  ("Card 6 spawns without end: each apple spawned lands on the basket and touches it, which runs the card again, a
  new one every step until the machine is full (300). Spawn it somewhere else, or remove the basket on the same
  card.");
- a leaves-the-screen card whose spawns leave again, more each time ("brings 2 more, so they double and double") or
  at once (spawned where the last one left, off the stage);
- a card held with no hold time that spawns: 60 a second.

What it cannot see from the cards alone (two things that only meet because of where they fly), the engine's ceiling
of 128 runs a step and its table of things keep bounded, and the player's things meter shows against the machine.

## The C SDK's own step

`vm_set_step_hook(fn, user)`: a function of the maker's own called every play step of a custom phase, after its
cards, with calls that keep the engine's bounds (`vm_spawn_thing`, `vm_remove_thing`, `vm_add_points`,
`vm_set_value`, `vm_end_phase`, `vm_button_held`, `vm_button_pressed`). Written up in
`tools/spike2_emu/modes/sdk/MODE_SDK.md`, "A video mode's own step". The app's player cannot run a maker's C, so
there a custom phase plays its cards only.

## The editor

`webui/static/js/tabs/vmodes_rules.js`, in the phase inspector under "How it ends":

- **Rule cards**: each card a "When" with what it waits for (a picker with plain names: "Two things touch", "A
  timer runs out") and the sentence it makes, its pickers in place ("[basket] touches [apple]"), then its steps the
  same way ("Spawn [1] [apple] [at a place] x [680] y [-30] spread [560]"), "And then…" for another. Each card can
  be moved up or down, copied, turned off and taken out. The wording comes from `rules.catalog()` (served with the
  kinds), said once.
- **Numbers**: the mode's counters, meters and timers: a name (renaming carries through the cards, the HUD and the
  phases' settings), its kind, its start, an eye that puts it on the HUD or takes it off, and a trash.
- The command palette has "Add a rule card", "Add a counter", "Add a meter" and "Add a timer"; every change is one
  undo step, checked and saved as all the editor's changes are.

## Proved by

- `tests/test_video_mode_rules.py`: a golden replay for every event and every step (24 cases), each held to what
  it must do to the step (the events, sound cues and draw lists it makes) and to its hash on the native engine and
  on WebAssembly; a card turned off; the cards' checks in plain words; the budget check's four ways and steady cards
  that pass; the 128-run ceiling with 200 things touching at once; 200,000 random steps of apple catch inside the
  engine's bounds; the step hook built from C and played; apple catch won by the bot and lost with no buttons, the
  same on both engines; the custom kind in the picker, starting empty.
- `scripts/shot_pad1665.py` in Edge: apple catch made **by hand in the app** from the picker's empty custom phase and
  two imported pictures: the two things made and the basket placed through the editor's edit path, then by clicks,
  picks and typing only, a timer and a counter in Numbers (renamed, started, the counter put on the HUD) and the five
  cards. The saved mode has exactly the example's cards and values (`rules.apple_catch`), plays natively to the
  example's hashes (the bot wins with 3,100, no buttons loses), and the app's player replaying the bot's buttons ends
  on the same hash (8e5180eb57f031ca, fonts baked as the app bakes them). A sixth card that spawns an apple on the
  apple it touches is refused at once with the budget check's message.
- `scripts/proof_pad1665_rig.py --slot N` on James Bond LE 1.06 (hidden, muted): apple catch as a C code mode, the
  engine built for the machine under mode.so's rules, stepped once a tick: see "Emulator" below.

## Emulator

2026-11-28, rig 3, James Bond LE 1.06, hidden and muted: the engine (with `vm_rules.c`) built by Try it for the
machine as the `vmcatch` code mode, stepped once a tick.

| Play | Machine | Native (this PC) |
|---|---|---|
| the bot's buttons | won, 3,100 (31 caught, none missed), 1,950 steps in 32,480 ms, 907 card runs, none dropped, hash `2bbe786c80e3f087` | won, 3,100, 1,950 steps, hash `2bbe786c80e3f087` |
| no buttons | lost, 200 (2 fell into the basket), 3 hurt, 567 steps in 9,448 ms, hash `786b1e889206e816` | lost, 200, 567 steps, hash `786b1e889206e816` |

The same draw lists step for step on the machine's ARM build as on x86 and in WebAssembly: the game made of cards
plays the same in the emulator. The test suite's sanitizer fuzz (`test_cards_fuzz_under_the_address_and_undefined_behaviour_sanitizers`,
gcc in WSL) plays apple catch and every golden case's cards on random buttons under ASan and UBSan.
