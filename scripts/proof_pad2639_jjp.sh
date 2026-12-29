#!/bin/bash
# proof_pad2639_jjp.sh <staged dir> <out dir>
#
# PAD-2639 on Guns N' Roses, hidden and muted (as root in Ubuntu, the title's key attached): a light show for each song
# added to the song-select music (proof_pad2639_stage.py gnr). Balls in Music Mode 1, then the row set to 2 and more balls.
set -u
IN=$1; OUT=$2; ISO=${JJP_ISO:-/mnt/e/D-drive backup 2026-12-23/Pinball/images/JJP/GunsNRoses-v03.03.iso}
D=$(cd "$(dirname "$0")" && pwd); T=$(cd "$D/../tools/jjp_emu" && pwd); WHO=PAD-2639; WHAT="added-song light shows on Guns N' Roses"
bash "$T/jjplock.sh" take $WHO "$WHAT" || exit 75
mkdir -p "$OUT"; exec > "$OUT/run.txt" 2>&1
export PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO; unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log
( while sleep 60; do bash "$T/jjplock.sh" use $WHO "$WHAT" > /dev/null 2>&1; done ) & KEEP=$!
finish() {
    cp -f "$LOG" "$OUT/runtime.log" 2>/dev/null; rm -f "$JAIL"/jjpe/gen1/*/vf/adj/pad_musicmode
    cp -p "$OUT"/adj/* "$ADJ/" 2>/dev/null                       # the machine's own settings back
    kill $KEEP 2>/dev/null; bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
    bash "$T/jjplock.sh" release $WHO > /dev/null 2>&1
}
ADJ=/nonexistent
trap finish EXIT
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -rf /var/tmp/PAD-2639_jjp; mkdir -p /var/tmp/PAD-2639_jjp; cp -r "$IN/modes" /var/tmp/PAD-2639_jjp/modes
export JJP_MODS_SO=/var/tmp/PAD-2639_jjp/jjpmodes.so JJP_MODS_DIR=/var/tmp/PAD-2639_jjp/modes
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$JJP_MODS_SO" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -5 "$OUT/build.log"; exit 5; }
rm -f "$JAIL"/jjpe/gen1/*/vf/adj/pad_musicmode "$LOG"
ADJ=$(ls -d "$JAIL"/jjpe/gen1/*/vf/adj 2>/dev/null | head -1); mkdir -p "$OUT/adj"
adj() { [ -f "$OUT/adj/$1" ] || cp -p "$ADJ/$1" "$OUT/adj/$1"; python3 -c 'import struct,sys; open(sys.argv[1],"wb").write(struct.pack("<q",int(sys.argv[2])))' "$ADJ/$1" "$2"; }
adj ballspergame 5; adj ballsavetime 0
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1; hostname Eagle
PID=; for _ in $(seq 120); do PID=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$PID" ] && break; sleep 2; done
if [ -z "$PID" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log; then say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; tail -3 "$OUT/watch.log"; exit 2; fi
say "game pid $PID"
drive() { local f; f=$(mktemp /var/tmp/PAD-2639_jjp/steps.XXXX); cat > "$f"; (cd "$T" && python3 jjpdrive.py "$f") >> "$OUT/drive.log" 2>&1 || say "a step failed: $(tail -1 "$OUT/drive.log")"; }
printf 'wait game state 2 -> 4 300\nsleep 25\n' | drive
START='press dswitch_coin_1\nsleep 1\npress dswitch_coin_1\nsleep 1\nmark\npress dswitch_start\nwaitnew game state \\d+ -> 5 90\nsleep 14\n'
BALL='plunge\nsleep 1.5\npress switch_bumper_left\nsleep 0.6\npress switch_bumper_left\nsleep 0.6\npress switch_target_jam\nsleep 5\nmark\ndrain\nwaitnew game state \\d+ -> 5 60\nsleep 14\n'
say "Music Mode 1"; printf "$START$BALL$BALL" | drive
say "Music Mode 2"; python3 "$D/proof_pad2131_jjp_setrow.py" "$PID" 1 musicmode 2>&1 | tail -n 1
printf "$BALL$BALL" | drive
grep -aE "light show|sounds: .* -> |game state" "$LOG" > "$OUT/lines.txt"
say PROOF-DONE
