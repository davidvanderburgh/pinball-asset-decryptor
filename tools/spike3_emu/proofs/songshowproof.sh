#!/bin/bash
# songshowproof.sh - does each song the owner added play its own expression light show on a Spike 3 build? (PAD-2637)
# As root in WSL, hidden and muted, on a free rig slot:
#
#   STAGECARD=<the build in the card store> CARD=<its card image> REL=audio/music_cat01_0000.wav REQ=95 OUT=<dir>
#   PHASE=turn|mode1|mode2|mode3 [FIRES=5] [SETTLE=45] bash songshowproof.sh
#
# songshow.py stages the set the app would; sound_fire_mode.c fires REQ in attract, and songshow.py check matches the show
# the runtime starts to the file it says it plays. Ends with SONGSHOW_DONE; exit 0 PASS, 1 FAIL, 2 no run.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../../.." && pwd)
S3=$REPO/tools/spike3_emu; SDK=$REPO/tools/spike2_emu/modes/sdk
say() { echo "[songshow] $*"; }
done_() { say "SONGSHOW_DONE"; exit "$1"; }
: "${STAGECARD:?}" "${CARD:?}" "${REL:?}" "${REQ:?}" "${PHASE:?}" "${OUT:?}"
T=/var/tmp/pad-songshow/$PHASE; C=$OUT/$PHASE
rm -rf "$T" "$C"; mkdir -p "$T" "$C"
python3 "$HERE/songshow.py" stage3 "$STAGECARD" "$T/stage" "$PHASE" "$REL" > "$C/stage.out" 2> "$C/stage.err" \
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
say "$PHASE: slot $SLOT, request $REQ"
env PAD_LABEL="${PAD_LABEL:-PAD-2637}" PAD_HIDDEN=1 PAD_S3_AUDIO_OUT=1 PAD_S3_MODE_SO="$SO" PAD_S3_MODE_FILES="$FILES" \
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
for k in $(seq 1 "${FIRES:-5}"); do
    a=$(lines); fire "$REQ" sound.fire; sleep 5
    fire "$REQ" sound.stop; sleep 3
    echo "$REQ $a $(lines)" >> "$C/marks.txt"
done
stop
cp "$D/mode.log" "$C/mode.log" 2>/dev/null
python3 "$HERE/songshow.py" check "$C/mode.log" "$C/marks.txt" "$PHASE" | tee "$C/verdict.txt"; rc=${PIPESTATUS[0]}
rm -rf "$T"
done_ "$rc"
