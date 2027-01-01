#!/bin/bash
# cgcpath.sh - sourced by every Chicago Gaming rig script.  Owns every path
# the rig uses; nothing else may hard-code one.
#
#   CGC_SLOT     rig slot (PAD_SLOT, default 0) - several rigs can run at once
#   CGC_ROOT     /var/tmp/pad_cgc              everything the rig writes
#   CGC_CACHE    $CGC_ROOT/cache/<build>       a card taken apart
#                                              (prepare.sh): the game folder
#                                              (emumm), its ROM, sounds and
#                                              art, and sysroot/ - the
#                                              machine's own armhf libraries
#   CGC_NV       $CGC_ROOT/nv<slot>/<title>    the game's FRAM (settings,
#                                              audits, high scores), kept
#   CGC_RIG      $CGC_ROOT/rig<slot>           this run: the game's home, the
#                                              frame buffer file, logs, pids
#   CGC_USER     the account the game runs as (never root: /dev/mem)
#   CGC_SHIM     the armhf LD_PRELOAD shim (build.sh)
CGC_TOOLS=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CGC_SLOT=${PAD_SLOT:-0}
CGC_ROOT=${CGC_ROOT:-/var/tmp/pad_cgc}
CGC_CACHE=$CGC_ROOT/cache
CGC_RIG=$CGC_ROOT/rig$CGC_SLOT
CGC_SHIM=$CGC_TOOLS/cgcshim.so

if [ -f "$CGC_TOOLS/../rigboard.sh" ]; then
    . "$CGC_TOOLS/../rigboard.sh"
else
    rigboard_post() { :; }; rigboard_clear() { :; }; rigboard_audio() { echo "${2:-0}"; }
    rigboard_visible() { echo "${PAD_VISIBLE:-1}"; }; rigboard_unwrap() { :; }
fi

# The first ordinary account (uid 1000..59999): "pad" in PAD-Runtime.
if [ -z "${CGC_USER:-}" ]; then
    CGC_USER=$(getent passwd | awk -F: '$3>=1000 && $3<60000 {print $1; exit}')
fi

# qemu-arm-static: the runtime's, or any on PATH.
CGC_QEMU=$(command -v qemu-arm-static || command -v qemu-arm || true)

# Save states (PAD-2502, cgcsavestate.sh / cgcrestorestate.sh): the game then
# runs in a root of its own, where the build, this run's folder and the kept
# settings are always at the same three paths, whatever slot or card it is.
CGC_SAVES=$CGC_ROOT/saves
CGC_CRIU=${CRIU:-$(command -v criu || true)}
. "$CGC_TOOLS/../rewind/rigrewind.sh"     # Rewind (PAD-2735)
I_BUILD=/pad/build I_RIG=/pad/rig I_NV=/pad/nv
# The state cgcwarm.py keeps of a title's last boot, one per rig slot
cgc_boot_dir() { echo "$CGC_SAVES/$1/.boot$([ "$CGC_SLOT" = 0 ] || echo "$CGC_SLOT")"; }
# What is mounted in that root (all but / and /proc): <inside path> <outside path>
cgc_root_mounts() {     # <build> <kept settings>
    echo "/usr /usr
/etc /etc
$I_BUILD $1
$I_RIG $CGC_RIG
$I_NV $2
/tmp $CGC_RIG/tmp"
    local d; for d in null zero urandom random; do echo "/dev/$d /dev/$d"; done
}
# The commands that make the root, empty, at <root> (in a mount namespace of its own)
cgc_root_script() {     # <root>
    cat <<EOF
mkdir -p "$1" && mount -t tmpfs -o mode=755 tmpfs "$1" && cd "$1" || exit 97
mkdir -p usr etc tmp proc dev old .$I_BUILD .$I_RIG .$I_NV || exit 97
ln -s usr/bin bin; ln -s usr/lib lib; [ -d /usr/lib64 ] && ln -s usr/lib64 lib64
: > dev/null; : > dev/zero; : > dev/urandom; : > dev/random
EOF
}

# Rewind beside the running game, and off again around a save and at the end
cgc_rewind_on() {
    local p; p=$(cgc_game_pid)
    [ -f "$CGC_RIG/padspeed" ] || return 0          # (a save made before there was Rewind)
    grep -q "$(stat -c ' %i ' "$CGC_RIG/padspeed")" "/proc/$p/maps" 2>/dev/null || return 0
    rig_rewind_on "$CGC_RIG" --member "$p" --clock "$CGC_RIG/padspeed"
}
cgc_rewind_off() { rig_rewind_off "$CGC_RIG"; }

cgc_game_pid() { cat "$CGC_RIG/game.pid" 2>/dev/null; }
cgc_game_alive() {
    local p; p=$(cgc_game_pid)
    [ -n "$p" ] && kill -0 "$p" 2>/dev/null
}
# Every process of this slot (the game under qemu-arm, its sound, its picture
# window; or only those matching <pattern>), found by this rig's marker in
# its environment - never by name: other rigs run qemu-arm too.
cgc_slot_pids() {       # [<pattern>]
    local p
    for p in $(pgrep -f "${1:-qemu-arm|cgcview\.py|pbioaudio\.py|cgc_emu/sound\.sh}"); do
        # a game in a root of its own calls its folder /pad/rig: the same folder as ours?
        { [ "/proc/$p/root$I_RIG" -ef "$CGC_RIG" ] ||
            tr '\0' '\n' 2>/dev/null < "/proc/$p/environ" | grep -qx "CGC_MARK=$CGC_RIG"; } && echo "$p"
    done
}
cgc_savable() {         # <pid>: does the game run in a root of its own?
    [ -n "$1" ] && [ "/proc/$1/root$I_RIG" -ef "$CGC_RIG" ]
}
cgc_find_game() {
    local p; p=$(cgc_slot_pids qemu-arm | head -1)
    [ -n "$p" ] && echo "$p"
}
