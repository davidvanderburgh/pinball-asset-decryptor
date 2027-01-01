#!/bin/bash
# box.sh <rig> <run_game.sh's arguments...> - start a game so that it can be
# saved: the rig's own run_game.sh, inside a container of its own (PAD-2523).
# run_game.sh hands over to this when box_wanted (boxlib.sh) says so.  Root.
#
# criu can freeze a game only with everything it touches: its display, its
# boards, its files.  So all of that runs in new mount, process, network, IPC
# and time namespaces whose root is this distribution's own disk and nothing
# else - no Windows drives, no WSLg, no graphics card.  The game therefore draws
# on the CPU into a hidden display and plays into a FIFO; out here a window shows
# that display (boxview.py) and a player plays the FIFO (pbioaudio.py).
#
#   --visible, --audio   as for run_game.sh: they mean the window and the player
#
# The box runs a copy of the tools ($BOX/pad), since it cannot see an installed
# app's folder on /mnt/c.  Arguments and rig variables that name something on a
# Windows drive are copied in too.
set -u
if [ "${1:-}" = _in ]; then             # inside the new namespaces, before the new root
    BOX=$2; shift 2
    read -r self _ < /proc/self/stat    # still the old /proc: our number out there
    X=$BOX/root
    mount --bind / "$X" && mount -t proc proc "$X/proc" || exit 1
    for m in dev run tmp; do mount -t tmpfs tmpfs "$X/$m" || exit 1; done
    mount -t sysfs -o ro sysfs "$X/sys" 2>/dev/null
    mkdir -p "$X"/dev/{pts,shm} "$X/tmp/.X11-unix"
    chmod 1777 "$X/tmp" "$X/tmp/.X11-unix" "$X/dev/shm"
    mount -t devpts -o newinstance,ptmxmode=0666,gid=5,mode=620 devpts "$X/dev/pts"
    while IFS=$'\t' read -r at img; do    # a game that lives on a disk image of its own
        mount -o ro,loop,noload "$img" "$X$at" || exit 1
    done < "$BOX/mounts"
    ln -s pts/ptmx "$X/dev/ptmx"; ln -s /proc/self/fd "$X/dev/fd"
    for n in null:1:3 zero:1:5 full:1:7 random:1:8 urandom:1:9 tty:5:0; do
        IFS=: read -r a b c <<< "$n"; mknod -m 666 "$X/dev/$a" c "$b" "$c"
    done
    echo "$self" > "$BOX/game.pid"
    cd "$X" && pivot_root . ".$BOX/old" && cd / && umount -l "$BOX/old" || exit 1
    hostname "pad-rig-${PAD_SLOT:-0}"
    python3 "$BOX/pad/tools/xbox_emu/boxtool.py" lo
    exec setsid bash "$BOX/pad/tools/xbox_emu/boxinit.sh" "$BOX" "$@" < /dev/null > "$BOX/init.log" 2>&1
fi
. "$(dirname "$0")/boxrigs.sh"
box_rig "${1:-}" || exit 2
GIVEN=("$@")
RUN=$2; shift 2                         # the run_game.sh that called, under tools/
. "$XBOX_TOOLS/../rigboard.sh"
VISIBLE=0 AUDIO=0 ARGS=()
for a in "$@"; do
    case "$a" in
        --visible) VISIBLE=1 ;; --audio) AUDIO=1 ;; *) ARGS+=("$a") ;;
    esac
done
AUDIO=$(rigboard_audio "$VISIBLE" "$AUDIO")
[ "$R_RIG" != pb ] || PAD_WARM=0        # Predator boots quicker than its 11 GB save loads (PAD-2591)

[ "$R_RIG" != bof ] || ARGS+=(--detach)  # its run_game.sh stays with the game otherwise

box_kill
PAD_SAVES=0 bash "$XBOX_TOOLS/../$R_DIR/killgame.sh" > /dev/null 2>&1
rm -rf "$BOX"; mkdir -p "$BOX"/{root,old,board,in,pad/tools}
echo $$ > "$BOX/starting"; trap 'rm -f "$BOX/starting"' EXIT
{ echo "$R_RIG"; echo "$R_RIGS"; } > "$BOX/boxed"
T=$(cd "$XBOX_TOOLS/.." && pwd)
(cd "$T" && for f in $R_TOOLS; do
    [ -e "$f" ] || continue
    mkdir -p "$BOX/pad/tools/$(dirname "$f")"
    tar -cf - --exclude=__pycache__ --exclude='proof_*' --exclude=docker -C "$(dirname "$f")" "$(basename "$f")" |
        tar -C "$BOX/pad/tools/$(dirname "$f")" -xf - --no-same-owner
done) || { echo "box.sh: the emulator's scripts could not be copied" >&2; exit 1; }
chmod -R a+rX "$BOX/pad"

# PAD_WARM=1: from the state saved after the last boot, if the edit allows it
export BOX BOX_SLOT R_ROOT R_RIGS R_CACHE R_SAVES
warm() { python3 "$XBOX_TOOLS/boxwarm.py" "$1" "$R_RIG" "$RUN" ${ARGS[@]+"${ARGS[@]}"}; }
if [ "${PAD_WARM:-0}" = 1 ] && [ -z "${BOX_NO_WARM:-}" ] && warm open; then
    # (its files come back with it: what loaded needs of them is there by then)
    if PAD_VISIBLE=$VISIBLE PAD_HIDDEN=$((1 - VISIBLE)) PAD_AUDIO=$AUDIO BOX_WARM=$R_SAVES/.boot$BOX_SLOT/state \
        bash "$XBOX_TOOLS/boxload.sh" "$R_RIG"; then
        (warm loaded < /dev/null > /dev/null 2>&1 &)
        echo "This run can be saved."
        exit 0
    fi
    echo "Booting: the saved boot would not load."
    BOX_NO_WARM=1 exec bash "$0" "${GIVEN[@]}"
