#!/bin/bash
# roomwatch.sh - PAD-2616: what this rig's game says about its moments, for the app's drawn room (../spike2_emu/rig_room.sh).
. "$(dirname "$0")/cgcpfpath.sh"
exec python3 "$(dirname "$0")/../spike2_emu/room_follow.py" "$CGCPF_RIG"
