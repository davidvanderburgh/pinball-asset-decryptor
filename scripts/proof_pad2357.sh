#!/bin/bash
# PAD-2357 practice mode, colour-blind inserts and spoken scores on the AP, DP and BoF rigs:
#   proof_pad2357.sh ap|dp|bof
# One rig slot, hidden and muted. The overlay (proof_pad2357_stage.py) has every setting on and a 12 s LIFE mode.
#   A. PAD's settings page: Spoken Scores On.   B. a practice game of LIFE.
#   C. a two-player co-op game with a handicap. D. the competition row On, and a game.
# BoF needs BOF_KEYS (the app's title_keys()); pass it in the environment, never on the command line.
set -u
KIND=$1
P=/mnt/c/Users/david/Documents/development/pad-triage/work
W=$P/tickets/PAD-2357
A=$P/artifacts/PAD-2357/rig
L=$W/tools/spike2_emu/riglock.sh
WHO=PAD-2357
case $KIND in
    ap)  T=$W/tools/ap_emu; TK=houdini; SW=leftInlane
         UPD="/mnt/e/D-drive backup 2026-12-23/Pinball/images/AP/houdini-gamecode_21.10.25.pkg" ;;
    dp)  T=$W/tools/dp_emu; TK=tbl; SW=leftInlane
         IMG=${DP_IMG:-/var/tmp/PAD-2357_tbl_standin/PAD-2357_tbl.img}      # the base build is cached under this name
         UPD="/mnt/e/D-drive backup 2026-12-23/Pinball/images/Dutch Pinball/TBL-v1.15.zip" ;;
    bof) T=$W/tools/bof_emu; TK=labyrinth; SW=inlane_left
         UPD="/mnt/e/D-drive backup 2026-12-23/Pinball/images/BoF/lab.fun"
         PORT=$W/tools/bof_emu/modes/ports/labyrinth-2026.01.30.json ;;
    *) echo "usage: proof_pad2357.sh ap|dp|bof"; exit 2 ;;
esac
NAME=${KIND}_$TK
PROOF=$A/${NAME}_proof.txt
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$PROOF"; }

S=
for k in $(seq 1 120); do
    S=$(bash "$L" take --any "$WHO" "practice access $NAME" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 15
done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
case $KIND in
    ap)  . "$T/appath.sh"; RIG=$AP_RIG; LOG=$AP_RIG/padmodes.log; STORE=$AP_RIG
         export PADMODES_DIR=$A/$NAME/pad ;;
    dp)  . "$T/dppath.sh"; RIG=$DP_RIG; LOG=$DP_RIG/vm/padmodes.log; STORE=$DP_RIG
         export PADMODES_DIR=$A/$NAME/modes ;;
    bof) . "$T/bofpath.sh"; RIG=$BOF_RIG; LOG=$BOF_RIG/pad/pad_modes.log; STORE=$BOF_ROOT/home/labyrinth
         export BOF_TITLE=labyrinth BOF_PAD_OVERLAY=$A/$NAME/pad ;;
