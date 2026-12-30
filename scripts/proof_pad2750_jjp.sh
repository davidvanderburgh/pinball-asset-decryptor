#!/bin/bash
# proof_pad2750_jjp.sh <out dir> <iso> [port] - what a Jersey Jack title posts as its custom modes end, given to the app's
# trophies: two players; WON starts with each ball and has only its time, LOST (START: the switch that starts it and
# scores in it) ends with the ball. Hidden and muted. As root in Ubuntu, on the first JJP rig. H0007 = this PC's key is another title's.
set -u
OUT=$1; ISO=$2; PORT=${3:-8950}
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/jjp_emu; WHO=PAD-2750; TITLE=$(basename "$ISO" .iso | sed "s/-v.*//")
bash "$T/jjplock.sh" take "$WHO" "mode results on $TITLE" || exit 75
rm -rf "$OUT"; mkdir -p "$OUT/modes"; exec > >(tee "$OUT/run.txt") 2>&1
export PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE PAD_SLOT
. "$T/padpath.sh"
say() { echo "$(date +%H:%M:%S) $*"; }
SRV=; KEEP=
trap 'bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; kill $SRV $KEEP; bash "$T/jjplock.sh" release "$WHO"' EXIT
( while sleep 60; do bash "$T/jjplock.sh" use "$WHO" "mode results on $TITLE" > /dev/null 2>&1; done ) & KEEP=$!
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log
printf 'game = %s\ningame_state = 5\n' "$TITLE" > "$OUT/modes/title.cfg"
printf 'name = WON\ntitle = WON\nstart_on = ball_start\nshots = %s\npoints = 10\nseconds = 8\n' "${START:=switch_target_jam}" > "$OUT/modes/1_won.mode"
printf 'name = LOST\ntitle = LOST\nstart = %s\nshots = %s\npoints = 1000\nseconds = 300\ncomplete = 50\n' "$START" "$START" > "$OUT/modes/2_lost.mode"
printf 'feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n' "$PORT" "$TITLE" > "$OUT/modes/scorefeed.cfg"
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$OUT/modes"
python3 "$W/scripts/proof_pad2750_server.py" "$PORT" "$OUT" > "$OUT/server.out" 2>&1 & SRV=$!
for _ in $(seq 240); do bash "$T/jjplock.sh" title "$WHO" "$TITLE" > /dev/null 2>&1 && break; sleep 10; done    # its key is one run's at a time
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
say "booting $TITLE"
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1
hostname Eagle; pid=
for _ in $(seq 120); do pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2; done
if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log; then say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; exit 2; fi
say "booted"
lost() { printf 'press %s\nsleep 2.5\npress %s\nsleep 2\nshot %s\n' "$START" "$START" "$OUT/$1.png"; }
over() {    # tilted out: a drained ball may be saved
    printf 'sleep %s\nmark\n' "$1"; for _ in 1 2 3 4; do printf 'press dswitch_plumb_tilt\nsleep 2.5\n'; done
    printf 'press switch_outlane_left\nsleep 0.3\ndrain\nsleep 1\ndrain\n'; }
{   printf 'wait game state 2 -> 4 300\nsleep 20\npress dswitch_coin_1\nsleep 1\npress dswitch_coin_1\nsleep 1\nautoplunge 0\nmark\npress dswitch_start\nwaitnew game state \\d+ -> 5 90\nsleep 25\nplunge\nsleep 1.5\npress dswitch_start\nsleep 4\nautoplunge 2.5\n'    # player 2 joins only after the launch, before the first shot
    printf 'sleep 10\n'; lost ann; over 26; printf "waitnew game state \\\\d+ -> 5 60\nsleep 14\nplunge\nsleep 14\n"
    lost bob; over 6; printf 'sleep 12\n'
} > "$OUT/steps.txt"
(cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$OUT/steps.txt") > "$OUT/drive.log" 2>&1; say "drive: rc=$?"
cp -f "$LOG" "$OUT/jjpmodes.log"; grep -a -E "WON|LOST" "$OUT/jjpmodes.log" | cut -c1-200 | head -40
python3 "$W/scripts/proof_pad2750_server.py" --check "$OUT"
say "PROOF DONE"
