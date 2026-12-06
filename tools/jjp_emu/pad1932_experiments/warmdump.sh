#!/bin/bash
# Let GnR warm to attract, then dump the decrypted process to a key-free ELF.
export HOME=/home/david
REPO=/mnt/c/Users/david/Documents/development/pinball-asset-decryptor
G=/var/tmp/jjp_GunsNRoses-v03.03/root/jjpe/gen1/GunsNRoses/game
OUT=/var/tmp/GnR.free
JAIL=/var/tmp/jjp_run
WARM=${WARM:-60}

echo "warming for ${WARM}s (reach attract)..."
sleep "$WARM"

# the fat game process (renderer) rooted in the jail
best=""; bestrss=-1
for p in $(pgrep -x game 2>/dev/null); do
    [ "$(readlink /proc/$p/root 2>/dev/null)" = "$JAIL" ] || continue
    rss=$(awk '{print $2}' "/proc/$p/statm" 2>/dev/null)
    [ -n "$rss" ] || continue
    if [ "$rss" -gt "$bestrss" ]; then best=$p; bestrss=$rss; fi
done
[ -n "$best" ] || { echo "ERROR: no GnR game process in the jail"; exit 1; }
echo "fat game pid=$best rss_pages=$bestrss uptime=$(ps -o etimes= -p "$best" | tr -d ' ')s"

echo "=== unpack.py -> $OUT ==="
python3 "$REPO/tools/jjp_emu/unpack.py" --pid "$best" --elf "$G" --out "$OUT"
rc=$?
echo "unpack rc=$rc"
ls -l "$OUT" 2>/dev/null
file "$OUT" 2>/dev/null
echo "=== entry of OUT vs on-disk ==="
readelf -h "$OUT" 2>/dev/null | grep -i "entry"
readelf -h "$G" 2>/dev/null | grep -i "entry"
