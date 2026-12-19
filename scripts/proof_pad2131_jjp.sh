#!/bin/bash
# PAD-2131: prove Prolonged Competition on a JJP title, hidden and muted.  Run as root in Ubuntu:
#   bash proof_pad2131_jjp.sh <modes dir> <out dir> [/mnt/d/Pinball/images/JJP/<Title>.iso]
# Steps: boot with the row On in its adj file (power on must turn it Off), a 1-player game (a standard game),
# the row switched On in the running game (the game's own Adjustment::set on the row, as the operator's press
# on CUSTOM CODE does), a 2-player game (the game's own competition rules, no handicap, no co-op), then a
# power cycle (the row must read Off again) and a 1-player game.  H0007 = this PC's key is another title's.
set -u
MODES=$1; OUT=$2; ISO=${3:-/mnt/d/Pinball/images/JJP/GunsNRoses-v03.03.iso}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
SETROW=$(cd "$(dirname "$0")/../../../artifacts/PAD-2131/probe" && pwd)/jjp_setrow.py
bash "$T/jjplock.sh" take PAD-2131 "prolonged competition on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
export PAD_LABEL=PAD-2131 PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())')
LOG=$JAIL/jjpe/temp/jjpmodes.log
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -f "$OUT/jjpmodes.so"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$MODES"
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
row() { local a; a=$(ls -d "$JAIL"/jjpe/gen1/*/vf/adj 2>/dev/null | head -1)
        python3 -c 'import struct,sys
try: print(struct.unpack("<q",open(sys.argv[1],"rb").read(8))[0])
except Exception as e: print("none (%s)" % e)' "$a/pad_comp"; }
PID=
boot() {     # boot <name>
    unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch_$1.log" 2>&1
    hostname Eagle
    PID=
    for _ in $(seq 1 120); do
        PID=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$PID" ] && break; sleep 2
    done
    if [ -z "$PID" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null; then
        say "NO GAME ($1)"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; tail -n 4 /var/tmp/jjp_game.log
        bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; exit 2
    fi
    say "booted ($1), game pid $PID"
    printf 'wait game state 2 -> 4 300\nsleep 30\n' > "$OUT/steps_boot.txt"
    (cd "$T" && python3 jjpdrive.py "$OUT/steps_boot.txt") > "$OUT/drive_boot_$1.log" 2>&1 || say "attract not seen ($1)"
    say "the row's adj file now: $(row) (0 Off, 1 On)"
}
game() {     # game <players> <name>
    local n; n=$(wc -l < "$LOG")
    { echo "mark"; for i in $(seq 1 "$1"); do echo "press dswitch_start"; echo "sleep 2"; done
      echo "waitnew ball in play 120"; echo "auto game"; echo "sleep 15"; } > "$OUT/steps_$2.txt"
    (cd "$T" && python3 jjpdrive.py "$OUT/steps_$2.txt") > "$OUT/drive_$2.log" 2>&1; local rc=$?
    say "game $2 ($1 players): drive rc=$rc"
    tail -n +"$((n + 1))" "$LOG" | grep -i "competition\|handicap\|co-op\|coop\|difficulty" | sort | uniq -c | head -12 | sed 's/^/    /'
}
setrow() {   # setrow <0|1>
    gdb -p "$PID" -batch -ex "set sysroot /proc/$PID/root" -ex "py SIZE, OFF, VAL = 1352, 1344, $1" \
        -x "$SETROW" 2>&1 | grep "SETROW\|rror" | head -5 | sed 's/^/    /'
    sleep 2; say "row set to $1 in the running game; adj file: $(row)"
}
power_cycle() {
    bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; sleep 3
    cp -f "$LOG" "$OUT/jjpmodes_$1.log" 2>/dev/null
    say "power cycle ($1)"
}
ADJ=$(ls -d "$JAIL"/jjpe/gen1/*/vf/adj 2>/dev/null | head -1)
[ -n "$ADJ" ] && python3 -c 'import struct,sys; open(sys.argv[1],"wb").write(struct.pack("<q",1))' "$ADJ/pad_comp"
say "before the first boot the row's adj file reads: $(row)"
boot first
grep "competition" "$LOG" | sed 's/^/    /'
game 1 normal
setrow 1
game 2 comp
power_cycle first
say "after the power cycle, before boot, the row's adj file reads: $(row)"
boot second
grep "competition" "$LOG" | sed 's/^/    /'
game 1 after
power_cycle second
say "PROOF DONE"
