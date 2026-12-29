#!/bin/bash
# PAD-2529 on a JJP title, hidden and muted: room lights with no score feed.  A game by hand: a jackpot sound, a
# multiball, tilts, the game over; a second light never answers.  Run as root in Ubuntu:
#   bash proof_pad2529_jjp.sh <title's mode folder> <out dir> [/mnt/.../JJP/<Title>.iso]
# The folder is proof_pad2529_stage.py's, with a JP mode (its sound a jackpot of the game's) and an MB mode.
set -u
MODES=$1; OUT=$2; ISO=${3:-/mnt/e/D-drive backup 2026-12-23/Pinball/images/JJP/GunsNRoses-v03.03.iso}
JP=$(sed -n 's/^start = //p' "$MODES/1_jp.mode"); MB=$(sed -n 's/^start = //p' "$MODES/2_mb.mode")
HERE=$(cd "$(dirname "$0")" && pwd); T=$(cd "$HERE/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take PAD-2529 "room lights on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; rm -f "$OUT/light.jsonl"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
export PAD_LABEL=PAD-2529 PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())')
LOG=$JAIL/jjpe/temp/jjpmodes.log; KIDS=
finish() { kill $KIDS 2>/dev/null; cp -f "$LOG" "$OUT/jjpmodes.log" 2>/dev/null; bash "$T/killgame.sh" > /dev/null 2>&1
           hostname Eagle; bash "$T/jjplock.sh" release PAD-2529 > /dev/null 2>&1; say "RUN-DONE"; }
trap finish EXIT
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -f "$OUT/jjpmodes.so"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$MODES"
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
python3 "$HERE/../tests/wled_stand_in.py" --port 8529 --log "$OUT/light.jsonl" & KIDS="$!"
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1
hostname Eagle; PID=
for _ in $(seq 1 120); do
    PID=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$PID" ] && break; sleep 2
done
if [ -z "$PID" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null; then
    say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; tail -n 4 /var/tmp/jjp_game.log; exit 2
fi
say "booted, game pid $PID"
python3 -u "$HERE/proof_pad2529_clock.py" "$LOG" > "$OUT/clocked.log" & KIDS="$KIDS $!"
python3 "$HERE/proof_pad2616_follow.py" "$OUT/room.txt" bash "$T/roomwatch.sh" follow & KIDS="$KIDS $!"      # PAD-2616
TILT="press dswitch_plumb_tilt
sleep 2
press dswitch_plumb_tilt
sleep 2
press dswitch_plumb_tilt
sleep 4
drain
sleep 14"
{ echo "wait game state 2 -> 4 300
sleep 25
autodrain 0
press dswitch_coin_1
sleep 1
press dswitch_coin_1
sleep 1
press dswitch_start
wait game state \d+ -> 5 90
sleep 3
plunge
sleep 6
press $JP
sleep 14
press $MB
sleep 16"
  for _ in $(seq 1 ${TILTS:-4}); do echo "$TILT"; echo "plunge"; echo "sleep 5"; done
  echo "sleep 10"; } > "$OUT/steps.txt"
(cd "$T" && python3 jjpdrive.py "$OUT/steps.txt") > "$OUT/drive.log" 2>&1; say "drive rc=$?"
