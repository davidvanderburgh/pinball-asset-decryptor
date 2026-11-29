#!/bin/bash
# proof_dp.sh <PADVM_DIR> <out dir> <prefix> - one play of a video mode inside Dutch Pinball's The Big Lebowski, in the
# emulator (PAD-1677). Run as root in PAD-Runtime with PAD_SLOT / PAD_LABEL set (a rig of the ticket's own). The same
# steps as proof_bof.sh: boot hidden and muted with the runtime (run_game.sh's PADVM_DIR), coin and start a game, put
# the ball in the shooter lane (this rig has no ball model: the lane switch is pressed, as the ball would), ask for the
# play (or hold both flipper buttons: PROOF_HOLD_START=1), shoot the screen at each held step (<prefix>_<step>_full.png)
# and let it go on, wait for the END line; PROOF_EXTRA=<script> is sourced once the play has begun.
set -u
VMD=$1; OUT=$2; PFX=$3
IMG=${PROOF_IMG:-/mnt/d/Pinball/TBL/justin_img/TBL_justin_113_v10.img}
UPD=${PROOF_UPD:-/mnt/d/Pinball/images/Dutch Pinball/TBL-v1.15.zip}
T=$(cd "$(dirname "$0")/../dp_emu" && pwd)
. "$T/dppath.sh"
R=$DP_RIG
mkdir -p "$OUT"
exec > >(tee "$OUT/${PFX}_run.txt") 2>&1
sw() { python3 "$T/sw.py" "$@" >/dev/null 2>&1; }
say() { echo "[$(date +%T)] $*"; }
export PAD_VISIBLE=0
PADVM_DIR=$VMD bash "$T/watch.sh" "$IMG" "$UPD" > "$OUT/${PFX}_watch.log" 2>&1
grep -q "running=1" "$OUT/${PFX}_watch.log" || { say "the game did not come up"; tail -5 "$OUT/${PFX}_watch.log"; exit 3; }
SLUG=$(basename "$(ls "$R"/vm/*.vmcfg | head -1)" .vmcfg)
LOG=$R/vm/padvm.log
for _ in $(seq 1 60); do grep -q "ready in the rules" "$LOG" 2>/dev/null && break; sleep 1; done
sleep 5
sw credit1; sleep 1; sw credit1; sleep 1; sw startButton; sleep 6
sw shooterLane down; sleep 2                         # the ball, served, at rest in the lane
say "a game started, the ball in the lane"
bash "$T/shot.sh" "$OUT/${PFX}_before_full.png" >/dev/null 2>&1
if [ "${PROOF_HOLD_START:-0}" = 1 ]; then
    sw flipperLwL down; sw flipperLwR down; sleep 1.6; sw flipperLwL up; sw flipperLwR up
    say "held both flipper buttons 1.6 s"
else
    echo "$PFX" > "$R/vm/$SLUG.start"; chmod 666 "$R/vm/$SLUG.start"
fi
for _ in $(seq 1 30); do grep -q "begins" "$LOG" && break; sleep 0.5; done
say "$(grep begins "$LOG" | tail -1)"
[ -n "${PROOF_EXTRA:-}" ] && . "$PROOF_EXTRA"
for h in $(cat "$R/vm/$SLUG.holds" 2>/dev/null); do
    for _ in $(seq 1 400); do grep -q "held at step $h\$" "$LOG" && break; grep -q "END steps" "$LOG" && break; sleep 0.5; done
    sleep 1.5
    bash "$T/shot.sh" "$OUT/${PFX}_$(printf %05d "$h")_full.png" >/dev/null 2>&1
    say "shot at step $h"
    echo "$h" > "$R/vm/$SLUG.go"; chmod 666 "$R/vm/$SLUG.go"
done
for _ in $(seq 1 600); do grep -q "over for the rules" "$LOG" && break; sleep 0.5; done
sleep 2
bash "$T/shot.sh" "$OUT/${PFX}_after_full.png" >/dev/null 2>&1
echo "--- padvm.log"
cat "$LOG"
cp "$LOG" "$OUT/${PFX}_padvm.log"
grep -A6 Traceback "$R/game.out" | head -20
dp_game_alive && echo "game still running" || echo "GAME GONE"
