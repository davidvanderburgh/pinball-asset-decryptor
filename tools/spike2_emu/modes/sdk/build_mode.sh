#!/bin/bash
# build_mode.sh - compile one or more modes into the mode.so a machine preloads (item 134).
#
#   build_mode.sh -o mode.so my_mode.c [another_mode.c ...]
#   build_mode.sh -p -o probe.so call_probe.c      a porting instrument: no runtime
#   build_mode.sh -k DIR -o mode.so ...            keep each file's compiled object in DIR and take
#                                                  it from there while what it is made of is the same
#   build_mode.sh -l -o mode.so ...                Try it's own build: its blocks modes can be changed
#                                                  while the game runs (PAD-2704). Never a card's
#   build_mode.sh -s BASE.so -o one.so mode.c      one changed blocks mode by itself, for the game that
#                                                  runs BASE.so (built with -l). Exit 4 = BASE.so lacks
#                                                  something it needs: the game has to start again
#
# Every mode on a card goes into ONE object with the runtime: it installs each hook once
# and keeps our modes to one at a time. Needs only arm-linux-gnueabihf-gcc (the app's
# PAD-Runtime distro has it). Nothing is linked against a libc: the handful of libc calls
# the runtime makes resolve from the game's own libc when the object loads.
set -euo pipefail
SDK=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
OUT=
ARCH=arm
KEEP=
RUNTIME=$SDK/pad_mode_runtime.c
LIVE=
BASE=
while getopts "o:pa:k:ls:" opt; do
    case $opt in
        o) OUT=$OPTARG ;;
        p) RUNTIME= ;;
        a) ARCH=$OPTARG ;;
        k) KEEP=$OPTARG ;;
        l) LIVE=1 ;;
        s) LIVE=1; BASE=$OPTARG; RUNTIME= ;;
        *) echo "usage: build_mode.sh [-a arm|a64] [-k DIR] -o mode.so mode.c [mode.c ...]" >&2; exit 2 ;;
    esac
done
shift $((OPTIND - 1))
[ -n "$OUT" ] && [ $# -ge 1 ] || { echo "usage: build_mode.sh [-a arm|a64] [-k DIR] -o mode.so mode.c [mode.c ...]" >&2; exit 2; }
# PAD-1269: the object is built for the machine's CPU. Spike 2 is 32-bit ARM (the default:
# arm-linux-gnueabihf-gcc, hard-float); Spike 3 is 64-bit ARM (-a a64: aarch64-linux-gnu-gcc,
# which tools/spike3_emu/xgcc.sh unpacks from its pinned kit, CC overriding this default).
# PAD-1273: the runtime prints a 64-bit address through PMA ("lx" on a64), so a64 builds with
# -Werror=format: a log line that would cut an address to 32 bits fails the build.
# PAD-1295: a64 with no CC takes the pinned aarch64 kit tools/spike3_emu/xgcc.sh unpacks (once)
if [ "$ARCH" = a64 ] && [ -z "${CC:-}" ] && [ -f "$SDK/../../../spike3_emu/xgcc.sh" ]; then
    CC=$(bash "$SDK/../../../spike3_emu/xgcc.sh") || { echo "build_mode.sh: no aarch64 compiler (xgcc.sh, above)" >&2; exit 1; }
fi
case $ARCH in
    arm) CC=${CC:-arm-linux-gnueabihf-gcc}; ARCHFLAGS="-marm -mfloat-abi=hard"; ARCHWARN=""; NM=${NM:-${CC%gcc}nm} ;;
    a64) CC=${CC:-aarch64-linux-gnu-gcc};   ARCHFLAGS="";                       ARCHWARN="-Werror=format"
         # PAD-1295: the pinned kit's s3cc has its nm beside it (s3nm); a system cross gcc its prefix's
         if [ -z "${NM:-}" ]; then
             case $CC in */s3cc) NM=${CC%s3cc}s3nm ;; *gcc*) NM=${CC%gcc*}nm ;; *) NM=aarch64-linux-gnu-nm ;; esac
         fi ;;
    *)   echo "build_mode.sh: unknown -a $ARCH (arm or a64)" >&2; exit 2 ;;
