#!/bin/bash
# PAD-2578: stands in for ffmpeg on a rig proof's PATH (copied there as "ffmpeg"). With REC_FILE set, the display and area
# a rig's own screenshot asks for are also filmed, for REC_SECS seconds, to REC_OUT.
if [ -n "${REC_FILE:-}" ]; then
    a=(); in=0; prev=
    for x in "$@"; do
        [ "$x" = x11grab ] && in=1 && a+=(-f x11grab -framerate 15) && continue
        [ $in = 1 ] && a+=("$x"); [ "$prev" = -i ] && [ $in = 1 ] && break; prev=$x
    done
    [ $in = 1 ] && ( unset REC_FILE; setsid nohup nice /usr/bin/ffmpeg -loglevel error -y "${a[@]}" -t "$REC_SECS" -c:v libx264 -preset ultrafast -crf 16 "$REC_OUT" </dev/null >"$REC_OUT.log" 2>&1 & )
fi
exec /usr/bin/ffmpeg "$@"
