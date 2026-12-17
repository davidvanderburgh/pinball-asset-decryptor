#!/bin/bash
# catch.sh MIN: hit the captive (Poke) ball switches on slot 177; a frame each time a property >= 266 is stored
T=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2177/tools/spike3_emu
P="python3 $T/s3press.py"; SD=/var/tmp/pad-s3/slot177; PL=/mnt/c/tmp/PAD-2177/rig/out_dex2/picks.log
END=$(( $(date +%s) + ${1:-4} * 60 )); n=0
while [ "$(date +%s)" -lt "$END" ]; do
  for s in "LEFT ORBIT" "BERRY TARGET CENTER" "CAPTIVE BALL-TARGET" "SPINNER OPTO" "RIGHT ORBIT" "CAPTIVE BALL-TARGET" "PSYDUCK TARGET" "REAR RAMP MADE" "CAPTIVE BALL-TARGET" "BERRY TARGET RIGHT"; do $P sw 177 "$s" >/dev/null 2>&1; sleep 1; done
  n=$((n+1)); [ $((n % 3)) = 0 ] && { F=$(ls $SD/frames/frame_*.png | sort -t_ -k2 -n | tail -2 | head -1); cp $F /mnt/c/tmp/PAD-2177/rig/out_dex2/frames/catch_$n.png; }
done
echo "[catch] done $n rounds"
