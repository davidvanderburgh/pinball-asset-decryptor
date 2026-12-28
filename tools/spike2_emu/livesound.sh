#!/bin/bash
# livesound.sh <card path> <offset> <skip> <played> <file> [<offset> ...] - hand a RUNNING game new packed
# audio for sounds of its bank, "on the fly" (PAD-2597). Needs root (it writes into the game's memory).
#
#   livesound.sh /godzilla_pro/image.bin 1667843309 0 265000 /mnt/c/.../new.body
#
# In place, like livescene.sh and for its reasons; livesound.py says why the file alone is not enough.
# Each range written is listed in override.live, and overrides.sh puts the set's own bytes back there
# before the next Start trusts the stage.
#
# Exit 0 written; 2 bad arguments; 3 no running game has this bank; 4 the write failed; 5 the bank is
# written but the game's memory is not.
set -u

SELF=$(cd "$(dirname "$0")" && pwd)
. "$SELF/padpath.sh"
STAGE=${PAD_SLOTDIR:-$PAD_HOME}/override
LIVE=${PAD_SLOTDIR:-$PAD_HOME}/override.live

REL=${1:-}; REL=${REL#/}
shift
[ -n "$REL" ] && [ $# -ge 4 ] && [ $(($# % 4)) = 0 ] \
    || { echo "[live] usage: livesound.sh <card path> <offset> <skip> <played> <file> ..." >&2; exit 2; }
case $REL in *..*) echo "[live] refusing $REL" >&2; exit 2 ;; esac
DST=$STAGE/$REL
# not laid out yet: the app waits on these words and asks again
[ -f "$DST" ] || { echo "[live] no running game has a changed $REL yet" >&2; exit 3; }
# a game still starting works its table of sounds out from the bank: new bytes under that would
# move the rows of the sounds after them
if [ "$(bash "$SELF/status.sh" 2>/dev/null </dev/null | sed -n 's/^state=//p' | head -1)" = booting ]; then
    echo "[live] no running game has $REL open yet: it is still starting" >&2
    exit 3
fi
while [ $# -gt 0 ]; do
    for n in "$1" "$2" "$3"; do
        case $n in ''|*[!0-9]*) echo "[live] bad number $n" >&2; exit 2 ;; esac
    done
    [ -s "$4" ] || { echo "[live] no file $4" >&2; exit 2; }
    LINE="range $1 $(stat -L -c %s "$4") $REL"
    # listed before it is written: a write that dies half way is still put back
    grep -qxF "$LINE" "$LIVE" 2>/dev/null || printf '%s\n' "$LINE" >> "$LIVE"
    pad_give_back "$LIVE"
    python3 "$SELF/livesound.py" "$DST" "$1" "$2" "$3" "$4" || exit $?
    shift 4
done
