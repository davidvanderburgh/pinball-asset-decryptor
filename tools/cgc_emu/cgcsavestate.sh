#!/bin/bash
# cgcsavestate.sh <slot> [<label>] - save the running Chicago Gaming game under a
# name, and keep playing (PAD-2502).  Root (criu).
#
# The game is frozen for a few seconds while criu writes it out.  A save is
# $CGC_ROOT/saves/<title>/<slot>/:
#   slot.meta      label, title, build, epoch (cgcslots.sh lists these)
#   restore.env    title / build / sound (dummy or pipe) of the run
#   slot.tar.zst   criu's images, rigfiles.tar (the files of the rig folder the
#                  game has open, its cgcshim.so and mode libraries) and nv/ (the
#                  settings memory: scores, credits and adjustments go back too)
# CGC_SAVE_RAW=1 leaves out the packing (cgcwarm.py: its save is changed in place).
# A save is made beside the old one and takes its place only once it is good.
# Exit: 0 saved, 1 it failed (the game plays on), 2 bad arguments, 3 this run
# cannot be saved (a multi-boot card, or started before PAD could do it).
set -u
. "$(dirname "$0")/cgcpath.sh"
SLOT=${1:-quicksave} LABEL=${2:-}
case "$SLOT" in ""|*[!A-Za-z0-9_.-]*|.|..)
    echo "Bad save name '$SLOT': letters, digits, _ . - only"; exit 2 ;; esac
[ "$(id -u)" = 0 ] || { echo "cgcsavestate.sh: run as root" >&2; exit 2; }
[ -n "$CGC_CRIU" ] || { echo "This PC's runtime has no criu, which save states need."; exit 3; }
PID=$(cgc_game_pid)
cgc_game_alive || { echo "No game is running."; exit 1; }
cgc_savable "$PID" || { echo "This run cannot be saved. Multi-boot cards have no save states."; exit 3; }
TITLE=$(cat "$CGC_RIG/title") BUILD=$(cat "$CGC_RIG/build")
NV=$CGC_ROOT/nv$CGC_SLOT/$TITLE
TOP=$CGC_SAVES/$TITLE
DDIR=$TOP/$SLOT STAGE=$TOP/.new.$SLOT.$$
rm -rf "$STAGE"; mkdir -p "$STAGE/nv" || exit 1
REWIND=$(rig_rewind_pid "$CGC_RIG"); cgc_rewind_off      # criu cannot save a game that is being traced
trap 'kill -CONT "$PID" 2>/dev/null; [ -z "$REWIND" ] || cgc_rewind_on; rm -rf "$STAGE"; rm -f "${PIC:-}"' EXIT
FREE=$(df -B1 --output=avail "$TOP" | tail -1)
[ "$FREE" -gt 1500000000 ] || { echo "There is not enough disk space to save."; exit 1; }
SOUND=dummy; ls -l "/proc/$PID/fd" 2>/dev/null | grep -q 'audio\.fifo' && SOUND=pipe

EXT=()
while read -r in _; do EXT+=(--external "mnt[$in]:${in//\//_}"); done < <(cgc_root_mounts - -)
# The save's picture (PAD-2723), outside the stage so that it is not packed.
PIC=$TOP/.pic.$SLOT.$$
bash "$(dirname "$0")/shot.sh" "$PIC" --scale 4 > /dev/null 2>&1 < /dev/null
if ! "$CGC_CRIU" dump -t "$PID" -D "$STAGE" -v4 -o dump.log --leave-stopped "${EXT[@]}" \
        < /dev/null > /dev/null 2>&1; then
    cp "$STAGE/dump.log" "$CGC_ROOT/save$CGC_SLOT.failed.log" 2>/dev/null
    echo "The game could not be saved:"; grep -a Error "$STAGE/dump.log" 2>/dev/null | tail -5
    exit 1
fi
# still frozen: the files it has open, and its settings memory, as of now
(cd "$CGC_RIG" && tar -cf "$STAGE/rigfiles.tar" --exclude='./tmp/*.sock' \
    $(ls -d fb state shim.log events game.out cgcshim.so padspeed padspeed.so mods playlog tmp 2>/dev/null)) &&
    for f in fram.bin samadj.bin host_clock_offset.bin pad_settings.cfg service; do
        [ ! -f "$NV/$f" ] || cp "$NV/$f" "$STAGE/nv/$f" || exit 1
    done || { echo "The game's files could not be saved."; exit 1; }
kill -CONT "$PID"
rm -f "$STAGE/dump.log"
printf 'title %s\nbuild %s\nsound %s\n' "$TITLE" "$BUILD" "$SOUND" > "$STAGE/restore.env"
{ echo "label=$(tr '|\n' '  ' <<<"$LABEL" | sed 's/ *$//')"
  echo "title=$TITLE"; echo "build=$(basename "$BUILD")"; echo "epoch=$(date +%s)"; } > "$STAGE/slot.meta"
if [ "${CGC_SAVE_RAW:-0}" != 1 ]; then
    PACK=$TOP/.pack.$SLOT.$$
    tar -C "$STAGE" -cf - --exclude=./slot.meta --exclude=./restore.env . | zstd -3 -T0 -q -f -o "$PACK"
    [ "${PIPESTATUS[*]}" = "0 0" ] || { rm -f "$PACK"; echo "The save could not be packed."; exit 1; }
    find "$STAGE" -mindepth 1 ! -name slot.meta ! -name restore.env -delete
    mv "$PACK" "$STAGE/slot.tar.zst"
fi
bash "$(dirname "$0")/../spike2_emu/savepic.sh" put "$PIC" "$STAGE"
rm -rf "$DDIR" && mv "$STAGE" "$DDIR" || { echo "The save could not be put in place."; exit 1; }
echo "Saved: $TITLE/$SLOT, $(du -sh "$DDIR" | cut -f1)"
