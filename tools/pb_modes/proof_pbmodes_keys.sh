#!/bin/bash
# proof_pbmodes_keys.sh <vm dir> <out dir> <upd> SW_A SW_B SW_C SW_D HOLD "LAMPS" - PAD-2034's 20 keys played on an
# Alien, ABBA or Queen in the emulator (tools/pbio_emu), or a Predator on the FAST one (tools/pb_emu), hidden and
# muted; the modes are proof_pbmodes_keys.py's.
# Run as root in PAD-Runtime with PAD_SLOT / PAD_LABEL set. Each step dumps the board's state (balls, held coils,
# LED colours) and shoots the main LCD; padvm.log's mode lines are printed at the end.
set -u
VMD=$1; OUT=$2; UPD=$3; A=$4; B=$5; C=$6; D=$7; HOLD=$8; LAMPS=$9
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
else:                                   # FAST: the driver's DL: line (driver, trigger, switch, mode, pulse, hold...)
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
print('COIN=%d START=%d TILT=%d' % (b['coin'], b['start'], b['tilt']))")"
else
    KEY=$(ctl state | python3 -c "import json,sys;print(json.load(sys.stdin)['key'])")
    eval "$(python3 -c "
import sys; sys.path.insert(0, '$T'); import pbiotitles as t; b = t.get('$KEY')['buttons']
print('COIN=%d START=%d TILT=%d' % (b['coin'], b['start'], b['tilt']))")"
fi
sleep 3
leds 0_attract
for _ in 1 2 3 4; do tap $COIN 1.4; done
tap $START 1
for _ in $(seq 1 60); do ctl state | grep -qE "\"shooter\": (1|true)" && break; sleep 1; done
sleep 2
say "a ball in the shooter lane: plunge it; the skill shot runs out, then AFTER (start_after)"
ctl plunge >/dev/null; sleep 3
tap $C 3                                 # a playfield switch: the skill shot is over
waitlog "AFTER started" 40 && shot 1_after
waitlog "AFTER over" 20
sleep 2
leds 2_before; state 2_before
say "BALLS: switch $A"
tap $A 2.5
shot 3_balls_started; state 3_balls_started; leds 3_balls_started
say "INNER inside BALLS: switch $D"
tap $D 1.5
shot 4_inner; leds 4_inner
say "our lamps ($LAMPS: BALLS green solid, INNER red flashing); each game wires its own LED to a lamp, so this lists"
say "every LED turned our pure green or red since 2_before, 10 reads over 1.5 s:"
for _ in $(seq 1 10); do ctl leds > "$OUT/.sample.json"; python3 - "$OUT/2_before.leds.json" "$OUT/.sample.json" <<'PY'
import json, sys
def leds(f):
    d = json.load(open(f)); d = d.get("leds", d)
    return d if isinstance(d, dict) else {str(i): v for i, v in enumerate(d) if v}
was, now = leds(sys.argv[1]), leds(sys.argv[2])
def pure(v):
    if not v: return ""
    r, g, b = int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)
    return "green" if g and not r and not b else "red" if r and not g and not b else ""
ours = {k: v for k, v in now.items() if pure(v) and pure(was.get(k)) != pure(v)}
print("  ", " ".join("%s=%s" % kv for kv in sorted(ours.items(), key=lambda kv: [int(x, 16) for x in kv[0].split(":")] if ":" in kv[0] else [int(kv[0])])) or "(none)")
PY
sleep 0.15; done
rm -f "$OUT/.sample.json"
sleep 2; state 5_hold_over
say "multiball_on: switch $B"
tap $B 4
for _ in 1 2 3; do ctl plunge >/dev/null; sleep 2; done
state 6_multiball
say "add_ball: switch $C"
tap $C 4
ctl plunge >/dev/null; sleep 3
state 7_added
shot 7_added
say "drain to one ball, again whenever the game's ball save serves one back"
for _ in $(seq 1 40); do
    grep -q "BALLS over" "$LOG" && break
    # one at a time, only with the shooter lane empty: a ball reaching the trough while it kicks reads as a failed kick
    n=$(ctl state | python3 -c "import json,sys;b=json.load(sys.stdin)['balls'];print(b['in_play'] if not b['shooter'] else 0)")
    [ "$n" -gt 1 ] && { ctl drain >/dev/null; sleep 4; }
    sleep 1
done
state 8_one_ball
waitlog "BALLS over" 30
sleep 1
state 9_after; leds 9_after; shot 9_after
say "SAVE: switch $B, its 20 s ball save ends with it 5 s on"
tap $B 2
waitlog "SAVE over" 15
sleep 2
shot 10_save_over
echo "--- padvm.log"
grep "modes:" "$LOG" | tail -60
cp "$LOG" "$OUT/padvm.log"
{ [ "$FAST" = 1 ] && pb_game_alive || { [ "$FAST" = 0 ] && pbio_game_alive; }; } && echo "game still running" || echo "GAME GONE"
