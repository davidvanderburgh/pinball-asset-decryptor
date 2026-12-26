#!/bin/bash
# proof_pad2492.sh <title> <overlays dir> [build]     (as root in WSL; proof_pad2492_stage.py made the overlay)
# PAD-2492 on one game's rig, hidden and muted, in music mode $MM (2 by default, picked as the operator's saved row is): a
# mode's sounds of that music mode, the clip after its end, another mode that cuts it, a mode ended by the drain and by the
# tilt, a video mode a mode starts (American Pinball, Dutch Pinball), a picture and a clip (The Big Lebowski), a start_all
# wizard, the game over. MM=1 plays only the sounds. BoF needs BOF_KEYS in the environment. REC=1 keeps motion recordings.
set -u
TK=$1; A=$2/$TK; BUILD=${3:-}; MM=${MM:-2}
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; WHO=PAD-2492
I="/mnt/e/D-drive backup 2026-12-23/Pinball/images"
. "$A/names.sh"
case $TK in
    bj) KIND=unity; COIN=90; START=87; FL=86; FR=80 ;;
    h78|ultraman) KIND=unity; COIN=56; START=87; FL=81; FR=80 ;;
    looney) KIND=unity; COIN=90; START=87; FL=86; FR=80 ;;
    rm|ac) KIND=rm ;;
    houdini) KIND=ap; UPD="$I/AP/houdini-gamecode_21.10.25.pkg" ;;
    bbq) KIND=ap; UPD="$I/AP/bbq-gamecode_24.07.04.pkg" ;;
    hw) KIND=ap; UPD="$I/AP/hotwheels-gamecode_21.10.24.pkg" ;;
    predator) KIND=pb; UPD="$I/Pinball Brothers/pbpp_predator_game_1_0_1.upd" ;;
    tbl) KIND=dp; UPD=${DP_IMG:-} ;;
    dune) KIND=bof; UPD="$I/BoF/dune.fun"; FL=8; FR=22 ;;
    labyrinth) KIND=bof; UPD="$I/BoF/lab.fun"; FL=15; FR=22 ;;
    winchester) KIND=bof; UPD="$I/BoF/winchester.fun"; FL=8; FR=21 ;;
