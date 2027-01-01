#!/bin/bash
# watch.sh <update.zip> - the Emulate tab's Launch for Tales of the Arabian Nights: from Pedretti's update zip (theirs,
# or one PAD's Write made) to a running game.
#
# Steps, each announced as `== <name> ==` for the tab: Unpack (prepare.sh), Game (run_game.sh), Ready.  `progress N`
# lines are Unpack's percentage.  Environment:
#   PAD_VISIBLE=0|1   the picture window (default 1; PAD_HIDDEN=1 wins)
#   PAD_AUDIO=0|1     the speakers (default 0; a hidden run stays silent)
#   PAD_AUDIO_CTL=<audio_ctl.json>   the app's Volume / Mute, live
#   PAD_MODS=<folder> its `pp`, this update's program with modes in it, is played instead of the update's (Try it)
# Exit: 0 ready, 2 bad arguments, 3 no room, 4 not a game this rig runs, 5 unpacking failed, 6 no attract mode,
# 7 this Linux has no qemu-aarch64, 9 the modes are for another version.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/pedpath.sh"
ZIP=${1:-}
[ "$(id -u)" = 0 ] || { echo "watch.sh: run as root" >&2; exit 2; }
[ -n "$ZIP" ] && [ -f "$ZIP" ] || { echo "watch.sh: no such file: ${ZIP:-<none>}" >&2; exit 2; }
[ -n "$PED_QEMU" ] || { echo "watch.sh: no qemu-aarch64-static: this needs PAD's full runtime" >&2; exit 7; }
mkdir -p "$PED_ROOT" "$PED_CACHE"
echo $$ > "$PED_ROOT/watch$PED_SLOT.pid"
trap 'rm -f "$PED_ROOT/watch$PED_SLOT.pid"' EXIT

echo "== Unpack =="
PREP=$PED_ROOT/prepare$PED_SLOT.out
bash "$HERE/prepare.sh" "$ZIP" | tee "$PREP"; rc=${PIPESTATUS[0]}
[ "$rc" = 0 ] || exit "$rc"
BUILD=$(sed -n 's/^build=//p' "$PREP" | tail -1)
[ -n "$BUILD" ] || exit 5
. "$HERE/../xbox_emu/project.sh"
project_build "$PED_SLOT" || exit $?        # PAD-2770: the open project's changes over it
if [ -n "${PAD_MODS:-}" ]; then
    python3 "$HERE/totan.py" same "$BUILD/update/pp" "$PAD_MODS/pp" ||
        { echo "watch.sh: these modes were made for another version of the game" >&2; exit 9; }
fi

echo "== Game =="
ARGS=()
[ "$(rigboard_visible)" = 1 ] && ARGS+=(--visible)
[ "${PAD_AUDIO:-0}" = 1 ] && ARGS+=(--audio)
bash "$HERE/run_game.sh" "$BUILD" "${ARGS[@]}" || exit 6

echo "== Ready =="
bash "$HERE/status.sh"
exit 0
