#!/bin/bash
# modebot.sh <run id> - the hands of the Modes tab's bot on this rig's game (PAD-2579): ../replay/boardbot.py. The watched
# modes and the game's clock are in the jail (run_game.sh).
. "$(dirname "$0")/padpath.sh"
export JJP_PID_FILE
exec python3 "$(dirname "$0")/../replay/boardbot.py" jjp "$JJP_JAIL/tmp" "$JJP_JAIL/tmp/padmodes/blk" "$1"
