#!/bin/bash
# killgame.sh - stop this slot's game and PROVE it stopped.  Exit 0 when nothing of the slot is left running.  Only
# this slot's processes (by P2K_MARK): other rigs run qemu too.
. "$(dirname "$0")/p2kpath.sh"
stop_pid() {        # <pid>: TERM, wait up to 3 s, then KILL
    local p=$1
    [ -n "$p" ] && kill -0 "$p" 2>/dev/null || return 0
    for _ in $(seq 1 30); do kill -0 "$p" 2>/dev/null || return 0; sleep 0.1; done
    kill -KILL "$p" 2>/dev/null
}
P=$(p2k_slot_pids); [ -n "$P" ] && kill -TERM $P 2>/dev/null
for p in $P; do stop_pid "$p"; done
for _ in 1 2 3 4 5; do left=$(p2k_slot_pids); [ -z "$left" ] && break; sleep 0.2; done
if [ -n "$left" ]; then
    echo "killgame.sh: still running:" $left >&2
    exit 1
fi
rm -f "$P2K_RIG/game.pid" "$P2K_RIG/ready"
rigboard_clear p2k "$P2K_SLOT"
echo stopped
