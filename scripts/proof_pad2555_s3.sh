#!/bin/bash
# proof_pad2555_s3.sh <card> <stage dir> <rounds.json> <out dir> - chat votes on a Spike 3 title (one slot, hidden and
# muted). As root in WSL. <stage dir>: scripts/proof_pad2555_stage.py. CT_COUNT: how many votes to wait for.
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/spike3_emu
CARD=$1 STAGE=$2 ROUNDS=$3 OUT=$4
rm -rf "$OUT"; mkdir -p "$OUT"; N=$(bash "$T/s3slot.sh" free); SD=/var/tmp/pad-s3/slot$N; D=$SD/connectivity.up/dump
rm -f "$D/mode.log"; SRV=; J=$OUT/server.jsonl; PORT=$(sed -n 's#^feed .*:\([0-9]*\)/.*#\1#p' "$STAGE/scorefeed.cfg")
say() { echo "$(date +%T) $*"; }
PAD_LABEL=PAD-2555 PAD_HIDDEN=1 PAD_S3_MODE_SO=$W/tools/spike2_emu/modes/sdk/prebuilt/mode64.so PAD_S3_MODE_FILES=$STAGE \
    bash "$T/s3run.sh" "$CARD" --slot "$N" --fresh --bus --bridge --secs "${SECS:-900}" > "$OUT/s3run.log" 2>&1 < /dev/null & RUN=$!
say "slot $N"
P() { python3 "$T/s3press.py" "$@" > /dev/null 2>&1 < /dev/null; }
shot() { f=$(ls -t "$SD/frames/"*.png 2>/dev/null | sed -n 2p); [ -n "$f" ] && cp "$f" "$OUT/$1.png"; }
count() { local c; c=$(grep -ac "$1" "$J" 2>/dev/null); echo "${c:-0}"; }
end() { cp "$D/mode.log" "$OUT/mode.log"; kill $RUN $SRV 2>/dev/null; sleep 3; say "$1"; grep -a "chat:" "$OUT/mode.log" | cut -c1-140; echo JOB DONE; exit; }
for i in $(seq 300); do grep -qa "gate is in" "$D/mode.log" 2>/dev/null && break; kill -0 $RUN 2>/dev/null || break; sleep 1; done
G=
for p in $(pgrep -f game); do grep -q "slot$N/" "/proc/$p/mountinfo" 2>/dev/null && [ -e "/proc/$p/root/connectivity/dump/mode.log" ] && [ ! -e "/proc/$p/root/mnt/c" ] && G=$p; done
say "game process ${G:-none}"; [ -n "$G" ] || { tail -n 5 "$OUT/s3run.log"; end "no game process"; }
nsenter -t "$G" -n python3 "$W/scripts/proof_pad2555_server.py" "$PORT" "$OUT" "$ROUNDS" > "$OUT/server.out" 2>&1 < /dev/null & SRV=$!
sleep "${ATTRACT:-60}"; shot attract
P coin "$N" 4; sleep 2; P sw "$N" "START BUTTON" 200; sleep 6; P sw "$N" "ACTION BUTTON" 200; say started
n=0
for i in $(seq 700); do
    [ "$(count '"said": "open"')" -gt "$n" ] && { n=$((n + 1)); say "vote $n"; sleep 9; shot "v${n}_open"; sleep 5; shot "v${n}_won"; sleep 2; shot "v${n}_after"; }
    [ $(($(count '"said": "done"') + $(count '"said": "none"'))) -ge "${CT_COUNT:-4}" ] && break
    sleep 0.4
done
sleep 3; end "$n votes"
