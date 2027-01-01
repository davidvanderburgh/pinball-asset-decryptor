#!/bin/bash
# playtail.sh - follow what the running Spike 1 game plays (PAD-2754), for the app's Sound and video log:
# tools/ap_emu/playtail.py on this rig's work folder. The app closes its stdin to end it.
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/prereqs.sh"
s1_paths
exec python3 -u "$HERE/../ap_emu/playtail.py" spike1
