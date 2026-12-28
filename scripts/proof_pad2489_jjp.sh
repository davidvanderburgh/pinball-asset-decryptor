#!/bin/bash
# PAD-2489: prove Captions on a JJP title, hidden and muted, with no custom mode.  Run as root in Ubuntu:
#   bash proof_pad2489_jjp.sh <out dir> <iso> <game>
# One boot: the row Off (its default) and a game, no caption; the row On, and photos of the captions as callouts play;
# then the look's rows (Large, Top, Yellow, None).  The words are the sound files' own names, so each photo can be
# checked against the file the log says is playing.
set -u
WHO=${PROOF_WHO:-PAD-2489}
OUT=$1; ISO=$2; GAME=$3
D=$(cd "$(dirname "$0")" && pwd); T=$(cd "$D/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take "$WHO" "captions on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1; rm -f "$OUT"/cap*.png
MODES=$OUT/modes; rm -rf "$MODES"; mkdir -p "$MODES"
export PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO; unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log
finish() { bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; cp -f "$LOG" "$OUT/jjpmodes.log" 2>/dev/null
           bash "$T/jjplock.sh" release "$WHO" > /dev/null 2>&1; say "cleaned up: game killed, lock released"; }
trap finish EXIT
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -f "$OUT/jjpmodes.so"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; grep -m5 "error\|FAIL" "$OUT/build.log"; exit 5; }
printf '# PAD-2489 proof\ngame = %s\ncaptions = on\n' "$GAME" > "$MODES/title.cfg"
say "$(python3 "$D/proof_pad2489_words.py" "$MODES/captions.cfg" "$JJP_ROOT/jjpe/gen1/$GAME") have words"
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$MODES"
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1; hostname Eagle; PID=
for _ in $(seq 1 60); do PID=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$PID" ] && break; sleep 2; done
[ -n "$PID" ] && ! grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log || { say "NO GAME"; tail -n 4 /var/tmp/jjp_game.log; exit 2; }
say "booted, pid $PID"; echo 'wait game state 2 -> 4 300' > "$OUT/b.txt"
(cd "$T" && python3 jjpdrive.py "$OUT/b.txt") > "$OUT/drive_boot.log" 2>&1 || say "attract not seen"; sleep 25
VERDICT=PASS
check() { if [ "$2" = 1 ]; then say "  ok: $1"; else say "  FAIL: $1"; VERDICT=FAIL; fi; }
row() { python3 "$D/proof_pad2131_jjp_setrow.py" "$PID" "$2" "$1" 2>&1 | grep SETROW | sed 's/^/    /'; }
shown() { grep -c 'captions: .*\.[a-z0-9]*: ' "$LOG"; }
play() { printf 'autodrain 0\npress dswitch_coin_1\nsleep 1\npress dswitch_coin_1\nsleep 1\npress dswitch_start\nwait game state \\d+ -> 5 90\nsleep 3\nplunge\nsleep 6\n' > "$OUT/s.txt"
         (cd "$T" && python3 jjpdrive.py "$OUT/s.txt") > "$OUT/drive_start.log" 2>&1; say "game: drive rc=$?, plunges that launched: $(grep -c "plunge: True" "$OUT/drive_start.log")"; }
grab() { (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} bash "$T/grab.sh" "$1") > "$OUT/grab.log" 2>&1; }
shots() {         # shots <name> <how many> <seconds>: a photo as each new caption goes up
    local n=0 was=$(shown) now end=$(($(date +%s) + $3))
    while [ $n -lt "$2" ] && [ "$(date +%s)" -lt $end ]; do
        now=$(shown); if [ "$now" -gt "$was" ]; then
            was=$now; sleep 0.4; n=$((n + 1)); grab "$OUT/$1$n.png"
            say "    $1$n.png: $(date +%T.%1N) $(grep 'captions: ' "$LOG" | tail -n 1 | cut -c1-150)"
        fi; sleep 0.1; done; }
grep "captions\|title.cfg" "$LOG" | sed 's/^/    /' | cut -c1-170 | head -8
check "the row starts Off" "$(grep -q 'captions: the row is Off' "$LOG" && echo 1)"
play; grab "$OUT/off.png"; check "row Off: no caption in the game" "$([ "$(shown)" = 0 ] && echo 1)"
row captions 1; sleep 1; check "the row is On" "$(grep -q 'captions: the row is On' "$LOG" && echo 1)"
HITS=${HITS:-"switch_spinner_center switch_orbit_left_hi switch_target_jam switch_ramp_left_made switch_target_coma switch_lane_top_left"}
keep() { { echo 'autodrain 0'; for _ in 1 2 3 4; do for s in $HITS; do echo "press $s"; echo 'sleep 2'; done; done; } > "$OUT/h.txt"
         (cd "$T" && python3 jjpdrive.py "$OUT/h.txt") > "$OUT/drive_hits.log" 2>&1; }
if [ -n "${REC:-}" ]; then          # PAD-2578: a film of the game's screen (TIMED=1 gives each word a time)
    ( nice ffmpeg -loglevel error -y -f x11grab -draw_mouse 0 -framerate 15 -i "${JJP_NESTED:-:1}" -t 60 -c:v libx264 -preset ultrafast -crf 16 "$OUT/rec.mp4" < /dev/null > "$OUT/rec.log" 2>&1 & )
    echo "    rec from $(date +%T.%N | cut -c1-10)"
fi
keep & shots cap 5 60; wait %1 2>/dev/null
check "captions showed" "$([ "$(shown)" -gt 0 ] && echo 1)"
[ -n "${REC:-}" ] && { say "PROOF $VERDICT"; exit 0; }
row capsize 2; row capplace 1; row capcolor 1; row capback 0
keep & shots look 2 60; wait %1 2>/dev/null
grep "captions" "$LOG" | sed 's/^/    /' | cut -c1-170 | tail -25
say "PROOF $VERDICT"
