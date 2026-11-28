# PAD-1662: video mode game kinds 1

Epic plan: [video_mode_maker.md](video_mode_maker.md) (PAD-1654). This ticket: chase, thrust flight,
aim and fire, boss, and from the survey defend, catch, runner, lander, route. PAD-1663 does the other
seven and `pick`, adding its entries to the same catalog.

Done when (the ticket's words): each kind is built from the picker in under two minutes in the app,
plays to a win and a loss in the player, has a golden replay test, and one of each plays in the emulator
on Godzilla.

## What is built

1. **The engine plays every one of the nine** (`engine/vm_engine.c`; the plan's "How the kinds play
   today" says how each plays). New: `aim`, `defend`, `catch`, `runner`, `lander`, `route`; the chase's
   jump; the boss's phases of its own; the screen-clear bomb; the `accuracy` and `landed` conditions; a
   difficulty curve on the ramp. A kind can end its phase itself (`kind_won`, `kind_lost`: a landing, too
   many through). Night Harbour's golden replays are unchanged hash for hash, so nothing that played
   before plays differently. Old kinds' speeds are now range-checked at load (a broken pack with a
   negative steering speed used to throw the boat off the stage).
2. **Format 2** of the document: `jump`, `jump_s` (chase), `ramp.curve`, `fire_per_s` (aim),
   `fall_speed` (catch). `MIGRATIONS[1]` and `tests/data/video_mode/format_2.json`. The pack is version 2
   (a phase is 22 words: `ramp_curve`, `bomb_button`, `bomb_uses` at its end).
3. **The kind catalog** `core/video_mode/kinds.py`, shared with PAD-1663: per kind its label, picker group,
   blurb, button words, the inspector's settings in plain words (type, range, default, help), and a
   starter that drops in a playable phase with placeholder art (`art`: a drawing per picture, made by the
   app, never game content). `add_phase(doc, kind)` and `new_doc(kind, slug, title)`.
4. **The test bot** plays all nine (`engine/vm_bot.c`): it sees only what a player sees (the route's
   closed way once it shows, the runner's hazards by their speed and height).
5. **Tests** `tests/test_video_mode_kinds.py`: for each kind a frozen golden win (the bot) and loss (an
   idle player) in `tests/data/video_mode/kinds/`, native = WebAssembly; the live starters won and lost;
   the inspector page against the schema; each new rule by its events; random buttons, broken packs and
   the sanitizers (Linux) over every kind.

## What is left (next runs)

1. **The picker and the inspector pages in the editor** (`webui/static/js/tabs/vmodes_edit.js`,
   `webui/tabs/vmodes.py`): `vmodes.kinds()` serves `kinds.catalog()`; "Add a phase" (Ctrl+P, the empty
   stage's button) opens the picker grouped by `group`; picking calls `vmodes.add_phase(kind)` which runs
   `kinds.add_phase`, draws the starter's `art` into the mode's art folder and commits as one undo step;
   "New mode" offers the kinds too. The inspector shows the selected phase's page from `settings`
   (choices, scrubs, thing and value pickers, the sweep path's and pads' handles on the stage), the
   difficulty curve (speed_from, speed_to, curve, drawn as a small curve), and how it ends (win/lose
   rows from `kinds.ENDS`). Before shots first (main's editor: empty stage, phase dropdown), after shots
   of the picker and two inspector pages.
2. **Placeholder art drawing**: `core/video_mode/art_placeholder.py` draws each `art` spec (shapes named in
   `kinds.py`: gradient, waves, boat, plane, capsule, crate, heart, rocket, bar, pillar, saucer, diamond,
   stars, hills, ring, fortress, orb, tiles, figure, blob, basket, star, rock, ground, lander, cart) with
   PIL at the picture's frame size.
3. **Godzilla**: no mode runs the engine on Spike 2 yet (PAD-1660 is queued, waiting on PAD-1656). The
   proof here is a test mode beside `tools/spike2_emu/modes/sdk/gfx_test_mode.c` that links
   `vm_engine.c` and `vm_bot.c`, loads a pack and a `.padgfx` set (`plugins/stern/gfx_set.py`
   `placeholder_atlas`) from `/dump/`, plays it with the bot, draws `e.list` through `pm_gfx_quad` /
   `pm_gfx_box`, and logs the engine's events and final hash to the rig log, so each kind's machine run
   is compared with its native golden. Built with `build_mode.sh`, run on Godzilla Premium 1.16 in a real
   game as PAD-1655 did, one rig job per kind through `rigbatch.sh`.
