#!/bin/bash
# modebot.sh <run id> - the hands of the Modes tab's bot on this slot's game (PAD-2579): ../replay/boardbot.py
. "$(dirname "$0")/bofpath.sh"
exec python3 "$BOF_TOOLS/../replay/boardbot.py" "sock:$BOF_RIG/hw/ctl.sock" "$BOF_RIG" "$BOF_RIG/blk" "$1"
