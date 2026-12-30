#!/bin/bash
# proof_pad2690_jjp.sh <out dir> <iso> [port] - two players whose saved names bring +2 and -2 on a Jersey Jack title, the
# operator's rows at 0, then the names cleared; hidden and muted (START: the switch that starts the 20 s mode ALPHA). As root in Ubuntu, on the first JJP rig. H0007 = this PC's key is another title's.
set -u
OUT=$1; ISO=$2; PORT=${3:-8927}
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/jjp_emu; WHO=PAD-2690; TITLE=$(basename "$ISO" .iso | sed "s/-v.*//")
bash "$T/jjplock.sh" take "$WHO" "handicaps on $TITLE" || exit 75
rm -rf "$OUT"; mkdir -p "$OUT/modes"; exec > >(tee "$OUT/run.txt") 2>&1
export PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE PAD_SLOT
. "$T/padpath.sh"
say() { echo "$(date +%H:%M:%S) $*"; }
SRV=; KEEP=
trap 'bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; kill $SRV $KEEP; bash "$T/jjplock.sh" release "$WHO"' EXIT
( while sleep 60; do bash "$T/jjplock.sh" use "$WHO" "handicaps on $TITLE" > /dev/null 2>&1; done ) & KEEP=$!
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log
printf 'game = %s\ningame_state = 5\nhandicap = 0\nhandicap_ball_save = -5 -4 -1 5 10 20\n' "$TITLE" > "$OUT/modes/title.cfg"
printf 'name = ALPHA\ntitle = ALPHA\nstart = %s\nshots = switch_bumper_left\npoints = 1000\nseconds = 20\n' "${START:=switch_target_jam}" > "$OUT/modes/1_alpha.mode"
printf 'feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n' "$PORT" "$TITLE" > "$OUT/modes/scorefeed.cfg"
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$OUT/modes"
python3 "$W/scripts/proof_pad2655_server.py" "$PORT" "$OUT" > "$OUT/server.out" 2>&1 & SRV=$!
for _ in $(seq 240); do bash "$T/jjplock.sh" title "$WHO" "$TITLE" > /dev/null 2>&1 && break; sleep 10; done    # its key is one run's at a time
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
say "booting $TITLE"
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1
hostname Eagle; pid=
for _ in $(seq 120); do pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2; done
if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log; then say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; exit 2; fi
say "booted"
phone() { python3 "$W/scripts/proof_pad2655_phone.py" "$PORT" "$@" | sed 's/^/phone: /'; }
phone Ann:2 Bob:-2
( while ! grep -aq 'ALPHA.*player 2 handicap' "$LOG"; do sleep 1; done; sleep 4; phone ) & CL=$!
alpha() { printf 'plunge\nsleep 5\npress %s\nsleep 2\nshot %s\n' "$START" "$OUT/$1.png"; }
over() {    # tilted out: a drained ball may be saved
    printf 'sleep %s\nmark\n' "$1"; for _ in 1 2 3 4; do printf 'press dswitch_plumb_tilt\nsleep 2.5\n'; done
    printf 'press switch_outlane_left\nsleep 0.3\ndrain\nsleep 1\ndrain\n'; }
{   printf 'wait game state 2 -> 4 300\nsleep 20\npress dswitch_coin_1\nsleep 1\npress dswitch_coin_1\nsleep 1\nmark\npress dswitch_start\nwaitnew game state \\d+ -> 5 90\nsleep 14\nplunge\nsleep 1.5\npress dswitch_start\nsleep 4\n'    # player 2 joins only after the launch, before the first shot
    alpha ann | sed 1d; over 28; printf "waitnew names: player 2's turn 60\nsleep 3\n"
    alpha bob; over 6; printf 'waitnew game state \\d+ -> 5 60\nsleep 14\n'; alpha none; printf 'sleep 3\n'
} > "$OUT/steps.txt"
(cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$OUT/steps.txt") > "$OUT/drive.log" 2>&1; say "drive: rc=$?"; kill $CL 2>/dev/null
cp -f "$LOG" "$OUT/jjpmodes.log"; grep -a -E "names:|with the name|ball save: player|ALPHA" "$OUT/jjpmodes.log" | cut -c1-230
say "PROOF DONE"
