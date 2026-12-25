#!/bin/bash
# proof_pad2467_spike2.sh <key> <card> - a rigbatch job (hidden and muted). Four players' names typed on the phone page:
# each turn's banner, the voice in the game's sound, the log and the game's record; then a game with no names.
# In the environment: NAMES_STAGE (scorefeed.cfg posting to 127.0.0.1:8867, captions.padgfx, game.port), NAMES_VOICES,
# NAMES_OUT. scripts/proof_pad2467_phone.py types the names from Windows.
R=$(cd "$(dirname "$0")/.." && pwd)
. "$R/tools/spike2_emu/rigjob.sh"
JOB_OUT=$NAMES_OUT
job_begin "$1" "$2"
S=$JOB_OUT/stage; mkdir -p "$S"; PIDS=
trap 'kill $PIDS 2>/dev/null; rm -f "$DUMP/../usr/local/padmode/health.off"; touch "$JOB_OUT/done"; job_cleanup' EXIT
python3 "$R/scripts/proof_pad2467_server.py" 8867 "$NAMES_VOICES" "$JOB_OUT" > "$JOB_OUT/server.out" 2>&1 < /dev/null & PIDS=$!
cp "$NAMES_STAGE"/* "$S/"; cp "$R/tools/spike2_emu/modes/sdk/prebuilt/mode.so" "$S/pad_mode.so"
bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail install
export PAD_MODE_SO=/lib/pad_mode.so
OFF=$DUMP/../usr/local/padmode/health.off; rm -f "$OFF"      # names with the machine's health recording off, too
[ -e "$S/health.off" ] && mkdir -p "${OFF%/*}" && touch "$OFF"
rm -f "$DUMP"/pad_history/* 2>/dev/null
keep() { cp "$DUMP"/mode.log "$JOB_OUT/" 2>/dev/null; mkdir -p "$JOB_OUT/rec"; cp "$DUMP"/pad_history/* "$JOB_OUT/rec/" 2>/dev/null; }
turns() { grep -ac "^.*names: player [1-4]'s turn" "$DUMP/mode.log" 2>/dev/null; }
# a few pictures from the moment the runtime says whose turn it is
( n=0; while [ ! -e "$JOB_OUT/done" ]; do t=$(turns); t=${t:-0}
    if [ "$t" -gt "$n" ]; then n=$t; [ "$n" = "$((${NAMES_FILM:-0} + 1))" ] && [ "$n" -gt 1 ] && continue; for i in 1 2 3 4 5; do bash "$RIG/glshot.sh" "$JOB_OUT/turn${n}_$i.png" > /dev/null 2>&1 < /dev/null; done; fi
    sleep 0.1; done ) & PIDS="$PIDS $!"
end_ball() {
    for i in 1 2 3 4; do job_press "$TILT" 120; job_sleep 2.5; done
    job_sleep 3; python3 "$RIG/plunge.py" drain > /dev/null 2>&1 < /dev/null; job_sleep 9; keep
}
more_players() { local i; for ((i = 1; i < $1; i++)); do job_press "$START" 150; job_sleep 1.5; done; }
job_boot 30
job_wait_attract 1000 || { keep; job_fail "$JOB_WHY"; }
TILT=$(grep -i tilt "$LIST" | grep -vi slam | grep -oE '[0-9]+' | head -1); START=$(grep -i "start button" "$LIST" | grep -oE '[0-9]+' | head -1)
job_say "tilt switch $TILT, start $START"
for i in $(seq 60); do [ -e "$JOB_OUT/typed" ] && break; sleep 2; done
[ -e "$JOB_OUT/typed" ] || job_fail "no names were typed"
job_sleep 3
job_start_game || { keep; job_fail "$JOB_WHY"; }
more_players 4; job_sleep 6; touch "$JOB_OUT/shot"; keep
film() {                                     # a ball ended at a fifth of the speed: every step of the next turn's banner
    local i was; was=$(turns)
    for i in 1 2 3 4; do job_press "$TILT" 120; job_sleep 2.5; done
    job_sleep 3
    python3 "$RIG/plunge.py" drain > /dev/null 2>&1 < /dev/null & sleep 0.6   # slow before the turn is over
    python3 "$RIG/padspeed.py" 0.2 > /dev/null 2>&1 < /dev/null
    for i in $(seq 100 340); do
        bash "$RIG/glshot.sh" "$JOB_OUT/film_$i.png" > /dev/null 2>&1 < /dev/null
        [ "$(turns)" = "$was" ] && rm -f "$JOB_OUT/film_$((i - 6)).png"
        [ "$(turns)" != "$was" ] && { left=$((${left:-75} - 1)); [ "$left" -le 0 ] && break; }
    done
    python3 "$RIG/padspeed.py" 1 > /dev/null 2>&1 < /dev/null; job_sleep 4; keep
}
for ball in $(seq "${NAMES_BALLS:-16}"); do
    if [ "$ball" = "${NAMES_FILM:-0}" ]; then film; else end_ball; fi; job_say "ball end $ball: $(turns) turns shown"
    grep -aq '"event": *"game_end"\|"game_number": *[0-9]*, *"game_type"' "$JOB_OUT/server.jsonl" && break
done
job_sleep 10; keep; job_shot "$JOB_OUT/over.png"; was=$(turns)
job_say "the names are cleared on the phone"; touch "$JOB_OUT/clear"; job_sleep 6
if job_start_game; then
    more_players 2; job_sleep 5; job_shot "$JOB_OUT/nonames1.png"; end_ball; job_shot "$JOB_OUT/nonames2.png"
fi
keep; cp "$DUMP/audio.raw" "$JOB_OUT/audio.raw"; grep -a "alsa" "$JOB_OUT"/../watch.log 2>/dev/null | head -3
job_pass "$was turns with names, then $(( $(turns) - was )) more without"
