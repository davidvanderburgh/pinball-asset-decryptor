#!/bin/bash
# Play the Kiss the Ring preview yourself, inside Guns N' Roses 03.03 (PAD-1948): the game's window
# and its switch window, with sound.  The preview folder is made first (README.md).
# As root in Ubuntu, the Guns N' Roses key attached:   bash play.sh
# In attract hold both flipper buttons a second, pick KISS THE RING, add credits and press Start.
# The Godfather shots' stand-ins: left ramp, inner loop, both orbits, centre scoop; the Don is the
# JAM target.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
EMU=$(cd "$HERE/../.." && pwd)
OUT=${PAD1948_OUT:-/var/tmp/pad1948}
export JJP_ISO=${JJP_ISO:-/mnt/d/Pinball/images/JJP/GunsNRoses-v03.03.iso}
export JJP_MODS_SO=${JJP_MODS_SO:-$OUT/jjpmodes.so} JJP_MODS_DIR=${JJP_MODS_DIR:-$OUT/preview}
[ -f "$JJP_MODS_DIR/kiss_the_ring.so" ] || { echo "play.sh: no preview folder at $JJP_MODS_DIR (README.md)" >&2; exit 3; }
unset PAD_HIDDEN
export PAD_AUDIO=${PAD_AUDIO:-1}
exec bash "$EMU/watch.sh"
