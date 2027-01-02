#!/bin/bash
# s3replay.sh - play a game recorded on a Spike 3 machine back on a Spike 3 rig of its own (PAD-1804).
#
#   wsl -u root -e bash s3replay.sh <recording> [--slot N] [--after S] [--out DIR] [--who LABEL] [--show]
#                                               [--clip FROM:TO] [-- <s3replay.py options>]
#
#   <recording>   a folder machine_replay.py made from a Grab logs zip: run.json, switches.log (the game's input
#                 trace), nvram/nv/<title>/ (the machine's settings), modes/ (the mode runtime and its port)
#   --slot N      the rig slot to replay on (default: the lowest free one, s3slot.sh free)
#   --after S     how long the game goes on after the last recorded change before it is stopped (default 10 s)
#   --out DIR     where the replay's logs go (default /var/tmp/replay-<name>)
#   --clip F:T    keep that stretch (ms of the record) as a video's parts in OUT (PAD-2469): the app draws the video
#   --show        a window to watch (still muted); Guided Setup is then walked for it too
#
# Spike 2's replayrun.sh, for Spike 3. The slot is emptied and given the machine's settings (/data/nv/<title>, the
# overlay's upper layer), and the card boots with the recording's modes - their runtime writes the replay's own
# input trace, which the app compares with the machine's. The bridge's ball model is OFF: every edge the balls
# made on the machine is in the record, and the balls resting in the trough are in its start state, which
# s3replay.py sets as soon as the switch files are there and holds until the game has settled in attract. Then
# it says go and the machine's changes go in at their times (the game's clock runs at the replay's speed: s3speed.so, PAD-2151).
#
# The step lines are replayrun.sh's ("[replay <ms> ms] ..."), so the Emulate tab reads the one as the other.
set -u
S=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ASKED=("$@")
REC=${1:?usage: s3replay.sh <recording> [--slot N] [--after S] [--out DIR] [--show]}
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
        *) echo "s3replay: unknown option $1" >&2; exit 2 ;;
    esac
done
[ -f "$REC/run.json" ] || { echo "s3replay: $REC is not a recording (no run.json)" >&2; exit 2; }
[ -f "$REC/switches.log" ] || { echo "s3replay: $REC has no switch log" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "s3replay: run it as root (wsl -u root), like every rig run" >&2; exit 2; }
NAME=$(basename "$REC")
OUT=${OUT:-/var/tmp/replay-$NAME}
mkdir -p "$OUT"
T0=$(date +%s%3N); ts() { echo "[replay $(( $(date +%s%3N) - T0 )) ms] $*" | tee -a "$OUT/replay_steps.txt"; }

