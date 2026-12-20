#!/bin/bash
# PAD-2131 Prolonged Competition rig proof: proof_pad2131_spk.sh unity|godot|proc
# One rig slot held for the whole run (the settings live in the slot's settings folder), 2 boots, 3 games, and
# PAD's settings page driven by the flipper buttons (both held 5 s in attract; left = next row, right = change,
# both = save and close).  title.cfg: handicap = 3, difficulty = easy, coop = on, competition = on (stage.py).
set -u
KIND=$1
W=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2131
T=$W/tools/spooky_emu
P=$T/proc
A=/mnt/c/Users/david/Documents/development/pad-triage/work/artifacts/PAD-2131/spk_rig
L=$W/tools/spike2_emu/riglock.sh
WHO=PAD-2131
case $KIND in
    unity) UPD=/mnt/d/Pinball/images/Spooky/code_H78.pkg; SW=51; TK=h78 ;;
    godot) UPD=/mnt/d/Pinball/images/Spooky/2025.10.08.looney; SW=22; TK=looney ;;
    proc)  UPD=/mnt/d/Pinball/images/Spooky/rm-gamecode-20220902.pkg; SW=spinner ;;
esac
# the page's rows: Player 1-4 Handicap, Custom Mode Difficulty, Co-op Play, Prolonged Competition, Saved Progress
CP_ROW=6
PAD=$A/$KIND/pad
PROOF=$A/${KIND}_proof.txt
NVSET=$A/${KIND}_nv          # P-ROC only: the machine's /game files carried over a power cycle
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$PROOF"; }

