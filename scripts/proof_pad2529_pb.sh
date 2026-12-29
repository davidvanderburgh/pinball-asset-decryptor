#!/bin/bash
# PAD-2529 on a Queen, Alien or ABBA, hidden and muted: room lights with no score feed.  A game by hand: a jackpot
# sound, a multiball, a tilt, the game over; a second light never answers.  PAD-Runtime, as root, PAD_SLOT and PAD_LABEL
# set:   bash proof_pad2529_pb.sh <vm dir> <out> <upd> <JP switch no> <MB switch no>
set -u
VMD=$1; OUT=$2; UPD=$3; JP=$4; MB=$5
HERE=$(cd "$(dirname "$0")" && pwd); T=$(cd "$HERE/../tools/pbio_emu" && pwd); . "$T/pbiopath.sh"; R=$PBIO_RIG
mkdir -p "$OUT"; rm -f "$OUT/light.jsonl"; exec > >(tee "$OUT/run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
tap() { ctl tap "$1" >/dev/null; sleep "${2:-1.3}"; }
KIDS=; LOG=$R/vm/padvm.log
finish() { kill $KIDS 2>/dev/null; cp -f "$LOG" "$OUT/padvm.log"; bash "$T/killgame.sh" >/dev/null 2>&1; say RUN-DONE; }
trap finish EXIT
export PAD_VISIBLE=0
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$OUT/watch.log" 2>&1
grep -q "running=1\|attract" "$OUT/watch.log" || { say "the game did not come up"; tail -5 "$OUT/watch.log"; exit 3; }
grep "room lights" "$LOG" || { say "the lights were not armed"; exit 4; }
nsenter -t "$(cat "$R/ns.pid")" -n python3 "$HERE/../tests/wled_stand_in.py" --port 8529 --log "$OUT/light.jsonl" & KIDS=$!
python3 -u "$HERE/proof_pad2529_clock.py" "$LOG" > "$OUT/clocked.log" & KIDS="$KIDS $!"
python3 "$HERE/proof_pad2616_follow.py" "$OUT/room.txt" bash "$T/roomwatch.sh" follow & KIDS="$KIDS $!"      # PAD-2616
KEY=$(ctl state | python3 -c "import json,sys;print(json.load(sys.stdin)['key'])")
eval "$(python3 -c "
import sys; sys.path.insert(0, '$T'); import pbiotitles as t; b = t.get('$KEY')['buttons']
print('COIN=%d START=%d TILT=%d' % (b['coin'], b['start'], b['tilt']))")"
sleep 3; for _ in 1 2 3 4; do tap "$COIN" 1.4; done
say start; tap "$START" 2
shooter() { ctl state | grep -qE "\"shooter\": (1|true)"; }
for _ in $(seq 1 60); do shooter && break; sleep 1; done
sleep 2; say plunge; ctl plunge >/dev/null; sleep 5
say "the jackpot sound"; tap "$JP" 10
say "multiball"; tap "$MB" 5; shooter && ctl plunge >/dev/null; sleep 8
say "one ball drains until one is left"
for _ in 1 2 3 4; do ctl drain >/dev/null; sleep 5; shooter && { ctl plunge >/dev/null; sleep 2; }
    grep -q "multiball.*over\|playing look" <(tail -3 "$OUT/clocked.log") && break; done
for ball in 1 2 3 4 5; do
    grep -q "game over: " "$OUT/clocked.log" && break
    say "tilt"; for _ in 1 2 3 4; do tap "$TILT" 1.6; done; sleep 3
    for _ in 1 2 3 4 5 6 7 8; do ctl drain >/dev/null; sleep 3; shooter && break; grep -q "game over: " "$OUT/clocked.log" && break; done
    sleep 2; shooter && { ctl plunge >/dev/null; sleep 4; }
done
sleep 4; say "slot state: $(ctl state | cut -c1-200)"
