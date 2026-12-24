#!/bin/bash
# blkwatch.sh <run id> - the Modes tab watches this slot's Blocks modes run, pauses and steps them (PAD-2427):
# ../blkwatch_core.py over the files the watched modes keep in $AP_RIG/blk (run_game.sh gives them that folder).
# The game's whole process group is stopped (apiav with it).
. "$(dirname "$0")/appath.sh"
exec python3 "$AP_TOOLS/../blkwatch_core.py" "$AP_RIG/blk" "$AP_RIG/game.pid" "$AP_RIG/blk/watch.id" "$1" group
