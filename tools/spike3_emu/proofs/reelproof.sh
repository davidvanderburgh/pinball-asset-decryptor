#!/bin/bash
# reelproof.sh <first> <last> - PAD-2506: plays the game's own light shows <first>..<last> by their numbers, each EACH ms
# (700), on a Spike 3 title's rig (TITLE, CARD, OUT, TAG as s3proof.sh; hidden and muted). A number that stops the game
# is printed as "reel: HANG #n" and the reel goes on past it in a new run. A run that dies before its first show is
# tried again. show_reel_mode.c is the mode.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); unset PAD_AUDIO; SDK=$HERE/../../spike2_emu/modes/sdk
( set -a; . "$HERE/titles/$TITLE.env"; echo "$PORTNAME" ) > "/tmp/reel_port.$$"; PORTNAME=$(cat "/tmp/reel_port.$$"); rm -f "/tmp/reel_port.$$"
a=${1:?first}; b=${2:?last}; each=${EACH:-700}; TAG=${TAG:-reel_$TITLE}; OUT=${OUT:?}
so=/var/tmp/pad-s3proof/reel64.so
( flock 9; [ "$so" -nt "$HERE/show_reel_mode.c" ] && [ "$so" -nt "$HERE/../../spike2_emu/modes/sdk/pad_mode_runtime.c" ] \
    || bash "$HERE/build_probe.sh" "$so" "$HERE/show_reel_mode.c" > "$so.log" 2>&1 ) 9> "$so.lock"
[ -s "$so" ] || { tail -3 "$so.log"; exit 1; }
try=0
while [ "$a" -le "$b" ] && [ "$try" -lt "${TRIES:-8}" ]; do
  try=$((try+1)); SLOT=$(bash "$HERE/../s3slot.sh" free); t=${TAG}_$try; F=/var/tmp/pad-s3proof/reelf$SLOT
  rm -rf "$F"; mkdir -p "$F"; { cat "$SDK/ports/spike3/$PORTNAME"; printf '\nvalue reel_first %s\nvalue reel_last %s\nvalue reel_ms %s\n' "$a" "$b" "$each"; } > "$F/game.port"
  printf 'name IDLE TEST\ntrigger 0x1 99\nseconds 5\n' > "$F/mode.cfg"
  L=/var/tmp/pad-s3/slot$SLOT/connectivity.up/dump/mode.log
  secs=$(( 150 + (b - a + 1) * (each + 150) / 1000 ))
  ( for k in $(seq 1 "$secs"); do sleep 1; grep -aqs "reel: DONE" "$L" && { bash "$HERE/../s3launch.sh" --stop "$SLOT"; break; }
      [ "$k" -gt 25 ] && ! pgrep -f "s3run.sh .* --slot $SLOT( |\$)" > /dev/null && { pkill -f "proofs/play.sh $SLOT\$"; break; }
    done ) > /dev/null 2>&1 & w=$!
  SLOT=$SLOT TAG=$t PROOF=reel SO=$so FILES=$F SECS=$secs PAD_HIDDEN=1 bash "$HERE/s3proof.sh" > "$OUT/proof_$t.out" 2>&1
  kill "$w" 2> /dev/null
  n=$(grep -ao "reel: #[0-9]*" "$OUT/mode_$t.log" 2> /dev/null | tail -1 | tr -dc 0-9)
  echo "reel $TITLE run $try from $a: last #${n:-none}, $(grep -ac 'reel: #[0-9]* answered 1' "$OUT/mode_$t.log") played, $(grep -a 'exit [0-9]* after' "$OUT/run_$t.out" | head -1)"
  grep -aq "reel: DONE" "$OUT/mode_$t.log" && { a=$((b+1)); break; }
  [ -n "$n" ] && { grep -aq "= DISPATCH TIMEOUT\|= " <(grep -a "\[s3run\]   [0-9]* =" "$OUT/run_$t.out") && echo "reel: HANG #$n"; a=$((n+1)); }
done
[ "$a" -gt "$b" ] && echo "reel $TITLE ALL PLAYED to $b" || echo "reel $TITLE STOPPED at $a"
