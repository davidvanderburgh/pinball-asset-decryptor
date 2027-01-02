#!/bin/bash
# prepare.sh <chips.zip | folder> - lay a Pinball 2000 machine's chips out in the build cache the rig runs from.
#
#   stdout:  build=<path> as the last line on success
#   exit:    0 ok, 2 bad arguments, 3 no space, 4 not a whole machine's chips, 5 writing failed
#
# The build is named after the zip or folder and keyed by the size and time of what is in it, so the same chips start
# at once the next time.   <build>/<rfm|swe1>/   the chips (chipset.py)      <build>/game   which game it is
#   <build>/<game>/update/<number>/, update.txt   the game update that was with them, and its version
set -u
. "$(dirname "$0")/p2kpath.sh"
SRC=${1:-}
[ -n "$SRC" ] && [ -e "$SRC" ] || { echo "usage: prepare.sh <chips.zip | folder>" >&2; exit 2; }

name=$(basename "$SRC" .zip | tr -c 'A-Za-z0-9_\n-' '_')
LAYOUT=2                        # goes up when chipset.py lays out something new, so an old build isn't used again
key=$({ echo "$LAYOUT"; find "$SRC" -maxdepth 2 -type f -printf '%P %s %T@\n' | sort; } | md5sum | cut -c1-8)
DEST=$P2K_CACHE/$name-$key
# One start unpacks at a time; a second one of the same build waits and finds it done (PAD-2805).
mkdir -p "$P2K_CACHE"
exec 9<"$P2K_CACHE"
flock -w 3600 9 || { echo "prepare.sh: another start is still unpacking" >&2; exit 3; }
if [ -f "$DEST/.complete" ]; then
    touch "$DEST/.complete"
    echo "build=$DEST"
    exit 0
fi
mkdir -p "$P2K_CACHE"
free=$(df -Pk "$P2K_CACHE" | awk 'NR==2 {print $4}')
if [ "$free" -lt $((200 * 1024)) ]; then
    echo "prepare.sh: need about 200 MB free in $P2K_CACHE, have $((free / 1024)) MB" >&2
    exit 3
fi
rm -rf "$DEST.tmp"
mkdir -p "$DEST.tmp"
out=$(python3 "$P2K_TOOLS/chipset.py" "$SRC" "$DEST.tmp"); rc=$?
[ "$rc" = 0 ] || { rm -rf "$DEST.tmp"; exit "$rc"; }
echo "$out" | sed -n 's/^game=//p' > "$DEST.tmp/game"
echo "$SRC" > "$DEST.tmp/.pad_source"
touch "$DEST.tmp/.complete"
rm -rf "$DEST"
mv "$DEST.tmp" "$DEST" || exit 5
echo "build=$DEST"
