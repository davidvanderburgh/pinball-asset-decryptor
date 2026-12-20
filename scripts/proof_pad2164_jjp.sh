#!/bin/bash
# PAD-2164: prove Inactivity Pauses Timers on a JJP title, hidden and muted.  Run as root in Ubuntu:
#   bash proof_pad2164_jjp.sh <out dir> [<iso> [<game> <playfield switch>]]
# Steps: boot with idle_pause = on and a 30 s LIFE mode its switch starts.  Row On (its default): a 1-player
# game, the switch (LIFE starts), then 45 s with no playfield switch: the timers pause and LIFE lives; both
# flipper buttons held 7 s in that idle must not wake them.  Then the switch every 2 s: the timers resume,
# naming it, and LIFE runs out.  Then the row Off in the running game (the game's own Adjustment::set, as
# the operator's press on CUSTOM CODE does) and the same game again: LIFE runs out in the idle, no pause.
# H0007 = this PC's key is another title's.
set -u
OUT=$1; ISO=${2:-/mnt/d/Pinball/images/JJP/GunsNRoses-v03.03.iso}; GAME=${3:-GunsNRoses}; SW=${4:-switch_spinner_center}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
SETROW=$(cd "$(dirname "$0")" && pwd)/proof_pad2131_jjp_setrow.py
bash "$T/jjplock.sh" take PAD-2164 "inactivity pauses timers on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
MODES=$OUT/modes; rm -rf "$MODES"; mkdir -p "$MODES"
printf '# PAD-2164 proof\ngame = %s\nidle_pause = on\n' "$GAME" > "$MODES/title.cfg"
printf '# PAD-2164 proof: a 30 s mode its switch starts\nname = LIFE\ntitle = LIFE\nstart = %s\nseconds = 30\npoints = 1000\n' "$SW" > "$MODES/1_life.mode"
export PAD_LABEL=PAD-2164 PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())')
LOG=$JAIL/jjpe/temp/jjpmodes.log
finish() { bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; cp -f "$LOG" "$OUT/jjpmodes.log" 2>/dev/null
           bash "$T/jjplock.sh" release PAD-2164 > /dev/null 2>&1; say "cleaned up: game killed, lock released"; }
