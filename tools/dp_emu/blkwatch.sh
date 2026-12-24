#!/bin/bash
# blkwatch.sh <run id> - the Modes tab watches this slot's Blocks modes run, pauses and steps them (PAD-2427):
# ../blkwatch_core.py over the files the watched modes keep in $DP_RIG/blk (run_game.sh gives them that folder).
# The game's whole process group is stopped (the game is two processes).
. "$(dirname "$0")/dppath.sh"
exec python3 "$DP_TOOLS/../blkwatch_core.py" "$DP_RIG/blk" "$DP_RIG/game.pid" "$DP_RIG/blk/watch.id" "$1" group
