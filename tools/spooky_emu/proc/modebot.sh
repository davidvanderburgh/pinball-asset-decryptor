#!/bin/bash
# modebot.sh <run id> - the hands of the Modes tab's bot on this slot's game (PAD-2579): ../../replay/boardbot.py
. "$(dirname "$0")/sppath.sh"
exec python3 "$SPP_TOOLS/../../replay/boardbot.py" "sock:$SPP_RIG/ctl.sock" "$SPP_RIG" "$SPP_RIG/blk" "$1"
