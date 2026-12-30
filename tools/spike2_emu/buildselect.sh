#!/bin/bash
# buildselect.sh - build the boot selector (item 90) and install it into the
# guest rootfs, exactly where a multi-image card carries it:
#
#   $ROOT/usr/local/codeselect/codeselect    the ARM program
#   $ROOT/usr/local/codeselect/font.ttf      DejaVu Sans Bold, when this host has it
#   $ROOT/usr/local/codeselect/select.sh     the machine-side hook (not run here)
#
# run_game.sh chroots into $ROOT and runs the program before the game on a
# PAD_SELECT run; on the machine mkmulticard.py injects the same files into
# p2. ensurebuild.sh's pad_ensure_select() calls this when the binary is
# missing or its sources have moved on; by hand it is just `buildselect.sh`.
#
# THE COMPILE IS THE MAKEFILE'S, NOT THIS SCRIPT'S. The selector is an ARM
# EXECUTABLE (the shim and the bridge are shared objects) linked against the
# card's glibc 2.21, and Ubuntu's cross gcc quietly builds a GLIBC_2.34
# binary unless the rootfs is used as the sysroot BY HAND - -nostdinc and
# -nostdlib with the rootfs's own headers, crt objects and libraries, and
# --sysroot is silently ineffective (its tooldir is searched first). That
# recipe lives in codeselect/Makefile, once; this script only stages the
# sources, calls it with the two paths it takes, and lays the stamp down:
#
#   ROOT    = the rootfs used as the sysroot (headers, crt1.o, libc, libEGL)
#   DESTDIR = where /usr/local/codeselect/ is created (the same rootfs here)
#   BUILD   = where the objects go (never inside the rig: it is read-only
#             once installed under Program Files)
. "$(dirname "$0")/padpath.sh"
. "$RIG/prebuilt.sh"
set -e
R=$ROOT

# cardmount.sh's give_back(): what a ROOT run of this script writes (the GUI's
# PAD_PIVOT start builds the selector as root) is handed to the desktop user
# afterwards. Without it the installed tree, the staged sources and objects
# and the stamp are root-owned, the next rebuild as david fails on a
# permission it does not have, and the STALE selector keeps running. Only as
# root, and only when that user is not root; recursive, because the build
# directory is a tree. Never fatal (set -e): a build that could not be given
# back is still a build.
#
# padpath.sh's pad_give_back is now the one definition of that, and asking it
# is the fix rather than the tidy-up: this copy asked `stat -c %U "$HOME"`, and
# under `sudo` $HOME is /root - which root owns, so it handed nothing back on
# exactly the runs it exists for (PAD-182).
give_back() { pad_give_back -R "$@"; }

if [ ! -f "$RIG/codeselect/Makefile" ]; then
    echo "no $RIG/codeselect/Makefile - the boot selector's sources are not in this rig" >&2
    exit 1
fi
# The rootfs IS the sysroot: without its headers and GL libraries there is
# nothing to compile against, and the error make would give names a header.
if [ ! -f "$R/usr/include/stdio.h" ] || [ ! -f "$R/usr/lib/libEGL.so.1" ]; then
    echo "no guest rootfs at $R (needs its /usr/include and /usr/lib/libEGL.so.1):" >&2
    echo "the selector is linked against the card's own glibc and GL libraries" >&2
    exit 1
fi
# ...AND THE PROGRAM THAT READS THAT MAKEFILE. Everything above is asked
# before anything is staged; this used to be asked by `make` itself, on line
# 78, in the shell's words, half way through a build the app had started for
# somebody (PAD-126). make is not a compiler, so no prerequisite list here or
# in either installer had ever named it, and a WSL that has never built
# anything does not carry one.
# The app ships the menu program built from these exact sources (PAD-2706), and then it is
# only put in place: no make and no compiler needed.
SHIPPED=0
pad_prebuilt_ok "$RIG/prebuilt" select && SHIPPED=1
if [ "$SHIPPED" = 0 ] && ! command -v make >/dev/null 2>&1; then
    echo "no make on this PC, and the boot menu program is built by $RIG/codeselect/Makefile" >&2
    echo "(on Debian/Ubuntu: apt install make). Nothing else about the emulator needs it." >&2
    exit 1
