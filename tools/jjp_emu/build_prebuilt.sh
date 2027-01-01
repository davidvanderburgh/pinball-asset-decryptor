#!/bin/bash
# build_prebuilt.sh - rebuild the JJP rig's five programs the app ships (PAD-2706).
#
#   JJP_JAIL=<an unpacked JJP image's root, mounted> build_prebuilt.sh [-o DIR]
#
# Run it as root after ANY change to jjphwshim.c, jjpcuse.c, jjpshm.h, build.sh, pad_xslot.c, jjpplaylog.c, ../ap_emu/padplaylog.c or
# ../spike2_emu/pad_nosync.c, and commit what it writes. Until then a user's PC compiles them, and tests/test_pad2706_prebuilts.py fails,
# naming this script. build.sh does the building, so the flags are the ones a user's PC would use;
# the shim links against the image's own libraries (any title's: build.sh checks it against each
# image again before it is used). Everything is written to a scratch folder: a live rig is not touched.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
OUT=$HERE/prebuilt
[ "${1:-}" = -o ] && OUT=${2:?-o needs a folder}
mkdir -p "$OUT"
W=$(mktemp -d /var/tmp/pad-prebuiltj.XXXXXX)
trap 'rm -rf "$W"' EXIT
mkdir -p "$W/rig/prebuilt"
cp "$HERE"/jjphwshim.c "$HERE"/jjpcuse.c "$HERE"/jjpshm.h "$HERE"/build.sh "$W/rig/"
export JJP_SHIM_SO=$W/rig/prebuilt/jjphwshim.so JJP_CUSE_BIN=$W/rig/prebuilt/jjpcuse
PAD_NO_PREBUILT=1 bash "$HERE/build.sh" --force
rm -f "$W/rig/prebuilt/"*.o
[ -x "$JJP_CUSE_BIN" ] || { echo "build_prebuilt.sh: no jjpcuse (apt-get install libfuse3-dev pkg-config)" >&2; exit 1; }
. "$HERE/../spike2_emu/prebuilt.sh"
P=$W/rig/prebuilt
# run_game.sh's two, with the flags it has for them; neither links to anything newer than an image's C library
mkdir -p "$W/spike2_emu"
cp "$HERE/pad_xslot.c" "$W/rig/"
cp "$HERE/../spike2_emu/pad_nosync.c" "$W/spike2_emu/"
F="-std=gnu17 -fno-stack-protector -fPIC -shared -O2 -nostdlib"
(cd "$W/rig" && gcc $F -Wl,-soname,pad_nosync.so -o prebuilt/pad_nosync.so ../spike2_emu/pad_nosync.c \
             && gcc $F -Wl,-soname,pad_xslot.so -o prebuilt/pad_xslot.so pad_xslot.c -lc)
# The listener of the Sound and video log (PAD-2754), against a C library older than any image's (pip install ziglang)
mkdir -p "$W/ap_emu"
cp "$HERE/jjpplaylog.c" "$W/rig/"
cp "$HERE/../ap_emu/padplaylog.c" "$W/ap_emu/"
ZIG=${PAD_ZIG:-"python3 -m ziglang"}
(cd "$W/rig" && $ZIG cc --target=x86_64-linux-gnu.2.27 -shared -fPIC -O2 -s -o prebuilt/jjpplaylog.so jjpplaylog.c -ldl)
{
    echo "# The files here were built by build_prebuilt.sh from these sources. ../spike2_emu/prebuilt.sh says how a rig uses them."
    pad_prebuilt_record "$P" shim x86_64 "build.sh jjphwshim.c jjpshm.h" "jjphwshim.so"
    pad_prebuilt_record "$P" cuse x86_64 "build.sh jjpcuse.c jjpshm.h" "jjpcuse"
    pad_prebuilt_record "$P" nosync x86_64 "../spike2_emu/pad_nosync.c" "pad_nosync.so"
    pad_prebuilt_record "$P" xslot x86_64 "pad_xslot.c" "pad_xslot.so"
    pad_prebuilt_record "$P" playlog x86_64 "jjpplaylog.c ../ap_emu/padplaylog.c" "jjpplaylog.so"
    echo "compiler x86_64 $(gcc --version | head -1)"
} > "$P/SOURCES.sha256"
for f in "$P"/*; do cp -- "$f" "$OUT/$(basename "$f").new"; mv -f -- "$OUT/$(basename "$f").new" "$OUT/$(basename "$f")"; done
echo "pinned $(ls "$P" | wc -l) files in $OUT"
