#!/bin/bash
# project.sh <ISO> <out.json>: what this rig already has of a project's changes (PAD-2785).
#
# The app asks before it prepares a start, so that only files changed since the
# last one are made again.  The kept copy of the game has to be there first, so
# a first start restores it here.  <out.json> gets {path in the game: key}.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
bash "$HERE/mount.sh" --root-only "${1:?ISO}" || exit 3
export JJP_ISO=$1
. "$HERE/padpath.sh"
python3 "$HERE/layer.py" have --layer "$JJP_BASE/edits$JJP_SLOT" > "${2:?out}"
