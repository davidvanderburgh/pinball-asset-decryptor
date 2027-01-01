#!/bin/bash
# build_prebuilt.sh - rebuild the programs the app ships for this rig (PAD-2706).
#
#   build_prebuilt.sh              rebuild every file in prebuilt/, and prebuilt/SOURCES.sha256
#   build_prebuilt.sh -o DIR       the same into DIR
#
# Run it after ANY change to a source or a build script listed in prebuilt/SOURCES.sha256, and
# commit what it writes. Until then the rig compiles the changed part on each user's PC (so
# nothing breaks, the first Emulate is only slow again), and tests/test_pad2706_prebuilts.py
# fails, naming this script.
#
#   wsl.exe -d PAD-Runtime -u root -e bash tools/spike2_emu/build_prebuilt.sh
#
# Needs what the app's own Linux (PAD-Runtime, Ubuntu 24.04) has, and one unpacked guest
# filesystem to link against ($PAD_ROOT, by default the rig's own spike2root). THE EXISTING BUILD
# SCRIPTS do the building (build.sh, buildbridge.sh, buildselect.sh) into a scratch copy, so the
# flags here can never differ from the ones a user's PC would use.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
OUT=$HERE/prebuilt
[ "${1:-}" = -o ] && OUT=${2:?-o needs a folder}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)

SYSROOT=$(PAD_SLOT=0; export PAD_SLOT; . "$HERE/padpath.sh" >/dev/null; echo "$ROOT")
[ -f "$SYSROOT/usr/include/stdio.h" ] || { echo "build_prebuilt.sh: no guest filesystem at $SYSROOT (run rootfs.sh CARD first)" >&2; exit 1; }
W=$(mktemp -d /var/tmp/pad-prebuilt.XXXXXX)
trap 'rm -rf "$W"' EXIT
mkdir -p "$W/root/usr/local" "$W/home"
# only what the links read; the GL libraries there may be this rig's own, which is what every build links to
cp -a "$SYSROOT/lib" "$W/root/lib"
cp -a "$SYSROOT/usr/lib" "$W/root/usr/lib"
cp -a "$SYSROOT/usr/include" "$W/root/usr/include"
rm -f "$W/root/lib/hwshim.so" "$W/root/lib/padgst.so" "$W/root/lib/padtimer.so" "$W/root/lib/hwshim.srcs" "$W/root/usr/lib/glbridge.srcs"

rig() { env -u PAD_SLOTDIR PAD_NO_PREBUILT=1 PAD_SLOT=0 HOME="$W/home" PAD_HOME="$W/home" PAD_ROOT="$W/root" \
            PAD_STAGE="$W/stage" PAD_LOGDIR="$W/home" bash "$HERE/$1" "${@:2}"; }
rig build.sh
rig buildbridge.sh --guest
rig buildbridge.sh --host
rig buildbridge.sh --rewind
rig buildselect.sh

put() { cp -- "$1" "$OUT/$(basename "$1").new"; chmod 755 "$OUT/$(basename "$1").new"; mv -f -- "$OUT/$(basename "$1").new" "$OUT/$(basename "$1")"; }
put "$W/root/lib/hwshim.so"
put "$W/root/lib/padgst.so"
put "$W/root/lib/padtimer.so"
put "$W/root/usr/lib/libGLESv2.so.2"
put "$W/root/usr/lib/libEGL.so.1"
put "$W/home/padglhost"
put "$W/home/padrewind"
put "$W/root/usr/local/codeselect/codeselect"
put "$W/root/usr/local/codeselect/padmenu.so"

. "$HERE/padpath.sh" >/dev/null
. "$HERE/prebuilt.sh"
# the digests are taken over THIS rig's sources, whatever folder the files went to
[ "$OUT" = "$HERE/prebuilt" ] || { mkdir -p "$W/rig"; cp -r "$HERE"/*.c "$HERE"/*.h "$HERE"/build*.sh "$HERE/codeselect" "$W/rig/"; mkdir -p "$W/rig/prebuilt"; cp "$OUT"/* "$W/rig/prebuilt/"; }
REC=$OUT; [ "$OUT" = "$HERE/prebuilt" ] || REC=$W/rig/prebuilt
{
    echo "# The files here were built by build_prebuilt.sh from these sources. prebuilt.sh says how a rig uses them."
    pad_prebuilt_record "$REC" shim    guest  "build.sh $PAD_SHIM_SRCS"          "hwshim.so padgst.so padtimer.so"
    pad_prebuilt_record "$REC" glguest guest  "buildbridge.sh $PAD_GLGUEST_SRCS" "libGLESv2.so.2 libEGL.so.1"
    pad_prebuilt_record "$REC" glhost  x86_64 "buildbridge.sh $PAD_GLHOST_SRCS"  "padglhost"
    pad_prebuilt_record "$REC" rewind  x86_64 "buildbridge.sh $PAD_REWIND_SRCS"  "padrewind"
    pad_prebuilt_record "$REC" select  guest  "buildselect.sh $PAD_SELECT_SRCS"  "codeselect padmenu.so"
    echo "compiler guest $(arm-linux-gnueabihf-gcc --version | head -1)"
    echo "compiler x86_64 $(gcc --version | head -1)"
} > "$W/SOURCES.sha256"
cp "$W/SOURCES.sha256" "$OUT/SOURCES.sha256"
echo "pinned $(ls "$OUT" | wc -l) files in $OUT"
