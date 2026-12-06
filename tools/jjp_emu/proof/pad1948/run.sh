#!/bin/bash
# PAD-1948 proof: Godfather's Kiss the Ring, played inside Guns N' Roses 03.03 (the key at hand).
# The preview folder is made first (README.md): the Godfather pack added from a Godfather extract,
# then jjppreview.py with the pack's preview_GunsNRoses-v03.03.map.
# As root in Ubuntu, hidden and muted:  bash run.sh [steps file]   (rc 0 = every wait met)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
EMU=$(cd "$HERE/../.." && pwd)
OUT=${PAD1948_OUT:-/var/tmp/pad1948}
export PAD_HIDDEN=1 PAD_AUDIO=0 PAD_LABEL=PAD-1948 JJP_ISO=${JJP_ISO:-/mnt/d/Pinball/images/JJP/GunsNRoses-v03.03.iso}
export JJP_MODS_SO=${JJP_MODS_SO:-$OUT/jjpmodes.so} JJP_MODS_DIR=${JJP_MODS_DIR:-$OUT/preview}
[ -f "$JJP_MODS_DIR/kiss_the_ring.so" ] || { echo "run.sh: no preview folder at $JJP_MODS_DIR (README.md)" >&2; exit 3; }
# the board: three of the game's own modes, a switch each; one switch ends any (PAD_TEST_* override)
export JJP_MODS_TEST_GAMEMODE=${PAD_TEST_GAMEMODE:-} JJP_MODS_TEST_SWITCH=${PAD_TEST_SWITCH:-}
export JJP_MODS_TEST_END_SWITCH=${PAD_TEST_END_SWITCH:-}
bash "$EMU/watch.sh" || exit 3
export JJP_DISPLAY=${JJP_NESTED:-:1}        # grab.sh: the hidden run's own screen (display.sh)
python3 "$EMU/jjpdrive.py" "${1:-$HERE/steps.txt}"
rc=$?
LOG=/var/tmp/jjp_run/jjpe/temp/jjpmodes.log
[ -f "$LOG" ] && cp -f "$LOG" "$OUT/jjpmodes.log"
bash "$EMU/killgame.sh" >/dev/null 2>&1      # the rig cleaned up as it goes
exit $rc
