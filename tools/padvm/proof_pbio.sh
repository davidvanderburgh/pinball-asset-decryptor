#!/bin/bash
# proof_pbio.sh <PADVM_DIR> <out dir> <prefix> [upd] - one play of a video mode inside a Pinball Brothers game on
# PB's own I/O boards (Alien by default), in the emulator (PAD-1677). Run as root in PAD-Runtime with PAD_SLOT /
# PAD_LABEL set (a rig of the ticket's own). The same steps as proof_bof.sh: boot hidden and muted with the runtime
# (run_game.sh's PADVM_DIR), coin and start a game, wait for the ball in the shooter lane, ask for the play (or hold
# both flipper buttons: PROOF_HOLD_START=1), shoot the main LCD at each held step (<prefix>_<step>_full.png) and let
# it go on, wait for the END line; PROOF_EXTRA=<script> is sourced once the play has begun.
set -u
VMD=$1; OUT=$2; PFX=$3; UPD=${4:-/mnt/d/Pinball/images/Pinball Brothers/pbap412.upd}
# PROOF_RIG=pb_emu: Predator on its FAST rig (tools/pb_emu; UPD its 1.0.1 delta), the same steps
RIG=${PROOF_RIG:-pbio_emu}
T=$(cd "$(dirname "$0")/../$RIG" && pwd)
if [ "$RIG" = pb_emu ]; then
    . "$T/pbpath.sh"; R=$PB_RIG; COIN=5; NCOIN=5; START=10; alive() { pb_game_alive; }
else
    . "$T/pbiopath.sh"; R=$PBIO_RIG; COIN=82; NCOIN=4; START=75; alive() { pbio_game_alive; }
fi
mkdir -p "$OUT"
exec > >(tee "$OUT/${PFX}_run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
balls() { ctl state | python3 -c 'import json,sys; print(json.load(sys.stdin)["balls"])'; }
coils_on() { ctl state | python3 -c 'import json,sys; print(json.load(sys.stdin).get("coils", {}).get("enabled", "-"))'; }
export PAD_VISIBLE=0
if [ "${PROOF_DELIVERED:-0}" = 1 ]; then
    # UPD is the update the app wrote (Predator: the next delta, its programs behind wrappers): no PADVM_DIR, no
    # preload from the rig; the mode is where the update put it, the proof's own inputs copied in
    rm -rf "$R/vm"
    env -u PADVM_DIR bash "$T/watch.sh" "$UPD" > "$OUT/${PFX}_watch.log" 2>&1
    VMR=$R/game/pad/vm
    for f in "$VMD"/*.replay "$VMD"/*.inputs "$VMD"/*.holds; do [ -f "$f" ] && cp "$f" "$VMR/"; done
    chmod -R a+rwX "$VMR"
else
    PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$OUT/${PFX}_watch.log" 2>&1
    VMR=$R/vm
fi
grep -q "running=1\|attract" "$OUT/${PFX}_watch.log" || { say "the game did not come up"; tail -5 "$OUT/${PFX}_watch.log"; exit 3; }
say "the video mode's folder: $VMR"
SLUG=$(basename "$(ls "$VMR"/*.vmcfg | head -1)" .vmcfg)
LOG=$VMR/padvm.log
CFG=$VMR/$SLUG.vmcfg
L=$(awk '/^buttons /{print $2}' "$CFG"); RB=$(awk '/^buttons /{print $3}' "$CFG")
sleep 3
for _ in $(seq 1 $NCOIN); do ctl tap $COIN >/dev/null; sleep 1.4; done   # Alien: four coins a credit, ~1 s apart
sleep 1; ctl tap $START >/dev/null
for _ in $(seq 1 60); do balls | grep -qE "'shooter': (1|True)" && break; sleep 1; done
say "balls $(balls), coils enabled $(coils_on)"
bash "$T/shot.sh" "$OUT/${PFX}_before_full.png" main >/dev/null 2>&1
if [ "${PROOF_HOLD_START:-0}" = 1 ]; then
    ctl sw "$L" 1 >/dev/null; ctl sw "$RB" 1 >/dev/null; sleep 1.6; ctl sw "$L" 0 >/dev/null; ctl sw "$RB" 0 >/dev/null
    say "held both flipper buttons 1.6 s"
else
    echo "$PFX" > "$VMR/$SLUG.start"; chmod 666 "$VMR/$SLUG.start"
fi
for _ in $(seq 1 30); do grep -q "begins" "$LOG" && break; sleep 0.5; done
say "$(grep begins "$LOG" | tail -1)"
say "coils enabled while playing: $(coils_on)"
[ -n "${PROOF_EXTRA:-}" ] && . "$PROOF_EXTRA"
for h in $(cat "$VMR/$SLUG.holds" 2>/dev/null); do
    for _ in $(seq 1 400); do grep -q "held at step $h\$" "$LOG" && break; grep -q "END steps" "$LOG" && break; sleep 0.5; done
    sleep 1.5
    bash "$T/shot.sh" "$OUT/${PFX}_$(printf %05d "$h")_full.png" main >/dev/null 2>&1
    say "shot at step $h"
    echo "$h" > "$VMR/$SLUG.go"; chmod 666 "$VMR/$SLUG.go"
done
for _ in $(seq 1 600); do grep -q "END steps" "$LOG" && break; sleep 0.5; done
sleep 2
say "after: balls $(balls), coils enabled $(coils_on)"
echo "--- padvm.log"
cat "$LOG"
cp "$LOG" "$OUT/${PFX}_padvm.log"
alive && echo "game still running" || echo "GAME GONE"
