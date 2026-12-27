#!/bin/bash
# modebot.sh <run id> - the hands of the Modes tab's bot on this slot's game (PAD-2579): ../../replay/boardbot.py
# It speaks to sppctl.py's socket, which run_game.sh only opens for a game window's keys: a hidden run gets it here.
. "$(dirname "$0")/sppath.sh"
for _ in $(seq 1 240); do [ -f "$SPP_RIG/attract" ] && break; sleep 0.5; done
if ! pgrep -f -- "--serve $SPP_RIG/ctl.sock" > /dev/null; then
    rm -f "$SPP_RIG/ctl.sock"
    PAD_SLOT=$SPP_SLOT SPP_ROOT=$SPP_ROOT setsid -f python3 "$SPP_TOOLS/sppctl.py" --serve "$SPP_RIG/ctl.sock" \
        < /dev/null >> "$SPP_RIG/gamekeys.log" 2>&1
    for _ in $(seq 1 30); do [ -S "$SPP_RIG/ctl.sock" ] && break; sleep 0.1; done
fi
# Rick and Morty counts a ball 0.2 s after it reaches the lane and fires it at 1 s. Sped up, its loop is late for both,
# fires first and never counts that ball: the ball's end is then missed for good.
# It also waits for the Launch button: a ball that left the lane without it is a launch that never ended.
export BOT_SERVE_SPEED=1 BOT_LAUNCH=1
exec python3 "$SPP_TOOLS/../../replay/boardbot.py" "sock:$SPP_RIG/ctl.sock" "$SPP_RIG" "$SPP_RIG/blk" "$1"
