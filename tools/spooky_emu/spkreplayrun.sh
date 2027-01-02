#!/bin/bash
# spkreplayrun.sh - play a game from a Spooky machine back on a rig of its own (PAD-1806).
#
#   wsl -d PAD-Runtime -u root bash spkreplayrun.sh <recording> [--slot N] [--after S] [--out DIR] [--who LABEL]
#                                                   [--show | --clip FROM:TO] [-- <spkreplay.py options>]
#
#   <recording>   a folder core/machine_replay.py made from a machine's pad_logs (the USB stick PAD's modes copy
#                 each game to): run.json, switches.log, nvram/game/... (the machine's settings), pad/ (the modes)
#   --slot N      the rig to replay on (default: any free one; never rig 0, whose settings are the player's own)
#   --after S     how long the game goes on after the last change before it is stopped (default 10 s)
#   --out DIR     where the replay's trace, mode log and a shot of the screen go (default /var/tmp/spkreplay-<name>)
#   --who LABEL   the rig's name for the run (default PAD-replay); PAD_LABEL wins
#   --show        a window to watch (still muted)
#   --clip F:T    keep the screen, the sound and the lights of that stretch (the record's ms) in --out for a video,
#                 and end the replay after it (../spike2_emu/clipcap.py, PAD-2469)
#
# WHAT IT DOES. Takes a free rig, puts the machine's settings in place of the rig's own for the title (the rest of
# the slot's settings folder is started over), boots the same update with the same modes - hidden unless --show,
# always muted - and once PAD's runtime has joined the game in attract, hands the record to spkreplay.py: the board
# makes no switch of its own (trough, shooter lane, flipper strokes) and every change goes in at its time. The
# replay's own trace (PAD's recorder runs in it too) and mode log land in --out for the divergence check.
#
# Rick and Morty and Alice Cooper (the P-ROC rig, proc/): the machine's settings go into the game's own folder
# (run_game.sh's SPK_GAME_SETTINGS), and the record goes to the P-ROC board through sppctl.py's socket.
set -u
T=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ASKED=("$@")
REC=${1:?usage: spkreplayrun.sh <recording> [--slot N] [--after S] [--out DIR]}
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
        *) echo "spkreplayrun: unknown option $1" >&2; exit 2 ;;
    esac
done
[ -f "$REC/run.json" ] || { echo "spkreplayrun: $REC is not a recording (no run.json)" >&2; exit 2; }
[ -f "$REC/switches.log" ] || { echo "spkreplayrun: $REC has no switch log" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "spkreplayrun: run it as root (wsl -u root), like every rig job" >&2; exit 2; }
[ "$WANT" = 0 ] && { echo "spkreplayrun: not on rig 0 - its settings are the player's own, and a replay replaces them" >&2; exit 2; }
j() { python3 -c 'import json,sys; d=json.load(open(sys.argv[1]))
for k in sys.argv[2].split("."): d=d.get(k, "") if isinstance(d, dict) else ""
print(d)' "$REC/run.json" "$1"; }
UPD=$(j update); TITLE=$(j game)
[ -f "$UPD" ] || { echo "spkreplayrun: the update $UPD is not here" >&2; exit 2; }
NAME=$(basename "$REC")
OUT=${OUT:-/var/tmp/spkreplay-$NAME}
mkdir -p "$OUT"
rm -f "$OUT/pad_input_trace" "$OUT/mode.log" "$OUT/end.png" "$OUT/replay.txt" "$OUT/replay_steps.txt"
T0=$(date +%s%3N); ts() { echo "[replay $(( $(date +%s%3N) - T0 )) ms] $*" | tee -a "$OUT/replay_steps.txt"; }

L=$T/../spike2_emu/riglock.sh
if [ -n "$WANT" ]; then out=$(bash "$L" take --slot "$WANT" "$WHO" "replay $NAME" 2>&1)
else out=$(bash "$L" take --any "$WHO" "replay $NAME" 2>&1); fi
SLOT=$(printf '%s\n' "$out" | grep -o 'slot=[0-9]*' | head -1 | cut -d= -f2)
if [ -z "$SLOT" ] || [ "$SLOT" = 0 ]; then echo "$out"; echo "spkreplayrun: no rig of its own (slot '$SLOT')" >&2; exit 1; fi
export PAD_SLOT=$SLOT PAD_LABEL=$WHO PAD_AUDIO=0
export PAD_REPLAY_CLOCK=${PAD_REPLAY_CLOCK:-1}        # the game on the replay's clock: speed, pause, jump (../replay/clock.sh)
if [ -n "$SHOW" ]; then export PAD_HIDDEN=0 PAD_VISIBLE=1; else export PAD_HIDDEN=1 PAD_VISIBLE=0; fi
[ -d "$REC/pad" ] && export SPK_PAD_OVERLAY=$REC/pad
. "$T/spkpath.sh"
PROC=""
case "$TITLE" in rm|ac) PROC=1 ;; esac
PRIG=$(. "$T/proc/sppath.sh"; echo "$SPP_RIG")
PROOT=$(. "$T/proc/sppath.sh"; echo "$SPP_ROOT")
W="" CLIPPER="" RELAY="" SPOOL=/var/tmp/padclip-spk$SLOT S2=$T/../spike2_emu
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
    XOPT=(--ctl "$SPOOL/ctl" --state "$SPOOL/state" ${REST[@]+"${REST[@]}"})
    export SPK_CLIP=$SPOOL
