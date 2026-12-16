#!/bin/bash
# drive.sh WHICH MINUTES: start a game on slot 177 and keep hitting scoring switches; a frame after each new pick.
set -u
WHICH=$1; MIN=${2:-20}; SLOT=${SLOT:-177}
T=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2177/tools/spike3_emu
P="python3 $T/s3press.py"
OUT=/mnt/c/tmp/PAD-2177/rig/out_$WHICH${TAG:-}; mkdir -p "$OUT/frames"
PL=$OUT/picks.log; SD=/var/tmp/pad-s3/slot$SLOT
frame() { F=$(ls $SD/frames/frame_*.png 2>/dev/null | sort -t_ -k2 -n | tail -2 | head -1); [ -n "$F" ] && cp "$F" "$OUT/frames/$1.png"; }
SWS=("LEFT ORBIT" "BERRY TARGET CENTER" "SPINNER OPTO" "RIGHT ORBIT" "LOWER LEFT TARGET-TOP" "PSYDUCK TARGET" "BERRY TARGET LEFT" "LOWER RIGHT TARGET-TOP" "REAR RAMP MADE" "BERRY TARGET RIGHT")
[ -n "${EXTRA:-}" ] && SWS+=("LEFT RAMP ENTER OPTO" "LEFT RAMP MADE 1 OPTO" "RIGHT RAMP MADE OPTO" "BOWL OPTO" "TOP LANE LEFT" "CAPTIVE BALL-TARGET")
started() { grep -aq "node 8 coil 0 armed" $SD/bridge.log; }
for k in 1 2 3 4; do
  $P sw $SLOT "START BUTTON"; sleep 10
  started && break
done
echo "[drive] start presses $k at $(date +%T)"; frame start
for k in $(seq 1 6); do out=$($P plunge $SLOT 2>&1 | tail -1); echo "[drive] plunge $k: $out"; echo "$out" | grep -q "nothing in the shooter" || break; sleep 4; done
END=$(( $(date +%s) + MIN * 60 )); n=0; seen=$(grep -c "^PICK" $PL)
while [ "$(date +%s)" -lt "$END" ]; do
  s=${SWS[$(( n % ${#SWS[@]} ))]}; n=$((n + 1))
  $P sw $SLOT "$s" > /dev/null 2>&1; sleep ${GAP:-1.5}
  c=$(grep -c "^PICK" $PL)
  if [ "$c" -gt "$seen" ]; then
    seen=$c; echo "[drive] $(date +%T) pick #$c: $(grep '^PICK' $PL | tail -1)"
    ( sleep 4; frame "pick_$c" ) &
  fi
  # every 60 hits: is a ball still in play? (drained -> plunge the next one)
  if [ $(( n % 40 )) = 0 ]; then
    out=$($P plunge $SLOT 2>&1 | tail -1); echo "$out" | grep -q "nothing in the shooter" || echo "[drive] $(date +%T) plunged: $out"
  fi
done
frame end
echo "[drive] done at $(date +%T), $n hits, $(grep -c '^PICK' $PL) picks"