esac
command -v "$CC" >/dev/null || { echo "build_mode.sh: $CC not found" >&2; exit 1; }
# -funwind-tables (PAD-381): the game ENDS a process by throwing a C++ exception through its stack
# (do_stack_unwind_exception_t), at a tilt or the end of a ball. A frame of ours on that stack - the
# runtime's magnet grab runs as a game process - must carry unwind tables, or the unwind stops there
# and the game aborts ("terminate called ..."). They cost a few bytes a function and change no code.
CFLAGS="-std=gnu17 $ARCHFLAGS -fno-stack-protector -fPIC -fvisibility=hidden -O2 -funwind-tables
    -Wall -Wextra -Wno-unused-parameter -Werror=implicit-function-declaration $ARCHWARN"
# PAD-2704: what the modes share (their weak globals) is exported too, so a mode loaded into the running game
# uses the ones that are there
if [ -n "$LIVE" ]; then
    CFLAGS="$CFLAGS -DPM_LIVE -Dvisibility(x)=visibility(\"default\")"
    [ -z "$BASE" ] || CFLAGS="$CFLAGS -DPM_LIVE_SWAP"
fi
# PAD-2277: every file is compiled once, to its own object, up to 8 at a time, and the objects are linked
# in the order given: the same bytes as one gcc command over all of them, which took a minute on a card
# with 25 code modes. With -k an object is kept under the digest of the file as the preprocessor hands it
# over (so every header it reads counts), the flags and the compiler: one edited mode compiles that mode.
# A file that pulls bytes in behind the preprocessor's back (.incbin) is never kept.
objs=$(mktemp -d)
trap 'rm -rf "$objs"' EXIT
[ -z "$KEEP" ] || mkdir -p "$KEEP" 2>/dev/null || KEEP=
CCID=
[ -z "$KEEP" ] || CCID=$("$CC" --version 2>/dev/null | sed -n 1p) || :
build_one() {   # build_one <n> <source>: $objs/<n>.o, what gcc said in <n>.err, <n>.ok when it built
    local o=$objs/$1.o key= tmp
    if [ -n "$KEEP" ] && "$CC" $CFLAGS -I"$SDK" -E -o "$objs/$1.i" "$2" 2>/dev/null \
            && ! grep -q '\.incbin' "$objs/$1.i"; then
        key=$( { echo "1 $CC $CCID $CFLAGS"; cat "$objs/$1.i"; } | sha256sum | cut -d' ' -f1)
        if [ -s "$KEEP/$key.o" ] && cp "$KEEP/$key.o" "$o" 2>/dev/null; then
            cp "$KEEP/$key.err" "$objs/$1.err" 2>/dev/null || :
            touch -c "$KEEP/$key.o" "$KEEP/$key.err" 2>/dev/null || :
            : > "$objs/$1.ok"; return 0
        fi
    fi
    "$CC" $CFLAGS -I"$SDK" -c -o "$o" "$2" 2> "$objs/$1.err" || return 0
    : > "$objs/$1.ok"
    : > "$objs/$1.new"
    if [ -n "$key" ]; then
        tmp=$KEEP/$key.$$.$1.part
        { [ ! -s "$objs/$1.err" ] || { cp "$objs/$1.err" "$tmp" && mv -f "$tmp" "$KEEP/$key.err"; }
          cp "$o" "$tmp" && mv -f "$tmp" "$KEEP/$key.o"; } 2>/dev/null || rm -f "$tmp" 2>/dev/null || :
    fi
}
JOBS=$(nproc 2>/dev/null || echo 2)
[ "$JOBS" -le 8 ] || JOBS=8
k=0
all=()
for src in ${RUNTIME:+"$RUNTIME"} "$@"; do
    k=$((k + 1))
    n=$(printf %04d "$k")
    all+=("$n")
    while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n || :; done
    build_one "$n" "$src" &
