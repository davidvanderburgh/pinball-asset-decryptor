#!/bin/bash
# replayrun.sh - play a game from a machine back on a rig of its own (PAD-2376): American Pinball, Barrels of Fun,
# Dutch Pinball and Pinball Brothers. (Stern, Jersey Jack and Spooky have runners of their own, older than this one.)
#
#   wsl -d PAD-Runtime -u root bash replayrun.sh <recording> [--slot N] [--after S] [--out DIR] [--who LABEL]
#                                                [--show | --clip FROM:TO] [-- <boardreplay.py options>]
#
#   <recording>   a folder core/machine_replay.py made from a machine's logs: run.json, switches.log, nvram/<settings
#                 folder>/... (the machine's settings), pad/ (the modes)
#   --slot N      the rig to replay on (default: any free one; never rig 0, whose settings are the player's own)
#   --after S     how long the game goes on after the last change before it is stopped (default 10 s)
#   --out DIR     where the replay's trace, mode log and a shot of the screen go (default /var/tmp/padreplay-<name>)
#   --who LABEL   the rig's name for the run (default PAD-replay); PAD_LABEL wins
#   --show        a window to watch (still muted)
#   --clip F:T    keep the screen, the sound and the lights of that stretch (the record's ms) in --out for a video,
#                 and end the replay after it (../spike2_emu/clipcap.py, PAD-2469)
#
# Takes a free rig, boots the same game with the machine's settings and the same modes on the replay's clock
# (clock.sh) - hidden unless --show, always muted - and once PAD's runtime has joined the game, hands the record to
# the rig's feeder (boardreplay.py). The replay's own trace and mode log land in --out for the divergence check.
#
# What differs by maker is in ../<maker>_emu/replayrig.sh, sourced once the rig is ours (PAD_SLOT, REC, OUT, UPD and
# TITLE set). It sets RIG (the rig's folder), GTRACE (the replayed game's trace) and FEED (its feeder script), and has:
#   rr_prepare   before the boot: the settings and the modes named to the rig, an older run's logs removed
#   rr_boot      starts the game; its output goes to $OUT/watch.out
#   rr_ready     true once PAD's runtime has joined the game; sets GLOG (the mode log)
#   rr_alive     true while the game runs
#   rr_shot F    the screen as a PNG          rr_stop   stops the game          rr_errors   the game's own errors
#   rr_clip      for --clip: sets CLIPARGS, how clipcap.py finds the rig's screen, sound and lamps
set -u
H=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ASKED=("$@")
REC=${1:?usage: replayrun.sh <recording> [--slot N] [--after S] [--out DIR]}
shift
REC=${REC%/}
WANT="" AFTER=10 OUT="" WHO=${PAD_LABEL:-PAD-replay} XOPT=() SHOW="" CLIP=""
while [ $# -gt 0 ]; do
    case "$1" in
        --slot) WANT=$2; shift 2 ;;
        --after) AFTER=$2; shift 2 ;;
        --out) OUT=$2; shift 2 ;;
        --who) WHO=$2; shift 2 ;;
        --show) SHOW=1; shift ;;
        --clip) CLIP=$2; shift 2 ;;
        --) shift; XOPT=("$@"); break ;;
        *) echo "replayrun: unknown option $1" >&2; exit 2 ;;
    esac
done
[ -f "$REC/run.json" ] || { echo "replayrun: $REC is not a recording (no run.json)" >&2; exit 2; }
[ -f "$REC/switches.log" ] || { echo "replayrun: $REC has no switch log" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "replayrun: run it as root (wsl -u root), like every rig job" >&2; exit 2; }
[ "$WANT" = 0 ] && { echo "replayrun: not on rig 0 - its settings are the player's own, and a replay replaces them" >&2; exit 2; }
j() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1]))
for k in sys.argv[2].split("."): d=d.get(k, "") if isinstance(d, dict) else ""
print(d)' "$REC/run.json" "$1"; }
UPD=$(j update); TITLE=$(j game); MAKER=$(j maker)
PROFILE=$H/../${MAKER}_emu/replayrig.sh
[ -f "$PROFILE" ] || { echo "replayrun: no rig here replays a game of '$MAKER'" >&2; exit 2; }
[ -e "$UPD" ] || { echo "replayrun: the update $UPD is not here" >&2; exit 2; }
NAME=$(basename "$REC")
OUT=${OUT:-/var/tmp/padreplay-$NAME}
mkdir -p "$OUT"
rm -f "$OUT/pad_input_trace" "$OUT/mode.log" "$OUT/end.png" "$OUT/replay.txt" "$OUT/replay_steps.txt"
T0=$(date +%s%3N); ts() { echo "[replay $(( $(date +%s%3N) - T0 )) ms] $*" | tee -a "$OUT/replay_steps.txt"; }