fi
finish() {
    [ -n "$CLIPPER" ] && kill "$CLIPPER" 2>/dev/null
    [ -n "$RELAY" ] && kill "$RELAY" 2>/dev/null
    if [ -n "$PROC" ]; then bash "$T/proc/killgame.sh" > /dev/null 2>&1; else bash "$T/killgame.sh" > /dev/null 2>&1; fi
    [ -n "$W" ] && kill "$W" 2>/dev/null
    [ -n "$CLIP" ] && { pkill -f "jjpaudiocap.py --fifo $RIG/" 2>/dev/null; rm -rf "$SPOOL"; }
    bash "$L" release "$SLOT" "$WHO" > /dev/null 2>&1
}
RIG=$SPK_RIG; [ -n "$PROC" ] && RIG=$PRIG
# stopped from outside (the card's Stop, a closed window): the game stops and the rig goes back all the same
trap 'finish; exit 130' INT TERM HUP
ts "rig $SLOT (the title's settings are the machine's for this run)"
if [ -n "$PROC" ]; then
  # the P-ROC rig starts its game folder over at each boot: the settings go in after that (run_game.sh)
  [ -d "$REC/nvram/game" ] && export SPK_GAME_SETTINGS=$REC/nvram/game
  GLOG=$PRIG/game/pad_modes_log_unused
  rm -f "$PRIG"/game/*/pad/padmodes.log "$PRIG/game/logs/pad_input_trace" "$PRIG/game/logs/pad_input_trace.1"
else
# the machine's settings, in place of the slot's own for this title
NV=$SPK_ROOT/nv$SLOT/$TITLE
rm -rf "$NV"
mkdir -p "$NV/game"
[ -d "$REC/nvram/game" ] && cp -r "$REC/nvram/game/." "$NV/game/"
# a Godot game's own settings and audits (user://, e.g. GDToons/user_settings.cfg) live in its home
if [ -d "$REC/nvram/user" ]; then
  mkdir -p "$NV/home/.local/share/godot/app_userdata"
  cp -r "$REC/nvram/user/." "$NV/home/.local/share/godot/app_userdata/"
fi
chown -R "${SPK_USER:-pinball}" "$NV" 2>/dev/null
GLOG=$SPK_RIG/tmp/pad_modes.log
rm -f "$GLOG" "$SPK_RIG/logs/padunity.log" "$SPK_RIG/logs/pad_input_trace" "$SPK_RIG/logs/pad_input_trace.1"
fi
timeout 1800 bash "$T/watch.sh" "$UPD" > "$OUT/watch.out" 2>&1 &
W=$!
ts "booting the update; waiting for attract, where the machine's record starts"
ok=0 GRACE=10       # the start-up may end a moment before the runtime joins: 30 s more for it
for i in $(seq 1 200); do
    if [ -n "$PROC" ]; then
        for f in "$PRIG"/game/*/pad/padmodes.log; do
            grep -q 'PadModes joined the game' "$f" 2>/dev/null && { GLOG=$f; ok=1; }
        done
        [ $ok = 1 ] && break
    else
        # (not on the P-ROC rig: the slot's Unity log there is an older run's)
        grep -q 'PadModes joined the game' "$GLOG" 2>/dev/null && { ok=1; break; }
        grep -q 'PadRuntime added' "$SPK_RIG/logs/padunity.log" 2>/dev/null \
            && { GLOG=$SPK_RIG/logs/padunity.log; ok=1; break; }
    fi
    kill -0 "$W" 2>/dev/null || { GRACE=$((GRACE - 1)); [ $GRACE -gt 0 ] || break; }
    sleep 3
