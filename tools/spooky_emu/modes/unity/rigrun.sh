#!/bin/bash
# rigrun.sh <update> <out dir> [--pad <folder>] [--port] [--switches "<n> <n> ..."] [--hold <s>]
#
# Scooby-Doo (any Spooky Unity title) or Looney Tunes (Godot, PAD-1419) on a Spooky rig of its
# own, hidden and muted, with PAD's mode runtime (PAD-1417): boots <update>, waits for the
# runtime (padunity.log "PadRuntime added", or pad_modes.log "PadModes joined") to join the game's
# modes, coins up, starts a game, plunges, pulses each switch (by number, sw.py) 2.5 s apart,
# waits --hold seconds (default 6), takes a picture of the screen and stops the game.
#
#   --pad <folder>  the runtime and modes as the Modes tab's Try it hands them over
#                   (padunity.so, PadModes.dll, modes/; Godot: pad_modes.gd, modes/) -
#                   SPK_PAD_OVERLAY; without it the update itself must load the runtime (a
#                   PAD-written update: its launch line, or its override.cfg)
#   --port          have the runtime write the title's port report (padmodes_port.json)
#   --no-runtime    a stock update (no runtime to wait for): go on once the game is in attract
#   --switches      switch numbers to pulse, 2.5 s apart; "drain" drains the ball (sw.py drain),
#                   "plunge" launches the next one, "wait" is a 2.5 s rest
#                   "ready:<n>" waits for a ball in the shooter lane, launches it and pulses <n>;
#                   "endball:<n>" launches, pulses <n> (a valid playfield) and drains until the next ball starts (PAD-2042)
#                   "hold:<n>:<s>" holds switch <n> down <s> seconds (a scoop the game waits on)
#                   "until:<h>:<n,n..>" pulses the n's and holds <h> until the runtime logs a new "PLACE says"
#   --shots "<n>:<when> ..."  take a picture <when> s after switch <n> was pulsed (once)
#
# Out: padunity.log or pad_modes.log, padmodes_port.json (--port), shot.png, shot_<n>.png, run.out, the game
# as recorded (pad_input_trace, pad_game_settings/).  As root in
# the rig's distro (PAD-Runtime).  Takes a rig with riglock.sh (any free slot) and lets it go.
set -u
T=$(cd "$(dirname "$0")/../.." && pwd)
UPD=${1:?usage: rigrun.sh <update> <out dir> [...]}; OUT=${2:?out dir}; shift 2
PAD=""; PORT=0; SWS=""; HOLD=6; SHOTS=""; NORT=0
while [ $# -gt 0 ]; do
    case "$1" in
        --pad) PAD=$2; shift ;;
        --port) PORT=1 ;;
        --no-runtime) NORT=1 ;;
        --switches) SWS=$2; shift ;;
        --hold) HOLD=$2; shift ;;
        --shots) SHOTS=$2; shift ;;
        *) echo "rigrun.sh: unknown option $1" >&2; exit 2 ;;
    esac
    shift
