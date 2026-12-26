#!/bin/bash
# rulesproof.sh - PAD-2506: a mode's rules about the game's own modes, on a Spike 3 title's rig, in one game.
#   TITLE=fallout_le OUT=<dir> CARD=<card> bash rulesproof.sh "rule 19" "rule 21"
# Two of the game's own modes, by the way startmode.go asks for them (rule N / gmode N) and, when the port numbers its
# block lines apart, their block ids in BLOCK_X / BLOCK_Y. Four mode files:
#   PLACE TEST in_place_of X, 8 s     asked for X: ours runs in its place (X's own start is turned away)
#   DONE TEST  completed 1 X, 15 s    ours over X counted as X completed: it starts by itself
#                                     asked for Y meanwhile: held off ("block: the game's mode ..."), nothing starts
#   WITH TEST  with_game Y            asked for Y once more with no mode of ours up (the control): Y starts, ours beside it,
#                                     and ours ends when Y does (the ball drained)
# RULES=own: one file, OWN TEST game_modes own_game - it starts with the game and Y is held off for all of it.
# RULES=done with DONE_ID=<128+n>: one file, DONE TEST - it listens for that extra (a multiball, a song) and X is what gets
#   it completed: X is asked for, played (DONE_SWS) and drained to its end.
# RULES=with: the control and WITH TEST alone (Y a mode that ends by itself, a hurry-up, where a drained ball is served back).
# RULES=wizard with WIZARD=<name>: one file, WIZ TEST - a shot starts it and it hands over that mini-wizard of the game's.
# RULES=extras: one file, EXTRAS TEST - a shake at its start and on each shot (SHAKE=0: none), the game's own light shows
#   SHOWS="<start> <hit> <end>" by their numbers, and MODE_LINES="line|line" (a countdown, a held coil).
# TILT=1 ends the ball beside WITH TEST by tilting it, where a drained ball is served back.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); unset PAD_AUDIO
X=${1:?rule N or gmode N}; Y=${2:?rule N or gmode N}
export PAD_HIDDEN=1 TITLE CARD RULE_X=$X RULE_Y=$Y RULES=${RULES:-all}
export SLOT=${SLOT:-$(bash "$HERE/../s3slot.sh" free)} TAG=${TAG:-rules_$TITLE} OUT=${OUT:?}
bx=${BLOCK_X:-${X#* }}; by=${BLOCK_Y:-${Y#* }}
( set -a; . "$HERE/titles/$TITLE.env"; echo "${SHOT_BITS:-0x20000138}" ) > "/tmp/rules_bits.$SLOT"; bits=$(cat "/tmp/rules_bits.$SLOT")
F=/var/tmp/pad-s3proof/rules$SLOT; rm -rf "$F"; mkdir -p "$F" "$OUT"
if [ "$RULES" = own ]; then
  printf 'name OWN TEST\ngame_modes own_game\nshots %s\naward 1000000\n' "$bits" > "$F/mode.cfg"
elif [ "$RULES" = wizard ]; then
  printf 'name WIZ TEST\ntrigger %s 1\ngame_modes stack\ngame_wizard start %s\nseconds 40\nshots %s\naward 1000000\n' "$bits" "$WIZARD" "$bits" > "$F/mode.cfg"
elif [ "$RULES" = extras ]; then
  { printf 'name EXTRAS TEST\ntrigger %s 1\ngame_modes stack\nseconds 25\nshots %s\naward 1000000\n' "$bits" "$bits"
    [ "${SHAKE:-1}" = 1 ] && printf 'shake start 1000 2\nshake shot 300 1 %s\n' "$bits"
    set -- ${SHOWS:-}; [ $# = 3 ] && printf 'show_start #%s\nshow_hit #%s\nshow_end #%s\n' "$@"
    [ -n "${MODE_LINES:-}" ] && printf '%s\n' "$MODE_LINES" | tr '|' '\n'; } > "$F/mode.cfg"
elif [ "$RULES" = done ]; then
  printf 'name DONE TEST\nstarts_on completed 1 %s\nseconds 15\nshots %s\naward 1000000\n' "${DONE_ID:-$bx}" "$bits" > "$F/mode.cfg"
else
  printf 'name PLACE TEST\nin_place_of %s\nseconds 8\nshots %s\naward 1000000\n' "$bx" "$bits" > "$F/mode.cfg"
  printf 'name DONE TEST\nstarts_on completed 1 %s\nseconds 15\nshots %s\naward 1000000\n' "${DONE_ID:-$bx}" "$bits" > "$F/mode1.cfg"
  printf 'name WITH TEST\nstarts_on with_game %s\nshots %s\naward 1000000\n' "$by" "$bits" > "$F/mode2.cfg"
fi
export FILES=$F
rm -f "/tmp/rules_done.$SLOT"
# the run ends when the play does (not at its cap); FRAMES=1 keeps a picture of the glass every 15 s
( for k in $(seq 1 "${SECS:-330}"); do sleep 1
    [ -e "/tmp/rules_done.$SLOT" ] && { bash "$HERE/../s3launch.sh" --stop "$SLOT"; break; }
    # a run that died (or never began: its card is not unpacked) leaves its play waiting for a game
    [ "$k" -gt 20 ] && ! pgrep -f "s3run.sh .* --slot $SLOT( |\$)" > /dev/null && { pkill -f "proofs/play.sh $SLOT\$"; break; }
    [ "${FRAMES:-0}" = 1 ] && [ $((k % 15)) = 0 ] && {
      f=$(ls "/var/tmp/pad-s3/slot$SLOT"/frames/frame_*.png 2> /dev/null | sort -t_ -k2 -n | tail -2 | head -1)
      [ -n "$f" ] && cp "$f" "$OUT/glass_${TAG}_$(printf %03d "$k").png"; }
  done ) > /dev/null 2>&1 & watch=$!
PROOF=rules SECS=${SECS:-330} bash "$HERE/s3proof.sh" > "$OUT/proof_$TAG.out" 2>&1
kill "$watch" 2> /dev/null
grep -aE "PLACE TEST|DONE TEST|WITH TEST|OWN TEST|WIZ TEST|EXTRAS TEST|shake|show #|coil_hold|callout|game wizard|block:|follow:|place|start a mode:|completed|own game" "$OUT/mode_$TAG.log" \
  | cut -c1-220 > "$OUT/rules_$TAG.log"
grep -a "^\[rules\]" "$OUT/play_$TAG.out"; echo "RULES $TITLE DONE"
