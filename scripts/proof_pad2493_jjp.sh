#!/bin/bash
# PAD-2493 on a JJP title, hidden and muted: the mode list (flippers, Start, its time, a ball held in a hole), a mode that runs on
# into the next ball and stops for another player or the game's end, a mode a game event ends, the shots' lamps.  Run as root in Ubuntu:
#   bash proof_pad2493_jjp.sh <modes dir> <out dir> [/mnt/.../JJP/<Title>.iso]
# The modes dir is proof_pad2493_jjp_stage.py's.  H0007 = this PC's key is another title's.
set -u
MODES=$1; OUT=$2; ISO=${3:-/mnt/e/D-drive backup 2026-12-23/Pinball/images/JJP/GunsNRoses-v03.03.iso}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take PAD-2493 "mode list and run-on modes on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
export JJP_MODS_TRACE_LAMPS=1 PAD_LABEL=PAD-2493 PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())')
LOG=$JAIL/jjpe/temp/jjpmodes.log
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -f "$OUT/jjpmodes.so"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$MODES"
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
boot() {     # boot <name>
    unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch_$1.log" 2>&1
    hostname Eagle
    local pid=
    for _ in $(seq 1 120); do
        pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2
    done
    if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null; then
        say "NO GAME ($1)"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; tail -n 4 /var/tmp/jjp_game.log
        bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; exit 2
    fi
    say "booted ($1), game pid $pid"
    printf 'wait game state 2 -> 4 300\nsleep 30\n' > "$OUT/steps_boot.txt"
    (cd "$T" && python3 jjpdrive.py "$OUT/steps_boot.txt") > "$OUT/drive_boot_$1.log" 2>&1 || say "attract not seen ($1)"
}
drive() {    # drive <name>: the steps on stdin; ONLY="start runs_on" leaves the others out
    cat > "$OUT/steps_$1.txt"
    case " ${ONLY:-$1} " in *" $1 "*) ;; *) return ;; esac
    (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$OUT/steps_$1.txt") > "$OUT/drive_$1.log" 2>&1; local rc=$?
    say "== $1: rc=$rc"; grep -i "fail\|timed out\|\.png" "$OUT/drive_$1.log" | head -5
    tail -n +$((SEEN + 1)) "$LOG" | grep -aE "mode list|ENCORE|TOUR|SAVED|BALL HELD|BALL GOES|flippers|game state" | grep -avE "shot lamps|score hook" | cut -c1-190 | head -40 | sed 's/^/    /'
    SEEN=$(wc -l < "$LOG")
}
SEEN=0
A=$(sed -n 's/^start = //p' "$MODES/1_encore.mode"); SH=$(sed -n 's/^shots = \([^ ]*\).*/\1/p' "$MODES/1_encore.mode")
HOLE=$(sed -n 's/^start = [^ ]* //p' "$MODES/2_tour.mode"); C=$(sed -n 's/^start = //p' "$MODES/3_event.mode")
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
boot game
DEV=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.devices_json())')
flip() { local all; all=$(grep -oE "dswitch_$1[a-z_]*flip[a-z_]*" "$DEV" | sort -u); echo "$all" | grep -m1 "_lo$" || echo "$all" | head -1; }
L=$(flip l); R=$(flip r); say "flippers $L $R; start shot $A, hole $HOLE, event mode $C"
grep -aE "mode list|light_shots|mode [0-9] " "$LOG" | cut -c1-170
START="press dswitch_start
wait game state \d+ -> 5 90
sleep 3
plunge
sleep 6"
NEXT="wait game state \d+ -> 5 90
sleep 3
plunge
sleep 5"
KEEP="sleep 20"    # the ball saver runs out; no shots meanwhile, they start the game's own tour mode
drive start <<< "autodrain 0
press dswitch_coin_1
sleep 1
press dswitch_coin_1
sleep 1
$START"
# a waitnew uses its mark up, so each press that is waited on has a mark of its own
drive list_flippers_and_start <<< "mark
press $A
waitnew mode list: .*open on 5
sleep 1
shot $OUT/list1.png
mark
press $R
waitnew mode list: on WORLD 4
sleep 1
shot $OUT/list2.png
mark
press $L
waitnew mode list: on ENCORE 4
mark
press dswitch_start
waitnew ENCORE. STARTED 5
sleep 1
mark
press $SH
waitnew ENCORE. over 40
sleep 3"
drive list_held_and_time <<< "mark
ballin $HOLE
waitnew mode list: .*open on 6
sleep 1
shot $OUT/list_held.png
waitnew TOUR. STARTED 20
sleep 1
ballout $HOLE
sleep 1
mark
press $SH
shot $OUT/tour_on.png
waitnew TOUR. over 90
sleep 3"
drive runs_on <<< "$KEEP
mark
press $A
waitnew open on 6
press $R
sleep 1
mark
press dswitch_start
waitnew TOUR. STARTED 5
sleep 2
press $SH
mark
drain
waitnew goes on in the new ball 90
sleep 3
plunge
sleep 3
shot $OUT/tour_new_ball.png
mark
press $SH
waitnew TOUR. over 60
sleep 3"
cp -f "$LOG" "$OUT/jjpmodes.log"
drive last_ball <<< "drain
$NEXT
mark
press $A
waitnew open on 6
press $R
sleep 1
mark
press dswitch_start
waitnew TOUR. STARTED 5
sleep 18
mark
drain
waitnew TOUR. (over|goes on) 90
sleep 4"
# asked for by name (ONLY="start event_ends"): a game of its own, before the game's own tour mode is near
[ -n "${ONLY:-}" ] && drive event_ends <<< "mark
press $C
waitnew SAVED. STARTED 5
sleep 1
press $SH
sleep 1
mark
drain
waitnew SAVED. over 30
sleep 12"
echo "lamps:"; grep -a "shot lamps" "$LOG" | sed 's/^[^"]*//' | sort | uniq -c
grep -aci "PAD error\|SIGSEGV\|crash" "$LOG" | sed 's/^/errors: /'
cp -f "$LOG" "$OUT/jjpmodes.log"; bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
bash "$T/jjplock.sh" release PAD-2493 > /dev/null 2>&1
say RUN-DONE
