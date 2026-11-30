# s3soundcensus.sh - the sound census of a Spike 3 build (PAD-1607's step 1, rebuilt in the repo by PAD-1727): every
# request the game's sound worker takes in attract and a game with every playfield switch of the port pressed in each
# ball. The card runs stock (soundlog.on + soundlog.only: the runtime hooks the sound worker and nothing else). As root
# in WSL, hidden and muted:
#
#   TITLE=<game> [CARD=<a .raw or a stored card's folder>] [SLOT=N] OUT=<dir> bash s3soundcensus.sh
#
# Writes $OUT/mode_soundcensus.log (the `[pad] sound <request> <n>` lines) for `s3carriers.py pick`.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../.." && pwd)
SLOT=${SLOT:-$(bash "$REPO/tools/spike3_emu/s3slot.sh" free)}; OUT=${OUT:-/var/tmp/pad-s3soundcensus}; mkdir -p "$OUT"
[ -f "$HERE/titles/${TITLE:-}.env" ] && { set -a; . "$HERE/titles/$TITLE.env"; set +a; }
PORT=${PORT:-$REPO/tools/spike2_emu/modes/sdk/ports/spike3/${PORTNAME:?TITLE or PORTNAME}}
W=/var/tmp/pad-s3soundcensus/s$SLOT; mkdir -p "$W/modes"; rm -f "$W"/modes/*
: > "$W/modes/soundlog.on"; : > "$W/modes/soundlog.only"; : > "$W/modes/none.cfg"
# the port's switch lines (`switch <id> <mask> <name>`) are its playfield switches: every one pressed in each ball
grep '^switch ' "$PORT" | awk '{$1 = $2 = $3 = ""; sub(/^ +/, ""); print toupper($0)}' > "$W/names.txt"
echo "soundcensus: slot $SLOT, $(wc -l < "$W/names.txt") switches, ${SWEEP_BALLS:-6} balls"
MODES="$W/modes" CFG=none.cfg EXTRA="soundlog.on soundlog.only" PORT="$PORT" SWEEP_NAMES="$W/names.txt" PROOF=sweep \
  ATTRACT_WAIT=${ATTRACT_WAIT:-120} SECS=${SECS:-900} TAG=soundcensus SLOT=$SLOT OUT="$OUT" bash "$HERE/s3proof.sh"
echo "soundcensus: $(grep -ac '\[pad\] sound ' "$OUT/mode_soundcensus.log") sound lines, $(grep -ao '\[pad\] sound [0-9]*' "$OUT/mode_soundcensus.log" | sort -u | wc -l) requests: $OUT/mode_soundcensus.log"
