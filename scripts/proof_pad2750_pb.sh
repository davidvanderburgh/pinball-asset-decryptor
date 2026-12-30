#!/bin/bash
# proof_pad2750_pb.sh <out dir> [port] - what Queen 2.1G posts as its custom modes end, given to the app's trophies: two players
# on the pbio rig (one slot, hidden and muted). The modes are proof_pad2750_stage.py's. As root in PAD-Runtime.
set -u
O=$1; PORT=${2:-8957}; WHO=PAD-2750; VMD=$O/stage/vm
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/pbio_emu; L=$W/tools/spike2_emu/riglock.sh
UPD="/mnt/e/D-drive backup 2026-12-23/Pinball/images/Pinball Brothers/pbq0210G.upd"
rm -rf "$O"; mkdir -p "$O/stage"; python3 "$W/scripts/proof_pad2750_stage.py" pb "$PORT" "$O/stage" || exit 4
say() { echo "$(date +%H:%M:%S) $*"; }
S=; for _ in $(seq 3000); do S=$(bash "$L" take --any "$WHO" "mode results on Queen" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 1; done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0
. "$T/pbiopath.sh"; R=$PBIO_RIG; LOG=$R/vm/padvm.log
( while sleep 60; do bash "$L" use "$S" "$WHO" "mode results on Queen" > /dev/null 2>&1; done ) & KEEP=$!
SRV=
trap 'cp "$LOG" "$O/padvm.log"; bash "$T/stop.sh" > /dev/null 2>&1; kill $KEEP $SRV; bash "$L" release "$S" "$WHO"' EXIT
ctl() { bash "$T/ctl.sh" "$@" > /dev/null 2>&1; }
tap() { ctl tap "$1"; sleep "${2:-1.3}"; }
say "rig $S, booting"
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$O/watch.log" 2>&1
grep -q "running=1\|attract" "$O/watch.log" || { say "the game did not come up"; tail -n 5 "$O/watch.log"; exit 3; }
ns() { nsenter -t "$(cat "$R/ns.pid")" -n "$@"; }
ns python3 "$W/scripts/proof_pad2750_server.py" "$PORT" "$O" > "$O/server.out" 2>&1 < /dev/null & SRV=$!
sleep 3
n() { local c; c=$(grep -c "\"event\": \"$1\"" "$O/posts.jsonl" 2>/dev/null); echo "${c:-0}"; }
upto() { local t0; t0=$(date +%s); while [ "$(n "$1")" -lt "$2" ]; do [ $(( $(date +%s) - t0 )) -gt "$3" ] && return 1; sleep 0.5; done; }
for _ in $(seq 9); do tap 82 1.2; done; tap 75 4; tap 75 3      # four coins a credit
for turn in 1 2 3; do                                           # Ann, Bob, and Ann again
    ctl plunge; upto mode_result $((turn * 2 - 1)) 25 || say "WON not told on turn $turn"
    tap 1 2; tap 1 2; bash "$T/shot.sh" "$O/turn$turn.png" main > /dev/null 2>&1
    # a few switches make the ball count, and it drains past its own ball save (30 s at the most here)
    for k in 1 2 3; do for j in 46 5 14 15 25 49; do tap $j 1; done; sleep 28; ctl drain; upto mode_result $((turn * 2)) 12 && break; ctl plunge; done
    upto ball_start $((turn + 1)) 40 || say "no ball after turn $turn"
done
sleep 4; grep -a -E "WON|LOST" "$LOG" | cut -c1-150 | head -24
python3 "$W/scripts/proof_pad2750_server.py" --check "$O"
say "PROOF DONE"
