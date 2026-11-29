#!/bin/bash
# proof_bof.sh <PADVM_DIR> <out dir> <prefix> [fun] - one play of a video mode inside a Barrels of Fun game, in the
# emulator (PAD-1677). Run as root in PAD-Runtime with PAD_SLOT / PAD_LABEL set (a rig of the ticket's own).
#
#   boots the game hidden and muted with the runtime (run_game.sh's PADVM_DIR), coins and starts a game, waits for
#   the ball in the shooter lane, asks for the play (<slug>.start), and, for a replay folder, shoots the game's
#   window at each held step (<prefix>_<step>.png) and lets it go on (<slug>.go); then waits for the play's END
#   line. Prints the runtime's log and the board's driver lines of the play (the flippers off and back).
#   PROOF_HOLD_START=1 starts it the player's way instead (both flipper buttons held, the ball in the lane).
#   PROOF_EXTRA=<script> runs a script of more steps (sourced) once the play has begun, for the live checks.
set -u
VMD=$1; OUT=$2; PFX=$3; FUN=${4:-/mnt/d/Pinball/images/BoF/lab.fun}
T=$(cd "$(dirname "$0")/../bof_emu" && pwd)
. "$T/bofpath.sh"
R=$BOF_RIG
mkdir -p "$OUT"
exec > >(tee "$OUT/${PFX}_run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
export PAD_VISIBLE=0 BOF_TITLE=${BOF_TITLE:-labyrinth} BOF_KEYS=${BOF_KEYS:-labyrinth:funkey}
PADVM_DIR=$VMD bash "$T/watch.sh" "$FUN" > "$OUT/${PFX}_watch.log" 2>&1
grep -q "running=1" "$OUT/${PFX}_watch.log" || { say "the game did not come up"; tail -5 "$OUT/${PFX}_watch.log"; exit 3; }
SLUG=$(basename "$(ls "$R"/vm/*.vmcfg | head -1)" .vmcfg)
LOG=$R/vm/padvm.log
sleep 3
ctl tap 0 >/dev/null; sleep 1; ctl tap 0 >/dev/null; sleep 2; ctl tap 14 >/dev/null
for _ in $(seq 1 60); do ctl state 2>/dev/null | grep -q '"shooter": true' && break; sleep 1; done
ctl state | grep -o '"balls": {[^}]*}'
bash "$T/shot.sh" "$OUT/${PFX}_before.png" >/dev/null 2>&1
cp -f "$R/shot_full.png" "$OUT/${PFX}_before_full.png"   # the game's window, bright: its box in the display
DL0=$(ctl state | python3 -c 'import json,sys; print(len(json.load(sys.stdin)["driver_log"]))' 2>/dev/null || echo 0)
if [ "${PROOF_HOLD_START:-0}" = 1 ]; then        # the player's way: both flipper buttons held, the ball in the lane
    L=$(awk '/^buttons /{print $2}' "$R/vm/$SLUG.vmcfg"); RB=$(awk '/^buttons /{print $3}' "$R/vm/$SLUG.vmcfg")
    ctl sw "$L" 1 >/dev/null; ctl sw "$RB" 1 >/dev/null; sleep 1.6; ctl sw "$L" 0 >/dev/null; ctl sw "$RB" 0 >/dev/null
    say "held both flipper buttons 1.6 s"
else
    echo "$PFX" > "$R/vm/$SLUG.start"; chown "$BOF_USER" "$R/vm/$SLUG.start"
fi
for _ in $(seq 1 30); do grep -q "begins" "$LOG" && break; sleep 0.5; done
say "$(grep begins "$LOG" | tail -1)"
[ -n "${PROOF_EXTRA:-}" ] && . "$PROOF_EXTRA"
HOLDS=$(cat "$R/vm/$SLUG.holds" 2>/dev/null)
for h in $HOLDS; do
    for _ in $(seq 1 400); do grep -q "held at step $h\$" "$LOG" && break; grep -q "END steps" "$LOG" && break; sleep 0.5; done
    sleep 1.5                                            # two of the game's frames at least
    bash "$T/shot.sh" "$OUT/${PFX}_$(printf %05d "$h").png" >/dev/null 2>&1
    cp -f "$R/shot_full.png" "$OUT/${PFX}_$(printf %05d "$h")_full.png"     # untrimmed: a dark stage edge is not cut
    say "shot at step $h"
    echo "$h" > "$R/vm/$SLUG.go"; chown "$BOF_USER" "$R/vm/$SLUG.go"
done
for _ in $(seq 1 600); do grep -q "END steps" "$LOG" && break; sleep 0.5; done
sleep 2
bash "$T/shot.sh" "$OUT/${PFX}_after.png" >/dev/null 2>&1
ctl state | grep -o '"balls": {[^}]*}'
echo "--- the board's driver lines from the game and the play, since the play was asked for"
ctl state | python3 -c "
import json,sys
s=json.load(sys.stdin); print(' '.join('%s@%.1f' % (a, t) for t, a in s['driver_log'][int(sys.argv[1]):]))" "$DL0"
echo "--- padvm.log"
grep -v "rule on driver" "$LOG"
cp "$LOG" "$OUT/${PFX}_padvm.log"
tail -3 "$R/game.log" > "$OUT/${PFX}_game_tail.log"
pgrep -f "$(cat "$R/binary")" >/dev/null && echo "game still running" || echo "GAME GONE"
