#!/bin/bash
# boxsave.sh <rig> <slot> [<label>] - save the running game under a name, and
# keep playing (PAD-2523).  Root (criu).  The game must have been started boxed.
#
# The whole box is frozen while criu writes it out; packing goes on beside the
# game afterwards.  A save is $R_SAVES/<title>/<slot>/:
#   slot.meta      label, title, build, epoch, name (boxslots.sh lists these)
#   restore.env    rig, rig slot, title, how much room a load needs
#   links          the hard links into the unpacked game (not copied)
#   slot.tar.zst   criu's images, the run folders and the settings and scores
# A save is made beside the old one and takes its place only once it is good.
# BOX_RAW=<folder> (boxwarm.py): put the save there instead, not packed.
# Exit: 0 saved, 1 it failed (the game plays on), 2 bad arguments, 3 this run
# cannot be saved.
set -u
. "$(dirname "$0")/boxrigs.sh"
box_rig "${1:-}" || exit 2
SLOT=${2:-quicksave} LABEL=${3:-}
case "$SLOT" in ""|*[!A-Za-z0-9_.-]*|.|..)
    echo "Bad save name '$SLOT': letters, digits, _ . - only"; exit 2 ;; esac
[ "$(id -u)" = 0 ] || { echo "boxsave.sh: run as root" >&2; exit 2; }
CRIU=$(box_criu) || { echo "This PC's runtime has no criu, which save states need."; exit 3; }
exec 9> "$R_ROOT/boxsave$BOX_SLOT.lock"; flock 9     # one at a time
INIT=$(box_pid)
if [ -z "$INIT" ]; then
    [ "$(bash "$XBOX_TOOLS/../$R_DIR/status.sh" 2>/dev/null | sed -n 's/^running=//p')" = 1 ] &&
        { echo "This run cannot be saved. Tick Allow save states, then start the game again."; exit 3; }
    echo "No game is running."; exit 1
fi
[ -f "$BOX/rc" ] || { echo "The game is still starting. Save once it is up."; exit 1; }
KEY=$(box_state title); BUILD=$(box_state build); NAME=$(box_name)
# (American Pinball names its games for people, or not at all)
[ "$R_RIG" != ap ] || { NAME=$KEY; KEY=${BUILD%%_*}; }
[ -n "$KEY" ] || { echo "No game is running."; exit 1; }
TITLE=$(tr -c 'A-Za-z0-9_.\n-' _ <<< "$KEY")
TOP=$R_SAVES/$TITLE
DDIR=$TOP/$SLOT STAGE=$TOP/.new.$SLOT.$$
[ -z "${BOX_RAW:-}" ] || { DDIR=$BOX_RAW TOP=$(dirname "$BOX_RAW") STAGE=$BOX_RAW.new.$$; }
rm -rf "$STAGE"; mkdir -p "$STAGE/img" || exit 1
MEM=0
for p in $(box_procs); do
    MEM=$((MEM + $(awk '/^Rss(Anon|Shmem)/ {s += $2} END {print s * 1024 + 0}' "/proc/$p/status" 2>/dev/null || echo 0)))
done
box_say_free $((MEM + MEM / 4 + 700000000)) || { rm -rf "$STAGE"; exit 1; }

thaw() {                    # go on, except what was paused when we came
    local p
    python3 "$XBOX_TOOLS/boxtool.py" unrepair $(box_procs)
    for p in $(box_procs); do
        case " $PAUSED " in *" $p "*) ;; *) kill -CONT "$p" 2>/dev/null ;; esac
    done
}
REWIND=$(box_rewind_pid)
box_rewind_off              # (its last minute is kept in the game itself)
rewind_again() { [ -z "$REWIND" ] || box_rewind_on; }
PAUSED=
for p in $(box_procs); do
    [ "$(awk '/^State/ {print $2}' "/proc/$p/status" 2>/dev/null)" = T ] && PAUSED="$PAUSED $p"
done
trap 'thaw; rewind_again; rm -rf "$STAGE"; rm -f "${PIC:-}"' EXIT
# A window's open line into the game reaches out of the box: cut it.  The
# windows open another at their next request.
drop() {
    pkill -f "ctl\.(sh|py) (--slot $BOX_SLOT )?--stream" 2>/dev/null
    local p
    for p in $(box_procs); do
        [ "$p" != "$INIT" ] && [ "$(awk '/^PPid/ {print $2}' "/proc/$p/status" 2>/dev/null)" = 0 ] && kill "$p" 2>/dev/null
    done
}
# The save's picture (PAD-2723), by the rig's own shot.sh, which knows where on
# the display the game is. Before the dump: it needs a display that answers.
PIC=
if [ -z "${BOX_RAW:-}" ]; then
    if timeout 5 nsenter -t "$INIT" -m -u -p -n -i env PAD_BOX="$BOX" PAD_SLOT="$BOX_SLOT" \
            bash "$BOX/pad/tools/$R_DIR/shot.sh" /tmp/padsave.png > /dev/null 2>&1 < /dev/null; then
        PIC=$TOP/.pic.$SLOT.$$
        cp "/proc/$INIT/root/tmp/padsave.png" "$PIC" 2>/dev/null
    fi
    rm -f "/proc/$INIT/root/tmp/padsave.png"
