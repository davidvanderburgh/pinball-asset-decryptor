#!/bin/bash
# proof_pad2580_pb.sh <vm dir> <out dir> <rounds.json> [seconds] - the vote in a Twitch chat on Queen 2.1G (the pbio rig, one
# slot, hidden and muted), as root in PAD-Runtime. <vm dir>: proof_pad2467_pbstage.py's, its feed on port 8959. One ball is
# played while the votes of <rounds.json> run; it drains at the end (an extra ball: the same ball comes up again).
# FILM=1: film.mkv of the screen. OFF_AT=n: the app goes away in the nth vote.
set -u
VMD=$1; O=$2; ROUNDS=$3; FOR=${4:-180}; PORT=8959; WHO=PAD-2580
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/pbio_emu; L=$W/tools/spike2_emu/riglock.sh
UPD="/mnt/e/D-drive backup 2026-12-23/Pinball/images/Pinball Brothers/pbq0210G.upd"
rm -rf "$O"; mkdir -p "$O"
say() { echo "$(date +%H:%M:%S) $*"; }
S=; for _ in $(seq 60); do S=$(bash "$L" take --any "$WHO" "chat votes on Queen" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5; done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0
. "$T/pbiopath.sh"; R=$PBIO_RIG; LOG=$R/vm/padvm.log
( while sleep 60; do bash "$L" use "$S" "$WHO" "chat votes on Queen" > /dev/null 2>&1; done ) & KEEP=$!
SRV=; W1=; W2=
trap 'cp "$LOG" "$O/padvm.log"; bash "$T/stop.sh" > /dev/null 2>&1; kill $KEEP $SRV $W1 $W2 2>/dev/null; bash "$L" release "$S" "$WHO"; echo "JOB OVER"' EXIT
ctl() { bash "$T/ctl.sh" "$@" > /dev/null 2>&1; }
tap() { ctl tap "$1"; sleep "${2:-1.3}"; }
say "rig $S, booting"
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$O/watch.log" 2>&1
grep -q "running=1\|attract" "$O/watch.log" || { say "the game did not come up"; tail -n 5 "$O/watch.log"; exit 3; }
NS=$(cat "$R/ns.pid")
nsenter -t "$NS" -n python3 "$W/scripts/proof_pad2555_server.py" "$PORT" "$O/server" "$ROUNDS" > "$O/server.out" 2>&1 & SRV=$!
nsenter -t "$NS" -p -m python3 - "$W/tools/pb_modes/ports/queen-2.1G.json" < "$W/scripts/proof_pad2580_pb_lamps.py" > "$O/lamps.txt" 2>&1 & W2=$!
sleep 6; say "up; $(grep -a "chat:\|score feed" "$LOG" | tail -n 1)"
for _ in 1 2 3 4 5; do tap 82 1.1; done          # four coins a credit
tap 75 4; ctl plunge; sleep 3
( n=0; while :; do n=$((n + 1)); bash "$T/shot.sh" "$O/s$(printf %03d $n).png" main > /dev/null 2>&1; sleep 1; done ) & W1=$!
[ -n "${FILM:-}" ] && { ( . "$T/pbiopath.sh"; pbio_in_net timeout 40 ffmpeg -loglevel error -y -f x11grab -draw_mouse 0 -framerate 20 -video_size "$(cat "$R/window")" -i "$(cat "$R/display")+0,0" -c:v libx264 -preset ultrafast -crf 18 "$O/film.mkv" ) & say "film $(date +%s)"; }
[ -n "${OFF_AT:-}" ] && ( while [ "$(grep -c '"said": "open"' "$O/server/server.jsonl" 2>/dev/null)" != "$OFF_AT" ]; do sleep 0.5; done; sleep 3; pkill -f "proof_pad2555_server.py $PORT"; echo "the app is gone" ) &
t0=$(date +%s)
while [ $(($(date +%s) - t0)) -lt "$FOR" ]; do for k in 46 5 14 15 25 49; do tap $k 1; done; done
grep -a "ball [0-9]* of player\|extra" "$LOG" | tail -n 2 | cut -c1-120; say "the ball drains"
for _ in 1 2 3; do ctl drain; sleep 9; done
grep -a "chat:\|ball [0-9]* of player" "$LOG" | cut -c1-150 | tail -n 45
say "PROOF DONE"
