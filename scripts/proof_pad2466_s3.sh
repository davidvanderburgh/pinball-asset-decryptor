#!/bin/bash
# proof_pad2466_s3.sh <card> <stage dir> <out dir> - a kept photo shown in attract on a Spike 3 title, then a high score
# and its own photo (one slot, hidden and muted). As root in WSL. <stage dir>: game.port, scorefeed.cfg to
# 127.0.0.1:8867, mode.cfg (scores billions). SEED: the app's title for the kept photo.
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/spike3_emu
CARD=$1 STAGE=$2 OUT=$3; AS=${AFTER_START:-ACTION BUTTON}
rm -rf "$OUT"; mkdir -p "$OUT"; N=$(bash "$T/s3slot.sh" free); SD=/var/tmp/pad-s3/slot$N; D=$SD/connectivity.up/dump
rm -f "$D/mode.log"; SRV=
say() { echo "$(date +%T) $*"; }
PAD_LABEL=PAD-2466 PAD_HIDDEN=1 PAD_S3_MODE_SO=$W/tools/spike2_emu/modes/sdk/prebuilt/mode64.so PAD_S3_MODE_FILES=$STAGE \
    bash "$T/s3run.sh" "$CARD" --slot "$N" --fresh --bus --bridge --secs "${SECS:-1200}" > "$OUT/s3run.log" 2>&1 < /dev/null & RUN=$!
say "slot $N"
P() { python3 "$T/s3press.py" "$@" > /dev/null 2>&1 < /dev/null; }
shot() { f=$(ls -t "$SD/frames/"*.png 2>/dev/null | sed -n 2p); [ -n "$f" ] && cp "$f" "$OUT/$1.png"; }
count() { local c; c=$(grep -ac "$1" "$D/mode.log" 2>/dev/null); echo "${c:-0}"; }
end() { shot last; cp "$D/mode.log" "$OUT/mode.log"; kill $RUN $SRV 2>/dev/null; sleep 3; say "$1"; grep -a "photos:" "$OUT/mode.log" | cut -c1-140; echo JOB DONE; exit; }
upto() { local i; for i in $(seq "$3"); do [ "$(count "$1")" -gt "$2" ] && return 0; sleep 1; done; return 1; }
upto "gate is in" 0 600
G=
for p in $(pgrep -f game); do grep -q "slot$N/" "/proc/$p/mountinfo" 2>/dev/null && [ -e "/proc/$p/root/connectivity/dump/mode.log" ] && [ ! -e "/proc/$p/root/mnt/c" ] && G=$p; done
say "game process ${G:-none}"; [ -n "$G" ] || { tail -n 5 "$OUT/s3run.log"; end "no game process"; }
nsenter -t "$G" -n python3 "$W/scripts/proof_pad2466_server.py" 8867 "$OUT" --seed "$SEED" AMY 91234560 > "$OUT/server.out" 2>&1 < /dev/null & SRV=$!
sleep "${ATTRACT:-60}"          # the game's own start, before it takes a coin
upto "is shown" "$(count "is shown")" 180 || end "the kept photo never came up"
for i in 1 2 3; do sleep 1.2; shot "attract$i"; done; say "the kept photo is shown"
for i in 1 2 3 4; do P coin "$N" 4; sleep 1; done
for i in 1 2 3; do P sw "$N" "START BUTTON" 200; sleep 5; grep -qa "in_game . -> 1" "$D/mode.log" && break; done; was=$(count "is shown")
for b in 1 2 3 4 5 6 7 8; do
    grep -qa 'high score is under' "$D/mode.log" && break
    P sw "$N" "$AS" 200; sleep 6; [ "$b" = 1 ] && { echo 1 > "/proc/$G/root/connectivity/dump/mode.start"; sleep 3; }
    for i in 1 2 3 4 5; do P sw "$N" "LEFT SLINGSHOT" 100; sleep 1; done; shot "play$b"
    for t in 1 2 3; do sleep 8; P drain "$N"; done; sleep 8
    grep -q '"photo": *{' "$OUT/server.jsonl" && break
    grep -a "game: in_game" "$D/mode.log" | tail -1 | grep -q "1 -> 0" && for i in $(seq 14); do grep -qa 'high score is under' "$D/mode.log" && break; P sw "$N" "START BUTTON" 200; sleep 3; done
done
for i in $(seq 60); do grep -q '"photo": *{' "$OUT/server.jsonl" && break; sleep 1; done; grep -q '"photo": *{' "$OUT/server.jsonl" || end "no photo was asked for after $b balls"
upto "is shown" "$was" 90 || end "the new photo never came up"
for i in 1 2 3; do sleep 1.2; shot "new$i"; done; end "the new photo is shown"
