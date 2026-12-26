#!/bin/bash
# proof_pad2466_spike2.sh <key> <card> - a rigbatch job (hidden and muted). A high score on the machine, its photo sent
# from the phone page, and the picture in attract: shown, taken off by a flipper, shown again, gone once it is removed.
# In the environment: PH_STAGE (scorefeed.cfg posting to 127.0.0.1:8867, game.port, mode.cfg: a mode that scores
# billions; its port may leave out the score table, then the app offers from the final scores), PH_OUT. PH_FILM="<title>": no
# game, only a kept photo filmed at a quarter of the speed as it comes and goes.
R=$(cd "$(dirname "$0")/.." && pwd)
. "$R/tools/spike2_emu/rigjob.sh"
JOB_OUT=$PH_OUT
job_begin "$1" "$2"
S=$JOB_OUT/stage; mkdir -p "$S"; PIDS=
trap 'kill $PIDS 2>/dev/null; job_cleanup' EXIT
python3 "$R/scripts/proof_pad2466_server.py" "$(sed -n "s#^feed .*:\([0-9]*\)/.*#\1#p" "$PH_STAGE/scorefeed.cfg")" "$JOB_OUT" ${PH_FILM:+--seed "$PH_FILM" AMY 912345670} > "$JOB_OUT/server.out" 2>&1 < /dev/null & PIDS=$!
cp "$PH_STAGE"/* "$S/"; cp "$R/tools/spike2_emu/modes/sdk/prebuilt/mode.so" "$S/pad_mode.so"
bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail install
export PAD_MODE_SO=/lib/pad_mode.so
ML=$DUMP/mode.log
keep() { cp "$ML" "$JOB_OUT/mode.log" 2>/dev/null; }
no() { keep; job_shot "$JOB_OUT/failed.png"; job_fail "$1"; }
shown() { grep -ac "photos: [0-9a-f]* is shown" "$ML"; }
next_shown() {                      # <shown so far> <game seconds>: wait for one more
    local i; for i in $(seq "$2"); do [ "$(shown)" -gt "$1" ] && return 0; job_sleep 1; done; return 1
}
sw() { grep -i "$1" "$LIST" | grep -oE '[0-9]+' | head -1; }
job_boot 30
job_wait_attract 1000 || no "$JOB_WHY"
TILT=$(grep -i tilt "$LIST" | grep -vi slam | grep -oE '[0-9]+' | head -1); START=$(sw "start button")
HIT="$(sw sling) $(sw "pop bumper") $(sw target)"; FL=$(sw "left flipper\|flipper.*left\|left.*flipper")
job_say "tilt $TILT, start $START, hits $HIT, flipper $FL"
if [ -n "${PH_FILM:-}" ]; then
    next_shown 0 60 || no "the kept photo never came up"
    next_shown "$(shown)" 90; n=$(shown); python3 "$RIG/padspeed.py" 0.25 > /dev/null 2>&1 < /dev/null; left=90
    for i in $(seq 1000 1900); do
        bash "$RIG/glshot.sh" "$JOB_OUT/film_$i.png" > /dev/null 2>&1 < /dev/null; echo "$i $(date +%s.%N) $(shown)" >> "$JOB_OUT/film.txt"
        if [ "$(shown)" = "$n" ]; then rm -f "$JOB_OUT/film_$((i - 8)).png"; else left=$((left - 1)); [ "$left" -le 0 ] && break; fi
    done
    python3 "$RIG/padspeed.py" 1 > /dev/null 2>&1 < /dev/null; keep; job_pass "filmed"
fi
job_wait_log "$ML" "photos: the app has 0" 60 || no "the machine never read the list"
job_start_game || no "$JOB_WHY"
echo 1 > "$DUMP/mode.start"; job_sleep 4
for i in 1 2 3; do for h in $HIT; do job_press "$h" 120; job_sleep 1; done; done
job_shot "$JOB_OUT/play.png"
for b in 1 2 3 4 5 6 7 8 9; do      # the balls tilted away, then the letters: Start takes each
    for i in 1 2 3; do job_press "$TILT" 120; job_sleep 3; done
    python3 "$RIG/plunge.py" drain > /dev/null 2>&1 < /dev/null; job_sleep 9
    [ -e "$JOB_OUT/letters.png" ] || { [ "$b" -ge 3 ] && job_shot "$JOB_OUT/letters_$b.png"; }
    grep -q '"offer": *true' "$JOB_OUT/server.jsonl" && break
    if [ "$b" -ge 3 ]; then for i in $(seq 14); do grep -q '"offer": *true' "$JOB_OUT/server.jsonl" && break; job_press "$START"; job_sleep 1.5; done; job_shot "$JOB_OUT/entered.png"; fi
    grep -q '"offer": *true' "$JOB_OUT/server.jsonl" && break
    python3 "$RIG/plunge.py" plunge > /dev/null 2>&1 < /dev/null; job_sleep 5
done
grep -q '"photo": *{' "$JOB_OUT/server.jsonl" || job_sleep 15
grep -q '"photo": *{' "$JOB_OUT/server.jsonl" || no "no photo was asked for after $b balls"
next_shown 0 60 || no "the photo never came up"
( for i in $(seq 100 130); do bash "$RIG/glshot.sh" "$JOB_OUT/film_$i.png" > /dev/null 2>&1 < /dev/null; done )
keep; n=$(shown); next_shown "$n" 90 || no "the photo did not come back"
job_sleep 1; job_shot "$JOB_OUT/again.png"; job_press "$FL" 150; job_sleep 0.7; job_shot "$JOB_OUT/flipper.png"; keep
n=$(shown); next_shown "$n" 90 || no "the photo did not come back after the flipper"
job_sleep 1; touch "$JOB_OUT/remove"; job_wait_log "$ML" "was removed" 60 || no "the removed photo stayed"
job_sleep 1; job_shot "$JOB_OUT/removed.png"; n=$(shown); next_shown "$n" 70 && no "a removed photo was shown"
keep; job_pass "$n shown; $(grep -a "photos:" "$ML" | tail -1 | cut -c1-120)"
