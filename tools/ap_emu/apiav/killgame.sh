#!/bin/bash
# killgame.sh - stop this slot's game, apiav, board and hidden display, and
# PROVE they stopped.  Exit 0 when nothing of the slot is left running.
. "$(dirname "$0")/avpath.sh"

stop_pid() {        # <pid>: TERM, wait up to 3 s, then KILL
    local p=$1
    [ -n "$p" ] && kill -0 "$p" 2>/dev/null || return 0
    kill -TERM "$p" 2>/dev/null
    kill -CONT "$p" 2>/dev/null         # paused: it takes the TERM once it goes on
    for _ in $(seq 1 30); do kill -0 "$p" 2>/dev/null || return 0; sleep 0.1; done
    kill -KILL "$p" 2>/dev/null
}

# The game first (it would redial apiav), then apiav, then the namespace's
# shell (its exit drops the /game bind and the private loopback).
for f in game apiav ns xvfb; do stop_pid "$(av_pid $f)"; done
PAD_SLOT=$AV_SLOT bash "$AV_PROC/killgame.sh" >/dev/null 2>&1

# the runuser wrappers a pause froze, or they keep the dead game (PAD-2540)
left=0
rigboard_unwrap "$AV_RIG" || left=1
for f in game apiav ns xvfb; do
    p=$(av_pid $f)
    if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then
        echo "killgame.sh: $f ($p) still running" >&2
        left=1
    else
        rm -f "$AV_RIG/$f.pid" "$AV_RIG/$f.rpid"
    fi
done
if (PAD_SLOT=$AV_SLOT; . "$AV_PROC/procpath.sh"; proc_hw_alive); then
    echo "killgame.sh: the board is still running" >&2
    left=1
fi
[ $left = 0 ] && echo stopped
exit $left