done
mkdir -p "$OUT"
L=$T/../spike2_emu/riglock.sh
WHO=${PAD_LABEL:-PAD-1417}
S=
for k in $(seq 1 240); do      # up to an hour: a library sweep holds every rig for a while
    S=$(bash "$L" take --any "$WHO" "Spooky modes" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 15
done
[ -n "$S" ] || { echo "rigrun: no free rig"; exit 1; }
echo "rigrun: slot $S"
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
[ -n "$PAD" ] && export SPK_PAD_OVERLAY=$PAD
[ "$PORT" = 1 ] && export SPK_PADMODES_PORT=1
. "$T/spkpath.sh"
rm -f "$OUT"/padunity.log "$OUT"/pad_modes.log "$OUT"/padmodes_port.json "$OUT"/shot*.png
# the last run on this slot left its log: a wait on it would end at once
rm -f "$SPK_RIG/logs/padunity.log" "$SPK_RIG/tmp/pad_modes.log"
timeout 900 bash "$T/watch.sh" "$UPD" > "$OUT/run.out" 2>&1 &
W=$!
LOG=$SPK_RIG/logs/padunity.log
GLOG=$SPK_RIG/tmp/pad_modes.log       # the Godot runtime's (/game/tmp/pad_modes.log)
ok=0
for i in $(seq 1 200); do
    grep -q 'PadRuntime added' "$LOG" 2>/dev/null && { ok=1; break; }
    grep -q 'PadModes joined the game' "$GLOG" 2>/dev/null && { ok=1; break; }
    [ $NORT = 1 ] && grep -q '^attract=1' "$OUT/run.out" 2>/dev/null && { ok=1; break; }
    kill -0 $W 2>/dev/null || [ -f "$LOG" ] || [ -f "$GLOG" ] || { [ $i -gt 40 ] && break; }
    sleep 3
done
if [ $ok = 1 ]; then
    echo "rigrun: the runtime joined the game's modes"
    sleep 15
    cd "$T"
    python3 sw.py coin; sleep 2; python3 sw.py start; sleep 10
    python3 sw.py plunge; sleep 6
    for n in $SWS; do
        case "$n" in
            drain|plunge) python3 sw.py "$n" ;;
            ready:*|endball:*)       # PAD-2042: by the ball model, not the clock
                k=${n#*:}; t0=$(date +%s); lim=90; idle=0; [ "${n%%:*}" = endball ] && lim=240
                c0=$(grep -a -c -E 'ball_start \(|ball_started \(' "$LOG" "$GLOG" 2>/dev/null | awk -F: '{s+=$NF} END {print s+0}')
                while [ $(( $(date +%s) - t0 )) -lt $lim ]; do
                    b=$(python3 sw.py --state 2>/dev/null | sed -n 's/^balls: \([0-9]*\) in the trough, \([0-9]*\) in the shooter lane, \([0-9]*\) in play/\2 \3/p')
                    sh=${b% *}; ip=${b#* }
                    if [ "${n%%:*}" = ready ]; then
                        [ "${sh:-0}" -gt 0 ] && { python3 sw.py plunge; sleep 2; python3 sw.py "$k" pulse 200; break; }
                    else
                        c=$(grep -a -c -E 'ball_start \(|ball_started \(' "$LOG" "$GLOG" 2>/dev/null | awk -F: '{s+=$NF} END {print s+0}')
                        [ "$c" -gt "$c0" ] && { echo "rigrun: $n: the next ball started"; break; }
                        if [ "${sh:-0}" -gt 0 ]; then python3 sw.py plunge; sleep 2; python3 sw.py "$k" pulse 200
                        elif [ "${ip:-0}" -eq 0 ]; then idle=$((idle+1)); [ $idle -ge 10 ] && { echo "rigrun: $n: no ball out (game over?)"; break; }
                        elif [ "${ip:-0}" -gt 0 ]; then idle=0; python3 sw.py "$k" pulse 200; sleep 1; python3 sw.py drain; sleep 3; continue; fi
                    fi
                    sleep 2
                done
                [ $idle -lt 10 ] && [ $(( $(date +%s) - t0 )) -ge $lim ] && echo "rigrun: $n: nothing in $lim s (balls: ${b:-no state})" ;;
            until:*)                 # PAD-2042: until:<hold n>:<n,n,...> - pulse the n's and hold <hold n> 3 s, again
                k=${n#*:}; hn=${k%%:*}; c0=$(grep -a -c 'PLACE says' "$LOG" 2>/dev/null)   # until the next claimed start
                for try in 1 2 3 4 5 6; do
                    for p in $(echo "${k#*:}" | tr , ' '); do python3 sw.py "$p" pulse 200; sleep 0.5; done
                    python3 sw.py "$hn" on; sleep 3; python3 sw.py "$hn" off; sleep 8
                    [ "$(grep -a -c 'PLACE says' "$LOG" 2>/dev/null)" -gt "${c0:-0}" ] && { echo "rigrun: $n: a claimed start (try $try)"; break; }
                done ;;
            hold:*) k=${n#*:}; python3 sw.py "${k%%:*}" on; sleep "${k#*:}"; python3 sw.py "${k%%:*}" off ;;
            wait) ;;
            wait:*) sleep "${n#*:}"; continue ;;
            rec:*)                   # PAD-2369: rec:<s> - record the screen that long beside the next switches
                ffmpeg -loglevel error -y -f x11grab -draw_mouse 0 -framerate 20 -video_size 1920x1080 -t "${n#*:}" \
                    -i "$(cat "$SPK_RIG/display")+0,0" -vf scale=960:-2 -c:v libx264 -preset ultrafast -flush_packets 1 "$OUT/rec.mkv" &
                continue ;;
            *) python3 sw.py "$n" pulse 200 ;;
        esac
        for sh in $SHOTS; do
            [ "${sh%%:*}" = "$n" ] || continue
            sleep "${sh#*:}"; bash "$T/shot.sh" "$OUT/shot_$n.png" >/dev/null 2>&1
            SHOTS=$(echo " $SHOTS " | sed "s| $sh | |")
        done
        sleep 2.5
    done
    sleep "$HOLD"
    bash "$T/shot.sh" "$OUT/shot.png" >/dev/null 2>&1
else
    echo "rigrun: the runtime never joined (see run.out, padunity.log / pad_modes.log)"
fi
cp "$LOG" "$OUT/padunity.log" 2>/dev/null
cp "$GLOG" "$OUT/pad_modes.log" 2>/dev/null
cp "$SPK_RIG/logs/padmodes_port.json" "$OUT/" 2>/dev/null
cp "$SPK_RIG/logs/pad_input_trace" "$OUT/" 2>/dev/null        # the game as the runtime recorded it, and the settings
rm -rf "$OUT/pad_game_settings"                                  # it began with: a recording for spkreplayrun.sh
cp -r "$SPK_RIG/logs/pad_game_settings" "$OUT/" 2>/dev/null
grep -a -i -E 'padmodes|exception|SCRIPT ERROR|pad_modes.gd' "$SPK_RIG/player.log" 2>/dev/null | tail -20 > "$OUT/player_errors.txt"
bash "$T/killgame.sh" >/dev/null 2>&1
kill $W 2>/dev/null
bash "$L" release "$S" "$WHO" >/dev/null 2>&1
echo "rigrun: done (slot $S)"
[ $ok = 1 ]
