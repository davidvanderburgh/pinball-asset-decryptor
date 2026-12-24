#!/bin/bash
# PAD-2392: rebuild the six prebuilt PadModes.dll (Ubuntu, as root) against each title's Managed/
# in the rig cache.  padunity.so is not copied: its C did not change.
set -eu
U=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2392/tools/spooky_emu/modes/unity
M=/mnt/c/tmp/pad2392_managed
O=/var/tmp/pad2392_unity_out
build() {   # <prebuilt title> <Managed dir> <framework>
    rm -rf "$O/$1"
    bash "$U/build.sh" "$M/$2" "$O/$1" "$3"
    install -m 644 "$O/$1/PadModes.dll" "$U/prebuilt/$1/PadModes.dll"
}
build scooby_doo     scooby_v2025.12.01.09 scooby
build beetlejuice    bj_v2026.09.15.11     bj
build halloween_78   h78_v118  pc
build ultraman       um_v1_18  pc
build texas_chainsaw tcm_TCM_V1.00  pc-tcm
build evil_dead      ed_2026.07.15.ed  ed
ls -l "$U"/prebuilt/*/PadModes.dll
