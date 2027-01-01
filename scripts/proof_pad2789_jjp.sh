#!/bin/bash
# PAD-2789 on Guns N' Roses, hidden and muted: When a drop target is hit, with standup targets for two banks.  Run as root in Ubuntu:
#   bash proof_pad2789_jjp.sh <modes dir> <out dir> <Title.iso>
# The modes dir is proof_pad2789_jjp_stage.py's, its drops.cpp built.  PAD-2748: proof_pad2748_jjp_stage.py's brings its own steps and
# the states it must log (steps.txt, want.txt); WHO names the ticket.  H0007 = this PC's key is another title's.
set -u
MODES=$1; OUT=$2; ISO=$3; WHO=${WHO:-PAD-2789}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take "$WHO" "drop hits on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
export JJP_MODS_TRACE_LAMPS=1 PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())')
LOG=$JAIL/jjpe/temp/jjpmodes.log
done_() { bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; cp -f "$LOG" "$OUT/jjpmodes.log" 2>/dev/null; bash "$T/jjplock.sh" release "$WHO"; say FINISHED; }
trap done_ EXIT
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -f "$OUT/jjpmodes.so"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$MODES"
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1
hostname Eagle
pid=
for _ in $(seq 1 120); do pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2; done
if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null; then
    say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; tail -n 4 /var/tmp/jjp_game.log; exit 2
fi
say "booted, game pid $pid"
read -r A B C HIT < "$MODES/switches.txt"
cat > "$OUT/steps.txt" <<STEPS
wait game state 2 -> 4 300
sleep 30
autodrain 0
press dswitch_coin_1
sleep 1
press dswitch_coin_1
sleep 1
press dswitch_start
wait game state \\d+ -> 5 90
sleep 3
plunge
sleep 6
STEPS
if [ -f "$MODES/steps.txt" ]; then cat "$MODES/steps.txt"; else cat <<STEPS
press $A
sleep 2
press $HIT
wait SAYS runs 8
sleep 1
press $A
sleep 2
press $B
sleep 2
press $C
sleep 2
STEPS
fi >> "$OUT/steps.txt"
(cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} timeout 480 python3 jjpdrive.py "$OUT/steps.txt") > "$OUT/drive.log" 2>&1; say "driver rc $?"
GOT=$(grep -aoE "SAYS (runs|one|any|idle)" "$LOG" | cut -d' ' -f2 | tr '\n' ' ' | sed 's/ $//')
WANT="any idle runs one any one any any"
[ -f "$MODES/want.txt" ] && { WANT=$(cat "$MODES/want.txt"); GOT=$(grep -aoE 'state = [0-9]+' "$LOG" | cut -d' ' -f3 | tr '\n' ' ' | sed 's/ $//'); }
[ "$GOT" = "$WANT" ] && say "OK $GOT" || { say "FAIL it said: $GOT; not: $WANT"; tail -5 "$OUT/drive.log"; exit 4; }
