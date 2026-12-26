#!/bin/bash
# shot.sh <out.png> [--scale N] - a picture of this slot's game screen (the
# 1920x448 dots, from the frame buffer file the game draws into).
. "$(dirname "$0")/pedpath.sh"
OUT=${1:?usage: shot.sh <out.png> [--scale N]}
shift
ped_game_alive || { echo "shot.sh: rig $PED_SLOT not running" >&2; exit 1; }
python3 "$PED_TOOLS/../cgc_emu/cgcshot.py" "$PED_RIG/fb" "$OUT" "$@"
