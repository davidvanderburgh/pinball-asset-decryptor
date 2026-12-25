#!/bin/bash
# PAD-2358 music modes, sound options, attract items, random clips and light shows on one game's rig:
#   proof_pad2358.sh labyrinth|dune|winchester|houdini|tbl|rm [quick]
# One rig slot, hidden and muted. The overlays are proof_pad2358_stage.py's.
#   boot 1: the attract items, a flipper's sound, Music Mode set to 2, a game with the swapped song, the sounds in turn,
#           a shot sound, the light show's lamps and the random clip.   boot 2: the jukebox (not with quick).
# BoF needs BOF_KEYS (the app's title_keys()); pass it in the environment, never on the command line.
set -u
TK=$1; QUICK=${2:-}
P=/mnt/c/Users/david/Documents/development/pad-triage/work
W=$P/tickets/PAD-2358
A=$P/artifacts/PAD-2358/rig
L=$W/tools/spike2_emu/riglock.sh
WHO=PAD-2358
I="/mnt/e/D-drive backup 2026-12-23/Pinball/images"
case $TK in
    houdini) KIND=ap; T=$W/tools/ap_emu; SW=leftInlane; SPIN=spinner; UPD="$I/AP/houdini-gamecode_21.10.25.pkg" ;;
    tbl) KIND=dp; T=$W/tools/dp_emu; SW=leftInlane; SPIN=spinner
         IMG=${DP_IMG:-/var/tmp/PAD-2358_tbl/PAD-2358_tbl.img}; UPD="" ;;      # a disk with 1.15 on it
    labyrinth) UPD="$I/BoF/lab.fun"; VER=2026.01.30; SPIN=spinner ;;
    dune) UPD="$I/BoF/dune.fun"; VER=2026.11.10; SPIN=spinner_center ;;
    winchester) UPD="$I/BoF/winchester.fun"; VER=2026.04.29; SPIN=spinner ;;
    rm) KIND=spk; T=$W/tools/spooky_emu/proc; SW=leftInlane; SPIN=slingRight; UPD="" ;;                # its cached build
    *) echo "which game?"; exit 2 ;;
esac
[ -n "${VER:-}" ] && { KIND=bof; T=$W/tools/bof_emu; SW=inlane_left; PORT=$W/tools/bof_emu/modes/ports/$TK-$VER.json; }
NAME=$TK
PROOF=$A/${NAME}_proof.txt
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$PROOF"; }

S=
for k in $(seq 1 120); do
    S=$(bash "$L" take --any "$WHO" "music and attract $NAME" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 15
done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
case $KIND in
    ap)  . "$T/appath.sh"; RIG=$AP_RIG; LOG=$AP_RIG/padmodes.log; STORE=$AP_RIG
         export PADMODES_DIR=$A/$NAME/pad ;;
    dp)  . "$T/dppath.sh"; RIG=$DP_RIG; LOG=$DP_RIG/vm/padmodes.log; STORE=$DP_RIG
         export PADMODES_DIR=$A/$NAME/modes ;;
    spk) . "$T/sppath.sh"; RIG=$SPP_RIG; LOG=$SPP_RIG/game/RickAndMorty/pad/padmodes.log; STORE=$SPP_RIG
         export SPK_PAD_OVERLAY=$A/$NAME/pad ;;
    bof) . "$T/bofpath.sh"; RIG=$BOF_RIG; LOG=$BOF_RIG/pad/pad_modes.log; STORE=$BOF_ROOT/home/$TK
         export BOF_TITLE=$TK BOF_PAD_OVERLAY=$A/$NAME/pad ;;
esac
( while sleep 60; do bash "$L" use "$S" "$WHO" "music and attract $NAME" >/dev/null 2>&1 || true; done ) &
KEEP=$!
BOOTS=0
stop_game() { bash "$T/killgame.sh" >/dev/null 2>&1; bash "$T/stop.sh" >/dev/null 2>&1; sleep 3; }
cleanup() {
    cp "$LOG" "$A/${NAME}_game${BOOTS}.log" 2>/dev/null
    stop_game
    kill $KEEP 2>/dev/null
    bash "$L" release "$S" "$WHO" >/dev/null 2>&1
}
trap cleanup EXIT
: > "$PROOF"
say "=== PAD-2358 $TK, slot $S, $UPD (hidden, muted)"

