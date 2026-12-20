#!/bin/bash
# PAD-2164 Inactivity Pauses Timers rig proof: proof_pad2164_spk.sh unity|godot|proc [<update> <nv key> <switch>]
# One rig slot for the run, one boot, hidden and muted. title.cfg: idle_pause = on, and a LIFE mode (30 s) that a
# playfield switch starts (artifacts/PAD-2164/spk_rig/stage.py).
#   1. a game, the row On (its default): plunge, the switch (LIFE's clock starts), 45 s with no switch: the log says
#      what was paused and LIFE is still running; a switch every 2 s for 40 s: the timers resume, LIFE runs out.
#   2. PAD's settings page (both flippers 5 s in attract): RIGHT sets the row Off, both flippers save and close.
#   3. a game, the row Off: the same 45 s pause nothing, and LIFE runs out inside them.
set -u
KIND=$1
W=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2164
T=$W/tools/spooky_emu
P=$T/proc
A=/mnt/c/Users/david/Documents/development/pad-triage/work/artifacts/PAD-2164/spk_rig
L=$W/tools/spike2_emu/riglock.sh
WHO=PAD-2164
case $KIND in
    unity) UPD=/mnt/d/Pinball/images/Spooky/code_H78.pkg; SW=51; TK=h78 ;;
    godot) UPD=/mnt/d/Pinball/images/Spooky/2025.10.08.looney; SW=22; TK=looney ;;
    proc)  UPD=/mnt/d/Pinball/images/Spooky/rm-gamecode-20220902.pkg; SW=spinner; TK=rm ;;
