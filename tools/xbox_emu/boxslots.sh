#!/bin/bash
# boxslots.sh <rig>[,<rig>] list | label <title/slot> <label...> |
# delete <title/slot> - the saved games of the PC-program rigs (PAD-2523; a maker
# with two rigs has one list).  Same lines and rules as Spike 1's, whose script
# does the work.  Root.
set -u
. "$(dirname "$0")/boxrigs.sh"
RIGS=${1:-}; CMD=${2:-list}
shift
s1() { S1_WORK=$R_ROOT bash "$XBOX_TOOLS/../spike1_emu/s1slots.sh" "$@"; }
if [ "$CMD" != list ]; then
    box_rig "$(box_holder "$RIGS" "${2:-}")" || exit 2
    s1 "$@"; exit
fi
TOTAL=0
for r in ${RIGS//,/ }; do
    box_rig "$r" || exit 2
    while IFS='|' read -r kind ref bytes game rest; do
        case "$kind" in
            slot) name=$(sed -n 's/^name=//p' "$R_SAVES/$ref/slot.meta" 2>/dev/null | head -1)
                  echo "slot|$ref|$bytes|${name:-$game}|$rest" ;;
            pic) echo "pic|$ref|$bytes|$game" ;;
            total) TOTAL=$((TOTAL + ref)) ;;
            free) FREE=$ref ;;
        esac
    done < <(s1 list)
done
echo "total|$TOTAL"
[ -z "${FREE:-}" ] || echo "free|$FREE"
