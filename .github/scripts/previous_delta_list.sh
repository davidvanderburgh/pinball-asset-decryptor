#!/usr/bin/env bash
# Download the newest earlier release's delta file list for one platform and
# print its path; prints nothing when no release has one (PAD-1519, PAD-2652).
# It looks far back because a Mac build is sometimes dropped from a run of
# releases (PAD-2110).
#
# Usage:  previous_delta_list.sh TAG PLATFORM DIR   (GH_TOKEN,
#         GITHUB_REPOSITORY)
set -uo pipefail

TAG=${1:?usage: previous_delta_list.sh TAG PLATFORM DIR}
PLATFORM=${2:?}
DIR=${3:?}
REPO=${GITHUB_REPOSITORY:?GITHUB_REPOSITORY is not set}
LOOK_BACK=${DELTA_LOOK_BACK:-100}

tags=$(gh api "repos/$REPO/releases?per_page=$LOOK_BACK" \
         --jq ".[] | select(.draft | not) | select(.prerelease | not)
               | select(any(.assets[]; .name | endswith(\"_$PLATFORM.delta.json.gz\")))
               | .tag_name" 2>/dev/null || true)
for t in $tags; do
  [ "$t" = "$TAG" ] && continue
  case "$t" in v[0-9]*) ;; *) continue ;; esac
  if gh release download "$t" --repo "$REPO" --pattern "*_$PLATFORM.delta.json.gz" \
       --dir "$DIR" >/dev/null 2>&1; then
    list=$(ls "$DIR"/*_"$PLATFORM".delta.json.gz 2>/dev/null | head -n 1)
    [ -n "$list" ] && { echo "$list"; break; }
  fi
done
exit 0
