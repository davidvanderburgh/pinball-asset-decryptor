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
    (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$OUT/steps_$1.txt") > "$OUT/drive_$1.log" 2>&1; local rc=$?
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
grab() { JJP_DISPLAY=${JJP_NESTED:-:1} bash "$T/grab.sh" "$OUT/$1.png" > /dev/null 2>&1 || say "no picture: $1"; }
tap() {     # tap <switches> <regex the menu's next log line must match>: a press the game's stalled frame lost is pressed again
    local k n0; for k in 1 2 3; do
        n0=$(wc -l < "$LOG"); printf 'hold %s 0.3\nsleep 0.4\n' "$1" > "$OUT/steps_tap.txt"
        (cd "$T" && python3 jjpdrive.py "$OUT/steps_tap.txt") > "$OUT/drive_tap.log" 2>&1
        new=$(tail -n +$((n0 + 1)) "$LOG" | grep "game type menu")
        [ -n "$new" ] || { say "     no answer (press $k)"; continue; }
        if echo "$new" | tail -1 | grep -q "$2"; then say "ok   ${new##*menu: }"; else say "FAIL wanted $2, got $new"; fi
        return
    done; say "FAIL no answer in 3 presses: $2"
}
main() {
boot first
[ "${QUICK:-0}" = 1 ] || { open_menu; printf 'mark\nwaitnew no button for 45 s 60\n' > "$OUT/steps_idle.txt"; drive idle; sleep 3; }
open_menu
grab root_0
tap "$RF" "game type menu: LAST SHALL BE FIRST"; grab root_1
tap "$RF" "game type menu: MY FOLDER >"; grab root_2
tap "$FL" "both flippers: MY FOLDER, on PRACTICE: ALPHA"; grab folder_1
tap "$RF" "game type menu: PRACTICE: BRAVO"; grab folder_2
tap "$RF" "game type menu: .*BACK"; grab folder_0
tap "$FL" "both flippers: GAME TYPE, on MY FOLDER"; grab back
tap "$RF" "game type menu: PRACTICE: JAM SESSION"
tap "$RF" "game type menu: PRACTICE: PAD MULTIBALL"
tap "$RF" "game type menu: PRACTICE: ORBIT RUSH"
tap "$RF" "game type menu: PRACTICE: DOUBLE TALKIN JIVE"; grab root_6      # the game's own modes, a line each
for w in "ORBIT RUSH" "PAD MULTIBALL" "JAM SESSION"; do tap "$LF" "game type menu: PRACTICE: $w"; done
tap "$LF" "game type menu: MY FOLDER >"
tap "$FL" "both flippers: MY FOLDER, on PRACTICE: ALPHA"
tap "$RF" "game type menu: PRACTICE: BRAVO"; grab pick
printf 'press dswitch_start\nsleep 26\nshot %s\npress switch_bumper_left\nsleep 4\nshot %s\n' "$OUT/game.png" "$OUT/game2.png" > "$OUT/steps_play.txt"
drive play
grep -q 'practice: "BRAVO" picked' "$LOG" && say "ok   Start plays BRAVO" || say "FAIL Start: BRAVO not picked"
power_off first
grep -h "practice\|game type\|BRAVO" "$OUT/jjpmodes_first.log" | cut -c1-200 | tail -n 45
say "PROOF DONE"; bash "$T/jjplock.sh" release PAD-2372
}
main; exit
