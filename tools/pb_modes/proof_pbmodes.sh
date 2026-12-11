#!/bin/bash
# proof_pbmodes.sh <modes vm dir> <out dir> [upd] - the Queen example modes (examples/queen-2.1G) played in the
# emulator (tools/pbio_emu), hidden and muted (PAD-2032). Run as root in PAD-Runtime with PAD_SLOT / PAD_LABEL set (a
# rig of the ticket's own). <modes vm dir> holds padmodes.cfg (mkpbmodes.py cfg). Ramp Frenzy is started by two left
# ramps and completed by four ramp shots, Orbit Rush started and left to run out of time, then started again and
# ended by a tilt; the main LCD is shot at each step and padvm.log's mode lines printed.
set -u
VMD=$1; OUT=$2; UPD=${3:-/mnt/d/Pinball/images/Pinball Brothers/pbq0210G.upd}
T=$(cd "$(dirname "$0")/../pbio_emu" && pwd)
. "$T/pbiopath.sh"; R=$PBIO_RIG
mkdir -p "$OUT"
exec > >(tee "$OUT/run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@" >/dev/null; }
say() { echo "[$(date +%T)] $*"; }
shot() { bash "$T/shot.sh" "$OUT/$1.png" main >/dev/null 2>&1; say "shot $1"; }
tap() { ctl tap "$1"; sleep "${2:-1.3}"; }
export PAD_VISIBLE=0
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$OUT/watch.log" 2>&1
grep -q "running=1\|attract" "$OUT/watch.log" || { say "the game did not come up"; tail -5 "$OUT/watch.log"; exit 3; }
LOG=$R/vm/padvm.log
sleep 3
for _ in 1 2 3 4; do tap 82 1.4; done
tap 75 1
for _ in $(seq 1 60); do bash "$T/ctl.sh" state | grep -qE "'shooter': (1|True)|\"shooter\": (1|true)" && break; sleep 1; done
sleep 3
shot 0_game
say "RAMP FRENZY: two left ramps"
tap 4; tap 4 1.5
shot 1_ramp_started
tap 0; tap 4; tap 0 0.8
shot 2_ramp_three_shots
tap 4 0.6
shot 3_ramp_complete
sleep 3
say "ORBIT RUSH: left orbit, one shot, then time"
tap 3 1.5; tap 2 1.5
shot 4_orbit_running
sleep 20
shot 5_orbit_over
sleep 3
say "ORBIT RUSH again, then a tilt"
tap 3 1.5
for _ in 1 2 3 4 5 6 7 8; do tap 88 0.3; sleep 1.2; grep -q "over (a tilt)" "$LOG" && break; done
sleep 2
shot 6_after_tilt
echo "--- padvm.log"
grep -v "^$" "$LOG" | tail -40
cp "$LOG" "$OUT/padvm.log"
pbio_game_alive && echo "game still running" || echo "GAME GONE"
