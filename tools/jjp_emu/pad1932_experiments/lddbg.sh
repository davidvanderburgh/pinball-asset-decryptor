#!/bin/bash
export HOME=/home/david
JAIL=/var/tmp/jjp_run
# pure test: drop padkeyfree from the preload, keep pad_nosync
grep -v padkeyfree "$JAIL/etc/ld.so.preload" > "$JAIL/etc/ld.so.preload.tmp" 2>/dev/null
mv "$JAIL/etc/ld.so.preload.tmp" "$JAIL/etc/ld.so.preload" 2>/dev/null
echo "preload now:"; cat "$JAIL/etc/ld.so.preload"
cp -f /var/tmp/GnR.free "$JAIL/jjpe/gen1/GunsNRoses/game"; chmod 755 "$JAIL/jjpe/gen1/GunsNRoses/game"
# daemons already down
pkill -9 -x hasplmd_x86_64 2>/dev/null; pkill -9 -x aksusbd_x86_64 2>/dev/null
rm -f "$JAIL/jjpe/temp/"lddbg.* 2>/dev/null
echo "=== run GnR.free under LD_DEBUG ==="
chroot "$JAIL" /bin/bash -c 'cd /jjpe/gen1/GunsNRoses; LD_DEBUG=all LD_DEBUG_OUTPUT=/jjpe/temp/lddbg ./game' >/dev/null 2>&1
echo "exit=$?"
echo "=== LD_DEBUG tail (last 60 lines) ==="
tail -n 60 "$JAIL/jjpe/temp/"lddbg.* 2>/dev/null
