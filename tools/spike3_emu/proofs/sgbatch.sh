#!/bin/bash
# sgbatch.sh - sgrun.sh over Spike 3 titles, a few rig slots at once (PAD-1673). As root in WSL:
#
#   SG=<screen_game_test_mode.c built -a a64> [SLOTS="86 87 88"] bash sgbatch.sh <list>
#
# <list>: one run a line, `<tag>|<env assignments for sgrun.sh>` (TITLE=, BTNS=, ACTION_SW=, CARD=, PORTNAME=,
# CONTROL=1; a value with spaces in double quotes). Each run executes from its own copy of sgrun.sh (bash reads a script as it goes: an edit mid-run breaks
# it), on the first free slot of SLOTS. Each verdict lands in $OUT/out_<tag>/verdict.txt and is summed at the end; with
# PAD_PROGRESS=<ticket> each finished run is reported (padtriage_cli.py progress --step).
set -u
LIST=${1:?a list of runs}
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
HERE=$REPO/tools/spike3_emu/proofs
OUT=${OUT:-/var/tmp/pad-sgrun}; mkdir -p "$OUT" /var/tmp/pad1673
read -r -a SLOTS <<< "${SLOTS:-86 87 88}"
declare -A BUSY
total=$(grep -c '|' "$LIST"); done_n=0
report() {
  [ -n "${PAD_PROGRESS:-}" ] || return 0
  python.exe "C:/Users/david/Documents/development/pad-triage/padtriage_cli.py" progress "$PAD_PROGRESS" \
    "screen game on $1: $2" --step "sg $1" --count "$done_n/$total" < /dev/null > /dev/null 2>&1 || true
}
run_one() {   # tag slot envs
  local tag=$1 slot=$2 envs=$3 copy=/var/tmp/pad1673/sgrun_$1.sh
  cp "$HERE/sgrun.sh" "$copy"
  eval "env REPO='$REPO' SG='$SG' SLOT='$slot' TAG='$tag' OUT='$OUT' $envs bash '$copy'" > "$OUT/batch_$tag.out" 2>&1
  grep -a "^ok\|^FAIL\|^VERDICT\|^     " "$OUT/batch_$tag.out" > "$OUT/out_$tag/verdict.txt" 2>/dev/null
}
while IFS='|' read -r tag envs; do
  [ -z "$tag" ] || [ "${tag:0:1}" = "#" ] && continue
  while :; do
    for s in "${SLOTS[@]}"; do
      p=${BUSY[$s]:-}
      if [ -z "$p" ] || ! kill -0 "$p" 2>/dev/null; then
        if [ -n "$p" ]; then
          t=${BUSY[t$s]}; done_n=$((done_n + 1))
          report "$t" "$(grep -a VERDICT "$OUT/out_$t/verdict.txt" 2>/dev/null || echo 'no verdict')"
        fi
        run_one "$tag" "$s" "$envs" < /dev/null & BUSY[$s]=$!; BUSY[t$s]=$tag
        echo "[sgbatch] $tag on slot $s at $(date +%T)"
        continue 3
      fi
    done
    sleep 10
  done
done < "$LIST"
wait
for s in "${SLOTS[@]}"; do
  t=${BUSY[t$s]:-}; [ -n "$t" ] || continue
  done_n=$((done_n + 1)); report "$t" "$(grep -a VERDICT "$OUT/out_$t/verdict.txt" 2>/dev/null || echo 'no verdict')"
done
for d in "$OUT"/out_*/verdict.txt; do echo "$(basename "$(dirname "$d")"): $(grep -a VERDICT "$d")"; done
