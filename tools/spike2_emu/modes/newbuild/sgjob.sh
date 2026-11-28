#!/bin/bash
# sgjob.sh <key> <card> - PAD-1656: the buttons as levels (pm_input) and screen game state (pm_screen_game) on a
# build, through a scripted swpoke sequence.
#
#   CFG=<buttons.cfg>   the card's own buttons.cfg (its `input` lines name the four buttons' switches)
#   PORT=<port>         the port (default: modes/sdk/ports/<key>.port)
#   SCOOP=<switch id>   optional: the scoop's switch, for the ball held there through a screen game (Godzilla 53)
#   NOACTION=1          the title has no Action button: Start takes its part in the sequence (pressed 27 times)
#
# Run with rigbatch --speed 1 (the presses are in game time, but the mash wants every edge). Staged: an object of
# screen_game_test_mode.c alone, the port, the buttons.cfg. The game starts with its ball left in the shooter lane:
#   1. screen game on; sgdrive.py seq (taps, holds, a mash at 8 a second, 24 alternating flipper presses); 20 s
#      more in it (past the ball search's time); off. The flipper rules (padled v7) read before, in it and after.
#   2. twenty enters and leaves (30 steps each way) with left flipper taps through them; the rules after.
#   3. screen game on, then SG TEST ends itself (pm_end, not pm_screen_game(0)): the runtime gives it all back.
#   4. the game plays on: Action (or the plunger) launches the ball; with SCOOP, a screen game holds a ball in the
#      scoop 14 s (past the scoop's own 10 s) and lets it go as it ends; a tilt and a drain end the ball, and the
#      next ball is player 1's (Start, pressed in the screen game, added no player).
# sgcheck.py reads it all and gives the verdict. Writes $JOB_OUT/{mode.log,gzwatch.log,rules.txt,seq.txt,check.txt}.
. "$(cd "$(dirname "$0")/../.." && pwd)/rigjob.sh"
job_begin "${1:?usage: sgjob.sh <key> <card>}" "${2:?usage: sgjob.sh <key> <card>}"
MODES=$RIG/modes
HERE=$MODES/newbuild
PORT=${PORT:-$MODES/sdk/ports/$KEY.port}
[ -f "$PORT" ] && [ -f "${CFG:-}" ] || job_fail "needs PORT and CFG"
S=$JOB_OUT/stage
mkdir -p "$S"
# a slot a table controller left ballfeed.off in feeds no ball to the shooter lane: every lane check would fail there
[ -e "$DUMP/ballfeed.off" ] && job_fail "this rig's dump/ballfeed.off: no ball reaches the shooter lane here (a slot fault)"
bash "$MODES/sdk/build_mode.sh" -o "$S/pad_mode.so" "$MODES/sdk/screen_game_test_mode.c" > "$JOB_OUT/build.txt" 2>&1 \
    || job_fail "build: $(tail -1 "$JOB_OUT/build.txt")"
cp "$PORT" "$S/game.port" && cp "$CFG" "$S/buttons.cfg" || job_fail "could not stage"
bash "$MODES/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail "tryit.sh install: $(tail -1 "$JOB_OUT/install.txt")"
[ -f "$DUMP/buttons.cfg" ] || cp "$CFG" "$DUMP/buttons.cfg"
export PAD_MODE_SO=/lib/pad_mode.so PAD_COIL_PROBE=1
job_boot
job_wait_attract "${PAD_BOOT_DEADLINE:-420}" || { cp "$DUMP/mode.log" "$JOB_OUT/mode.log" 2>/dev/null; job_fail "$JOB_WHY"; }
log=$DUMP/mode.log
GZ=${LOG:-$PAD_LOGDIR/gzwatch.log}
id_of() { awk -v b="$1" '$1 == "input" && $2 == b {print $3; exit}' "$CFG"; }
L=$(id_of left); R=$(id_of right); A=$(id_of action); ST=$(id_of start)
[ -n "$L" ] && [ -n "$R" ] && [ -n "$ST" ] && { [ -n "$A" ] || [ -n "${NOACTION:-}" ]; }     || job_fail "CFG has no input line for every button"
SEQ_A=${A:-$ST}                     # NOACTION=1 (no Action button): Start takes Action's part in the sequence
trig() { printf '%s\n' "${2:-1}" > "$DUMP/$1"; }
rules() { echo "$1 $(python3 "$HERE/sgdrive.py" rules "$DUMP/padled")" >> "$JOB_OUT/rules.txt"; }
: > "$JOB_OUT/rules.txt"
end() { cp "$log" "$JOB_OUT/mode.log"; [ -f "$GZ" ] && cp "$GZ" "$JOB_OUT/gzwatch.log"; }

# a game, its ball left in the shooter lane (coin and Start; no plunge)
# up to three tries, never job_start_game: its launch takes the ball out of the lane (Avengers and Elvira under a
# five-rig sweep: a Start 1 s after the coin did not take, the helper's game launched the ball before SG ON)
for try in 1 2 3; do
    python3 "$RIG/plunge.py" coin > /dev/null 2>&1 < /dev/null; job_sleep 1.5
    python3 "$RIG/plunge.py" start > /dev/null 2>&1 < /dev/null
    job_wait_log "$log" 'SG TEST START' 45 && break
    [ "$try" = 3 ] && { end; job_fail "SG TEST did not start after three coin and Start tries"; }
    job_guided_setup 2 && { job_say "left Guided Setup by Save & Exit"; pad_gsleep 3; }
    job_say "no game yet (try $try): coin and Start again"
