#!/usr/bin/env bash
# The oldest glibc a packaged Linux app runs on (PAD-837, PAD-2652).
#
# PyInstaller copies system libraries (glib, alsa, gnutls...) from the build
# machine, and each runs only on a glibc at least as new as the one it was
# built against.  An ubuntu-latest that moved to glibc 2.43 shipped an app
# whose window could not open on Ubuntu 24.04 or Debian 12, so a library
# needing more than GLIBC_MAX fails this check, and the build.
#
# Only files for the app's OWN processor count.  The emulators carry other
# machines' libraries as data: tools/pedretti_emu/prebuilt/sys is an ARM
# Debian's, loaded by the ARM loader beside them and never by this app, and
# taking its libm for one of ours stopped every Linux release from v2.113.0
# on (PAD-2652).
#
# tools/<rig>/prebuilt with a SOURCES.sha256 is passed over too (PAD-2706): those
# programs run in the emulators' own Linux, and each is used only where ldd finds
# all it needs (tools/spike2_emu/prebuilt.sh); anywhere else the rig compiles its own.
#
# Usage:  check_glibc.sh DIR          (DIR holds the pinball-decryptor
#                                      executable; GLIBC_MAX overrides)
set -euo pipefail

DIR=${1:?usage: check_glibc.sh DIR}
GLIBC_MAX="${GLIBC_MAX:-2.35}"

machine() { LC_ALL=C readelf -h "$1" 2>/dev/null | sed -n 's/^ *Machine: *//p'; }

OURS=$(machine "$DIR/pinball-decryptor")
[ -n "$OURS" ] || { echo "$DIR/pinball-decryptor is not a Linux program"; exit 1; }

echo "Checking the bundled libraries run on glibc $GLIBC_MAX..."
TOO_NEW=""
while IFS= read -r -d '' f; do
    case $f in */tools/*_emu/prebuilt/*) [ ! -f "${f%/*}/SOURCES.sha256" ] || continue ;; esac
    need=$(objdump -T "$f" 2>/dev/null | grep -o 'GLIBC_2\.[0-9]*' \
        | sort -t. -k2 -n -u | tail -1 || true)
    [ -n "$need" ] || continue
    [ "${need#GLIBC_2.}" -gt "${GLIBC_MAX#2.}" ] || continue
    [ "$(machine "$f")" = "$OURS" ] || continue
    TOO_NEW="$TOO_NEW  $need  ${f#"$DIR/"}"$'\n'
done < <(find "$DIR" -type f \( -name '*.so*' -o -name pinball-decryptor \) -print0)
if [ -n "$TOO_NEW" ]; then
    echo "These need a glibc newer than $GLIBC_MAX, so the app would not"
    echo "start (or open its window) on older Linux.  Build on an older"
    echo "distro (the release builds on ubuntu-22.04):"
    printf '%s' "$TOO_NEW"
    exit 1
fi
