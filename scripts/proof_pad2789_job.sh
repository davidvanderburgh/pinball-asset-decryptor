#!/bin/bash
# proof_pad2789_job.sh <key> <card> - a rigbatch job (hidden and muted): When a drop target is hit, on a real game.
#
#   DT_DIR=<proof_pad2789_stage.py's folder> rigbatch.sh --who PAD-2789 <list> -- bash scripts/proof_pad2789_job.sh
#
# Each target's switch goes down as a ball puts it down; after each step the lines the mode logged are held against
# proof_pad2789_plan.py. results.txt has a line for each step: ok or BAD.
: "${DT_DIR:?DT_DIR is the folder proof_pad2789_stage.py made}"
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$W/tools/spike2_emu/rigjob.sh"
JOB_OUT=$DT_DIR/$1/out; rm -rf "$JOB_OUT"; mkdir -p "$JOB_OUT"
job_begin "$1" "$2"
D=$DT_DIR/$1; S=/var/tmp/PAD-2789.$1; ML=$DUMP/mode.log; R=$JOB_OUT/results.txt
SP=$DUMP/spare_in         # an input an older test left pinned on this rig: aside for the run, back after it
trap '[ -f "$SP.pad2789" ] && mv -f "$SP.pad2789" "$SP"; cp "$ML" "$JOB_OUT/mode.log" 2>/dev/null; rm -rf "$S"; job_cleanup' EXIT
rm -rf "$S"; mkdir -p "$S"; : > "$R"; bad=0
# DT_NV: a run's nvram folder to start from (a rig may hold another test's settings, like Stranger Things' Default Game
# Mode on a challenge, which opens every game with a multiball); the rig's own go back after the run
if [ -n "${DT_NV:-}" ]; then
    G=${1%%-*}; NVK=$ROOT/data/PAD-2789.keep; rm -rf "$NVK"; mkdir -p "$NVK/nv"
    mv "$ROOT/data/nv/$G" "$NVK/nv/" 2>/dev/null; mv "$ROOT/data/nvram-$G.bin" "$NVK/" 2>/dev/null
    trap '[ -f "$SP.pad2789" ] && mv -f "$SP.pad2789" "$SP"; cp "$ML" "$JOB_OUT/mode.log" 2>/dev/null; rm -rf "$S"; job_cleanup
          rm -rf "$ROOT/data/nv/$G" "$ROOT/data/nvram-$G.bin"; cp -a "$NVK/." "$ROOT/data/"; rm -rf "$NVK"' EXIT
    mkdir -p "$ROOT/data/nv"; cp -a "$DT_NV/nv/$G" "$ROOT/data/nv/"; cp -a "$DT_NV/nvram-$G.bin" "$ROOT/data/"
fi
bash "$W/tools/spike2_emu/modes/sdk/build_mode.sh" -o "$S/pad_mode.so" "$D"/mode?.c > "$JOB_OUT/build.txt" 2>&1 < /dev/null \
    || job_fail "compile: $(tail -1 "$JOB_OUT/build.txt")"
cp "$D/game.port" "$S/game.port"
bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail "install: $(tail -1 "$JOB_OUT/install.txt")"
[ -f "$SP" ] && mv -f "$SP" "$SP.pad2789"
export PAD_MODE_SO=/lib/pad_mode.so
export PAD_DROP_TARGET=${PAD_DROP_TARGET:-0}       # 1: the rig's banks go up when the game fires their reset coil
job_boot 40
job_wait_attract 1200 || job_fail "$JOB_WHY"
hold() { python3 "$RIG/swhold.py" "$1" "$2" > /dev/null 2>&1 < /dev/null; }
said() { tail -n +$((L + 1)) "$ML" | grep -ao "DH [a-z_0-9]*" | cut -d' ' -f2 | LC_ALL=C sort | tr '\n' ' ' | sed 's/ $//'; }
job_start_game || job_fail "$JOB_WHY"
job_sleep 6
grep -a "drop targets:" "$ML" > "$JOB_OUT/found.txt"
python3 "$W/scripts/proof_pad2789_plan.py" "$D/banks.txt" "$ML" > "$JOB_OUT/plan.txt" 2> "$JOB_OUT/plan.err" \
    || job_fail "switches not found: $(tail -1 "$JOB_OUT/found.txt")"
if [ -f "$D/mode1.c" ]; then        # another mode knocks a bank down by its coil, and stands it up: no hits
    L=$(grep -ac "" "$ML")
    bash "$RIG/modes/tryit.sh" start-code dropkn > /dev/null 2>&1 < /dev/null
    job_sleep 8; got=$(said)
    tail -n +$((L + 1)) "$ML" | grep -aq "DK down" || job_fail "the bank did not go down: $(grep -a 'drop targets:' "$ML" | tail -1)"
    [ -z "$got" ] && echo "ok a mode's own knock-down: nothing" >> "$R" || { bad=1; echo "BAD a mode's own knock-down: $got" >> "$R"; }
fi
while IFS='|' read -r step down up want <&3; do
    L=$(grep -ac "" "$ML")
    for i in $down; do hold "$i" 1; done
    for i in $up; do hold "$i" 0; done
    job_sleep 1.2; got=$(said)
    if [ "$got" = "$want" ]; then echo "ok $step: ${got:-nothing}" >> "$R"
    else bad=$((bad + 1)); echo "BAD $step: ${got:-nothing}, not ${want:-nothing}" >> "$R"; job_say "BAD $step"; fi
done 3< "$JOB_OUT/plan.txt"
job_dead && job_fail "the game died: $(job_died_why)"
[ "$bad" = 0 ] || job_fail "$bad steps wrong"
job_pass "$(grep -c '^ok' "$R") steps right"
