#!/bin/bash
# boxload.sh <rig>[,<rig>] <title>/<slot> - load a saved game in place of the running
# one, or with none running (PAD-2523).  Root.
#
# The save is unpacked first: one that will not unpack leaves the game playing.
# BOX_WARM=<folder>: load the boot boxwarm.py kept there, unpacked, instead.
# PAD_VISIBLE / PAD_HIDDEN, PAD_AUDIO and PAD_AUDIO_CTL as for watch.sh.
# Exit: 0 playing, 1 it failed, 2 no such save, 3 its game is no longer unpacked
# (or it was made on another rig slot).
set -u
. "$(dirname "$0")/boxrigs.sh"
RIGS=${1:-} REF=${2:-}
if [ -n "${BOX_WARM:-}" ]; then box_rig "$RIGS" || exit 2; else box_rig "$(box_holder "$RIGS" "$REF")" || exit 2; fi
. "$XBOX_TOOLS/../rigboard.sh"
[ "$(id -u)" = 0 ] || { echo "boxload.sh: run as root" >&2; exit 2; }
CRIU=$(box_criu) || { echo "This PC's runtime has no criu, which save states need."; exit 1; }
[ -n "${BOX_WARM:-}" ] || case "$REF" in *..*|*/*/*|/*|*/|*[!A-Za-z0-9_./-]*|"") echo "Bad save name '$REF'"; exit 2 ;; */*) ;;
    *) echo "Bad save name '$REF'"; exit 2 ;; esac
D=${BOX_WARM:-$R_SAVES/$REF}
[ -f "$D/restore.env" ] || { echo "There is no save $REF."; exit 2; }
env_() { sed -n "s/^$1 //p" "$D/restore.env" | head -1; }
[ "$(env_ slot)" = "$BOX_SLOT" ] || {
    echo "This save was made on rig slot $(env_ slot) and loads only there."; exit 3; }
while IFS=$'\t' read -r _ c; do
    [ -f "$c" ] || { echo "This save belongs to $(env_ build), which is not unpacked any more. Start that game once, then load the save."; exit 3; }
done < "$D/links"
if [ -n "${BOX_WARM:-}" ]; then
    L=$D
    trap 'rm -f "$BOX/starting"' EXIT
    box_say_free $((4 * $(stat -c %s "$L/files.tar") + 100000000)) || exit 1
else
    box_say_free $(($(env_ room) + 300000000)) || exit 1
    L=$R_ROOT/boxload$BOX_SLOT
    rm -rf "$L"; mkdir -p "$L" || exit 1
    trap 'rm -rf "$L"; rm -f "$BOX/starting"' EXIT
    zstd -d -q -c "$D/slot.tar.zst" | tar -C "$L" -xf -
    [ "${PIPESTATUS[*]}" = "0 0" ] || { echo "The save is damaged and would not unpack."; exit 1; }
fi

VISIBLE=$(rigboard_visible)
AUDIO=$(rigboard_audio "$VISIBLE" "${PAD_AUDIO:-0}")
box_kill
for r in ${RIGS//,/ }; do               # (a maker with two rigs plays one game at a time)
    bash "$XBOX_TOOLS/../${r}_emu/killgame.sh" > /dev/null 2>&1
done
rm -rf "$BOX"
OLD=()
while IFS= read -r d; do
    case "/$d" in "$R_ROOT"/*|/var/tmp/pad_*)
        # (a saved boot fits only settings and scores that are its own, but those
        # are the owner's: out of the way until its copy of them is there)
        if [ -n "${BOX_WARM:-}" ] && [ -d "/$d" ] && [ "${d#"${BOX#/}/"}" = "$d" ] && ! grep -qxF "/$d" <<< "$R_RIGS"; then
            rm -rf "/$d.pad-old"; mv "/$d" "/$d.pad-old" && OLD+=("/$d")
        else rm -rf "/${d:?}"; fi ;; esac
done < "$D/dirs"
mkdir -p "$BOX"/{root,old,in,board}
echo $$ > "$BOX/starting"
tar -C / --xattrs --xattrs-include="trusted.overlay.*" -xpf "$L/files.tar" --exclude=played.jsonl || {
    for d in ${OLD[@]+"${OLD[@]}"}; do rm -rf "$d"; mv "$d.pad-old" "$d"; done
    echo "The game's files could not be put back."; exit 1; }
for d in ${OLD[@]+"${OLD[@]}"}; do      # (counts of games played: the newest stay, core/box_warm.py)
    (cd "$d.pad-old" && find . -type f -iname '*audit*' -exec cp -p --parents -t "$d" {} +)
    rm -rf "$d.pad-old"
done
gone=$(python3 "$XBOX_TOOLS/boxtool.py" relink "$D/links") || { echo "The game's files could not be put back: $gone"; exit 1; }
[ -n "${BOX_WARM:-}" ] || rm -f "$L/files.tar"
# the Sound and video log's list (PAD-2754) is not that run's: as long as the frozen game knows it, and empty below
LISTS=()
while IFS=$'\t' read -r size f at; do
    mkdir -p "$(dirname "$f")"; rm -f "$f"; truncate -s "$size" "$f" && chmod 666 "$f" && LISTS+=("$f")
    [ "$f" = "$at" ] || ln -sfn "$f" "$at"
done < <(cat "$D/played" 2>/dev/null)
EXT=()
while IFS=$'\t' read -r at img; do
    [ -f "$img" ] || { echo "The game's files could not be put back: $img is gone."; exit 1; }
    mkdir -p "$at"; EXT+=(--external "mnt[$(basename "$at")]:$at")
done < "$BOX/mounts"
# numbers from the save mean nothing until the game is back
mkfifo -m 666 "$BOX/audio.fifo"
box_sound "$AUDIO"
# this version's, not the one the save brought: an older save loads with its fixes too.
# (A copy: LD_PRELOAD cannot name a path with a space in it.)
cp "$XBOX_TOOLS/criufix.so" "$BOX/criufix.so"
export LD_PRELOAD_CRIU=$BOX/criufix.so
OK=0
export PADFIX_SIZES=                    # "<file number>:<size>,": what criufix.so tells criu
for _ in 1 2 3 4 5 6 7 8; do
    rm -f "$L/pid"
    if unshare -m -u -n --propagation private bash -c '
        python3 "$1/pad/tools/xbox_emu/boxtool.py" lo; mount --bind / "$1/root" || exit 1
        while IFS=$(printf "\t") read -r at img; do mountpoint -q "$at" || mount -o ro,loop,noload "$img" "$at" || exit 1; done < "$1/mounts"
        shift; LD_PRELOAD=$LD_PRELOAD_CRIU exec "$@"' _ "$BOX" \
        "$CRIU" restore -D "$L/img" -v4 -o restore.log -d --pidfile "$L/pid" --root "$BOX/root" $BOX_CRIU_OPT ${EXT[@]+"${EXT[@]}"} \
        < /dev/null > /dev/null 2>&1; then OK=1; break; fi
    # a log that grew between the freeze and the copy: back to the length it had
    bad=$(grep -a 'has bad size' "$L/img/restore.log" | tail -1)
    f=/$(sed -n 's/.*File \(.*\) has bad size.*/\1/p' <<< "$bad")
    want=$(sed -n 's/.*expect \([0-9]*\).*/\1/p' <<< "$bad")
    case "$f" in /var/tmp/pad_*) ;; *)
        # (a game with folders of its own names them its way: its program by its name)
        f=$(cut -f1 "$D/links" | grep "/${f##*/}$" | while IFS= read -r n; do
            [ "$(stat -c %s "$n" 2>/dev/null || echo 0)" -gt "${want:-0}" ] && { echo "$n"; break; }; done)
        [ -n "$f" ] || break ;; esac
    # a game's own file, which more than this run uses: a Godot program that got
    # new pictures at its end since (boxwarm.py).  What was there is as it was.
    if [ -n "$want" ] && [ -f "$f" ] && { [ "$(stat -c %h "$f")" -gt 1 ] || [[ "$f" == */cache/* ]]; }; then
        [ "$(stat -c %s "$f")" -gt "$want" ] || break
        PADFIX_SIZES="$PADFIX_SIZES$(stat -c %i "$f"):$want,"
        continue
    fi
    [ -n "$want" ] && [ -f "$f" ] && truncate -s "$want" "$f" || break
done
if [ $OK != 1 ]; then
    cp "$L/img/restore.log" "$R_ROOT/restore$BOX_SLOT.failed.log" 2>/dev/null
    echo "The save would not load:"
    grep -a Error "$L/img/restore.log" 2>/dev/null | tail -5
    grep -qa 'has bad \(size\|build-id\|mode\)' "$L/img/restore.log" 2>/dev/null &&
        echo "PAD's Linux part was updated since this save was made, so it cannot be loaded any more."
    box_forget
    exit 1
fi
if [ "${PAD_PLAYLOG:-0}" = 1 ]; then
    . "$XBOX_TOOLS/../ap_emu/playlog.sh"
    for f in ${LISTS[@]+"${LISTS[@]}"}; do : > "$f"; done
    [ ${#LISTS[@]} -gt 0 ] || { playlog_begin "$(head -1 <<< "$R_RIGS")"
        playlog_off "$(head -1 <<< "$R_RIGS")" "This save was made without the log. Start the game from the beginning to see what it plays."; }
else
    for f in ${LISTS[@]+"${LISTS[@]}"}; do rm -f "$f"; done
    while IFS= read -r d; do rm -f "$d/played.jsonl"; done <<< "$R_RIGS"
fi
cat "$L/pid" > "$BOX/game.pid"
rm -f "$BOX/starting"
box_pid > /dev/null || { echo "The save would not load: the game ended at once."; box_forget; exit 1; }
[ "$(box_state running)" = 1 ] || { echo "The save would not load: the game ended at once."; box_kill; exit 1; }
NAME=$(sed -n 's/^name=//p' "$D/slot.meta" | head -1)
if [ -n "${BOX_WARM:-}" ]; then
    NAME=${PAD_TITLE:-$NAME}
    # the build it plays now
    while IFS= read -r d; do
        [ ! -s "$D/build" ] || [ ! -f "$d/build" ] || cat "$D/build" > "$d/build"
        [ ! -s "$D/build" ] || [ ! -f "$d/binary" ] || cat "$D/build" > "$d/binary"     # (Barrels of Fun)
    done <<< "$R_RIGS"
    touch "$BOX/warm"
    BOX_STATUS=
fi
box_rewind_on
[ "$VISIBLE" = 1 ] && box_view "$NAME"
RIGBOARD_ROOT=$(head -1 <<< "$R_RIGS") rigboard_post "$R_RIG" "$BOX_SLOT" "$(box_pid)" "$(box_state build)" "$NAME" "$VISIBLE" "$AUDIO"
[ -n "${BOX_WARM:-}" ] || echo "Loaded: $REF"
