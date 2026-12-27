#!/bin/bash
# PAD-2497 rig proof: proof_pad2497.sh <staged game dir> <update> (run as root in PAD-Runtime)
# One rig slot, hidden and muted. The overlay is one proof_pad2497_stage.py made: themes and music, no custom mode.
# Attract is pictured in theme 1; the settings page (both flippers held) changes the Theme row to 2, 3, 1 and 2, with
# attract pictured in each; then the game is started again to see theme 2 still on.
# BoF needs BOF_KEYS (the app's title_keys()) in the environment, never on the command line.
# SHOTS=<n> pictures in each theme (4), GAP=<s> between them (5).
set -u
D=$1; UPD=$2; NAME=$(basename "$D")
W=$(cd "$(dirname "$0")/.." && pwd)
L=$W/tools/spike2_emu/riglock.sh
WHO=PAD-2497
. "$D/env.sh"
PROOF=$D/proof.txt; : > "$PROOF"
rm -f "$D"/*.png "$D/open.log"
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$PROOF"; }
S=
for _ in $(seq 1 60); do
    S=$(bash "$L" take --any "$WHO" "themes $NAME" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 10
done
[ -n "$S" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
case $NAME in
    spooky_rm) T=$W/tools/spooky_emu; . "$T/spkpath.sh"; . "$T/proc/sppath.sh"; export SPK_PAD_OVERLAY=$D/$PAD_REL ;;
    spooky_*) T=$W/tools/spooky_emu; . "$T/spkpath.sh"; export SPK_PAD_OVERLAY=$D/$PAD_REL ;;
    ap_*)     T=$W/tools/ap_emu; . "$T/appath.sh"; export PADMODES_DIR=$D/$PAD_REL ;;
    bof_*)    T=$W/tools/bof_emu; . "$T/bofpath.sh"; export BOF_TITLE=$TITLE BOF_PAD_OVERLAY=$D/$PAD_REL
              export BOF_HOME_DIR=$BOF_ROOT/home/.pad2497_$S ;;      # its own: home/<title> is every rig's
    dp_*)     T=$W/tools/dp_emu; . "$T/dppath.sh"; export PADMODES_DIR=$D/$PAD_REL/modes ;;       # needs IMG=<disk image>
    pb_*)     T=$W/tools/pbio_emu; . "$T/pbiopath.sh"; export PADVM_DIR=$D/$PAD_REL ;;
esac
log_file() {
    case $NAME in
        spooky_rm) echo "$SPP_RIG/game/RickAndMorty/pad/padmodes.log" ;;
        spooky_*) ls "$SPK_RIG/tmp/pad_modes.log" "$SPK_RIG/logs/padunity.log" 2>/dev/null | head -1 ;;
        ap_*) echo "$AP_RIG/padmodes.log" ;; bof_*) echo "$BOF_RIG/pad/pad_modes.log" ;;
        pb_*) echo "$PBIO_RIG/vm/padvm.log" ;; dp_*) echo "$DP_RIG/vm/padmodes.log" ;;
    esac
}
store() {
    case $NAME in
        spooky_rm) echo "$SPP_RIG/game/RickAndMorty/config" ;;
        spooky_*) echo "$SPK_ROOT/nv$S" ;; ap_*) echo "$AP_RIG" ;; bof_*) echo "$BOF_HOME_DIR" ;;
        pb_*) echo "$PBIO_RIG/vm" ;; dp_*) echo "$DP_RIG" ;;
    esac
}
( while sleep 60; do bash "$L" use "$S" "$WHO" "themes $NAME" >/dev/null 2>&1 || true; done ) &
KEEP=$!
down() { [ $NAME = spooky_rm ] && bash "$T/proc/killgame.sh" >/dev/null 2>&1; cp "$(log_file)" "$D/game$1.log" 2>/dev/null; bash "$T/killgame.sh" >/dev/null 2>&1; bash "$T/stop.sh" >/dev/null 2>&1; }
cleanup() {
    down "${BOOT:-1}"
    [ -n "${KEPT:-}" ] && cp -p "$D/kept_settings.cfg" "$KEPT"
    [ -n "${BOF_HOME_DIR:-}" ] && rm -rf "$BOF_ROOT/home/.pad2497_$S"
    kill $KEEP 2>/dev/null; bash "$L" release "$S" "$WHO" >/dev/null 2>&1
}
trap cleanup EXIT
bofn() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["switch_ids"][sys.argv[2]])' \
    "$W/tools/bof_emu/modes/ports/$LABEL.json" "$1"; }
flip() {          # flip l|r on|off
    local n
    case $NAME in
        spooky_rm) [ "$1" = l ] && n=flipperLwL || n=flipperLwR
            bash "$T/proc/sw.sh" sw $n "$([ "$2" = on ] && echo 1 || echo 0)" ;;
        spooky_*) (cd "$T" && python3 sw.py "${1}flip" "$2") ;;
        ap_*) [ "$1" = l ] && n=flipperLwL || n=flipperLwR
            (cd "$T" && python3 sw.py $n "$([ "$2" = on ] && echo close || echo open)") ;;
        bof_*) [ "$1" = l ] && n=$(bofn flipper_button_ll) || n=$(bofn flipper_button_lr)
            bash "$T/ctl.sh" sw "$n" "$([ "$2" = on ] && echo 1 || echo 0)" ;;
        dp_*) [ "$1" = l ] && n=flipperLwL || n=flipperLwR
            (cd "$T" && python3 sw.py $n "$([ "$2" = on ] && echo down || echo up)") ;;
        pb_*) n=$(sed -n "s/^pbuttons \([0-9]*\) \([0-9]*\).*/$([ "$1" = l ] && echo '\1' || echo '\2')/p" "$D/$PAD_REL/padmodes.cfg")
            bash "$T/ctl.sh" sw $n "$([ "$2" = on ] && echo 1 || echo 0)" ;;
    esac >/dev/null 2>&1
}
tap() { flip "$1" on; sleep 0.3; flip "$1" off; sleep 0.9; }
shot() { local s=$T/shot.sh; [ $NAME = spooky_rm ] && s=$T/proc/shot.sh; bash "$s" "$D/$1.png" >/dev/null 2>&1 || say "shot $1 failed"; }
some() { local i; for i in $(seq 1 "${SHOTS:-4}"); do shot "$1_$i"; opened "$1_$i"; sleep "${GAP:-5}"; done; }
opened() {      # an American Pinball title with a separate player: the files that has open now
    local p; p=$(pgrep -f '^/game/[a-z]*/apiav ' | head -1)
    [ -n "$p" ] && ls -l "/proc/$p/fd" 2>/dev/null | sed -n "s#.* -> \\(.*\\.[a-zA-Z0-9]*\\)\$#$1 \\1#p" | grep -E "assets|modes" >> "$D/open.log"
}
boot() {
    timeout 1500 bash "$T/watch.sh" ${IMG:+"$IMG"} "$UPD" > "$D/boot.out" 2>&1; local rc=$?
    say "watch.sh rc=$rc"; [ $rc = 0 ] || { tail -4 "$D/boot.out" | tee -a "$PROOF"; exit 4; }
    for _ in $(seq 1 100); do
        grep -q -a "themes: " "$(log_file)" 2>/dev/null && break; sleep 2
    done
    grep -a "themes: " "$(log_file)" | head -5 | sed 's/^/    log: /' | tee -a "$PROOF"
    sleep "${SETTLE:-20}"
}
page() {        # page <shot name>: open, one change of the Theme row, picture, save
    local k N0
    for k in 1 2 3 4 5; do
        N0=$(wc -l < "$(log_file)" 2>/dev/null || echo 0)
        flip l on; flip r on; sleep 6; flip l off; flip r off; sleep 1.2
        tail -n +"$((N0 + 1))" "$(log_file)" | grep -a -i -q "settings page" && break
        say "page not open yet (try $k)"; shot "try_$k"; sleep 10
        [ $k = 5 ] && { say "FAIL: no settings page"; tail -5 "$D/boot.out" | tee -a "$PROOF"; exit 3; }
    done
    case $NAME in pb_*) for k in $(seq 1 "${ROWS:-3}"); do tap l; done ;; esac       # its Theme row is the last
    tap r; [ "$1" = t1 ] && tap r; shot "page_$1"
    flip l on; flip r on; sleep 0.6; flip l off; flip r off; sleep 3
    tail -n +"$((N0 + 1))" "$(log_file)" | grep -a -i "theme" | sed 's/^/    log: /' | tee -a "$PROOF"
}
case $NAME in
    bof_*) rm -rf "$BOF_ROOT/home/.pad2497_$S" ;;
    *) f=$(find "$(store)" -name pad_settings.cfg 2>/dev/null | head -1)      # another run's: put back at the end
       [ -n "$f" ] && { cp -p "$f" "$D/kept_settings.cfg"; KEPT=$f; rm -f "$f"; } ;;