# BoF: board numbers by name, from the port report
bofn() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["switch_ids"][sys.argv[2]])' "$PORT" "$1"; }
sw() {           # sw <name|coin|start|plunge|drain|tilt>: a tap
    case $KIND in
        ap) case $1 in
                coin) (cd "$T" && python3 sw.py coin1 tap 150; sleep 0.5; python3 sw.py coin1 tap 150) ;;
                start) (cd "$T" && python3 sw.py startButton tap 200) ;;
                plunge|drain) bash "$T/ctl.sh" "$1" ;;
                *) (cd "$T" && python3 sw.py "$1" tap 200) ;;
            esac ;;
        dp) case $1 in
                coin) (cd "$T" && python3 sw.py credit1 tap 150) ;;
                start) (cd "$T" && python3 sw.py startButton tap 200) ;;
                plunge) (cd "$T" && python3 sw.py launchButton tap 200; sleep 1; python3 sw.py shooterLaneExit tap 150) ;;
                *) (cd "$T" && python3 sw.py "$1" tap 200) ;;
            esac ;;
        spk) case $1 in
                coin) bash "$T/sw.sh" tap coin1 150 ;;
                start) bash "$T/sw.sh" tap startButton 200 ;;
                plunge) bash "$T/sw.sh" tap launchBall 200 ;;
                drain) bash "$T/sw.sh" drain ;;
                *) bash "$T/sw.sh" tap "$1" 150 ;;
            esac ;;
        bof) case $1 in
                coin) bash "$T/ctl.sh" tap "$(bofn coin_1)" 150 ;;
                start|launch|tilt) bash "$T/ctl.sh" tap "$(bofn "$1")" 200 ;;
                plunge) bash "$T/ctl.sh" tap "$(bofn launch)" 200; sleep 1; bash "$T/ctl.sh" plunge ;;
                drain) bash "$T/ctl.sh" drain ;;
                *) bash "$T/ctl.sh" tap "$(bofn "$1")" 200 ;;
            esac ;;
    esac >/dev/null 2>&1
}
flip() {         # flip l|r on|off
    local n
    case $KIND in
        ap) [ "$1" = l ] && n=flipperLwL || n=flipperLwR
            (cd "$T" && python3 sw.py $n "$([ "$2" = on ] && echo close || echo open)") ;;
        dp) [ "$1" = l ] && n=flipperLwL || n=flipperLwR
            (cd "$T" && python3 sw.py $n "$([ "$2" = on ] && echo down || echo up)") ;;
        spk) [ "$1" = l ] && n=flipperLwL || n=flipperLwR
            bash "$T/sw.sh" sw $n "$([ "$2" = on ] && echo 1 || echo 0)" ;;
        bof) [ "$1" = l ] && n=$(bofn flipper_button_ll) || n=$(bofn flipper_button_lr)
            bash "$T/ctl.sh" sw "$n" "$([ "$2" = on ] && echo 1 || echo 0)" ;;
    esac >/dev/null 2>&1
}
tap() { flip "$1" on; sleep 0.3; flip "$1" off; sleep 1.2; }
show() { tail -n +"${2:-1}" "$LOG" 2>/dev/null | grep -a -E "$1" | sed 's/^/    log: /' | tee -a "$PROOF"; }
lines() { local c; c=$(wc -l < "$LOG" 2>/dev/null); echo "${c:-0}"; }
starts() { local c; c=$(grep -a -c -E 'ball_start \(|ball_started \(|ball starting \(' "$LOG" 2>/dev/null); echo "${c:-0}"; }
PAT='sounds: |random clips|attract item|light show|settings page|ball_start|ball starting|ball_started|Traceback|Error|rror:'
dump() {
    local f; f=$(find "$STORE" -name pad_settings.cfg 2>/dev/null | head -1)
    say "--- $1: ${f:-no pad_settings.cfg under $STORE}"
    [ -n "$f" ] && sed 's/^/    /' "$f" | tee -a "$PROOF"
}
boot() {
    [ $BOOTS -gt 0 ] && { cp "$LOG" "$A/${NAME}_game${BOOTS}.log" 2>/dev/null; stop_game; }
    BOOTS=$((BOOTS+1))
    rm -f "$LOG"
    say "=== boot $BOOTS"
    if [ $KIND = dp ]; then timeout 1500 bash "$T/watch.sh" "$IMG" > "$A/${NAME}_boot$BOOTS.out" 2>&1
    elif [ $KIND = spk ]; then timeout 1500 bash "$T/run_game.sh" rm_20220902 > "$A/${NAME}_boot$BOOTS.out" 2>&1
    else timeout 1500 bash "$T/watch.sh" "$UPD" > "$A/${NAME}_boot$BOOTS.out" 2>&1; fi
    local rc=$?; say "watch.sh rc=$rc"
    [ $rc = 0 ] || { tail -3 "$A/${NAME}_boot$BOOTS.out" | tee -a "$PROOF"; exit 3; }
    local ok=0 i
    for i in $(seq 1 100); do
        grep -q -a -E 'PadRuntime added|PadModes joined|joined the game' "$LOG" 2>/dev/null && { ok=1; break; }
        sleep 3
    done
    [ $ok = 1 ] || { say "the runtime never joined: $(tail -3 "$A/${NAME}_boot$BOOTS.out")"; exit 3; }
    say "runtime joined"; sleep 15
    show "$PAT"
}

