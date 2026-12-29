#!/bin/bash
# PAD-2621 rig proof on Alice's Adventures in Wonderland (root, PAD-Runtime; hidden, muted):
#   DP_ROOT=<rig root> proof_pad2621.sh <prepared build> <out dir> <trace library> star|guard|solo
# star: player 1 steps to THE STAR and takes it with both flippers (points doubled, filmed); player 2 launches on THE
# CLOCK (a 20 s mode lasts 25), then the award cards.  guard: player 1 takes THE GUARD (10 s more on the game's own ball
# save), player 2 THE ACE (3 shots, not 4).  solo: no list for one player; a second joins, and 20 s later it is taken.
set -u
B=$1; OUT=$2/$4; SCEN=$4; W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/dp_emu; L=$W/tools/spike2_emu/riglock.sh
ME=PAD-2621-$SCEN
mkdir -p "$OUT/modes"; rm -f "$OUT"/*.png "$OUT"/*.mp4 "$OUT"/modes/*; : > "$OUT/proof.txt"
say() { echo "$(date +%H:%M:%S) $SCEN: $*" | tee -a "$OUT/proof.txt"; }
S=$(bash "$L" take --any "$ME" "Alice characters $SCEN" | sed -n 's/^slot=//p')
[ -n "$S" ] || { say "FAIL: no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$ME PAD_HIDDEN=1 PADMODES_DIR=$OUT/modes PADMODES_LIB=$3
. "$T/dppath.sh"
end() { bash "$T/killgame.sh" >/dev/null 2>&1; for _ in 1 2 3 4 5; do bash "$L" release "$S" "$ME" >/dev/null 2>&1 && break; sleep 1; done; }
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
awards = points, mode_points: TEA PARTY POINTS
characters = on
M
LEFT=53; RIGHT=50                                    # the flippers, by the rig's own rows (switches.json)
ctl() { bash "$T/ctl.sh" "$@" >/dev/null; }
shot() { bash "$T/shot.sh" "$OUT/$1.png" >/dev/null; }
LOG=$DP_RIG/root/tmp/pad_vm/rules.log
bash "$T/run_game.sh" "$B" 2>&1 | tail -2 | tee -a "$OUT/proof.txt"
for _ in $(seq 1 40); do grep -q "modes ready" "$LOG" 2>/dev/null && break; sleep 1; done
grep -q "modes ready" "$LOG" 2>/dev/null || { say "FAIL: the game did not start"; exit 1; }
sleep 6; for _ in 1 2 3 4; do ctl tap 59; done; sleep 1
st() { grep -o "state [0-9]* up [0-9]* count [0-9]* ball [0-9]*" "$LOG" | tail -1; }
await() { for _ in $(seq 1 $(($2 * 5))); do case " $1 " in *" $(st | cut -d' ' -f2) "*) return 0;; esac; sleep 0.2; done; say "FAIL: no state $1: $(st)"; return 1; }
heard() { for _ in $(seq 1 $(($2 * 5))); do grep -q "$1" "$LOG" && { say "ok: $(grep -o "$1.*" "$LOG" | tail -1)"; return 0; }; sleep 0.2; done; say "FAIL: not in the log: $1"; return 1; }
launch() { ctl sw 0 1; sleep 0.7; ctl sw 0 0; sleep 0.3
    for _ in $(seq 1 30); do ctl tap 23; sleep 0.3; [ "$(st | cut -d' ' -f2)" = 3 ] || break; ctl tap 20; sleep 0.3; done; await "4 8" 3; }
both() { ctl sw $LEFT 1; ctl sw $RIGHT 1; sleep 0.25; ctl sw $LEFT 0; ctl sw $RIGHT 0; }
tea() { ctl tap 8; sleep 0.5; for k in $(seq 1 $1); do ctl tap $((43 + k % 3)); sleep 0.5; done; }
drain() { for _ in $(seq 1 45); do grep -o "out [0-9-]* save [0-9]" "$LOG" | tail -1 | grep -q "save 1" || break; sleep 1; done
    ctl tap 6 700; for _ in $(seq 1 40); do case "$(st | cut -d' ' -f2)" in 4|10) sleep 0.2;; *) break;; esac; done; }
ctl tap 54; await 3 12
if [ $SCEN = solo ]; then
    sleep 5; grep -q "characters:" "$LOG" && say "FAIL: a list for one player" || say "ok: one player, no list"
    shot one-player; ctl tap 54; heard "player 1 picks from" 6; sleep 1; shot joined
    heard "player 1 is THE CLOCK, more_time (time is up)" 25; sleep 0.5; shot timed-out
else
    ctl tap 54; heard "player 1 picks from" 6; sleep 1; shot list
fi
if [ $SCEN = star ]; then
    ffmpeg -loglevel error -y -f x11grab -framerate 20 -video_size 1366x768 -i "$(cat "$DP_RIG/display")+0,0" -t 9 -c:v libx264 -qp 12 "$OUT/pick.mp4" &
    sleep 1.5; ctl tap $RIGHT; sleep 1.1; ctl tap $RIGHT; sleep 1.1; ctl tap $LEFT; sleep 1.1; ctl tap $RIGHT; sleep 1; both; wait %1
    heard "player 1 is THE STAR, double_points (both flippers)" 3; launch
    tea 2; shot star-mode; ctl tap 43; sleep 0.4; ctl tap 44; sleep 0.5; shot star-total; heard "Tea Party ended (complete): 580000 points" 3
    drain; await 3 25; heard "player 2 picks from THE CLOCK, THE ACE, THE GUARD" 5; sleep 0.7; shot list2; launch
    heard "player 2 is THE CLOCK, more_time (launched)" 3; tea 1; shot clock-mode; heard "Tea Party started (.*): 25 s, 4 shots" 3
    drain
    for ball in 3 4 5 6; do                                     # the later balls: tilted, so the game ends soon
        for _ in $(seq 1 60); do case "$(st | cut -d' ' -f2)" in 4|5|10) sleep 0.3;; *) break;; esac
            [ "$(st | cut -d' ' -f2)" = 4 ] && ctl tap 55 200; done
        [ "$(st | cut -d' ' -f2)" = 3 ] || break
        launch || break; done
    [ "$(grep -c "picks from" "$LOG")" = 2 ] && say "ok: each player picked once" || say "FAIL: picked again"
    heard "award card 1 of 2" 25; sleep 0.6; shot award1; heard "award card 2 of 2" 8; sleep 0.6; shot award2
elif [ $SCEN = guard ]; then
    ctl tap $LEFT; sleep 0.4; both; heard "player 1 is THE GUARD, ball_save (both flippers)" 3; launch
    heard "ball save: player 1's is" 6; drain; await 3 25; heard "player 2 picks from THE CLOCK, THE ACE, THE STAR" 5
    ctl tap $RIGHT; sleep 0.4; both; heard "player 2 is THE ACE, fewer_shots" 3; sleep 0.4; shot ace; launch
    tea 3; heard "Tea Party started (.*): 20 s, 3 shots" 3; heard "Tea Party ended (complete): 280000 points" 3
    grep -q "ball save: player 2" "$LOG" && say "FAIL: player 2's save changed" || say "ok: player 2's own ball save is untouched"
fi
cp "$LOG" "$OUT/rules.log"; grep -a "exit:" "$DP_RIG/rig.log" | tee -a "$OUT/proof.txt"
dp_game_alive && say "ok: the game is up" || say "FAIL: the game stopped"
