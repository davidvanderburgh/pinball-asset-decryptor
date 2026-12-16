#!/bin/sh
# Build the machine's flight recorder and prove its decoder under qemu:
#   pad-rec.so    Spike 2 (PAD-1787): 32-bit ARM, the node bus on /dev/ttymxc1
#   pad-rec64.so  Spike 3 (PAD-1796): aarch64, the bridge on /dev/ttyAMA5 and the SPI inputs (shipped as pad-rec.so)
#
#   sh build_rec.sh [arm|a64|all]     (default all; in PAD-Runtime: arm-linux-gnueabihf-gcc, the pinned aarch64 kit
#                                      from tools/spike3_emu/xgcc.sh, qemu-user for the tests)
#
# -nostdlib and no NEEDED library: every C library call it makes (dlsym, clock_gettime, pthread_create...) is the
# game's own, found when the game loads it, as PAD's mode runtime does. The test program is the same source with the
# hooks renamed, fed frames by hand.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
WHAT=${1:-all}
W=$(mktemp -d "${TMPDIR:-/var/tmp}/pad-rec-build.XXXXXX")   # its own: builds of other branches run beside it
trap 'rm -rf "$W"' EXIT
cp "$HERE/pad-rec.c" "$HERE/t_rec.c" "$W/"
cd "$W"
WARN="-O2 -fno-builtin -fomit-frame-pointer -fno-stack-protector -Wall -Wextra"
TEST="-static -DPADREC_TEST -Dopen=rec_open -Dopen64=rec_open64 -Dread=rec_read -Dwrite=rec_write -Dclose=rec_close
      -Dexit=rec_exit -Dioctl=rec_ioctl -DCR_DIR=\"$W/crash\" -DCR_HANG_MS=800 -DLIVE_PATH=\"$W/live\"
      -DHIST_DIR=\"$W/hist\" -DOLD_FILE=\"$W/hist-old\" -DSTATUS_PATH=\"$W/hist-now\" -DCAP=4096 -DHIST_FLOOR=1
      -DCR_KLOG_FILE=\"$W/klog\""
EXPECT="__errno_location clock_gettime dlsym getrusage nanosleep pthread_create readlink sigaction sigaltstack syscall "

check() {   # $1 the .so, $2 readelf, $3 nm
    "$2" -d "$1" | grep NEEDED && { echo "it must need no library"; exit 1; } || echo "needs no library"
    UNDEF=$("$3" -D --undefined-only "$1" | awk '{print $2}' | sort | tr '\n' ' ')
    echo "undefined (the game's libraries serve them): $UNDEF"
    [ "$UNDEF" = "$EXPECT" ] || { echo "unexpected undefined symbols (want: $EXPECT)"; exit 1; }
    "$3" -D --defined-only "$1" | awk '{print $3}' | sort | tr '\n' ' '; echo
}

if [ "$WHAT" = all ] || [ "$WHAT" = arm ]; then
    FLAGS="-marm -march=armv7-a+fp $WARN"
    arm-linux-gnueabihf-gcc $FLAGS -fPIC -shared -nostdlib -fvisibility=hidden -Wl,--build-id=none \
        -Wl,-soname,pad-rec.so -o pad-rec.so pad-rec.c -lgcc
    check pad-rec.so arm-linux-gnueabihf-readelf arm-linux-gnueabihf-nm
    arm-linux-gnueabihf-gcc $FLAGS $TEST -o t_rec t_rec.c pad-rec.c -ldl -lpthread
    if command -v qemu-arm >/dev/null 2>&1; then qemu-arm ./t_rec
    elif command -v qemu-arm-static >/dev/null 2>&1; then qemu-arm-static ./t_rec
    else echo "NO QEMU: the test was not run"; exit 1; fi
    cp pad-rec.so "$HERE/pad-rec.so"
    sha256sum "$HERE/pad-rec.so"
fi

if [ "$WHAT" = all ] || [ "$WHAT" = a64 ]; then
    CC64=${CC64:-$(bash "$ROOT/tools/spike3_emu/xgcc.sh" | tail -1)}
    K=$(dirname "$CC64")
    BIN() { LD_LIBRARY_PATH=$K/root/usr/lib/x86_64-linux-gnu "$K/root/usr/bin/aarch64-linux-gnu-$@"; }
    RE() { BIN readelf "$@"; }
    NM() { BIN nm "$@"; }
    # no outline atomics: the try-locks stay plain instructions, not calls into libgcc
    FLAGS="-march=armv8-a -mno-outline-atomics $WARN"
    "$CC64" $FLAGS -fPIC -shared -nostdlib -fvisibility=hidden -Wl,--build-id=none -Wl,-soname,pad-rec.so \
        -o pad-rec64.so pad-rec.c -lgcc
    check pad-rec64.so RE NM
    "$CC64" $FLAGS $TEST -o t_rec64 t_rec.c pad-rec.c -ldl -lpthread
    if command -v qemu-aarch64 >/dev/null 2>&1; then qemu-aarch64 ./t_rec64
    elif command -v qemu-aarch64-static >/dev/null 2>&1; then qemu-aarch64-static ./t_rec64
    else echo "NO QEMU: the test was not run"; exit 1; fi
    cp pad-rec64.so "$HERE/pad-rec64.so"
    sha256sum "$HERE/pad-rec64.so"
fi
