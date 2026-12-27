#!/bin/bash
# PAD-2489 (from build_pad2488_unity.sh): rebuild the six prebuilt PadModes.dll (Ubuntu, for its mcs) at the same time,
# each against its title's own Managed/.  padunity.so is not copied: its C did not change.
#   build_pad2489_unity.sh <folder with <title>/ = that title's Managed/> [title ...]
set -u
U=$(cd "$(dirname "$0")/../tools/spooky_emu/modes/unity" && pwd)
M=$1; shift
O=/var/tmp/PAD-2489-unity-out
declare -A FW=([scooby_doo]=scooby [beetlejuice]=bj [halloween_78]=pc [ultraman]=pc [texas_chainsaw]=pc-tcm [evil_dead]=ed)
for t in ${*:-${!FW[@]}}; do (
    rm -rf "$O/$t"
    bash "$U/build.sh" "$M/$t" "$O/$t" "${FW[$t]}" > "$O.$t.log" 2>&1
    if [ -s "$O/$t/PadModes.dll" ]; then install -m 644 "$O/$t/PadModes.dll" "$U/prebuilt/$t/PadModes.dll"; echo "$t built"
    else echo "$t FAILED"; grep -m8 error "$O.$t.log"; fi
) & done
wait
