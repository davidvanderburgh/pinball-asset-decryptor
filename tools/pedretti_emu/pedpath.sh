#!/bin/bash
# pedpath.sh - sourced by every Pedretti rig script (Tales of the Arabian Nights).  Owns every path the rig uses;
# nothing else may hard-code one.
#
#   PED_SLOT    rig slot (PAD_SLOT, default 0) - several rigs can run at once
#   PED_ROOT    /var/tmp/pad_pedretti           everything the rig writes
#   PED_CACHE   $PED_ROOT/cache/<build>         an update zip taken apart (prepare.sh)
#   PED_NV      $PED_ROOT/nv<slot>/totan        the game's own folder, kept: its settings, audits and high scores
#                                               (fram.bin, BIOS.bin) stay there; pp and andata are laid in at each start
#   PED_RIG     $PED_ROOT/rig<slot>             this run: the game's root folder, the picture file, logs, pids
#   PED_USER    the account the game runs as (never root)
#   PED_LIBS    the 64-bit ARM pieces that come with PAD (build_rig.py)
PED_TOOLS=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
PED_SLOT=${PAD_SLOT:-0}
PED_ROOT=${PED_ROOT:-/var/tmp/pad_pedretti}
PED_CACHE=$PED_ROOT/cache
PED_NV=$PED_ROOT/nv$PED_SLOT/totan
PED_RIG=$PED_ROOT/rig$PED_SLOT
PED_LIBS=$PED_TOOLS/prebuilt
PED_TITLE="Tales of the Arabian Nights"

if [ -f "$PED_TOOLS/../rigboard.sh" ]; then
    . "$PED_TOOLS/../rigboard.sh"
else
    rigboard_post() { :; }; rigboard_clear() { :; }; rigboard_audio() { echo "${2:-0}"; }
    rigboard_visible() { echo "${PAD_VISIBLE:-1}"; }
fi

# The first ordinary account (uid 1000..59999): "pad" in PAD-Runtime.
if [ -z "${PED_USER:-}" ]; then
    PED_USER=$(getent passwd | awk -F: '$3>=1000 && $3<60000 {print $1; exit}')
fi

# The static build: it runs inside the game's own root folder, where no other library is.
PED_QEMU=$(command -v qemu-aarch64-static || true)

ped_game_pid() { cat "$PED_RIG/game.pid" 2>/dev/null; }
ped_game_alive() {
    box_up && return 0
    local p; p=$(ped_game_pid)
    [ -n "$p" ] && kill -0 "$p" 2>/dev/null
}
# Every process of this slot (or only those matching <pattern>), found by this rig's marker in its environment -
# never by name: other rigs run qemu too.
ped_slot_pids() {       # [<pattern>]
    local p
    for p in $(pgrep -f "${1:-qemu-aarch64|cgcview\.py|pbioaudio\.py|cgc_emu/sound\.sh}"); do
        tr '\0' '\n' 2>/dev/null < "/proc/$p/environ" | grep -qx "PED_MARK=$PED_RIG" && echo "$p"
    done
}
ped_find_game() {
    local p; p=$(ped_slot_pids qemu-aarch64 | head -1)
    [ -n "$p" ] && echo "$p"
}
# Attract mode: the lamps play a show on the board while no game is on.  The service menu and the power-up tests
# leave them dark.
ped_lamps() { sed -n 's/^rgb //p' "$PED_RIG/state" 2>/dev/null; }
ped_attract() {
    local a b
    a=$(ped_lamps); [ -n "${a//0/}" ] || return 1
    sleep 0.4
    b=$(ped_lamps); [ -n "${b//0/}" ] && [ "$a" != "$b" ]
}

. "$PED_TOOLS/../rewind/rigrewind.sh"
# Rewind (PAD-2735): the game is one program, with its clock in the rig folder
ped_rewind_on() { rig_rewind_on "$PED_RIG" --member "$(ped_game_pid)" --clock "$PED_RIG/padspeed"; }

# A game that can be saved runs in a container of its own (PAD-2523,
# ../xbox_emu): a script that asks after it goes on in there.
if [ -f "$PED_TOOLS/../xbox_emu/boxlib.sh" ]; then
    . "$PED_TOOLS/../xbox_emu/boxlib.sh"
    box_hook "$PED_ROOT" "$PED_SLOT" "$@"
else
    box_up() { return 1; }; box_wanted() { return 1; }; box_kill() { :; }; box_fb() { :; }
    box_game_pid() { cat "$1/game.pid" 2>/dev/null; }
fi
