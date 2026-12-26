#!/bin/bash
# PAD-2517 rig proof: proof_pad2517.sh <staged game dir> <update> [base image]   (run as root in WSL)
# One rig slot, one boot, hidden and muted. The overlay is one proof_pad2517_stage.py made: PACK PROOF came in a mod pack
# and three options were set in the app's tabs. In attract both flipper buttons are held for the settings page, RIGHT
# changes its first row and the page saves (page.png, changed.png, pad_settings.cfg printed); then a game is started and
# the mode's start switch hit (mode.png). BoF needs BOF_KEYS in the environment (proof_pad2517_run.py).
set -u
D=$1; UPD=$2; IMG=${3:-}; NAME=$(basename "$D")
W=$(cd "$(dirname "$0")/.." && pwd)
L=$W/tools/spike2_emu/riglock.sh
WHO=PAD-2517
. "$D/env.sh"
PROOF=$D/proof.txt; : > "$PROOF"
rm -f "$D"/*.png
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$PROOF"; }
S=
for _ in $(seq 1 60); do
    S=$(bash "$L" take --any "$WHO" "received mode $NAME" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 10
done
[ -n "$S" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
case $NAME in
    spooky_*) T=$W/tools/spooky_emu; . "$T/spkpath.sh"; export SPK_PAD_OVERLAY=$D/$PAD_REL ;;
    ap_*)     T=$W/tools/ap_emu; . "$T/appath.sh"; export PADMODES_DIR=$D/$PAD_REL; LOG=$AP_RIG/padmodes.log ;;
    dp_*)     T=$W/tools/dp_emu; . "$T/dppath.sh"; export PADMODES_DIR=$D/$PAD_REL/modes; LOG=$DP_RIG/vm/padmodes.log ;;
    bof_*)    T=$W/tools/bof_emu; . "$T/bofpath.sh"; export BOF_TITLE=labyrinth BOF_PAD_OVERLAY=$D/$PAD_REL
              LOG=$BOF_RIG/pad/pad_modes.log ;;
    pb_*)     T=$W/tools/pbio_emu; . "$T/pbiopath.sh"; export PADVM_DIR=$D/$PAD_REL; LOG=$PBIO_RIG/vm/padvm.log ;;
esac
log_file() { case $NAME in spooky_*) ls "$SPK_RIG/tmp/pad_modes.log" "$SPK_RIG/logs/padunity.log" 2>/dev/null | head -1 ;; *) echo "$LOG" ;; esac; }
( while sleep 60; do bash "$L" use "$S" "$WHO" "received mode $NAME" >/dev/null 2>&1 || true; done ) &
KEEP=$!
cleanup() {
    cp "$(log_file)" "$D/game.log" 2>/dev/null
    bash "$T/killgame.sh" >/dev/null 2>&1; bash "$T/stop.sh" >/dev/null 2>&1
    kill $KEEP 2>/dev/null
    bash "$L" release "$S" "$WHO" >/dev/null 2>&1
}
trap cleanup EXIT
bofn() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["switch_ids"][sys.argv[2]])' \
    "$W/tools/bof_emu/modes/ports/$LABEL.json" "$1"; }
flip() {          # flip l|r on|off
    local n
    case $NAME in
        spooky_*) (cd "$T" && python3 sw.py "${1}flip" "$2") ;;
        ap_*|dp_*) [ "$1" = l ] && n=flipperLwL || n=flipperLwR
            local a=close b=open; [ "${NAME%%_*}" = dp ] && { a=down; b=up; }
            (cd "$T" && python3 sw.py $n "$([ "$2" = on ] && echo $a || echo $b)") ;;
        bof_*) [ "$1" = l ] && n=$(bofn flipper_button_ll) || n=$(bofn flipper_button_lr)
            bash "$T/ctl.sh" sw "$n" "$([ "$2" = on ] && echo 1 || echo 0)" ;;
        pb_*) [ "$1" = l ] && n=77 || n=78; bash "$T/ctl.sh" sw $n "$([ "$2" = on ] && echo 1 || echo 0)" ;;
    esac >/dev/null 2>&1
}
sw() {            # sw coin|start|plunge
    case $NAME in
        spooky_*) case $1 in plunge) (cd "$T" && python3 sw.py plunge) ;; *) (cd "$T" && python3 sw.py "$1" pulse 200) ;; esac ;;
        ap_*) case $1 in
                coin) (cd "$T" && python3 sw.py coin1 tap 150; sleep 0.5; python3 sw.py coin1 tap 150) ;;
                start) (cd "$T" && python3 sw.py startButton tap 200) ;; *) bash "$T/ctl.sh" "$1" ;; esac ;;
        dp_*) case $1 in
                coin) (cd "$T" && python3 sw.py credit1 tap 150) ;; start) (cd "$T" && python3 sw.py startButton tap 200) ;;
                *) (cd "$T" && python3 sw.py launchButton tap 200; sleep 1; python3 sw.py shooterLaneExit tap 150) ;; esac ;;
        bof_*) case $1 in
                coin) bash "$T/ctl.sh" tap "$(bofn coin_1)" 150 ;; start) bash "$T/ctl.sh" tap "$(bofn start)" 200 ;;
                *) bash "$T/ctl.sh" tap "$(bofn launch)" 200; sleep 1; bash "$T/ctl.sh" plunge ;; esac ;;
        pb_*) bash "$T/ctl.sh" "$1" ;;
    esac >/dev/null 2>&1
}
lines() { local c; c=$(wc -l < "$(log_file)" 2>/dev/null); echo "${c:-0}"; }
since() { tail -n +"$(($1 + 1))" "$(log_file)" 2>/dev/null | grep -a -E "$2"; }
tap() { flip "$1" on; sleep 0.25; flip "$1" off; sleep 0.8; }
both() { flip l on; flip r on; sleep 0.3; flip l off; flip r off; sleep 0.9; }
shot() { bash "$T/shot.sh" "$D/$1.png" >/dev/null 2>&1 || say "shot $1 failed"; }
boot_all() {
    if [ -n "$IMG" ]; then timeout 900 bash "$T/watch.sh" "$IMG" "$UPD"; else timeout 900 bash "$T/watch.sh" "$UPD"; fi > "$D/boot.out" 2>&1
}
store() {
    case $NAME in
        spooky_*) echo "$SPK_ROOT/nv$S" ;; ap_*) echo "$AP_RIG" ;; dp_*) echo "$DP_RIG" ;;
        bof_*) echo "$BOF_ROOT/home/labyrinth" ;; pb_*) echo "$PBIO_RIG/vm" ;;
    esac
}
hit() {           # the switch that starts the mode
    case $NAME in
        spooky_*) (cd "$T" && python3 sw.py "$START_ID" pulse 200) ;; ap_*|dp_*) (cd "$T" && python3 sw.py "$START" tap 200) ;;
        *) bash "$T/ctl.sh" tap "$START_ID" 200 ;;
    esac >/dev/null 2>&1
}
find "$(store)" \( -name pad_settings.cfg -o -name pad_saved.progress \) -delete 2>/dev/null
say "=== $NAME, slot $S, $UPD (hidden, muted)"
say "title.cfg as received and set in the app: $(grep -v '^#' "$D/$MODES_REL/title.cfg" | tr '\n' ' ')"
rm -f "$(log_file)"
boot_all; rc=$?; say "watch.sh rc=$rc"; [ $rc = 0 ] || { tail -4 "$D/boot.out" | tee -a "$PROOF"; exit 3; }
for _ in $(seq 1 60); do
    grep -q -a -E 'PadRuntime added|PadModes joined|joined the game|timer_lock|modes: ' "$(log_file)" 2>/dev/null && break
    sleep 3
done
sleep 20
A=$(lines); open=0
for k in 1 2 3 4 5 6; do
    n=$(lines); flip l on; flip r on; sleep 6; flip l off; flip r off; sleep 1.2
    since "$n" "[Ss]ettings page" >/dev/null && { open=1; break; }
    say "page not open yet (try $k)"; sleep 12
done
if [ $open = 1 ]; then
    shot page; tap r; shot changed; both; sleep 4
    since "$A" "[Ss]ettings page" | cut -c1-200 | tail -4 | sed 's/^/    log: /' | tee -a "$PROOF"
    f=$(find "$(store)" -name pad_settings.cfg 2>/dev/null | head -1)
    say "saved on the machine: ${f:-no file}"; [ -n "$f" ] && sed 's/^/    /' "$f" | tee -a "$PROOF"
else say "FAIL: the settings page never opened"; shot nopage; fi
B=$(lines); BALL='ball_start \(|ball_started \(|ball starting \(|ball_starting|: ball 1|ball 1 '
if [ "${NAME#pb_}" != "$NAME" ]; then          # Queen: four coins a credit, and its runtime logs no ball
    for _ in $(seq 17); do bash "$T/ctl.sh" tap 82 >/dev/null 2>&1; sleep 1.3; done
    bash "$T/ctl.sh" tap 75 >/dev/null 2>&1; sleep 5
else
for k in $(seq 1 14); do
    for _ in 1 2 3 4; do sw coin; sleep 0.8; done; sw start
    for _ in $(seq 1 10); do since "$B" "$BALL" >/dev/null && break 2; sleep 1; done
done
fi
say "ball: $(since "$B" "$BALL" | head -1 | cut -c1-160)"
sleep 2; sw plunge; sleep 5
for k in 1 2 3 4 5 6; do hit; sleep 1; since "$B" 'PACK PROOF|Pack Proof' >/dev/null && break; [ $k = 3 ] && sw plunge; sleep 1; done
sleep 1; shot mode; sleep 18
since "$A" 'PACK PROOF|Pack Proof|pack_proof|packproof|ifficult|rror|xception|Traceback' | cut -c1-220 | sed 's/^/    log: /' | tee -a "$PROOF"
say "PROOF DONE"
