#!/bin/bash
# proof_pbmodes_place.sh <form|blocks> <dir> <upd> PF [PLAYED] - PAD-2038's modes that start in the place of one of the
# game's own modes (proof_pbmodes_place.py made <dir>/<form|blocks>), played on an Alien, ABBA or Queen in the emulator
# (tools/pbio_emu), or a Predator on the FAST one (tools/pb_emu), hidden and muted.
# Run as root in PAD-Runtime with PAD_SLOT / PAD_LABEL set. form plays one ball, blocks three (one per start of the
# game's mode); each ball is plunged (and PLAYED's switches tapped in rounds for a game with no skill shot), shot, and
# drained to its end. padvm.log's mode lines are printed at the end.
set -u
KIND=$1; DIR=$2; UPD=$3; PF=$4; PLAYED=${5:-}
VMD=$DIR/$KIND/vm; OUT=$DIR/$KIND/run
case "$(basename "$UPD")" in
    pbpp_*) FAST=1; T=$(cd "$(dirname "$0")/../pb_emu" && pwd); . "$T/pbpath.sh"; R=$PB_RIG ;;
    *) FAST=0; T=$(cd "$(dirname "$0")/../pbio_emu" && pwd); . "$T/pbiopath.sh"; R=$PBIO_RIG ;;
esac
mkdir -p "$OUT"
exec > >(tee "$OUT/run.txt") 2>&1
ctl() { bash "$T/ctl.sh" "$@"; }
say() { echo "[$(date +%T)] $*"; }
shot() { bash "$T/shot.sh" "$OUT/$1.png" main >/dev/null 2>&1; say "shot $1"; }
tap() { ctl tap "$1" >/dev/null; sleep "${2:-1.3}"; }
waitlog() { for _ in $(seq 1 "${2:-30}"); do grep -q "$1" "$LOG" && return 0; sleep 1; done; say "never saw: $1"; return 1; }
count() { grep -c "$1" "$LOG"; }
export PAD_VISIBLE=0
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$OUT/watch.log" 2>&1
grep -q "running=1\|attract" "$OUT/watch.log" || { say "the game did not come up"; tail -5 "$OUT/watch.log"; exit 3; }
LOG=$R/vm/padvm.log
grep "modes:.*go through PAD" "$LOG" || { say "the calls were not hooked"; grep "modes:" "$LOG" | tail; exit 4; }
if [ "$FAST" = 1 ]; then
    eval "$(python3 -c "
import sys; sys.path.insert(0, '$T'); import pbtitles as t; b = t.TITLES['predator']['cabinet']
print('COIN=%d START=%d' % (b['coin'], b['start']))")"
else
    KEY=$(ctl state | python3 -c "import json,sys;print(json.load(sys.stdin)['key'])")
    eval "$(python3 -c "
import sys; sys.path.insert(0, '$T'); import pbiotitles as t; b = t.get('$KEY')['buttons']
print('COIN=%d START=%d' % (b['coin'], b['start']))")"
fi
sleep 3
for _ in 1 2 3 4; do tap $COIN 1.4; done
tap $START 1
if [ "$KIND" = form ]; then BALLS=1; else BALLS=3; fi
for ball in $(seq 1 $BALLS); do
    for _ in $(seq 1 60); do ctl state | grep -qE "\"shooter\": (1|true)" && break; sleep 1; done
    sleep 2
    STARTS=$(count "modes: the game's own .* runs\|ours runs in its place")
    say "ball $ball: plunge"
    ctl plunge >/dev/null; sleep 3; tap $PF 1
    if [ -n "$PLAYED" ]; then
        for _ in $(seq 1 12); do
            [ "$(count "modes: the game's own .* runs\|ours runs in its place")" -gt "$STARTS" ] && break
            for s in $PLAYED; do tap "$s" 1.2; done
        done
    fi
    if [ "$KIND" = form ]; then
        waitlog "ours runs in its place" 30 && waitlog "INPLACE started" 5; sleep 1; shot 1_inplace
        waitlog "INPLACE over" 20
    else
        case $ball in
            1) waitlog "PLACE: start 1" 30; sleep 1; shot 1_pass ;;
            2) waitlog "PLACE: start 2" 30; waitlog "PLACE started" 5; sleep 1; shot 2_ours_first
               waitlog "starts now" 20; sleep 1; shot 2_then_the_games ;;
            3) waitlog "PLACE: start 3" 30; waitlog "PLACE started" 5; sleep 1; shot 3_in_place
               waitlog "PLACE over" 20 ;;
        esac
    fi
    say "drain ball $ball to its end"
    ENDS=$(count "modes: ball [0-9]* of player\|game is over")
    for _ in $(seq 1 25); do
        [ "$(count "modes: ball [0-9]* of player\|game is over")" -gt "$ENDS" ] && break
        if ctl state | grep -qE "\"shooter\": (1|true)"; then ctl plunge >/dev/null; sleep 3; tap $PF 1
        else ctl drain >/dev/null; sleep 3; fi
    done
done
echo "--- padvm.log"
grep "modes:" "$LOG" | tail -80
cp "$LOG" "$OUT/padvm.log"
{ [ "$FAST" = 1 ] && pb_game_alive || { [ "$FAST" = 0 ] && pbio_game_alive; }; } && echo "game still running" || echo "GAME GONE"
