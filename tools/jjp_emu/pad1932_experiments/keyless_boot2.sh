#!/bin/bash
# Keyless boot of GnR.free with EAGER binding (LD_BIND_NOW=1 propagates through
# run_game's chroot into ./game), so ld.so resolves the intact .rela.plt at load
# instead of taking the envelope's broken lazy path.
export HOME=/home/david PAD_LABEL=PAD-1932 PAD_SLOT=0 PAD_HIDDEN=1 JJP_DISPLAY=:1
export LD_BIND_NOW=1
R=/mnt/c/Users/david/Documents/development/pinball-asset-decryptor/tools/jjp_emu
JAIL=/var/tmp/jjp_run
GAMEP="$JAIL/jjpe/gen1/GunsNRoses/game"

echo "== stop current keyed GnR =="
bash "$R/killgame.sh"; sleep 2
echo "== install GnR.free into the jail overlay =="
cp -f /var/tmp/GnR.free "$GAMEP" && chmod 755 "$GAMEP" && echo installed
echo -n "jail game entry: "; readelf -h "$GAMEP" 2>/dev/null | awk "/Entry point/{print \$NF}"
echo "== STOP Sentinel daemons - no licence service =="
pkill -9 -x hasplmd_x86_64 2>/dev/null; pkill -9 -x aksusbd_x86_64 2>/dev/null; sleep 1
echo "hasplmd=$(pgrep -c -x hasplmd_x86_64) aksusbd=$(pgrep -c -x aksusbd_x86_64)"
curl -s --max-time 2 http://127.0.0.1:1947/_int_/tab_dev.html >/dev/null 2>&1 && echo "1947 UP" || echo "1947 DOWN (no key service)"
echo "== ensure hidden display =="
bash "$R/display.sh" >/dev/null 2>&1
echo "== BOOT KEY-FREE with LD_BIND_NOW=1 =="
bash "$R/run_game.sh" --detach
echo "run_game rc=$?"
sleep 10
echo "== status =="
bash "$R/status.sh" | grep -E "game_procs|game_uptime|hasplmd|frames_in|game="
echo "== game log tail =="
tail -n 20 /var/tmp/jjp_game.log 2>/dev/null
