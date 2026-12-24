#!/bin/bash
# blkwatch.sh <run id> - the Modes tab watches this slot's Blocks modes run, pauses and steps them (PAD-2392):
# ../blkwatch_core.py over the files the watched modes keep in $SPK_RIG/blk (run_game.sh gives them that folder).
. "$(dirname "$0")/spkpath.sh"
exec python3 "$SPK_TOOLS/../blkwatch_core.py" "$SPK_RIG/blk" "$SPK_RIG/game.pid" "$SPK_RIG/blk/watch.id" "$1"
