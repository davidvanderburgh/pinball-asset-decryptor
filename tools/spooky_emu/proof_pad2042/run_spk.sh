#!/bin/bash
# PAD-2042 proof on a Spooky Unity title or Looney Tunes: run_spk.sh <scooby|bj|tcm|tera>.  As root in PAD-Runtime,
# hidden and muted (unity/rigrun.sh takes a free rig).
set -u
D=$(cd "$(dirname "$0")/.." && pwd)
T=${1:?title}
H=$D/proof_pad2042/$T
export PAD_LABEL=PAD-2042
G=$(python3 "$D/modes/proof_place_spk.py" "$T" "$H") || { echo "$G"; exit 1; }
UPD=$(echo "$G" | sed -n "s/^UPDATE=//p")
SW=$(echo "$G" | sed -n "s/^SWITCHES='\(.*\)'$/\1/p")
bash "$D/modes/unity/rigrun.sh" "$UPD" "$H/rig" --pad "$H/pad" --hold 4 --switches "$SW"
rc=$?
L=$H/rig/padunity.log; [ -f "$L" ] || L=$H/rig/pad_modes.log
python3 "$D/modes/proof_place_spk.py" --check "$T" "$L"; c=$?
echo "rigrun rc=$rc check rc=$c"; [ $rc = 0 ] && [ $c = 0 ]
