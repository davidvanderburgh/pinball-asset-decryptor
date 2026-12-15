# PAD-2130: handicap and difficulty for custom modes on JJP, Spooky and Pinball Brothers

David (Phase 2 of the cross-maker parity survey): Stern games get a per-player handicap and
GAME DIFFICULTY presets (plugins/stern/handicap.py). JJP, Spooky and Pinball Brothers games
should get the same, as rows an operator can change on the machine.

## What it does

Handicap and difficulty change our custom modes only, never the game's own rules. Each time one
of our modes starts, its values are scaled for the player who is up:

- `seconds` (not on a mode with no clock), `ball_save` and the multiball save: times the time
  share.
- `complete` and a `start_count` above 1: times the count share (200% less the time share).

| Handicap | -3 | -2 | -1 | 0 | +1 | +2 | +3 |
|---|---|---|---|---|---|---|---|
| time share | 70 | 80 | 90 | 100 | 110 | 120 | 130 |

| Difficulty | Very Easy | Easy | Medium | Hard | Extra Hard |
|---|---|---|---|---|---|
| time share | 125 | 110 | 100 | 90 | 75 |

The difficulty shares match Stern's DIFF_TIMER_PCT and DIFF_COUNT_PCT. Both rows multiply:
`max(1, (n * th * td + 5000) / 10000)`. A 0 stays 0, and a ball save is at most 120 s. The
reference is `tools/jjp_emu/mkjjpmodes.py level_scale`, and every runtime must agree with it.

Keys (shared by all three makers' mode files):

- title.cfg `handicap = on | off | <p1> [p2 p3 p4]`: a row for each of 4 players, -3 to 3.
  Off by default.
- title.cfg `difficulty = on | off | very_easy | easy | medium | hard | extra_hard`: one row
  for every player. Off by default.
- mode `use_handicap = no`: the mode always plays as written.

Stern asks each player to pick a handicap with the flippers before their first ball. Here the
level is a row the operator sets for each player. That works the same way on every maker and
needs no new screen in a game.

## Where the operator changes them

- **JJP**: rows on the CUSTOM CODE page (PAD-2019), under a HANDICAP heading after STOCK GAME.
  A title whose menu builds no page plays the title.cfg levels. Done in this ticket's first
  run: runtime, checker, Modes editor, Service menu tab, MODES.md, tests and rig proof.
- **Spooky and Pinball Brothers**: no game on either has an operator menu we can add to:
  - Unity can only add choices to a game setting that already exists (START BUTTON HOLD,
    PAD-1623).
  - Godot and P-ROC have no menu hooks.
  - PB's FreeWPC-derived game has no service menu we know of.

  So each gets a page of our own, drawn by our runtime. In attract (no game running), holding
  both flipper buttons for 5 s opens it. The left flipper moves to the next row, the right
  flipper changes the value, and both together (or 20 s with no press) save and close. It is
  kept in a file beside the game's own settings:
  - Unity: `staticVars.safe_location`
  - Godot: `user://`
  - P-ROC: beside `config/`
  - PB: `$PADVM_DIR`

  Later Phase 2 tickets (PAD-2131 to 2139) add their rows to the same page.
  - PB already has a menu struct and drawing (pbmodes.h struct menu, pb_menu_share).
  - Unity and Godot draw it as our panel. P-ROC draws it as DMD text.
- **pinHeck** (PIC32): no file system, no known setting table or NVRAM layout, and no menu
  hook. It plays the levels title.cfg names, and the editor says so.

## Collisions with PAD-2131 to 2139

- JJP: the rows use keys `hcap1` to `hcap4` and `difficulty` (vf/adj/pad_<key>), 5 of the
  page's 48 rows. No capability bit is used.
- Spooky and PB: the new page is the shared surface. Later tickets add rows to it and do not
  make pages of their own.

## Proven (muted, hidden emulator rigs)

Each run set handicap and difficulty, and the mode start logged the scaled line:
- JJP: rows on the CUSTOM CODE page, then the mode scaled.
- P-ROC, Rick and Morty: page opened by the 5 s hold, +2 to +3 and Easy to Medium, saved,
  reloaded on the next boot; Portal Rush 39 s (30), shots 2 (3); 20 s idle close.
- Pinball Brothers, Queen: +1 to +2, Easy to Medium, saved; Ramp Frenzy 36 s (30), shots 3 (4).
  Queen shows its own short tournament offer during the hold; it times out unless Start is pressed.
- Unity, Halloween 78 and Scooby-Doo: page, save, then Trick or Treat / Snack Attack 36 s (30),
  shots 2 (3). All six titles' PadModes.dll rebuilt; the other four built, not run.
- Godot, Looney Tunes: page, save (user://), Carrot Chase 40 s (30), starts 1 (2). Godot can't
  keep the presses from the game, so its attract screens step behind the page (cosmetic).
- pinHeck, Jetsons (emulator): title.cfg levels only, packed as a per-player "PHL1" table after
  the modes; 1_rush 40 s (30), shots 2 (3), ball save 13 s (10). Domino's and Rob Zombie built.
