#!/bin/bash
# bootshot.sh - the game's screen as it is now, as a PNG on standard output
# (PAD-2348: the Emulate tab's picture while the game boots).
#
# glshot.sh does the work; this only gives its answer without a file outside
# the rig, so the same command serves WSL, a Linux desktop and the Mac's box.
# Exit 1 with nothing written when no run is up or the renderer is not drawing.
. "$(dirname "$0")/padpath.sh"
timeout 6 bash "$(dirname "$0")/glshot.sh" >/dev/null 2>&1 || exit 1
exec cat "$ROOT/dump/glshot.png"
