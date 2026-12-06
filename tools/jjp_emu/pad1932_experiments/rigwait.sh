#!/bin/bash
# Wait until the JJP rig is takeable for PAD-1932, without disturbing a live run.
export HOME=/home/david
L=/mnt/c/Users/david/Documents/development/pinball-asset-decryptor/tools/jjp_emu/jjplock.sh
DECIDE=/mnt/c/Users/david/AppData/Local/Temp/claude/s/739656264052/scratchpad/decide.py
for i in $(seq 1 240); do
    J=$(bash "$L" list --json 2>/dev/null)
    D=$(printf '%s' "$J" | python3 "$DECIDE")
    if [ "${D%% *}" = "FREE" ]; then
        echo "RIG FREE after ${i} check(s)"
        printf '%s\n' "$J"
        exit 0
    fi
    echo "check ${i}: $D"
    sleep 60
done
echo "TIMEOUT: rig still not free after 240 checks (~4h)"
bash "$L" list --json
exit 7
