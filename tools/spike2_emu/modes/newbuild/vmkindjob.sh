#!/bin/bash
# vmkindjob.sh <key> <card> - one video mode game kind plays on the machine (PAD-1662).
#
#   VMK=<kind>         the kind (chase, thrust, aim, boss, defend, catch, runner, lander, route)
#   VMK_ROOT=<dir>     scripts/pad1662_godzilla.py's output: <dir>/<kind>/vm_test.pack, vm_test.padgfx, expected.json
#   VMK_SO=<file>      vm_test_mode.c built with the engine and its bot (build_mode.sh -o vm_test.so vm_test_mode.c
#                      vm_engine.c vm_bot.c)
#   VMK_HOW=bot|idle   the engine's test bot plays (default), or nothing is pressed
#   PORT=<port>        default modes/sdk/ports/<key>.port (name it when the key is the job's own, gz-chase-bot)
#
# A game is started, the kind's pack and picture set go into /dump, vm_test.start begins it; the engine steps 60 times
# a game second and its draw list is drawn on the glass. Pass: the mode's END line is the native engine's own
# (expected.json: the same steps, outcome, score and draw-list hash: the same game step for step), with shots of the
# glass mid-play (mid.png) and at the end (end.png).
. "$(cd "$(dirname "$0")/../.." && pwd)/rigjob.sh"
job_begin "${1:?usage: vmkindjob.sh <key> <card>}" "${2:?usage: vmkindjob.sh <key> <card>}"
MODES=$RIG/modes
K=${VMK:?VMK=<kind>}
HOW=${VMK_HOW:-bot}
SRC=${VMK_ROOT:?VMK_ROOT=<dir>}/$K
PORT=${PORT:-$MODES/sdk/ports/$KEY.port}
[ -f "$PORT" ] || job_fail "no port $PORT"
[ -f "$SRC/vm_test.pack" ] && [ -f "$SRC/vm_test.padgfx" ] && [ -f "$SRC/expected.json" ] || job_fail "no files for $K in $SRC"
[ -f "${VMK_SO:?VMK_SO=<vm_test.so>}" ] || job_fail "no $VMK_SO"
S=$JOB_OUT/stage
mkdir -p "$S"
cp "$VMK_SO" "$S/pad_mode.so" && cp "$PORT" "$S/game.port" || job_fail "could not stage"
# a slot whose dump/ballfeed.off was left by a table controller never gets a ball to the shooter lane: say so at once
[ -e "$DUMP/ballfeed.off" ] && job_fail "this rig's dump/ballfeed.off is left over (no ball would reach the shooter lane)"
bash "$MODES/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail "tryit.sh install: $(tail -1 "$JOB_OUT/install.txt")"
export PAD_MODE_SO=/lib/pad_mode.so
job_boot
log=$DUMP/mode.log
job_wait_attract "${PAD_BOOT_DEADLINE:-420}" || { cp "$log" "$JOB_OUT/mode.log" 2>/dev/null; job_fail "$JOB_WHY"; }
job_start_game || job_fail "$JOB_WHY"
job_sleep 3
rm -f "$DUMP/vm_test.stop" "$DUMP/vm_test.start"
cp "$SRC/vm_test.pack" "$SRC/vm_test.padgfx" "$DUMP/" || job_fail "could not put the pack in /dump"
echo "$HOW" > "$DUMP/vm_test.how"
touch "$DUMP/vm_test.start"
job_wait_log "$log" 'vm_test: (begins|no /dump|the engine refused|would not|stops)' 30 || { cp "$log" "$JOB_OUT/mode.log"; job_fail "$JOB_WHY"; }
grep -aq 'vm_test: begins' "$log" || { cp "$log" "$JOB_OUT/mode.log"; job_fail "$(grep -a -m1 'vm_test:' "$log")"; }
job_sleep 4
job_shot "$JOB_OUT/mid.png"
job_wait_log "$log" 'vm_test: END' 120 || { cp "$log" "$JOB_OUT/mode.log"; job_shot "$JOB_OUT/end.png"; job_fail "$JOB_WHY"; }
job_sleep 1
job_shot "$JOB_OUT/end.png"
touch "$DUMP/vm_test.stop"
cp "$log" "$JOB_OUT/mode.log"
got=$(grep -a -m1 -Eo 'vm_test: END steps=[0-9]+ hash=[0-9a-f]+ outcome=-?[0-9]+ score=-?[0-9]+' "$log")
want=$(python3 -c "import json,sys; e=json.load(open(sys.argv[1]))[sys.argv[2]]; print('vm_test: END steps=%s hash=%s outcome=%s score=%s' % (e['steps'], e['hash'], e['outcome'], e['score']))" "$SRC/expected.json" "$HOW")
missing=$(grep -a -m1 -Eo '[0-9]+ picture\(s\) missing' "$log")
[ "$got" = "$want" ] || job_fail "$K $HOW: machine '$got' but the desk '$want'"
job_pass "$K $HOW: ${got#vm_test: } = native; ${missing:-? pictures missing}; attract=${JOB_ATTRACT_S}s"
