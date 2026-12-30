#!/bin/bash
# proof_pad2745_pb.sh <vm dir> <out dir> - Practice mode with no custom mode on Queen 2.1G: the menu, the game's own COMBO
# picked and played, the menu back again. Hidden and muted, one slot. As root in PAD-Runtime; <vm dir>: proof_pad2745_pb.py's.
set -u
VMD=$1; O=$2; WHO=PAD-2745
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/pbio_emu; L=$W/tools/spike2_emu/riglock.sh
UPD="/mnt/e/D-drive backup 2026-12-23/Pinball/images/Pinball Brothers/pbq0210G.upd"
mkdir -p "$O"
say() { echo "$(date +%H:%M:%S) $*"; }
S=; for _ in $(seq 120); do S=$(bash "$L" take --any "$WHO" "practice on Queen" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5; done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0
. "$T/pbiopath.sh"; R=$PBIO_RIG; LOG=$R/vm/padvm.log
( while sleep 60; do bash "$L" use "$S" "$WHO" "practice on Queen" > /dev/null 2>&1; done ) & KEEP=$!
trap 'cp "$LOG" "$O/padvm.log"; bash "$T/stop.sh" > /dev/null 2>&1; kill $KEEP; bash "$L" release "$S" "$WHO"' EXIT
ctl() { bash "$T/ctl.sh" "$@" > /dev/null 2>&1; }
tap() { ctl tap "$1"; sleep "${2:-1.3}"; }
shot() { bash "$T/shot.sh" "$O/$1.png" main > /dev/null 2>&1; }
shooter() { bash "$T/ctl.sh" state | grep -qE "['\"]shooter['\"]: (1|[Tt]rue)"; }
seen() { for _ in $(seq "$2"); do grep -aq "$1" "$LOG" && { say "ok   $1"; return 0; }; sleep 0.5; done; say "NOT SEEN: $1"; return 1; }
say "rig $S, booting"
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$O/watch.log" 2>&1
grep -q "running=1\|attract" "$O/watch.log" || { say "the game did not come up"; tail -n 5 "$O/watch.log"; exit 3; }
sleep 5
ctl sw 77 1; ctl sw 78 1; sleep 2; ctl sw 77 0; ctl sw 78 0; sleep 1.5
seen "practice: the menu OPEN" 10; shot pb_menu
for _ in $(seq 25); do grep -aq "modes: practice: COMBO" "$LOG" && break; tap 78 1; done
shot pb_menu_pick
for _ in 1 2 3 4; do tap 82 1.4; done                           # four coins a credit
tap 75 2; seen '"COMBO" picked' 40
for _ in $(seq 60); do shooter && break; sleep 1; done
sleep 2; ctl plunge; sleep 2; tap 4 2
seen "game's \"COMBO\"" 40 && shot pb_playing
seen "with no flipper" 80
for _ in $(seq 20); do grep -aq "practice game is over" "$LOG" && break; shooter && { ctl plunge; sleep 1.5; }; ctl drain; sleep 3; done
seen "the menu OPEN (the practice game is over" 40 && shot pb_menu_again
grep -a "modes: practice\|custom mode" "$LOG" | cut -c1-200 | tail -n 25
say "PROOF DONE"