esac
[ $# -ge 4 ] && { UPD=$2; TK=$3; SW=$4; }
NAME=${KIND}_$TK
PAD=$A/$KIND/pad
[ -d "$A/$NAME/pad" ] && PAD=$A/$NAME/pad
PROOF=$A/${NAME}_proof.txt
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$PROOF"; }

S=
for k in $(seq 1 120); do
    S=$(bash "$L" take --any "$WHO" "Spooky idle pause $NAME" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 15
done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 SPK_PAD_OVERLAY=$PAD
. "$T/spkpath.sh"
. "$P/sppath.sh"
( while sleep 60; do bash "$L" use "$S" "$WHO" "Spooky idle pause $NAME" >/dev/null 2>&1 || true; done ) &
KEEP=$!
WPID=
cleanup() {
    cp "$(log_file)" "$A/${NAME}_game.log" 2>/dev/null
    bash "$T/killgame.sh" >/dev/null 2>&1; bash "$P/killgame.sh" >/dev/null 2>&1
    bash "$T/stop.sh" >/dev/null 2>&1
    [ -n "$WPID" ] && kill "$WPID" 2>/dev/null
    kill $KEEP 2>/dev/null
    bash "$L" release "$S" "$WHO" >/dev/null 2>&1
}
trap cleanup EXIT
: > "$PROOF"
say "=== PAD-2164 inactivity pauses timers, $KIND, slot $S, update $UPD (hidden, muted)"
say "title.cfg: $(grep -v '^#' "$PAD/modes/title.cfg" | tr '\n' ' ')"

log_file() {
    case $KIND in
        unity) echo "$SPK_RIG/logs/padunity.log" ;;
        godot) echo "$SPK_RIG/tmp/pad_modes.log" ;;
        proc)  echo "$SPP_RIG/game/RickAndMorty/pad/padmodes.log" ;;
    esac
}
store_dir() {
    case $KIND in
        proc) echo "$SPP_RIG/game/RickAndMorty/config" ;;
        *) local f; f=$(find "$SPK_ROOT/nv$S/$TK" -name pad_settings.cfg 2>/dev/null | head -1)
           [ -n "$f" ] && dirname "$f" || dirname "$(find "$SPK_ROOT/nv$S/$TK" -name pad_saved.progress 2>/dev/null | head -1)" ;;
    esac
}
dump() {
    local d; d=$(store_dir)
    say "--- $1: $d/pad_settings.cfg"
    if [ -f "$d/pad_settings.cfg" ]; then sed 's/^/    /' "$d/pad_settings.cfg" | tee -a "$PROOF"
    else say "    (no file)"; fi
}
show() { tail -n +"${2:-1}" "$(log_file)" 2>/dev/null | grep -a -E "$1" | sed 's/^/    log: /' | tee -a "$PROOF"; }
lines() { local c; c=$(wc -l < "$(log_file)" 2>/dev/null); echo "${c:-0}"; }
PAT='idle_pause|LIFE|settings page|inactivity'
boot() {
    local LG; LG=$(log_file)
    rm -f "$SPK_RIG/logs/padunity.log" "$SPK_RIG/tmp/pad_modes.log"
    say "=== boot"
    if [ $KIND = proc ]; then
        unset SPK_GAME_SETTINGS
        timeout 900 bash "$T/watch.sh" "$UPD" > "$A/${NAME}_boot.out" 2>&1
        say "watch.sh rc=$?"
    else
        timeout 3000 bash "$T/watch.sh" "$UPD" > "$A/${NAME}_boot.out" 2>&1 &
        WPID=$!
    fi
    local ok=0
    for i in $(seq 1 300); do
        grep -q -E 'PadRuntime added|PadModes joined the game' "$LG" 2>/dev/null && { ok=1; break; }
        sleep 3
    done
    [ $ok = 1 ] || { say "the runtime never joined: $(tail -3 "$A/${NAME}_boot.out")"; exit 3; }
    say "runtime joined"
    sleep 15
    show "$PAT"
}
starts() { local c; c=$(grep -a -c -E 'ball_start \(|ball_started \(|ball starting \(|new_game_started' "$(log_file)" 2>/dev/null); echo "${c:-0}"; }
says() { local c; c=$(grep -a -c 'says: drains=' "$(log_file)" 2>/dev/null); echo "${c:-0}"; }
sw() {
    if [ $KIND = proc ]; then
        case $1 in
            coin) bash "$P/sw.sh" tap coin1 150 ;; start) bash "$P/sw.sh" tap startButton 200 ;;
            plunge) bash "$P/sw.sh" tap launchBall 200 ;; drain) bash "$P/sw.sh" drain ;;
            *) bash "$P/sw.sh" tap "$1" 150 ;;
        esac >/dev/null 2>&1
    else
        case $1 in coin|start|plunge|drain) (cd "$T" && python3 sw.py "$1") ;; *) (cd "$T" && python3 sw.py "$1" pulse 200) ;; esac >/dev/null 2>&1
    fi
}
flip() {
    if [ $KIND = proc ]; then
        local n; [ "$1" = l ] && n=flipperLwL || n=flipperLwR
        bash "$P/sw.sh" sw $n "$([ "$2" = on ] && echo 1 || echo 0)"
    else
        (cd "$T" && python3 sw.py "${1}flip" "$2")
    fi >/dev/null 2>&1
}
tap() { flip "$1" on; sleep 0.3; flip "$1" off; sleep 1.2; }
in_lane() {
    [ $KIND = proc ] && return 0
    local st; st=$(cd "$T" && python3 sw.py --state 2>/dev/null | sed -n 's/^balls: \([0-9]*\) in the trough, \([0-9]*\) in the shooter lane.*/\2/p')
    [ "${st:-0}" -gt 0 ]
}
in_play() {
    [ $KIND = proc ] && return 1
    local st; st=$(cd "$T" && python3 sw.py --state 2>/dev/null | sed -n 's/^balls: .* \([0-9]*\) in play.*/\1/p')
    [ "${st:-0}" -gt 0 ]
}
serve() {         # Launch until a ball is in play: Scooby and Beetlejuice serve a ball on the first press, launch it on the next
    local k
    if [ $KIND = proc ]; then sw plunge; sleep 3; return; fi
    for k in 1 2 3 4; do in_play && return; sw plunge; sleep 3; done
}
GAME=0
game() {          # game <name>: a 1-player game, the idle on its first ball, then drain to game over
    GAME=$((GAME+1)); local n0 s0 k b c0 t0; n0=$(lines)
    say "=== game $GAME ($1)"
    s0=$(starts)
    for k in $(seq 1 24); do
        sw coin; sleep 1.5; sw start      # one Start, then wait: Scooby-Doo takes seconds to serve, a second Start adds a player
        for j in $(seq 1 20); do [ "$(starts)" -gt "$s0" ] && break; sleep 1; done
        [ "$(starts)" -gt "$s0" ] && break
    done
    [ "$(starts)" -gt "$s0" ] || say "no ball_start seen after 24 Start presses"
    for k in $(seq 1 20); do in_lane && break; sleep 1; done
    serve; sw "$SW"; sleep 1
    say "plunged, switch $SW (LIFE starts), now 45 s with no switch"
    sleep 45
    say "45 s with no switch:"; show "$PAT" "$n0"; n0=$(lines)
    say "a switch every 2 s for 40 s"
    for k in $(seq 1 20); do sw "$SW"; sleep 2; done
    say "40 s of play:"; show "$PAT" "$n0"; n0=$(lines)
    for b in 1 2 3 4 5 6; do
        c0=$(says); t0=$(date +%s)
        while [ "$(says)" -le "$c0" ] && [ $(( $(date +%s) - t0 )) -lt 200 ]; do
            serve
            for k in 1 2 3 4 5 6 7 8; do sw "$SW"; sleep 2; done      # past the ball saver, then drain
            sw drain; sleep 8
        done
        [ "$(says)" -le "$c0" ] && break
        say "ball $b ended"
    done
    sleep 20
    show "$PAT|game over" "$n0"
}
page_off() {
    local n0 k opened=0; n0=$(lines)
    say "=== settings page: hold both flipper buttons 7 s in attract, RIGHT x1 (the first row), both to close"
    for k in 1 2 3 4; do
        flip l on; flip r on; sleep 7; flip l off; flip r off; sleep 2
        tail -n +"$n0" "$(log_file)" | grep -a -q "settings page: OPEN" && { opened=1; break; }
        say "page not open yet (try $k), waiting 20 s for attract"; sleep 20
    done
    [ $opened = 1 ] || { say "FAIL: the settings page never opened"; show "settings page" "$n0"; return 1; }
    tap r; sleep 1
    flip l on; flip r on; sleep 0.6; flip l off; flip r off
    sleep 4
    show "settings page|inactivity|idle" "$n0"
}

case $KIND in
    proc) rm -f "$SPP_RIG/game/RickAndMorty/config/pad_settings.cfg" "$SPP_RIG/game/RickAndMorty/config/pad_saved.progress" 2>/dev/null ;;
    *) find "$SPK_ROOT/nv$S/$TK" \( -name pad_saved.progress -o -name pad_settings.cfg \) -print -delete 2>/dev/null \
           | sed 's/^/removed old /' | tee -a "$PROOF" ;;
esac

say "##### step 1: power on, nothing saved (the row On by default)"
boot; dump "boot"
say "##### step 2: a game, the row On"
game "row On"
say "##### step 3: the row set Off on PAD's page"
page_off; dump "after the page closed"
say "##### step 4: a game, the row Off"
game "row Off"
say "=== done"
