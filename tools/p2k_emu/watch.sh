#!/bin/bash
# watch.sh <chips.zip | folder> - the Emulate tab's Start for Pinball 2000: from the dumps of a machine's chips to a
# running game.
#
# Steps, each announced as `== <name> ==` for the tab: Emulator (encore.py, a download the first time only), Chips
# (prepare.sh), Game (run_game.sh), Ready.  `progress N` lines are the download's percentage.  Environment:
#   PAD_VISIBLE=0|1   the game's window (default 1; PAD_HIDDEN=1 wins)
#   PAD_AUDIO=0|1     the speakers (default 0; a hidden run stays silent)
#   PAD_AUDIO_CTL=<audio_ctl.json>   the app's Volume / Mute, live
# Exit: 0 ready, 2 bad arguments, 3 no room, 4 not a whole machine's chips, 5 laying them out failed, 6 no attract
# mode, 8 the emulator could not be downloaded.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/p2kpath.sh"
SRC=${1:-}
[ "$(id -u)" = 0 ] || { echo "watch.sh: run as root" >&2; exit 2; }
[ -n "$SRC" ] && [ -e "$SRC" ] || { echo "watch.sh: no such file: ${SRC:-<none>}" >&2; exit 2; }
mkdir -p "$P2K_ROOT" "$P2K_CACHE"
echo $$ > "$P2K_ROOT/watch$P2K_SLOT.pid"
trap 'rm -f "$P2K_ROOT/watch$P2K_SLOT.pid"' EXIT

echo "== Emulator =="
python3 "$HERE/encore.py" "$P2K_ROOT" || exit $?

echo "== Chips =="
PREP=$P2K_ROOT/prepare$P2K_SLOT.out
bash "$HERE/prepare.sh" "$SRC" | tee "$PREP"; rc=${PIPESTATUS[0]}
[ "$rc" = 0 ] || exit "$rc"
BUILD=$(sed -n 's/^build=//p' "$PREP" | tail -1)
[ -n "$BUILD" ] || exit 5

p2k_has_flash "$BUILD" || echo "note: no sound flash (28F800) with these chips - the game plays without sound"

echo "== Game =="
ARGS=()
[ "$(rigboard_visible)" = 1 ] && ARGS+=(--visible)
[ "${PAD_AUDIO:-0}" = 1 ] && ARGS+=(--audio)
bash "$HERE/run_game.sh" "$BUILD" "${ARGS[@]}" || exit 6

echo "== Ready =="
bash "$HERE/status.sh"
exit 0
