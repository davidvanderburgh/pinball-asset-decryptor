#!/bin/sh
# Build pad-rec.so, the machine's flight recorder for a Spike 2 machine (PAD-1787), and prove its decoder under qemu.
#
#   sh build_rec.sh        (in a Linux with arm-linux-gnueabihf-gcc; qemu-user for the test)
#
# ARM hard-float, ARM mode, -nostdlib and no NEEDED library: every C library call it makes (dlsym, clock_gettime,
# pthread_create...) is the game's own, found when the game loads it, as PAD's mode runtime does. The test program
# is the same source with the hooks renamed, fed frames by hand.
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
W=${TMPDIR:-/var/tmp}/pad-rec-build
mkdir -p "$W"
cp "$HERE/pad-rec.c" "$HERE/t_rec.c" "$W/"
cd "$W"
FLAGS="-marm -march=armv7-a+fp -O2 -fno-builtin -fomit-frame-pointer -fno-stack-protector -Wall -Wextra"
arm-linux-gnueabihf-gcc $FLAGS -fPIC -shared -nostdlib -fvisibility=hidden -Wl,--build-id=none -Wl,-soname,pad-rec.so \
    -o pad-rec.so pad-rec.c -lgcc
arm-linux-gnueabihf-readelf -d pad-rec.so | grep NEEDED && { echo "it must need no library"; exit 1; } || echo "needs no library"
UNDEF=$(arm-linux-gnueabihf-nm -D --undefined-only pad-rec.so | awk '{print $2}' | sort | tr '\n' ' ')
echo "undefined (the game's libraries serve them): $UNDEF"
EXPECT="__errno_location clock_gettime dlsym getrusage nanosleep pthread_create readlink sigaction sigaltstack syscall "
[ "$UNDEF" = "$EXPECT" ] || { echo "unexpected undefined symbols (want: $EXPECT)"; exit 1; }
arm-linux-gnueabihf-nm -D --defined-only pad-rec.so | awk '{print $3}' | sort | tr '\n' ' '; echo
arm-linux-gnueabihf-gcc $FLAGS -static -DPADREC_TEST -Dopen=rec_open -Dopen64=rec_open64 -Dread=rec_read \
    -Dwrite=rec_write -Dclose=rec_close -Dexit=rec_exit \
    -DCR_DIR=\"/tmp/pad-rec-crash-test\" -DCR_HANG_MS=800 -DLIVE_PATH=\"/tmp/pad-rec-live-test\" -DHIST_DIR=\"/tmp/pad-rec-hist-test\"     -DOLD_FILE=\"/tmp/pad-rec-hist-old\" -DSTATUS_PATH=\"/tmp/pad-rec-hist-now\" -DCAP=4096 -DHIST_FLOOR=1 -o t_rec t_rec.c pad-rec.c -ldl -lpthread
if command -v qemu-arm >/dev/null 2>&1; then qemu-arm ./t_rec
elif command -v qemu-arm-static >/dev/null 2>&1; then qemu-arm-static ./t_rec
else echo "NO QEMU: the test was not run"; exit 1; fi
cp pad-rec.so "$HERE/pad-rec.so"
sha256sum "$HERE/pad-rec.so"
