#!/bin/bash
# stockshowproof.sh - Fallout's own expression light shows on the Spike 3 rig (PAD-2643). As root in WSL, hidden, muted:
#
#   STAGECARD=<the build in the card store> CARD=<its card image> OUT=<dir> [SLOT=n] [SECS=6] bash stockshowproof.sh
#
# stockshow.py stages a card show that puts song C5's own show (from 30 s in) with song C4. play.sh starts a game (the
# game paints its shows only in one: attract sparkles white), sound_fire_mode.c fires songs in it, and s3launch.sh
# --cabrec (the app's Record) samples the cabinet: C5, C7, C6, C8, C9 and 67 must show the
# frames read for them off the program (the game's own painter), C4 must show C5's from 30 s on (the card's show, off
# the game's memory). PATTERNS=1 (PAD-2683): patternshow.py's set instead, light by light patterns with song C4: an edited
# copy of C5's show, then a second of it over and over, each held to its frames light for light.
# Ends with STOCKSHOW_DONE; exit 0 PASS, 1 FAIL, 2 no run.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../../.." && pwd)
S3=$REPO/tools/spike3_emu; SDK=$REPO/tools/spike2_emu/modes/sdk; PORT=$SDK/ports/spike3/${PORTNAME:-fallout_le-0.83}.port
say() { echo "[stockshow] $*"; }
done_() { say "STOCKSHOW_DONE"; exit "$1"; }
: "${STAGECARD:?}" "${CARD:?}" "${OUT:?}"
STAGER=stockshow.py; [ -z "${PATTERNS:-}" ] || STAGER=patternshow.py
T=/var/tmp/pad-stockshow-$$; rm -rf "$T" "$OUT"; mkdir -p "$T" "$OUT"
python3 "$HERE/$STAGER" stage "$STAGECARD" "$T/stage" > "$OUT/stage.out" 2> "$OUT/stage.err" \
    || { tail -8 "$OUT/stage.err"; done_ 2; }
eval "$(grep -E '^FILES=' "$OUT/stage.out")"
MAP=$(python3 "$HERE/stockshow.py" map "$PORT") || done_ 2
( cd "$SDK" && CC=$(bash "$S3/xgcc.sh") bash build_mode.sh -a a64 -o "$T/fire64.so" mode_file.c sound_fire_mode.c ) \
    > "$OUT/build.out" 2>&1 || { tail -5 "$OUT/build.out"; done_ 2; }
cp "$FILES/cabshow.cfg" "$OUT/"
[ -z "${PATTERNS:-}" ] || { eval "$(grep -E '^RECS=' "$OUT/stage.out")"; mkdir "$OUT/patterns"; cp "$RECS"/* "$OUT/patterns/"; SONGS=" "; }
sed -i '/^only$/d' "$FILES/cabshow.cfg"; [ -f "$FILES/sounds.cfg" ] && sed -i '/^only$/d' "$FILES/sounds.cfg"
printf 'name IDLE TEST\ngame_modes stack\nseconds 5\ntrigger 0x1 99\nshots 0x1\naward 100\n' > "$FILES/mode.cfg"
SLOT=${SLOT:-$(bash "$S3/s3slot.sh" free)}; SD=/var/tmp/pad-s3/slot$SLOT; D=$SD/connectivity.up/dump
say "slot $SLOT"
env PAD_LABEL="${PAD_LABEL:-PAD-2643}" PAD_HIDDEN=1 PAD_S3_AUDIO_OUT=1 PAD_S3_LAMPS=1 PAD_S3_MODE_SO="$T/fire64.so" \
    PAD_S3_MODE_FILES="$FILES" bash "$S3/s3run.sh" "$CARD" --slot "$SLOT" --fresh --bus --bridge \
    --secs "${RUN_SECS:-900}" > "$OUT/run.out" 2>&1 &
RUN=$!
stop() { bash "$S3/s3launch.sh" --stop "$SLOT" > /dev/null 2>&1; wait "$RUN" 2>/dev/null; }
fire() { local p; printf '%s' "$1" > "$T/fire"           # through the game's own mount namespace, as songshowproof.sh
         for p in $(pgrep -f "/games/"); do
             [ "$(readlink /proc/$p/root)" = "$SD/root" ] || continue
             nsenter -t "$p" -m -- cp "$T/fire" "$SD/root/connectivity/dump/$2" && return
         done; say "no game process to fire $1"; }
sleep 15                                                  # --fresh empties the slot first
for i in $(seq 1 400); do grep -aq "sound.fire / sound.active" "$D/mode.log" 2>/dev/null && break
                         kill -0 "$RUN" 2>/dev/null || break; sleep 1; done
grep -aq "sound.fire" "$D/mode.log" 2>/dev/null || {
    say "the runtime never said it was ready"; tail -5 "$OUT/run.out"; cp "$D/mode.log" "$OUT/" 2>/dev/null; stop; done_ 2; }
grep -a "expression lights" "$D/mode.log"
( set -a; . "$HERE/titles/${TITLE:-fallout_le}.env"; set +a
  PROOF=game HOLD=900 bash "$HERE/play.sh" "$SLOT" > "$OUT/play.out" 2>&1 ) & PLAY=$!
for i in $(seq 1 300); do grep -q "plunge [0-9]*:" "$OUT/play.out" 2>/dev/null && break; sleep 1; done
tail -3 "$OUT/play.out"; sleep 12
rc=0
GAME=$(ls "$STAGECARD"/games/*/game* 2>/dev/null | head -1); GAME=${PROGRAM:-$GAME}
for r in ${SONGS:-197 199 198 200 201 103 196}; do
    want=$r; [ "$r" = 196 ] && want=197
    fire "$r 255 -1" sound.prio; sleep 1; fire "$r" sound.fire      # over the music of the game
    python3 "$HERE/stockshow.py" playing "$SLOT" "$r"; sleep 4
    bash "$S3/s3launch.sh" --cabrec "$SLOT" "$OUT/$r.rec" "${SECS:-6}" 25 "$MAP" | tail -1
    fire "$r" sound.stop; sleep 2
    python3 "$HERE/stockshow.py" check "$GAME" "$OUT/$r.rec" "$PORT" "$want" | sed "s/^/song $r: /" | tee -a "$OUT/verdict.txt"
done
if [ -n "${PATTERNS:-}" ]; then
    fire "196 255 -1" sound.prio; sleep 1; fire 196 sound.fire; T0=$(date +%s)
    python3 "$HERE/stockshow.py" playing "$SLOT" 196; sleep 4
    for w in edited:Edited cut:Cut; do
        bash "$S3/s3launch.sh" --cabrec "$SLOT" "$OUT/${w%:*}.rec" 6 25 "$MAP" | tail -1
        python3 "$HERE/patternshow.py" check "$OUT/patterns/${w#*:}.bin" "$OUT/${w%:*}.rec" "${w%:*}" | tee -a "$OUT/verdict.txt"
        while [ $(($(date +%s) - T0)) -lt 26 ]; do sleep 1; done
    done
    fire 196 sound.stop
fi
pkill -P "$PLAY" 2>/dev/null; kill "$PLAY" 2>/dev/null
stop
cp "$D/mode.log" "$OUT/mode.log" 2>/dev/null
grep -c PASS "$OUT/verdict.txt" | sed 's/^/[stockshow] songs that passed: /'; grep -q FAIL "$OUT/verdict.txt" && rc=1
rm -rf "$T"
done_ "$rc"
