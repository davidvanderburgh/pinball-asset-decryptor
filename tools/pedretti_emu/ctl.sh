#!/bin/bash
# ctl.sh <request...> | --stream - the running game's switches, lamps, coils,
# balls and pause (cgcboard.py lists the requests).
. "$(dirname "$0")/pedpath.sh"
exec python3 "$(dirname "$0")/../cgc_emu/cgcboard.py" --rig pedretti --slot "${PAD_SLOT:-0}" "$@"