fi
# ...AND SOMEWHERE THIS ACCOUNT MAY PUT WHAT IT BUILDS (PAD-140). Asked before
# a source is staged, like the two questions above: `install -d` reports a
# directory it may not create as a stat that found nothing, and that line was
# the only word a user got about why his menu program was not built. Root is
# never refused here - give_back() hands the tree to the owner of $PAD_HOME, the
# home this rig belongs to rather than whichever one this process happens to
# carry (PAD-182) - and that is why the Multi-boot tab runs this as root.
if blocker=$(pad_select_blocker); then
    echo "cannot install the boot menu program at $R/usr/local/codeselect: $blocker belongs to $(stat -c %U "$blocker" 2>/dev/null || echo another account) and $(id -un 2>/dev/null || id -u) may not write into it (Permission denied)." >&2
    echo "An emulator run as root unpacks the guest filesystem as root; run this as root (sudo) and what it installs is handed back to you." >&2
    exit 1
fi

# The staging directory the sources are copied into, for the reason build.sh
# records: compiling from /mnt/c is slow, and Program Files is read-only.
# EVERY source on the list, and ONLY the list - PAD_SELECT_SRCS (padpath.sh)
# is also what ensurebuild.sh digests, so a file missing from it is a file
# whose edits never trigger a rebuild. A missing one stops the build here
# with its name, rather than as an `#include` error inside make.
pad_stage || exit 1
STAGE=$PAD_STAGE
mkdir -p "$STAGE/codeselect/third_party"
for f in $PAD_SELECT_SRCS; do
    if [ ! -f "$RIG/$f" ]; then
        echo "missing source: $RIG/$f (PAD_SELECT_SRCS names it)" >&2
        exit 1
    fi
    cp "$RIG/$f" "$STAGE/$f"
done

if [ "$SHIPPED" = 1 ]; then
    # what the Makefile's install target puts there; tests hold the two lists together
    P=$R/usr/local/codeselect
    install -d "$P"
    pad_prebuilt_put "$RIG/prebuilt" codeselect "$P/codeselect"
    pad_prebuilt_put "$RIG/prebuilt" padmenu.so "$P/padmenu.so"
    install -m 755 "$STAGE/codeselect/select.sh" "$P/select.sh"
    install -m 755 "$STAGE/codeselect/materialize.py" "$P/materialize.py"
    install -m 644 "$STAGE/codeselect/images.conf.example" "$P/images.conf.example"
    echo "installed the boot menu program that ships with the app"
else
    make -C "$STAGE/codeselect" ROOT="$R" BUILD="$STAGE/codeselect/build" DESTDIR="$R" install
fi

# The menu font. The Makefile's install copies it when the host has it; this
# is the belt to that brace, so a Makefile that leaves fonts to the installer
# still lands one. Optional: the selector falls back to the card's own
# /usr/local/spike/VeraMono.ttf, which every card carries.
DEJAVU=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf
if [ ! -f "$R/usr/local/codeselect/font.ttf" ] && [ -f "$DEJAVU" ]; then
    cp "$DEJAVU" "$R/usr/local/codeselect/font.ttf"
fi

if [ ! -x "$PAD_SELECT_BIN" ]; then
    echo "make install finished but $PAD_SELECT_BIN is not there - the Makefile's install target does not put it where the rig looks" >&2
    exit 1
fi
# WHAT WAS COMPILED, recorded beside what came out of it, and only after a
# successful build (set -e) so a failed build never claims to be current.
pad_select_hash "$RIG" > "$PAD_SELECT_STAMP"
# AFTER the stamp, so the stamp is covered too (it sits inside the installed
# tree, but it is named so a moved stamp path cannot escape the hand-over).
give_back "$R/usr/local/codeselect" "$STAGE/codeselect" "$PAD_SELECT_STAMP"
echo "built ok: $(stat -c%s "$PAD_SELECT_BIN") bytes at $PAD_SELECT_BIN"
[ -f "$R/usr/local/codeselect/font.ttf" ] && echo "font: $R/usr/local/codeselect/font.ttf" \
    || echo "font: none installed (the selector falls back to the card's VeraMono.ttf)"