# Lebowski's serve empties one trough switch; they rest closed, so letting go of all six is every ball home
[ $KIND = dp ] && drain() { (cd "$T" && for k in 1 2 3 4 5 6; do python3 sw.py trough$k tap 120; done) >/dev/null 2>&1; }
case $KIND in ap|spk) drain() { sw drain; } ;; esac
[ $KIND = bof ] && drain() {          # the ball saver serves a drained ball back, so tilt it first
    local k; for k in 1 2 3; do sw tilt; sleep 4.5; done; sleep 3; sw drain; }
shot() { bash "$T/shot.sh" "$A/${NAME}_$1.png" >/dev/null 2>&1 || say "no picture $1"; }
lamps() {
    case $KIND in
        ap) cp "$RIG/lights.json" "$A/${NAME}_$1.leds.json" 2>/dev/null ;;
        bof) bash "$T/ctl.sh" leds > "$A/${NAME}_$1.leds.json" 2>/dev/null ;;
    esac
}
waitlog() {      # waitlog <regex> <from line> <seconds>
    local i; for i in $(seq 1 "$3"); do tail -n +"$2" "$LOG" 2>/dev/null | grep -a -q -E "$1" && return 0; sleep 1; done
    say "NOT SEEN in $3 s: $1"; return 1
}

over() {         # overlay <"" | juke/>: the mode folder the next boot runs
    case $KIND in ap) export PADMODES_DIR=$A/$NAME/$1pad ;; spk) export SPK_PAD_OVERLAY=$A/$NAME/$1pad ;; dp) export PADMODES_DIR=$A/$NAME/$1modes ;;
        bof) export BOF_PAD_OVERLAY=$A/$NAME/$1pad ;; esac; }
rec() {          # rec <name> <seconds>: the screen at 12 pictures a second, for a motion GIF
    local size=1366x768; [ $KIND = bof ] && size=3840x1440
    [ $KIND = spk ] && return 0            # its screen is inside the rig's own network namespace
    ffmpeg -loglevel error -y -f x11grab -framerate 12 -video_size $size -i "$(cat "$RIG/display")" -t "$2" \
        -c:v libx264 -preset ultrafast -crf 18 -pix_fmt yuv420p "$A/${NAME}_$1.mp4" 2>>"$A/${NAME}_rec.err" || say "no recording $1"; }
