#!/bin/bash
# cache.sh --list | --drop <name>... - the unpacked updates, for the app's list
# of what the emulators keep on disk.
. "$(dirname "$0")/pedpath.sh"
. "$(dirname "$0")/../xbox_emu/project_cache.sh"
in_use() {          # <name>: a running rig, any slot, plays it
    local r p
    for r in "$PED_ROOT"/rig*/; do
        p=$(box_game_pid "$r")
        [ -n "$p" ] && kill -0 "$p" 2>/dev/null &&
            project_names "$(basename "$(cat "$r/build" 2>/dev/null)")" | grep -qx "$1" && return 0
    done
    return 1
}
case "${1:-}" in
--list)
    for d in "$PED_CACHE"/*/; do
        d=${d%/}; [ -f "$d/.complete" ] || continue
        project_copy "$d" && continue
        u=$d/.used; [ -f "$u" ] || u=$d/.complete
        echo "entry=$(basename "$d") kind=build kb=$(project_kb "$(realpath "$d")")" \
             "used=$(stat -c %Y "$u") src=$(basename "$(cat "$d/.pad_source" 2>/dev/null)")"
    done
    echo "disk=$(df -Pk "$PED_ROOT" 2>/dev/null | awk 'NR==2 {print $4, $2}')" ;;
--drop)
    shift; n=0
    for e in "$@"; do
        case "$e" in */*|.|..|"") echo "not a cache entry: $e" >&2; continue ;; esac
        [ -d "$PED_CACHE/$e" ] || continue
        if in_use "$e"; then echo "refused=$e in use"; continue; fi
        project_drop "$PED_CACHE/$e"
        rm -rf --one-file-system "$PED_CACHE/$e" && { echo "dropped $e"; n=$((n + 1)); }
    done
    echo "dropped=$n" ;;
*) echo "usage: cache.sh --list | --drop <name>..." >&2; exit 2 ;;
esac
