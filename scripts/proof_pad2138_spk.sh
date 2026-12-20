#!/bin/bash
# PAD-2138 accessibility rig proof on Spooky: proof_pad2138_spk.sh unity [h78|um|bj|scooby|tcm|ed] | godot | proc
# One rig slot, hidden and muted. The overlay's title.cfg turns colour_blind = red_green (CVD=off to leave the hooks out) and spoken_scores = on;
# the slot's pad_settings.cfg is set to spoken_scores = on before the boot. Proves the remapped game colours (the
# runtime's log samples and the board's LEDs), the left flipper held 2 s in attract, and the words at two ball ends.
set -u
KIND=$1
W=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2138
T=$W/tools/spooky_emu
P=$T/proc
A=/mnt/c/Users/david/Documents/development/pad-triage/work/artifacts/PAD-2138/spk_rig
L=$W/tools/spike2_emu/riglock.sh
WHO=PAD-2138
case $KIND in
    unity) TK=${2:-h78}; I=/mnt/d/Pinball/images/Spooky
           case $TK in     # the update, a scoring switch, the prebuilt runtime, the title.cfg game
               h78)    UPD=$I/code_H78.pkg; SW=51; PB=halloween_78; G=halloween_78 ;;
               um)     UPD=$I/code_UM.pkg; SW=37; PB=ultraman; G=ultraman ;;
               bj)     UPD=$I/v2026.09.15.11.beetlejuice; SW=12; PB=beetlejuice; G=beetlejuice ;;
               scooby) UPD=$I/v2025.12.01.09.scooby; SW=14; PB=scooby_doo; G=scooby_doo ;;
               tcm)    UPD=$I/tcm-1_00.pkg; SW=12; PB=texas_chainsaw; G=texas_chainsaw ;;
               ed)     UPD=$I/2026.07.15.ed; SW=51; PB=evil_dead; G=evil_dead ;;
               *) echo "unity titles: h78 um bj scooby tcm ed"; exit 1 ;;
           esac ;;
    godot) UPD=/mnt/d/Pinball/images/Spooky/2025.10.08.looney; SW=22; TK=looney ;;
    proc)  UPD=/mnt/d/Pinball/images/Spooky/rm-gamecode-20220902.pkg; SW=spinner ;;
esac
NAME=$KIND
# a Unity title other than Halloween: its own overlay, the two keys and the words only (no modes)
if [ $KIND = unity ] && [ $TK != h78 ]; then
    NAME=unity_$TK
    rm -rf "$A/$NAME"; mkdir -p "$A/$NAME/pad/modes"
    cp "$W/tools/spooky_emu/modes/unity/prebuilt/$PB/PadModes.dll" "$A/unity/pad/padunity.so" "$A/$NAME/pad/"
    cp -r "$A/unity/pad/modes/speak" "$A/$NAME/pad/modes/"
    printf 'game = %s\ncolour_blind = %s\nspoken_scores = on\n' "$G" "${CVD:-red_green}" > "$A/$NAME/pad/modes/title.cfg"
fi
PAD=$A/$NAME/pad
PROOF=$A/${NAME}_proof.txt
NVSET=$A/${NAME}_nv
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$PROOF"; }

