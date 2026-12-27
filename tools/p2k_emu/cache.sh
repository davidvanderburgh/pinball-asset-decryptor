#!/bin/bash
# cache.sh --list | --drop <name>... - the laid-out chip sets, for the app's list
# of what the emulators keep on disk.
. "$(dirname "$0")/p2kpath.sh"
in_use() {          # <name>: a running rig, any slot, plays it
    local r p
    for r in "$P2K_ROOT"/rig*/; do
        p=$(cat "$r/game.pid" 2>/dev/null)
        [ -n "$p" ] && kill -0 "$p" 2>/dev/null &&
            [ "$(basename "$(cat "$r/build" 2>/dev/null)")" = "$1" ] && return 0
    done
    return 1
}
case "${1:-}" in
--list)
    for d in "$P2K_CACHE"/*/; do
        d=${d%/}; [ -f "$d/.complete" ] || continue
        u=$d/.used; [ -f "$u" ] || u=$d/.complete
        echo "entry=$(basename "$d") kind=build kb=$(du -sk "$(realpath "$d")" | cut -f1)" \
             "used=$(stat -c %Y "$u") src=$(basename "$(cat "$d/.pad_source" 2>/dev/null)")"
    done
    echo "disk=$(df -Pk "$P2K_ROOT" 2>/dev/null | awk 'NR==2 {print $4, $2}')" ;;
--drop)
    shift; n=0
    for e in "$@"; do
        case "$e" in */*|.|..|"") echo "not a cache entry: $e" >&2; continue ;; esac
        [ -d "$P2K_CACHE/$e" ] || continue
        if in_use "$e"; then echo "refused=$e in use"; continue; fi
        rm -rf --one-file-system "$P2K_CACHE/$e" && { echo "dropped $e"; n=$((n + 1)); }
    done
    echo "dropped=$n" ;;
*) echo "usage: cache.sh --list | --drop <name>..." >&2; exit 2 ;;
esac
