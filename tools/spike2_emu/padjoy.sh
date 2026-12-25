#!/bin/bash
# padjoy.sh - play the running game with a controller (PAD-2464): padjoy.py on this rig's blocks (padpath.sh:
# PAD_SLOT's rig), beside the guest. The app writes the presses down its stdin and reads the rumble off its stdout.
S=$(cd "$(dirname "$0")" && pwd)
. "$S/padpath.sh"
exec python3 -u "$S/padjoy.py" "$@"
