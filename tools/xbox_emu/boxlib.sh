#!/bin/bash
# boxlib.sh - sourced by the path script of every PC-program rig (bof_emu,
# spooky_emu + proc, ap_emu, pb_emu, dp_emu): a game that runs "boxed", so that
# it can be saved and loaded (PAD-2523; README.md here has the whole story).
#
# A boxed game, its display, its boards and the rig's own start script live in a
# container of their own (box.sh).  Every process number the rig wrote down (the
# rig folder's *.pid) counts inside it only.  So a rig script that asks after the
# game runs itself again INSIDE the box, where all of them are right (box_hook);
# one that stops the game ends the whole box from outside (box_kill).
#
#   $BOX/          <rig root>/box<slot>, outside the rig folder (run_game.sh
#                  makes that one afresh)
#     game.pid     the box's first process, by the number it has out here
#     boxed        <rig> <rig folders, one per line>: a box was started here
#     audio.fifo   what the game plays, on its way to the player out here
#     pad/tools    the copy of the tools the box runs (it sees no /mnt/c)
#   PAD_BOX        set to $BOX for everything inside
XBOX_TOOLS=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

box_pid() {                 # the box's first process, while it lives
    local p
    p=$(cat "$BOX/game.pid" 2>/dev/null) || return 1
    [ -n "$p" ] && tr '\0' ' ' 2>/dev/null < "/proc/$p/cmdline" | grep -qF "boxinit.sh $BOX " || return 1
    echo "$p"
}
box_up() { [ -z "${PAD_BOX:-}" ] && box_pid > /dev/null; }

box_warm() { box_up && [ -f "$BOX/warm" ]; }    # its boot is behind it: kept, or loaded

box_in() {                  # <command...>: run it inside the box.  Root.
    local i; i=$(box_pid) || return 1
    nsenter -t "$i" -m -u -p -n -i env PAD_BOX="$BOX" PAD_SLOT="$BOX_SLOT" "$@"
}

box_procs() {               # every process of the box, by its number out here
    local i n p; i=$(box_pid) || return 0
    n=$(readlink "/proc/$i/ns/pid") || return 0
    for p in /proc/[0-9]*; do
        [ "$(readlink "$p/ns/pid" 2>/dev/null)" = "$n" ] && echo "${p#/proc/}"
    done
}

# Rewind (PAD-2735): tools/rewind/rwgroup, out here, keeps the last minute of the
# whole box and takes it back; $BOX/rewind is how the windows ask for that
# (tools/rewind/rwctl.py).  Not while criu works on the box: it cannot save a
# process somebody traces.  PAD_REWIND=0: none.
box_clock() {               # the running game's clock (tools/replay/clock.sh)
    local d
    tail -n +2 "$BOX/boxed" 2>/dev/null | while IFS= read -r d; do
        [ ! -f "$d/padspeed" ] || stat -c '%Y %n' "$d/padspeed"
    done | sort -rn | head -1 | cut -d' ' -f2-
}
box_rewind_on() {
    local i c; i=$(box_pid) || return 0
    [ "${PAD_REWIND:-1}" != 0 ] && [ "$(uname -m)" = x86_64 ] || return 0
    [ -z "$(box_rewind_pid)" ] && [ -f "$XBOX_TOOLS/../rewind/rwgroup_x86_64" ] || return 0
    c=$(box_clock); [ -n "$c" ] || return 0         # (saved before PAD-2735)
    rm -f "$BOX/rwgroup" "$BOX/rewind"
    cp "$XBOX_TOOLS/../rewind/rwgroup_x86_64" "$BOX/rwgroup" && chmod 755 "$BOX/rwgroup" || return 0
    : > "$BOX/rewind"; chmod 666 "$BOX/rewind"
    setsid -f "$BOX/rwgroup" "$BOX/rewind" --ns "$i" --clock "$c" < /dev/null >> "$BOX/rewind.log" 2>&1
}
box_rewind_pid() { pgrep -f "^$BOX/rwgroup " | head -1; }
box_rewind_off() {          # its copies of the game go with it
    local p; p=$(box_rewind_pid); [ -n "$p" ] || return 0
    kill "$p" 2>/dev/null
    for _ in $(seq 1 100); do kill -0 "$p" 2>/dev/null || break; sleep 0.05; done
    kill -KILL "$p" 2>/dev/null
    rm -f "$BOX/rewind"
}

