#!/bin/bash
# PAD-1689: one QEMU boot of the card's own Spike 2 kernel with a fake Realtek chip.
#   run_case.sh <ours|old|stock> <chip> [combo: 0|1|cd] [key id]
set -e
Q=$HOME/pad1689-q; P=/mnt/c/tmp/PAD-1689; mkdir -p $Q; cd $Q
[ -f zImage ] || cp /var/tmp/pad1685/q/zImage /var/tmp/pad1685/q/qemu.dtb .
DRV=$1; CHIP=$2; COMBO=${3:-0}; KEY=${4:-0}; EXTRA=${5:-}
rm -rf r; mkdir -p r/dev r/proc r/sys r/mod r/exp r/lib/firmware/rtl_bt
arm-linux-gnueabihf-gcc -static -O2 -Wall -o r/init $P/qemu/init.c
arm-linux-gnueabihf-gcc -static -O2 -Wall -pthread -o r/fakertl $P/qemu/fakertl.c
arm-linux-gnueabihf-gcc -static -O2 -Wall -pthread -o r/fakecd $P/qemu/fakecd.c
arm-linux-gnueabihf-gcc -static -O2 -Wall -o r/pad-usb-switch /mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-1689/pinball_decryptor/resources/bluetooth_rtl/source/pad-usb-switch.c
cp $P/out/*.ko $P/out/gadget/*.ko r/mod/; cp /var/tmp/pad1685/q/cardmods/*.ko r/mod/
cp $P/qemu/exp/* r/exp/
cp /mnt/c/tmp/PAD-1685/fw/rtl8822b_*.bin /mnt/c/tmp/PAD-1685/fw/rtl8821c_*.bin /mnt/c/tmp/PAD-1685/fw/rtl8761bu_*.bin $P/fw/*.bin r/lib/firmware/rtl_bt/
mknod -m 600 r/dev/console c 5 1 2>/dev/null || true
(cd r && find . | cpio -o -H newc 2>/dev/null) | gzip > case.cpio.gz
L=case_${DRV}_${CHIP}_${COMBO}_k${KEY}${EXTRA:+_dbg}.log
timeout 300 qemu-system-arm -M sabrelite -m 1G -smp 1 -nographic -kernel zImage -dtb qemu.dtb -initrd case.cpio.gz \
  -append "console=ttymxc0,115200 rdinit=/init pad.drv=$DRV pad.chip=$CHIP pad.combo=$COMBO pad.key=$KEY $EXTRA" < /dev/null > $L 2>&1 &
QP=$!
for s in $(seq 300); do sleep 1; grep -a -q -E "System halted|reboot: Power down" $L && break; kill -0 $QP 2>/dev/null || break; done
kill $QP 2>/dev/null; wait $QP 2>/dev/null || true
cp $L $P/qemu/logs/ 2>/dev/null || { mkdir -p $P/qemu/logs; cp $L $P/qemu/logs/; }
echo "=== $DRV $CHIP combo=$COMBO key=$KEY"
grep -a -E "PAD1685|PAD1689" $L | grep -v -E "PAD1685-FAKE (command|event)" | cut -c1-170
echo "($(grep -a -c 'PAD1685-FAKE command' $L) other HCI commands answered)"
