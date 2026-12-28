#!/bin/bash
# bankturnjob.sh <key> <card> - a music-bank song's files in turn on Spike 2 (PAD-2587).
#
#   SET=<dir>       bankset.py's override set (its <dir>-modes and <dir>.env beside it)
#   SO=<object>     modes/sdk/sound_fire_mode.c built in (build_mode.sh -o fire.so mode_file.c sound_fire_mode.c)
#   WAVS=<dir>      the extract's audio folder (the game's own song, to match file 1 to)
#   RANDOM_ORDER=1  the set was built with --random;  FIRES=<n> (default 7)
#
# In attract the song's request is fired, 7 s of it recorded, then stopped (a song loops, and a fire while it plays
# starts nothing); tools/spike3_emu/proofs/bankturn.py check matches each recording to the song or a tone and to the
# file the runtime says it played.
. "$(cd "$(dirname "$0")/../.." && pwd)/rigjob.sh"
job_begin "${1:?usage: bankturnjob.sh <key> <card>}" "${2:?usage: bankturnjob.sh <key> <card>}"
[ -d "${SET:-}-modes" ] && [ -f "${SO:-}" ] && [ -d "${WAVS:-}" ] || job_fail "needs SET, SO and WAVS"
. "$SET.env"
S=$JOB_OUT/stage; mkdir -p "$S" "$JOB_OUT/check"
cp "$SET-modes/"* "$S/" && cp "$SO" "$S/pad_mode.so" || job_fail "could not stage"
sed -i '/^only$/d' "$S/sounds.cfg"
printf 'name IDLE TEST\ngame_modes stack\nseconds 5\ntrigger 0x1 99\nshots 0x1\naward 100\n' > "$S/mode.cfg"
bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail "tryit.sh install: $(tail -1 "$JOB_OUT/install.txt")"
rm -f "$DUMP/sound.fire" "$DUMP/sound.active" "$DUMP/sound.stop"
export PAD_MODE_SO=/lib/pad_mode.so PAD_OVERRIDE_DIR=$SET
job_boot
job_wait_attract "${PAD_BOOT_DEADLINE:-420}" || { cp "$DUMP/mode.log" "$JOB_OUT/mode.log" 2>/dev/null; job_fail "$JOB_WHY"; }
job_wait_log "$DUMP/mode.log" 'soundfire\] ready' 30 || true
job_sleep 5
C=$JOB_OUT/check; A=$DUMP/audio.raw
mark() { printf '{"label": "%s", "t": %s, "log": %s, "pcm": {"audio": %s}}\n' "$1" "$(date +%s.%N)" \
         "$(wc -l < "$DUMP/mode.log")" "$(stat -c %s "$A" 2>/dev/null || echo 0)" >> "$C/marks.jsonl"; }
: > "$C/marks.jsonl"
for k in $(seq 1 "${FIRES:-7}"); do
    mark "fire_$k"; printf '%s' "$REQ" > "$DUMP/sound.fire"; job_sleep 7; mark "end_$k"
    printf '%s' "$REQ" > "$DUMP/sound.stop"; job_sleep 3
done
cp "$A" "$C/pcm.audio" 2>/dev/null || job_fail "no audio.raw"
cp "$DUMP/mode.log" "$C/mode.log"; cp "$DUMP/mode.log" "$JOB_OUT/mode.log"
echo "[s3alsa] 'audio': 44100 Hz, 2 ch, format 2" > "$C/alsa.txt"
python3 -I "$RIG/../spike3_emu/proofs/bankturn.py" check "$C" "$WAVS/$ORIGINAL_NAME" ${RANDOM_ORDER:+--random} > "$JOB_OUT/check.txt" 2>&1; rc=$?
rm -f "$C/pcm.audio"
job_say "$(cat "$JOB_OUT/check.txt")"
[ $rc = 0 ] && job_pass "$(tail -2 "$JOB_OUT/check.txt" | tr '\n' ' ')" || job_fail "$(grep -m1 FAIL "$JOB_OUT/check.txt" | tail -1; tail -2 "$JOB_OUT/check.txt" | tr '\n' ' ')"
