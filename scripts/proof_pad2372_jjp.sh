#!/bin/bash
# PAD-2372: walk the practice menu the Start Menu tab wrote on a JJP title, hidden and muted.  Run as root in Ubuntu:
#   bash proof_pad2372_jjp.sh <modes dir> <out dir> [/mnt/d/Pinball/images/JJP/<Title>.iso]
# The modes dir is proof_pad2372_stage.py's jjp_gnr title folder (45 s countdown, LAST SHALL BE FIRST, MY FOLDER with
# ALPHA and BRAVO).  Boot, the menu left alone to its close, the outer lines, the folder in and out, BRAVO played.
# H0007 = this PC's key is another title's.
set -u
MODES=$1; OUT=$2; ISO=${3:-/mnt/d/Pinball/images/JJP/GunsNRoses-v03.03.iso}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take PAD-2372 "the practice menu's order on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
export PAD_LABEL=PAD-2372 PAD_HIDDEN=1 JJP_ISO=$ISO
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
    grep "practice\|PRACTICE" "$LOG" | sed 's/^/    /'
}
FL=dswitch_l_flipper_lo,dswitch_l_flipper_hi,dswitch_r_flipper_lo,dswitch_r_flipper_hi
RF=dswitch_r_flipper_lo,dswitch_r_flipper_hi
LF=dswitch_l_flipper_lo,dswitch_l_flipper_hi
case "$ISO" in *GunsNRoses*) FL=dswitch_l_flipper_lo,dswitch_r_flipper_lo; RF=dswitch_r_flipper_lo; LF=dswitch_l_flipper_lo ;; esac   # GNR has no _hi switches
drive() {    # drive <name>: the steps file steps_<name>.txt
    (cd "$T" && python3 jjpdrive.py "$OUT/steps_$1.txt") > "$OUT/drive_$1.log" 2>&1; local rc=$?
    say "drive $1: rc=$rc"; grep -i "fail\|timed out" "$OUT/drive_$1.log" | head -3
}
power_off() { bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; sleep 3; cp -f "$LOG" "$OUT/jjpmodes_$1.log" 2>/dev/null; }

bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
open_menu() {     # the hold, again if the game is on a screen that is not its attract
    local k; for k in 1 2 3 4 5; do
        printf 'mark\nhold %s 1.6\nwaitnew game type menu OPEN 4\n' "$FL" > "$OUT/steps_open.txt"; drive open
        grep -q "menu OPEN'*: ok" "$OUT/drive_open.log" && return 0
        say "menu not open (try $k), game state $(cd "$T" && python3 -c 'import swdump; print(swdump.game_state())' 2>&1 | tail -1)"; sleep 6
    done; say "FAIL: the menu never opened"; bash "$T/grab.sh" "$OUT/fail.png"; power_off first; exit 3
}
main() {
boot first
[ "${QUICK:-0}" = 1 ] || { open_menu; printf 'mark\nwaitnew no button for 45 s 60\n' > "$OUT/steps_idle.txt"; drive idle; sleep 3; }
open_menu
{ echo "shot $OUT/root_0.png"
  for i in 1 2 3 4 5 6 7; do printf 'hold %s 0.15\nshot %s\n' "$RF" "$OUT/root_$i.png"; done
  for i in 1 2 3 4 5; do printf 'hold %s 0.15\n' "$LF"; done
  cat <<STEPS
mark
hold $FL 0.3
waitnew both flippers: MY FOLDER 5
shot $OUT/folder_1.png
mark
hold $RF 0.15
waitnew BRAVO 5
shot $OUT/folder_2.png
mark
hold $RF 0.15
waitnew BACK 5
shot $OUT/folder_0.png
mark
hold $FL 0.3
waitnew both flippers: 5
shot $OUT/back.png
mark
hold $FL 0.3
waitnew both flippers: MY FOLDER 5
mark
hold $RF 0.15
waitnew BRAVO 5
shot $OUT/pick.png
mark
press dswitch_start
waitnew practice: "BRAVO" picked 20
sleep 26
shot $OUT/game.png
press switch_bumper_left
sleep 4
shot $OUT/game2.png
STEPS
} > "$OUT/steps_a.txt"
drive a
power_off first
grep -h "practice\|game type\|BRAVO" "$OUT/jjpmodes_first.log" | cut -c1-200 | tail -n 45
say "PROOF DONE"; bash "$T/jjplock.sh" release PAD-2372
}
main; exit
