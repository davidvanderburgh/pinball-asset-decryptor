#!/bin/bash
# proof_pad2607.sh <key> <card> - a rigbatch job (hidden and muted): one mode made from a sentence (proof_pad2607.py
# stage, its folder in P7_DIR) is started by its own start shot in a game and played with real switches. Leaves
# mode.log, start.png and end.png in P7_DIR; proof_pad2607.py score says whether the points were right.
: "${P7_DIR:?P7_DIR is the folder proof_pad2607.py stage made}"
R=$(cd "$(dirname "$0")/.." && pwd)
. "$P7_DIR/run.env"
export JOB_OUT=/var/tmp/PAD-2607.$(basename "$P7_DIR")
. "$R/tools/spike2_emu/rigjob.sh"
job_begin "$1" "$2"
ML=$DUMP/mode.log
no() {
    cp "$ML" "$P7_DIR/mode.log" 2>/dev/null; cp "$JOB_OUT/watch.log" "$JOB_OUT/timeline.txt" "$P7_DIR/" 2>/dev/null
    job_shot "$P7_DIR/failed.png"; job_fail "$1"
}
for f in words.png start.png end.png failed.png mode.log; do rm -f "${P7_DIR:?}/$f"; done
bash "$RIG/modes/tryit.sh" install "$STAGE" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || no "install: $(tail -1 "$JOB_OUT/install.txt")"
job_boot 30
job_wait_attract 1000 || no "$JOB_WHY"
job_sleep 8
job_start_game || no "$JOB_WHY"
job_sleep 12                                                    # the plunge and its skill shot are over
ids() { python3 - "$RIG" "$LIST" "$P7_DIR/plays.json" "$1" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[1])
import shotmap
rows = [l.split(None, 4) for l in open(sys.argv[2], encoding="utf-8", errors="replace") if l[:1].isdigit()]
have = {r[4].strip(): r[0] for r in rows if len(r) > 4}
play = json.load(open(sys.argv[3], encoding="utf-8"))
for x in play[sys.argv[4]]:
    if x[0] == "~":
        print("wait", x[1:])
        continue
    want = shotmap.words(x.lstrip("@"))
    sym = next((n for n in have if shotmap.words(n) == want), None) or shotmap._switch_for(set(want), have)
    print("press", have[sym] if sym else "none", x)
PY
}
play() {
    while read -r what n name; do
        [ "$n" = none ] && no "no switch for $name"
        if [ "$what" = wait ]; then job_sleep "$n"; else job_say "press $n $name"; job_press "$n" 150; job_sleep 1.6; fi
    done <<< "$1"
}
FIRST=$(ids start); THEN=$(ids plays)
play "$FIRST"
job_wait_log "$ML" "[]] START" 15 || no "its start shot did not start it"
job_shot "$P7_DIR/start.png"
if [ -n "$P7_WORDS" ]; then play "$(head -2 <<< "$THEN")"; job_shot "$P7_DIR/words.png"; play "$(tail -n +3 <<< "$THEN")"; else play "$THEN"; fi
job_shot "$P7_DIR/end.png"
if ! grep -aqE '[]] END' "$ML"; then
    job_wait_log "$ML" "[]] END" "${P7_WAIT:-75}" || { python3 "$RIG/plunge.py" drain > /dev/null 2>&1 < /dev/null; job_wait_log "$ML" "[]] END" 60; }
fi
job_sleep 1; cp "$ML" "$P7_DIR/mode.log"; cp "$JOB_OUT/timeline.txt" "$P7_DIR/"
grep -aqE '[]] END' "$ML" || no "the mode never ended"
job_pass "$(grep -aE '[]] END' "$ML" | head -1 | cut -c1-90)"
