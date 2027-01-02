#!/bin/bash
# attractproof.sh - expression light shows for attract mode and for a game on the Spike 3 rig (PAD-2835). As root in WSL,
# hidden, muted:
#
#   STAGECARD=<the build in the card store> CARD=<its card image> OUT=<dir> [SLOT=n] [TITLE=fallout_le] \
#     [STOCK=1 | REC=<rec.bin>] bash attractproof.sh
#
# STOCK=1: the card as it is: its lights sampled from its start on, 10 s at a time for SECS s (stock_NNN.rec).
# Else attractshow.py stages an attract show (REC played back, or red), a green show for a game and, with SONG, a blue one
# for that song, and the lights are sampled in attract, in the operator menu, in a game, in the song, after it, and back
# in attract once the balls are drained. Ends with ATTRACT_DONE; exit 0 PASS, 1 FAIL, 2 no run.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../../.." && pwd)
TITLE=${TITLE:-fallout_le}; : "${STAGECARD:?}" "${CARD:?}" "${OUT:?}"
IMG=$CARD; set -a; . "$HERE/titles/$TITLE.env"; set +a; CARD=$IMG
S3=$REPO/tools/spike3_emu; SDK=$REPO/tools/spike2_emu/modes/sdk; PORT=$SDK/ports/spike3/$PORTNAME
say() { echo "[attract] $(date +%T) $*"; }
done_() { say "ATTRACT_DONE $1"; exit "$1"; }
T=/var/tmp/pad-attract-$$; rm -rf "$T" "$OUT"; mkdir -p "$T" "$OUT"
MAP=$(python3 "$HERE/stockshow.py" map "$PORT") || done_ 2
SLOT=${SLOT:-$(bash "$S3/s3slot.sh" free)}; SD=/var/tmp/pad-s3/slot$SLOT; D=$SD/connectivity.up/dump
rec() { bash "$S3/s3launch.sh" --cabrec "$SLOT" "$OUT/$1.rec" "$2" 25 "$MAP" 2>&1 | tail -1; }
look() { [ -s "$OUT/$1.rec" ] && python3 "$HERE/attractshow.py" look "$OUT/$1.rec" | sed "s/^/  $1: /"; }
judge() { python3 "$HERE/attractshow.py" "$@" | tee -a "$OUT/verdict.txt"; }
export PAD_LABEL="${PAD_LABEL:-PAD-2835}" PAD_HIDDEN=1 PAD_S3_AUDIO_OUT=1 PAD_S3_LAMPS=1
say "slot $SLOT"
if [ -n "${STOCK:-}" ]; then
    bash "$S3/s3run.sh" "$CARD" --slot "$SLOT" --fresh --bus --bridge --secs 900 > "$OUT/run.out" 2>&1 & RUN=$!
    T0=$(date +%s); while [ $(($(date +%s) - T0)) -lt "${SECS:-240}" ]; do kill -0 "$RUN" 2>/dev/null || break
        at=$(printf %03d $(($(date +%s) - T0))); R=$(rec "stock_$at" 10); say "$at s: $R $(look "stock_$at")"; sleep 1; done
    F=$(ls "$SD"/frames/frame_*.png 2>/dev/null | sort -t_ -k2 -n | tail -2 | head -1); [ -n "$F" ] && cp "$F" "$OUT/screen.png"
    bash "$S3/s3launch.sh" --stop "$SLOT" > /dev/null 2>&1; wait "$RUN" 2>/dev/null; rm -rf "$T"; done_ 0
fi
python3 "$HERE/attractshow.py" stage "$STAGECARD" "$T/stage" ${REC:+"$REC"} > "$OUT/stage.out" 2> "$OUT/stage.err" \
    || { tail -8 "$OUT/stage.err"; done_ 2; }
eval "$(grep -E '^FILES=' "$OUT/stage.out")"
( cd "$SDK" && CC=$(bash "$S3/xgcc.sh") bash build_mode.sh -a a64 -o "$T/fire64.so" mode_file.c sound_fire_mode.c ) \
    > "$OUT/build.out" 2>&1 || { tail -5 "$OUT/build.out"; done_ 2; }
sed -i '/^only$/d' "$FILES/cabshow.cfg"; [ -f "$FILES/sounds.cfg" ] && sed -i '/^only$/d' "$FILES/sounds.cfg"
printf 'name IDLE TEST\ngame_modes stack\nseconds 5\ntrigger 0x1 99\nshots 0x1\naward 100\n' > "$FILES/mode.cfg"
cp "$FILES/cabshow.cfg" "$OUT/"
PAD_S3_MODE_SO="$T/fire64.so" PAD_S3_MODE_FILES="$FILES" bash "$S3/s3run.sh" "$CARD" --slot "$SLOT" --fresh --bus --bridge \
    --secs "${RUN_SECS:-1500}" > "$OUT/run.out" 2>&1 & RUN=$!
