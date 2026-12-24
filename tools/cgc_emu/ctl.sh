#!/bin/bash
# ctl.sh <request...> | --stream - the running game's switches, lamps, coils,
# balls and pause (cgcboard.py lists the requests).
exec python3 "$(dirname "$0")/cgcboard.py" --rig cgc --slot "${PAD_SLOT:-0}" "$@"
