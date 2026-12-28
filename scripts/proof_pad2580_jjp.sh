#!/bin/bash
# proof_pad2580_jjp.sh <out dir> <iso> <rounds.json> [seconds] - the vote in a Twitch chat on a Jersey Jack title, hidden and
# muted. As root in Ubuntu, on the first JJP rig. One ball is played while the votes of <rounds.json> run (the app's own votes
# and page, a stand-in for Twitch's chat: proof_pad2555_server.py). H0007 = this PC's key is another title's.
# TILT=1: the ball is tilted at the end. OFF_AT=n: the app goes away in the nth vote. FILM=1: film.mkv of the screen.
set -u
OUT=$1; ISO=$2; ROUNDS=$3; FOR=${4:-200}; PORT=8958
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/jjp_emu; WHO=PAD-2580; TITLE=$(basename "$ISO" .iso | sed "s/-v.*//")
bash "$T/jjplock.sh" take "$WHO" "chat votes on $TITLE" || exit 75
rm -rf "$OUT"; mkdir -p "$OUT/modes"; exec > >(tee "$OUT/run.txt") 2>&1
export PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE PAD_SLOT
. "$T/padpath.sh"
say() { echo "$(date +%H:%M:%S) $*"; }
SRV=; KEEP=; FILMER=; LAMPS=
trap 'kill $FILMER 2>/dev/null; bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; kill $SRV $KEEP $LAMPS 2>/dev/null; bash "$T/jjplock.sh" release "$WHO"; echo "JOB OVER"' EXIT
( while sleep 60; do bash "$T/jjplock.sh" use "$WHO" "chat votes on $TITLE" > /dev/null 2>&1; done ) & KEEP=$!
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log
printf 'game = %s\ningame_state = 5\n' "$TITLE" > "$OUT/modes/title.cfg"
printf 'name = JAM SESSION\ntitle = JAM SESSION\nstart = %s\nshots = switch_bumper_left\npoints = 1000\nseconds = 14\n' "${START:-switch_target_jam}" > "$OUT/modes/1_jam.mode"
printf 'feed http://127.0.0.1:%s/scores\ntitle %s\nlive\n' "$PORT" "$TITLE" > "$OUT/modes/scorefeed.cfg"
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$OUT/modes"
python3 "$W/scripts/proof_pad2555_server.py" "$PORT" "$OUT/server" "$ROUNDS" > "$OUT/server.out" 2>&1 & SRV=$!
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
say "booting $TITLE"
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1
hostname Eagle; pid=
for _ in $(seq 120); do pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2; done
if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log; then say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; exit 2; fi
say "booted"
python3 "$W/scripts/proof_pad2580_jjp_lamps.py" "$T" "$OUT/lamps.txt" & LAMPS=$!
if [ -n "${FILM:-}" ]; then
    ffmpeg -y -loglevel error -f x11grab -framerate 20 -i "${JJP_NESTED:-:1}" -c:v libx264 -preset ultrafast -crf 18 "$OUT/film.mkv" < /dev/null 2> "$OUT/film.log" & FILMER=$!
    say "film $(date +%s.%N)"
fi
[ -n "${OFF_AT:-}" ] && ( while [ "$(grep -c '"said": "open"' "$OUT/server/server.jsonl" 2>/dev/null)" != "$OFF_AT" ]; do sleep 0.5; done; sleep 3; kill $SRV; echo "the app is gone" ) &
{   printf 'wait game state 2 -> 4 300\nsleep 25\npress dswitch_coin_1\nsleep 1\npress dswitch_coin_1\nsleep 1\nmark\npress dswitch_start\nwaitnew game state \\d+ -> 5 90\nsleep 2\nplunge\nsleep 2\n'
    for i in $(seq $((FOR / 4))); do printf 'press switch_bumper_left\nsleep 3.5\nshot %s\n' "$OUT/s$(printf %03d "$i").png"; done
    [ -n "${TILT:-}" ] && printf 'press dswitch_plumb_tilt\nsleep 2.5\npress dswitch_plumb_tilt\nsleep 2.5\npress dswitch_plumb_tilt\nsleep 2.5\npress dswitch_plumb_tilt\nsleep 9\n'
    printf 'press switch_outlane_left\nsleep 0.3\ndrain\nsleep 1\ndrain\nsleep 12\n'
} > "$OUT/steps.txt"
(cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$OUT/steps.txt") > "$OUT/drive.log" 2>&1; say "drive: rc=$?"
[ -n "$FILMER" ] && { kill -INT $FILMER; wait $FILMER; FILMER=; }
cp -f "$LOG" "$OUT/jjpmodes.log"; cp -f /var/tmp/jjp_game.log "$OUT/game.log"
grep -a "chat:" "$OUT/jjpmodes.log" | cut -c1-170 | tail -n 40
say "PROOF DONE"
