#!/bin/bash
# routecheck.sh - play a ball through every shot in a title's route file on a rig (PAD-1975).
#
#   rigbatch.sh --speed 1 <list> -- bash routecheck.sh        (each line key|card)
#
# Boots the card, starts a game, then balldrive.py plunges the ball, shoots each route in
# routes/<game>.json and drains it, while the playfield page draws the balls (padballs.json in the
# dump folder). The verdict fails when a step did not do what it says; balls.log has every step.
#
# PAD_BALL_STEPS=<file>  play these balldrive steps instead of every route.
# PAD_BALL_TAIL_S=<s>   after the steps, a picture every 10 s for that long (tail_NNN.png).
# PAD_BALL_WATCH=<file>  after the game starts, wait (up to PAD_BALL_WATCH_S, 300) for this file
#                        to appear: a page being filmed says it is ready.
# --speed 1: the balls fly in real time; at 4x the game would see every shot four times slower.
. "$(dirname "$0")/rigjob.sh"
job_begin "${1:?usage: routecheck.sh <key> <card>}" "${2:?usage: routecheck.sh <key> <card>}"
job_boot
job_wait_attract "${PAD_BOOT_DEADLINE:-420}" || job_fail "$JOB_WHY"
job_sleep 5                       # a Start in attract's first seconds can be ignored (Godzilla Pro)
job_start_game || job_fail "attract=${JOB_ATTRACT_S}s $JOB_WHY"
echo "${PAD_SLOT:-0}" > "$JOB_OUT/game_on"      # which rig, for a page filming it
if [ -n "${PAD_BALL_WATCH:-}" ]; then
    w=${PAD_BALL_WATCH_S:-300}
    while [ "$w" -gt 0 ] && [ ! -e "$PAD_BALL_WATCH" ]; do sleep 1; w=$((w - 1)); done
    [ -e "$PAD_BALL_WATCH" ] && job_say "the page is being filmed" || job_say "no page came to film it"
fi
job_say "balls: $GAME"
if [ -n "${PAD_BALL_STEPS:-}" ]; then set -- --steps "$PAD_BALL_STEPS"; else set -- --all; fi
python3 "$RIG/balldrive.py" --game "$GAME" --tables "$DUMP/tables/$GAME" "$@" > "$JOB_OUT/balls.log" 2>&1
rc=$?
touch "$JOB_OUT/balls_done"
job_shot "$JOB_OUT/end.png"
# PAD_BALL_TAIL_S=<s>: a picture every 10 s for that long after the steps (what the game does next,
# e.g. its game over after an auto game): tail_010.png, tail_020.png, ...
t=0
while [ "$t" -lt "${PAD_BALL_TAIL_S:-0}" ]; do
    sleep 10; t=$((t + 10)); job_shot "$JOB_OUT/$(printf 'tail_%03d.png' "$t")"
done
[ "$rc" = 0 ] || job_fail "balldrive rc=$rc ($JOB_OUT/balls.log)"
job_pass "attract=${JOB_ATTRACT_S}s game=${JOB_GAME_S}s shots=$(grep -c '^> shoot' "$JOB_OUT/balls.log")"
