# PAD-2470, sourced by proof_pad2470_job.sh (ALLOW=1): one minute a day, no hours; then the rig is started again.
sed -i "s/^open .*/open 0/; s/^close .*/close 0/; s/^minutes .*/minutes 1/" "$DUMP/playtimes.cfg" "$ST/playtimes.cfg"
up() {
    job_boot
    job_wait_attract "${PAD_BOOT_DEADLINE:-420}" || bail "$JOB_WHY"
    job_wait_log "$LOG" 'play times: (armed|off|no )' 20 || bail "$JOB_WHY"
    mem clock "$(cat "$ST/clockrec")" >> "$JOB_OUT/timeline.txt" 2>&1 || bail "the clock record could not be set"
}
up; job_sleep 5
job_start_game || bail "$JOB_WHY"
[ "$(count 'panel opens')" = 0 ] || bail "a PIN was asked with minutes left"
job_wait_log "$LOG" "today's minutes are used" 100 || bail "$JOB_WHY"
job_sleep 5; job_shot "$JOB_OUT/used-in-game.png"
job_say "minutes used: $(cat "$DUMP/pad_play_time")"
keep; cp "$LOG" "$JOB_OUT/mode-1.log"
job_stop; sleep 3; rm -f "$LOG"
up
job_wait_log "$LOG" "today's minutes are used" 20 || bail "after a restart: $JOB_WHY"
job_sleep 5; python3 "$RIG/plunge.py" coin 4 > /dev/null 2>&1 < /dev/null; job_sleep 1.5
for _ in 1 2 3; do press_for "$S" 'PIN panel opens (Start)' && break; job_guided_setup 2; job_sleep 5; done
[ "$(count 'PIN panel opens (Start)')" -ge 1 ] || bail "Start opened no PIN panel after the restart"
job_sleep 0.6; job_shot "$JOB_OUT/used.png"
right_pin || bail "the right PIN was not taken"
keep; job_pass "the day's minutes hold over a restart: $(cat "$DUMP/pad_play_time")"
