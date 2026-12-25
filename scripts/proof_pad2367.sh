#!/bin/bash
# proof_pad2367.sh <bj|h78|ultraman|looney|rm|ac|dune|labyrinth|winchester|houdini|tbl|predator> <overlays dir> [build]
# PAD-2367 on one game's rig, hidden and muted, with proof_pad2367_stage.py's modes: the flipper menu's challenge game, its
# end (flippers off), the three letters and its score table; then a normal game with a mode of moved boxes that waits for its
# start_at switch and plays on to the last ball, one that silences the game, and a wizard mode with a progress board.
# <build>: a Spooky game's prepared folder (run_game.sh). BoF needs BOF_KEYS in the environment.
set -u
TK=$1; A=$2/$TK; BUILD=${3:-}
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; WHO=PAD-2367
I="/mnt/e/D-drive backup 2026-12-23/Pinball/images"
. "$A/names.sh"
case $TK in
    bj) KIND=unity; COIN=90; START=87; FL=86; FR=80 ;;
    h78|ultraman) KIND=unity; COIN=56; START=87; FL=81; FR=80 ;;
    looney) KIND=unity; COIN=90; START=87; FL=86; FR=80 ;;
    rm|ac) KIND=rm ;;
    houdini) KIND=ap; UPD="$I/AP/houdini-gamecode_21.10.25.pkg" ;;
    predator) KIND=pb; UPD="$I/Pinball Brothers/pbpp_predator_game_1_0_1.upd" ;;
    tbl) KIND=dp; UPD=${DP_IMG:-} ;;
    dune) KIND=bof; UPD="$I/BoF/dune.fun"; FL=8; FR=22 ;;
    labyrinth) KIND=bof; UPD="$I/BoF/lab.fun"; FL=15; FR=22 ;;
    winchester) KIND=bof; UPD="$I/BoF/winchester.fun"; FL=8; FR=21 ;;
