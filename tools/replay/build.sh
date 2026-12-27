#!/bin/bash
# Rebuild the checked-in padspeed_x86_64.so (developers only: it ships beside this script).
# The games' own systems are old (American Pinball's and Jersey Jack's glibc is 2.24 to 2.31),
# so it proves no symbol asks for a glibc newer than 2.17.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${1:-$HERE/padspeed_x86_64.so}
command -v gcc >/dev/null || { echo "build.sh: no gcc (apt-get install -y build-essential)" >&2; exit 4; }
gcc -shared -fPIC -O2 -std=gnu17 -Wall -D_FORTIFY_SOURCE=0 -fno-stack-protector -static-libgcc \
    -Wl,-soname,padspeed.so -o "$OUT.tmp" "$HERE/padspeed.c" -ldl
BAD=$(objdump -T "$OUT.tmp" | grep -oE 'GLIBC_2\.[0-9.]+' | sort -uV | awk -F. '$2 > 17' || true)
if [ -n "$BAD" ]; then
    echo "build.sh: padspeed needs a glibc newer than 2.17: $BAD" >&2
    rm -f "$OUT.tmp"
    exit 5
fi
strip --strip-unneeded "$OUT.tmp"
mv -f "$OUT.tmp" "$OUT"
echo "built $OUT ($(stat -c%s "$OUT") bytes); glibc versions: $(objdump -T "$OUT" | grep -oE 'GLIBC_2\.[0-9.]+' | sort -uV | tr '\n' ' '); needs: $(objdump -p "$OUT" | awk '/NEEDED/{printf "%s ", $2}')"
