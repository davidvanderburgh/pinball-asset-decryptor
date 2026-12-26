#!/bin/bash
# PAD-2470 emulator proof on a Spike 3 title: outside the play times Start asks for the PIN, a wrong one starts nothing, the
# right one starts a game and the lock is back after it; inside them Start starts a game, and nobody joins it after them.
#   (root, WSL)  bash proof_pad2470_s3.sh <card> <stage dir> <out dir>
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd); T=$W/tools/spike3_emu
CARD=$1 STAGE=$2 OUT=$3 SO=$W/tools/spike2_emu/modes/sdk/prebuilt/mode64.so
mkdir -p "$OUT"; rm -f "$OUT"/*; N=$(bash "$T/s3slot.sh" free); SD=/var/tmp/pad-s3/slot$N; D=$SD/connectivity.up/dump
rm -f "$D/mode.log"
say() { echo "$(date +%T) $*" | tee -a "$OUT/timeline.txt"; }
PAD_HIDDEN=1 PAD_S3_MODE_SO=$SO PAD_S3_MODE_FILES=$STAGE \
    bash "$T/s3run.sh" "$CARD" --slot "$N" --fresh --bus --bridge --secs "${SECS:-900}" > "$OUT/s3run.log" 2>&1 < /dev/null & RUN=$!
say "slot $N"
P() { python3 "$T/s3press.py" "$@" > /dev/null 2>&1 < /dev/null; }
sw() { P sw "$N" "$1" "${2:-150}"; }
shot() { f=$(ls -t "$SD/frames/"*.png 2>/dev/null | sed -n 2p); [ -n "$f" ] && cp "$f" "$OUT/$1.png"; }
end() { [ "$1" = PASS ] || kill -0 $RUN 2>/dev/null || set -- "RIG the game died: $(sed -n "s/.*s3run\]  *\([0-9]* = .*\)/\1/p" "$OUT/s3run.log" | tail -1) (at: $1)"
    shot "end"; cp "$D/mode.log" "$OUT/mode.log"; kill $RUN 2>/dev/null; sleep 3; say "$1"; echo JOB DONE; exit; }
mem() { python3 "$W/scripts/proof_pad2470_s3mem.py" "$G" "$SO" "$@"; }
count() { grep -ac -- "$1" "$D/mode.log" 2>/dev/null; }
upto() { local n=$1 i; for i in $(seq 1 "$3"); do [ "$(count "$2")" -gt "$n" ] && return 0; sleep 0.5; done; return 1; }
sw_for() { local n; n=$(count "$2"); sw "$1"; upto "$n" "$2" "${3:-14}"; }
tap() { local i; for i in $(seq 1 "$2"); do sw "$1" 130; sleep 0.4; done; }
players() { mem read "$(sed -n 's/^data coop_players  *\(0x[0-9a-fA-F]*\).*/\1/p' "$STAGE/game.port")"; }
S="START BUTTON" L="LEFT FLIPPER BUTTON" R="RIGHT FLIPPER BUTTON" SL="LEFT SLINGSHOT"
# some titles write L / R for LEFT / RIGHT
named() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); n=sys.argv[2]; s=n.replace("LEFT ","L ").replace("RIGHT ","R "); print(next((x for x in [n, s] + sys.argv[3:] if x in d), n))' "$SD/switches.json" "$@"; }
for i in $(seq 1 200); do grep -qaE "play times: (armed|off|no )" "$D/mode.log" 2>/dev/null && break; kill -0 $RUN 2>/dev/null || end "FAIL the run ended: $(tail -1 "$OUT/s3run.log")"; sleep 1; done
grep -qa "play times: armed" "$D/mode.log" || end "FAIL not armed: $(grep -a 'play times' "$D/mode.log" | tail -1)"
for p in $(pgrep -f game); do grep -q "slot$N/" "/proc/$p/mountinfo" 2>/dev/null && [ -e "/proc/$p/root/connectivity/dump/mode.log" ] && [ ! -e "/proc/$p/root/mnt/c" ] && G=$p; done
[ -n "$G" ] || end "FAIL no game process"
L=$(named "$L"); R=$(named "$R"); SL=$(named "$SL" "RIGHT SLINGSHOT" "R SLINGSHOT"); TILT=$(named "TILT PENDULUM" "PLUMB BOB TILT" "TILT")
say "armed, game process $G; $(mem hours 0 1)"
# a first boot stops at GAME SETUP, left by a held Start: before the lock, which hides Start
for i in $(seq 1 9); do sleep 6; P gamesetup "$N"; done
for i in $(seq 1 60); do mem clock "$(cat "$STAGE/clockrec")" > /dev/null; [ "$(count 'outside the hours')" -gt 0 ] && break; sleep 2; done
[ "$(count 'outside the hours')" -gt 0 ] || end "FAIL never outside the hours"
say "locked"; sleep "${ATTRACT:-15}"; P coin "$N" 6; sleep 2
ok=0; for i in $(seq 1 12); do sw_for "$S" 'PIN panel opens (Start)' && { ok=1; break; }; P gamesetup "$N"; sleep 8; done
[ $ok = 1 ] || end "FAIL Start opened no panel"
sleep 1.5; shot panel; say "panel, players $(players)"
tap "$S" 3; sw_for "$S" 'opens (again: wrong PIN)' || end "FAIL a wrong PIN was not refused"
sleep 1.5; shot wrong; p0=$(players)
tap "$R" 2; tap "$S" 1; tap "$R" 5; tap "$S" 1; tap "$L" 2; tap "$S" 1; sw_for "$S" 'the PIN is right' || end "FAIL the right PIN was not taken"
sleep 12; shot game; say "PIN taken, players $p0 -> $(players)"
# asked whether a player may join before the PIN was right: a game had begun behind the panel
[ "$(sed '/the PIN is right/q' "$D/mode.log" 2>/dev/null | grep -ac 'no player is added')" = 0 ] || end "FAIL a game began behind the panel"
[ "$(players)" = 1 ] || end "FAIL the PIN gave $(players) players"
over() { local n b; n=$1; for b in $(seq 1 14); do sw "ACTION BUTTON" 200; sleep 6; sw "$SL" 100; sleep 3
    for _ in 1 2 3 4; do sw "$TILT" 120; sleep 2; done; sleep 3; P drain "$N"
    upto "$n" "the PIN's game is over" 24 && return 0; done; return 1; }
over 0 || end "FAIL the PIN's game never ended"
say "the PIN's game is over"; sleep 20
ok=0; for i in 1 2 3 4 5 6; do sw_for "$S" 'PIN panel opens (Start)' && { ok=1; break; }; sleep 5; done
[ $ok = 1 ] || end "FAIL no panel after the PIN's game"
upto 0 'closes (no button)' 50 || end "FAIL the panel did not close by itself"
n=$(count 'panel opens'); mem hours 0 0; sleep 3; P coin "$N" 4; sleep 2; sw "$S" 200; sleep 12; shot open
say "inside the hours: players $(players)"
[ "$(count 'panel opens')" = "$n" ] || end "FAIL a panel inside the hours"
mem hours 0 1; sleep 3; p0=$(players); for i in 1 2 3 4; do sw "$S" 200; sleep 1.5; done; sleep 2; p1=$(players); shot late
[ "$p0" = "$p1" ] || end "FAIL Start after closing time changed the players: $p0 -> $p1"
[ "$(count 'panel opens')" = "$n" ] || end "FAIL a panel in a running game"
[ "$p0" = 1 ] || end "FAIL no game inside the hours: players $p0"
end "PASS"
