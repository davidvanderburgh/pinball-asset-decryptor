#!/bin/bash
# PAD-2745: Practice mode, and then a handicap on the ball save with co-op, on a JJP title with no custom mode at all, hidden and
# muted.  Run as root in Ubuntu:
#   bash proof_pad2745_jjp.sh <folder of modes folders> <out dir> <Title>.iso [boot ...]
# <folder>/practice and <folder>/ball_save: what a Write packs (core/staged_modes.pack_folder) with those options
# ticked: a title.cfg and no .mode file.  H0007 = this PC's key is another title's.
set -u
CASES=$1; OUT=$2; ISO=$3; shift 3
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take PAD-2745 "practice with no custom mode on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
export PAD_LABEL=PAD-2745 PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())')
LOG=$JAIL/jjpe/temp/jjpmodes.log
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -f "$OUT/jjpmodes.so"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so"
off() { bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; }
trap 'off; bash "$T/jjplock.sh" release PAD-2745' EXIT
off
boot() {     # boot <case>
    export JJP_MODS_DIR="$CASES/$1"
    say "$1: its folder holds: $(ls "$JJP_MODS_DIR" | tr '\n' ' ')"
    unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch_$1.log" 2>&1
    hostname Eagle
    local pid=
    for _ in $(seq 1 120); do
        pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2
    done
    if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null; then
        say "NO GAME ($1)"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; tail -n 4 /var/tmp/jjp_game.log; exit 2
    fi
    say "booted ($1), game pid $pid"
    printf 'wait game state 2 -> 4 300\nsleep 20\n' > "$OUT/steps_boot.txt"
    (cd "$T" && python3 jjpdrive.py "$OUT/steps_boot.txt") > "$OUT/drive_boot_$1.log" 2>&1 || say "attract not seen ($1)"
    grep "practice\|co-op\|watching" "$LOG" | sed 's/^/    /'
}
FL=dswitch_l_flipper_lo,dswitch_l_flipper_hi,dswitch_r_flipper_lo,dswitch_r_flipper_hi
RF=dswitch_r_flipper_lo,dswitch_r_flipper_hi
case "$ISO" in *GunsNRoses*) FL=dswitch_l_flipper_lo,dswitch_r_flipper_lo; RF=dswitch_r_flipper_lo ;; esac   # GNR has no _hi switches
drive() {    # drive <name>: the steps file steps_<name>.txt
    (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$OUT/steps_$1.txt") > "$OUT/drive_$1.log" 2>&1; local rc=$?
    say "drive $1: rc=$rc"; grep -i "fail\|timed out" "$OUT/drive_$1.log" | head -3; return $rc
}
practice() {
    boot practice
    grep -q "practice: armed - 0 of ours, [1-9]" "$LOG" && say "ok   armed with the game's own modes only" || say "FAIL not armed"
    for k in 1 2 3 4 5; do
        printf 'mark\nhold %s 1.6\nwaitnew game type menu OPEN 4\n' "$FL" > "$OUT/steps_open.txt"
        drive open && break; sleep 5
    done
    cat > "$OUT/steps_play.txt" <<STEPS
sleep 1
shot $OUT/menu_open.png
mark
hold $RF 0.3
waitnew game type menu: PRACTICE: 5
sleep 1
shot $OUT/menu_pick.png
mark
press dswitch_start
waitnew practice: .* picked 20
sleep 26
press switch_bumper_left
sleep 5
shot $OUT/playing.png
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
    drive play
    cp -f "$LOG" "$OUT/jjpmodes_practice.log"
    grep "practice\|game type\|game mode\|game state" "$LOG" | cut -c1-200 | tail -n 30
}
ball_save() {
    boot ball_save
    cat > "$OUT/steps_save.txt" <<STEPS
mark
press dswitch_start
waitnew game state \d+ -> 5 40
sleep 14
plunge
sleep 1
press switch_bumper_left
waitnew ball save: player 1 20
STEPS
    drive save
    cp -f "$LOG" "$OUT/jjpmodes_ball_save.log"
    grep "ball save: player" "$LOG" > /dev/null && say "ok   the handicap changed the game's own ball save" || say "FAIL no ball save change"
    grep "ball save\|co-op\|handicap\|start rules\|game state" "$LOG" | cut -c1-200 | tail -n 16
}
for c in "${@:-practice ball_save}"; do for d in $c; do $d; off; sleep 3; done; done
say "PROOF DONE"
