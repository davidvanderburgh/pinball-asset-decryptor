#!/bin/bash
# watch.sh <card.img> - the Emulate tab's Launch for Pulp Fiction: from the image
# file to a running game.
#
# Steps, each announced as `== <name> ==` for the tab: Unpack (prepare.py),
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
. "$HERE/cgcpfpath.sh"
IMG=${1:-}
[ "$(id -u)" = 0 ] || { echo "watch.sh: run as root" >&2; exit 2; }
[ -n "$IMG" ] && [ -f "$IMG" ] || { echo "watch.sh: no such file: ${IMG:-<none>}" >&2; exit 2; }
command -v qemu-arm-static >/dev/null || command -v qemu-arm >/dev/null ||
    { echo "watch.sh: no qemu-arm: this needs PAD's full runtime" >&2; exit 7; }
ROOT=$CGCPF_ROOT SLOT=$CGCPF_SLOT
mkdir -p "$ROOT" "$CGCPF_CACHE"
echo $$ > "$ROOT/watch$SLOT.pid"
trap 'rm -f "$ROOT/watch$SLOT.pid"' EXIT

echo "== Unpack =="
PREP=$ROOT/prepare$SLOT.out
python3 -u "$HERE/prepare.py" "$IMG" | tee "$PREP"; rc=${PIPESTATUS[0]}
[ "$rc" = 0 ] || exit "$rc"
BUILD=$(sed -n 's/^build=//p' "$PREP" | tail -1)
[ -n "$BUILD" ] || exit 5

if [ -f "${PAD_MODS:-/nonexistent}/build.cmd" ]; then
    echo "Building the modes..."
    # buildmods.sh wants a folder with the program and its sysroot: the card's own file system, read-only, in a mount
    # namespace of its own, so the loop goes with it
    VIEW=$ROOT/view$SLOT
    mkdir -p "$VIEW/sysroot" && ln -sfn sysroot/home/ubuntu/pin "$VIEW/game"
    unshare -m bash -c 'mount -o loop,ro "$1" "$2/sysroot" && exec bash "$3" "$4" "$2" "$5"' _ \
        "$BUILD/rootfs.img" "$VIEW" "$HERE/../cgc_emu/buildmods.sh" "$PAD_MODS" "$ROOT/mods$SLOT"; rc=$?
    case $rc in 0) ;; 9) exit 9 ;; *) exit 8 ;; esac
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