done
job_wait_log "$log" 'CLOCK WATCH START' 5 || true
LIST=$DUMP/tables/${KEY%-*}/switch_list.txt           # this title's own (godzilla_le-1.16 -> godzilla_le)
[ -f "$LIST" ] || LIST=
rules before
# armed, SG TEST goes into screen game on the first step a ball waits in the shooter lane (pm_ball_in_shooter_lane):
# Rush Pro launches its served ball by itself 0.55 s on, faster than this script could see the lane and ask
trig sg.arm
job_wait_log "$log" 'SG ON \(trigger\)' 60 || { end; job_fail "no SG ON: no ball in the shooter lane in 60 s"; }
job_sleep 1
rules on
python3 "$HERE/sgdrive.py" seq "$L" "$R" "$SEQ_A" "$ST" > "$JOB_OUT/seq.txt" 2>&1 < /dev/null
echo "mark sequence done" > "$DUMP/sg.mark"
job_sleep 20
rules still
trig sg.off
job_wait_log "$log" 'SG OFF \(trigger\)' 10 || { end; job_fail "no SG OFF"; }
job_sleep 1
rules off

# 2. twenty times in and out, flipper taps through them
trig sg.cycle "20 30"
python3 "$HERE/sgdrive.py" taps "$L" 40 4 > /dev/null 2>&1 < /dev/null &
job_wait_log "$log" 'SG CYCLES DONE 20' 60 || { end; job_fail "the twenty cycles did not finish"; }
wait
job_sleep 1
rules cycled

# 3. ended from outside its own call
trig sg.on
job_wait_log "$log" 'SG ON \(trigger\)' 10 || true
job_sleep 1
trig sg.end
job_wait_log "$log" 'SG TEST ENDED' 10 || { end; job_fail "SG TEST did not end"; }
job_sleep 1
rules ended
trig sg.begin
job_wait_log "$log" 'SG TEST START again' 10 || { end; job_fail "SG TEST did not begin again"; }

# 3b. PAD-1404's menu hold (pm_button_hide) on Action and Start: no launch, no player
trig bh.on
job_wait_log "$log" 'BH ON' 10 || true
job_sleep 1
job_press "$SEQ_A" 150; job_sleep 0.5; job_press "$ST" 150; job_sleep 0.5; job_press "$SEQ_A" 150
job_wait_log "$log" 'BH OFF' 10 || true
job_sleep 1

# 4. the game plays on
mark=$(grep -c "" "$GZ" 2>/dev/null || echo 0)
[ -n "$A" ] && job_press "$A" 200; job_sleep 3
echo "launch $(tail -n +"$((mark + 1))" "$GZ" 2>/dev/null | grep -a -c 'coildrive')" >> "$JOB_OUT/rules.txt"
python3 "$RIG/plunge.py" plunge > /dev/null 2>&1 < /dev/null      # a manual plunger's (moves nothing if it left)
job_sleep 1
# 4a. a ball the game serves and launches by itself (the rig saves a drain and serves it back; Rush Pro launched a
#     ball it found in the lane 0.5 s on, Iron Maiden Pro 1.18 one 0.55 s on): the screen game on with the ball in
#     play, the ball drained, and the ball served back must stay in the shooter lane against the game's own launch
#     until the screen game is left 14 s on; then the game (or Action, or the plunger) launches it
trig sg.save
if job_wait_log "$log" 'SG ON \(save\)' 10; then
    python3 "$RIG/plunge.py" drain > /dev/null 2>&1 < /dev/null
    job_sleep 14
    trig sg.off
    job_sleep 4
    [ -n "$A" ] && job_press "$A" 200; job_sleep 2
    python3 "$RIG/plunge.py" plunge > /dev/null 2>&1 < /dev/null
else
    job_say "the screen game did not start for the served ball"
fi
job_sleep 2
job_press "$L" 200; job_press "$R" 200
if [ -n "${SCOOP:-}" ]; then
    trig sg.on
    job_wait_log "$log" 'SG ON \(trigger\)' 10 || true
    job_press "$SCOOP" 16000 &
    job_sleep 14
    trig sg.off
    job_wait_log "$log" 'scoop: let go after' 10 || true
    wait
    job_sleep 3
fi
TILT=$( [ -n "$LIST" ] && awk '!/^#/ && toupper($0) ~ /TILT/ && toupper($0) !~ /SLAM/ {print $1; exit}' "$LIST")
for k in 1 2 3; do [ -n "$TILT" ] && job_press "$TILT" 150; job_sleep 4.5; done
job_sleep 3
python3 "$RIG/plunge.py" drain > /dev/null 2>&1 < /dev/null
job_wait_log "$log" 'SG BALL START player' 40 || true
job_sleep 2
end
python3 "$HERE/sgcheck.py" "$JOB_OUT" ${SCOOP:+--scoop} ${NOACTION:+--noaction} > "$JOB_OUT/check.txt" 2>&1
v=$?
tail -3 "$JOB_OUT/check.txt"
[ "$v" = 0 ] || job_fail "$(grep '^FAIL' "$JOB_OUT/check.txt" | tr '\n' ';' | cut -c1-400)"
job_pass "attract=${JOB_ATTRACT_S}s tilt=${TILT:-none} $(grep '^PASS' "$JOB_OUT/check.txt" | wc -l) checks: $(tail -1 "$JOB_OUT/check.txt")"