S=
for k in $(seq 1 120); do
    S=$(bash "$L" take --any "$WHO" "Spooky prolonged competition $KIND" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 15
done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 SPK_PAD_OVERLAY=$PAD
. "$T/spkpath.sh"
. "$P/sppath.sh"
( while sleep 60; do bash "$L" use "$S" "$WHO" "Spooky prolonged competition $KIND" >/dev/null 2>&1 || true; done ) &
KEEP=$!
WPID=
cleanup() {
    bash "$T/killgame.sh" >/dev/null 2>&1; bash "$P/killgame.sh" >/dev/null 2>&1
    bash "$T/stop.sh" >/dev/null 2>&1
    [ -n "$WPID" ] && kill "$WPID" 2>/dev/null
    kill $KEEP 2>/dev/null
    bash "$L" release "$S" "$WHO" >/dev/null 2>&1
}
trap cleanup EXIT
: > "$PROOF"
say "=== PAD-2131 prolonged competition, $KIND, slot $S, update $UPD (hidden, muted)"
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
        proc) [ "$OFF" = 1 ] && echo "$NVSET/RickAndMorty/config" || echo "$SPP_RIG/game/RickAndMorty/config" ;;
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
# the log lines that say it, from line $2 on
show() { tail -n +"${2:-1}" "$(log_file)" 2>/dev/null | grep -a -E "$1" | sed 's/^/    log: /' | tee -a "$PROOF"; }
lines() { local c; c=$(wc -l < "$(log_file)" 2>/dev/null); echo "${c:-0}"; }
PAT='competition:|co-op: game start|"LIFE": player|settings page|handicap .*title.cfg|saved progress'
BOOT=0
OFF=0
boot() {
    BOOT=$((BOOT+1))
    local LG; LG=$(log_file)
    rm -f "$SPK_RIG/logs/padunity.log" "$SPK_RIG/tmp/pad_modes.log"
    say "=== boot $BOOT"
    OFF=0
    if [ $KIND = proc ]; then
        if [ -d "$NVSET" ]; then export SPK_GAME_SETTINGS=$NVSET; else unset SPK_GAME_SETTINGS; fi
        timeout 900 bash "$T/watch.sh" "$UPD" > "$A/${KIND}_boot$BOOT.out" 2>&1
        say "watch.sh rc=$?"
    else
        timeout 3000 bash "$T/watch.sh" "$UPD" > "$A/${KIND}_boot$BOOT.out" 2>&1 &
        WPID=$!
    fi
    local ok=0
    for i in $(seq 1 300); do
        grep -q -E 'PadRuntime added|PadModes joined the game' "$LG" 2>/dev/null && { ok=1; break; }
        sleep 3
    done
    [ $ok = 1 ] || { say "the runtime never joined: $(tail -3 "$A/${KIND}_boot$BOOT.out")"; exit 3; }
    say "runtime joined"
    sleep 15
    show "$PAT"
}
power_off() {
    say "=== power off (boot $BOOT)"
    cp "$(log_file)" "$A/${KIND}_boot$BOOT.log" 2>/dev/null
    bash "$T/killgame.sh" >/dev/null 2>&1; bash "$P/killgame.sh" >/dev/null 2>&1
    bash "$T/stop.sh" >/dev/null 2>&1
    [ -n "$WPID" ] && kill "$WPID" 2>/dev/null; WPID=
    sleep 3
    if [ $KIND = proc ]; then      # the machine's /game keeps its config/: carry the two files over
        rm -rf "$NVSET"; mkdir -p "$NVSET/RickAndMorty/config"
        local d; d=$(store_dir)
        for f in pad_settings.cfg pad_saved.progress; do [ -f "$d/$f" ] && cp "$d/$f" "$NVSET/RickAndMorty/config/"; done
        OFF=1
    fi
}
starts() { local c; c=$(grep -a -c -E 'ball_start \(|ball_started \(|ball starting \(' "$(log_file)" 2>/dev/null); echo "${c:-0}"; }
says() { local c; c=$(grep -a -c 'says: drains=' "$(log_file)" 2>/dev/null); echo "${c:-0}"; }
ends() { local c; c=$(grep -a -c -E 'ball_end|ball_ended|ball ended' "$(log_file)" 2>/dev/null); echo "${c:-0}"; }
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
# flip l|r on|off: a flipper button held or let go
flip() {
    if [ $KIND = proc ]; then
        local n; [ "$1" = l ] && n=flipperLwL || n=flipperLwR
        bash "$P/sw.sh" sw $n "$([ "$2" = on ] && echo 1 || echo 0)"
    else
        (cd "$T" && python3 sw.py "${1}flip" "$2")
    fi >/dev/null 2>&1
}
tap() { flip "$1" on; sleep 0.3; flip "$1" off; sleep 1.2; }
GAME=0
game() {          # game <players>
    GAME=$((GAME+1)); local np=$1 LG n0; LG=$(log_file); n0=$(lines)
    say "=== game $GAME ($np player(s))"
    # Start only takes once the last game's ending is over: press until a first ball starts
    local s0 k; s0=$(starts)
    for k in $(seq 1 24); do
        sw coin; sleep 1.5; sw start; sleep 8
        [ "$(starts)" -gt "$s0" ] && break
    done
    [ "$(starts)" -gt "$s0" ] || say "no ball_start seen after 24 Start presses"
    for i in $(seq 2 $np); do sw coin; sleep 1.5; sw start; sleep 2; done
    sleep 5
    local per b c0 t0
    per=$(grep -a -o -E 'ball 1 of [0-9]+' "$LG" | tail -1 | sed 's/.* //'); per=${per:-3}
    local balls=$((np*per))
    say "balls per player: $per"
    for b in $(seq 1 $balls); do
        c0=$(says); t0=$(date +%s)
        local idle=0 st sh ip
        while [ "$(says)" -le "$c0" ] && [ $(( $(date +%s) - t0 )) -lt 240 ]; do
            if [ $KIND = proc ]; then
                sw plunge; sleep 3; sw "$SW"; sleep 1; sw "$SW"; sleep 1; sw drain; sleep 6
                [ "$(says)" -gt "$c0" ] && break
                sw drain; sleep 8; continue
            fi
            # by the ball model (as modes/unity/rigrun.sh endball): plunge what is in the lane, drain what is in play
            st=$(cd "$T" && python3 sw.py --state 2>/dev/null | sed -n 's/^balls: \([0-9]*\) in the trough, \([0-9]*\) in the shooter lane, \([0-9]*\) in play/\2 \3/p')
            sh=${st% *}; ip=${st#* }
            if [ "${sh:-0}" -gt 0 ]; then idle=0; sw plunge; sleep 2; sw "$SW"; sleep 2
            elif [ "${ip:-0}" -gt 0 ]; then idle=0; sw "$SW"; sleep 1; sw drain; sleep 3
            else idle=$((idle+1)); [ $idle -ge 15 ] && break; sleep 2; fi
        done
        [ "$(says)" -le "$c0" ] && { say "ball $b: no ball_end in 240 s, taking it as game over"; break; }
        say "ball $b ended"
    done
    sleep 25
    show "$PAT|game over" "$n0"
}
# the operator's page: both flippers 5 s in attract, LEFT to the Prolonged Competition row, RIGHT once, both to close
page_on() {
    local n0 k opened=0; n0=$(lines)
    say "=== settings page: hold both flipper buttons 7 s in attract, LEFT x$CP_ROW, RIGHT x1, both to close"
    for k in 1 2 3 4; do
        flip l on; flip r on; sleep 7; flip l off; flip r off; sleep 2
        tail -n +"$n0" "$(log_file)" | grep -a -q "settings page: OPEN" && { opened=1; break; }
        say "page not open yet (try $k), waiting 20 s for attract"; sleep 20
    done
    [ $opened = 1 ] || { say "FAIL: the settings page never opened"; show "settings page|co-op" "$n0"; return 1; }
    for k in $(seq 1 $CP_ROW); do tap l; done
    tap r
    sleep 1
    flip l on; flip r on; sleep 0.6; flip l off; flip r off
    sleep 4
    show "settings page|competition" "$n0"
}

# a clean start: no settings, no store from an earlier run on this slot
case $KIND in
    proc) rm -rf "$NVSET" ;;
    *) find "$SPK_ROOT/nv$S/$TK" \( -name pad_saved.progress -o -name pad_settings.cfg \) -print -delete 2>/dev/null \
           | sed 's/^/removed old /' | tee -a "$PROOF" ;;
esac

say "##### step 1: power on, nothing saved"
boot; dump "boot 1"
say "##### step 2: a normal 2-player game (row Off)"
game 2
say "##### step 3: Prolonged Competition set On on PAD's page"
page_on; dump "after the page closed"
say "##### step 4: a 2-player competition game"
game 2
say "##### step 5: power cycle"
power_off; dump "powered off"
boot; dump "boot 2"
say "##### step 6: a 1-player game after the power cycle"
game 1
power_off
say "=== done"
