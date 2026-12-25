#!/bin/bash
# publish_toolbox.sh - build a ready-made Mac container image and push it
# (PAD-2460). Run by .github/workflows/toolbox.yml; PAD_TOOLBOX_REGISTRY points
# it at a registry of your own for a test.
#
#   publish_toolbox.sh build <name> <arch>       one architecture (amd64, arm64)
#   publish_toolbox.sh join <name> <arch...>     the tag the app downloads
#
# A TAG IS NEVER PUBLISHED TWICE: it carries a checksum of its recipe, so one
# that is there is the right one, and pushing again would only give every Mac
# new layers to download.
#
# THE LAST IMAGE IS THE BUILD CACHE, and that is what makes an update small. A
# clean builder that ran the same apt-get again would make a layer with other
# bytes (file times), so a Mac would download it although nothing changed. The
# cache record travels inside the image (type=inline), and a layer whose recipe
# did not change is taken from latest-<arch> as it is.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=$(command -v python3 || command -v python)

cmd=${1:?build or join}; name=${2:?image name}; shift 2
ref=$("$PY" scripts/toolbox_image.py ref "$name")
repo=${ref%:*}
there() { docker buildx imagetools inspect "$1" >/dev/null 2>&1; }

if there "$ref"; then
    echo "$ref is published already"
    exit 0
fi

case "$cmd" in
    build)
        arch=${1:?architecture}
        if there "$ref-$arch"; then echo "$ref-$arch is published already"; exit 0; fi
        ctx=$(mktemp -d)
        trap 'rm -rf "$ctx"' EXIT
        "$PY" scripts/toolbox_image.py context "$name" "$ctx"
        cache=()
        if there "$repo:latest-$arch"; then
            cache=(--cache-from "type=registry,ref=$repo:latest-$arch")
            # kept so the update from it can be timed (scripts/time_toolbox.py)
            docker buildx imagetools create -t "$repo:previous-$arch" "$repo:latest-$arch"
        fi
        # --provenance=false: one plain image, which every Docker and Podman reads
        docker buildx build --platform "linux/$arch" --provenance=false \
            --progress plain ${cache[@]+"${cache[@]}"} --cache-to type=inline --push \
            -t "$ref-$arch" -t "$repo:latest-$arch" "$ctx"
        ;;
    join)
        [ $# -gt 0 ] || { echo "join needs the architectures" >&2; exit 2; }
        docker buildx imagetools create -t "$ref" "${@/#/$ref-}"
        ;;
    *) echo "unknown command: $cmd" >&2; exit 2 ;;
esac
