#!/bin/bash
# prepare.sh <game.fun> - decrypt a BoF update file into the build cache and
# print the game binary's path.  The passphrase comes in BOF_PASS (the app
# knows it per title; it is never written to disk or a command line).
#
#   stdout:  progress <0-100>   while decrypting (repeatable)
#            binary=<path>      last line on success
#   exit:    0 ok, 2 bad args, 3 no space, 4 decrypt failed, 5 no binary,
#            6 the disk image reader's python3-zstandard is missing
#
# A build is cached by the .fun's size + mtime, so emulating the same file
# again starts at once, and a rebuilt mod (new mtime) is never confused with
# the old one.  The app's Extract and Write keep their unpacks here too and use
# this one's (bofstore.py, PAD-2409).  The app's limit on unpacked games
# (core/space_keeper.py) says how many stay; BOF_CACHE_KEEP=n, when set, keeps
# n at most.  The .fun itself is only ever read.
set -u
. "$(dirname "$0")/bofpath.sh"
FUN=${1:-}
[ -f "$FUN" ] || { echo "prepare.sh: no such file: $FUN" >&2; exit 2; }
DDI=0       # Bon Jovi's update is a disk image, not a GPG file: no passphrase (bofddi.py)
python3 "$BOF_TOOLS/bofddi.py" is "$FUN" 2>/dev/null && DDI=1
[ $DDI = 1 ] || [ -n "${BOF_PASS:-}" ] || { echo "prepare.sh: BOF_PASS not set" >&2; exit 2; }
store() { BOF_ROOT="$BOF_ROOT" python3 "$BOF_TOOLS/bofstore.py" "$@"; }

size=$(stat -c %s "$FUN")
DEST=$(store folder --fun "$FUN")
[ -n "$DEST" ] || { echo "prepare.sh: cannot read $FUN" >&2; exit 2; }
mkdir -p "$BOF_CACHE"

find_bin() { find "$1" -maxdepth 2 -name '*.x86_64' -type f 2>/dev/null | head -1; }

# The playfield drawing for the switch window (pfart.py), cached with the
# build.  Best effort: a build without one still runs.
art() {         # <build dir>
    { [ -e "$1/pfart.webp" ] || [ -e "$1/pfart.png" ]; } && return 0
    python3 "$BOF_TOOLS/pfart.py" "$(find_bin "$1")" "$1/pfart.webp" \
        > /dev/null 2> "$1/pfart_error.txt" || true
}

if [ -f "$DEST/.complete" ]; then
    touch "$DEST/.complete"
    art "$DEST"         # a build unpacked before the switch window existed
    echo "binary=$(find_bin "$DEST")"
    exit 0
fi

# Room for this one (the unpacked game is under twice the .fun): the oldest
# idle builds go when there is none, never one a live rig is running.
need=$(( size / 10 * 18 ))
[ $DDI = 1 ] && need=$size      # one program out of it, smaller than the .fun
if ! store room --need "$need" --builds "${BOF_CACHE_KEEP:-0}"; then
    free_kb=$(df -Pk "$BOF_CACHE" | awk 'NR==2 {print $4}')
    echo "prepare.sh: need $((need / 1073741824 + 1)) GB free in $BOF_CACHE, have $((free_kb / 1048576)) GB" >&2
    exit 3
fi

TMP="$DEST.$$.partial"
rm -rf "$TMP"; mkdir -p "$TMP"
if [ $DDI = 1 ]; then
    python3 "$BOF_TOOLS/bofddi.py" unwrap "$FUN" "$TMP"; rc=$?
    [ $rc = 0 ] || { rm -rf "$TMP"; exit $rc; }     # 7: python3-zstandard is missing
else
( set -o pipefail      # gpg finds a damaged file at its end, after tar is happy
  gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-fd 3 \
      --decrypt "$FUN" 3<<<"$BOF_PASS" | tar -xz -C "$TMP" 2>/dev/null ) &
job=$!
last=-1
while kill -0 $job 2>/dev/null; do
    got=$(du -sb "$TMP" 2>/dev/null | cut -f1)
    pct=$(( ${got:-0} * 100 / size )); [ $pct -gt 99 ] && pct=99
    [ $pct -ne $last ] && echo "progress $pct" && last=$pct
    sleep 1
done
wait $job; rc=$?
if [ $rc -ne 0 ]; then
    rm -rf "$TMP"
    echo "prepare.sh: could not decrypt $FUN (wrong title or damaged file)" >&2
    exit 4
fi
fi
bin=$(find_bin "$TMP")
if [ -z "$bin" ]; then
    rm -rf "$TMP"
    echo "prepare.sh: $FUN holds no game binary (*.x86_64)" >&2
    exit 5
fi
# What the archive gave, noted before anything below changes it.
# (Not for a disk image: Extract wants all of its programs, this is one.)
[ $DDI = 1 ] || store stamp --fun "$FUN" --dir "$TMP" || true
chmod 755 "$bin"
echo "progress 99"
art "$TMP"
chmod -R a+rX "$TMP"
if [ -f "$DEST/.complete" ]; then
    rm -rf "$TMP"       # a Write kept the same game meanwhile
else
    rm -rf "$DEST"
    touch "$TMP/.complete"
    mv "$TMP" "$DEST"
fi
store trim --fun "$FUN" > /dev/null 2>&1
echo "progress 100"
echo "binary=$(find_bin "$DEST")"
