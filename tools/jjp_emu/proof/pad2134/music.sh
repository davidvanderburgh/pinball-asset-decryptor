#!/bin/bash
# PAD-2134: prove the music modes on a JJP title, hidden and muted.
#   wsl -u root -e bash music.sh [/mnt/d/Pinball/images/JJP/<Title>.iso] [modes dir] [out dir]
# Takes the JJP rig lock FIRST (exit 75 when another ticket has it), mounts the title, builds the runtime
# against the title's own glibc, writes a music-modes card (mkcard.py) into the mode folder, boots it, runs steps.txt
# (coins, Start, a ball) and keeps the runtime's log. H0007 in the game's log = this PC's key is another title's.
T=$(cd "$(dirname "$0")/../.." && pwd); D=$(cd "$(dirname "$0")" && pwd)
bash "$T/jjplock.sh" take PAD-2134 "music modes on $(basename "${1:-Godfather}" .iso)" || exit 75
ISO=${1:-/mnt/d/Pinball/images/JJP/Godfather-v02.03.iso}; MODES=${2:-/mnt/c/Users/david/Documents/development/pad-triage/work/artifacts/PAD-2134/jjp_snd/modes}
OUT=${3:-/var/tmp/pad2134}; mkdir -p "$OUT"; NAME=$(basename "$ISO" .iso)
export PAD_LABEL=PAD-2134 PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { echo "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -rf "$MODES"; python3 "$D/mkcard.py" "$JJP_ROOT" "${NAME%%-*}" "$MODES" || exit 4
rm -f "$OUT/jjpmodes.so"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
grep -v "warning\|note\|^ \|^$\|In function" "$OUT/build.log" | tail -n 3
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { echo "BUILD FAILED"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$MODES"
echo "== $NAME: boot"
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1
echo "watch rc=$?"; tail -n 3 "$OUT/watch.log"
hostname Eagle
PID=
for i in $(seq 1 120); do
    PID=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$PID" ] && break; sleep 2
done
LOG="$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())')/jjpe/temp/jjpmodes.log"
if [ -z "$PID" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null; then
    echo "== $NAME: NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; tail -n 4 /var/tmp/jjp_game.log
    bash "$T/killgame.sh" >/dev/null 2>&1; hostname Eagle; exit 2
fi
echo "== $NAME: game pid $PID"
(cd "$T" && python3 jjpdrive.py "$D/steps.txt") > "$OUT/drive.log" 2>&1; RC=$?
echo "drive rc=$RC"; tail -n 4 "$OUT/drive.log"
cp -f "$LOG" "$OUT/jjpmodes.log" 2>/dev/null || echo "no runtime log at $LOG"
[ "$RC" = 0 ] || tail -n 25 "$OUT/jjpmodes.log"
grep -E "sounds:|pad_musicmode|pad_mloud" "$OUT/jjpmodes.log" | head -n 60
bash "$T/killgame.sh" 2>&1 | tail -n 1
hostname Eagle
echo RUN-DONE
