#!/bin/bash
# build.sh [<sysroot>] - build pad_boot.so (committed prebuilt) against a remake's own C library (glibc 2.13): the
# sysroot of a card prepare.sh took apart, by default the newest one.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/../cgcpath.sh"
SR=${1:-$(ls -1td "$CGC_CACHE"/*/sysroot 2>/dev/null | head -1)}
L=$SR/lib/arm-linux-gnueabihf
OUT=$HERE/pad_boot.so
[ -f "$L/libc.so.6" ] || { echo "build.sh: no machine libc in $L (run prepare.sh on a card first)" >&2; exit 4; }
arm-linux-gnueabihf-gcc -std=gnu17 -shared -fPIC -O2 -nostdlib \
    -U_FORTIFY_SOURCE -U_TIME_BITS -U_FILE_OFFSET_BITS -fno-stack-protector \
    -Wall -Wextra -Wno-unused-function -Werror=implicit-function-declaration \
    -I "$HERE/../../../pinball_decryptor/core/video_mode/engine" \
    -Wl,-soname,pad_boot.so -Wl,-z,defs -o "$OUT.tmp" "$HERE/pad_boot_cgc.c" \
    "$L/libc.so.6" "$L/libdl.so.2" "$L/ld-linux-armhf.so.3" -lgcc
BAD=$(arm-linux-gnueabihf-objdump -T "$OUT.tmp" | grep -oE 'GLIBC_2\.[0-9]+' | sort -uV | awk -F. '$2 > 13' || true)
[ -z "$BAD" ] || { echo "build.sh: needs a glibc newer than the machine's 2.13: $BAD" >&2; rm -f "$OUT.tmp"; exit 5; }
arm-linux-gnueabihf-strip --strip-unneeded "$OUT.tmp"
mv -f "$OUT.tmp" "$OUT"
echo "built $OUT ($(stat -c%s "$OUT") bytes)"
