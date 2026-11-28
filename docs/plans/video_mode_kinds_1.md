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

## The editor (run 2)

6. **The picker**: Ctrl P, the Phase button beside the phase list, and the empty stage's "Pick a game kind" open
   it; the kinds grouped, each card with its blurb and what the left flipper, Action and right flipper do; arrows
   and Enter pick. `vmodes.edit_add_phase(kind)` merges the starter (`kinds.add_phase`), draws its art into the
   mode's folder (`kinds.write_files`: `art_placeholder`, and PAD-1663's own files) and saves it as one undo
   step; a new mode's untouched empty phase gives way to the first kind picked. `vmodes.new_mode(title, kind)`
   makes a whole mode of one kind.
7. **The kind's page** (`webui/static/js/tabs/vmodes_kinds.js`): with nothing selected the inspector shows the
   kind's settings from the catalog in plain words (numbers two to a row, choices, things, meters, music, the
   sight's way, weak points, attacks, pads, fixed forks; the rarely needed ones behind "more settings"), the
   difficulty curve drawn with the engine's own easing, and how the phase is won and lost.
8. **Proof in the app** (`scripts/shot_pad1662.py --timing`): each of the nine built from the picker in a new
   mode, about 0.3 s from the click to a playable phase; lost with nothing pressed and won by the engine bot's
   inputs in the app's own player, ending on the native engine's hash. Shots: the picker, the boss page, a lander
   playing (before: main said lander phases do not play).

## On the machine (run 2)

9. `tools/spike2_emu/modes/sdk/vm_test_mode.c`: a test mode linking the engine and its bot, loading a pack and a
   picture set from `/dump` (`scripts/pad1662_godzilla.py` makes both, the set naming each atlas `a<n>` and
   drawing the placeholder font the way the app does), stepping 60 times a game second and drawing every
   draw-list entry with `pm_gfx_*`; it logs the native runner's END line. It is a test instrument: PAD-1660
   builds the real runtime (entry from a shot, the buttons, pays) and can start from its draw-list adapter.
10. `tools/spike2_emu/modes/newbuild/vmkindjob.sh`, through `rigbatch.sh`, on Godzilla LE 1.16 (stock, the
    library's newest; PAD-1655 proved the drawing on it): 18/18 pass, every kind won by the bot and lost with
    nothing pressed, each ending on exactly the native engine's steps, score and draw-list hash, no picture
    missing. Rig 2's stale `dump/ballfeed.off` was parked out of the batch (the job fails fast on it).
