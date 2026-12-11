#!/bin/bash
# proof_pb_video_modes.sh <vmd> <out> [queen .upd] - PAD-2037 proof, step 2 (PAD-Runtime, as root, PAD_SLOT and
# PAD_LABEL set): Queen on the I/O board rig, hidden and muted, with the video modes proof_pb_video_modes.py built
# into <vmd>. Win It in the left VUK is won, Lose It in the right VUK is lost, the ball leaving a VUK ends a play,
# a tilt ends one; after each the mode kicks the ball out and the game plays on. Shots and logs go to <out>.
set -u
TD=$(cd "$(dirname "$0")/.." && pwd); VMD=$1; OUT=$2; UPD=${3:-/mnt/d/Pinball/images/Pinball Brothers/pbq0210G.upd}
T=$TD/pbio_emu
. "$T/pbiopath.sh"; R=$PBIO_RIG
mkdir -p "$OUT"; rm -f "$OUT"/*.png
exec > >(tee "$OUT/run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
shot() { bash "$T/shot.sh" "$OUT/$1.png" main >/dev/null 2>&1; say "shot $1"; }
coils() { ctl state | python3 -c 'import json,sys; d=json.load(sys.stdin); print("enabled", d.get("coils",{}).get("enabled","-"), "balls", d.get("balls"))'; }
waitlog() { for _ in $(seq 1 ${2:-60}); do grep -qE "$1" "$LOG" && return 0; sleep 0.5; done; say "TIMEOUT waiting for: $1"; return 1; }
export PAD_VISIBLE=0
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$OUT/watch.log" 2>&1
grep -q "running=1\|attract" "$OUT/watch.log" || { say "the game did not come up"; tail -5 "$OUT/watch.log"; exit 3; }
LOG=$R/vm/padvm.log
sleep 3
say "log at boot:"; cat "$LOG"
for _ in 1 2 3 4; do ctl tap 82 >/dev/null; sleep 1.4; done
ctl tap 75 >/dev/null
for _ in $(seq 1 60); do ctl state | grep -qE "'shooter': (1|True)|\"shooter\": (1|true)" && break; sleep 1; done
sleep 3; shot 0_game; say "$(coils)"
n() { grep -cE "$1" "$LOG"; }
say "=== WIN IT: the ball held in the left VUK (27)"
ctl sw 27 1 >/dev/null
waitlog "win_it: asked the screen" 20; sleep 3; shot 1_win_playing; say "while playing: $(coils)"
waitlog "its video mode was won" 60; sleep 4; shot 2_after_win; say "after: $(coils)"
ctl sw 27 0 >/dev/null; sleep 3
say "=== LOSE IT: the ball held in the right VUK (10)"
ctl sw 10 1 >/dev/null
waitlog "lose_it: asked the screen" 20; sleep 3; shot 3_lose_playing
waitlog "its video mode was lost" 60; sleep 4; shot 4_after_lose; say "after: $(coils)"
ctl sw 10 0 >/dev/null; sleep 3
say "=== WIN IT again, the ball leaves the VUK after 2 s"
B=$(n "win_it: asked the screen")
ctl sw 27 1 >/dev/null
for _ in $(seq 1 40); do [ "$(n "win_it: asked the screen")" -gt "$B" ] && break; sleep 0.5; done
sleep 2; ctl sw 27 0 >/dev/null; sleep 3; shot 5_after_ball_left; say "after: $(coils)"
say "=== LOSE IT again, then a tilt"
B=$(n "lose_it: asked the screen")
ctl sw 10 1 >/dev/null
for _ in $(seq 1 40); do [ "$(n "lose_it: asked the screen")" -gt "$B" ] && break; sleep 0.5; done
sleep 2
for _ in 1 2 3 4 5 6 7 8; do ctl tap 88 >/dev/null; sleep 1.5; grep -q "tilt" "$LOG" && break; done
sleep 3; shot 6_after_tilt; ctl sw 10 0 >/dev/null; say "after: $(coils)"
echo "--- padvm.log"; grep -v "^$" "$LOG" | tail -70
cp "$LOG" "$OUT/padvm.log"
echo "--- board"; grep -E "VUK|kicked|coils" "$R/board.log" | tail -40
pbio_game_alive && echo "game still running" || echo "GAME GONE"
