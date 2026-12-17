#!/bin/sh
# Build the remote-buttons shim and prove its logic under qemu.
#
#   sh build.sh [arm|a64|all]   (default all; in PAD-Runtime: arm-linux-gnueabihf-gcc, the pinned aarch64 kit from
#                                tools/spike3_emu/xgcc.sh, qemu-user for the tests)
#
# arm (PAD-1467): pad-buttons.so for a Spike 2 machine. ARM hard-float, ARM mode, no library at all (-nostdlib):
# the machine's game runs glibc 2.21 and nothing here depends on it.
# a64 (PAD-2147): pad-buttons64.so for a Spike 3 machine. aarch64, no library NEEDED: the few calls it hands on
# (dlsym, and the ioctl and open calls it wraps) are served by the game's own libraries.
# The test program is the same source with its files in the current folder.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
WHAT=${1:-all}
W=$(mktemp -d "${TMPDIR:-/var/tmp}/pad-buttons-build.XXXXXX")   # its own: builds of other branches run beside it
cp "$HERE/pad-buttons.c" "$HERE/t_buttons.c" "$W/"
cd "$W"
if [ "$WHAT" = all ] || [ "$WHAT" = arm ]; then
    FLAGS="-marm -march=armv7-a+fp -O2 -fno-builtin -fomit-frame-pointer -Wall -Wextra"
    arm-linux-gnueabihf-gcc $FLAGS -fPIC -shared -nostdlib -Wl,--build-id=none -o pad-buttons.so pad-buttons.c
    arm-linux-gnueabihf-readelf -d pad-buttons.so | grep NEEDED && { echo "it must need no library"; exit 1; } || echo "needs no library"
    arm-linux-gnueabihf-nm -D --undefined-only pad-buttons.so
    arm-linux-gnueabihf-gcc $FLAGS -static -DPADBTN_TEST -DCTL='"./ctl"' -DSTATE='"./state"' -Dioctl=shim_ioctl \
        -o t_buttons t_buttons.c pad-buttons.c
    rm -f ctl state
    if command -v qemu-arm >/dev/null 2>&1; then qemu-arm ./t_buttons
    elif command -v qemu-arm-static >/dev/null 2>&1; then qemu-arm-static ./t_buttons
    else echo "NO QEMU: the test was not run"; exit 1; fi
    cp pad-buttons.so "$HERE/pad-buttons.so"
    sha256sum "$HERE/pad-buttons.so"
fi
if [ "$WHAT" = all ] || [ "$WHAT" = a64 ]; then
    CC64=${CC64:-$(bash "$ROOT/tools/spike3_emu/xgcc.sh" | tail -1)}
    K=$(dirname "$CC64")
    BIN() { LD_LIBRARY_PATH=$K/root/usr/lib/x86_64-linux-gnu "$K/root/usr/bin/aarch64-linux-gnu-$@"; }
    FLAGS="-march=armv8-a -mno-outline-atomics -O2 -fno-builtin -fomit-frame-pointer -fno-stack-protector -Wall -Wextra"
    "$CC64" $FLAGS -fPIC -shared -nostdlib -fvisibility=hidden -Wl,--build-id=none -Wl,-z,max-page-size=4096 -Wl,-z,common-page-size=4096 -Wl,-soname,pad-buttons.so \
        -o pad-buttons64.so pad-buttons.c
    BIN readelf -d pad-buttons64.so | grep NEEDED && { echo "it must need no library"; exit 1; } || echo "needs no library"
    UNDEF=$(BIN nm -D --undefined-only pad-buttons64.so | awk '{print $2}' | sort | tr '\n' ' ')
    echo "undefined (the game's libraries serve them): $UNDEF"
    [ "$UNDEF" = "__errno_location dlsym " ] || { echo "unexpected undefined symbols"; exit 1; }
    DEF=$(BIN nm -D --defined-only pad-buttons64.so | awk '{print $3}' | sort | tr '\n' ' ')
    echo "it stands in for: $DEF"
    [ "$DEF" = "close ioctl open open64 openat " ] || { echo "unexpected exported symbols"; exit 1; }
    "$CC64" $FLAGS -static -DPADBTN_TEST -DCTL='"./ctl"' -DSTATE='"./state"' -Dioctl=shim_ioctl \
        -Dopen=shim_open -Dopen64=shim_open64 -Dopenat=shim_openat -Dclose=shim_close \
        -o t_buttons64 t_buttons.c pad-buttons.c
    rm -f ctl state
    if command -v qemu-aarch64 >/dev/null 2>&1; then qemu-aarch64 ./t_buttons64
    elif command -v qemu-aarch64-static >/dev/null 2>&1; then qemu-aarch64-static ./t_buttons64
    else echo "NO QEMU: the test was not run"; exit 1; fi
    cp pad-buttons64.so "$HERE/pad-buttons64.so"
    sha256sum "$HERE/pad-buttons64.so"
fi
