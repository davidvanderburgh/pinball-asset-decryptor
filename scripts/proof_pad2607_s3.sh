#!/bin/bash
# proof_pad2607_s3.sh <card> <P7_DIR> - proof_pad2607.py's Spike 3 mode (stage3) played on one Spike 3 slot, hidden and
# muted. As root in WSL. Leaves mode.log, start.png and end.png in P7_DIR.
CARD=${1:?card} D=${2:?folder}; W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/spike3_emu
. "$D/run.env"
export PAD_LABEL=PAD-2607 PAD_HIDDEN=1 PAD_AUDIO=0 PAD_SPIKE3_STORE=${PAD_SPIKE3_STORE:-/var/tmp/PAD-2607_s3store}
mkdir -p "$PAD_SPIKE3_STORE"
say() { echo "$(date +%T) $*"; }
python3 "$T/s3store.py" path "$CARD" > /dev/null 2>&1 || python3 "$T/s3store.py" build "$CARD" > "$D/store.log" 2>&1 < /dev/null \
    || { say "store: $(tail -1 "$D/store.log")"; echo S3DONE; exit 3; }
N=$(bash "$T/s3slot.sh" free); SD=/var/tmp/pad-s3/slot$N; X=$SD/connectivity.up/dump; rm -f "$X/mode.log"
bash "$T/s3run.sh" "$CARD" --slot "$N" --fresh --bus --bridge --secs 900 > "$D/run.log" 2>&1 < /dev/null & RUN=$!
trap 'kill $RUN 2>/dev/null; sleep 2; bash "$T/s3slot.sh" trim "$N" >/dev/null 2>&1; echo S3DONE' EXIT
say "slot $N"
for _ in $(seq 240); do grep -qa "gate is in" "$X/mode.log" 2>/dev/null && break; kill -0 $RUN 2>/dev/null || break; sleep 2; done
grep -qa "gate is in" "$X/mode.log" 2>/dev/null || { say "no game: $(tail -3 "$D/run.log")"; exit 3; }
say "game up"; sleep 60
P() { python3 "$T/s3press.py" "$@" > /dev/null 2>&1 < /dev/null; }
pic() { local f; f=$(ls -t "$SD/frames/"*.png 2>/dev/null | sed -n 2p); [ -n "$f" ] && cp "$f" "$D/$1.png"; }
P coin "$N" 4; sleep 2; P sw "$N" "START BUTTON" 200; sleep 8; P sw "$N" "ACTION BUTTON" 200; sleep 14
say started
python3 -c 'import json,sys; p=json.load(open(sys.argv[1])); print("\n".join(p["press"]))' "$D/plays.json" > "$D/press.txt"
i=0
while read -r name; do i=$((i + 1)); say "press $name"; P sw "$N" "$name" 150; sleep 2; [ $i = 3 ] && pic start; done < "$D/press.txt"
for _ in $(seq 60); do grep -aq "\] END" "$X/mode.log" && break; sleep 1; done
pic end; cp "$X/mode.log" "$D/mode.log"; grep -aE "\] (START|END)" "$D/mode.log" | cut -c1-140
