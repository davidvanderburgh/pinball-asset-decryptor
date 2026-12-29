#!/bin/bash
# PAD-2529 on a Spooky, BoF, AP or DP rig (one slot, hidden, muted): room lights with no score feed.  A game by hand: a
# jackpot sound, a multiball, tilts, the game over; a second light never answers.  PAD-Runtime, as root:
#   proof_pad2529_makers.sh ap|dp|rm|godot|unity|bof <stage dir> <out dir> <light port> <JP switch> <MB switch>
# The stage dir is proof_pad2529_stage.py's.  BoF needs BOF_KEYS in the environment.
set -u
KIND=$1; ST=$2; O=$3; PORT=$4; JP=$5; MB=$6
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; WHO=${PAD_LABEL:-PAD-2529}
IM="/mnt/e/D-drive backup 2026-12-23/Pinball/images"; NSF=
mkdir -p "$O"; rm -f "$O/light.jsonl" "$O/clocked.log"; exec > >(tee "$O/run.txt") 2>&1
S=
for k in $(seq 240); do
    S=$(bash "$L" take --any "$WHO" "room lights $KIND" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 15
done
[ -n "$S" ] && [ "$S" != 0 ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 SPK_PAD_OVERLAY=$ST/pad PADMODES_DIR=$ST/pad
case $KIND in
    unity) T=$W/tools/spooky_emu; LABEL=${LABEL:-halloween_78-1.18.1}; UPD=${UPD:-$IM/Spooky/code_H78.pkg}; . "$T/spkpath.sh"; LOG=$SPK_RIG/logs/padunity.log ;;
    godot) T=$W/tools/spooky_emu; UPD=${UPD:-$IM/Spooky/2025.10.08.looney}; . "$T/spkpath.sh"; LOG=$SPK_RIG/tmp/pad_modes.log ;;
    rm)  T=$W/tools/spooky_emu; UPD="$IM/Spooky/rm-gamecode-20220902.pkg"; . "$T/spkpath.sh"; . "$T/proc/sppath.sh"
         LOG=$SPP_RIG/game/RickAndMorty/pad/padmodes.log; NSF=$SPP_RIG/ns.pid ;;
    ap)  T=$W/tools/ap_emu; UPD="$IM/AP/houdini-gamecode_21.10.25.pkg"; . "$T/appath.sh"; LOG=$AP_RIG/padmodes.log ;;
    dp)  T=$W/tools/dp_emu; UPD="$IM/Dutch Pinball/TBL-v1.15.zip"; . "$T/dppath.sh"; LOG=$DP_RIG/vm/padmodes.log
         export PADMODES_DIR=$ST/modes
         # only its size and date are read: the cached copy is what runs, and without one this stops
         IMG="/mnt/e/D-drive backup 2026-12-23/Pinball/TBL/justin_img/TBL_justin_113_v10.img"
         [ "$(cat "$DP_CACHE/TBL_justin_113_v10/source")" = "$IMG $(stat -c '%s %Y' "$IMG")" ] || [ -n "${DP_PREP:-}" ] || { echo "the image is not cached"; exit 4; } ;;
    bof) T=$W/tools/bof_emu; . "$T/bofpath.sh"; LOG=$BOF_RIG/pad/pad_modes.log; BT=${BT:-dune}; UPD="$IM/BoF/$BT.fun"
         BP=$(ls "$T/modes/ports/$BT"-*.json | tail -1); export BOF_TITLE=$BT BOF_PAD_OVERLAY=$ST/pad ;;
