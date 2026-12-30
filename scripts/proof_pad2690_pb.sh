#!/bin/bash
# proof_pad2690_pb.sh <vm dir> <out dir> [port] - two players whose saved names bring +2 and -2 on Queen 2.1G, the operator's
# rows at 0, then the names cleared (the pbio rig, one slot, hidden and muted). As root in PAD-Runtime.
# <vm dir>: scripts/proof_pad2690_pbstage.py's, its feed on <port>.
set -u
VMD=$1; O=$2; PORT=${3:-8928}; WHO=PAD-2690
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/pbio_emu; L=$W/tools/spike2_emu/riglock.sh
UPD="/mnt/e/D-drive backup 2026-12-23/Pinball/images/Pinball Brothers/pbq0210G.upd"
rm -rf "$O"; mkdir -p "$O"
say() { echo "$(date +%H:%M:%S) $*"; }
S=; for _ in $(seq 240); do S=$(bash "$L" take --any "$WHO" "handicaps on Queen" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5; done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0
. "$T/pbiopath.sh"; R=$PBIO_RIG; LOG=$R/vm/padvm.log
( while sleep 60; do bash "$L" use "$S" "$WHO" "handicaps on Queen" > /dev/null 2>&1; done ) & KEEP=$!
SRV=
trap 'cp "$LOG" "$O/padvm.log"; bash "$T/stop.sh" > /dev/null 2>&1; kill $KEEP $SRV; bash "$L" release "$S" "$WHO"' EXIT
ctl() { bash "$T/ctl.sh" "$@" > /dev/null 2>&1; }
tap() { ctl tap "$1"; sleep "${2:-1.3}"; }
say "rig $S, booting"
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$O/watch.log" 2>&1
grep -q "running=1\|attract" "$O/watch.log" || { say "the game did not come up"; tail -n 5 "$O/watch.log"; exit 3; }
ns() { nsenter -t "$(cat "$R/ns.pid")" -n "$@"; }
phone() { ns python3 "$W/scripts/proof_pad2655_phone.py" "$PORT" "$@" | sed 's/^/    phone: /'; }
ns python3 "$W/scripts/proof_pad2655_server.py" "$PORT" "$O" > "$O/server.out" 2>&1 < /dev/null & SRV=$!
sleep 8; phone Ann:2 Bob:-2
hits() { grep -ac "$1" "$LOG"; }
alpha() { local k c; c=$(hits 'ALPHA.*handicap'); for k in 1 2 3 4; do tap 1 2; [ "$(hits 'ALPHA.*handicap')" -gt "$c" ] && break; done; sleep 1; bash "$T/shot.sh" "$O/$1.png" main > /dev/null 2>&1; say "$1: played"; }
over() {    # a few switches make the ball count, and it drains past its own ball save (30 s at the most here)
    local k j c; c=$(hits "$1")
    for k in 1 2 3; do for j in 46 5 14 15 25 49; do tap $j 1; done; sleep 28; ctl drain; sleep 9; [ "$(hits "$1")" -gt "$c" ] && return; ctl plunge; sleep 2; done
    say "NOT SEEN: $1"; }
for _ in $(seq 9); do tap 82 1.2; done; tap 75 4; tap 75 3      # four coins a credit
ctl plunge; sleep 5; alpha ann
over "names: player 2's turn"; ctl plunge; sleep 5; alpha bob
phone; over "ball 2 of player 1"; ctl plunge; sleep 5; alpha none
grep -a -E "names: player|with the name|ball save: player|ALPHA|ball [0-9] of player" "$LOG" | cut -c1-230
say "PROOF DONE"
