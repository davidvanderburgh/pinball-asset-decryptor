#!/bin/bash
# PAD-2042: build PadModes.dll for each Spooky Unity title against its own Managed/ and put it in prebuilt/<title>
U=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2042/tools/spooky_emu/modes/unity
C=/var/tmp/pad_spooky/cache
B=$(ls -d /mnt/c/tmp/pad1806/man/beetlejuice* 2>/dev/null | head -1)
rc=0
while read fw title man; do
  out=/tmp/pad2042b/$title; rm -rf $out
  echo "== $title ($fw)"
  bash $U/build.sh "$man" $out $fw 2>&1 | grep -E "error|Compilation" | head -15
  if [ -f $out/PadModes.dll ]; then cp $out/PadModes.dll $U/prebuilt/$title/PadModes.dll; else rc=1; fi
done <<L
scooby scooby_doo $C/scooby_v2025.12.01.09/main_Data/Managed
bj beetlejuice $B
pc halloween_78 $C/h78_v118/uptest/main_Data/Managed
pc ultraman $C/um_v1_18/uptest/main_Data/Managed
pc-tcm texas_chainsaw $C/tcm_TCM_V1.00/uptest/main_Data/Managed
ed evil_dead $C/ed_2026.07.15.ed/uptest/main_Data/Managed
L
exit $rc
