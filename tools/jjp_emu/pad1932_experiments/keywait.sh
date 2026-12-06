#!/bin/bash
# Wait until the GnR Sentinel key is free of its sharing violation (David frees
# it by stopping PAD-1927's leftover Ubuntu daemons). Read-only: polls the local
# hasplmd Admin Control Center.
export HOME=/home/david
for i in $(seq 1 180); do
    J=$(curl -s --max-time 3 http://127.0.0.1:1947/_int_/tab_dev.html 2>/dev/null)
    if printf '%s' "$J" | grep -q "Sentinel HL Pro" \
       && ! printf '%s' "$J" | grep -q '"sharing_violation":"1"' \
       && ! printf '%s' "$J" | grep -q '"locked":"1"'; then
        echo "KEY FREE after ${i} check(s)"
        printf '%s' "$J" | grep -E '"(ven|typ|locked|sharing_violation|sesc)":'
        exit 0
    fi
    echo "check ${i}: key still locked / sharing_violation (or daemon down)"
    sleep 20
done
echo "TIMEOUT: key still not free after 180 checks (~1h)"
exit 7
