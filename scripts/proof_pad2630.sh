#!/bin/bash
# proof_pad2630.sh pb|s1m|spk|apm|bof <dir from proof_pad2630_stage.py> - PAD-2630: modes made from sentences, played in the maker's
# game on this PC's rig (one slot, hidden and muted), as root in PAD-Runtime. The steps are <dir>/hits.txt: a hit has to pay what
# the sentence says, read from the game's own log. Result: <dir>/out (run.txt, game.log, pictures); the last line is PROOF PASS or
# FAIL.
set -u
KEY=$1; D=$(cd "$2" && pwd); O=$D/out; WHO=PAD-2630; V=PASS
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; IM="/mnt/e/D-drive backup 2026-12-23/Pinball/images"
rm -rf "$O"; mkdir -p "$O"; exec > >(tee "$O/run.txt") 2>&1
say() { echo "$(date +%H:%M:%S) $*"; }
S=; for _ in $(seq 120); do S=$(bash "$L" take --any "$WHO" "sentence modes $KEY" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5; done
[ -n "$S" ] || { say "no free rig"; echo "PROOF FAIL"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
( while sleep 60; do bash "$L" use "$S" "$WHO" "sentence modes $KEY" > /dev/null 2>&1; done ) & KEEP=$!
case $KEY in
    pb) T=$W/tools/pbio_emu; . "$T/pbiopath.sh"; LOG=$PBIO_RIG/vm/padvm.log; READY="mode[s]* for this game" ;;
    s1m) T=$W/tools/spike1_emu; export S1_WORK=/var/tmp/PAD-2630-s1; LOG=$S1_WORK/game/padvm/padvm.log; READY="ready in the game program" ;;
    spk) T=$W/tools/spooky_emu; . "$T/spkpath.sh"; . "$T/proc/sppath.sh"; LOG=$SPP_RIG/game/RickAndMorty/pad/padmodes.log
         export SPK_PAD_OVERLAY=$D/pad; READY="PadModes joined" ;;
    apm) T=$W/tools/ap_emu; . "$T/appath.sh"; LOG=$AP_RIG/padmodes.log; export PADMODES_DIR=$D/pad SPK_PAD_OVERLAY=$D/pad; READY="PadModes joined" ;;
    bof) T=$W/tools/bof_emu; export BOF_TITLE=bonjovi BOF_PAD_OVERLAY=$D/pad      # BOF_KEYS: the caller's environment
         . "$T/bofpath.sh"; LOG=$BOF_RIG/pad/pad_modes.log; READY="joined the game" ;;
esac
off() {
    cp "$LOG" "$O/game.log"
    [ $KEY = spk ] && bash "$T/proc/killgame.sh"
    [ $KEY != s1m ] && bash "$T/killgame.sh"
    bash "$T/stop.sh"; kill $KEEP; [ $KEY = s1m ] && rm -rf /var/tmp/PAD-2630-s1; bash "$L" release "$S" "$WHO"
}
trap 'off > /dev/null 2>&1' EXIT
press() { python3 - "$S1_WORK/s1sw.input" "$1" "$2" <<'PY'
import os, struct, sys
p, slot, on = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
b = bytearray(open(p, "rb").read()) if os.path.isfile(p) else bytearray()
if len(b) < 140 or struct.unpack_from("<I", b, 0)[0] != 0x53315357:
    b = bytearray(struct.pack("<III", 0x53315357, 1, 0) + bytes(128))
b[12 + (slot >> 3)] = (b[12 + (slot >> 3)] | (1 << (slot & 7))) if on else (b[12 + (slot >> 3)] & ~(1 << (slot & 7)))
struct.pack_into("<I", b, 8, struct.unpack_from("<I", b, 8)[0] + 1)
open(p + ".tmp", "wb").write(b); os.replace(p + ".tmp", p)
PY
}
tap() {
    case $KEY in
        pb) bash "$T/ctl.sh" tap "$1" ;;
        bof) bash "$T/ctl.sh" tap "$1" 200 ;;
        s1m) press "$1" 1; sleep 0.3; press "$1" 0 ;;
        spk) bash "$T/proc/sw.sh" tap "$1" "${2:-150}" ;;
        apm) (cd "$T" && python3 sw.py "$1" tap "${2:-150}") ;;
    esac > /dev/null 2>&1
}
shot() {
    case $KEY in
        pb) bash "$T/shot.sh" "$O/$1.png" main ;;
        s1m) tail -c 2048 "$S1_WORK/spi0.cap" > "$O/$1.dmd" ;;
        spk) bash "$T/proc/shot.sh" "$O/$1.png" ;;
        apm | bof) bash "$T/shot.sh" "$O/$1.png" ;;
    esac > /dev/null 2>&1
}
until_() { local i; for i in $(seq $(($2 * 5))); do grep -qaE "$1" "$LOG" 2>/dev/null && return 0; sleep 0.2; done; return 1; }
size() { stat -c %s "$LOG"; }
new() { tail -c +$(($1 + 1)) "$LOG"; }
bad() { say "  WRONG: $*"; V=FAIL; }
rm -f "$LOG"; say "rig $S, booting $KEY"
case $KEY in
    pb) PADVM_DIR=$D/vm timeout 900 bash "$T/watch.sh" "$IM/Pinball Brothers/pbq0210G.upd" > "$O/boot.txt" 2>&1 ;;
    s1m) (cd "$T" && S1_PAD_OVERLAY=$D/grown timeout 900 bash start.sh "$IM/Stern/spike1/GOT_LE-1_37.iso" > "$O/boot.txt" 2>&1) ;;
    spk) timeout 3000 bash "$T/watch.sh" "$IM/Spooky/rm-gamecode-20220902.pkg" > "$O/boot.txt" 2>&1 < /dev/null & ;;
    apm) timeout 3000 bash "$T/watch.sh" "$IM/AP/houdini-gamecode_21.10.25.pkg" > "$O/boot.txt" 2>&1 < /dev/null & ;;
    bof) timeout 900 bash "$T/watch.sh" "$IM/BoF/bon-jovi_2026.10.01.fun" > "$O/boot.txt" 2>&1 < /dev/null ;;
