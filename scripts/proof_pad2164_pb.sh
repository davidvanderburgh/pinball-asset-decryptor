#!/bin/bash
# proof_pad2164_pb.sh <vm dir> <out dir> [<update>] - PAD-2164 Inactivity Pauses Timers on Pinball Brothers (the pbio
# rig). Run as root in PAD-Runtime with PAD_SLOT set; hidden and muted. <vm dir>: a padmodes.cfg with idle_pause 1 and
# Ramp Frenzy (two passes of a ramp start it, 30 s). Queen, Alien or Predator, by the update's name. Steps, the row On (its default):
#   A. a game: plunge, two left ramps (the mode's clock starts), then 45 s with no switch: the log says the timers
#      paused, the mode is still running; a playfield switch resumes them and the mode's clock runs out later.
#   B. the next ball: plunge, 40 s with no switch, drain: the game's own ball saver waited too, so the ball comes back
#      (no new "ball N" line).
#   C. the operator page shot, then a power cycle with pad_settings.cfg's idle_pause = off: the same 40 s and drain
#      lose the ball and nothing is paused.
set -u
VMD=$1; OUT=$2
UPD=${3:-"/mnt/d/Pinball/images/Pinball Brothers/pbq0210G.upd"}
case "$(basename "$UPD")" in      # Predator runs on the FAST rig (tools/pb_emu), the others on tools/pbio_emu
    pbpp_*) T=$(cd "$(dirname "$0")/../tools/pb_emu" && pwd); . "$T/pbpath.sh"; R=$PB_RIG ;;
    *) T=$(cd "$(dirname "$0")/../tools/pbio_emu" && pwd); . "$T/pbiopath.sh"; R=$PBIO_RIG ;;
esac
# each title's switches (numbers from tools/pb_modes/ports/<title>.json): COIN, START, RAMP (one pass of the ramp that
# starts the 30 s mode: its enter and made switches), PLAY (a playfield switch), the two flipper buttons
case "$(basename "$UPD")" in
    pbap*) COIN=82; START=75; RAMP="55"; PLAY=39; LF=77; RF=78 ;;     # Alien: right_ramp_made, left_sling
    pbpp*) COIN=5; START=10; RAMP="88 89"; PLAY=35; LF=8; RF=16 ;;     # Predator: left_ramp_entry/made, left_sling
    *) COIN=82; START=75; RAMP="29 4"; PLAY=14; LF=77; RF=78 ;;        # Queen: left_ramp_enter/made, right_pop_bumper