fi
EXT=()
while IFS=$'\t' read -r at _; do EXT+=(--external "mnt[$at]:$(basename "$at")"); done < "$BOX/mounts"
OK=0
for _ in 1 2 3 4; do
    drop
    rm -rf "$STAGE/img"; mkdir -p "$STAGE/img"
    LD_PRELOAD=$BOX/pad/tools/xbox_emu/criufix.so nsenter --net="/proc/$INIT/ns/net" "$CRIU" dump -t "$INIT" \
        -D "$STAGE/img" -v4 -o dump.log --leave-stopped $BOX_CRIU_OPT ${EXT[@]+"${EXT[@]}"} < /dev/null > /dev/null 2>&1 && { OK=1; break; }
    cp "$STAGE/img/dump.log" "$R_ROOT/save$BOX_SLOT.failed.log" 2>/dev/null
    thaw; sleep 1               # a connection half made, most often: try again
done
[ $OK = 1 ] || { echo "The game could not be saved:"
    grep -a Error "$R_ROOT/save$BOX_SLOT.failed.log" 2>/dev/null | tail -5; exit 1; }
# still frozen: its files, as of now
mapfile -t DIRS < <(echo "$R_RIGS"; box_kept "$KEY"; echo "$BOX/pad"; echo "$BOX/in"; echo "$BOX/board")
HAVE=(); for d in "${DIRS[@]}"; do [ -d "$d" ] && HAVE+=("$d"); done
: > "$STAGE/links"
while IFS= read -r c; do
    [ ! -d "$c" ] || python3 "$XBOX_TOOLS/boxtool.py" links "$c" "${HAVE[@]}" >> "$STAGE/links"
done <<< "$R_CACHE
$R_SAVES/.boot$BOX_SLOT"
# a Godot game's program that belongs to the saved boot (boxwarm.py), which the
# next boot throws away: this save keeps it under a name of its own
if [ -z "${BOX_RAW:-}" ] && grep -q "	$R_SAVES/.boot$BOX_SLOT/prog\$" "$STAGE/links"; then
    ln "$R_SAVES/.boot$BOX_SLOT/prog" "$STAGE/prog" &&
        sed -i "s,	$R_SAVES/.boot$BOX_SLOT/prog\$,	$DDIR/prog," "$STAGE/links"
fi
printf '%s\n' "${HAVE[@]#/}" > "$STAGE/dirs"
for f in boxed mounts rc init.log asound.conf audio.rate pack.log; do [ ! -e "$BOX/$f" ] || echo "${BOX#/}/$f"; done >> "$STAGE/dirs"
cut -f1 "$STAGE/links" | sed 's,^/,,' > "$STAGE/skip"
while IFS= read -r d; do                # the Sound and video log's list: boxload.sh makes it again (PAD-2754)
    f=$(readlink -f "$d/played.jsonl") && [ -f "$f" ] || continue       # (Alice's is a link)
    printf '%s\t%s\t%s\n' "$(stat -c %s "$f")" "$f" "$d/played.jsonl"
done <<< "$R_RIGS" > "$STAGE/played"
tar -C / --xattrs --xattrs-include="trusted.overlay.*" --anchored --no-wildcards -X "$STAGE/skip" -cf "$STAGE/files.tar" --warning=no-file-ignored \
    -T "$STAGE/dirs" 2> "$STAGE/tar.err" ||
    { echo "The game's files could not be saved."; tail -3 "$STAGE/tar.err"; exit 1; }
thaw
# runuser stops itself when it finds its program stopped: once more for those
( sleep 0.5; thaw ) &
rewind_again
# criu's names for files the game holds open but has deleted: in the save now
for d in "${HAVE[@]}"; do find "$d" -name 'link_remap.*' -delete 2>/dev/null; done
rm -f "$STAGE/img/dump.log" "$STAGE/tar.err" "$STAGE/skip"
{ echo "rig $R_RIG"; echo "slot $BOX_SLOT"; echo "title $KEY"; echo "build $BUILD"
  echo "room $(du -sb "$STAGE" | cut -f1)"; } > "$STAGE/restore.env"
{ echo "label=$(tr '|\n' '  ' <<< "$LABEL" | sed 's/ *$//')"
  echo "title=$KEY"; echo "name=${NAME:-$KEY}"; echo "build=$BUILD"; echo "epoch=$(date +%s)"; } > "$STAGE/slot.meta"
if [ -n "${BOX_RAW:-}" ]; then
    rm -rf "$DDIR" && mv "$STAGE" "$DDIR" || { echo "The save could not be put in place."; exit 1; }
    exit 0
fi
nice -n 10 tar -C "$STAGE" -cf - img files.tar | nice -n 10 zstd -3 -T0 -q -f -o "$STAGE/slot.tar.zst"
[ "${PIPESTATUS[*]}" = "0 0" ] || { echo "The save could not be packed."; exit 1; }
rm -rf "$STAGE/img" "$STAGE/files.tar"
[ -z "$PIC" ] || bash "$XBOX_TOOLS/../spike2_emu/savepic.sh" put "$PIC" "$STAGE"
rm -rf "$DDIR" && mv "$STAGE" "$DDIR" || { echo "The save could not be put in place."; exit 1; }
echo "Saved: $TITLE/$SLOT, $(du -sh "$DDIR" | cut -f1)"
