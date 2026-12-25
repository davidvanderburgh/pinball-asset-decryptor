#!/bin/bash
# PAD-2461 emulator proof, second half: whole games on a card with RACE YOUR BEST On (scripts/proof_pad2461_card.py).
#
#   rigbatch.sh -n 2 --who PAD-2461 --job-cap 7200 list.txt -- bash <repo>/scripts/proof_pad2461_job.sh
#
# Boots the card, then runs the pieces of script dropped in $CMDS/<key>/<n>.sh (1, 2, 3 ...) in order, each in this
# shell, its output in <n>.out and <n>.done when it is over; `job_pass` in one ends the job. 40 minutes with nothing
# to do also ends it. What they may call, beside rigjob.sh's own:
#   play <name> <players> "<hits per ball ...>"   a whole game: that many hits a ball, then tilted away and drained;
#                                                 pictures at every ball's end and at game over; the lines the race said
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$W/tools/spike2_emu/rigjob.sh"
CMDS=${CMDS:-/mnt/c/tmp/PAD-2461_cmds}
JOB_OUT=$CMDS/$1/out
mkdir -p "$CMDS/$1"
job_begin "$1" "$2"
ML=$DUMP/mode.log
P() { python3 "$RIG/plunge.py" "$@" 2>&1 < /dev/null | tail -1; }
sw() { grep -i -- "$1" "$LIST" | grep -vi "slam\|tournament\|^#" | awk '{print $1; exit}'; }
since() { tail -n +$((M0 + 1)) "$ML" | grep -a "race your best"; }
best() { od -An -tx1 "$DUMP"/pad_race_best_* 2>/dev/null | md5sum | cut -c1-8; ls -la "$DUMP"/pad_race_best_* 2>&1 | cut -c1-150; }
hits() {                            # <how many>: a press on each scoring switch in turn
    local i a
    a=(${HIT_SW:-$(sw "left sling") $(sw "right sling") $(sw "pop bumper") $(sw spinner)})
    for i in $(seq 1 "$1"); do job_press "${a[$((i % ${#a[@]}))]}" 80; job_sleep 0.6; done
}
tiltout() { local i; for i in 1 2 3; do job_press "$(sw tilt)" 120; job_sleep 4; done; P drain > /dev/null; }
boot() { rm -f "$ML"; job_boot 90; job_wait_attract 900 || { job_say "$JOB_WHY"; return 1; }; job_sleep 8; grep -a "race your best" "$ML"; }
play() {
    local name=$1 np=$2 i n=0 k b h; local -a hh=($3)
    M0=$(wc -l < "$ML")
    P coin 4 > /dev/null; job_sleep 1
    job_start_game || { job_say "$JOB_WHY"; return 1; }
    for i in $(seq 2 "$np"); do job_press "$(sw 'start button')"; job_sleep 2; done
    for n in $(seq 1 14); do
        b=$(since | grep -c " over at ")
        h=${hh[$(((n - 1) % ${#hh[@]}))]}
        job_sleep 4; hits "$h"; job_sleep 1
        job_shot "$JOB_OUT/${name}_${n}_live.png"
        tiltout
        for i in $(seq 1 60); do [ "$(since | grep -c " over at ")" -gt "$b" ] && break; sleep 0.4; done
        job_sleep 0.4
        for k in 1 2 3; do job_shot "$JOB_OUT/${name}_${n}_end$k.png"; done
        since | grep -q "game over (" && break
        job_sleep 4; since | grep -q "game over (" && break
        P plunge > /dev/null
    done
    for k in 1 2 3; do job_shot "$JOB_OUT/${name}_over$k.png"; done
    for i in 1 2 3 4 5 6; do k=$(sw 'action button\|launch'); [ -z "$k" ] || job_press "$k"; job_sleep 1.2; done
    job_sleep 8
    echo "== $name"; since; grep -a "score feed\|game: in_game" <(tail -n +$((M0 + 1)) "$ML") | tail -2 | cut -c1-160; best
}
boot > "$CMDS/$1/boot.out" 2>&1; echo $? > "$CMDS/$1/boot.done"
i=1; idle=$(date +%s)
while [ $(($(date +%s) - idle)) -lt 2400 ]; do
    if [ -f "$CMDS/$1/$i.sh" ]; then
        . "$CMDS/$1/$i.sh" > "$CMDS/$1/$i.out" 2>&1
        echo done > "$CMDS/$1/$i.done"; i=$((i + 1)); idle=$(date +%s)
    fi
    sleep 1
done
job_pass "no more to do"
