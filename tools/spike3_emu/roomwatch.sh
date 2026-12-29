#!/bin/bash
# roomwatch.sh <slot> - PAD-2616: what this slot's game says about its moments, for the app's drawn room (../spike2_emu/rig_room.sh).
exec python3 "$(dirname "$0")/../spike2_emu/room_follow.py" "/var/tmp/pad-s3/slot${1:-1}"
