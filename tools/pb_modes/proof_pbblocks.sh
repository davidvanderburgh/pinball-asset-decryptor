#!/bin/bash
# proof_pbblocks.sh <vm dir> <out dir> <upd> SW_A SW_B SW_C SW_D HOLD [PLAYED] - PAD-2035's two Blocks modes (proof_pbblocks.py)
# played on an Alien, ABBA or Queen in the emulator (tools/pbio_emu), or a Predator on the FAST one (tools/pb_emu),
# hidden and muted. Run as root in PAD-Runtime with PAD_SLOT / PAD_LABEL set. Each step shoots the main LCD and dumps
# the board's state; padvm.log's mode lines are printed at the end.
set -u
VMD=$1; OUT=$2; UPD=$3; A=$4; B=$5; C=$6; D=$7; HOLD=$8; PLAYED=${9:-}
case "$(basename "$UPD")" in
    pbpp_*) FAST=1; T=$(cd "$(dirname "$0")/../pb_emu" && pwd); . "$T/pbpath.sh"; R=$PB_RIG ;;
    *) FAST=0; T=$(cd "$(dirname "$0")/../pbio_emu" && pwd); . "$T/pbiopath.sh"; R=$PBIO_RIG ;;
esac
mkdir -p "$OUT"
exec > >(tee "$OUT/run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
state() { ctl state > "$OUT/$1.json"; python3 - "$OUT/$1.json" "$HOLD" <<'PY'
import json, sys
s = json.load(open(sys.argv[1])); b = s["balls"]; h = int(sys.argv[2])
if "coils" in s:
    c = s["coils"]; req, last = c.get("config", {}).get(str(h)), c["last"][-3:]
else:
    req = [v for k, v in s.get("drivers", {}).items() if int(k, 16) == h]; last = [v for k, v in s.get("fired", {}).items() if int(k, 16) == h]
print("   balls: in play %s, shooter %s, trough %s | hold coil %s's request %s | last coils %s"
      % (b["in_play"], b["shooter"], b["trough"], h, req, last))
PY
}
leds() { ctl leds > "$OUT/$1.leds.json"; }
shot() { bash "$T/shot.sh" "$OUT/$1.png" main >/dev/null 2>&1; say "shot $1"; }
tap() { ctl tap "$1" >/dev/null; sleep "${2:-1.3}"; }
waitlog() { for _ in $(seq 1 "${2:-30}"); do grep -q "$1" "$LOG" && return 0; sleep 1; done; say "never saw: $1"; return 1; }
export PAD_VISIBLE=0
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$OUT/watch.log" 2>&1
grep -q "running=1\|attract" "$OUT/watch.log" || { say "the game did not come up"; tail -5 "$OUT/watch.log"; exit 3; }
LOG=$R/vm/padvm.log
if [ "$FAST" = 1 ]; then
    eval "$(python3 -c "
import sys; sys.path.insert(0, '$T'); import pbtitles as t; b = t.TITLES['predator']['cabinet']
print('COIN=%d START=%d' % (b['coin'], b['start']))")"
else
    KEY=$(ctl state | python3 -c "import json,sys;print(json.load(sys.stdin)['key'])")
    eval "$(python3 -c "
import sys; sys.path.insert(0, '$T'); import pbiotitles as t; b = t.get('$KEY')['buttons']
print('COIN=%d START=%d' % (b['coin'], b['start']))")"
fi
grep "modes:" "$LOG" | head -5
sleep 3
for _ in 1 2 3 4; do tap $COIN 1.4; done
tap $START 1
for _ in $(seq 1 60); do ctl state | grep -qE "\"shooter\": (1|true)" && break; sleep 1; done
sleep 2
say "plunge; the game's own skill shot (the played hat) starts"
ctl plunge >/dev/null; sleep 4
leds 0_before
say "BLK idle: switch $A lights it at switch $B"
tap $A 2
waitlog "says: lit at B" 5
shot 1_lit; leds 1_lit
say "switch $B: the lit shot starts BLK"
tap $B 1.5
waitlog "BLK started" 5
shot 2_started; leds 2_started; state 2_started
say "its 3 s timer runs out (the clip stopped, 35 s left)"
waitlog "warm timer done" 8; sleep 1
shot 3_timer
say "combo: $A then $C inside 4 s; C once adds 5 s and fades the lamp red"
tap $A 1; tap $C 2
waitlog "combo made" 4
shot 4_combo; leds 4_combo
say "the every-2-s counter and seconds-left hat"
waitlog "30 seconds left" 20
shot 5_left
say "C again: BLK ends itself"
tap $C 2
waitlog "BLK.* over (its blocks)" 6
shot 6_blk_over; leds 6_blk_over
say "TWO: switch $D starts it, 2 balls, its coil held 1 s"
tap $D 0.5
state 7_two_hold
sleep 2
for _ in 1 2 3; do ctl plunge >/dev/null; sleep 2; done
state 7_two; shot 7_two
say "drain to one ball: TWO ends itself"
for _ in $(seq 1 40); do
    grep -q "TWO over" "$LOG" && break
    n=$(ctl state | python3 -c "import json,sys;b=json.load(sys.stdin)['balls'];print(b['in_play'] if not b['shooter'] else 0)")
    [ "$n" -gt 1 ] && { ctl drain >/dev/null; sleep 4; }
    sleep 1
done
waitlog "TWO over (its blocks)" 20
say "drain the last ball: the ball-end hat"
ENDS=$(grep -c "the ball ended" "$LOG")
for _ in $(seq 1 20); do
    [ "$(grep -c "the ball ended" "$LOG")" -gt "$ENDS" ] && break
    ctl drain >/dev/null; sleep 3
done
shot 8_ball_end
if [ -n "$PLAYED" ] && ! grep -q "BLK.*: the game's .* started" "$LOG"; then
    say "no skill shot here: the shots $PLAYED start one of the game's own modes (the played hat)"
    for _ in $(seq 1 30); do ctl state | grep -qE "\"shooter\": (1|true)" && break; sleep 1; done
    ctl plunge >/dev/null; sleep 4
    for _ in $(seq 1 8); do
        grep -q "BLK.*: the game's .* started" "$LOG" && break
        for s in $PLAYED; do tap "$s" 1.2; done
    done
    waitlog "BLK.*: the game's .* started" 5
    shot 9_played; state 9_played
fi
echo "--- padvm.log"
grep "modes:" "$LOG" | tail -120
cp "$LOG" "$OUT/padvm.log"
{ [ "$FAST" = 1 ] && pb_game_alive || { [ "$FAST" = 0 ] && pbio_game_alive; }; } && echo "game still running" || echo "GAME GONE"