ledrec() {       # ledrec <seconds>: the lights over and over, a line each ("<ms> <json>"), for a motion GIF of the light show
    [ $KIND = bof ] || return 0
    python3 - "$T" "$1" > "$A/${NAME}_show.leds.txt" <<'PY' || say "no lights recording"
import os, sys, time
sys.path.insert(0, sys.argv[1])
import bofctl
s, end = bofctl.connect(os.environ.get("PAD_SLOT", "0")), time.time() + float(sys.argv[2])
while time.time() < end:
    print(int(time.time() * 1000), bofctl.ask(s, "leds"))
    time.sleep(0.05)
PY
}
page() {         # opens the settings page, one RIGHT on row 0 (Music Mode), saves
    local n0 k; n0=$(lines); say "=== settings page: Music Mode, one RIGHT"
    for k in 1 2 3 4; do
        flip l on; flip r on; sleep 7; flip l off; flip r off; sleep 2
        tail -n +"$n0" "$LOG" | grep -a -q "settings page: OPEN" && break
        sleep 10
    done
    tap r; shot page
    flip l on; flip r on; sleep 0.6; flip l off; flip r off; sleep 4
    show "$PAT" "$n0"
}
begin() {        # a one-player game: a ball starts
    local k s0; s0=$(starts)
    for k in $(seq 1 10); do sw coin; sleep 1; sw start; sleep 7; [ "$(starts)" -gt "$s0" ] && return 0; done
    say "no ball start seen"
}
ended() { tail -n +"$e0" "$LOG" | grep -a -q -E 'game_ended|game_over|game over|attract item [0-9]+ up'; }
finish() {       # drains until the game is over
    local k; e0=$(( $(lines) + 1 ))         # an attract item from here on is the attract after this game
    for k in $(seq 1 12); do drain; sleep 9; ended && break; sw plunge; sleep 3; done
    ended && say "game over seen" || say "game over NOT seen"
}
{   # read whole before it runs, so the file may be edited meanwhile
find "$STORE" \( -name pad_settings.cfg -o -name pad_saved.progress \) -print -delete 2>/dev/null
over ""; boot
n0=1
say "=== attract items"
n=$(( $(lines) + 1 ))      # a whole round from here: a quick boot has shown the first ones already
waitlog 'attract item 1 up' "$n" 150 && { sleep 2; shot attract_picture; }
waitlog 'attract item 2 up' "$n" 120 && { sleep 2; shot attract_text; }
waitlog 'attract item 3 up' "$n" 120 && { rec attract_motion 8; sleep 3; shot attract_after; }
show "$PAT" 1
n=$(lines); say "=== flippers in attract"; tap l; sleep 3; tap r; sleep 2; show "$PAT" "$n"
page; dump "after the page"
say "=== start pressed while an item is up"
n=$(lines); waitlog 'attract item [0-9]+ up' "$n" 120; sleep 1; n0=$(lines)
( sleep 1; rec ball_start 20 ) & R=$!
begin; wait $R; shot game
say "=== ball 1"; sw plunge; sleep 3
for k in 1 2 3; do lamps "play$k"; sleep 0.8; done
ledrec 9
for k in 1 2 3; do sw "$SW"; sleep 1.5; done
for k in 1 2 3 4 5 6; do sw "$SPIN"; sleep 0.7; done
sleep 4; shot play; show "$PAT" "$n0"
n=$(lines); say "=== the game ends"; finish; sleep 12; lamps after; show "$PAT" "$n"
n=$(lines); say "=== attract again"; waitlog 'attract item [0-9]+ up' "$n" 150; sleep 2; shot attract_again
if [ "$QUICK" != quick ]; then
    over juke/; boot; n0=$(lines)
    say "=== jukebox game (Music Mode kept from boot 1)"; begin; sw plunge; sleep 30; show "$PAT" 1
fi
say "=== done"
exit 0
}
