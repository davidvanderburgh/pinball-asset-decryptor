#!/bin/bash
# spkreplayrun.sh - play a game from a Spooky machine back on a rig of its own (PAD-1806).
#
#   wsl -d PAD-Runtime -u root bash spkreplayrun.sh <recording> [--slot N] [--after S] [--out DIR] [--who LABEL]
#                                                   [--show] [-- <spkreplay.py options>]
#
#   <recording>   a folder core/machine_replay.py made from a machine's pad_logs (the USB stick PAD's modes copy
#                 each game to): run.json, switches.log, nvram/game/... (the machine's settings), pad/ (the modes)
#   --slot N      the rig to replay on (default: any free one; never rig 0, whose settings are the player's own)
#   --after S     how long the game goes on after the last change before it is stopped (default 10 s)
#   --out DIR     where the replay's trace, mode log and a shot of the screen go (default /var/tmp/spkreplay-<name>)
#   --who LABEL   the rig's name for the run (default PAD-replay); PAD_LABEL wins
#   --show        a window to watch (still muted)
#
# WHAT IT DOES. Takes a free rig, puts the machine's settings in place of the rig's own for the title (the rest of
# the slot's settings folder is started over), boots the same update with the same modes - hidden unless --show,
# always muted - and once PAD's runtime has joined the game in attract, hands the record to spkreplay.py: the board
# makes no switch of its own (trough, shooter lane, flipper strokes) and every change goes in at its time. The
# replay's own trace (PAD's recorder runs in it too) and mode log land in --out for the divergence check.
set -u
T=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REC=${1:?usage: spkreplayrun.sh <recording> [--slot N] [--after S] [--out DIR]}
shift
REC=${REC%/}
WANT="" AFTER=10 OUT="" WHO=${PAD_LABEL:-PAD-replay} XOPT=() SHOW=""
while [ $# -gt 0 ]; do
    case "$1" in
        --slot) WANT=$2; shift 2 ;;
        --after) AFTER=$2; shift 2 ;;
        --out) OUT=$2; shift 2 ;;
        --who) WHO=$2; shift 2 ;;
        --show) SHOW=1; shift ;;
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
if [ -n "$SHOW" ]; then export PAD_HIDDEN=0 PAD_VISIBLE=1; else export PAD_HIDDEN=1 PAD_VISIBLE=0; fi
[ -d "$REC/pad" ] && export SPK_PAD_OVERLAY=$REC/pad
. "$T/spkpath.sh"
W=""
finish() {
    bash "$T/killgame.sh" > /dev/null 2>&1
    [ -n "$W" ] && kill "$W" 2>/dev/null
    bash "$L" release "$SLOT" "$WHO" > /dev/null 2>&1
}
# stopped from outside (the card's Stop, a closed window): the game stops and the rig goes back all the same
trap 'finish; exit 130' INT TERM HUP
ts "rig $SLOT (the title's settings are the machine's for this run)"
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
timeout 1800 bash "$T/watch.sh" "$UPD" > "$OUT/watch.out" 2>&1 &
W=$!
ts "booting the update; waiting for attract, where the machine's record starts"
ok=0
for i in $(seq 1 200); do
    grep -q 'PadModes joined the game' "$GLOG" 2>/dev/null && { ok=1; break; }
    grep -q 'PadRuntime added' "$SPK_RIG/logs/padunity.log" 2>/dev/null && { ok=1; break; }
    kill -0 "$W" 2>/dev/null || break
    sleep 3
done
if [ $ok != 1 ]; then ts "the game did not start"; tail -20 "$OUT/watch.out"; finish; exit 1; fi
sleep 5
ts "handing the game the record"
python3 -u "$T/spkreplay.py" "$REC/switches.log" --slot "$SLOT" ${XOPT[@]+"${XOPT[@]}"} > "$OUT/replay.txt" 2>&1
RC=$?
ts "$(tail -1 "$OUT/replay.txt")"
sleep "$AFTER"
bash "$T/shot.sh" "$OUT/end.png" > /dev/null 2>&1 && ts "the glass at the end: $OUT/end.png"
cp "$SPK_RIG/logs/pad_input_trace" "$OUT/" 2>/dev/null
cp "$GLOG" "$OUT/mode.log" 2>/dev/null
grep -a -i -E 'padmodes|exception|SCRIPT ERROR|pad_modes.gd' "$SPK_RIG/player.log" 2>/dev/null | tail -20 > "$OUT/player_errors.txt"
finish
ts "done (rig $SLOT given back); everything is in $OUT"
exit $RC
