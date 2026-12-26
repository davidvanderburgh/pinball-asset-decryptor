#!/bin/bash
# ctl.sh <command...> | --stream - apctl.py for callers that can only run
# bash scripts (the app's rig_cmd, the switch window's pipe).
. "$(dirname "$0")/appath.sh"
exec python3 "$(dirname "$0")/apctl.py" --slot "${PAD_SLOT:-0}" "$@"
