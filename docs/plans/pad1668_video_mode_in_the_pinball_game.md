# PAD-1668: a video mode in the pinball game - how it starts, what it pays

Epic: video mode maker (plan and umbrella PAD-1654, `video_mode_maker.md`). Built on PAD-1660 (a video mode plays
inside a real Spike 2 game as a code mode of its own, `vm_runtime.h`).

Done when (the record): a blocks mode on Godzilla in the emulator lights a scoop, plays a two-phase video mode, and
starts a multiball whose ball count comes from the phases won, proven by a scripted game; the same on X-Men Pro.

## The shape

### What it pays: one calculator, in C, for the machine and the app (`engine/vm_pays.h`)

The document's `pays` (format 6, already in the schema since PAD-1654) is compiled by `core/video_mode/pays.py` into a
small table of words (`VPY1`), kept apart from the engine's pack so the pack, its hashes and every recording made so
far stay as they are. `vm_pays.h` reads the table and, step by step from the engine's own events, works out what the
play has earned for the pinball game:

- points: the video score times `score_scale`, times the multiplier passed in (when `multiplier_in`), plus every
  `score` award; `start_score` when it starts; topped up to `floor` when it finishes;
- add-a-balls, extra balls, jackpots lit, multiplier steps, and saved values set;
- and the numbers the pinball side reads back: won or lost, phases won and lost (and which), video score, kills,
  pickups, best combo, flawless.

Awards: `when` `start`, `won`, `lost`, `flawless`, `phase_won` (of `phase`), `each_kill`, `pickups_reach` (`at`, once)
and `collected` (`of` a thing, each time); `per` multiplies the amount by what is left (`time_left_s`, `health_left`,
`ammo_left`, a value). A level played again pays `levels.pay_step_pct` more a level.

The same header is compiled into the machine's runtime and into the app's WebAssembly, so the player's "Pays" panel
shows the pinball side of a play exactly as the machine pays it.

### On the machine (`vm_runtime.h`)

- Points go to the player as they are earned (`pm_score_add`); a saved value is written (`pm_saved_put`,
  `shared:<name>`, so a blocks mode reads it as a shared saved variable); the player's best pay is kept
  (`vm:<folder>:best`). An extra ball is given through the game's own extra-ball count; add-a-balls and jackpots are
  results handed to the mode that asked for the play (a video mode played on its own starts a multiball of 1 + its
  add-a-balls as it ends).
- Asked by another mode of ours (a blocks mode's Play video mode step): it begins as a LAYER over it
  (`pm_begin_layer`, `PM_LAYER_PAUSE_BELOW`), so the mode that asked stands still and is there when it ends. The ask
  and the answer are two weak globals the linker shares across mode.so: `pad_vm_ask_<folder>` (a serial, the
  multiplier in) and `pad_vm_res_<folder>` (a serial and the results).
- Meanwhile: the ball held (screen game, PAD-1656), flippers dead, tilt honoured (it ends the play); a ball that
  drains by accident does not end it (a ball save of its own while it plays, served back and held again).
- The operator's VIDEO MODES setting in the service menu (Off, Short, Normal, Long): off, a video mode asked for is
  not played and pays its `entry.decline_score`... (the asking mode hears "not played"); Short and Long scale every
  phase's length to the mode's own `operator.length_pct_min` / `_max`.

### In a blocks mode

- `{"op": "video_play", "video": "<folder>", "multiplier": <num>}` - Play video mode: asks for it; the blocks mode
  waits under it.
- `{"hat": {"kind": "video_done", "video": "<folder>"}}` - When the video mode ends.
- `{"k": "video_result", "video": "<folder>", "what": "won|phases_won|phases_lost|score|points|pickups|kills|
  best_combo|add_a_balls|extra_balls|jackpots|played"}` - what the last play gave.
- So a scoop lights the mode, the scoop starts it, it plays the video mode, and on its end starts a multiball of
  `1 + phases_won` balls.
- `blocks_sim` and the printable rules sheet know the step ("plays the video mode X; when it ends ...").

## Steps

1. pays.py + vm_pays.h + vmrun `--pays`, tests.                         
2. The player's Pays panel (WebAssembly), shots.
3. vm_runtime.h: pays, results, the ask as a layer, ball save; the build writes the table.
4. Blocks: op, hat, value; editor palette; blocks_sim; rules sheet; tests.
5. The VIDEO MODES operator setting.
6. Extra ball on the machine.
7. Emulator proof: Godzilla LE 1.16 and X-Men Pro 0.98, scripted game.
