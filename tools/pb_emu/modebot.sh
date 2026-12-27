#!/bin/bash
# modebot.sh <run id> - the hands of the Modes tab's bot on this slot's game (PAD-2579): ../replay/boardbot.py
. "$(dirname "$0")/pbpath.sh"
exec python3 "$PB_TOOLS/../replay/boardbot.py" "sock:$PB_RIG/ctl.sock" "$PB_RIG" "$PB_RIG/blk" "$1"
