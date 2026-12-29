#!/bin/bash
# s3menushot.sh <card> <slot> <out png> <page> <row> [s3launch.sh's --keyfile / --mode-so / --mode-files / --audio]
#
# A picture of a Spike 3 game's own service menu, for the Service menu tab's "Show the real menu" (PAD-2627; Spike 2's
# is ../spike2_emu/menushot.sh). Starts <card> on rig <slot> as the Emulate tab starts one, hidden and muted, so it
# begins from the boot that tab saved (or saves one it can use), waits for attract, then s3menuwalk.py walks to <row> of
# <page>, writes the frame to <out png> and says `SHOT ok`, `SHOT none <why>` (the game does not list it) or
# `SHOT fail <why>`. PAD_MENUSHOT_WAIT=<seconds> keeps the game waiting for more pages asked on stdin.
S=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CARD=${1:?s3menushot.sh <card> <slot> <out png> <page> <row> ...}
SLOT=${2:?}; OUT=${3:?}; PAGE=${4:?}; ROW=${5?}
shift 5
WAIT=${PAD_MENUSHOT_WAIT:-0}
# The saved boot is compared by the run's environment (s3warm.py), sound on or off with it: nothing of this read's own
# goes into it, and --audio is passed where the tab's own Start would. Nobody hears it: there is no player.
unset PAD_MENUSHOT_WAIT
export PAD_HIDDEN=1 PAD_S3_AUDIO_PLAYER=0
SD=/var/tmp/pad-s3/slot$SLOT
LOG=/var/tmp/pad-s3/menushot$SLOT.log
fail() { echo "SHOT fail $*"; exit 1; }
stop() { trap - EXIT TERM INT HUP; bash "$S/s3launch.sh" --stop "$SLOT" > /dev/null 2>&1; rm -f "$LOG"; }
# a game that is up there is somebody's: it is neither replaced nor, below, stopped
if pgrep -f "s3run.sh .* --slot $SLOT( |\$)" > /dev/null; then
    fail "a Spike 3 game is running already: stop it on the Emulate tab first"
fi
trap stop EXIT
trap 'exit 1' TERM INT HUP
mkdir -p /var/tmp/pad-s3
rm -f "$SD/dump/s3boot" "$OUT"
# the run's own backstop is two hours: it is ended long before, by this script
bash "$S/s3launch.sh" "$CARD" "$SLOT" 120 --walk-setup "$@" > "$LOG" 2>&1 < /dev/null &
RUN=$!
# the app that asked can crash and take this script with it, with no trap run: this outlives both and stops the game
setsid bash -c 'while kill -0 "$1" 2>/dev/null; do sleep 2; done
    kill -0 "$2" 2>/dev/null && bash "$3/s3launch.sh" --stop "$4"' _ $$ "$RUN" "$S" "$SLOT" \
    > /dev/null 2>&1 < /dev/null &
tail -n +1 -F --pid="$RUN" "$LOG" 2>/dev/null &
why() {
    local w
    w=$(sed -n 's/^s3launch: failed - //p' "$LOG" | tail -1)
    [ -n "$w" ] && echo "$w" || echo "the game ended by itself: $(grep -v '^ *$' "$LOG" | tail -1)"
}
END=$((SECONDS + ${PAD_BOOT_DEADLINE:-1700}))
until grep -qs '^run 100' "$SD/dump/s3boot"; do
    kill -0 "$RUN" 2>/dev/null || fail "$(why)"
    [ $SECONDS -lt $END ] || fail "the game did not reach attract"
    sleep 0.3
done
# a full boot is saved now: a press before that is over would be in the saved boot
for _ in $(seq 1 240); do
    pgrep -f "s3warm.py keep $SLOT " > /dev/null || break
    kill -0 "$RUN" 2>/dev/null || fail "$(why)"
    sleep 0.5
done
# a new game's first screen (Star Wars ELG) takes every button until it is left
python3 "$S/s3press.py" gamesetup "$SLOT"
PAD_MENUWALK_WAIT=$WAIT python3 "$S/s3menuwalk.py" "$SLOT" "$OUT" "$PAGE" "$ROW"
exit $?
