#!/bin/bash
# PAD-2372 rig proof: proof_pad2372.sh <staged game dir> <update> [base image]   (run as root in PAD-Runtime)
# One rig slot, one boot, hidden and muted. The overlay is one proof_pad2372_stage.py made: title.cfg's practice menu
# arranged through the Start Menu tab. The menu is left alone once (its countdown timed), then opened again and every
# line pictured (root_N.png), the folder opened, walked and left (folder_N.png, back.png), and BRAVO, a mode in the
# folder, started from there (game.png).
set -u
D=$1; UPD=$2; IMG=${3:-}; NAME=$(basename "$D")
W=$(cd "$(dirname "$0")/.." && pwd)
L=$W/tools/spike2_emu/riglock.sh
WHO=PAD-2372
. "$D/env.sh"
PROOF=$D/proof.txt; : > "$PROOF"
rm -f "$D"/*.png
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$PROOF"; }
S=
for _ in $(seq 1 60); do
    S=$(bash "$L" take --any "$WHO" "start menu $NAME" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 10
done
[ -n "$S" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
case $NAME in
    spooky_*) T=$W/tools/spooky_emu; . "$T/spkpath.sh"; export SPK_PAD_OVERLAY=$D/$PAD_REL ;;
    ap_*)     T=$W/tools/ap_emu; . "$T/appath.sh"; export PADMODES_DIR=$D/$PAD_REL; LOG=$AP_RIG/padmodes.log ;;
    dp_*)     T=$W/tools/dp_emu; . "$T/dppath.sh"; export PADMODES_DIR=$D/$PAD_REL; LOG=$DP_RIG/vm/padmodes.log ;;
    bof_*)    T=$W/tools/bof_emu; . "$T/bofpath.sh"; export BOF_TITLE=labyrinth BOF_PAD_OVERLAY=$D/$PAD_REL
              LOG=$BOF_RIG/pad/pad_modes.log ;;
    pb_*)     T=$W/tools/pbio_emu; . "$T/pbiopath.sh"; export PADVM_DIR=$D/$PAD_REL; LOG=$PBIO_RIG/vm/padvm.log ;;
esac
log_file() { case $NAME in spooky_*) ls "$SPK_RIG/tmp/pad_modes.log" "$SPK_RIG/logs/padunity.log" 2>/dev/null | head -1 ;; *) echo "$LOG" ;; esac; }
( while sleep 60; do bash "$L" use "$S" "$WHO" "start menu $NAME" >/dev/null 2>&1 || true; done ) &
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
open_menu() {
    local k n; for k in 1 2 3 4 5 6; do
        n=$(lines); flip l on; flip r on; sleep 2.1; flip l off; flip r off; sleep 1.2
        since "$n" "menu OPEN" >/dev/null && return 0
        say "menu not open yet (try $k)"; sleep 10
    done
    say "FAIL: the menu never opened"; tail -5 "$D/boot.out" | tee -a "$PROOF"; shot fail; exit 3
}
say "=== $NAME, slot $S, $UPD (hidden, muted)"
sed 's/^/    want: /' "$D/want.txt" >> "$PROOF"
if [ -n "$IMG" ]; then timeout 900 bash "$T/watch.sh" "$IMG" "$UPD" > "$D/boot.out" 2>&1
else timeout 900 bash "$T/watch.sh" "$UPD" > "$D/boot.out" 2>&1; fi
rc=$?; say "watch.sh rc=$rc"; [ $rc = 0 ] || { tail -4 "$D/boot.out" | tee -a "$PROOF"; exit 3; }
for _ in $(seq 1 60); do
    grep -q -a -E 'PadRuntime added|PadModes joined|joined the game|timer_lock|modes: ' "$(log_file)" 2>/dev/null && break
    sleep 3
done
sleep 20
A=$(lines)
open_menu; t0=$(date +%s)
for _ in $(seq 1 70); do since "$A" "menu closed" >/dev/null && break; sleep 1; done
say "left alone, the menu closed after $(( $(date +%s) - t0 )) s: $(since "$A" 'menu closed' | tail -1)"
sleep 3; open_menu
shot root_0; for i in 1 2 3 4 5; do tap r; [ $i -lt 5 ] && shot "root_$i"; done      # five lines: the sixth press is line 0
tap r; tap r; both; shot folder_1; tap r; shot folder_2; tap r; shot folder_0
both; shot back; both; tap r; shot pick
sw coin; sleep 1; sw start
for _ in $(seq 1 60); do since "$A" 'ball_start \(|ball_started \(|ball starting \(' >/dev/null && break; sleep 1; done
sleep 2; sw plunge; sleep 6; shot game; sleep 3; shot game2
since "$A" 'practice|PRACTICE|BRAVO|DELTA|rror|xception' | cut -c1-200 | sed 's/^/    log: /' | tee -a "$PROOF"
say "PROOF DONE"
