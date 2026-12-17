#!/bin/bash
# rosterjob.sh <key> <card> (PAD-2185) - Godzilla's battle slot (ROSTER_PROVEN): seven mode files, `roster_slot 0` to 6
# (20 s each) runs in a game; up to five rounds of both ramps (73, 81), the scoop (53) and Action (34) on BATTLE
# SELECTION. Pass: the pick starts the mode (`START (roster pick)`) and its end hands the battle back
# (`roster: battle over`, or `the pick ends as a WON/LOST battle` where the game counts it itself). Run with rigbatch --speed 1.
. "$(cd "$(dirname "$0")/../.." && pwd)/rigjob.sh"
job_begin "${1:?usage: rosterjob.sh <key> <card>}" "${2:?usage: rosterjob.sh <key> <card>}"
MODES=$RIG/modes; PORT=${TOY_PORT:-$MODES/sdk/ports/$KEY.port}; S=$JOB_OUT/stage; mkdir -p "$S"
[ -f "$PORT" ] || job_fail "no port $PORT"
cp "$MODES/sdk/prebuilt/mode.so" "$S/pad_mode.so" && cp "$PORT" "$S/game.port" || job_fail "could not stage"
printf 'name MOTHRA\nseconds 20\nroster_slot 0\nshots 0x1\naward 100\n' > "$S/mode.cfg"
for k in 1 2 3 4 5 6; do   # every slot claimed (the cursor's starting place varies and is not logged until it moves)
    printf 'name MOTHRA %s\nseconds 20\nroster_slot %s\nshots 0x1\naward 100\n' "$k" "$k" > "$S/mode$k.cfg"; done
bash "$MODES/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail "install: $(tail -1 "$JOB_OUT/install.txt")"
export PAD_MODE_SO=/lib/pad_mode.so
job_boot
job_wait_attract "${PAD_BOOT_DEADLINE:-420}" || job_fail "$JOB_WHY"
log=$DUMP/mode.log
job_start_game || { cp "$log" "$JOB_OUT/mode.log"; job_fail "$JOB_WHY"; }
job_sleep 3; python3 "$RIG/plunge.py" plunge > /dev/null 2>&1 < /dev/null; job_sleep 4
for round in 1 2 3 4 5; do
    for sw in 73 81 73 81; do job_press "$sw" 150; job_sleep 2.5; done; job_sleep 3
    job_press 53 2500; job_sleep 4      # the scoop held 2.5 s, as scripts/proof_pad1801_rig.py
    job_shot "$JOB_OUT/round$round.png"
    job_press 34
    job_wait_log "$log" 'START \(roster pick\)|roster: slot [0-9]+ picked' 8
    grep -aq 'START (roster pick)' "$log" && break
done
start=$(grep -a -m1 'START (roster pick)' "$log")
[ -n "$start" ] || { cp "$log" "$JOB_OUT/mode.log"; job_fail "no roster pick in $round round(s): $(grep -a 'roster' "$log" | tail -1 | cut -c1-140)"; }
job_wait_log "$log" 'roster: battle over for player|roster: the pick ends as a [A-Z]+ battle' 40 || true
cp "$log" "$JOB_OUT/mode.log"
over=$(grep -a -m1 -E 'roster: battle over for player|roster: the pick ends as a [A-Z]+ battle' "$log" | cut -c1-120)
claim="$(grep -a -c "roster: slot [0-6]'s callout" "$log") slots claimed"
[ -n "$over" ] || job_fail "round $round: $start; no battle over at its end"
job_pass "round $round: ${claim:-claim line not seen}; $(echo "$start" | cut -c1-80); $over"
