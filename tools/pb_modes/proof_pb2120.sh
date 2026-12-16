#!/bin/bash
# proof_pb2120.sh <vm dir> <out> <upd> PF - PAD-2120 proof, step 2 (PAD-Runtime, as root, PAD_SLOT and PAD_LABEL set):
# a two-player game played to its end on a Queen, Alien or ABBA in the emulator (tools/pbio_emu), or a Predator on the
# FAST one (tools/pb_emu), hidden and muted, with proof_pb2120.py's mode folder (the score feed, live on, pointed at
# http://127.0.0.1:8099/). A test server in the game's own network gets the posts; they and padvm.log's lines are
# printed at the end.
set -u
VMD=$1; OUT=$2; UPD=$3; PF=$4
HERE=$(cd "$(dirname "$0")" && pwd)
case "$(basename "$UPD")" in
    pbpp_*) FAST=1; T=$(cd "$HERE/../pb_emu" && pwd); . "$T/pbpath.sh"; R=$PB_RIG ;;
    *) FAST=0; T=$(cd "$HERE/../pbio_emu" && pwd); . "$T/pbiopath.sh"; R=$PBIO_RIG ;;
esac
mkdir -p "$OUT"; rm -f "$OUT/posts.txt"
exec > >(tee "$OUT/run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
tap() { ctl tap "$1" >/dev/null; sleep "${2:-1.3}"; }
count() { grep -c "$1" "$LOG"; }
export PAD_VISIBLE=0
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$OUT/watch.log" 2>&1
grep -q "running=1\|attract" "$OUT/watch.log" || { say "the game did not come up"; tail -5 "$OUT/watch.log"; exit 3; }
LOG=$R/vm/padvm.log
grep "score feed: armed" "$LOG" || { say "the feed was not armed"; grep "modes:\|score feed" "$LOG" | tail; exit 4; }
NS=$(cat "$R/ns.pid")
nsenter -t "$NS" -n python3 "$HERE/proof_pb2120.py" sink 8099 "$OUT/posts.txt" &
SINK=$!
trap 'kill $SINK 2>/dev/null' EXIT
sleep 1
if [ "$FAST" = 1 ]; then
    eval "$(python3 -c "
import sys; sys.path.insert(0, '$T'); import pbtitles as t; b = t.TITLES['predator']['cabinet']
print('COIN=%d START=%d' % (b['coin'], b['start']))")"
else
    KEY=$(ctl state | python3 -c "import json,sys;print(json.load(sys.stdin)['key'])")
    eval "$(python3 -c "
import sys; sys.path.insert(0, '$T'); import pbiotitles as t; b = t.get('$KEY')['buttons']
print('COIN=%d START=%d' % (b['coin'], b['start']))")"
fi
sleep 3
for _ in 1 2 3 4; do tap $COIN 1.4; done
say "start, then a second player"
tap $START 1.5
for _ in $(seq 1 20); do grep -q "score feed: game 1 started" "$LOG" && break; sleep 1; done
sleep 3; tap $START 2
for ball in $(seq 1 6); do
    grep -q "game is over\|score feed: game 1 over\|stopped mid-ball" "$LOG" && break
    for _ in $(seq 1 60); do ctl state | grep -qE "\"shooter\": (1|true)" && break; sleep 1; done
    sleep 2
    say "ball $ball: plunge, then a few switches for points"
    ctl plunge >/dev/null; sleep 3
    for _ in $(seq 1 $ball); do tap $PF 0.6; done
    ENDS=$(count "modes: ball [0-9]* of player\|game is over\|score feed: game 1 over")
    for _ in $(seq 1 25); do
        [ "$(count "modes: ball [0-9]* of player\|game is over\|score feed: game 1 over")" -gt "$ENDS" ] && break
        if ctl state | grep -qE "\"shooter\": (1|true)"; then ctl plunge >/dev/null; sleep 3; tap $PF 1
        else ctl drain >/dev/null; sleep 3; fi
    done
done
for _ in $(seq 1 20); do grep -q "score feed: game 1 posted" "$LOG" && break; sleep 1; done
sleep 2
echo "--- padvm.log"
grep "modes: ball\|game is over\|score feed" "$LOG" | tail -40
cp "$LOG" "$OUT/padvm.log"
echo "--- the test server got"
cat "$OUT/posts.txt" 2>/dev/null
