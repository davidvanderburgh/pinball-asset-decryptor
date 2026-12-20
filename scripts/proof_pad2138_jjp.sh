#!/bin/bash
# PAD-2138: prove colour-blind inserts and spoken scores on a JJP title, hidden and muted.  Run as root in Ubuntu:
#   bash proof_pad2138_jjp.sh <modes dir> <out dir> [/mnt/d/Pinball/images/JJP/<Title>.iso]
# The modes dir has only title.cfg (colour_blind = red_green, spoken_scores = on) and speak/ (the 34 words).  One
# boot, the Spoken Scores row On: the left flipper button held in attract, a 2-player game with every ball drained
# (each ball end says its player's score), the button held again after the game.  H0007 = this PC's key is another
# title's.
set -u
MODES=$1; OUT=$2; ISO=${3:-/mnt/d/Pinball/images/JJP/GunsNRoses-v03.03.iso}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take PAD-2138 "accessibility on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
export PAD_LABEL=PAD-2138 PAD_HIDDEN=1 JJP_ISO=$ISO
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
adj=$(ls -d "$JAIL"/jjpe/gen1/*/vf/adj 2>/dev/null | head -1)
[ -n "$adj" ] && python3 -c 'import struct,sys; open(sys.argv[1],"wb").write(struct.pack("<q",1))' "$adj/pad_spoken"
say "row spoken = 1 ($adj)"
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1
hostname Eagle
pid=
for _ in $(seq 1 120); do pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2; done
if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null; then
    say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; exit 2
fi
say "booted, game pid $pid"
LF=dswitch_l_flipper_lo,dswitch_l_flipper_hi
case "$ISO" in *GunsNRoses*) LF=dswitch_l_flipper_lo ;; esac   # GNR has no _hi switches
{
    printf 'wait game state 2 -> 4 300\nsleep 20\nmark\nhold %s 2.6\nwaitnew held in attract 10\nsleep 3\n' "$LF"
    printf 'mark\npress dswitch_start\nsleep 3\npress dswitch_start\nsleep 3\n'
    for b in 1 2 3 4 5 6; do
        printf 'sleep 22\npress switch_bumper_left\nsleep 1\npress switch_bumper_left\nsleep 1\nmark\npress switch_outlane_left\nsleep 0.3\ndrain\nwaitnew the ball ended 60\nsleep 12\n'
    done
    printf 'sleep 20\nmark\nhold %s 2.6\nwaitnew held in attract 20\nsleep 15\n' "$LF"
} > "$OUT/steps.txt"
(cd "$T" && python3 jjpdrive.py "$OUT/steps.txt") > "$OUT/drive.log" 2>&1; say "drive: rc=$?"; grep -i "fail\|timed out" "$OUT/drive.log" | head -5
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; sleep 3; cp -f "$LOG" "$OUT/jjpmodes.log" 2>/dev/null
grep -a "colour-blind\|spoken scores\|render_all\|ball end hook" "$OUT/jjpmodes.log" | sort | uniq -c | sort -rn | head -40
say "PROOF DONE"
