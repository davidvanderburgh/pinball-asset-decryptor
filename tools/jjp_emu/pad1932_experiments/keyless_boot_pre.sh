#!/bin/bash
# Boot a patched (preinit-injected) key-free binary with daemons stopped.
export HOME=/home/david PAD_LABEL=PAD-1932 PAD_SLOT=0 PAD_HIDDEN=1 JJP_DISPLAY=:1
R=/mnt/c/Users/david/Documents/development/pinball-asset-decryptor/tools/jjp_emu
JAIL=/var/tmp/jjp_run
BIN=${1:-/var/tmp/GnR.pre}
bash "$R/killgame.sh" >/dev/null 2>&1; sleep 2
cp -f "$BIN" "$JAIL/jjpe/gen1/GunsNRoses/game"; chmod 755 "$JAIL/jjpe/gen1/GunsNRoses/game"
printf '/lib/pad_nosync.so\n' > "$JAIL/etc/ld.so.preload"
rm -f "$JAIL/jjpe/temp/padpreinit.log" "$JAIL/jjpe/temp/padkeyfree.log"
pkill -9 -x hasplmd_x86_64 2>/dev/null; pkill -9 -x aksusbd_x86_64 2>/dev/null; sleep 1
bash "$R/display.sh" >/dev/null 2>&1
bash "$R/run_game.sh" --detach 2>&1 | tail -4
echo "run_game rc=$?"
sleep 8
echo "=== padpreinit.log ==="; cat "$JAIL/jjpe/temp/padpreinit.log" 2>/dev/null || cat /tmp/padpreinit.log 2>/dev/null || echo "(none)"
echo "=== padkeyfree.log ==="; cat "$JAIL/jjpe/temp/padkeyfree.log" 2>/dev/null || echo "(none)"
echo "=== status ==="; bash "$R/status.sh" | grep -E "game_procs|game_uptime|frames_in|game="
echo "=== game log tail ==="; tail -6 /var/tmp/jjp_game.log 2>/dev/null
