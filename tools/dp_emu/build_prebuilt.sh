#!/bin/bash
# build_prebuilt.sh - rebuild the Dutch Pinball rig's two programs the app ships built (PAD-2706).
#
#   build_prebuilt.sh [-o DIR]
#
# Run it after ANY change to dpinput.c or aaiw/aaiwshim.c, in Ubuntu 24.04 (PAD-Runtime), and
# commit what it writes. Until then a user's PC compiles them, and tests/test_pad2706_prebuilts.py
# fails, naming this script. aaiwshim.so runs inside the game's own system, whose C library is
# 2.37: a build that needs a newer one is refused.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$HERE/prebuilt
[ "${1:-}" = -o ] && OUT=${2:?-o needs a folder}
W=$(mktemp -d /var/tmp/pad-prebuiltd.XXXXXX); trap 'rm -rf "$W"' EXIT
mkdir -p "$W/prebuilt" "$W/aaiw" "$OUT"
cp "$HERE/dpinput.c" "$W/"; cp "$HERE/aaiw/aaiwshim.c" "$W/aaiw/"
cd "$W"
gcc -shared -fPIC -O2 -Wall -s -o prebuilt/dpinput.so dpinput.c -ldl -lpthread
gcc -shared -fPIC -O2 -Wall -s -o prebuilt/aaiwshim.so aaiw/aaiwshim.c -ldl -lpthread
if objdump -T prebuilt/aaiwshim.so | grep -E 'GLIBC_2\.(3[89]|[4-9][0-9])' >&2; then
    echo "build_prebuilt.sh: aaiwshim.so needs a C library newer than the game's 2.37" >&2; exit 1
fi
. "$HERE/../spike2_emu/prebuilt.sh"
{
    echo "# The files here were built by build_prebuilt.sh from these sources. ../spike2_emu/prebuilt.sh says how a rig uses them."
    pad_prebuilt_record "$W/prebuilt" input x86_64 "dpinput.c" "dpinput.so"
    pad_prebuilt_record "$W/prebuilt" aaiw x86_64 "aaiw/aaiwshim.c" "aaiwshim.so"
    echo "compiler x86_64 $(gcc --version | head -1)"
} > "$W/prebuilt/SOURCES.sha256"
cp "$W"/prebuilt/* "$OUT/"
echo "pinned $(ls "$W/prebuilt" | wc -l) files in $OUT"
