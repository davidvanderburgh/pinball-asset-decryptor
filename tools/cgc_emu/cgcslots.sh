#!/bin/bash
# cgcslots.sh list | label <title/slot> <text> | delete <title/slot> - the Chicago
# Gaming save states (PAD-2502).  Same folders and answers as Spike 1's list.
. "$(dirname "$0")/cgcpath.sh"
S1_WORK=$CGC_ROOT exec bash "$CGC_TOOLS/../spike1_emu/s1slots.sh" "$@"