trap finish EXIT
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -f "$OUT/jjpmodes.so"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$MODES"
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
row() { local a; a=$(ls -d "$JAIL"/jjpe/gen1/*/vf/adj 2>/dev/null | head -1)
        python3 -c 'import struct,sys
try: print(struct.unpack("<q",open(sys.argv[1],"rb").read(8))[0])
except Exception as e: print("none (%s)" % e)' "$a/pad_idle"; }
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1
hostname Eagle
PID=
for _ in $(seq 1 120); do
    PID=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$PID" ] && break; sleep 2
done
if [ -z "$PID" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null; then
    say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; tail -n 4 /var/tmp/jjp_game.log; exit 2
fi
say "booted $GAME, game pid $PID"
printf 'wait game state 2 -> 4 300\nsleep 30\n' > "$OUT/steps_boot.txt"
(cd "$T" && python3 jjpdrive.py "$OUT/steps_boot.txt") > "$OUT/drive_boot.log" 2>&1 || say "attract not seen"
grep "idle_pause\|\"LIFE\"\|1_life" "$LOG" | sed 's/^/    /'
say "the row's adj file: $(row) (0 Off, 1 On)"
VERDICT=PASS
check() {    # check <what> <ok 0/1>
    if [ "$2" = 1 ]; then say "  ok: $1"; else say "  FAIL: $1"; VERDICT=FAIL; fi; }
t_of() { sed -n "s/^\[jjpmodes \([0-9.]*\)\] .*$1.*/\1/p" | head -1; }   # the first line matching, its time
verdict_on() {   # the row On: a pause, the flipper hold woke nothing, LIFE lived through the idle and ran out after
    local s r e; s=$(echo "$1" | t_of '"LIFE" STARTED'); e=$(echo "$1" | t_of '"LIFE" over:')
    r=$(echo "$1" | t_of "timers resume (a playfield switch: $SW)")
    check "LIFE started ($s)" "$([ -n "$s" ] && echo 1)"
    check "the timers paused ($(echo "$1" | t_of 'timers paused'))" "$(echo "$1" | grep -q 'timers paused' && echo 1)"
    check "the resume names $SW ($r)" "$([ -n "$r" ] && echo 1)"
    check "no button or flipper woke the timers" "$(echo "$1" | grep -q 'timers resume (a playfield switch: dswitch_' || echo 1)"
    check "LIFE lived through the idle: it ran out ($e) only after the resume" "$([ -n "$e" ] && [ -n "$r" ] && awk "BEGIN{exit !($e > $r)}" && echo 1)"
    check "LIFE ran out $(awk "BEGIN{printf \"%.1f\", ${e:-0} - ${s:-0}}") s after it started (30 s and the paused time)" "$([ -n "$e" ] && echo 1)"; }
verdict_off() {  # the row Off: LIFE runs out inside the 45 s idle, no pause line
    local s e; s=$(echo "$1" | t_of '"LIFE" STARTED'); e=$(echo "$1" | t_of '"LIFE" over:')
    check "LIFE started ($s)" "$([ -n "$s" ] && echo 1)"
    check "LIFE ran out inside the 45 s idle ($e, $(awk "BEGIN{printf \"%.1f\", ${e:-0} - ${s:-0}}") s)" "$([ -n "$e" ] && awk "BEGIN{exit !($e - $s < 45)}" && echo 1)"
    check "no pause line" "$(echo "$1" | grep -q 'timers paused' || echo 1)"; }
start_game() {   # the steps that start a 1-player game and put LIFE on: start_game <file>
    { echo "autodrain 0"; echo "mark"; echo "press dswitch_start"; echo "waitnew ball in play 120"
      echo "plunge"; echo "sleep 3"; echo "note switch"; echo "press $SW"; echo "wait \"LIFE\" STARTED 10"; } > "$1"; }
end_game() {     # untouched balls drain till the game is over
    { echo "autodrain 3"; echo "mark"; echo "sleep 60"; } >> "$1"; }

# --- game 1, the row On
N=$(wc -l < "$LOG")
F=$OUT/steps_on.txt; start_game "$F"
{ echo "note idle 45 s starts"; echo "sleep 20"
  echo "note both flipper buttons held 7 s"; echo "hold dswitch_l_flipper_lo,dswitch_r_flipper_lo 7"
  echo "sleep 18"; echo "note idle over: the switch every 2 s for 40 s"
  for i in $(seq 1 20); do echo "press $SW"; echo "sleep 2"; done
  echo "sleep 10"; } >> "$F"
end_game "$F"
say "game 1 (row On)"
(cd "$T" && python3 jjpdrive.py "$F") > "$OUT/drive_on.log" 2>&1; say "game 1: drive rc=$?"
grep "^\[\|note\|hold\|press $SW" "$OUT/drive_on.log" | grep -v "^\s*$" | head -12 | sed 's/^/    drive: /'
G1=$(tail -n +"$((N + 1))" "$LOG"); echo "$G1" > "$OUT/game_on.log"
echo "$G1" | grep "idle_pause\|\"LIFE\"" | sed 's/^/    /'
verdict_on "$G1"
# --- the row Off, as the operator's press does
python3 "$SETROW" "$PID" 0 idle 2>&1 | tail -20 | sed 's/^/    /'
sleep 2; say "row set Off in the running game; adj file: $(row)"

# --- game 2, the row Off
N=$(wc -l < "$LOG")
F=$OUT/steps_off.txt; start_game "$F"
{ echo "note idle 45 s starts"; echo "sleep 45"; } >> "$F"
end_game "$F"
say "game 2 (row Off)"
(cd "$T" && python3 jjpdrive.py "$F") > "$OUT/drive_off.log" 2>&1; say "game 2: drive rc=$?"
G2=$(tail -n +"$((N + 1))" "$LOG"); echo "$G2" > "$OUT/game_off.log"
echo "$G2" | grep "idle_pause\|\"LIFE\"" | sed 's/^/    /'
verdict_off "$G2"
say "PROOF $VERDICT"
