#!/bin/bash
# modebot.sh <run id> - the hands of the Modes tab's bot on this slot's game (PAD-2579): ../replay/boardbot.py
. "$(dirname "$0")/spkpath.sh"
exec python3 "$SPK_TOOLS/../replay/boardbot.py" "sock:$SPK_RIG/ctl.sock" "$SPK_RIG" "$SPK_RIG/blk" "$1"
