#!/bin/bash
# modebot.sh <run id> - the hands of the Modes tab's bot on this slot's game (PAD-2579): ../replay/boardbot.py
. "$(dirname "$0")/appath.sh"
exec python3 "$AP_TOOLS/../replay/boardbot.py" "ap" "$AP_RIG" "$AP_RIG/blk" "$1"
