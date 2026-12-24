#!/bin/bash
# blkwatch.sh <run id> - the Modes tab watches this slot's Blocks modes run, pauses and steps them (PAD-2392):
# ../blkwatch_core.py over the files the watched modes keep in $PBIO_RIG/blk (run_game.sh gives them that folder).
. "$(dirname "$0")/pbiopath.sh"
exec python3 "$PBIO_TOOLS/../blkwatch_core.py" "$PBIO_RIG/blk" "$PBIO_RIG/game.pid" "$PBIO_RIG/blk/watch.id" "$1"
