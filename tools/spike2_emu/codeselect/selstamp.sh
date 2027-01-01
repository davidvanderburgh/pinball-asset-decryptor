# selstamp.sh - is an installed boot menu built from THIS copy of the sources?
# Sourced by the makers' ensure*select.sh, with SRC (this folder), SEL (where
# the menu is installed), BUILD (the build folder) and PREVIEW set.
#
# PAD-2793: the question is asked of what the sources SAY, never of their file
# times. An installed app's files carry the time of their release, so a menu
# compiled after an update was published but before it was installed looked
# newer than the update's sources: the old menu stayed in use, and a card was
# built with it. make compares times too, so a rebuild on top of the earlier
# object files mixed old and new ones; a build is always made in a folder of
# its own, from nothing.
#
# The digest is written beside the installed menu once every file is in place,
# and never after a build or an install that failed.

SEL_SUM="sha256sum"
command -v sha256sum >/dev/null 2>&1 || SEL_SUM="shasum -a 256"

# sel_hash FILE... - names and contents of the menu's sources, and of FILEs
# (the calling script: it holds the build's flags)
sel_hash() {
    {
        (cd "$SRC" && find . \( -name 'build*' -o -name test -o -name __pycache__ \) -prune \
                -o -type f ! -name '*.md' -print | LC_ALL=C sort | tr '\n' '\0' | xargs -0 $SEL_SUM)
        cat "$@" | $SEL_SUM
    } | $SEL_SUM | cut -d' ' -f1
}

# sel_want STAMP_FILE FILE... - call once, before the questions below
sel_want() {
    SEL_STAMP=$1; shift
    SEL_WANT=$(sel_hash "$@")
    WORK=""
}

# the installed menu is built from these sources
sel_current() { [ -n "$SEL_WANT" ] && [ "$(cat "$SEL_STAMP" 2>/dev/null)" = "$SEL_WANT" ]; }

# a preview is drawn on every redraw: one that cannot replace the installed
# menu, or whose build of these same sources failed already, does not try again
sel_preview_stays() {
    [ "$PREVIEW" = 1 ] || return 1
    [ -w "$SEL" ] || return 0
    [ "$(cat "$BUILD/failed.srcs" 2>/dev/null)" = "$SEL_WANT" ]
}

# an empty build folder, $WORK, gone again when the script ends
sel_work() {
    WORK=$BUILD/menu.$$
    rm -rf "$WORK" && mkdir -p "$WORK"
}
sel_clean() { [ -z "${WORK:-}" ] || rm -rf "$WORK"; }

sel_failed() { echo "$SEL_WANT" > "$BUILD/failed.srcs" 2>/dev/null; }

# sel_put MODE FILE NAME - FILE into $SEL as NAME, whole or not at all
sel_put() {
    install -m "$1" "$2" "$SEL/$3.new.$$" && mv -f "$SEL/$3.new.$$" "$SEL/$3"
}

sel_unstamp() { rm -f "$SEL_STAMP"; }
sel_stamped() {
    rm -f "$BUILD/failed.srcs"
    echo "$SEL_WANT" > "$SEL_STAMP.new.$$" && mv -f "$SEL_STAMP.new.$$" "$SEL_STAMP"
}
