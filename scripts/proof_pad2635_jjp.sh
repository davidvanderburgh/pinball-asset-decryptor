#!/bin/bash
# PAD-2635: prove Lamp colors on a JJP title, hidden and muted.  Run as root in Ubuntu:
#   bash proof_pad2635_jjp.sh <out dir> [<Title>.iso]
# Two boots with one title.cfg (lamp_colours and colour_blind).  First with the Color Blind row Off: attract and a game
# show the game's colours as the map does, and Jam Session's lamps keep the mode's own ff2000.  Then with the row on
# Red-Green: the preset shows and the map waits.  Waits up to 40 minutes for the rig.
set -u
OUT=$1; ISO=${2:-/mnt/e/D-drive backup 2026-12-23/Pinball/images/JJP/GunsNRoses-v03.03.iso}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
say() { echo "[$(date +%T)] $*"; }
for i in $(seq 1 160); do
    bash "$T/jjplock.sh" take PAD-2635 "lamp colors on $(basename "$ISO" .iso)" > "$OUT/lock.txt" 2>&1 && break
    [ "$i" = 160 ] && { say "RIG BUSY"; tail -n 2 "$OUT/lock.txt"; exit 75; }
    sleep 15
done
say "rig taken"
export PAD_LABEL=PAD-2635 PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())')
LOG=$JAIL/jjpe/temp/jjpmodes.log
MODES=$OUT/modes; rm -rf "$MODES"; mkdir -p "$MODES"
cp "$T/modes/examples/$(basename "$ISO" .iso)/1_jam_session.mode" "$MODES/"
printf 'lamp_colours = red 00b4a0, orange 40ff90, yellow ff5aa0, green 8000ff, blue ffd000, white ffb060\ncolour_blind = red_green\n' > "$MODES/title.cfg"
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -f "$OUT/jjpmodes.so"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$MODES"
stop() { bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; }
trap 'stop; bash "$T/jjplock.sh" release PAD-2635 > /dev/null 2>&1' EXIT
for row in 0 1; do
    stop
    adj=$(ls -d "$JAIL"/jjpe/gen1/*/vf/adj 2>/dev/null | head -1)
    [ -n "$adj" ] && python3 -c 'import struct,sys; open(sys.argv[1],"wb").write(struct.pack("<q",int(sys.argv[2])))' "$adj/pad_colorblind" $row
    say "Color Blind row = $row ($adj)"
    unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch_$row.log" 2>&1
    hostname Eagle
    pid=
    for _ in $(seq 1 120); do pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 1; done
    if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null; then
        say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; exit 2
    fi
    say "booted, game pid $pid"
    {
        printf 'wait game state 2 -> 4 300\nsleep 8\n'
        [ $row = 0 ] && printf 'press dswitch_start\nsleep 6\npress dswitch_launch\nsleep 8\npress switch_bumper_left\nsleep 1\npress switch_target_jam\nsleep 8\n'
    } > "$OUT/steps_$row.txt"
    (cd "$T" && python3 jjpdrive.py "$OUT/steps_$row.txt") > "$OUT/drive_$row.log" 2>&1; say "drive: rc=$?"
    cp -f "$LOG" "$OUT/jjpmodes_$row.log" 2>/dev/null
    grep -a "lamp colours\|colour-blind\|Jam Session" "$OUT/jjpmodes_$row.log" | cut -c1-200 | head -40
done
say "PROOF DONE"
