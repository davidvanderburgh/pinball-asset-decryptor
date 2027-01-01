#!/bin/bash
# p2kpath.sh - sourced by every Pinball 2000 rig script (Revenge From Mars, Star Wars Episode I).  Owns every path the
# rig uses; nothing else may hard-code one.
#
#   P2K_SLOT    rig slot (PAD_SLOT, default 0) - several rigs can run at once
#   P2K_ROOT    /var/tmp/pad_p2k                everything the rig writes
#   P2K_CACHE   $P2K_ROOT/cache/<build>         a chip set laid out (prepare.sh)
#   P2K_NV      $P2K_ROOT/nv<slot>/<game>[-<update>]   the machine's own memory, kept: settings, audits, high scores
#   P2K_RIG     $P2K_ROOT/rig<slot>             this run: sockets, pipes, logs, pids
#   P2K_USER    the account the emulator runs as (never root)
P2K_TOOLS=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
P2K_SLOT=${PAD_SLOT:-0}
P2K_ROOT=${P2K_ROOT:-/var/tmp/pad_p2k}
P2K_CACHE=$P2K_ROOT/cache
P2K_RIG=$P2K_ROOT/rig$P2K_SLOT
P2K_USER=${P2K_USER:-$(getent passwd | awk -F: '$3 >= 1000 && $3 < 60000 {print $1; exit}')}

if [ -f "$P2K_TOOLS/../rigboard.sh" ]; then
    . "$P2K_TOOLS/../rigboard.sh"
else
    rigboard_post() { :; }; rigboard_clear() { :; }
    rigboard_audio() { echo "$2"; }
    rigboard_visible() { [ "${PAD_HIDDEN:-0}" = 1 ] && echo 0 || echo "${PAD_VISIBLE:-1}"; }
fi

p2k_title() {           # <rfm|swe1>
    case "$1" in
        rfm) echo "Revenge From Mars" ;;
        swe1) echo "Star Wars Episode I" ;;
        *) echo "Pinball 2000" ;;
    esac
}
p2k_has_flash() { ls "$1"/*/28f800.rom >/dev/null 2>&1; }      # <build>
p2k_game_pid() { cat "$P2K_RIG/game.pid" 2>/dev/null; }
p2k_game_alive() {
    local p; p=$(p2k_game_pid)
    [ -n "$p" ] && kill -0 "$p" 2>/dev/null
}
# Every process of this slot (or only those matching <pattern>), found by this rig's marker in its environment -
# never by name: other rigs run qemu too.
p2k_slot_pids() {       # [<pattern>]
    local p
    for p in $(pgrep -f "${1:-qemu-system-i386|p2k_emu/ballminder\.py|p2k_emu/playlog\.py|pbioaudio\.py|cgc_emu/sound\.sh}"); do
        tr '\0' '\n' 2>/dev/null < "/proc/$p/environ" | grep -qx "P2K_MARK=$P2K_RIG" && echo "$p"
    done
}
p2k_find_game() {
    local p; p=$(p2k_slot_pids '^[^ ]*qemu-system-i386 ' | head -1)
    [ -n "$p" ] && echo "$p"
}
