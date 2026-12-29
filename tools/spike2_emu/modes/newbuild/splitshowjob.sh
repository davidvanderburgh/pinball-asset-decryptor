#!/bin/bash
# splitshowjob.sh <key> <card> - a light show with its left and right sides apart, and one without, on Spike 2 (PAD-2675).
#
#   SET=<dir>   the override set of splitshow.py stage (its <dir>-modes, <dir>.env and <dir>.json beside it)
#   SO=<object> modes/sdk/sound_fire_mode.c built in (build_mode.sh -o fire.so mode_file.c sound_fire_mode.c)
#
# In attract each song's request is fired and the cabinet's lights are recorded beside the game (cabrec.sh);
# splitshow.py check holds every light to what the show paints. Run it at --speed 1: the recorder keeps the wall's time.
. "$(cd "$(dirname "$0")/../.." && pwd)/rigjob.sh"
job_begin "${1:?usage: splitshowjob.sh <key> <card>}" "${2:?usage: splitshowjob.sh <key> <card>}"
[ -d "${SET:-}-modes" ] && [ -f "${SO:-}" ] || job_fail "needs SET and SO"
. "$SET.env"
S=$JOB_OUT/stage; mkdir -p "$S"
cp "$SET-modes/"* "$S/" && cp "$SO" "$S/pad_mode.so" || job_fail "could not stage"
sed -i '/^only$/d' "$S/cabshow.cfg"; [ -f "$S/sounds.cfg" ] && sed -i '/^only$/d' "$S/sounds.cfg"
printf 'name IDLE TEST\ngame_modes stack\nseconds 5\ntrigger 0x1 99\nshots 0x1\naward 100\n' > "$S/mode.cfg"
bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail "tryit.sh install: $(tail -1 "$JOB_OUT/install.txt")"
rm -f "$DUMP/sound.fire" "$DUMP/sound.active" "$DUMP/sound.stop"
export PAD_MODE_SO=/lib/pad_mode.so PAD_OVERRIDE_DIR=$SET
job_boot
job_wait_attract "${PAD_BOOT_DEADLINE:-420}" || { cp "$DUMP/mode.log" "$JOB_OUT/mode.log" 2>/dev/null; job_fail "$JOB_WHY"; }
job_wait_log "$DUMP/mode.log" 'soundfire\] ready' 30 || true
job_sleep 5
rc=0; n=0
for req in $REQS; do
    n=$((n + 1)); which=split; [ $n = 2 ] && which=plain
    printf '%s' "$req" > "$DUMP/sound.fire"; sleep 2
    bash "$RIG/cabrec.sh" "$JOB_OUT/$which.rec" 4 25 "$MAP" > "$JOB_OUT/$which.txt" 2>&1 < /dev/null
    printf '%s' "$req" > "$DUMP/sound.stop"; job_sleep 4
    python3 "$RIG/modes/newbuild/splitshow.py" check "$SET.json" $which "$JOB_OUT/$which.rec" >> "$JOB_OUT/check.txt" 2>&1 || rc=1
done
cp "$DUMP/mode.log" "$JOB_OUT/mode.log"
job_say "$(cat "$JOB_OUT/check.txt")"; job_say "$(grep -a 'expression lights: ' "$JOB_OUT/mode.log" | tail -6)"
[ $rc = 0 ] && [ $n = 2 ] && job_pass "$(tail -1 "$JOB_OUT/check.txt")" || job_fail "$(grep -m1 -v '^ok' "$JOB_OUT/check.txt")"
