#!/bin/bash
# PAD-2369 proof: light shows, the gauge, the panel's number and online counts from blocks, in a real game.
# As root in Ubuntu, hidden and muted:  TITLE=Wonka|GunsNRoses|Godfather bash run.sh  (rc 0 = every wait met)
# The title's own key has to be attached.  Leaves the log, the lamps (leds.pickle) and two shots in /var/tmp/pad2369/<title>.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); EMU=$(cd "$HERE/../.." && pwd)
TITLE=${TITLE:-Wonka}
case $TITLE in Wonka) V=v03.03 ;; GunsNRoses) V=v03.03 ;; Godfather) V=v02.03 ;; *) echo "no such title"; exit 2 ;; esac
export PAD_HIDDEN=1 PAD_AUDIO=0 PAD_LABEL=PAD-2369
export JJP_ISO=${JJP_ISO:-"/mnt/e/D-drive backup 2026-12-23/Pinball/images/JJP/$TITLE-$V.iso"}
W=/var/tmp/pad2369/$TITLE; rm -rf "$W/modes" "$W/stop"; mkdir -p "$W"
export JJP_MODS_SO=$W/jjpmodes.so JJP_MODS_DIR=$W/modes JJP_MODS_TRACE_LAMPS=1
bash "$EMU/jjplock.sh" take PAD-2369 "PAD-2369 light shows on $TITLE" || exit 75
python3 "$HERE/mkmode.py" "$TITLE" "$W/modes" && mv "$W/modes/steps.txt" "$W/steps.txt" || exit 2
printf 'game = %s\ningame_state = 5\n' "$TITLE" > "$W/modes/title.cfg"
[ "$TITLE" = Wonka ] && cp "$HERE/../pad2042/modes/title.cfg" "$W/modes/"
if [ ! -f "$JJP_MODS_SO" ] || [ "$EMU/jjpmodes.c" -nt "$JJP_MODS_SO" ] || [ "$EMU/blkshow.h" -nt "$JJP_MODS_SO" ]; then
    bash "$EMU/mount.sh" "$JJP_ISO" >"$W/mount.log" 2>&1 && bash "$EMU/jail.sh" >>"$W/mount.log" 2>&1 && bash "$EMU/buildmods.sh" >"$W/build.log" 2>&1 \
        || { tail -5 "$W/mount.log" "$W/build.log"; exit 2; }
fi
python3 "$EMU/mkjjpmodes.py" code --modes "$W/modes" --all || exit 2
bash "$EMU/watch.sh" >"$W/watch.log" 2>&1 || { tail -5 "$W/watch.log"; exit 3; }
export JJP_DISPLAY=${JJP_NESTED:-:1}
python3 "$HERE/leds.py" "$W/leds.pickle" "$W/stop" >"$W/leds.log" 2>&1 & S=$!
python3 "$EMU/jjpdrive.py" "$W/steps.txt" >"$W/drive.log" 2>&1; rc=$?
touch "$W/stop"; wait $S; cat "$W/leds.log"
cp -f /var/tmp/jjp_run/jjpe/temp/jjpmodes.log "$W/jjpmodes.log" 2>/dev/null
cp -f /var/tmp/jjp_devices.json "$W/devices.json" 2>/dev/null
grep -m2 "H0007\|KEY NOT" /var/tmp/jjp_game.log
bash "$EMU/killgame.sh" >/dev/null 2>&1
bash "$EMU/jjplock.sh" release PAD-2369 >/dev/null 2>&1
tail -n 6 "$W/drive.log"; echo "RUN-DONE rc=$rc"
exit $rc
