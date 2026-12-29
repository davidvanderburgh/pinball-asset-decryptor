#!/usr/bin/env bash
# Pack an AppDir into an AppImage whose unchanged files keep their bytes from
# one release to the next (PAD-2652), so an update can fetch only the parts
# that changed (installer/make_delta_bundle.py).
#
# An AppImage is a squashfs: files in compressed blocks of 128 KB, and the
# ends of files packed together into shared blocks.  As packed by default, a
# file that grew by a line changes every block after the line, and one
# changed small file changes the shared block of dozens of others.  So:
#   -no-fragments    every file has its own blocks (+4 MB of 571)
#   uncompressed     the files that change in most releases, and shift, are
#                    stored as they are (+9 MB with the above).  The app's
#                    executable already holds compressed code.
# Measured on real releases: 1.3 MB to fetch for one that changed nine files
# (v2.109.0), about 5 MB for one that changed ninety (v2.112.0).  Storing the
# big .py files too cost 13 MB more and saved half a MB on the second.
#
# Usage:  pack_appimage.sh APPIMAGETOOL APPDIR OUTPUT     (ARCH must be set)
set -euo pipefail

TOOL=${1:?usage: pack_appimage.sh APPIMAGETOOL APPDIR OUTPUT}
APPDIR=${2:?}
OUTPUT=${3:?}

OPTS=(-no-fragments)
for what in \
    'name(pinball-decryptor)' \
    'name(base_library.zip)' \
    'pathname(usr/bin/_internal/pinball_decryptor/webui/static/i18n/*)'; do
    OPTS+=(-action "uncompressed@$what")
done

ARGS=()
for o in "${OPTS[@]}"; do ARGS+=(--mksquashfs-opt "$o"); done

# --appimage-extract-and-run avoids needing FUSE on CI runners without it.
"$TOOL" --appimage-extract-and-run "${ARGS[@]}" "$APPDIR" "$OUTPUT"
