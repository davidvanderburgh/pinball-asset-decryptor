#!/bin/bash
# menushot.sh <card> <out png> <step>... - a picture of the game's own service menu, for the Service menu tab's
# "Show the real menu" (PAD-1382).
#
# Boots <card> in this rig (PAD_SLOT, the app's) hidden and muted, with whatever the caller's environment brings (the
# Emulate tab's override set and the runtime it installed: PAD_OVERRIDE_DIR, PAD_MODE_SO), waits for attract (a first
# boot's Guided Setup left by Save & Exit on the way), then menuwalk.py walks the steps, writes the frame to <out png>
# and says `SHOT ok` or `SHOT fail <why>`. PAD_MENUSHOT_GAME is the card's game directory (godzilla_le), for the title's
# switch list. Ends with a VERDICT line and the run stopped; exit 0 with the picture written.
#
# PAD-2596: started as the Emulate tab starts a game (root, PAD_PIVOT=1), it starts from that tab's saved boot when
# nothing it depends on changed (warmstart.py). PAD_MENUSHOT_WAIT=<seconds> keeps the game waiting in attract after the
# picture, for more pages asked on stdin (menuwalk.py): a page then costs its walk alone, no boot.
RIG=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
. "$RIG/rigjob.sh"
CARD=${1:?menushot.sh <card> <out png> <step>...}
OUT=${2:?menushot.sh <card> <out png> <step>...}
shift 2
# by user too: a root run's folder cannot be cleared by an ordinary one
export JOB_OUT=${JOB_OUT:-/tmp/padmenushot_${PAD_SLOT:-0}_$(id -u)}
job_begin "${PAD_MENUSHOT_GAME:-game}-menu" "$CARD"
job_boot 60
# The app that asked can crash and take this script with it, with no trap run: the game is in a session of its own and
# would go on, hidden, for its hour. This outlives both and stops it.
setsid bash -c 'while kill -0 "$1" 2>/dev/null; do sleep 2; done
    if kill -0 "$2" 2>/dev/null; then cd "$3" && bash killgame.sh; fi' _ $$ "$JOB_WPID" "$RIG" \
    > /dev/null 2>&1 < /dev/null &
# The wait for attract's first clip is for a press of Start (PAD-1541), which nothing here makes, and a title that logs
# its clips before its light show waited it out: 120 s. NOT exported: the run's own environment decides whether the
# saved boot fits, and it is read from watch.sh's.
PAD_SHOW_WAIT=2
job_wait_attract "${PAD_BOOT_DEADLINE:-900}" || job_fail "$JOB_WHY"
# a full boot is saved now, a saved one is still loading: no press before that is over, or the saved boot would come
# back in the middle of the menu
for _ in $(seq 1 240); do
    [ -n "$(pad_pids -f 'warmstart.py keep')" ] || break
    job_dead && job_fail "the run ended by itself: $(job_died_why)"
    sleep 0.5
done
job_sleep 2
rm -f "$OUT"
ROOT="$ROOT" JOB_WPID="$JOB_WPID" PAD_MENUWALK_WAIT="${PAD_MENUSHOT_WAIT:-0}" \
    python3 "$RIG/menuwalk.py" "$OUT" "$@" 2> >(tee -a "$JOB_OUT/timeline.txt" >&2)
rc=$?
[ "$rc" = 0 ] && [ -s "$OUT" ] || job_fail "the service menu could not be read"
job_pass "the service menu's frame is in $OUT"
