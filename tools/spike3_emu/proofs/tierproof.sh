#!/bin/bash
# tierproof.sh - do the four speakers of a Spike 3 panel each play their own steps? (PAD-2677) As root in WSL, hidden and
# muted, on a free rig slot:
#
#   STAGECARD=<the build in the card store> CARD=<its card image> REL=audio/music_cat01_0000.wav REQ=95 OUT=<dir>
#   [FIRES=2] [SETTLE=45] [TITLE=<titles/*.env: start a game first>] bash tierproof.sh
#
# tiershow.py stages the set the app would; sound_fire_mode.c fires REQ in attract, whose files play in turn, one with the
# show "four" and one with "plain"; cabrec.py records the panel's LEDs beside the game and tiershow.py checks them. Ends
# with TIERPROOF_DONE; exit 0 PASS, 1 FAIL, 2 no run.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../../.." && pwd)
S3=$REPO/tools/spike3_emu; SDK=$REPO/tools/spike2_emu/modes/sdk
say() { echo "[tierproof] $*"; }
done_() { say "TIERPROOF_DONE"; exit "$1"; }
: "${STAGECARD:?}" "${CARD:?}" "${REL:?}" "${REQ:?}" "${OUT:?}"
T=/var/tmp/pad-tierproof; C=$OUT
rm -rf "$T" "$C"; mkdir -p "$T" "$C"
python3 "$HERE/tiershow.py" stage "$STAGECARD" "$T/stage" "$REL" > "$C/stage.out" 2> "$C/stage.err" \
    || { cat "$C/stage.out"; tail -5 "$C/stage.err"; done_ 2; }
eval "$(grep -E '^FILES=' "$C/stage.out")"
SO=$T/fire64.so
( cd "$SDK" && CC=$(bash "$S3/xgcc.sh") bash build_mode.sh -a a64 -o "$SO" mode_file.c sound_fire_mode.c ) \
    > "$C/build.out" 2>&1 || { tail -5 "$C/build.out"; done_ 2; }
cp "$FILES/sounds.cfg" "$FILES/cabshow.cfg" "$C/"
sed -i '/^only$/d' "$FILES/sounds.cfg" "$FILES/cabshow.cfg"
printf 'name IDLE TEST\ngame_modes stack\nseconds 5\ntrigger 0x1 99\nshots 0x1\naward 100\n' > "$FILES/mode.cfg"
if [ -n "${RIGLOCK=/var/tmp/pad2204-rig.lock}" ]; then exec 9>"$RIGLOCK"; say "waiting for $RIGLOCK"; flock 9; fi
SLOT=${SLOT:-$(bash "$S3/s3slot.sh" free)}; SD=/var/tmp/pad-s3/slot$SLOT; D=$SD/connectivity.up/dump
say "slot $SLOT, request $REQ"
env PAD_LABEL="${PAD_LABEL:-PAD-2677}" PAD_HIDDEN=1 PAD_S3_AUDIO_OUT=1 PAD_S3_LAMPS=1 PAD_S3_MODE_SO="$SO" PAD_S3_MODE_FILES="$FILES" \
    bash "$S3/s3run.sh" "$CARD" --slot "$SLOT" --fresh --bus --bridge --secs "${RUN_SECS:-600}" > "$C/run.out" 2>&1 9>&- &
RUN=$!
stop() { bash "$S3/s3launch.sh" --stop "$SLOT" > /dev/null 2>&1; wait "$RUN" 2>/dev/null; }
fire() { local p; printf '%s' "$1" > "$T/fire"          # through the game's own mount namespace, as edmusproof.sh
         for p in $(pgrep -f "/games/"); do
             [ "$(readlink /proc/$p/root)" = "$SD/root" ] || continue
             nsenter -t "$p" -m -- cp "$T/fire" "$SD/root/connectivity/dump/$2" && return
         done; say "no game process to fire $1"; }
lines() { wc -l < "$D/mode.log"; }
sleep 20                                                 # --fresh empties the slot first
for i in $(seq 1 400); do grep -aq "sound.fire / sound.active" "$D/mode.log" 2>/dev/null && break
                         kill -0 "$RUN" 2>/dev/null || break; sleep 1; done
grep -aq "sound.fire" "$D/mode.log" 2>/dev/null || {
    say "the runtime never said it was ready"; cp "$D/mode.log" "$C/" 2>/dev/null; stop; done_ 2; }
say "runtime ready; settling ${SETTLE:-45}s"; sleep "${SETTLE:-45}"
if [ -n "${TITLE:-}" ]; then                              # a title that plays no song in attract: a game first
    ( set -a; . "$HERE/titles/$TITLE.env"; set +a
      PROOF=game HOLD=900 bash "$HERE/play.sh" "$SLOT" > "$C/play.out" 2>&1 ) 9>&- & PLAY=$!
    for i in $(seq 1 240); do grep -q "plunge [0-9]*:" "$C/play.out" 2>/dev/null && break; sleep 1; done
    tail -2 "$C/play.out"; sleep 12
fi
rc=0
for k in $(seq 1 "${FIRES:-2}"); do
    a=$(lines); fire "$REQ 255 -1" sound.prio; sleep 1; fire "$REQ" sound.fire; sleep 1.5
    which=$(tail -n +$((a + 1)) "$D/mode.log" | sed -n 's/.*expression lights: show "\([^"]*\)" (.*/\1/p' | head -1)
    bash "$S3/s3launch.sh" --cabrec "$SLOT" "$C/$k.rec" 4 25 "$(python3 "$HERE/tiershow.py" map)" > "$C/$k.txt" 2>&1
    say "fire $k: show \"$which\", $(tail -1 "$C/$k.txt")"
    case "$which" in four|plain) python3 "$HERE/tiershow.py" check "$C/$k.rec" "$which" | tee -a "$C/verdict.txt"
                                 [ "${PIPESTATUS[0]}" = 0 ] || rc=1 ;; *) rc=1 ;; esac
    fire "$REQ" sound.stop; sleep 3
done
[ -n "${PLAY:-}" ] && { pkill -P "$PLAY"; kill "$PLAY"; } 2>/dev/null
stop
cp "$D/mode.log" "$C/mode.log" 2>/dev/null
grep -q "four" "$C/verdict.txt" && grep -q "plain" "$C/verdict.txt" || rc=1
rm -rf "$T"
done_ "$rc"
