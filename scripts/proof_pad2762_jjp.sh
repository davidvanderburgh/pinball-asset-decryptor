#!/bin/bash
# PAD-2762 on Guns N' Roses, hidden and muted: the mode the layout editor's Play shows, in the game.  As root in Ubuntu:
#   bash proof_pad2762_jjp.sh <out dir> <modes folder (tools/jjp_emu/proof/pad2762/mkmodes.py)>
# Starts ENCORE, makes its shot every 2 s as Play does and films it: film.mkv, its start in film.t0 (epoch), jjpmodes.log.
set -u
OUT=$1; MODES=$2; ISO=${JJP_ISO:-/mnt/e/D-drive backup 2026-12-23/Pinball/images/JJP/GunsNRoses-v03.03.iso}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd); WHO=PAD-2762; SAY="a mode's screen beside the layout editor"
bash "$T/jjplock.sh" take $WHO "$SAY" || exit 75
mkdir -p "$OUT"; rm -rf "$OUT/modes"; cp -r "$MODES" "$OUT/modes"; exec > >(tee "$OUT/run.txt") 2>&1
export PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO; unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log; FILM=
( while sleep 60; do bash "$T/jjplock.sh" use $WHO "$SAY" > /dev/null 2>&1; done ) & KEEP=$!
trap 'kill $KEEP $FILM 2>/dev/null; bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; bash "$T/jjplock.sh" release $WHO' EXIT
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$OUT/modes"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$JJP_MODS_SO" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
say "booting"
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1; hostname Eagle
for _ in $(seq 60); do [ -n "$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")')" ] && break; sleep 2; done
grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log && { say "NO GAME"; exit 2; }
drive() { cat > "$OUT/steps"; (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$OUT/steps") >> "$OUT/drive.log" 2>&1; }
printf 'wait game state 2 -> 4 240\nsleep 20\npress dswitch_coin_1\nsleep 1\npress dswitch_coin_1\nsleep 1\nmark\npress dswitch_start\nwaitnew game state \\d+ -> 5 60\nsleep 14\nplunge\nsleep 2\n' | drive || { say "NO GAME START"; tail -n 5 "$OUT/drive.log"; exit 4; }
say "in a game"
date +%s.%N > "$OUT/film.t0"
ffmpeg -y -loglevel error -f x11grab -framerate 20 -i "${JJP_NESTED:-:1}" -c:v libx264 -preset ultrafast -crf 18 "$OUT/film.mkv" < /dev/null 2> "$OUT/film.log" & FILM=$!
S='press switch_orbit_right_hi\nsleep 1.68\n'      # a press is held 0.3 s
printf "sleep 1.5\npress switch_target_jam\nsleep 1.7\n$S$S$S$S${S}sleep 7\n" | drive
kill -INT $FILM; wait $FILM 2>/dev/null; FILM=
cp -f "$LOG" "$OUT/jjpmodes.log"; grep -a "ENCORE" "$LOG" | tail -n 14 | cut -c1-170
say "RUN-DONE"