S=
for k in $(seq 1 120); do
    S=$(bash "$L" take --any "$WHO" "Spooky accessibility $KIND" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 15
done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 SPK_PAD_OVERLAY=$PAD
. "$T/spkpath.sh"
. "$P/sppath.sh"
( while sleep 60; do bash "$L" use "$S" "$WHO" "Spooky accessibility $KIND" >/dev/null 2>&1 || true; done ) &
KEEP=$!
WPID=
cleanup() {
    cp "$(log_file)" "$A/${NAME}_run.log" 2>/dev/null
    bash "$T/killgame.sh" >/dev/null 2>&1; bash "$P/killgame.sh" >/dev/null 2>&1
    bash "$T/stop.sh" >/dev/null 2>&1
    [ -n "$WPID" ] && kill "$WPID" 2>/dev/null
    kill $KEEP 2>/dev/null
    bash "$L" release "$S" "$WHO" >/dev/null 2>&1
}
trap cleanup EXIT
: > "$PROOF"
say "=== PAD-2138 accessibility, $KIND, slot $S, update $UPD (hidden, muted)"

log_file() {
    case $KIND in
        unity) echo "$SPK_RIG/logs/padunity.log" ;;
        godot) echo "$SPK_RIG/tmp/pad_modes.log" ;;
        proc)  echo "$SPP_RIG/game/RickAndMorty/pad/padmodes.log" ;;
    esac
}
LG=$(log_file)
acc() { grep -a -E 'colour-blind|spoken scores' "$LG" 2>/dev/null; }
count() { local c; c=$(acc | grep -c "$1"); echo "${c:-0}"; }
wait_for() {     # wait_for <regex> <count before> <seconds>
    local t0; t0=$(date +%s)
    while [ "$(count "$1")" -le "$2" ] && [ $(( $(date +%s) - t0 )) -lt "$3" ]; do sleep 2; done
    [ "$(count "$1")" -gt "$2" ]
}
sw() {
    if [ $KIND = proc ]; then
        case $1 in
            coin) bash "$P/sw.sh" tap coin1 150 ;; start) bash "$P/sw.sh" tap startButton 200 ;;
            plunge) bash "$P/sw.sh" tap launchBall 200 ;; drain) bash "$P/sw.sh" drain ;;
            lhold) bash "$P/sw.sh" sw flipperLwL 1 ;; lfree) bash "$P/sw.sh" sw flipperLwL 0 ;;
            *) bash "$P/sw.sh" tap "$1" 150 ;;
        esac >/dev/null 2>&1
    else
        case $1 in
            coin|start|plunge|drain) (cd "$T" && python3 sw.py "$1") ;;
            lhold) (cd "$T" && python3 sw.py lflip on) ;; lfree) (cd "$T" && python3 sw.py lflip off) ;;
            *) (cd "$T" && python3 sw.py "$1" pulse 200) ;;
        esac >/dev/null 2>&1
    fi
}
starts() { local c; c=$(grep -a -c -E 'ball_start \(|ball_started \(|ball starting \(' "$LG" 2>/dev/null); echo "${c:-0}"; }
# balls out of the trough (shooter lane + in play) on a Unity / Godot board: a game whose start the log doesn't name
out() { [ $KIND = proc ] && { echo 0; return; }
        (cd "$T" && python3 sw.py --state 2>/dev/null) | sed -n 's/^balls: [0-9]* in the trough, \([0-9]*\) in the shooter lane, \([0-9]*\) in play.*/\1 \2/p' |
        awk '{print $1+$2} END {if (NR == 0) print 0}'; }

# the operator's Spoken Scores row at On (the page writes this line)
case $KIND in
    proc) rm -rf "$NVSET"; mkdir -p "$NVSET/RickAndMorty/config"
          echo "spoken_scores = on" > "$NVSET/RickAndMorty/config/pad_settings.cfg"; export SPK_GAME_SETTINGS=$NVSET ;;
    *) F=$(find "$SPK_ROOT/nv$S/$TK" -name pad_settings.cfg 2>/dev/null | head -1)
       # Unity keeps it beside the game's own saves: /game on Halloween and Ultraman, /game/code/config on the rest,
       # the rest in Unity's persistentDataPath (home/.config/unity3d/<company>/<product>, made at the first boot)
       if [ $KIND = unity ]; then
           # the folder is made at the game's first boot on a slot: make the ones it made on any slot here too
           (cd "$SPK_ROOT" && ls -d nv*/"$TK"/home/.config/unity3d/*/* 2>/dev/null) | cut -d/ -f3- | sort -u |
           while IFS= read -r d; do mkdir -p "$SPK_ROOT/nv$S/$TK/$d"; done
           [ -d "$SPK_ROOT/nv$S/$TK/home/.config" ] && chown -R --reference="$SPK_ROOT/nv$S/$TK/home" "$SPK_ROOT/nv$S/$TK/home/.config"
           (cd "$SPK_ROOT/nv$S/$TK" 2>/dev/null && ls -d game game/code/config home/.config/unity3d/*/* 2>/dev/null) |
           while IFS= read -r d; do
               sed -i '/^spoken_scores\|^colour_blind/d' "$SPK_ROOT/nv$S/$TK/$d/pad_settings.cfg" 2>/dev/null
               echo "spoken_scores = on" >> "$SPK_ROOT/nv$S/$TK/$d/pad_settings.cfg"; say "settings file: $SPK_ROOT/nv$S/$TK/$d/pad_settings.cfg"
           done
           F=/dev/null
       fi
       if [ -z "$F" ]; then F=$A/${NAME}_settings_dir_unknown; fi
       sed -i '/^spoken_scores\|^colour_blind/d' "$F" 2>/dev/null; echo "spoken_scores = on" >> "$F"; say "settings file: $F" ;;
