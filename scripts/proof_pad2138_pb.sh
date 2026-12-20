#!/bin/bash
# proof_pad2138_pb.sh <vm dir> <out dir> - PAD-2138 accessibility on Pinball Brothers (Queen 2.1G, the pbio rig).
# Run as root in PAD-Runtime with PAD_SLOT / PAD_LABEL set; hidden and muted. <vm dir>: a padmodes.cfg with
# `access 1 1 n` (Red-Green, spoken scores), speak/ with the 34 words, a mode lighting BREAK_FREE red from the left
# ramp, and pad_settings.cfg with spoken_scores = on (the row is Off by default).
# Steps: boot (attract: the game's own colours remapped), the left flipper button held 2.5 s alone (nothing to say
# yet), a 2-player game (the mode started: our red shown remapped; each ball's end said), the left flipper button
# held 2.5 s alone in attract (the last scores said again), the operator page opened and closed.
set -u
VMD=$1; OUT=$2
UPD="/mnt/d/Pinball/images/Pinball Brothers/pbq0210G.upd"
T=$(cd "$(dirname "$0")/../tools/pbio_emu" && pwd)
. "$T/pbiopath.sh"; R=$PBIO_RIG
export PAD_VISIBLE=0
mkdir -p "$OUT"
exec > >(tee "$OUT/pb_run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
shooter() { ctl state | python3 -c 'import json,sys; b=json.load(sys.stdin)["balls"]; print(1 if b.get("shooter") else 0)'; }
acc() { grep -a "colour-blind\|spoken scores\|settings page" "$R/vm/padvm.log" | tail -n "${1:-12}" | sed 's/^/    /'; }
bash "$T/stop.sh" > /dev/null 2>&1
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$OUT/pb_watch.log" 2>&1
grep -q "running=1\|attract" "$OUT/pb_watch.log" || { say "the game did not come up"; tail -5 "$OUT/pb_watch.log"; exit 3; }
say "booted"; sleep 12
acc 20
say "attract: the left flipper button held 2.5 s"
ctl sw 77 1 > /dev/null; sleep 2.5; ctl sw 77 0 > /dev/null; sleep 2
acc 2
say "a 2-player game"
for _ in $(seq 1 8); do ctl tap 82 > /dev/null; sleep 1.4; done
sleep 1
for _ in 1 2; do ctl tap 75 > /dev/null; sleep 1.5; done
n=0
while :; do
    got=0
    for _ in $(seq 1 40); do [ "$(shooter)" = 1 ] && { got=1; break; }; sleep 1; done
    [ $got = 1 ] || break
    ctl plunge > /dev/null; sleep 3
    for s in 46 4 14 15 25 49; do ctl tap $s > /dev/null; sleep 1; done   # 4: the left ramp made, our mode
    [ $n = 0 ] && { sleep 3; bash "$T/shot.sh" "$OUT/pb_mode_lit.png" main > /dev/null 2>&1; acc 4; }
    sleep 18
    ctl drain > /dev/null; n=$((n + 1)); sleep 10
    acc 3
    [ $n -ge 10 ] && break
done
sleep 8
say "game over: $n balls drained, $(grep -ac 'a ball ended' "$R/vm/padvm.log") ball ends"
say "attract: the left flipper button held 2.5 s"
ctl sw 77 1 > /dev/null; sleep 2.5; ctl sw 77 0 > /dev/null; sleep 8
acc 3
say "the operator page: both flipper buttons held 5 s, then closed"
ctl sw 77 1 > /dev/null; ctl sw 78 1 > /dev/null; sleep 5.6; ctl sw 77 0 > /dev/null; ctl sw 78 0 > /dev/null; sleep 2
bash "$T/shot.sh" "$OUT/pb_page.png" main > /dev/null 2>&1
ctl sw 77 1 > /dev/null; ctl sw 78 1 > /dev/null; sleep 0.4; ctl sw 77 0 > /dev/null; ctl sw 78 0 > /dev/null; sleep 3
acc 3
cp "$R/vm/padvm.log" "$OUT/pb_padvm.log"
say "pad_settings.cfg: $(tr '\n' ';' < "$R/vm/pad_settings.cfg")"
bash "$T/stop.sh" > /dev/null 2>&1
say "PROOF DONE"
