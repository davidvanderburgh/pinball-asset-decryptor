#!/bin/bash
# killgame.sh - stop this slot's game and PROVE it stopped.  Exit 0 when nothing of the slot is left running.  Only
# this slot's processes (by PED_MARK): other rigs run qemu too.
. "$(dirname "$0")/pedpath.sh"
rig_rewind_off "$PED_RIG"
box_kill                    # a game that can be saved: its whole container (PAD-2523)
stop_pid() {        # <pid>: TERM, wait up to 3 s, then KILL
    local p=$1
    [ -n "$p" ] && kill -0 "$p" 2>/dev/null || return 0
    kill -TERM "$p" 2>/dev/null
    kill -CONT "$p" 2>/dev/null         # paused: it takes the TERM once it goes on
    for _ in $(seq 1 30); do kill -0 "$p" 2>/dev/null || return 0; sleep 0.1; done
    kill -KILL "$p" 2>/dev/null
}
P=$(ped_slot_pids); [ -n "$P" ] && kill -TERM $P 2>/dev/null        # together: sound.sh waits for its relay
for p in $P; do stop_pid "$p"; done
for _ in 1 2 3 4 5; do left=$(ped_slot_pids); [ -z "$left" ] && break; sleep 0.2; done
if [ -n "$left" ]; then
    echo "killgame.sh: still running:" $left >&2
    exit 1
fi
rm -f "$PED_RIG/game.pid"
rigboard_clear pedretti "$PED_SLOT"
echo stopped