S2=$H/../spike2_emu L=$H/../spike2_emu/riglock.sh
if [ -n "$WANT" ]; then out=$(bash "$L" take --slot "$WANT" "$WHO" "replay $NAME" 2>&1)
else out=$(bash "$L" take --any "$WHO" "replay $NAME" 2>&1); fi
SLOT=$(printf '%s\n' "$out" | grep -o 'slot=[0-9]*' | head -1 | cut -d= -f2)
if [ -z "$SLOT" ] || [ "$SLOT" = 0 ]; then echo "$out"; echo "replayrun: no rig of its own (slot '$SLOT')" >&2; exit 1; fi
export PAD_SLOT=$SLOT PAD_LABEL=$WHO PAD_AUDIO=0 PAD_REPLAY_CLOCK=${PAD_REPLAY_CLOCK:-1}
if [ -n "$SHOW" ]; then export PAD_HIDDEN=0 PAD_VISIBLE=1; else export PAD_HIDDEN=1 PAD_VISIBLE=0; fi
RIG="" GTRACE="" FEED="" GLOG="" CLIPARGS=() W="" CLIPPER="" RELAY="" SPOOL=/var/tmp/padclip-$MAKER$SLOT
if [ -n "$CLIP" ]; then
    # the clip's own state and orders, a disk of this distro away from the app's (cliprelay.sh carries them)
    APPCTL="" APPSTATE="" REST=()
    set -- ${XOPT[@]+"${XOPT[@]}"}
    while [ $# -gt 0 ]; do
        case "$1" in
            --ctl) APPCTL=$2; shift 2 ;;
            --state) APPSTATE=$2; shift 2 ;;
            *) REST+=("$1"); shift ;;
        esac
    done
    rm -rf "$SPOOL"; mkdir -p "$SPOOL"; : > "$SPOOL/ctl"
    rm -f "$OUT"/clip*
    export PAD_CLIP=$SPOOL              # run_game.sh keeps the game's sound there
    XOPT=(--ctl "$SPOOL/ctl" --state "$SPOOL/state" ${REST[@]+"${REST[@]}"})
fi
rr_stop() { :; }; rr_errors() { :; }; rr_clip() { :; }
# for rr_clip: the screen (WxH at X,Y of the display) and where the lights are ('' = not known)
clip_args() {
    CLIPARGS=(--x11 "$(cat "$RIG/display")+$2" --x11-size "$1"
        --pcm "$SPOOL/sound.*.wav" --pcm-fmt "$SPOOL/sound.fmt")
    [ -z "$3" ] || { export RR_LAMPS=$3; CLIPARGS+=(--lamps "$H/boardlamps"); }
}
# "WxH X,Y": the part of a hidden display of this size that the game draws on, from 4 s of it
drawn_box() {
    ffmpeg -hide_banner -f x11grab -framerate 5 -video_size "$1" -i "$(cat "$RIG/display")+0,0" -t 4 \
        -vf cropdetect=limit=0:round=2:reset=0 -f null - 2>&1 | grep -o 'crop=[0-9:]*' | tail -1 \
        | awk -F'[=:]' '{print $2 "x" $3, $4 "," $5}'
}
. "$PROFILE"
finish() {
    [ -n "$CLIPPER" ] && kill "$CLIPPER" 2>/dev/null
    [ -n "$RELAY" ] && kill "$RELAY" 2>/dev/null
    rr_stop > /dev/null 2>&1
    [ -n "$W" ] && kill "$W" 2>/dev/null
    [ -n "$CLIP" ] && { pkill -f "jjpaudiocap.py --fifo $RIG/" 2>/dev/null; rm -rf "$SPOOL"; }
    bash "$L" release "$SLOT" "$WHO" > /dev/null 2>&1
}
# stopped from outside (the card's Stop, a closed window): the game stops and the rig goes back all the same
trap 'finish; exit 130' INT TERM HUP
ts "rig $SLOT (the title's settings are the machine's for this run)"
rr_prepare || { ts "the rig could not be made ready"; finish; exit 1; }
rr_boot > "$OUT/watch.out" 2>&1 &
W=$!
ts "booting the update; waiting for attract, where the machine's record starts"
ok=0
for i in $(seq 1 200); do
    rr_ready && { ok=1; break; }
    kill -0 "$W" 2>/dev/null || rr_alive || break
    sleep 3
