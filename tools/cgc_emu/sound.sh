#!/bin/bash
# sound.sh <fifo> <rig folder> <name> [<audio_ctl.json>] - keep a relay on the
# game's sound pipe for as long as the game runs.  Both Chicago Gaming rigs.
#
# SDL's disk driver writes the game's mix (48000 Hz, s16, stereo: both the WPC
# remakes and Pulp Fiction open it so) into the pipe, and the pipe paces the
# game: with nobody reading, the game stands still.  So the pipe is held open
# here, and a relay that dies is started again.  The relay is Pinball
# Brothers' (tools/pbio_emu/pbioaudio.py): it plays the pipe on the PC, follows
# the app's Volume / Mute and logs the level even when muted.
HERE=$(cd "$(dirname "$0")" && pwd)
exec 3<>"$1"
CTL=(); [ -n "${4:-}" ] && CTL=(--ctl "$4")
while :; do
    python3 -u "$HERE/../pbio_emu/pbioaudio.py" --fifo "$1" --rig "$2" --name "$3" ${CGC_RATE:+--rate "$CGC_RATE"} \
        --pulse "${CGC_PULSE:-unix:/mnt/wslg/PulseServer}" "${CTL[@]}" 3>&- && break
    p=$(cat "$2/game.pid" 2>/dev/null)
    [ -n "$p" ] && ! kill -0 "$p" 2>/dev/null && break
    echo "sound.sh: the relay ended - starting it again"
    sleep 0.2
done
