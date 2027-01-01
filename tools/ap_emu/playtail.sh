#!/bin/bash
# playtail.sh <rig> - follow what the running game plays (PAD-2754): playtail.py on PAD_SLOT's rig. The app reads its
# lines for the Sound and video log, and closes its stdin to end it.
S=$(cd "$(dirname "$0")" && pwd)
exec python3 -u "$S/playtail.py" "$@"
