#!/bin/bash
# padstream.sh <rig> - play the running game with a controller (PAD-2528): padstream.py on tools/<rig>_emu's own
# ctl.sh, in PAD_SLOT's rig. The app writes the presses down its stdin and reads the rumble off its stdout.
S=$(cd "$(dirname "$0")" && pwd)
exec python3 -u "$S/padstream.py" "$@"
