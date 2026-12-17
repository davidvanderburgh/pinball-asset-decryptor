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
| BOOT MENU, BOOT MENU TIMER, BOOT MENU VIA FLIPPER | next round | padmenu.c's row and flipper-hold code (lines 617-1628) is built `!PADMENU_S3`: it needs the Spike 3 node-bus flipper read, padmenu.cfg under /games/pad/padmode, the PIE load base for the row's word, and the Spike 3 multi-boot menu honouring /data/padmenu.boot. The tab says "Spike 2 cards only for now" until then. |
| PRACTICE MODE, PRACTICE BALL SAVE, PRACTICE AUTO QUIT | next round | the runtime's start-menu/practice code is `#if !PM_A64`; it needs a 64-bit port, Spike 3 port rows for the mode starts (none yet; only ELG has block_start_0..2), and modeselect.cfg from spike3_modes. Hidden on the Spike 3 tab until then. |

## Room on the card

Spike 3 has no MORE SETTINGS rows: each row takes one of the game's spare settings. Fallout LE 0.82 takes
CO-OP PLAY and the three style rows, then refuses the next ("the game has no spare setting left"), and the
Write log says which rows were left out.
