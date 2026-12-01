#!/bin/bash
# PAD-1738 job: shotjob.sh <key> <card> - every screen in /mnt/c/tmp/PAD-1738/screens on the glass
RIG=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-1738/tools/spike2_emu
. "$RIG/rigjob.sh"
job_begin "${1:?key}" "${2:?card}"
D=$ROOT/dump/pad1738
rm -rf "$D"; mkdir -p "$D/screens"
cp /mnt/c/tmp/PAD-1738/screens/*.txt "$D/screens/"; cp /mnt/c/tmp/PAD-1738/rig/pre.sh /mnt/c/tmp/PAD-1738/rig/boot_display "$D/"; chmod 755 "$D/pre.sh" "$D/boot_display"
export PAD_PREGAME=/dump/pad1738/pre.sh
job_boot
first=1
for f in "$D"/screens/*.txt; do
    n=$(basename "$f" .txt)
    end=$(( $(date +%s) + (first ? 400 : 60) )); first=0
    while [ ! -f "$D/shown.$n" ]; do
        job_dead && { cp "$D"/*.log "$JOB_OUT/" 2>/dev/null; job_fail "run ended before $n: $(job_died_why)"; }
        [ "$(date +%s)" -ge "$end" ] && { cp "$D"/*.log "$JOB_OUT/" 2>/dev/null; job_fail "no $n on screen"; }
        sleep 0.5
    done
    sleep 3
    job_shot "$JOB_OUT/$n.png"
    job_say "shot $n"
    touch "$D/ack.$n"
done
cp "$D"/*.log "$JOB_OUT/" 2>/dev/null
job_pass "$(ls "$JOB_OUT"/*.png | wc -l) screens"
