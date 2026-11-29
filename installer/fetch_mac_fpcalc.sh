#!/usr/bin/env bash
# Stage AcoustID's self-contained Intel/Apple Silicon fpcalc for the Mac app.
set -euo pipefail

OUT="${1:?usage: fetch_mac_fpcalc.sh <out dir>}"
VERSION=1.6.2
TAG="v$VERSION"
NAME="chromaprint-fpcalc-$VERSION-macos-universal"
RELEASE="https://github.com/acoustid/chromaprint/releases/download/$TAG"
SOURCE="https://raw.githubusercontent.com/acoustid/chromaprint/$TAG"
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

fetch() {
    local url="$1" path="$2" sha256="$3"
    curl -fsSL --retry 3 "$url" -o "$WORK/$path"
    echo "$sha256  $WORK/$path" | shasum -a 256 -c -
}

fetch "$RELEASE/$NAME.tar.gz" fpcalc.tar.gz \
    53d9368f96017fb288d74f6ed4d928f7bbbfb2ff81e69b4ef67b6ceeb217d9b2
fetch "$SOURCE/LICENSE.md" LICENSE.md \
    562cfe59627e0c4e8e3b066f3ff2e9736f83811ffe4c6c2c7796595aa7595ebd
fetch https://raw.githubusercontent.com/FFmpeg/FFmpeg/n8.0/COPYING.LGPLv2.1 COPYING.LGPLv2.1 \
    246041b6ecf9bc32d718a62c57877c78b5eb397b6467e74ed7ae2626ab189c30

tar -xzf "$WORK/fpcalc.tar.gz" -C "$WORK" "$NAME/fpcalc"
mkdir -p "$OUT"
install -m 755 "$WORK/$NAME/fpcalc" "$OUT/fpcalc"
install -m 644 "$WORK/LICENSE.md" "$WORK/COPYING.LGPLv2.1" "$OUT/"
cat > "$OUT/SOURCE" <<EOF
Chromaprint $VERSION, official macOS fpcalc binary
$RELEASE/$NAME.tar.gz
$RELEASE/chromaprint-$VERSION.tar.gz
https://github.com/acoustid/chromaprint/blob/$TAG/package/build.sh

FFmpeg 8.0, linked into the upstream fpcalc binary
https://ffmpeg.org/releases/ffmpeg-8.0.tar.xz
https://github.com/acoustid/ffmpeg-build/tree/v8.0-1
EOF
