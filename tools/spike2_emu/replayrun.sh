#!/bin/bash
# replayrun.sh - play a recorded run back on a rig of its own, exactly (PAD-764).
#
#   wsl -u root -e env HOME=<rig owner's home> bash replayrun.sh <recording> [--slot N] [--after S] [--out DIR]
#                                                               [--who LABEL] [--keep-nvram] [-- <swreplay.py options>]
#
#   <recording>   a folder runrec.py made: <logdir>/runs/<when>-<title> (`runrec.py list <logdir>` names them;
#                 the Emulate tab's are under the rig owner's home, ~/runs)
#   --slot N      the rig to replay on (default: any free one; never rig 0, whose NVRAM is the player's own)
#   --after S     how long the game goes on after the last recorded change before it is stopped (default 10 s)
#   --out DIR     where the replay's log, glass shots and the game's own logs go (default /var/tmp/replay-<name>)
#   --who LABEL   the rig board's name for the run (default PAD-replay); PAD_LABEL wins
#   --keep-nvram  replay on the rig's own NVRAM instead of the recording's: what PAD-733's replay did, and how far
#                 the game goes the same before the machine's memory makes it differ
#   --show        a window to watch, for the Emulate tab's Replay a machine game (still muted)
#
# A GAME PLAYED ON THE MACHINE (PAD-1786; run.json has "machine", machine_replay.py made it from a Grab logs zip):
# the machine's trace starts in attract, so autoattract stays on to get the game there, the record goes in only once
# the game sits in attract, and swreplay.py gets --machine (the switches as they stood, the first edge 1 s in).
#
# WHAT IT DOES. The recording holds the title's NVRAM as the game found it when the run began, the launch's own
# modes, its settings and the switch log (runrec.py). So: take a free rig, put that NVRAM in its place of the
# title's, install the modes, boot the same card with the same settings - hidden, muted, the ball feeder and
# autoattract OFF, because every edge they made is in the record - and hand the game every switch at the game time
# it happened (swreplay.py). The rig is stopped and given back after --after seconds, with a shot of the glass at
# the end and the game's logs in --out.
#
# Run it in the distro the recording names (run.json "host"): the card and edits paths are that distro's. It warns
# when the card or the project's edits have changed since the run, which an exact replay cannot survive.
set -u
RIG=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REC=${1:?usage: replayrun.sh <recording> [--slot N] [--after S] [--out DIR]}
ASKED=("$@")
shift
REC=${REC%/}
WANT="" AFTER=10 OUT="" WHO=${PAD_LABEL:-PAD-replay} XOPT=() KEEPNV="" SHOW="" CLIP=""
while [ $# -gt 0 ]; do
    case "$1" in
        --slot) WANT=$2; shift 2 ;;
        --after) AFTER=$2; shift 2 ;;
        --out) OUT=$2; shift 2 ;;
        --who) WHO=$2; shift 2 ;;
        --keep-nvram) KEEPNV=1; shift ;;
        --show) SHOW=1; shift ;;
        --clip) CLIP=$2; shift 2 ;;     # FROM:TO in the record's ms: keep that stretch for a video (clipcap.py, PAD-2469)
        --) shift; XOPT=("$@"); break ;;
        *) echo "replayrun: unknown option $1" >&2; exit 2 ;;
    esac
done
[ -f "$REC/run.json" ] || { echo "replayrun: $REC is not a recording (no run.json)" >&2; exit 2; }
[ -f "$REC/switches.log" ] || { echo "replayrun: $REC has no switch log yet (is that run still going?)" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "replayrun: run it as root (wsl -u root), like every rig job" >&2; exit 2; }
[ "$WANT" = 0 ] && { echo "replayrun: not on rig 0 - its NVRAM is the player's own, and a replay replaces it" >&2; exit 2; }
NAME=$(basename "$REC")
OUT=${OUT:-/var/tmp/replay-$NAME}
mkdir -p "$OUT"
T0=$(date +%s%3N); ts() { echo "[replay $(( $(date +%s%3N) - T0 )) ms] $*" | tee -a "$OUT/replay_steps.txt"; }

ENVS=$(python3 "$RIG/runrec.py" env "$REC" 2> "$OUT/notes.txt") || { cat "$OUT/notes.txt"; exit 1; }
sed 's/^/  /' "$OUT/notes.txt"