esac
( while sleep 60; do bash "$L" use "$S" "$WHO" "room lights $KIND" > /dev/null 2>&1; done ) & KEEP=$!
KIDS=
off() {
    cp "$LOG" "$O/pad.log" 2>/dev/null
    bash "$T/killgame.sh"; [ $KIND = rm ] && bash "$T/proc/killgame.sh"; bash "$T/stop.sh"
    kill $KEEP $KIDS; bash "$L" release "$S" "$WHO"
}
trap 'off > /dev/null 2>&1; echo RUN-DONE' EXIT
say() { echo "[$(date +%T)] $*"; }
portn() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); s=d["switch_ids"]
print(s[sys.argv[2]] if isinstance(s, dict) else s[d["switches"].index(sys.argv[2])])' "$W/tools/spooky_emu/modes/ports/$LABEL.json" "$1"; }
bofn() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["switch_ids"][sys.argv[2]])' "$BP" "$1"; }
sw() {           # sw coin|start|plunge|drain|tilt|<a switch>
    cd "$T"; case $KIND-$1 in
        rm-coin) bash proc/sw.sh tap coin1 150 ;; rm-start) bash proc/sw.sh tap startButton 200 ;;
        rm-plunge) bash proc/sw.sh tap launchBall 200 ;; rm-drain) bash proc/sw.sh drain ;;
        rm-*) bash proc/sw.sh tap "$1" 150 ;;
        unity-coin|unity-start|unity-plunge|unity-drain|unity-tilt|godot-*) python3 sw.py "$1" ;;
        unity-*) python3 sw.py "$(portn "$1")" pulse 600 ;;     # long enough for a game drawn in software; its board knows the port's switches by number only
        ap-coin) python3 sw.py coin1 tap 150; sleep 0.5; python3 sw.py coin1 tap 150 ;;
        ap-start|dp-start) python3 sw.py startButton tap 200 ;;
        ap-plunge|ap-drain) bash ctl.sh "$1" ;;
        dp-coin) python3 sw.py credit1 tap 150 ;;
        dp-plunge) python3 sw.py launchButton tap 200; sleep 1; python3 sw.py shooterLaneExit tap 150 ;;
        dp-drain) for k in 1 2 3 4 5 6; do python3 sw.py trough$k tap 120; done ;;
        ap-*|dp-*) python3 sw.py "$1" tap 200 ;;
        bof-coin) bash ctl.sh tap "$(bofn coin_1)" 150 ;;
        bof-plunge) bash ctl.sh tap "$(bofn launch)" 200; sleep 1; bash ctl.sh plunge ;;
        bof-drain) bash ctl.sh drain ;;
        bof-*) bash ctl.sh tap "$(bofn "$1")" 200 ;;
    esac > /dev/null 2>&1; }
has() { grep -qa "$1" "$O/clocked.log" 2>/dev/null; }
until_has() { local i; for i in $(seq $(( $2 * 4 ))); do has "$1" && return 0; sleep .25; done; return 1; }
light() { python3 "$W/tests/wled_stand_in.py" --port "$PORT" --log "$O/light.jsonl" & KIDS="$KIDS $!"; }
rm -f "$LOG"; [ -n "$NSF" ] && rm -f "$NSF"
[ -z "$NSF" ] && light
say "rig $S, booting"
if [ $KIND = dp ]; then set -- "$IMG" "$UPD"; else set -- "$UPD"; fi
timeout 2400 bash "$T/watch.sh" "$@" > "$O/boot.out" 2>&1 < /dev/null & WP=$!
for i in $(seq 500); do
    grep -qaE 'PadRuntime added|PadModes joined|joined the game' "$LOG" 2>/dev/null && break
    kill -0 $WP 2>/dev/null || [ -f "$LOG" ] || { sleep 20; [ -f "$LOG" ] || { say "boot failed: $(tail -3 "$O/boot.out")"; exit 3; }; }
    sleep 2
done
if [ -n "$NSF" ]; then nsenter -t "$(cat "$NSF")" -n python3 "$W/tests/wled_stand_in.py" --port "$PORT" --log "$O/light.jsonl" & KIDS="$KIDS $!"; fi
python3 -u "$W/scripts/proof_pad2529_clock.py" "$LOG" > "$O/clocked.log" & KIDS="$KIDS $!"
RD=$T; [ $KIND = rm ] && RD=$T/proc
python3 "$W/scripts/proof_pad2616_follow.py" "$O/room.txt" bash "$RD/roomwatch.sh" follow & KIDS="$KIDS $!"      # PAD-2616: the app's drawn room
sleep 2; grep -a "room lights" "$LOG" || { say "the lights were not armed"; exit 4; }
say "runtime joined"; sleep 15
for k in $(seq 24); do sw coin; sleep 1.5; sw start; until_has "light 1 shows its playing" 8 && break; done
say "started after $k Start(s)"
sleep 4; say plunge; sw plunge; sleep 5
say "the jackpot sound"; sw "$JP"; sleep 9
say multiball; sw "$MB"; until_has "light 1 shows its multiball" 15; sleep 3; sw plunge; sleep 5
say "balls drain until one is left"
for k in 1 2 3 4; do sw drain; sleep 5; tail -4 "$O/clocked.log" | grep -qa "light 1 shows its playing" && break; done
for b in 1 2 3 4 5 6; do
    has "light 1 - game over" && break
    sw plunge; sleep 5            # a ball still in the lane cannot tilt; Houdini and Lebowski want the bob still for 3 s first
    [ $KIND = dp ] && { for w in leftSling rightSling leftJet rightJet spinner; do sw $w; sleep .4; done; sleep 1; }      # Lebowski does not tilt a ball that has scored nothing
    say tilt; for k in 1 2 3 4; do sw tilt; sleep "${TILT_GAP:-$([[ $KIND = [ad]p ]] && echo 4.5 || echo 1.6)}"; done; sleep 4
    for k in 1 2 3 4 5; do sw drain; sleep 3; has "light 1 - game over" && break; done
    sleep $([ $KIND = unity ] && echo 14 || echo 4); sw plunge; sleep 4      # Halloween counts its bonus first
done
until_has "light 1 - game over" 20 || say "the game did not end"
sleep 5
exit 0
