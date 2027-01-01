#!/bin/bash
# The American Pinball boot menu, INSTALLED where mkapmulti.py --selector-dir looks: built when it is missing or this
# checkout's sources are not the ones it was built from: selstamp.sh (PAD-2374, the twin of tools/dp_emu/ensuredpselect.sh).
#
#   ensureapselect.sh [--preview] [<primary .pkg>] [selector dir]
#
# The menu is the DP one, `make PLATFORM=dp`: one static program that draws on the X server.  Installed flat:
#
#     <dir>/dpselect       the menu
#     <dir>/apsw.py        the button reader, run by the game's own Python
#     <dir>/padselect.sh   the launcher
#     <dir>/font.ttf       DejaVuSans-Bold (when this Linux has it)
#
# Prints the two lines the Multi-boot tab reads:
#     [selector] menu program: <dir>
#     [preview] selector: <dir>/dpselect
# and `[selector] error: <why>` (exit 1) otherwise.  A rebuild that fails is an
# error too, so no update gets an older menu; --preview then draws with the installed one.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
SRC=$(cd "$HERE/../spike2_emu/codeselect" && pwd)
. "$SRC/selstamp.sh"
PREVIEW=0
if [ "${1:-}" = "--preview" ]; then PREVIEW=1; shift; fi
SEL=${2:-${AP_SELECTOR_DIR:-/var/tmp/apselect}}
BUILD=${AP_SELECTOR_BUILD:-/var/tmp/apselect_build}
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
scripts() {     # the two that are not compiled
    sel_put 755 "$SRC/padselect_ap.sh" padselect.sh && sel_put 644 "$SRC/apsw.py" apsw.py \
        || fail "cannot install into $SEL"
}

installed=1
for f in dpselect apsw.py padselect.sh; do [ -f "$SEL/$f" ] || installed=0; done
sel_want "$SEL/menu.stamp" "$HERE/ensureapselect.sh"
trap sel_clean EXIT
if [ "$installed" = 1 ]; then
    sel_current && ok
    sel_preview_stays && ok
    echo "[selector] out of date: $SEL is not built from this version's sources"
fi

command -v gcc >/dev/null 2>&1 || fail "no gcc in this Linux to build the menu program with"
command -v make >/dev/null 2>&1 || fail "no make in this Linux to build the menu program with"
mkdir -p "$BUILD" "$SEL" || fail "cannot create $BUILD or $SEL"
sel_work || fail "cannot create $WORK"
log=$BUILD/make.log
if ! make -C "$SRC" PLATFORM=dp BUILD="$WORK" "$WORK/dpselect" >"$log" 2>&1; then
    tail -15 "$log" | sed 's/^/[selector]   /'
    sel_failed
    fail "the menu program did not build (make PLATFORM=dp; the log is $log)"
fi
sel_unstamp
sel_put 755 "$WORK/dpselect" dpselect \
    || fail "cannot install into $SEL"
scripts
sel_stamped || fail "cannot write $SEL/menu.stamp"
ok
