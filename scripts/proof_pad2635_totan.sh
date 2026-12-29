#!/bin/bash
# PAD-2635 rig proof on Pedretti's Tales of the Arabian Nights (root, PAD-Runtime; hidden, muted):
#   proof_pad2635_totan.sh <staged dir from proof_pad2635_rules_stage.py totan> <update.zip> <out dir>
# Two boots: the project's map (the game's lamps in its colours, the mode's own lamps keep ff2000), then the same with
# colour_blind = red_green (the preset shows, the map waits).
set -u
D=$1; ZIP=$2; OUT=$3; W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/pedretti_emu; L=$W/tools/spike2_emu/riglock.sh; mkdir -p "$OUT"
S=$(bash "$L" take --any PAD-2635 "lamp colors Arabian Nights" | sed -n 's/^slot=//p')
[ -n "$S" ] || { echo "FAIL: no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=PAD-2635 PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
export PED_ROOT=${PED_ROOT:-/var/tmp/PAD-2635-ped}
. "$T/pedpath.sh"
trap 'bash "$T/killgame.sh" >/dev/null 2>&1; bash "$L" release "$S" PAD-2635 >/dev/null' EXIT
ctl() { bash "$T/ctl.sh" "$@"; }
num() { python3 -c 'import json,sys; p=json.load(open(sys.argv[1])); print(p["switch_ids"][sys.argv[2]])' "$T/modes/ports/TOTAN.json" "$1"; }
tap() { ctl "sw $1 1" >/dev/null; sleep 0.3; ctl "sw $1 0" >/dev/null; sleep 0.5; }
for leg in map preset; do
    PAD_MODS=$D/$leg bash "$T/watch.sh" "$ZIP" 2>&1 | grep -v progress | tail -4 | cut -c1-160
    LOG=$(find "$PED_RIG" "$PED_NV" -xdev -name "*.log" -newer "$D/$leg/pp" -exec grep -l "\[pad\]" {} + 2>/dev/null | head -1)
    echo "$leg: log ${LOG:-none}"
    ctl state | cut -c1-300
    tap 4; tap 4; tap "$(num start_button)"; sleep 6; ctl plunge >/dev/null; sleep 3
    tap "$(num genie_standup)"; sleep 2; for _ in 1 2 3; do tap "$(num mini_standups)"; done; sleep 4
    [ -n "$LOG" ] && { cp "$LOG" "$OUT/${leg}_rules.log"; grep -aE "\[pad\]|modes" "$LOG" | cut -c1-150 | tail -n 20; }
    bash "$T/shot.sh" "$OUT/$leg.png" >/dev/null 2>&1
    bash "$T/killgame.sh" >/dev/null 2>&1
done