done
if [ $ok != 1 ]; then ts "the game did not start"; tail -20 "$OUT/watch.out"; finish; exit 1; fi
# the record's clock starts with PAD's runtime: the game had been up that long when the machine's game started.
# The replay sets the machine's switches, then waits as long before it feeds (2 s of lead and the coins come
# before the start), 5 to 30 s: Halloween, its scoops filled just before Start, starts a game its modes never hear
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
    NS=()
    [ -n "$PROC" ] && NS=(--netns "$(cat "$PRIG/game.pid")")
    SPK_LAMPS_RIG=$RIG SPK_LAMPS_PROC=$PROC SPP_ROOT=$PROOT python3 -u "$S2/clipcap.py" --out "$SPOOL" \
        --state "$SPOOL/state" --ctl "$SPOOL/ctl" --jump \
        --speed "${PAD_CLIP_SPEED:-4}" --block "$RIG/padspeed" --from "${CLIP%%:*}" --to "${CLIP##*:}" \
        --x11 "$(cat "$RIG/display")" --x11-size "$(cat "$RIG/window")" ${NS[@]+"${NS[@]}"} \
        --pcm "$SPOOL/sound.*.wav" --pcm-fmt "$SPOOL/sound.fmt" --lamps "$T/spkcliplamps" > "$OUT/clip.log" 2>&1 &
    CLIPPER=$!
fi
ts "handing the game the record"
if [ -n "$PROC" ]; then
    # the Warden's requests on the P-ROC board (its own socket has no replay); it ends with the game
    if [ ! -S "$PRIG/ctl.sock" ]; then
        PAD_SLOT=$SLOT SPP_ROOT=$PROOT setsid -f python3 "$T/proc/sppctl.py" --serve "$PRIG/ctl.sock" \
            < /dev/null >> "$OUT/sppctl.log" 2>&1
        for _ in $(seq 1 30); do [ -S "$PRIG/ctl.sock" ] && break; sleep 0.1; done
    fi
    SPK_ROOT=$PROOT python3 -u "$T/spkreplay.py" "$REC/switches.log" --slot "$SLOT" --clock "$PRIG/padspeed" --game-trace "$PRIG/game/logs/pad_input_trace" --settle "$SETTLE" ${XOPT[@]+"${XOPT[@]}"} > "$OUT/replay.txt" 2>&1
else
    python3 -u "$T/spkreplay.py" "$REC/switches.log" --slot "$SLOT" --clock "$SPK_RIG/padspeed" --game-trace "$SPK_RIG/logs/pad_input_trace" --settle "$SETTLE" ${XOPT[@]+"${XOPT[@]}"} > "$OUT/replay.txt" 2>&1
fi
RC=$?
ts "$(tail -1 "$OUT/replay.txt")"
if [ -n "$CLIPPER" ]; then
    # clipcap stops the replay itself once it has the stretch; a replay that failed leaves it nothing to wait for
    [ "$RC" = 0 ] || { sleep 2; kill "$CLIPPER" 2>/dev/null; }
    wait "$CLIPPER"; CRC=$?
    if [ "$CRC" = 0 ]; then RC=0; elif [ "$RC" = 0 ]; then RC=1; fi
    CLIPPER=""
    cat "$OUT/clip.log"
    cp "$SPOOL"/clip* "$OUT/" 2>/dev/null || { echo "spkreplayrun: the video's files could not be copied to $OUT" >&2; [ "$RC" = 0 ] && RC=1; }
    sleep 2.5               # the recorder writes its lines every 2 s
else
    sleep "$AFTER"
fi
if [ -n "$PROC" ]; then
    bash "$T/proc/shot.sh" "$OUT/end.png" > /dev/null 2>&1 && ts "the glass at the end: $OUT/end.png"
    cp "$PRIG/game/logs/pad_input_trace" "$OUT/" 2>/dev/null
    grep -a -i -E 'padmodes|exception|traceback|error' "$PRIG/game/log.txt" 2>/dev/null | tail -20 > "$OUT/player_errors.txt"
else
    bash "$T/shot.sh" "$OUT/end.png" > /dev/null 2>&1 && ts "the glass at the end: $OUT/end.png"
    cp "$SPK_RIG/logs/pad_input_trace" "$OUT/" 2>/dev/null
    grep -a -i -E 'padmodes|exception|SCRIPT ERROR|pad_modes.gd' "$SPK_RIG/player.log" 2>/dev/null | tail -20 > "$OUT/player_errors.txt"
fi
cp "$GLOG" "$OUT/mode.log" 2>/dev/null
finish
# PAD-2709: a PC that fell behind inside the stretch (clipcap.py BEHIND) gets the video the slow way, from the start
if [ "${CRC:-0}" = 7 ] && [ "${PAD_CLIP_SPEED:-4}" != 1 ]; then
    ts "this PC did not keep up; making the video again at normal speed"
    rm -f "$OUT"/clip*
    trap - INT TERM HUP
    PAD_CLIP_SPEED=1 PAD_LABEL=$WHO exec bash "$T/spkreplayrun.sh" "${ASKED[@]}"
fi
ts "done (rig $SLOT given back); everything is in $OUT"
exit $RC