esac
until_ "$READY" 600 || { say "the game did not come up: $(tail -3 "$O/boot.txt")"; echo "PROOF FAIL"; exit 3; }
say "$(grep -aE "$READY" "$LOG" | tail -1 | cut -c1-200)"; sleep 20
case $KEY in
    pb) eval "$(python3 -c "
import sys; sys.path.insert(0, '$T'); import pbiotitles as t; b = t.get('queen-2.1G' if t.get('queen-2.1G') else 'queen')['buttons']
print('COIN=%d START=%d' % (b['coin'], b['start']))" 2>/dev/null || echo COIN=82 START=75)"
        for _ in 1 2 3 4 5; do tap "$COIN"; sleep 1.1; done; tap "$START"; sleep 5; bash "$T/ctl.sh" plunge > /dev/null ;;
    s1m) for _ in 1 2 3; do
            python3 "$T/s1ball.py" coin 4 --work "$S1_WORK" > /dev/null 2>&1; sleep 7; python3 "$T/s1ball.py" start --work "$S1_WORK" > /dev/null 2>&1
            until_ "rules: ball" 30 && break; done ;;
    # start its modes on an orbit (SHOTS="Right orbit,Left ramp,Cheer spinner"): at the scoop the game pauses its clocks, ours too
    bof) tap 3007; sleep 1; tap 3007; sleep 2; tap 3000; sleep 10; bash "$T/ctl.sh" plunge > /dev/null 2>&1; sleep 3 ;;
    *) for _ in $(seq 24); do tap coin1; sleep 0.5; tap coin1; sleep 1.5; tap startButton 200; sleep 8; grep -qa "ball starting" "$LOG" && break; done
       if [ $KEY = spk ]; then tap launchBall 200; else bash "$T/ctl.sh" plunge > /dev/null 2>&1; fi ;;
esac
sleep 5; shot playing; N=0
while read -r what a pts <&3; do
    [ -n "$what" ] || continue
    N=$((N + 1)); [ "$what" = tap ] && FROM=$(size)
    case $what in
        tap) tap "$a"; sleep 1.6
             if [ "$pts" != 0 ]; then
                 if new "$FROM" | grep -aqE "(^|[^0-9])$pts([^0-9]|$)"; then say "hit $a: paid $pts"
                 elif [ $KEY = apm ] && [ -z "${REPLAY:-}" ] && new "$FROM" | grep -aqw $((pts + 50000)); then
                     REPLAY=1; say "hit $a: paid $pts, and Houdini's own 50000 for its replay score (houdiniGame.check_replay)"; else bad "hit $a should pay $pts"; new "$FROM" | tail -4 | cut -c1-200; fi
             else say "hit $a"; new "$FROM" | grep -aE "scored [1-9]|: [1-9][0-9]* points" | cut -c1-160 | sed 's/^/    also: /'; fi ;;
        starts) name="$a $pts"
             for _ in $(seq 40); do new "$FROM" | grep -aqiE "$name.*start|start.*$name" && break; sleep 0.25; done
             if new "$FROM" | grep -aqiE "$name.*start|start.*$name"; then say "$(new "$FROM" | grep -aiE "$name.*start|start.*$name" | tail -1 | cut -c1-160)"; else bad "$name did not start"; tail -5 "$LOG" | cut -c1-200; fi
             sleep 1; shot "step$N" ;;
        ends) name="$a $pts"
             for i in $(seq 220); do new "$FROM" | grep -aqiE "$name.*(ended|over|done)|(ended|over).*$name" && break; sleep 0.25
                 [ $KEY = bof ] && [ $((i % 8)) = 0 ] && tap 2002; done     # its timers wait while no switch is hit
             if new "$FROM" | grep -aqiE "$name.*(ended|over|done)|(ended|over).*$name"; then say "$(new "$FROM" | grep -aiE "$name.*(ended|over|done)|(ended|over).*$name" | tail -1 | cut -c1-160)"; else bad "$name did not end"; fi
             sleep 3 ;;
    esac
done 3< "$D/hits.txt"
sleep 2; shot after
echo "PROOF $V"
