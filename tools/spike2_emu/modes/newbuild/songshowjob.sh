#!/bin/bash
# songshowjob.sh <key> <card> - an expression light show for each added song on Spike 2 (PAD-2637).
#
#   SET=<dir>   the override set of tools/spike3_emu/proofs/songshow.py stage2 (its <dir>-modes and <dir>.env beside it)
#   SO=<object> modes/sdk/sound_fire_mode.c built in (build_mode.sh -o fire.so mode_file.c sound_fire_mode.c)
#   FIRES=<n>   of each of its two songs (default 5)
#
# In attract each song's request is fired, and songshow.py check matches the show the runtime starts to the file it says
# it plays.
. "$(cd "$(dirname "$0")/../.." && pwd)/rigjob.sh"
job_begin "${1:?usage: songshowjob.sh <key> <card>}" "${2:?usage: songshowjob.sh <key> <card>}"
[ -d "${SET:-}-modes" ] && [ -f "${SO:-}" ] || job_fail "needs SET and SO"
. "$SET.env"
S=$JOB_OUT/stage; mkdir -p "$S"
cp "$SET-modes/"* "$S/" && cp "$SO" "$S/pad_mode.so" || job_fail "could not stage"
sed -i '/^only$/d' "$S/sounds.cfg" "$S/cabshow.cfg"
printf 'name IDLE TEST\ngame_modes stack\nseconds 5\ntrigger 0x1 99\nshots 0x1\naward 100\n' > "$S/mode.cfg"
bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail "tryit.sh install: $(tail -1 "$JOB_OUT/install.txt")"
rm -f "$DUMP/sound.fire" "$DUMP/sound.active" "$DUMP/sound.stop"
export PAD_MODE_SO=/lib/pad_mode.so PAD_OVERRIDE_DIR=$SET
job_boot
job_wait_attract "${PAD_BOOT_DEADLINE:-420}" || { cp "$DUMP/mode.log" "$JOB_OUT/mode.log" 2>/dev/null; job_fail "$JOB_WHY"; }
job_wait_log "$DUMP/mode.log" 'soundfire\] ready' 30 || true
job_sleep 5
lines() { wc -l < "$DUMP/mode.log"; }
for req in $REQS; do
    for k in $(seq 1 "${FIRES:-5}"); do
        a=$(lines); printf '%s' "$req" > "$DUMP/sound.fire"; job_sleep 4
        printf '%s' "$req" > "$DUMP/sound.stop"; job_sleep 3
        echo "$req $a $(lines)" >> "$JOB_OUT/marks.txt"
    done
done
cp "$DUMP/mode.log" "$JOB_OUT/mode.log"
python3 "$RIG/../spike3_emu/proofs/songshow.py" check "$JOB_OUT/mode.log" "$JOB_OUT/marks.txt" "$PHASE" > "$JOB_OUT/check.txt" 2>&1; rc=$?
job_say "$(cat "$JOB_OUT/check.txt")"
[ $rc = 0 ] && job_pass "$(tail -1 "$JOB_OUT/check.txt")" || job_fail "$(tail -1 "$JOB_OUT/check.txt")"