esac
say "=== $NAME, slot $S, $UPD (hidden, muted)"
BOOT=1; boot; some t1
page t2; some t2
page t3; some t3
page back; some back
page again
f=$(find "$(store)" -name pad_settings.cfg 2>/dev/null | head -1)
say "saved: ${f:-no file}"; [ -n "$f" ] && sed 's/^/    /' "$f" | tee -a "$PROOF"
down 1; BOOT=2; sleep 3
case $NAME in ap_*)     # the rig makes the game's folder again at each start; a machine keeps it
    cp "$f" "$D/saved.cfg"; SET=$f; rm -rf "$AP_RIG/game"
    ( for _ in $(seq 1 600); do ls -d "$AP_RIG"/game/pad "$AP_RIG"/game/*/pad 2>/dev/null | grep -q . && {
        cp "$D/saved.cfg" "$SET"; chmod 666 "$SET"; break; }; sleep 0.1; done ) & ;;
    dp_*) cp "$f" "$D/saved.cfg"; SET=$f; rm -rf "$DP_RIG/vm"       # its rig clears its folder too
    ( for _ in $(seq 1 900); do [ -d "$DP_RIG/vm/modes" ] && { cp "$D/saved.cfg" "$SET"; chmod 666 "$SET"; break; }; sleep 0.05; done ) & ;;
    pb_*) rm -rf "$D/vm2"; cp -r "$PADVM_DIR" "$D/vm2"; cp "$f" "$D/vm2/pad_settings.cfg"; export PADVM_DIR=$D/vm2 ;;
    spooky_rm) mkdir -p "$D/set/RickAndMorty/config"; cp "$f" "$D/set/RickAndMorty/config/pad_settings.cfg"
               chmod -R a+rwX "$D/set"; export SPK_GAME_SETTINGS=$D/set ;;
esac
boot; some restart
case $NAME in dp_*)     # a game: the menus and the clips of play
    k() { (cd "$T" && python3 sw.py "$@") >/dev/null 2>&1; }
    k credit1; sleep 1; k startButton; sleep 3; k startButton; for i in $(seq 1 5); do shot "game_$i"; sleep 2; done
    k shooterLane down; sleep 2; k launchButton; sleep 1; k shooterLane up
    for i in 6 7 8; do k spinner; k leftJet; shot "game_$i"; sleep 2; done ;;
esac
grep -a -i -E "error|SCRIPT" "$D/game1.log" | head -5
say "PROOF DONE"
