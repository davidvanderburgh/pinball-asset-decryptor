#!/bin/bash
# proof_pb2137.sh <vm dir> <out> [upd] - PAD-2137 proof, step 2 (PAD-Runtime, as root, PAD_SLOT and PAD_LABEL set): a
# Queen in the emulator (tools/pbio_emu), hidden and muted, with proof_pb2137.py's mode folder. In attract the
# settings page is opened (both flippers 6 s), its CO-OP PLAY row cycled once round (Co-op -> Teams -> Off -> Co-op)
# and saved; then a two-player game: player 1 makes one left ramp (Ramp Frenzy 1 of 2, the team's), player 2 one more
# (2 of 2: it starts, and adds 1 to the online count "starts"), every ball drained to the game's end. A test server on
# 10.99.0.1:8099 in the game's own network gets the report. Shots: the page, player 2's ball-start banner, the result
# box.
set -u
VMD=$1; OUT=$2; UPD=${3:-/mnt/d/Pinball/images/Pinball Brothers/pbq0210G.upd}
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(cd "$HERE/../pbio_emu" && pwd); . "$T/pbiopath.sh"; R=$PBIO_RIG
mkdir -p "$OUT"; rm -f "$OUT/posts.txt"
exec > >(tee "$OUT/run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@" >/dev/null; }
say() { echo "[$(date +%T)] $*"; }
shot() { bash "$T/shot.sh" "$OUT/$1.png" main >/dev/null 2>&1; say "shot $1"; }
tap() { ctl tap "$1"; sleep "${2:-1.3}"; }
count() { grep -c "$1" "$LOG"; }
shooter() { bash "$T/ctl.sh" state | grep -qE "'shooter': (1|True)|\"shooter\": (1|true)"; }
waitlog() { for _ in $(seq 1 "$2"); do grep -q "$1" "$LOG" && return 0; sleep 0.5; done; return 1; }
export PAD_VISIBLE=0
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$OUT/watch.log" 2>&1
grep -q "running=1\|attract" "$OUT/watch.log" || { say "the game did not come up"; tail -5 "$OUT/watch.log"; exit 3; }
LOG=$R/vm/padvm.log
grep "score feed: armed\|online co-op" "$LOG" || { say "the feed was not armed"; grep "modes:\|score feed" "$LOG" | tail; exit 4; }
NS=$(cat "$R/ns.pid")
nsenter -t "$NS" -n busybox ip addr add 10.99.0.1/32 dev lo 2>/dev/null   # PAD-Runtime has no ip(8)
nsenter -t "$NS" -n python3 "$HERE/proof_pb2137.py" sink 8099 "$OUT/posts.txt" &
SINK=$!
trap 'kill $SINK 2>/dev/null' EXIT
sleep 5

say "settings page: hold both flippers 6 s"
ctl sw 77 1; ctl sw 78 1; sleep 6; ctl sw 77 0; ctl sw 78 0; sleep 1.5
waitlog "settings page: OPEN" 10 && shot p1_open
for _ in 1 2 3; do tap 78 1.2; done
shot p2_cycled
ctl sw 77 1; ctl sw 78 1; sleep 0.5; ctl sw 77 0; ctl sw 78 0
waitlog "settings page: CLOSED" 10
cp "$R/vm/pad_settings.cfg" "$OUT/pad_settings.cfg" 2>/dev/null
sleep 3

for _ in 1 2 3 4 5 6 7 8; do tap 82 1.4; done   # four coins a credit: two players
say "start, then a second player"
tap 75 1.5
waitlog "score feed: game 1 started" 40
sleep 3; tap 75 2
for ball in $(seq 1 8); do
    grep -q "co-op: game over\|score feed: game 1 over\|stopped mid-ball" "$LOG" && break
    for _ in $(seq 1 60); do shooter && break; sleep 1; done
    sleep 2
    say "ball $ball: plunge"
    ctl plunge; sleep 3
    if [ "$ball" -le 2 ]; then
        say "ball $ball: one left ramp"; tap 4 1.5
    fi
    if [ "$ball" = 2 ]; then waitlog "co-op: ball start, player 2" 4; fi
    ENDS=$(count "modes: ball [0-9]* of player\|co-op: game over")
    for _ in $(seq 1 25); do
        [ "$(count "modes: ball [0-9]* of player\|co-op: game over")" -gt "$ENDS" ] && break
        if shooter; then ctl plunge; sleep 3; else ctl drain; sleep 3; fi
    done
    if [ "$ball" = 1 ] && waitlog "co-op: ball start, player 2" 20; then sleep 0.8; shot g1_banner_p2; fi
done
waitlog "co-op: game over" 60 && { sleep 1.5; shot g2_result; }
waitlog "score feed: game 1 posted" 40
sleep 2
echo "--- padvm.log"
grep "modes:\|co-op\|score feed" "$LOG" | tail -60
cp "$LOG" "$OUT/padvm.log"
echo "--- coop.scores"; cat "$R/vm/coop.scores" 2>/dev/null && cp "$R/vm/coop.scores" "$OUT/"
echo "--- pad_settings.cfg"; cat "$OUT/pad_settings.cfg" 2>/dev/null
echo "--- the test server got"
cat "$OUT/posts.txt" 2>/dev/null
pbio_game_alive && echo "game still running" || echo "GAME GONE"
