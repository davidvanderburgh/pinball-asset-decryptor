#!/bin/bash
# PAD-2600 emulator proof, second half: two emulated machines in a duel (cards from scripts/proof_pad2600_card.py).
#
#   rigbatch.sh -n 2 --who PAD-2600 --job-cap 7200 list.txt -- bash <repo>/scripts/proof_pad2600_job.sh
#
# Boots the card, then runs the pieces of script dropped in $CMDS/<key>/<n>.sh (1, 2, 3 ...) in order, each in this
# shell, its output in <n>.out and <n>.done when it is over; `job_pass` in one ends the job. Two of these jobs, one a
# machine, given pieces at the same moment play against each other. 40 minutes with nothing to do also ends it.
# What a piece may call, beside rigjob.sh's own:
#   begin                 credits, Start, launch: a one-player game
#   hits <n>              a press on each scoring switch in turn, n of them
#   ball_over             tilt away and drain the ball, then launch the next one if the game goes on
#   shots <name> <n>      n pictures of the screen
#   said                  what the duel wrote since the last `mark`
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$W/tools/spike2_emu/rigjob.sh"
CMDS=${CMDS:-/mnt/c/tmp/PAD-2600_cmds}
JOB_OUT=$CMDS/$1/out
mkdir -p "$CMDS/$1"
job_begin "$1" "$2"
ML=$DUMP/mode.log
M0=0
P() { python3 "$RIG/plunge.py" "$@" 2>&1 < /dev/null | tail -1; }
sw() { grep -i -- "$1" "$LIST" | grep -vi "slam\|tournament\|^#" | awk '{print $1; exit}'; }
mark() { M0=$(wc -l < "$ML"); }
said() { tail -n +$((M0 + 1)) "$ML" | grep -a "duel:\|race your best"; }
hits() {
    local i a
    a=(${HIT_SW:-$(sw "left sling") $(sw "right sling") $(sw "pop bumper") $(sw spinner)})
    for i in $(seq 1 "$1"); do job_press "${a[$((i % ${#a[@]}))]}" 80; job_sleep 0.6; done
}
begin() { P coin 4 > /dev/null; job_sleep 1; job_start_game || { job_say "$JOB_WHY"; return 1; }; }
tiltout() { local i; for i in 1 2 3; do job_press "$(sw tilt)" 120; job_sleep 4; done; P drain > /dev/null; }
ball_over() { tiltout; job_sleep "${1:-9}"; [ "${2:-}" = last ] || P plunge > /dev/null; }
shots() { local i; for i in $(seq 1 "$2"); do job_shot "$JOB_OUT/$1_$i.png"; done; }
boot() { rm -f "$ML"; job_boot 120; job_wait_attract 900 || { job_say "$JOB_WHY"; return 1; }; job_sleep 8; said; }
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
