#!/bin/bash
# stop.sh - Stop: end this slot's game and what goes with it.  The last line
# is `game=G board=B display=D` (1 = still running: the game, its sound, the
# picture window); exit 0 only when all are 0.
. "$(dirname "$0")/cgcpath.sh"
bash "$CGC_TOOLS/killgame.sh" >/dev/null 2>&1
G=0; cgc_find_game >/dev/null && G=1
B=0; [ -n "$(cgc_slot_pids 'pbioaudio\.py|cgc_emu/sound\.sh')" ] && B=1
D=0; [ -n "$(cgc_slot_pids 'cgcview\.py')" ] && D=1
echo "game=$G board=$B display=$D"
[ "$G$B$D" = 000 ]
