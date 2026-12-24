#!/bin/bash
# prove.sh <short> <image> <tools dir> <title> <port> <players> : boot, a whole game, the end; feed log and posts printed
K=$1; T=$3; N=$6
W=${PAD_TOOLS:?the checkout tools folder}
AR=$(dirname "$0"); L=$W/spike2_emu/riglock.sh
export PAD_LABEL=PAD-2383 PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
S=$(bash $L take --any PAD-2383 "$4 score feed" | grep -o 'slot=[0-9]*' | cut -d= -f2)
[ -n "$S" ] || { echo no slot; exit 1; }
export PAD_SLOT=$S; F=/var/tmp/pad2383_feed$S; P=$((18700+S)); rm -rf $F; mkdir -p $F/pad_mods; chmod 777 $F
echo "$K on slot $S"
own() { bash $L use $S PAD-2383 "score feed proof" >/dev/null 2>&1; }
finish() { own && bash $W/$T/killgame.sh >/dev/null 2>&1; pkill -f "listen.py $P "; bash $L release $S PAD-2383; }
trap finish EXIT
cp $W/cgc_emu/cgc_feed.so $F/pad_mods/
printf 'feed http://127.0.0.1:%s/score\ntitle %s\nport %s\nlive\n' $P "$4" "$5" > $F/scorefeed.cfg
[ -n "$NOLISTEN" ] || setsid -f python3 $AR/listen.py $P $F/posts.log >/dev/null 2>&1 </dev/null
export PAD_FEED_DIR=$F PAD_FEED_LOG=$F/feed.log PAD_MODS=$F/pad_mods
( while sleep 60; do own || exit; done ) & HB=$!
bash $W/$T/watch.sh "/mnt/e/D-drive backup 2026-12-23/Pinball/images/CGC/$2" 2>&1 | grep -v progress | tail -3
sw() { own || { echo slot lost; exit 9; }; timeout 20 python3 $W/$T/sw.py "$@" >/dev/null; }
[ $T = cgcpf_emu ] && FL=$(ls -d /var/tmp/pad_cgcpf/rig$S/io 2>/dev/null)/feed.log || FL=$F/feed.log
for i in $(seq 90); do grep -q 'game: ready' $FL 2>/dev/null && break; sleep 2; done; sleep ${WARM:-12}
[ -n "$NOCOIN" ] || sw coin ${COINS:-12}; sleep 5
for i in $(seq $N); do sw tap start; sleep 2; done; sleep 3
for b in $(seq $((N*3+5))); do
  sw ${PLUNGE:-plunge}; sleep 3
  for t in $TARGETS; do sw tap $t; sleep 0.3; done
  sleep ${HOLD:-6}; [ -n "$NOTILT" ] || for t in 1 2 3 4; do sw tap ${PLUMB:-14} 120; sleep 1.2; done; sw drain; sleep ${BONUS:-8}
  grep -Eq 'game [0-9]+ (over|stopped)' $FL && break
  [ $b = 3 ] && bash $W/$T/shot.sh $AR/$K.png >/dev/null 2>&1
done
sleep 2; bash $W/$T/shot.sh $AR/$K-end.png >/dev/null 2>&1
kill $HB; grep -v ' POST\|posted' $FL | cut -c1-170 | tail -40
echo "-- posts"; python3 - $F/posts.log <<'P'
import json,sys
for l in open(sys.argv[1]):
    j=json.loads(l.split(' ',1)[1]); print(json.dumps(j)[:330]) if 'event' not in j else print(j.get('event'),j.get('player'),j.get('ball'),j.get('scores'))
P
echo "DONE $K"
