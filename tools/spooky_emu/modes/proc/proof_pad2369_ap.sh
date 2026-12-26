#!/bin/bash
# proof_pad2369_ap.sh <pad folder> <out dir> <pkg> "<switch|wait:s|shot:name> ..." - PAD-2369's NEW mode
# (proof_pad2369.py <label> <out> ap) in an American Pinball game, hidden and muted. As root, PAD_SLOT / PAD_LABEL set.
set -u
PAD=$1; OUT=$2; PKG=$3; STEPS=$4
T=$(cd "$(dirname "$0")/../../../ap_emu" && pwd)
. "$T/appath.sh"
mkdir -p "$OUT"; rm -f "$OUT"/*.png "$OUT/padmodes.log" "$AP_RIG/padmodes.log"
sw() { python3 "$T/sw.py" "$@" >/dev/null 2>&1; }
export PAD_VISIBLE=0 PADMODES_DIR=$PAD
bash "$T/watch.sh" "$PKG" > "$OUT/watch.log" 2>&1
grep -q "running=1" "$OUT/watch.log" || { echo "the game did not come up"; tail -5 "$OUT/watch.log"; exit 3; }
for _ in $(seq 1 60); do grep -q "joined the game" "$AP_RIG/padmodes.log" 2>/dev/null && break; sleep 1; done
sleep 5
for _ in 1 2 3 4; do sw coin1; sleep 1.2; done; sw startButton
for _ in $(seq 1 40); do                         # the rig serves the ball to the lane: the game's own state says so
    sleep 1; python3 "$T/sw.py" --state >/dev/null 2>&1; sleep 0.5
    tail -6 "$AP_RIG/rig.log" | grep "state: active" | tail -1 | grep -qw shooter && break
done
sw shooter open; sleep 4
for s in $STEPS; do
    case "$s" in
        wait:*) sleep "${s#wait:}" ;;
        shot:*) bash "$T/shot.sh" "$OUT/${s#shot:}.png" >/dev/null 2>&1 ;;
        *) sw "$s"; sleep 1 ;;
    esac
done
cp "$AP_RIG/padmodes.log" "$OUT/padmodes.log" 2>/dev/null
grep -a -A8 Traceback "$AP_RIG/game.out" 2>/dev/null | head -30
bash "$T/killgame.sh" >/dev/null 2>&1
echo "AP walk done"
