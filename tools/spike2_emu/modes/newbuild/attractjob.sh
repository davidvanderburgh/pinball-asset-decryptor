#!/bin/bash
# attractjob.sh <key> <card> - expression light shows for attract mode and for a game on Spike 2 (PAD-2835).
#
#   SET=<dir>   the override set of tools/spike3_emu/proofs/attractshow.py stage2 (its <dir>-modes and <dir>.map beside it), made with
#               SONG_SLOT= (empty)
#   SO=<object> the runtime with a mode in it (default modes/sdk/prebuilt/mode.so)
#
# The cabinet lights are sampled in attract (red), in the operator menu (the game's own), back in attract, in a game
# (green), and in attract again once the balls are tilted away.
. "$(cd "$(dirname "$0")/../.." && pwd)/rigjob.sh"
job_begin "${1:?usage: attractjob.sh <key> <card>}" "${2:?usage: attractjob.sh <key> <card>}"
PROOFS=$RIG/../spike3_emu/proofs; SO=${SO:-$RIG/modes/sdk/prebuilt/mode.so}
[ -d "${SET:-}-modes" ] && [ -f "$SO" ] || job_fail "needs SET and SO"
MAP=$(cat "$SET.map") || job_fail "no light map"
S=$JOB_OUT/stage; mkdir -p "$S"
cp "$SET-modes/"* "$S/" && cp "$SO" "$S/pad_mode.so" || job_fail "could not stage"
sed -i '/^only$/d' "$S/cabshow.cfg"
printf 'name IDLE TEST\ngame_modes stack\nseconds 5\ntrigger 0x1 99\nshots 0x1\naward 100\n' > "$S/mode.cfg"
bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail "tryit.sh install: $(tail -1 "$JOB_OUT/install.txt")"
export PAD_MODE_SO=/lib/pad_mode.so PAD_OVERRIDE_DIR=$SET
LOG=$DUMP/mode.log; ATTR='show "Idle".*in attract mode'; GAME='show "Playing".*while a game is played'
fail() { cp "$LOG" "$JOB_OUT/mode.log" 2>/dev/null; job_fail "$1"; }
count() { grep -acE "$1" "$LOG" 2>/dev/null || true; }
#: WHAT logged more than N times within SECS game seconds
more() { for _ in $(seq 1 "$3"); do [ "$(count "$1")" -gt "$2" ] && return 0; job_dead && return 1; job_sleep 1; done; return 1; }
sw() { awk -v n="$1" '!/^#/ && toupper($0) ~ n {print $1; exit}' "$LIST"; }
#: <name> <colour|not> <rrggbb>
look() {
    bash "$RIG/cabrec.sh" "$JOB_OUT/$1.rec" 5 25 "$MAP" > "$JOB_OUT/$1.txt" 2>&1 < /dev/null
    job_say "$1: $(python3 "$PROOFS/attractshow.py" look "$JOB_OUT/$1.rec")"
    python3 "$PROOFS/attractshow.py" "$2" "$JOB_OUT/$1.rec" "$3" | tee -a "$JOB_OUT/verdict.txt"
}
job_boot
job_wait_attract "${PAD_BOOT_DEADLINE:-480}" || fail "$JOB_WHY"
more "$ATTR" 0 60 || fail "the attract show never started"
for _ in $(seq 1 20); do                # a first boot opens Guided Setup over attract, where the show lets go
    a=$(grep -a "expression lights: show" "$LOG" | tail -1); job_sleep 12
    [ "$a" = "$(grep -a "expression lights: show" "$LOG" | tail -1)" ] && [[ $a != *" over ("* ]] && break
done
job_sleep 3; look attract colour ff0000
N=$(count "$ATTR"); job_press "$(sw 'SERVICE SELECT')" 300; job_sleep 4
job_shot "$JOB_OUT/menu.png"; look menu not ff0000
for b in 1 2 3; do job_press "$(sw 'SERVICE BACK')" 300; job_sleep 2; done
more "$ATTR" "$N" 30 || fail "the show did not come back when the menu closed"
job_sleep 1; look back colour ff0000
job_start_game || fail "$JOB_WHY"
more "$GAME" 0 60 || fail "the game's show never started"
job_sleep 3; look game colour 00ff00
N=$(count "$ATTR"); T=${TILT_SW:-$(sw 'TILT PENDULUM')}
for d in $(seq 1 10); do
    [ "$(count "$ATTR")" -gt "$N" ] && break
    for t in 1 2 3 4; do job_press "$T" 120; job_sleep 2.5; done
    job_sleep 4; python3 "$RIG/plunge.py" drain > /dev/null 2>&1 < /dev/null; job_sleep 12
    [ "$(count "$ATTR")" -gt "$N" ] || python3 "$RIG/plunge.py" > /dev/null 2>&1 < /dev/null
done
more "$ATTR" "$N" 60 || fail "the game never went back to attract"
job_sleep 2; look again colour ff0000
cp "$LOG" "$JOB_OUT/mode.log"; grep -a "expression lights" "$LOG" | tail -30
grep -q FAIL "$JOB_OUT/verdict.txt" && job_fail "$(grep FAIL "$JOB_OUT/verdict.txt" | head -1)"
job_pass "$(grep -c PASS "$JOB_OUT/verdict.txt") looks right"