done
if [ $ok != 1 ]; then ts "the game did not start"; tail -20 "$OUT/watch.out"; finish; exit 1; fi
# the record's clock starts with PAD's runtime: the game had been up that long when the machine's game started.
# The replay sets the machine's switches, then waits as long before it feeds (2 s of lead and the coins come
# before the start), 5 to 30 s
START_MS=$(sed -n 's/^\[trace\] \([0-9]*\) ms game [0-9]* start .*/\1/p' "$REC/switches.log" | head -1)
SETTLE=$(( ${START_MS:-0} / 1000 - 6 ))
[ $SETTLE -lt 5 ] && SETTLE=5
[ $SETTLE -gt 30 ] && SETTLE=30
if [ -n "$CLIP" ]; then
    if [ -n "$APPCTL" ] && [ -n "$APPSTATE" ]; then
        : >> "$APPCTL"
        bash "$S2/cliprelay.sh" $$ "$APPCTL" "$SPOOL/ctl" "$SPOOL/state" "$APPSTATE" &
        RELAY=$!
    fi
    rr_clip
    python3 -u "$S2/clipcap.py" --out "$SPOOL" --state "$SPOOL/state" --ctl "$SPOOL/ctl" --jump \
        --speed "${PAD_CLIP_SPEED:-4}" --block "$RIG/padspeed" \
        --from "${CLIP%%:*}" --to "${CLIP##*:}" ${CLIPARGS[@]+"${CLIPARGS[@]}"} > "$OUT/clip.log" 2>&1 &
    CLIPPER=$!
fi
ts "handing the game the record"
python3 -u "$FEED" "$REC/switches.log" --slot "$SLOT" --clock "$RIG/padspeed" --game-trace "$GTRACE" \
    --settle "$SETTLE" ${XOPT[@]+"${XOPT[@]}"} > "$OUT/replay.txt" 2>&1
RC=$?
ts "$(tail -1 "$OUT/replay.txt")"
if [ -n "$CLIPPER" ]; then
    # clipcap stops the replay itself once it has the stretch; a replay that failed leaves it nothing to wait for
    [ "$RC" = 0 ] || { sleep 2; kill "$CLIPPER" 2>/dev/null; }
    wait "$CLIPPER"; CRC=$?
    if [ "$CRC" = 0 ]; then RC=0; elif [ "$RC" = 0 ]; then RC=1; fi
    CLIPPER=""
    cat "$OUT/clip.log"
    cp "$SPOOL"/clip* "$OUT/" 2>/dev/null || { echo "replayrun: the video's files could not be copied to $OUT" >&2; [ "$RC" = 0 ] && RC=1; }
    sleep 2.5               # the recorder writes its lines every 2 s
else
    sleep "$AFTER"
fi
rr_shot "$OUT/end.png" > /dev/null 2>&1 && ts "the glass at the end: $OUT/end.png"
cp "$GTRACE" "$OUT/pad_input_trace" 2>/dev/null
rr_errors 2>/dev/null | tail -20 > "$OUT/player_errors.txt"
cp "$GLOG" "$OUT/mode.log" 2>/dev/null
finish
# PAD-2709: a PC that fell behind inside the stretch (clipcap.py BEHIND) gets the video the slow way, from the start
if [ "${CRC:-0}" = 7 ] && [ "${PAD_CLIP_SPEED:-4}" != 1 ]; then
    ts "this PC did not keep up; making the video again at normal speed"
    rm -f "$OUT"/clip*
    trap - INT TERM HUP
    PAD_CLIP_SPEED=1 PAD_LABEL=$WHO exec bash "$H/replayrun.sh" "${ASKED[@]}"
fi
ts "done (rig $SLOT given back); everything is in $OUT"
exit $RC
