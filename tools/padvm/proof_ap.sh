#!/bin/bash
# proof_ap.sh <PADVM_DIR> <out dir> <prefix> [pkg] - one play of a video mode inside an American Pinball game (Houdini by
# default), in the emulator (PAD-1677). Run as root in PAD-Runtime with PAD_SLOT / PAD_LABEL set (a rig of the ticket's own). The same
# steps as proof_bof.sh: boot hidden and muted with the runtime (run_game.sh's PADVM_DIR), coin and start a game (the
# rig serves the ball to the shooter lane, as SkeletonGame's trough does), ask for the
# play (or hold both flipper buttons: PROOF_HOLD_START=1), shoot the screen at each held step (<prefix>_<step>_full.png)
# and let it go on, wait for the END line; PROOF_EXTRA=<script> is sourced once the play has begun.
set -u
VMD=$1; OUT=$2; PFX=$3; PKG=${4:-/mnt/d/Pinball/images/AP/houdini-gamecode_21.10.25.pkg}
T=$(cd "$(dirname "$0")/../ap_emu" && pwd)
. "$T/appath.sh"
R=$AP_RIG
mkdir -p "$OUT"
exec > >(tee "$OUT/${PFX}_run.txt") 2>&1
sw() { python3 "$T/sw.py" "$@" >/dev/null 2>&1; }
say() { echo "[$(date +%T)] $*"; }
export PAD_VISIBLE=0
PADVM_DIR=$VMD bash "$T/watch.sh" "$PKG" > "$OUT/${PFX}_watch.log" 2>&1
grep -q "running=1" "$OUT/${PFX}_watch.log" || { say "the game did not come up"; tail -5 "$OUT/${PFX}_watch.log"; exit 3; }
SLUG=$(basename "$(ls "$R"/vm/*.vmcfg | head -1)" .vmcfg)
LOG=$R/vm/padvm.log
for _ in $(seq 1 60); do grep -q "ready in the" "$LOG" 2>/dev/null && break; sleep 1; done
sleep 5
for _ in 1 2 3 4; do sw coin1; sleep 1.2; done; sw startButton     # enough for a credit on every title
for _ in $(seq 1 40); do                             # the rig serves the ball to the lane: the game's own state says so
    sleep 1; python3 "$T/sw.py" --state >/dev/null 2>&1; sleep 0.5
    tail -6 "$R/rig.log" | grep "state: active" | tail -1 | grep -qw shooter && break
done
say "a game started: $(grep 'state: ball' "$R/rig.log" | tail -1 | cut -c1-120)"
bash "$T/shot.sh" "$OUT/${PFX}_before_full.png" >/dev/null 2>&1
if [ "${PROOF_HOLD_START:-0}" = 1 ]; then
    sw flipperLwL close; sw flipperLwR close; sleep 1.6; sw flipperLwL open; sw flipperLwR open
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
ap_game_alive && echo "game still running" || echo "GAME GONE"
