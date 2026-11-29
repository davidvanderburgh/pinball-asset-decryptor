#!/bin/bash
# build.sh [out] - the checked-in padvm_fast.so (developers only: the app ships the .so beside this script).
# The engine and its drawing backend are linked in (core/video_mode/engine: vm_engine.c, vm_host.c), with
# their symbols hidden; only the hooks are the game's. Like tools/bof_emu/build.sh it must load on any glibc
# the game loads on (Labyrinth needs 2.33), so after linking no symbol may ask for a version past GLIBC_2.34.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
ENG=$HERE/../../pinball_decryptor/core/video_mode/engine
OUT=${1:-$HERE/padvm_fast.so}
command -v gcc >/dev/null || { echo "build.sh: no gcc (apt-get install -y build-essential)" >&2; exit 4; }
gcc -shared -fPIC -O2 -std=gnu11 -Wall -Wno-unused-parameter -Wno-misleading-indentation -D_FORTIFY_SOURCE=0 -fno-stack-protector \
    -fvisibility=hidden -I"$ENG" -o "$OUT.tmp" "$HERE/padvm_fast.c" "$ENG/vm_engine.c" "$ENG/vm_host.c" \
    -ldl -lpthread -lm
BAD=$(objdump -T "$OUT.tmp" | grep -oE 'GLIBC_2\.[0-9]+' | sort -uV | awk -F. '$2 > 34' || true)
if [ -n "$BAD" ]; then
    echo "build.sh: padvm_fast.so needs a glibc newer than 2.34: $BAD" >&2
    objdump -T "$OUT.tmp" | grep -E "$(echo $BAD | tr ' ' '|')" >&2
    rm -f "$OUT.tmp"; exit 5
fi
strip --strip-unneeded "$OUT.tmp"
mv -f "$OUT.tmp" "$OUT"
# the sources it was built from, carriage returns dropped (a Windows checkout has them):
# tests/test_pad1677_other_makers.py fails when a source changed without a rebuild
cat "$HERE/padvm_fast.c" "$ENG/vm_engine.h" "$ENG/vm_engine.c" "$ENG/vm_host.c" | tr -d '\r' | sha256sum | cut -d" " -f1 > "$OUT.sha"
echo "built $OUT ($(stat -c%s "$OUT") bytes); exports: $(objdump -T "$OUT" | awk '$2 ~ /g/ && $4 == ".text" {print $7}' | sort | tr '\n' ' ')"
