#!/bin/bash
# build_arm.sh [<sysroot>] - rebuild the checked-in padspeed_arm.so: padspeed.c for the 32-bit ARM
# machines (Chicago Gaming, Pulp Fiction). Developers only: it ships beside this script.
# <sysroot> is the system of a prepared Chicago Gaming card (cgc_emu/prepare.sh; its glibc is 2.13,
# the oldest of them); default: the newest one in cgc_emu's cache.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/../cgc_emu/cgcpath.sh"
SR=${1:-$(ls -1td "$CGC_CACHE"/*/sysroot/lib/arm-linux-gnueabihf/libc.so.6 2>/dev/null |
          head -1 | sed 's|/lib/arm-linux-gnueabihf/libc.so.6$||')}
OUT=$HERE/padspeed_arm.so
command -v arm-linux-gnueabihf-gcc >/dev/null ||
    { echo "build_arm.sh: no arm-linux-gnueabihf-gcc (apt-get install -y gcc-arm-linux-gnueabihf)" >&2; exit 4; }
L=$SR/lib/arm-linux-gnueabihf
[ -f "$L/libc.so.6" ] || { echo "build_arm.sh: no machine libc in $L (run cgc_emu/prepare.sh on a card first)" >&2; exit 4; }
arm-linux-gnueabihf-gcc -std=gnu17 -shared -fPIC -O2 -nostdlib \
    -U_FORTIFY_SOURCE -U_TIME_BITS -U_FILE_OFFSET_BITS -fno-stack-protector -Wall \
    -Wl,-soname,padspeed.so -Wl,-z,defs -o "$OUT.tmp" "$HERE/padspeed.c" \
    "$L/libc.so.6" "$L/libdl.so.2" "$L/ld-linux-armhf.so.3" -lgcc || exit 1
BAD=$(arm-linux-gnueabihf-objdump -T "$OUT.tmp" | grep -oE 'GLIBC_2\.[0-9]+' | sort -uV | awk -F. '$2 > 13' || true)
if [ -n "$BAD" ]; then
    echo "build_arm.sh: padspeed needs a glibc newer than the machine's 2.13: $BAD" >&2
    rm -f "$OUT.tmp"
    exit 5
fi
arm-linux-gnueabihf-strip --strip-unneeded "$OUT.tmp"
mv -f "$OUT.tmp" "$OUT"
echo "built $OUT ($(stat -c%s "$OUT") bytes); glibc versions: $(arm-linux-gnueabihf-objdump -T "$OUT" | grep -oE 'GLIBC_2\.[0-9]+' | sort -uV | tr '\n' ' ')"
