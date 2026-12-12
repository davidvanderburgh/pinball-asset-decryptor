#!/bin/bash
# Restart game (PAD-1959): the running JJP game boots again, as switching the
# machine off and on does - and ONLY the game.  The nested display, the boards,
# the sound and the security key stay up, so it is back in seconds and the
# switch matrix / playfield window stays open.  What the game wrote this run
# (settings, high scores) is kept, as on the machine; Stop still throws it away.
#
# How: run_game.sh's supervising loop starts ./game again when it ends with
# the jail's /tmp/pad_restart.req present.  This script leaves that request,
# ends the game processes that were running when it was asked (never the loop,
# never a game the loop has already started again), and waits for the new game
# to come up.
#
# Exit codes:
#   0  the game was started again and is up
#   1  the run took the request but the game did not come back up
#   2  not root
#   3  this run cannot take a restart (nothing running, the boot menu showing,
#      or a run started before run_game.sh knew the request): the caller stops
#      and starts the whole rig instead
#   75 another ticket holds the rig (jjplock.sh)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/padpath.sh"
# The rig lock (PAD-1814, jjplock.sh): refused while another ticket holds the rig.
jjp_rig_use "restart" || exit 75
[ "$(id -u)" = "0" ] || { echo "restartgame.sh: must run as root" >&2; exit 2; }

PF_REQ=$JJP_LOG_DIR/jjp_restart.req          # the playfield window's ask (jjppf.py)
MARK=$JJP_LOG_DIR/jjp_restarting             # "restarting" for the playfield window
REQ="$JJP_JAIL/tmp/pad_restart.req"      # run_game.sh's loop reads /tmp/pad_restart.req
rm -f "$PF_REQ"

# The supervising loop that knows the request: a bash in the JJP jail whose
# script names it.  A run started by an older run_game.sh has none.
loop_pid() {
    local p
    for p in $(pgrep -f 'pad_restart\.req' 2>/dev/null); do
        [ "$p" = "$$" ] && continue
        [ "$(readlink "/proc/$p/root" 2>/dev/null)" = "$JJP_JAIL" ] && { echo "$p"; return 0; }
    done
    return 1
}
LOOP=$(loop_pid) || {
    if [ "$(jjp_game_count)" = "0" ] && [ "$(jjp_select_count)" = "0" ]; then
        echo "restartgame.sh: no game is running"
    else
        echo "restartgame.sh: this run cannot restart the game on its own; stop it and start it again"
    fi
    exit 3
}
if [ "$(jjp_game_count)" = "0" ]; then
    # the boot menu of a multi-boot image (or a game between two of its own
    # restarts): a whole new start shows the menu again
    echo "restartgame.sh: no game process yet (boot menu?); stop it and start it again"
    exit 3
fi

touch "$MARK"
trap 'rm -f "$MARK" "$REQ"' EXIT
: > "$REQ"
echo "[rig] Restart game: $(date '+%H:%M:%S')" >> "$JJP_GAME_LOG" 2>/dev/null

# Only processes that started before now are the old game: the loop starts the
# new one the moment the old ./game ends, and a second sweep must not end it.
# A process's start time is field 22 of its stat (clock ticks since boot).
NOW=$(awk '{print $22}' /proc/self/stat)
old_games() {
    local p t
    for p in $(jjp_rig_pids game); do
        t=$(awk '{print $22}' "/proc/$p/stat" 2>/dev/null) || continue
        [ -n "$t" ] && [ "$t" -le "$NOW" ] && echo "$p"
    done
}
# SIGKILL, as killgame.sh does: the game is a client of the nested display, not
# of WSLg, so it leaves no ghost window.
for _ in 1 2 3 4 5; do
    PIDS=$(old_games)
    [ -z "$PIDS" ] && break
    kill -9 $PIDS 2>/dev/null
    sleep 1
done
if [ -n "$(old_games)" ]; then
    echo "restartgame.sh: the running game did not end; stop it and start it again"
    exit 3
fi

# Up for two checks in a row, as run_game.sh's own launch wait counts it.
up=0
for _ in $(seq 1 "${JJP_LAUNCH_WAIT:-30}"); do
    sleep 1
    if [ ! -d "/proc/$LOOP" ]; then
        echo "restartgame.sh: the run ended instead of starting the game again:"
        tail -n 4 "$JJP_GAME_LOG" 2>/dev/null | sed 's/^/  game: /'
        exit 3
    fi
    if [ "$(jjp_game_count)" != "0" ]; then
        up=$((up + 1))
        [ "$up" -ge 2 ] && break
    else
        up=0
    fi
done
if [ "$up" -lt 2 ]; then
    echo "restartgame.sh: the game did not come back up:"
    tail -n 6 "$JJP_GAME_LOG" 2>/dev/null | sed 's/^/  game: /'
    exit 1
fi
echo "game restarted; procs=$(jjp_game_count)"
