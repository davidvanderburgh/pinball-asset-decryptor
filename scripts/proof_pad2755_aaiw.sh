#!/bin/bash
# PAD-2755 rig proof on Alice's Adventures in Wonderland (root, PAD-Runtime; hidden, muted):
#   DP_ROOT=<rig root> proof_pad2755_aaiw.sh <prepared build> <out dir> <trace library> play|only|off|absent|week|restart
# A whole game: each player's first ball is played (the modes, then a drain), the later balls are tilted.
set -u
B=$1; OUT=$2/$4; SCEN=$4; W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/dp_emu; L=$W/tools/spike2_emu/riglock.sh
ME=PAD-2755-$SCEN
rm -rf "$OUT"; mkdir -p "$OUT"; : > "$OUT/proof.txt"
say() { echo "$(date +%H:%M:%S) $SCEN: $*" | tee -a "$OUT/proof.txt"; }
S=
for _ in $(seq 1 60); do S=$(bash "$L" take --any "$ME" "Alice score feed $SCEN" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 8; done
[ -n "$S" ] || { say "FAIL: no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$ME PAD_HIDDEN=1 PADMODES_DIR=$OUT/modes PADMODES_LIB=$3
. "$T/dppath.sh"
PORT=$((18750 + S)); SRV=
end() { [ -n "$SRV" ] && kill "$SRV" 2>/dev/null; bash "$T/killgame.sh" >/dev/null 2>&1
    for _ in 1 2 3 4 5; do bash "$L" release "$S" "$ME" >/dev/null 2>&1 && break; sleep 1; done; }
trap end EXIT
python3 "$W/scripts/proof_pad2755_stage.py" "$SCEN" "$OUT" "$PORT" || { say "FAIL: no modes' folder"; exit 1; }
case $SCEN in
    absent) ;;
    week) python3 "$W/scripts/proof_pad2604_server.py" "$OUT" "$PORT" "$OUT/none" "$OUT/state.json" > "$OUT/server.txt" 2>&1 & SRV=$!;;
    *) python3 "$W/scripts/proof_pad2750_server.py" "$PORT" "$OUT" > "$OUT/server.txt" 2>&1 & SRV=$!;;
esac
ctl() { bash "$T/ctl.sh" "$@" >/dev/null; }
shot() { bash "$T/shot.sh" "$OUT/$1.png" >/dev/null; }
LOG=$DP_RIG/root/tmp/pad_vm/rules.log; FEED=$DP_RIG/root/tmp/pad_vm/feed.log
bash "$T/run_game.sh" "$B" 2>&1 | tail -2 | tee -a "$OUT/proof.txt"
for _ in $(seq 1 60); do grep -q "modes ready" "$LOG" 2>/dev/null && break; sleep 1; done
grep -q "modes ready" "$LOG" 2>/dev/null || { say "FAIL: the game did not start"; exit 1; }
sleep 6; for _ in 1 2 3 4; do ctl tap 59; done; sleep 1
st() { grep -o "state [0-9]* up [0-9]* count [0-9]* ball [0-9]*" "$LOG" | tail -1; }
now() { st | cut -d' ' -f2; }
await() { for _ in $(seq 1 $(($2 * 5))); do case " $1 " in *" $(now) "*) return 0;; esac; sleep 0.2; done; say "FAIL: no state $1: $(st)"; return 1; }
launch() { ctl sw 0 1; sleep 0.7; ctl sw 0 0; sleep 0.3
    for _ in $(seq 1 30); do ctl tap 23; sleep 0.3; [ "$(now)" = 3 ] || break; ctl tap 20; sleep 0.3; done; await "4 8" 3; }
drain() { for _ in $(seq 1 45); do grep -o "out [0-9-]* save [0-9]" "$LOG" | tail -1 | grep -q "save 1" || break; sleep 1; done
    for _ in 1 2 3; do                                                      # a ball the game gives back is drained again
        ctl tap 6 700; for _ in $(seq 1 40); do case "$(now)" in 4|10) sleep 0.2;; *) return;; esac; done; done
    say "the ball would not drain: tilted"; for _ in 1 2 3 4 5 6; do [ "$(now)" = 4 ] && ctl tap 55 200; sleep 0.3; done; }
pops() { for k in $(seq 1 $1); do ctl tap $((43 + k % 3)); sleep 0.4; done; }
ctl tap 54; await 3 12 || { shot stuck; exit 1; }
P=2; [ $SCEN = play ] && { sleep 1; ctl tap 54; sleep 1; } || P=1
for p in $(seq 1 $P); do
    [ "$p" = 1 ] || await 3 25; launch; sleep 1
    ctl tap 8; sleep 0.5; pops 3; sleep 1; [ "$p" = 1 ] && shot mode
    sleep 6; [ $SCEN = week ] && sleep 9                                    # the first mode's time
    ctl tap 13; sleep 0.5; pops 4; shot second-$p; drain
done
if [ $SCEN = restart ]; then                                                # Start held on ball 2: a new game
    await 3 25; launch; sleep 1; ctl tap 54 4000; sleep 2; say "after Start was held: $(st)"
    await "1 2" 15; sleep 2; ctl tap 54; await 3 15; shot restarted
fi
for _ in 1 2 3 4 5 6 7 8; do                                                # the later balls: tilted
    for _ in $(seq 1 90); do case "$(now)" in 4|5|10) sleep 0.3;; *) break;; esac
        [ "$(now)" = 4 ] && ctl tap 55 200; done
    [ "$(now)" = 3 ] || break
    launch || break
done
await "6 9 1 2 0" 30 && say "ok: the game is over, $(st)"
sleep 1; shot over; sleep 6
cp "$LOG" "$OUT/rules.log"; cp "$FEED" "$OUT/feed.log" 2>/dev/null; cp "$DP_RIG/root/opt/pad_feed/scorefeed.cfg" "$OUT/on-machine.cfg"
dp_game_alive && say "ok: the game is up" || say "FAIL: the game stopped"
if [ $SCEN = week ]; then cat "$OUT/server.txt" | tail -20
else python3 "$W/scripts/proof_pad2755_stage.py" --check "$SCEN" "$OUT" 2>&1 | tee -a "$OUT/proof.txt"; fi
[ $SCEN = play ] && python3 "$W/scripts/proof_pad2750_server.py" --check "$OUT" 2>&1 | tee -a "$OUT/proof.txt"
say done
