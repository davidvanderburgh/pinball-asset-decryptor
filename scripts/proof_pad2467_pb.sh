#!/bin/bash
# proof_pad2467_pb.sh <vm dir> <voices dir> <out dir> [port] - four players' names shown and spoken at each turn on Queen
# 2.1G (the pbio rig, one slot, hidden and muted). As root in PAD-Runtime. <vm dir>: proof_pad2467_pbstage.py's.
set -u
VMD=$1; V=$2; O=$3; PORT=${4:-8907}; WHO=PAD-2467; TURNS=${TURNS:-6}
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/pbio_emu; L=$W/tools/spike2_emu/riglock.sh
UPD="/mnt/e/D-drive backup 2026-12-23/Pinball/images/Pinball Brothers/pbq0210G.upd"
rm -rf "$O"; mkdir -p "$O"
say() { echo "$(date +%H:%M:%S) $*"; }
S=; for _ in $(seq 240); do S=$(bash "$L" take --any "$WHO" "names on Queen" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5; done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0
. "$T/pbiopath.sh"; R=$PBIO_RIG; LOG=$R/vm/padvm.log
( while sleep 60; do bash "$L" use "$S" "$WHO" "names on Queen" > /dev/null 2>&1; done ) & KEEP=$!
SRV=; W1=
trap 'cp "$LOG" "$O/padvm.log"; bash "$T/stop.sh" > /dev/null 2>&1; kill $KEEP $SRV $W1; bash "$L" release "$S" "$WHO"' EXIT
ctl() { bash "$T/ctl.sh" "$@" > /dev/null 2>&1; }
tap() { ctl tap "$1"; sleep "${2:-1.3}"; }
turns() { local c; c=$(grep -ac "names: player [1-4]'s turn" "$LOG" 2>/dev/null); echo "${c:-0}"; }
say "rig $S, booting"
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$O/watch.log" 2>&1
grep -q "running=1\|attract" "$O/watch.log" || { say "the game did not come up"; tail -n 5 "$O/watch.log"; exit 3; }
nsenter -t "$(cat "$R/ns.pid")" -n python3 "$W/scripts/proof_pad2467_server.py" "$PORT" "$V" "$O" Ann Bob Zoë Max > "$O/server.out" 2>&1 & SRV=$!
sleep 6; say "up; $(grep -a "names:\|score feed" "$LOG" | tail -n 1)"
( n=0; while :; do t=$(turns); [ "$t" -gt "$n" ] && { n=$t; for i in 1 2 3 4; do bash "$T/shot.sh" "$O/turn${n}_$i.png" main > /dev/null 2>&1; sleep 0.5; done; }; sleep 0.1; done ) & W1=$!
for _ in $(seq 17); do tap 82 1.3; done          # four coins a credit
tap 75 4; for _ in 2 3 4; do tap 75 2; done
t0=$(date +%s)
while [ "$(turns)" -lt "$TURNS" ] && [ $(($(date +%s) - t0)) -lt 480 ]; do
    ctl plunge; sleep 3; for k in 46 5 14 15 25 49; do tap $k 1; done      # a ball that hits nothing ends no song: a black screen
    sleep 20; ctl drain; sleep 8                                            # past the ball save
done
sleep 5; say "$(turns) turns"; bash "$T/shot.sh" "$O/four.png" main > /dev/null 2>&1
grep -a "names:" "$LOG" | cut -c1-140
