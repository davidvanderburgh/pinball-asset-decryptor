#!/bin/bash
# PAD-1685: rebuild the Spike 2 kernel tree + gcc 4.9.4 cross compiler (resources/wifi/README.md recipe).
set -e
W=/var/tmp/pad1685; mkdir -p $W; cd $W
exec > >(tee -a $W/setup.log) 2>&1
CARD=/mnt/d/Pinball/images/Stern/spike2/godzilla_pro-1_16_0.Release.16G.sdcard.raw
command -v bc >/dev/null || apt-get -qq install -y bc lzop libmpfr6 >/dev/null
if [ ! -x tc/gcc-4.9.4-nolibc/arm-linux-gnueabi/bin/arm-linux-gnueabi-gcc ]; then
  mkdir -p tc && cd tc
  wget -q https://mirrors.edge.kernel.org/pub/tools/crosstool/files/bin/x86_64/4.9.4/x86_64-gcc-4.9.4-nolibc-arm-linux-gnueabi.tar.xz
  tar xf x86_64-gcc-4.9.4-nolibc-arm-linux-gnueabi.tar.xz; cd $W
fi
mkdir -p libcompat; [ -e libcompat/libmpfr.so.4 ] || ln -s $(ls /usr/lib/x86_64-linux-gnu/libmpfr.so.6* | head -1) libcompat/libmpfr.so.4
if [ ! -f linux/Makefile ]; then
  wget -q -O linux.tgz https://codeload.github.com/wandboard-org/linux/tar.gz/08f5291c18379a90cd1706e89cdb16288a4cdfe2
  mkdir -p linux && tar xzf linux.tgz -C linux --strip-components=1 && rm linux.tgz
fi
head -4 linux/Makefile
echo "partitions:"; /sbin/sfdisk -d $CARD | grep start
echo SETUP-DONE
