#!/bin/bash
# launch.sh WHICH TAG ROTATE: run.sh detached so a session end cannot kill it
cd /mnt/c/tmp/PAD-2177/rig
WHICH=$1 TAG=$2 ROTATE=$3 GLX=1 setsid nohup bash run.sh > /mnt/c/tmp/PAD-2177/rig/launch_$1$2.log 2>&1 < /dev/null &
disown; sleep 3; echo launched
