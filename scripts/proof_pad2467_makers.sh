#!/bin/bash
# proof_pad2467_makers.sh unity|godot|rm|ap|dp|bof <stage dir> <voices dir> <out dir> <feed port> - four players' names
# shown and spoken at each turn on a maker's rig (one slot, hidden, muted), as root. The names are typed by
# proof_pad2467_server.py. BoF needs BOF_KEYS in the environment; DP a base image in DP_IMG.
set -u
KIND=$1; ST=$2; V=$3; O=$4; PORT=$5; NP=${NP:-4}; TURNS=${TURNS:-6}
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; WHO=PAD-2467
IM="/mnt/e/D-drive backup 2026-12-23/Pinball/images"; NSF=
rm -rf "$O"; mkdir -p "$O"
S=
for k in $(seq 360); do
    S=$(bash "$L" take --any "$WHO" "names $KIND" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5
done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 SPK_PAD_OVERLAY=$ST/pad PADMODES_DIR=$ST/pad
case $KIND in
    unity) T=$W/tools/spooky_emu; UPD="$IM/Spooky/code_H78.pkg"; . "$T/spkpath.sh"; LOG=$SPK_RIG/logs/padunity.log ;;
    godot) T=$W/tools/spooky_emu; UPD="$IM/Spooky/2025.10.08.looney"; . "$T/spkpath.sh"; LOG=$SPK_RIG/tmp/pad_modes.log ;;
    rm)  T=$W/tools/spooky_emu; UPD="$IM/Spooky/rm-gamecode-20220902.pkg"; . "$T/spkpath.sh"; . "$T/proc/sppath.sh"
         LOG=$SPP_RIG/game/RickAndMorty/pad/padmodes.log; NSF=$SPP_RIG/ns.pid ;;
    ap)  T=$W/tools/ap_emu; UPD="$IM/AP/houdini-gamecode_21.10.25.pkg"; . "$T/appath.sh"; LOG=$AP_RIG/padmodes.log ;;
    dp)  T=$W/tools/dp_emu; UPD="$IM/Dutch Pinball/TBL-v1.15.zip"; . "$T/dppath.sh"; LOG=$DP_RIG/vm/padmodes.log
         export PADMODES_DIR=$ST/modes ;;
    bof) T=$W/tools/bof_emu; UPD="$IM/BoF/lab.fun"; . "$T/bofpath.sh"; LOG=$BOF_RIG/pad/pad_modes.log
         export BOF_TITLE=labyrinth BOF_PAD_OVERLAY=$ST/pad ;;
esac
( while sleep 60; do bash "$L" use "$S" "$WHO" "names $KIND" > /dev/null 2>&1; done ) & KEEP=$!
SRV=; W1=; WP=
off() {
    cp "$LOG" "$O/pad.log" 2>/dev/null
    bash "$T/killgame.sh"; [ $KIND = rm ] && bash "$T/proc/killgame.sh"; bash "$T/stop.sh"
    kill $KEEP $SRV $W1 $WP; bash "$L" release "$S" "$WHO"
}
trap 'off > /dev/null 2>&1' EXIT
say() { echo "$(date +%H:%M:%S) $*"; }
bofn() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["switch_ids"][sys.argv[2]])' \
    "$W/tools/bof_emu/modes/ports/labyrinth-2026.01.30.json" "$1"; }
