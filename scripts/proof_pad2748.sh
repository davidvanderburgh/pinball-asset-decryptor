#!/bin/bash
# PAD-2748: the "drop target is up or down" conditions in real games, three at a time, hidden and muted.  As root in PAD-Runtime:
#   bash proof_pad2748.sh <out dir> <title:group> ...        (dune needs BOF_KEYS)
# Each title is one proof_pad2691.sh run with STATES=1, on a rig and under a label of its own.
H=$(cd "$(dirname "$0")" && pwd); O=$1; shift; mkdir -p "$O"
for t in "$@"; do
    while [ "$(jobs -rp | wc -l)" -ge 3 ]; do wait -n; done
    ( STATES=1 WHO=PAD-2748-${t%%:*} bash "$H/proof_pad2691.sh" "${t%%:*}" "$O/${t%%:*}" "${t#*:}" > "$O/${t%%:*}.out" 2>&1; echo "RESULT ${t%%:*} rc $?" ) &
done
wait; echo ALLDONE
