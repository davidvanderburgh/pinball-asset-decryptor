#!/bin/bash
# PAD-2496 on Guns N' Roses, hidden and muted: a two-player co-op game with characters, awards and edited handicap levels.
# Run as root in Ubuntu:   bash proof_pad2496_jjp.sh <out dir>        ONE_ONLY=1 stops when player 2 has picked
# Each player picks a character with the flippers and the action button and plays one mode at a handicap of their own (own ball
# save too); the co-op result is followed by the award cards.  The log is jjpmodes_game.log; pick.mkv and cards.mkv are the screen.
set -u
OUT=$1; ISO=${JJP_ISO:-/mnt/e/D-drive backup 2026-12-23/Pinball/images/JJP/GunsNRoses-v03.03.iso}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd); WHO=PAD-2496; WHAT="co-op characters and awards on Guns N' Roses"
bash "$T/jjplock.sh" take $WHO "$WHAT" || exit 75
mkdir -p "$OUT/modes"; exec > >(tee "$OUT/run.txt") 2>&1
export PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO; unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log; FILM=; ADJ=/nonexistent; SEEN=0
( while sleep 60; do bash "$T/jjplock.sh" use $WHO "$WHAT" > /dev/null 2>&1; done ) & KEEP=$!
trap 'kill $KEEP $FILM 2>/dev/null; bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; cp -p "$OUT"/adj/* "$ADJ/" 2>/dev/null; bash "$T/jjplock.sh" release $WHO' EXIT
A=switch_target_jam; S=switch_orbit_right_hi
cat > "$OUT/modes/title.cfg" <<'CFG'
game = GunsNRoses
ingame_state = 5
coop = on
handicap = 2 -2
handicap_levels = 60 75 90 110 150 175
handicap_ball_save = -6 -4 -2 4 10 15
awards = points, mode_points, modes_won: MODE MASTER, modes_started, longest_ball
characters = on
character1 = THE CLOCK | more_time | Modes last longer
character2 = LUCKY | fewer_shots | Modes need fewer shots
character3 = THE STAR | double_points | Modes score double
character4 = THE GUARD | ball_save | Longer ball save
CFG
printf "name = ALPHA\ntitle = ALPHA\nstart = $A\nshots = $S\npoints = 1000\nseconds = 40\ncomplete = 4\ncomplete_points = 5000\n" > "$OUT/modes/1_alpha.mode"
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/new.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/new.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
ADJ=$(ls -d "$JAIL"/jjpe/gen1/*/vf/adj 2>/dev/null | head -1); mkdir -p "$OUT/adj"
adj() { [ -f "$OUT/adj/$1" ] || cp -p "$ADJ/$1" "$OUT/adj/$1"; python3 -c 'import struct,sys; open(sys.argv[1],"wb").write(struct.pack("<q",int(sys.argv[2])))' "$ADJ/$1" "$2"; }
adj ballspergame 1; adj ballsavetime 20               # put back at the end
drive() { local f; f=$(mktemp "$OUT/steps.XXXX"); cat > "$f"; (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$f") >> "$OUT/drive.log" 2>&1; local rc=$?; rm -f "$f"; return $rc; }
has() { local c; c=$(grep -aEc "$1" "$LOG" 2>/dev/null); echo "${c:-0}"; }
said() { say "$1"; tail -n +$((SEEN + 1)) "$LOG" | grep -aE "characters:|co-op:|ball save|STARTED| over: |ENDED|COMPLETE|shots to finish|handicap|game state" | cut -c1-190 | sed 's/^/    /'; SEEN=$(wc -l < "$LOG"); }
film() { ffmpeg -y -loglevel error -f x11grab -framerate 12 -i "${JJP_NESTED:-:1}" -c:v libx264 -preset ultrafast -crf 20 "$OUT/$1.mkv" < /dev/null 2> "$OUT/film.log" & FILM=$!; }
cut_film() { kill -INT $FILM; wait $FILM 2>/dev/null; FILM=; }
hits() { local i; for i in $(seq "$1"); do printf 'press %s\nsleep 1.2\n' $S; done; }

export JJP_MODS_SO="$OUT/new.so" JJP_MODS_DIR="$OUT/modes"
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1; hostname Eagle
pid=; for _ in $(seq 120); do pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2; done
if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log; then say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; exit 2; fi
printf 'wait game state 2 -> 4 300\nsleep 25\n' | drive; said booted

film pick
# player 2 joins between player 1's launch and first shot, all in one driver (a new one seats the trough again)
drive <<STEPS || say "player 1's part FAILED"
autodrain 0
press dswitch_coin_1
sleep 1
press dswitch_coin_1
sleep 1
mark
press dswitch_start
waitnew game state \d+ -> 5 90
sleep 14
plunge
sleep 1.5
mark
press dswitch_start
waitnew player 1 picks from 10
sleep 1.5
shot $OUT/pick1.png
press dswitch_r_flipper_lo
sleep 1.5
shot $OUT/pick2.png
mark
press dswitch_action_button
waitnew player 1 is 5
sleep 1
press switch_bumper_left
sleep 5
press $A
sleep 2
shot $OUT/mode.png
$(hits 5)
sleep 24
press switch_outlane_left
sleep 0.3
mark
drain
waitnew player 2 picks from 60
sleep 1.5
shot $OUT/pick_p2.png
mark
press dswitch_action_button
waitnew player 2 is 5
STEPS
cut_film; said "player 1"
[ -n "${ONE_ONLY:-}" ] && { cp -f "$LOG" "$OUT/jjpmodes_game.log"; exit 0; }
drive <<STEPS || say "player 2's part FAILED"
autodrain 0
sleep 12
plunge
sleep 2
press switch_bumper_left
sleep 5
press $A
sleep 1.5
shot $OUT/mode_p2.png
$(hits 3)
sleep 20
press switch_outlane_left
sleep 0.3
STEPS
printf 'drain\nsleep 8\n' | drive
for _ in $(seq 40); do      # the game's own initials, if it asks: Start takes each letter
    [ "$(has 'co-op: game over')" -ge 1 ] && break
    [ "$(grep -a 'game state' "$LOG" | tail -1 | grep -c -- '-> 10$')" = 1 ] && printf 'press dswitch_start\nsleep 0.5\n' | drive || sleep 1
done
film cards; sleep 1.5; printf 'shot %s\n' "$OUT/result.png" | drive
for i in 1 2 3 4 5; do
    for _ in $(seq 60); do
        [ "$(has "award card $i of")" -ge 1 ] && break
        sleep 0.5
    done
    sleep 0.6; printf 'shot %s\n' "$OUT/card$i.png" | drive
done
sleep 4; cut_film; said "player 2 and the end"; grep -aci "PAD error\|SIGSEGV" "$LOG" | sed 's/^/errors: /'
cp -f "$LOG" "$OUT/jjpmodes_game.log"; cp -f /var/tmp/jjp_game.log "$OUT/game.log"
say "PROOF DONE"