sw() {           # sw coin|start|plunge|drain|tilt
    cd "$T"; case $KIND-$1 in
        rm-coin) bash proc/sw.sh tap coin1 150 ;; rm-start) bash proc/sw.sh tap startButton 200 ;;
        rm-plunge) bash proc/sw.sh tap launchBall 200 ;; rm-drain) bash proc/sw.sh drain ;;
        unity-drain) for k in 37 51 7 37 51 12 37; do python3 sw.py $k pulse 200; sleep 1; done    # a ball that hit nothing is
                     sleep "${SAVE:-12}"; python3 sw.py drain ;;                                    # given back, and one saved too
        godot-drain) for k in 12 20 28 12 20 18 12; do python3 sw.py $k pulse 200; sleep 1; done
                     sleep "${SAVE:-12}"; python3 sw.py drain ;;
        unity-*|godot-*) python3 sw.py "$1" ;;
        ap-coin) python3 sw.py coin1 tap 150; sleep 0.5; python3 sw.py coin1 tap 150 ;;
        ap-start|dp-start) python3 sw.py startButton tap 200 ;;
        ap-*) bash ctl.sh "$1" ;;
        dp-coin) python3 sw.py credit1 tap 150 ;;
        dp-plunge) python3 sw.py launchButton tap 200; sleep 1; python3 sw.py shooterLaneExit tap 150 ;;
        dp-drain) for k in 1 2 3 4 5 6; do python3 sw.py trough$k tap 120; done ;;
        bof-coin) bash ctl.sh tap "$(bofn coin_1)" 150 ;;
        bof-start|bof-tilt) bash ctl.sh tap "$(bofn "$1")" 200 ;;
        bof-plunge) bash ctl.sh tap "$(bofn launch)" 200; sleep 1; bash ctl.sh plunge ;;
        bof-drain) for k in 1 2 3; do sw tilt; sleep 4.5; done; sleep 3; bash "$T/ctl.sh" drain ;;
    esac > /dev/null 2>&1; }
server() { ${NSF:+nsenter -t "$(cat "$NSF")" -n} python3 "$W/scripts/proof_pad2467_server.py" "$PORT" "$V" "$O" Ann Bob Zoë Max; }
turns() { local c; c=$(grep -ac "names: player [1-4]'s turn" "$LOG" 2>/dev/null); echo "${c:-0}"; }
{
rm -f "$LOG"
[ -n "$NSF" ] && rm -f "$NSF"
if [ -z "$NSF" ]; then server > "$O/server.out" 2>&1 < /dev/null & SRV=$!; fi
say "rig $S, booting"
if [ $KIND = dp ]; then set -- "$DP_IMG" "$UPD"; else set -- "$UPD"; fi
timeout 2400 bash "$T/watch.sh" "$@" > "$O/boot.out" 2>&1 < /dev/null & WP=$!
for i in $(seq 500); do
    grep -qaE 'PadRuntime added|PadModes joined|joined the game' "$LOG" 2>/dev/null && break
    kill -0 $WP 2>/dev/null || [ -f "$LOG" ] || { sleep 20; [ -f "$LOG" ] || { say "boot failed: $(tail -3 "$O/boot.out")"; exit 3; }; }
    sleep 2
done
if [ -n "$NSF" ]; then server > "$O/server.out" 2>&1 < /dev/null & SRV=$!; fi
say "runtime joined"; sleep 20
SHOT=$T/shot.sh; [ $KIND = rm ] && [ -f "$T/proc/shot.sh" ] && SHOT=$T/proc/shot.sh
( n=0; while :; do t=$(turns); [ "$t" -gt "$n" ] && { n=$t; for i in 1 2 3 4; do bash "$SHOT" "$O/turn${n}_$i.png" > /dev/null 2>&1; sleep 0.6; done; }; sleep 0.1; done ) & W1=$!
for k in $(seq 24); do sw coin; sleep 1.5; sw start; sleep 8; [ "$(turns)" -gt 0 ] && break; done
say "first turn after $k Start(s): $(turns)"
for i in $(seq 2 "$NP"); do sw coin; sleep 1.5; sw start; sleep 2.5; done
bash "$SHOT" "$O/four.png" > /dev/null 2>&1
t0=$(date +%s)
while [ "$(turns)" -lt "$TURNS" ] && [ $(( $(date +%s) - t0 )) -lt "${MOST:-420}" ]; do
    sw plunge; sleep 5; sw drain; sleep 6
done
sleep 5; say "$(turns) turns"
grep -a "names:" "$LOG" | cut -c1-140 | tail -40
exit 0
}
