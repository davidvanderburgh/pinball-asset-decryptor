#!/bin/bash
# PAD-2132: prove practice mode on a JJP title, hidden and muted.  Run as root in Ubuntu:
#   bash proof_pad2132_jjp.sh <modes dir> <out dir> [/mnt/d/Pinball/images/JJP/<Title>.iso]
# The modes dir has title.cfg `practice = on` and DRILL (12 s, started only by practice).  Boot one, the rows
# PRACTICE BALL SAVE 10 s and PRACTICE AUTO QUIT Off: the menu (both flippers held), PRACTICE: DRILL picked, a
# 1-player game auto-played (the mode runs, ends, the ball drains, the game ends, no feed report), the menu
# again on the same pick; then the first of the game's own modes, a 2-player game.  Boot two, AUTO QUIT 5 s:
# DRILL with no flipper pressed.  H0007 = this PC's key is another title's.
set -u
MODES=$1; OUT=$2; ISO=${3:-/mnt/d/Pinball/images/JJP/Godfather-v02.03.iso}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take PAD-2132 "practice mode on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
export PAD_LABEL=PAD-2132 PAD_HIDDEN=1 JJP_ISO=$ISO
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
row() {      # row <key> <index>: the operator's choice, read at the next boot
    local adj; adj=$(ls -d "$JAIL"/jjpe/gen1/*/vf/adj 2>/dev/null | head -1)
    [ -n "$adj" ] && python3 -c 'import struct,sys; open(sys.argv[1],"wb").write(struct.pack("<q",int(sys.argv[2])))' "$adj/pad_$1" "$2"
    say "row $1 = $2 ($adj)"
}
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
    grep "practice\|PRACTICE" "$LOG" | sed 's/^/    /'
}
FL=dswitch_l_flipper_lo,dswitch_l_flipper_hi,dswitch_r_flipper_lo,dswitch_r_flipper_hi
RF=dswitch_r_flipper_lo,dswitch_r_flipper_hi
case "$ISO" in *GunsNRoses*) FL=dswitch_l_flipper_lo,dswitch_r_flipper_lo; RF=dswitch_r_flipper_lo ;; esac   # GNR has no _hi switches
drive() {    # drive <name>: the steps file steps_<name>.txt
    (cd "$T" && python3 jjpdrive.py "$OUT/steps_$1.txt") > "$OUT/drive_$1.log" 2>&1; local rc=$?
    say "drive $1: rc=$rc"; grep -i "fail\|timed out" "$OUT/drive_$1.log" | head -3
}
power_off() { bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; sleep 3; cp -f "$LOG" "$OUT/jjpmodes_$1.log" 2>/dev/null; }

bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
row prsave 2; row prquit 0; row practice 1
boot first
( . "$T/padpath.sh"; chroot "$JJP_JAIL" /bin/bash -c "export DISPLAY=${JJP_DISPLAY:-:0}; xwininfo -root -tree" > "$OUT/xtree.txt" 2>&1 )
cat > "$OUT/steps_a.txt" <<STEPS
mark
hold $FL 1.6
waitnew game type menu OPEN 10
sleep 1
shot $OUT/menu_open.png
mark
hold $RF 0.3
waitnew PRACTICE: DRILL 5
sleep 1
shot $OUT/menu_drill.png
mark
press dswitch_start
waitnew practice: "DRILL" picked 20
mark
sleep 24
press switch_bumper_left
waitnew "DRILL" ended 90
sleep 8
press switch_bumper_left
sleep 10
press switch_bumper_left
sleep 10
press switch_bumper_left
sleep 10
press switch_bumper_left
sleep 1
mark
press switch_outlane_left
sleep 0.3
drain
waitnew practice: the menu again 120
sleep 2
shot $OUT/menu_again.png
STEPS
drive a
cat > "$OUT/steps_b.txt" <<STEPS
mark
hold $RF 0.3
waitnew game type menu: PRACTICE: 10
sleep 1
shot $OUT/menu_game_mode.png
mark
press dswitch_start
sleep 2
mark
press dswitch_start
waitnew practice: .* picked 20
sleep 30
press switch_bumper_left
sleep 10
press switch_bumper_left
sleep 10
press switch_bumper_left
sleep 10
press switch_bumper_left
sleep 1
mark
press switch_outlane_left
sleep 0.3
drain
waitnew practice: the menu again 120
STEPS
drive b
power_off first
row prsave 0; row prquit 1
boot second
cat > "$OUT/steps_c.txt" <<STEPS
mark
hold $FL 1.6
waitnew game type menu OPEN 10
mark
hold $RF 0.3
waitnew PRACTICE: DRILL 5
mark
press dswitch_start
waitnew practice: "DRILL" picked 20
mark
sleep 17
press switch_bumper_left
waitnew no flipper - the game ends 120
sleep 14
press switch_bumper_left
sleep 10
press switch_bumper_left
sleep 10
press switch_bumper_left
sleep 10
press switch_bumper_left
sleep 1
mark
press switch_outlane_left
sleep 0.3
drain
waitnew practice: the menu again 120
STEPS
drive c
power_off second
grep -h "practice\|PRACTICE\|challenge game\|score feed\|DRILL\|game type" "$OUT"/jjpmodes_*.log | cut -c1-220 > "$OUT/practice_lines.txt"
say "PROOF DONE"