esac
rm -f "$SPK_RIG/logs/padunity.log" "$SPK_RIG/tmp/pad_modes.log" "$LG"
say "=== boot"
if [ $KIND = proc ]; then
    timeout 900 bash "$T/watch.sh" "$UPD" > "$A/${NAME}_boot.out" 2>&1; say "watch.sh rc=$?"
else
    timeout 3000 bash "$T/watch.sh" "$UPD" > "$A/${NAME}_boot.out" 2>&1 & WPID=$!
fi
ok=0
for i in $(seq 1 300); do
    grep -q -a -E 'PadRuntime added|PadModes joined the game|settings page ready' "$LG" 2>/dev/null && { ok=1; break; }
    [ $KIND = godot ] && GE=$(grep -a -h -A1 'SCRIPT ERROR' "$SPK_ROOT/nv$S/$TK"/home/.local/share/godot/app_userdata/*/logs/godot.log 2>/dev/null | head -2) \
        && [ -n "$GE" ] && { say "Godot refused the script: $GE"; exit 3; }
    sleep 3
done
[ $ok = 1 ] || { say "the runtime never joined: $(tail -3 "$A/${NAME}_boot.out")"; exit 3; }
say "runtime joined"
sleep 30
acc | sed 's/^/    log: /' | tee -a "$PROOF"
[ $KIND = proc ] && { say "board LEDs now:"; bash "$P/sw.sh" leds 2>/dev/null | head -12 | sed 's/^/    /' | tee -a "$PROOF"; }

say "=== attract: the left flipper button held 3 s"
c0=$(count "words played")
sw lhold; sleep 3; sw lfree
wait_for "words played" "$c0" 40 && say "attract words played" || say "attract: no words played in 40 s"
acc | tail -3 | sed 's/^/    log: /' | tee -a "$PROOF"

say "=== a one-player game"
s0=$(starts)
began() { [ "$(starts)" -gt "$s0" ] || [ "$(out)" -gt 0 ]; }
for k in $(seq 1 24); do
    sw coin; sleep 1.5; sw start; sleep 8
    began && break
    # Scooby-Doo's character select and Evil Dead's movie select wait for Launch
    [ $KIND = proc ] || { sw plunge; sleep 6; began && break; }
done
began && say "ball served: $(out) out of the trough" || say "no ball start seen after 24 Start presses"
for b in 1 2; do
    c0=$(count "the ball ended")
    t0=$(date +%s)
    while [ "$(count "the ball ended")" -le "$c0" ] && [ $(( $(date +%s) - t0 )) -lt 240 ]; do
        if [ $KIND = proc ]; then
            sw plunge; sleep 3; sw "$SW"; sleep 1; sw "$SW"; sleep 1; sw drain; sleep 8
        else
            st=$(cd "$T" && python3 sw.py --state 2>/dev/null | sed -n 's/^balls: \([0-9]*\) in the trough, \([0-9]*\) in the shooter lane, \([0-9]*\) in play/\2 \3/p')
            sh=${st% *}; ip=${st#* }
            if [ "${sh:-0}" -gt 0 ]; then sw plunge; sleep 2; sw "$SW"; sleep 2
            elif [ "${ip:-0}" -gt 0 ]; then sw "$SW"; sleep 1; sw drain; sleep 3
            else sw plunge; sleep 4; fi     # a select screen between balls waits for Launch too
        fi
    done
    w0=$(count "words played")
    wait_for "words played" "$((w0 - 1))" 30 >/dev/null
    say "ball $b: $(acc | grep -E 'the ball ended|said once|words played' | tail -2 | sed 's/.*spoken scores: //' | tr '\n' ' ')"
done
sleep 10
say "=== every accessibility line"
acc | sed 's/^/    log: /' >> "$PROOF"
grep -a -E "Traceback|Error" "$LG" | head -5 | sed 's/^/    err: /' | tee -a "$PROOF"
say "=== done"
