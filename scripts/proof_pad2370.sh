#!/bin/bash
# PAD-2370 rig proof: proof_pad2370.sh <staged game dir> <update> (run as root in PAD-Runtime)
# One rig slot, one boot, hidden and muted. The overlay is one proof_pad2370_stage.py made: title.cfg written by the
# Play options and Service menu tabs. In attract both flipper buttons are held 6 s, the page is pictured row by row
# (row_NN.png), RIGHT changes the first row once (changed.png), both buttons save, and pad_settings.cfg is printed.
set -u
D=$1; UPD=$2; NAME=$(basename "$D")
W=$(cd "$(dirname "$0")/.." && pwd)
L=$W/tools/spike2_emu/riglock.sh
WHO=PAD-2370
. "$D/env.sh"
PROOF=$D/proof.txt; : > "$PROOF"
rm -f "$D"/row_*.png "$D"/changed.png
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$PROOF"; }
S=
for _ in $(seq 1 60); do
    S=$(bash "$L" take --any "$WHO" "settings page $NAME" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 10
done
[ -n "$S" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
case $NAME in
    spooky_*) T=$W/tools/spooky_emu; . "$T/spkpath.sh"; export SPK_PAD_OVERLAY=$D/$PAD_REL ;;
    ap_*)     T=$W/tools/ap_emu; . "$T/appath.sh"; export PADMODES_DIR=$D/$PAD_REL ;;
    bof_*)    T=$W/tools/bof_emu; . "$T/bofpath.sh"; export BOF_TITLE=labyrinth BOF_PAD_OVERLAY=$D/$PAD_REL ;;
    pb_*)     T=$W/tools/pbio_emu; . "$T/pbiopath.sh"; export PADVM_DIR=$D/$PAD_REL ;;
esac
log_file() {
    case $NAME in
        spooky_*) ls "$SPK_RIG/tmp/pad_modes.log" "$SPK_RIG/logs/padunity.log" 2>/dev/null | head -1 ;;
        ap_*) echo "$AP_RIG/padmodes.log" ;; bof_*) echo "$BOF_RIG/pad/pad_modes.log" ;;
        pb_*) echo "$PBIO_RIG/vm/padvm.log" ;;
    esac
}
store() {
    case $NAME in
        spooky_*) echo "$SPK_ROOT/nv$S" ;; ap_*) echo "$AP_RIG" ;; bof_*) echo "$BOF_ROOT/home/labyrinth" ;;
        pb_*) echo "$PBIO_RIG/vm" ;;
    esac
}
( while sleep 60; do bash "$L" use "$S" "$WHO" "settings page $NAME" >/dev/null 2>&1 || true; done ) &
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
        ap_*) [ "$1" = l ] && n=flipperLwL || n=flipperLwR
            (cd "$T" && python3 sw.py $n "$([ "$2" = on ] && echo close || echo open)") ;;
        bof_*) [ "$1" = l ] && n=$(bofn flipper_button_ll) || n=$(bofn flipper_button_lr)
            bash "$T/ctl.sh" sw "$n" "$([ "$2" = on ] && echo 1 || echo 0)" ;;
        pb_*) [ "$1" = l ] && n=77 || n=78
            bash "$T/ctl.sh" sw $n "$([ "$2" = on ] && echo 1 || echo 0)" ;;
    esac >/dev/null 2>&1
}
tap() { flip "$1" on; sleep 0.3; flip "$1" off; sleep 0.9; }
shot() { bash "$T/shot.sh" "$D/$1.png" >/dev/null 2>&1 || say "shot $1 failed"; }

find "$(store)" \( -name pad_settings.cfg -o -name pad_saved.progress \) -print -delete 2>/dev/null
say "=== $NAME, slot $S, $UPD (hidden, muted), title.cfg: $(grep -v '^#' "$D/$MODES_REL/title.cfg" | tr '\n' ' ')"
timeout 1500 bash "$T/watch.sh" "$UPD" > "$D/boot.out" 2>&1
say "watch.sh rc=$?"
for _ in $(seq 1 100); do
    grep -q -a -E 'PadRuntime added|PadModes joined|joined the game|timer_lock|modes: ' "$(log_file)" 2>/dev/null && break
    sleep 3
done
sleep 20
opened=0
for k in 1 2 3 4 5; do
    N0=$(wc -l < "$(log_file)" 2>/dev/null || echo 0)
    flip l on; flip r on; sleep 6; flip l off; flip r off; sleep 1.2
    tail -n +"$((N0 + 1))" "$(log_file)" | grep -a -i -q "settings page" && { opened=1; break; }
    say "page not open yet (try $k)"; shot "try_$k"; sleep 15
done
[ $opened = 1 ] || { say "FAIL: the settings page never opened"; tail -5 "$D/boot.out" | tee -a "$PROOF"; exit 3; }
for i in $(seq 1 "$ROWS"); do
    shot "row_$(printf %02d "$i")"
    [ "$i" -lt "$ROWS" ] && tap l
done
tap l; tap r; shot changed                       # past the last row is the first again; RIGHT changes it
flip l on; flip r on; sleep 0.6; flip l off; flip r off; sleep 4
grep -a -i "settings page" "$(log_file)" | tail -4 | sed 's/^/    log: /' | tee -a "$PROOF"
f=$(find "$(store)" -name pad_settings.cfg 2>/dev/null | head -1)
say "saved: ${f:-no file}"; [ -n "$f" ] && sed 's/^/    /' "$f" | tee -a "$PROOF"
say "PROOF DONE"
