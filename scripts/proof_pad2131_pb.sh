#!/bin/bash
# proof_pad2131_pb.sh <vm dir> <out dir> - PAD-2131 Prolonged Competition on Pinball Brothers (Queen 2.1G, the pbio
# rig). Run as root in PAD-Runtime with PAD_SLOT set; hidden and muted. <vm dir>: a padmodes.cfg with handicap (player
# 1 +3), difficulty Extra Hard, Co-op Play and the Prolonged Competition row (competition 1), and a mode two left ramps
# start. Steps: boot (the row reads Off), a 1-player game (the levels count), the operator page (both flipper buttons
# held 5 s in attract) with Prolonged Competition set On, a 2-player game (a competition game: no handicap, Medium, no
# co-op, the game's own tournament flag held), a power cycle keeping the machine's folder (the row is Off again), a
# 1-player game (normal again).
set -u
VMD=$1; OUT=$2
UPD="/mnt/d/Pinball/images/Pinball Brothers/pbq0210G.upd"
T=$(cd "$(dirname "$0")/../tools/pbio_emu" && pwd)
. "$T/pbiopath.sh"; R=$PBIO_RIG
export PAD_VISIBLE=0
mkdir -p "$OUT"
exec > >(tee "$OUT/pb_run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
shooter() { ctl state | python3 -c 'import json,sys; b=json.load(sys.stdin)["balls"]; print(1 if b.get("shooter") else 0)'; }
comp() { grep -a "competition\|co-op: this game\|handicap\|settings page" "$R/vm/padvm.log" | tail -n "$1" | sed 's/^/    /'; }
boot() {     # boot <mode folder> <name>
    bash "$T/stop.sh" > /dev/null 2>&1
    PADVM_DIR=$1 bash "$T/watch.sh" "$UPD" > "$OUT/pb_watch_$2.log" 2>&1
    grep -q "running=1\|attract" "$OUT/pb_watch_$2.log" || { say "the game did not come up ($2)"; tail -5 "$OUT/pb_watch_$2.log"; exit 3; }
    say "booted ($2)"; sleep 8
    grep -a "competition" "$R/vm/padvm.log" | sed 's/^/    /'
}
game() {     # game <players> <name>
    for _ in $(seq 1 $((4 * $1))); do ctl tap 82 > /dev/null; sleep 1.4; done
    sleep 1
    for _ in $(seq 1 "$1"); do ctl tap 75 > /dev/null; sleep 1.5; done
    local n=0
    while :; do
        local got=0
        for _ in $(seq 1 40); do [ "$(shooter)" = 1 ] && { got=1; break; }; sleep 1; done
        [ $got = 1 ] || break
        # the left ramp three times (the mode's start, its count by the levels), then playfield switches and a wait
        # past Queen's ball save before the drain
        ctl plunge > /dev/null; sleep 3; for s in 29 4 29 4 29 4 46 5 14 15; do ctl tap $s > /dev/null; sleep 1; done; sleep 20
        ctl drain > /dev/null; n=$((n + 1)); sleep 8
        [ $n -ge $((3 * $1 + 3)) ] && break
    done
    sleep 6
    say "game $2: $n balls drained"
    comp 12
}
boot "$VMD" first
game 1 normal
say "the operator page: hold both flipper buttons 5 s, LEFT to the Prolonged Competition row, RIGHT to set it On"
ctl sw 77 1 > /dev/null; ctl sw 78 1 > /dev/null; sleep 5.6; ctl sw 77 0 > /dev/null; ctl sw 78 0 > /dev/null; sleep 1
for _ in 1 2 3 4 5 6; do ctl tap 77 > /dev/null; sleep 1.2; done
ctl tap 78 > /dev/null; sleep 1.5
bash "$T/shot.sh" "$OUT/pb_page_competition.png" main > /dev/null 2>&1
ctl sw 77 1 > /dev/null; ctl sw 78 1 > /dev/null; sleep 0.4; ctl sw 77 0 > /dev/null; ctl sw 78 0 > /dev/null; sleep 4
comp 6
say "pad_settings.cfg: $(grep competition "$R/vm/pad_settings.cfg")"
game 2 competition
rm -rf "$OUT/vm_kept"; cp -r "$R/vm" "$OUT/vm_kept"; chmod -R a+rwX "$OUT/vm_kept"
cp "$R/vm/padvm.log" "$OUT/pb_padvm_first.log"
say "power cycle, the machine's folder kept"
boot "$OUT/vm_kept" second
say "pad_settings.cfg: $(grep competition "$R/vm/pad_settings.cfg")"
game 1 after
cp "$R/vm/padvm.log" "$OUT/pb_padvm_second.log"
bash "$T/stop.sh" > /dev/null 2>&1
say "PROOF DONE"
