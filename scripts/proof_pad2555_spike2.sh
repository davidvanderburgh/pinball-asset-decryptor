#!/bin/bash
# proof_pad2555_spike2.sh <key> <card> - a rigbatch job (hidden and muted): chat votes on a real game, over and over.
# In the environment: CT_STAGE (scripts/proof_pad2555_stage.py), CT_ROUNDS (scripts/proof_pad2555_server.py), CT_OUT,
# CT_COUNT (how many votes to wait for), CT_FILM (the vote to film at a fifth of the speed, 0 = none),
# CT_OFF (the vote during which the votes are turned off).
R=$(cd "$(dirname "$0")/.." && pwd)
. "$R/tools/spike2_emu/rigjob.sh"
JOB_OUT=$CT_OUT/$1; rm -rf "$JOB_OUT"; mkdir -p "$JOB_OUT"
job_begin "$1" "$2"
S=$JOB_OUT/stage; mkdir -p "$S"; PIDS=; J=$JOB_OUT/server.jsonl
trap 'kill $PIDS 2>/dev/null; touch "$JOB_OUT/finished"; job_cleanup' EXIT
cp "$CT_STAGE"/* "$S/"
SO=mode.so; [ -n "${CT_ARCH64:-}" ] && SO=mode64.so
cp "${CT_SO:-$R/tools/spike2_emu/modes/sdk/prebuilt/$SO}" "$S/pad_mode.so"
python3 "$R/scripts/proof_pad2555_server.py" "$(sed -n 's#^feed .*:\([0-9]*\)/.*#\1#p' "$S/scorefeed.cfg")" "$JOB_OUT" "$CT_ROUNDS" > "$JOB_OUT/server.out" 2>&1 < /dev/null & PIDS=$!
bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail install
export PAD_MODE_SO=/lib/pad_mode.so
keep() { cp "$DUMP"/mode.log "$JOB_OUT/" 2>/dev/null; }
count() { grep -ac "$1" "$J" 2>/dev/null; }
over() { echo $(($(count '"said": "done"') + $(count '"said": "none"'))); }
speed() { echo "$1" > "$JOB_OUT/speed"; python3 "$RIG/padspeed.py" "$1" > /dev/null 2>&1 < /dev/null; }
job_boot 40
job_wait_attract 1000 || { keep; job_fail "$JOB_WHY"; }
job_start_game || { keep; job_fail "$JOB_WHY"; }
job_say "game started"; job_shot "$JOB_OUT/play.png"
t0=$(date +%s); n=0; film=0
while [ $(($(date +%s) - t0)) -lt "${CT_CAP:-900}" ]; do
    o=$(count '"said": "open"'); w=$(count '"said": "won"'); d=$(over)
    if [ "$o" -gt "$n" ]; then
        n=$o; job_say "vote $n is open"
        if [ "$n" = "${CT_OFF:-0}" ]; then                  # chat votes turned off in the app while a vote is open
            job_sleep 3; job_shot "$JOB_OUT/off_before.png"; touch "$JOB_OUT/chat_off"
            job_sleep 4; job_shot "$JOB_OUT/off_after.png"; keep; break
        fi
        if [ "$n" = "${CT_FILM:-0}" ]; then
            speed 0.2
            for i in $(seq 1000 1700); do
                job_shot "$JOB_OUT/film_$i.png"; echo "$i $(date +%s.%N)" >> "$JOB_OUT/film.txt"
                [ "$(over)" -ge "$n" ] && { left=$((${left:-90} - 1)); [ "$left" -le 0 ] && break; }
            done
            speed 1
        else
            job_sleep 9; job_shot "$JOB_OUT/v${n}_open.png"
            for i in $(seq 40); do [ $(($(count '"said": "won"') + $(count '"said": "none"'))) -ge "$n" ] && break; sleep 0.3; done
            job_sleep 1.2; job_shot "$JOB_OUT/v${n}_won.png"; job_sleep 2.5; job_shot "$JOB_OUT/v${n}_after.png"
        fi
        keep; [ "$(over)" -ge "${CT_COUNT:-99}" ] && break
    fi
    job_alive | grep -q "^0$" && { keep; job_fail "the game went away"; }
    sleep 0.4
done
job_sleep 16; job_shot "$JOB_OUT/later.png"; keep
job_pass "$(over) votes over; $(count '"ok": true, "why": ""') done"
