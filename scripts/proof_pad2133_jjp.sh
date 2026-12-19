#!/bin/bash
# PAD-2133: prove saved progress on a JJP title, hidden and muted.  Run as root in Ubuntu:
#   bash proof_pad2133_jjp.sh <modes dir> <out dir> [/mnt/d/Pinball/images/JJP/<Title>.iso]
# The mode (lifetime.blocks.json) adds the player's number to "drains" (saved, each player's) and 1 to
# "total" (saved_all) at each ball's end.  Steps: boot with no store, a 2-player game, a 1-player game,
# power cycle (game killed, booted again: the store must be read back, not cleared), a 1-player game,
# then the SAVED PROGRESS row set to Clear and a power cycle (the store must be emptied and the row read
# Keep again), a 1-player game.  The store is printed after each step.  H0007 = this PC's key is another
# title's.
set -u
MODES=$1; OUT=$2; ISO=${3:-/mnt/d/Pinball/images/JJP/Godfather-v02.03.iso}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take PAD-2133 "saved progress on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
export PAD_LABEL=PAD-2133 PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())')
LOG=$JAIL/jjpe/temp/jjpmodes.log; STORE=$JAIL/jjpe/perm/padmodes/saved.progress
store() { say "store: $(tr '\n' ';' < "$STORE" 2>/dev/null || echo '(none)')"; }
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -f "$OUT/jjpmodes.so"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$MODES"
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
rm -f "$STORE"; find "$JAIL/jjpe/gen1" -path "*/vf/adj/pad_saved" -delete 2>/dev/null
boot() {     # boot <name>
    unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch_$1.log" 2>&1
    hostname Eagle
    local pid=
    for _ in $(seq 1 120); do
        pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2
    done
    if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null; then
        say "NO GAME ($1)"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; tail -n 4 /var/tmp/jjp_game.log
        bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; exit 2
    fi
    say "booted ($1), game pid $pid"
    printf 'wait game state 2 -> 4 300\nsleep 30\n' > "$OUT/steps_boot.txt"
    (cd "$T" && python3 jjpdrive.py "$OUT/steps_boot.txt") > "$OUT/drive_boot_$1.log" 2>&1 || say "attract not seen ($1)"
    grep "saved progress\|SAVED PROGRESS\|saves progress" "$LOG" | sed 's/^/    /'
}
game() {     # game <players> <name>
    { echo "mark"; for i in $(seq 1 "$1"); do echo "press dswitch_start"; echo "sleep 2"; done
      echo "waitnew ball in play 120"; echo "auto game"; echo "sleep 15"; } > "$OUT/steps_$2.txt"
    (cd "$T" && python3 jjpdrive.py "$OUT/steps_$2.txt") > "$OUT/drive_$2.log" 2>&1; local rc=$?
    say "game $2 ($1 players): drive rc=$rc, $(grep -c 'LIFETIME.*a ball ended' "$LOG") ball ends in this boot"
    sleep 4; store
}
power_cycle() {
    bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; sleep 3
    cp -f "$LOG" "$OUT/jjpmodes_$1.log" 2>/dev/null
    say "power cycle ($1), store kept"
}
boot first;  store
game 2 one
game 1 two
power_cycle first
boot second; store
game 1 three
power_cycle second
ADJ=$(ls -d "$JAIL"/jjpe/gen1/*/vf/adj 2>/dev/null | head -1)
python3 -c 'import struct,sys; open(sys.argv[1],"wb").write(struct.pack("<q",1))' "$ADJ/pad_saved"
say "SAVED PROGRESS set to Clear: $ADJ/pad_saved"
boot third;  store
say "the row now: $(python3 -c 'import struct,sys; print(struct.unpack("<q",open(sys.argv[1],"rb").read(8))[0])' "$ADJ/pad_saved") (0 Keep, 1 Clear)"
game 1 four
power_cycle third
grep -h "saved progress\|LIFETIME" "$OUT"/jjpmodes_*.log | grep -v "a ball ended" | sort | uniq -c | head -30
say "PROOF DONE"
