#!/bin/bash
# PAD-1685: pull the Spike 2 kernel's own config (IKCONFIG) out of a stock card's kernel image.
set -e
W=/var/tmp/pad1685; cd $W
CARD="/mnt/d/Pinball/images/Stern/spike2/godzilla_pro-1_16_0_spike2.Release.8G.sdcard.raw"
/sbin/sfdisk -d "$CARD" | grep start
mkdir -p mnt
for n in 1 2; do
  start=$(/sbin/sfdisk -d "$CARD" | grep "raw$n " -m1 | sed 's/.*start= *\([0-9]*\).*/\1/'); [ -n "$start" ] || start=$(/sbin/sfdisk -d "$CARD" | grep start | sed -n "${n}p" | sed 's/.*start= *\([0-9]*\).*/\1/')
  mount -o ro,loop,offset=$((start*512)) "$CARD" mnt 2>/dev/null || { echo "p$n: no mount"; continue; }
  echo "p$n:"; ls mnt | head -20
  for k in $(find mnt -maxdepth 2 \( -name 'zImage*' -o -name 'uImage*' -o -name 'vmlinuz*' \) 2>/dev/null); do
    echo "kernel $k"; cp "$k" kernel.img
  done
  umount mnt
done
[ -f kernel.img ] && linux/scripts/extract-ikconfig kernel.img > machine.config && wc -l machine.config && grep -E "^CONFIG_(BT|BT_HCIBTUSB|MODVERSIONS|USB_SUPPORT|USB_STORAGE|FW_LOADER|BT_RFCOMM|BT_HIDP)=|CONFIG_LOCALVERSION" machine.config
