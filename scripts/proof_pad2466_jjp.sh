#!/bin/bash
# proof_pad2466_jjp.sh <out dir> <iso> <target switch> [port] - two players' high scores and the photos beside them on a
# Jersey Jack title, hidden and muted. As root in Ubuntu, on the first JJP rig. A test mode pays each hit of <target switch>
# enough for the table. H0007 = this PC's key is another title's. FACE=1: only the attract, with a photo kept already.
set -u
OUT=$1; ISO=$2; TARGET=$3; PORT=${4:-8868}
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/jjp_emu; WHO=PAD-2466; TITLE=$(basename "$ISO" .iso | sed "s/-v.*//")
bash "$T/jjplock.sh" take "$WHO" "photos on $TITLE" || exit 75
rm -rf "$OUT"; mkdir -p "$OUT/modes"; exec > >(tee "$OUT/run.txt") 2>&1
export PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE PAD_SLOT
. "$T/padpath.sh"
say() { echo "$(date +%H:%M:%S) $*"; }
SRV=; KEEP=
trap 'cp -f "$LOG" "$OUT/jjpmodes.log"; bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; kill $SRV $KEEP; bash "$T/jjplock.sh" release "$WHO"' EXIT
( while sleep 60; do bash "$T/jjplock.sh" use "$WHO" "photos on $TITLE" > /dev/null 2>&1; done ) & KEEP=$!
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log
printf 'game = %s\n' "$TITLE" > "$OUT/modes/title.cfg"
printf 'feed http://127.0.0.1:%s/scores\ntitle %s\n' "$PORT" "$TITLE" > "$OUT/modes/scorefeed.cfg"
printf 'name = Proof\ntitle = PROOF\nstart = %s\nshots = %s\npoints = %s\nseconds = 25\n' "$TARGET" "$TARGET" "${POINTS:-300000000}" > "$OUT/modes/1_proof.mode"
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$OUT/modes"
bash "$T/jjplock.sh" title "$WHO" "$TITLE" || exit 75
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
say "booting $TITLE"
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1
hostname Eagle; pid=
for _ in $(seq 120); do pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2; done
if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log; then say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; exit 2; fi
say "booted"
J=$OUT/server.jsonl; NTH=0
has() { local c; c=$(grep -ac "$1" "$2" 2>/dev/null); echo "${c:-0}"; }
until_more() { local i; for i in $(seq $((${4:-60} * 2))); do [ "$(has "$1" "$2")" -gt "$3" ] && return 0; sleep 0.5; done; say "WAITED IN VAIN: $1"; return 1; }
drive() { NTH=$((NTH + 1)); cat > "$OUT/steps$NTH.txt"; (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$OUT/steps$NTH.txt") >> "$OUT/drive.log" 2>&1; }
shot() { printf 'shot %s\n' "$OUT/$1.png" | drive; }
printf 'wait game state 2 -> 4 300\nsleep 35\n' | drive
say "no app yet:"; grep -a "photos:" "$LOG"
python3 "$W/scripts/proof_pad2466_server.py" "$PORT" "$OUT" ${FACE:+--seed "$TITLE" PAD 123456789} > "$OUT/server.out" 2>&1 & SRV=$!
until_more '"mode": ' "$J" 0 60
if [ -z "${FACE:-}" ]; then
    {   printf 'press dswitch_start\nsleep 2.5\npress dswitch_start\nsleep 2.5\n'
        for b in 1 2 3 4 5 6; do
            printf 'sleep 10\n'; for _ in $(seq $((3 + b % 2))); do printf 'press %s\nsleep 1.5\n' "$TARGET"; done           # player 1 hits once more a ball
            [ $b = 2 ] && printf 'shot %s\n' "$OUT/play.png"
            printf 'sleep 16\npress switch_outlane_left\nsleep 0.3\ndrain\nsleep 1\ndrain\nsleep 9\n'
        done; } | drive
    say "balls done: $(grep -a 'score feed: game' "$LOG" | tail -n 2 | cut -c1-140)"; k=0; told=0
    while [ "$(has 'game state 10 -> ' "$LOG")" = 0 ] && [ $k -lt 60 ]; do         # 10: the initials; after them Start starts a game
        k=$((k + 1)); { printf 'shot %s\n' "$OUT/ini$(printf %02d $k).png"; [ $((k % 3)) = 0 ] && printf 'press dswitch_r_flipper\nsleep 0.6\n'; printf 'press dswitch_start\nsleep 1.5\n'; } | drive
        c=$(has '"event": "high_score"' "$J"); [ "$c" -gt "$told" ] && { told=$c; sleep 9; }      # stored: the next player's page, or attract
    done
    shot after_ini; grep -a high_score "$J" | cut -c1-300
fi
until_more ' is shown (' "$LOG" 0 90; sleep 1.5; shot photo1; sleep 9; shot photo1_gone
n=$(has ' is shown (' "$LOG"); until_more ' is shown (' "$LOG" "$n" 90 && { sleep 1; shot photo2; printf 'press %s\nsleep 0.5\nshot %s\n' "$TARGET" "$OUT/photo2_pressed.png" | drive; }
n=$(has '"list"' "$J"); touch "$OUT/remove"; until_more '"list"' "$J" $((n + 1)) 60; n=$(has ' is shown (' "$LOG")
sleep 60; say "after remove: $(($(has ' is shown (' "$LOG") - n)) more shown"; shot removed
kill $SRV; SRV=; sleep 50; say "the app gone"
grep -a "photos:" "$LOG" | cut -c1-170; say "PROOF DONE"
