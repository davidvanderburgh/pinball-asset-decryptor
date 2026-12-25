#!/bin/bash
# PAD-2492 on a JJP title, hidden and muted: a mode's sounds of music mode 2, the clip after its end, another mode that cuts it,
# the clip after a drain, a tilt and the game over.  Run as root in Ubuntu:
#   bash proof_pad2492_jjp.sh <modes dir> <out dir> [/mnt/.../JJP/<Title>.iso]
# The modes dir is proof_pad2492_jjp_stage.py's.  H0007 = this PC's key is another title's.
set -u
MODES=$1; OUT=$2; ISO=${3:-/mnt/e/D-drive backup 2026-12-23/Pinball/images/JJP/GunsNRoses-v03.03.iso}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take PAD-2492 "mode sounds and end clips on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
export PAD_LABEL=PAD-2492 PAD_HIDDEN=1 JJP_ISO=$ISO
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
drive() {    # drive <name>: the steps on stdin
    cat > "$OUT/steps_$1.txt"
    (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$OUT/steps_$1.txt") > "$OUT/drive_$1.log" 2>&1; local rc=$?
    say "== $1: rc=$rc"; grep -i "fail\|timed out\|\.png" "$OUT/drive_$1.log" | head -5
    grep -aE "SOUNDS|CUTTER|DRAINER|clip at its end" "$LOG" | tail -n +$((SEEN + 1)) | grep -avE "score|points" | cut -c1-150 | sed 's/^/    /'
    SEEN=$(grep -acE "SOUNDS|CUTTER|DRAINER|clip at its end" "$LOG")
}
SEEN=0
A=$(sed -n 's/^start = //p' "$MODES/1_sounds.mode"); SH=$(sed -n 's/^shots = //p' "$MODES/1_sounds.mode")
C=$(sed -n 's/^start = //p' "$MODES/2_cut.mode"); D=$(sed -n 's/^start = //p' "$MODES/3_drain.mode")
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
boot game
PID=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")')
GAME="autodrain 0
press dswitch_coin_1
sleep 1
press dswitch_coin_1
sleep 1
press dswitch_start
wait game state \d+ -> 5 90
sleep 3
plunge
sleep 6"
drive start <<< "$GAME"
END='the clip at its end is over'
drive first_mode <<< "press $A
sleep 3
press $SH
mark
waitnew the clip at its end plays 40
sleep 2
shot $OUT/end.png
waitnew $END 40
sleep 1
shot $OUT/end_gone.png"
python3 "$(dirname "$0")/proof_pad2131_jjp_setrow.py" "$PID" 1 musicmode 2>&1 | tail -n 1
drive second_mode_and_cut <<< "plunge
sleep 6
mark
press $A
sleep 3
press $SH
waitnew the clip at its end plays 40
sleep 2
mark
press $C
waitnew $END 5
sleep 1
shot $OUT/cut.png
sleep 9"
KEEP=$(for k in 1 2 3 4 5 6; do echo "press $SH"; echo "sleep 6"; done)    # the ball saver runs out
drive drain <<< "plunge
sleep 6
$KEEP
press $D
sleep 3
mark
drain
waitnew the clip at its end plays 60
sleep 2
shot $OUT/drained.png
waitnew $END 40
sleep 12
plunge
sleep 5"
TILT="press dswitch_plumb_tilt
sleep 2
press dswitch_plumb_tilt
sleep 2
press dswitch_plumb_tilt
sleep 1"
drive tilt <<< "plunge
sleep 6
press $D
sleep 3
mark
$TILT
drain
waitnew the clip at its end plays 40
sleep 2
shot $OUT/tilted.png
waitnew $END 40
sleep 12
plunge
sleep 5"
drive game_over <<< "press $D
sleep 3
mark
$TILT
drain
waitnew $END 60
sleep 15
shot $OUT/after_game.png"
cp -f "$LOG" "$OUT/jjpmodes.log"; bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
bash "$T/jjplock.sh" release PAD-2492 > /dev/null 2>&1
say RUN-DONE
