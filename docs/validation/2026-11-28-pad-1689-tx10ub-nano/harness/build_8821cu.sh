#!/bin/bash
# PAD-1685: Realtek 8821cu Wi-Fi driver for the Spike 2 kernel.  build_8821cu.sh <owner/repo> <ref>
set -e
W=/var/tmp/pad1685; U=$HOME/pad1685-8821cu; export LD_LIBRARY_PATH=$W/libcompat
CC=$W/tc/gcc-4.9.4-nolibc/arm-linux-gnueabi/bin/arm-linux-gnueabi-
KVER=3.14.28_1.0.0_ga-wandboard+g08f5291
REPO=$1; REF=$2; D=$U/w8821cu-$(echo $REPO | tr / _)
rm -rf $D; mkdir -p $D; cd $D
wget -q -O src.tgz https://codeload.github.com/$REPO/tar.gz/$REF
tar xzf src.tgz --strip-components=1; rm src.tgz
grep -m1 -E "DRIVERVERSION|RTW_VERSION" include/rtw_version.h 2>/dev/null || true
sed -i 's/^CONFIG_PLATFORM_I386_PC = y/CONFIG_PLATFORM_I386_PC = n/' Makefile
make KCFLAGS="-include /mnt/c/tmp/PAD-1685/w8821cu_compat.h" ARCH=arm CROSS_COMPILE=$CC KSRC=$W/linux KVER=$KVER -j$(nproc) modules > build.log 2>&1 || { grep -E "error|Error" build.log | head -20; exit 1; }
ls -la *.ko
mkdir -p /mnt/c/tmp/PAD-1685/out; cp *.ko /mnt/c/tmp/PAD-1685/out/
