#!/bin/bash
# Build the hardware shim.
#
# THE GLIBC TRAP.  The obvious `gcc -shared -o shim.so shim.c -ldl -lrt` builds
# against the WSL HOST's glibc (2.39 on Ubuntu 24.04) and the resulting .so is
# then refused by the game, whose image is Ubuntu 21.10 with glibc 2.34:
#
#     ./game: /lib/x86_64-linux-gnu/libc.so.6: version `GLIBC_2.38' not found
#             (required by /tmp/jjphwshim.so)
#
# glibc 2.38 introduced the __isoc23_* redirects (strtol and friends), so even
# trivial C picks up a too-new symbol version.  The fix is the one PAD's own
# decrypt pipeline already uses (plugins/jjp/pipeline.py::_phase_compile):
# compile with the host compiler, then link -nostdlib directly against the
# CHROOT's libc.so.6, which pins every symbol to the image's versions.
#
# NEVER rebuild while a run is live: overwriting a .so under a mapped process
# can kill it with SIGBUS.  We ask first and refuse rather than risk it - the
# Spike 2 rig learned that one the expensive way.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/padpath.sh"
. "$HERE/../spike2_emu/prebuilt.sh"

# jjp_game_count() excludes ZOMBIES; a raw `pgrep -c -x game` counts the
# <defunct> game processes that always linger after a stop (the game spawns
# three processes and leaves zombies behind).  Counting those made build.sh
# refuse EVERY rebuild - which is exactly how a stale old-ABI daemon kept
# running against a new UI, so start/switches/LEDs all silently broke.
LIVE=$(jjp_game_count)
if [ "$LIVE" != "0" ] && [ "${1:-}" != "--force" ]; then
    echo "build.sh: $LIVE game process(es) live - refusing to rebuild." >&2
    echo "  Overwriting a mapped .so can SIGBUS the game.  Stop it first:" >&2
    echo "    bash $HERE/killgame.sh" >&2
    exit 2
fi

mountpoint -q "$JJP_JAIL" || { echo "build.sh: jail not mounted; run jail.sh" >&2; exit 3; }
# SHIPPED BUILT (PAD-2706): the app carries the shim and the board daemon, made from these sources
# by build_prebuilt.sh. Each is only put in place while its sources match and it suits this image
# and this Linux; otherwise it is compiled, as it always was.
need_gcc() { command -v gcc >/dev/null || { echo "build.sh: no gcc.  apt-get install -y build-essential" >&2; exit 4; }; }

OUT=${JJP_SHIM_SO:-/var/tmp/jjphwshim.so}
OBJ=$OUT.o
CHROOT_LIB="$JJP_JAIL/lib/x86_64-linux-gnu"

# Prove the pinning worked rather than assuming it.
#
# Checking only for too-new GLIBC_2.xx *version tags* is NOT enough and gave a
# false OK once already: the real failure was
#     ./game: symbol lookup error: jjphwshim.so: undefined symbol: __isoc23_strtol
# and __isoc23_strtol carries no version tag at all - the host's headers simply
# redirect strtol to a symbol the image's glibc 2.34 does not export.  So
# resolve EVERY undefined symbol against the image's own libraries instead.
# (The versions are the image's own list: a shim linked on one title must also suit an older one.)
check_shim() {      # <shim>
    local so=$1
    HASVER=$(objdump -p "$CHROOT_LIB/libc.so.6" 2>/dev/null | grep -oE 'GLIBC_2\.[0-9.]+' | sort -u)
    BADVER=$(objdump -T "$so" 2>/dev/null | grep -oE 'GLIBC_2\.[0-9.]+' | sort -u | grep -vxF "$HASVER")
    if [ -n "$BADVER" ]; then
        echo "FAIL: shim wants symbol versions newer than the image's glibc:" >&2
        echo "$BADVER" >&2
        return 5
    fi

    # The libraries it links to first (well under a second), and every other one in the image only
    # for what those do not have (matched by *UND* anywhere on the line: its column moves with the
    # symbol's flags, and a test on column 4 saw only the weak ones, so this check passed anything): reading all of them took 4 s, longer than the build it checks.
    MISSING=$(objdump -T "$so" 2>/dev/null | awk '/[*]UND[*]/{print $NF}' | sed 's/@.*//' | sort -u)
    for libs in "libc.so.6 libdl.so.2 librt.so.1 libpthread.so.0" "*.so.*"; do
        [ -n "$MISSING" ] || break
        # shellcheck disable=SC2086
        MISSING=$(cd "$CHROOT_LIB" && for lib in $libs; do
            objdump -T "$lib" 2>/dev/null | awk '/[*]UND[*]/{next} {print $NF}'
        done | sed 's/@.*//' | sort -u | comm -13 - <(printf '%s\n' "$MISSING"))
    done

    if [ -n "$MISSING" ]; then
        echo "FAIL: these symbols do not exist in the game image's libraries:" >&2
        for m in $MISSING; do echo "    $m" >&2; done
        echo "  The game would die with 'symbol lookup error' before main()." >&2
        echo "  Usually a newer-glibc redirect (strtol -> __isoc23_strtol etc);" >&2
        echo "  hand-roll the call instead of using the libc one." >&2
        return 6
    fi
    echo "symbol check OK: every undefined symbol resolves against the image's libs"
}

if pad_prebuilt_ok "$HERE/prebuilt" shim && command -v objdump >/dev/null \
   && check_shim "$HERE/prebuilt/jjphwshim.so" \
   && pad_prebuilt_put "$HERE/prebuilt" jjphwshim.so "$OUT"; then
    echo "installed $OUT (it ships with the app)"
else
    need_gcc
    gcc -c -fPIC -O2 -std=gnu11 -Wall -Wextra \
        -D_FORTIFY_SOURCE=0 -fno-stack-protector \
        -I"$HERE" -o "$OBJ" "$HERE/jjphwshim.c" || exit 1

    # Link against the IMAGE's libraries, not the host's.
    LIBS="$CHROOT_LIB/libc.so.6"
    for extra in libdl.so.2 librt.so.1 libpthread.so.0; do
        [ -f "$CHROOT_LIB/$extra" ] && LIBS="$LIBS $CHROOT_LIB/$extra"
    done
    # shellcheck disable=SC2086
    gcc -shared -nostdlib -o "$OUT" "$OBJ" $LIBS -lgcc || exit 1

    echo "built $OUT ($(stat -c%s "$OUT") bytes)"
    check_shim "$OUT" || exit $?
fi

# --- the CUSE daemon -------------------------------------------------------
# This one runs on the WSL HOST, not inside the jail, so it links against the
# host's libfuse3 and host glibc - none of the -nostdlib care above applies.
COUT=${JJP_CUSE_BIN:-/var/tmp/jjpcuse}
if pad_prebuilt_ok "$HERE/prebuilt" cuse && pad_prebuilt_put "$HERE/prebuilt" jjpcuse "$COUT"; then
    echo "installed $COUT (it ships with the app)"
elif pkg-config --exists fuse3 2>/dev/null; then
    need_gcc
    gcc -O2 -Wall -Wextra -I"$HERE" -o "$COUT" "$HERE/jjpcuse.c" $(pkg-config --cflags --libs fuse3) -lrt || exit 7
    echo "built $COUT ($(stat -c%s "$COUT") bytes)"
else
    echo "note: libfuse3-dev not installed - skipping jjpcuse" >&2
    echo "      apt-get install -y libfuse3-dev fuse3" >&2
fi
