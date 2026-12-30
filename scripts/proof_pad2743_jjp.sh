#!/bin/bash
# PAD-2743 on a JJP title, hidden and muted: a Ball save block's time, flash and grace, a drain in the light, in the grace and after
# it, the stop, two saves at most, keep and restart, and a saved ball the player launches.  Run as root in Ubuntu:
#   bash proof_pad2743_jjp.sh <modes dir> <out dir> <Title.iso>
# The modes dir is proof_pad2743_jjp_stage.py's, its saves.cpp built.  H0007 = this PC's key is another title's.
set -u
MODES=$1; OUT=$2; ISO=$3
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take PAD-2743 "ball saves on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
export JJP_MODS_TRACE_LAMPS=1 PAD_LABEL=PAD-2743 PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())')
LOG=$JAIL/jjpe/temp/jjpmodes.log
done_() { bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; cp -f "$LOG" "$OUT/jjpmodes.log" 2>/dev/null; bash "$T/jjplock.sh" release PAD-2743; say FINISHED; }
trap done_ EXIT
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -f "$OUT/jjpmodes.so"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$MODES"
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1
hostname Eagle
pid=
for _ in $(seq 1 120); do pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2; done
if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null; then
    say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; tail -n 4 /var/tmp/jjp_game.log; exit 2
fi
say "booted, game pid $pid"
SEEN=0
HERE=$(cd "$(dirname "$0")" && pwd)
(cd "$T" && timeout 500 python3 "$HERE/proof_pad2743_lamp.py" "$T" "${LAMP_CH:-40}" "$OUT/lamp.csv" 480) > "$OUT/lamp.log" 2>&1 &
drive() {    # drive <name> <a count of saves wanted, or -> : the steps on stdin
    cat > "$OUT/steps_$1.txt"
    (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} timeout 400 python3 jjpdrive.py "$OUT/steps_$1.txt") > "$OUT/drive_$1.log" 2>&1; local rc=$?
    say "== $1: $([ $rc = 0 ] && echo ok || echo "FAILED rc=$rc")"; grep -i "fail\|timed out" "$OUT/drive_$1.log" | head -5
    tail -n +$((SEEN + 1)) "$LOG" | grep -aE "ball save|BALL SAVE|SAYS|shooter lane|game state|autoplunger" | cut -c1-190 | head -${LINES_MAX:-80} | sed 's/^/    /'
    SEEN=$(wc -l < "$LOG")
}
read -r SHORT LONG STOP TWO KEEP HAND ASK < "$MODES/switches.txt"
# one driver session: a new one lays every ball back in the trough, which the game takes for a drain
drive saves <<< "wait game state 2 -> 4 300
sleep 30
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
press $ASK
sleep 1
press $SHORT
sleep 1
press $STOP
sleep 30
note 1 no save on
mark
press $ASK
waitnew SAYS no save is on 5
note 2 its natural end
mark
press $SHORT
waitnew BALL SAVE 6 s, flashing its last 2000 ms, grace 3000 5
mark
press $ASK
waitnew SAYS a save is on 5
wait the light flashes .(19[0-9]0|2000) 10
wait the light is out .(29[0-9]0|3000) 10
wait its time is up.: 0 10
note 3 drained in the light
mark
press $SHORT
sleep 1
drain
waitnew SAYS balls saved = 1 8
sleep 11
note 4 drained in the grace
mark
press $SHORT
waitnew the light is out 15
sleep 0.5
drain
wait SAYS balls saved = 2 8
sleep 6
note 5 stopped
press $LONG
sleep 2
mark
press $STOP
waitnew BALL SAVE stopped: its last 2000 ms, then 1000 5
wait the light is out 5
wait its time is up 5
note 6 started again, shorter, then kept
press $LONG
sleep 2
mark
press $SHORT
waitnew BALL SAVE 6 s 5
sleep 1
mark
press $KEEP
waitnew kept as it is 5
wait its time is up 12
note 7 launched by hand
press $HAND
sleep 1
mark
drain
waitnew SAYS balls saved = 3 8
sleep 5
mark
absent the player launched it 1
press dswitch_action_button
wait the player launched it 10
wait its time is up 30
note 8 two at most
press $TWO
sleep 1
mark
drain
waitnew SAYS balls saved = 4 8
sleep 6
mark
drain
waitnew SAYS balls saved = 5 8
wait its limit is reached 15
sleep 5
mark
press $ASK
waitnew SAYS no save is on 5
sleep 1
mark
drain
waitnew game state 5 -> 20"
grep -E "note|TIMED|: ok|absent" "$OUT/drive_saves.log" | cut -c1-110
grep -q "rc=0" "$OUT/drive_saves.log" && say "ALL PASSED"
