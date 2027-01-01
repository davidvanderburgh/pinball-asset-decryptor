#!/bin/bash
# project_kept.sh <rig>[,<rig>] <key>: does this slot still have the project's game that the app made under <key>?
# Prints kept=1 or kept=0 (PAD-2770).  lay_over.py keeps the key in the game's folder.
. "$(dirname "$0")/boxrigs.sh"
for r in ${1//,/ }; do
    box_rig "$r" || exit 2
    while IFS= read -r c; do
        for f in "$c"/*"~project$BOX_SLOT/.pad_project"; do
            [ -f "$f" ] && [ "$(cat "$f")" = "${2:-none}" ] && { echo kept=1; exit 0; }
        done
    done <<< "$R_CACHE"
done
echo kept=0
