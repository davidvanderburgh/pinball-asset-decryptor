#!/bin/bash
# Keyless boot of GnR.free with the GOT-filler shim (padkeyfree.so) preloaded via
# the jail's /etc/ld.so.preload, and the Sentinel daemons stopped.
export HOME=/home/david PAD_LABEL=PAD-1932 PAD_SLOT=0 PAD_HIDDEN=1 JJP_DISPLAY=:1
R=/mnt/c/Users/david/Documents/development/pinball-asset-decryptor/tools/jjp_emu
JAIL=/var/tmp/jjp_run
GAMEP="$JAIL/jjpe/gen1/GunsNRoses/game"

echo "== stop keyed GnR =="; bash "$R/killgame.sh"; sleep 2
echo "== install GnR.free + padkeyfree.so =="
cp -f /var/tmp/GnR.free "$GAMEP" && chmod 755 "$GAMEP" && echo "GnR.free installed"
cp -f /var/tmp/padkeyfree.so "$JAIL/lib/padkeyfree.so" && echo "shim installed"
printf '/lib/padkeyfree.so\n/lib/pad_nosync.so\n' > "$JAIL/etc/ld.so.preload"
echo "ld.so.preload:"; cat "$JAIL/etc/ld.so.preload"
rm -f "$JAIL/jjpe/temp/padkeyfree.log" "$JAIL/tmp/padkeyfree.log"

echo "== STOP Sentinel daemons =="
pkill -9 -x hasplmd_x86_64 2>/dev/null; pkill -9 -x aksusbd_x86_64 2>/dev/null; sleep 1
echo "hasplmd=$(pgrep -c -x hasplmd_x86_64) aksusbd=$(pgrep -c -x aksusbd_x86_64)"
curl -s --max-time 2 http://127.0.0.1:1947/_int_/tab_dev.html >/dev/null 2>&1 && echo "1947 UP" || echo "1947 DOWN (no key)"

echo "== ensure display =="; bash "$R/display.sh" >/dev/null 2>&1
echo "== BOOT key-free =="; bash "$R/run_game.sh" --detach; echo "run_game rc=$?"
sleep 12
echo "== padkeyfree log =="; cat "$JAIL/jjpe/temp/padkeyfree.log" 2>/dev/null || cat "$JAIL/tmp/padkeyfree.log" 2>/dev/null || echo "(no shim log)"
echo "== status =="; bash "$R/status.sh" | grep -E "game_procs|game_uptime|hasplmd|dongle|frames_in|led_writes|game="
echo "== game log tail =="; tail -n 15 /var/tmp/jjp_game.log
