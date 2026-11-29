#!/bin/bash
set -e
W=/var/tmp/pad1685; export LD_LIBRARY_PATH=$W/libcompat
CC=$W/tc/gcc-4.9.4-nolibc/arm-linux-gnueabi/bin/arm-linux-gnueabi-
rm -rf $HOME/pad1689-bt; cp -r /mnt/c/tmp/PAD-1689/btusb $HOME/pad1689-bt
make -C $W/linux ARCH=arm CROSS_COMPILE=$CC M=$HOME/pad1689-bt modules 2>&1 | grep -E "error|warning" | head -40 || true
ls -la $HOME/pad1689-bt/btusb.ko && cp $HOME/pad1689-bt/btusb.ko /mnt/c/tmp/PAD-1689/out/btusb.ko
