#!/bin/bash
# build_prebuilt.sh - rebuild the Spike 3 rig's programs the app ships (PAD-2706).
#
#   build_prebuilt.sh              rebuild every file in prebuilt/, and prebuilt/SOURCES.sha256
#   build_prebuilt.sh -o DIR       the same into DIR
#
# Run it after ANY change to s3build.sh, the shims' C here, or the Spike 2 rig's glbridge.c,
# padglhost.c, pad_nosync.c and their headers, and commit what it writes. Until then a user's PC
# compiles the changed part (slow, and it fetches the cross compiler), and
# tests/test_pad2706_prebuilts.py fails, naming this script.
#
#   wsl.exe -d PAD-Runtime -u root -e bash tools/spike3_emu/build_prebuilt.sh
#
# s3build.sh does the building, so the flags are the ones a user's PC would use. It needs one card
# in the Spike 3 store to link against, and libfuse3-dev for s3spid.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
OUT=$HERE/prebuilt
[ "${1:-}" = -o ] && OUT=${2:?-o needs a folder}
mkdir -p "$OUT"
FILES="libGLESv2.so.2 libEGL.so.1 s3kms.so s3alsa.so s3dev.so s3speed.so s3thr.so s3vid.so pad_nosync.so"
W=$(mktemp -d /var/tmp/pad-prebuilt3.XXXXXX)
trap 'rm -rf "$W"' EXIT
# the FFmpeg headers this machine already has (s3build.sh looks beside its output)
H=${PAD_S3_HOME:-/var/lib/pad-s3}
[ -d "$H/ffmpeg" ] && cp -r "$H/ffmpeg" "$W/ffmpeg"
PAD_NO_PREBUILT=1 bash "$HERE/s3build.sh" "$W/build"
[ -x "$W/build/s3spid" ] || { echo "build_prebuilt.sh: no s3spid (apt-get install libfuse3-dev pkg-config)" >&2; exit 1; }

# laid out as the rigs are, so the digests are taken over the sources this build read
mkdir -p "$W/t/spike3_emu/prebuilt" "$W/t/spike2_emu" "$W/t/replay"
cp "$HERE"/*.c "$HERE"/*.h "$HERE/s3build.sh" "$W/t/spike3_emu/"
cp "$HERE"/../spike2_emu/*.c "$HERE"/../spike2_emu/*.h "$W/t/spike2_emu/"
cp "$HERE/../replay/padspeed.c" "$W/t/replay/"
P=$W/t/spike3_emu/prebuilt
for f in $FILES s3spid padglhost; do install -m 755 "$W/build/$f" "$P/$f"; done
. "$HERE/../spike2_emu/prebuilt.sh"
S2=../spike2_emu
{
    echo "# The files here were built by build_prebuilt.sh from these sources. ../spike2_emu/prebuilt.sh says how a rig uses them."
    pad_prebuilt_record "$P" guest guest "s3build.sh s3gl.c s3egl.c s3kms.c s3alsa.c s3dev.c s3thr.c s3vid.c s3vid.h ../replay/padspeed.c $S2/glbridge.c $S2/padgl.h $S2/padvid.h $S2/padtimer.c $S2/pad_nosync.c" "$FILES"
    pad_prebuilt_record "$P" glhost x86_64 "s3build.sh $S2/padglhost.c $S2/padgl.h $S2/padvid.h $S2/padvidhd.h $S2/padsw.h $S2/padhist.h $S2/i420.h $S2/padicon.h" "padglhost"
    pad_prebuilt_record "$P" spid x86_64 "s3build.sh s3spid.c" "s3spid"
    echo "compiler guest $("$(bash "$HERE/xgcc.sh")" --version | head -1)"
    echo "compiler x86_64 $(gcc --version | head -1)"
} > "$P/SOURCES.sha256"
for f in "$P"/*; do cp -- "$f" "$OUT/$(basename "$f").new"; mv -f -- "$OUT/$(basename "$f").new" "$OUT/$(basename "$f")"; done
echo "pinned $(ls "$P" | wc -l) files in $OUT"
