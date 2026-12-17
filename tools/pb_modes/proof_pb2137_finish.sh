#!/bin/bash
# proof_pb2137_finish.sh <out> - PAD-2137: finish proof_pb2137.sh's game when the rig's flipper plunge no longer
# launches (Queen "between songs": SHOOT ALBUM ALLEY, the PLUNGE BALL screen, the launch coil never fires): each ball
# in the shooter lane is taken out by hand (its switch opened), one playfield switch made, then drained, until the game
# is over; the result box is shot and the report the test server gets printed. PAD_SLOT / PAD_LABEL set, as root.
set -u
OUT=$1
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(cd "$HERE/../pbio_emu" && pwd); . "$T/pbiopath.sh"; R=$PBIO_RIG
exec > >(tee -a "$OUT/run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@" >/dev/null; }
say() { echo "[$(date +%T)] $*"; }
shot() { bash "$T/shot.sh" "$OUT/$1.png" main >/dev/null 2>&1; say "shot $1"; }
shooter() { bash "$T/ctl.sh" state | grep -qE "\"shooter\": (1|true)"; }
LOG=$R/vm/padvm.log
NS=$(cat "$R/ns.pid")
nsenter -t "$NS" -n busybox ip addr add 10.99.0.1/32 dev lo 2>/dev/null   # PAD-Runtime has no ip(8)
nsenter -t "$NS" -n python3 "$HERE/proof_pb2137.py" sink 8099 "$OUT/posts.txt" &
SINK=$!
trap 'kill $SINK 2>/dev/null' EXIT
# NEWGAME=1: a second two-player game on the running rig first (its game_over lines counted from now)
G0=$(grep -c "co-op: game over" "$LOG")
if [ "${NEWGAME:-0}" = 1 ]; then
    for _ in 1 2 3 4 5 6 7 8; do ctl tap 82; sleep 1.4; done
    ctl tap 75; sleep 4; ctl tap 75; sleep 3; say "a new two-player game"
fi
over() { [ "$(grep -c "co-op: game over" "$LOG")" -gt "$G0" ] || { [ "${NEWGAME:-0}" = 0 ] && [ "$G0" -gt 0 ]; }; }
L=0
for i in $(seq 1 80); do
    over && break
    if shooter; then say "ball in the lane: out by hand, a switch, drained"; ctl sw 59 0; sleep 1.5
        L=$((L + 1)); if [ "${NEWGAME:-0}" = 1 ] && [ "$L" -le 2 ]; then say "one left ramp"; ctl tap 4; else ctl tap 0; fi
        sleep 1.5; fi
    ctl drain; sleep 4
done
over && { sleep 1.5; shot g2_result${NEWGAME:+_2}; }
for _ in $(seq 1 40); do grep -q "score feed: game [0-9]* posted" "$LOG" && break; sleep 1; done
sleep 2
echo "--- padvm.log"
grep -a "modes:\|co-op\|score feed" "$LOG" | tail -40
cp "$LOG" "$OUT/padvm${NEWGAME:+_2}.log"
echo "--- coop.scores"; cat "$R/vm/coop.scores" 2>/dev/null && cp "$R/vm/coop.scores" "$OUT/"
echo "--- the test server got"
cat "$OUT/posts.txt" 2>/dev/null
