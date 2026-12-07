#!/bin/bash
# PAD-1948: a video of Kiss the Ring played end to end, with its sound, from a run nobody
# sees or hears.  Inside Guns N' Roses 03.03, as run.sh (the preview folder made first: README.md).
#   screen: the hidden run's own X screen, taken by ffmpeg
#   sound:  what the game plays, written to a file by audio.sh's capture (JJP_AUDIO_CAPTURE)
#           and jjpaudiocap.py --wav; nothing reaches the speakers
#   strip:  under the screen, what the mode's code asks of the lamps and the coils
#           (JJP_MODS_TRACE_LAMPS=1 and the runtime's PULSE lines), drawn by ktrvideo.py
# As root in Ubuntu:  bash record.sh [steps file]     -> $PAD1948_OUT/rec/kiss_the_ring.mp4
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
EMU=$(cd "$HERE/../.." && pwd)
OUT=${PAD1948_OUT:-/var/tmp/pad1948}
REC=$OUT/rec
JAIL=${JJP_JAIL:-/var/tmp/jjp_run}
FIFO_IN_JAIL=/jjpe/temp/pad_audio.fifo
command -v ffmpeg >/dev/null || { echo "record.sh: ffmpeg missing.  apt-get install -y ffmpeg" >&2; exit 3; }
rm -rf "$REC"; mkdir -p "$REC"
export PAD_HIDDEN=1 PAD_AUDIO=0 PAD_LABEL=PAD-1948 JJP_ISO=${JJP_ISO:-/mnt/d/Pinball/images/JJP/GunsNRoses-v03.03.iso}
export JJP_MODS_SO=${JJP_MODS_SO:-$OUT/jjpmodes.so} JJP_MODS_DIR=${JJP_MODS_DIR:-$OUT/preview}
export JJP_MODS_TRACE_LAMPS=1 JJP_AUDIO_CAPTURE=$FIFO_IN_JAIL
[ -f "$JJP_MODS_DIR/kiss_the_ring.so" ] || { echo "record.sh: no preview folder at $JJP_MODS_DIR (README.md)" >&2; exit 3; }

# The sound's reader must be on the FIFO before the game opens its sound: it starts once
# audio.sh has pointed this run's sound at it (the jail is mounted by then).
touch "$REC/started"
(
    until [ "$JAIL/etc/asound.conf" -nt "$REC/started" ] && grep -q pad_audio.fifo "$JAIL/etc/asound.conf" 2>/dev/null; do sleep 0.2; done
    rm -f "$JAIL$FIFO_IN_JAIL"; mkfifo "$JAIL$FIFO_IN_JAIL"
    exec python3 "$EMU/jjpaudiocap.py" --fifo "$JAIL$FIFO_IN_JAIL" --out "$REC/sound.txt" --wav "$REC/sound"
) &
CAP=$!
stop_all() {
    [ -n "${FF:-}" ] && kill -INT "$FF" 2>/dev/null && wait "$FF" 2>/dev/null
    bash "$EMU/killgame.sh" >/dev/null 2>&1          # the rig cleaned up as it goes
    kill -TERM "$CAP" 2>/dev/null; wait "$CAP" 2>/dev/null
    rm -f "$JAIL$FIFO_IN_JAIL"
}
bash "$EMU/watch.sh" || { stop_all; exit 3; }
[ -p "$JAIL$FIFO_IN_JAIL" ] || { echo "record.sh: the sound capture is not a FIFO; stopping before a plain file fills the disk" >&2; stop_all; exit 4; }
export JJP_DISPLAY=${JJP_NESTED:-:1}
# the runtime's log clock is the monotonic clock: what to add to it for the time of day
python3 -c 'import time; print("%.3f" % (time.time() - time.clock_gettime(time.CLOCK_MONOTONIC)))' > "$REC/clock_offset"
date +%s.%N > "$REC/video_start"
ffmpeg -loglevel error -nostdin -f x11grab -draw_mouse 0 -framerate 30 -video_size "${JJP_MAIN_MODE:-1360x768}" -i "$JJP_DISPLAY" \
    -c:v libx264 -preset ultrafast -crf 16 -pix_fmt yuv420p "$REC/screen.mkv" &
FF=$!
sleep 2
kill -0 "$FF" 2>/dev/null || { echo "record.sh: ffmpeg could not take the screen $JJP_DISPLAY" >&2; FF=; stop_all; exit 4; }
python3 "$EMU/jjpdrive.py" "${1:-$HERE/steps.txt}"
rc=$?
LOG=$JAIL/jjpe/temp/jjpmodes.log
[ -f "$LOG" ] && cp -f "$LOG" "$REC/jjpmodes.log"
stop_all
[ "$rc" = "0" ] || { echo "record.sh: the play-through stopped at a step (rc $rc); no video made" >&2; exit "$rc"; }
python3 "$HERE/ktrvideo.py" --rec "$REC" --map "$EMU/modes/packs/Godfather-v02.03/kiss_the_ring/preview_GunsNRoses-v03.03.map" \
    --out "$REC/kiss_the_ring.mp4"
