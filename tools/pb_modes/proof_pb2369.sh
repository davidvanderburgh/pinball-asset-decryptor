#!/bin/bash
# proof_pb2369.sh <vm dir> <out dir> <upd> <start switch> - PAD-2369's VAR mode (proof_pb2369.py) played on a Queen
# (tools/pbio_emu) or a Predator (tools/pb_emu), hidden and muted: a variable's changes, an online count, the video
# mode's result and, on Predator, the flippers off and on. As root in PAD-Runtime, PAD_SLOT / PAD_LABEL set.
set -u
VMD=$1; OUT=$2; UPD=$3; SW=$4
case "$(basename "$UPD")" in
    pbpp_*) FAST=1; T=$(cd "$(dirname "$0")/../pb_emu" && pwd); . "$T/pbpath.sh"; R=$PB_RIG ;;
    *) FAST=0; T=$(cd "$(dirname "$0")/../pbio_emu" && pwd); . "$T/pbiopath.sh"; R=$PBIO_RIG ;;
esac
mkdir -p "$OUT"
exec > >(tee "$OUT/run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
RC=0
waitlog() { for _ in $(seq 1 "${2:-30}"); do grep -qE "$1" "$LOG" && { say "ok: $1"; return 0; }; sleep 0.5; done; say "NEVER SAW: $1"; RC=1; }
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
sleep 2; ctl plunge >/dev/null; sleep 4
if [ "$FAST" = 1 ]; then ctl tap "$SW" >/dev/null; else ctl sw "$SW" 1 >/dev/null; fi
waitlog "VAR says: VAR started" 20
waitlog "says: g = 1"; waitlog "says: g = 2"; waitlog "says: g became 3"
waitlog "adds 3 to VUKS"
if [ "$FAST" = 1 ]; then
    waitlog "modes: the flippers off: .*=02"; waitlog "says: g became 5"
    waitlog "modes: the flippers back as the game had them: .*="
else
    bash "$T/shot.sh" "$OUT/playing.png" main >/dev/null 2>&1
    waitlog "video mode is playing = yes"
    waitlog "video mode was won = 1" 60; waitlog "video mode.s score = "; waitlog "video mode paid = [1-9]"
    ctl sw "$SW" 0 >/dev/null
fi
waitlog "VAR says: VAR ended" 60
sleep 2
echo "--- padvm.log"; grep -E "says:|online co-op|flippers|video mode|asked the screen|VAR" "$LOG" | tail -50
cp "$LOG" "$OUT/padvm.log"
if [ "$FAST" = 1 ]; then pb_game_alive; else pbio_game_alive; fi && echo "game still running" || { echo "GAME GONE"; RC=1; }
echo "rc=$RC"; exit $RC
