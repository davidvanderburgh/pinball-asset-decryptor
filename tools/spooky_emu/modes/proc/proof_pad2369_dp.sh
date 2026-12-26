#!/bin/bash
# proof_pad2369_dp.sh <modes folder> <out dir> <image> <update zip> "<switch|wait:s|shot:name> ..." - PAD-2369's NEW mode
# (proof_pad2369.py <label> <out> dp) in The Big Lebowski, hidden and muted. As root, PAD_SLOT / PAD_LABEL set.
set -u
PAD=$1; OUT=$2; IMG=$3; UPD=$4; STEPS=$5
T=$(cd "$(dirname "$0")/../../../dp_emu" && pwd)
. "$T/dppath.sh"
LOG=$DP_RIG/vm/padmodes.log
mkdir -p "$OUT"; rm -f "$OUT"/*.png "$OUT/padmodes.log" "$LOG"
sw() { python3 "$T/sw.py" "$@" >/dev/null 2>&1; }
export PAD_VISIBLE=0 PADMODES_DIR=$PAD
bash "$T/watch.sh" "$IMG" "$UPD" > "$OUT/watch.log" 2>&1
grep -q "running=1" "$OUT/watch.log" || { echo "the game did not come up"; tail -5 "$OUT/watch.log"; exit 3; }
for _ in $(seq 1 60); do grep -q "joined the game" "$LOG" 2>/dev/null && break; sleep 1; done
sleep 5
sw credit1; sleep 1; sw credit1; sleep 1; sw startButton; sleep 6
sw shooterLane down; sleep 2; sw launchButton; sleep 1; sw shooterLane up; sleep 3
for s in $STEPS; do
    case "$s" in
        wait:*) sleep "${s#wait:}" ;;
        shot:*) bash "$T/shot.sh" "$OUT/${s#shot:}.png" >/dev/null 2>&1 ;;
        *) sw "$s"; sleep 1 ;;
    esac
done
cp "$LOG" "$OUT/padmodes.log" 2>/dev/null
grep -a -A8 Traceback "$DP_RIG/game.out" 2>/dev/null | head -30
bash "$T/killgame.sh" >/dev/null 2>&1
echo "DP walk done"
