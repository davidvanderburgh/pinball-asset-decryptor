#!/bin/bash
# proof_pad2467_s3.sh <card> <stage dir> <voices dir> <out dir> - four players' names shown and spoken at each turn on a
# Spike 3 title (one slot, hidden and muted). As root in WSL. <stage dir>: game.port, scorefeed.cfg to 127.0.0.1:8867,
# captions.padgfx. AFTER_START: a switch that leaves the game's own select at a ball's start.
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/spike3_emu
CARD=$1 STAGE=$2 V=$3 OUT=$4; TURNS=${TURNS:-6}; AS=${AFTER_START:-ACTION BUTTON}
rm -rf "$OUT"; mkdir -p "$OUT"; N=$(bash "$T/s3slot.sh" free); SD=/var/tmp/pad-s3/slot$N; D=$SD/connectivity.up/dump
rm -f "$D/mode.log"; SRV=; W1=
say() { echo "$(date +%T) $*"; }
PAD_LABEL=PAD-2467 PAD_HIDDEN=1 PAD_S3_MODE_SO=$W/tools/spike2_emu/modes/sdk/prebuilt/mode64.so PAD_S3_MODE_FILES=$STAGE \
    bash "$T/s3run.sh" "$CARD" --slot "$N" --fresh --bus --bridge --secs "${SECS:-1500}" > "$OUT/s3run.log" 2>&1 < /dev/null & RUN=$!
say "slot $N"
P() { python3 "$T/s3press.py" "$@" > /dev/null 2>&1 < /dev/null; }
shot() { f=$(ls -t "$SD/frames/"*.png 2>/dev/null | sed -n 2p); [ -n "$f" ] && cp "$f" "$OUT/$1.png"; }
turns() { local c; c=$(grep -ac "names: player [1-4]'s turn" "$D/mode.log" 2>/dev/null); echo "${c:-0}"; }
end() { cp "$D/mode.log" "$OUT/mode.log"; kill $RUN $SRV $W1 2>/dev/null; sleep 3; say "$1"; grep -a "names:" "$OUT/mode.log" | cut -c1-140; echo JOB DONE; exit; }
for i in $(seq 300); do grep -qa "gate is in" "$D/mode.log" 2>/dev/null && break; kill -0 $RUN 2>/dev/null || break; sleep 2; done
G=
for p in $(pgrep -f game); do grep -q "slot$N/" "/proc/$p/mountinfo" 2>/dev/null && [ -e "/proc/$p/root/connectivity/dump/mode.log" ] && [ ! -e "/proc/$p/root/mnt/c" ] && G=$p; done
say "game process ${G:-none}"; [ -n "$G" ] || { tail -n 5 "$OUT/s3run.log"; end "no game process"; }
nsenter -t "$G" -n python3 "$W/scripts/proof_pad2467_server.py" 8867 "$V" "$OUT" Ann Bob Zoë Max > "$OUT/server.out" 2>&1 < /dev/null & SRV=$!
sleep "${ATTRACT:-60}"; shot attract
( n=0; while :; do t=$(turns); [ "$t" -gt "$n" ] && { n=$t; for i in 1 2 3 4; do sleep 0.7; shot "turn${n}_$i"; done; }; sleep 0.1; done ) & W1=$!
for i in $(seq 4); do P coin "$N" 4; sleep 1; done
for i in 1 2 3 4; do P sw "$N" "START BUTTON" 200; sleep 5; done
say "started, $(turns) turn(s)"
for b in $(seq 1 14); do
    [ "$(turns)" -ge "$TURNS" ] && break
    P sw "$N" "$AS" 200; sleep 6; P sw "$N" "LEFT SLINGSHOT" 100; sleep 2; was=$(turns)
    for t in 1 2 3 4 5; do sleep 8; P drain "$N"; sleep 10; [ "$(turns)" -gt "$was" ] && break; done
    say "ball $b: $(turns) turns"
done
sleep 6; shot end; end "$(turns) turns"
