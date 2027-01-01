#!/bin/bash
# cliprelay.sh <pid> <app's ctl> <rig's ctl> <rig's state> <app's state> - carry a replay's control lines and its
# state between the app's folder and the rig's own disk twice a second, for as long as <pid> lives (PAD-2469).
# A slow write to the Windows drive then holds up this script and not the replay.
# The live picture clipcap.py keeps beside the state goes the same way, five times a second (PAD-2763).
# One loop and no child of its own: replayrun.sh starts itself over under the same <pid>, which would keep a child.
PID=$1 FROM=$2 TO=$3 SRC=$4 DST=$5
SEEN=0 PASS=0 WAS=""
while kill -0 "$PID" 2> /dev/null; do
    if [ $((PASS++ % 2)) = 0 ]; then
        N=$(wc -l < "$FROM" 2> /dev/null || echo 0)
        [ "$N" -lt "$SEEN" ] && SEEN=0
        if [ "$N" -gt "$SEEN" ]; then
            sed -n "$((SEEN + 1)),${N}p" "$FROM" >> "$TO"
            SEEN=$N
        fi
        [ -s "$SRC" ] && cp "$SRC" "$DST.tmp" 2> /dev/null && mv -f "$DST.tmp" "$DST"
    fi
    # the newest one: the app may be reading the last, and a move refused for that is made good by the next
    PIC=$(ls -t "${SRC%/*}"/clip_live.png "${SRC%/*}"/clip_live.jpg 2> /dev/null | head -1)
    if [ -n "$PIC" ]; then
        NOW=$(stat -c '%n %y' "$PIC" 2> /dev/null)
        if [ "$NOW" != "$WAS" ]; then
            TO_PIC=${DST%/*}/${PIC##*/}
            cp "$PIC" "$TO_PIC.tmp" 2> /dev/null && mv -f "$TO_PIC.tmp" "$TO_PIC" 2> /dev/null && WAS=$NOW
        fi
    fi
    sleep 0.2
done
