#!/usr/bin/env bash
# Prove a Mac or Linux release's delta file list on the real downloads
# (PAD-2652): make the new version the way a user's copy does, out of the
# previous release and the parts GitHub serves, and compare it with the
# released disk image or AppImage.  Anything wrong takes the file list (and
# the pack) off the release - the app then downloads it whole, as it did
# before there were lists - and fails this job.
#
# On a Mac the app made this way must also have a signature macOS accepts,
# and start.
#
# Usage:  check_delta_bundle.sh TAG PLATFORM    (macOS_AppleSilicon,
#         macOS_Intel or Linux_x86_64; GH_TOKEN, GITHUB_REPOSITORY)
set -uo pipefail

TAG=${1:?usage: check_delta_bundle.sh TAG PLATFORM}
PLATFORM=${2:?}
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is not set}
case "$PLATFORM" in macOS_*) ext=dmg ;; *) ext=AppImage ;; esac
WORK=$(mktemp -d)
APP="Pinball Asset Decryptor.app"
mounted=()

fetch() {   # TAG DIR EXT -> the file's path
  mkdir -p "$2"
  gh release download "$1" --repo "$REPO" --pattern "*_$PLATFORM.$3" --dir "$2" >/dev/null 2>&1
  ls "$2"/*_"$PLATFORM.$3" 2>/dev/null | head -n 1
}

list=$(fetch "$TAG" "$WORK/new" delta.json.gz)
if [ -z "$list" ]; then
  echo "::notice::$TAG has no $PLATFORM file list (its build step did not attach one) - nothing to check"
  exit 0
fi

check() {
  local new old="" old_list old_tag="" args=()
  new=$(fetch "$TAG" "$WORK/new" "$ext")
  [ -n "$new" ] || { problem="the $PLATFORM download could not be fetched"; return; }
  mkdir -p "$WORK/old"
  old_list=$(bash "$HERE/previous_delta_list.sh" "$TAG" "$PLATFORM" "$WORK/old")
  if [ -n "$old_list" ]; then
    old_tag=v$(basename "$old_list" | sed -E 's/.*_v([0-9.]+)_.*/\1/')
    old=$(fetch "$old_tag" "$WORK/old" "$ext")
    [ -n "$old" ] || old_list=""
  fi
  if [ -n "$old_list" ]; then echo "made from $old_tag"
  else echo "made from this release itself (no earlier one has a file list)"; fi

  if [ "$ext" = AppImage ]; then
    [ -n "$old_list" ] && args=(--old "$old" --old-list "$old_list")
    python installer/make_delta_bundle.py --check-appimage "$new" --list "$list" \
        ${args[@]+"${args[@]}"} --repo "$REPO" \
      || problem="the AppImage made from the changed parts is not the released one"
    return
  fi

  mkdir -p "$WORK/mnt-new" "$WORK/mnt-old"
  hdiutil attach -nobrowse -readonly -mountpoint "$WORK/mnt-new" "$new" >/dev/null \
    || { problem="the disk image could not be opened"; return; }
  mounted+=("$WORK/mnt-new")
  if [ -n "$old_list" ] && hdiutil attach -nobrowse -readonly -mountpoint "$WORK/mnt-old" "$old" >/dev/null; then
    mounted+=("$WORK/mnt-old")
    args=(--old "$WORK/mnt-old/$APP" --old-list "$old_list")
  fi
  # the name the app itself stages under (updater.macos_staged_path)
  local staged="$WORK/.$APP.new"
  python installer/make_delta_bundle.py --check-app "$WORK/mnt-new/$APP" --list "$list" \
      ${args[@]+"${args[@]}"} --staged "$staged" --repo "$REPO" \
    || { problem="the app made from the changed parts is not the disk image's"; return; }
  if codesign --verify --deep "$WORK/mnt-new/$APP"; then
    codesign --verify --deep "$staged" \
      || { problem="the signature of the app made from the changed parts is not valid"; return; }
    echo "its signature is valid"
  else
    echo "::warning::codesign does not accept the disk image's own app either - signatures not compared"
  fi
  "$staged/Contents/MacOS/Pinball Asset Decryptor" --check-bundle \
    || problem="the app made from the changed parts does not start"
}

problem=""
check
for m in ${mounted[@]+"${mounted[@]}"}; do hdiutil detach "$m" -quiet || true; done
if [ -n "$problem" ]; then
  # unproven is treated as wrong: the app falls back to the whole download
  gh release delete-asset "$TAG" "$(basename "$list")" --repo "$REPO" --yes
  if [ "$ext" = dmg ]; then
    gh release delete-asset "$TAG" "$(basename "$list" .delta.json.gz).delta.pack" --repo "$REPO" --yes
  fi
  echo "::error::$problem - the $PLATFORM delta assets were taken off $TAG; in-app updates to it download it whole"
  exit 1
fi
echo "an update from the changed parts gives the released app"
