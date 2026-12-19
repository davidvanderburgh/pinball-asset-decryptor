#!/bin/bash
# clipproof.sh - does a mode's title clip reach the glass on this Spike 3 build? (PAD-2204; first build: Walking Dead
# Remastered LE 0.95). As root in WSL, hidden and muted, on rig slot $SLOT:
#
#   [TITLE=<game>] [CARD=<image name in D:\Pinball\images\Stern\spike3, or a full path>] [STAGECARD=<the same build in
#   the card store, /mnt/wsl/cards/spike3/cards/<id>>] [BANK=<bank md5>] [SLOT=88] [RIGLOCK=<lock file>]
#   TAG=<name> OUT=<a Windows dir as /mnt/c/...> bash clipproof.sh
#
# clipproof.py stage builds the Modes tab's Try it set of one mode, CLIP TEST (a magenta title card as its start
# clip, started by the port's example start shot x3), from STAGECARD (or CARD); s3proof.sh (FILES=) boots CARD with
# it and plays a game (PROOF=mode). Frames from the slot's frame dump land in $OUT/clip_<tag>/: before.png (the ball
# just plunged) and after_<n>s.png, n seconds after the runtime logs "CLIP TEST START". clipproof.py measure prints
# each frame's magenta share and PASS (some frame after the start >= 10%, the frame before ~0%) or FAIL (exit 1).
# Exit 2: the set could not be staged (REFUSED: why). RIGLOCK: flock'ed (fd 9) for the whole run, slot pick included.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../.." && pwd)
TAG=${TAG:-clip}; OUT=${OUT:-/var/tmp/pad-clipproof}
if [ -n "${TITLE:-}" ]; then
    [ -f "$HERE/titles/$TITLE.env" ] || { echo "clipproof: no titles/$TITLE.env" >&2; exit 2; }
    set -a; . "$HERE/titles/$TITLE.env"; set +a
fi
CARD=${CARD:?a Spike 3 card (TITLE= names its own)}
case $CARD in /*) ;; *) CARD=/mnt/d/Pinball/images/Stern/spike3/$CARD ;; esac
if [ -n "${RIGLOCK:-}" ]; then exec 9>"$RIGLOCK"; echo "[clip] waiting for $RIGLOCK"; flock 9; fi
SLOT=${SLOT:-$(bash "$REPO/tools/spike3_emu/s3slot.sh" free)}
C=$OUT/clip_$TAG; ST=/var/tmp/pad-clipproof/stage_$TAG   # the staged set holds the card's rewritten scenes: kept off Windows
rm -rf "$C" "$ST"; mkdir -p "$C"
python3 -I "$HERE/clipproof.py" stage "${STAGECARD:-$CARD}" "$ST" ${BANK:+--bank "$BANK"} > "$C/stage.out" || {
    cat "$C/stage.out"; exit 2; }
eval "$(grep -E '^(SO|FILES|KEY|BANK|TRIGGER_SW|SHOT_SWS)=' "$C/stage.out")"
echo "[clip] $KEY: bank $BANK, started by $TRIGGER_SW x3, slot $SLOT"
SD=/var/tmp/pad-s3/slot$SLOT; D=$SD/connectivity.up/dump; P=/var/tmp/pad-s3proof/s$SLOT/play_$TAG.out
rm -f "$P"
grab() { local f; f=$(ls -t "$SD/frames" 2>/dev/null | sed -n 2p)   # the newest can be half written
         [ -n "$f" ] && cp "$SD/frames/$f" "$C/$1" || echo "[clip] no frame for $1"; }
(
  sleep 20   # s3proof's --fresh empties the slot first
  for i in $(seq 1 400); do grep -aq "plunge 1" "$P" 2>/dev/null && break; sleep 1; done
  sleep 2; grab before.png
  for i in $(seq 1 240); do grep -aqF "CLIP TEST START (" "$D/mode.log" 2>/dev/null && break; sleep 0.5; done
  t0=$(date +%s.%N); echo "[clip] mode start seen"
  for n in 0 1 2 3 5 8; do
    sleep "$(awk -v a="$t0" -v n="$n" -v b="$(date +%s.%N)" 'BEGIN { d = a + n - b; print (d > 0 ? d : 0) }')"
    grab "after_${n}s.png"
  done
) > "$C/grab.out" 2>&1 &
SO=$SO FILES=$FILES PROOF=mode TRIGGER_SW=$TRIGGER_SW SHOT_SWS=$SHOT_SWS ATTRACT_WAIT=${ATTRACT_WAIT:-60} \
  SECS=${SECS:-230} CARD=$CARD SLOT=$SLOT TAG=$TAG OUT=$C PAD_LABEL=${PAD_LABEL:-PAD-clipproof} \
  bash "$HERE/s3proof.sh"
wait
cat "$C/grab.out"
grep -a -E 'CLIP TEST START|clip "' "$C/mode_$TAG.log" 2>/dev/null | head -5
ls "$C"/after_*s.png >/dev/null 2>&1 && [ -f "$C/before.png" ] || { echo "FAIL: the frames were not caught (see $C)"; exit 1; }
A=(); for n in 0 1 2 3 5 8; do [ -f "$C/after_${n}s.png" ] && A+=("$C/after_${n}s.png"); done
python3 -I "$HERE/clipproof.py" measure "$C/before.png" "${A[@]}"
