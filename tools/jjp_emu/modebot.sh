#!/bin/bash
# modebot.sh <run id> - the hands of the Modes tab's bot on this rig's game (PAD-2579): ../replay/boardbot.py. The watched
# modes and the game's clock are in the jail (run_game.sh).
. "$(dirname "$0")/padpath.sh"
export JJP_PID_FILE
# the game's playfield photo, which the bot's report draws on: jjpsw_launch.sh makes it for the switch window, which a hidden
# run does not open (PAD-2679)
export JJP_PF_PNG=${JJP_PF_PNG:-$JJP_BASE/pf_image.png}
[ -s "$JJP_PF_PNG" ] || timeout 60 python3 "$(dirname "$0")/pfimage.py" --root "$JJP_ROOT" --out "$JJP_PF_PNG" > /dev/null 2>&1 < /dev/null || true
exec python3 "$(dirname "$0")/../replay/boardbot.py" jjp "$JJP_JAIL/tmp" "$JJP_JAIL/tmp/padmodes/blk" "$1"
