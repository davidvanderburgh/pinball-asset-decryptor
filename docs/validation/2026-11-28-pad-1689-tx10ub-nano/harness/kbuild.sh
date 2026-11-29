#!/bin/bash
# PAD-1685: build the Spike 2 kernel tree (for Module.symvers) as in resources/wifi/README.md.
set -e
W=/var/tmp/pad1685; cd $W/linux
export LD_LIBRARY_PATH=$W/libcompat
CC=$W/tc/gcc-4.9.4-nolibc/arm-linux-gnueabi/bin/arm-linux-gnueabi-
cp ../machine.config .config
echo "+g08f5291" > .scmversion
make ARCH=arm CROSS_COMPILE=$CC HOSTCFLAGS=-fcommon olddefconfig >/dev/null
diff <(grep -v '^#' ../machine.config | sort -u) <(grep -v '^#' .config | sort -u) && echo "olddefconfig changed nothing"
make ARCH=arm CROSS_COMPILE=$CC HOSTCFLAGS=-fcommon -j$(nproc) zImage modules > ../kbuild.log 2>&1 || { tail -30 ../kbuild.log; exit 1; }
cat include/config/kernel.release
wc -l Module.symvers
echo KBUILD-DONE
