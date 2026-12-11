#!/bin/bash
# PAD-2055: a card with the 5 GHz box on and NO Bluetooth plugin boots on Godzilla Pro 1.16's own kernel in QEMU;
# /etc/rc5.d/S31padwifi loads the AX900 driver and a fake TP-Link Archer TX10UB Nano (3625:010b) binds to it.
# Reuses PAD-1689's kernel, dtb, rootfs tree and fake stick (docs/validation/2026-11-28-pad-1689-tx10ub-nano).
# Run as root in WSL Ubuntu:  bash run.sh <worktree>
set -e
W=$1; V=$W/docs/validation/2026-12-11-pad-2055-ax900-5ghz; S=/root/pad1689-q; Q=/root/pad2055-q
mkdir -p $Q; cd $Q
rm -rf tree work m; cp -a $S/e2etree tree
rm -rf tree/usr/local/padbt tree/etc/rc5.d/S30padbt       # the Bluetooth plugin's Realtek files: off
rm -f card.img; mke2fs -q -t ext4 -O ^metadata_csum,^64bit -d tree card.img 400M
python3 $V/card.py $W card.img work
e2fsck -fn card.img >/dev/null && echo "e2fsck clean"
rm -rf tree; mkdir -p m tree; mount -o ro,loop card.img m; cp -a m/. tree/; umount m
arm-linux-gnueabihf-gcc -static -O2 -o tree/padtest/init $V/padtest.c
(cd tree && find . | cpio -o -H newc 2>/dev/null) | gzip -1 > case.cpio.gz
timeout 400 qemu-system-arm -M sabrelite -m 1G -smp 1 -nographic -kernel $S/zImage -dtb $S/qemu.dtb \
  -initrd case.cpio.gz -append "console=ttymxc0,115200 rdinit=/padtest/init" < /dev/null > run.log 2>&1 &
QP=$!
for s in $(seq 400); do sleep 1; grep -a -q -E "System halted|reboot: Power down" run.log && break; kill -0 $QP 2>/dev/null || break; done
kill $QP 2>/dev/null; wait $QP 2>/dev/null || true
cp run.log $V/run.log
grep -a -E "PAD2055|8851|rtl8851|Kernel panic|insmod" run.log | grep -v "FAKE command\|FAKE event" | cut -c1-170 | head -60
