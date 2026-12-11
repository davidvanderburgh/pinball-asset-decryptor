#!/bin/bash
# proof_pb2036.sh <vm dir> <out dir> <upd> SW_A SW_B SW_C SW_D BL BR BA - PAD-2036's SHO mode (proof_pb2036.py) played
# on an Alien, ABBA or Queen in the emulator (tools/pbio_emu), or a Predator on the FAST one (tools/pb_emu), hidden and
# muted: drawn light shows, the game's own light show, the HUD gauge, the panel's number and both kinds of menu. Run as
# root in PAD-Runtime with PAD_SLOT / PAD_LABEL set. Each step shoots the main LCD and dumps the lamps.
set -u
VMD=$1; OUT=$2; UPD=$3; A=$4; B=$5; C=$6; D=$7; BL=$8; BR=$9; BA=${10}
case "$(basename "$UPD")" in
    pbpp_*) FAST=1; T=$(cd "$(dirname "$0")/../pb_emu" && pwd); . "$T/pbpath.sh"; R=$PB_RIG ;;
    *) FAST=0; T=$(cd "$(dirname "$0")/../pbio_emu" && pwd); . "$T/pbiopath.sh"; R=$PBIO_RIG ;;
esac
mkdir -p "$OUT"
exec > >(tee "$OUT/run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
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
grep "modes:" "$LOG" | head -6
sleep 3
for _ in 1 2 3 4; do tap $COIN 1.4; done
tap $START 1
for _ in $(seq 1 60); do ctl state | grep -qE "\"shooter\": (1|true)" && break; sleep 1; done
sleep 2
ctl plunge >/dev/null; sleep 4
leds 0_before
say "switch $A starts SHO: drawn show, the game's show, gauge, panel number"
tap $A 0.6
waitlog "SHO: drawn light show 1" 5
leds 1a_beams; sleep 0.7; leds 1b_beams
shot 1_started
waitlog "the panel shows 1234567" 3
waitlog "gauge 4 of 5" 8
shot 2_gauge
say "switch $B opens the held menu; right ($BR) moves to choice 2, Action ($BA) picks it"
tap $B 1.5
waitlog "menu 1 \"PICK A PRIZE\" open" 5
shot 3_menu
tap $BL 0.8; shot 3b_menu_left
tap $BR 0.8; tap $BR 0.8
shot 4_menu_moved
tap $BA 1.5
waitlog "menu 1: picked 2" 4
waitlog "the panel shows 222" 3
shot 5_picked
say "switch $C opens the quick menu (flippers still flip); it runs out in 4 s and picks its default"
tap $C 1
waitlog "menu 2 \"QUICK PICK\" open" 4
shot 6_quick
waitlog "quick pick: the default" 8
say "switch $D: the mode's own show Twirl, until the mode ends"
tap $D 0.8
waitlog "SHO: drawn light show 2" 4
leds 7a_twirl; sleep 0.6; leds 7b_twirl
shot 7_twirl
sleep 3
say "switch $A again: SHO ends; its game show is stopped, Twirl finishes its pass"
tap $A 1
waitlog "SHO ends" 4
waitlog "light shows stopped" 4
waitlog "drawn light show over" 6
sleep 1
shot 8_over; leds 8_over
echo "--- padvm.log"
grep "modes:" "$LOG" | grep -v "gauge [0-9]* of" | tail -80
echo "gauge lines: $(grep -c "SHO: gauge" "$LOG")"
cp "$LOG" "$OUT/padvm.log"
python3 - "$OUT" <<'PY'
import json, os, sys
o = sys.argv[1]
def L(n):
    p = os.path.join(o, n + ".leds.json")
    return json.load(open(p)) if os.path.exists(p) else None
def diff(a, b):
    a, b = L(a), L(b)
    if a is None or b is None: return "missing"
    if isinstance(a, dict) and "lamps" in a: a, b = a["lamps"], b["lamps"]
    if isinstance(a, dict): return sum(1 for k in a if a.get(k) != b.get(k))
    return sum(1 for x, y in zip(a, b) if x != y)
for x, y in (("0_before", "1a_beams"), ("1a_beams", "1b_beams"), ("7a_twirl", "7b_twirl"), ("7b_twirl", "8_over")):
    print("lamps changed %s -> %s: %s" % (x, y, diff(x, y)))
PY
{ [ "$FAST" = 1 ] && pb_game_alive || { [ "$FAST" = 0 ] && pbio_game_alive; }; } && echo "game still running" || echo "GAME GONE"
