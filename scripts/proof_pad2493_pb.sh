#!/bin/bash
# proof_pad2493_pb.sh <title> <overlays dir> <upd>     (as root in WSL; proof_pad2493_stage.py made the overlay)
# PAD-2493 on a Pinball Brothers game's rig, hidden and muted: proof_pad2493.sh's steps (the list on one shot moved, picked,
# left to time out and with the ball held; a mode that runs on into the next ball with its scoring shots lit; the mode a game
# event ends; a tilt and the game over with the carried mode running).  ONLY="list carry tilt" runs a part of it.
set -u
TK=$1; A=$2/$TK; UPD=$3; OUT=$A
HERE=$(cd "$(dirname "$0")" && pwd)
. "$A/names.sh"
case "$(basename "$UPD")" in
    pbpp_*) T=$HERE/../tools/pb_emu; . "$T/pbpath.sh"; R=$PB_RIG ;;
    *) T=$HERE/../tools/pbio_emu; . "$T/pbiopath.sh"; R=$PBIO_RIG ;;
esac
read -r _ BL BR BP <<< "$(grep -a '^select_buttons' "$A/pad/padmodes.cfg" | tr -d '\r')"
exec > "$A/proof.txt" 2>&1
LOG=$R/vm/padvm.log
ctl() { bash "$T/ctl.sh" "$@" 2>/dev/null; }
say() { echo "[$(date +%T)] $*"; }
want() { [[ " ${ONLY:-list carry tilt} " == *" $1 "* ]]; }
mark() { M=$(wc -l < "$LOG"); say "--- $*"; }
new() { tail -n +$((M + 1)) "$LOG" | grep -a "modes:"; }
got() { new | cut -c1-200 | tail -n "$1" | sed 's/^/    /'; }
wl() { for _ in $(seq 1 $(($2 * 4))); do new | grep -aqE "$1" && return 0; sleep 0.25; done; say "NEVER SAW: $1"; return 1; }
shot() { bash "$T/shot.sh" "$OUT/$1.png" main > /dev/null 2>&1; }
leds() { for _ in $(seq 1 12); do ctl leds; echo; sleep 0.15; done > "$OUT/$1.leds.json"; }      # samples: they blink
tap() { ctl tap "$1" > /dev/null; }
shooter() { for _ in $(seq 1 "$1"); do ctl state | grep -qE '"shooter": (1|true)' && return 0; sleep 1; done; say "no ball in the shooter lane"; return 1; }
plunge() { shooter 40; sleep 1; ctl plunge > /dev/null; sleep 3; }
quiet() { for _ in 1 2 3 4 5 6; do new | grep -aq "EVENT over" && break; tap $I_QUIET; sleep 0.8; tap $I_SHOT; sleep 0.8; done; }   # Queen takes a few hits to call the ball valid
drain() { for _ in 1 2 3 4; do ctl drain > /dev/null; wl "$1" 9 && return 0; ctl plunge > /dev/null; sleep 2; done; }   # past a ball save
export PAD_VISIBLE=0
bash "$T/stop.sh" > /dev/null 2>&1
touch "$A/pad/padmodes.debug"      # the engine logs our lamps as the game holds them
PADVM_DIR=$A/pad timeout 400 bash "$T/watch.sh" "$UPD" > "$A/watch.log" 2>&1
grep -q "running=1\|attract" "$A/watch.log" || { say "the game did not come up"; tail -5 "$A/watch.log"; exit 3; }
if [ "$R" = "${PB_RIG:-}" ]; then
    eval "$(python3 -c "
import sys; sys.path.insert(0, '$T'); import pbtitles as t; b = t.TITLES['predator']['cabinet']
print('COIN=%d START=%d TILT=%d' % (b['coin'], b['start'], b.get('tilt', -1)))")"
else
    eval "$(python3 -c "
import sys; sys.path.insert(0, '$T'); import pbiotitles as t; b = t.get('$TK')['buttons']
print('COIN=%d START=%d TILT=%d' % (b['coin'], b['start'], b['tilt']))")"
fi
say "=== PAD-2493 $TK, slot ${PAD_SLOT:-0} (hidden, muted); buttons $BL $BR $BP"; sleep 3
mark "a game starts"; for _ in 1 2 3 4; do tap $COIN; sleep 1.2; done; tap $START; sleep 2; plunge; sleep 2; got 6
if want list; then
mark "the list opens; right moves it, the button picks BETA"; quiet; tap $I_START; wl "PICK YOUR MODE" 6; sleep 1; shot list1; tap $BR; sleep 0.7; shot list2; tap $BP; wl "BETA started" 5; sleep 1; shot picked; wl "BETA (over|ended)" 12; got 14
mark "again, and the time runs out: ALPHA"; tap $I_START; wl "ALPHA started" 14; wl "ALPHA (over|ended)" 12; got 14
if [ -n "$I_SCOOP" ]; then mark "with the ball in $N_SCOOP"; ctl sw $I_SCOOP 1 > /dev/null; wl "PICK YOUR MODE" 6; sleep 1; shot scoop; tap $BR; sleep 0.7; tap $BP; wl "BETA started" 5; sleep 1; ctl sw $I_SCOOP 0 > /dev/null; wl "BETA (over|ended)" 12; got 18; fi
fi
if want carry; then
mark "CARRY ON, its scoring shots lit"; quiet; leds before; tap $I_AT; wl "CARRY ON started" 5 || { tap $I_AT; wl "CARRY ON started" 5; } || { bash "$T/stop.sh" > /dev/null 2>&1; exit 4; }; sleep 1; tap $I_SHOT; sleep 1; shot carry1; leds carry1; got 12
mark "the ball drains and it runs on"; drain "runs on"; sleep 1; shot between; wl "goes on in the new ball" 40; plunge; quiet; tap $I_SHOT; sleep 1; shot carry2; leds carry2; wl "CARRY ON (over|ended)|CARRY ON: .*time" 60; sleep 1; leds after; got 20
fi
if want tilt; then
mark "a tilt, then the game over with it running"; quiet; tap $I_AT; wl "CARRY ON started" 5; sleep 1; for _ in 1 2 3; do tap $TILT; sleep 1; done; sleep 2; drain "runs on"; got 14
for _ in 1 2 3 4 5 6; do shooter 12 > /dev/null; ctl plunge > /dev/null; sleep 2; quiet; tap $I_AT; sleep 1; ctl drain > /dev/null; wl "game is over|game over" 9 > /dev/null && break; done; sleep 2; shot over; got 30
fi
cp "$LOG" "$A/padvm.log"
bash "$T/stop.sh" > /dev/null 2>&1
say "=== done"
