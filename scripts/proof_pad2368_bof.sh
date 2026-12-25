#!/bin/bash
# proof_pad2368_bof.sh <title> <update> <out dir> "<coin> <start> <launch>" "<switch numbers>"
# One BoF game on a rig slot of its own, hidden and muted, with <out dir>/pad laid over it: starts a game, presses
# each switch once, takes a picture.  BOF_KEYS comes in the environment (proof_pad2368_bof.py), never on the command line.
set -u
TITLE=$1 UPD=$2 OUT=$3 SWS=$5
read -r COIN START LAUNCH <<< "$4"
R=$(cd "$(dirname "$0")/.." && pwd)
T=$R/tools/bof_emu
L=$R/tools/spike2_emu/riglock.sh
WHO=PAD-2368-$TITLE
S=
for k in $(seq 1 60); do
    S=$(bash "$L" take --any "$WHO" "own modes $TITLE" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 10
done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
echo "slot $S"
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 BOF_TITLE=$TITLE BOF_PAD_OVERLAY=$OUT/pad
. "$T/bofpath.sh"
LOG=$BOF_RIG/pad/pad_modes.log
stop_game() { bash "$T/killgame.sh"; bash "$T/stop.sh"; } >/dev/null 2>&1
trap 'cp "$LOG" "$OUT/pad_modes.log" 2>/dev/null; stop_game; bash "$L" release "$S" "$WHO" >/dev/null 2>&1' EXIT
rm -f "$LOG"
timeout 900 bash "$T/watch.sh" "$UPD" > "$OUT/run.out" 2>&1
echo "watch.sh rc=$?"
for i in $(seq 1 100); do grep -q -a 'joined the game' "$LOG" 2>/dev/null && break; sleep 3; done
grep -q -a 'joined the game' "$LOG" || { echo "the runtime never joined"; tail -3 "$OUT/run.out"; exit 3; }
echo "runtime joined"; sleep 15
c() { bash "$T/ctl.sh" "$@" >/dev/null 2>&1; }
c tap "$COIN" 150; sleep 1; c tap "$COIN" 150; sleep 2; c tap "$START" 200; sleep 10
c tap "$LAUNCH" 200; sleep 1; c plunge; sleep 6
for n in $SWS; do c tap "$n" 200; sleep 1; done
sleep 3
bash "$T/shot.sh" "$OUT/shot.png" >/dev/null 2>&1
echo "done"
