#!/bin/bash
# proof_pad2655_s3.sh <card> <stage dir> <out dir> - two saved players with different handicaps on a Spike 3 title (one
# slot, hidden and muted). As root in WSL. <stage dir>: proof_pad2655_s3stage.py's. AFTER_START: a switch that leaves
# the game's own select at a ball's start. NAMES="" plays with none.
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/spike3_emu
CARD=$1 STAGE=$2 OUT=$3; AS=${AFTER_START:-ACTION BUTTON}; NAMES=${NAMES-Ann:2 Bob:-2}
rm -rf "$OUT"; mkdir -p "$OUT"; N=$(bash "$T/s3slot.sh" free); SD=/var/tmp/pad-s3/slot$N; D=$SD/connectivity.up/dump
rm -f "$D/mode.log"; SRV=
say() { echo "$(date +%T) $*"; }
PAD_LABEL=PAD-2655 PAD_HIDDEN=1 PAD_S3_MODE_SO=$W/tools/spike2_emu/modes/sdk/prebuilt/mode64.so PAD_S3_MODE_FILES=$STAGE \
    bash "$T/s3run.sh" "$CARD" --slot "$N" --fresh --bus --bridge --secs "${SECS:-1200}" > "$OUT/s3run.log" 2>&1 < /dev/null & RUN=$!
say "slot $N"
P() { python3 "$T/s3press.py" "$@" > /dev/null 2>&1 < /dev/null; }
shot() { f=$(ls -t "$SD/frames/"*.png 2>/dev/null | sed -n 2p); [ -n "$f" ] && cp "$f" "$OUT/$1.png"; }
end() { cp "$D/mode.log" "$OUT/mode.log"; kill $RUN $SRV 2>/dev/null; sleep 3; say "$1"; grep -aE "names:|handicap" "$OUT/mode.log" | grep -v census | head -30 | cut -c1-160; echo JOB DONE; exit; }
for i in $(seq 1500); do touch "$D/handlog.on" 2>/dev/null; grep -qaE "gate is in|armed:" "$D/mode.log" 2>/dev/null && break; kill -0 $RUN 2>/dev/null || break; sleep 0.4; done
G=
for p in $(pgrep -f game); do grep -q "slot$N/" "/proc/$p/mountinfo" 2>/dev/null && [ -e "/proc/$p/root/connectivity/dump/mode.log" ] && [ ! -e "/proc/$p/root/mnt/c" ] && G=$p; done
say "game process ${G:-none}"; [ -n "$G" ] || { tail -n 5 "$OUT/s3run.log"; end "no game process"; }
nsenter -t "$G" -n python3 "$W/scripts/proof_pad2655_server.py" 8867 "$OUT" > "$OUT/server.out" 2>&1 < /dev/null & SRV=$!
sleep "${ATTRACT:-60}"; shot attract
[ -n "$NAMES" ] && nsenter -t "$G" -n python3 "$W/scripts/proof_pad2655_phone.py" 8867 $NAMES > "$OUT/phone.txt" 2>&1; sleep 8
P coin "$N" 12; sleep 1
for i in 1 2; do P sw "$N" "START BUTTON" 200; sleep 5; done
for b in 1 2 3 4; do
    P sw "$N" "$AS" 200; sleep 6; shot "turn$b"
    for i in $(seq "${HITN:-12}"); do for s in "LEFT SLINGSHOT" "RIGHT SLINGSHOT" "LEFT RAMP" "RIGHT RAMP" "LEFT ORBIT"; do P sw "$N" "$s" 80; done; done
    was=$(grep -ac "'s turn" "$D/mode.log")
    for t in 1 2 3 4 5; do sleep 8; P drain "$N"; sleep 10; [ "$(grep -ac "'s turn" "$D/mode.log")" -gt "$was" ] && break; done
    say "turn $b over"
done
end "$(grep -ac 'the game reads adjustment' "$D/mode.log") changed reads"
