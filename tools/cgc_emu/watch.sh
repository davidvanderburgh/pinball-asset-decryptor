#!/bin/bash
# watch.sh <card.img> - the Emulate tab's Launch for the WPC remakes: from the image
# file to a running game.
#
# Steps, each announced as `== <name> ==` for the tab: Unpack (prepare.sh),
# Game (run_game.sh), Ready.  `progress N` lines are Unpack's percentage.
# Environment:
#   PAD_VISIBLE=0|1   the picture window (default 1; PAD_HIDDEN=1 wins)
#   PAD_AUDIO=0|1     the speakers (default 0; a hidden run stays silent)
#   PAD_AUDIO_CTL=<audio_ctl.json>   the app's Volume / Mute, live
#   PAD_MODS=<folder> its *.so mode libraries are loaded into the game
#                     (Try it), in place of the card's own of the same name.
#                     Sources with a build.cmd are compiled first (buildmods.sh)
# Exit: 0 ready, 2 bad arguments, 3 no room, 4 not a game this rig runs,
# 5 unpacking failed, 6 no attract mode, 7 this Linux has no qemu-arm,
# 8 the modes did not compile, 9 the modes are for another game.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/cgcpath.sh"
IMG=${1:-}
[ "$(id -u)" = 0 ] || { echo "watch.sh: run as root" >&2; exit 2; }
[ -n "$IMG" ] && [ -f "$IMG" ] || { echo "watch.sh: no such file: ${IMG:-<none>}" >&2; exit 2; }
command -v qemu-arm-static >/dev/null || command -v qemu-arm >/dev/null ||
    { echo "watch.sh: no qemu-arm: this needs PAD's full runtime" >&2; exit 7; }
ROOT=$CGC_ROOT SLOT=$CGC_SLOT
mkdir -p "$ROOT" "$CGC_CACHE"
echo $$ > "$ROOT/watch$SLOT.pid"
trap 'rm -f "$ROOT/watch$SLOT.pid"' EXIT

echo "== Unpack =="
PREP=$ROOT/prepare$SLOT.out
bash "$HERE/prepare.sh" "$IMG" | tee "$PREP"; rc=${PIPESTATUS[0]}
[ "$rc" = 0 ] || exit "$rc"
BUILD=$(sed -n 's/^build=//p' "$PREP" | tail -1)
[ -n "$BUILD" ] || exit 5

if [ -f "${PAD_MODS:-/nonexistent}/build.cmd" ]; then
    echo "Building the modes..."
    bash "$HERE/buildmods.sh" "$PAD_MODS" "$BUILD" "$ROOT/mods$SLOT"; rc=$?
    [ "$rc" = 0 ] || exit "$rc"
    export PAD_MODS=$ROOT/mods$SLOT
fi

echo "== Game =="
ARGS=()
[ "$(rigboard_visible)" = 1 ] && ARGS+=(--visible)
[ "${PAD_AUDIO:-0}" = 1 ] && ARGS+=(--audio)
bash "$HERE/run_game.sh" "$BUILD" "${ARGS[@]}" || exit 6

echo "== Ready =="
bash "$HERE/status.sh"
exit 0
