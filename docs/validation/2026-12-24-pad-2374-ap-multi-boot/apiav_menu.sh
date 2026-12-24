#!/bin/bash
# PAD-2374: does the menu show over the video player that Hot Wheels' X start file starts before the game?
#   bash apiav_menu.sh <prepared build (tools/ap_emu/prepare.py)> <dpselect folder with images.conf> <out.png>    (root)
B=$(realpath "$1"); S=$2; OUT=$3; AV=/var/tmp/pad_ap/av; export DISPLAY=:168
setsid -f Xvfb -nolisten tcp $DISPLAY -screen 0 1366x768x24 -noreset </dev/null >/dev/null 2>&1; sleep 1
A=$(dirname "$(find "$B" -maxdepth 2 -type d -name assets | head -1)")
( cd "$A"; SDL_AUDIODRIVER=dummy LD_LIBRARY_PATH=$AV/lib GST_PLUGIN_SYSTEM_PATH=$AV/lib/gstreamer-1.0 GST_REGISTRY=/tmp/gst.pad2374 \
  exec "$B/apiav" -d "$A/assets" -x ) > /tmp/apiav.pad2374 2>&1 & P=$!
sleep 5; ffmpeg -loglevel error -y -f x11grab -video_size 1366x768 -i $DISPLAY+0,0 -frames:v 1 "${OUT%.png}_before.png"
echo "windows before:"; xwininfo -root -tree | grep -E '^ +0x' | head -5
( echo ready; sleep 7 ) | timeout 8 "$S/dpselect" --input pipe --conf "$S/images.conf" --out /tmp/c.pad2374 --last /tmp/l.pad2374 --font "$S/font.ttf" --audio none >/tmp/sel.pad2374 2>&1 &
sleep 4; ffmpeg -loglevel error -y -f x11grab -video_size 1366x768 -i $DISPLAY+0,0 -frames:v 1 "$OUT"
echo "windows with the menu, top first:"; xwininfo -root -tree | grep -E '^ +0x' | head -5; tail -3 /tmp/sel.pad2374
kill $P; pkill -xf "Xvfb -nolisten tcp $DISPLAY .*"
