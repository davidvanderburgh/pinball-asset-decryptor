#!/bin/bash
# PAD-1805: replay a game recorded on a Jersey Jack machine on the JJP rig.
#
#   jjpreplayrun.sh <recording folder> [<out folder>] [--clip FROM:TO]
#
# The recording is machine_replay.build_jjp_recording's: run.json (the stock ISO, the mode
# runtime and mode folder), perm/ (the machine's settings), switches.log (the game's trace).
# Boots the rig hidden and muted with the machine's settings, feeds the game (jjpreplay.py),
# then leaves in <out> (default <recording>/replay): the rig's own trace of it
# (pad_input_trace.log), its jjpmodes.log, game.log and state.json - what the Emulate JJP
# tab's divergence check reads.  The rig's own /jjpe/perm is put back at the end.
# --clip FROM:TO (the record's ms) also keeps that stretch's screen, sound and lights in <out>
# for a video and ends the replay after it (../spike2_emu/clipcap.py, PAD-2469).
# As root in WSL.  rc: 0 fed, 2 bad recording, 3 rig did not start, 4 no attract,
# 5 stopped (<out>/ctl said "stop").
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
ASKED=("$@")
REC=${1:?usage: jjpreplayrun.sh <recording folder> [<out folder>] [--clip FROM:TO]}
shift
OUT=$REC/replay CLIP=""
while [ $# -gt 0 ]; do
    case $1 in
        --clip) CLIP=${2:?--clip FROM:TO}; shift 2 ;;
        *) OUT=$1; shift ;;
    esac
done
mkdir -p "$OUT"
rm -f "$OUT/ctl" "$OUT/state.json" "$OUT/pad_input_trace.log" "$OUT/jjpmodes.log"

get() { python3 -c 'import json,sys; v=json.load(open(sys.argv[1])).get(sys.argv[2]); print("" if v is None else (v[int(sys.argv[3])] if len(sys.argv) > 3 else v))' "$REC/run.json" "$@" 2>/dev/null; }
ISO=$(get iso)
[ -n "$ISO" ] && [ -f "$ISO" ] || { echo "jjpreplayrun: the recording names no ISO here ($ISO)" >&2; exit 2; }
[ -f "$REC/switches.log" ] || { echo "jjpreplayrun: no switches.log in $REC" >&2; exit 2; }
SO=$(get modes 0); MODDIR=$(get modes 1)

export PAD_HIDDEN=1 PAD_AUDIO=0 PAD_LABEL=${PAD_LABEL:-replay} JJP_ISO=$ISO JJP_SPEED=1
if [ -n "$SO" ]; then
    [ -f "$SO" ] || { echo "jjpreplayrun: the mode runtime $SO is missing" >&2; exit 2; }
    export JJP_MODS_SO=$SO
    [ -n "$MODDIR" ] && [ -d "$MODDIR" ] && export JJP_MODS_DIR=$MODDIR
fi
[ -d "$REC/perm" ] && export JJP_PERM_SEED=$REC/perm
. "$HERE/padpath.sh"                    # this rig slot's own jail and display, once the ISO is known
JAIL=${JJP_JAIL:-/var/tmp/jjp_run}
PERM_SAVE=${JJP_PERM_SAVE:-/var/tmp/jjp_perm_before_replay.tar}
export JJP_PERM_SAVE=$PERM_SAVE
STATE=$OUT/state.json CTL=$OUT/ctl CLIPPER="" RELAY="" SPOOL=/var/tmp/padclip-jjp$JJP_SLOT
if [ -n "$CLIP" ]; then
    S2=$HERE/../spike2_emu
    rm -rf "$SPOOL"; mkdir -p "$SPOOL"; : > "$SPOOL/ctl"
    STATE=$SPOOL/state CTL=$SPOOL/ctl
    export JJP_MAIN_MODE=${JJP_MAIN_MODE:-1360x768} JJP_NESTED=${JJP_NESTED:-:1}      # as display.sh
    export JJP_AUDIO_CAPTURE=/jjpe/temp/pad_audio.fifo JJP_AUDIO_KEEP=$SPOOL/sound JJP_TRACE_SCORES=1