fi

# into the box: a path under tools/ is that of the copy, one on another drive a
# copy of what it names
IN=
box_path() {
    IN=$1
    case "$1" in
        "$T"/*) IN=$BOX/pad/tools/${1#"$T"/} ;;
        /mnt/*) [ -e "$1" ] || return 0
            local d; d=$(mktemp -d "$BOX/in/XXXXXX") && chmod 755 "$d" && cp -r "$1" "$d/" || return 0
            # Try it's run id lies beside the Big Lebowski's modes, not in them (its run_game.sh looks there too)
            [ "$(basename "$1")" != modes ] || [ ! -f "$1/../watch.id" ] || cp "$1/../watch.id" "$d/"
            chmod -R a+rX "$d"; IN=$d/$(basename "$1") ;;
    esac
}
for i in "${!ARGS[@]}"; do box_path "${ARGS[$i]}"; ARGS[$i]=$IN; done
for v in $(compgen -e | grep -E '^(PAD|BOF|SPK|SPP|AP|PB|DP|PED|PROC)[A-Z]*_|^PADVM|^PADMODES'); do
    case "$v" in PAD_AUDIO*|PAD_BOARD|PAD_PULSE*) continue ;; esac
    box_path "${!v}"; [ "$IN" = "${!v}" ] || export "$v=$IN"
done

: > "$BOX/mounts"
if [ "$R_RIG" = dp ] && [ -f "${ARGS[0]:-}/root.ext4" ]; then       # Alice (run_aaiw.sh)
    at=$(basename "${ARGS[0]}"); at=$R_ROOT/lower/${at%%~project*}; mkdir -p "$at"
    printf '%s\t%s\n' "$at" "${ARGS[0]}/root.ext4" > "$BOX/mounts"
fi

if [ "$R_RIG" = pbio ]; then            # Alien, ABBA, Queen: the machine's own disk, under the updates
    B=${ARGS[0]:-}; [ -d "$B" ] || B=$R_ROOT/cache/$B
    while read -r at; do
        [ -f "${at%/mnt}/root.img" ] && printf '%s\t%s\n' "$at" "${at%/mnt}/root.img"
    done < "$B/layers" > "$BOX/mounts"
fi

if [ "${PAD_WARM:-0}" = 1 ]; then         # (for the Godot games: boxgodot.c)
    case "$R_RIG" in bof|spooky) truncate -s 8M "$BOX/pack.log"; chmod 666 "$BOX/pack.log"
        printf '\1' | dd of="$BOX/pack.log" conv=notrunc status=none ;; esac
    # what the game opens from here on is noted, and its boot kept (boxwarm.py)
    warm watch < /dev/null > "$BOX/warm.log" 2>&1 & WATCH=$!
    for _ in $(seq 1 600); do
        [ ! -f "$BOX/watching" ] && kill -0 "$WATCH" 2>/dev/null || break
        sleep 0.05
    done
fi

mkfifo -m 666 "$BOX/audio.fifo"
python3 "$XBOX_TOOLS/boxtool.py" alsa "$BOX/audio.fifo" "$BOX/asound.conf" || exit 1
# (three SDLs without ALSA write the pipe themselves, at the game's own rate;
# American Pinball's apiav writes float samples)
case "$R_RIG $RUN" in
    "pb "*|"spooky proc/"*) echo 44100 > "$BOX/audio.rate" ;;
    "ap "*) [ -x "${ARGS[0]:-}/apiav" ] && echo "44100 --float" > "$BOX/audio.rate" ;;
esac
box_sound "$AUDIO"
(cd / && exec setsid -f unshare -m -u -p -n -i -T -f --propagation private \
    bash "$BOX/pad/tools/xbox_emu/box.sh" _in "$BOX" "$BOX/pad/tools/$R_DIR/$RUN" ${ARGS[@]+"${ARGS[@]}"} \
    < /dev/null > "$BOX/outer.log" 2>&1)

# its start-up lines as they come, and its verdict
: >> "$BOX/init.log"
tail -n +1 -f "$BOX/init.log" & TAIL=$!
for _ in $(seq 1 50); do [ -s "$BOX/game.pid" ] && break; sleep 0.1; done
while [ ! -f "$BOX/rc" ]; do
    kill -0 "$(cat "$BOX/game.pid" 2>/dev/null)" 2>/dev/null || { sleep 0.3; break; }
    sleep 0.2
done
sleep 0.2; kill "$TAIL" 2>/dev/null; wait "$TAIL" 2>/dev/null
RC=$(cat "$BOX/rc" 2>/dev/null || echo 1)
if [ "$RC" != 0 ]; then
    cat "$BOX/outer.log" >&2
    box_kill
    exit "$RC"
fi
# before anybody plays: a press made while it is being saved would be in it
if [ -n "${WATCH:-}" ]; then
    wait "$WATCH" && touch "$BOX/warm"
    cat "$BOX/warm.log"
fi
NAME=$(box_name); NAME=${PAD_TITLE:-${NAME:-$(box_state title)}}
rm -f "$BOX/starting"
box_rewind_on
[ "$VISIBLE" = 1 ] && box_view "$NAME"
RIGBOARD_ROOT=$(head -1 <<< "$R_RIGS") rigboard_post "$R_RIG" "$BOX_SLOT" "$(box_pid)" "$(box_state build)" "$NAME" "$VISIBLE" "$AUDIO"
echo "This run can be saved."
exit 0
