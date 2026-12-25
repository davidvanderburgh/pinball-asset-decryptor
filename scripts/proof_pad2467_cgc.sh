#!/bin/bash
# proof_pad2467_cgc.sh <build> <voices dir> <out dir> [port] - a Chicago Gaming remake on this PC's rig (hidden, its
# sound to a file): four players' names shown and spoken at each turn. As root, PAD_SLOT set; <build> as prepare.sh
# names it. The names are typed by proof_pad2467_server.py.
R=$(cd "$(dirname "$0")/.." && pwd); T=$R/tools/cgc_emu; B=$1; V=$2; O=$3; PORT=${4:-8867}
. "$T/cgcpath.sh"
rm -rf "$O"; mkdir -p "$O"; F=/var/tmp/pad_cgc/feed$CGC_SLOT; rm -rf "$F"; mkdir -p "$F"
printf 'feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n' "$PORT" "${B%%Installer*}" > "$F/scorefeed.cfg"
cp "$T/cgc_feed.so" "$F/"; chmod -R a+rwX "$F"
python3 "$R/scripts/proof_pad2467_server.py" "$PORT" "$V" "$O" Ann Bob Zoë Max > "$O/server.out" 2>&1 < /dev/null & SRV=$!
trap 'bash "$T/killgame.sh" > /dev/null 2>&1; kill $SRV $W 2>/dev/null; cp "$F/log" "$O/feed.log"; cp "$F/audio.raw" "$O/" 2>/dev/null; rm -rf "$F"' EXIT
export PAD_HIDDEN=1 PAD_MODS=$F PAD_FEED_DIR=$F PAD_FEED_LOG=$F/log CGC_AUDIO_FILE=$F/audio.raw
bash "$T/run_game.sh" "$B" > "$O/run.txt" 2>&1 < /dev/null; echo "run_game: $? $(tail -1 "$O/run.txt")"
sw() { python3 "$T/sw.py" "$@" > /dev/null; }
turns() { grep -ac "names: player [1-4]'s turn" "$F/log"; }
( n=0; while :; do t=$(turns); [ "$t" -gt "$n" ] && { n=$t; for i in 1 2 3; do bash "$T/shot.sh" "$O/turn${n}_$i.png" > /dev/null 2>&1; sleep 0.7; done; }; sleep 0.1; done ) & W=$!
sleep 3; sw coin 4; sleep 2; for i in 1 2 3 4; do sw tap start 150; sleep 2; done
TILT=${TILT:-14}
for b in $(seq "${BALLS:-5}"); do
    sleep 8; sw plunge; sleep 1; for i in 1 2 3 4; do sw tap "$TILT" 120; sleep 1.2; done
    sleep 2; sw drain; sleep 7; echo "ball end $b: $(turns) turns"
done
grep -a "names:" "$F/log" | cut -c1-150