fi

put_back() {
    bash "$HERE/killgame.sh" >/dev/null 2>&1
    [ -n "$CLIP" ] && pkill -f "jjpaudiocap.py --fifo $JAIL/" 2>/dev/null
    if [ -f "$PERM_SAVE" ] && [ -d "$JAIL/jjpe" ]; then
        find "$JAIL/jjpe/perm" -mindepth 1 -maxdepth 1 ! -name lost+found -exec rm -rf {} + 2>/dev/null
        tar xf "$PERM_SAVE" -C "$JAIL/jjpe" && rm -f "$PERM_SAVE"
    fi
}

bash "$HERE/watch.sh" > "$OUT/watch.log" 2>&1 || { tail -5 "$OUT/watch.log"; put_back; exit 3; }
if [ -n "$CLIP" ]; then
    : >> "$OUT/ctl"
    bash "$S2/cliprelay.sh" $$ "$OUT/ctl" "$CTL" "$STATE" "$OUT/state.json" &
    RELAY=$!
    JJP_PF_PNG=${JJP_PF_PNG:-$JJP_BASE/pf_image.png} python3 -u "$S2/clipcap.py" --out "$SPOOL" --state "$STATE" --ctl "$CTL" --jump \
        --speed "${PAD_CLIP_SPEED:-4}" --block "$JAIL/tmp/padspeed" \
        --from "${CLIP%%:*}" --to "${CLIP##*:}" --x11 "$JJP_NESTED" --x11-size "$JJP_MAIN_MODE" \
        --pcm "$SPOOL/sound.*.wav" --pcm-fmt "$SPOOL/sound.fmt" --lamps "$HERE/jjpcliplamps" > "$OUT/clip.log" 2>&1 &
    CLIPPER=$!
fi
python3 "$HERE/jjpreplay.py" "$REC/switches.log" --log "$JAIL/jjpe/temp/jjpmodes.log" \
    --state "$STATE" --ctl "$CTL" --speed-block "$JAIL/tmp/padspeed" ${JJP_REPLAY_ARGS:-}
rc=$?
if [ -n "$CLIPPER" ]; then
    # clipcap ends the replay itself (rc 5) when it has the stretch; any other end leaves it nothing to wait for
    [ "$rc" = 0 ] || { sleep 2; kill "$CLIPPER" 2>/dev/null; }
    wait "$CLIPPER"; CRC=$?
    if [ "$CRC" = 0 ]; then rc=0; elif [ "$rc" = 0 ]; then rc=1; fi
    kill "$RELAY" 2>/dev/null
    cat "$OUT/clip.log"
fi
for f in jjpmodes.log pad_input_trace.log game.log; do
    [ -f "$JAIL/jjpe/temp/$f" ] && cp -f "$JAIL/jjpe/temp/$f" "$OUT/$f"
done
put_back
if [ -n "$CLIP" ]; then
    cp "$SPOOL"/clip* "$OUT/" 2>/dev/null || { echo "jjpreplayrun: the video's files could not be copied to $OUT" >&2; [ "$rc" = 0 ] && rc=1; }
    rm -rf "$SPOOL"
fi
# PAD-2709: a PC that fell behind inside the stretch (clipcap.py BEHIND) gets the video the slow way, from the start
if [ "${CRC:-0}" = 7 ] && [ "${PAD_CLIP_SPEED:-4}" != 1 ]; then
    echo "jjpreplayrun: this PC did not keep up; making the video again at normal speed"
    rm -f "$OUT"/clip*
    PAD_CLIP_SPEED=1 exec bash "$HERE/jjpreplayrun.sh" "${ASKED[@]}"
fi
exit $rc