esac
( while sleep 60; do bash "$L" use "$S" "$WHO" "practice access $NAME" >/dev/null 2>&1 || true; done ) &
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
say "=== PAD-2357 practice and accessibility, $KIND $TK, slot $S, $UPD (hidden, muted)"
say "title.cfg: $(grep -v '^#' "$A/$NAME/$([ $KIND = dp ] && echo modes || echo pad/modes)/title.cfg" | tr '\n' ' ')"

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
        bof) [ "$1" = l ] && n=$(bofn flipper_button_ll) || n=$(bofn flipper_button_lr)
            bash "$T/ctl.sh" sw "$n" "$([ "$2" = on ] && echo 1 || echo 0)" ;;
    esac >/dev/null 2>&1
}
tap() { flip "$1" on; sleep 0.3; flip "$1" off; sleep 1.2; }
show() { tail -n +"${2:-1}" "$LOG" 2>/dev/null | grep -a -E "$1" | sed 's/^/    log: /' | tee -a "$PROOF"; }
lines() { local c; c=$(wc -l < "$LOG" 2>/dev/null); echo "${c:-0}"; }
starts() { local c; c=$(grep -a -c -E 'ball_start \(|ball_started \(|ball starting \(' "$LOG" 2>/dev/null); echo "${c:-0}"; }
PAT='LIFE|settings page|practice|colour-blind|spoken|says "|said once|words played|co-op|competition|score feed|handicap|Traceback|Error|rror:'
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
    if [ $KIND = dp ]; then timeout 1500 bash "$T/watch.sh" "$IMG" "$UPD" > "$A/${NAME}_boot$BOOTS.out" 2>&1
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
[ $KIND = ap ] && drain() { sw drain; }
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
page() {         # page <row number from 0> <picture>: opens PAD's page, steps to the row, one RIGHT, saves
    local n0 k; n0=$(lines)
    say "=== settings page: row $1, one RIGHT"
    for k in 1 2 3 4; do
        flip l on; flip r on; sleep 7; flip l off; flip r off; sleep 2
        tail -n +"$n0" "$LOG" | grep -a -q "settings page: OPEN" && break
        sleep 15
    done
    for k in $(seq 1 "$1"); do tap l; done
    tap r; shot "$2"
    flip l on; flip r on; sleep 0.6; flip l off; flip r off; sleep 4
    show "$PAT" "$n0"
}
practice() {
    local n0 k; n0=$(lines)
    say "=== practice: both flippers 2.2 s"
    for k in 1 2 3 4; do
        flip l on; flip r on; sleep 2.2; flip l off; flip r off; sleep 1.5
        tail -n +"$n0" "$LOG" | grep -a -q "practice: menu OPEN" && break
        sleep 10
    done
    shot practice_normal; tap r; shot practice_menu
    sw coin; sleep 1; sw start
    waitlog 'ball_start \(|ball_started \(|ball starting \(' "$n0" 60
    sw plunge; sleep 3; sw "$SW"; sleep 3; shot practice_game
    waitlog 'flippers are off' "$n0" 45
    shot practice_over; sleep 2
    for k in 1 2 3 4 5; do                # a ball saver serves the ball back: plunge and drain it again
        drain; waitlog 'practice game is over|not posted' "$n0" 16 && break
        sw plunge; sleep 4
    done
    sleep 12; shot practice_after
    show "$PAT" "$n0"
    say "back out of the menu"; sleep 32
}
waitover() {     # waitover <starts before> <seconds>: the next ball started, or the game is over
    local i; for i in $(seq 1 "$2"); do
        [ "$(starts)" -gt "$1" ] && return 0
        tail -n +"$n0" "$LOG" | grep -a -q -E 'game_ended|game_over|game over|competition: .*over|co-op: .*over' && return 0
        sleep 1; done; return 1
}
game() {         # game <players> <balls> <what>
    local n0 s0 k b; n0=$(lines); s0=$(starts)
    say "=== game: $3"
    for k in $(seq 1 10); do sw coin; sleep 1; sw start; sleep 8; [ "$(starts)" -gt "$s0" ] && break; done
    [ "$(starts)" -gt "$s0" ] || say "no ball start seen"
    if [ "$1" = 2 ]; then sw coin; sleep 1; sw start; sleep 2; fi
    for b in $(seq 1 "$2"); do
        s0=$(starts); sw plunge; sleep 3; sw "$SW"; sleep 4
        lamps "$4_ball$b"; [ "$b" = 1 ] && shot "$4_game"
        sleep 10
        for k in 1 2 3 4 5; do            # a ball saver serves the ball back: drain it again
            drain
            waitover "$s0" 16 && break
            sw plunge; sleep 4
        done
        [ "$b" = "$2" ] || [ "$(starts)" -gt "$s0" ] || say "no next ball after ball $b"
        sleep 2
    done
    sleep 15; show "$PAT" "$n0"
}
{   # read whole before it runs, so the file may be edited meanwhile
find "$STORE" \( -name pad_settings.cfg -o -name pad_saved.progress \) -print -delete 2>/dev/null
boot; shot attract; lamps attract
page 11 settings; dump "after the page"
practice
game 2 6 "two players, co-op, handicaps 2 and -2" coop
page 6 competition
game 1 3 "competition" comp
say "=== done"
exit 0
}
