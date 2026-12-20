#!/bin/bash
# PAD-2216: wait (up to $1 s) until no other session's lease holds rig 0 and
# no JJP game runs for 30 s.  Exit 0 when free, 1 when the time ran out.
HERE=$(cd "$(dirname "$0")" && pwd)
end=$(( $(date +%s) + $1 ))
free=0
while [ "$(date +%s)" -lt "$end" ]; do
    if bash "$HERE/../tools/jjp_emu/jjplock.sh" list | grep -qE '^jjp +PAD-[0-9]+ ' \
        || pgrep -x game >/dev/null || pgrep -f jjpdrive.py >/dev/null; then
        free=0
    else
        free=$((free + 1)); [ "$free" -ge 3 ] && { echo "rig free at $(date +%T)"; exit 0; }
    fi
    sleep 10
done
bash "$HERE/../tools/jjp_emu/jjplock.sh" list | head -3
echo "STILL BUSY"; exit 1