esac
rm -f "$A"/*$MM.png "$A/proof$MM.txt"; mkdir -p "$A"
exec > >(tee "$A/proof$MM.txt") 2>&1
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
        export PADMODES_DIR=$A/modes; dp_clear_rig ;;    # last run's folder goes first: the seeder writes into the new one
    pb) T=$W/tools/pb_emu; . "$T/pbpath.sh"; LOG=$PB_RIG/vm/padvm.log; export PADVM_DIR=$A/pad
          RUN=(bash "$T/watch.sh" "$UPD"); STORE=$PB_ROOT/nv$S ;;
    bof) T=$W/tools/bof_emu; export BOF_TITLE=$TK; . "$T/bofpath.sh"; LOG=$BOF_RIG/pad/pad_modes.log
         RUN=(bash "$T/watch.sh" "$UPD"); STORE=$BOF_ROOT/home/$TK ;;
esac
( while sleep 60; do bash "$L" use "$S" "$WHO" "proof $TK" >/dev/null 2>&1; done ) & KEEP=$!
done_() { kill ${SEED:-} 2>/dev/null; cp "$LOG" "$A/runtime$MM.log" 2>/dev/null; bash "$T/killgame.sh" >/dev/null 2>&1; [ -f "$T/stop.sh" ] && bash "$T/stop.sh" >/dev/null 2>&1
          kill $KEEP 2>/dev/null; bash "$L" release "$S" "$WHO" >/dev/null 2>&1; }
trap done_ EXIT
cd "$T"
sw() {    # sw <coin|start|plunge|drain|SHOT|START|AT|QUIET|WIZ>: one tap
    local n=$1 i=$1; case $1 in SHOT|START|AT|QUIET|WIZ|HOLD) eval "n=\$N_$1 i=\$I_$1" ;; esac
    [ "$1" = START_BTN ] && n=start
    case $KIND in
        unity) case $1 in tilt) python3 sw.py $([ $TK = h78 ] && echo 85 || echo 84) pulse 200 ;; coin) python3 sw.py $COIN pulse 200 ;; start) python3 sw.py $START pulse 200 ;; plunge|drain) python3 sw.py "$1" ;; *) python3 sw.py "$i" pulse 200 ;; esac ;;
        rm) case $1 in tilt) bash sw.sh tap tilt 200 ;; coin) bash sw.sh tap coin1 150 ;; start) bash sw.sh tap startButton 200 ;; plunge) bash sw.sh tap $([ $TK = ac ] && echo launchBallButton || echo launchBall) 200 ;; drain) bash sw.sh drain ;; *) bash sw.sh tap "$n" 150 ;; esac ;;
        ap) case $1 in tilt) python3 sw.py tilt tap 200 ;; coin) python3 sw.py coin1 tap 150; sleep 0.4; python3 sw.py coin1 tap 150 ;; start) python3 sw.py startButton tap 200 ;; plunge|drain) bash ctl.sh "$1" ;; *) python3 sw.py "$n" tap 200 ;; esac ;;
        dp) case $1 in tilt) python3 sw.py tilt tap 200 ;; coin) python3 sw.py credit1 tap 150 ;; start) python3 sw.py startButton tap 200 ;; plunge) python3 sw.py launchButton tap 200; sleep 1; python3 sw.py shooterLaneExit tap 150 ;;
               drain) for k in 1 2 3 4 5 6; do python3 sw.py trough$k tap 120; done ;; *) python3 sw.py "$n" tap 200 ;; esac ;;
        pb) case $1 in coin) bash ctl.sh tap 5 ;; start) bash ctl.sh tap 10 ;; plunge) bash ctl.sh tap 18; sleep 1.5; bash ctl.sh tap 18; sleep 1; bash ctl.sh plunge ;; drain) bash ctl.sh drain ;; tilt) bash ctl.sh tap 11 ;; *) bash ctl.sh tap "$i" ;; esac ;;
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
shot() { bash shot.sh "$A/$1$MM.png" >/dev/null 2>&1 && say "picture $1" || say "NO PICTURE $1"; }
n() { wc -l < "$LOG" 2>/dev/null || echo 0; }
mark() { M=$(n); say "== $*"; }
got() { tail -n +$((M + 1)) "$LOG" | grep -a -v -E "lamps:|show" | cut -c1-230 | head -"${1:-14}" | sed 's/^/    /'; }
wl() { local i; for i in $(seq 1 $(($2 * 2))); do tail -n +$((M + 1)) "$LOG" 2>/dev/null | grep -a -q -E "$1" && return 0; sleep 0.5; done; say "NOT SEEN in $2 s: $1"; return 1; }
ballend() {    # drains (tilting first where the ball save would serve it back) until the log has <regex>
    local k; for k in 1 2 3 4 5 6 7; do tail -n +$((M + 1)) "$LOG" | grep -a -q -E "$1" && return 0; sw drain; sleep 5; [ $k -gt 2 ] && { sw plunge; sleep 2; sw SHOT; sleep 1; }; done; wl "$1" 5; }

game_dir() { case $KIND in ap) ls -d "$AP_RIG"/game/*/pad "$AP_RIG"/game/pad 2>/dev/null | head -1 | xargs -r dirname ;; dp) [ -d "$DP_RIG/vm" ] && echo "$DP_RIG" ;; rm) dirname "$(dirname "$LOG")" ;; esac; }
seed() {    # the operator's saved Music Mode row (musicmode or music_mode, by runtime), as soon as the rig has made its folder
    local g f k d
    put() { grep -q "^musicmode = $MM" "$1/pad_settings.cfg" 2>/dev/null && return
            sed -i '/^music_*mode/d' "$1/pad_settings.cfg" 2>/dev/null
            printf 'musicmode = %s\nmusic_mode = %s\n' "$MM" "$MM" >> "$1/pad_settings.cfg"; chmod 666 "$1/pad_settings.cfg"; }
    for k in $(seq 1 2400); do
        case $KIND in
            ap|rm|dp) g=$(game_dir)      # only a folder this run made: the last run's is being deleted
                [ -n "$g" ] && [ "$(stat -c %W "$g" 2>/dev/null || echo 0)" -ge "$T0" ] && { [ -d "$g/config" ] && g=$g/config; put "$g"; } ;;
            pb) [ -d "$PB_RIG/vm" ] && put "$PB_RIG/vm" ;;
            unity|bof) [ -d "$STORE/$TK/game" ] && put "$STORE/$TK/game"      # Halloween keeps its settings in /game
                while read -r d; do put "$d"; done < <(find "$STORE" -maxdepth 8 -type d \( -path "*/app_userdata/*" -o -path "*/unity3d/*/*" \) -prune 2>/dev/null) ;;
        esac
        [ "$LOG" -nt "$A/names.sh" ] && [ "$(stat -c %Y "$LOG" 2>/dev/null || echo 0)" -ge "$T0" ] && grep -a -q "music mode" "$LOG" && return; sleep 0.1
    done; }
