#!/bin/bash
# blkwatch.sh <run id> - the Modes tab watches this slot's Blocks modes run, pauses and steps them (PAD-2392):
# ../blkwatch_core.py over the files the watched modes keep in $BOF_RIG/blk (run_game.sh gives them that folder).
. "$(dirname "$0")/bofpath.sh"
exec python3 "$BOF_TOOLS/../blkwatch_core.py" "$BOF_RIG/blk" "$BOF_RIG/game.pid" "$BOF_RIG/blk/watch.id" "$1"
