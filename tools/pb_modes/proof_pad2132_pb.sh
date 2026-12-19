#!/bin/bash
# proof_pad2132_pb.sh <vm dir> <out> [upd] - PAD-2132 proof, step 2 (PAD-Runtime, as root, PAD_SLOT and PAD_LABEL set):
# a Queen in the emulator (tools/pbio_emu), hidden and muted, with proof_pad2132_pb.py's mode folder.
#  1. The settings page (both flippers 6 s): its PRACTICE BALL SAVE row set to 10 s, saved.
#  2. The practice menu (both flippers 2 s): PRACTICE: RAMP FRENZY picked, a 2-player game. Each player's ball is the
#     last, Ramp Frenzy starts as the ball reaches play, a flipper is tapped every 4 s so auto quit stays away; its 30 s
#     end, the flippers go off, the ball drains. The game ends after one ball each, the feed does not post it, and the
#     menu comes back on the same pick.
#  3. From that menu, the game's own COMBO picked, a 1-player game with no flipper pressed: auto quit (5 s) ends it.
set -u
VMD=$1; OUT=$2; UPD=${3:-/mnt/d/Pinball/images/Pinball Brothers/pbq0210G.upd}
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(cd "$HERE/../pbio_emu" && pwd); . "$T/pbiopath.sh"; R=$PBIO_RIG
mkdir -p "$OUT"; rm -f "$OUT/posts.txt"
exec > >(tee "$OUT/run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@" >/dev/null; }
say() { echo "[$(date +%T)] $*"; }
shot() { bash "$T/shot.sh" "$OUT/$1.png" main >/dev/null 2>&1; say "shot $1"; }
tap() { ctl tap "$1"; sleep "${2:-1.3}"; }
count() { grep -c "$1" "$LOG"; }
shooter() { bash "$T/ctl.sh" state | grep -qE "'shooter': (1|True)|\"shooter\": (1|true)"; }
waitlog() { for _ in $(seq 1 "$2"); do grep -q "$1" "$LOG" && return 0; sleep 0.5; done; return 1; }
both() { ctl sw 77 1; ctl sw 78 1; sleep "$1"; ctl sw 77 0; ctl sw 78 0; sleep 1.5; }
# play_ball <tap flippers 0|1>: plunge, then wait for the ball's end (the flippers tapped every 4 s, or never)
play_ball() {
    for _ in $(seq 1 60); do shooter && break; sleep 1; done
    sleep 2; ctl plunge; sleep 2; tap 4 1.5
    local ends; ends=$(count "practice ball is over")
    for i in $(seq 1 60); do
        [ "$(count "practice ball is over")" -gt "$ends" ] && return 0
        if grep -q "the flippers are off\|FLIPPERS LIVE" <(tail -n 5 "$LOG"); then ctl drain; sleep 3; continue; fi
        if [ "$1" = 1 ]; then tap 77 0.3; fi
        sleep 3.7
        if shooter && [ "$i" -gt 3 ]; then ctl plunge; fi
    done
    return 1
}
export PAD_VISIBLE=0
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$OUT/watch.log" 2>&1
grep -q "running=1\|attract" "$OUT/watch.log" || { say "the game did not come up"; tail -5 "$OUT/watch.log"; exit 3; }
LOG=$R/vm/padvm.log
NS=$(cat "$R/ns.pid")
nsenter -t "$NS" -n busybox ip addr add 10.99.0.1/32 dev lo 2>/dev/null
nsenter -t "$NS" -n python3 "$HERE/proof_pad2132_pb.py" sink 8099 "$OUT/posts.txt" &
SINK=$!
trap 'kill $SINK 2>/dev/null' EXIT
sleep 5

say "1. settings page: hold both flippers 6 s, to PRACTICE BALL SAVE, Off -> 5 -> 10 s"
both 6
waitlog "settings page: OPEN" 10 && shot p1_page_open
for _ in $(seq 1 20); do grep -q "row PRACTICE BALL SAVE" "$LOG" && break; tap 77 1; done
tap 78 1; tap 78 1.5
shot p2_page_ball_save
tap 77 1.5; shot p3_page_auto_quit
for _ in $(seq 1 23); do tap 78 0.6; done          # 15 s up to 120, Off, 5 s: game 3 quits before COMBO ends
waitlog "Practice Auto Quit = 5 s" 5 || say "auto quit NOT 5 s"
both 0.5
waitlog "settings page: CLOSED" 10
cp "$R/vm/pad_settings.cfg" "$OUT/pad_settings.cfg" 2>/dev/null
sleep 3

say "2. the practice menu: both flippers 2 s, RAMP FRENZY"
both 2
waitlog "practice: the menu OPEN" 10 && shot g1_menu
for _ in $(seq 1 20); do grep -q "modes: practice: RAMP FRENZY" "$LOG" && break; tap 78 1; done
shot g1_menu_pick
for _ in 1 2 3 4 5 6 7 8; do tap 82 1.4; done
tap 75 1.5
waitlog "a practice game" 20 || say "NOT a practice game"
say "game 1, player 1's ball"
play_ball 1 || say "player 1's ball did not end"
waitlog "the practice game is over" 60 && say "game 1 over"
waitlog "the menu OPEN (the practice game is over" 20 && { sleep 1; shot g2_menu_again; }

say "3. the game's COMBO, no flipper: auto quit"
for _ in $(seq 1 25); do grep -q "modes: practice: COMBO" "$LOG" && break; tap 78 1; done
for _ in 1 2 3 4; do tap 82 1.4; done
tap 75 2
waitlog "\"COMBO\" picked" 20 || say "COMBO NOT picked"
for _ in $(seq 1 60); do shooter && break; sleep 1; done
sleep 2; ctl plunge; sleep 2; tap 4 2
waitlog "game's \"COMBO\"" 20 && shot g3_combo
waitlog "with no flipper" 40 && say "auto quit"
E3=$(count "practice ball is over")
for _ in $(seq 1 20); do [ "$(count "practice ball is over")" -gt "$E3" ] && break; shooter && { ctl plunge; sleep 1.5; }; ctl drain; sleep 3; done
waitlog "practice game is over (not posted" 60
sleep 6
echo "--- padvm.log"
grep "modes: practice\|settings page\|modes: ball\|score feed\|not posted" "$LOG" | tail -80
cp "$LOG" "$OUT/padvm.log"
echo "--- pad_settings.cfg"; cat "$OUT/pad_settings.cfg" 2>/dev/null
echo "--- the test server got"; cat "$OUT/posts.txt" 2>/dev/null
pbio_game_alive && echo "game still running" || echo "GAME GONE"