eval "$(python3 - "$REC/run.json" <<'PY'
import json, shlex, sys
i = json.load(open(sys.argv[1]))
m = i.get("machine") or {}
card = (i.get("card") or {}).get("path") or (i.get("env") or {}).get("PAD_CARD") or ""
first, last = m.get("start_ms") or 0, m.get("end_ms") or 0
for k, v in (("CARD", card), ("TITLE", m.get("title") or i.get("game") or ""), ("TEXT", i.get("started_text") or ""),
             ("SECS_REC", max(60, (last - first) // 1000 + 60))):
    print("%s=%s" % (k, shlex.quote(str(v))))
PY
)"
[ -n "$CARD" ] && [ -f "$CARD" ] || { echo "s3replay: the recording's card is not here: '$CARD'" >&2; exit 1; }

SLOT=${WANT:-$(bash "$S/s3slot.sh" free)}
case "$SLOT" in ""|*[!0-9]*) echo "s3replay: no rig of its own (slot '$SLOT')" >&2; ts "no rig of its own"; exit 1 ;; esac
SD=/var/tmp/pad-s3/slot$SLOT
DUMP=$SD/connectivity.up/dump
ts "rig $SLOT ($SD): replaying $NAME - $TITLE $TEXT $CARD"

# the slot as the card's first boot, with the machine's settings in its /data
rm -rf --one-file-system "$SD" "$SD.load"
mkdir -p "$SD/data.up/nv"
# the machine's own tar first: its files' modes (setuid, group read, root's) tell the game each record is whole -
# the folder copy came through Windows without them, and the game takes it for a new machine (its first-boot
# GAME SETUP screen, which no Start press leaves)
if [ -f "$REC/nvram/nv.tar" ] && tar -xpf "$REC/nvram/nv.tar" -C "$SD/data.up" "nv/$TITLE" 2> /dev/null; then
    ts "the machine's settings in place, as the machine wrote them: /data/nv/$TITLE"
elif [ -d "$REC/nvram/nv/$TITLE" ]; then
    cp -r "$REC/nvram/nv/$TITLE" "$SD/data.up/nv/"
    # the modes the machine gives them: records 4040, their checksums 750
    chown -R root:root "$SD/data.up/nv"; chmod -R u=rwx,go=rx "$SD/data.up/nv/$TITLE"
    find "$SD/data.up/nv/$TITLE" -type f ! -name "*.crc32" -exec chmod 4040 {} +
    find "$SD/data.up/nv/$TITLE" -type f -name "*.crc32" -exec chmod 750 {} +
    ts "the machine's settings in place: /data/nv/$TITLE"
else
    ts "the recording has no settings of the machine: the card's own defaults"
fi
# PAD-1824: the machine's random picks and saved progress as the game began (replayplan.py), in the slot's /dump
ts "$(python3 "$S/../spike2_emu/replayplan.py" "$REC" "$DUMP")"
MODES=$SD.modes; rm -rf "$MODES"; mkdir -p "$MODES/files"
# PAD-2469: --clip FROM:TO keeps that stretch (the record's ms) as a video's parts, in OUT (../spike2_emu/clipcap.py):
# at 2x when this PC keeps up (PAD-2803; PAD_CLIP_SPEED), and hidden. Not 4x: each new clip takes the host's decoder
# 60-80 ms of real time to start, and Star Wars cuts from clip to clip so often that its picture ran 1 s late at 4x (0.3 at 2x).
# Its files live on the rig's own disk while it plays:
# the app's are on the Windows drive, where one slow write can hold the feeder up.
SPOOL=/var/tmp/padclip-s3-$SLOT CTL="" STATE="" RELAY="" CLIPPER="" CENV=()
FEEDLOG=$OUT/replay.txt
if [ -n "$CLIP" ]; then
    rm -rf "$SPOOL"; mkdir -p "$SPOOL"
    touch "$OUT/clip.start"
    CENV=(PAD_S3_AUDIO_OUT=1 PAD_S3_LAMPS=1)
    for ((i = 0; i + 1 < ${#XOPT[@]}; i++)); do
        [ "${XOPT[i]}" = --ctl ] && CTL=${XOPT[i + 1]}
        [ "${XOPT[i]}" = --state ] && STATE=${XOPT[i + 1]}
    done
    if [ -n "$CTL$STATE" ]; then
        bash "$S/../spike2_emu/cliprelay.sh" $$ "${CTL:-$SPOOL/ctl.none}" "$SPOOL/ctl" "$SPOOL/state" "${STATE:-$SPOOL/state.none}" &
        RELAY=$!
    fi
    XOPT=(--ctl "$SPOOL/ctl" --state "$SPOOL/state" ${XOPT[@]+"${XOPT[@]}"})
    FEEDLOG=$SPOOL/replay.txt
fi
SO=""
if [ -d "$REC/modes" ]; then
    for f in "$REC/modes"/*; do
        [ -f "$f" ] || continue
        case "$f" in *.so) SO=$MODES/$(basename "$f"); cp "$f" "$SO" ;; *) cp "$f" "$MODES/files/" ;; esac
    done
fi
[ -n "$SO" ] && ts "the run's own modes installed: $(ls "$REC/modes" | tr '\n' ' ')"

GO=$SD.go; HANDS=$SD.hands; rm -f "$GO" "$HANDS"
WIN=(); GUIDE=${PAD_S3_AUTOGUIDE:-1}
[ -n "$SHOW" ] && { WIN=(--window); GUIDE=walk; }
# only a backstop (the run ends when the feeder does): room for the slowest speed (0.25x) and half an hour paused
SECS=$(( SECS_REC * 4 + 1800 + 420 + AFTER ))
( env PAD_LABEL="$WHO" PAD_HIDDEN=$([ -n "$SHOW" ] && echo 0 || echo 1) PAD_S3_BALLS=0 PAD_S3_AUTOGUIDE=$GUIDE \
      ${CENV[@]+"${CENV[@]}"} PAD_S3_KEEP_SLOT=1 ${SO:+PAD_S3_MODE_SO="$SO" PAD_S3_MODE_FILES="$MODES/files"} \
      bash "$S/s3run.sh" "$CARD" --slot "$SLOT" --bus --bridge ${WIN[@]+"${WIN[@]}"} --secs "$SECS" \
      > "$OUT/run.out" 2>&1 ) &
RUN=$!
python3 -u "$S/s3replay.py" "$REC" --slot "$SLOT" --go "$GO" --hands "$HANDS" ${XOPT[@]+"${XOPT[@]}"} > "$FEEDLOG" 2>&1 &
FEED=$!
stop_all() {
    kill "$FEED" 2> /dev/null
    pkill -TERM -f "s3run.sh .*--slot $SLOT " 2> /dev/null
    for i in $(seq 1 60); do kill -0 "$RUN" 2> /dev/null || break; sleep 1; done
    [ -n "$CLIPPER" ] && kill "$CLIPPER" 2> /dev/null
    [ -n "$RELAY" ] && kill "$RELAY" 2> /dev/null
}
stopped() {   # the app's Stop while the game is still on its way to attract
    [ -n "$CLIP" ] && grep -qs "^stop" "$SPOOL/ctl" || return 1
    ts "stopped before the record began"; stop_all; rm -rf "$SPOOL"; exit 5
}
trap 'stop_all; exit 130' TERM INT HUP

ts "the game is booting; waiting for attract, where the machine's record starts"
up=""
for i in $(seq 1 420); do
    grep -aq "ready on\|\[mode\]\|armed" "$DUMP/mode.log" 2> /dev/null && { up=1; break; }
    [ -z "$SO" ] && grep -aq "progress run 100" "$OUT/run.out" 2> /dev/null && { up=1; break; }
    kill -0 "$RUN" 2> /dev/null || break
    stopped
    sleep 1
done
if [ -z "$up" ]; then
    ts "the run did not start"; tail -20 "$OUT/run.out"; stop_all; exit 1
fi
# GUIDED SETUP: the machine's settings do not always carry the mark that it was done, so the card's first boot can
# open it - and the machine's switches fed into that menu would walk it instead of playing. The run's autoguide
# leaves it by Save & Exit (its rows keep the machine's values); wait for attract to settle after it.
sleep "${PAD_S3_REPLAY_SETTLE:-25}"
for i in $(seq 1 60); do
    n=$(grep -ac "Save & Exit" "$SD/autoguide.log" 2> /dev/null)
    [ "${n:-0}" -gt 0 ] && [ "$i" -gt 1 ] && [ "$n" = "${last_n:-}" ] && break
    [ "${n:-0}" = 0 ] && [ "$i" -gt 5 ] && break
    last_n=$n; sleep 2
done
[ "${n:-0}" -gt 0 ] && { ts "left the first boot's Guided Setup by Save & Exit"; sleep 10; }
# GAME SETUP (a newer title's first-boot screen: volume, connect your game) holds the game until Start is held -
# on the machine that was done long before the record. The feeder keeps its hands off the switches meanwhile.
touch "$HANDS"
if python3 "$S/s3press.py" gamesetup "$SLOT" > "$OUT/gamesetup.txt" 2>&1; then
    grep -q "left" "$OUT/gamesetup.txt" && { ts "left the first boot's GAME SETUP screen by a held Start"; sleep 10; }
else
    ts "the first boot's GAME SETUP screen stayed up; the record goes in anyway"
fi
rm -f "$HANDS"; sleep 1
stopped

ts "handing the game the record"
rm -f "$DUMP/pad_input_trace" "$DUMP/pad_input_trace.1"
# PAD-1845: the machine game's random seed (its trace's [rand] line), as replayrun.sh hands it on Spike 2 (PAD-1825).
# The runtime seeds the game's own generator from it when the game starts, so the start film and every other random
# pick come out as the machine's; it removes the file as it reads it.
rm -f "$DUMP/pad_replay_seed"
if [ -f "$REC/replay_seed" ]; then
    cp "$REC/replay_seed" "$DUMP/pad_replay_seed" && ts "the game's random draws: the machine's seed, $(cat "$REC/replay_seed")"
fi
touch "$GO"
if [ -n "$CLIP" ]; then
    # the lamps' tables and switches are this slot's (playfield.py reads them by these names)
    PAD_ROOT="$SD" PAD_TABLES="$SD/tables" PAD_LOGDIR="$SD" PAD_SLOT="$SLOT" \
        python3 -u "$S/../spike2_emu/clipcap.py" --out "$SPOOL" --state "$SPOOL/state" --ctl "$SPOOL/ctl" --jump \
        --speed "${PAD_CLIP_SPEED:-2}" --block "$SD/speed" \
        --from "${CLIP%%:*}" --to "${CLIP##*:}" --ring "$SD" --pcm "$DUMP/pcm.*" --pcm-fmt "$DUMP/pcm.fmt" \
        --stage "$TITLE" &
    CLIPPER=$!
fi
wait "$FEED"; RC=$?
ts "$(tail -1 "$FEEDLOG")"
if [ -n "$CLIPPER" ]; then
    # the stretch can run past the last switch: the game plays on until it is all recorded
    kill -0 "$RUN" 2> /dev/null || { ts "the game went away during the replay"; kill "$CLIPPER" 2> /dev/null; }
    wait "$CLIPPER"; CRC=$?
    [ "$CRC" = 0 ] || RC=1
    CLIPPER=""
else
    sleep "$AFTER"
fi
F=$(ls "$SD/frames"/frame_*.png 2> /dev/null | sort -t_ -k2 -n | tail -2 | head -1)
[ -n "$F" ] && cp "$F" "$OUT/end.png" && ts "the glass at the end: $OUT/end.png"
for f in mode.log pad_input_trace s3replay.state; do cp "$DUMP/$f" "$OUT/" 2> /dev/null; done
cp "$SD/s3replay.state" "$SD/bridge.log" "$OUT/" 2> /dev/null
stop_all
if [ -n "$CLIP" ]; then
    # the flight recorder's files (connectivity.up/dump/pad_history): the score as it changes
    find "$SD/connectivity.up/dump/pad_history" -type f -newer "$OUT/clip.start" -exec cp {} "$OUT/" \; 2> /dev/null
    cp "$SPOOL"/* "$OUT/" && rm -rf "$SPOOL" || { ts "the video's files could not be copied to $OUT"; RC=1; }
fi
rm -rf "$MODES" "$GO"
# PAD-2709: a PC that fell behind inside the stretch (clipcap.py BEHIND) gets the video the slow way, from the start
if [ "${CRC:-0}" = 7 ] && [ "${PAD_CLIP_SPEED:-2}" != 1 ]; then
    ts "this PC did not keep up; making the video again at normal speed"
    rm -f "$OUT"/clip*.* "$OUT"/*.rec "$OUT"/*.part "$OUT"/*.cut
    trap - INT TERM HUP
    PAD_CLIP_SPEED=1 PAD_LABEL=$WHO exec bash "$S/s3replay.sh" "${ASKED[@]}"
fi
ts "done (rig $SLOT given back); everything is in $OUT"
exit $RC
