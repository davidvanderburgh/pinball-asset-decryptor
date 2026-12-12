#!/bin/bash
# PAD-2041 proof on Guns N' Roses 03.03 (GNR key attached): a blocks mode sent through the Modes tab's Script
# page and back (proof_pad2041.py), built, then played - hidden and muted.  As root in PAD-Runtime:
#   bash run.sh <jjpmodes.so> <mode folder>      (rc 0 = every wait in steps.txt met)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
EMU=$(cd "$HERE/../.." && pwd)
env PAD_HIDDEN=1 PAD_AUDIO=0 PAD_LABEL=PAD-2041 JJP_MODS_SO="$1" JJP_MODS_DIR="$2" \
    bash "$EMU/watch.sh" "${JJP_ISO:-/mnt/d/Pinball/images/JJP/GunsNRoses-v03.03.iso}" || exit 3
export JJP_DISPLAY=${JJP_NESTED:-:1}
python3 "$EMU/jjpdrive.py" "$HERE/steps.txt"
rc=$?
LOG=/var/tmp/jjp_run/jjpe/temp/jjpmodes.log
[ -f "$LOG" ] && cp -f "$LOG" "${OUT:-/mnt/c/tmp/PAD-2041}/jjpmodes.log"
bash "$EMU/killgame.sh" >/dev/null 2>&1
exit $rc
