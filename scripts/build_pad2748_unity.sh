#!/bin/bash
# PAD-2748: rebuild the six prebuilt PadModes.dll (Ubuntu, as root) against each title's Managed folder.
# padunity.so is not copied: its C did not change.  Then: python tools/spooky_emu/modes/prebuilt_stamp.py
set -u
U=$(cd "$(dirname "$0")/../tools/spooky_emu/modes/unity" && pwd)
M=${MANAGED:-/var/tmp/PAD-2746_managed}
O=/var/tmp/PAD-2748/unity_out
build() {   # <title> <framework>
    rm -rf "$O/$1"; mkdir -p "$O"
    if bash "$U/build.sh" "$(dirname "$(find "$M/$1" -name Assembly-CSharp.dll | head -1)")" "$O/$1" "$2" > "$O/$1.log" 2>&1; then
        install -m 644 "$O/$1/PadModes.dll" "$U/prebuilt/$1/PadModes.dll"; echo "$1 BUILT"
    else echo "$1 FAILED"; grep -E "error" "$O/$1.log" | sed 's/.*modes\/unity\///' | sort -u | head -8; fi
}
build scooby_doo scooby & build beetlejuice bj & build halloween_78 pc &
build ultraman pc & build texas_chainsaw pc-tcm & build evil_dead ed &
wait