rec() {    # rec <name> <seconds>: the hidden screen at its real speed, in the background
    [ "${REC:-0}" = 1 ] || return 0
    local d b; d=$(cat "$(dirname "$(ls "$AP_RIG/display" "$DP_RIG/display" "$SPK_RIG/display" "$SPP_RIG/display" "$PB_RIG/display" "$BOF_RIG/display" 2>/dev/null | head -1)")/display")
    b=$(python3 -c 'import struct,sys; print("%dx%d" % struct.unpack(">II", open(sys.argv[1],"rb").read(24)[16:]))' "$A/ready$MM.png")
    ffmpeg -y -loglevel error -f x11grab -framerate 25 -video_size "$b" -i "$d+0,0" -t "$2" -c:v libx264 -preset ultrafast -crf 16 "$A/$1$MM.mp4" < /dev/null & }
: "${AP_RIG:=/none}" "${DP_RIG:=/none}" "${SPK_RIG:=/none}" "${SPP_RIG:=/none}" "${PB_RIG:=/none}" "${BOF_RIG:=/none}" "${BOF_HOME:=/none}"
END_ON="on the screen after its end"; END_OFF="clip after (its end|a mode) is off the screen"
want() { [ -z "${ONLY:-}" ] || [[ " $ONLY " = *" $1 "* ]]; }     # ONLY="sounds vm": those parts
serve() { sleep "${1:-6}"; sw plunge; sleep 3; }

