#!/bin/bash
# proof_pblights.sh <vm dir> <out dir> [upd] - PAD-2139: the light shows on Predator's cabinet lights, in the
# emulator (tools/pb_emu, its FAST rig), hidden and muted. Run as root in PAD-Runtime. <vm dir> holds padmodes.cfg and
# lights.show (mkpbmodes.py from a folder with only lights.show). Takes a rig with riglock.sh first, boots the game,
# waits for the shows to load and for a song with a show to start (the attract's, else a game's after coins and
# Start), keeps the runtime's "light show" lines and the boards' lamp state while one plays, then lets the rig go.
set -u
VMD=$1; OUT=$2; UPD=${3:-/mnt/d/Pinball/images/Pinball Brothers/pbpp_predator_game_1_0_1.upd}
T=$(cd "$(dirname "$0")/../pb_emu" && pwd)
L=$T/../spike2_emu/riglock.sh
WHO=${PAD_LABEL:-PAD-2139}
S=
for _ in $(seq 1 120); do
    S=$(bash "$L" take --any "$WHO" "Pinball Brothers light shows" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 15
done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
trap 'bash "$T/stop.sh" >/dev/null 2>&1; bash "$L" release "$S" "$WHO" >/dev/null 2>&1' EXIT
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0
unset PAD_AUDIO
. "$T/pbpath.sh"; R=$PB_RIG
mkdir -p "$OUT"
exec > >(tee "$OUT/run.txt") 2>&1
say() { echo "[$(date +%T)] $*"; }
waitlog() { for _ in $(seq 1 "$2"); do grep -qE "$1" "$LOG" 2>/dev/null && return 0; sleep 1; done; return 1; }
say "slot $S"
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$OUT/watch.log" 2>&1
grep -q "running=1\|attract" "$OUT/watch.log" || { say "the game did not come up"; tail -5 "$OUT/watch.log"; exit 3; }
LOG=$R/vm/padvm.log
waitlog "light shows: [0-9]+ of [0-9]+ lights on this machine" 60 || { say "NO SHOWS LOADED"; grep -a "light\|modes:" "$LOG" | tail; exit 4; }
if ! waitlog "on: its song started" 40; then
    say "no show in the attract: coins and Start"
    for _ in 1 2 3 4 5; do bash "$T/ctl.sh" tap 5 >/dev/null; sleep 1.4; done
    sleep 1; bash "$T/ctl.sh" tap 10 >/dev/null
fi
waitlog "on: its song started" 90 || { say "NO SHOW STARTED"; grep -a "light" "$LOG" | tail; exit 5; }
waitlog "\" 2[0-9]{3} ms in" 20
bash "$T/ctl.sh" state > "$OUT/state_playing.json" 2>&1
sleep 20
grep -a "light show" "$LOG" | head -n 40
cp -f "$LOG" "$OUT/padvm.log"
say PROOF-DONE
