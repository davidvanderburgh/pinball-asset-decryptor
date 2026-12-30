#!/bin/bash
# proof_pad2750_makers.sh unity|godot|ap|dp|bof <out dir> <feed port> - what a maker's game posts as its custom modes end, given
# to the app's trophies: two players on the maker's rig (one slot, hidden, muted), as root in PAD-Runtime. The modes are
# proof_pad2750_stage.py's. BoF needs BOF_KEYS in the environment unless its game is already unpacked; DP a base image in DP_IMG.
set -u
KIND=$1; O=$2; PORT=$3
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; WHO=PAD-2750
IM="/mnt/e/D-drive backup 2026-12-23/Pinball/images"; ST=$O/stage
rm -rf "$O"; mkdir -p "$ST"
export PORT_LABEL=; [ $KIND = ap ] && PORT_LABEL=houdini-21.10.25; [ $KIND = dp ] && PORT_LABEL=big_lebowski-1.15
python3 "$W/scripts/proof_pad2750_stage.py" $KIND "$PORT" "$ST" || exit 4
S=
for k in $(seq 3000); do
    S=$(bash "$L" take --any "$WHO" "mode results $KIND" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 1
done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 SPK_PAD_OVERLAY=$ST/pad PADMODES_DIR=$ST/pad
case $KIND in
    unity) T=$W/tools/spooky_emu; UPD="$IM/Spooky/code_H78.pkg"; . "$T/spkpath.sh"; LOG=$SPK_RIG/logs/padunity.log ;;
    godot) T=$W/tools/spooky_emu; UPD="$IM/Spooky/2025.10.08.looney"; . "$T/spkpath.sh"; LOG=$SPK_RIG/tmp/pad_modes.log ;;
    ap)  T=$W/tools/ap_emu; UPD="$IM/AP/houdini-gamecode_21.10.25.pkg"; . "$T/appath.sh"; LOG=$AP_RIG/padmodes.log ;;
    dp)  T=$W/tools/dp_emu; UPD="$IM/Dutch Pinball/TBL-v1.15.zip"; . "$T/dppath.sh"; LOG=$DP_RIG/vm/padmodes.log
         export PADMODES_DIR=$ST/modes ;;
    bof) T=$W/tools/bof_emu; UPD="$IM/BoF/lab.fun"; . "$T/bofpath.sh"; LOG=$BOF_RIG/pad/pad_modes.log
         export BOF_TITLE=labyrinth BOF_PAD_OVERLAY=$ST/pad ;;
esac
( while sleep 60; do bash "$L" use "$S" "$WHO" "mode results $KIND" > /dev/null 2>&1; done ) & KEEP=$!
SRV=; WP=
off() {
    cp "$LOG" "$O/pad.log" 2>/dev/null
    bash "$T/killgame.sh"; bash "$T/stop.sh"
    kill $KEEP $SRV $WP; bash "$L" release "$S" "$WHO"
}
trap 'off > /dev/null 2>&1' EXIT
say() { echo "$(date +%H:%M:%S) $*"; }
bofn() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["switch_ids"][sys.argv[2]])' \
    "$W/tools/bof_emu/modes/ports/labyrinth-2026.01.30.json" "$1"; }
sw() {           # sw coin|start|plunge|drain|tilt
    cd "$T"; case $KIND-$1 in
        unity-drain) for k in 37 51 7 37 51 12 37; do python3 sw.py $k pulse 200; sleep 1; done    # a ball that hit nothing is
                     sleep "${SAVE:-12}"; python3 sw.py drain ;;                                    # given back, and one saved too
        godot-drain) for k in 12 20 28 12 20 18 12; do python3 sw.py $k pulse 200; sleep 1; done
                     sleep "${SAVE:-12}"; python3 sw.py drain ;;
        unity-lane) python3 sw.py 51 pulse 200 ;; godot-lane) python3 sw.py 22 pulse 200 ;;
        ap-lane|dp-lane) python3 sw.py leftInlane tap 150 ;; bof-lane) bash ctl.sh tap "$(bofn inlane_left)" 150 ;;
        unity-*|godot-*) python3 sw.py "$1" ;;
        ap-coin) python3 sw.py coin1 tap 150; sleep 0.5; python3 sw.py coin1 tap 150 ;;
        ap-start|dp-start) python3 sw.py startButton tap 200 ;;
        ap-*) bash ctl.sh "$1" ;;
        dp-coin) python3 sw.py credit1 tap 150 ;;
        dp-plunge) python3 sw.py launchButton tap 200; sleep 1; python3 sw.py shooterLaneExit tap 150 ;;
        dp-drain) for k in 1 2 3 4 5 6; do python3 sw.py trough$k tap 120; done ;;
        bof-coin) bash ctl.sh tap "$(bofn coin_1)" 150 ;;
        bof-start|bof-tilt) bash ctl.sh tap "$(bofn "$1")" 200 ;;
        bof-plunge) for k in 1 2 3 4 5 6 7 8; do     # the ball may still be on its way to the lane
                        bash ctl.sh state | grep -q '"in_play": 0' || break; bash ctl.sh tap "$(bofn launch)" 200; sleep 2.5; done ;;
        bof-drain) sw plunge; for k in 1 2 3; do sw tilt; sleep 4.5; done; sleep 3; bash "$T/ctl.sh" drain ;;
    esac > /dev/null 2>&1; }
n() { local c; c=$(grep -c "\"event\": \"$1\"" "$O/posts.jsonl" 2>/dev/null); echo "${c:-0}"; }
upto() { local t0; t0=$(date +%s); while [ "$(n "$1")" -lt "$2" ]; do [ $(( $(date +%s) - t0 )) -gt "$3" ] && return 1; sleep 0.5; done; }
{
rm -f "$LOG"
python3 "$W/scripts/proof_pad2750_server.py" "$PORT" "$O" > "$O/server.out" 2>&1 < /dev/null & SRV=$!
say "rig $S, booting"
if [ $KIND = dp ]; then set -- "$DP_IMG" "$UPD"; else set -- "$UPD"; fi
timeout 2400 bash "$T/watch.sh" "$@" > "$O/boot.out" 2>&1 < /dev/null & WP=$!
for i in $(seq 300); do
    grep -qaE 'PadRuntime added|PadModes joined|joined the game' "$LOG" 2>/dev/null && break
    kill -0 $WP 2>/dev/null || [ -f "$LOG" ] || { sleep 20; [ -f "$LOG" ] || { say "boot failed: $(tail -3 "$O/boot.out")"; exit 3; }; }
    sleep 2
done
say "runtime joined"; sleep 20
for k in $(seq 24); do sw coin; sleep 1.5; sw start; upto ball_start 1 10 && break; done
say "a ball after $k Start(s)"
sw coin; sleep 1.5; sw start; sleep 2.5
for turn in 1 2 3; do                        # Ann, Bob, and Ann again
    sw plunge; upto mode_result $((turn * 2 - 1)) 25 || say "WON not told on turn $turn"
    sw lane; sleep 1.5; sw lane; sleep 2; bash "$T/shot.sh" "$O/turn$turn.png" > /dev/null 2>&1
    for k in 1 2 3 4 5; do sw drain; upto mode_result $((turn * 2)) 14 && break; sw lane; done
    upto ball_start $((turn + 1)) 40 || say "no ball after turn $turn"
done
sleep 4
grep -aE "WON|LOST" "$LOG" | cut -c1-150 | head -24
python3 "$W/scripts/proof_pad2750_server.py" --check "$O"
say "PROOF DONE"
exit 0
}
