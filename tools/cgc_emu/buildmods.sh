#!/bin/bash
# buildmods.sh <sources> <build> <out> - compile Try it's mode library (PAD-2382).
#
# <sources> is what plugins/cgc/mods.py write_try made: the C files, build.cmd
# (the compile command a Write runs, with every path relative) and rom.txt (the
# ROM the modes were made for).  They are copied to <out>, and the unpacked
# game's own libraries are at <out>/sysroot while build.cmd runs: a library built
# against a newer glibc keeps the game from ever reaching attract mode.
# Exit: 0 with <out>/*.so, 8 did not compile, 9 <build> is another game.
set -u
SRC=${1:?sources} BUILD=${2:?build} OUT=${3:?out}
ROM=$(tr -d '\r\n' < "$SRC/rom.txt" 2>/dev/null)
if [ -n "$ROM" ] && [ -z "$(find -L "$BUILD" -name "$ROM" -print -quit 2>/dev/null)" ]; then
    echo "buildmods.sh: these modes are for another game ($ROM is not in this image)" >&2
    exit 9
fi
rm -rf "$OUT"
mkdir -p "$OUT" && cp -r "$SRC/." "$OUT/" && ln -s "$BUILD/sysroot" "$OUT/sysroot" || exit 8
rm -f "$OUT"/*.so
(cd "$OUT" && bash ./build.cmd) || { echo "buildmods.sh: the modes did not compile" >&2; exit 8; }
rm -f "$OUT/sysroot"
ls "$OUT"/*.so >/dev/null 2>&1 || { echo "buildmods.sh: no library was built" >&2; exit 8; }
