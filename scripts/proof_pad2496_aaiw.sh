#!/bin/bash
# PAD-2496 rig proof on Alice's Adventures in Wonderland (root, PAD-Runtime; hidden, muted):
#   DP_ROOT=<rig root> proof_pad2496_aaiw.sh <prepared build> <out dir> [trace library]
# A two-player co-op game: player 1's handicap makes the game's own ball save longer and player 2's shorter, each wins or
# starts modes, and the award cards come up once the game is over.  Photos are there to be looked at.
set -u
B=$1; OUT=$2; W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/dp_emu; L=$W/tools/spike2_emu/riglock.sh
mkdir -p "$OUT/modes"; rm -f "$OUT"/*.png "$OUT"/modes/*; : > "$OUT/proof.txt"
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$OUT/proof.txt"; }
S=$(bash "$L" take --any PAD-2496 "awards Alice" | sed -n 's/^slot=//p')
[ -n "$S" ] || { say "FAIL: no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=PAD-2496 PAD_HIDDEN=1 PADMODES_DIR=$OUT/modes
[ -n "${3:-}" ] && export PADMODES_LIB=$3
. "$T/dppath.sh"
end() { bash "$T/killgame.sh" >/dev/null 2>&1; bash "$L" release "$S" PAD-2496 >/dev/null; }
trap end EXIT
cat > "$OUT/modes/tea.mode" <<'M'
name = Tea Party
title = TEA PARTY
start = inlane_left_rollover
start_count = 1
shots = pop_bumper_top pop_bumper_left pop_bumper_right
points = 10000
seconds = 20
complete = 4
complete_points = 250000
M
cat > "$OUT/modes/title.cfg" <<'M'
game = Alice's Adventures in Wonderland
coop = coop
handicap = 2 -2
handicap_levels = 60 75 90 110 150 175
handicap_ball_save = -12 -8 -4 4 10 15
awards = points, mode_points: TEA PARTY POINTS, modes_won, modes_started, longest_ball
M
[ -n "${COOP:-}" ] && sed -i "s/^coop = .*/coop = $COOP/" "$OUT/modes/title.cfg"
ctl() { bash "$T/ctl.sh" "$@" >/dev/null; }
LOG=$DP_RIG/root/tmp/pad_vm/rules.log
bash "$T/run_game.sh" "$B" 2>&1 | tail -2 | tee -a "$OUT/proof.txt"
for _ in $(seq 1 40); do grep -q "modes ready" "$LOG" 2>/dev/null && break; sleep 1; done
grep -q "modes ready" "$LOG" 2>/dev/null || { say "FAIL: the game did not start"; exit 1; }
sleep 6; for _ in 1 2 3 4; do ctl tap 59; done; sleep 1; ctl tap 54; sleep 3; ctl tap 54; sleep 2
state() { grep -o "state [0-9]* up [0-9]* count [0-9]* ball [0-9]* of [0-9]* out [0-9-]* save [0-9]" "$LOG" | tail -1; }
say "started: $(state)"
st() { state | cut -d' ' -f2; }
await() { for _ in $(seq 1 $(($2 * 5))); do case " $1 " in *" $(st) "*) return 0;; esac; sleep 0.2; done; say "FAIL: no state $1: $(state)"; return 1; }
for ball in $(seq 1 ${BALLS:-6}); do
    await 3 12 || break
    ctl sw 0 1; sleep 0.7; ctl sw 0 0; sleep 0.3            # in the lane, launched
    for _ in $(seq 1 30); do ctl tap 23; sleep 0.3; [ "$(st)" = 3 ] || break; ctl tap 20; sleep 0.3; done
    await "4 8" 2 || break
    if [ $ball -gt 2 ]; then                                         # the later balls: tilted, so the game ends soon
        for _ in 1 2 3 4 5 6; do [ "$(st)" = 4 ] && ctl tap 55 200; sleep 0.6; done
    else
        ctl tap 8; sleep 0.4
        n=2; [ $ball = 1 ] && n=5
        for k in $(seq 1 $n); do ctl tap $((43 + k % 3)); sleep 0.4; done
        [ $ball = 1 ] && bash "$T/shot.sh" "$OUT/mode.png" >/dev/null
        for _ in $(seq 1 45); do state | grep -q "save 1" || break; sleep 1; done
        [ $ball = 1 ] && sleep 2
    fi
    say "ball $ball: $(state)"
    ctl tap 6 700; for _ in $(seq 1 30); do [ "$(st)" = 4 ] || [ "$(st)" = 10 ] || break; sleep 0.2; done
done
await "2 6 7 9 11 1" 12
say "over: $(state)"
for k in $(seq 1 16); do bash "$T/shot.sh" "$OUT/end$(printf %02d $k).png" >/dev/null; sleep 0.8; done
cp "$LOG" "$OUT/rules.log"; grep -a "exit:" "$DP_RIG/rig.log" | tee -a "$OUT/proof.txt"
dp_game_alive && say "the game is up" || say "FAIL: the game stopped"
grep -h "ball save: \|co-op\|Tea Party\|game st\|title.cfg" "$LOG" | tee -a "$OUT/proof.txt" | tail -40
