#!/bin/bash
# PAD-2635 rig proof on Alice's Adventures in Wonderland (root, PAD-Runtime; hidden, muted):
#   DP_ROOT=<rig root> proof_pad2635_aaiw.sh <prepared build> <out dir>
# Two boots: the project's map (the game's lamps in its colours, Tea Party's lamps keep their own ff2000), then the same
# with colour_blind = red_green (the preset shows, the map waits).
set -u
B=$1; OUT=$2; W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/dp_emu; L=$W/tools/spike2_emu/riglock.sh
mkdir -p "$OUT/modes"; rm -f "$OUT"/*.png "$OUT"/modes/*; : > "$OUT/proof.txt"
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$OUT/proof.txt"; }
S=$(bash "$L" take --any PAD-2635 "lamp colors Alice" | sed -n 's/^slot=//p')
[ -n "$S" ] || { say "FAIL: no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=PAD-2635 PAD_HIDDEN=1 PADMODES_DIR=$OUT/modes
. "$T/dppath.sh"
end() { bash "$T/killgame.sh" >/dev/null 2>&1; bash "$L" release "$S" PAD-2635 >/dev/null; }
trap end EXIT
LAMPS=$(python3 -c 'import json,sys; p=json.load(open(sys.argv[1])); r=p["rgb_lamps"]; print(" ".join(sorted(r)[:2]))' "$(ls "$T"/modes/ports/*.json | tail -1)")
cat > "$OUT/modes/tea.mode" <<M
name = Tea Party
title = TEA PARTY
start = inlane_left_rollover
start_count = 1
shots = pop_bumper_top pop_bumper_left pop_bumper_right
points = 10000
seconds = 20
lamps = $LAMPS
lamp_color = ff2000
lamp_blink = 0
M
ctl() { bash "$T/ctl.sh" "$@" >/dev/null; }
LOG=$DP_RIG/root/tmp/pad_vm/rules.log
for leg in map preset; do
    printf "game = Alice's Adventures in Wonderland\nlamp_colours = %s\n" "red 00b4a0, orange 40ff90, yellow ff5aa0, green 8000ff, cyan ff9050, blue ffd000, purple 30c0ff, magenta 60ff20, white ffb060" > "$OUT/modes/title.cfg"
    [ $leg = preset ] && echo "colour_blind = red_green" >> "$OUT/modes/title.cfg"
    bash "$T/killgame.sh" >/dev/null 2>&1; rm -f "$LOG"
    bash "$T/run_game.sh" "$B" 2>&1 | tail -2 | cut -c1-200 | tee -a "$OUT/proof.txt"
    for _ in $(seq 1 60); do grep -q "modes ready" "$LOG" 2>/dev/null && break; sleep 1; done
    grep -q "modes ready" "$LOG" 2>/dev/null || { say "FAIL: the game did not start"; exit 1; }
    sleep 6; bash "$T/shot.sh" "$OUT/${leg}_ready.png" >/dev/null
    for _ in 1 2 3 4; do ctl tap 59; done; sleep 1; ctl tap 54; sleep 6
    st() { grep -o "state [0-9]* up" "$LOG" | tail -1 | cut -d' ' -f2; }
    ctl sw 0 1; sleep 0.7; ctl sw 0 0; sleep 0.3
    for _ in $(seq 1 30); do ctl tap 23; sleep 0.3; [ "$(st)" = 3 ] || break; ctl tap 20; sleep 0.3; done
    sleep 2; ctl tap 8; sleep 3
    cp "$LOG" "$OUT/rules_$leg.log"
    grep -a "lamp colours\|colour-blind\|Tea Party" "$LOG" | cut -c1-190 | head -30 | sed 's/^/    /' | tee -a "$OUT/proof.txt"
    say "RESULT aaiw $leg: map lines $(grep -a -c "lamp colours: .*shown" "$LOG"), own-colour lines $(grep -a -c "keeps the mode's own" "$LOG"), state $(st)"
done
dp_game_alive && say "the game is up" || say "FAIL: the game stopped"