box_forget() {              # numbers of a box that is gone mean nothing out here
    [ -f "$BOX/boxed" ] || return 0
    local d
    tail -n +2 "$BOX/boxed" | while IFS= read -r d; do
        [ -n "$d" ] && rm -f "$d"/*.pid "$d"/*.rpid "$d"/hw/*.pid 2>/dev/null
    done
    rm -f "$BOX/boxed" "$BOX/game.pid" "$BOX/rewind" 2>/dev/null
}

box_kill() {                # end the box and everything in it
    [ -z "${PAD_BOX:-}" ] || return 0
    local i; i=$(box_pid)
    if [ -n "$i" ]; then
        kill -KILL "$i" 2>/dev/null
        for _ in $(seq 1 50); do kill -0 "$i" 2>/dev/null || break; sleep 0.1; done
    fi
    # one still on its way up (a cancelled start), and the player that waits for it
    pkill -KILL -f "xbox_emu/box\.sh _in $BOX " 2>/dev/null
    pkill -f "(box_sound|pbioaudio\.py) --fifo $BOX/audio\.fifo " 2>/dev/null
    pkill -KILL -f "^$BOX/rwgroup " 2>/dev/null
    box_forget
}

# box_game_pid <rig folder>: the number out here of the game that runs there,
# boxed or not (the cache scripts ask before they drop a game's files)
box_game_pid() {
    local d=${1%/} b
    b=$BOX_ROOT/box${d##*/rig}
    if [ -f "$b/boxed" ]; then BOX=$b box_pid; else cat "$d/game.pid" 2>/dev/null; fi
}

# box_say <boxed 0|1>: status.sh's lines about saving, for the app
box_say() {
    echo "boxed=$1"
    echo "saves_mtime=$(find "$BOX_ROOT/saves" -mindepth 2 -maxdepth 2 ! -name '.*' -printf '%T@\n' 2>/dev/null | sort -rn | head -1)"
}

# box_hook <rig root> <slot> <the script's own arguments...>
box_hook() {
    BOX_ROOT=$1 BOX_SLOT=$2
    BOX=$BOX_ROOT/box$2
    shift 2
    [ -z "${PAD_BOX:-}" ] || return 0
    local me=$(basename "$0") self tmp out
    if ! box_pid > /dev/null; then
        [ "$me" != status.sh ] || box_say 0
        # a start in progress has no first process yet
        [ -f "$BOX/starting" ] && kill -0 "$(cat "$BOX/starting" 2>/dev/null)" 2>/dev/null || box_forget
        return 0
    fi
    case "$me" in status.sh|shot.sh|ctl.sh|sw.sh|blkwatch.sh|modebot.sh|roomwatch.sh) ;; *) return 0 ;; esac
    if [ "$(id -u)" != 0 ]; then
        echo "$me: this game can be saved, so it runs in a container: run as root" >&2
        exit 2
    fi
    self=$(cd "$(dirname "$0")" && pwd)/$me
    self=$BOX/pad/tools/${self#"$(cd "$XBOX_TOOLS/.." && pwd)/"}
    if [ "$me" = shot.sh ] && [ $# -gt 0 ]; then
        out=$1 tmp=$BOX/shot.$$.png
        box_in bash "$self" "$tmp" > /dev/null; me=$?
        [ $me = 0 ] && cp "$tmp" "$out" && echo "$out"
        rm -f "$tmp"
        exit $me
    fi
    if [ "$me" = status.sh ]; then          # (the window is out here)
        box_in bash "$self" "$@" | grep -v '^visible='
        pgrep -f "(boxview|cgcview)\.py --rig .*--slot $BOX_SLOT --title" > /dev/null && echo "visible=1" || echo "visible=0"
        box_say 1
        [ -z "$(box_rewind_pid)" ] || echo "rewind=$BOX/rewind"
        exit 0
    fi
    exec nsenter -t "$(box_pid)" -m -u -p -n -i env PAD_BOX="$BOX" PAD_SLOT="$BOX_SLOT" bash "$self" "$@"
}

# box_fb <rig folder>: Xvfb's option to keep its picture in a file, in a box only
# (boxview.py shows it)
box_fb() { [ -z "${PAD_BOX:-}" ] || { mkdir -p "$1/fbx" && echo "-fbdir $1/fbx"; }; }

# box_godot: what a Godot game needs in a box (boxgodot.c): PACK_PRE goes into
# LD_PRELOAD, PACK_ENV beside it
box_godot() {
    PACK_PRE= PACK_ENV=
    [ -n "${PAD_BOX:-}" ] || return 0
    PACK_PRE=$PAD_BOX/pad/tools/xbox_emu/boxgodot.so:
    [ ! -f "$PAD_BOX/pack.log" ] || PACK_ENV=PADPACK_LOG=$PAD_BOX/pack.log
}

# box_wanted: is this start to be boxed?  PAD_SAVES=1 asks for it (the Emulate
# tab's "Allow save states"); it needs criu and root.
box_wanted() {
    [ "${PAD_SAVES:-0}" = 1 ] && [ -z "${PAD_BOX:-}" ] || return 1
    if ! box_criu > /dev/null; then
        echo "note: this PC's runtime has no criu, so this run cannot be saved"
        return 1
    fi
    [ "$(id -u)" = 0 ]
}
box_criu() { command -v criu || { [ -x /usr/local/bin/criu ] && echo /usr/local/bin/criu; }; }
BOX_CRIU_OPT="--manage-cgroups=ignore --link-remap --ghost-limit 256M --file-locks --ext-unix-sk --tcp-established --network-lock skip"
