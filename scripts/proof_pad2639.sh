#!/bin/bash
# proof_pad2639.sh <beetlejuice|alice|dune|predator> <1|2> <staged dir> <out dir>
#
# PAD-2639: a light show for each added song, on one game's rig, hidden and muted (as root in PAD-Runtime). Boots the
# game with proof_pad2639_stage.py's folder, sets Music Mode 2 on the settings page when asked to, plays a game of a few
# balls so its songs start again and again, and keeps the runtime's lines about sounds and light shows.
# Dune needs BOF_KEYS (the app's title_keys()) in the environment, never on the command line.
set -u
TK=$1; MODE=$2; IN=$3; OUT=$4
R=$(cd "$(dirname "$0")/.." && pwd)
L=$R/tools/spike2_emu/riglock.sh
WHO=PAD-2639
I=${PAD_IMAGES:-"/mnt/e/D-drive backup 2026-12-23/Pinball/images"}
mkdir -p "$OUT"
S=
for k in $(seq 1 120); do
    S=$(bash "$L" take --any "$WHO" "added-song light shows, $TK" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 15
done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0
case $TK in
    beetlejuice) T=$R/tools/spooky_emu; UPD="$I/Spooky/v2026.09.15.11.beetlejuice"; export PAD_AUDIO=0 SPK_PAD_OVERLAY=$IN/pad
                 . "$T/spkpath.sh"; LOG=$SPK_RIG/logs/padunity.log; STORE=$SPK_RIG
                 tap() { (cd "$T" && python3 sw.py "$1" pulse 300); }; sw() { (cd "$T" && python3 sw.py "$1" "$2"); }
                 LF=lflip; RF=rflip; coin() { tap coin; }; start() { tap start; }
                 plunge() { (cd "$T" && python3 sw.py plunge); }; drain() { (cd "$T" && python3 sw.py drain); } ;;
    alice)       T=$R/tools/spooky_emu/proc; UPD="$I/Spooky/ac-gamecode.pkg"; export PAD_AUDIO=0 SPK_PAD_OVERLAY=$IN/pad
                 . "$T/sppath.sh"; LOG=$SPP_RIG/game/code/pad/padmodes.log; STORE=$SPP_RIG/game
                 tap() { bash "$T/sw.sh" tap "$1" 200; }; sw() { bash "$T/sw.sh" sw "$1" "$([ "$2" = on ] && echo 1 || echo 0)"; }
                 LF=flipperLwL; RF=flipperLwR; coin() { tap coin1; }; start() { tap startButton; }
                 plunge() { tap launchBallButton; }; drain() { bash "$T/sw.sh" drain; } ;;
    dune)        T=$R/tools/bof_emu; UPD="$I/BoF/dune.fun"; export PAD_AUDIO=0 BOF_TITLE=dune BOF_PAD_OVERLAY=$IN/pad
                 . "$T/bofpath.sh"; LOG=$BOF_RIG/pad/pad_modes.log; STORE=$BOF_ROOT/home/dune
                 PORT=$T/modes/ports/dune-2026.11.10.json
                 bofn() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["switch_ids"][sys.argv[2]])' "$PORT" "$1"; }
                 tap() { bash "$T/ctl.sh" tap "$1"; }; sw() { bash "$T/ctl.sh" sw "$1" "$([ "$2" = on ] && echo 1 || echo 0)"; }
                 LF=$(bofn flipper_button_ll); RF=$(bofn flipper_button_lr); coin() { tap "$(bofn coin_1)"; }; start() { tap "$(bofn start)"; }
                 plunge() { tap "$(bofn launch)"; sleep 1; bash "$T/ctl.sh" plunge; }
                 drain() { for _ in 1 2 3; do tap "$(bofn tilt)"; sleep 4.5; done; sleep 3; bash "$T/ctl.sh" drain; } ;;      # a ball saver serves a drained ball back, so tilt first
    predator)    T=$R/tools/pb_emu; UPD="$I/Pinball Brothers/pbpp_predator_game_1_0_1.upd"; export PADVM_DIR=$IN/vm
                 unset PAD_AUDIO; . "$T/pbpath.sh"; LOG=$PB_RIG/vm/padvm.log; STORE=$PB_RIG
                 tap() { bash "$T/ctl.sh" tap "$1"; }; sw() { bash "$T/ctl.sh" sw "$1" "$([ "$2" = on ] && echo 1 || echo 0)"; }
                 LF=8; RF=16; coin() { tap 5; }; start() { tap 10; }
                 plunge() { bash "$T/ctl.sh" plunge; }
                 LI=32; RI=51
                 drain() { local _; for _ in 1 2 3 4 5; do tap "$LI"; sleep 0.6; tap "$RI"; sleep 0.6; done; sleep 22; bash "$T/ctl.sh" drain; } ;;      # past the ball saver
esac
[ $TK = beetlejuice ] && PLAYERS="1 2 3 4" && BALLS="1 2 3 4 5 6"          # each ball has its own song: ball 1 four times
( while sleep 60; do bash "$L" use "$S" "$WHO" "added-song light shows, $TK" >/dev/null 2>&1 || true; done ) &
KEEP=$!
cleanup() {
    cp "$LOG" "$OUT/runtime.log" 2>/dev/null
    [ -f "$T/killgame.sh" ] && bash "$T/killgame.sh" >/dev/null 2>&1; [ -f "$T/stop.sh" ] && bash "$T/stop.sh" >/dev/null 2>&1
    kill $KEEP 2>/dev/null; bash "$L" release "$S" "$WHO" >/dev/null 2>&1
}
trap cleanup EXIT
say() { echo "[$(date +%T)] $*"; }
{
say "$TK, Music Mode $MODE, slot $S (hidden, muted)"
rm -f "$LOG"; find "$STORE" -name pad_settings.cfg -print -delete 2>/dev/null
timeout 1200 bash "$T/watch.sh" "$UPD" > "$OUT/watch.log" 2>&1 & W=$!
ok=0
for i in $(seq 1 200); do
    grep -aqE 'light shows: [0-9]+ of [0-9]+ lights on this machine' "$LOG" 2>/dev/null && { ok=1; break; }; sleep 3
done
[ $ok = 1 ] || { say "the shows never loaded"; tail -4 "$OUT/watch.log"; grep -a "light\|rror" "$LOG" | tail -5; exit 3; }
say "the shows are loaded"; sleep 25
if [ "$MODE" = 2 ]; then
    say "settings page: Music Mode, one RIGHT"
    sw $LF on; sw $RF on; sleep 7; sw $LF off; sw $RF off; sleep 2; tap $RF; sleep 1.5
    sw $LF on; sw $RF on; sleep 0.8; sw $LF off; sw $RF off; sleep 3
    find "$STORE" -name pad_settings.cfg -exec cat {} \; 2>/dev/null
fi
say "a game"
for k in 1 2 3 4; do coin; sleep 1.2; done
for k in ${PLAYERS:-1}; do start; sleep 1.5; done; sleep 9; plunge; sleep 9
for k in ${BALLS:-1 2 3 4}; do say "drain $k"; drain; sleep 11; plunge; sleep 8; done
say PROOF-DONE
} > "$OUT/run.txt" 2>&1
grep -aE "light show|sounds: .*->|settings page" "$LOG" | grep -av "plays with\| ms in: .* ms in" > "$OUT/lines.txt"
