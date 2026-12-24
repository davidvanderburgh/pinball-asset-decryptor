#!/bin/bash
# blkwatch.sh <run id> - the Modes tab watches this slot's Blocks modes run, pauses and steps them (PAD-2392):
# ../blkwatch_core.py over the files the watched modes keep in $PB_RIG/blk (run_game.sh gives them that folder).
. "$(dirname "$0")/pbpath.sh"
exec python3 "$PB_TOOLS/../blkwatch_core.py" "$PB_RIG/blk" "$PB_RIG/game.pid" "$PB_RIG/blk/watch.id" "$1"
