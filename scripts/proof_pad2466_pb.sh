#!/bin/bash
# proof_pad2466_pb.sh <vm dir> <out dir> <upd> <pop switch> [port] - two players' high scores and the photos beside them on a
# Queen, ABBA or Alien (the pbio rig) or a Predator (tools/pb_emu), one slot, hidden and muted. As root in PAD-Runtime. <vm dir>:
# proof_pad2467_pbstage.py's, with a mode there that pays enough points for each hit of <pop switch>.
set -u
VMD=$1; O=$2; UPD=$3; POP=$4; PORT=${5:-8867}; WHO=PAD-2466; WHAT="photos $(basename "$UPD" .upd)"
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh
rm -rf "$O"; mkdir -p "$O"
say() { echo "$(date +%H:%M:%S) $*"; }
S=; for _ in $(seq 240); do S=$(bash "$L" take --any "$WHO" "$WHAT" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5; done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0
case "$(basename "$UPD")" in
    pbpp_*) T=$W/tools/pb_emu; . "$T/pbpath.sh"; R=$PB_RIG; B="import pbtitles as t; b = t.TITLES['predator']['cabinet']" ;;
    *) T=$W/tools/pbio_emu; . "$T/pbiopath.sh"; R=$PBIO_RIG; B= ;;
esac
LOG=$R/vm/padvm.log
( while sleep 60; do bash "$L" use "$S" "$WHO" "$WHAT" > /dev/null 2>&1; done ) & KEEP=$!
SRV=
trap 'cp "$LOG" "$O/padvm.log"; bash "$T/stop.sh" > /dev/null 2>&1; kill $KEEP $SRV; bash "$L" release "$S" "$WHO"' EXIT
ctl() { bash "$T/ctl.sh" "$@" > /dev/null 2>&1; }
tap() { ctl tap "$1"; sleep "${2:-1.3}"; }
lane() { bash "$T/ctl.sh" state | grep -qE '"shooter": (1|true)'; }
shot() { bash "$T/shot.sh" "$O/$1.png" main > /dev/null 2>&1; }
has() { local c; c=$(grep -ac "$1" "$2" 2>/dev/null); echo "${c:-0}"; }
until_more() { local i; for i in $(seq $((${4:-60} * 2))); do [ "$(has "$1" "$2")" -gt "$3" ] && return 0; sleep 0.5; done; say "WAITED IN VAIN: $1"; return 1; }
say "rig $S, booting"
PADVM_DIR=$VMD bash "$T/watch.sh" "$UPD" > "$O/watch.log" 2>&1
grep -q "running=1\|attract" "$O/watch.log" || { say "the game did not come up"; tail -n 5 "$O/watch.log"; exit 3; }
[ -n "$B" ] || B="import pbiotitles as t; b = t.get('$(bash "$T/ctl.sh" state | python3 -c "import json,sys;print(json.load(sys.stdin)['key'])")')['buttons']"
eval "$(cd "$T" && python3 -c "$B
print('COIN=%d START=%d' % (b['coin'], b['start']))")"
sleep 20; say "no app yet: $(has 'photos:' "$LOG") photos lines"; grep -a "photos:" "$LOG"
nsenter -t "$(cat "$R/ns.pid")" -n python3 "$W/scripts/proof_pad2466_server.py" "$PORT" "$O" > "$O/server.out" 2>&1 & SRV=$!
J=$O/server.jsonl
until_more '"mode": ' "$J" 0 60
for _ in $(seq 17); do tap "$COIN" 1.3; done
tap "$START" 4; tap "$START" 3
for ball in 1 2 3 4 5 6 7 8; do
    [ "$(has 'game 1 over' "$LOG")" -gt 0 ] && break
    for _ in $(seq 40); do lane && break; sleep 1; done
    ctl plunge; sleep 3; for _ in $(seq $((3 + ball % 2))); do tap "$POP" 1; done         # player 1 hits once more a ball
    [ $ball = 2 ] && shot play
    sleep 18; n=$(has 'modes: ball [0-9]* of player\|game 1 over' "$LOG")
    for _ in $(seq 10); do
        lane && { ctl plunge; sleep 4; tap "$POP" 16; }        # the game gave a saved ball back
        ctl drain; sleep 6; [ "$(has 'modes: ball [0-9]* of player\|game 1 over' "$LOG")" -gt "$n" ] && break
    done
done
say "balls done; initials"; k=0
while [ "$(has '"event": "high_score"' "$J")" -lt 2 ] && [ $k -lt 40 ]; do
    k=$((k + 1)); shot "ini$(printf %02d $k)"; [ $((k % 3)) = 0 ] && tap "${RIGHT:-78}" 0.7
    tap "$START" 1.2
done
shot after_ini; grep -a high_score "$J" | cut -c1-300
until_more ' is shown (' "$LOG" 0 90; sleep 2; shot photo1; sleep 1.5; shot photo1b; sleep 6; shot photo1_gone
n=$(has ' is shown (' "$LOG"); until_more ' is shown (' "$LOG" "$n" 90 && { sleep 2; shot photo2; tap "${LEFT:-77}" 0.7; shot photo2_pressed; }
n=$(has '"list"' "$J"); touch "$O/remove"; until_more '"list"' "$J" $((n + 1)) 60; n=$(has ' is shown (' "$LOG")
sleep 60; say "after remove: $(($(has ' is shown (' "$LOG") - n)) more shown"; shot removed
kill $SRV; SRV=; sleep 50; say "the app gone"
grep -a "photos:" "$LOG" | cut -c1-170; say "PROOF DONE"