esac
rm -f "$A"/*.png "$A/proof.txt"; mkdir -p "$A"
exec > >(tee "$A/proof.txt") 2>&1
say() { echo "$(date +%H:%M:%S) $*"; }
S=; for _ in $(seq 1 60); do S=$(bash "$L" take --any "$WHO" "proof $TK" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 10; done
[ -n "$S" ] || { say "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 PADMODES_DIR=$A/pad SPK_PAD_OVERLAY=$A/pad BOF_PAD_OVERLAY=$A/pad
case $KIND in
    unity) T=$W/tools/spooky_emu; . "$T/spkpath.sh"; LOG=$SPK_RIG/logs/padunity.log; [ $TK = looney ] && LOG=$SPK_RIG/tmp/pad_modes.log
           RUN=(bash "$T/run_game.sh" "$BUILD"); STORE=$SPK_ROOT/nv$S ;;
    rm) T=$W/tools/spooky_emu/proc; . "$T/sppath.sh"; LOG=$SPP_RIG/game/$([ $TK = ac ] && echo code || echo RickAndMorty)/pad/padmodes.log
        RUN=(bash "$T/run_game.sh" "${BUILD:-rm_20220902}"); STORE=$SPP_RIG ;;
    ap) T=$W/tools/ap_emu; . "$T/appath.sh"; LOG=$AP_RIG/padmodes.log; RUN=(bash "$T/watch.sh" "$UPD"); STORE=$AP_RIG ;;
    dp) T=$W/tools/dp_emu; . "$T/dppath.sh"; LOG=$DP_RIG/vm/padmodes.log; RUN=(bash "$T/watch.sh" "$UPD"); [ -n "$BUILD" ] && RUN=(bash "$T/run_game.sh" "$BUILD"); STORE=$DP_RIG
        export PADMODES_DIR=$A/modes ;;
    pb) T=$W/tools/pb_emu; . "$T/pbpath.sh"; LOG=$PB_RIG/vm/padvm.log; export PADVM_DIR=$A/pad
          RUN=(bash "$T/watch.sh" "$UPD"); STORE=$PB_ROOT/nv$S ;;
    bof) T=$W/tools/bof_emu; export BOF_TITLE=$TK; . "$T/bofpath.sh"; LOG=$BOF_RIG/pad/pad_modes.log
         RUN=(bash "$T/watch.sh" "$UPD"); STORE=$BOF_ROOT/home/$TK ;;
esac
( while sleep 60; do bash "$L" use "$S" "$WHO" "proof $TK" >/dev/null 2>&1; done ) & KEEP=$!
done_() { cp "$LOG" "$A/runtime.log" 2>/dev/null; bash "$T/killgame.sh" >/dev/null 2>&1; [ -f "$T/stop.sh" ] && bash "$T/stop.sh" >/dev/null 2>&1
          kill $KEEP 2>/dev/null; bash "$L" release "$S" "$WHO" >/dev/null 2>&1; }
trap done_ EXIT
cd "$T"
sw() {    # sw <coin|start|plunge|drain|SHOT|START|AT|QUIET|WIZ>: one tap
    local n=$1 i=$1; case $1 in SHOT|START|AT|QUIET|WIZ|HELD) eval "n=\$N_$1 i=\$I_$1" ;; esac
    [ "$1" = START_BTN ] && n=start
    case $KIND in
        unity) case $1 in coin) python3 sw.py $COIN pulse 200 ;; start) python3 sw.py $START pulse 200 ;; plunge|drain) python3 sw.py "$1" ;; *) python3 sw.py "$i" pulse 200 ;; esac ;;
        rm) case $1 in coin) bash sw.sh tap coin1 150 ;; start) bash sw.sh tap startButton 200 ;; plunge) bash sw.sh tap $([ $TK = ac ] && echo launchBallButton || echo launchBall) 200 ;; drain) bash sw.sh drain ;; *) bash sw.sh tap "$n" 150 ;; esac ;;
        ap) case $1 in coin) python3 sw.py coin1 tap 150; sleep 0.4; python3 sw.py coin1 tap 150 ;; start) python3 sw.py startButton tap 200 ;; plunge|drain) bash ctl.sh "$1" ;; *) python3 sw.py "$n" tap 200 ;; esac ;;
        dp) case $1 in coin) python3 sw.py credit1 tap 150 ;; start) python3 sw.py startButton tap 200 ;; plunge) python3 sw.py launchButton tap 200; sleep 1; python3 sw.py shooterLaneExit tap 150 ;;
               drain) for k in 1 2 3 4 5 6; do python3 sw.py trough$k tap 120; done ;; *) python3 sw.py "$n" tap 200 ;; esac ;;
        pb) case $1 in coin) bash ctl.sh tap 5 ;; start) bash ctl.sh tap 10 ;; plunge|drain) bash ctl.sh "$1" ;; *) bash ctl.sh tap "$i" ;; esac ;;
        bof) case $1 in coin) bash ctl.sh tap 0 150 ;; start) bash ctl.sh tap 14 200 ;; plunge) bash ctl.sh tap 20 200; sleep 1; bash ctl.sh plunge ;; drain) bash ctl.sh drain ;; tilt) bash ctl.sh tap 13 200 ;; *) bash ctl.sh tap "$i" 200 ;; esac ;;
    esac >/dev/null 2>&1
}
fl() {    # fl <l|r|both> <1|0>
    local s; for s in l r; do [ "$1" = $s ] || [ "$1" = both ] || continue
        case $KIND in
            unity) [ $s = l ] && k=$FL || k=$FR; python3 sw.py $k "$([ $2 = 1 ] && echo on || echo off)" ;;
            rm) [ $s = l ] && k=flipperLwL || k=flipperLwR; bash sw.sh sw $k $2 ;;
            ap) [ $s = l ] && k=flipperLwL || k=flipperLwR; python3 sw.py $k "$([ $2 = 1 ] && echo close || echo open)" ;;
            dp) [ $s = l ] && k=flipperLwL || k=flipperLwR; python3 sw.py $k "$([ $2 = 1 ] && echo down || echo up)" ;;
            pb) [ $s = l ] && k=8 || k=16; bash ctl.sh sw $k $2 ;;
            bof) [ $s = l ] && k=$FL || k=$FR; bash ctl.sh sw $k $2 ;;
        esac >/dev/null 2>&1; done; }
tap() { fl "$1" 1; sleep 0.25; fl "$1" 0; sleep "${2:-0.8}"; }
shot() { bash shot.sh "$A/$1.png" >/dev/null 2>&1 && say "picture $1" || say "NO PICTURE $1"; }
n() { wc -l < "$LOG" 2>/dev/null || echo 0; }
mark() { M=$(n); say "== $*"; }
got() { tail -n +$((M + 1)) "$LOG" | grep -a -v -E "lamps:|show" | cut -c1-230 | head -"${1:-14}" | sed 's/^/    /'; }
wl() { local i; for i in $(seq 1 $(($2 * 2))); do tail -n +$((M + 1)) "$LOG" 2>/dev/null | grep -a -q -E "$1" && return 0; sleep 0.5; done; say "NOT SEEN in $2 s: $1"; return 1; }
ballend() {    # drains (tilting first where the ball save would serve it back) until the log has <regex>
    local k; for k in 1 2 3 4 5 6 7; do tail -n +$((M + 1)) "$LOG" | grep -a -q -E "$1" && return 0; sw drain; sleep 5; [ $k -gt 2 ] && { sw plunge; sleep 2; sw SHOT; sleep 1; }; done; wl "$1" 5; }

rm -f "$LOG"; say "=== PAD-2367 $TK, slot $S (hidden, muted)"
find "$STORE" -name 'pad_scores_*' -newer "$L" -delete 2>/dev/null
timeout 600 "${RUN[@]}" > "$A/boot.out" 2>&1; say "started, rc $?"
M=0; wl "PadRuntime added|joined the game|PadModes joined|modes: settings page ready|modes: game types:" 120 || { tail -5 "$A/boot.out" | cut -c1-200; exit 3; }
[ $KIND = dp ] && wl "the game has loaded" 180
grep -a -E "score table|game types|start_all|refused|SKIPPED|rror" "$LOG" | head -12 | cut -c1-220 | sed 's/^/    /'; sleep 14
if [ "$ONLY" != held ]; then
mark "both flippers held in attract: the menu"
for _ in 1 2 3; do fl both 1; sleep 2.4; fl both 0; wl "menu OPEN" 4 && break; sleep 6; done
sleep 0.6; shot menu1; tap r; shot menu2; got 4
mark "Start on SPEED RUN: the challenge game"
sw coin; sleep 0.6; sw coin; sleep 0.6; sw coin; sleep 1; sw start; wl "game type: .*picked" 15; sleep 9; sw plunge; sleep 3
sw SHOT; sleep 1; sw SHOT; sleep 1; sw SHOT; sleep 0.5; shot challenge; got 12
mark "its clock runs out: the flippers go off, the ball drains, the game ends"
wl "flippers are off|FLIPPERS LIVE|is over|ends the game" 45; ballend "game type: .* is over|entered as|score table: player"; [ $KIND = bof ] && for k in 1 2 3 4 5 6 7 8 9 10 11 12; do wl "score table: player" 2 >/dev/null && break; sw start; sleep 1.5; done   # the game's own initials first
wl "score table: player" 30; got 14
mark "the letters: right twice, take one, take two"
if [ $TK = houdini ] || [ $KIND = dp ]; then sleep 12; else sleep 1; fi; shot letters1; tap r; tap r; tap both; shot letters2; tap both; tap both
wl "entered as" 25; sleep 1.5; shot table; got 8
find "$STORE" -name 'pad_scores_*' 2>/dev/null | head -1 | while read -r f; do say "saved: $(basename "$f"): $(tr '\n' ';' < "$f" | cut -c1-200)"; done
mark "the table in attract"; wl "score table: .*shown|score table .*shown" 60; sleep 1.5; shot attract_table; got 6
[ "${ONLY:-}" = type ] && exit 0
fi
mark "a normal game: the wizard mode's modes run at the ball's start"
sw coin; sleep 0.6; sw coin; sleep 0.6; sw coin; sleep 1; sw start; sleep 9; sw plunge; sleep 4; got 16
if [ "$ONLY" != held ]; then
mark "BOXES earned, waiting for its start_at switch"; sw START; sleep 1.5; shot board; got 6
mark "the switch hit: it starts"; sw AT; wl "BOXES.*start|start.*BOXES" 5; sleep 1; sw SHOT; sleep 0.5; shot boxes; sleep 5; got 16
mark "one ball drains: it plays on to the last"; sleep 6
for _ in 1 2 3 4; do sw plunge; sleep 1; sw drain; wl "one ball left|ended|over" 6 && break; done; sleep 1; sw SHOT; sleep 0.5; shot last_ball; got 14
tail -n 40 "$LOG" | grep -a -q "BOXES: ended" && { sleep 9; sw plunge; sleep 4; }
[ $TK = predator ] && { for _ in 1 2 3 4 5; do tail -n 60 "$LOG" | grep -a -q "BOXES over" && break; sw drain; sleep 6; done; sleep 8; sw plunge; sleep 4; }
mark "the wizard mode's start_at switch"; sw WIZ; sleep 1.2; shot wizard; got 8
mark "STOPPED: the game's own sounds silent but the speech"; sw QUIET; sleep 1; sw SHOT; sleep 0.6; shot stopped; sleep 12; got 12
fi
if [ -n "$N_HELD" ]; then
    lvl() { case $KIND in unity) python3 sw.py "$I_HOLE" "$([ $1 = 1 ] && echo on || echo off)" ;; rm) bash sw.sh sw "$N_HOLE" $1 ;; *) bash ctl.sh sw "$I_HOLE" $1 ;; esac >/dev/null 2>&1; }
    mark "HELD: the ball lands in the hole, its kick waits until the mode's blocks let the ball go"; sw HELD; sleep 2; lvl 1
    sleep 15; shot held; say "let go:"; wl "(is|are) let go" 50; sleep 1; lvl 0; got 16
    [ $KIND = pb ] && grep -E 'SW (39|42) ' "$PB_RIG/pbfast.log" | tail -4
fi
say "PAD errors: $(grep -a -c -i -E 'exception|traceback|script error' "$LOG")"; grep -a -i -E 'exception|traceback|script error|Error:' "$LOG" | sort | uniq -c | head -5 | cut -c1-250
say "=== done"
