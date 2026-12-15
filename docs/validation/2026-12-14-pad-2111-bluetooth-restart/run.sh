#!/bin/bash
# PAD-2111 stand-in (root, WSL Ubuntu): the real stock Godzilla Pro 1.16 card's system partition, read-only under
# an overlay, run by its own busybox under qemu-arm.  Its own game_monitor (with the app's Bluetooth block, old or
# new) runs the author's real launcher, run-live.sh v0.5.0, starting a stand-in game.  Then the app's own restart
# (remote_send.RESTART_SCRIPT: kill -9 of the game) and a crash (SIGSEGV), and the switched-off mark is read.
set -u
REPO=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2111
K=/mnt/c/tmp/PAD-2111/kit
CARD="/mnt/d/Pinball/images/Stern/spike2/godzilla_pro-1_16_0_spike2.Release.8G.sdcard.raw"
REL=/mnt/c/tmp/PAD-2111/rel
W=/var/tmp/pad2111
rm -rf "$W"; mkdir -p "$W/lower"
read -r OFF SIZE < <(python3 - "$CARD" <<'PY'
import struct, sys
mbr = open(sys.argv[1], 'rb').read(512)
for i in range(4):
    e = mbr[446 + 16 * i:462 + 16 * i]
    if i == 1:
        print(struct.unpack('<I', e[8:12])[0] * 512, struct.unpack('<I', e[12:16])[0] * 512)
PY
)
L=$(losetup -r -o "$OFF" --sizelimit "$SIZE" -f --show "$CARD")
mount -o ro,noload "$L" "$W/lower"
python3 "$K/prep.py" "$REPO" "$W/lower/etc/init.d/game_monitor" "$W" || exit 1
echo "card: $(basename "$CARD"), system partition at $OFF"
for v in ${ONLY:-old new}; do
  echo "=== the block a card build wrote $([ $v = old ] && echo 'before this fix' || echo 'with this fix')"
  unshare -m -p -f bash "$K/boot.sh" "$v" "$W" "$REL"
done
umount "$W/lower"; losetup -d "$L"
