#!/bin/bash
# cliprelay.sh <pid> <app's ctl> <rig's ctl> <rig's state> <app's state> - carry a replay's control lines and its
# state between the app's folder and the rig's own disk twice a second, for as long as <pid> lives (PAD-2469).
# A slow write to the Windows drive then holds up this script and not the replay.
PID=$1 FROM=$2 TO=$3 SRC=$4 DST=$5
SEEN=0
while kill -0 "$PID" 2> /dev/null; do
    N=$(wc -l < "$FROM" 2> /dev/null || echo 0)
    [ "$N" -lt "$SEEN" ] && SEEN=0
    if [ "$N" -gt "$SEEN" ]; then
        sed -n "$((SEEN + 1)),${N}p" "$FROM" >> "$TO"
        SEEN=$N
    fi
    [ -s "$SRC" ] && cp "$SRC" "$DST.tmp" 2> /dev/null && mv -f "$DST.tmp" "$DST"
    sleep 0.5
done