if [ -n "$WANT" ]; then out=$(bash "$RIG/riglock.sh" take --slot "$WANT" "$WHO" "replay $NAME" 2>&1)
else out=$(bash "$RIG/riglock.sh" take --any "$WHO" "replay $NAME" 2>&1); fi
SLOT=$(printf '%s\n' "$out" | grep -o 'slot=[0-9]*' | head -1 | cut -d= -f2)
if [ -z "$SLOT" ] || [ "$SLOT" = 0 ]; then echo "$out"; echo "replayrun: no rig of its own (slot '$SLOT')" >&2; exit 1; fi
# THE LEASE IS KEPT WHILE THIS LIVES. A lock counts as in use for PAD_LOCK_IDLE after its last use, and until the
# game is up nothing else uses it: a first boot that copies a big card to the cache outlasted it, and another
# job took the slot from under the replay (PAD-1803). One `use` a minute until this script is gone.
( while kill -0 $$ 2> /dev/null; do sleep 60; kill -0 $$ 2> /dev/null || break
      bash "$RIG/riglock.sh" use "$SLOT" "$WHO" "replay $NAME" > /dev/null 2>&1; done ) < /dev/null > /dev/null 2>&1 &
KEEPER=$!
release() { kill "$KEEPER" 2> /dev/null; bash "$RIG/riglock.sh" release "$SLOT" "$WHO" > /dev/null 2>&1; }
unset PAD_ROOT PAD_TABLES PAD_LOGDIR PAD_CARDS PAD_PATHS_SLOT
export PAD_SLOT=$SLOT PAD_LABEL=$WHO
bash "$RIG/slot.sh" up "$SLOT" > "$OUT/slot.txt" 2>&1 || { cat "$OUT/slot.txt"; release; exit 1; }
. "$RIG/padpath.sh"
eval "$ENVS"
# hidden and muted, always (a replay is nobody's to watch or hear by surprise); the helpers whose edges the record
# carries are off; PAD_RECORD=0 so the replay does not push the player's own recordings out of this slot's list
export PAD_HIDDEN=1 PAD_AUDIO=0 PAD_PLAYFIELD=0 PAD_BALL_FEED=0 PAD_AUTO_ATTRACT=0 PAD_RECORD=0
MACHINE=$(python3 -c 'import json,sys; print(1 if json.load(open(sys.argv[1])).get("machine") else "")' "$REC/run.json")
[ -n "$SHOW" ] && export PAD_HIDDEN=0
# PAD-2469: the flight recorder keeps every change of the score, which the video shows
# and the game says its sound's rate, which a muted run otherwise keeps to itself (watch.sh hands this on)
[ -n "$CLIP" ] && export PAD_REC=1 PAD_AUDIO_FMT=/dump/audio.fmt
[ -n "$MACHINE" ] && export PAD_AUTO_ATTRACT=1
ts "rig $SLOT ($ROOT): replaying $NAME - $(python3 -c 'import json,sys; i=json.load(open(sys.argv[1])); print(i["game"], i.get("started_text",""), (i.get("card") or {}).get("path",""))' "$REC/run.json")"

bash "$RIG/killgame.sh" > /dev/null 2>&1
if [ -n "$KEEPNV" ]; then
    ts "--keep-nvram: the rig's own NVRAM, NOT the recording's"
else
    python3 "$RIG/runrec.py" restore "$REC" "$ROOT" | tee -a "$OUT/replay_steps.txt"
fi
if [ -d "$REC/modes" ]; then
    bash "$RIG/modes/tryit.sh" install "$REC/modes" > "$OUT/modes.txt" 2>&1 \
        || { cat "$OUT/modes.txt"; release; exit 1; }
    ts "the run's own modes installed: $(ls "$REC/modes" | tr '\n' ' ')"
    # installed is not loaded: the game takes the mode library only where PAD_MODE_SO names it (PAD-1786's first
    # replay ran the whole game without its modes)
    export PAD_MODE_SO=${PAD_MODE_SO:-/lib/pad_mode.so}
fi

# PAD-1824: the machine's random picks (the game's seed, what they carried in from the game before) and its saved
# progress as the game began, with whose each player's was (a login): the record's [picks]/[saved]/[owner] lines
ts "$(python3 "$RIG/replayplan.py" "$REC" "$ROOT/dump")"

