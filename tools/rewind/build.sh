#!/bin/bash
# Rebuild the checked-in rwgroup_x86_64 (developers only: it ships beside this script).
# Static: it runs on whatever Linux the emulator has.  Same source, same bytes.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=${1:-$HERE/rwgroup_x86_64}
command -v gcc >/dev/null || { echo "build.sh: no gcc (apt-get install -y build-essential)" >&2; exit 4; }
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
FILES="rwproc.h rwgroup.c ../spike2_emu/padgl.h ../spike2_emu/padsw.h ../spike3_emu/s3vid.h"
for f in $FILES; do tr -d '\r' < "$HERE/$f" > "$T/${f##*/}"; done
SRC=$(cd "$T" && for f in $FILES; do cat "${f##*/}"; done | sha256sum | cut -c1-16)
(cd "$T" && gcc -static -O2 -std=gnu17 -Wall -Wno-unused-function -DRW_SRC="\"rwgroup-src-$SRC\"" -o rwgroup rwgroup.c)
strip "$T/rwgroup"
cp "$T/rwgroup" "$OUT"
echo "built $OUT ($(stat -c%s "$OUT") bytes) from $SRC"
