#!/bin/bash
# cgcrestorestate.sh <title>/<slot> | <slot> - load a saved state in place of the
# running game, or with none running (PAD-2502).  Root.
#
# The save is unpacked first: one that will not unpack leaves the game playing.
# It then goes through run_game.sh --load, so the window, the sound and the rig
# board are the ones of an ordinary start.  PAD_VISIBLE, PAD_AUDIO and
# PAD_AUDIO_CTL as for watch.sh.
# Exit: 0 playing, 1 it failed, 2 no such save, 3 its card is no longer unpacked.
set -u
. "$(dirname "$0")/cgcpath.sh"
[ "$(id -u)" = 0 ] || { echo "cgcrestorestate.sh: run as root" >&2; exit 2; }
REF=${1:-}
case "$REF" in */*) ;; *) REF=$(cat "$CGC_RIG/title" 2>/dev/null)/$REF ;; esac
case "$REF" in *..*|*/*/*|/*|*/|*[!A-Za-z0-9_./-]*) echo "Bad save name '$REF'"; exit 2 ;; esac
D=$CGC_SAVES/$REF
[ -f "$D/restore.env" ] || { echo "There is no save $REF."; exit 2; }
BUILD=$(sed -n 's/^build //p' "$D/restore.env")
[ -f "$BUILD/.complete" ] || {
    echo "This save belongs to $(basename "$BUILD"), which is not unpacked any more. Launch that card once, then load the save."
    exit 3; }
L=$CGC_ROOT/load$CGC_SLOT
rm -rf "$L"; mkdir -p "$L" || exit 1
trap 'rm -rf "$L"' EXIT
cp "$D/restore.env" "$L/" || exit 1
if [ -f "$D/slot.tar.zst" ]; then
    zstd -d -q -c "$D/slot.tar.zst" | tar -C "$L" -xf -
    [ "${PIPESTATUS[*]}" = "0 0" ] || { echo "The save is damaged and would not unpack."; exit 1; }
else
    cp -r "$D/." "$L/" || exit 1
fi
ARGS=()
[ "$(rigboard_visible)" = 1 ] && ARGS+=(--visible)
[ "${PAD_AUDIO:-0}" = 1 ] && ARGS+=(--audio)
# the shim and libraries of the run it was made in are in its rigfiles.tar
bash "$CGC_TOOLS/run_game.sh" "$BUILD" "${ARGS[@]}" --load "$L" || exit 1
echo "Loaded: $REF"
