#!/bin/bash
# ensures3select.sh [--preview] [SRC_IGNORED] [DIR] - the Spike 3 boot menu
# (PAD-1263) built and installed into DIR (default $S3_SELECTOR_DIR or
# /var/tmp/s3select):
#
#   s3select      the machine's menu: aarch64, `make PLATFORM=s3`, linked
#                 against stubs of the card's display libraries (no card needed)
#   padselect.sh  the hook that becomes /games/game on the card
#   font.ttf      DejaVu Sans Bold
#   s3preview     the SAME menu sources built natively and static
#                 (`make PLATFORM=dp`, whose --snapshot needs no display): the
#                 tab draws its preview with it, so a preview needs no aarch64
#                 emulation
#
# Rebuilt when the sources are not the ones the installed menu was built from
# (selstamp.sh: what they say, not their file times). A rebuild that fails is an
# error, so no card gets an older menu; --preview alone then draws with the
# installed one. The cross gcc comes from xgcc.sh (downloaded once,
# no package installed). The build folder is per user: a root build (the card
# builder runs as root) and the tab's user build never share object files.
# MULTIBOOT.md.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
SRC=$(cd "$HERE/../spike2_emu/codeselect" && pwd)
. "$SRC/selstamp.sh"
PREVIEW=0
if [ "${1:-}" = "--preview" ]; then PREVIEW=1; shift; fi
SEL=${2:-${S3_SELECTOR_DIR:-/var/tmp/s3select}}
BUILD=${S3_SELECTOR_BUILD:-/var/tmp/s3select_build.$(id -u)}
DEJAVU=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf
FILES="s3select padselect.sh padmenu.so s3preview"
ok() {
    if [ ! -f "$SEL/font.ttf" ] && [ -f "$DEJAVU" ]; then
        cp "$DEJAVU" "$SEL/font.ttf" && chmod 644 "$SEL/font.ttf"
    fi
    echo "[selector] menu program: $SEL"
    echo "[preview] selector: $SEL/s3preview"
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
installed=1
for f in $FILES; do [ -f "$SEL/$f" ] || installed=0; done
sel_want "$SEL/menu.stamp" "$HERE/ensures3select.sh" "$HERE/xgcc.sh" "$HERE/xgcc.pins"
trap sel_clean EXIT
if [ "$installed" = 1 ]; then
    sel_current && ok
    sel_preview_stays && ok
    echo "[selector] out of date: $SEL is not built from this version's sources"
fi
command -v make >/dev/null 2>&1 || fail "no make in this Linux to build the menu program with"
command -v gcc >/dev/null 2>&1 || fail "no gcc in this Linux to build the preview's menu program with"
mkdir -p "$BUILD" "$SEL" || fail "cannot create $BUILD or $SEL"
sel_work || fail "cannot create $WORK"
CC=$(bash "$HERE/xgcc.sh" 2>"$BUILD/xgcc.log") || fail "no aarch64 cross gcc ($(tail -1 "$BUILD/xgcc.log" 2>/dev/null))"
log=$BUILD/make.log
if ! make -C "$SRC" PLATFORM=s3 S3CC="$CC" BUILD="$WORK/s3" all >"$log" 2>&1; then
    tail -15 "$log" | sed 's/^/[selector]   /'
    sel_failed
    fail "the menu program did not build (make PLATFORM=s3; the log is $log)"
fi
if ! make -C "$SRC" PLATFORM=dp BUILD="$WORK/preview" EXTRA_CFLAGS=-DSEL_COIN_DOOR \
        "$WORK/preview/dpselect" >"$log.preview" 2>&1; then
    tail -15 "$log.preview" | sed 's/^/[selector]   /'
    sel_failed
    fail "the preview's menu program did not build (make PLATFORM=dp; the log is $log.preview)"
fi
sel_unstamp
sel_put 755 "$WORK/s3/s3select" s3select \
    && sel_put 755 "$SRC/padselect_s3.sh" padselect.sh \
    && sel_put 755 "$WORK/s3/padmenu.so" padmenu.so \
    && sel_put 755 "$WORK/preview/dpselect" s3preview \
    || fail "cannot install into $SEL"
sel_stamped || fail "cannot write $SEL/menu.stamp"
ok
