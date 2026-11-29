#!/bin/bash
# PAD-1689 test only: the same 8851bu source with Realtek's debug log on (CONFIG_RTW_DEBUG=y), to see its probe.
set -e
W=/var/tmp/pad1685; export LD_LIBRARY_PATH=$W/libcompat
CC=$W/tc/gcc-4.9.4-nolibc/arm-linux-gnueabi/bin/arm-linux-gnueabi-
KVER=3.14.28_1.0.0_ga-wandboard+g08f5291
D=$HOME/pad1689-8851bu/dbg; rm -rf $D; cp -r $HOME/pad1689-8851bu/src $D; cd $D
make clean >/dev/null 2>&1 || true
sed -i 's/^CONFIG_RTW_DEBUG = n/CONFIG_RTW_DEBUG = y/' Makefile
make KCFLAGS="-include /mnt/c/tmp/PAD-1689/compat.h" ARCH=arm CROSS_COMPILE=$CC KSRC=$W/linux KVER=$KVER -j$(nproc) modules > build.log 2>&1 || { grep -E "error" build.log | head; exit 1; }
cp 8851bu.ko /mnt/c/tmp/PAD-1689/dbg_8851bu.ko; ls -la 8851bu.ko
