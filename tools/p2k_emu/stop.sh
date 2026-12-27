#!/bin/bash
# stop.sh - Stop: end this slot's game and what goes with it.  The last line is `game=G board=B display=D` (1 = still
# running: the emulator, its sound and ball minder, its window); exit 0 only when all are 0.
. "$(dirname "$0")/p2kpath.sh"
bash "$P2K_TOOLS/killgame.sh" >/dev/null 2>&1
G=0; p2k_find_game >/dev/null && G=1
B=0; [ -n "$(p2k_slot_pids 'ballminder\.py|pbioaudio\.py|cgc_emu/sound\.sh')" ] && B=1
echo "game=$G board=$B display=$G"
[ "$G$B" = 00 ]
