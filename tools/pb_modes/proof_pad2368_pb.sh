#!/bin/bash
# proof_pad2368_pb.sh <port label> <out dir> <file or build>... - takes a rig, runs proof_pad2368_pb.py there, gives it back.
set -u
R=$(cd "$(dirname "$0")/../.." && pwd); L=$R/tools/spike2_emu/riglock.sh; WHO=PAD-2368-$1
case "$1" in predator*) T=$R/tools/pb_emu ;; *) T=$R/tools/pbio_emu ;; esac
S=
for _ in $(seq 1 60); do
    S=$(bash "$L" take --any "$WHO" "own modes $1" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 10
done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
( while sleep 60; do bash "$L" note "$S" "own modes $1"; done ) >/dev/null 2>&1 &
N=$!
trap 'kill $N; bash "$T/killgame.sh" >/dev/null 2>&1; bash "$L" release "$S" "$WHO" >/dev/null 2>&1' EXIT
mkdir -p "$2"
python3 -u "$R/tools/pb_modes/proof_pad2368_pb.py" "$@" 2>&1
