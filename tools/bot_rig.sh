#!/bin/bash
# bot_rig.sh - the Linux side of the bot's extra games (PAD-2664, core/mode_bot_fleet.py).
#
#   bot_rig.sh room [PORT]      "room CORES FREE_MB": what this Linux has for games. No cores when the game that runs
#                               listens on PORT, which a second one would need too
#   bot_rig.sh leash SCRIPT...  waits until stdin ends, then runs SCRIPT with its arguments: the game's own stop script.
#                               The app holds the other end, so the game goes whichever way the app does
#   bot_rig.sh settings FROM    Spike 2: the rig PAD_SLOT gets rig FROM's game settings (its NVRAM), so every game of one
#                               report plays by the same ones. Before the game starts, as root
#   bot_rig.sh settings3 FROM TO    the same on Spike 3, whose rigs are numbered folders; clears TO's old controls
set -u
case "${1:-}" in
    room)
        if [ -n "${2:-}" ] && awk -v p=":$(printf '%04X' "$2")\$" '$4 == "0A" && $2 ~ p {f=1} END {exit !f}' /proc/net/tcp; then
            echo "room 0 0"; exit 0
        fi
        echo "room $(nproc) $(awk '/^MemAvailable:/ {print int($2 / 1024)}' /proc/meminfo)" ;;
    settings)
        root_of() { PAD_SLOT=$1 PAD_ROOT= PAD_TABLES= PAD_STAGE= PAD_LOGDIR= PAD_CARDS= bash -c '. "$0"; echo "$ROOT"' "$HERE/spike2_emu/padpath.sh"; }
        HERE=$(cd "$(dirname "$0")" && pwd)
        to=$(root_of "${PAD_SLOT:?}") from=$(root_of "${2:?}")
        [ -n "$to" ] && [ -n "$from" ] && [ "$to" != "$from" ] && [ -d "$to/data" ] || { echo "bot_rig: no rig $PAD_SLOT"; exit 1; }
        [ -d "$from/data/nv" ] || exit 0            # nothing was ever set there
        rm -rf "$to/data/nv" "$to"/data/nvram-*.bin
        cp -a "$from/data/nv" "$to/data/" && cp -a "$from"/data/nvram-*.bin "$to/data/" 2>/dev/null || true ;;
    settings3)
        S=${PAD_S3_ROOT:-/var/tmp/pad-s3}
        [ "${2:?}" != "${3:?}" ] || exit 0
        # the last run's controls: the bot's helper would take them for the new game's, and play nothing
        (cd "$S/slot$3" 2>/dev/null && rm -f speed nodesw switches.json balls.json)
        [ -d "$S/slot$2/data.up/nv" ] || exit 0
        mkdir -p "$S/slot$3/data.up" && rm -rf "$S/slot$3/data.up/nv" && cp -a "$S/slot$2/data.up/nv" "$S/slot$3/data.up/" ;;
    leash)
        shift
        trap '' HUP INT TERM
        cat > /dev/null
        # the app may be gone: nobody reads what the stop says, and its session ends under it
        exec setsid -w bash "$@" < /dev/null > /dev/null 2>&1 ;;
    *)  sed -n '2,10p' "$0"; exit 2 ;;
esac
