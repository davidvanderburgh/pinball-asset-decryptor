#!/bin/bash
# proof_pb2366.sh <vm dir> <out dir> <build> [last|lamps] - PAD-2366's proof on Predator 1.0.1 (PAD-Runtime, as root, PAD_SLOT and
# PAD_LABEL set), hidden and muted: Spike 2's newer rules and the game's further events, proof_pb2366.py's modes. Each
# step prints the score before and after; padvm.log's mode lines are printed at the end. extra_ball: the game's own
# count is raised in its memory, as the game does when it awards one (the shots to a real one are many). With "last": a
# plain three-ball game instead, each ball played and drained, for last_ball; with "lamps": the three lamp patterns only.
set -u
VMD=$1; OUT=$2; BUILD=$3; WHAT=${4:-all}
HERE=$(cd "$(dirname "$0")" && pwd); T=$(cd "$HERE/../pb_emu" && pwd); . "$T/pbpath.sh"
mkdir -p "$OUT"
exec > >(tee "$OUT/run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
tap() { ctl tap "$1" >/dev/null; sleep "${2:-0.9}"; }
PEEK='import struct,sys
pid,addr,n=sys.argv[1],int(sys.argv[2],16),int(sys.argv[3])
base=min(int(l.split("-")[0],16) for l in open("/proc/%s/maps"%pid) if "pinprog" in l)
f=open("/proc/%s/mem"%pid,"r+b" if len(sys.argv)>4 else "rb",buffering=0); f.seek(base+addr); d=f.read(n)
if len(sys.argv)>4: f.seek(base+addr); f.write(bytes([d[0]+1]))
print(d.hex() if n>1 else d[0])'
adr() { python3 -c "import json;print(json.load(open('$HERE/ports/predator-1.0.1.json'))['addr']['$1'])"; }
byte() { python3 -c "$PEEK" "$PID" "$(adr "$1")" 1 ${2:-}; }
BPS=$(python3 -c "import json;p=json.load(open('$HERE/ports/predator-1.0.1.json'));print(p.get('score_bytes') or p.get('bps') or 5)")
score() { python3 -c "$PEEK" "$PID" "$(adr scores)" "$BPS" | sed 's/^0*//;s/^$/0/'; }   # packed decimal digits
mark() { MARK=$(wc -l < "$LOG"); BEFORE=$(score); say "$*"; }
got() { sleep 0.4; echo "   score $BEFORE -> $(score)"; tail -n +$((MARK + 1)) "$LOG" | grep "modes:" | grep -v "debug" | sed 's/^/   /'; }
waitlog() { for _ in $(seq 1 $((${2:-15} * 4))); do tail -n +$((MARK + 1)) "$LOG" | grep -q "$1" && return 0; sleep 0.25; done; say "NEVER SAW: $1"; return 1; }
up() { for _ in $(seq 1 60); do ctl state | grep -qE "\"shooter\": (1|true)" && return; sleep 1; done; say "no ball in the shooter lane"; }
sw() { python3 -c "import json;print(json.load(open('$HERE/ports/predator-1.0.1.json'))['switch_ids']['$1'])"; }
over() { for _ in $(seq 1 25); do tail -n +$((MARK + 1)) "$LOG" | grep -q "modes: ball .* of player\|game is over" && return; ctl drain >/dev/null; sleep 2.5; done; }

export PAD_VISIBLE=0
PADVM_DIR=$VMD bash "$T/run_game.sh" "$BUILD" > "$OUT/launch.log" 2>&1 || { say "the game did not come up"; tail -5 "$OUT/launch.log"; exit 3; }
LOG=$PB_RIG/vm/padvm.log; PID=$(pgrep -f "pinprog" | while read -r p; do grep -q pinprog "/proc/$p/maps" 2>/dev/null && [ "$(readlink "/proc/$p/root")/$(readlink "/proc/$p/cwd")" ] && tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | grep -q "rig$PAD_SLOT/" && echo "$p"; done | head -1)
echo "pid $PID"; grep "modes:" "$LOG" | head -12
eval "$(python3 -c "
import sys; sys.path.insert(0, '$T'); import pbtitles as t; b = t.TITLES['predator']['cabinet']
print('COIN=%d START=%d' % (b['coin'], b['start']))")"
VT1=$(sw village_target_1) VT2=$(sw village_target_2) US=$(sw upper_standup_1) R1=$(sw raven_1) R2=$(sw raven_2) R3=$(sw raven_3)
LI=$(sw left_inlane) RI=$(sw right_inlane) LR=$(sw lower_right_standup)
sleep 3
for _ in 1 2 3 4; do tap $COIN 1.2; done
tap $START 1; up; sleep 2
echo "game_balls $(byte game_balls) extra_balls $(byte extra_balls) live_balls $(byte live_balls)"

if [ "$WHAT" = lamps ]; then
    leds() { python3 "$HERE/proof_pb2366.py" leds "$PAD_SLOT" "$1" "$OUT/$2.jsonl"; }
    ctl plunge >/dev/null; sleep 2; tap $LI 0.5; leds 1 before
    mark "chase"; tap $VT1; tap $US; tap $US; tap $R1 0.5; leds 5 chase; tap $LR 1; leds 1 after; got
    mark "pulse"; tap $VT2 0.5; leds 5 pulse; waitlog "RULES B over" 10; got
    mark "solid"; tap $R2 0.5; leds 2 solid; waitlog "SOLID over" 8; got
    exit 0
fi
if [ "$WHAT" = last ]; then
    state() { echo "   $(date +%T) ball_up $(byte ball_up) of $(byte game_balls), extra $(byte extra_balls), live $(byte live_balls), $(ctl state | grep -oE '"(shooter|in_play|in_trough)": [a-z0-9]+' | tr '\n' ' ')"; }
    # ball <n>: into play, past the ball save, drained till the game moves on
    ball() { up; ctl plunge >/dev/null; sleep 2; for _ in 1 2 3 4 5; do tap "$LI" 0.6; tap "$RI" 0.6; done; sleep 22; state
             for _ in 1 2 3; do ctl drain >/dev/null; waitlog "modes: ball .* of player\|game is over" 14 && break; state; up; ctl plunge >/dev/null; sleep 2; tap "$LI"; tap "$RI"; sleep 20; done; sleep 1; state; got; }
    mark "ball 1"; ball
    mark "ball 2"; ball
    mark "ball 3, an extra ball raised on it: last_ball does not come again"; up; ctl plunge >/dev/null; sleep 5; byte extra_balls bump >/dev/null; sleep 1; ball
    grep "modes:" "$LOG" | grep -v debug > "$OUT/modes-last.txt"; cp "$LOG" "$OUT/padvm-last.log"; exit 0
fi

mark "ball 1: plunged, a playfield switch, then drained at once: the game's own ball save"
ctl plunge >/dev/null; sleep 3; tap $LI 0.5; ctl drain >/dev/null; waitlog "SAVED started" 15; got
sleep 4
mark "B's start shot before A has run: start_needs refuses"; tap $VT2; got
mark "A's start shot alone: waits for two start_also lines"; tap $VT1; got
mark "upper_standup_1 twice, then raven_1: A starts"; tap $US; tap $US; tap $R1; waitlog "RULES A started"; got
python3 "$HERE/proof_pb2366.py" leds "$PAD_SLOT" 5 "$OUT/chase.jsonl" &
mark "left inlane (1000 x 1), right inlane (5000 x 2), right inlane (5000 x 3), left inlane (1000 x 4); a sound on the 2nd and 4th"
tap $LI; tap $RI; tap $RI; tap $LI; got; wait %1 2>/dev/null
mark "sound_at at 25 and 20 s left"; waitlog "20 s left" 14; got
mark "the end shot"; tap $LR; got
mark "all its start shots again: cooldown refuses"; tap $VT1 0.5; tap $US 0.5; got
mark "B now: A has run"; tap $VT2; waitlog "RULES B started"
python3 "$HERE/proof_pb2366.py" leds "$PAD_SLOT" 5 "$OUT/pulse.jsonl"; waitlog "RULES B over" 12; got
mark "SOLID"; tap $R2 0.6; python3 "$HERE/proof_pb2366.py" leds "$PAD_SLOT" 2 "$OUT/solid.jsonl"; waitlog "SOLID over" 8; got
mark "A a second time, ended by its end shot, and a third after its cooldown: start_max refuses"
tap $VT1; tap $US; tap $US; tap $R1; waitlog "RULES A started"; tap $LR; sleep 9; tap $VT1; tap $R1; got
mark "a 2-ball multiball (ours), one drained past the save: multiball_end"; tap $R3; waitlog "TWO BALLS over" 12
for _ in 1 2 3; do ctl state | grep -qE "\"shooter\": (1|true)" && ctl plunge >/dev/null; sleep 1.5; done
echo "   live_balls $(byte live_balls)"
for _ in 1 2 3 4 5 6; do tail -n +$((MARK + 1)) "$LOG" | grep -q "game event multiball_end" && break; ctl drain >/dev/null; sleep 4; ctl state | grep -qE "\"shooter\": (1|true)" && ctl plunge >/dev/null; sleep 2; done
waitlog "game event multiball_end" 3; got
if ! tail -n +$((MARK + 1)) "$LOG" | grep -q "modes: ball 2 of"; then over; fi
up; sleep 2; ctl plunge >/dev/null; sleep 3
mark "ball $(byte ball_up): an extra ball awarded (the game's own count raised)"; byte extra_balls bump >/dev/null; waitlog "EXTRA started" 5; got
echo "--- padvm.log"; grep "modes:" "$LOG" > "$OUT/modes.txt"; wc -l < "$OUT/modes.txt"
cp "$LOG" "$OUT/padvm.log"
pb_game_alive && echo "game still running" || echo "GAME GONE"
