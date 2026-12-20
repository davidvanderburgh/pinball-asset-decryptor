#!/bin/bash
# PAD-2216 rig proof: the key-check mode (JJP_PROBE=1 watch.sh) on each image
# given, in one rig slot, timed.  Run as root in WSL:
#   bash scripts/probe_proof_pad2216.sh <iso>...
# Prints "RESULT <iso> rc=<n> secs=<s> <PROBE line>" per image, then "ALL DONE".
HERE=$(cd "$(dirname "$0")/.." && pwd)
RIG=$HERE/tools/jjp_emu
export PAD_LABEL=PAD-2216
S=$(bash "$RIG/jjplock.sh" take --any PAD-2216 "key check proof") || {
    echo "NO SLOT: $S"; echo "ALL DONE"; exit 1; }
export PAD_SLOT=${S#slot=}
echo "slot $PAD_SLOT"
for iso in "$@"; do
    t0=$(date +%s)
    out=$(JJP_PROBE=1 bash "$RIG/watch.sh" "$iso" 2>&1)
    rc=$?
    t1=$(date +%s)
    echo "$out" | tail -n 12 | sed 's/^/    /'
    echo "RESULT $(basename "$iso") rc=$rc secs=$((t1 - t0)) $(echo "$out" | grep '^PROBE:' | head -1)"
done
bash "$RIG/jjplock.sh" release PAD-2216 >/dev/null 2>&1
echo "ALL DONE"
