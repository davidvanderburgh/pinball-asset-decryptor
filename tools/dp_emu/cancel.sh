#!/bin/bash
# cancel.sh - the app's Cancel while a Start is in flight: end this slot's
# watch.sh and everything it started (the copy off the image included),
# unmount the image, drop the half-made build, and stop whatever of the game
# had come up.  As root.  Last line is always `cancelled=1` (something was
# running) or `cancelled=0`.
#
# The process TREE, not the group (tools/bof_emu/cancel.sh says why).
. "$(dirname "$0")/dppath.sh"
PIDF=$DP_ROOT/watch$DP_SLOT.pid
WP=$(cat "$PIDF" 2>/dev/null)

tree() {    # <pid>: the pid and all its descendants, parents first
    local p=$1 c
    echo "$p"
    for c in $(ps -o pid= --ppid "$p"); do tree "$c"; done
}

did=0
if [ -n "$WP" ] && kill -0 "$WP" 2>/dev/null; then
    PIDS=$(tree "$WP")
    kill -STOP $PIDS 2>/dev/null
    kill -TERM $PIDS 2>/dev/null
    kill -CONT $PIDS 2>/dev/null
    for _ in $(seq 1 30); do
        alive=0
        for p in $PIDS; do kill -0 "$p" 2>/dev/null && alive=1; done
        [ $alive = 0 ] && break
        sleep 0.1
    done
    kill -KILL $PIDS 2>/dev/null
    did=1
fi
rm -f "$PIDF"
# prepare.py's image mounts (mnt-*) die with it only if it got to umount.
for m in "$DP_ROOT"/mnt-*; do
    [ -d "$m" ] || continue
    mountpoint -q "$m" && umount "$m" 2>/dev/null
    rmdir "$m" 2>/dev/null
done
# A build still being made is worth nothing; a finished one stays cached.
rm -rf "$DP_CACHE"/*.partial
# PAD-2155: each run's half-made build is <name>.partial.<pid>: only those whose run is gone (another rig may be
# preparing the same card right now)
for _p in "$DP_CACHE"/*.partial.*; do
    [ -d "$_p" ] && [ ! -e "/proc/${_p##*.}" ] && rm -rf "$_p"
done
bash "$DP_TOOLS/killgame.sh" >/dev/null 2>&1
echo "cancelled=$did"
