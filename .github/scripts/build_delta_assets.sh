#!/usr/bin/env bash
# Build and attach a release's delta-update assets for one platform: the file
# list (<download>.delta.json.gz) and, for Windows and the Mac, the pack of
# what is new in this release (<download>.delta.pack).
#   Windows (PAD-1519): installer/make_delta.py makes them and
#       pinball_decryptor/core/update_delta.py uses them.
#   Mac and Linux (PAD-2652): installer/make_delta_bundle.py and
#       pinball_decryptor/core/update_delta_bundle.py.  Linux has no pack:
#       a copy asks for the changed bytes of the AppImage itself.
#
# RUNS BEFORE THE DOWNLOAD IS ATTACHED, and that order is the point: the
# app offers a release the moment its download is up, and a copy that looks
# then - David's own, minutes after every release - must find the file list
# already there, or it downloads the whole app after all.  The pack goes up
# before the file list for the same reason: the file list is what the app
# acts on.
#
# NEVER IN THE WAY OF THE RELEASE.  The workflow step is continue-on-error
# with a short timeout, and the uploads here get two attempts, not five: a
# release without delta assets just updates the old way (the app falls back
# to the whole download by itself), while a late download is a late release.
#
# The pack only holds what no earlier release's pack has, so this looks back
# through the last releases for the newest one with a file list for this
# platform and hands it on as --previous.  None found (the first release with
# this script, or a run of releases whose delta step failed) packs every
# file: ~270 MB, once.
#
# Usage:  build_delta_assets.sh TAG [PLATFORM]
#             PLATFORM: Windows (default), macOS_AppleSilicon, macOS_Intel or
#             Linux_x86_64.  From the repo root, after the platform's build;
#             needs GH_TOKEN and GITHUB_REPOSITORY.
set -uo pipefail

TAG=${1:?usage: build_delta_assets.sh TAG [PLATFORM]}
PLATFORM=${2:-Windows}
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is not set}
OUT=installer/Output
APP="installer/build/dist/Pinball Asset Decryptor.app"

case "$PLATFORM" in
  Windows) ext=exe ;;
  macOS_*) ext=dmg ;;
  Linux_*) ext=AppImage ;;
  *) echo "::warning::unknown platform $PLATFORM - no delta assets" >&2; exit 1 ;;
esac
download=$(ls "$OUT"/*_"$PLATFORM.$ext" 2>/dev/null | head -n 1)
[ -n "$download" ] || { echo "::warning::no $PLATFORM download in $OUT - no delta assets" >&2; exit 1; }

previous=()
if [ "$ext" != AppImage ]; then
  prev=$(bash "$HERE/previous_delta_list.sh" "$TAG" "$PLATFORM" "$(mktemp -d)")
  if [ -n "$prev" ]; then
    echo "previous file list: $(basename "$prev")"
    previous=(--previous "$prev" --repo "$REPO")
  else
    echo "no earlier release has a file list - packing every file"
  fi
fi

# ${a[@]+...}: the Mac's bash 3.2 calls an empty array unset
case "$ext" in
  exe) python installer/make_delta.py --installer "$download" ${previous[@]+"${previous[@]}"} || exit 1 ;;
  dmg) python installer/make_delta_bundle.py --app "$APP" --download "$download" ${previous[@]+"${previous[@]}"} || exit 1 ;;
  AppImage) python installer/make_delta_bundle.py --appimage "$download" || exit 1 ;;
esac

pack=${download%."$ext"}.delta.pack
list=${download%."$ext"}.delta.json.gz
if [ "$ext" != AppImage ]; then
  ATTACH_MAX_ATTEMPTS=${ATTACH_MAX_ATTEMPTS:-2} \
    bash "$HERE/attach_release_asset.sh" "$TAG" "$pack" || exit 1
fi
ATTACH_MAX_ATTEMPTS=${ATTACH_MAX_ATTEMPTS:-2} \
  bash "$HERE/attach_release_asset.sh" "$TAG" "$list" || exit 1
echo "delta assets attached to $TAG"
