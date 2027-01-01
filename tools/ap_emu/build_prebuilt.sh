#!/bin/bash
# build_prebuilt.sh - rebuild the programs of the American Pinball rig the app ships built (PAD-2706):
# apquit.so, and padplaylog.so, which listens to games for the Sound and video log (PAD-2754; other makers' rigs use it).
#
#   build_prebuilt.sh [-o DIR]
#
# Run it after ANY change to apquit.c or padplaylog.c, in a Linux where setup.sh has run (it needs that
# environment's SDL headers), and commit what it writes. Until then a user's PC compiles it, and
# tests/test_pad2706_prebuilts.py fails, naming this script.
set -euo pipefail
. "$(dirname "$0")/appath.sh"
OUT=$AP_TOOLS/prebuilt
[ "${1:-}" = -o ] && OUT=${2:?-o needs a folder}
[ -f "$AP_AV/include/SDL2/SDL_events.h" ] || { echo "build_prebuilt.sh: no SDL headers in $AP_AV (run setup.sh)" >&2; exit 2; }
W=$(mktemp -d /var/tmp/pad-prebuilta.XXXXXX); trap 'rm -rf "$W"' EXIT
mkdir -p "$W/prebuilt" "$OUT"
cp "$AP_TOOLS/apquit.c" "$AP_TOOLS/padplaylog.c" "$W/"
(cd "$W" && gcc -shared -fPIC -O2 -s -I"$AP_AV/include" -o prebuilt/apquit.so apquit.c -ldl)
# The games it goes into bring their own C library, the oldest 2.27: built against that one (pip install ziglang)
ZIG=${PAD_ZIG:-"python3 -m ziglang"}
(cd "$W" && $ZIG cc --target=x86_64-linux-gnu.2.27 -shared -fPIC -O2 -s -o prebuilt/padplaylog.so padplaylog.c -ldl
          $ZIG cc --target=x86_64-linux-gnu.2.27 -shared -fPIC -O2 -s -DPAD_UNITY -o prebuilt/padplaylog_unity.so padplaylog.c -ldl)
. "$AP_TOOLS/../spike2_emu/prebuilt.sh"
{
    echo "# The file here was built by build_prebuilt.sh from this source. ../spike2_emu/prebuilt.sh says how a rig uses it."
    pad_prebuilt_record "$W/prebuilt" quit x86_64 "apquit.c" "apquit.so"
    pad_prebuilt_record "$W/prebuilt" playlog x86_64 "padplaylog.c" "padplaylog.so padplaylog_unity.so"
    echo "compiler x86_64 $(gcc --version | head -1)"
} > "$W/prebuilt/SOURCES.sha256"
cp "$W"/prebuilt/* "$OUT/"
echo "pinned $(ls "$W/prebuilt" | wc -l) files in $OUT"