rm -f "$LOG"; say "=== PAD-2492 $TK, slot $S, music mode $MM (hidden, muted)"
T0=$(date +%s); seed & SEED=$!
[ $TK = tbl ] && [ -n "$BUILD" ] && RUN=(bash "$T/run_game.sh" "$BUILD")
timeout 600 "${RUN[@]}" > "$A/boot$MM.out" 2>&1; say "started, rc $?"
M=0; wl "PadRuntime added|joined the game|PadModes joined|modes: settings page ready|modes: game types:|PADMODES" 150 || { tail -5 "$A/boot$MM.out" | cut -c1-200; exit 3; }
[ $KIND = dp ] && wl "the game has loaded" 180
grep -a -E "music mode|start_all|refused|SKIPPED|skipped|rror|video mode|vm " "$LOG" | head -12 | cut -c1-220 | sed 's/^/    /'; sleep 14; shot ready
mark "a game starts"; sw coin; sleep 0.6; sw coin; sleep 0.6; sw coin; sleep 1; sw start; sleep 9; sw plunge; sleep 4; got 6
if want sounds; then
mark "SOUNDS in music mode $MM"; sw START; wl "SOUNDS: STARTED|SOUNDS.*start" 6; sleep 1; sw SHOT; sleep 1; shot sounds; rec end 18; got 12
mark "it ends: its clip plays after it"; wl "$END_ON" 20 && { sleep 1.5; shot endclip; }; wl "$END_OFF" 15; sleep 1; shot endgone; got 8
fi
[ "$MM" = 1 ] && { say "PAD errors: $(grep -a -c -i -E 'exception|traceback|script error' "$LOG")"; say "=== done"; exit 0; }
if want cut; then
mark "again, and CUTTER starts while the clip plays"; sw START; sleep 2; sw SHOT; wl "$END_ON" 20; sleep 1; sw AT; wl "$END_OFF" 5; sleep 0.7; shot cut; got 9; sleep 8
fi
if [ $TK = tbl ] && want pic; then
mark "PICTURED: a picture and a clip while it runs"; sw WIZ; rec pic 8; sleep 3; shot pic1; sleep 1; shot pic2; sleep 11; shot picgone; got 10
elif [ -n "$(grep -l start_all "$A"/modes/4_wizard.mode 2>/dev/null)" ] && want wiz; then
mark "WIZARD: its modes were played, its switch starts it"; sw WIZ; wl "WIZARD.*(STARTED|start)" 5; sleep 1.5; shot wizard; sleep 10; got 6
fi
lvl() { case $KIND in ap) python3 sw.py "$N_HOLD" "$([ $1 = 1 ] && echo close || echo open)" ;; dp) python3 sw.py "$N_HOLD" "$([ $1 = 1 ] && echo down || echo up)" ;; esac >/dev/null 2>&1; }
if [ -n "$VID" ] && want vm; then
mark "the ball lands in $N_HOLD: the video mode"; lvl 1; rec vm 16; wl "$VID.*begins|begins" 20; sleep 3; shot vm1
for k in $(seq 1 40); do tail -n +$((M + 1)) "$LOG" | grep -a -q -E "vm .*(END|ended|over)|$VID.*(END|ended|over for)" && break; tap l 0.4; tap r 0.6; [ $k = 3 ] && shot vm2; [ $k = 8 ] && shot vm3; done
wl "$VID.*(ended|over)|Dash.*ended|DASH.*ended" 60; lvl 0; sleep 4; shot vmgone; got 24
fi
if want drain || want tilt; then
want drain && { mark "DRAINER ends with its ball"; sw QUIET; wl "DRAINER.*(STARTED|start)" 5; sleep 1; sw SHOT; ballend "$END_ON"; sleep 1.5; shot drained; wl "$END_OFF" 40; sleep 1; shot drainedgone; got 8; }
serve 7
mark "DRAINER ends by the tilt"; sw QUIET; wl "DRAINER.*(STARTED|start)" 5; sleep 1; for k in 1 2 3 4 5; do sw tilt; sleep $([ $KIND = ap ] && echo 6 || echo 1.6); grep -q -E "DRAINER(: ended| over) \(.*(tilt|ball ended)" <(tail -n 12 "$LOG") && break; done; wl "$END_ON" 10; sleep 0.5; shot tilted; sw drain; wl "$END_OFF" 40; got 10
serve 9
fi
if want over; then
mark "DRAINER ends with the game"; sw QUIET; sleep 2
for k in $(seq 1 $([ $KIND = pb ] && echo 20 || echo 12)); do tail -n +$((M + 1)) "$LOG" | grep -a -q -i -E "game over|game_over|game ended|the game is over|game ends|no game" && break; sw drain; sleep 6; sw plunge; sleep 2; [ $KIND = pb ] && { sw SHOT; sleep 12; sw QUIET; sleep 1; }; done
sleep 1; shot over1; sleep 9; shot over2; got 14
fi
say "PAD errors: $(grep -a -c -i -E 'exception|traceback|script error' "$LOG")"; grep -a -i -E 'exception|traceback|script error|Error:' "$LOG" | sort | uniq -c | head -5 | cut -c1-250
say "=== done"
