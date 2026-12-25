#!/bin/bash
# PAD-2358: a Barrels of Fun video mode played in Labyrinth on one rig slot (hidden, muted): the ball sits in the
# village scoop, no coil may fire until the play's end, then the scoop kicks it out and the game goes on.
# Overlay: proof_pad2358_video.py's. Needs BOF_KEYS in the environment.
set -u
P=/mnt/c/Users/david/Documents/development/pad-triage/work
W=$P/tickets/PAD-2358
A=$P/artifacts/PAD-2358/rig
L=$W/tools/spike2_emu/riglock.sh
T=$W/tools/bof_emu
WHO=PAD-2358
PROOF=$A/labvm_proof.txt
UPD="/mnt/e/D-drive backup 2026-12-23/Pinball/images/BoF/lab.fun"
PORT=$T/modes/ports/labyrinth-2026.01.30.json
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$PROOF"; }
S=
for k in $(seq 1 120); do
    S=$(bash "$L" take --any "$WHO" "Labyrinth video mode" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 15
done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 BOF_TITLE=labyrinth BOFHW_COILS=1 BOF_PAD_OVERLAY=$A/labvm/pad
. "$T/bofpath.sh"
LOG=$BOF_RIG/pad/pad_modes.log
( while sleep 60; do bash "$L" use "$S" "$WHO" "Labyrinth video mode" >/dev/null 2>&1 || true; done ) &
KEEP=$!
cleanup() {
    cp "$LOG" "$A/labvm_game.log" 2>/dev/null; cp "$HW" "$A/labvm_hw.log" 2>/dev/null
    bash "$T/killgame.sh" >/dev/null 2>&1; bash "$T/stop.sh" >/dev/null 2>&1
    kill $KEEP 2>/dev/null; bash "$L" release "$S" "$WHO" >/dev/null 2>&1
}
HW=
trap cleanup EXIT
: > "$PROOF"
say "=== Labyrinth video mode, slot $S"
timeout 1500 bash "$T/watch.sh" "$UPD" > "$A/labvm_boot.out" 2>&1; rc=$?
say "watch.sh rc=$rc"; [ $rc = 0 ] || { tail -3 "$A/labvm_boot.out" | tee -a "$PROOF"; exit 3; }
HW=$BOF_RIG/hw/bofhw.log; say "coil record: $HW"
n() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["switch_ids"][sys.argv[2]])' "$PORT" "$1"; }
ctl() { bash "$T/ctl.sh" "$@" >/dev/null 2>&1; }
wl() { local i; for i in $(seq 1 "$2"); do grep -a -q -E "$1" "$LOG" 2>/dev/null && return 0; sleep 1; done; say "NOT SEEN in $2 s: $1"; return 1; }
# the commands that fire or hold a coil, between two lines of the record (a rule set or turned off is not one)
coils() { sed -n "$1,$2p" "$HW" | grep -a -E 'NET <- (TL|DL):' | sort | uniq -c | sed 's/^/    /' | tee -a "$PROOF"; }
hl() { wc -l < "$HW"; }
wl 'joined' 200; sleep 15
ctl tap "$(n coin_1)" 150; sleep 1; ctl tap "$(n start)" 200
wl 'ball_start' 60; sleep 8
ctl tap "$(n launch)" 200; sleep 1; ctl plunge; sleep 3
ctl tap "$(n sling_left)" 80; sleep 3
B0=$(hl); say "=== before: commands while the ball was served"; coils 1 "$B0"
B1=$(hl); say "=== the ball goes into the village scoop"
ctl sw "$(n scoop_village)" 1
wl 'vm goblin_dash: begins' 20; B2=$(hl); sleep 4
bash "$T/shot.sh" "$A/labvm_play1.png" >/dev/null 2>&1
# a play that never presses loses; press now and then so it is a real play
for k in $(seq 1 60); do
    grep -a -q 'vm goblin_dash: END' "$LOG" && break
    ctl tap "$(n flipper_button_lr)" 150; sleep 1; ctl tap "$(n flipper_button_ll)" 150; sleep 1.5
    [ "$k" = 6 ] && bash "$T/shot.sh" "$A/labvm_play2.png" >/dev/null 2>&1
done
if ! grep -a -q 'vm goblin_dash: END' "$LOG"; then wl 'vm goblin_dash: END' 200; fi
wl 'vm goblin_dash: ended' 30
E1=$(hl); say "=== coil commands from the play's start to its end"; coils "$B2" "$E1"
ctl sw "$(n scoop_village)" 0
sleep 8; E2=$(hl); say "=== after the play"; coils "$((E1+1))" "$E2"
bash "$T/shot.sh" "$A/labvm_after.png" >/dev/null 2>&1
grep -a -E 'vm goblin|Goblin|rror' "$LOG" | tail -40 | cut -c1-420 | sed 's/^/    log: /' | tee -a "$PROOF"
say "=== the ball drains: the next is served"
D0=$(hl); for k in 1 2 3; do ctl tap "$(n tilt)" 200; sleep 4.5; done; sleep 3; ctl drain
for k in $(seq 1 60); do [ "$(grep -a -c 'ball_started (' "$LOG")" -ge 2 ] && break; sleep 1; [ $((k % 15)) = 0 ] && ctl drain; done
say "ball starts seen: $(grep -a -c 'ball_started (' "$LOG"), $k s after the drain"
coils "$((D0+1))" "$(hl)"
grep -a -E 'ball_start|ball_end' "$LOG" | tail -4 | sed 's/^/    log: /' | tee -a "$PROOF"
bash "$T/shot.sh" "$A/labvm_ball2.png" >/dev/null 2>&1
say "=== done"
