#!/bin/bash
# partsproof.sh - one run that shows a mode's own sounds, its lights and its wait for a multiball (PAD-2505). As root in
# WSL, hidden and muted:
#   TITLE=<titles/ name> CARD=<store card folder> MB_MODES="rule 24|gmode 2" [CALLS=1,2,..] [MUSIC=1,..] \
#   [SHOTS="a|b"] [SLOT=n] OUT=<folder> bash partsproof.sh
# MB_MODES: the game's own multiballs, asked for by the port's start routes, each tried until two balls are up.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); unset PAD_AUDIO
export PAD_HIDDEN=1 PAD_S3_AUDIO_OUT=1 PAD_S3_LAMPS=1 TITLE CARD MB_MODES
export SLOT=${SLOT:-$(bash "$HERE/../s3slot.sh" free)} TAG=${TAG:-parts} OUT=${OUT:?}
ST=/var/tmp/pad-partsproof/s$SLOT; mkdir -p "$OUT" "$ST"
echo "$TITLE on slot $SLOT, $(date +%T)"
python3 "$HERE/partsproof.py" stage "$CARD" "$ST/set" ${CALLS:+--calls "$CALLS"} ${MUSIC:+--music "$MUSIC"} \
    ${SHOTS:+--shots "$SHOTS"} > "$OUT/stage_$TAG.env" 2> "$OUT/stage_$TAG.log" \
    || { cat "$OUT/stage_$TAG.env"; tail -5 "$OUT/stage_$TAG.log"; exit 2; }
set -a; . "$OUT/stage_$TAG.env"; set +a
python3 "$HERE/partsproof.py" watch "$SLOT" "$ST/$TAG.npz" > "$OUT/watch_$TAG.log" 2>&1 & w=$!
PROOF=parts SECS=${SECS:-420} bash "$HERE/s3proof.sh"
: > "$ST/$TAG.npz.stop"; wait $w
cp "$ST/$TAG.npz" "$OUT/"; cp "/var/tmp/pad-s3/slot$SLOT/connectivity.up/dump/pcm.default" "$ST/pcm"
python3 "$HERE/partsproof.py" check "$ST/$TAG.npz" "$ST/pcm" "$PORT" > "$OUT/check_$TAG.log" 2>&1
tail -1 "$OUT/check_$TAG.log"; echo "PARTS $TITLE DONE $(date +%T)"
