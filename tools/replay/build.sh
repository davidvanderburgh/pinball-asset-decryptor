#!/bin/bash
# Rebuild the checked-in padspeed_x86_64.so and soundturn_x86_64.so (developers only: they ship beside this script), into
# another folder with build.sh <folder>.
# The games' own systems are old (American Pinball's and Jersey Jack's glibc is 2.24 to 2.31),
# so it proves no symbol asks for a glibc newer than 2.17.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
command -v gcc >/dev/null || { echo "build.sh: no gcc (apt-get install -y build-essential)" >&2; exit 4; }
build() {
    local OUT=$2 BAD
    gcc -shared -fPIC -O2 -std=gnu17 -Wall -D_FORTIFY_SOURCE=0 -fno-stack-protector -static-libgcc \
        -Wl,-soname,$1.so -o "$OUT.tmp" "$HERE/$1.c" -ldl
    BAD=$(objdump -T "$OUT.tmp" | grep -oE 'GLIBC_2\.[0-9.]+' | sort -uV | awk -F. '$2 > 17' || true)
    if [ -n "$BAD" ]; then
        echo "build.sh: $1 needs a glibc newer than 2.17: $BAD" >&2
        rm -f "$OUT.tmp"
        exit 5
    fi
    strip --strip-unneeded "$OUT.tmp"
    mv -f "$OUT.tmp" "$OUT"
    echo "built $OUT ($(stat -c%s "$OUT") bytes); glibc versions: $(objdump -T "$OUT" | grep -oE 'GLIBC_2\.[0-9.]+' | sort -uV | tr '\n' ' '); needs: $(objdump -p "$OUT" | awk '/NEEDED/{printf "%s ", $2}')"
}
for so in padspeed soundturn; do build $so "${1:-$HERE}/${so}_x86_64.so"; done
