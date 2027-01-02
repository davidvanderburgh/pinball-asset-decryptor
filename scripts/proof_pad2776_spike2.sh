#!/bin/bash
# proof_pad2776_spike2.sh <key> <card> - the rigbatch job of scripts/proof_pad2776_rig.py (hidden and muted): a game of two
# players with a score feed that posts to the pages on this PC. PR_STAGE: scorefeed.cfg, game.port, mode.cfg (a mode that
# scores billions). PR_OUT: this job's folder. It ends when the driver writes <PR_STAGE>/seen: it has seen the notice.
R=$(cd "$(dirname "$0")/.." && pwd)
. "$R/tools/spike2_emu/rigjob.sh"
JOB_OUT=$PR_OUT
job_begin "$1" "$2"
S=$JOB_OUT/stage; mkdir -p "$S"
trap job_cleanup EXIT
cp "$PR_STAGE"/* "$S/"; rm -f "$S/seen"; cp "$R/tools/spike2_emu/modes/sdk/prebuilt/mode.so" "$S/pad_mode.so"
bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail install
export PAD_MODE_SO=/lib/pad_mode.so
ML=$DUMP/mode.log
no() { cp "$ML" "$JOB_OUT/mode.log" 2>/dev/null; job_shot "$JOB_OUT/failed.png"; job_fail "$1"; }
sw() { grep -i "$1" "$LIST" | grep -oE '[0-9]+' | head -1; }
job_boot 30
job_wait_attract 1000 || no "$JOB_WHY"
TILT=$(grep -i tilt "$LIST" | grep -vi slam | grep -oE '[0-9]+' | head -1); START=$(sw "start button")
HIT="$(sw sling) $(sw "pop bumper") $(sw target)"
job_start_game || no "$JOB_WHY"
job_press "$START"; job_sleep 2                             # the second player
echo 1 > "$DUMP/mode.start"; job_sleep 4
for b in $(seq 12); do
    if [ "$b" -le 6 ]; then
        for i in 1 2 3; do for h in $HIT; do job_press "$h" 120; job_sleep 1; done; done
        job_say "ball $b of 6 hit"; job_shot "$JOB_OUT/ball_$b.png"
    fi
    for i in 1 2 3; do job_press "$TILT" 120; job_sleep 3; done
    python3 "$RIG/plunge.py" drain > /dev/null 2>&1 < /dev/null; job_sleep 9
    if [ "$b" -ge 6 ]; then                                 # the letters: Start takes each
        job_shot "$JOB_OUT/letters_$b.png"
        for i in 1 2 3 4; do job_press "$START"; job_sleep 1.5; done
        grep -aq 'feed.*game over\|report' "$ML" && break
    fi
    python3 "$RIG/plunge.py" plunge > /dev/null 2>&1 < /dev/null; job_sleep 5
done
for i in $(seq 150); do [ -e "$PR_STAGE/seen" ] && break; sleep 1; done
cp "$ML" "$JOB_OUT/mode.log"; job_shot "$JOB_OUT/after.png"
[ -e "$PR_STAGE/seen" ] || no "the driver saw no notice"
job_pass "$(cat "$PR_STAGE/seen")"
