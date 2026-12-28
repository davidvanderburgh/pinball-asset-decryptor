#!/bin/bash
# PAD-2645 on Guns N' Roses, hidden and muted: the score feed asks the players for their initials.  Run as root in Ubuntu:
#   bash proof_pad2645_jjp.sh <out dir>
# A card with a mode: a two-player game (Yes, JIM and BEA), a game answered No, a game whose player types a name for the
# game's own high score (not asked again), a game with the CUSTOM CODE row Off.  Then a card of only the score feed.  What
# the machine posted is in posts.txt, everything else in jjpmodes_*.log; film.mkv is the first asking.
set -u
PART=${2:-all}   # all, film (the two-player game alone), two (the two-player game, then the row), high (from the high score game on) or row (the CUSTOM CODE row alone)
OUT=$1; ISO=${JJP_ISO:-/mnt/e/D-drive backup 2026-12-23/Pinball/images/JJP/GunsNRoses-v03.03.iso}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd); WHO=PAD-2645; PORT=18645
bash "$T/jjplock.sh" take $WHO "initials on Guns N' Roses" || exit 75
rm -rf "$OUT/modes" "$OUT/alone"; mkdir -p "$OUT/modes" "$OUT/alone"; exec > >(tee "$OUT/run.txt") 2>&1
export PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO; unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log; FILM=; ADJ=/nonexistent; SEEN=0; SRV=
( while sleep 60; do bash "$T/jjplock.sh" use $WHO "initials on Guns N' Roses" > /dev/null 2>&1; done ) & KEEP=$!
trap 'kill $KEEP $FILM $SRV 2>/dev/null; bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; cp -p "$OUT"/adj/* "$ADJ/" 2>/dev/null; bash "$T/jjplock.sh" release $WHO' EXIT
A=switch_target_jam; : > "$OUT/posts.txt"
python3 - $PORT "$OUT/posts.txt" <<'PY' &
import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        with open(sys.argv[2], "ab") as f: f.write(body + b"\n")
        self.send_response(204); self.end_headers()
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
PY
SRV=$!
FEED="feed http://127.0.0.1:$PORT/scores\ntitle Guns N' Roses 03.03\nport GunsNRoses 03.03\ninitials\n"
printf 'game = GunsNRoses\ningame_state = 5\n' > "$OUT/alone/title.cfg"; cp "$T/modes/examples/GunsNRoses-v03.03/title.cfg" "$OUT/modes/title.cfg"
printf "$FEED" | tee "$OUT/modes/scorefeed.cfg" > "$OUT/alone/scorefeed.cfg"
printf "name = RICH\ntitle = RICH\nstart = $A\nshots = switch_orbit_right_hi\npoints = 90000000000\nseconds = 9\n" > "$OUT/modes/1_rich.mode"
MODES=modes
build() {    # build <tools dir> <so>
    rm -f "$2"
    JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$2" bash "$1/buildmods.sh" > "$2.log" 2>&1
    { [ -f "$2" ] && ! grep -q "^FAIL" "$2.log"; } || { say "BUILD FAILED: $1"; tail -n 5 "$2.log"; exit 5; }
}
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
build "$T" "$OUT/new.so";
adj() { [ -f "$OUT/adj/$1" ] || cp -p "$ADJ/$1" "$OUT/adj/$1"; python3 -c 'import struct,sys; open(sys.argv[1],"wb").write(struct.pack("<q",int(sys.argv[2])))' "$ADJ/$1" "$2"; }
boot() {     # boot <so>
    export JJP_MODS_SO="$OUT/$1.so" JJP_MODS_DIR="$OUT/$MODES"
    bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
    unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1; hostname Eagle
    local pid=; for _ in $(seq 120); do pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2; done
    if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log; then say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; exit 2; fi
    printf 'wait game state 2 -> 4 300\nsleep 25\n' | drive; say "booted $1"
    grep -a "score feed" "$LOG" | cut -c1-200 | sed 's/^/    /'; SEEN=$(wc -l < "$LOG")
}
drive() { local f; f=$(mktemp "$OUT/steps.XXXX"); cat > "$f"; (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$f") >> "$OUT/drive.log" 2>&1; local rc=$?; rm -f "$f"; return $rc; }
has() { local c; c=$(grep -aEc "$1" "$LOG" 2>/dev/null); echo "${c:-0}"; }
off() { bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; sleep 2; cp -f "$LOG" "$OUT/jjpmodes_$1.log"; cp -f /var/tmp/jjp_game.log "$OUT/game_$1.log"; }
ball() {     # ball <steps> [s] [first] [before]: before, up, first, played, s seconds more, down
    printf '%bsleep 2\nplunge\nsleep 1.5\n%bsleep 1\npress switch_bumper_left\nsleep 0.6\npress switch_bumper_left\nsleep 0.6\npress %s\nsleep 1\n%bsleep %s\npress switch_outlane_left\nsleep 0.3\ndrain\n' "${4:-}" "${3:-}" switch_orbit_right_hi "$1" "${2:-1}" | drive
}
initials() {     # initials <players> [shot name]: JIM, then BEA; every letter starts at A, the one left of it ends the name
    local p i
    for _ in $(seq 90); do tail -n +$((SEEN + 1)) "$LOG" | grep -aqE 'game state [0-9]+ -> 10' && break; sleep 0.5; done
    for p in $(seq "$1"); do
        {   printf 'sleep 2.5\n'; local w=(9 8 12) n; [ "$p" = 2 ] && w=(1 4 0)
            for i in 0 1 2 3; do
                [ $i = 3 ] && printf 'shot %s\n' "$OUT/initials_p$p${2:-}.png"
                n=${w[$i]:--1}
                [ "$n" -lt 0 ] && printf 'press dswitch_l_flipper_lo\nsleep 0.2\n'
                [ "$n" -gt 0 ] && rep 'press dswitch_r_flipper_lo\nsleep 0.2\n' "$n" | sed 's/\\n/\n/g'
                printf 'press dswitch_start\nsleep 0.5\n'
                [ $i = 3 ] && printf 'sleep 1\nshot %s\n' "$OUT/named_p$p${2:-}.png"
            done; } | drive
        [ "$p" = "$1" ] && for _ in 1 2; do sleep 5; grep -aE 'game state [0-9]+ -> ' "$LOG" | tail -n 1 | grep -q -- '-> 10' || break; printf 'press dswitch_start\nsleep 0.6\n' | drive; done   # a press got lost
    done
}
film() { JJPD=${JJP_NESTED:-:1}; ffmpeg -y -loglevel error -f x11grab -framerate 12 -i "$JJPD" -c:v libx264 -preset ultrafast -crf 20 "$OUT/$1.mkv" < /dev/null 2> "$OUT/film.log" & FILM=$!; }
cut_film() { kill -INT $FILM; wait $FILM 2>/dev/null; FILM=; }
GO='press dswitch_coin_1\nsleep 1\npress dswitch_coin_1\nsleep 1\nmark\npress dswitch_start\nwaitnew game state \\d+ -> 5 90\n'
next_game() {    # Start, again each 2 s till the game takes it: how long it is deaf after a game
    local i; for i in $(seq 12); do printf 'mark\npress dswitch_start\nwaitnew game state \\d+ -> 5 2\n' | drive && { say "Start taken at press $i"; return; }; done; say "Start did not come back"
}
start() { printf "$GO" | drive || say "no ball"; }
said() { say "$1"; tail -n +$((SEEN + 1)) "$LOG" | grep -aE "score feed|custom code: score|entered as|game state [0-9]+ -> (2|4|5|10)$" | cut -c1-190 | sed 's/^/    /'; SEEN=$(wc -l < "$LOG"); say "posts so far: $(wc -l < "$OUT/posts.txt")"; }
R='press dswitch_r_flipper_lo\nsleep 0.35\n'; L='press dswitch_l_flipper_lo\nsleep 0.35\n'; S='press dswitch_start\nsleep 0.6\n'
rep() { local i; for i in $(seq "$2"); do printf '%s' "$1"; done; }
asked() { printf 'wait asking whether to send game %s 120\nsleep 1\n' "$1" | drive || say "NOT ASKED about game $1"; }
COIN='press dswitch_coin_1\nsleep 0.6\n'
bash "$T/jail.sh" > "$OUT/jail.log" 2>&1; mkdir -p "$OUT/adj"
where() { ls -d "$JAIL"/jjpe/gen1/*/vf/adj 2>/dev/null | head -1; }
[ -n "$(where)" ] || boot new                        # the game makes its settings on its first start
ADJ=$(where); [ -n "$ADJ" ] || { say "NO SETTINGS FOLDER"; exit 3; }
rm -f "$ADJ/pad_scoreini"                          # an Off of the last run
adj ballspergame 1; adj ballsavetime 0               # put back at the end
boot new
printf "$(rep "$COIN" 6)" | drive                    # credits to spare: a Start the game got would start a game
if [ "$PART" = all ] || [ "$PART" = two ] || [ "$PART" = film ]; then
ball "" 1 "press dswitch_start\nsleep 1.6\n" "${GO}sleep 14\n"
printf 'mark\nwaitnew game state \\d+ -> 5 40\n' | drive || say "no second ball"
film film; ball "press switch_orbit_right_hi\nsleep 1\n"; asked 1
printf "shot $OUT/ask_yes.png\n${R}shot $OUT/ask_no.png\n${L}${S}" | drive; initials 2
printf "shot $OUT/after_names.png\nwait game 1 posted 60\nsleep 1\nshot $OUT/sent.png\n" | drive || say "game 1 was not posted"
cut_film; said "TWO PLAYERS, YES"
[ "$PART" = film ] && { off film; say "PART DONE"; exit 0; }
fi
if [ "$PART" = all ]; then
next_game
ball ""; asked 2; printf "${R}${S}sleep 2\nshot $OUT/no_after.png\nsleep 8\n" | drive; said "ONE PLAYER, NO"
fi; case $PART in all) N=3;; high) N=1;; row) N=0;; two) N=1;; esac
if [ "$PART" != row ] && [ "$PART" != two ]; then
next_game
ball "press $A\nsleep 1\npress switch_orbit_right_hi\nsleep 1\npress switch_orbit_right_hi\n" 9; asked $N; printf "$S" | drive
initials 1 high; printf "wait game $N posted 60\nsleep 1\n" | drive || say "game $N was not posted"; said "A HIGH SCORE NAME"
fi
K='press dswitch_%s\nsleep 1.2\n'
keys() { local k; for k in "$@"; do printf "$K" "$k"; done; }
{ keys enter plus enter plus enter minus enter; printf 'sleep 1\nshot %s\n' "$OUT/row_on.png"; keys enter minus enter; printf 'shot %s\n' "$OUT/row_off.png"
  keys cancel cancel cancel cancel cancel; printf 'sleep 3\nshot %s\n' "$OUT/menu_left.png"; } | drive      # the row Off, as the operator does it
next_game
ball ""; printf "wait game $((N + 1)) posted 90\n" | drive || say "the game was not posted"; sleep 2; said "THE ROW OFF"; next_game          # Start after a game nobody was asked about, to compare
[ "$PART" = all ] || [ "$PART" = two ] || { off "$PART"; say "PART DONE"; exit 0; }
off modes
MODES=alone; boot new
{ keys enter plus enter plus enter plus enter; printf 'sleep 1\nshot %s\n' "$OUT/row_back_on.png"; keys cancel cancel cancel cancel cancel; printf 'sleep 3\n'; } | drive   # the Off was remembered
printf "$(rep "$COIN" 3)" | drive; start; ball ""; asked 1
printf "shot $OUT/alone.png\n$S" | drive; initials 1 alone; printf 'wait game 1 posted 60\n' | drive || say "game 1 was not posted"; said "ONLY THE SCORE FEED"; off alone
cut -c1-400 "$OUT/posts.txt"
say "PROOF DONE"
