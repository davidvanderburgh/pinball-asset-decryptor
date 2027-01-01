#!/bin/bash
# testcard_preview.sh s2|s3 SOUNDS_DIR [--test ... --test-overlay ...] - a TEST CARD's menu, live,
# for the app's Test card tab (PAD-2726): the card's own menu program (codeselect), built for this
# PC, run over the list's files and settings as a built card would have them. No card, no emulator.
#
#   s2   the menu of a Spike 2 test card, on its 1360x768 screen
#   s3   the menu of a Spike 3 test card, on its 1920x1080 screen (and its coin door buttons)
#
# standard input   key changes, "sw L 1" / "sw L 0" (codeselect/input_pipe.c); its end is the end
# standard output  the screen and the sounds (codeselect --stream), nothing else
# standard error   "[tcpreview] step <words>" while it gets ready, and the menu's own log
#
# The program is built, per user, under /var/tmp, when it is missing or this copy's sources are
# not the ones it was built from (codeselect/selstamp.sh, PAD-2793). The files made from the
# items are kept there too, by what they were made from (testcard_preview.py).
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
LOOK=${1:-}; SOUNDS=${2:-}
case "$LOOK" in
    s2) FLAGS=; SIZE=1360x768 ;;
    s3) FLAGS=-DSEL_COIN_DOOR; SIZE=1920x1080 ;;
    *) echo "[tcpreview] error: s2 or s3, not '$LOOK'" >&2; exit 2 ;;
esac
[ -n "$SOUNDS" ] || { echo "[tcpreview] error: no folder for the sounds" >&2; exit 2; }
shift 2
fail() { echo "[tcpreview] error: $*" >&2; exit 1; }

SRC=$HERE/codeselect
. "$SRC/selstamp.sh"
HOME_DIR=${PAD_TCPREVIEW_DIR:-/var/tmp/pad_tcpreview.$(id -u)}
BUILD=$HOME_DIR/$LOOK
SEL=$BUILD
PREVIEW=0
PROG=$BUILD/dpselect
FONT=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf
mkdir -p "$BUILD" || fail "cannot make $BUILD"
[ -f "$FONT" ] || fail "the menu's font is not in this Linux (fonts-dejavu-core)"

# one at a time: two windows opened together must not build over each other
exec 9>"$BUILD/lock"
flock -w 180 9 || fail "another preview is still building the menu program"
sel_want "$BUILD/menu.stamp" "$HERE/testcard_preview.sh"
if [ ! -x "$PROG" ] || ! sel_current; then
    command -v gcc >/dev/null 2>&1 && command -v make >/dev/null 2>&1 \
        || fail "this Linux has no gcc and make to build the menu program with"
    echo "[tcpreview] step Getting the menu program ready" >&2
    trap sel_clean EXIT
    sel_work || fail "cannot make $WORK"
    make -j4 -C "$SRC" PLATFORM=dp BUILD="$WORK" EXTRA_CFLAGS="$FLAGS" "$WORK/dpselect" >"$BUILD/make.log" 2>&1 </dev/null \
        || { tail -5 "$BUILD/make.log" >&2; fail "the menu program did not build"; }
    sel_unstamp
    sel_put 755 "$WORK/dpselect" dpselect && sel_stamped || fail "cannot write to $BUILD"
    sel_clean
fi
flock -u 9

# a preview that was killed leaves its folder: gone with the next one
for d in "$HOME_DIR"/run.*; do
    [ -d "$d" ] && ! kill -0 "${d##*.}" 2>/dev/null && rm -rf "$d"
done
RUN=$HOME_DIR/run.$$
mkdir -p "$RUN" || fail "cannot make $RUN"
trap 'rm -rf "$RUN"' EXIT
python3 "$HERE/testcard_preview.py" --look "$LOOK" --out "$RUN" --kept "$HOME_DIR/items" --sounds "$SOUNDS" "$@" \
    >&2 </dev/null || exit 1
echo "[tcpreview] ready" >&2
"$PROG" --stream --size "$SIZE" --input pipe --conf "$RUN/images.conf" --media "$RUN" --font "$FONT" \
    --out "$RUN/choice" --last "$RUN/last" --color-file "$RUN/color" --audio none --audio-dump /dev/null 9>&-
