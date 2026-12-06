#!/bin/bash
# Boot a custom binary WITH the key (fresh jail, daemons up).
export HOME=/home/david PAD_LABEL=PAD-1932 PAD_SLOT=0 PAD_HIDDEN=1 JJP_DISPLAY=:1
R=/mnt/c/Users/david/Documents/development/pinball-asset-decryptor/tools/jjp_emu
JAIL=/var/tmp/jjp_run
BIN=${1:?need binary}
bash "$R/killgame.sh" >/dev/null 2>&1; sleep 2
bash "$R/unjail.sh" >/dev/null 2>&1
bash "$R/jail.sh" >/dev/null 2>&1
echo "--- dongle ---"; bash "$R/dongle.sh" 2>&1 | tail -3
cp -f "$BIN" "$JAIL/jjpe/gen1/GunsNRoses/game"; chmod 755 "$JAIL/jjpe/gen1/GunsNRoses/game"
printf '/lib/pad_nosync.so\n' > "$JAIL/etc/ld.so.preload"
rm -f "$JAIL/jjpe/temp/padkeyfree.log"
bash "$R/display.sh" >/dev/null 2>&1
echo "--- run_game ---"; bash "$R/run_game.sh" --detach 2>&1 | tail -4
sleep 8
echo "--- status ---"; bash "$R/status.sh" | grep -E "game_procs|game_uptime|hasplmd|dongle|frames_in"
echo "--- game log tail ---"; tail -6 /var/tmp/jjp_game.log
echo "--- dmesg ---"; dmesg 2>/dev/null | grep -iE "segfault|general protection|game\[" | tail -2
