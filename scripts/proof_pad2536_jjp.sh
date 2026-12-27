#!/bin/bash
# PAD-2536 on Guns N' Roses, hidden and muted: a high score table on modes with no game type.  Run as root in Ubuntu:
#   bash proof_pad2536_jjp.sh <out dir> [<old tree>]
# With <old tree> (a checkout from before the ticket) its runtime plays a game first: the tables are ignored.  Then the new one: a
# two-player game (both players on both tables, the last run still going at the last drain), a restart (the places are kept), a
# practice game (nothing counted), a challenge game (its own table).  TWO_ONLY=1 stops
# after the two-player game.  Everything is in jjpmodes_*.log; film.mkv is the initials.
set -u
OUT=$1; OLD=${2:-}; ISO=${JJP_ISO:-/mnt/e/D-drive backup 2026-12-23/Pinball/images/JJP/GunsNRoses-v03.03.iso}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd); WHO=PAD-2536
bash "$T/jjplock.sh" take $WHO "score tables on Guns N' Roses" || exit 75
mkdir -p "$OUT/modes"; exec > >(tee "$OUT/run.txt") 2>&1
export PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO; unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log; FILM=; ADJ=/nonexistent; BASE=0; SEEN=0
( while sleep 60; do bash "$T/jjplock.sh" use $WHO "score tables on Guns N' Roses" > /dev/null 2>&1; done ) & KEEP=$!
trap 'kill $KEEP $FILM 2>/dev/null; bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; cp -p "$OUT"/adj/* "$ADJ/" 2>/dev/null; bash "$T/jjplock.sh" release $WHO' EXIT
A=switch_target_jam; C=switch_target_coma; S=switch_orbit_right_hi; LOOK="score_table = 3\nscore_table_every = 20\nscore_table_seconds = 8"
printf 'game = GunsNRoses\ningame_state = 5\npractice = on\n' > "$OUT/modes/title.cfg"
printf "name = HOT STREAK\ntitle = HOT STREAK\nstart = $A\nshots = $S\npoints = 1000\nseconds = 9\n$LOOK\n" > "$OUT/modes/1_hot.mode"
printf "name = LONG RUN\ntitle = LONG RUN\nstart = $C\nshots = $S\npoints = 1000\nseconds = 60\nends_on = clock\n$LOOK\n" > "$OUT/modes/2_long.mode"
printf "name = RIFF\ntitle = RIFF OFF\ngame_type = RIFF OFF\ngame_over = yes\nshots = $S\npoints = 5000\nseconds = 15\n$LOOK\n" > "$OUT/modes/3_riff.mode"
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
build() {    # build <tools dir> <so>
    rm -f "$2"
    JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$2" bash "$1/buildmods.sh" > "$2.log" 2>&1
    { [ -f "$2" ] && ! grep -q "^FAIL" "$2.log"; } || { say "BUILD FAILED: $1"; tail -n 5 "$2.log"; exit 5; }
}
build "$T" "$OUT/new.so"; [ -n "$OLD" ] && build "$OLD/tools/jjp_emu" "$OUT/old.so"
ADJ=$(ls -d "$JAIL"/jjpe/gen1/*/vf/adj 2>/dev/null | head -1); mkdir -p "$OUT/adj"
adj() { [ -f "$OUT/adj/$1" ] || cp -p "$ADJ/$1" "$OUT/adj/$1"; python3 -c 'import struct,sys; open(sys.argv[1],"wb").write(struct.pack("<q",int(sys.argv[2])))' "$ADJ/$1" "$2"; }
adj ballspergame 2; adj ballsavetime 0               # put back at the end
boot() {     # boot <so>
    export JJP_MODS_SO="$OUT/$1.so" JJP_MODS_DIR="$OUT/modes"
    bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
    unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1; hostname Eagle
    local pid=; for _ in $(seq 120); do pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2; done
    if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log; then say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; exit 2; fi
    printf 'wait game state 2 -> 4 300\nsleep 25\n' | drive; say "booted $1"
    grep -a "score table\|score_table" "$LOG" | cut -c1-200 | sed 's/^/    /'; SEEN=$(wc -l < "$LOG")
}
drive() { local f; f=$(mktemp "$OUT/steps.XXXX"); cat > "$f"; (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$f") >> "$OUT/drive.log" 2>&1; local rc=$?; rm -f "$f"; return $rc; }
has() { local c; c=$(grep -aEc "$1" "$LOG" 2>/dev/null); echo "${c:-0}"; }
off() { bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; sleep 2; cp -f "$LOG" "$OUT/jjpmodes_$1.log"; cp -f /var/tmp/jjp_game.log "$OUT/game_$1.log"; }
said() { say "$1"; tail -n +$((SEEN + 1)) "$LOG" | grep -aE "score table|STARTED| over: |ENDED|runs on|game state|practice:|challenge game: (\"|player)|game type:" | cut -c1-190 | sed 's/^/    /'; SEEN=$(wc -l < "$LOG"); }
ball() {     # ball <steps> [s] [first] [before]: before, up, first, played, s seconds more, down
    printf '%bsleep 2\nplunge\nsleep 1.5\n%bsleep 1\npress switch_bumper_left\nsleep 0.6\npress switch_bumper_left\nsleep 0.6\npress %s\nsleep 1\n%bsleep %s\npress switch_outlane_left\nsleep 0.3\ndrain\n' "${4:-}" "${3:-}" $S "$1" "${2:-1}" | drive
}
next() { printf 'mark\nwaitnew game state \\d+ -> 5 40\n' | drive || say "no next ball"; }
hits() { local i; for i in $(seq "$1"); do printf 'press %s\\nsleep 1.2\\n' $S; done; }
initials() {     # initials <players> <entries>: 11 letters each, a flipper turns the letter, Start takes it
    local p i b; b=$(has 'entered as'); BASE=$(has 'on the screen')
    for _ in $(seq 90); do tail -n +$((SEEN + 1)) "$LOG" | grep -aqE 'game state [0-9]+ -> 10' && break; sleep 0.5; done
    for p in $(seq "$1"); do
        {   printf 'sleep 2.5\n'
            for i in 1 2 3 4 5 6 7 8 9 10 11; do
                [ $i = 4 ] && printf 'shot %s\n' "$OUT/initials_p$p.png"
                [ $((i % (p + 1))) = 0 ] && printf 'press dswitch_r_flipper_lo\nsleep 0.4\n'
                printf 'press dswitch_start\nsleep 0.6\n'
            done; } | drive
        for _ in $(seq 5); do sleep 1.5; [ "$(has 'entered as')" -ge $((b + p * $2 / $1)) ] && break; printf 'press dswitch_start\nsleep 0.6\n' | drive; done   # a press got lost
    done
    say "initials: $(($(has 'entered as') - b)) of $2 entered"
}
film() { JJPD=${JJP_NESTED:-:1}; ffmpeg -y -loglevel error -f x11grab -framerate 12 -i "$JJPD" -c:v libx264 -preset ultrafast -crf 20 "$OUT/$1.mkv" < /dev/null 2> "$OUT/film.log" & FILM=$!; }
cut_film() { kill -INT $FILM; wait $FILM 2>/dev/null; FILM=; }
shown() {    # shown <n> <s> <name>: until n tables were on the screen since BASE, a picture of each
    local i; for i in $(seq "$1"); do
        for _ in $(seq $(($2 * 2))); do [ "$(has 'on the screen')" -ge $((BASE + i)) ] && break; sleep 0.5; done
        sleep 0.5; printf 'shot %s\n' "$OUT/$3$i.png" | drive; done; BASE=$((BASE + $1))
}
GO='press dswitch_coin_1\nsleep 1\npress dswitch_coin_1\nsleep 1\nmark\npress dswitch_start\nwaitnew game state \\d+ -> 5 90\n'
start() { printf "$GO" | drive || say "no ball"; }
pick() {     # pick <regex>: a game type menu's line, and Start
    printf 'mark\nhold dswitch_l_flipper_lo,dswitch_r_flipper_lo 1.6\nwaitnew game type menu OPEN 10\nsleep 0.5\n' | drive || say "no menu"
    local i; for i in 1 2 3 4 5 6 7 8; do printf 'mark\nhold dswitch_r_flipper_lo 0.3\nwaitnew game type menu: .*%s 2\n' "$1" | drive && break; done
    printf 'press dswitch_coin_1\nsleep 0.5\nmark\npress dswitch_start\nwaitnew game state \\d+ -> 5 60\n' | drive || say "no ball ($1)"
}
if [ -n "$OLD" ]; then
    boot old; start; ball "press $A\nsleep 1\n$(hits 3)" 9; next; ball ""; sleep 25; said "OLD, one player"; off old
fi
boot new
# Player 2 joins between player 1's launch and first shot, all in one driver: a new one seats the trough again, and the press is lost
ball "press $A\nsleep 1\n$(hits 3)press $S\n" 9 "press dswitch_start\nsleep 1.6\nshot $OUT/joined.png\n" "${GO}sleep 14\n"; next; ball "press $A\nsleep 1\n$(hits 1)" 9; next
ball "press $C\nsleep 1\n$(hits 2)"; next; film film; ball "press $C\nsleep 1\n$(hits 1)shot $OUT/play.png\n"
initials 2 4; shown 2 60 table; sleep 7; cut_film
shown 2 45 attract; said "NEW, two players"; off two
[ -n "${TWO_ONLY:-}" ] && { say "PROOF DONE"; exit 0; }
boot new
pick "RIFF OFF"; ball "$(hits 2)" 12; initials 1 1; shown 1 60 riff; said "CHALLENGE"; sleep 12
pick PRACTICE; ball "press $A\nsleep 1\n$(hits 3)" 9; sleep 22; said "PRACTICE"; off again
for f in "$JAIL"/jjpe/perm/padmodes/*.scores; do echo "== $(basename "$f")"; cat "$f"; done
say "PROOF DONE"
