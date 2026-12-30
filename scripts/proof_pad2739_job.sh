#!/bin/bash
# proof_pad2739_job.sh <key> <card> - a rigbatch job (hidden and muted): the drop target conditions on a real game.
#
#   DT_DIR=<proof_pad2739_stage.py's folder> rigbatch.sh --who PAD-2739 <list> -- bash scripts/proof_pad2739_job.sh
#
# In one game: with no target down, each one's switch held in turn, each whole bank, every bank, and none again, the
# mode starts and logs the conditions that are true. results.txt has a line for each step: ok or BAD.
: "${DT_DIR:?DT_DIR is the folder proof_pad2739_stage.py made}"
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$W/tools/spike2_emu/rigjob.sh"
JOB_OUT=$DT_DIR/$1/out; rm -rf "$JOB_OUT"; mkdir -p "$JOB_OUT"
job_begin "$1" "$2"
D=$DT_DIR/$1; S=/var/tmp/PAD-2739.$1; ML=$DUMP/mode.log; R=$JOB_OUT/results.txt; C="python3 $W/scripts/proof_pad2739_check.py"
SP=$DUMP/spare_in         # an input an older test left pinned on this rig: aside for the run, back after it
trap '[ -f "$SP.pad2739" ] && mv -f "$SP.pad2739" "$SP"; cp "$ML" "$JOB_OUT/mode.log" 2>/dev/null; cp "$LIST" "$JOB_OUT/switches.txt" 2>/dev/null; rm -rf "$S"; job_cleanup' EXIT
rm -rf "$S"; mkdir -p "$S"; : > "$R"; bad=0
bash "$W/tools/spike2_emu/modes/sdk/build_mode.sh" -o "$S/pad_mode.so" "$D/mode0.c" > "$JOB_OUT/build.txt" 2>&1 < /dev/null \
    || job_fail "compile: $(tail -1 "$JOB_OUT/build.txt")"
cp "$D/game.port" "$S/game.port"
bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail "install: $(tail -1 "$JOB_OUT/install.txt")"
[ -f "$SP" ] && mv -f "$SP" "$SP.pad2739"
export PAD_MODE_SO=/lib/pad_mode.so
export PAD_DROP_TARGET=0       # the rig's own drop banks go up when the game fires the reset coil; here a held target stays held
job_boot 40
job_wait_attract 1200 || job_fail "$JOB_WHY"
hold() { python3 "$RIG/swhold.py" "$1" "$2" > /dev/null 2>&1 < /dev/null; }
note() { echo "$1 $2: $3" >> "$R"; job_say "$1 $2: $3"; [ "$1" = ok ] || bad=$((bad + 1)); }
ask() {     # the mode starts: what it logged is in $S/said
    local l t; l=$(grep -ac "" "$ML")
    bash "$RIG/modes/tryit.sh" start-code dropst > /dev/null 2>&1 < /dev/null
    for t in $(seq 1 16); do job_sleep 0.5; tail -n +$((l + 1)) "$ML" > "$S/said"; grep -aq "DS end" "$S/said" && break; done
    job_sleep 1.5                                   # its one second is over
}
job_start_game || job_fail "$JOB_WHY"
job_sleep 6
ask; ask
grep -a "drop targets:" "$ML" > "$JOB_OUT/found.txt"
$C plan "$D/banks.txt" "$ML" > "$JOB_OUT/plan.txt" 2> "$JOB_OUT/plan.err" || job_fail "switches not found: $(tail -1 "$JOB_OUT/found.txt")"
while IFS='|' read -r ids step <&3; do
    for i in $ids; do hold "$i" 1; done; job_sleep 0.7
    ask; WHY=$($C check "$D/banks.txt" "$step" "$S/said")
    [ -n "$WHY" ] && { ask; WHY=$($C check "$D/banks.txt" "$step" "$S/said"); }
    for i in $ids; do hold "$i" 0; done; job_sleep 0.7
    [ -z "$WHY" ] && note ok "$step" "switches ${ids:-none}" || note BAD "$step" "switches ${ids:-none}: $WHY"
done 3< "$JOB_OUT/plan.txt"
job_dead && job_fail "the game died: $(job_died_why)"
[ "$bad" = 0 ] || job_fail "$bad steps wrong"
job_pass "$(grep -c '^ok' "$R") steps right"
