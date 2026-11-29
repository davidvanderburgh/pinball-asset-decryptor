#!/bin/bash
# PAD-1685 end-to-end: PAD-built card rootfs booted as root in QEMU, /padtest as init.
set -e
O=/var/tmp/pad1685/q; Q=/root/pad1689-q; P=/mnt/c/tmp/PAD-1689; mkdir -p $Q; cd $Q
[ -f zImage ] || cp $O/zImage $O/qemu.dtb .
cp $O/p2.img e2e.img
PAD_PLUGIN_DIR=/mnt/c/tmp/PAD-1647/store python3 $P/qemu/e2e_card.py $Q/e2e.img $Q/e2ework
# test-only bits (not part of what PAD writes)
arm-linux-gnueabihf-gcc -static -O2 -o padtest.bin $P/qemu/padtest.c
arm-linux-gnueabihf-gcc -static -O2 -pthread -o fakertl.bin $P/qemu/fakertl.c
{
  echo "mkdir /padtest"; echo "mkdir /padtest/mod"; echo "mkdir /padtest/exp"
  echo "write $Q/padtest.bin /padtest/init"; echo "set_inode_field /padtest/init mode 0100755"
  echo "write $Q/fakertl.bin /padtest/fakertl"; echo "set_inode_field /padtest/fakertl mode 0100755"
  for m in $O/cardmods/configfs.ko $O/cardmods/libcomposite.ko $P/out/gadget/dummy_hcd.ko $P/out/gadget/usb_f_fs.ko $P/out/gadget/g_ffs.ko; do
    echo "write $m /padtest/mod/$(basename $m)"
  done
  echo "write $P/qemu/exp/8851b.bin /padtest/exp/8851b.bin"
} > e2e.debugfs
debugfs -w -f e2e.debugfs e2e.img >/dev/null 2>&1
e2fsck -fn e2e.img >/dev/null && echo "e2fsck clean"
truncate -s 512M e2e.img
rm -rf e2etree; mkdir -p m3 e2etree; mount -o ro,loop e2e.img m3; cp -a m3/. e2etree/; umount m3
[ -e e2etree/dev/console ] || mknod -m 600 e2etree/dev/console c 5 1
(cd e2etree && find . | cpio -o -H newc 2>/dev/null) | gzip -1 > e2e.cpio.gz; ls -la e2e.cpio.gz
timeout 500 qemu-system-arm -M sabrelite -m 1G -smp 1 -nographic -kernel zImage -dtb qemu.dtb -initrd e2e.cpio.gz   -append "console=ttymxc0,115200 rdinit=/padtest/init" < /dev/null > e2e.log 2>&1 &
QP=$!
for s in $(seq 500); do sleep 1; grep -a -q -E "System halted|reboot: Power down" e2e.log && break; kill -0 $QP 2>/dev/null || break; done
kill $QP 2>/dev/null; wait $QP 2>/dev/null || true
cp e2e.log $P/qemu/logs/e2e.log
grep -a -E "PAD1685|PAD1689|mmcblk|VFS|Kernel panic" e2e.log | grep -v "FAKE command\|FAKE event" | cut -c1-170 | head -60
