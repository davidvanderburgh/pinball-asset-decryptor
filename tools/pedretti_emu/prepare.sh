#!/bin/bash
# prepare.sh <update.zip> - unpack a Tales of the Arabian Nights update into the build cache the rig runs from.
#
#   stdout:  progress N, then build=<path> as the last line on success
#   exit:    0 ok, 2 bad arguments, 3 no space, 4 not a game this rig runs, 5 unpacking failed
#
# The zip holds all the game needs: update/pp, update/version.json, update/andata/{dtt,i2c,usb}.so.  The build is named
# after the zip and keyed by its size and time, so the same zip starts at once the next time.
#   <build>/update/     the zip's folder            <build>/names.json    the program's switch / coil names
set -u
. "$(dirname "$0")/pedpath.sh"
ZIP=${1:-}
[ -n "$ZIP" ] && [ -f "$ZIP" ] || { echo "usage: prepare.sh <update.zip>" >&2; exit 2; }

name=$(basename "$ZIP" .zip | tr -c 'A-Za-z0-9_\n-' '_')
key=$(stat -c '%s-%Y' "$ZIP" | md5sum | cut -c1-8)
DEST=$PED_CACHE/$name-$key
# One start unpacks at a time; a second one of the same update waits and finds it done.  Two at once shared the .tmp
# folder and left a copy with files missing that every later start trusted (PAD-2805).
mkdir -p "$PED_CACHE"
exec 9<"$PED_CACHE"
flock -w 3600 9 || { echo "prepare.sh: another start is still unpacking" >&2; exit 3; }
if [ -f "$DEST/.complete" ]; then
    touch "$DEST/.complete"
    echo "build=$DEST"
    exit 0
fi
need=$(python3 "$PED_TOOLS/totan.py" size "$ZIP") || exit 4
free=$(df -Pk "$PED_CACHE" | awk 'NR==2 {print $4}')
if [ "$free" -lt $((need / 1024 + 65536)) ]; then
    echo "prepare.sh: need about $((need / 1048576 + 64)) MB free in $PED_CACHE, have $((free / 1024)) MB" >&2
    exit 3
fi
rm -rf "$DEST.tmp"
mkdir -p "$DEST.tmp"
python3 "$PED_TOOLS/totan.py" unpack "$ZIP" "$DEST.tmp"; rc=$?
[ "$rc" = 0 ] || { rm -rf "$DEST.tmp"; exit "$rc"; }
echo "$ZIP" > "$DEST.tmp/.pad_source"
touch "$DEST.tmp/.complete"
rm -rf "$DEST"
mv "$DEST.tmp" "$DEST" || exit 5
echo "build=$DEST"
