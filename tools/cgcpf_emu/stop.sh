#!/bin/bash
# stop.sh - Stop: end this slot's game and what goes with it.  The last line
# is `game=G board=B display=D` (1 = still running: the game, the ball helper and the sound, the
# picture window); exit 0 only when all are 0.
. "$(dirname "$0")/cgcpfpath.sh"
bash "$CGCPF_TOOLS/killgame.sh" >/dev/null 2>&1
G=0; cgcpf_find_game >/dev/null && G=1
B=0; [ -n "$(cgcpf_slot_pids 'pfball\.py|pbioaudio\.py|cgc_emu/sound\.sh|ns\.sh')" ] && B=1
D=0; [ -n "$(cgcpf_slot_pids 'cgcview\.py')" ] && D=1
echo "game=$G board=$B display=$D"
[ "$G$B$D" = 000 ]
