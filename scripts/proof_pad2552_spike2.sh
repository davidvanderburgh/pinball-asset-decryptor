#!/bin/bash
# proof_pad2552_spike2.sh <key> <card> - a rigbatch job (hidden and muted). A game beats the owner's score and goes on the
# machine's high score list; the phone page is off, the alerts are on. Passes when exactly one notice arrives within 60 s
# of the machine's report. In the environment: PH_STAGE (scorefeed.cfg posting to 127.0.0.1:<port>, game.port, mode.cfg:
# a mode that scores billions), PH_OUT, PH_BEST (the owner's score, 1000000), PH_STARTS (how often Start is pressed at
# the initials: 4 enters them, 14 goes on into the next game).
# The slot keeps its scores: change the award in mode.cfg between runs, or the score equals one already on the list and
# the machine never says whose it was (the notice then comes with no name, at 50 s at most).
R=$(cd "$(dirname "$0")/.." && pwd)
. "$R/tools/spike2_emu/rigjob.sh"
JOB_OUT=$PH_OUT
job_begin "$1" "$2"
S=$JOB_OUT/stage; mkdir -p "$S"; PIDS=
trap 'kill $PIDS 2>/dev/null; job_cleanup' EXIT
python3 "$R/scripts/proof_pad2552_server.py" "$(sed -n "s#^feed .*:\([0-9]*\)/.*#\1#p" "$PH_STAGE/scorefeed.cfg")" "$JOB_OUT" "$(sed -n 's/^title //p' "$PH_STAGE/scorefeed.cfg")" "${PH_BEST:-1000000}" > "$JOB_OUT/server.out" 2>&1 < /dev/null & PIDS=$!
cp "$PH_STAGE"/* "$S/"; cp "$R/tools/spike2_emu/modes/sdk/prebuilt/mode.so" "$S/pad_mode.so"
bash "$RIG/modes/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail install
export PAD_MODE_SO=/lib/pad_mode.so
ML=$DUMP/mode.log; J=$JOB_OUT/server.jsonl
no() { cp "$ML" "$JOB_OUT/mode.log" 2>/dev/null; job_shot "$JOB_OUT/failed.png"; job_fail "$1"; }
sw() { grep -i "$1" "$LIST" | grep -oE '[0-9]+' | head -1; }
noticed() { grep -q '"notice"' "$J" 2>/dev/null; }
job_boot 30
job_wait_attract 1000 || no "$JOB_WHY"
grep -q '^up' "$JOB_OUT/server.out" || no "the server never came up"
TILT=$(grep -i tilt "$LIST" | grep -vi slam | grep -oE '[0-9]+' | head -1); START=$(sw "start button")
HIT="$(sw sling) $(sw "pop bumper") $(sw target)"
job_wait_log "$ML" "photos: the app has 0" 60 || no "the machine never read the list"
job_start_game || no "$JOB_WHY"
echo 1 > "$DUMP/mode.start"; job_sleep 4
for i in 1 2 3; do for h in $HIT; do job_press "$h" 120; job_sleep 1; done; done
job_shot "$JOB_OUT/play.png"
for b in 1 2 3 4 5 6 7 8 9; do      # the balls tilted away, then the letters: Start takes each
    for i in 1 2 3; do job_press "$TILT" 120; job_sleep 3; done
    python3 "$RIG/plunge.py" drain > /dev/null 2>&1 < /dev/null; job_sleep 9
    if [ "$b" -ge 3 ]; then
        job_shot "$JOB_OUT/letters_$b.png"
        for i in $(seq "${PH_STARTS:-4}"); do job_press "$START"; job_sleep 1.5; done
        job_shot "$JOB_OUT/entered_$b.png"; grep -q '"scores"' "$J" && break
    fi
    python3 "$RIG/plunge.py" plunge > /dev/null 2>&1 < /dev/null; job_sleep 5
done
for i in $(seq 90); do noticed && break; sleep 1; done
sleep 25                                                    # a second notice for the same game would come by now
cp "$ML" "$JOB_OUT/mode.log"; job_shot "$JOB_OUT/after.png"
WHY=$(python3 - "$J" 2>&1 <<'PY'
import json, sys
rows = [json.loads(x) for x in open(sys.argv[1], encoding="utf-8")]
posts = [r for r in rows if "post" in r]
ends = [r for r in posts if not r["post"].get("event") and r["post"].get("source") == "PAD score feed"]
highs, told = [r for r in posts if r["post"].get("event") == "high_score"], [r for r in rows if "notice" in r]
if not ends or not told:
    sys.exit("reports %d, high scores %d, notices %d" % (len(ends), len(highs), len(told)))
first = min(r["t"] for r in ends + highs)
late = told[0]["t"] - first
print("%d notice, %.1f s after the machine's first word (report %+.1f, high score %s): %s | %s" % (
    len(told), late, ends[0]["t"] - first, "%+.1f" % (highs[0]["t"] - first) if highs else "never told", told[0]["notice"]["title"], told[0]["notice"]["message"]))
sys.exit(0 if len(told) == 1 and late <= 60 else 1)
PY
) || no "${WHY:-no notice in time}"
job_pass "$WHY"
