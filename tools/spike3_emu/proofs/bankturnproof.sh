#!/bin/bash
# bankturnproof.sh - do a music-bank song's files play in turn on a Spike 3 build? (PAD-2587; Fallout LE 0.83)
# As root in WSL, hidden and muted, on a free rig slot:
#
#   STAGECARD=<the build in the card store> CARD=<its card image> REL=audio/music_cat01_0000.wav REQ=95
#   ORIGINAL=<that song as extracted, .wav> [RANDOM_ORDER=1] [FIRES=7] [SETTLE=45] [TAG=<name>] OUT=<dir>
#   bash bankturnproof.sh
#
# REQ is the request whose sound id is the bank's own (<bank> << 16 | n) in that build's sound_requests.tsv: builds number
# them differently (Fallout LE 0.82's 65 is 0.83's 95).
#
# bankturn.py stage builds the Try it set the app would (the song itself is file 1, a 1000 Hz and a 2000 Hz file follow);
# the card boots with it and sound_fire_mode.c (a rig instrument) fires REQ in attract. bankturn.py check matches what
# was recorded after each fire to the song or a tone, and to the file the runtime says it played. The last line is
# BANKTURN_DONE; exit 0 PASS, 1 FAIL, 2 no run.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../../.." && pwd)
S3=$REPO/tools/spike3_emu; SDK=$REPO/tools/spike2_emu/modes/sdk
say() { echo "[bankturn] $*"; }
done_() { say "BANKTURN_DONE"; exit "$1"; }
: "${STAGECARD:?}" "${CARD:?}" "${REL:?}" "${REQ:?}" "${ORIGINAL:?}" "${OUT:?}"
TAG=${TAG:-run}; T=/var/tmp/pad-bankturn/$TAG; C=$OUT/$TAG; R=${RANDOM_ORDER:+--random}
rm -rf "$T" "$C"; mkdir -p "$T/check" "$C"
if [ -n "${RIGLOCK=/var/tmp/pad2204-rig.lock}" ]; then exec 9>"$RIGLOCK"; say "waiting for $RIGLOCK"; flock 9; fi
[ -d "$STAGECARD" ] || { say "the card is not in the store"; done_ 2; }
python3 -I "$HERE/bankturn.py" stage "$STAGECARD" "$T/stage" "$REL" "$ORIGINAL" $R > "$C/stage.out" 2> "$C/stage.err" \
    || { cat "$C/stage.out"; tail -5 "$C/stage.err"; done_ 2; }
eval "$(grep -E '^[A-Z_]+=' "$C/stage.out")"
SO=$T/fire64.so
( cd "$SDK" && CC=$(bash "$S3/xgcc.sh") bash build_mode.sh -a a64 -o "$SO" mode_file.c sound_fire_mode.c ) \
    > "$C/build.out" 2>&1 || { tail -5 "$C/build.out"; done_ 2; }
cp "$FILES/sounds.cfg" "$C/sounds.cfg"
sed -i '/^only$/d' "$FILES/sounds.cfg"
printf 'name IDLE TEST\ngame_modes stack\nseconds 5\ntrigger 0x1 99\nshots 0x1\naward 100\n' > "$FILES/mode.cfg"
SLOT=${SLOT:-$(bash "$S3/s3slot.sh" free)}; SD=/var/tmp/pad-s3/slot$SLOT; D=$SD/connectivity.up/dump
say "slot $SLOT, request $REQ, ${SECS}s"
env PAD_LABEL="${PAD_LABEL:-PAD-bankturn}" PAD_HIDDEN=1 PAD_S3_AUDIO_OUT=1 PAD_S3_MODE_SO="$SO" PAD_S3_MODE_FILES="$FILES" \
    bash "$S3/s3run.sh" "$CARD" --slot "$SLOT" --fresh --bus --bridge --secs "${RUN_SECS:-900}" > "$C/run.out" 2>&1 9>&- &
RUN=$!
stop() { bash "$S3/s3launch.sh" --stop "$SLOT" > /dev/null 2>&1; wait "$RUN" 2>/dev/null; }
fire() { local p; printf '%s' "$1" > "$T/fire"          # through the game's own mount namespace, as edmusproof.sh
         for p in $(pgrep -f "/games/"); do
             [ "$(readlink /proc/$p/root)" = "$SD/root" ] || continue
             nsenter -t "$p" -m -- cp "$T/fire" "$SD/root/connectivity/dump/${2:-sound.fire}" && return
         done; say "no game process to fire $1"; }
sleep 20                                                 # --fresh empties the slot first
for i in $(seq 1 600); do grep -aq "sound.fire / sound.active" "$D/mode.log" 2>/dev/null && break
                         kill -0 "$RUN" 2>/dev/null || break; sleep 1; done
grep -aq "sound.fire" "$D/mode.log" 2>/dev/null || {
    say "the runtime never said it was ready"; cp "$D/mode.log" "$C/" 2>/dev/null; stop; done_ 2; }
say "runtime ready; settling ${SETTLE:-45}s"; sleep "${SETTLE:-45}"
: > "$C/marks.jsonl"
for k in $(seq 1 "${FIRES:-7}"); do
    python3 -I "$HERE/edmus.py" mark "$D" "$C/marks.jsonl" "fire_$k"
    fire "$REQ"; sleep "$(awk -v s="$SECS" 'BEGIN { print s + 2.5 }')"
    python3 -I "$HERE/edmus.py" mark "$D" "$C/marks.jsonl" "end_$k"
    fire "$REQ" sound.stop; sleep 2.5                    # what is left of the song: a fire while it plays starts nothing
done
for f in "$D"/pcm.*; do [ -f "$f" ] && cp "$f" "$T/check/"; done
stop
grep -a '^\[s3alsa\]' "$SD/game.err" > "$C/alsa.txt" 2>/dev/null
cp "$D/mode.log" "$C/mode.log" 2>/dev/null
cp "$C/mode.log" "$C/alsa.txt" "$C/marks.jsonl" "$T/check/"
python3 -I "$HERE/bankturn.py" check "$T/check" "$ORIGINAL" $R; rc=$?
cp "$T/check/verdict.txt" "$C/" 2>/dev/null
rm -rf "$T"
done_ $rc