esac
export PAD_VISIBLE=0
mkdir -p "$OUT"
exec > >(tee "$OUT/pb_run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
LOGN=0
mark() { LOGN=$(wc -l < "$R/vm/padvm.log"); }
since() { tail -n +$((LOGN + 1)) "$R/vm/padvm.log" | grep -a "idle_pause\|modes: ball \|Ramp Frenzy\|RAMP FRENZY\|mode .*\(start\|end\|time\)" | sed 's/^/    /'; }
shooter() { ctl state | python3 -c 'import json,sys; b=json.load(sys.stdin)["balls"]; print(1 if b.get("shooter") else 0)'; }
wait_shooter() { for _ in $(seq 1 40); do [ "$(shooter)" = 1 ] && return 0; sleep 1; done; return 1; }
boot() {     # boot <mode folder> <name>
    bash "$T/stop.sh" > /dev/null 2>&1
    PADVM_DIR=$1 bash "$T/watch.sh" "$UPD" > "$OUT/pb_watch_$2.log" 2>&1
    grep -q "running=1\|attract" "$OUT/pb_watch_$2.log" || { say "the game did not come up ($2)"; tail -5 "$OUT/pb_watch_$2.log"; exit 3; }
    say "booted ($2)"; sleep 8; grep -a "timer_lock" "$R/vm/padvm.log" | tail -2 | sed "s/^/    /"
    mark
}
start() { for _ in 1 2 3 4; do ctl tap $COIN > /dev/null; sleep 1.4; done; sleep 1; ctl tap $START > /dev/null; sleep 2; }
newball() { tail -n +$((LOGN + 1)) "$R/vm/padvm.log" | grep -aq "modes: ball "; }
play() { for _ in $(seq 1 "$1"); do ctl tap $PLAY > /dev/null; sleep 2; done; }     # play <n>: a switch every 2 s
finish_ball() {    # drain until the next ball comes (a saved ball is played on past its saver first)
    for _ in 1 2 3 4; do
        ctl drain > /dev/null; sleep 8
        newball && return 0
        [ "$(shooter)" = 1 ] && { ctl plunge > /dev/null; sleep 2; }
        play 15
    done
}
idle_drain() {     # idle_drain <name>: plunge, one playfield switch (a FreeWPC game serves again a ball that never
                   # reached the playfield), 40 s with no switch, drain
    wait_shooter || { say "no ball in the shooter lane ($1)"; return; }
    mark; ctl plunge > /dev/null; sleep 2; for x in $RAMP; do ctl tap $x > /dev/null; sleep 1; done; say "$1: plunged, one ramp pass, now 40 s with no switch"
    sleep 40
    ctl drain > /dev/null; say "$1: drained"; sleep 8
    since
    if newball; then say "$1: RESULT the ball was lost (a new ball)"
    else say "$1: RESULT the ball was saved (no new ball)"; fi
}

boot "$VMD" on
start
wait_shooter || { say "no ball"; exit 4; }
mark
ctl plunge > /dev/null; sleep 3
for s in $RAMP $RAMP; do ctl tap $s > /dev/null; sleep 1; done
say "A: Ramp Frenzy should run now (30 s); 45 s with no switch"
sleep 45
say "A: 45 s later"; since
mark; say "A: a playfield switch every 2 s for 40 s"; play 20
say "A: 40 s of play later"; since
mark; finish_ball; since
idle_drain B-on
rm -rf "$OUT/vm_kept"; cp -r "$R/vm" "$OUT/vm_kept"; chmod -R a+rwX "$OUT/vm_kept"
cp "$R/vm/padvm.log" "$OUT/pb_padvm_on.log"

say "C: the operator page (both flipper buttons held 5 s in attract)"
bash "$T/stop.sh" > /dev/null 2>&1
boot "$OUT/vm_kept" page
ctl sw $LF 1 > /dev/null; ctl sw $RF 1 > /dev/null; sleep 5.6; ctl sw $LF 0 > /dev/null; ctl sw $RF 0 > /dev/null; sleep 1.5
# the left button moves down a row, the right one changes it: the four handicaps and the difficulty come first
for _ in 1 2 3 4 5; do ctl tap $LF > /dev/null; sleep 0.6; done
ctl tap $RF > /dev/null; sleep 1
bash "$T/shot.sh" "$OUT/pb_page_idle_pause.png" main > /dev/null 2>&1
ctl sw $LF 1 > /dev/null; ctl sw $RF 1 > /dev/null; sleep 0.4; ctl sw $LF 0 > /dev/null; ctl sw $RF 0 > /dev/null; sleep 3
grep -a "settings page" "$R/vm/padvm.log" | tail -3 | sed 's/^/    /'
say "pad_settings.cfg now: $(grep idle_pause "$R/vm/pad_settings.cfg" 2>/dev/null)"

grep -q "^idle_pause = off" "$R/vm/pad_settings.cfg" || { say "FAIL the page did not set the row Off"; exit 5; }
say "C: power cycle with the row Off (the file the page saved)"
cp "$R/vm/pad_settings.cfg" "$OUT/vm_kept/pad_settings.cfg"
boot "$OUT/vm_kept" off
start
idle_drain C-off
idle_drain C-off-again
cp "$R/vm/padvm.log" "$OUT/pb_padvm_off.log"
bash "$T/stop.sh" > /dev/null 2>&1
say "PROOF DONE"
