#!/bin/bash
# modebot.sh <run id> - the hands of the Modes tab's bot on this slot's game (PAD-2579): ../replay/boardbot.py
. "$(dirname "$0")/pbiopath.sh"
exec python3 "$PBIO_TOOLS/../replay/boardbot.py" "sock:$PBIO_RIG/ctl.sock" "$PBIO_RIG" "$PBIO_RIG/blk" "$1"
