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

## What was built

1. **Pays** (`core/video_mode/pays.py`, `engine/vm_pays.h`): the table and the calculator; vmrun and the WebAssembly
   take `--pays/--mult/--length` and print the same `PAYS` line (tests: `test_pad1668_video_mode_pays.py`).
2. **The player** shows "Pays into the game" under Phases, with a "Multiplier in" choice (shots `vmodes_pays`).
3. **The machine** (`vm_runtime.h`, `vm_link.h`): pays as it plays, answers an ask, runs as a layer over the asker,
   keeps a ball save up, scales to VIDEO MODES, carries levels. A video mode played on its own makes a multiball of
   its add-a-balls. `video_mode_build.py` writes `VM_PAYS`, `VM_PAY_NAMES` (as `shared:<name>`), `VM_IDENT`, the
   operator and level defines.
4. **Blocks** (`block_modes.py`): `video_play`, `video_done`, `video_result`; a multiball's `balls` may be a number
   worked out (kept to 2..6). The editor's palette has a Video modes group (shots `blocks_video`); the read-only views
   and `tools/mode_views/describe.py` word them. `blocks_sim` plays a video step (its length, the mode's clock still,
   every phase won); the rules sheet says "plays the video mode X, then a multiball of up to N balls" and gives a
   video mode a row of its own: its phases and what it pays (shots `rules_sheet`).
5. **VIDEO MODES** (`video_modes_setting.py`, `menu_settings.py`, `engine.py`, `mode_write.py`): a row on Custom Code
   of a card that carries a video mode, `videomodes.cfg` beside the runtime, `pm_video_modes()` (shots `service_menu`).
6. **The extra ball** (`pm_extra_ball`): the game's own take-an-extra-ball count one higher (PAD-619's
   `site challenge_extra_ball` movw/movt). The newest builds (D&D, King Kong, Bond 60th, X-Men) had the same test but
   no port line: `portchallenge.find()` dropped it on a build with no challenge route; fixed, the 13 ports carry it.

## Findings

1. A blocks mode's folder is its C name (`<slug>_mode`): a folder with a dash does not compile. Video mode folders may
   have one (`VM_IDENT` makes the link's C name).
2. The game's ball end drops the screen game before modes hear of it (PAD-1656) and a ball-end hold lasts 10 s at most,
   so a drain by accident is answered with a ball save kept up while the video mode plays, not by holding the ball end.
3. The blocks simulator fires no game events (`ball_start` hats): a mode lit only at a ball's start reads as "When the
   game: ball_start" on the sheet; the proof program starts on the scoop made while it is idle.
4. On the desk (WSL, `desk_harness.c` + both modes' C in one binary): the scoop starts VIDEO SCOOP, SCOOP RAID runs as a
   layer, ends on the native hash, pays what vmrun pays (points, add-a-balls, the extra ball), the saved values are the
   blocks' shared ones, and the multiball is 3 balls after both phases, 2 after one; VIDEO MODES Off plays nothing and
   serves no multiball; a mode finishing plays it as the base and still hears how it went.

## Steps

1. pays.py + vm_pays.h + vmrun `--pays`, tests.                         
2. The player's Pays panel (WebAssembly), shots.
3. vm_runtime.h: pays, results, the ask as a layer, ball save; the build writes the table.
4. Blocks: op, hat, value; editor palette; blocks_sim; rules sheet; tests.
5. The VIDEO MODES operator setting.
6. Extra ball on the machine.
7. Emulator proof: Godzilla LE 1.16 and X-Men Pro 0.98, scripted game.

## Emulator proof (2026-11-29; `scripts/proof_pad1668_rig.py`, hidden, muted, rig slot 5)

Try it built each card from the app; a game was started; for each of two recordings made by vmrun on the machine's own
pack ("both": the engine's bot, "one": nothing pressed) the ball was plunged and the start shot's switch pressed.

| | Godzilla LE 1.16 (Right scoop, switch 53) | Uncanny X-Men Pro 0.98 (Xjet tgt, switch 50) |
|---|---|---|
| begins | as a layer over VIDEO SCOOP, x2 in, screen game 0x1f | the same, 0x17 (no ball search site) |
| "both" END | 1636 steps, 469ac82d59b1b473, won: vmrun's | the same |
| "both" pays | 510,000 points, 2 add-a-balls, the extra ball by the game's own award | the same |
| heard / multiball | 2 phases won: 3 balls asked, the game serving | the same |
| "one" END | 2100 steps, ef349979fb3a6534, lost: vmrun's | the same |
| "one" pays | 504,000 points, 1 add-a-ball, the extra ball | the same |
| heard / multiball | 1 phase won: 2 balls asked, the game serving | the same |
| a drain while it plays | - | the ball drained home 6 s in: served back (held in the lane), the play ran to its own end |
| after | its multiball down to one ball: VIDEO SCOOP ends itself | ended with the ball (the script drained them all) |

Findings on the machine: (1) the runtime hooks the extra-ball test on a challenge-capable build, so its live words
are a branch: the count byte is read from the port's words; (2) the game posts no multiball_end for a mode's own
multiball, so the proof's blocks mode ends itself when the balls in play fall under two; (3) X-Men Pro is slow to
attract: the proof retries coin and Start.

## Done in run 2 (was left for it, 2026-11-28)

1. The extra-ball helper is adding a generated `site extra_ball_award` (the game's own award: count +1, the player's
   tally, event 0x49) to every port (`portchallenge.py`, `challenge_lines.py`, the ports, `tests/test_pad1668_extra_ball_count.py`,
   scratch in `C:\tmp\PAD-1668\eb`). When it is done: run its tests and the port tests, commit; make `pm_extra_ball`
   call `fn("extra_ball_award")` (as `multiball_serve` is called, with the arguments the helper found) and fall back to
   the count byte.
2. Rebuild `tools/spike2_emu/modes/sdk/prebuilt/mode.so` / `mode64.so` (`build_prebuilt.sh`): they lack
   `pm_video_modes` and `pm_extra_ball`.
3. The emulator proof: `python scripts/proof_pad1668_rig.py C:\tmp\PAD-1668\rig_gz --slot N --card godzilla`, then
   `--card xmen` (rig slot via `riglock.sh take --any PAD-1668`; all slots were busy with PAD-1672's sweep for 40 min).
   Want: END = native for both runs, "paid" = vmrun's PAYS, the blocks mode asks 3 then 2 balls, 2 then 1 drains to
   end the multiball, "extra ball: given"; on X-Men the drain while it plays is served back.
4. `python scripts/testpick.py --since main`, the WSL desk suites (`/c/tmp/PAD-1668/wsltest.sh`), then ready.
