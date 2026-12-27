#!/bin/bash
# ctl.sh <request...> | --stream - the running game's switches, coils, balls
# and pause (ballminder.py lists the requests).
. "$(dirname "$0")/p2kpath.sh"
exec python3 "$P2K_TOOLS/ballminder.py" --ask "$P2K_RIG" "$@"
