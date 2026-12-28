#!/usr/bin/env bash
# Build the DCSExplorer the macOS app ships inside itself:
#     bash installer/build_mac_dcsexplorer.sh <out dir>
# leaves DCSExplorer plus its LICENSE and a SOURCE note in <out dir>.
#
# DCSExplorer (github.com/mjrgh/DCSExplorer, BSD-3-Clause) decodes the sound
# ROMs of DCS-era Williams/Bally games and of Chicago Gaming's Cactus Canyon.
# Upstream releases only Windows programs, so a Mac got no DCS sounds
# (PAD-2648).
#
# The Mac port is Kyle's work (github.com/sowoky): upstream is a Visual Studio
# project whose decoder is portable C++ and whose command line leans on Win32.
# His headers in tools/dcsexplorer_macos/shim supply those parts: the types and
# *_s functions map to POSIX, the timer is std::chrono, and playback is a stub
# (PAD only asks for --info and --extract-..., which play nothing).
#
# Built for this Mac's own processor: each DMG is one architecture.
set -euo pipefail

OUT="${1:?usage: build_mac_dcsexplorer.sh <out dir>}"
REPO=https://github.com/mjrgh/DCSExplorer.git
# The commit tagged v1.1: the version Windows downloads (core/payloads.py).
VER=v1.1
COMMIT=96d6b1329a11d52f8876cab0505e2d666984dacf

export MACOSX_DEPLOYMENT_TARGET="${MACOSX_DEPLOYMENT_TARGET:-11.0}"

HERE="$(cd "$(dirname "$0")" && pwd)"
SHIM="$HERE/../tools/dcsexplorer_macos/shim"
SHIM="$(cd "$SHIM" && pwd)"
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
git init -q "$WORK/src"
cd "$WORK/src"
got=""
for wait in 5 15 30 0; do
    if git fetch -q --depth 1 "$REPO" "$COMMIT"; then
        got=1
        break
    fi
    echo "fetching DCSExplorer failed" >&2
    sleep "$wait"
done
[ -n "$got" ] || { echo "ERROR: could not fetch DCSExplorer $VER" >&2; exit 1; }
git -c core.autocrlf=false checkout -q FETCH_HEAD
head="$(git rev-parse HEAD)"
[ "$head" = "$COMMIT" ] || {
    echo "ERROR: got DCSExplorer $head, wanted $COMMIT" >&2; exit 1; }

# Upstream includes these two by relative path, so -I cannot replace them.
cp "$SHIM/SimpleWindowsAudio.h" SimpleWindowsAudio/SimpleWindowsAudio.h
cp "$SHIM/HiResTimer.h" HiResTimer/HiResTimer.h

mkdir obj
for f in miniz/miniz.c miniz/miniz_tdef.c miniz/miniz_tinfl.c \
         miniz/miniz_zip.c; do
    clang -O2 -w -c "$f" -o "obj/$(basename "$f").o"
done
for f in DCSExplorer/DCSExplorer.cpp DCSDecoder/DCSDecoder.cpp \
         DCSDecoder/DCSDecoderNative.cpp DCSDecoder/DCSDecoderEmu.cpp \
         DCSDecoder/DCSDecoderZipLoader.cpp DCSDecoder/adsp2100/2100dasm.cpp \
         DCSDecoder/adsp2100/adsp2100.cpp Utilities/BuildDate.cpp; do
    clang++ -std=c++17 -O2 -w -I"$SHIM" -include "$SHIM/Windows.h" \
        -DHAS_ADSP2101=1 -DHAS_ADSP2105=1 -DLSB_FIRST -DINLINE=inline \
        -c "$f" -o "obj/$(basename "$f").o"
done
clang++ obj/*.o -o "$OUT/DCSExplorer"
chmod 755 "$OUT/DCSExplorer"
cp license.txt "$OUT/LICENSE"
echo "DCSExplorer $VER, built from https://github.com/mjrgh/DCSExplorer" \
     "commit $COMMIT with the macOS headers by Kyle (github.com/sowoky)" \
     > "$OUT/SOURCE"

# Prove what was built: it links nothing outside the OS, and it runs.  With no
# ROM named it prints its version and usage; the exit code says nothing.
if otool -L "$OUT/DCSExplorer" | tail -n +2 \
        | grep -v -E '^[[:space:]]+(/usr/lib/|/System/)'; then
    echo "ERROR: DCSExplorer links a library outside the OS" >&2
    exit 1
fi
said="$("$OUT/DCSExplorer" 2>&1 || true)"
case "$said" in
    *"Version ${VER#v},"*"Usage: dcsexplorer"*) echo "${said%%$'\n'*}" ;;
    *) echo "ERROR: the DCSExplorer just built does not run: $said" >&2
       exit 1 ;;
esac
