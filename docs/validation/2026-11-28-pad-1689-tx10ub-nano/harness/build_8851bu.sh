#!/bin/bash
# PAD-1689: Realtek RTL8851BU Wi-Fi driver for the Spike 2 kernel.  build_8851bu.sh <owner/repo> <ref>
set -e
W=/var/tmp/pad1685; U=$HOME/pad1689-8851bu; export LD_LIBRARY_PATH=$W/libcompat
CC=$W/tc/gcc-4.9.4-nolibc/arm-linux-gnueabi/bin/arm-linux-gnueabi-
KVER=3.14.28_1.0.0_ga-wandboard+g08f5291
REPO=$1; REF=$2; D=$U/src
if [ ! -f $D/Makefile ]; then rm -rf $D; mkdir -p $D; cd $D
  wget -q -O src.tgz https://codeload.github.com/$REPO/tar.gz/$REF
  tar xzf src.tgz --strip-components=1; rm src.tgz; fi
cd $D
grep -rh -m1 -E "DRIVERVERSION" include/rtw_version.h 2>/dev/null || true
grep -n -E "^CONFIG_PLATFORM_I386_PC|^CONFIG_PLATFORM_ARM" Makefile | head
grep -rn -i "0x3625" os_dep/linux/usb_intf.c | head
sed -i "s/^CONFIG_PLATFORM_I386_PC = n/CONFIG_PLATFORM_I386_PC = y/" Makefile
make KCFLAGS="-include /mnt/c/tmp/PAD-1689/compat.h" ARCH=arm CROSS_COMPILE=$CC KSRC=$W/linux KVER=$KVER -j$(nproc) modules > build.log 2>&1 || { grep -E "error" build.log | sort | uniq -c | sort -rn | head -40; exit 1; }
ls -la *.ko
mkdir -p /mnt/c/tmp/PAD-1689/out; cp *.ko /mnt/c/tmp/PAD-1689/out/
