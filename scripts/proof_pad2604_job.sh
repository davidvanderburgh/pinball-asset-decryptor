#!/bin/bash
# proof_pad2604_job.sh <key> <card> - a rigbatch job (hidden and muted): a challenge of the week on a real game, over the
# turn of a week.
#
#   [STEP=n] [PLAY=1] rigbatch.sh --who PAD-2604 --speed 1 --job-cap 1500 <list> -- bash scripts/proof_pad2604_job.sh
#
# SNAP=1 (with MENU=1 and STEP=0): the week's leader's page and the winner's, photographed as they show.
# MENU=1: the two weeks' start menus alone (STEP presses each), no attract pages and no restart.
# In the environment: WK_STAGE, a folder with one folder per key made by scripts/proof_pad2604_stage.py; WK_OUT.
# STEP: how many times the right flipper takes the start menu to the week's challenge (unset: every entry is only
# photographed). PLAY=1: that challenge is played on the Sunday, so its run is posted.
# The rig keeps UTC, so the hours are ones that are the same day on both. Sunday: the first mode is offered. Monday, the game still on: the second. A restart with the server off: still right.
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$W/tools/spike2_emu/rigjob.sh"
JOB_OUT=$WK_OUT/$1
WK_SWAP=${WK_SWAP:-}; MENU=${MENU:-}; SNAP=${SNAP:-}; STEP=${STEP:-9}
SUN="KAIJU RUSH"; MON="KING'S LAST RANSOM"; [ -n "$WK_SWAP" ] && { MON=$SUN; SUN="KING'S LAST RANSOM"; }
job_begin "$1" "$2"
mountpoint -q "$ROOT" || bash "$RIG/slot.sh" up "$PAD_SLOT" > /dev/null || job_fail "slot $PAD_SLOT would not mount"
K=$WK_STAGE/$1; S=$JOB_OUT/stage; LOG=$DUMP/mode.log; OFF=$DUMP/clock_offset; PORT=$(sed -n 's#^board http://[^:]*:\([0-9]*\)/.*#\1#p' "$K/stage/scorefeed.cfg")
trap 'kill $SERVER 2>/dev/null; rm -f "$OFF" "$DUMP/scorefeed.cfg"; rm -rf "$DUMP/pad_weekly" "$S"; job_cleanup' EXIT
bail() { job_shot "$JOB_OUT/fail.png"; cp "$LOG" "$JOB_OUT/fail.log" 2>/dev/null; job_fail "$*"; }
clock() { echo $(( $(date -d "$1" +%s) - $(date +%s) )) > "$OFF"; job_say "the clock is $1"; }
sw() { awk -v n="$1" 'BEGIN { n = tolower(n) } { s = tolower($0); sub(/^([0-9-]+[ \t]+)+/, "", s); sub(/[ \t\r]+$/, "", s) } s == n { print $1; exit }' "$LIST"; }
shots() { local i; for i in $(seq 1 "$2"); do job_shot "$JOB_OUT/$1_$(printf %02d "$i").png"; job_sleep "$3"; done; }
week() { job_wait_log "$LOG" "weekly challenge: week $1 has $2" 90 || bail "$JOB_WHY"; }
# the attract mode's pages: photographed until a champion page of ours has been, or for <game seconds>
pages() { [ -n "$MENU" ] && return; shots "$1" "${2:-22}" 2.5; }
# snap <name> <title>: the attract page under that title, as the log says it is up
snap() {     # a page shown from now on: one already gone by is no use
    local had n; had=$(grep -acE "under \"$2" "$LOG")
    for n in $(seq 1 1250); do      # Godzilla walks 46 champion pages before the first comes round again
        [ "$(grep -acE "under \"$2" "$LOG")" -gt "$had" ] && { shots "$1" 3 0.7; return; }
        sleep 0.4
    done
    bail "no page $2"
}
# menu <name>: both flippers open the start menu, then the right one steps through it
menu() {
    local n
    python3 "$RIG/plunge.py" coin 4 > /dev/null 2>&1 < /dev/null; job_sleep 1
    job_press "$LEFT" 3500 & job_press "$RIGHT" 3500; wait $!; job_sleep 1.5
    job_shot "$JOB_OUT/$1_menu_00.png"
    for n in $(seq 1 "${STEP:-9}"); do
        [ "${STEP:-9}" = 0 ] && break
        job_press "$RIGHT" 150; job_sleep 1; job_shot "$JOB_OUT/$1_menu_$(printf %02d "$n").png"
    done
}
mkdir -p "$S"; cp "$K"/stage/* "$S/"; cp "$W/tools/spike2_emu/modes/sdk/prebuilt/mode.so" "$S/pad_mode.so"
rm -rf "$DUMP/pad_weekly" "$LOG"; clock "2027-01-03 12:00"
timeout 1500 python3 "$W/scripts/proof_pad2604_server.py" "$K" "$PORT" "$OFF" "$JOB_OUT/state.json" > "$JOB_OUT/server.out" 2>&1 < /dev/null & SERVER=$!
job_sleep 2; kill -0 "$SERVER" 2>/dev/null || bail "the board server did not start: $(tail -1 "$JOB_OUT/server.out")"
bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || bail "install: $(tail -1 "$JOB_OUT/install.txt")"
export PAD_MODE_SO=/lib/pad_mode.so
job_boot 40
job_wait_attract 600 || bail "$JOB_WHY"
LEFT=$(sw "left flipper button"); RIGHT=$(sw "right flipper button"); START=$(sw "start button")
job_say "left $LEFT, right $RIGHT, start $START"
week 2974 "$SUN"
job_wait_log "$LOG" "its best run goes to" 60
[ -n "$SNAP" ] && snap leader "(THIS WEEK|WEEKLY)"
pages sun_page 18
menu sun
if [ "${PLAY:-0}" = 1 ]; then
    job_press "$START"; job_sleep 6; job_shot "$JOB_OUT/sun_started.png"
    python3 "$RIG/plunge.py" plunge > "$JOB_OUT/plunge.txt" 2>&1 < /dev/null || job_say "plunge: $(tail -1 "$JOB_OUT/plunge.txt")"
    for i in 1 2 3 4 5 6; do for s in ${HITS//,/ }; do job_press "$s"; job_sleep 0.7; done; done
    job_shot "$JOB_OUT/sun_play.png"
    job_wait_log "$JOB_OUT/state.json" "Shop floor" 150 || { cp "$LOG" "$JOB_OUT/sun.log"; bail "the run was not posted: $JOB_WHY"; }
    job_say "the run is on the board"; job_wait_attract 5 >/dev/null
fi
cp "$LOG" "$JOB_OUT/sun.log"
if [ "${PLAY:-0}" = 1 ]; then               # the game over: Start held resets to attract; else tilt and drain
    job_press "$START" 6000; job_sleep 25; job_shot "$JOB_OUT/after_game.png"
else job_sleep $([ -n "$MENU" ] && echo 12 || echo 40); fi
clock "2027-01-04 07:00"
week 2975 "$MON"
job_wait_log "$LOG" "last week's winner is" 60 || bail "$JOB_WHY"
[ -n "$SNAP" ] && { snap winner "LAST WEEK'S"; cp "$LOG" "$JOB_OUT/mon.log"; job_pass "the winner's page"; }
pages mon_page 26
STEP=${STEP2:-$STEP}; menu mon
cp "$LOG" "$JOB_OUT/mon.log"; cp "$DUMP/pad_weekly/"* "$JOB_OUT/" 2>/dev/null
curl -s "http://127.0.0.1:$PORT/" > "$JOB_OUT/board.html"
[ -n "$MENU" ] && job_pass "the menu alone: each week had its mode"
job_stop; kill "$SERVER" 2>/dev/null; job_say "the server is off, the game starts again"
rm -f "$LOG"; clock "2027-01-04 12:00"
job_boot 20
job_wait_attract 600 || bail "restart: $JOB_WHY"
week 2975 "$MON"
job_wait_log "$LOG" "last week's winner is" 60 || bail "restart: $JOB_WHY"
pages off_page 20
cp "$LOG" "$JOB_OUT/off.log"
job_pass "each week had its mode"