stop() { bash "$S3/s3launch.sh" --stop "$SLOT" > /dev/null 2>&1; wait "$RUN" 2>/dev/null; cp "$D/mode.log" "$OUT/" 2>/dev/null; rm -rf "$T"; }
fire() { local p; printf '%s' "$1" > "$T/fire"           # through the game's own mount namespace, as songshowproof.sh
         for p in $(pgrep -f "/games/"); do
             [ "$(readlink /proc/$p/root)" = "$SD/root" ] || continue
             nsenter -t "$p" -m -- cp "$T/fire" "$SD/root/connectivity/dump/$2" && return
         done; say "no game process to fire $1"; }
# the log line WHAT, seen more than N times, within SECS s
seen() { for _ in $(seq 1 "$3"); do [ "$(grep -ac "$1" "$D/mode.log" 2>/dev/null)" -gt "$2" ] && return 0
         kill -0 "$RUN" 2>/dev/null || return 1; sleep 1; done; return 1; }
count() { grep -ac "$1" "$D/mode.log" 2>/dev/null || true; }
GONE() { say "$1"; grep -a "expression lights" "$D/mode.log" | tail -5; tail -4 "$OUT/run.out"; stop; done_ 2; }
# the last word is a show's start, and has been for 12 s (a first boot opens Guided Setup over attract, where it lets go)
steady() { local a b=; for _ in $(seq 1 15); do a=$(grep -a "expression lights: show" "$D/mode.log" | tail -1); [ "$a" = "$b" ] && [[ $a != *" over ("* ]] && return 0
           b=$a; sleep 12; done; return 1; }
ATTR="in attract mode"; GAME="while a game is played"
sleep 15                                                  # --fresh empties the slot first
seen 'show "Idle".*in attract mode' 0 500 || GONE "the attract show never started"
say "the attract show started: $(grep -a "$ATTR" "$D/mode.log" | head -1)"
steady || GONE "the attract show never settled"
rec attract 15; look attract
if [ -n "${REC:-}" ]; then judge same "$REC" "$OUT/attract.rec"; else judge colour "$OUT/attract.rec" ff0000; fi
python3 "$S3/s3press.py" press "$SLOT" 0; sleep 8         # SELECT: the operator menu
rec menu 5; look menu; F=$(ls "$SD"/frames/frame_*.png 2>/dev/null | sort -t_ -k2 -n | tail -2 | head -1); [ -n "$F" ] && cp "$F" "$OUT/menu.png"
[ -n "${REC:-}" ] || judge not "$OUT/menu.rec" ff0000       # the menu's light tests have the lights to themselves
B=$(count "$ATTR"); [ "$(count "over (attract mode is over, or a menu is open)")" -ge "$B" ] || echo "FAIL the show kept the lights in the menu" | tee -a "$OUT/verdict.txt"
for b in 1 2 3 4; do python3 "$S3/s3press.py" press "$SLOT" "${BACK_BIT:-3}"; sleep 2; done
seen "$ATTR" "$B" 20 && echo "PASS the show came back when the menu closed" | tee -a "$OUT/verdict.txt" || echo "FAIL the show stayed away after the menu" | tee -a "$OUT/verdict.txt"
( ATTRACT_WAIT=${AFTER_MENU:-20} PROOF=game HOLD=900 bash "$HERE/play.sh" "$SLOT" > "$OUT/play.out" 2>&1 ) & PLAY=$!
seen "$GAME" 0 300 || { cat "$OUT/play.out" | tail -5; GONE "no game started"; }
for i in $(seq 1 120); do grep -q "plunge [0-9]*:" "$OUT/play.out" 2>/dev/null && break; sleep 1; done; sleep 3
rec game 8; look game; judge colour "$OUT/game.rec" 00ff00
if [ -n "${SONG-196}" ]; then
    s=${SONG:-196}; fire "$s 255 -1" sound.prio; sleep 1; fire "$s" sound.fire; sleep 5
    rec song 6; look song; judge colour "$OUT/song.rec" 0000ff
    fire "$s" sound.stop; sleep 6; rec after 6; look after; judge colour "$OUT/after.rec" 00ff00
fi
pkill -P "$PLAY" 2>/dev/null; kill "$PLAY" 2>/dev/null
N=$(count "$ATTR")
for d in $(seq 1 16); do
    python3 "$S3/s3press.py" drain "$SLOT" > /dev/null 2>&1; sleep 14; [ "$(count "$ATTR")" -gt "$N" ] && break
    python3 "$S3/s3press.py" plunge "$SLOT" > /dev/null 2>&1; for t in 1 2 3 4; do python3 "$S3/s3press.py" sw "$SLOT" "TILT PENDULUM"; sleep 2; done
done > "$OUT/drain.out" 2>&1
seen "$ATTR" "$N" 90 || GONE "the game never went back to attract"
say "attract again after $d drain(s)"; sleep 4
rec again 15; look again
if [ -n "${REC:-}" ]; then judge same "$REC" "$OUT/again.rec"; else judge colour "$OUT/again.rec" ff0000; fi
grep -a "expression lights" "$D/mode.log" | tail -40; stop
say "$(grep -c PASS "$OUT/verdict.txt") pass, $(grep -c FAIL "$OUT/verdict.txt") fail"
grep -q FAIL "$OUT/verdict.txt" && done_ 1; done_ 0
