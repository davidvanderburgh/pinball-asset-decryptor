#!/bin/bash
# PAD-2470 emulator proof, a rigbatch job: outside the play times Start asks for the PIN; a wrong one starts nothing, the
# right one starts a game; inside them no PIN is asked.
#
#   STAGES=<dir with <key>/pad_mode.so game.port playtimes.cfg playtimes.padgfx> \
#       rigbatch.sh --who PAD-2470 <list> -- bash scripts/proof_pad2470_job.sh
#
# The stage's row word is a constant 1 of the game program (the row reads On); its PIN is 2580. FULL=1 goes on with a game
# begun inside the hours and played on past them, Action, and the coin door; ALLOW=1 is the day's minutes instead.
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$W/tools/spike2_emu/rigjob.sh"
job_begin "$1" "$2"
mountpoint -q "$ROOT" || bash "$RIG/slot.sh" up "$PAD_SLOT" > /dev/null || job_fail "slot $PAD_SLOT would not mount"
ST=$(mktemp -d); cp "$STAGES/$KEY"/* "$ST/" || job_fail "no stage"
rm -f "$DUMP/pad_play_time" "$DUMP/clock_offset"
# open from 3 to 15 hours after now (UTC): outside now, inside 12 hours on, whatever US zone the game applies
now=$(( 10#$(date -u +%H) * 60 + 10#$(date -u +%M) ))
sed -i "s/^open .*/open $(( (now + 180) % 1440 ))/; s/^close .*/close $(( (now + 900) % 1440 ))/" "$ST/playtimes.cfg"
[ -n "${MINUTES:-}" ] && sed -i "s/^minutes .*/minutes $MINUTES/" "$ST/playtimes.cfg"
chmod -R a+rX "$ST"
bash "$RIG/modes/tryit.sh" install "$ST" > "$JOB_OUT/install.txt" 2>&1 || job_fail "install: $(tail -1 "$JOB_OUT/install.txt")"
export PAD_MODE_SO=/lib/pad_mode.so
LOG=$DUMP/mode.log
sw() { sed -n "s/^sw_$1 //p" "$ST/playtimes.cfg"; }
S=$(sw start) L=$(sw left) R=$(sw right) A=$(sw action) D=$(sw door)
count() { grep -ac -- "$1" "$LOG" 2>/dev/null; }
# press <id>, then wait until the log has one more line of <regex>
press_for() { local n; n=$(count "$2"); job_press "$1"
    for _ in $(seq 1 "${3:-16}"); do [ "$(count "$2")" -gt "$n" ] && return 0; job_dead && return 1; job_sleep 0.5; done; return 1; }
tap() { local i; for i in $(seq 1 "$2"); do job_press "$1" 120; job_sleep 0.35; done; }
bail() { job_shot "$JOB_OUT/fail.png"; cp "$LOG" "$JOB_OUT/mode.log" 2>/dev/null; job_fail "$*"; }
keep() { cp "$LOG" "$JOB_OUT/mode.log" 2>/dev/null; }
right_pin() { tap "$R" 2; tap "$S" 1; tap "$R" 5; tap "$S" 1; tap "$L" 2; tap "$S" 1; press_for "$S" 'the PIN is right'; }

mem() { RIG=$RIG python3 "$W/scripts/proof_pad2470_mem.py" "$@"; }
LOCKED='outside the hours'
if [ "${ALLOW:-0}" = 1 ]; then . "$W/scripts/proof_pad2470_allow.sh"; fi

job_boot
job_wait_attract "${PAD_BOOT_DEADLINE:-420}" || bail "$JOB_WHY"
job_wait_log "$LOG" 'play times: (armed|off|no )' 20 || bail "$JOB_WHY"
grep -aq 'play times: armed' "$LOG" || bail "$(grep -a 'play times' "$LOG" | tail -1)"
# a machine's clock has been set; a fresh rig's has not, and the game then gives no time at all
mem clock "$(cat "$ST/clockrec")" >> "$JOB_OUT/timeline.txt" 2>&1 || bail "the clock record could not be set"
job_wait_log "$LOG" "$LOCKED" 20 || bail "$JOB_WHY"
job_sleep 5
python3 "$RIG/plunge.py" coin 4 > /dev/null 2>&1 < /dev/null; job_sleep 1.5
opened=0
for _ in 1 2 3; do press_for "$S" 'PIN panel opens (Start)' && { opened=1; break; }; job_guided_setup 2; job_sleep 5; done
[ "$opened" = 1 ] || bail "Start opened no PIN panel"
job_sleep 0.6; job_shot "$JOB_OUT/panel.png"
tap "$S" 3; press_for "$S" 'opens (again: wrong PIN)' || bail "a wrong PIN was not refused"
job_sleep 0.4; job_shot "$JOB_OUT/wrong.png"
job_sleep 3
[ "$(count 'the PIN is right')" = 0 ] || bail "a wrong PIN was taken"
right_pin || bail "the right PIN was not taken"
job_say "PIN taken"
cat > "$ST/serve.py" <<'PY'
import sys, os
sys.path.insert(0, os.environ["RIG"])
import plunge as P
m = P._open()
P.padsw.game_sleep(m, 4)
r = P.wait_serve(m)
print("served", r)
sys.exit(0 if r == "self" else 1 if r is None else P.do_plunge(m) or 0)
PY
RIG=$RIG python3 "$ST/serve.py" > "$JOB_OUT/serve.txt" 2>&1 < /dev/null || [ "${NO_SERVE_OK:-0}" = 1 ] || bail "no ball after the PIN: $(tail -1 "$JOB_OUT/serve.txt")"
JOB_GAME_S=$(job_elapsed); job_say "a game is on"
job_sleep 4; job_shot "$JOB_OUT/game.png"
echo 43200 > "$DUMP/clock_offset"
job_wait_log "$LOG" 'games start as usual$' 20 || bail "inside the hours still locked"
if [ "${FULL:-0}" = 1 ]; then
    . "$W/scripts/proof_pad2470_full.sh"
fi
keep
job_pass "attract=${JOB_ATTRACT_S}s game=${JOB_GAME_S}s panels=$(count 'panel opens') refused=$(count 'start refused') loglines=$(wc -l < "$LOG") msg=$(ls "$JOB_OUT"/*.png | wc -l)shots"
