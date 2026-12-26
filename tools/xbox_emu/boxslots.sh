#!/bin/bash
# boxslots.sh <rig> list | label <title/slot> <label...> | delete <title/slot> -
# the saved games of one PC-program rig (PAD-2523).  Same lines and rules as
# Spike 1's, whose script does the work.  Root.
set -u
. "$(dirname "$0")/boxrigs.sh"
box_rig "${1:-}" || exit 2
shift
S1_WORK=$R_ROOT exec bash "$XBOX_TOOLS/../spike1_emu/s1slots.sh" "$@"
