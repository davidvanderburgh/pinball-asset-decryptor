#!/bin/bash
# blkwatch.sh <run id> - the Modes tab watches this slot's Blocks modes run, pauses and steps them (PAD-2392):
# ../blkwatch_core.py over the files the watched modes keep in $SPP_RIG/blk (run_game.sh gives them that folder).
. "$(dirname "$0")/sppath.sh"
exec python3 "$SPP_TOOLS/../../blkwatch_core.py" "$SPP_RIG/blk" "$SPP_RIG/game.pid" "$SPP_RIG/blk/watch.id" "$1"
