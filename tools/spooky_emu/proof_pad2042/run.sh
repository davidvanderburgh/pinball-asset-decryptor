#!/bin/bash
# PAD-2042 proof on Rick and Morty (P-ROC): a blocks mode in the place of the game's Skillshot. As root, hidden and muted.
set -u
D=$(cd "$(dirname "$0")/.." && pwd)
H=$D/proof_pad2042
export PAD_LABEL=PAD-2042
bash "$D/modes/proc/rigrun.sh" /mnt/d/Pinball/images/Spooky/rm-gamecode-20220902.pkg "$H/rig" --pad "$H/pad" --hold 4 --switches "$(python3 "$D/modes/proc/proof_place.py" "$H" | sed -n "s/^SWITCHES=.\(.*\).$/\1/p")"
rc=$?
python3 "$D/modes/proc/proof_place.py" --check "$H/rig/padmodes.log"; c=$?
echo "rigrun rc=$rc check rc=$c"; [ $rc = 0 ] && [ $c = 0 ]
