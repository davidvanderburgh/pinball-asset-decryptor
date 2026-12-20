#!/bin/bash
# PAD-2216: wait (up to $1 seconds) until no JJP game runs anywhere, then run
# the key-check proof on the rest of the arguments.
HERE=$(cd "$(dirname "$0")" && pwd)
limit=$1; shift
end=$(( $(date +%s) + limit ))
free=0
while [ "$(date +%s)" -lt "$end" ]; do
    if pgrep -x game >/dev/null || pgrep -f jjpdrive.py >/dev/null; then
        free=0
    else
        free=$((free + 1))
        [ "$free" -ge 3 ] && break
    fi
    sleep 10
done
if [ "$free" -lt 3 ]; then echo "STILL BUSY after ${limit}s"; echo "ALL DONE"; exit 1; fi
echo "rig free at $(date +%T)"
exec bash "$HERE/probe_proof_pad2216.sh" "$@"
