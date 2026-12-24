# presses for s3bt.sh: SLOT OUT. Attract, then into the service menu, a picture after each press
T=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2434/tools/spike3_emu
S=$1; O=$2; mkdir -p $O/frames
snap() { f=$(ls -t /var/tmp/pad-s3/slot$S/frames/* 2>/dev/null | sed -n 2p); [ -n "$f" ] && cp "$f" "$O/frames/$1.${f##*.}"; echo "$1 $f"; }
for i in $(seq 1 90); do grep -q "saw\|done\|exit\|Save" /var/tmp/pad-s3/slot$S/autoguide.log 2>/dev/null && break; sleep 1; done
sleep 60; cat /var/tmp/pad-s3/slot$S/autoguide.log; snap 00_attract
n=1; for b in 0 0 2 0 0; do python3 $T/s3press.py press $S $b 250; sleep 6; snap $(printf %02d $n)_b$b; n=$((n+1)); done
