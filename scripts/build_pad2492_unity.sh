#!/bin/bash
# PAD-2492: rebuild the six prebuilt PadModes.dll (Ubuntu), all at once, from the Managed/ folders
# build_pad2367_unity.sh or build_pad2413_unity.sh unpacked.  padunity.so is not copied: its C did not change.
#   build_pad2492_unity.sh [folder with <title>/...main_Data/Managed]      (then prebuilt_stamp.py --write)
set -u
M=${1:-/var/tmp/pad2367_managed}
U=$(cd "$(dirname "$0")/../tools/spooky_emu/modes/unity" && pwd)
O=/var/tmp/pad2492_unity_out
one() {   # <prebuilt title> <framework>
    local man
    man=$(find "$M/$1" -type d -path '*main_Data/Managed' 2>/dev/null | sort | tail -1)
    [ -n "$man" ] || { echo "FAILED $1: no Managed folder"; return 1; }
    rm -rf "${O:?}/$1"
    if bash "$U/build.sh" "$man" "$O/$1" "$2" >"$O/$1.log" 2>&1 && [ -s "$O/$1/PadModes.dll" ]; then
        install -m 644 "$O/$1/PadModes.dll" "$U/prebuilt/$1/PadModes.dll"
        echo "built $1"
    else
        echo "FAILED $1:"; grep error "$O/$1.log" | head -8
    fi
}
mkdir -p "$O"
one scooby_doo scooby & one beetlejuice bj & one halloween_78 pc & one ultraman pc & one texas_chainsaw pc-tcm & one evil_dead ed &
wait
