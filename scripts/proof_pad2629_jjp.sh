#!/bin/bash
# proof_pad2629_jjp.sh <stage dir> <out dir> <iso> <port> <switch 1> <switch 2> - a challenge of the week on a Jersey Jack
# title, hidden and muted, over three boots (proof_pad2629_makers.sh says which).  As root in Ubuntu, on the first JJP rig.
# <stage dir>/modes: proof_pad2629_stage.py jjp's.  H0007 = this PC's key is another title's.
set -u
ST=$1; OUT=$2; ISO=$3; PORT=$4; ONE=$5; TWO=$6
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/jjp_emu; WHO=PAD-2629; TITLE=$(basename "$ISO" .iso | sed "s/-v.*//")
K="KAIJU RUSH"; R="KING'S LAST RANSOM"
for _ in $(seq 240); do bash "$T/jjplock.sh" take "$WHO" "weekly boards on $TITLE" > /dev/null 2>&1 && GOT=1 && break; sleep 15; done
[ -n "${GOT:-}" ] || { echo "the JJP rig stayed busy"; exit 75; }
mkdir -p "$OUT"; exec > >(tee "$OUT/run.txt") 2>&1
export PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE PAD_SLOT
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
SRV=; KEEP=
trap 'cp -f "$LOG" "$OUT/last.log"; bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; kill $SRV $KEEP; bash "$T/jjplock.sh" release "$WHO"; echo RUN-DONE' EXIT
( while sleep 60; do bash "$T/jjplock.sh" use "$WHO" "weekly boards on $TITLE" > /dev/null 2>&1; done ) & KEEP=$!
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$ST/modes"
boot() {
    bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; sleep 3; rm -f "$LOG"; say "boot $1"
    unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1
    hostname Eagle; local pid=
    for _ in $(seq 120); do pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2; done
    if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log; then say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; exit 2; fi
}
serve() { python3 "$W/scripts/proof_pad2604_server.py" "$ST" "$PORT" "$OUT/offset" "$OUT/state.json" >> "$OUT/server.out" 2>&1 < /dev/null & SRV=$!; }
drive() { (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$OUT/$1.txt") > "$OUT/$1_drive.log" 2>&1; local rc=$?
          cp -f "$LOG" "$OUT/$1.log"; say "$1: rc=$rc"; grep -a "weekly challenge\|mode boards\|for its week\|attract item 1 up" "$LOG" | cut -c1-170
          [ $rc = 0 ] || { tail -n 4 "$OUT/$1_drive.log"; say "FAIL $1"; exit 3; }; }
# initials <name>: the game waits at its name entry (state 10) until a name is in; after it Start would start a game
initials() {
    local k=0
    while ! grep -aq 'game state 10 -> ' "$LOG" && [ $k -lt 60 ]; do
        k=$((k + 1)); { [ $((k % 3)) = 0 ] && printf 'press dswitch_r_flipper\nsleep 0.6\n'; printf 'press dswitch_start\nsleep 1.5\n'; } > "$OUT/ini.txt"
        (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$OUT/ini.txt") > "$OUT/ini.log" 2>&1
    done
    say "$1: $k press(es) at the name entry"
    printf 'wait posted to the board 60\nmark\nwaitnew attract item 1 up: text card 240\nsleep 2\nshot %s\n' "$OUT/$1_card_after.png" > "$OUT/$1_end.txt"
    drive "$1_end"
}
# steps <name> <the week's mode> <its switch> <the waiting mode> <its switch>
steps() {
    echo "wait game state 2 -> 4 300
wait weekly challenge: week \d+ has $2 90
mark
waitnew attract item 1 up: text card 200
sleep 2
shot $OUT/$1_card.png
sleep 6
autodrain 0
press dswitch_coin_1
sleep 1
press dswitch_coin_1
sleep 1
press dswitch_start
wait game state \d+ -> 5 90
sleep 3
plunge
sleep 6
mark
press $5
waitnew $4.*waits for its week 10
shot $OUT/$1_refused.png
press $3
sleep 2
shot $OUT/$1_playing.png
press $3
sleep 1
press $3
sleep 18"
    for _ in 1 2 3 4; do echo "press dswitch_plumb_tilt
sleep 2
press dswitch_plumb_tilt
sleep 2
press dswitch_plumb_tilt
sleep 4
drain
sleep 14
plunge
sleep 5"; done
}
echo 0 > "$OUT/offset"; rm -f "$OUT/state.json" "$OUT/server.out"
steps week1 "$K" "$ONE" "$R" "$TWO" > "$OUT/week1.txt"; steps week2 "$R" "$TWO" "$K" "$ONE" > "$OUT/week2.txt"
printf 'wait game state 2 -> 4 300\nwait weekly challenge: week \\d+ has %s 90\nmark\nwaitnew attract item 1 up: text card 200\nsleep 2\nshot %s\n' "$K" "$OUT/server_off_card.png" > "$OUT/week3.txt"
serve; sleep 2; boot 1; drive week1; initials week1; kill $SRV; echo 604800 > "$OUT/offset"
serve; sleep 2; boot 2; drive week2; initials week2; kill $SRV; SRV=
boot 3; drive week3
say "PASS $TITLE"