done
wait
failed=
for n in "${all[@]}"; do
    [ ! -s "$objs/$n.err" ] || cat "$objs/$n.err" >&2
    [ -e "$objs/$n.ok" ] || failed=1
done
[ -z "$failed" ] || exit 1
linked=()
for n in "${all[@]}"; do linked+=("$objs/$n.o"); done
"$CC" -std=gnu17 $ARCHFLAGS -fPIC -shared -nostdlib -Wl,-soname,mode.so -o "$OUT" "${linked[@]}" -lgcc
# Undefined symbols are resolved from the game's libc when the object loads - so a
# misspelt pm_ call would only fail on the machine. Refuse that here, and refuse the libc
# calls that break the rules (MODE_SDK.md, rule 2): allocation, threads, sleeping, stdio,
# processes. Plain string and memory calls (strlen, memcpy...) are fine - gcc emits some
# on its own - and resolve from the game's libc.
# (NM is set per machine above: Spike 2's is ${CC%gcc}nm, as it always was)
if command -v "$NM" >/dev/null; then
    undefined=$("$NM" -D --undefined-only "$OUT" | awk '{print $NF}' | sed 's/@.*//')
    missing=$(echo "$undefined" | grep -E '^pm_' || true)
    if [ -n "$BASE" ]; then              # PAD-2704: the running game's object has them, or it has to start again
        lacks=$(echo "$undefined" | grep -E '^(pm|pad)_' \
                | grep -vxF -f <("$NM" -D --defined-only "$BASE" | awk '{print $NF}' | sed 's/@.*//') || true)
        if [ -n "$lacks" ]; then
            rm -f "$OUT"
            echo "build_mode.sh: the running game's modes were built without: $(echo $lacks)" >&2
            exit 4
        fi
        missing=
    fi
    # PAD-2181: nor a function of the runtime's own that this machine's build leaves out (declared for both layers,
    # defined only inside the other's #if: the 64-bit object called prc_readable, unresolved, from PAD-2078 on)
    if [ -n "${RUNTIME:-}" ]; then
        for sym in $undefined; do
            if grep -qE "^static [^=;(]*[ *]${sym}\(" "$RUNTIME"; then missing="$missing $sym"; fi
        done
    fi
    # PAD-1295: the 64-bit runtime allocates the game's C++ strings itself (std_string, PAD-1284),
    # and PAD-1789: the 32-bit one has its own malloc and free (they count each mode's allocations),
    # so the rule is checked on the modes' own objects, the runtime's (the first) left out. The
    # missing-pm_ check still reads the whole object.
    ruled=$undefined
    if [ -n "${RUNTIME:-}" ]; then
        ruled=$("$NM" --undefined-only "${linked[@]:1}" | awk 'NF {print $NF}' | grep -v ':$' | sed 's/@.*//' | sort -u)
    fi
    banned=$(echo "$ruled" | grep -E '^(malloc|calloc|realloc|free|posix_memalign|memalign|valloc|_Zn[wa]|_Zd[la]|pthread_|sleep|usleep|nanosleep|select|poll|epoll_|f?printf|puts|fopen|fread|fwrite|fclose|system|popen|fork|exec|wait|signal|sigaction)' || true)
    if [ -n "$missing" ] || [ -n "$banned" ]; then
        rm -f "$OUT"
        [ -n "$missing" ] && echo "build_mode.sh: these pad_mode calls do not exist: $(echo $missing)" >&2
        [ -n "$banned" ] && echo "build_mode.sh: a mode may not call these inside the game (MODE_SDK.md rule 2): $(echo $banned)" >&2
        exit 1
    fi
    echo "libc calls it will resolve from the game: $(echo $undefined)"
fi
made=$(find "$objs" -name '*.new' | wc -l)
echo "compiled $made of ${#all[@]} files"
echo "built $OUT ($(stat -c %s "$OUT") bytes) from: $*"
