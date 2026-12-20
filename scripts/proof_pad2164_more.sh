#!/bin/bash
# PAD-2164 Inactivity Pauses Timers rig proof on the P-ROC and BoF rigs: proof_pad2164_more.sh ap|dp|bof
# One rig slot, hidden and muted. The overlay (artifacts/PAD-2164/spk_rig/stage_more.py) has title.cfg
# idle_pause = on and a LIFE mode (30 s) that a playfield switch starts.
#   1. boot, a game, the row On (its default): the switch starts LIFE, 45 s with no switch: the log says what was
#      paused and LIFE is still running; a switch every 2 s for 40 s: the timers resume, LIFE runs out.
#   2. a fresh boot (attract at once: the Dutch Pinball rig has no ball physics to drain a game, and BoF's ball
#      saver serves a drained ball back), PAD's settings page (both flippers 5 s): RIGHT sets the row Off, both
#      flippers save and close.
#   3. a game in the same boot, the row Off: the same 45 s pause nothing, and LIFE runs out inside them.
# BoF needs BOF_KEYS (the app's title_keys()); pass it in the environment, never on the command line.
set -u
KIND=$1
W=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2164
A=/mnt/c/Users/david/Documents/development/pad-triage/work/artifacts/PAD-2164/spk_rig
L=$W/tools/spike2_emu/riglock.sh
WHO=PAD-2164
case $KIND in
    ap)  T=$W/tools/ap_emu; TK=houdini; SW=leftInlane
         UPD=/mnt/d/Pinball/images/AP/houdini-gamecode_21.10.25.pkg ;;
    dp)  T=$W/tools/dp_emu; TK=tbl; SW=leftInlane
         IMG=/mnt/d/Pinball/TBL/justin_img/TBL_justin_113_v10.img
         UPD="/mnt/d/Pinball/images/Dutch Pinball/TBL-v1.15.zip" ;;
    bof) T=$W/tools/bof_emu; TK=labyrinth; SW=inlane_left
         UPD=/mnt/d/Pinball/images/BoF/lab.fun
         PORT=$W/tools/bof_emu/modes/ports/labyrinth-2026.01.30.json ;;
    *) echo "usage: proof_pad2164_more.sh ap|dp|bof"; exit 2 ;;
esac
NAME=${KIND}_$TK
PROOF=$A/${NAME}_proof.txt
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$PROOF"; }

S=
for k in $(seq 1 120); do
    S=$(bash "$L" take --any "$WHO" "idle pause $NAME" 2>/dev/null | sed -n 's/^slot=//p')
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
( while sleep 60; do bash "$L" use "$S" "$WHO" "idle pause $NAME" >/dev/null 2>&1 || true; done ) &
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
say "=== PAD-2164 inactivity pauses timers, $KIND $TK, slot $S, $UPD (hidden, muted)"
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
PAT='idle_pause|LIFE|settings page|inactivity'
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
    say "watch.sh rc=$?"
    local ok=0 i
    for i in $(seq 1 100); do
        grep -q -a -E 'PadRuntime added|PadModes joined|joined the game' "$LOG" 2>/dev/null && { ok=1; break; }
        sleep 3
    done
    [ $ok = 1 ] || { say "the runtime never joined: $(tail -3 "$A/${NAME}_boot$BOOTS.out")"; exit 3; }
    say "runtime joined"; sleep 15
    show "$PAT"
}
GAME=0
game() {
    GAME=$((GAME+1)); local n0 s0 k; n0=$(lines)
    say "=== game $GAME ($1)"
    s0=$(starts)
    for k in $(seq 1 20); do
        sw coin; sleep 1.5; sw start; sleep 8
        [ "$(starts)" -gt "$s0" ] && break
    done
    [ "$(starts)" -gt "$s0" ] || say "no ball start seen after 20 Start presses"
    sw plunge; sleep 3; sw "$SW"; sleep 1
    say "plunged, switch $SW (LIFE starts), now 45 s with no switch"
    sleep 45
    say "45 s with no switch:"; show "$PAT" "$n0"; n0=$(lines)
    say "a switch every 2 s for 40 s"
    for k in $(seq 1 20); do sw "$SW"; sleep 2; done
    sleep 25
    say "40 s of play, then 25 s:"; show "$PAT" "$n0"
}
page_off() {
    local n0 k opened=0; n0=$(lines)
    say "=== settings page: hold both flipper buttons 7 s in attract, RIGHT x1 (the first row), both to close"
    for k in 1 2 3 4; do
        flip l on; flip r on; sleep 7; flip l off; flip r off; sleep 2
        tail -n +"$n0" "$LOG" | grep -a -q "settings page: OPEN" && { opened=1; break; }
        say "page not open yet (try $k), waiting 20 s"; sleep 20
    done
    [ $opened = 1 ] || { say "FAIL: the settings page never opened"; show "settings page" "$n0"; return 1; }
    tap r; sleep 1
    flip l on; flip r on; sleep 0.6; flip l off; flip r off
    sleep 4
    show "settings page|inactivity|idle" "$n0"
}

find "$STORE" \( -name pad_settings.cfg -o -name pad_saved.progress \) -print -delete 2>/dev/null \
    | sed 's/^/removed old /' | tee -a "$PROOF"
say "##### step 1: power on, nothing saved (the row On by default)"
boot; dump "boot 1"
say "##### step 2: a game, the row On"
game "row On"
say "##### step 3: a fresh boot, the row set Off on PAD's page"
boot; page_off; dump "after the page closed"
say "##### step 4: a game, the row Off"
game "row Off"
say "=== done"
