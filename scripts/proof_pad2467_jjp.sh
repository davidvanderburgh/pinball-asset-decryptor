#!/bin/bash
# proof_pad2467_jjp.sh <voices dir> <out dir> <iso> [port] - four players' names shown and spoken at each turn on a Jersey
# Jack title, hidden and muted. As root in Ubuntu, on the first JJP rig. H0007 = this PC's key is another title's.
set -u
V=$1; OUT=$2; ISO=$3; PORT=${4:-8908}
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/jjp_emu; WHO=PAD-2467; TITLE=$(basename "$ISO" .iso | sed "s/-v.*//")
bash "$T/jjplock.sh" take "$WHO" "names on $TITLE" || exit 75
rm -rf "$OUT"; mkdir -p "$OUT/modes"; exec > >(tee "$OUT/run.txt") 2>&1
export PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE PAD_SLOT
. "$T/padpath.sh"
say() { echo "$(date +%H:%M:%S) $*"; }
SRV=; KEEP=
trap 'bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; kill $SRV $KEEP; bash "$T/jjplock.sh" release "$WHO"' EXIT
( while sleep 60; do bash "$T/jjplock.sh" use "$WHO" "names on $TITLE" > /dev/null 2>&1; done ) & KEEP=$!
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log
printf 'game = %s\n' "$TITLE" > "$OUT/modes/title.cfg"
printf 'feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n' "$PORT" "$TITLE" > "$OUT/modes/scorefeed.cfg"
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$OUT/modes"
python3 "$W/scripts/proof_pad2467_server.py" "$PORT" "$V" "$OUT" Ann Bob Zoë Max > "$OUT/server.out" 2>&1 & SRV=$!
for _ in $(seq 240); do bash "$T/jjplock.sh" title "$WHO" "$TITLE" > /dev/null 2>&1 && break; sleep 10; done    # its key is one run's at a time
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
say "booting $TITLE"
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1
hostname Eagle; pid=
for _ in $(seq 120); do pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2; done
if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log; then say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; exit 2; fi
say "booted"
{   printf 'wait game state 2 -> 4 300\nsleep 20\nmark\n'
    for i in 1 2 3 4; do printf 'press dswitch_start\nsleep 2.5\n'; [ $i = 1 ] && printf 'shot %s\nsleep 0.4\nshot %s\n' "$OUT/turn1a.png" "$OUT/turn1b.png"; done
    for b in 2 3 4 5 6; do
        printf 'sleep 22\npress switch_bumper_left\nsleep 1\npress switch_bumper_left\nsleep 1\nmark\npress switch_outlane_left\nsleep 0.3\ndrain\nsleep 1\ndrain\n'    # past its ball save; twice, as the game can have two balls out
        printf "waitnew names: player [1-4]'s turn 60\n"
        for k in a b c; do printf 'sleep 0.5\nshot %s\n' "$OUT/turn$b$k.png"; done
    done; printf 'sleep 5\n'
} > "$OUT/steps.txt"
(cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$OUT/steps.txt") > "$OUT/drive.log" 2>&1; say "drive: rc=$?"
cp -f "$LOG" "$OUT/jjpmodes.log"; grep -a "names:" "$OUT/jjpmodes.log" | cut -c1-150
say "PROOF DONE"
