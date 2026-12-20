#!/bin/bash
# proof_pad2164_pb.sh <vm dir> <out dir> [<update>] - PAD-2164 Inactivity Pauses Timers on Pinball Brothers (the pbio
# rig). Run as root in PAD-Runtime with PAD_SLOT set; hidden and muted. <vm dir>: a padmodes.cfg with idle_pause 1 and
# Ramp Frenzy (two left ramps start it, 30 s). Steps, the row On (its default):
#   A. a game: plunge, two left ramps (the mode's clock starts), then 45 s with no switch: the log says the timers
#      paused, the mode is still running; a playfield switch resumes them and the mode's clock runs out later.
#   B. the next ball: plunge, 40 s with no switch, drain: the game's own ball saver waited too, so the ball comes back
#      (no new "ball N" line).
#   C. the operator page shot, then a power cycle with pad_settings.cfg's idle_pause = off: the same 40 s and drain
#      lose the ball and nothing is paused.
set -u
VMD=$1; OUT=$2
UPD=${3:-"/mnt/d/Pinball/images/Pinball Brothers/pbq0210G.upd"}
T=$(cd "$(dirname "$0")/../tools/pbio_emu" && pwd)
. "$T/pbiopath.sh"; R=$PBIO_RIG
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
    say "booted ($2)"; sleep 8
    mark
}
start() { for _ in 1 2 3 4; do ctl tap 82 > /dev/null; sleep 1.4; done; sleep 1; ctl tap 75 > /dev/null; sleep 2; }
newball() { tail -n +$((LOGN + 1)) "$R/vm/padvm.log" | grep -aq "modes: ball "; }
play() { for _ in $(seq 1 "$1"); do ctl tap 14 > /dev/null; sleep 2; done; }     # play <n>: a switch every 2 s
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
    mark; ctl plunge > /dev/null; sleep 2; ctl tap 29 > /dev/null; sleep 1; ctl tap 4 > /dev/null; say "$1: plunged, one left ramp, now 40 s with no switch"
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
for s in 29 4 29 4; do ctl tap $s > /dev/null; sleep 1; done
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
ctl sw 77 1 > /dev/null; ctl sw 78 1 > /dev/null; sleep 5.6; ctl sw 77 0 > /dev/null; ctl sw 78 0 > /dev/null; sleep 1.5
bash "$T/shot.sh" "$OUT/pb_page_idle_pause.png" main > /dev/null 2>&1
ctl sw 77 1 > /dev/null; ctl sw 78 1 > /dev/null; sleep 0.4; ctl sw 77 0 > /dev/null; ctl sw 78 0 > /dev/null; sleep 3
grep -a "settings page" "$R/vm/padvm.log" | tail -3 | sed 's/^/    /'
say "pad_settings.cfg now: $(grep idle_pause "$R/vm/pad_settings.cfg" 2>/dev/null)"

say "C: power cycle with the row Off"
sed -i '/^idle_pause/d' "$OUT/vm_kept/pad_settings.cfg" 2>/dev/null
echo "idle_pause = off" >> "$OUT/vm_kept/pad_settings.cfg"
boot "$OUT/vm_kept" off
start
idle_drain C-off
idle_drain C-off-again
cp "$R/vm/padvm.log" "$OUT/pb_padvm_off.log"
bash "$T/stop.sh" > /dev/null 2>&1
say "PROOF DONE"
