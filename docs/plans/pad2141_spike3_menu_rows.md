# PAD-2141: the Spike-2-only service-menu rows on Spike 3

Each row the Service menu tab offered only on Spike 2, and where it stands on Spike 3.

| Row | Spike 3 | How |
|---|---|---|
| AUDIO PROFILE | done before (PAD-1908) | |
| MUSIC GAIN rows | done before (PAD-1909) | |
| MODES AVAILABLE, DEFAULT STYLE, STYLE SELECTION | **done here** | `spike3_menu.coop_more_rows`: grown beside CO-OP PLAY; `mode_write.coop_into` now writes their `alt_*` lines into the a64 coop.cfg too (the runtime's style code was never Spike-2-only). Rig: Fallout LE 0.82. |
| CO-OP AWARDS, CHARACTER PICK TIME | **done here** | same path (`CP.extra_rows`, coop.cfg `awards_row` / `pick_row`) |
| PROLONGED COMPETITION | **done here** | `spike3_menu.comp_rows`, comp.cfg `setting` |
| VIDEO MODES | **done here** | `spike3_menu._video_row`, videomodes.cfg (the runtime's A64 path reads it) |
| GAME HISTORY | **done here** | `spike3_menu._history_row` + history.cfg; pad-rec64.so is the same recorder (PAD-1796) and honours `off` / `wipe` |
| GAME DIFFICULTY, SAVED PROGRESS | **bug fixed here** | `spike3_menu.plan` passed only EDITION / CO-OP PLAY / HANDICAP to the grow, so a card without music modes never had them |
| BATTLE AUTO QUIT | cannot apply | the Split Flipper Battle is Godzilla's, a Spike 2 title |
| BOOT MENU, BOOT MENU TIMER | **done here** | `spike3_menu.boot_rows` grows them (Adjustments > Machine Settings > Attract Mode); the modes plan writes padmenu.cfg to /games/pad/padmode. padmenu.so's row code now builds for Spike 3 too: rows rebased by the game's load address, polled from the game's coin-door ioctl calls, the card's value kept in /data/padmenu.boot. padselect_s3.sh copies images.conf to /tmp/padmenu.conf for it; mks3multi writes `menu_rows=on` (`--menu-rows`, the Multi-boot tab's Boot menu choice for Spike 3). Hidden boot menu: the start-up screen waits for SELECT held (no flipper read on Spike 3), and a BACK hold leaves /data/codeselect.menu so the menu shows. |
| BOOT MENU VIA FLIPPER | cannot apply | the flipper buttons reach a Spike 3 game through the node-bus bridge, not a line padmenu.so can watch; holding BACK on the coin door is Spike 3's way back to the boot menu. The row stays off on the Spike 3 tab with that note. |
| PRACTICE MODE, PRACTICE BALL SAVE, PRACTICE AUTO QUIT | **done here** (Pokemon LE / Pro) | `spike3_menu.practice_rows` grows them when PRACTICE MODE is ticked; `spike3_modes._practice_cfg` writes modeselect.cfg (rows, buttons, font, the game's modes). The runtime's practice code now builds for 64-bit (`#if !PM_A64` guards gone; the ball-count veto rewrites its trampoline's `movz`). Spike 3 games start their modes by rule: `spike3_rules.py` finds the game's rule table (8-byte pointers, each rule's vtable; cmode::Start is slot 50, the running byte slot 54 on Pokemon), and the ports carry `rule <id> <vt> <name>` lines. Only the Pokemon programs have that table: Fallout, Transformers, ELG, Walking Dead Remastered and AC/DC have none, and Star Wars 2025's has no start slot, so on those cards the rows stay off with "PAD cannot start this game's modes on Spike 3 yet". Spike 3 ports have no coop_lobby_add / coop_start_game, so REPLAY and NEW MODE play on in the same game. |

## Room on the card: MORE SETTINGS on Spike 3 (from PAD-2142)

A Spike 3 program has three spare (DEPRECATED) settings on most titles, so the shared MORE SETTINGS pair now
works there too. When the ticked rows need more than the spares, the Write takes two of them for MORE SETTINGS
and the row under it, and every other row lives on the runtime's words (`/dump/pad_settings.state`), as on Spike 2.

- Planner: `menu_settings.plan_shared` reads the 64-byte descriptors through the table's own field offsets (kind is a
  u16 at 0x38); `grow_wide_program` sizes the new category segment by the records it really holds
  (`records_with`); `spike3_menu.grow` checks the shared settings against the runtime, not the value row.
- Write: `spike3_write` passes `shared_cfg_text` to `spike3_modes.plan`, which puts settings.cfg beside mode64.so
  (/games/pad/padmode); with the music modes it is re-made from their grow. Shared rows alone are a reason for a plan.
- Runtime: MORE SETTINGS arms under PM_A64 (the addresses relocated by the load base, 64-byte descriptors, the
  kind written as a u16). The sub-pages stay Spike 2 only.
- Spike 3's live record keeps the same check byte as Spike 2's at +4: the rig logged `01 00 00 00 fe 00 00 00`
  for MORE SETTINGS at 1.

Room per title (cap.py over the library programs): AC/DC 0.87, Fallout LE 0.82, Pokemon LE/Pro 0.88, Star Wars
ELG 1.10 and Transformers 0.96 take MORE SETTINGS, its value row and 8 shared settings. Star Wars 2025 LE 0.96 /
Pro 0.84 and Walking Dead Remastered 0.92 have no spare setting at all, so no row of ours fits there; the Write
log says which rows were left out.

### Rig proof (Pokemon LE 0.88, Spike 3 rig, muted and hidden)

Modes Available, Default Style, Style Selection and Game History ticked, with co-op play on, landed on MORE
SETTINGS 1-4 on Adjustments > Machine Settings > Attract Mode. mode.log: `more settings: armed - 4 settings share
MORE SETTINGS`. In the game's own menu: More Settings 1 with Modes Available 3 under it; set to 4, the row became
Game History 2 and its help line changed. Game History set to 1, 3 and 2 gave the runtime's Off (`off` file), Clear
(`off` + `wipe`) and On (`off` removed), and pad_settings.state kept `game_history 2`. Frames:
`artifacts/PAD-2141/rig_*.png`.

### GAME HISTORY's values (fixed here)

The row counts from 1 (1 Off, 2 On, which is the default, 3 Clear) on its own row and on MORE SETTINGS alike. The
runtime read 0 Off, 1 On, 2 Clear, so an operator who set the row back to On wiped the machine's game history.
`hist_settled` now reads 1 (or 0) Off, 2 On and 3 Clear.


### Rig proof: BOOT MENU / BOOT MENU TIMER (Pokemon LE 0.88, Spike 3 rig, muted and hidden)

Both rows ticked; padmenu.so (Spike 3) preloaded first as padselect_s3.sh does, images.conf `menu_rows=on`,
`timeout=15`. The game's menu showed Boot Menu On and Boot Menu Timer 15 (the card's value, put in the rows).
Setting Off and 30 wrote `menu 0` / `timer 30` to /data/padmenu.boot, which s3select reads at power-up.
Two padmenu bugs showed only on the rig and are fixed: a 64-bit game's rebased row address is above
0xfade0000, so its rows were taken for MORE SETTINGS rows (now a `shared` flag from the cfg's word); and the
rows' words were checked in /proc/self/maps, which the rig's chroot lacks (now the game's load segments).
Trace and frame: `artifacts/PAD-2141/rig_boot_menu_rows.*`.

### Rig proof: PRACTICE MODE (Pokemon LE 0.88, Spike 3 rig, muted and hidden)

Card staged with PRACTICE MODE, PRACTICE BALL SAVE and PRACTICE AUTO QUIT ticked (the rows went in Adjustments >
Machine Settings > Attract Mode). `PROOF=practice` in tools/spike3_emu/proofs/play.sh, MENU_OPEN=flippers with
MENU_STAGGER=1 (Pokemon shuts its CHOOSE YOUR MODE OF PLAY menu when both flippers let go at once), PICK=BATTLE COAST:

- `practice mode: armed - 27 of the game's own modes on the start menu's PRACTICE entry; PRACTICE MODE row found`
- the start menu reads PRACTICE / BATTLE COAST; the right flipper steps the 27 modes (AREA CATCH ... TEAM ROCKET WIZARD)
- Start: `BATTLE COAST picked on the start menu - a practice game`, `start a mode: Battle Coast started (the game's own
  start, rule 41, player 1)`, `BATTLE COAST is running - its end ends the ball`
- after the drain: `every player has played BATTLE COAST - the menu, after the bonus`, `the menu shows REPLAY BATTLE COAST`
  (REPLAY / NEW MODE / START MENU drawn over the game)

Frames: work/artifacts/PAD-2141/practice_s3_menu_pick.png, practice_s3_started.png, practice_s3_menu.png.
s3run.sh now waits 30 s (was 5 s) for the bridge's pty: two runs on the loaded rig died at "s3bridge made no pty".

After merging main (PAD-2153's rule lines now move their vtable by the game's load address themselves, so the
practice check no longer adds it), the same run with the merged mode64.so and a card set restaged by the merged Write:
BATTLE DESERT picked, `start a mode: Battle Desert started (the game's own start, rule 42, player 1)`, running, then
`the menu shows REPLAY BATTLE DESERT` (frames practice_s3_merged_*.png).
