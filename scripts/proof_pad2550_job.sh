#!/bin/bash
# PAD-2550 emulator proof, a rigbatch job: one card, started on one date after another, shows the theme of that day.
#
#   [MENU="25 26 .."] [ONLY="day|pick"] rigbatch.sh --who PAD-2550 --no-stage <list> -- bash scripts/proof_pad2550_job.sh
#
# <list>: godzilla_le-1.17|<card of scripts/proof_pad2550_card.py>. The settings (NVRAM) and the runtime's own record are
# kept from one start to the next, as on a machine. MENU: the switches that take THEMES from where it is to House look
# in the operator menu (25 select, 26 down/plus, 27 up/minus, 28 back; s<name> a picture on the way).
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$W/tools/spike2_emu/rigjob.sh"
job_begin "$1" "$2"
mountpoint -q "$ROOT" || bash "$RIG/slot.sh" up "$PAD_SLOT" > /dev/null || job_fail "slot $PAD_SLOT would not mount"
unset PAD_MODE_SO
LOG=$DUMP/mode.log
trap 'rm -f "$DUMP/clock_offset"; job_cleanup' EXIT
bail() { job_shot "$JOB_OUT/fail.png"; cp "$LOG" "$JOB_OUT/fail.log" 2>/dev/null; job_fail "$*"; }
walk() { local s; for s in $1; do case "$s" in
    s*) job_shot "$JOB_OUT/menu_${s#s}.png" ;;
    w*) job_sleep "${s#w}" ;;
    *) job_press "$s"; job_sleep 0.8 ;; esac; done; }
# start_on <name> <date> <log line expected> [menu steps]: a start of the game with the clock on that day at noon
start_on() {
    local name=$1 day=$2 want=$3 steps=${4:-}
    echo $(( $(date -d "$day 12:00" +%s) - $(date +%s) )) > "$DUMP/clock_offset"
    rm -f "$LOG"
    job_boot 15
    job_wait_attract 420 || bail "$name: $JOB_WHY"
    job_wait_log "$LOG" 'themes by date: ' 30 || bail "$name: $JOB_WHY"
    job_sleep 26        # the clip, the credits page, then the champion pages
    local i; for i in 1 2 3 4 5 6 7 8; do job_shot "$JOB_OUT/${name}_$i.png"; job_sleep 3; done
    [ -z "$steps" ] || { walk "$steps"; job_sleep 4; }
    cp "$LOG" "$JOB_OUT/$name.log"
    cp "$DUMP/pad_imageset.state" "$JOB_OUT/$name.state" 2>/dev/null
    echo "== $name ($day)"; grep -a 'themes by date\|image sets: \|THEMES\|opened as set' "$LOG" | cut -c1-200 | head -14
    grep -aqE -- "$want" "$LOG" || bail "$name: not in the log: $want"
    job_stop
}
if [ "${ONLY:-day}" = day ]; then
    rm -f "$DUMP/pad_imageset.state"
    start_on 1_before     2027-11-30 'no theme is put on by date'
    start_on 2_christmas  2027-12-30 'shows theme 2 by itself'
    start_on 3_birthday   2027-12-31 'shows theme 3 by itself'
    start_on 4_day_after  2028-01-01 'no theme is put on by date'
fi
if [ -n "${MENU:-}" ]; then
    start_on 5_pick       2028-12-31 'shows theme 3 by itself' "$MENU"
    grep -aq 'the operator picked' "$JOB_OUT/5_pick.log" || job_fail "the pick in the menu was not seen"
    start_on 6_pick_holds 2028-12-31 'the operator has picked since they began'
    start_on 7_next_year  2029-12-31 'shows theme 3 by itself'
    start_on 8_after      2030-01-01 'no theme is put on by date'
    grep -aq 'this start shows theme 4' "$JOB_OUT/8_after.log" || job_fail "the pick was not back after the dates"
    # settings that hold theme 4 and no record: loading them is not an operator's pick
    rm -f "$DUMP/pad_imageset.state"
    start_on 9_no_record  2030-12-31 'shows theme 3 by itself' "w20"
    ! grep -aq 'the operator picked' "$JOB_OUT/9_no_record.log" || job_fail "stored settings were taken for a pick"
fi
job_pass "every start showed its day's theme"
