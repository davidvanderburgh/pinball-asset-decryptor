#!/bin/bash
# storemount.sh - mount the shared card store when this machine has one and it is not mounted (PAD-1979).
#
#   bash storemount.sh        0: mounted now, or no store on this machine; 1: it has one and it stays unmounted
#   . storemount.sh; store_ensure     (cardmount.sh, at the top: before it picks its cache)
#
# WHY. The store (cardstore.ps1, PAD-651) is mounted by a logon entry. A WSL shutdown or restart after logon
# unmounts it, and nothing mounted it again: ~/cardcache, a link into the store, pointed at nothing, cardmount.sh
# said "cache not usable - booting from the original" and every card booted off D: through 9p. One rig copes; the
# PAD-1975 sweep ran four, and Avengers LE/Pro hung loading their first scenes (the game's own 10 s watchdog), D&D
# LE, King Kong LE/Pro and both Stranger Things crashed or hung at Start, King Kong Pro and Star Wars LE never left
# Tech Alerts. With the store mounted the same eight builds reached attract in 23-41 s and all started a game.
#
# WHEN. Only on a machine whose ~/cardcache links into the store (David's: users have no store, and their cache
# disk is the app's). PAD_CARD_CACHE_DIR set, or the store mounted already, and this does nothing.
# PAD_STORE_AUTOMOUNT=0 leaves it unmounted (the warning still prints). One mounter at a time: rigs that start
# together wait for the first one's mount (flock) instead of all attaching the same disk.
# PAD_STORE_MNT and PAD_STORE_MOUNTER (a command) are for the tests.

STORE_MNT=${PAD_STORE_MNT:-/mnt/wsl/cards}
STORE_HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

store_is_up() { mountpoint -q "$STORE_MNT" 2>/dev/null; }

# this machine has a store: its card cache is a link into it
store_wanted() {
    local l
    l=$(readlink "${PAD_HOME:-$HOME}/cardcache" 2>/dev/null) || return 1
    case "$l" in "$STORE_MNT"/*) return 0 ;; esac
    return 1
}

store_mounter() {
    if [ -n "${PAD_STORE_MOUNTER:-}" ]; then bash -c "$PAD_STORE_MOUNTER"; return; fi
    local ps
    ps=$(command -v powershell.exe 2>/dev/null) || ps=/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe
    [ -x "$ps" ] || { echo "no powershell.exe to run cardstore.ps1 with"; return 1; }
    # -NoFill: the logon entry tops the library up; a rig wants its card, not a library pass
    "$ps" -NoProfile -ExecutionPolicy Bypass -File "$(wslpath -w "$STORE_HERE/cardstore.ps1")" mount -NoFill \
        < /dev/null 2>&1 | tr -d '\r'
}

store_ensure() {
    [ -n "${PAD_CARD_CACHE_DIR:-}" ] && return 0
    store_is_up && return 0
    store_wanted || return 0
    if [ "${PAD_STORE_AUTOMOUNT:-1}" != 0 ]; then
        local lk=${PAD_STORE_LOCK:-/tmp/pad-cardstore-mount.lock} out
        ( umask 0; : >> "$lk" ) 2> /dev/null      # world-writable: a root rig and the user's share it
        out=$( (
            command -v flock > /dev/null && { exec 9>> "$lk" && flock -w 180 9; } 2> /dev/null
            store_is_up && exit 0                 # another rig mounted it while this one waited
            store_mounter
        ) )
        if store_is_up; then
            echo "[card] the shared card store was not mounted (a WSL restart since logon?): mounted it at $STORE_MNT" >&2
            return 0
        fi
        [ -n "$out" ] && echo "[card]   cardstore.ps1 mount: $(tail -1 <<< "$out")" >&2
    fi
    echo "[card] WARNING: the shared card store ($STORE_MNT) is not mounted, so every card boots off its own drive" \
         "through 9p: slow, and with several rigs at once the games miss their own timings (hangs at boot, crashes" \
         "or no game at Start). Mount it: powershell -File cardstore.ps1 mount" >&2
    return 1
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
    store_ensure
fi
