#!/bin/bash
# proof_pad2655_spike2.sh <key> <card> - a rigbatch job (hidden and muted). Two saved players with different handicaps
# start a game from the phone page; the runtime logs every setting the game reads in each one's turn (handlog.on).
# CASE: off (names, the HANDICAP row Off as the card is written), on (names, the row On, player 2 also walks the flipper
# pick), none (no names). PROOF_OUT: the folder for the results. FEED_PORT: the card's feed port. CFG: its handicap.cfg. STAGE: Try it's files, for a card without them.
R=$(cd "$(dirname "$0")/.." && pwd)
. "$R/tools/spike2_emu/rigjob.sh"
JOB_OUT=$PROOF_OUT/$1
job_begin "$1" "$2"
PORT=${FEED_PORT:-8867}; PIDS=
trap 'kill $PIDS 2>/dev/null; job_cleanup' EXIT
python3 "$R/scripts/proof_pad2655_server.py" "$PORT" "$JOB_OUT" > "$JOB_OUT/server.out" 2>&1 < /dev/null & PIDS=$!
if [ -n "${STAGE:-}" ]; then
    S=$JOB_OUT/stage; mkdir -p "$S"; cp "$STAGE"/* "$S/"; cp "$R/tools/spike2_emu/modes/sdk/prebuilt/mode.so" "$S/pad_mode.so"
    bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail install
    export PAD_MODE_SO=/lib/pad_mode.so
fi
keep() { cp "$DUMP/mode.log" "$JOB_OUT/" 2>/dev/null; }
id_of() { grep -iE "$1" "$LIST" | grep -viE "${2:-zzz}" | grep -oE '[0-9]+' | head -1; }
job_boot 25
job_wait_attract 900 || { keep; job_fail "$JOB_WHY"; }
cp "$LIST" "$JOB_OUT/switches.txt"
TILT=$(id_of tilt slam); START=$(id_of "start button"); RIGHT=$(id_of "right flipper button|flipper button right")
mapfile -t HITS < <(grep -iE 'ramp|orbit|loop|spinner|target|scoop|building|saucer|lane|sling|bumper' "$LIST" \
    | grep -viE 'outlane|shooter|trough|flipper|opto [0-9]|up/down|motor|home' | grep -oE '^[^0-9]*[0-9]+' | grep -oE '[0-9]+$')
job_say "tilt $TILT start $START right $RIGHT, ${#HITS[@]} playfield switches"
touch "$DUMP/handlog.on"
SET=$(grep -aohE '^setting 0x[0-9a-f]+' "$CFG" 2>/dev/null | cut -d' ' -f2)
job_say "the HANDICAP row is at ${SET:-none}: $([ -n "$SET" ] && python3 "$RIG/guestmem.py" read "$SET" 2>&1 | tail -1)"
[ "$CASE" = on ] && [ -n "$SET" ] && job_say "row to On: $(python3 "$RIG/guestmem.py" poke "$SET=1" 2>&1 | tail -1)"
[ "$CASE" = none ] || python3 "$R/scripts/proof_pad2655_phone.py" "$PORT" Ann:2 Bob:-2 > "$JOB_OUT/phone.txt" 2>&1
job_sleep 8
job_start_game || { keep; job_fail "$JOB_WHY"; }
job_press "$START" 150; job_sleep 2; job_shot "$JOB_OUT/turn1.png"
hits() { local i; for ((i = 0; i < $1; i++)); do job_press "${HITS[RANDOM % ${#HITS[@]}]}" 60; job_sleep 0.4; done; }
end_ball() {
    for i in 1 2 3 4; do job_press "$TILT" 120; job_sleep 2.5; done
    job_sleep 3; python3 "$RIG/plunge.py" drain > /dev/null 2>&1 < /dev/null; job_sleep 9; keep
}
balls() { grep -ac '"ball_start"' "$JOB_OUT/server.jsonl"; }
RANDOM=2655
for turn in ${TURNS:-1 2 3 4}; do
    if [ "$CASE" = on ] && [ "$turn" = 2 ] && [ -n "$RIGHT" ]; then job_press "$RIGHT" 120; job_sleep 1; job_shot "$JOB_OUT/pick.png"; fi
    hits "${HITN:-70}"; job_shot "$JOB_OUT/turn$turn.png"; keep
    was=$(balls)
    for try in 1 2 3 4 5 6; do end_ball; [ "$(balls)" -gt "$was" ] && break; job_sleep 5; done
    job_say "turn $turn over (ball starts told: $(balls))"
done
keep
job_pass "$(grep -ac 'handicap census' "$JOB_OUT/mode.log") reads, $(grep -ac 'the game reads adjustment' "$JOB_OUT/mode.log") changed"
