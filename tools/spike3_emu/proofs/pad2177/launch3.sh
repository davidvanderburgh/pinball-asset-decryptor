#!/bin/bash
# launch2.sh TAG: the phase 2 run (game_dex + mode runtime + dex.cfg), detached
cd /mnt/c/tmp/PAD-2177/rig
PROPS=1 PCK=${PCK:-} WHICH=dex TAG=$1 ROTATE=0 GLX=1 MODESO=/mnt/c/tmp/PAD-2177/rig/mode64.so setsid nohup bash run.sh > /mnt/c/tmp/PAD-2177/rig/launch_dex$1.log 2>&1 < /dev/null &
disown; sleep 3; echo launched
