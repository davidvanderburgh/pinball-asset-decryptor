#!/bin/bash
# proof_pad2133_pb.sh <vm dir> <out dir> - PAD-2133 saved progress on Pinball Brothers (Queen 2.1G, the pbio rig).
# Run as root in PAD-Runtime with PAD_SLOT / PAD_LABEL set; hidden and muted. <vm dir>: a padmodes.cfg whose mode
# adds the player's number to "drains" (saved, each player's: a ball credited to the wrong player shows), and 1 to
# "total" (saved_all) and "this run" (mode), at each ball's end.
# Steps: boot (a new machine: SAVED PROGRESS reads Clear, so the store starts empty), a 2-player game, a 1-player
# game, a power cycle keeping the machine's folder, a 1-player game, SAVED PROGRESS set to Clear on the operator page
# (both flipper buttons held 5 s in attract), a 1-player game. The store is printed after each step.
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
store() { say "store: $(tr '\n' ';' < "$R/vm/pad_saved.progress" 2>/dev/null || echo '(none)')"; }
boot() {     # boot <mode folder> <name>
    bash "$T/stop.sh" > /dev/null 2>&1
    PADVM_DIR=$1 bash "$T/watch.sh" "$UPD" > "$OUT/pb_watch_$2.log" 2>&1
    grep -q "running=1\|attract" "$OUT/pb_watch_$2.log" || { say "the game did not come up ($2)"; tail -5 "$OUT/pb_watch_$2.log"; exit 3; }
    say "booted ($2)"; sleep 8
    grep "saved progress" "$R/vm/padvm.log" | sed 's/^/    /'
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
        # the song select takes both flippers; then playfield switches (Queen's ball save gives back a ball that
        # drains untouched) and a wait past the save before the drain
        ctl plunge > /dev/null; sleep 3; for s in 46 5 14 15 25 49; do ctl tap $s > /dev/null; sleep 1; done; sleep 20
        ctl drain > /dev/null; n=$((n + 1)); sleep 8
        [ $n -ge $((4 * $1 + 4)) ] && break
    done
    sleep 6
    say "game $2: $n balls drained, $(grep -c 'a ball ended' "$R/vm/padvm.log") ball ends so far"
    store
}
boot "$VMD" first
store
game 2 one
game 1 two
rm -rf "$OUT/vm_kept"; cp -r "$R/vm" "$OUT/vm_kept"; chmod -R a+rwX "$OUT/vm_kept"
cp "$R/vm/padvm.log" "$OUT/pb_padvm_first.log"
say "power cycle, the machine's folder kept"
boot "$OUT/vm_kept" second
game 1 three
say "the operator page: hold both flipper buttons 5 s"
ctl sw 77 1 > /dev/null; ctl sw 78 1 > /dev/null; sleep 5.6; ctl sw 77 0 > /dev/null; ctl sw 78 0 > /dev/null; sleep 1
ctl tap 78 > /dev/null; sleep 1.5
bash "$T/shot.sh" "$OUT/pb_page_clear.png" main > /dev/null 2>&1
ctl sw 77 1 > /dev/null; ctl sw 78 1 > /dev/null; sleep 0.4; ctl sw 77 0 > /dev/null; ctl sw 78 0 > /dev/null; sleep 4
grep "settings page\|saved progress" "$R/vm/padvm.log" | tail -6 | sed 's/^/    /'
store
game 1 four
cp "$R/vm/padvm.log" "$OUT/pb_padvm_second.log"
grep "saved progress\|settings page" "$R/vm/padvm.log" | sed 's/^/    /'
say "pad_settings.cfg: $(grep saved "$R/vm/pad_settings.cfg")"
bash "$T/stop.sh" > /dev/null 2>&1
say "PROOF DONE"
