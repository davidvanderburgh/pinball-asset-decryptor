#!/bin/bash
# proof_pb2495.sh <vm dir> <out dir> <upd> <start switch> <hit switch> - PAD-2495's modes in C (proof_pb2495.py) played on
# a Queen (tools/pbio_emu) or a Predator (tools/pb_emu), hidden and muted. As root in PAD-Runtime, PAD_SLOT / PAD_LABEL set.
set -u
VMD=$1; OUT=$2; UPD=$3; SW=$4; HIT=$5
case "$(basename "$UPD")" in
    pbpp_*) FAST=1; T=$(cd "$(dirname "$0")/../pb_emu" && pwd); . "$T/pbpath.sh"; R=$PB_RIG ;;
    *) FAST=0; T=$(cd "$(dirname "$0")/../pbio_emu" && pwd); . "$T/pbiopath.sh"; R=$PBIO_RIG ;;
esac
mkdir -p "$OUT"
exec > >(tee "$OUT/run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
RC=0
waitlog() { for _ in $(seq 1 $((${2:-15} * 2))); do grep -qiE "$1" "$LOG" && { say "ok: $1"; return 0; }; sleep 0.5; done; say "NEVER SAW: $1"; RC=1; }
hit() { ctl tap "$1" >/dev/null; sleep 0.5; }
export PAD_VISIBLE=0
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$OUT/watch.log" 2>&1
grep -q "running=1\|attract" "$OUT/watch.log" || { say "the game did not come up"; tail -5 "$OUT/watch.log"; exit 3; }
LOG=$R/vm/padvm.log
if [ "$FAST" = 1 ]; then
    COIN=$(python3 -c "import sys; sys.path.insert(0, '$T'); import pbtitles as t; print(t.TITLES['predator']['cabinet']['coin'])")
    START=$(python3 -c "import sys; sys.path.insert(0, '$T'); import pbtitles as t; print(t.TITLES['predator']['cabinet']['start'])")
else COIN=82; START=75; fi
sleep 3
for _ in 1 2 3 4; do ctl tap $COIN >/dev/null; sleep 1.4; done
ctl tap $START >/dev/null
for _ in $(seq 1 60); do ctl state | grep -qE "\"shooter\": (1|true)" && break; sleep 1; done
sleep 2; ctl plunge >/dev/null; sleep 3
hit "$SW"
waitlog "over|lamp 1, no lamp 0, run 1, div 0" 10
for _ in $(seq 1 11); do hit "$HIT"; done
bash "$T/shot.sh" "$OUT/playing.png" main >/dev/null 2>&1
waitlog "code: .*is loaded"; waitlog "place "; waitlog "ball start, player 1"; waitlog "hit 10 "
for k in crash zero stuck; do hit "$HIT"; sleep 2.5; waitlog "$k: .*switched off until the next power-up" 20; done
waitlog "over: .* hits" 60
if [ "$FAST" = 1 ]; then pb_game_alive; else pbio_game_alive; fi && say "game still running" || { say "GAME GONE"; RC=1; }
N=$(grep -c "says\|hit " "$LOG"); hit "$SW"; hit "$HIT"; waitlog "run 2"
echo "--- padvm.log"; grep -E "code|says|crash|zero|stuck|place|over" "$LOG" | cut -c1-190 | tail -60
cp "$LOG" "$OUT/padvm.log"
echo "rc=$RC"; exit $RC
