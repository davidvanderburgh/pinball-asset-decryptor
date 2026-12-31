#!/bin/bash
# The Pinball Brothers boot menu, INSTALLED where mkpbmulti.py --selector-dir looks: built when it is missing or this
# checkout's sources are newer (PAD-2374, the twin of tools/ap_emu/ensureapselect.sh).
#
#   ensurepbselect.sh [--preview] [<primary .upd>] [selector dir]
#
# The menu is the DP one, `make PLATFORM=dp`: one static program that draws on the X server.  Installed flat:
#
#     <dir>/dpselect       the menu
#     <dir>/pbiosw         the button reader (one static program)
#     <dir>/pinprog, vidprog   the launcher, under both names the machine starts
#     <dir>/font.ttf       DejaVuSans-Bold (when this Linux has it)
#
# Prints the two lines the Multi-boot tab reads:
#     [selector] menu program: <dir>
#     [preview] selector: <dir>/dpselect
# and `[selector] error: <why>` (exit 1) otherwise.  --preview never builds when an installed menu is there.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
SRC=$(cd "$HERE/../spike2_emu/codeselect" && pwd)
PREVIEW=0
if [ "${1:-}" = "--preview" ]; then PREVIEW=1; shift; fi
SEL=${2:-${PB_SELECTOR_DIR:-/var/tmp/pbselect}}
BUILD=${PB_SELECTOR_BUILD:-/var/tmp/pbselect_build}
if [ -e "$BUILD" ] && [ ! -w "$BUILD" ]; then BUILD=$BUILD.$(id -u); fi
DEJAVU=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf

ok() {
    if [ ! -f "$SEL/font.ttf" ] && [ -f "$DEJAVU" ]; then
        cp "$DEJAVU" "$SEL/font.ttf" && chmod 644 "$SEL/font.ttf"
    fi
    echo "[selector] menu program: $SEL"
    echo "[preview] selector: $SEL/dpselect"
    exit 0
}
fail() {
    if [ "$PREVIEW" = 1 ] && [ "${installed:-0}" = 1 ]; then
        echo "[selector] not rebuilt ($*); the installed menu program is used"
        ok
    fi
    echo "[selector] error: $*"
    exit 1
}
scripts() {     # the launcher is not compiled
    install -m 755 "$SRC/padselect_pb.sh" "$SEL/pinprog" && install -m 755 "$SRC/padselect_pb.sh" "$SEL/vidprog" \
        || fail "cannot install into $SEL"
}

installed=1
for f in dpselect pbiosw pinprog vidprog; do [ -f "$SEL/$f" ] || installed=0; done
if [ "$installed" = 1 ]; then
    # PAD-2788: a menu from before pictures could fill a tile cannot draw the preview the
    # tab asks for, so that one is rebuilt for a preview too
    stale=0
    grep -q -e --over-out "$SEL/dpselect" || stale=1
    grep -q -e "soundtrack: " "$SEL/dpselect" || stale=1    # ...nor a picture or a song for the whole menu
    [ "$PREVIEW" = 1 ] && [ "$stale" = 0 ] && ok
    for f in "$SRC"/*.c "$SRC"/*.h "$SRC"/Makefile "$SRC"/themes.json; do
        [ -e "$f" ] && [ "$f" -nt "$SEL/dpselect" ] && { stale=1; break; }
    done
    if [ "$stale" = 0 ]; then
        cmp -s "$SRC/padselect_pb.sh" "$SEL/pinprog" && cmp -s "$SRC/padselect_pb.sh" "$SEL/vidprog" || scripts
        ok
    fi
    echo "[selector] out of date: the sources are newer than $SEL/dpselect"
fi

command -v gcc >/dev/null 2>&1 || fail "no gcc in this Linux to build the menu program with"
command -v make >/dev/null 2>&1 || fail "no make in this Linux to build the menu program with"
mkdir -p "$BUILD" "$SEL" || fail "cannot create $BUILD or $SEL"
log=$BUILD/make.log
if ! make -C "$SRC" PLATFORM=dp BUILD="$BUILD" "$BUILD/dpselect" "$BUILD/pbiosw" >"$log" 2>&1; then
    tail -15 "$log" | sed 's/^/[selector]   /'
    if [ "$installed" = 1 ]; then
        echo "[selector] the rebuild failed; the installed menu program is used"
        ok
    fi
    fail "the menu program did not build (make PLATFORM=dp; the log is $log)"
fi
install -m 755 "$BUILD/pbiosw" "$SEL/pbiosw.new" && mv -f "$SEL/pbiosw.new" "$SEL/pbiosw" \
    && install -m 755 "$BUILD/dpselect" "$SEL/dpselect.new" && mv -f "$SEL/dpselect.new" "$SEL/dpselect" \
    || fail "cannot install into $SEL"
scripts
ok
