#!/bin/bash
# cancel.sh - stop a watch.sh of this slot that is still on its way: its
# whole process tree, a half-made build, and a game it had started.
. "$(dirname "$0")/cgcpath.sh"
PIDF=$CGC_ROOT/watch$CGC_SLOT.pid
WP=$(cat "$PIDF" 2>/dev/null)
did=0
tree() { local p=$1 c; echo "$p"; for c in $(ps -o pid= --ppid "$p"); do tree "$c"; done; }
if [ -n "$WP" ] && tr '\0' ' ' 2>/dev/null < "/proc/$WP/cmdline" | grep -q 'watch\.sh'; then
    PIDS=$(tree "$WP")
    kill -STOP $PIDS 2>/dev/null; kill -TERM $PIDS 2>/dev/null; kill -CONT $PIDS 2>/dev/null
    for _ in $(seq 1 30); do kill -0 $PIDS 2>/dev/null || break; sleep 0.1; done
    kill -KILL $PIDS 2>/dev/null
    did=1
    rm -rf "$CGC_CACHE"/*.tmp
fi
rm -f "$PIDF"
bash "$CGC_TOOLS/killgame.sh"
echo "cancelled=$did"
