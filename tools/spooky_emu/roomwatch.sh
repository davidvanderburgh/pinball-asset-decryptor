#!/bin/bash
# roomwatch.sh - PAD-2616: what this rig's game says about its moments, for the app's drawn room (../spike2_emu/rig_room.sh). The
# P-ROC games have a rig of their own (proc/): it is followed while its game runs.
HERE=$(dirname "$0")
. "$HERE/proc/sppath.sh"
kill -0 "$(cat "$SPP_RIG/game.pid" 2>/dev/null)" 2>/dev/null && exec bash "$HERE/proc/roomwatch.sh"
. "$HERE/spkpath.sh"
exec python3 "$HERE/../spike2_emu/room_follow.py" "$SPK_RIG"
