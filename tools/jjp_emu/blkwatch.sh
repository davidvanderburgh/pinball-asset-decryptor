#!/bin/bash
# blkwatch.sh <run id> - the Modes tab watches this rig's Blocks modes run, pauses and steps them (PAD-2392):
# ../blkwatch_core.py over the files the watched modes keep in the jail (run_game.sh gives them that folder). The game
# is frozen as the window's Pause freezes it: its whole process group.
. "$(dirname "$0")/padpath.sh"
BLK=$JJP_JAIL/tmp/padmodes/blk
exec python3 "$(dirname "$0")/../blkwatch_core.py" "$BLK" "$JJP_PID_FILE" "$BLK/watch.id" "$1" group
