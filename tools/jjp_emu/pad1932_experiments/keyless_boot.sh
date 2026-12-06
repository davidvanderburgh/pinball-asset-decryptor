#!/bin/bash
# Prove GnR.free runs with NO key: stop the Sentinel daemons entirely, install
# the key-free binary into the jail overlay, and boot it.
export HOME=/home/david PAD_LABEL=PAD-1932 PAD_SLOT=0 PAD_HIDDEN=1 JJP_DISPLAY=:1
R=/mnt/c/Users/david/Documents/development/pinball-asset-decryptor/tools/jjp_emu
JAIL=/var/tmp/jjp_run
GAMEP="$JAIL/jjpe/gen1/GunsNRoses/game"

echo "== stop the current (keyed) GnR =="
bash "$R/killgame.sh"; sleep 2

echo "== install GnR.free into the jail overlay (image untouched) =="
cp -f /var/tmp/GnR.free "$GAMEP" && chmod 755 "$GAMEP" && echo "installed"
ls -l "$GAMEP"
# confirm the jail game is now the key-free one (entry 0x5f73e0, not 0x23e3ad0)
echo -n "jail game entry: "; readelf -h "$GAMEP" 2>/dev/null | awk '/Entry point/{print $NF}'

echo "== STOP Sentinel daemons - no licence service at all =="
pkill -9 -x hasplmd_x86_64 2>/dev/null; pkill -9 -x aksusbd_x86_64 2>/dev/null; sleep 1
echo "hasplmd=$(pgrep -c -x hasplmd_x86_64) aksusbd=$(pgrep -c -x aksusbd_x86_64)"
if curl -s --max-time 2 http://127.0.0.1:1947/_int_/tab_dev.html >/dev/null 2>&1; then
    echo "1947 UP (unexpected)"
else
    echo "1947 DOWN - no HASP service, a keyed game here would H0007 instantly"
fi

echo "== ensure hidden display :1 =="
bash "$R/display.sh" >/dev/null 2>&1

echo "== BOOT THE KEY-FREE GAME =="
bash "$R/run_game.sh" --detach
echo "run_game rc=$?"
sleep 8

echo "== status =="
bash "$R/status.sh"
echo "== game log tail =="
tail -n 20 /var/tmp/jjp_game.log 2>/dev/null
