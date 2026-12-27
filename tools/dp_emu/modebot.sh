#!/bin/bash
# modebot.sh <run id> - the hands of the Modes tab's bot on this slot's game (PAD-2579): ../replay/boardbot.py
. "$(dirname "$0")/dppath.sh"
exec python3 "$DP_TOOLS/../replay/boardbot.py" "dp" "$DP_RIG" "$DP_RIG/blk" "$1"
