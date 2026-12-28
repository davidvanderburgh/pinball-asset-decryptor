#!/bin/bash
# pad2078_film.sh <slot root> <out dir> <seconds> - the game's screen, frame after frame, as fast as padglhost answers
# (glshot.sh's request, polled quicker). Each PNG is named by the wall clock (ms); the caller scales by the game's speed.
D=$1/dump; O=$2; END=$(($(date +%s) + $3))
T=$(mktemp -d /tmp/pad2078film.XXXXXX); mkdir -p "$O"
while [ "$(date +%s)" -lt "$END" ]; do
    rm -f "$D/glshot.png"; : > "$D/glshot.req"; t=$(date +%s%3N)
    for _ in $(seq 100); do [ ! -e "$D/glshot.req" ] && [ -s "$D/glshot.png" ] && break; sleep 0.02; done
    [ -s "$D/glshot.png" ] && mv "$D/glshot.png" "$T/$t.png"
done
cp "$T"/*.png "$O"/; ls "$T" | wc -l; rm -rf "$T"