# THE LAST RUN'S CLOCK GOES FIRST. The switch block outlives a run (padglhost maps it again), and with it the guest
# clock origin the last guest published - so "a clock is there" read as "the game is up" the moment this started,
# and the whole record went in at once against a game still booting (the first replay here: 143 changes in 5 s).
# The guest is stopped (killgame above); the new one publishes its own origin on its first switch scan.
# So does the last run's SPEED REQUEST: a sweep that ran this slot at x4 left 4000 there, the shim took it up at the
# new guest's first clock read, and the whole replay ran at x4 (PAD-1803). A replay is real time unless asked.
[ -f "$ROOT/dump/padsw" ] && PAD_SW_FILE=$ROOT/dump/padsw python3 -c '
import struct, sys; sys.path.insert(0, sys.argv[1]); import padsw
m = padsw.open_block()
if m is not None:
    struct.pack_into("<I", m, padsw.OFF_GUEST_T0, 0)
    padsw.set_film(m, 0)
    struct.pack_into("<I", m, padsw.OFF_SPEED_REQ, 1000); m.flush()' "$RIG" > /dev/null 2>&1
# what watch.sh says when the run is over before it began (PAD-1803 hit every one of them)
DEAD='^\[watch\] REFUSING\|the game exited\|the game never started\|the renderer died'
dead() { grep -aq "$DEAD" "$OUT/watch.out" && { ts "the run did not start"; tail -20 "$OUT/watch.out"; release; exit 1; }; }
# the app's Stop, pressed while the game still boots (PAD-2469)
BOOTCTL=""
for ((i = 0; i + 1 < ${#XOPT[@]}; i++)); do [ "${XOPT[i]}" = --ctl ] && BOOTCTL=${XOPT[i + 1]}; done
stopped() {
    [ -n "$BOOTCTL" ] && grep -qx stop "$BOOTCTL" 2> /dev/null || return 0
    ts "stopped before the record began"
    bash "$RIG/killgame.sh" > /dev/null 2>&1
    release
    exit 5
}
touch "$OUT/watch.start"
setsid bash "$RIG/watch.sh" 120 > "$OUT/watch.out" 2>&1 < /dev/null & disown
# A card the rig has no copy of is copied first, minutes on a busy disk (PAD-2469): 120 s with nothing new from the
# run is the limit, not 120 s in all.
QUIET=$(date +%s) SAID=""
while [ $(( $(date +%s) - QUIET )) -lt 120 ]; do
    N=$(stat -c %s "$OUT/watch.out" 2> /dev/null)
    if [ "$N" != "$SAID" ]; then
        if [ -n "$SAID" ] && [ -z "${COPYING:-}" ] && tail -c 200 "$OUT/watch.out" | grep -aq "\[card\] copying"; then
            COPYING=1; ts "copying the card to the rig first"
        fi
        SAID=$N QUIET=$(date +%s)
    fi
    stopped
    [ -f "$ROOT/dump/padsw" ] && PAD_SW_FILE=$ROOT/dump/padsw python3 -c '
import sys; sys.path.insert(0, sys.argv[1]); import padsw
m = padsw.open_block(); sys.exit(0 if m is not None and padsw.guest_ms(m) is not None else 1)' "$RIG" > /dev/null 2>&1 && { UP=1; break; }
    dead
    sleep 0.2
done
[ -n "${UP:-}" ] || { ts "the game did not come up in 120 s - not feeding the record"; tail -20 "$OUT/watch.out"; bash "$RIG/killgame.sh" > /dev/null 2>&1; release; exit 1; }
if [ -n "$MACHINE" ]; then
    ts "the game is up; waiting for attract, where the machine's record starts"
    # GUIDED SETUP. The machine's settings are /data/nv; the mark that its first-boot Guided Setup was done is not
    # in them but in the NVRAM chip (the rig's data/nvram-<title>.bin). Since PAD-1808 the runtime on the machine
    # keeps a copy of the chip (/dump/pad_nvram), Grab logs takes it and the recording boots with it: no Guided
    # Setup. A zip from a card before that has no chip, so the replay's first boot opens Guided Setup - and
    # status.sh reads that menu as attract on one boot and techalerts on another (PAD-1803). The machine's switches
    # fed into it walked the menu instead of playing (PAD-1786's second replay), and a wait for attract under
    # techalerts never ends. So the menu is left by its picture, by Save & Exit as every rig job does, both while
    # waiting and once attract is read: the rows keep the values the machine's settings gave them.
    . "$RIG/rigjob.sh"
    GAME=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["game"])' "$REC/run.json")
    DUMP=$ROOT/dump LIST=$ROOT/dump/tables/$GAME/switch_list.txt
    CHIP=$(python3 -c 'import json,sys; print(1 if json.load(open(sys.argv[1]))["machine"].get("chip") else "")' "$REC/run.json")
    WALKED=
    walked() { WALKED=1; ts "left the first boot's Guided Setup by Save & Exit$([ -n "$CHIP" ] && echo " (the machine's NVRAM chip came with the record, and still it opened)")"; }
    UP0=$(date +%s) NEXT=30
    while [ $(( $(date +%s) - UP0 )) -lt 600 ]; do
        bash "$RIG/status.sh" 2> /dev/null | grep -q '^state=attract' && { ATTRACT=1; break; }
        dead
        stopped
        if [ $(( $(date +%s) - UP0 )) -ge $NEXT ]; then
            NEXT=$(( $(date +%s) - UP0 + 20 ))
            job_guided_setup 2 && walked
        fi
        sleep 2
    done
    # a record fed into a game that is not in attract plays nothing (PAD-1803 fed one into a menu, one into a
    # game long dead): say so, keep what shows why, and stop
    if [ -z "${ATTRACT:-}" ]; then
        ts "no attract in 600 s - not feeding the record"
        bash "$RIG/glshot.sh" "$OUT/no_attract.png" > /dev/null 2>&1
        for f in game.out mode.log; do cp "$ROOT/dump/$f" "$OUT/" 2>/dev/null; done
        bash "$RIG/killgame.sh" > /dev/null 2>&1
        release
        exit 1
    fi
    ts "attract reached after $(( $(date +%s) - UP0 )) s"
    # a first boot's menu draws a while after status.sh says attract; with the machine's chip there is none to wait for
    if [ -n "$CHIP" ]; then sleep 5; else sleep 15; fi
    for i in 1 2 3; do
        job_guided_setup 2 || break
        walked
        sleep 8
    done
    [ -z "$WALKED" ] && ts "no Guided Setup at boot$([ -n "$CHIP" ] && echo ": the machine's NVRAM chip came with the record")"
    XOPT=(--machine --names "$LIST" ${XOPT[@]+"${XOPT[@]}"})
fi
ts "handing the game the record"
rm -f "$ROOT/dump/pad_input_trace" "$ROOT/dump/pad_input_trace.1"
# PAD-1825: the machine game's random seed (its trace's [rand] line). The runtime gives the next game to start the
# draws the machine's game had - its start film, its clips, its random awards - and removes the file as it reads it.
rm -f "$ROOT/dump/pad_replay_seed"
if [ -f "$REC/replay_seed" ]; then
    cp "$REC/replay_seed" "$ROOT/dump/pad_replay_seed" && ts "the game's random draws: the machine's seed, $(cat "$REC/replay_seed")"
fi
# THE GAME CAN GO MID-FEED (PAD-1803: another rig's cleanup took this run's display, and the game with it).
# swreplay's clock is the host's, so it cannot tell; its control file's `stop` ends it, and this says why.
# The app names its own control file (--ctl after --); otherwise it is swreplay's default beside the block.
CTL=$ROOT/dump/swreplay.ctl
for ((i = 0; i + 1 < ${#XOPT[@]}; i++)); do [ "${XOPT[i]}" = --ctl ] && CTL=${XOPT[i + 1]}; done
STATE=$ROOT/dump/swreplay.state
for ((i = 0; i + 1 < ${#XOPT[@]}; i++)); do [ "${XOPT[i]}" = --state ] && STATE=${XOPT[i + 1]}; done
FEEDLOG=$OUT/replay.txt CLIPPER="" RELAY=""
if [ -n "$CLIP" ]; then
    # A VIDEO'S FILES LIVE ON THE RIG'S OWN DISK while it plays. The app's are on the Windows drive, and one slow
    # write there held the feeder up for seconds: switches landed late and the game parted from the record.
    SPOOL=/var/tmp/padclip-$SLOT
    rm -rf "$SPOOL"; mkdir -p "$SPOOL"
    FEEDLOG=$SPOOL/replay.txt
    if [ "$CTL" != "$ROOT/dump/swreplay.ctl" ] || [ "$STATE" != "$ROOT/dump/swreplay.state" ]; then
        bash "$RIG/cliprelay.sh" $$ "$CTL" "$SPOOL/ctl" "$SPOOL/state" "$STATE" &
        RELAY=$!
    fi
    CTL=$SPOOL/ctl STATE=$SPOOL/state
    XOPT=(--ctl "$CTL" --state "$STATE" ${XOPT[@]+"${XOPT[@]}"})
fi
OUT=$OUT PAD_SW_FILE=$ROOT/dump/padsw python3 -u "$RIG/swreplay.py" "$REC" ${XOPT[@]+"${XOPT[@]}"} --ctl "$CTL" > "$FEEDLOG" 2>&1 &
FEED=$!
if [ -n "$CLIP" ]; then
    # PAD-2709: at 4x, the replay's own speed up to the stretch. The game draws, sounds and lights by its own clock.
    python3 -u "$RIG/clipcap.py" --out "$SPOOL" --state "$STATE" --ctl "$CTL" --jump --from "${CLIP%%:*}" --to "${CLIP##*:}" \
        --speed "${PAD_CLIP_SPEED:-4}" --block "$ROOT/dump/padsw" \
        --ring "$ROOT/dump" --pcm "$ROOT/dump/audio.raw" --pcm-fmt "$ROOT/dump/audio.fmt" \
        --stage "$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["game"])' "$REC/run.json")" &
    CLIPPER=$!
fi
GONE=""
while kill -0 "$FEED" 2> /dev/null; do
    if ! pad_guest_up || grep -aq "$DEAD" "$OUT/watch.out"; then
        GONE=1
        echo stop >> "$CTL"
        ts "the game went away during the replay; stopping the feed"
        break
    fi
    sleep 1
done
wait "$FEED"
RC=$?
[ -n "$GONE" ] && RC=1
ts "$(tail -1 "$FEEDLOG")"
if [ -n "$CLIPPER" ]; then
    # the stretch can run past the last switch: the game plays on until it is all recorded
    [ -n "$GONE" ] && kill "$CLIPPER" 2> /dev/null
    wait "$CLIPPER"; CRC=$?
    [ "$CRC" = 0 ] || RC=1
    [ -n "$RELAY" ] && { kill "$RELAY"; wait "$RELAY"; } 2> /dev/null
else
    sleep "$AFTER"
fi
bash "$RIG/glshot.sh" "$OUT/end.png" > /dev/null 2>&1 && ts "the glass at the end: $OUT/end.png"
for f in game.out mode.log debug_log.txt pad_input_trace swreplay.state; do cp "$ROOT/dump/$f" "$OUT/" 2>/dev/null; done
cp "$PAD_LOGDIR/gzwatch.log" "$OUT/" 2>/dev/null
bash "$RIG/killgame.sh" > /dev/null 2>&1
if [ -n "$CLIP" ]; then
    find "$ROOT/dump/pad_history" -type f -newer "$OUT/watch.start" -exec cp {} "$OUT/" \; 2> /dev/null
    cp "$SPOOL"/* "$OUT/" && rm -rf "$SPOOL" || { ts "the video's files could not be copied to $OUT"; RC=1; }
fi
release
# PAD-2709: a PC that fell behind inside the stretch (clipcap.py BEHIND) gets the video the slow way, from the start
if [ "${CRC:-0}" = 7 ] && [ -z "$GONE" ] && [ "${PAD_CLIP_SPEED:-4}" != 1 ]; then
    ts "this PC did not keep up; making the video again at normal speed"
    rm -f "$OUT"/clip*.* "$OUT"/*.rec "$OUT"/*.part "$OUT"/*.cut
    trap - EXIT
    PAD_CLIP_SPEED=1 PAD_LABEL=$WHO exec bash "$RIG/replayrun.sh" "${ASKED[@]}"
fi
ts "done (rig $SLOT given back); everything is in $OUT"
exit $RC
