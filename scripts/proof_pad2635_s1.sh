#!/bin/bash
# PAD-2635 rig proof on Spike 1 (root, PAD-Runtime; hidden, muted):
#   proof_pad2635_s1.sh <staged dir from proof_pad2635_rules_stage.py s1> <card> <out dir>
# Two games: the project's map (the game's lamps in its colours, the mode's own lamps keep ff2000), then the same with
# colour_blind = red_green (the preset shows, the map waits).
set -u
D=$1; CARD=$2; OUT=$3; W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; mkdir -p "$OUT"
pgrep -f "tools/spike1_emu/|qemu-arm.*s1work" >/dev/null && { echo "FAIL: another Spike 1 run is up"; exit 2; }
S=$(bash "$L" take --any PAD-2635 "lamp colors Spike 1" | sed -n 's/^slot=//p')
[ -n "$S" ] || { echo "FAIL: no free rig"; exit 1; }
trap 'bash "$L" release "$S" PAD-2635 >/dev/null' EXIT
export S1_WORK=${S1_WORK:-/var/tmp/PAD-2635-s1/$(basename "$D")} PAD_LABEL=PAD-2635 S1_CARD=$CARD S1_START S1_SHOT S1_SHOTS=3
mkdir -p "$S1_WORK"; S1_START=$(tr ' ' ' ' < "$D/start.txt"); S1_SHOT=$(cat "$D/shot.txt")
for leg in map preset; do
    bash "$W/tools/padvm/s1/proof_modes.sh" "$D/$leg/grown" "$OUT" "$leg" 2>&1 | cut -c1-200
    grep -aE "lamp colours|colour-blind" "$OUT/${leg}_padvm.log" | cut -c1-140 | sort | uniq -c | sort -rn | head -14
done
