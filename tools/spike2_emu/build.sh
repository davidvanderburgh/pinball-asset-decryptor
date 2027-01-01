#!/bin/bash
. "$(dirname "$0")/padpath.sh"
. "$RIG/prebuilt.sh"
set -e
R=$ROOT
# The staging directory the sources are copied into. Created here: it
# was simply assumed to exist, which is fine on the machine where it was
# made by hand once and is a `cp: No such file or directory` on any
# other. Compiling from /mnt/c is what it avoids - drvfs is slow enough
# to matter over a few thousand lines of C.
pad_stage || exit 1
# ...AND SOMEWHERE THIS ACCOUNT MAY PUT WHAT IT BUILDS, asked before a single
# source is copied. The shim lands in the ROOTFS, which a root run builds and
# which therefore ends up root-owned (PAD-119), and the stamp lands beside it -
# so an ordinary run on a machine whose guest filesystem was unpacked as root
# dies at the LAST line of this script with the shell's own four words:
#
#     build.sh: line 47: /home/ales/spike2root/lib/hwshim.srcs: Permission denied
#
# ensurebuild.sh then says "rebuild FAILED; running the shim already built" and
# the run carries on with a stale shim for ever (PAD-182). Both halves are asked
# because they are different directories with different owners, and a compile
# that cannot record what it compiled is not a build.
pad_can_write "$R/lib/hwshim.so" build || exit 1
pad_can_write "$PAD_SHIM_STAMP" build || exit 1
# The app ships both files built from these exact sources (PAD-2706): nothing to compile.
if pad_prebuilt_ok "$RIG/prebuilt" shim; then
    pad_prebuilt_put "$RIG/prebuilt" hwshim.so "$R/lib/hwshim.so"
    pad_prebuilt_put "$RIG/prebuilt" padgst.so "$R/lib/padgst.so"
    pad_prebuilt_put "$RIG/prebuilt" padtimer.so "$R/lib/padtimer.so"
    pad_shim_hash "$RIG" > "$PAD_SHIM_STAMP"
    pad_give_back "$R/lib/padtimer.so" "$R/lib/hwshim.so" "$R/lib/padgst.so" "$PAD_SHIM_STAMP"
    echo "installed the shim that ships with the app"
    exit 0
fi
# Sync EVERY source this build compiles, and COMPILE THE SAME LIST. alsastub.c
# used to be missing from the copy list while still being on the compile line,
# so an edit to the Windows copy was silently never built - and the build still
# said "built ok". It only surfaced as `undefined symbol` at guest start, one
# full run later. Both halves now come from PAD_SHIM_SRCS (padpath.sh), so the
# two cannot disagree again, and watch.sh's staleness check reads the same list.
CC_SRCS=()
for f in $PAD_SHIM_SRCS; do
    cp "$RIG/$f" "$PAD_STAGE/$f"
    case $f in padgst.c) ;; padtimer.c) ;; *.c) CC_SRCS+=("$PAD_STAGE/$f") ;; esac
done
# THE SAME VERDICT ON EVERY COMPILER, and that flag is the whole of it.
#
# An implicit declaration is a WARNING up to GCC 13 and an ERROR from GCC 14 on
# (Ubuntu 24.10+, Debian trixie, Fedora 40+). hwshim.c had three, and they cost
# a user a shim that would not build on a distro newer than the one this rig is
# developed on - while the same sources compiled here without complaint. That is
# the worst shape a build fault can have: it cannot happen on the machine that
# could fix it. Asking GCC 13 for GCC 14's answer means the next one fails HERE.
# -std=gnu17 for the OTHER half of that thought: the flag above makes a newer
# compiler's stricter verdict happen here too, and this makes sure there is no
# newer LANGUAGE to be strict about.  gcc 11 (22.04) and 13 (24.04) both default
# to gnu17, so this changes nothing on either; gcc 15 defaults to gnu23, where
# `bool`, `true` and `false` are keywords and a redefinition is an error - the
# change that already broke criu here (getcriu.sh) and would otherwise reach
# these sources on the next LTS with no warning at all.  The dialect a build
# uses should be a decision, not whatever the distro shipped this year.
arm-linux-gnueabihf-gcc -std=gnu17 -fno-stack-protector -shared -fPIC -O2 -nostdlib \
  -Werror=implicit-function-declaration \
  -Wl,-soname,hwshim.so -o "$R/lib/hwshim.so" \
  "${CC_SRCS[@]}" \
  -L"$R/lib" -l:libdl.so.2 -l:libc.so.6
# WHAT WAS COMPILED, recorded beside what came out of it. This is the whole
# input to watch.sh's decision to rebuild; see pad_shim_hash() for why it is a
# digest of the bytes and not a comparison of file times. Written only after a
# successful compile (set -e), so a failed build never claims to be current.
# padgst.so: the same video bridge (gststub.c + gstvid.c) for a program that is
# not the game - a test card's menu playing a clip through the game's own chain
# (Simon, 2026-11-22; codeselect/gstclip.c). padgst.c gives the two things the
# bridge borrows from hwshim. run_game.sh preloads it into the menu.
arm-linux-gnueabihf-gcc -std=gnu17 -fno-stack-protector -shared -fPIC -O2 -nostdlib   -Werror=implicit-function-declaration   -Wl,-soname,padgst.so -o "$R/lib/padgst.so"   "$PAD_STAGE/gststub.c" "$PAD_STAGE/gstvid.c" "$PAD_STAGE/padgst.c"   -L"$R/lib" -l:libdl.so.2 -l:libc.so.6 -lgcc
# padtimer.so: the game's 60 Hz timer on threads that are used again (PAD-2735; padtimer.c says why). Apart from
# hwshim.so because it needs libpthread, which a program hwshim serves need not have.
arm-linux-gnueabihf-gcc -std=gnu17 -fno-stack-protector -shared -fPIC -O2 -nostdlib \
  -Werror=implicit-function-declaration -Wl,-z,defs \
  -Wl,-soname,padtimer.so -o "$R/lib/padtimer.so" "$PAD_STAGE/padtimer.c" \
  -L"$R/lib" -l:libpthread.so.0 -l:libdl.so.2 -l:libc.so.6 -lgcc
pad_shim_hash "$RIG" > "$PAD_SHIM_STAMP"
# HAND BOTH BACK when this ran as root, or the next ORDINARY run cannot replace
# either and rebuilds for ever without succeeding - `>` needs write permission
# on the file, and a root-owned 644 stamp in a human's rootfs refuses it. This
# is how PAD-182's machine got its unwritable stamp in the first place.
pad_give_back "$R/lib/padtimer.so" "$R/lib/hwshim.so" "$R/lib/padgst.so" "$PAD_SHIM_STAMP"
echo "built ok: $(ls -l "$R/lib/hwshim.so" | awk '{print $5}') bytes"
