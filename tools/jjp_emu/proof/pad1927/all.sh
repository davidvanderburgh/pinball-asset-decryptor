#!/bin/bash
# PAD-1927: ledrule.sh over the newest build of every JJP title.
D=$(cd "$(dirname "$0")" && pwd); OUT=${OUT:-/var/tmp/pad1927}; mkdir -p "$OUT"
ISOS=${ISOS:-"Wonka-v03.03 GunsNRoses-v03.03 Avatar-v01.03 DialedIn-v02.02 EltonJohn-v02.03 Godfather-v02.03 HarryPotter-v01.26 Hobbit-v04.02 Pirates-v01.01 Sonic-v00.926 ToyStory-v02.04 WizardOfOz-v08.02"}
N=$(echo $ISOS | wc -w); i=0
for t in $ISOS; do
    i=$((i+1))
    bash "$D/ledrule.sh" "/mnt/d/Pinball/images/JJP/$t.iso" "$OUT" > "$OUT/$t.run.log" 2>&1
    V=$(grep -m1 '^VERDICT' "$OUT/$t.run.log" | cut -c1-200)
    [ -n "$V" ] || V="NO RUN: $(grep -m1 -E 'NO GAME|NO KEY|KEY NOT|refused|held' "$OUT/$t.run.log" | cut -c1-120)"
    echo "$t: $V" | tee -a "$OUT/summary.txt"
    python.exe 'C:/Users/david/Documents/development/pad-triage/padtriage_cli.py' progress PAD-1927 "$t: $(echo "$V" | cut -c1-110)" --step "$t" --count "$i/$N" >/dev/null 2>&1
done
echo ALL-DONE | tee -a "$OUT/summary.txt"
